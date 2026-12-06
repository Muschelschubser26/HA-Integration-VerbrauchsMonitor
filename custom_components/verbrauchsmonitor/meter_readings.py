"""Timestamped meter readings for safe exchange and billing boundaries.

Only observations assigned to the correct physical meter and source are used.
Legacy untimestamped readings are deliberately not given invented timestamps.
"""
from datetime import datetime, timedelta
import sqlite3
from .backup_gate import async_database_job
from .measurement_validation import reading_from_state, parse_reading, latest_explicit_exchange, observation_after_exchange


def current_reading(state):
    """Normalize a current cumulative reading for billing and exchange."""
    if state is None:
        return None
    return reading_from_state(state)


def timestamped_sample(state, meter, direction):
    """Normalize a real HA observation; retain provenance and physical identity."""
    if state is None:
        return None
    stamp = getattr(state, 'last_updated', None) or getattr(state, 'last_changed', None)
    if not isinstance(stamp, datetime) or stamp.tzinfo is None:
        return None
    value = current_reading(state)
    if value is None:
        return None
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    if not observation_after_exchange(state, exchange):
        return None
    return {'at': stamp.isoformat(), 'value': str(value), 'entity': meter.get(f'{direction}_entity'),
            'meter_id': str(meter.get('id') or ''), 'meter_number': str(meter.get('meter_number') or ''), 'direction': direction}


def valid_sample(sample, meter, direction, cutoff, max_age):
    """Return a reading only for the same physical meter and a recent prior observation."""
    if not isinstance(sample, dict) or sample.get('direction') != direction:
        return None
    if not sample.get('meter_number') or sample.get('meter_number') != str(meter.get('meter_number') or ''):
        return None
    if sample.get('entity') != meter.get(f'{direction}_entity') or sample.get('meter_id') != str(meter.get('id') or ''):
        return None
    try:
        stamp = datetime.fromisoformat(sample['at'])
        if stamp.tzinfo is None or cutoff.tzinfo is None or not cutoff - max_age <= stamp < cutoff:
            return None
    except (ValueError, KeyError, TypeError):
        return None
    return parse_reading(sample.get('value'))


async def historical_reading(hass, meter, direction, cutoff, *, max_age=timedelta(days=1), allow_current=True, with_timestamp=False, allow_unchanged=False):
    """Own DB first, then Recorder, then a proven pre-cutoff live observation.

    This is a last known observation, not an interpolation. A recent observation
    after a decrease or a different physical meter must never be treated as old.
    Recorder values are considered only inside the known physical segment.
    """
    entity = meter.get(f'{direction}_entity')
    if not entity:
        return None
    installed = meter.get('installed_at') or meter.get('exchange_datetime')
    earliest = cutoff - max_age
    if installed:
        try:
            start = datetime.fromisoformat(str(installed))
            if start.tzinfo is None:
                start = start.replace(tzinfo=cutoff.tzinfo)
            earliest = max(earliest, start)
        except (ValueError, TypeError):
            return None
    if earliest >= cutoff:
        return None
    age = cutoff - earliest
    try:
        from .database import runtime_store_get
        _, payload = await async_database_job(hass, runtime_store_get, hass, f"verbrauchsmonitor_daily_{meter['id']}_{direction}")
        candidates = []
        for key in ('last_valid_sample', 'prior_valid_sample'):
            sample = (payload or {}).get(key)
            value = valid_sample(sample, meter, direction, cutoff, age)
            if value is not None:
                candidates.append((datetime.fromisoformat(sample['at']), value))
        if candidates:
            stamp, value = max(candidates, key=lambda row: row[0])
            return (value, 'SQLite', stamp.isoformat()) if with_timestamp else (value, 'SQLite')
    except (AttributeError, OSError, ValueError, KeyError, ImportError, sqlite3.Error):
        pass
    try:
        from homeassistant.components.recorder import get_instance, history
        result = await get_instance(hass).async_add_executor_job(history.get_significant_states, hass, earliest, cutoff,
                                                                [entity], None, False, False, False, False, False)
        observations = []
        for state in result.get(entity, []):
            sample = timestamped_sample(state, meter, direction)
            value = valid_sample(sample, meter, direction, cutoff, age)
            if value is not None:
                observations.append((datetime.fromisoformat(sample['at']), value))
        if observations:
            stamp, value = max(observations, key=lambda row: row[0])
            return (value, 'Recorder', stamp.isoformat()) if with_timestamp else (value, 'Recorder')
    except (ImportError, AttributeError, OSError, RuntimeError, ValueError, TypeError):
        pass
    if allow_current:
        state = hass.states.get(entity)
        sample = timestamped_sample(state, meter, direction)
        value = valid_sample(sample, meter, direction, cutoff, age)
        if value is None and allow_unchanged and sample and state:
            changed = getattr(state, 'last_changed', None)
            if isinstance(changed, datetime) and changed.tzinfo is not None:
                sample = {**sample, 'at': changed.isoformat()}
                value = valid_sample(sample, meter, direction, cutoff, age)
        if value is not None:
            return (value, 'Home Assistant', sample['at']) if with_timestamp else (value, 'Home Assistant')
    return None

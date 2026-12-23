"""Timestamped meter readings for safe exchange and billing boundaries.

Only observations assigned to the correct physical meter and source are used.
Legacy untimestamped readings are deliberately not given invented timestamps.
"""
from datetime import datetime, timedelta
import sqlite3
from .backup_gate import async_database_job
from .measurement_validation import reading_from_state, parse_reading, latest_explicit_exchange, observation_after_exchange, direction_meter_data


def current_reading(state):
    """Normalize a current cumulative reading for billing and exchange."""
    if state is None:
        return None
    return reading_from_state(state)


def timestamped_sample(state, meter, direction):
    """Normalize a real HA observation; retain provenance and physical identity."""
    if state is None:
        return None
    meter = direction_meter_data(meter, direction)
    from .manual_source import observation_time, installation_identity
    stamp = observation_time(state)
    if not isinstance(stamp, datetime) or stamp.tzinfo is None:
        return None
    value = current_reading(state)
    if value is None:
        return None
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    if not observation_after_exchange(state, exchange):
        return None
    if exchange:
        try:
            if stamp < datetime.fromisoformat(exchange["timestamp"]):
                return None
        except (ValueError, KeyError, TypeError):
            return None
    return {'at': stamp.isoformat(), 'value': str(value), 'entity': meter.get(f'{direction}_entity'),
            'meter_id': str(meter.get('id') or ''), 'meter_number': str(meter.get('meter_number') or ''),
            'installed_at': meter.get('installed_at') or meter.get('exchange_datetime') or meter.get('created_at'), 'direction': direction,
            'installation_id': installation_identity(meter, direction) if meter.get('id') else None}


def valid_sample(sample, meter, direction, cutoff, max_age):
    """Return a reading only for the same physical meter and a recent prior observation."""
    meter = direction_meter_data(meter, direction)
    if not isinstance(sample, dict) or sample.get('direction') != direction:
        return None
    if sample.get('meter_number') != str(meter.get('meter_number') or ''):
        return None
    installed = meter.get('installed_at') or meter.get('exchange_datetime') or meter.get('created_at')
    if 'installed_at' in sample and sample['installed_at'] != installed:
        return None
    if not sample.get('meter_number') and ('installed_at' not in sample or (not installed and meter.get('meter_changes'))):
        return None
    if sample.get('entity') != meter.get(f'{direction}_entity') or sample.get('meter_id') != str(meter.get('id') or ''):
        return None
    if sample.get('installation_id') is not None:
        from .manual_source import installation_identity
        from .journal_rebinding import resolve_identity
        if resolve_identity(meter, direction, sample['installation_id']) != installation_identity(meter, direction):
            return None
    try:
        stamp = datetime.fromisoformat(sample['at'])
        if stamp.tzinfo is None or cutoff.tzinfo is None or not cutoff - max_age <= stamp < cutoff:
            return None
        upper = meter.get('_vm_source_interval_end')
        if upper and stamp >= datetime.fromisoformat(upper):
            return None
        associated = meter.get(f'{direction}_source_associated_at')
        if associated and 'T' in str(associated):
            start = datetime.fromisoformat(associated)
            if start.tzinfo is None:
                start = start.replace(tzinfo=cutoff.tzinfo)
            if stamp < start:
                return None
        if installed and installed != 'unknown':
            installation = datetime.fromisoformat(str(installed))
            if installation.tzinfo is None:
                installation = installation.replace(tzinfo=cutoff.tzinfo)
            if stamp < installation:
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
    from .acquisition_switch import source_view_at
    meter = direction_meter_data(meter, direction)
    meter = source_view_at(meter, direction, cutoff - timedelta(microseconds=1))
    entity = meter.get(f'{direction}_entity')
    if not entity:
        return None
    from .manual_source import journal_boundary, is_manual_source, boundary_installation, installation_identity, read_journal
    from .automatic_readings import mutation_index
    journal = None
    try:
        row,deleted=await async_database_job(hass,lambda: journal_boundary(hass,meter,direction,cutoff,historical=True))
        if row:
            value=parse_reading(row["value"])
            source = "Manual journal" if row["source"] == "manual" else "Automatic journal"
            return (value,source,row["measured_at"]) if with_timestamp else (value,source)
        if deleted or is_manual_source(entity) or boundary_installation(meter, direction, cutoff) != installation_identity(meter, direction):
            return None
        journal = await async_database_job(hass, read_journal, hass, meter, direction)
    except (AttributeError,ImportError):
        if is_manual_source(entity):
            return None
    except (ValueError,KeyError,OSError,sqlite3.Error):
        return None
    installed = meter.get('installed_at') or meter.get('exchange_datetime')
    earliest = cutoff - max_age
    if installed and installed != 'unknown':
        try:
            start = datetime.fromisoformat(str(installed))
            if start.tzinfo is None:
                start = start.replace(tzinfo=cutoff.tzinfo)
            earliest = max(earliest, start)
        except (ValueError, TypeError):
            return None
    associated = meter.get(f'{direction}_source_associated_at')
    if associated and 'T' in str(associated):
        try:
            start = datetime.fromisoformat(associated)
            if start.tzinfo is None:
                start = start.replace(tzinfo=cutoff.tzinfo)
            earliest = max(earliest, start)
        except (ValueError, TypeError):
            return None
    if earliest >= cutoff:
        return None
    age = cutoff - earliest
    # Build the exact local overlay once, including observations whose raw
    # Recorder rows may since have been purged. Do not recover tombstones.
    from datetime import timezone
    overrides = mutation_index(journal)
    def effective(sample, value):
        if sample and value is not None:
            return overrides.get((datetime.fromisoformat(sample["at"]).astimezone(timezone.utc).isoformat(),sample.get("entity")),value)
        return value
    corrected = [(datetime.fromisoformat(at),value) for (at,source),value in overrides.items()
                 if source==entity and value is not None and earliest <= datetime.fromisoformat(at) < cutoff]
    try:
        from .database import runtime_store_get
        _, payload = await async_database_job(hass, runtime_store_get, hass, f"verbrauchsmonitor_daily_{meter['id']}_{direction}")
        candidates = []
        samples = [(payload or {}).get(key) for key in ('last_valid_sample', 'prior_valid_sample')]
        try:
            from .database import archived_automatic_samples
            samples.extend(await async_database_job(hass, archived_automatic_samples, hass, meter['id'], direction, earliest, cutoff))
        except ImportError:
            # Diagnostic adapters for the pre-archive database only.
            pass
        for sample in samples:
            value = effective(sample, valid_sample(sample, meter, direction, cutoff, age))
            if value is not None:
                candidates.append((datetime.fromisoformat(sample['at']), value))
        if candidates:
            stamp, value = max(candidates, key=lambda row: row[0])
            if len({v for t, v in candidates if t == stamp}) > 1:
                return None
            if corrected and max(corrected,key=lambda row:row[0])[0] > stamp:
                stamp,value=max(corrected,key=lambda row:row[0])
                return (value,'Automatic journal',stamp.isoformat()) if with_timestamp else (value,'Automatic journal')
            return (value, 'SQLite', stamp.isoformat()) if with_timestamp else (value, 'SQLite')
    except (AttributeError, ImportError):
        # Legacy diagnostic adapters may not provide the archive API.
        pass
    except (OSError, ValueError, KeyError, sqlite3.Error):
        # A failed local read is not proof of missing history. Do not select
        # a possibly superseded value from another source.
        return None
    try:
        from homeassistant.components.recorder import get_instance, history
        result = await get_instance(hass).async_add_executor_job(history.get_significant_states, hass, earliest, cutoff,
                                                                [entity], None, False, False, False, False, False)
        observations = []
        for state in result.get(entity, []):
            sample = timestamped_sample(state, meter, direction)
            value = effective(sample, valid_sample(sample, meter, direction, cutoff, age))
            if value is not None:
                observations.append((datetime.fromisoformat(sample['at']), value))
        if observations:
            stamp, value = max(observations, key=lambda row: row[0])
            if len({v for t, v in observations if t == stamp}) > 1:
                return None
            if corrected and max(corrected,key=lambda row:row[0])[0] > stamp:
                stamp,value=max(corrected,key=lambda row:row[0])
                return (value,'Automatic journal',stamp.isoformat()) if with_timestamp else (value,'Automatic journal')
            return (value, 'Recorder', stamp.isoformat()) if with_timestamp else (value, 'Recorder')
    except (ImportError, AttributeError, OSError, RuntimeError, ValueError, TypeError):
        pass
    if corrected:
        stamp,value=max(corrected,key=lambda row:row[0])
        return (value,'Automatic journal',stamp.isoformat()) if with_timestamp else (value,'Automatic journal')
    if allow_current:
        state = hass.states.get(entity)
        sample = timestamped_sample(state, meter, direction)
        value = valid_sample(sample, meter, direction, cutoff, age)
        if value is None and allow_unchanged and sample and state:
            changed = getattr(state, 'last_changed', None)
            if isinstance(changed, datetime) and changed.tzinfo is not None:
                sample = {**sample, 'at': changed.isoformat()}
                value = valid_sample(sample, meter, direction, cutoff, age)
        value = effective(sample, value)
        if value is not None:
            return (value, 'Home Assistant', sample['at']) if with_timestamp else (value, 'Home Assistant')
    return None

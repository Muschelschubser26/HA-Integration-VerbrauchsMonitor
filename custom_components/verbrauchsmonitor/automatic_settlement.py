"""Bounded, durable, local settlement automation.

A finalized archive precedes any new billing baseline. Missing/ambiguous readings
never become estimates. A failed job is not retried indefinitely after restart.
"""
from datetime import date, datetime, time, timedelta
from decimal import InvalidOperation
import asyncio
import logging
import sqlite3

from .backup_gate import async_database_job
from functools import partial
from .const import DOMAIN
from .measurement_validation import parse_reading
from .meter_readings import historical_reading, timestamped_sample, valid_sample
from .pricing import tariff_intervals
from .settlement import settlement_periods, settlement_sources, apply_scheduled_tariff
from .settlement_report import calculate_settlement, settlement_reading_rows

_LOGGER = logging.getLogger(__name__)
PREFLIGHT_DAYS = (30, 7, 1)
RETRY_WINDOW = timedelta(minutes=30)
MAX_ATTEMPTS = 6
MAX_READING_AGE = timedelta(minutes=15)


def period_plan(contract, today):
    """Return the preflight period, if due, and the most recent ended period.

    Contract expiry may shorten the last billing period. It never creates a
    second period or a new baseline after the contract has ended.
    """
    expiry = date.fromisoformat(str(contract['contract_end'])[:10]) if contract.get('contract_end') else None
    if expiry and expiry < today:
        period = settlement_periods(contract, expiry).get('interim')
        return None, (period[0], min(period[1], expiry)) if period else None
    periods = settlement_periods(contract, today)
    current = periods.get('interim')
    if current and expiry:
        current = current[0], min(current[1], expiry)
    preflight = current if current and (current[1] - today).days in PREFLIGHT_DAYS else None
    return preflight, periods.get('annual')


def archived_period(data, contract_id, period):
    """Use exactly one immutable finalized annual archive, never an interim one."""
    start, end = (day.isoformat() for day in period)
    matches = [item for item in data.get('settlements', [])
               if str(item.get('contract_id')) == str(contract_id)
               and item.get('period_start') == start and item.get('period_end') == end
               and item.get('settlement_type') == 'annual' and item.get('status') == 'finalized']
    if len(matches) > 1:
        raise ValueError('multiple_finalized_archives')
    return matches[0] if matches else None


def opening_reading(snapshot, meter, direction):
    """Resolve an explicitly anchored reference reading, not a live meter value."""
    start, end = snapshot['period_start'], snapshot['period_end']
    contract = snapshot['contract_snapshot']
    marker = meter.get(f'{direction}_baseline_period_start') or str(contract.get('billing_period_start') or contract.get('billing_start') or contract.get('contract_start'))[:10]
    if marker == start:
        value = parse_reading(meter.get(f'previous_{direction}_reading'))
    else:
        history = [item for item in meter.get(f'{direction}_baseline_history', []) if item.get('period_start') == start]
        value = parse_reading(history[-1].get('value')) if history else None
    if value is None:
        raise ValueError('opening_reading_missing')
    # Every old-style meter change must be backed by a physical segment. The
    # shared engine then knows both old final and new initial readings.
    changes = [item for item in meter.get('meter_changes', []) if start <= str(item.get('date', ''))[:10] <= end and item.get(f'{direction}_reading') is not None]
    segments = [item for item in snapshot['physical_meter_periods_snapshot']
                if str(item.get('meter_id')) == str(meter['id']) and item.get('direction') == direction]
    if any(not any(str(segment.get('removed_at', ''))[:10] == str(change['date'])[:10] for segment in segments) for change in changes):
        raise ValueError('physical_history_missing')
    if str(meter.get('installed_at') or '')[:10] > start and not any(segment.get('removed_at') and str(segment['removed_at'])[:10] >= start for segment in segments):
        raise ValueError('physical_history_missing')
    return value


async def settlement_inputs(hass, snapshot, now, *, preflight=False):
    """Collect only provenance-checked inputs and run the common calculator.

    For a missing tariff boundary on a retired physical source the user must
    supply a manual reading. No interpolation or later reading is substituted.
    """
    start = date.fromisoformat(snapshot['period_start'])
    end = date.fromisoformat(snapshot['period_end'])
    intervals = tariff_intervals(snapshot['contract_snapshot'], snapshot['tariffs_snapshot'], start, end)
    rows = settlement_reading_rows(snapshot)
    if not rows or not intervals:
        raise ValueError('meter_assignment_missing')
    readings, provenance = [], []
    for meter_id, _, direction in rows:
        meter = next(item for item in snapshot['meters_snapshot'] if str(item['id']) == meter_id)
        if meter.get('meter_status', 'aktiv') != 'aktiv' or not meter.get(f'{direction}_entity') or not meter.get('meter_number'):
            raise ValueError('meter_assignment_missing')
        values = [opening_reading(snapshot, meter, direction)]
        sources = [{'value': str(values[0]), 'source': 'billing_baseline', 'date': start.isoformat()}]
        for _, stop, _ in intervals:
            cutoff = datetime.combine(stop, time.min, tzinfo=now.tzinfo)
            if preflight and stop > now.date():
                sample = timestamped_sample(hass.states.get(meter[f'{direction}_entity']), meter, direction)
                value = valid_sample(sample, meter, direction, now + timedelta(microseconds=1), MAX_READING_AGE)
                reading = (value, 'Home Assistant', sample['at']) if value is not None else None
            else:
                reading = await historical_reading(hass, meter, direction, cutoff, max_age=MAX_READING_AGE, with_timestamp=True)
            if reading is None:
                raise ValueError('boundary_reading_missing')
            value, source, stamp = reading
            values.append(value)
            sources.append({'value': str(value), 'source': source, 'observed_at': stamp, 'boundary': stop.isoformat()})
        readings.append(values)
        provenance.append({'meter_id': meter_id, 'direction': direction, 'readings': sources})
    result = await hass.async_add_executor_job(calculate_settlement, snapshot, readings)
    return result, provenance


def next_options(options, contract, archive, next_start):
    """Advance only identical, still assigned physical meters after archiving.

    Idempotent after a restart. No manual new-period reference is overwritten.
    """
    updated = dict(options)
    meters = [dict(item) for item in options.get('meters', [])]
    result = archive.get('result_snapshot') or {}
    lines = result.get('lines') or []
    if not lines:
        raise ValueError('archive_result_missing')
    if {(str(line['meter_id']), line['direction']) for line in lines} != {(mid, direction) for mid, _, direction in settlement_reading_rows(archive)}:
        raise ValueError('archive_result_missing')
    previous_start = archive['period_start']
    for line in lines:
        direction, meter_id = line['direction'], str(line['meter_id'])
        meter = next((item for item in meters if str(item.get('id')) == meter_id), None)
        source = next((item for item in archive['meters_snapshot'] if str(item.get('id')) == meter_id), None)
        if not meter or not source or meter.get('meter_status', 'aktiv') != 'aktiv':
            raise ValueError('assignment_changed')
        if (str(meter.get(f'{direction}_contract_id') or meter.get('contract_id')) != str(contract['id'])
                or meter.get('meter_number') != source.get('meter_number')
                or meter.get(f'{direction}_entity') != source.get(f'{direction}_entity')):
            raise ValueError('assignment_changed')
        marker = f'{direction}_baseline_period_start'
        if str(meter.get(marker) or '') >= next_start.isoformat():
            continue
        value = parse_reading(line['intervals'][-1].get('closing'))
        if value is None:
            raise ValueError('archive_result_missing')
        key = f'previous_{direction}_reading'
        src = f'{direction}_baseline_source'
        day = f'{direction}_baseline_updated_at'
        history_key = f'{direction}_baseline_history'
        old_marker = meter.get(marker) or str(contract.get('billing_period_start') or contract.get('billing_start') or contract.get('contract_start'))[:10]
        if old_marker != previous_start:
            raise ValueError('opening_reading_missing')
        history = list(meter.get(history_key, []))
        history.append({'value': str(meter.get(key)), 'source': meter.get(src, 'manual'), 'date': meter.get(day), 'period_start': previous_start})
        meter.update({key: str(value), marker: next_start.isoformat(), src: 'routine', day: next_start.isoformat(), history_key: history})
        current = settlement_periods(contract, next_start).get('interim')
        # Shared legacy period fields must not overwrite a different contract's
        # cutoff. Direction-specific markers take precedence in the backend.
        other = 'feed_in' if direction == 'consumption' else 'consumption'
        if not meter.get(f'{other}_entity') or str(meter.get(f'{other}_contract_id') or meter.get('contract_id')) == str(contract['id']):
            meter['billing_period_start'] = next_start.isoformat()
            meter['billing_period_end'] = current[1].isoformat()
    updated['meters'] = meters
    updated['contracts'] = [apply_scheduled_tariff(item, next_start) if str(item.get('id')) == str(contract['id']) else item for item in options.get('contracts', [])]
    return updated


_REASONS = {
    'opening_reading_missing': ('Abrechnungsanfangsstand fehlt oder ist nicht eindeutig.', 'Opening reading is missing or ambiguous.'),
    'boundary_reading_missing': ('Gültiger Stichtags- oder Tarifwechselstand fehlt.', 'A valid boundary or tariff-change reading is missing.'),
    'physical_history_missing': ('Die physischen Zählerabschnitte sind nicht vollständig.', 'Physical meter history is incomplete.'),
    'meter_assignment_missing': ('Zählerzuordnung oder Messquelle fehlt.', 'A meter assignment or measurement source is missing.'),
    'multiple_finalized_archives': ('Mehrere abgeschlossene Abrechnungen für denselben Zeitraum.', 'Multiple finalized settlements exist for this period.'),
    'archive_result_missing': ('Die archivierten Abrechnungsergebnisse sind unvollständig.', 'Archived settlement results are incomplete.'),
    'assignment_changed': ('Die Zähler- oder Vertragszuordnung wurde geändert.', 'The meter or contract assignment has changed.'),
    'retry_expired': ('Das Zeitfenster zur automatischen Prüfung ist abgelaufen.', 'The automatic retry window has expired.'),
    'invalid_data': ('Abrechnungsdaten sind unvollständig oder ungültig.', 'Settlement data is incomplete or invalid.'),
}


class AutomaticSettlement:
    """One scheduler per config entry; idle ticks do not read SQLite."""
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.last_day = None
        self.pending = False
        self.lock = asyncio.Lock()

    def _notify(self, contract, period, reason, *, preflight=False):
        from homeassistant.components import persistent_notification
        en = not str(self.hass.config.language).lower().startswith('de')
        text = _REASONS.get(reason, _REASONS['invalid_data'])[int(en)]
        title = 'VerbrauchsMonitor – ' + ('Automatic settlement' if en else 'Automatische Abrechnung')
        action = ('Check meter readings and contract data in the integration. Create the settlement manually and verify the next opening reading if automatic processing has stopped.' if en else 'Zählerstände und Vertragsdaten in der Integration prüfen. Bei gestoppter Automatik die Abrechnung manuell erstellen und den nächsten Anfangszählerstand prüfen.')
        status = ('Preflight' if en else 'Vorprüfung') if preflight else ('Automatic processing stopped' if en else 'Automatische Prüfung gestoppt')
        persistent_notification.async_create(self.hass, f'{contract.get("name") or contract["id"]}: {period[0].isoformat()} – {period[1].isoformat()}\n\n{status}: {text}\n\n{action}', title, self._key(contract, period))

    def _dismiss(self, contract, period):
        from homeassistant.components import persistent_notification
        persistent_notification.async_dismiss(self.hass, self._key(contract, period))

    def _key(self, contract, period):
        return f'{DOMAIN}_auto_{self.entry.entry_id}_{contract["id"]}_{period[1].isoformat()}'

    async def tick(self, now):
        """Check once per local date and only while a bounded retry is pending."""
        if self.lock.locked() or (self.last_day == now.date() and not self.pending):
            return
        async with self.lock:
            self.last_day = now.date()
            self.pending = False
            try:
                await self._check(now)
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, InvalidOperation):
                # Unexpected storage failures remain visible, without a tight retry loop.
                _LOGGER.exception('VerbrauchsMonitor: automatic settlement check failed')

    async def _check(self, now):
        from .database import load_data, runtime_store_get, runtime_store_put, create_settlement
        options = dict(self.entry.options)
        executor = partial(async_database_job, self.hass)
        data = None
        for contract in options.get('contracts', []):
            try:
                preflight, ended = period_plan(contract, now.date())
            except (ValueError, KeyError, TypeError, OverflowError):
                continue
            for period, checking in ((preflight, True), (ended, False)):
                if not period:
                    continue
                key = self._key(contract, period)
                cutoff = datetime.combine(period[1]+timedelta(days=1), time.min, tzinfo=now.tzinfo)
                # Do not scan ancient periods every day. At most one missed
                # previous period is checked on startup; finished baselines skip it.
                if not checking and now >= cutoff+RETRY_WINDOW:
                    linked = [m for m in options.get('meters', []) if m.get('meter_status','aktiv') == 'aktiv' and any(m.get(f'{d}_entity') and str(m.get(f'{d}_contract_id') or m.get('contract_id')) == str(contract['id']) and str(m.get(f'{d}_baseline_period_start') or contract.get('billing_period_start') or contract.get('contract_start'))[:10] == period[0].isoformat() for d in ('consumption','feed_in'))]
                    if not linked:
                        continue
                _, stored = await executor(runtime_store_get, self.hass, key)
                state = dict(stored or {})
                if state.get('status') in ('done','stopped'):
                    continue
                if checking and state.get('checked_on') == now.date().isoformat():
                    continue
                if not checking and state.get('last_attempt'):
                    last = datetime.fromisoformat(state['last_attempt'])
                    if now-last < timedelta(minutes=4) and now < cutoff+RETRY_WINDOW:
                        self.pending = True
                        continue
                try:
                    if data is None:
                        data = await executor(load_data, self.hass)
                    archive = archived_period(data, contract['id'], period) if not checking else None
                    if not checking and archive is None and (now >= cutoff+RETRY_WINDOW or state.get('attempts',0) >= MAX_ATTEMPTS):
                        raise ValueError('retry_expired')
                    if archive is None:
                        # Persist each attempt before any expensive or mutating action.
                        if not checking:
                            state.update(attempts=state.get('attempts',0)+1, last_attempt=now.isoformat())
                            await executor(runtime_store_put, self.hass, key, state)
                        snapshot = settlement_sources(contract, options, data, 'annual', period[0], now.date() if checking else period[1])
                        result, provenance = await settlement_inputs(self.hass, snapshot, now, preflight=checking)
                        if dict(self.entry.options) != options:
                            raise ValueError('assignment_changed')
                        if checking:
                            state.update(checked_on=now.date().isoformat(), preflight='ok')
                            await executor(runtime_store_put, self.hass, key, state)
                            self._dismiss(contract, period)
                            continue
                        # Re-read sources before the final immutable archive is committed.
                        latest = await executor(load_data, self.hass)
                        if settlement_sources(contract, options, latest, 'annual', *period) != snapshot:
                            raise ValueError('assignment_changed')
                        archive = await executor(create_settlement, self.hass, {**snapshot, 'status':'finalized', 'automatic':True, 'result_snapshot':result, 'reading_provenance':provenance}, options)
                        data = None
                    if dict(self.entry.options) != options:
                        raise ValueError('assignment_changed')
                    expiry = contract.get('contract_end')
                    if not expiry or str(expiry)[:10] > period[1].isoformat():
                        new_options = next_options(options, contract, archive, cutoff.date())
                        if new_options != options:
                            self.hass.config_entries.async_update_entry(self.entry, options=new_options)
                            options = new_options
                    state['status'] = 'done'
                    await executor(runtime_store_put, self.hass, key, state)
                    self._dismiss(contract, period)
                except (ValueError, KeyError, TypeError, InvalidOperation, OSError, sqlite3.Error) as err:
                    reason = str(err) if str(err) in _REASONS else 'invalid_data'
                    if checking:
                        state.update(checked_on=now.date().isoformat(), preflight='failed', reason=reason)
                        await executor(runtime_store_put, self.hass, key, state)
                        self._notify(contract, period, reason, preflight=True)
                    elif now >= cutoff+RETRY_WINDOW or state.get('attempts',0) >= MAX_ATTEMPTS or reason == 'retry_expired':
                        state.update(status='stopped', reason=reason)
                        await executor(runtime_store_put, self.hass, key, state)
                        self._notify(contract, period, reason)
                    else:
                        self.pending = True
                        state.update(reason=reason)
                        await executor(runtime_store_put, self.hass, key, state)

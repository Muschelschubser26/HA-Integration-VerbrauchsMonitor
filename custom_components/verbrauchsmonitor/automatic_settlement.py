"""Bounded, durable, local settlement automation.

A finalized archive precedes any verified new billing baseline. Calendar periods
advance independently. Missing readings remain pending; retries are bounded per
day, with a persistent notice and a fresh check after new evidence.
"""
from datetime import date, datetime, time, timedelta
from decimal import InvalidOperation
import asyncio
import logging
import json
from hashlib import sha256
import sqlite3

from .backup_gate import async_database_job
from functools import partial
from .const import DOMAIN
from .measurement_validation import parse_reading
from .meter_readings import historical_reading, timestamped_sample, valid_sample
from .pricing import tariff_intervals
from .settlement import settlement_periods, settlement_sources, apply_scheduled_tariff, historical_settlement_periods
from .settlement_report import calculate_settlement, settlement_reading_rows

_LOGGER = logging.getLogger(__name__)
PREFLIGHT_DAYS = (30, 7, 1)
RETRY_WINDOW = timedelta(minutes=30)
MAX_ATTEMPTS = 6
MAX_READING_AGE = timedelta(minutes=15)
# These states can be resolved by supplying or correcting the original evidence.
# Lifecycle conflicts still require an explicit manual correction.
RECOVERABLE_REASONS = frozenset({
    'opening_reading_missing', 'boundary_reading_missing', 'physical_history_missing',
    'meter_assignment_missing', 'assignment_changed', 'invalid_data', 'retry_expired',
})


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


def _baseline_anchor(contract):
    """Use the first billable day, including legacy billing_start records."""
    anchor = date.fromisoformat(str(contract.get('billing_period_start') or contract.get('billing_start') or contract.get('contract_start'))[:10])
    start = contract.get('contract_start')
    return max(anchor, date.fromisoformat(str(start)[:10])) if start else anchor


def _active_baseline_dates(contract, options):
    """Directional baseline dates for active, commissioned registers only."""
    anchor = _baseline_anchor(contract).isoformat()
    return {date.fromisoformat(str(m.get(f'{d}_baseline_period_start') or anchor)[:10])
            for m in options.get('meters', [])
            if m.get('meter_status', 'aktiv') == 'aktiv' and not m.get('exchange_prepared')
            for d in ('consumption', 'feed_in')
            if m.get(f'{d}_entity') and str(m.get(f'{d}_contract_id') or m.get('contract_id')) == str(contract['id'])}


def oldest_pending_period(contract, options, today):
    """Find the oldest ended period containing a still-active baseline.

    A dated assignment may begin inside a billing period rather than on its
    first day. Its unfinished period must not be skipped on a late restart.
    """
    ended = historical_settlement_periods(contract, today)
    if not ended:
        return None
    markers = _active_baseline_dates(contract, options)
    pending = [period for period in ended if any(period[0] <= marker <= period[1] for marker in markers)]
    return min(pending) if pending else ended[0]


def archived_period(data, contract_id, period):
    """Use exactly one immutable finalized annual archive, never an interim one."""
    start, end = (day.isoformat() for day in period)
    from .settlement_lifecycle import lifecycle_state, overlaps
    overlapping = [item for item in data.get('settlements', [])
                   if overlaps(item, contract_id, *period)]
    if any(item.get('annual_scope_snapshot') and lifecycle_state(item) != 'superseded' for item in overlapping):
        # A scoped archive is never proof of a complete contract closure.
        raise ValueError('multiple_finalized_archives')
    matches = [item for item in overlapping if lifecycle_state(item) == 'active']
    if len(matches) > 1 or any(item['period_start'] != start or item['period_end'] != end for item in matches):
        raise ValueError('multiple_finalized_archives')
    if any(lifecycle_state(item) in ('cancelled', 'reopened') for item in overlapping):
        raise ValueError('settlement_lifecycle_invalid')
    return matches[0] if matches else None



def baseline_archive(data, contract_id, period):
    """Resolve an annual baseline from one archive or a fully covered split.

    The synthetic proof is only used for anchor advancement, never stored as
    a new statement or exposed as an active archive. Every leaf must be an
    active descendant of the same original, with no gaps or overlaps.
    """
    from .settlement_lifecycle import lifecycle_state, overlaps, period_key, validate_history
    from copy import deepcopy
    scoped = [row for row in data.get('settlements', []) if overlaps(row, contract_id, *period)]
    if any(row.get('annual_scope_snapshot') and lifecycle_state(row) != 'superseded' for row in scoped):
        from .annual_selection import rollover_proof
        return rollover_proof(scoped, period)
    try:
        return archived_period(data, contract_id, period)
    except ValueError as err:
        if str(err) != 'multiple_finalized_archives':
            raise
    overlapping = [row for row in data.get('settlements', []) if overlaps(row, contract_id, *period)]
    if any(lifecycle_state(row) in ('cancelled', 'reopened') for row in overlapping):
        raise ValueError('settlement_lifecycle_invalid')
    active = [row for row in overlapping if lifecycle_state(row) == 'active']
    parents = [row for row in overlapping if period_key(row)[1:] == period
               and (row.get('lifecycle') or {}).get('replacement_ids')]
    if not parents or len(active) < 2:
        raise ValueError('multiple_finalized_archives')
    validate_history(overlapping)
    index = {str(row.get('id')): row for row in overlapping}
    if len(index) != len(overlapping):
        raise ValueError('multiple_finalized_archives')

    def leaves(row):
        state = lifecycle_state(row)
        if state == 'active':
            return [row]
        if state != 'superseded':
            raise ValueError('settlement_lifecycle_invalid')
        event = row['lifecycle']
        ids = event.get('replacement_ids') or [event.get('replacement_id')]
        return [leaf for ident in ids for leaf in leaves(index[ident])]

    candidates = []
    for parent in parents:
        descendants = sorted(leaves(parent), key=lambda row: row['period_start'])
        if {row['id'] for row in descendants} != {row['id'] for row in active}:
            continue
        cursor = period[0]
        for row in descendants:
            _, start, end = period_key(row)
            if start != cursor:
                raise ValueError('multiple_finalized_archives')
            cursor = end + timedelta(days=1)
        if cursor != period[1] + timedelta(days=1):
            raise ValueError('multiple_finalized_archives')
        candidates.append((parent, descendants))
    if len(candidates) != 1:
        raise ValueError('multiple_finalized_archives')
    parent, descendants = candidates[0]
    proof = deepcopy(parent)
    proof.pop('lifecycle', None)
    proof['split_archive_ids'] = [row['id'] for row in descendants]
    # The validated chain preserves the original outside boundaries. Preserve
    # the original period start, meter identity and opening marker for rollover.
    return proof


def opening_reading(snapshot, meter, direction):
    """Resolve an explicitly anchored reference reading, not a live meter value."""
    start, end = snapshot['period_start'], snapshot['period_end']
    contract = snapshot['contract_snapshot']
    marker = meter.get(f'{direction}_baseline_period_start') or _baseline_anchor(contract).isoformat()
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


async def _calculate_with_register_evidence(hass, snapshot, readings, provenance, now):
    """Use identical frozen register proof and reading provenance at preflight/close."""
    from .operational_epochs import freeze_archive_register_evidence
    from .register_epochs import PROOF
    frozen = await async_database_job(hass, partial(freeze_archive_register_evidence, as_of=now), hass, snapshot)
    if PROOF in frozen:
        frozen['reading_provenance'] = provenance
    result = await hass.async_add_executor_job(calculate_settlement, frozen, readings)
    if PROOF in frozen:
        snapshot.update(frozen)
    return result


async def settlement_inputs(hass, snapshot, now, *, preflight=False):
    """Collect only provenance-checked inputs and run the common calculator.

    For a missing tariff boundary on a retired physical source the user must
    supply a manual reading. No interpolation or later reading is substituted.
    """
    if "assignment_windows_snapshot" in snapshot:
        from .settlement_report import assignment_window_snapshots
        readings, provenance = [], []
        for window, child in zip(snapshot["assignment_windows_snapshot"], assignment_window_snapshots(snapshot), strict=True):
            meter = child["meters_snapshot"][0]
            direction = window["direction"]
            start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
            opening = parse_reading(window["opening"]) if "opening" in window else opening_reading(child, meter, direction)
            values = [opening]
            sources = [{"value": str(opening), "source": "assignment_boundary" if "opening" in window else "billing_baseline", "date": start.isoformat()}]
            intervals = tariff_intervals(child["contract_snapshot"], child["tariffs_snapshot"], start, end)
            for i, (_, stop, _) in enumerate(intervals):
                if i == len(intervals)-1 and "closing" in window:
                    value = parse_reading(window["closing"])
                    sources.append({"value": str(value), "source": "assignment_boundary", "boundary": stop.isoformat()})
                else:
                    cutoff = datetime.combine(stop, time.min, tzinfo=now.tzinfo)
                    if preflight and stop > now.date() and not window.get("assignment_end"):
                        sample = timestamped_sample(hass.states.get(meter.get(f"{direction}_entity")), meter, direction)
                        value = valid_sample(sample, meter, direction, now + timedelta(microseconds=1), MAX_READING_AGE)
                        reading = (value, "Home Assistant", sample["at"]) if value is not None else None
                    else:
                        reading = await historical_reading(hass, meter, direction, cutoff, max_age=MAX_READING_AGE, with_timestamp=True)
                    if reading is None:
                        raise ValueError("boundary_reading_missing")
                    value, source, stamp = reading
                    sources.append({"value": str(value), "source": source, "observed_at": stamp, "boundary": stop.isoformat()})
                values.append(value)
            readings.append(values)
            provenance.append({"meter_id": window["meter_id"], "direction": direction, "window_start": window["start"], "window_end": window["end"], "readings": sources})
        return await _calculate_with_register_evidence(hass, snapshot, readings, provenance, now), provenance
    start = date.fromisoformat(snapshot['period_start'])
    end = date.fromisoformat(snapshot['period_end'])
    intervals = tariff_intervals(snapshot['contract_snapshot'], snapshot['tariffs_snapshot'], start, end)
    rows = settlement_reading_rows(snapshot)
    if not rows or not intervals:
        raise ValueError('meter_assignment_missing')
    readings, provenance = [], []
    for meter_id, _, direction in rows:
        meter = next(item for item in snapshot['meters_snapshot'] if str(item['id']) == meter_id)
        if meter.get('meter_status', 'aktiv') != 'aktiv' or not meter.get(f'{direction}_entity'):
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
    result = await _calculate_with_register_evidence(hass, snapshot, readings, provenance, now)
    return result, provenance


def next_options(options, contract, archive, next_start):
    """Advance only identical, still assigned physical meters after archiving.

    Idempotent after a restart. No manual new-period reference is overwritten.
    """
    from .settlement_lifecycle import lifecycle_state
    if lifecycle_state(archive) != 'active':
        raise ValueError('settlement_lifecycle_invalid')
    updated = dict(options)
    meters = [dict(item) for item in options.get('meters', [])]
    result = archive.get('result_snapshot') or {}
    lines = result.get('lines') or []
    if not lines:
        if archive.get('partial_annual_archive_ids') and not archive.get('partial_annual_complete') and archive.get('annual_scope_snapshot', {}).get('version') == 2:
            return options
        raise ValueError('archive_result_missing')
    if {(str(line['meter_id']), line['direction']) for line in lines} != {(mid, direction) for mid, _, direction in settlement_reading_rows(archive)}:
        raise ValueError('archive_result_missing')
    previous_start = archive['period_start']
    for line in lines:
        direction, meter_id = line['direction'], str(line['meter_id'])
        meter = next((item for item in meters if str(item.get('id')) == meter_id), None)
        source = next((item for item in archive['meters_snapshot'] if str(item.get('id')) == meter_id), None)
        windows = [w for w in archive.get("assignment_windows_snapshot", [])
                   if str(w["meter_id"]) == meter_id and w["direction"] == direction]
        if windows and windows[-1].get("assignment_end") and windows[-1]["assignment_end"] <= next_start.isoformat():
            # The archived contract has no authority over the successor's baseline.
            continue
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
        old_marker = meter.get(marker) or _baseline_anchor(contract).isoformat()
        expected_marker = max(previous_start, windows[-1]['assignment_start']) if windows and windows[-1].get('dated') else previous_start
        if old_marker != expected_marker:
            raise ValueError('opening_reading_missing')
        history = list(meter.get(history_key, []))
        history.append({'value': str(meter.get(key)), 'source': meter.get(src, 'manual'), 'date': meter.get(day), 'period_start': old_marker})
        meter.update({key: str(value), marker: next_start.isoformat(), src: 'routine', day: next_start.isoformat(), history_key: history})
        current = settlement_periods(contract, next_start).get('interim')
        # Shared legacy period fields must not overwrite a different contract's
        # cutoff. Direction-specific markers take precedence in the backend.
        other = 'feed_in' if direction == 'consumption' else 'consumption'
        if not meter.get(f'{other}_entity') or str(meter.get(f'{other}_contract_id') or meter.get('contract_id')) == str(contract['id']):
            meter['billing_period_start'] = next_start.isoformat()
            meter['billing_period_end'] = current[1].isoformat()
    updated['meters'] = meters
    if not archive.get('annual_scope_snapshot') or archive.get('partial_annual_complete'):
        updated['contracts'] = [apply_scheduled_tariff(item, next_start) if str(item.get('id')) == str(contract['id']) else item for item in options.get('contracts', [])]
    return updated


_REASONS = {
    'opening_reading_missing': ('Abrechnungsanfangsstand fehlt oder ist nicht eindeutig.', 'Opening reading is missing or ambiguous.'),
    'boundary_reading_missing': ('Gültiger Stichtags- oder Tarifwechselstand fehlt.', 'A valid boundary or tariff-change reading is missing.'),
    'physical_history_missing': ('Die physischen Zählerabschnitte sind nicht vollständig.', 'Physical meter history is incomplete.'),
    'meter_assignment_missing': ('Zählerzuordnung oder Messquelle fehlt.', 'A meter assignment or measurement source is missing.'),
    'settlement_lifecycle_invalid': ('Dieser Zeitraum wurde storniert oder wieder geöffnet; erstelle die Korrektur manuell.', 'This period was cancelled or reopened; create the replacement manually.'),
    'multiple_finalized_archives': ('Mehrere abgeschlossene Abrechnungen für denselben Zeitraum.', 'Multiple finalized settlements exist for this period.'),
    'archive_result_missing': ('Die archivierten Abrechnungsergebnisse sind unvollständig.', 'Archived settlement results are incomplete.'),
    'assignment_changed': ('Die Zähler- oder Vertragszuordnung wurde geändert.', 'The meter or contract assignment has changed.'),
    'partial_annual_pending': ('Nur die ausgewählten Zähler wurden abgeschlossen. Die übrigen Zähler bleiben offen.', 'Only the selected meters were closed. The remaining meters stay open.'),
    'capture_recovery_pending': ('Messwerte werden noch wiederhergestellt. Die automatische Abrechnung wird anschließend erneut geprüft.', 'Readings are still being recovered. The automatic settlement will be checked again afterwards.'),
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
        self.evidence_changed = False
        self.notices = {}

    def _notify(self, contract, period, reason, *, preflight=False):
        from homeassistant.components import persistent_notification
        en = str(getattr(self.hass.config, 'language', 'de') or 'de').lower().startswith('en')
        text = _REASONS.get(reason, _REASONS['invalid_data'])[int(en)]
        title = 'VerbrauchsMonitor – ' + ('Automatic settlement' if en else 'Automatische Abrechnung')
        action = ('Check meter readings and contract data in the integration. Enter missing readings at the exact billing boundary. The check resumes automatically.' if en else 'Prüfe die Zählerstände und Vertragsdaten in der Integration. Trage fehlende Zählerstände zum exakten Abrechnungsstichtag nach. Die Prüfung wird automatisch fortgesetzt.')
        status = ('Preflight – action required' if en else 'Vorprüfung – Handlungsbedarf') if preflight else ('Settlement pending' if en else 'Abschluss ausstehend')
        if reason in ('settlement_lifecycle_invalid', 'multiple_finalized_archives', 'partial_annual_pending', 'archive_result_missing'):
            action = ('Check and correct the settlement in the integration.' if en else 'Prüfe und korrigiere die Abrechnung in der Integration.')
        if reason == 'capture_recovery_pending':
            status = 'Waiting for recovered readings' if en else 'Warten auf nachgeholte Messwerte'
            action = ('The check resumes automatically when recovery completes. Check the source or database if the wait persists.' if en else 'Die Prüfung wird nach Abschluss der Wiederherstellung automatisch fortgesetzt. Bei anhaltender Wartezeit prüfe die Messquelle oder Datenbank.')
        start, end = (d.strftime('%Y-%m-%d' if en else '%d.%m.%Y') for d in period)
        boundary = (period[1] + timedelta(days=1)).strftime('%Y-%m-%d' if en else '%d.%m.%Y')
        boundary_label = 'Billing boundary' if en else 'Abrechnungsstichtag'
        persistent_notification.async_create(self.hass, f'{contract.get("name") or contract["id"]}: {start} – {end}\n\n{status}: {text}\n\n{boundary_label}: {boundary}, 00:00\n\n{action}', title, self._key(contract, period))

    def _notice_once(self, contract, period, reason, now, *, preflight=False):
        """Refresh one stable HA notification per reason/day, not each fast retry."""
        key = self._key(contract, period)
        marker = (now.date(), reason, preflight)
        if self.notices.get(key) != marker:
            self._notify(contract, period, reason, preflight=preflight)
            self.notices[key] = marker

    def request_retry(self, _event=None):
        """A durable reading correction requests the next normal five-minute tick."""
        self.evidence_changed = True
        self.pending = True

    def _dismiss(self, contract, period):
        from homeassistant.components import persistent_notification
        persistent_notification.async_dismiss(self.hass, self._key(contract, period))
        self.notices.pop(self._key(contract, period), None)

    def _key(self, contract, period):
        return f'{DOMAIN}_auto_{self.entry.entry_id}_{contract["id"]}_{period[1].isoformat()}'

    async def tick(self, now):
        """Daily check, bounded midnight retries and correction-triggered checks."""
        if self.lock.locked() or (self.last_day == now.date() and not self.pending):
            return
        async with self.lock:
            self.last_day = now.date()
            self.pending = False
            try:
                force = self.evidence_changed
                self.evidence_changed = False
                await self._check(now, force=force)
            except (OSError, sqlite3.Error):
                # A DB outage may precede the durable deferred marker. Retry
                # at the normal five-minute cadence, not only tomorrow.
                self.pending = True
                _LOGGER.exception('VerbrauchsMonitor: automatic settlement storage unavailable')
            except (ValueError, TypeError, KeyError, InvalidOperation):
                _LOGGER.exception('VerbrauchsMonitor: automatic settlement check failed')

    async def _check(self, now, *, force=False):
        from .database import load_data, runtime_store_get, runtime_store_put, create_settlement
        from . import settlement_capture as capture
        options = dict(self.entry.options)
        executor = partial(async_database_job, self.hass)
        data = None
        for contract in options.get('contracts', []):
            try:
                preflight, ended = period_plan(contract, now.date())
                ended = oldest_pending_period(contract, options, now.date()) if ended else None
            except (ValueError, KeyError, TypeError, OverflowError):
                continue
            for period, checking in ((preflight, True), (ended, False)):
                if not period:
                    continue
                key = self._key(contract, period)
                cutoff = datetime.combine(period[1]+timedelta(days=1), time.min, tzinfo=now.tzinfo)
                # A late restart must also recover a dated assignment that
                # started inside the period. Do not retry finished baselines.
                if not checking and now >= cutoff+RETRY_WINDOW:
                    if not any(period[0] <= marker <= period[1]
                               for marker in _active_baseline_dates(contract, options)):
                        continue
                _, stored = await executor(runtime_store_get, self.hass, key)
                state = dict(stored or {})
                status = state.get('status')
                if status in ('done', 'stopped'):
                    # HA persists config-entry options asynchronously. SQLite's
                    # done marker can survive a crash while HA's baseline does
                    # not. Reconcile only a finalized archive; never reacquire
                    # measurements or create a second archive on this path.
                    if checking:
                        continue
                    if status == 'done':
                        expiry = contract.get('contract_end')
                        if (expiry and str(expiry)[:10] <= period[1].isoformat()) or not any(
                            period[0] <= marker <= period[1]
                            for marker in _active_baseline_dates(contract, options)
                        ):
                            continue
                    if data is None:
                        data = await executor(load_data, self.hass)
                    try:
                        recovered = baseline_archive(data, contract['id'], period)
                    except (ValueError, KeyError, TypeError, InvalidOperation):
                        continue
                    if recovered is None:
                        if status != 'stopped' or state.get('reason') not in RECOVERABLE_REASONS:
                            continue
                        # Upgrade an old stopped missing-data job to the new
                        # retry policy without modifying readings or archives.
                        status = 'pending'
                        state.update(status=status, attempts=0)
                        state.pop('last_attempt', None)
                        await executor(runtime_store_put, self.hass, key, state)
                    else:
                        proof = recovered.get('partial_annual_archive_ids') or recovered.get('split_archive_ids') or [recovered.get('id')]
                        # A previously rejected archive may become usable after a
                        # corrected assignment or tariff. Recheck only when its
                        # proof or relevant configuration has changed.
                        context = sha256(json.dumps(options, sort_keys=True, default=str).encode()).hexdigest()
                        if (status == 'stopped' and state.get('recovered_archives') == proof
                                and state.get('recovery_context') == context):
                            continue
                        # Persist proof and context only with the final outcome.
                        # A crash before rollover must leave the retry available.
                        state.update(recovered_archives=proof, recovery_context=context)
                retry_requested = force or (status == 'pending' and state.get('pending_context') is not None
                    and state['pending_context'] != sha256(json.dumps(options, sort_keys=True, default=str).encode()).hexdigest())
                if checking and state.get('checked_on') == now.date().isoformat() and not retry_requested:
                    if state.get('preflight') == 'failed':
                        self._notice_once(contract, period, state.get('reason', 'invalid_data'), now, preflight=True)
                    continue
                if not checking and state.get('last_attempt') and not state.get('capture_deferred'):
                    last = datetime.fromisoformat(state['last_attempt'])
                    if (not retry_requested and status == 'pending' and last.date() == now.date()
                            and (now >= cutoff+RETRY_WINDOW or state.get('attempts', 0) >= MAX_ATTEMPTS)):
                        self._notice_once(contract, period, state.get('reason', 'invalid_data'), now)
                        continue
                    if not retry_requested and now-last < timedelta(minutes=4) and now < cutoff+RETRY_WINDOW:
                        self.pending = True
                        continue
                attempt_before = {key: state[key] for key in ('attempts', 'last_attempt') if key in state}
                coordinated = capture.entry_runtime(self.hass, self.entry) is not None
                archive = None
                try:
                    # Validate carry-forward even when no explicit price change
                    # was scheduled. An invalid next tariff is a preflight error.
                    from .pricing import effective_next_prices
                    if not contract.get('contract_end') or str(contract['contract_end'])[:10] > period[1].isoformat():
                        effective_next_prices(contract)
                    if data is None:
                        data = await executor(load_data, self.hass)
                    archive = baseline_archive(data, contract['id'], period) if not checking else None
                    if archive is None and status in ('done', 'stopped'):
                        continue
                    if archive is None:
                        snapshot = settlement_sources(contract, options, data, 'annual', period[0], now.date() if checking else period[1])
                        pairs = capture.capture_pairs(snapshot)
                        coordinated = await capture.prepare(self.hass, self.entry, pairs, period, now)
                        # After the fast midnight window: one attempt per day
                        # or immediately on a durable correction, no expiry.
                        if not checking and (retry_requested or now >= cutoff+RETRY_WINDOW):
                            state['attempts'] = 0
                        guard = None
                        if coordinated and not checking:
                            guard = await executor(capture.create_boundary_guard, self.hass, snapshot, period, now, MAX_READING_AGE)
                        # A recovery-related wait is not a failed accounting attempt.
                        # Grant a fresh attempt even after the ordinary midnight window.
                        if not checking:
                            if state.pop('capture_deferred', False):
                                state['attempts'] = 0
                            state.update(attempts=state.get('attempts',0)+1, last_attempt=now.isoformat())
                            await executor(runtime_store_put, self.hass, key, state)
                        result, provenance = await settlement_inputs(self.hass, snapshot, now, preflight=checking)
                        if coordinated:
                            capture.ensure_ready(self.hass, self.entry, pairs, period, now)
                        if dict(self.entry.options) != options:
                            raise ValueError('assignment_changed')
                        if checking:
                            state.pop('capture_deferred', None)
                            state.update(checked_on=now.date().isoformat(), preflight='ok')
                            await executor(runtime_store_put, self.hass, key, state)
                            self._dismiss(contract, period)
                            continue
                        # Re-read sources before the final immutable archive is committed.
                        latest = await executor(load_data, self.hass)
                        if any(snapshot.get(k) != v for k, v in settlement_sources(contract, options, latest, 'annual', *period).items()):
                            raise ValueError('assignment_changed')
                        if coordinated:
                            capture.ensure_ready(self.hass, self.entry, pairs, period, now)
                        operation = partial(create_settlement, capture_guard=guard) if guard is not None else create_settlement
                        archive = await executor(operation, self.hass, {**snapshot, 'status':'finalized', 'automatic':True, 'result_snapshot':result, 'reading_provenance':provenance}, options)
                        data = None
                    if dict(self.entry.options) != options:
                        raise ValueError('assignment_changed')
                    latest = await executor(load_data, self.hass)
                    if dict(self.entry.options) != options or baseline_archive(latest, contract['id'], period) != archive:
                        raise ValueError('assignment_changed')
                    expiry = contract.get('contract_end')
                    if not expiry or str(expiry)[:10] > period[1].isoformat():
                        new_options = next_options(options, contract, archive, cutoff.date())
                        if new_options != options:
                            self.hass.config_entries.async_update_entry(self.entry, options=new_options)
                            options = new_options
                            following = oldest_pending_period(contract, options, now.date())
                            if following and following[0] > period[0]:
                                self.pending = True
                    if archive.get('partial_annual_archive_ids') and not archive['partial_annual_complete']:
                        state.update(status='stopped', reason='partial_annual_pending',
                                     recovered_archives=archive['partial_annual_archive_ids'])
                        await executor(runtime_store_put, self.hass, key, state)
                        self._notify(contract, period, 'partial_annual_pending')
                        continue
                    state.pop('capture_deferred', None)
                    state['status'] = 'done'
                    state.pop('reason', None)
                    state.pop('pending_context', None)
                    await executor(runtime_store_put, self.hass, key, state)
                    self._dismiss(contract, period)
                except (ValueError, KeyError, TypeError, InvalidOperation, OSError, sqlite3.Error) as err:
                    reason = str(err) if str(err) in _REASONS else 'invalid_data'
                    if coordinated and isinstance(err, (OSError, sqlite3.Error)):
                        # A temporary storage outage is not an invalid financial
                        # input. A successful archive commit is still reconciled
                        # idempotently on the next check.
                        reason = capture.WAIT
                    if reason == capture.WAIT:
                        # Keep this durable across restart. Neither mark the
                        # preflight complete nor stop at the retry deadline.
                        first_wait = not state.get('capture_deferred')
                        for name in ('attempts', 'last_attempt'):
                            state.pop(name, None)
                        state.update(attempt_before, capture_deferred=True, reason=reason)
                        self.pending = True
                        await executor(runtime_store_put, self.hass, key, state)
                        if first_wait:
                            _LOGGER.warning('VerbrauchsMonitor: Abrechnung wartet auf Messwertwiederherstellung (Vertrag=%s, Zeitraum=%s–%s)', contract.get('id'), period[0], period[1])
                            self._notice_once(contract, period, reason, now, preflight=checking)
                        continue
                    _LOGGER.warning('VerbrauchsMonitor: automatische Abrechnung fehlgeschlagen (Vertrag=%s, Zeitraum=%s–%s): %s', contract.get('id'), period[0], period[1], err)
                    if checking:
                        state.update(checked_on=now.date().isoformat(), preflight='failed', reason=reason)
                        await executor(runtime_store_put, self.hass, key, state)
                        self._notice_once(contract, period, reason, now, preflight=True)
                    else:
                        recoverable = reason in RECOVERABLE_REASONS and archive is None
                        state.update(status='pending' if recoverable else 'stopped', reason=reason,
                                     last_attempt=now.isoformat(), pending_context=sha256(json.dumps(options, sort_keys=True, default=str).encode()).hexdigest())
                        await executor(runtime_store_put, self.hass, key, state)
                        # First failure is visible immediately. The same ID is
                        # updated, never multiplied by repeated attempts.
                        self._notice_once(contract, period, reason, now)
                        if recoverable and now < cutoff+RETRY_WINDOW and state.get('attempts', 0) < MAX_ATTEMPTS:
                            self.pending = True

"""Raw discontinuity observations and exact, evidence-backed operational energy.

A lower automatic reading is recorded as a pair of raw observations, not
classified as a reset or rollover. Only confirmed documentary events can
bridge a discontinuity. Neither the physical register value nor its original
journal is replaced with an adjusted fictitious meter state.
"""
from datetime import timedelta, timezone
from decimal import Decimal
from hashlib import sha256

from .register_epochs import _event, check_raw_samples, reading, require, stamp

RAW_ACTION = 'register_raw_observation'


def raw_record(event, installed, recorded):
    """Validate a raw, physically attributed automatic observation for replay."""
    require(set(event) == {'id', 'action', 'recorded_at', 'measured_at', 'value', 'source_entity'}
            and isinstance(event['source_entity'], str) and bool(event['source_entity']))
    measured = stamp(event['measured_at'])
    require(installed <= measured <= recorded)
    return dict(id=event['id'], measured_at=measured.isoformat(), value=format(reading(event['value']), 'f'),
                source='automatic', source_entity=event['source_entity'], deleted=False, corrections=[])


def effective_raw_rows(ordinary, raw):
    """Use explicit correction/deletion decisions, but retain captured originals.

    An uncorrected ordinary observation cannot silently mask conflicting raw
    evidence. Two contradictory raw observations remain contradictory.
    """
    rows = list(ordinary)
    decisions = {r['measured_at'] for r in rows if r.get('deleted') or r.get('corrections')}
    return rows + [r for r in raw if r['measured_at'] not in decisions]


def observation_rows(view):
    """Effective physical raw readings, independent of the legacy monotone view."""
    return effective_raw_rows(view['all_readings'], view.get('register_raw_observations', []))


def has_epoch_history(view):
    """An epoch remains relevant after a proof was retracted if raw drops remain."""
    return bool(view.get('register_raw_observations') or view.get('register_epoch_evidence'))


def _samples(view, first, last, opening, closing):
    """Collect actual endpoints and observations; conflicting samples fail closed."""
    samples = {}
    def add(at, value):
        at, value = stamp(at), reading(value)
        if first <= at <= last:
            require(at not in samples or samples[at] == value)
            samples[at] = value
    for row in observation_rows(view):
        if not row.get('deleted'):
            add(row['measured_at'], row['value'])
    for row in view.get('register_epoch_evidence', []):
        window = row['window']
        if stamp(window['start_at']) > last or stamp(window['end_at']) < first:
            continue
        require(not row['conflict'])
        add(window['start_at'], window['opening'])
        add(window['end_at'], window['closing'])
        for observation in window['observations']:
            add(observation['observed_at'], observation['value'])
    if opening is not None:
        add(first, opening)
    if closing is not None:
        add(last, closing)
    require(first in samples and last in samples)
    return sorted(samples.items())


def operative_energy(journal, start, end, *, opening=None, closing=None):
    """Exact energy across one physical register, including proven epochs.

    Endpoints may be actual already-validated external observations (e.g. live
    state and an exact period baseline) or exact local documentary/journal
    samples. No interpolation. A partially intersected multi-wrap interval is
    unresolved. Unexplained decreases remain unresolved even if the counter
    subsequently exceeds its old value. Return None rather than guessed kWh.
    """
    from .measurement_history import validate_journal
    view = validate_journal(journal)
    try:
        first, last = stamp(start), stamp(end)
        require(stamp(journal['installed_at']) <= first <= last)
        samples = _samples(view, first, last, opening, closing)
        start_value, end_value = samples[0][1], samples[-1][1]
        if first == last:
            return Decimal(0)
        segment = dict(id='journal', meter_id=journal['meter_id'], direction=journal['direction'],
                       installed_at=journal['installed_at'])
        identity = dict(segment_id='journal', installation_id='journal',
                        meter_id=journal['meter_id'], direction=journal['direction'])
        selected = []
        moduli = set()
        for row in view.get('register_epoch_evidence', []):
            for raw in row['window']['events']:
                left, right = stamp(raw['start_at']), stamp(raw['end_at'])
                if right < first or left > last:
                    continue
                require(not row['conflict'])
                entry = _event(segment, {**raw, **identity}, timezone.utc)
                _, _, _, before, after, _ = entry
                # At an instantaneous reset, the measured side of the event
                # establishes whether the requested span includes it.
                if left == right == first and start_value == after:
                    continue
                if left == right == last and end_value == before:
                    continue
                if right == first and left < right:
                    require(start_value == after)
                    continue
                if left == last and left < right:
                    require(end_value == before)
                    continue
                require(first <= left <= right <= last)
                if left == first:
                    require(start_value == before)
                if right == last:
                    require(end_value == after)
                if raw['kind'] == 'rollover':
                    moduli.add(reading(raw['modulus']))
                selected.append(entry)
        selected.sort(key=lambda e: e[1])
        require(len(moduli) <= 1 and all(a[2] < b[1] for a,b in zip(selected,selected[1:])))
        modulus = next(iter(moduli), None)
        check_raw_samples(samples, start_value, end_value, selected, modulus)
        total = end_value - start_value + sum((entry[5] for entry in selected), Decimal(0))
        require(total >= 0)
        return total
    except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError):
        return None


def automatic_drop_events(meter, direction, previous, current, now):
    """Produce stable raw capture events only for a proven same-source decrease.

    No guessed installation or cross-source transition may become a reset.
    The timestamps are those of the source observations, not HA publication
    or integration processing time. No maximum historical age is imposed.
    """
    from .automatic_readings import installation_start
    from .acquisition_switch import source_view_at
    from .manual_source import installation_identity, manual_direction
    from .meter_readings import valid_sample
    if not previous or not current or manual_direction(meter,direction):
        return []
    try:
        first, last, now = stamp(previous['at']), stamp(current['at']), stamp(now)
        require(first < last <= now)
        values = []
        for row, at in ((previous, first), (current,last)):
            view = source_view_at(meter, direction, at)
            require(not manual_direction(view,direction)
                    and view.get(f'{direction}_entity') == meter.get(f'{direction}_entity')
                    and row.get('entity') == meter.get(f'{direction}_entity'))
            lower = installation_start(view,direction,now)
            require(lower is not None and lower <= at)
            value = valid_sample(row,view,direction,now + timedelta(microseconds=1),now-at+timedelta(seconds=1))
            require(value is not None)
            values.append(reading(value))
        require(values[0] > values[1])
        result=[]
        for row, at, value in zip((previous,current),(first,last),values,strict=True):
            text = format(value.normalize(), 'f')
            token = f"{meter['id']}/{direction}/{installation_identity(meter,direction)}/{row['entity']}/{at.isoformat()}/{text}"
            result.append(dict(id='epoch-raw-'+sha256(token.encode()).hexdigest(), action=RAW_ACTION,
                               recorded_at=now.isoformat(), measured_at=at.isoformat(), value=text,
                               source_entity=row['entity']))
        return result
    except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError):
        return []

# Runtime notifications are internal, local and direction/installation scoped.
EVIDENCE_CHANGED = 'verbrauchsmonitor_register_epoch_evidence_changed'
RUNTIME_CHANGED = 'verbrauchsmonitor_register_epoch_runtime_changed'


class RegisterEpochRuntime:
    """One acquisition owner for all consumers of a physical meter direction.

    Preserve original observations independently of the epoch journal.
    Raw samples and drop pairs queue while HA's backup gate is closed.
    Read/replay and writes execute off the event loop; no extra sensor or
    polling interval is created. Ambiguous pairs remain blocked, not resolved.
    """
    def __init__(self, hass, meter, direction, previous=None):
        self.hass = hass
        self.meter = meter
        self.direction = direction
        self.last = previous if isinstance(previous, dict) else None
        self.journal = None
        self.view = None
        self.retired = []
        self.ready = False
        self.failed = False
        self.pending = []
        self.raw_pending = []
        self.capture_task = None
        self._capture_replay_requested = False
        self._capture_error = None
        self.task = None
        self.closed = False
        self.started = False
        self.generation = 0
        self._refresh_requested = True

    @property
    def special(self):
        return not self.ready or self.failed or bool(self.pending) or bool(
            self.view and has_epoch_history(self.view)) or bool(self.retired)

    def matches(self, event):
        return (event.data.get('meter_id') == str(self.meter['id']) and
                event.data.get('direction') == self.direction)

    def observe(self, state):
        """Capture actual observations; classify only proven decreases separately."""
        from .meter_readings import timestamped_sample
        if self.closed:
            return
        sample = timestamped_sample(state, self.meter, self.direction)
        if sample is None:
            return
        previous = self.last
        if sample != previous:
            self.raw_pending.append(sample)
            if getattr(self, '_vm_entry_owned', False):
                self._capture_replay_requested = True
                if self.started:
                    self._ensure_capture_task()
            if self.failed:
                self._refresh_requested = True
            if self.started and (self.task is None or self.task.done()):
                self.task = self.hass.async_create_task(self.async_refresh())
        if previous is not None:
            try:
                if stamp(sample['at']) <= stamp(previous['at']):
                    return
                same_installation = all(sample.get(k) == previous.get(k) for k in ('meter_id','meter_number','entity','installed_at','direction'))
                if same_installation and reading(sample['value']) < reading(previous['value']):
                    self.pending.append((previous, sample))
                    self.generation += 1
                    self.ready = False
                    self._refresh_requested = True
                    self.request_refresh()
            except (ValueError, KeyError, TypeError, ArithmeticError):
                self.failed = True
        self.last = sample

    def _ensure_capture_task(self):
        """Only this worker removes acknowledged raw rows from the RAM queue."""
        if self.raw_pending and (self.capture_task is None or self.capture_task.done()):
            self.capture_task = self.hass.async_create_task(self._stage_pending())
        return self.capture_task

    async def _stage_pending(self):
        """Durable staging must not wait for the primary database transaction."""
        from .capture_spool import stage
        from .backup_gate import async_database_job
        import logging
        try:
            while self.raw_pending:
                batch = list(self.raw_pending)
                await async_database_job(self.hass, stage, self.hass,
                    str(self.meter['id']), self.direction, batch)
                del self.raw_pending[:len(batch)]
            self._capture_error = None
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as err:
            if self._capture_error != str(err):
                logging.getLogger(__name__).warning('VerbrauchsMonitor: durable capture pending (%s/%s): %s',
                                                    self.meter['id'], self.direction, err)
            self._capture_error = str(err)

    def request_refresh(self, event=None):
        if self.closed or (event is not None and not self.matches(event)):
            return
        self._refresh_requested = True
        if event is not None:
            self.ready = False
            self.generation += 1
        if self.started and (self.task is None or self.task.done()):
            self.task = self.hass.async_create_task(self.async_refresh())

    async def async_start(self):
        """Admit journal replay only after the core startup gate opens."""
        import asyncio
        if self.closed:
            return
        self.started = True
        self.task = asyncio.current_task()
        await self.async_refresh()

    def _load(self):
        """Read current and attributable retired proofs using one DB worker."""
        from .manual_source import read_journal, retired_journal_meter
        from .measurement_history import validate_journal
        current = read_journal(self.hass, self.meter, self.direction)
        view = validate_journal(current) if current else None
        retired = []
        for segment in self.meter.get('vm_physical_meter_periods', []):
            if segment.get('direction') != self.direction or not segment.get('removed_at'):
                continue
            context = retired_journal_meter(segment)
            if context is None:
                continue
            journal = read_journal(self.hass, context, self.direction)
            if journal and has_epoch_history(validate_journal(journal)):
                retired.append((segment, journal))
        return current, view, retired

    async def async_refresh(self):
        """Drain one ordered capture queue and refresh the authoritative view."""
        from .backup_gate import async_database_job
        from homeassistant.util import dt as dt_util
        import logging
        import sqlite3
        changed = False
        try:
            while self._refresh_requested or self.pending or self.raw_pending or self._capture_replay_requested:
                if getattr(self, '_vm_entry_owned', False):
                    import asyncio
                    from .capture_spool import async_replay
                    task = self._ensure_capture_task()
                    if task is not None:
                        await asyncio.shield(task)
                    if self.raw_pending:
                        raise OSError(self._capture_error or 'Durable capture not yet acknowledged')
                    self._capture_replay_requested = False
                    await async_replay(self.hass)
                elif self.raw_pending:
                    from .database import record_automatic_samples
                    batch = list(self.raw_pending)
                    await async_database_job(self.hass, record_automatic_samples,
                        self.hass, str(self.meter['id']), self.direction, batch)
                    del self.raw_pending[:len(batch)]
                if not self._refresh_requested and not self.pending:
                    continue
                changed = True
                self._refresh_requested = False
                while self.pending:
                    from .database import record_automatic_register_drop
                    left, right = self.pending[0]
                    result = await async_database_job(self.hass, record_automatic_register_drop,
                        self.hass, self.meter, self.direction, left, right, dt_util.now())
                    if result is None:
                        # Keep the pair for explicit physical attribution. Do
                        # not silently accept the new value as a reset.
                        raise ValueError('Unverified raw register decrease')
                    self.pending.pop(0)
                self.journal, self.view, self.retired = await async_database_job(self.hass, self._load)
                self.ready = not self.pending
                self.failed = False
                self._last_capture_warning = None
        except (ValueError, KeyError, TypeError, ArithmeticError, OSError, sqlite3.Error) as err:
            changed = True
            self.failed = True
            self.ready = False
            if getattr(self, '_last_capture_warning', None) != str(err):
                logging.getLogger(__name__).warning('VerbrauchsMonitor: register evidence unavailable (%s/%s): %s',
                                                    self.meter['id'], self.direction, err)
            self._last_capture_warning = str(err)
        finally:
            self.task = None
            if changed:
                self.generation += 1
                if not self.closed:
                    self.hass.bus.async_fire(RUNTIME_CHANGED, {'meter_id':str(self.meter['id']), 'direction':self.direction})

    def close(self):
        """Stop notifications on unload; already admitted DB writes finish."""
        self.closed = True

    def calculation_context(self):
        """Immutable-by-replacement context passed to executor calculations."""
        return dict(ready=self.ready and not self.failed and not self.pending,
                    journal=self.journal, retired=self.retired, meter=self.meter, direction=self.direction,
                    observed_at=self.last.get('at') if self.last else None)


def period_energy_from_context(context, start, end, opening, closing, offset):
    """Calculate an exact current-installation period, never adjust raw state.

    Previously completed segments need their own validated physical anchors.
    Until such anchors are available, a period spanning affected retired
    registers is deliberately unavailable, not silently undercounted.
    """
    if not context['ready']:
        return None
    try:
        first, last = stamp(start), stamp(end)
        if any(stamp(segment['removed_at']) >= first and stamp(segment['installed_at']) <= last
               for segment, _ in context['retired']):
            return None
        journal = context['journal']
        if journal is None:
            delta = reading(closing) - reading(opening)
            return delta + reading(offset) if delta >= 0 else None
        if first < stamp(journal['installed_at']):
            return None
        energy = operative_energy(journal, first, last, opening=opening, closing=closing)
        return energy + reading(offset) if energy is not None else None
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return None


def attach_live_register_evidence(snapshot, context, as_of):
    """Project confirmed raw register epochs onto an ephemeral billing snapshot.

    The report engine remains the only financial calculator. Incomplete proof,
    ambiguous identities and undocumented discontinuities stop calculation.
    Raw observations constrain the same tariff/physical spans as the proof.
    """
    from datetime import date
    from zoneinfo import ZoneInfo
    from .measurement_history import validate_journal
    from .register_epochs import PROOF, identity, EpochPlan
    from .coupled_epoch import _project
    from .manual_source import installation_identity
    require(context['ready'] and as_of is not None and as_of.utcoffset() is not None)
    meter, direction = context['meter'], context['direction']
    mid = str(meter['id'])
    first, last = date.fromisoformat(snapshot['period_start']), date.fromisoformat(snapshot['period_end'])
    zone = ZoneInfo(getattr(as_of.tzinfo, 'key', None) or ('UTC' if as_of.utcoffset() == timedelta(0) else ''))
    cutoff = stamp(as_of)
    windows = [(date.fromisoformat(w['start']),date.fromisoformat(w['end']))
               for w in snapshot.get('assignment_windows_snapshot', []) if str(w['meter_id']) == mid and w['direction'] == direction]
    if 'assignment_windows_snapshot' not in snapshot:
        windows = [(first,last)]
    def in_scope(at):
        day = stamp(at).astimezone(zone).date()
        return any(a <= day <= b for a,b in windows)
    def overlaps(event):
        a,b = (stamp(event[k]).astimezone(zone).date() for k in ('start_at','end_at'))
        return any(a <= right and b >= left for left,right in windows)
    journals = [(s,j,False) for s,j in context['retired']]
    if context['journal'] is not None:
        journals.append((None,context['journal'],True))
    events, samples = [], []
    for segment,journal,active in journals:
        view = validate_journal(journal)
        raw = [r for r in view.get('register_raw_observations',[]) if in_scope(r['measured_at']) and stamp(r['measured_at']) <= cutoff]
        proofs = [(r,e) for r in view.get('register_epoch_evidence',[]) for e in r['window']['events'] if overlaps(e)]
        if not raw and not proofs:
            continue
        require(bool(proofs))
        require(all(not r['conflict'] and stamp(e['end_at']) <= cutoff and in_scope(e['start_at']) and in_scope(e['end_at']) for r,e in proofs))
        if active:
            require(installation_identity(meter,direction) == journal['installation_id'])
            configured = meter.get('physical_registers',{}).get(direction,{}).get('installation_id')
            observed = context.get('observed_at')
            require(observed and all(stamp(e['end_at']) <= stamp(observed) for _,e in proofs))
            candidates = [s for s in snapshot['physical_meter_periods_snapshot']
                          if str(s.get('meter_id')) == mid and s['direction'] == direction and not s.get('removed_at')
                          and (identity(s) == str(configured) if configured else stamp(s['installed_at']) == stamp(journal['installed_at']))]
        else:
            candidates = [s for s in snapshot['physical_meter_periods_snapshot'] if str(s.get('meter_id')) == mid and s['direction'] == direction and identity(s) == identity(segment)]
        require(len(candidates) == 1)
        physical = candidates[0]
        events.extend(_project([e for _,e in proofs],candidates,snapshot,zone))
        # Include all effective evidence, not just the two drop witnesses.
        evidence_rows = list(observation_rows(view))
        for row, _ in proofs:
            window = row['window']
            evidence_rows.extend([dict(measured_at=window['start_at'],value=window['opening']),
                                  dict(measured_at=window['end_at'],value=window['closing'])])
            evidence_rows.extend(dict(measured_at=o['observed_at'],value=o['value']) for o in window['observations'])
        for r in evidence_rows:
            at = stamp(r['measured_at'])
            if not r.get('deleted') and in_scope(at) and at <= cutoff and (not physical.get('removed_at') or at < stamp(physical['removed_at'])):
                if active:
                    require(at <= stamp(context['observed_at']))
                samples.append(dict(meter_id=mid,direction=direction,observed_at=at.isoformat(),value=r['value']))
    if events:
        previous = snapshot.get(PROOF, {})
        require(not previous or previous['timezone'] == zone.key)
        snapshot[PROOF] = dict(version=1,timezone=zone.key,reason='Confirmed measurement journal evidence',events=[*previous.get('events', []), *events])
        snapshot['register_observations_snapshot'] = sorted([*snapshot.get('register_observations_snapshot', []), *samples], key=lambda r: (r['meter_id'], r['direction'], r['observed_at'], r['value']))
        snapshot[PROOF] = EpochPlan(snapshot).evidence()
    return bool(events)


ORIGIN = 'register_epoch_origin_snapshot'


def freeze_archive_register_evidence(hass, snapshot, meters=(), *, as_of=None):
    """Freeze confirmed physical register evidence for an original statement.

    This projection is repeated under the SQLite write lock at commit. A
    discrepancy between the confirmed draft and the journal blocks the write.
    """
    from copy import deepcopy
    from datetime import date, datetime, time
    from zoneinfo import ZoneInfo
    from .manual_source import read_journal, retired_journal_meter
    from .measurement_history import validate_journal
    from .register_epochs import PROOF, proof_digest
    result = deepcopy(snapshot)
    for key in (PROOF, ORIGIN, 'register_observations_snapshot'):
        result.pop(key, None)
    scope = result.get('meter_directions_snapshot', {})
    if not scope:
        return result
    zone = ZoneInfo(result.get('accounting_timezone') or getattr(hass.config, 'time_zone', None) or 'UTC')
    cutoff = datetime.combine(date.fromisoformat(result['period_end']), time.max, tzinfo=zone)
    if result.get('accounting_as_of'):
        cutoff = min(cutoff, stamp(result['accounting_as_of']).astimezone(zone))
    if as_of is not None:
        cutoff = min(cutoff, stamp(as_of).astimezone(zone))
    configured = {str(m['id']): m for m in result.get('meters_snapshot', []) if m.get('id')}
    configured.update({str(m['id']): m for m in meters if m.get('id')})
    for mid, directions in sorted(scope.items()):
        meter = configured.get(str(mid), {'id': mid})
        for direction in sorted(directions):
            retired = []
            for segment in result.get('physical_meter_periods_snapshot', []):
                if str(segment.get('meter_id')) != str(mid) or segment.get('direction') != direction:
                    continue
                context = retired_journal_meter(segment)
                if context is not None:
                    journal = read_journal(hass, context, direction)
                    if journal is not None:
                        retired.append((segment, journal))
            journal = read_journal(hass, meter, direction) if meter.get(f'{direction}_entity') else None
            journals = ([journal] if journal else []) + [j for _, j in retired]
            if not any(has_epoch_history(validate_journal(j)) for j in journals):
                continue
            attach_live_register_evidence(result, dict(ready=True, meter=meter, direction=direction,
                journal=journal, retired=retired, observed_at=cutoff.isoformat()), cutoff)
    if PROOF in result:
        result[ORIGIN] = dict(version=1, proof_digest=proof_digest(result[PROOF]),
                              observations_digest=proof_digest(result['register_observations_snapshot']))
    return result


def verify_archive_register_evidence(hass, item, meters=()):
    """Recheck the frozen evidence under the writer lock; never reprice silently."""
    from .register_epochs import PROOF, _calculation_basis, require
    source = item.get('physical_selection_snapshot', {}).get('source', item)
    expected = freeze_archive_register_evidence(hass, source, meters, as_of=item.get('created_at'))
    for key in (PROOF, ORIGIN, 'register_observations_snapshot'):
        require(source.get(key) == expected.get(key) and item.get(key) == expected.get(key))
    if PROOF in item:
        _calculation_basis(item)

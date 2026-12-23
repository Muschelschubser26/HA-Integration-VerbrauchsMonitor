"""Append-only evidence for historical discontinuities of one physical journal.

The evidence is deliberately separate from effective live observations. It
supports exact historical spans, including raw values rejected by a monotone
live counter, but does not publish an adjusted HA state or infer a new meter.
"""
from copy import deepcopy
from decimal import Decimal
from datetime import timezone
from .register_epochs import _event, stamp, reading, require, check_raw_samples

ACTION = 'register_epoch_evidence'


def _window(journal, window, recorded, rows):
    """Validate and calculate an exact documented historical reading span."""
    require(isinstance(window, dict) and set(window) == {
        'start_at', 'end_at', 'opening', 'closing', 'events', 'observations'})
    installed = stamp(journal['installed_at'])
    first, last = stamp(window['start_at']), stamp(window['end_at'])
    require(installed <= first < last <= recorded)
    opening, closing = reading(window['opening']), reading(window['closing'])
    require(isinstance(window['events'], list) and bool(window['events'])
            and isinstance(window['observations'], list))
    # Use the same physical event validator as archival accounting. The
    # temporary validation identity is never persisted as a physical segment.
    segment = dict(id='journal', meter_id=journal['meter_id'], direction=journal['direction'],
                   installed_at=installed.isoformat())
    events = []
    identity = dict(segment_id='journal', installation_id='journal',
                    meter_id=journal['meter_id'], direction=journal['direction'])
    for event in window['events']:
        require(isinstance(event, dict) and not (identity.keys() & event.keys()))
        entry = _event(segment, {**event, **identity}, timezone.utc)
        # A boundary observation at an instantaneous reset may be on either
        # side. Requiring interior events avoids guessing endpoint semantics.
        require(first < entry[1] <= entry[2] < last)
        events.append(entry)
    events.sort(key=lambda e: e[1])
    require(all(a[2] < b[1] for a, b in zip(events, events[1:])))
    moduli = {reading(e[0]['modulus']) for e in events if e[0]['kind'] == 'rollover'}
    require(len(moduli) <= 1)
    modulus = next(iter(moduli), None)
    if modulus is not None:
        require(all(v < modulus for v in [opening, closing, *[x for e in events for x in e[3:5]]]))
    # Original endpoints and documentary samples are real supplied evidence,
    # not interpolated observations. At confirmation, a conflicting journal
    # sample prevents the proof. Later conflicts are retained and flagged.
    samples = {first: opening, last: closing}
    for row in window['observations']:
        require(isinstance(row, dict) and set(row) == {'observed_at', 'value', 'source'})
        require(isinstance(row['source'], str) and bool(row['source'].strip()))
        at, value = stamp(row['observed_at']), reading(row['value'])
        require(first <= at <= last and (at not in samples or samples[at] == value))
        samples[at] = value
    for row in rows:
        if row.get('deleted'):
            continue
        at = stamp(row['measured_at'])
        if first <= at <= last:
            value = reading(row['value'])
            require(at not in samples or samples[at] == value)
            samples[at] = value
    check_raw_samples(sorted(samples.items()), opening, closing, events, modulus)
    current, total = opening, Decimal(0)
    for _, _, _, before, after, adjustment in events:
        require(current <= before)
        total += after + adjustment - current
        current = after
    require(current <= closing)
    total += closing - current
    return first, last, modulus, total


def apply_evidence(journal, event, active, rows, recorded):
    """Stage a new window, revision or documented retraction during replay."""
    require(set(event) == {'id', 'action', 'recorded_at', 'reason', 'replaces', 'window'}
            and isinstance(event['reason'], str) and bool(event['reason'].strip()))
    replaces = event['replaces']
    require(replaces is None or (isinstance(replaces, str) and replaces in active))
    if replaces is not None:
        old = active[replaces]
        if event['window'] is not None:
            # Keep revisions tied to the same explicitly documented interval.
            require(all(stamp(event['window'][key]) == stamp(old['window'][key])
                        for key in ('start_at', 'end_at')))
            require(event['window'] != old['window'])
        del active[replaces]
    if event['window'] is None:
        require(replaces is not None)
    else:
        _window(journal, event['window'], recorded, rows)
        active[event['id']] = event


def validate_evidence(journal, active, rows):
    """Recheck all effective windows after any ordinary observation mutation."""
    spans = []
    for event in active.values():
        recorded = stamp(event['recorded_at'])
        # Documentary proof must always be internally valid. New or corrected
        # observations may later contradict it: keep both, do not erase a raw
        # observation or report a now disputed energy amount as confirmed.
        first, last, modulus, energy = _window(journal, event['window'], recorded, ())
        conflict = False
        try:
            _window(journal, event['window'], recorded, rows)
        except ValueError:
            conflict = True
        spans.append((first, last, modulus, energy, event, conflict))
    spans.sort(key=lambda e: e[0])
    require(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])))
    require(len({e[2] for e in spans if e[2] is not None}) <= 1)
    for a, b in zip(spans, spans[1:]):
        if a[1] == b[0]:
            require(reading(a[4]['window']['closing']) == reading(b[4]['window']['opening']))
    return [dict(id=e[4]['id'], reason=e[4]['reason'], recorded_at=e[4]['recorded_at'],
                 window=deepcopy(e[4]['window']), energy_kwh=None if e[5] else format(e[3], 'f'),
                 conflict=e[5]) for e in spans]


def historical_energy(journal, start, end):
    """Return exact energy only for a complete, explicitly evidenced span.

    Partial rollover intervals cannot allocate unknown wraps. Adjacent spans
    can be summed only when their shared raw boundary has been verified.
    """
    from .measurement_history import validate_journal
    start, end = stamp(start), stamp(end)
    require(start < end)
    cursor, total = start, Decimal(0)
    for row in validate_journal(journal).get('register_epoch_evidence', []):
        first, last = stamp(row['window']['start_at']), stamp(row['window']['end_at'])
        if first < cursor:
            continue
        if first != cursor or last > end or row['conflict']:
            return None
        cursor = last
        total += Decimal(row['energy_kwh'])
        if cursor == end:
            return total
    return None


def validate_meter_window(journal, window, meter, direction):
    """Check the selected physical meter context, including a known removal.

    This is distinct from the ordinary monotone observation anchor check: a
    historic reset may legitimately put earlier readings above the closing
    reading. Only exact physical boundary observations are compared.
    """
    from .manual_source import installation_identity
    from .measurement_validation import latest_explicit_exchange, parse_reading
    require(journal['meter_id'] == str(meter['id']) and journal['direction'] == direction
            and journal['installation_id'] == installation_identity(meter, direction))
    if window is None:
        return
    first, last = stamp(window['start_at']), stamp(window['end_at'])
    retired = meter.get('_vm_retired_segment')
    if retired:
        removed = stamp(retired['removed_at'])
        require(last <= removed)
        if last == removed:
            require(reading(window['closing']) == reading(retired['end_reading']))
    exchange = latest_explicit_exchange(meter.get('meter_changes', []), direction)
    if exchange:
        installed = stamp(exchange['timestamp'])
        require(first >= installed)
        if first == installed:
            opening = parse_reading(exchange.get(f'new_{direction}_start_reading'))
            require(opening is not None and reading(window['opening']) == opening)

"""Confirmed repairs of historical assignment boundaries and device grouping.

Only internal assignment boundaries and evidenced physical installation group IDs
are editable. Current reading anchors, immutable reports, measurement-journal
keys and ledger rows are never changed by these operations. The exact command
and pre-image are retained in the existing recoverable options journal.
"""
from copy import deepcopy
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from .assignment_history import KEY, DIRECTIONS, timeline, contract_at, month_contract
from .measurement_validation import parse_reading

MODE = 'historical_repair'
ERROR = 'historical_repair_invalid'


def require(condition):
    if not condition:
        raise ValueError(ERROR)


def _meter(options, mid):
    matches = [m for m in options.get('meters', []) if str(m.get('id')) == mid]
    require(len(matches) == 1 and not matches[0].get('exchange_prepared'))
    return matches[0]


def _segments(options, ledger):
    """Use the committed option pre-image; reject divergent SQLite projections."""
    result = {}
    for records in (options.get('physical_meter_periods', []), ledger.get('physical_meter_periods', [])):
        seen = set()
        for row in records:
            ident = row.get('id')
            require(ident and ident not in seen and (ident not in result or result[ident] == row))
            result[ident] = row
            seen.add(ident)
    return result


def _day(raw):
    d = date.fromisoformat(raw)
    require(d.isoformat() == raw)
    return d


def _reading(raw):
    value = parse_reading(raw.replace(',', '.') if isinstance(raw, str) else raw)
    require(value is not None)
    return str(value)


def assignment_rows(meter, direction):
    """Return editable historical rows, including a conflicting original timeline."""
    require(direction in DIRECTIONS and not meter.get('contract_assignment_history'))
    rows = meter.get(KEY, {}).get(direction, [])
    require(isinstance(rows, list) and len(rows) >= 2)
    for row in rows:
        require(isinstance(row, dict) and row.get('contract_id'))
        _day(row['start']); _reading(row['opening'])
    require(all(isinstance(r.get('meter_snapshot'), dict) and r.get('end') for r in rows[:-1]))
    require(rows[-1].get('end') is None or meter.get('meter_status') == 'inaktiv')
    return rows


def _assignment_conflict(meter, direction):
    from .settlement import assignment_link, conflicting_assignment_ids
    try:
        rows = timeline(meter, direction)
        return bool(rows and (rows[-1]['contract_id'] != assignment_link(meter, direction) or conflicting_assignment_ids(meter)
            or any(r.get('end') and (assignment_link(r['meter_snapshot'], direction) != r['contract_id']
                or conflicting_assignment_ids(r['meter_snapshot'])) for r in rows)))
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return True


def assignment_candidates(options):
    """Offer existing malformed dated histories, not a way to rewrite valid ones."""
    found = {}
    for meter in options.get('meters', []):
        if meter.get('exchange_prepared'):
            continue
        for direction in DIRECTIONS:
            try:
                rows = assignment_rows(meter, direction)
                if _assignment_conflict(meter, direction):
                    found[(str(meter['id']), direction)] = rows
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    return found


def _check_reading_chain(meter, direction, row):
    """Check every known physical reset; ordinary cumulative spans cannot decrease."""
    current = parse_reading(row['opening'])
    events = sorted(meter.get('meter_changes', []), key=lambda c: str(c.get('timestamp') or c.get('date') or ''))
    for event in events:
        if event.get(f'{direction}_reading') is None:
            continue
        day = str(event.get('date') or event.get('timestamp') or '')[:10]
        if not (row['start'] <= day and (not row.get('end') or day < row['end'])):
            continue
        if day == row['start']:
            require(row.get('physical_exchange_id') and row['physical_exchange_id'] == event.get('exchange_id'))
            continue
        closing = parse_reading(event.get(f'{direction}_reading'))
        opening = parse_reading(event.get(f'new_{direction}_start_reading'))
        require(closing is not None and opening is not None and closing >= current)
        current = opening
    if row.get('end'):
        require(parse_reading(row['closing']) >= current)


def _check_finance(options, ledger, meter, direction):
    """Require existing payments, rates and finalized coverage to corroborate repair."""
    from .settlement_lifecycle import annual_final, lifecycle_state
    mid = str(meter['id'])
    rows = timeline(meter, direction)
    # No automatic reallocations or removal of disputed financial evidence.
    for key in ('bookings', 'monthly_advances', 'advance_rates'):
        for item in [*options.get(key, []), *ledger.get(key, [])]:
            if str(item.get('meter_id')) != mid or item.get('direction') != direction or item.get('superseded'):
                continue
            if key == 'bookings':
                if item.get('status', 'assigned') != 'assigned':
                    continue
                cid = contract_at(meter, direction, _day(item['date']))
            elif key == 'monthly_advances':
                cid = month_contract(meter, direction, item['month'])
            else:
                cid = contract_at(meter, direction, _day(item['effective_from'] + '-01'))
            require(str(item.get('contract_id')) == cid)
    for archive in [*options.get('settlements', []), *ledger.get('settlements', [])]:
        if not annual_final(archive) or lifecycle_state(archive) == 'superseded':
            continue
        first, last = _day(archive['period_start']), _day(archive['period_end'])
        cid = str(archive['contract_id'])
        expected = []
        for row in rows:
            if row['contract_id'] != cid:
                continue
            start = max(first, _day(row['start']))
            end = min(last, _day(row['end']) - timedelta(days=1)) if row.get('end') else last
            if start <= end:
                expected.append((start.isoformat(), end.isoformat(), row))
        lines = [l for l in archive.get('result_snapshot', {}).get('lines', [])
                 if str(l.get('meter_id')) == mid and l.get('direction') == direction]
        if not expected and not lines:
            continue
        require(len(lines) == 1 and expected and not archive.get('annual_scope_snapshot') and not archive.get('physical_selection_snapshot'))
        line = lines[0]
        intervals = line.get('intervals', [])
        require(bool(intervals))
        actual = [(w['start'], w['end']) for w in line.get('assignment_windows', [])] or [(first.isoformat(), last.isoformat())]
        require(actual == [(a, b) for a, b, _ in expected])
        for start, end, row in expected:
            parts = [p for p in intervals if start <= p['start'] and p['end'] <= end]
            require(parts and parts[0]['start'] == start and parts[-1]['end'] == end)
            if start == row['start']:
                require(parse_reading(parts[0]['opening']) == parse_reading(row['opening']))
            if row.get('end') and end == (_day(row['end']) - timedelta(days=1)).isoformat():
                require(parse_reading(parts[-1]['closing']) == parse_reading(row['closing']))


def _repair_assignment(options, ledger, command):
    """Replace contradictory internal boundaries using explicit dates/readings.

    Historical contract IDs may be corrected to their independently preserved
    snapshot link. The confirmed open/retired outer anchors are not moved.
    """
    from .settlement import assignment_link, conflicting_assignment_ids, contract_billing_directions, validate_assignment_evidence
    mid, direction = command['meter_id'], command['direction']
    old = _meter(options, mid)
    rows = assignment_rows(old, direction)
    require(_assignment_conflict(old, direction))
    require(command['boundaries'] and len(command['boundaries']) == len(rows) - 1)
    fixed = deepcopy(rows)
    for index, boundary in enumerate(command['boundaries']):
        require(set(boundary) in ({'date', 'closing', 'opening'}, {'date', 'closing', 'opening', 'contract_id'}))
        day = _day(boundary['date']).isoformat()
        left, right = fixed[index:index+2]
        closing, opening = _reading(boundary['closing']), _reading(boundary['opening'])
        if right.get('physical_exchange_id'):
            # Never change an actual physical exchange using this workflow.
            require(day == rows[index+1]['start'] and parse_reading(closing) == parse_reading(rows[index]['closing'])
                    and parse_reading(opening) == parse_reading(rows[index+1]['opening']))
        else:
            require(parse_reading(closing) == parse_reading(opening))
        if index == len(fixed)-2:
            require(day == rows[-1]['start'] and parse_reading(opening) == parse_reading(rows[-1]['opening']))
        # Correct a wrong historical row ID only when the independently
        # preserved meter snapshot corroborates the explicitly selected contract.
        if 'contract_id' in boundary:
            require(str(boundary['contract_id']) == assignment_link(left['meter_snapshot'], direction))
            left['contract_id'] = str(boundary['contract_id'])
        left.update(end=day, closing=closing)
        right.update(start=day, opening=opening)
    item = deepcopy(old)
    item[KEY][direction] = fixed
    # A generic ID may be stale even though both explicit directions are proven.
    # Repair that mirror only when all measured directions are explicitly known.
    require(assignment_link(item, direction) == fixed[-1]['contract_id'])
    if conflicting_assignment_ids(item):
        measured = item.get('measurement_directions') or [d for d in DIRECTIONS if item.get(f'{d}_entity') or item.get(f'{d}_contract_id')]
        require(measured and all(item.get(f'{d}_contract_id') for d in measured))
        item['contract_id'] = item[f'{next(d for d in DIRECTIONS if d in measured)}_contract_id']
    contracts = {str(c['id']): c for c in [*options.get('retired_contracts', []), *options.get('contracts', [])]}
    segments = list(_segments(options, ledger).values())
    today = datetime.fromisoformat(command['at']).date()
    for index, row in enumerate(timeline(item, direction)):
        require(row['contract_id'] in contracts and _day(row['start']) <= today)
        contract = contracts[row['contract_id']]
        require(direction in contract_billing_directions(contract))
        start = _day(row['start']); end = _day(row['end']) - timedelta(days=1) if row.get('end') else today
        require(end <= today and (not contract.get('contract_start') or start >= _day(contract['contract_start'])))
        if contract.get('contract_end'):
            require(start <= _day(contract['contract_end']) and (not row.get('end') or end <= _day(contract['contract_end'])))
            end = min(end, _day(contract['contract_end']))
        if row.get('end'):
            source = row['meter_snapshot']
            require(str(source.get('id')) == mid and assignment_link(source, direction) == row['contract_id']
                    and not conflicting_assignment_ids(source))
            # Preserve later billing anchors (e.g. after a finalized year).
            # Only a snapshot anchored at the repaired assignment opening can
            # use the explicitly confirmed replacement opening.
            anchor = source.get(f'{direction}_baseline_period_start')
            if anchor == rows[index]['start']:
                require(parse_reading(source.get(f'previous_{direction}_reading')) == parse_reading(rows[index]['opening']))
                if parse_reading(row['opening']) != parse_reading(rows[index]['opening']):
                    source[f'previous_{direction}_reading'] = row['opening']
                source[f'{direction}_baseline_period_start'] = row['start']
            elif anchor:
                require(row['start'] <= anchor < row['end'])
        _check_reading_chain(item, direction, row)
        validate_assignment_evidence(item, direction, row['contract_id'], start, end, segments)
    _check_finance(options, ledger, item, direction)
    require(not _assignment_conflict(item, direction))
    return item, {'rows': deepcopy(rows), 'generic_contract_id': old.get('contract_id')}


def _active_register_evidence(meter, row):
    """Require independent current directional metadata, not a serial guess."""
    direction = row['direction']
    evidence = meter.get('physical_registers', {}).get(direction, {})
    try:
        start = datetime.fromisoformat(row['installed_at'])
        other = datetime.fromisoformat(evidence['installed_at'])
        return (meter.get('meter_status', 'aktiv') == 'aktiv' and not meter.get('exchange_prepared')
                and bool(meter.get(f'{direction}_entity')) and row.get('segment_status') == 'aktiv'
                and not row.get('removed_at') and row.get('end_reading') in (None, '')
                and bool(evidence.get('installation_id')) and start.utcoffset() is not None
                and start == other and evidence.get('number', '') == row.get('physical_meter_number', '')
                and parse_reading(row.get('start_reading')) is not None)
    except (ValueError, KeyError, TypeError):
        return False


def register_candidates(options):
    """Offer retired segments and independently evidenced current registers."""
    result = {}
    meters = {str(m['id']):m for m in options.get('meters', []) if m.get('id')}
    for row in options.get('physical_meter_periods', []):
        mid = str(row.get('meter_id'))
        if (row.get('id') and row.get('direction') in DIRECTIONS and mid in meters
                and (row.get('removed_at') or _active_register_evidence(meters[mid], row))):
            result.setdefault(mid, []).append(row)
    return result


def _repair_register(options, ledger, command):
    """Confirm a physical grouping without changing stable register IDs or readings."""
    from .settlement_lifecycle import annual_final, lifecycle_state
    mid = command['meter_id']; old = _meter(options, mid)
    ids = command['segment_ids']
    require(isinstance(ids, list) and ids and len(ids) == len(set(ids)))
    configured = {r['id']: r for r in register_candidates(options).get(mid, [])}
    all_segments = _segments(options, ledger)
    require(set(ids) <= configured.keys())
    chosen = [configured[ident] for ident in ids]
    require(len({r['direction'] for r in chosen}) == len(chosen))
    serials = {str(r['physical_meter_number']) for r in chosen if r.get('physical_meter_number')}
    require(len(serials) <= 1)
    live = [r for r in chosen if not r.get('removed_at')]
    require(not live or len(live) == len(chosen))
    starts, ends = [], []
    for row in chosen:
        if live:
            require(_active_register_evidence(old, row))
            start = datetime.fromisoformat(row['installed_at'])
            require(start <= datetime.fromisoformat(command['at']))
            starts.append(start)
            # Never choose between competing current segments of a direction.
            require(sum(str(r.get('meter_id')) == mid and r.get('direction') == row['direction']
                        and not r.get('removed_at') for r in all_segments.values()) == 1)
            continue
        opening, closing = parse_reading(row.get('start_reading')), parse_reading(row.get('end_reading'))
        require(opening is not None and closing is not None and closing >= opening)
        stop = datetime.fromisoformat(row['removed_at'])
        require(stop.utcoffset() is not None and stop <= datetime.fromisoformat(command['at']))
        ends.append(stop)
        if row.get('installed_at') not in (None, '', 'unknown'):
            start = datetime.fromisoformat(row['installed_at'])
            require(start.utcoffset() is not None and start < stop)
            starts.append(start)
    require(len(set(starts)) == 1 if live else not starts or max(starts) < min(ends))
    # Preserve open annual coverage universes and their frozen physical identity.
    for archive in [*options.get('settlements', []), *ledger.get('settlements', [])]:
        if not annual_final(archive) or lifecycle_state(archive) == 'superseded':
            continue
        if archive.get('annual_scope_snapshot') or archive.get('physical_selection_snapshot'):
            require(not (set(ids) & {r.get('id') for r in archive.get('physical_meter_periods_snapshot', [])}))
            require(not (set(ids) & {r.get('id') for r in (archive.get('physical_selection_snapshot') or {}).get('source', {}).get('physical_meter_periods_snapshot', [])}))
            # Conservative fallback: partial coverage may freeze omitted rows.
            scope = archive.get('annual_scope_snapshot') or {}
            involved = (mid in archive.get('meter_directions_snapshot', {}) or mid in scope.get('meter_directions', {})
                        or mid in scope.get('logical_meter_directions', {}))
            require(not (involved and any(
                (r.get('installed_at') in (None, '', 'unknown') or str(r['installed_at'])[:10] <= archive['period_end'])
                and (not r.get('removed_at') or str(r['removed_at'])[:10] >= archive['period_start']) for r in chosen)))
    new_id = 'verified:' + sha256(json.dumps([mid, sorted(ids)], separators=(',', ':')).encode()).hexdigest()
    require(not any(r.get('physical_installation_id') == new_id and r['id'] not in ids for r in all_segments.values()))
    item = deepcopy(old)
    original = deepcopy(chosen)
    if live:
        # The physical grouping is distinct from the stable logical meter ID,
        # segment ID, source entity and measurement-journal installation key.
        # Preserve these; update only the two mirrors of the current grouping.
        selected = {r['direction'] for r in chosen}
        require(not any(meta.get('installation_id') == new_id and (str(m.get('id')) != mid or d not in selected)
                        for m in options.get('meters', []) for d, meta in m.get('physical_registers', {}).items()))
        original = {'segments':original, 'physical_registers':deepcopy(old['physical_registers'])}
        for d in selected:
            item['physical_registers'][d]['installation_id'] = new_id
    require(item != old or any(r.get('physical_installation_id') != new_id for r in chosen))
    return item, original, new_id


def stage(options, ledger, command, ident):
    """Construct an exact after-image; no persistence or user-interface side effects."""
    require(isinstance(command, dict) and isinstance(ident, str) and bool(ident))
    at = datetime.fromisoformat(command['at'])
    require(at.utcoffset() is not None)
    reason = command.get('reason')
    require(isinstance(reason, str) and reason.strip() == reason and bool(reason))
    kind = command['kind']
    after = deepcopy(options)
    after.setdefault('physical_meter_periods', [])
    if kind == 'assignment':
        require(set(command) == {'kind','meter_id','direction','boundaries','at','reason'})
        item, original = _repair_assignment(options, ledger, command)
    elif kind == 'register':
        require(set(command) == {'kind','meter_id','segment_ids','at','reason'})
        item, original, new_id = _repair_register(options, ledger, command)
        for row in after['physical_meter_periods']:
            if row.get('id') in command['segment_ids']:
                row['physical_installation_id'] = new_id
    else:
        raise ValueError(ERROR)
    item['assignment_events'] = [*item.get('assignment_events', []),
        {'id': ident, 'mode': MODE, 'at': command['at'], 'command': deepcopy(command), 'original': original}]
    after['meters'] = [item if str(m.get('id')) == command['meter_id'] else m for m in after['meters']]
    return after


def validate_intent(before, after, ident, ledger):
    """Rebuild the complete after-image inside the serialized DB write."""
    proofs = [e for m in after.get('meters', []) for e in m.get('assignment_events', []) if e.get('id') == ident]
    require(len(proofs) == 1 and proofs[0].get('mode') == MODE)
    require(stage(before, ledger, proofs[0]['command'], ident) == after)

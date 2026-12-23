"""Scoped annual closure evidence and coverage, independent of HA or SQLite.

The contract period remains a calendar boundary, while closure coverage is
identified by stable logical meter ID and direction. Physical replacement
chains are not silently split into financial accounts. Legacy full archives
retain their contract-wide exclusivity and unchanged immutable results.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal


def pairs(mapping):
    """Validate and normalize persisted meter/direction coverage."""
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError('settlement_lifecycle_invalid')
    result = set()
    for meter_id, directions in mapping.items():
        if (not isinstance(meter_id, str) or not meter_id or not isinstance(directions, list)
                or not directions or len(set(directions)) != len(directions)
                or not set(directions) <= {'consumption', 'feed_in'}):
            raise ValueError('settlement_lifecycle_invalid')
        result.update((meter_id, direction) for direction in directions)
    return result


def scope_snapshot(snapshot, shared_scopes):
    """Freeze the full selection universe and shared payment basis for a period."""
    from .pricing import tariff_intervals
    from .settlement import TARIFF_FIELDS
    contract = snapshot['contract_snapshot']
    start, end = date.fromisoformat(snapshot['period_start']), date.fromisoformat(snapshot['period_end'])
    tariffs = [{"start": a.isoformat(), "stop": b.isoformat(),
                **{key: str(tariff.get(key, 0)) for key in TARIFF_FIELDS
                   if key != "feed_in_base_price_net" or Decimal(str(tariff.get(key, 0))) != 0}}
               for a, b, tariff in tariff_intervals(contract, snapshot['tariffs_snapshot'], start, end)]
    from .temporal_advances import KEY
    return {'version': 1, 'meter_directions': deepcopy(snapshot['meter_directions_snapshot']),
            'shared_advances': deepcopy(shared_scopes), 'tariffs': tariffs,
            **({KEY: deepcopy(snapshot[KEY])} if KEY in snapshot else {})}


def selected_pairs(record):
    """Validate a scoped record before it can count as financial closure."""
    scope = record.get('annual_scope_snapshot')
    if isinstance(scope, dict) and scope.get('version') == 2:
        from .physical_settlement import validate_record
        return validate_record(record)[0]
    if not isinstance(scope, dict) or scope.get('version') != 1:
        raise ValueError('settlement_lifecycle_invalid')
    full = pairs(scope.get('meter_directions'))
    selected = pairs(record.get('meter_directions_snapshot'))
    selection = record.get('meter_selection_snapshot') or {}
    if (not selected < full or set(selection.get('selected', [])) != {mid for mid, _ in selected}
            or selection.get('total') != len({mid for mid, _ in full})
            or selected != {(mid, d) for mid, d in full if mid in {m for m, _ in selected}}):
        raise ValueError('settlement_lifecycle_invalid')
    if {str(m['id']) for m in record.get('meters_snapshot', [])} != {mid for mid, _ in selected}:
        raise ValueError('settlement_lifecycle_invalid')
    lines = record.get('result_snapshot', {}).get('lines', [])
    if (len(lines) != len(selected) or {(str(l['meter_id']), l['direction']) for l in lines} != selected
            or record.get('result_snapshot', {}).get('incomplete_measurement_history')):
        raise ValueError('archive_result_missing')
    for direction in {d for _, d in selected}:
        balance = sum((Decimal(l['balance']) for l in lines if l['direction'] == direction), Decimal(0))
        if balance != Decimal(record['result_snapshot']['balances'][direction]):
            raise ValueError('archive_result_missing')
    # The allocation data used by the calculator must match the frozen universe.
    expected = [s for s in scope.get('shared_advances', [])
                if any((mid, s['direction']) in selected for mid in s['meter_ids'])]
    from .temporal_advances import KEY, relevant
    if record.get(KEY, []) != relevant(scope.get(KEY, []),{mid for mid,_ in selected}):
        raise ValueError('settlement_selection_shared')
    if record.get('selected_advance_scopes_snapshot', []) != expected:
        raise ValueError('settlement_selection_shared')
    return selected


def intersecting_scope(left, right):
    """Whether two already date/contract-overlapping records share coverage.

    Old contract-wide archives are always exclusive. Disjoint selections are
    allowed only for the exact same original period and frozen common basis.
    """
    if not left.get('annual_scope_snapshot') or not right.get('annual_scope_snapshot'):
        return True
    if (left['period_start'], left['period_end']) != (right['period_start'], right['period_end']):
        return True
    if left['annual_scope_snapshot'] != right['annual_scope_snapshot']:
        raise ValueError('settlement_selection_shared')
    overlap = bool(selected_pairs(left) & selected_pairs(right))
    if not overlap and left['annual_scope_snapshot'].get('version') == 2:
        from .physical_settlement import validate_record, compare_proofs
        compare_proofs(validate_record(left)[1], validate_record(right)[1])
    return overlap


def coverage(records):
    """Return active scoped archives and their nonoverlapping coverage.

    Cancelled or reopened records reserve their scope until replaced; they
    cannot be used for rollover. Superseded original evidence stays immutable.
    """
    from .settlement_lifecycle import lifecycle_state
    rows = [r for r in records if lifecycle_state(r) != 'superseded']
    if not rows or any(not r.get('annual_scope_snapshot') for r in rows):
        raise ValueError('multiple_finalized_archives')
    reference = rows[0]
    seen = set()
    booking_ids = set()
    physical = reference['annual_scope_snapshot'].get('version') == 2
    proofs = {}
    for row in rows:
        if (row['period_start'], row['period_end']) != (reference['period_start'], reference['period_end']):
            raise ValueError('multiple_finalized_archives')
        if row['annual_scope_snapshot'] != reference['annual_scope_snapshot']:
            raise ValueError('settlement_selection_shared')
        if lifecycle_state(row) != 'active':
            raise ValueError('settlement_lifecycle_invalid')
        if physical:
            from .physical_settlement import validate_record, compare_proofs
            selected, current = validate_record(row)
            compare_proofs(proofs, current)
            for mid, dirs in current.items():
                proofs.setdefault(mid, {}).update(dirs)
            allowed = {(reference['annual_scope_snapshot']['units'][unit]['meter_id'], d) for unit,d in selected}
        else:
            selected = selected_pairs(row)
            allowed = selected
        if selected & seen:
            raise ValueError('multiple_finalized_archives')
        seen |= selected
        for booking in row.get('bookings_snapshot', []):
            if (str(booking.get('meter_id')), booking.get('direction')) not in allowed:
                raise ValueError('settlement_selection_shared')
            if booking.get('id'):
                if str(booking['id']) in booking_ids:
                    raise ValueError('settlement_selection_shared')
                booking_ids.add(str(booking['id']))
    return rows, seen, pairs(reference['annual_scope_snapshot']['meter_directions'])


def rollover_proof(records, period):
    """Construct ephemeral, never-persisted rollover evidence for selected lines."""
    rows, seen, full = coverage(records)
    if (rows[0]['period_start'], rows[0]['period_end']) != tuple(d.isoformat() for d in period):
        raise ValueError('multiple_finalized_archives')
    if rows[0]['annual_scope_snapshot'].get('version') == 2:
        from .physical_settlement import rollover
        return rollover(rows, seen, full)
    proof = deepcopy(rows[0])
    for key in ('id', 'settlement_number', 'directional_documents_snapshot', 'meter_selection_snapshot',
                'lifecycle', 'replaces_settlement_id', 'replaces_settlement_number'):
        proof.pop(key, None)
    proof['partial_annual_archive_ids'] = sorted(str(row['id']) for row in rows)
    proof['partial_annual_complete'] = seen == full
    proof['meters_snapshot'] = [deepcopy(m) for row in rows for m in row['meters_snapshot']]
    proof['meter_directions_snapshot'] = {mid: list(dirs) for row in rows for mid, dirs in row['meter_directions_snapshot'].items()}
    for key in ('assignment_windows_snapshot', 'physical_meter_periods_snapshot', 'bookings_snapshot'):
        if any(key in row for row in rows):
            proof[key] = [deepcopy(item) for row in rows for item in row.get(key, [])]
    lines = [deepcopy(line) for row in rows for line in row['result_snapshot']['lines']]
    proof['result_snapshot'] = {'lines': lines, 'balances': {d: str(sum((Decimal(l['balance']) for l in lines if l['direction'] == d), Decimal(0))) for _, d in seen}}
    return proof


def validate_scoped_history(records):
    """Reject malformed or overlapping scoped archives on restore/import."""
    from .settlement_lifecycle import annual_final, lifecycle_state, overlaps, period_key
    for row in records:
        if 'partial_annual_archive_ids' in row or 'partial_annual_complete' in row:
            raise ValueError('settlement_lifecycle_invalid')
        if 'physical_selection_snapshot' in row:
            from .physical_settlement import validate_record
            validate_record(row)
        if 'annual_scope_snapshot' not in row:
            continue
        if not annual_final(row):
            raise ValueError('settlement_lifecycle_invalid')
        selected_pairs(row)
        cid, start, end = period_key(row)
        if lifecycle_state(row) == 'superseded':
            continue
        for other in records:
            if other is row or lifecycle_state(other) == 'superseded' or not overlaps(other, cid, start, end):
                continue
            if intersecting_scope(row, other):
                raise ValueError('multiple_finalized_archives')

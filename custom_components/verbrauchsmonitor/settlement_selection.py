"""Read-only meter selection for statements; never alter the ledger."""
from copy import deepcopy
from .accounting_ownership import billing_scope_key


def shared_scopes(snapshot):
    """Freeze the original payment ownership, even when all logical meters remain selected."""
    groups = {}
    for meter in snapshot['meters_snapshot']:
        mid = str(meter['id'])
        for direction in snapshot['meter_directions_snapshot'][mid]:
            groups.setdefault((direction, billing_scope_key(meter)), set()).add(mid)
    # The unfiltered contract determines payment ownership. Never reassign a
    # shared default merely because its owner is not selected for this report.
    from .settlement_report import advance_owners
    owners = advance_owners(snapshot)
    scopes = []
    for (direction, scope_key), group in sorted(groups.items()):
        if len(group) < 2:
            continue
        def rows(key):
            import json
            return sorted((deepcopy(row) for row in snapshot.get(key, [])
                           if str(row.get('meter_id')) in group and row.get('direction') == direction),
                          key=lambda row: json.dumps(row, sort_keys=True, default=str))
        scopes.append({'direction': direction, 'meter_ids': sorted(group),
                       'owner': owners[(direction, scope_key)][-1],
                       'default': str(snapshot['contract_snapshot'].get('monthly_advance' if direction == 'consumption' else 'feed_in_monthly_advance', snapshot['contract_snapshot'].get('monthly_advance', 0) if direction == 'feed_in' and snapshot['contract_snapshot'].get('primary_billing_type') == 'feed_in' else 0)),
                       'vat_rate': str(snapshot['contract_snapshot'].get('vat_rate', 19)),
                       'rates': rows('advance_rates_snapshot'),
                       'overrides': rows('monthly_advances_snapshot'),
                       'advance_bookings': [row for row in rows('bookings_snapshot')
                                            if row.get('booking_type') == 'advance']})
    return scopes


def select_meters(snapshot, skipped):
    """Filter a complete, validated source archive by stable logical meter ID.

    An exchange chain is indivisible until segment-level payment allocation
    is verified. Shared payment scopes retain their original ownership.
    Annual selections also freeze the entire coverage universe.
    """
    ids = set(snapshot['meter_directions_snapshot'])
    skipped = set(skipped)
    if not skipped:
        return snapshot
    if not skipped <= ids or not ids - skipped:
        raise ValueError('settlement_selection_empty')
    if snapshot['settlement_type'] not in ('interim', 'annual'):
        raise ValueError('settlement_selection_annual')
    if snapshot.get('billing_policy_version', 1) < 2:
        raise ValueError('settlement_selection_shared')
    selected = ids - skipped
    result = deepcopy(snapshot)
    result['meter_selection_snapshot'] = {'selected': sorted(selected), 'total': len(ids)}
    scopes = shared_scopes(snapshot)
    relevant = [scope for scope in scopes if set(scope['meter_ids']) & selected]
    if relevant:
        result['selected_advance_scopes_snapshot'] = relevant
    if snapshot['settlement_type'] == 'annual':
        from .annual_selection import scope_snapshot
        if snapshot.get('contract_only_bookings_snapshot'):
            raise ValueError('settlement_selection_shared')
        result['annual_scope_snapshot'] = scope_snapshot(snapshot, scopes)

    result['meters_snapshot'] = [m for m in result['meters_snapshot'] if str(m['id']) in selected]
    result['meter_directions_snapshot'] = {mid: ds for mid, ds in result['meter_directions_snapshot'].items() if mid in selected}
    from .temporal_advances import KEY, relevant as temporal_relevant
    if KEY in result:
        result[KEY] = temporal_relevant(result[KEY], selected)
        if not result[KEY]:
            result.pop(KEY)
    for key in ('bookings_snapshot', 'monthly_advances_snapshot', 'advance_rates_snapshot', 'physical_meter_periods_snapshot', 'assignment_windows_snapshot'):
        if key in result:
            result[key] = [row for row in result[key] if str(row.get('meter_id')) in selected]
    directions = {d for ds in result['meter_directions_snapshot'].values() for d in ds}
    if 'contract_only_bookings_snapshot' in result:
        result['contract_only_bookings_snapshot'] = [r for r in result['contract_only_bookings_snapshot'] if r.get('direction') in directions]
    return result


def selected_pages(snapshot, pages, skipped):
    """Return filtered source and original page indices, remapping dated windows."""
    source = select_meters(snapshot, skipped)
    windows = {old: new for new, old in enumerate(i for i, w in enumerate(snapshot.get('assignment_windows_snapshot', [])) if str(w['meter_id']) not in skipped)}
    chosen = []
    for i, page in enumerate(pages):
        if page['meter_id'] in skipped:
            continue
        page = dict(page)
        if 'window_index' in page:
            page['window_index'] = windows[page['window_index']]
        chosen.append((i, page))
    return source, chosen

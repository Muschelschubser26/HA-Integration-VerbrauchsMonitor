"""Conservative physical-installation allocations from the canonical ledger.

A logical meter may have several retired physical registers. Each actual
installation is identified by explicit installation evidence, never by its editable
serial number. Legacy paired exchanges retain their historical selection keys;
register-only statements use their direction-specific segment IDs. Financial components are
projected from a complete, verified logical result. There is no estimate or
pro-rata division of payments. All values are conserved to the cent.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json

from .ledger import calculate_booking_adjustments, calculate_customer_balance
from .measurement_validation import parse_reading

FIELDS = ('energy_kwh', 'energy_amount', 'base_amount', 'advances', 'advances_due',
          'payments', 'credits', 'charges', 'corrections', 'balance')
UNALLOCATED = 'settlement_physical_payment_unallocated'
UNSUPPORTED = 'settlement_physical_scope_unsupported'


def money(value):
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def unit_key(page, identity_version=2):
    """Use explicit installation identity for new selections; preserve legacy keys."""
    segment = page.get('segment')
    mid = str(page['meter_id'])
    if segment is None:
        return mid
    if not segment.get('id'):
        raise ValueError(UNSUPPORTED)
    if identity_version not in (1, 2, 3):
        raise ValueError(UNSUPPORTED)
    identity = segment.get('physical_installation_id')
    if identity_version >= 2 and identity is not None:
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError(UNSUPPORTED)
        encoded = json.dumps([mid, 'installation', identity], ensure_ascii=True, separators=(',', ':'))
        return 'physical:' + sha256(encoded.encode()).hexdigest()
    if identity_version == 3:
        # Register evidence proves a measurement segment, not a physical device.
        opening = parse_reading(segment.get('start_reading'))
        closing = parse_reading(segment.get('end_reading'))
        if (opening is None or (segment.get('removed_at') and
                (closing is None or closing < opening))):
            raise ValueError(UNSUPPORTED)
        encoded = json.dumps([mid, 'register', page['direction'], str(segment['id'])],
                             ensure_ascii=True, separators=(',', ':'))
        return 'register:' + sha256(encoded.encode()).hexdigest()
    role, stamp = ('removed', segment['removed_at']) if segment.get('removed_at') else ('installed', segment.get('installed_at'))
    if not stamp or stamp == 'unknown':
        raise ValueError(UNSUPPORTED)
    encoded = json.dumps([mid, role, str(stamp)], ensure_ascii=True, separators=(',', ':'))
    return 'physical:' + sha256(encoded.encode()).hexdigest()


def units(pages, identity_version=2):
    """Build the immutable coverage universe; reject contradictory topology."""
    if identity_version not in (1, 2, 3):
        raise ValueError(UNSUPPORTED)
    result = {}
    segment_keys = {}
    segment_owners = {}
    legacy_proofs = {}
    for page in pages:
        key = unit_key(page, identity_version)
        mid, direction = str(page['meter_id']), page['direction']
        segment = page.get('segment')
        record = result.setdefault(key, {'meter_id': mid, 'segments': {}})
        identity = str(segment['id']) if segment is not None else None
        if record['meter_id'] != mid or (direction in record['segments'] and record['segments'][direction] != identity):
            raise ValueError(UNSUPPORTED)
        if identity is not None and segment_keys.setdefault((mid, direction, identity), key) != key:
            raise ValueError(UNSUPPORTED)
        if identity_version >= 2 and identity is not None:
            if segment_owners.setdefault(identity, (mid, direction)) != (mid, direction):
                raise ValueError(UNSUPPORTED)
        record['segments'][direction] = identity
        if identity_version == 2 and segment and segment.get('physical_installation_id') is None:
            legacy_proofs.setdefault(key, set()).add(page.get('legacy_exchange_id'))
    if identity_version == 3:
        return result
    if identity_version == 2:
        # A coincident timestamp is not evidence that two directional registers
        # belonged to the same device. Keep paired legacy exchange IDs only
        # where the same recorded exchange explicitly covered both directions.
        for key, proofs in legacy_proofs.items():
            if len(result[key]['segments']) > 1 and (None in proofs or len(proofs) != 1):
                raise ValueError(UNSUPPORTED)
    # Legacy exchange dates identify paired registers only when the direction
    # sets agree. An asymmetric chain is also valid when every page has an
    # explicit physical installation ID and the existing selection keys map
    # one-to-one to those IDs. This preserves existing archive keys and does
    # not infer a device identity from a serial number or date alone.
    by_meter = {}
    for key, item in result.items():
        by_meter.setdefault(item['meter_id'], []).append((key, set(item['segments'])))
    asymmetric = {mid for mid, groups in by_meter.items()
                  if len(groups) > 1 and any(g != groups[0][1] for _, g in groups)}
    identity_by_key = {}
    key_by_identity = {}
    for page in pages:
        mid = str(page['meter_id'])
        if mid not in asymmetric:
            continue
        segment = page.get('segment') or {}
        identity = segment.get('physical_installation_id')
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError(UNSUPPORTED)
        key = unit_key(page, identity_version)
        if (identity_by_key.setdefault(key, identity) != identity
                or key_by_identity.setdefault((mid, identity), key) != key):
            raise ValueError(UNSUPPORTED)
    return result


def choose_units(pages):
    """Use device evidence when possible; otherwise offer proven register coverage.

    This is only for new statements. An already opened annual selection must
    continue with the identity version frozen in its first archive.
    """
    for version in (2, 3):
        try:
            return units(pages, version), version
        except ValueError:
            continue
    raise ValueError(UNSUPPORTED)


def _groups(groups):
    """Expand grouped advances without introducing extra due dates."""
    amounts = {}
    for group in groups:
        cursor = date.fromisoformat(group['from_month'] + '-01')
        last = date.fromisoformat(group['to_month'] + '-01')
        count = 0
        amount = money(group['monthly_amount'])
        while cursor <= last:
            month = cursor.strftime('%Y-%m')
            if month in amounts:
                raise ValueError(UNALLOCATED)
            amounts[month] = amount
            count += 1
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        if count != group['count'] or amount * count != money(group['total']):
            raise ValueError(UNALLOCATED)
    return amounts


def _group_rows(amounts):
    return [{'from_month': month, 'to_month': month, 'count': 1,
             'monthly_amount': float(amount), 'total': float(amount)} for month, amount in sorted(amounts.items())]


def _bookings(snapshot, line):
    return [b for b in snapshot.get('bookings_snapshot', [])
            if str(b.get('meter_id')) == str(line['meter_id']) and b.get('direction') == line['direction']
            and b.get('status', 'assigned') == 'assigned'
            and snapshot['period_start'] <= str(b.get('date', ''))[:10] <= snapshot['period_end']
            and (not b.get('contract_id') or str(b['contract_id']) == str(snapshot['contract_id']))]


def _allocate_line(snapshot, line):
    """Partition one exchanged logical register, with independent total checks.

    Automatic schedules belong to the physical register in service on the due
    calendar day (replacement owns the exchange day, like the base fee).
    Recorded events use an explicit physical segment, or an unambiguous booking
    date; an exchange-day booking without explicit attribution is rejected.
    """
    from .accounting_ownership import billing_scope_key
    from .settlement_report import advance_owners, advance_is_owner, effective_advance_groups, add_compatibility_balance
    if not line.get('physical_tariff_slices'):
        raise ValueError(UNSUPPORTED)
    if snapshot.get('assignment_windows_snapshot') and snapshot.get('physical_window_policy_version') != 1:
        raise ValueError(UNSUPPORTED)
    physical = line['physical_readings']
    by_identity = {}
    for reading in physical:
        sid = str(reading['segment_id'])
        if not sid or sid.startswith('assignment:'):
            raise ValueError(UNSUPPORTED)
        rows = by_identity.setdefault(sid, [])
        if rows and rows[-1]['end'] >= reading['start']:
            raise ValueError(UNSUPPORTED)
        rows.append(reading)
    if not by_identity:
        raise ValueError(UNSUPPORTED)
    if {str(p['segment_id']) for p in line['physical_tariff_slices']} != set(by_identity):
        raise ValueError(UNSUPPORTED)
    components = {}
    for sid, physical_rows in by_identity.items():
        parts = [deepcopy(i) for i in line['physical_tariff_slices'] if str(i['segment_id']) == sid]
        if not parts or sum(Decimal(i['energy_kwh']) for i in parts) != sum(Decimal(p['energy_kwh']) for p in physical_rows):
            raise ValueError(UNSUPPORTED)
        # Every slice belongs to exactly one recorded interval of this device.
        for part in parts:
            if sum(p['start'] <= part['start'] <= part['end'] <= p['end'] for p in physical_rows) != 1:
                raise ValueError(UNSUPPORTED)
        base = [deepcopy(i) for i in line.get('physical_base_charges', []) if str(i['segment_id']) == sid]
        for part in parts:
            part['base_amount'] = str(sum((Decimal(b['base_amount']) for b in base if b['tariff_start'] == part['tariff_start']), Decimal(0)))
            residual = Decimal(part['energy_amount']) - money(Decimal(part['energy_kwh']) * Decimal(part['gross_ct_kwh']) / 100)
            if residual:
                part['split_energy_amount_rounding'] = str(residual)
        components[sid] = {'line': dict(meter_id=line['meter_id'], meter_name=line['meter_name'], direction=line['direction'],
                intervals=parts, physical_readings=deepcopy(physical_rows), physical_base_charges=base,
                energy_kwh=str(sum(Decimal(i['energy_kwh']) for i in parts)),
                energy_amount=str(sum(Decimal(i['energy_amount']) for i in parts)),
                base_amount=str(sum((Decimal(i['base_amount']) for i in base), Decimal(0)))),
                'bookings': [], 'advances': {}, 'due': {}}

    def on_day(day, *, scheduled=False):
        choices = [str(p['segment_id']) for p in physical if p['start'] <= day <= p['end']]
        if not choices or (not scheduled and len(choices) != 1):
            raise ValueError(UNALLOCATED)
        return choices[-1]

    for booking in _bookings(snapshot, line):
        # An explicit target is evidence even when a later correction is paid.
        segment = str(booking.get('physical_segment_id') or '')
        if segment:
            if segment not in components:
                raise ValueError(UNALLOCATED)
        else:
            segment = on_day(str(booking['date'])[:10])
        components[segment]['bookings'].append(deepcopy(booking))

    effective = _groups(line['advance_groups'])
    booked = {}
    for sid, item in components.items():
        for booking in item['bookings']:
            if booking['booking_type'] != 'advance':
                continue
            month = str(booking['date'])[:7]
            amount = money(booking['amount'])
            item['advances'][month] = item['advances'].get(month, Decimal(0)) + amount
            booked[month] = booked.get(month, Decimal(0)) + amount
    for month, amount in effective.items():
        if month in booked:
            if booked[month] != amount:
                raise ValueError(UNALLOCATED)
        elif amount or any(p['start'] <= month + '-01' <= p['end'] for p in physical):
            # Zero in an unassigned month is not a payment to allocate.
            components[on_day(month + '-01', scheduled=True)]['advances'][month] = amount
    if set(booked) - set(effective):
        raise ValueError(UNALLOCATED)
    mid, direction = str(line['meter_id']), line['direction']
    meter = next(m for m in snapshot['meters_snapshot'] if str(m['id']) == mid)
    owner = advance_is_owner(snapshot, mid, direction, advance_owners(snapshot)[(direction, billing_scope_key(meter))][-1] == mid)
    due = effective_advance_groups(snapshot, mid, direction, date.fromisoformat(snapshot['period_start']), date.fromisoformat(snapshot['period_end']), [], automatic=owner)
    for month, amount in _groups(due).items():
        if amount or any(p['start'] <= month + '-01' <= p['end'] for p in physical):
            components[on_day(month + '-01', scheduled=True)]['due'][month] = amount

    accumulated = dict.fromkeys(('credits', 'payments', 'charges', 'corrections'), Decimal(0))
    for item in components.values():
        part = item['line']
        raw = calculate_booking_adjustments(bookings=item['bookings'], direction=direction)
        for key, amount in zip(accumulated, raw, strict=True):
            previous = money(accumulated[key])
            accumulated[key] += amount
            part[key] = str(money(accumulated[key]) - previous)
        part.update(advance_groups=_group_rows(item['advances']), advances=str(money(sum(item['advances'].values(), Decimal(0)))),
                    advances_due=str(money(sum(item['due'].values(), Decimal(0)))))
        part['balance'] = str(calculate_customer_balance(direction=direction, energy_amount=part['energy_amount'], base_amount=part['base_amount'],
            advances=part['advances'], additional_payments=part['payments'], credits=part['credits'], extra_charges=part['charges'], corrections=part['corrections']))
        add_compatibility_balance(part)
    for key in FIELDS:
        if sum(Decimal(item['line'][key]) for item in components.values()) != Decimal(line[key]):
            raise ValueError(UNALLOCATED)
    return components


def project(snapshot, result, universe, selected):
    """Return selected physical evidence without changing the source or ledger.

    The entire logical calculation remains authoritative. Every partial line
    must conserve the full line, including shared instalments and residual cents.
    """
    from .settlement_report import add_compatibility_balance
    selected = set(selected)
    if not selected or not selected <= set(universe):
        raise ValueError('settlement_selection_empty')
    if result.get('incomplete_measurement_history'):
        raise ValueError(UNALLOCATED)
    lines, bookings, proofs = [], [], {}
    for line in result['lines']:
        mid, direction = str(line['meter_id']), line['direction']
        relevant = {key: item['segments'][direction] for key, item in universe.items()
                    if item['meter_id'] == mid and direction in item['segments']}
        chosen = set(relevant) & selected
        if not chosen:
            continue
        proofs.setdefault(mid, {})[direction] = deepcopy(line)
        if chosen == set(relevant):
            lines.append(deepcopy(line))
            bookings.extend(deepcopy(_bookings(snapshot, line)))
            continue
        if None in relevant.values() or len(set(relevant.values())) != len(relevant):
            raise ValueError(UNSUPPORTED)
        components = _allocate_line(snapshot, line)
        if set(components) != set(relevant.values()):
            raise ValueError(UNSUPPORTED)
        chosen_ids = {relevant[k] for k in chosen}
        parts = [item for sid, item in components.items() if sid in chosen_ids]
        partial = {k: line[k] for k in ('meter_id', 'meter_name', 'direction')}
        for field in ('intervals', 'physical_readings', 'physical_base_charges'):
            partial[field] = [deepcopy(row) for item in parts for row in item['line'][field]]
        for field in FIELDS:
            partial[field] = str(sum((Decimal(item['line'][field]) for item in parts), Decimal(0)))
        advances = {}
        for item in parts:
            for month, value in item['advances'].items():
                advances[month] = advances.get(month, Decimal(0)) + value
            bookings.extend(deepcopy(item['bookings']))
        partial['advance_groups'] = _group_rows(advances)
        add_compatibility_balance(partial)
        lines.append(partial)
    if not lines:
        raise ValueError('settlement_selection_empty')
    return {'version': result['version'], 'lines': lines,
            'balances': {d: str(sum(Decimal(l['balance']) for l in lines if l['direction'] == d)) for d in sorted({l['direction'] for l in lines})}}, bookings, proofs


def scope(snapshot, universe, identity_version=2):
    """Stable physical coverage plus shared payment/tariff evidence."""
    from .annual_selection import scope_snapshot
    from .settlement_selection import shared_scopes
    result = scope_snapshot(snapshot, shared_scopes(snapshot))
    result.update(version=2, logical_meter_directions=deepcopy(result['meter_directions']),
                  meter_directions={k: sorted(item['segments']) for k, item in universe.items()},
                  units=deepcopy(universe))
    if identity_version in (2, 3):
        result['identity_version'] = identity_version
    elif identity_version != 1:
        raise ValueError(UNSUPPORTED)
    return result


def prepare_source(snapshot, universe, selected):
    """Keep every reading of a selected logical chain for the rounding proof."""
    from .settlement_selection import select_meters, shared_scopes
    chosen = {universe[k]['meter_id'] for k in selected}
    result = deepcopy(select_meters(snapshot, set(snapshot['meter_directions_snapshot']) - chosen))
    result.pop('annual_scope_snapshot', None)
    relevant = [s for s in shared_scopes(snapshot) if chosen & set(s['meter_ids'])]
    if relevant:
        result['selected_advance_scopes_snapshot'] = relevant
    return result


def record(snapshot, source, readings, universe, selected, identity_version=2):
    """Create a partial result plus enough immutable evidence to re-verify it."""
    from .settlement_report import calculate_settlement, settlement_physical_pages
    if units(settlement_physical_pages(snapshot), identity_version) != universe:
        raise ValueError(UNSUPPORTED)
    selected = set(selected)
    if not selected or not selected < set(universe):
        raise ValueError('settlement_selection_empty')
    source = deepcopy(source)
    source.pop('annual_scope_snapshot', None)
    readings = [[str(v) for v in row] for row in readings]
    calculated = calculate_settlement(source, readings)
    result, bookings, _ = project(source, calculated, universe, selected)
    evidence = {'version': identity_version, 'selected': sorted(selected), 'total': len(universe),
                'scope': scope(snapshot, universe, identity_version), 'source': source, 'readings': readings}
    chosen = {universe[k]['meter_id'] for k in selected}
    output = {**deepcopy(source), 'result_snapshot': result, 'bookings_snapshot': bookings,
              'meter_selection_snapshot': {'selected': sorted(chosen), 'total': len(snapshot['meter_directions_snapshot'])},
              'physical_selection_snapshot': evidence}
    if snapshot['settlement_type'] == 'annual':
        output['annual_scope_snapshot'] = deepcopy(evidence['scope'])
    return output


def validate_record(row):
    """Validate persisted/imported physical coverage against the canonical engine."""
    from .settlement_report import calculate_settlement, settlement_physical_pages
    from .annual_selection import pairs, scope_snapshot
    e = row.get('physical_selection_snapshot')
    if not isinstance(e, dict) or type(e.get('version')) is not int or e['version'] not in (1, 2, 3):
        raise ValueError(UNSUPPORTED)
    basis, source = e['scope'], e['source']
    if basis.get('identity_version', 1) != e['version']:
        raise ValueError(UNSUPPORTED)
    universe = basis['units']
    selected = set(e['selected'])
    if (basis.get('version') != 2 or not selected or not selected < set(universe)
            or len(e['selected']) != len(selected) or e['total'] != len(universe)
            or basis['meter_directions'] != {k: sorted(v['segments']) for k, v in universe.items()}
            or (row['settlement_type'] == 'annual' and row.get('annual_scope_snapshot') != basis)
            or (row['settlement_type'] != 'annual' and 'annual_scope_snapshot' in row)):
        raise ValueError(UNSUPPORTED)
    logical = pairs(basis['logical_meter_directions'])
    if logical != {(v['meter_id'], d) for v in universe.values() for d in v['segments']}:
        raise ValueError(UNSUPPORTED)
    chosen = {universe[k]['meter_id'] for k in selected}
    if row.get('meter_selection_snapshot') != {'selected': sorted(chosen), 'total': len(basis['logical_meter_directions'])}:
        raise ValueError(UNSUPPORTED)
    if (set(source['meter_directions_snapshot']) != chosen
            or units(settlement_physical_pages(source), e['version']) != {k:v for k,v in universe.items() if v['meter_id'] in chosen}):
        raise ValueError(UNSUPPORTED)
    expected_scopes = [s for s in basis['shared_advances'] if set(s['meter_ids']) & chosen]
    from .temporal_advances import KEY, relevant
    if source.get(KEY, []) != relevant(basis.get(KEY, []),chosen):
        raise ValueError('settlement_selection_shared')
    if (source.get('selected_advance_scopes_snapshot', []) != expected_scopes
            or scope_snapshot(source, expected_scopes)['tariffs'] != basis['tariffs']):
        raise ValueError('settlement_selection_shared')
    for key, value in source.items():
        if key not in ('bookings_snapshot', 'meter_selection_snapshot') and row.get(key) != value:
            raise ValueError(UNSUPPORTED)
    result, bookings, proofs = project(source, calculate_settlement(source, e['readings']), universe, selected)
    if row.get('result_snapshot') != result or row.get('bookings_snapshot') != bookings:
        raise ValueError('archive_result_missing')
    return {(key, d) for key in selected for d in universe[key]['segments']}, proofs


def compare_proofs(left, right):
    """Do not combine a chain whose underlying evidence changed between closures."""
    for mid in left.keys() & right.keys():
        for direction in left[mid].keys() & right[mid].keys():
            if left[mid][direction] != right[mid][direction]:
                raise ValueError('settlement_selection_shared')


def rollover(rows, seen, full):
    """Advance a logical reading anchor only when all its physical units closed."""
    basis = rows[0]['annual_scope_snapshot']
    universe = basis['units']
    complete = {(mid, d) for mid, directions in basis['logical_meter_directions'].items() for d in directions
                if {(key, d) for key, item in universe.items() if item['meter_id'] == mid and d in item['segments']} <= seen}
    proof = deepcopy(rows[0]['physical_selection_snapshot']['source'])
    proof.pop('meter_selection_snapshot', None)
    proof['annual_scope_snapshot'] = deepcopy(basis)
    proof['partial_annual_archive_ids'] = sorted(str(row['id']) for row in rows)
    proof['partial_annual_complete'] = seen == full
    meter_sources, lines, periods, windows = {}, {}, {}, {}
    for row in rows:
        _, evidence = validate_record(row)
        source = row['physical_selection_snapshot']['source']
        for m in source['meters_snapshot']:
            meter_sources[str(m['id'])] = deepcopy(m)
        for mid, directions in evidence.items():
            for d, line in directions.items():
                if (mid, d) in complete:
                    if (mid,d) in lines and lines[mid,d] != line:
                        raise ValueError('settlement_selection_shared')
                    lines[mid,d] = deepcopy(line)
        for item in source.get('physical_meter_periods_snapshot', []):
            if (str(item['meter_id']), item['direction']) in complete:
                periods[str(item['id'])] = deepcopy(item)
        for item in source.get('assignment_windows_snapshot', []):
            if (str(item['meter_id']), item['direction']) in complete:
                windows[(str(item['meter_id']),item['direction'],item['start'])] = deepcopy(item)
    if set(lines) != complete:
        raise ValueError('archive_result_missing')
    mapping = {mid: sorted(d for m,d in complete if m==mid) for mid in sorted({m for m,d in complete})}
    proof['meter_directions_snapshot'] = mapping
    proof['meters_snapshot'] = [meter_sources[mid] for mid in mapping]
    proof['physical_meter_periods_snapshot'] = list(periods.values())
    if windows:
        proof['assignment_windows_snapshot'] = list(windows.values())
    else:
        proof.pop('assignment_windows_snapshot', None)
    proof['result_snapshot'] = {'lines': list(lines.values()), 'balances': {d: str(sum(Decimal(l['balance']) for l in lines.values() if l['direction']==d)) for d in sorted({d for _,d in complete})}}
    proof['bookings_snapshot'] = [deepcopy(b) for row in rows for b in row.get('bookings_snapshot', []) if (str(b['meter_id']),b['direction']) in complete]
    return proof


def verify_fresh(row, fresh):
    """Recheck unfiltered sources under the serialized SQLite write lock."""
    from .settlement_report import settlement_physical_pages
    evidence = row['physical_selection_snapshot']
    identity_version = evidence['version']
    universe = units(settlement_physical_pages(fresh), identity_version)
    selected = set(evidence['selected'])
    if scope(fresh, universe, identity_version) != evidence['scope']:
        raise ValueError('assignment_changed')
    expected = prepare_source(fresh, universe, selected)
    actual = evidence['source']
    for key, value in expected.items():
        if key == 'physical_meter_periods_snapshot':
            def identity(rows):
                return [{k:v for k,v in r.items() if k not in ('start_reading','end_reading')} for r in rows]
            if identity(actual.get(key, [])) != identity(value):
                raise ValueError('assignment_changed')
        elif actual.get(key) != value:
            raise ValueError('assignment_changed')


def prior_page_values(page, proofs):
    """Restore the full frozen boundary values of a previously closed chain."""
    if not page.get('segment'):
        return None
    line = proofs.get(str(page['meter_id']), {}).get(page['direction'])
    if not line:
        return None
    sid = str(page['segment']['id'])
    parts = [p for p in line.get('physical_tariff_slices', []) if p['segment_id']==sid
             and page['start'] <= p['start'] <= p['end'] <= page['end']]
    if not parts:
        return None
    boundary = {p['tariff_start']:p['opening'] for p in parts[1:]}
    # The tariff boundary is the previous slice's closing reading. If a
    # boundary is on the physical removal day, the last old slice has it.
    for p in parts:
        boundary.setdefault(p['tariff_start'], p['opening'])
    if any(d not in boundary for d in page['boundaries']):
        return None
    return [parts[0]['opening'], *[boundary[d] for d in page['boundaries']], parts[-1]['closing']]

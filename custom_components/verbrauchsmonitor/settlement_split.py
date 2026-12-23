"""Atomic report partition planning using frozen tariffs and financial evidence.

This path partitions a complete non-windowed report at an explicitly
confirmed calendar-day boundary. Physical exchanges use the archived register
chain; dated contract-assignment windows still require a separate planner. It never
updates the ledger, sensor stores, contracts or live billing references.
"""
from copy import deepcopy
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from .measurement_validation import parse_reading
from .pricing import tariff_intervals
from .settlement_lifecycle import annual_final, period_key
from .settlement_report import (calculate_settlement, settlement_reading_rows,
                                settlement_physical_pages, add_compatibility_balance)
from .ledger import build_monthly_advance_groups, calculate_customer_balance


def split_rows(original, split_day):
    """Return ordered register rows and known readings at an eligible split date."""
    _, start, end = period_key(original)
    split_day = date.fromisoformat(str(split_day))
    if (not annual_final(original) or not start < split_day <= end
            or 'register_epoch_snapshot' in original
            or original.get('assignment_windows_snapshot')
            or original.get('contract_only_bookings_snapshot')
            or original.get('result_snapshot', {}).get('incomplete_measurement_history')):
        raise ValueError('settlement_split_unsupported')
    lines = {(str(l['meter_id']), l['direction']): l for l in original['result_snapshot']['lines']}
    rows = settlement_reading_rows(original)
    if not rows or len(lines) != len(rows) or len(lines) != len(original['result_snapshot']['lines']):
        raise ValueError('settlement_split_unsupported')
    pages = settlement_physical_pages(original)
    result = []
    for mid, name, direction in rows:
        line = lines[mid, direction]
        if line.get('assignment_windows'):
            raise ValueError('settlement_split_unsupported')
        intervals = line['intervals']
        if not intervals or intervals[0]['start'] != start.isoformat() or intervals[-1]['end'] != end.isoformat():
            raise ValueError('settlement_split_unsupported')
        known = {}
        cursor = start
        for part in intervals:
            left, right = date.fromisoformat(part['start']), date.fromisoformat(part['end']) + timedelta(days=1)
            opening, closing = parse_reading(part['opening']), parse_reading(part['closing'])
            if left != cursor or right <= left or opening is None or closing is None or (left in known and known[left] != opening):
                raise ValueError('settlement_split_unsupported')
            known[left], known[right] = opening, closing
            cursor = right
        meter_pages = [page for page in pages if page['meter_id'] == mid and page['direction'] == direction]
        if not meter_pages:
            raise ValueError('settlement_split_unsupported')
        physical = line.get('physical_readings', [])
        if len(meter_pages) > 1:
            if len(physical) != len(meter_pages):
                raise ValueError('settlement_split_unsupported')
            selected = None
            for page, evidence in zip(meter_pages, physical, strict=True):
                segment = page['segment']
                identity = str(segment.get('id') or ('installed:' + str(segment['installed_at']) if segment.get('installed_at') else 'removed:' + str(segment['removed_at'])))
                if (str(evidence.get('segment_id')) != identity or evidence['start'] != page['start']
                        or evidence['end'] != page['end']
                        or evidence.get('meter_number', '') != (segment.get('physical_meter_number') or '')):
                    raise ValueError('settlement_split_unsupported')
                opening, closing = parse_reading(evidence['opening']), parse_reading(evidence['closing'])
                if (opening is None or closing is None or closing < opening
                        or Decimal(evidence['energy_kwh']) != closing - opening
                        or (not page['first'] and opening != parse_reading(segment.get('start_reading')))
                        or (not page['last'] and closing != parse_reading(segment.get('end_reading')))):
                    raise ValueError('settlement_split_unsupported')
                # Calendar boundaries on the exchange day precede the exchange.
                if date.fromisoformat(page['start']) < split_day <= date.fromisoformat(page['end']):
                    if selected is not None:
                        raise ValueError('settlement_split_unsupported')
                    inside = [date.fromisoformat(d) for d in page['boundaries']]
                    preceding = [d for d in inside if d < split_day]
                    following = [d for d in inside if d > split_day]
                    selected = (known[max(preceding)] if preceding else opening,
                                known[min(following)] if following else closing,
                                evidence.get('meter_number') or '')
            if selected is None:
                raise ValueError('settlement_split_unsupported')
            lower, upper, number = selected
        else:
            if any(parse_reading(p['closing']) < parse_reading(p['opening']) for p in intervals):
                raise ValueError('settlement_split_unsupported')
            before, after = max(d for d in known if d < split_day), min(d for d in known if d > split_day)
            lower, upper = known[before], known[after]
            number = physical[0].get('meter_number','') if len(physical) == 1 else ''
        if lower > upper or (split_day in known and not lower <= known[split_day] <= upper):
            raise ValueError('settlement_split_unsupported')
        result.append({'meter_id': mid, 'meter_name': name, 'direction': direction,
                       'known': known, 'value': known.get(split_day), 'min': lower, 'max': upper,
                       'meter_number': number})
    return result


def _child(original, start, end):
    """Copy source evidence, with non-overlapping payment and observation dates."""
    excluded = {'id','created_at','settlement_number','result_snapshot','lifecycle','automatic',
                'reading_provenance','boundary_batch_snapshot','coordinated_history_snapshot','replaces_settlement_id','replaces_settlement_number','split_boundary_snapshot','split_advance_amounts_snapshot','directional_documents_snapshot'}
    child = {k:deepcopy(v) for k,v in original.items() if k not in excluded}
    left, right = start.isoformat(), end.isoformat()
    child.update(period_start=left, period_end=right)
    for key in ('bookings_snapshot','advance_bookings_snapshot'):
        if key in child:
            child[key] = [row for row in child[key] if left <= str(row['date'])[:10] <= right]
    if 'monthly_advances_snapshot' in child:
        child['monthly_advances_snapshot'] = [row for row in child['monthly_advances_snapshot'] if left[:7] <= row['month'] <= right[:7]]
    if 'advance_rates_snapshot' in child:
        child['advance_rates_snapshot'] = [row for row in child['advance_rates_snapshot'] if row['effective_from'][:7] <= right[:7]]
    if 'manual_observations_snapshot' in child:
        child['manual_observations_snapshot'] = [row for row in child['manual_observations_snapshot'] if left <= row['observed_at'][:10] <= right]
    return child


_TOTALS = ('energy_kwh','energy_amount','base_amount','advances','advances_due','payments','credits','charges','corrections','balance')


def _line_index(row):
    return {(str(line['meter_id']),line['direction']):line for line in row['result_snapshot']['lines']}


def _partition_intervals(original, left, right):
    """Associate each child interval with exactly one frozen tariff interval."""
    remaining = list(left['intervals']) + list(right['intervals'])
    for old in original['intervals']:
        parts = []
        while remaining and remaining[0]['start'] <= old['end']:
            part = remaining.pop(0)
            if not old['start'] <= part['start'] <= part['end'] <= old['end']:
                raise ValueError('settlement_split_unsupported')
            parts.append(part)
        if (len(parts) not in (1, 2) or parts[0]['start'] != old['start'] or parts[-1]['end'] != old['end']
                or Decimal(parts[0]['opening']) != Decimal(old['opening'])
                or Decimal(parts[-1]['closing']) != Decimal(old['closing'])
                or any(Decimal(part[field]) != Decimal(old[field]) for part in parts for field in ('vat_rate','gross_ct_kwh'))
                or sum(Decimal(part['energy_kwh']) for part in parts) != Decimal(old['energy_kwh'])):
            raise ValueError('settlement_split_totals')
        if len(parts) == 2 and (date.fromisoformat(parts[0]['end']) + timedelta(days=1) != date.fromisoformat(parts[1]['start'])
                               or Decimal(parts[0]['closing']) != Decimal(parts[1]['opening'])):
            raise ValueError('settlement_boundary_changed')
        yield old, parts
    if remaining:
        raise ValueError('settlement_split_unsupported')


def _validate_physical_partition(original, left, right):
    """Prove that every physical installation retains its original energy."""
    physical = original.get('physical_readings') or []
    if not physical:
        return
    merged = []
    for part in left.get('physical_readings', []) + right.get('physical_readings', []):
        if merged and part['segment_id'] == merged[-1]['segment_id']:
            previous = merged[-1]
            if (previous['meter_number'] != part['meter_number']
                    or Decimal(previous['closing']) != Decimal(part['opening'])
                    or date.fromisoformat(previous['end']) + timedelta(days=1) != date.fromisoformat(part['start'])
                    or previous['replaced']):
                raise ValueError('settlement_boundary_changed')
            previous.update(end=part['end'], closing=part['closing'], replaced=part['replaced'],
                            energy_kwh=str(Decimal(previous['energy_kwh']) + Decimal(part['energy_kwh'])))
        else:
            merged.append(deepcopy(part))
    if len(merged) != len(physical):
        raise ValueError('settlement_boundary_changed')
    for old, new in zip(physical, merged, strict=True):
        if (any(old[k] != new[k] for k in ('segment_id','meter_number','start','end','replaced'))
                or any(Decimal(old[k]) != Decimal(new[k]) for k in ('opening','closing','energy_kwh'))):
            raise ValueError('settlement_boundary_changed')


def validate_split(original, children):
    """Verify partition coverage, continuity and conservation from frozen results."""
    if len(children) != 2:
        raise ValueError('settlement_split_unsupported')
    cid,start,end = period_key(original)
    c1,s1,e1 = period_key(children[0]); c2,s2,e2 = period_key(children[1])
    if c1 != cid or c2 != cid or s1 != start or e2 != end or e1 + timedelta(days=1) != s2:
        raise ValueError('settlement_split_unsupported')
    for child in children:
        for field in ('contract_snapshot','tariffs_snapshot','meters_snapshot','meter_directions_snapshot','physical_meter_periods_snapshot'):
            if child.get(field) != original.get(field):
                raise ValueError('settlement_boundary_changed')
    old, left, right = _line_index(original), _line_index(children[0]), _line_index(children[1])
    if not old or old.keys() != left.keys() or old.keys() != right.keys():
        raise ValueError('settlement_split_unsupported')
    boundary = children[0].get('split_boundary_snapshot')
    if not isinstance(boundary, list) or boundary != children[1].get('split_boundary_snapshot') or len(boundary) != len(old):
        raise ValueError('settlement_boundary_changed')
    for row, (mid, _, direction) in zip(boundary, settlement_reading_rows(original), strict=True):
        if (row.get('meter_id') != mid or row.get('direction') != direction or row.get('date') != s2.isoformat()
                or row.get('source') != 'confirmed'
                or parse_reading(row.get('value')) != parse_reading(right[mid, direction]['intervals'][0]['opening'])):
            raise ValueError('settlement_boundary_changed')
    for key, line in old.items():
        a, b = left[key], right[key]
        if (Decimal(a['intervals'][0]['opening']) != Decimal(line['intervals'][0]['opening'])
                or Decimal(a['intervals'][-1]['closing']) != Decimal(b['intervals'][0]['opening'])
                or Decimal(b['intervals'][-1]['closing']) != Decimal(line['intervals'][-1]['closing'])):
            raise ValueError('settlement_boundary_changed')
        if any(Decimal(str(a[field])) + Decimal(str(b[field])) != Decimal(str(line[field])) for field in _TOTALS):
            raise ValueError('settlement_split_totals')
        for old_part, parts in _partition_intervals(line, a, b):
            for field in ('energy_amount','base_amount'):
                if sum(Decimal(p[field]) for p in parts) != Decimal(old_part[field]):
                    raise ValueError('settlement_split_totals')
        _validate_physical_partition(line, a, b)
    for key in ('bookings_snapshot','advance_bookings_snapshot'):
        if key in original:
            expected = original[key]
            for child in children:
                if any(not child['period_start'] <= str(r['date'])[:10] <= child['period_end'] for r in child.get(key, [])):
                    raise ValueError('settlement_split_totals')
            actual = children[0].get(key,[]) + children[1].get(key,[])
            if len(expected)!=len(actual) or sorted(json.dumps(r,sort_keys=True) for r in expected) != sorted(json.dumps(r,sort_keys=True) for r in actual):
                raise ValueError('settlement_split_totals')
    if s2.day != 1 or original.get('split_advance_amounts_snapshot'):
        expected = deepcopy(children)
        _apply_frozen_advances(original, expected)
        for current, planned in zip(children, expected, strict=True):
            if current.get('split_advance_amounts_snapshot') != planned['split_advance_amounts_snapshot']:
                raise ValueError('settlement_split_totals')
            if any(_line_index(current)[key]['advance_groups'] != line['advance_groups']
                   or _line_index(current)[key]['advances'] != line['advances']
                   for key, line in _line_index(planned).items()):
                raise ValueError('settlement_split_totals')
    for direction, amount in original['result_snapshot']['balances'].items():
        if sum(Decimal(c['result_snapshot']['balances'][direction]) for c in children) != Decimal(amount):
            raise ValueError('settlement_split_totals')


def _frozen_advance_amounts(original, line):
    """Expand frozen monthly groups without reinterpreting a later booking.

    On a mid-month split, a payment booked after the cut may already have
    replaced the scheduled amount on the first day of that month. Preserve
    that decision from the original report rather than charging both parts.
    """
    cid, start, end = period_key(original)
    amounts = {}
    for group in line['advance_groups']:
        year, month = map(int, group['from_month'].split('-'))
        cursor = date(year, month, 1)
        last = date.fromisoformat(group['to_month'] + '-01')
        count = 0
        amount = Decimal(str(group['monthly_amount']))
        if (not amount.is_finite() or cursor < start.replace(day=1) or last > end.replace(day=1) or last < cursor):
            raise ValueError('settlement_split_totals')
        while cursor <= last:
            key = cursor.strftime('%Y-%m')
            if key in amounts:
                raise ValueError('settlement_split_totals')
            amounts[key] = amount
            count += 1
            if cursor == last:
                break
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        if count != group['count'] or amount * count != Decimal(str(group['total'])):
            raise ValueError('settlement_split_totals')
    booked = {}
    for row in original['bookings_snapshot']:
        if (str(row.get('meter_id')) != str(line['meter_id']) or row.get('direction') != line['direction']
                or row.get('booking_type') != 'advance' or row.get('status', 'assigned') != 'assigned'
                or (row.get('contract_id') and str(row['contract_id']) != cid)):
            continue
        day = date.fromisoformat(str(row['date'])[:10])
        if start <= day <= end:
            key = day.strftime('%Y-%m')
            booked[key] = booked.get(key, Decimal('0')) + Decimal(str(row['amount'])).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if any(amounts.get(key) != amount for key, amount in booked.items()):
        raise ValueError('settlement_split_totals')
    if sum(amounts.values(), Decimal('0')) != Decimal(line['advances']):
        raise ValueError('settlement_split_totals')
    # Recorded payments are assigned by booking date, not by scheduled month.
    return {key: str(Decimal('0') if key in booked else amount) for key, amount in amounts.items()}


def _apply_frozen_advances(original, children):
    """Freeze per-register monthly decisions and calculate child groups."""
    old = _line_index(original)
    amounts = {key: _frozen_advance_amounts(original, line) for key, line in old.items()}
    for child in children:
        child['split_advance_amounts_snapshot'] = [
            {'meter_id': mid, 'direction': direction, 'amounts': values}
            for (mid, direction), values in amounts.items()
        ]
        _, start, end = period_key(child)
        for key, line in _line_index(child).items():
            bookings = [row for row in child['bookings_snapshot']
                        if str(row.get('meter_id')) == key[0] and row.get('direction') == key[1]
                        and (not row.get('contract_id') or str(row['contract_id']) == str(child['contract_id']))]
            line['advance_groups'] = build_monthly_advance_groups(period_start=start, as_of=end,
                bookings=bookings, monthly_amounts=amounts[key])
            line['advances'] = str(sum((Decimal(str(g['total'])) for g in line['advance_groups']), Decimal('0.00')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _refresh_balance(line):
    """Update all compatibility fields after an explicitly recorded adjustment."""
    line['balance'] = str(calculate_customer_balance(direction=line['direction'],energy_amount=line['energy_amount'],base_amount=line['base_amount'],
        advances=line['advances'],additional_payments=line['payments'],credits=line['credits'],extra_charges=line['charges'],corrections=line['corrections']))
    add_compatibility_balance(line)


def plan_split(original, split_day, readings):
    """Calculate two independent reports, carrying a residual cent explicitly.

    ``readings`` is in canonical settlement row order. Existing tariff readings
    cannot be changed. All old per-register financial totals must reconcile.
    A divided tariff interval may need a cent adjustment, assigned to one
    section of the same tariff and explicitly recorded in the report.
    """
    rows = split_rows(original, split_day)
    split_day = date.fromisoformat(str(split_day))
    _,start,end = period_key(original)
    if len(rows) != len(readings):
        raise ValueError('settlement_split_readings')
    boundary = []
    for row, raw in zip(rows, readings, strict=True):
        value = parse_reading(str(raw).strip().replace(',','.'))
        if value is None or not row['min'] <= value <= row['max'] or (row['value'] is not None and row['value'] != value):
            raise ValueError('settlement_split_readings')
        row['known'][split_day] = value
        boundary.append({'meter_id':row['meter_id'],'direction':row['direction'],'date':split_day.isoformat(),'value':str(value),'source':'confirmed'})
    children = []
    for left,right in ((start,split_day-timedelta(days=1)),(split_day,end)):
        child = _child(original,left,right)
        intervals = tariff_intervals(child['contract_snapshot'],child['tariffs_snapshot'],left,right)
        values = [[r['known'][left],*(r['known'][stop] for _,stop,_ in intervals)] for r in rows]
        child['split_boundary_snapshot'] = deepcopy(boundary)
        child['result_snapshot'] = calculate_settlement(child, values)
        children.append(child)
    if split_day.day != 1 or original.get('split_advance_amounts_snapshot'):
        _apply_frozen_advances(original, children)
    old, a, b = _line_index(original), _line_index(children[0]), _line_index(children[1])
    for key, line in old.items():
        left,right = a[key],b[key]
        for old_part, parts in _partition_intervals(line, left, right):
            for field in ('energy_amount','base_amount'):
                label = 'split_'+field+'_rounding'
                inherited = Decimal(old_part.get(label, '0'))
                residual = Decimal(old_part[field]) - sum(Decimal(part[field]) for part in parts)
                if abs(residual - inherited) > (Decimal('0.01') if len(parts) == 2 else Decimal('0')):
                    raise ValueError('settlement_split_totals')
                if residual:
                    # Prefer the later section. If a rounded zero cannot absorb
                    # a negative cent, use the earlier section of the same tariff.
                    sign = -1 if key[1] == 'feed_in' and field == 'base_amount' else 1
                    target = next((p for p in reversed(parts) if sign * (Decimal(p[field]) + residual) >= 0), None)
                    if target is None:
                        raise ValueError('settlement_split_totals')
                    target[field] = str(Decimal(target[field]) + residual)
                    target[label] = str(residual)
        for child_line in (left, right):
            for field in ('energy_amount', 'base_amount'):
                child_line[field] = str(sum((Decimal(part[field]) for part in child_line['intervals']), Decimal('0.00')))
        _refresh_balance(left)
        _refresh_balance(right)
    for child, lines in zip(children, (a, b), strict=True):
        child['result_snapshot']['balances'] = {d:str(sum(Decimal(line['balance']) for line in lines.values() if line['direction']==d)) for d in original['result_snapshot']['balances']}
    from .settlement_report import freeze_physical_base_charges
    for child in children:
        freeze_physical_base_charges(child, child["result_snapshot"])
    validate_split(original,children)
    return children

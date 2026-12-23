"""Atomic correction of shared reading boundaries between complete annual reports.

The external dates/readings, physical exchange evidence, tariff snapshots and
financial evidence remain unchanged. No ledger or live baseline is rebased.
Contradictory archive endpoints may be corrected with explicit evidence if
the same physical register is independently identified on both sides.
Unproven device identity, scoped or dated assignment reports fail closed.
"""
from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
import json
from threading import Lock
from datetime import date, timedelta
from decimal import Decimal
from .measurement_validation import parse_reading
from .settlement_lifecycle import annual_final, period_key
from .settlement_report import calculate_settlement, settlement_reading_rows, settlement_physical_pages

PROOF = 'boundary_batch_snapshot'
_ADMIN = {'id', 'created_at', 'settlement_number', 'lifecycle', 'replaces_settlement_id',
          'replaces_settlement_number', 'automatic', 'reading_provenance',
          'directional_documents_snapshot', 'coordinated_history_snapshot', PROOF}
_UNSUPPORTED = {'annual_scope_snapshot', 'physical_selection_snapshot', 'meter_selection_snapshot',
                'assignment_windows_snapshot', 'split_boundary_snapshot', 'split_advance_amounts_snapshot',
                'contract_only_bookings_snapshot', 'partial_annual_archive_ids', 'partial_annual_complete', 'register_epoch_snapshot'}
_FINANCIAL = ('base_amount', 'advances', 'advances_due', 'payments', 'credits', 'charges', 'corrections')
# A bounded transient digest cache avoids recalculating every historical batch
# on each ordinary ledger read. It never limits stored reports or corrections.
_VALIDATED = OrderedDict()
_VALIDATION_LOCK = Lock()


def _cached(digest):
    with _VALIDATION_LOCK:
        if digest in _VALIDATED:
            _VALIDATED.move_to_end(digest)
            return True
    return False


def _remember(digest):
    with _VALIDATION_LOCK:
        _VALIDATED[digest] = None
        _VALIDATED.move_to_end(digest)
        while len(_VALIDATED)>32:
            _VALIDATED.popitem(last=False)



def _error():
    return ValueError('settlement_batch_unsupported')


def _source(row):
    return {k: deepcopy(v) for k, v in row.items() if k not in _ADMIN | {'result_snapshot'}}


def _lines(row):
    return {(str(line['meter_id']), line['direction']): line for line in row['result_snapshot']['lines']}


def _values(row):
    lines = _lines(row)
    order = settlement_reading_rows(row)
    if not order or len(order) != len(lines) or len(lines) != len(row['result_snapshot']['lines']):
        raise _error()
    result = []
    for mid, _, direction in order:
        intervals = lines[mid, direction]['intervals']
        if not intervals:
            raise _error()
        values = [intervals[0]['opening'], *[p['closing'] for p in intervals]]
        if any(parse_reading(v) is None for v in values):
            raise _error()
        result.append(values)
    # Reject historical calculation versions/evidence that cannot be replayed
    # exactly. Never silently recalculate them under newer rules.
    if calculate_settlement(_source(row), result) != row['result_snapshot']:
        raise _error()
    return result


def _identity(row, page, day):
    """Use explicit register/installation evidence, not timestamp coincidence."""
    segment = page.get('segment')
    if segment is None:
        candidates = [s for s in row.get('physical_meter_periods_snapshot', [])
                      if str(s.get('meter_id')) == page['meter_id'] and s.get('direction') == page['direction']
                      and str(s.get('installed_at') or '')[:10] <= page['start']
                      and (not s.get('removed_at') or str(s['removed_at'])[:10] >= page['end'])]
        if len(candidates)>1:
            raise _error()
        if candidates:
            segment = candidates[0]
    if segment is not None:
        identity = segment.get('physical_installation_id') or segment.get('installation_id') or segment.get('id')
        # Day-of-exchange boundaries need their own predecessor/successor proof.
        if not identity or any(str(segment.get(k) or '')[:10] == day for k in ('installed_at','removed_at')):
            raise _error()
        return ('segment', str(identity), str(segment.get('id') or ''), str(segment.get('physical_meter_number') or ''))
    meter = next(m for m in row['meters_snapshot'] if str(m['id']) == page['meter_id'])
    direction = page['direction']
    # A legacy logical register without a physical segment is acceptable only
    # with a recorded serial, installation date and unchanged source identity.
    # A bare HA entity or identical serial alone is not device evidence.
    serial, installed, entity = meter.get('meter_number'), meter.get('installed_at'), meter.get(f'{direction}_entity')
    if not serial or not installed or not entity or str(installed)[:10] >= day:
        raise _error()
    if any(str(c.get('date') or c.get('timestamp') or '')[:10] == day for c in meter.get('meter_changes', [])):
        raise _error()
    return ('legacy', str(serial), str(installed), str(entity))


def _ordered(originals):
    if not isinstance(originals, list) or len(originals) < 2:
        raise _error()
    rows = sorted(originals, key=lambda row: period_key(row)[1])
    if len({r.get('id') for r in rows}) != len(rows):
        raise _error()
    for row in rows:
        if (not row.get('id') or not annual_final(row) or any(row.get(k) for k in _UNSUPPORTED)
                or 'assignment_windows_snapshot' in row or not row.get('result_snapshot')
                or row['result_snapshot'].get('incomplete_measurement_history')):
            raise _error()
        _values(row)
    for left,right in zip(rows, rows[1:]):
        if period_key(left)[2] + timedelta(days=1) != period_key(right)[1]:
            raise _error()
    if len({period_key(row)[0] for row in rows}) > 1:
        _validate_contract_chain(rows)
    return rows


def _validate_contract_chain(rows):
    """For a cross-contract chain, require frozen, unambiguous contract coverage.

    Shared readings are corrected, not dates, contract ownership or payments.
    Financial records must not occur in more than one selected original.
    """
    from .settlement import assignment_link, conflicting_assignment_ids, contract_billing_directions
    booked = set()
    for row in rows:
        cid, start, end = period_key(row)
        contract = row['contract_snapshot']
        if (str(contract.get('id')) != cid or not contract.get('contract_start')
                or date.fromisoformat(contract['contract_start']) > start
                or (contract.get('contract_end') and date.fromisoformat(contract['contract_end']) < end)):
            raise _error()
        for meter in row['meters_snapshot']:
            for direction in row['meter_directions_snapshot'][str(meter['id'])]:
                if (assignment_link(meter, direction) != cid or conflicting_assignment_ids(meter)
                        or direction not in contract_billing_directions(contract)):
                    raise _error()
        for booking in row.get('bookings_snapshot', []):
            ident = booking.get('id')
            if not ident or ident in booked or str(booking.get('contract_id')) != cid:
                raise _error()
            booked.add(ident)



def boundary_rows(originals):
    """Return deterministic, explicitly identified editable reading boundaries."""
    rows = _ordered(originals)
    result = []
    for left, right in zip(rows, rows[1:]):
        day = right['period_start']
        a, b = _lines(left), _lines(right)
        if a.keys() != b.keys():
            raise _error()
        ap = {(p['meter_id'], p['direction']):p for p in settlement_physical_pages(left) if p['last']}
        bp = {(p['meter_id'], p['direction']):p for p in settlement_physical_pages(right) if p['first']}
        if ap.keys() != a.keys() or bp.keys() != a.keys():
            raise _error()
        for mid, direction in sorted(a):
            key = mid, direction
            before, after = a[key]['intervals'][-1], b[key]['intervals'][0]
            old = parse_reading(before['closing'])
            next_opening = parse_reading(after['opening'])
            if old is None or next_opening is None or _identity(left,ap[key],day) != _identity(right,bp[key],day):
                raise _error()
            item = dict(date=day, meter_id=mid, direction=direction,
                        meter_name=a[key]['meter_name'], value=str(old))
            if old != next_opening:
                # No preferred value: both originals are contradictory.
                item.update(value=None, previous_closing=str(old), next_opening=str(next_opening))
            result.append(item)
    return result


def plan_batch(originals, readings, reason):
    """Recalculate all reports using only confirmed shared boundary readings."""
    rows = _ordered(originals)
    editable = boundary_rows(rows)
    reason = reason.strip() if isinstance(reason,str) else ''
    if not reason or not isinstance(readings,list) or len(readings)!=len(editable):
        raise _error()
    evidence = []
    for item, value in zip(editable, readings, strict=True):
        value = parse_reading(value.replace(',', '.') if isinstance(value,str) else value)
        if value is None:
            raise _error()
        evidence.append({k:item[k] for k in ('date','meter_id','direction')} | {'value':str(value), 'source':'confirmed'})
    if all(item['value'] is not None and Decimal(item['value']) == Decimal(row['value']) for item,row in zip(editable,evidence,strict=True)):
        raise _error()
    boundaries = {(e['date'],e['meter_id'],e['direction']): e['value'] for e in evidence}
    cross_contract = len({period_key(r)[0] for r in rows}) > 1
    conflicts = [item for item in editable if item['value'] is None]
    version = (4 if cross_contract else 3) if conflicts else (2 if cross_contract else 1)
    proof = dict(version=version, parents=[r['id'] for r in rows], boundaries=evidence, reason=reason)
    if conflicts:
        proof['conflicts'] = [{k:item[k] for k in ('date','meter_id','direction','previous_closing','next_opening')} for item in conflicts]
    # Correcting a gap or overlap changes the aggregate by exactly the
    # previously contradictory difference, never by an estimated quantity.
    delta = {}
    for item in conflicts:
        key = item['meter_id'], item['direction']
        delta[key] = delta.get(key, Decimal(0)) + Decimal(item['next_opening']) - Decimal(item['previous_closing'])
    corrected = []
    before_energy, after_energy = {}, {}
    for old in rows:
        source = _source(old)
        values = _values(old)
        order = settlement_reading_rows(old)
        end = (period_key(old)[2]+timedelta(days=1)).isoformat()
        for (mid,_,direction), value in zip(order, values, strict=True):
            value[0] = boundaries.get((old['period_start'],mid,direction),value[0])
            value[-1] = boundaries.get((end,mid,direction),value[-1])
        new = {**source, 'result_snapshot':calculate_settlement(source, values), PROOF:deepcopy(proof)}
        a,b = _lines(old),_lines(new)
        if a.keys()!=b.keys():
            raise _error()
        for key in a:
            if any(Decimal(a[key][f])!=Decimal(b[key][f]) for f in _FINANCIAL):
                raise _error()
            before_energy[key] = before_energy.get(key,Decimal(0))+Decimal(a[key]['energy_kwh'])
            after_energy[key] = after_energy.get(key,Decimal(0))+Decimal(b[key]['energy_kwh'])
        corrected.append(new)
    if before_energy.keys()!=after_energy.keys() or any(after_energy[key]-before_energy[key]!=delta.get(key,Decimal(0)) for key in before_energy):
        raise _error()
    return corrected


def equivalent(expected, actual):
    """Compare immutable content, including the complete correction proof."""
    return expected == {k:v for k,v in actual.items() if k not in _ADMIN - {PROOF}}


def validate_batches(records):
    """Rebuild each imported batch from its preserved parents; reject orphans."""
    by_id = {r['id']:r for r in records if r.get('id')}
    seen = set()
    for row in records:
        if PROOF not in row:
            continue
        proof = row[PROOF]
        if not isinstance(proof,dict) or proof.get('version') not in (1, 2, 3, 4):
            raise _error()
        keys = {'version','parents','boundaries','reason'} | ({'conflicts'} if proof['version'] in (3,4) else set())
        if set(proof)!=keys:
            raise _error()
        parents = tuple(proof['parents'])
        parent = by_id.get(row.get('replaces_settlement_id'))
        if not parent or parent['id'] not in parents or (parent.get('lifecycle') or {}).get('replacement_id') != row.get('id'):
            raise _error()
        if parents in seen:
            continue
        seen.add(parents)
        originals = [by_id[i] for i in parents]
        actuals = []
        for parent in originals:
            event = parent.get('lifecycle') or {}
            actual = by_id.get(event.get('replacement_id'))
            if (not actual or actual.get(PROOF)!=proof or actual.get('replaces_settlement_id')!=parent['id']
                    or event.get('reason')!=proof['reason']):
                raise _error()
            actuals.append(actual)
        digest = sha256(json.dumps([originals,actuals],sort_keys=True,allow_nan=False,separators=(',',':')).encode()).digest()
        if not _cached(digest):
            planned = plan_batch(originals,[b['value'] for b in proof['boundaries']],proof['reason'])
            if any(not equivalent(expected,actual) for expected,actual in zip(planned,actuals,strict=True)):
                raise _error()
            _remember(digest)

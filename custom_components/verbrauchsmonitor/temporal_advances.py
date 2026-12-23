"""Versioned, evidence-based shared advance membership.

Only an explicitly confirmed logical transition enables the temporal policy.
Frozen older reports continue to use their original ownership rule. The
calendar-month first day is the due date; no actual ledger entry is invented.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from .accounting_ownership import billing_scope_key, owner_rank

KEY = 'temporal_advance_scopes_snapshot'
RANK_KEY = 'temporal_advance_member_ranks'


def freeze_ranks(meter, direction, contracts):
    """Persist default-owner rank per dated assignment, independent of later source changes."""
    from .assignment_history import timeline
    records = meter.setdefault(RANK_KEY, [])
    for row in timeline(meter,direction):
        if row['contract_id'] not in contracts:
            continue
        key = (row['contract_id'], direction, row['start'])
        matches = [r for r in records if (r['contract_id'],r['direction'],r['assignment_start'])==key]
        if len(matches)>1:
            raise ValueError('Duplicate temporal rank evidence')
        if not matches:
            source = row.get('meter_snapshot') or meter
            records.append(dict(contract_id=key[0],direction=direction,assignment_start=key[2],
                                rank=list(owner_rank(source,direction)[1:])))
    records.sort(key=lambda r:(r['contract_id'],r['direction'],r['assignment_start']))


def _rank(meter, window, contract_id):
    matches = [r for r in meter.get(RANK_KEY,[]) if r['contract_id']==contract_id
               and r['direction']==window['direction'] and r['assignment_start']==window.get('assignment_start')]
    if len(matches)>1:
        raise ValueError('Duplicate temporal rank evidence')
    if matches:
        return matches[0]['rank']
    # A later member with no earlier ownership proof uses stable identity,
    # not a mutable acquisition-mode preference.
    return [False,False,str(meter['id'])]


def scopes(snapshot):
    """Freeze complete verified membership windows and historical owner ranks."""
    groups = {}
    for meter in snapshot['meters_snapshot']:
        if billing_scope_key(meter)[0] != 'contract':
            continue
        for direction in snapshot['meter_directions_snapshot'][str(meter['id'])]:
            groups.setdefault(direction, []).append(meter)
    result = []
    contract_id = str(snapshot['contract_id'])
    for direction, members in sorted(groups.items()):
        if not any(r['contract_id']==contract_id and r['direction']==direction
                   for meter in members for r in meter.get(RANK_KEY, [])):
            continue
        ids = sorted(str(m['id']) for m in members)
        by_id = {str(m['id']):m for m in members}
        windows = []
        for window in snapshot.get('assignment_windows_snapshot', []):
            if window['direction'] != direction or str(window['meter_id']) not in ids:
                continue
            if not window.get('dated'):
                raise ValueError('Unverified temporal shared membership')
            rank = _rank(by_id[str(window['meter_id'])],window,contract_id)
            windows.append(dict(meter_id=str(window['meter_id']), start=window['start'],
                                end=window['end'], rank=list(rank)))
        scope = dict(version=1, direction=direction, meter_ids=ids,
                     windows=sorted(windows, key=lambda w: (w['meter_id'], w['start'])))
        validate(scope)
        result.append(scope)
    return result


def validate(scope):
    """Reject malformed or overlapping membership, including imported evidence."""
    if scope.get('version') != 1 or scope.get('direction') not in ('consumption','feed_in'):
        raise ValueError('Invalid temporal shared membership')
    ids = scope['meter_ids']
    if not isinstance(ids, list) or len(ids) < 1 or ids != sorted(set(ids)) or any(not isinstance(i,str) or not i for i in ids):
        raise ValueError('Invalid temporal shared membership')
    seen = {}
    for w in sorted(scope['windows'], key=lambda item:(item['meter_id'],item['start'])):
        mid, start, end, rank = w['meter_id'], date.fromisoformat(w['start']), date.fromisoformat(w['end']), w['rank']
        if (mid not in ids or end < start or (mid in seen and start <= seen[mid])
                or not isinstance(rank,list) or len(rank)!=3 or rank[-1]!=mid
                or any(type(v) is not bool for v in rank[:2])):
            raise ValueError('Invalid temporal shared membership')
        seen[mid] = end
    if set(seen)!=set(ids):
        raise ValueError('Incomplete temporal shared membership')


def for_member(snapshot, meter_id, direction):
    matches = [s for s in snapshot.get(KEY, []) if s['direction']==direction and str(meter_id) in s['meter_ids']]
    if len(matches)>1:
        raise ValueError('Overlapping temporal shared scopes')
    if matches:
        validate(matches[0])
        return matches[0]
    return None


def members_on(scope, day):
    """Return eligible members, ranked by the frozen historical source."""
    text = day.isoformat()
    return [w['meter_id'] for w in sorted((w for w in scope['windows'] if w['start']<=text<=w['end']), key=lambda w:w['rank'])]


def relevant(scopes, ids):
    """Preserve unselected members' evidence in partial reports."""
    return [deepcopy(s) for s in scopes if set(s['meter_ids']) & set(ids)]


def fingerprint(ledger):
    """Detect financial changes between preview and serialized commit."""
    rows = {k: sorted((json.dumps(r,sort_keys=True,default=str,allow_nan=False) for r in ledger.get(k,[])))
            for k in ('bookings','advance_rates','monthly_advances')}
    return sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()

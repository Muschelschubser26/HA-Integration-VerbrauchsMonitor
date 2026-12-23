"""Coordinated corrections of archived assignment windows and live baselines.

The supported scope is deliberately explicit: one logical register, complete
annual archives, a continuous physical installation, and frozen financial
sources. Only an explicitly documented period schedule may be corrected alongside the
archive. No financial terms, physical readings or payment records are edited.
New proof versions do not change the calculation of existing archives.
"""
from collections import OrderedDict
from threading import Lock
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from .assignment_history import KEY, DIRECTIONS, timeline, assignment_windows
from .measurement_validation import parse_reading
from .settlement_lifecycle import annual_final, lifecycle_state, period_key
from .settlement_batch_correction import _identity
from .settlement_report import (calculate_settlement, settlement_reading_rows,
                                settlement_physical_pages, assignment_window_snapshots)
from .pricing import tariff_intervals

MODE = 'coordinated_history'
PROOF = 'coordinated_history_snapshot'
POLICY = 'coordinated_dated_policy_version'
ERROR = 'coordinated_history_invalid'
_ADMIN = {'id','created_at','settlement_number','lifecycle','replaces_settlement_id',
          'replaces_settlement_number','automatic','reading_provenance',
          'directional_documents_snapshot','boundary_batch_snapshot',PROOF}
_UNSUPPORTED = ('annual_scope_snapshot','physical_selection_snapshot','meter_selection_snapshot',
                'split_boundary_snapshot','split_advance_amounts_snapshot','contract_only_bookings_snapshot',
                'partial_annual_archive_ids','partial_annual_complete','selected_advance_scopes_snapshot',
                'temporal_advance_scopes_snapshot','manual_observations_snapshot','register_epoch_snapshot')
_FINANCIAL = ('bookings_snapshot','monthly_advances_snapshot','advance_rates_snapshot')
_SCHEDULE = ('contract_start','contract_end','billing_period_start','billing_start','billing_period_months')
# Bounded in-memory verification cache, not a limit on historical records.
_VALIDATED = OrderedDict()
_VALIDATION_LOCK = Lock()


def require(condition):
    if not condition:
        raise ValueError(ERROR)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _reading(value):
    value = parse_reading(value.replace(',', '.') if isinstance(value,str) else value)
    require(value is not None)
    return value


def _day(value):
    day = date.fromisoformat(value)
    require(day.isoformat() == value)
    return day


def _source(row):
    return {k:deepcopy(v) for k,v in row.items() if k not in _ADMIN | {'result_snapshot'}}


def _meter(options, mid):
    matches=[m for m in options.get('meters',[]) if str(m.get('id'))==mid]
    require(len(matches)==1 and not matches[0].get('exchange_prepared'))
    return matches[0]


def _line(row, mid, direction):
    result=row.get('result_snapshot') or {}
    matches=[l for l in result.get('lines',[]) if str(l.get('meter_id'))==mid and l.get('direction')==direction] if isinstance(result,dict) else []
    return matches[0] if len(matches)==1 else None


def _geometry(window):
    return {k:v for k,v in window.items() if k!='meter_snapshot'}


def _windows(row):
    if 'assignment_windows_snapshot' in row:
        return row['assignment_windows_snapshot']
    return [{'start':row['period_start'],'end':row['period_end']}]


def _parts(row, line, window):
    parts=[p for p in line['intervals'] if window['start']<=p['start']<=p['end']<=window['end']]
    require(parts and parts[0]['start']==window['start'] and parts[-1]['end']==window['end'])
    require(all(_day(a['end'])+timedelta(days=1)==_day(b['start']) and _reading(a['closing'])==_reading(b['opening']) for a,b in zip(parts,parts[1:])))
    require(all(_reading(p['opening'])<=_reading(p['closing']) for p in parts))
    return parts


def _validate_original(row, mid, direction, boundary):
    require(row.get('id') and annual_final(row) and row.get('billing_policy_version',1)>=2
            and not any(row.get(k) for k in _UNSUPPORTED)
            and not row.get('result_snapshot',{}).get('incomplete_measurement_history'))
    require([(m,d) for m,_,d in settlement_reading_rows(row)]==[(mid,direction)])
    line=_line(row,mid,direction)
    require(line and len(row['result_snapshot']['lines'])==1)
    readings=[]
    for w in _windows(row):
        parts=_parts(row,line,w)
        readings.append([parts[0]['opening'],*[p['closing'] for p in parts]])
    require(calculate_settlement(_source(row),readings)==row['result_snapshot'])
    pages=settlement_physical_pages(row)
    require(len(pages)==len(_windows(row)) and all(p['first'] and p['last'] for p in pages))
    identities={_identity(row,p,boundary) for p in pages}
    require(len(identities)==1)
    return line,next(iter(identities))


def _known_readings(originals, mid, direction):
    known={}
    for row in originals:
        line=_line(row,mid,direction)
        for p in line['intervals']:
            for day,raw in ((p['start'],p['opening']),((_day(p['end'])+timedelta(days=1)).isoformat(),p['closing'])):
                value=_reading(raw)
                require(day not in known or known[day]==value)
                known[day]=value
    return known


def _row_values(source, known):
    children=assignment_window_snapshots(source) if 'assignment_windows_snapshot' in source else [source]
    result=[]
    for child in children:
        intervals=tariff_intervals(child['contract_snapshot'],child['tariffs_snapshot'],_day(child['period_start']),_day(child['period_end']))
        days=[intervals[0][0],*[part[1] for part in intervals]]
        require(all(d.isoformat() in known for d in days))
        values=[known[d.isoformat()] for d in days]
        require(all(a<=b for a,b in zip(values,values[1:])))
        result.append([str(v) for v in values])
    return result


def _change_baseline(meter, direction, old_day, old_value, new_day, new_value, at):
    marker=f'{direction}_baseline_period_start'; key=f'previous_{direction}_reading'
    require(meter.get(marker)==old_day and _reading(meter.get(key))==old_value)
    history=f'{direction}_baseline_history'; src=f'{direction}_baseline_source'; updated=f'{direction}_baseline_updated_at'
    meter[history]=[*meter.get(history,[]),dict(value=str(meter[key]),source=meter.get(src,'manual'),date=meter.get(updated),period_start=old_day)]
    meter.update({marker:new_day,key:str(new_value),src:'manual',updated:at.date().isoformat()})
    if meter.get('billing_period_start')==old_day:
        meter['billing_period_start']=new_day


def _with_schedule(contract, schedule):
    """Change only period geometry; preserve the frozen financial terms."""
    from .settlement import validate_contract_dates
    require(isinstance(schedule, dict) and not set(schedule)-set(_SCHEDULE))
    result = {k:deepcopy(v) for k,v in contract.items() if k not in _SCHEDULE}
    result.update(deepcopy(schedule))
    require(not validate_contract_dates(result))
    return result


def _outer_schedule(source, meter, schedule, command, initial):
    """A date correction must agree with the documented contract calendar.

    This is reconciliation of a separately confirmed period schedule, not
    permission to invent a new billing cycle or alter historical tariff terms.
    """
    from .settlement import historical_settlement_periods, settlement_periods
    old_day, new_day = command['boundary_date'], command['new_date']
    direction = command['direction']
    at = datetime.fromisoformat(command['at']).date()
    require(old_day != new_day and not source.get('physical_meter_periods_snapshot'))
    require(not source['contract_snapshot'].get('next_period_tariff'))
    contract = _with_schedule(source['contract_snapshot'], schedule)
    if initial:
        source['period_start'] = new_day
        first = contract.get('billing_period_start') or contract.get('billing_start') or contract.get('contract_start')
        require(new_day == first and contract.get('contract_start') == new_day)
    else:
        source['period_end'] = (_day(new_day)-timedelta(days=1)).isoformat()
    start,end = _day(source['period_start']),_day(source['period_end'])
    ended = historical_settlement_periods(contract,at)
    require((start,end) in ended)
    current = settlement_periods(contract,at).get('interim')
    require(current and current[0].isoformat() == meter.get(f'{direction}_baseline_period_start'))
    valid_starts = {a.isoformat() for a,_ in [*ended,current]}
    require(all(r.get('period_start') in valid_starts for r in meter.get(f'{direction}_baseline_history',[])))
    require(not any(str(c.get('date') or c.get('timestamp') or '')[:10] >= min(old_day,new_day)
                    and c.get(f'{direction}_reading') is not None for c in meter.get('meter_changes',[])))
    require(str(meter['installed_at'])[:10] < min(old_day,new_day))
    source['contract_snapshot'] = contract


def _plan(originals, before_meter, command, *, proof=None, schedule=None):
    """Recalculate archived results solely from preserved evidence and command."""
    require(set(command)-{'schedule'}=={'kind','meter_id','direction','boundary_date','new_date','reading','current_reading','reason','at'} and command['kind']=='coordinated')
    mid,direction=command['meter_id'],command['direction']; old_day,new_day=command['boundary_date'],command['new_date']
    old_date,new_date=_day(old_day),_day(new_day); new_value=_reading(command['reading'])
    at=datetime.fromisoformat(command['at']); reason=command['reason']
    require(at.utcoffset() is not None and new_date<=at.date() and direction in DIRECTIONS and mid==str(before_meter['id']))
    require(isinstance(reason,str) and reason.strip()==reason and bool(reason))
    require(originals and len({r['id'] for r in originals})==len(originals))
    require(all(_day(r['period_end']) < at.date() for r in originals))
    require(not before_meter.get('contract_assignment_history') and not before_meter.get('temporal_advance_member_ranks'))
    require(not any(e.get('mode')=='logical_topology' for e in before_meter.get('assignment_events',[])))
    identities={_validate_original(row,mid,direction,old_day)[1] for row in originals}
    require(len(identities)==1)
    known=_known_readings(originals,mid,direction)
    require(old_day in known)
    old_value=known[old_day]
    require(new_day!=old_day or new_value!=old_value)
    if new_day!=old_day and new_day in known:
        require(known[new_day]==new_value)
    known.pop(old_day);known[new_day]=new_value
    require(all(a<=b for a,b in zip([v for _,v in sorted(known.items())],[v for _,v in sorted(known.items())][1:])))
    meter=deepcopy(before_meter); meter.pop('assignment_events',None); rows=timeline(meter,direction)
    indexes=[i for i,r in enumerate(rows) if i and r['start']==old_day]
    dated=bool(indexes)
    sources=[]
    if proof is not None:
        schedule=proof.get('schedule')
    require((schedule is not None) == (not dated and old_day!=new_day))
    if 'schedule' in command:
        require(schedule is not None and command['schedule']==schedule)
    if dated:
        require(len(indexes)==1 and command['current_reading'] in (None,''))
        i=indexes[0]; left,right=rows[i-1:i+1]
        require(right.get('end') and not right.get('physical_exchange_id') and left['contract_id']!=right['contract_id'])
        require(not any(str(c.get('date') or c.get('timestamp') or '')[:10] >= left['start'] and str(c.get('date') or c.get('timestamp') or '')[:10] <= right['end'] and c.get(f'{direction}_reading') is not None for c in meter.get('meter_changes',[])))
        require(left['start']<new_day<right['end'] and _reading(left['opening'])<=new_value<=_reading(right['closing']))
        require(_reading(left['closing'])==old_value==_reading(right['opening']))
        old_left,old_right=deepcopy(left),deepcopy(right)
        left.update(end=new_day,closing=str(new_value));right.update(start=new_day,opening=str(new_value))
        # The closed historical snapshot can be anchored at a later annual
        # boundary. Only an exact matching assignment opening is rebased.
        snap=right['meter_snapshot']; marker=snap.get(f'{direction}_baseline_period_start')
        if marker==old_day:
            require(_reading(snap.get(f'previous_{direction}_reading'))==old_value)
            snap[f'{direction}_baseline_period_start']=new_day
            snap[f'previous_{direction}_reading']=str(new_value)
        elif marker:
            require(new_day<=marker<right['end'])
        timeline(meter,direction)
        old_count=[0,0]; new_count=[0,0]
        for original in originals:
            cid,start,end=period_key(original)
            require(original.get('assignment_windows_snapshot'))
            old_windows=assignment_windows(before_meter,direction,cid,start,end)
            require([_geometry(w) for w in old_windows]==[_geometry(w) for w in original['assignment_windows_snapshot']])
            windows=assignment_windows(meter,direction,cid,start,end)
            require(windows and len(windows)==len(old_windows))
            for idx,(previous,changed) in enumerate(((old_left,left),(old_right,right))):
                if cid==previous['contract_id']:
                    old_count[idx]+=sum(w['start']==previous['start'] and w['end']==(_day(previous['end'])-timedelta(days=1)).isoformat() for w in old_windows)
                    new_count[idx]+=sum(w['start']==changed['start'] and w['end']==(_day(changed['end'])-timedelta(days=1)).isoformat() for w in windows)
            source=_source(original)
            source['assignment_windows_snapshot']=windows
            source['meters_snapshot'][0][KEY]=deepcopy(meter[KEY])
            source[POLICY]=[[mid,direction]]
            sources.append(source)
        # Full old/new coverage of both adjacent assignments; no new gaps or
        # period-date changes are authorized by this particular operation.
        require(old_count==new_count==[1,1])
    else:
        # Outermost archived closing joined to the current running baseline.
        # Outer date changes require an independently confirmed schedule.
        require(len(originals)==1 and not rows)
        original=originals[0]; cid,start,end=period_key(original)
        initial = start==old_date
        require('assignment_windows_snapshot' not in original and (initial or end+timedelta(days=1)==old_date))
        require(str(meter.get(f'{direction}_contract_id') or meter.get('contract_id'))==cid)
        require(meter.get('meter_status','aktiv')=='aktiv' and _reading(command['current_reading'])>=new_value)
        old_meter=original['meters_snapshot'][0]
        require(all(meter.get(k)==old_meter.get(k) and meter.get(k) for k in ('meter_number','installed_at',f'{direction}_entity')))
        require(not any(str(c.get('date') or c.get('timestamp') or '')[:10]>=old_day and c.get(f'{direction}_reading') is not None for c in meter.get('meter_changes',[])))
        source=_source(original)
        if initial:
            # The first verified contractual opening can be corrected without
            # changing any later annual or current opening. Require its exact
            # archived baseline and an unambiguous historical reference.
            require(original['contract_snapshot'].get('contract_start')==old_day)
            require(str(meter.get(f'{direction}_baseline_period_start',''))>original['period_end'])
            require(not original.get('physical_meter_periods_snapshot'))
            require(_reading(command['current_reading'])>=max(known.values()))
            history=f'{direction}_baseline_history'
            rows=meter.get(history,[])
            matches=[r for r in rows if r.get('period_start')==old_day]
            require(len(matches)==1 and _reading(matches[0].get('value'))==old_value)
            require(all(str(r.get('period_start') or '')>=old_day for r in rows))
            require(not any(r is not matches[0] and r.get('period_start')==new_day for r in rows))
            matches[0].update(value=str(new_value),source='manual',date=at.date().isoformat(),period_start=new_day)
            snapshot=source['meters_snapshot'][0]
            require(snapshot.get(f'{direction}_baseline_period_start')==old_day and _reading(snapshot.get(f'previous_{direction}_reading'))==old_value)
            snapshot[f'previous_{direction}_reading']=str(new_value)
            snapshot[f'{direction}_baseline_period_start']=new_day
            snapshot[f'{direction}_baseline_source']='manual'
            snapshot[f'{direction}_baseline_updated_at']=at.date().isoformat()
        else:
            if old_day!=new_day:
                # The invalid boundary is kept in the immutable predecessor
                # and the proof, not inserted as another effective anchor.
                history=f'{direction}_baseline_history'
                saved=deepcopy(meter.get(history,[]))
                require(not any(r.get('period_start') in (old_day,new_day) for r in saved))
                _change_baseline(meter,direction,old_day,old_value,new_day,new_value,at)
                if history in before_meter:meter[history]=saved
                else:meter.pop(history,None)
            else:
                _change_baseline(meter,direction,old_day,old_value,new_day,new_value,at)
        if schedule is not None:
            require(not (before_meter.get('billing_period_start')==old_day and
                         any(before_meter.get(f'{d}_entity') for d in DIRECTIONS if d!=direction)))
            _outer_schedule(source,meter,schedule,command,initial)
        sources=[source]
    if proof is None:
        clean=deepcopy(before_meter);clean.pop('assignment_events',None)
        proof={'version':2 if schedule is not None else 1,'parents':[r['id'] for r in originals],'meter':clean,'command':deepcopy(command)}
        if schedule is not None:proof['schedule']=deepcopy(schedule)
    corrected=[]
    for old,source in zip(originals,sources,strict=True):
        result=calculate_settlement(source,_row_values(source,known))
        new={**source,'result_snapshot':result,PROOF:deepcopy(proof)}
        a,b=_line(old,mid,direction),_line(new,mid,direction)
        require(all(Decimal(a[k])==Decimal(b[k]) for k in ('payments','credits','charges','corrections')))
        corrected.append(new)
    before_energy=sum((Decimal(_line(r,mid,direction)['energy_kwh']) for r in originals),Decimal(0))
    after_energy=sum((Decimal(_line(r,mid,direction)['energy_kwh']) for r in corrected),Decimal(0))
    require(after_energy-before_energy==(Decimal(0) if dated else old_value-new_value if initial else new_value-old_value))
    return meter,corrected


def candidates(options,ledger):
    """Offer confirmed archive boundaries; detailed eligibility is checked in stage."""
    result={}
    for m in options.get('meters',[]):
        mid=str(m.get('id'))
        for d in DIRECTIONS:
            try:
                rows=timeline(m,d)
            except (ValueError,TypeError,KeyError):
                continue
            for row in rows[1:]:
                if row.get('end') and not row.get('physical_exchange_id'):
                    result[(mid,d,row['start'])]='dated'
            if rows:
                # Existing valid assignments can disagree with an independently
                # frozen invoice. Offer its original boundary for reconciliation.
                for archive in ledger.get('settlements',[]):
                    if not annual_final(archive) or lifecycle_state(archive)!='active' or not _line(archive,mid,d):continue
                    for w in archive.get('assignment_windows_snapshot',[]):
                        if w.get('meter_id')==mid and w.get('direction')==d:
                            for boundary in (w.get('assignment_start'),w.get('assignment_end')):
                                if boundary and any(r['start']<boundary and r.get('end') and boundary<r['end'] for r in rows):
                                    result.setdefault((mid,d,boundary),'archive')
            if not rows and m.get(f'{d}_baseline_period_start') and m.get(f'{d}_entity'):
                day=m[f'{d}_baseline_period_start']
                active = [r for r in ledger.get('settlements',[]) if annual_final(r) and lifecycle_state(r)!='superseded' and _line(r,mid,d)]
                if any(lifecycle_state(r)=='active' and (_day(r['period_end'])+timedelta(days=1)).isoformat()==day for r in active):
                    result[(mid,d,day)]='outer'
                if active:
                    first=min(active,key=lambda r:r['period_start'])
                    start=first['period_start']
                    if (lifecycle_state(first)=='active' and first.get('contract_snapshot',{}).get('contract_start')==start and
                            any(r.get('period_start')==start for r in m.get(f'{d}_baseline_history',[]))):
                        result[(mid,d,start)]='initial'
    return result


def verify_observations(options, command, runtime, zone):
    """Reject contradictory journal evidence without mutating observations.

    HA-local midnight is evaluated in its named timezone, including historic
    DST. This workflow does not repair conflicting protected measurements.
    """
    from zoneinfo import ZoneInfo
    from datetime import time
    from .measurement_history import PREFIX, validate_journal
    from .journal_rebinding import marker_key
    from .manual_source import installation_identity
    mid, direction = command['meter_id'], command['direction']
    meter = _meter(options,mid)
    boundary = datetime.combine(_day(command['new_date']),time.min,tzinfo=ZoneInfo(zone))
    value = _reading(command['reading'])
    at = datetime.fromisoformat(command['at'])
    current = None if command['current_reading'] is None else _reading(command['current_reading'])
    for key,journal in runtime.items():
        if not key.startswith(PREFIX) or marker_key(key) in runtime or not isinstance(journal,dict) or str(journal.get('meter_id'))!=mid or journal.get('direction')!=direction:
            continue
        # An independently replaced installation is not interchangeable. Old
        # journals before the selected installation do not constrain it.
        installed = datetime.fromisoformat(journal['installed_at'])
        if journal.get('installation_id') != installation_identity(meter,direction):
            require(installed < boundary and bool(meter.get('meter_changes')))
            if any(str(c.get('date') or c.get('timestamp') or '')[:10] >= command['new_date'] for c in meter.get('meter_changes',[])):
                raise ValueError(ERROR)
            continue
        require(installed <= boundary)
        for row in validate_journal(journal)['readings']:
            stamp = datetime.fromisoformat(row['measured_at']); observed = _reading(row['value'])
            require((observed <= value if stamp < boundary else observed >= value if stamp > boundary else observed == value))
            if current is not None:
                require(observed <= current if stamp <= at else observed >= current)


def _archive_timeline(before, originals, command):
    """Reconstruct only the single contradictory boundary from frozen proof.

    The confirmed replacement must already match the independently stored
    valid timeline. No arbitrary edits to other historic facts are allowed.
    """
    mid,direction=command['meter_id'],command['direction']
    old_day,new_day=command['boundary_date'],command['new_date']
    new_value=_reading(command['reading'])
    current=timeline(before,direction)
    indexes=[i for i,r in enumerate(current) if i and r['start']==new_day and r.get('end')]
    require(len(indexes)==1)
    i=indexes[0]; a,b=current[i-1:i+1]
    require(a['start']<old_day<b['end'] and _reading(a['closing'])==new_value==_reading(b['opening']))
    require(not b.get('physical_exchange_id') and a['contract_id']!=b['contract_id'])
    closes=[];opens=[]
    for original in originals:
        for w in original.get('assignment_windows_snapshot',[]):
            if str(w.get('meter_id'))!=mid or w.get('direction')!=direction:continue
            if w.get('assignment_end')==old_day:
                require(original['contract_id']==a['contract_id'] and w.get('assignment_start')==a['start'] and w.get('closing') is not None)
                closes.append(_reading(w['closing']))
            if w.get('assignment_start')==old_day:
                require(original['contract_id']==b['contract_id'] and w.get('assignment_end')==b['end'] and w.get('opening') is not None)
                opens.append(_reading(w['opening']))
    require(len(closes)==len(opens)==1 and closes==opens)
    old_value=closes[0]
    require(old_day!=new_day or old_value!=new_value)
    synthetic=deepcopy(before)
    left,right=synthetic[KEY][direction][i-1:i+1]
    left.update(end=old_day,closing=str(old_value));right.update(start=old_day,opening=str(old_value))
    snap=right['meter_snapshot']; marker=f'{direction}_baseline_period_start'; reading=f'previous_{direction}_reading'
    if snap.get(marker)==new_day:
        require(_reading(snap.get(reading))==new_value)
        snap.update({marker:old_day,reading:str(old_value)})
    timeline(synthetic,direction)
    return synthetic


def _schedule_for_outer(options,ledger,affected,command):
    """Collect only the current independently documented period fields."""
    from .settlement import historical_settlement_periods, apply_scheduled_tariff, TARIFF_FIELDS
    require(len(affected)==1)
    original=affected[0]; cid,start,end=period_key(original)
    contracts=[c for c in options.get('contracts',[]) if str(c.get('id'))==cid]
    require(len(contracts)==1)
    contract=contracts[0]; schedule={k:deepcopy(contract[k]) for k in _SCHEDULE if k in contract}
    effective=_with_schedule(original['contract_snapshot'],schedule)
    at=datetime.fromisoformat(command['at']).date();new=_day(command['new_date']);old=_day(command['boundary_date'])
    first,last=(new,end) if old==start else (start,new-timedelta(days=1))
    periods=set(historical_settlement_periods(effective,at))
    require((first,last) in periods)
    # No concurrent archive may be orphaned, overlapped or require a change.
    for row in ledger.get('settlements',[]):
        if row.get('id')==original['id'] or not annual_final(row) or lifecycle_state(row)=='superseded' or str(row.get('contract_id'))!=cid:continue
        _,a,b=period_key(row)
        require(lifecycle_state(row)=='active' and (a,b) in periods and (b<first or a>last))
    # Prove the tariff on each day of the changed coverage using the current
    # historical tariff table. Financial data still comes from frozen sources.
    current=apply_scheduled_tariff(contract,last)
    def tariff_signature(c,h):
        return [(a,b,tuple(str(Decimal(str(t.get(k,19 if k=='vat_rate' else 0))).normalize()) for k in TARIFF_FIELDS))
                for a,b,t in tariff_intervals(c,h,first,last)]
    require(tariff_signature(effective,original['tariffs_snapshot'])==tariff_signature(current,current.get('tariffs',current.get('prices',[]))))
    return schedule


def _corrected_contract_options(options, ledger, affected, command):
    """Apply an explicit new period plan only to an isolated contractual scope.

    Other effective registers, historic assignments, or opaque retired contract
    references must not be changed indirectly. Archived geometry is validated
    separately by _schedule_for_outer. The full original plan is journaled.
    """
    from .settlement import assignment_link, historical_settlement_periods, billing_duration_months
    from .register_collision import _contains
    require(len(affected)==1 and command['boundary_date']!=command['new_date'])
    cid,start,end=period_key(affected[0]); mid=command['meter_id']; direction=command['direction']
    matches=[c for c in options.get('contracts',[]) if str(c.get('id'))==cid]
    require(len(matches)==1)
    contract=matches[0]; schedule=command['schedule']
    require(isinstance(schedule,dict) and not set(schedule)-set(_SCHEDULE))
    for key in ('contract_start','contract_end','billing_period_start','billing_start'):
        if schedule.get(key) not in (None,''):
            _day(schedule[key])
    if 'billing_period_months' in schedule:
        require(type(schedule['billing_period_months']) is int and billing_duration_months(schedule['billing_period_months'])==schedule['billing_period_months'])
    corrected=_with_schedule(contract,schedule)
    require(corrected!=contract and not contract.get('next_period_tariff'))
    # The original contract must still explain the archived period; otherwise
    # the separate archive-reconciliation path is required.
    at=datetime.fromisoformat(command['at']).date()
    require((start,end) in historical_settlement_periods(contract,at))
    for source in (options,ledger):
        require(not any(str(m.get('id'))!=mid and _contains(m,cid) for m in source.get('meters',[])))
        require(not any(_contains(m,cid) for m in source.get('retired_meters',[])))
    require(not any(str(c.get('id'))==cid for c in options.get('retired_contracts',[])))
    meter=_meter(options,mid)
    require(not timeline(meter,direction) and not any(meter.get(f'{d}_entity') and assignment_link(meter,d)==cid for d in DIRECTIONS if d!=direction))
    result=deepcopy(options)
    result['contracts']=[corrected if str(c.get('id'))==cid else c for c in result['contracts']]
    return result


def stage(options,ledger,command,ident, runtime=None, zone="UTC"):
    """Find all affected complete archives, validate source freshness and plan."""
    from .settlement import settlement_sources
    from .register_collision import duplicate_ids
    mid,direction,day=command['meter_id'],command['direction'],command['boundary_date']
    mode=candidates(options,ledger).get((mid,direction,day))
    require(mode)
    old=_meter(options,mid); rows=timeline(old,direction)
    dated=bool(rows)
    affected=[]
    for row in ledger.get('settlements',[]):
        if not annual_final(row) or lifecycle_state(row)=='superseded':
            continue
        if not _line(row,mid,direction):
            require(direction not in row.get('meter_directions_snapshot',{}).get(mid,[]))
            continue
        if dated:
            relevant=any(w.get('assignment_start')==day or w.get('assignment_end')==day for w in row.get('assignment_windows_snapshot',[]))
        elif mode=='initial':
            relevant=row['period_start']==day
            require(relevant or row['period_start']>day)
        else:
            relevant=(_day(row['period_end'])+timedelta(days=1)).isoformat()==day
            require(relevant or row['period_end']<day)
        if relevant:
            require(lifecycle_state(row)=='active')
            affected.append(row)
    affected.sort(key=lambda r:(r['period_start'],r['contract_id'],r['id']))
    require(affected)
    if mode=='initial':
        require(len(affected)==1 and not any(r.get('meter_id')==mid and r.get('direction')==direction for r in options.get('physical_meter_periods',[])+ledger.get('physical_meter_periods',[])))
    for source in (options,ledger):
        require(not duplicate_ids(source.get('physical_meter_periods',[])))
    if runtime is not None:
        verify_observations(options,command,runtime,zone)
    plan_before=old
    if dated and any([_geometry(w) for w in assignment_windows(old,direction,*period_key(r))] !=
                     [_geometry(w) for w in r.get('assignment_windows_snapshot',[])] for r in affected):
        plan_before=_archive_timeline(old,affected,command)
    effective_options=options
    if 'schedule' in command:
        require(not dated)
        effective_options=_corrected_contract_options(options,ledger,affected,command)
    schedule=_schedule_for_outer(effective_options,ledger,affected,command) if not dated and day!=command['new_date'] else None
    new,planned=_plan(affected,plan_before,command,schedule=schedule)
    if plan_before is not old:
        require([_geometry(w) for w in timeline(new,direction)]==[_geometry(w) for w in timeline(old,direction)])
    archive_options=options if plan_before is old else {**options,'meters':[plan_before if str(m.get('id'))==mid else m for m in options['meters']]}
    after=deepcopy(effective_options);after.setdefault('physical_meter_periods',[]);after['meters']=[new if str(m.get('id'))==mid else m for m in after['meters']]
    event={'id':ident,'mode':MODE,'at':command['at'],'command':deepcopy(command),'parents':[r['id'] for r in affected],
           'original_digest':digest(affected),'replacement_digest':digest(planned)}
    new['assignment_events']=[*old.get('assignment_events',[]),event]
    if dated:
        contracts={str(c['id']):c for c in [*options.get('retired_contracts',[]),*options.get('contracts',[])]}
        for window in timeline(new,direction):
            c=contracts.get(window['contract_id'])
            if window.get('end') and window['start'] <= max(day,command['new_date']) and window['end'] >= min(day,command['new_date']):
                require(c and (not c.get('contract_start') or str(c['contract_start'])[:10]<=window['start']) and (not c.get('contract_end') or window['end']<=(_day(str(c['contract_end'])[:10])+timedelta(days=1)).isoformat()))
    # Compare historical finance and coverage with the current authoritative
    # collector. No payment or rate reassignment is implicit in this workflow.
    for original,replacement in zip(affected,planned,strict=True):
        for config,expected in ((archive_options,original),(after,replacement)):
            cid,start,end=period_key(expected)
            fresh=settlement_sources(expected['contract_snapshot'],config,ledger,'annual',start,end)
            require(fresh['meter_directions_snapshot']==expected['meter_directions_snapshot'])
            require(all(sorted(map(_json,fresh.get(k,[])))==sorted(map(_json,expected.get(k,[]))) for k in _FINANCIAL))
            require([_geometry(w) for w in fresh.get('assignment_windows_snapshot',[])]==[_geometry(w) for w in expected.get('assignment_windows_snapshot',[])])
            require(fresh.get('physical_meter_periods_snapshot',[])==expected.get('physical_meter_periods_snapshot',[]))
            if config is after and dated:
                require(fresh.get(POLICY)==expected.get(POLICY))
        if schedule is not None:
            current_contract = next(c for c in effective_options['contracts'] if str(c['id'])==replacement['contract_id'])
            _,start,end=period_key(replacement)
            canonical=settlement_sources(current_contract,after,ledger,'annual',start,end)
            known=_known_readings([replacement],mid,direction)
            require(calculate_settlement(canonical,_row_values(canonical,known))==replacement['result_snapshot'])
    return after,affected,planned


def event_for(intent):
    events=[e for m in intent['after']['meters'] for e in m.get('assignment_events',[]) if e.get('id')==intent['id'] and e.get('mode')==MODE]
    if not events:return None
    require(len(events)==1)
    return events[0]


def validate_archives(records):
    """Replay new proofs from immutable originals, including after import."""
    by_id={r['id']:r for r in records if r.get('id')};seen=set()
    for child in records:
        if PROOF not in child:continue
        proof=child[PROOF]
        require(isinstance(proof,dict) and ((proof.get('version')==1 and set(proof)=={'version','parents','meter','command'}) or (proof.get('version')==2 and set(proof)=={'version','parents','meter','command','schedule'})))
        parents=tuple(proof['parents']);require(parents and len(set(parents))==len(parents) and child.get('replaces_settlement_id') in parents)
        require(by_id[child['replaces_settlement_id']].get('lifecycle',{}).get('replacement_id')==child['id'])
        if parents in seen:continue
        seen.add(parents)
        originals=[by_id[i] for i in parents]
        actuals=[]
        for original in originals:
            event=original.get('lifecycle',{});actual=by_id.get(event.get('replacement_id'))
            require(actual and actual.get('replaces_settlement_id')==original['id'] and event.get('reason')==proof['command']['reason'] and actual.get(PROOF)==proof)
            actuals.append(actual)
        signature=digest([originals,actuals])
        with _VALIDATION_LOCK:
            if signature in _VALIDATED:
                _VALIDATED.move_to_end(signature)
                continue
        _,planned=_plan(originals,proof['meter'],proof['command'],proof=proof)
        for expected,actual in zip(planned,actuals,strict=True):
            require(expected=={k:v for k,v in actual.items() if k not in _ADMIN-{PROOF}})
        with _VALIDATION_LOCK:
            _VALIDATED[signature]=None
            _VALIDATED.move_to_end(signature)
            while len(_VALIDATED)>32:
                _VALIDATED.popitem(last=False)

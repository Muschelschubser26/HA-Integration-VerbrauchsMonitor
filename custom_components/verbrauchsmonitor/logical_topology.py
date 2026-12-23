"""Evidence-based changes in the number of logical billing areas.

Unlike a physical exchange, a split/merge ends the predecessor areas and
commissions new independent areas. Historical kWh, payments and reports keep
their original identities. Only actual, explicitly entered boundary readings
are used; no historical apportionment or invented transfers are made.
"""
from copy import deepcopy
from datetime import datetime, time
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from .accounting_ownership import active_meter, billing_scope_key
from .assignment_history import KEY, effective_link, retire_meter, timeline
from .manual_source import manual_source_id, is_manual_source, installation_identity, manual_direction
from .measurement_validation import parse_reading, latest_explicit_exchange
from .settlement import contract_billing_directions
from .topology_runtime import physical_group, physical_number, installation_date, _stamp, _reading

DIRECTIONS = ('consumption', 'feed_in')
MODE = 'logical_topology'


def _id(transaction, *parts):
    return str(uuid5(NAMESPACE_URL, '/'.join(['verbrauchsmonitor', 'logical', transaction, *map(str, parts)])))


def commission_day(meter):
    """Return the proven start of a newly commissioned logical area, if any."""
    day = meter.get('logical_commissioned_at')
    if day is None:
        return None
    matches = [event for event in meter.get('assignment_events', [])
               if event.get('mode') == MODE and event.get('role') == 'successor'
               and event.get('effective') == day and str(meter['id']) in event.get('successors', [])]
    if len(matches) != 1:
        raise ValueError('Missing logical commissioning evidence')
    return day


def _active_segment(periods, meter, direction):
    matches = [row for row in periods if str(row.get('meter_id')) == str(meter['id'])
               and row.get('direction') == direction and not row.get('removed_at')]
    if len(matches) > 1 or (not matches and latest_explicit_exchange(meter.get('meter_changes', []), direction)):
        raise ValueError('Ambiguous physical predecessor')
    return matches[0] if matches else None


def _validate_predecessor_segments(periods, meter, direction, at):
    """Check every known exchange before closing a logical area.

    Historic segments remain authoritative. A logical transition must not
    cover up an incomplete earlier physical replacement or change its identity.
    Date-only legacy exchanges are accepted only with one matching pair.
    """
    rows = [r for r in periods if str(r.get('meter_id')) == str(meter['id'])
            and r.get('direction') == direction]
    ids = [r.get('id') for r in rows]
    if any(not ident for ident in ids) or len(ids) != len(set(ids)):
        raise ValueError('Missing or duplicate historical physical identity')
    closed = [r for r in rows if r.get('removed_at')]
    by_installation, by_removal, by_day = {}, {}, {}
    for r in rows:
        by_installation.setdefault(r.get('installed_at'), []).append(r)
    for r in closed:
        by_removal.setdefault(r['removed_at'], []).append(r)
        by_day.setdefault(r['removed_at'][:10], []).append(r)
    active = _active_segment(periods, meter, direction)
    if closed and active is None:
        raise ValueError('Incomplete historical physical chain')
    for r in rows:
        installed = r.get('installed_at')
        start = parse_reading(r.get('start_reading'))
        if start is None and (r is not active or closed):
            raise ValueError('Missing historical physical opening')
        if r.get('removed_at'):
            stop = _stamp(r['removed_at'], at)
            end = parse_reading(r.get('end_reading'))
            if (stop >= at or end is None or end < start
                    or (installed not in (None, '', 'unknown') and _stamp(installed, at) >= stop)):
                raise ValueError('Invalid historical physical segment')
            if len(by_installation.get(r['removed_at'], [])) != 1:
                raise ValueError('Incomplete historical physical chain')
    changes = [c for c in meter.get('meter_changes', []) if c.get(f'{direction}_reading') is not None]
    matched = set()
    for change in changes:
        stamp = change.get('timestamp')
        day = str(change.get('date') or stamp or '')[:10]
        old = by_removal.get(stamp, []) if stamp else by_day.get(day, [])
        if len(old) != 1 or old[0]['id'] in matched:
            raise ValueError('Missing or ambiguous historical exchange')
        successor = by_installation.get(old[0]['removed_at'], [])
        if (len(successor) != 1
                or parse_reading(old[0]['end_reading']) != parse_reading(change.get(f'{direction}_reading'))
                or parse_reading(successor[0]['start_reading']) != parse_reading(change.get(f'new_{direction}_start_reading'))):
            raise ValueError('Historical exchange readings disagree')
        matched.add(old[0]['id'])
    if matched != {r['id'] for r in closed}:
        raise ValueError('Historical physical segment has no exchange evidence')
    if active:
        register = meter.get('physical_registers', {}).get(direction, {})
        if (active.get('physical_installation_id') and register.get('installation_id')
                and active['physical_installation_id'] != register['installation_id']):
            raise ValueError('Physical installation identity disagrees')
    return active


def _shared_history(meter, direction, contracts):
    """Collect explicit historical contract IDs, including the current link."""
    ids = {row['contract_id'] for row in timeline(meter, direction)}
    link = effective_link(meter, direction, contracts)
    if link:
        ids.add(link)
    return ids


def _validate_shared_retirement(before, after, predecessors, contracts):
    """Retire a complete shared financial scope without reallocating its history.

    Shared scope ownership is fixed across the proven common assignment windows.
    Other historic or active participants must not silently lose their shared
    schedule. Different historic windows require a separate reconciliation.
    """
    chosen = set(predecessors)
    old = {str(m['id']): m for m in before['meters']}
    new = {str(m['id']): m for m in after['meters']}
    for mid in chosen:
        meter = old[mid]
        if billing_scope_key(meter)[0] != 'contract':
            continue
        for direction in DIRECTIONS:
            if not meter.get(f'{direction}_entity'):
                continue
            rows = timeline(new[mid], direction)
            ids = {row['contract_id'] for row in rows}
            coverage = [(row['contract_id'], row['start'], row['end']) for row in rows]
            for other_id, other in old.items():
                if other_id == mid or billing_scope_key(other)[0] != 'contract':
                    continue
                if not other.get(f'{direction}_entity') and not timeline(other, direction):
                    continue
                if not ids.intersection(_shared_history(other, direction, contracts)):
                    continue
                if other_id not in chosen:
                    raise ValueError('Retire the complete shared financial scope')
                other_coverage = [(row['contract_id'], row['start'], row['end'])
                                  for row in timeline(new[other_id], direction)]
                if coverage != other_coverage:
                    raise ValueError('Shared historical windows require reconciliation')


def _prepare_temporal_retirement(before, after, predecessors, successors, contracts, day):
    """Retain verified continuing peers, not their presumed historic ownership.

    Legacy peers acquire a dated timeline only from a documented billing
    anchor. Historic conflicts and unproven membership remain hard errors.
    Reusing the continuing shared contract for independent successors would
    duplicate its default; use separate, explicitly configured contracts.
    """
    from .settlement import validate_assignment_evidence
    from .temporal_advances import freeze_ranks
    from datetime import date
    chosen = set(predecessors)
    originals = {str(m['id']):m for m in before['meters']}
    following = {str(m['id']):m for m in after['meters']}
    continuing = set()
    for mid in chosen:
        old = originals[mid]
        if billing_scope_key(old)[0] != 'contract':
            continue
        for d in DIRECTIONS:
            if not old.get(f'{d}_entity'):
                continue
            historical = _shared_history(old,d,contracts)
            freeze_ranks(following[mid],d,historical)
            for other_id, other in originals.items():
                if other_id == mid or billing_scope_key(other)[0] != 'contract':
                    continue
                if not other.get(f'{d}_entity') and not timeline(other,d):
                    continue
                if not historical.intersection(_shared_history(other,d,contracts)):
                    continue
                target = following[other_id]
                rows = timeline(target,d)
                cid = effective_link(other,d,contracts)
                if other_id not in chosen and active_meter(other) and cid in historical:
                    continuing.add((cid,d))
                if rows:
                    if rows[-1]['contract_id'] != effective_link(target,d,contracts):
                        raise ValueError('Conflicting historic shared assignment')
                    freeze_ranks(target,d,historical)
                    continue
                if not active_meter(other) or not cid or other.get('contract_assignment_history'):
                    raise ValueError('Unverified historic shared membership')
                anchor = other.get(f'{d}_baseline_period_start')
                opening = parse_reading(other.get(f'previous_{d}_reading'))
                if not anchor or opening is None or date.fromisoformat(anchor)>=date.fromisoformat(day):
                    raise ValueError('Missing continuing shared billing anchor')
                contract = contracts[cid]
                if contract.get('contract_start') and anchor < contract['contract_start'][:10]:
                    raise ValueError('Shared anchor precedes contract')
                validate_assignment_evidence(other,d,cid,date.fromisoformat(anchor),date.fromisoformat(day),before.get('physical_meter_periods',[]))
                target.setdefault(KEY,{})[d] = [dict(contract_id=cid,start=anchor,opening=str(opening),end=None)]
                timeline(target,d)
                freeze_ranks(target,d,historical)
    if any((row['contract_id'],d) in continuing for spec in successors for d,row in spec['registers'].items()):
        raise ValueError('Independent successors require separate confirmed contracts')


def stage_logical_transition(options, *, predecessors, successors, closings, at, now, evidence, transaction, shared_finance=False, shared_finance_fingerprint=None):
    """Rebuild an exact 1→2 or 2→1 change, leaving input and all ledger data untouched.

    Local midnight provides nonoverlapping calendar-day allocation of fees and
    scheduled payments. The successor IDs are deterministic. Existing legacy
    shared financial scopes must close together with identical proven windows.
    """
    if (at.utcoffset() is None or now.utcoffset() is None or at > now or at.time() != time.min
            or not isinstance(evidence, str) or not evidence.strip()
            or not isinstance(transaction, str) or not transaction):
        raise ValueError('Missing logical boundary evidence')
    if (not isinstance(predecessors, list) or not isinstance(successors, list)
            or (len(predecessors), len(successors)) not in ((1, 2), (2, 1))
            or len(set(predecessors)) != len(predecessors)):
        raise ValueError('Invalid logical topology')
    if type(shared_finance) is not bool or (shared_finance and (not isinstance(shared_finance_fingerprint,str) or len(shared_finance_fingerprint)!=64)) or (not shared_finance and shared_finance_fingerprint is not None):
        raise ValueError('Missing shared finance confirmation')
    day, stamp = at.date().isoformat(), at.isoformat()
    result = deepcopy(options)
    meters = {str(m['id']): m for m in result.get('meters', [])}
    if len(meters) != len(result.get('meters', [])):
        raise ValueError('Duplicate logical identity')
    old = [meters.get(mid) for mid in predecessors]
    if any(not m or not active_meter(m) or m.get('deferred_direction_contracts') for m in old):
        raise ValueError('Only commissioned logical areas are supported')
    if not isinstance(closings, dict) or set(closings) != set(predecessors):
        raise ValueError('Missing predecessor closing readings')
    contracts = {str(c['id']): c for c in options.get('contracts', [])}
    periods = result.setdefault('physical_meter_periods', [])
    original_periods = deepcopy(periods)
    old_directions = set()
    old_sources = {}
    new_ids = [_id(transaction, 'meter', i) for i in range(len(successors))]
    if set(new_ids) & meters.keys():
        raise ValueError('Duplicate successor identity')
    command = {'predecessors': deepcopy(predecessors), 'successors': deepcopy(successors), 'closings': deepcopy(closings),
               'at': stamp, 'now': now.isoformat(), 'evidence': evidence}
    if shared_finance:
        command.update(shared_finance=True, shared_finance_fingerprint=shared_finance_fingerprint)
    event = {'id': transaction, 'mode': MODE, 'at': now.isoformat(), 'effective': day,
             'predecessors': list(predecessors), 'successors': new_ids, 'command': command}
    for meter in old:
        mid = str(meter['id'])
        readings = {d: _reading(value) for d, value in closings[mid].items()}
        archived = retire_meter(meter, day, readings, contracts, today=now.date())
        archived['assignment_events'] = [*meter.get('assignment_events', []), {**deepcopy(event), 'role':'predecessor'}]
        for d, close in readings.items():
            old_directions.add(d)
            source = meter[f'{d}_entity']
            if source in old_sources:
                raise ValueError('Duplicate predecessor source')
            active = _validate_predecessor_segments(periods, meter, d, at)
            group = (active or {}).get('physical_installation_id') or physical_group(meter,d)
            old_sources[source] = (meter, d, close, group)
            physical_start = (active or {}).get('installed_at') or installation_date(meter, d)
            if physical_start not in (None, '', 'unknown') and _stamp(physical_start, at) >= at:
                raise ValueError('Invalid physical predecessor chronology')
            # Without a physical opening, retain the established billing anchor
            # as known coverage, never present it as an earlier measured opening.
            opening = (active or {}).get('start_reading')
            if opening is None:
                anchor = timeline(archived, d)[-1]['start']
                opening = timeline(archived, d)[-1]['opening']
                if physical_start not in (None, '', 'unknown') and _stamp(physical_start, at).date().isoformat() != anchor:
                    raise ValueError('Missing distinct physical opening reading')
            opening = _reading(opening)
            if Decimal(close) < Decimal(opening):
                raise ValueError('Decreasing physical counter')
            closed = {**(active or {}), 'id': (active or {}).get('id') or _id(transaction, 'predecessor', mid, d),
                      'meter_id': mid, 'direction': d, 'physical_installation_id': group,
                      'physical_meter_number': physical_number(meter,d), 'installed_at': physical_start or 'unknown',
                      'start_reading': opening, 'end_reading': close, 'removed_at': stamp,
                      'segment_status':'inaktiv', 'logical_retirement_id': transaction, 'meter_snapshot': deepcopy(meter)}
            if active:
                periods[periods.index(active)] = closed
            else:
                periods.append(closed)
        result['meters'][result['meters'].index(meter)] = archived
    if shared_finance:
        _prepare_temporal_retirement(options,result,predecessors,successors,contracts,day)
    else:
        _validate_shared_retirement(options, result, predecessors, contracts)
    used_sources = {m.get(f'{d}{suffix}') for m in meters.values() if active_meter(m) and str(m['id']) not in predecessors
                    for d in DIRECTIONS for suffix in ('_entity', '_power_entity') if m.get(f'{d}{suffix}')}
    used_numbers = {physical_number(m,d) for m in meters.values() if active_meter(m) and str(m['id']) not in predecessors
                    for d in DIRECTIONS if m.get(f'{d}_entity') and physical_number(m,d)}
    new_directions = set()
    new_numbers = {}
    for index, spec in enumerate(successors):
        if not isinstance(spec, dict) or set(spec) != {'name','number','registers'}:
            raise ValueError('Invalid successor specification')
        name, number, registers = spec['name'], spec['number'], spec['registers']
        if (not isinstance(name,str) or not name.strip() or not isinstance(number,str)
                or (number and number in used_numbers) or not isinstance(registers,dict)
                or not registers or set(registers)-set(DIRECTIONS)):
            raise ValueError('Invalid successor configuration')
        mid = new_ids[index]
        meter = {'id':mid,'name':name.strip(),'meter_number':number,'meter_status':'aktiv','exchange_prepared':False,
                 'billing_scope':'meter','measurement_directions':[d for d in DIRECTIONS if d in registers],
                 'installed_at':stamp,'created_at':now.isoformat(),'logical_commissioned_at':day,
                 'assignment_events':[{**deepcopy(event),'role':'successor'}],KEY:{},'physical_registers':{}}
        for d, row in registers.items():
            if not isinstance(row,dict) or set(row) != {'contract_id','opening','manual','entity'} or type(row['manual']) is not bool:
                raise ValueError('Incomplete successor register')
            cid, opening = row['contract_id'], _reading(row['opening'])
            contract = contracts.get(cid)
            if not contract or d not in contract_billing_directions(contract):
                raise ValueError('Invalid successor contract')
            if (contract.get('contract_start') and day < contract['contract_start'][:10]) or (contract.get('contract_end') and day > contract['contract_end'][:10]):
                raise ValueError('Successor contract not effective')
            if row['manual']:
                if row['entity']:
                    raise ValueError('Manual register must not duplicate a reader')
                source = manual_source_id(mid,d)
            else:
                source = row['entity']
                if not isinstance(source,str) or not source.startswith('sensor.') or is_manual_source(source):
                    raise ValueError('Missing automatic source')
            if source in used_sources:
                raise ValueError('Duplicate successor source')
            used_sources.add(source)
            group = _id(transaction,'physical',number or mid)
            if source in old_sources:
                previous, previous_direction, close, previous_group = old_sources[source]
                if d != previous_direction or Decimal(close) != Decimal(opening) or number != physical_number(previous,d):
                    raise ValueError('Reused source must retain its exact counter boundary and number')
                group = previous_group
            if number:
                other_group = new_numbers.setdefault(number, group)
                if other_group != group:
                    raise ValueError('Ambiguous physical identity for reused number')
            meter.update({f'{d}_entity':source,f'{d}_contract_id':cid,f'previous_{d}_reading':opening,
                          f'{d}_baseline_period_start':day,f'{d}_baseline_source':'manual',f'{d}_baseline_updated_at':day,
                          f'{d}_source_associated_at':stamp})
            if row['manual']:
                meter[f'{d}_manual_history_start']=stamp
            meter[KEY][d]=[{'contract_id':cid,'start':day,'opening':opening,'end':None}]
            meter['physical_registers'][d]={'installation_id':group,'number':number,'installed_at':stamp}
            periods.append({'id':_id(transaction,'successor',mid,d),'meter_id':mid,'direction':d,
                            'physical_installation_id':group,'physical_meter_number':number,'installed_at':stamp,
                            'start_reading':opening,'segment_status':'aktiv','logical_commissioning_id':transaction})
            new_directions.add(d)
        meter['contract_id']=meter.get('consumption_contract_id') or meter.get('feed_in_contract_id')
        commission_day(meter)
        for d in registers:
            timeline(meter,d)
        result['meters'].append(meter)
    if old_directions != new_directions:
        raise ValueError('Logical transition must preserve the configured energy directions')
    # All untouched physical history remains byte-for-byte identical.
    if any(r not in periods for r in original_periods if r.get('removed_at')):
        raise ValueError('Historical physical period would change')
    return result


def validate_intent(before, after, transaction, ledger):
    """Rebuild the confirmed operation under SQLite's serialized write lock."""
    events = [e for m in after.get('meters',[]) for e in m.get('assignment_events',[])
              if e.get('id') == transaction and e.get('mode') == MODE]
    if len(events)!=3 or any(e['command']!=events[0]['command'] for e in events):
        raise ValueError('Missing logical transition proof')
    command=deepcopy(events[0]['command'])
    command['at']=datetime.fromisoformat(command['at']); command['now']=datetime.fromisoformat(command['now'])
    if command.get('shared_finance'):
        from .temporal_advances import fingerprint
        if command.get('shared_finance_fingerprint') != fingerprint(ledger):
            raise ValueError('Shared advance preview changed')
    if stage_logical_transition(before,transaction=transaction,**command)!=after:
        raise ValueError('Unverified logical transition after-image')
    # An already finalized annual period must not acquire a different scope.
    # An explicit correction workflow is required before a historical change.
    old_ids=set(command['predecessors'])
    linked={effective_link(m,d,{str(c['id']):c for c in before.get('contracts',[])})
            for m in before.get('meters',[]) if str(m['id']) in old_ids for d in DIRECTIONS if m.get(f'{d}_entity')}
    linked.update(row['contract_id'] for spec in command['successors'] for row in spec['registers'].values())
    for archive in ledger.get('settlements',[]):
        if (archive.get('settlement_type')=='annual' and archive.get('status')=='finalized'
                and archive.get('contract_id') in linked and archive['period_end']>=command['at'].date().isoformat()):
            raise ValueError('Logical transition overlaps a finalized statement')
    if command.get('shared_finance'):
        # Preflight the entire affected contract period, including the future
        # confirmed schedule and every historical payment attribution, before
        # making a durable intent. This does not invent any readings.
        from .settlement import settlement_periods, settlement_sources
        from .settlement_report import effective_advance_groups
        from .temporal_advances import KEY as temporal_key
        for contract in after.get('contracts',[]):
            if contract.get('id') not in linked:
                continue
            period=settlement_periods(contract,command['at'].date()).get('interim')
            if not period:
                raise ValueError('Missing shared contract period')
            start,end=period
            snapshot=settlement_sources(contract,after,ledger,'interim',start,end)
            if snapshot.get('contract_only_bookings_snapshot'):
                raise ValueError('Unverified historical shared payments')
            for scope in snapshot.get(temporal_key,[]):
                d=scope['direction']
                for mid in scope['meter_ids']:
                    bookings=[b for b in snapshot['bookings_snapshot'] if str(b.get('meter_id'))==mid and b.get('direction')==d]
                    effective_advance_groups(snapshot,mid,d,start,end,bookings,replace_contract_default=True)
                    effective_advance_groups(snapshot,mid,d,start,end,[])


def project_observations(connection, intent, *, verify_only=False):
    """Commit protected, exact opening/closing observations with the intent.

    Do not backdate a retirement across already recorded readings. Existing
    observation journals are retained. The new logical meter has a new journal.
    """
    import json
    from .measurement_history import new_journal, journal_key, append_event, validate_journal
    old={str(m['id']):m for m in intent['before']['meters']}
    for meter in intent['after']['meters']:
        events=[e for e in meter.get('assignment_events',[]) if e.get('id')==intent['id'] and e.get('mode')==MODE]
        if not events:
            continue
        event,=events
        at=datetime.fromisoformat(event['command']['at']); now=datetime.fromisoformat(event['at'])
        closing=event['role']=='predecessor'; mid=str(meter['id']); context=old[mid] if closing else meter
        for d in DIRECTIONS:
            if not context.get(f'{d}_entity'):
                continue
            segment,=[r for r in intent['after']['physical_meter_periods'] if str(r.get('meter_id'))==mid and r.get('direction')==d
                      and r.get('logical_retirement_id' if closing else 'logical_commissioning_id')==intent['id']]
            identity=installation_identity(context,d)
            from .journal_rebinding import resolve_sql_key
            key=resolve_sql_key(connection, journal_key(mid,d,identity))
            row=connection.execute('SELECT payload FROM vm_runtime_store WHERE store_key=?',(key,)).fetchone()
            if row:
                journal=json.loads(row[0])
                if journal is None:
                    raise ValueError('Deleted measurement journal')
            else:
                initial=_stamp(segment['installed_at'],at) if segment['installed_at'] not in (None,'','unknown') else at
                journal=new_journal(mid,d,identity,initial,'manual' if manual_direction(context,d) else 'automatic')
            state=validate_journal(journal); value=segment['end_reading' if closing else 'start_reading']
            event_id=f'{intent["id"]}:{mid}:{d}:logical-boundary'
            if any(e.get('id')==event_id for e in journal['events']):
                continue
            if closing and any(datetime.fromisoformat(r['measured_at'])>at for r in state['readings']):
                raise ValueError('Retirement precedes recorded observations')
            equal=next((r for r in state['readings'] if datetime.fromisoformat(r['measured_at'])==at),None)
            if equal:
                if parse_reading(equal['value'])!=parse_reading(value):
                    raise ValueError('Conflicting logical boundary')
                # Bind the existing measured value to this confirmed boundary.
                # The existing audited boundary event protects its original ID
                # against ordinary edits/deletions without adding a measurement.
                audit = dict(id=event_id, action='boundary_correct', target_id=equal['id'],
                             measured_at=at.isoformat(), recorded_at=now.isoformat(),
                             previous=equal['value'], value=value, exchange_id=intent['id'],
                             correction_id=intent['id'], reason=event['command']['evidence'])
            else:
                audit = dict(id=event_id, action='observe', source='manual', measured_at=at.isoformat(),
                             recorded_at=now.isoformat(), value=value, protected=True)
            journal=append_event(journal,audit,now=now)
            if not verify_only:
                connection.execute('INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload',
                    (key,json.dumps(journal,ensure_ascii=False,sort_keys=True,allow_nan=False)))

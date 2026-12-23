"""Physical topology changes preserving every logical billing register.

One installation may contain multiple independently measured logical registers.
The physical group ID is separate from the logical meter ID. Options remain
backwards compatible: existing installations without group IDs use their
logical meter ID until their first topology change. No ledger is rewritten.
"""
from copy import deepcopy
from datetime import datetime, time
from decimal import Decimal
from uuid import uuid5, NAMESPACE_URL

from .exchange_topology import plan_exchange
from .manual_source import manual_direction, manual_source_id, is_manual_source
from .measurement_validation import parse_reading, latest_explicit_exchange
from .assignment_history import effective_link, validate_ordinary_assignment_update, assignment_proposal, record_switch
from .settlement import contract_billing_directions

DIRECTIONS = ('consumption', 'feed_in')


def _id(transaction, *parts):
    return str(uuid5(NAMESPACE_URL, '/'.join(['verbrauchsmonitor', transaction, *map(str, parts)])))


def _active(meter):
    return meter.get('meter_status', 'aktiv') == 'aktiv' and not meter.get('exchange_prepared')


def physical_group(meter, direction):
    """Use explicit grouping after a topology change, legacy grouping otherwise."""
    return meter.get('physical_registers', {}).get(direction, {}).get('installation_id') or str(meter['id'])


def physical_number(meter, direction):
    return meter.get('physical_registers', {}).get(direction, {}).get('number', meter.get('meter_number', ''))


def installation_date(meter, direction):
    return meter.get('physical_registers', {}).get(direction, {}).get('installed_at') or meter.get('installed_at') or meter.get('exchange_datetime') or meter.get('created_at')


def groups(options):
    """Return current physical groups, not candidate or retired logical meters."""
    result = {}
    for meter in options.get('meters', []):
        if not _active(meter):
            continue
        for direction in DIRECTIONS:
            if meter.get(f'{direction}_entity'):
                result.setdefault(physical_group(meter, direction), []).append((meter, direction))
    return result


def selected_registers(options, group_ids):
    available = groups(options)
    if not isinstance(group_ids, list) or not group_ids or len(group_ids) != len(set(group_ids)) or len(group_ids)>2 or any(i not in available for i in group_ids):
        raise ValueError('Invalid physical selection')
    # Stable slot keys are only form field names, never persisted identities.
    # Keep both logical IDs even when the directions coincide.
    pairs = sorted((pair for ident in group_ids for pair in available[ident]),
                   key=lambda pair: (DIRECTIONS.index(pair[1]), str(pair[0]['id'])))
    if len(pairs) > 2:
        raise ValueError('At most two independently measured registers per operation')
    result = {}
    for meter, direction in pairs:
        slot = direction if direction not in result else direction + '_2'
        result[slot] = meter
    return result


def register_direction(slot):
    return slot.removesuffix('_2')


def _stamp(raw, at):
    if raw in (None, '', 'unknown'):
        raise ValueError('Missing physical or billing installation anchor')
    value = datetime.fromisoformat(str(raw))
    if value.tzinfo is None:
        value = value.replace(tzinfo=at.tzinfo)
    return value


def _reading(raw):
    value = parse_reading(raw)
    if value is None or max(0, -value.as_tuple().exponent) > 6:
        raise ValueError('Invalid boundary')
    return format(value, 'f')


def stage_topology(options, *, group_ids, replacement_count, at, now, fields, transaction):
    """Stage a single atomic exchange. Preserve contracts, logical IDs and history.

    At a local midnight, an explicitly selected new contract may start together
    with the physical installation. Both readings are user-confirmed evidence.
    Equal-direction physical regrouping preserves both independently measured registers.
    """
    if at.tzinfo is None or now.tzinfo is None or at > now:
        raise ValueError('Invalid exchange time')
    registers = selected_registers(options, group_ids)
    if replacement_count not in (1, 2) or replacement_count > len(registers):
        raise ValueError('Invalid number of replacement installations')
    contracts = {str(c['id']): c for c in options.get('contracts', [])}
    planner_contracts = {cid: {'directions': contract_billing_directions(c), 'start': c.get('contract_start'), 'end': c.get('contract_end')} for cid,c in contracts.items()}
    old_groups, new_groups = {}, {}
    periods = deepcopy(options.get('physical_meter_periods', []))
    staged = deepcopy(options)
    updated = {str(m['id']): m for m in staged.get('meters', [])}
    selected = {(str(m['id']), d) for slot,m in registers.items() for d in (register_direction(slot),)}
    used = {m.get(f'{d}{suffix}') for m in options.get('meters', []) if _active(m) for d in DIRECTIONS if (str(m['id']), d) not in selected for suffix in ('_entity', '_power_entity') if m.get(f'{d}{suffix}')}
    new_sources = set()
    numbers = {}
    command = None
    for slot, old in registers.items():
        direction = register_direction(slot)
        mid = str(old['id']); item = updated[mid]
        key = slot if replacement_count == 2 else 'combined'
        number = str(fields.get(f'{key}_number') or '').strip()
        numbers[key] = number
        if number and any(physical_number(m,d)==number for group, pairs in groups(options).items() if group not in group_ids for m,d in pairs):
            raise ValueError('Replacement already in use')
        cid = effective_link(old, direction, contracts)
        if cid not in contracts:
            raise ValueError('Missing contract')
        successor = fields.get(f'{slot}_target_contract') or cid
        if successor != cid:
            if at.time() != time.min:
                raise ValueError('A combined contract change requires local midnight')
            assignment_proposal(old, direction, successor, contracts)
            command = dict(group_ids=list(group_ids), replacement_count=replacement_count,
                           at=at.isoformat(), now=now.isoformat(), fields=deepcopy(fields))
        source = fields.get(f'{slot}_entity') or ''
        if fields.get(f'{slot}_manual') is True:
            if source:
                raise ValueError('Choose manual or automatic acquisition')
            source = manual_source_id(mid, direction)
        elif not isinstance(source,str) or not source.startswith('sensor.') or is_manual_source(source):
            raise ValueError('Choose a valid measurement source')
        if source in new_sources or source in used:
            raise ValueError('Duplicate measurement source')
        new_sources.add(source)
        closing, opening = (_reading(fields.get(f'{slot}_{part}')) for part in ('closing','opening'))
        matching = [r for r in periods if str(r.get('meter_id')) == mid and r.get('direction') == direction and not r.get('removed_at') and r.get('segment_status') == 'aktiv']
        if len(matching)>1:
            raise ValueError('Ambiguous active physical installation')
        active = matching[0] if matching else None
        last = latest_explicit_exchange(old.get('meter_changes', []), direction)
        if last and not active:
            raise ValueError('Missing previous physical segment')
        actual_installation = (active or {}).get('installed_at') or installation_date(old,direction)
        installed = _stamp(actual_installation if actual_installation not in (None, '', 'unknown') else old.get(f'{direction}_baseline_period_start') or contracts[cid].get('billing_period_start') or contracts[cid].get('contract_start'),at)
        old_opening = _reading((active or {}).get('start_reading', old.get(f'previous_{direction}_reading')))
        old_group = physical_group(old,direction)
        old_installation = old_groups.setdefault(old_group, {'installation_id':old_group,'installed_at':installed.isoformat(),'registers':[]})
        if datetime.fromisoformat(old_installation['installed_at']) != installed:
            raise ValueError('Inconsistent installation chronology')
        old_installation['registers'].append({'meter_id':mid,'direction':direction,'opening':old_opening,'closing':closing,'contract_id':cid,'source_entity':old[f'{direction}_entity']})
        new_group = _id(transaction,'physical',key)
        new_groups.setdefault(new_group, {'installation_id':new_group,'installed_at':at.isoformat(),'registers':[]})['registers'].append({'meter_id':mid,'direction':direction,'opening':opening,'contract_id':successor,'source_entity':source})
        change_id = _id(transaction,'change',mid)
        # One event per logical meter even when both directions are exchanged.
        changes = item.setdefault('meter_changes', [])
        change = next((r for r in changes if r.get('exchange_id') == transaction), None)
        if change is None:
            if any(_stamp(r.get('timestamp') or r.get('date'),at) >= at for r in changes):
                raise ValueError('Exchange conflicts with existing history')
            change = {'id':change_id,'exchange_id':transaction,'timestamp':at.isoformat(),'date':at.date().isoformat(),'old_meter_number':old.get('meter_number',''),'topology_exchange':True,'recorded_at':now.isoformat()}
            changes.append(change)
        change[f'{direction}_reading'] = closing
        change[f'new_{direction}_start_reading'] = opening
        # A partial logical replacement must not hide an unrelated direction.
        # Explicit exclusions are consumed by the existing directional runtime.
        other = next(d for d in DIRECTIONS if d != direction)
        if old.get(f'{other}_entity') and (mid,other) not in selected:
            excluded = item.setdefault('precommissioning_exchange_ids', {}).setdefault(other, [])
            if transaction not in excluded:
                excluded.append(transaction)
        old_segment = {**(active or {}),'id':(active or {}).get('id') or _id(transaction,'old',mid,direction),'meter_id':mid,'direction':direction,
            'physical_installation_id':old_group,'physical_meter_number':physical_number(old,direction), 'installed_at':(active or {}).get('installed_at') or (installed.isoformat() if actual_installation not in (None, '', 'unknown') else 'unknown'),
            'start_reading':old_opening,'end_reading':closing,'removed_at':at.isoformat(),'segment_status':'getauscht','exchange_id':change_id,'meter_snapshot':deepcopy(old)}
        new_segment = {'id':_id(transaction,'new',mid,direction),'meter_id':mid,'direction':direction,'physical_installation_id':new_group,'physical_meter_number':number,
            'installed_at':at.isoformat(),'start_reading':opening,'segment_status':'aktiv','exchange_id':change_id}
        if active:
            periods[periods.index(active)] = old_segment
        else:
            periods.append(old_segment)
        periods.append(new_segment)
        physical = item.setdefault('physical_registers', {})
        for d in DIRECTIONS:
            if old.get(f'{d}_entity') and d not in physical:
                physical[d] = {'installation_id':physical_group(old,d),'number':physical_number(old,d),'installed_at':installation_date(old,d)}
        physical[direction] = {'installation_id':new_group,'number':number,'installed_at':at.isoformat()}
        item[f'{direction}_entity'] = source
        # Old power readers belong to the old installation, never silently reuse.
        item.pop(f'{direction}_power_entity', None)
        power = fields.get(f'{slot}_power_entity')
        if power:
            if not isinstance(power,str) or not power.startswith('sensor.') or power in used or power in new_sources:
                raise ValueError('Duplicate or invalid power source')
            new_sources.add(power)
            item[f'{direction}_power_entity'] = power
        item[f'{direction}_source_associated_at'] = at.isoformat()
        item.pop(f'{direction}_manual_history_start', None)
        if fields.get(f'{slot}_manual') is True:
            item[f'{direction}_manual_history_start'] = at.isoformat()
        item.pop('reader_raw_meter_number', None)
        item.pop('reader_device_id', None)
        item.pop('reader_profile_id', None)
        item['measurement_directions'] = [d for d in DIRECTIONS if item.get(f'{d}_entity')]
        item['meter_number'] = ' / '.join(dict.fromkeys(str(physical[d]['number']) for d in item['measurement_directions'] if physical[d].get('number')))
        # Keep the original generic installed_at for an unchanged direction.
        if all((mid,d) in selected for d in item['measurement_directions']):
            item['installed_at'] = at.isoformat()
        change['new_meter_number'] = item['meter_number']
        if successor != cid:
            for d in DIRECTIONS:
                if old.get(f'{d}_entity') and not item.get(f'{d}_contract_id'):
                    item[f'{d}_contract_id'] = effective_link(old, d, contracts)
            switched = record_switch(old, item, direction, cid, successor, at.date().isoformat(), closing,
                                     contracts, today=now.date(), replacement_opening=opening, exchange_id=transaction)
            switched['contract_id'] = switched.get('consumption_contract_id') or switched.get('feed_in_contract_id')
            item.clear(); item.update(switched)
    if replacement_count == 2 and all(numbers.values()) and len(set(numbers.values())) != 2:
        raise ValueError('Two installations require distinct meter numbers')
    plan_exchange(list(old_groups.values()), list(new_groups.values()), at=at.isoformat(), contracts=planner_contracts)
    staged['physical_meter_periods'] = periods
    if command:
        for item in staged['meters']:
            for change in item.get('meter_changes', []):
                if change.get('exchange_id') == transaction:
                    change['combined_assignment_command'] = deepcopy(command)
    else:
        validate_ordinary_assignment_update(options, staged)
    return staged


def project_topology_observations(connection, intent, *, verify_only=False):
    """Store confirmed openings/closings with their original manual provenance.

    Reject a backdated closing that would strand already recorded readings on
    the old installation. Opening evidence is immediately usable for a manual
    replacement. Both sides are committed with the durable intent marker.
    """
    import json
    from .measurement_history import new_journal, journal_key, append_event, validate_journal
    from .journal_rebinding import resolve_sql_key
    old_meters={str(m['id']):m for m in intent['before']['meters'] if m.get('id')}
    for meter in intent['after']['meters']:
        changes=[c for c in meter.get('meter_changes',[]) if c.get('exchange_id')==intent['id'] and c.get('topology_exchange')]
        if not changes:
            continue
        if len(changes)!=1:
            raise ValueError('Ambiguous topology transaction')
        change=changes[0]; mid=str(meter['id']); old=old_meters[mid]
        at=datetime.fromisoformat(change['timestamp']); now=datetime.fromisoformat(change['recorded_at'])
        for d in DIRECTIONS:
            if f'{d}_reading' not in change:
                continue
            from .manual_source import installation_identity
            for role,context,value in [('closing',old,change[f'{d}_reading']),('opening',meter,change[f'new_{d}_start_reading'])]:
                identity=installation_identity(context,d)
                key=resolve_sql_key(connection, journal_key(mid,d,identity))
                row=connection.execute('SELECT payload FROM vm_runtime_store WHERE store_key=?',(key,)).fetchone()
                if row:
                    journal=json.loads(row[0])
                    if journal is None:
                        raise ValueError('Deleted measurement journal')
                else:
                    segment=next(r for r in intent['after']['physical_meter_periods'] if r.get('meter_id')==mid and r.get('direction')==d and (r.get('removed_at')==change['timestamp'] if role=='closing' else r.get('installed_at')==change['timestamp'] and not r.get('removed_at')))
                    initial=_stamp(segment['installed_at'],at) if segment['installed_at'] not in (None, '', 'unknown') else at
                    journal=new_journal(mid,d,identity,initial,'manual' if manual_direction(context,d) else 'automatic')
                state=validate_journal(journal)
                event_id=f'{intent["id"]}:{mid}:{d}:{role}'
                if any(e.get('id')==event_id for e in journal['events']):
                    continue
                if role=='closing' and any(datetime.fromisoformat(r['measured_at'])>at for r in state['readings']):
                    raise ValueError('Physical closing precedes recorded observations')
                equal=next((r for r in state['readings'] if datetime.fromisoformat(r['measured_at'])==at),None)
                if equal:
                    if parse_reading(equal['value'])!=parse_reading(value):
                        raise ValueError('Conflicting observed physical boundary')
                    continue
                event=dict(id=event_id,action='observe',source='manual',measured_at=at.isoformat(),recorded_at=now.isoformat(),value=value,protected=True)
                journal=append_event(journal,event,now=now)
                if not verify_only:
                    connection.execute('INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload',(key,json.dumps(journal,ensure_ascii=False,sort_keys=True,allow_nan=False)))


def project_topology_corrections(connection, intent, *, verify_only=False):
    """Correct both counter journals alongside a confirmed options correction.

    Match the exact prior effective boundary, preserve original events, and
    validate the entire monotone history before writing. The prepared exchange
    blocks competing measurement writers. Replay of a projected event is safe.
    """
    import json
    from .manual_source import boundary_installation
    from .measurement_history import journal_key, append_event, validate_journal
    from .journal_rebinding import resolve_sql_key, resolve_identity
    previous = {str(m['id']): m for m in intent['before']['meters']}
    for meter in intent['after']['meters']:
        mid = str(meter['id'])
        old = previous.get(mid, {})
        audits = [r for r in meter.get('reading_corrections', []) if r.get('id') == intent['id']]
        if not audits:
            continue
        audit, = audits
        exchange_id = audit['exchange_id']
        prior = next((r for r in old.get('meter_changes', []) if r.get('exchange_id') == exchange_id), None)
        if not prior or not prior.get('topology_exchange'):
            continue
        change = next(r for r in meter['meter_changes'] if r.get('exchange_id') == exchange_id)
        stamp = datetime.fromisoformat(prior['timestamp'])
        recorded = datetime.fromisoformat(audit['at'])
        for direction in DIRECTIONS:
            for role, field, key in [('closing', f'old_{direction}_end', f'{direction}_reading'),
                                     ('opening', f'new_{direction}_start', f'new_{direction}_start_reading')]:
                before = parse_reading(prior.get(key)); after = parse_reading(change.get(key))
                if before == after:
                    continue
                proof = audit['fields'].get(field, {})
                if before is None or after is None or parse_reading(proof.get('before')) != before or parse_reading(proof.get('after')) != after:
                    raise ValueError('Unverified topology boundary correction')
                identity = boundary_installation(old, direction, stamp) if role == 'closing' else resolve_identity(old, direction, exchange_id)
                store = resolve_sql_key(connection, journal_key(mid, direction, identity))
                row = connection.execute('SELECT payload FROM vm_runtime_store WHERE store_key=?', (store,)).fetchone()
                if not row:
                    raise ValueError('Missing physical boundary journal')
                journal = json.loads(row[0]); state = validate_journal(journal)
                event_id = f"{intent['id']}:{mid}:{direction}:{role}"
                prior_event = next((e for e in journal['events'] if e.get('id') == event_id), None)
                if prior_event is not None:
                    if prior_event.get('action') != 'boundary_correct' or parse_reading(prior_event.get('value')) != after:
                        raise ValueError('Conflicting topology correction replay')
                    continue
                target = next((r for r in state['readings'] if datetime.fromisoformat(r['measured_at']) == stamp), None)
                if not target or parse_reading(target['value']) != before:
                    raise ValueError('Physical boundary changed since confirmation')
                event = dict(id=event_id, action='boundary_correct', target_id=target['id'],
                             measured_at=stamp.isoformat(), recorded_at=recorded.isoformat(),
                             previous=str(before), value=str(after), exchange_id=exchange_id,
                             correction_id=intent['id'], reason=audit['reason'])
                updated = append_event(journal, event, now=recorded)
                if not verify_only:
                    connection.execute('UPDATE vm_runtime_store SET payload=? WHERE store_key=?',
                        (json.dumps(updated, ensure_ascii=False, sort_keys=True, allow_nan=False), store))

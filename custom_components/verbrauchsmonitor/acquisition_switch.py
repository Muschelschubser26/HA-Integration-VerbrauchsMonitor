"""Durable acquisition transitions on an unchanged physical register.

A transition carries its real boundary observation and source provenance. The
same options intent as a physical exchange projects the journal atomically
with the completion marker. No physical exchange or financial reset is made.
"""
from copy import deepcopy
from datetime import datetime
from .manual_source import manual_direction, manual_source_id, is_manual_source, installation_identity, validate_observation_anchor
from .measurement_history import new_journal, journal_key, append_event, validate_journal
from .measurement_validation import parse_reading

DIRECTIONS = ('consumption','feed_in')


def stage_switch(options, meter_id, direction, *, source, observed_at, value, now, ident, journal):
    """Return staged options and a journal plan for a verified boundary reading."""
    result=deepcopy(options)
    result.setdefault("physical_meter_periods", [])
    meter=next((m for m in result.get('meters',[]) if str(m.get('id'))==str(meter_id)),None)
    if not meter or meter.get('meter_status','aktiv')!='aktiv' or meter.get('exchange_prepared') or direction not in DIRECTIONS:
        raise ValueError('Invalid acquisition register')
    old_source=meter.get(f'{direction}_entity')
    if not old_source or source==old_source:
        raise ValueError('Unchanged acquisition source')
    manual=source==manual_source_id(meter_id,direction)
    if not manual and (not isinstance(source,str) or not source.startswith('sensor.') or is_manual_source(source)):
        raise ValueError('Invalid acquisition source')
    if any(source==m.get(f'{d}{suffix}') for m in result.get('meters',[]) if m.get('meter_status','aktiv')=='aktiv' and not m.get('exchange_prepared') for d in DIRECTIONS for suffix in ('_entity','_power_entity')):
        raise ValueError('Source already assigned')
    if observed_at.tzinfo is None or now.tzinfo is None or observed_at>now:
        raise ValueError('Invalid acquisition timestamp')
    reading=parse_reading(value)
    if reading is None:
        raise ValueError('Missing acquisition reading')
    validate_observation_anchor(meter,direction,observed_at,reading,now)
    installation=installation_identity(meter,direction)
    previous_mode='manual' if manual_direction(meter,direction) else 'automatic'
    next_mode='manual' if manual else 'automatic'
    if journal is None:
        journal=new_journal(meter_id,direction,installation,observed_at,previous_mode)
    else:
        journal=deepcopy(journal)
    state=validate_journal(journal,now=now)
    if state['mode']!=previous_mode or journal['installation_id']!=installation:
        raise ValueError('Acquisition journal contradicts configuration')
    if state['readings'] and (datetime.fromisoformat(state['readings'][-1]['measured_at'])>=observed_at or parse_reading(state['readings'][-1]['value'])>reading):
        raise ValueError('Transition requires a new nondecreasing observation')
    event=dict(id=ident+':observation',action='observe',source=next_mode,measured_at=observed_at.isoformat(),recorded_at=now.isoformat(),value=format(reading,'f'),protected=True)
    if not manual:
        event['source_entity']=source
    events=[event]
    if previous_mode!=next_mode:
        events.append(dict(id=ident+':mode',action='mode',measured_at=observed_at.isoformat(),recorded_at=now.isoformat(),mode=next_mode,reading_id=event['id']))
    prepared=journal
    for e in events:
        prepared=append_event(prepared,e,now=now)
    # Only small immutable events go into options; the journal itself remains SQLite data.
    audit=dict(id=ident,direction=direction,installation_id=installation,at=observed_at.isoformat(),recorded_at=now.isoformat(),before=old_source,after=source,
               previous_associated_at=meter.get(f'{direction}_source_associated_at'),value=format(reading,'f'),journal={k:v for k,v in journal.items() if k!='events'},events=events)
    meter.setdefault('source_transition_events',[]).append(audit)
    meter[f'{direction}_entity']=source
    meter[f'{direction}_source_associated_at']=observed_at.isoformat()
    # Instantaneous power is a separate source on the unchanged physical
    # register. Do not silently remove it when cumulative capture changes.
    return result


def project_transitions(connection, intent, *, verify_only=False):
    """Project the observation batch in the same SQL transaction as the marker.

    This is also used during preparation for fail-closed validation. Retrying
    the exact event IDs never duplicates observations. No data migration needed.
    """
    import json
    before={str(m['id']):m for m in intent['before']['meters'] if m.get('id')}
    for meter in intent['after']['meters']:
        old=before.get(str(meter.get('id')), {})
        previous=old.get('source_transition_events',[])
        following=meter.get('source_transition_events',[])
        if following==previous:
            continue
        if following[:-1]!=previous or following[-1].get('id')!=intent['id']:
            raise ValueError('Acquisition audit history is protected')
        audit=following[-1]; seed=audit['journal']; events=audit['events']
        key=journal_key(seed['meter_id'],seed['direction'],seed['installation_id'])
        row=connection.execute('SELECT payload FROM vm_runtime_store WHERE store_key=?',(key,)).fetchone()
        journal=json.loads(row[0]) if row else {**seed,'events':[]}
        if journal is None or {k:v for k,v in journal.items() if k!='events'}!=seed:
            raise ValueError('Acquisition journal changed')
        # If already projected, replay must be a no-op even if later readings exist.
        indexed={e['id']:e for e in journal['events']}
        if all(indexed.get(e['id'])==e for e in events):
            continue
        from .journal_rebinding import resolve_sql_key
        if resolve_sql_key(connection, key) != key:
            raise ValueError('Frozen measurement journal')
        now=datetime.fromisoformat(audit['recorded_at'])
        for event in events:
            journal=append_event(journal,event,now=now)
        if not verify_only:
            payload=json.dumps(journal,ensure_ascii=False,sort_keys=True,allow_nan=False)
            connection.execute('INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload',(key,payload))


def source_windows(meter, direction):
    """Return source views on the current physical installation, with exact bounds.

    Historical reads use the association valid at the observation, not the
    present sensor. A source may be reused later; bounds prevent mixing.
    """
    identity = installation_identity(meter, direction)
    from .journal_rebinding import resolve_identity
    transitions = sorted((e for e in meter.get('source_transition_events', [])
                          if e.get('direction') == direction and resolve_identity(meter, direction, e.get('installation_id')) == identity),
                         key=lambda e: datetime.fromisoformat(e['at']))
    if not transitions:
        return [meter]
    result = []
    for event in transitions:
        view = {**meter, f'{direction}_entity': event['before'],
                f'{direction}_source_associated_at': event.get('previous_associated_at'),
                '_vm_source_interval_end': event['at']}
        result.append(view)
    result.append(meter)
    return result


def source_view_at(meter, direction, stamp):
    """Select the source valid at a real observation instant."""
    for view in source_windows(meter, direction):
        upper = view.get('_vm_source_interval_end')
        if upper is None or stamp < datetime.fromisoformat(upper):
            return view
    return meter


def has_automatic_history(meter, direction):
    return any(v.get(f'{direction}_entity') and not manual_direction(v, direction)
               for v in source_windows(meter, direction))

"""Audited renaming of a single, independently evidenced active journal.

Physical exchange IDs, logical meter IDs, entity IDs and original observation
IDs never change. A frozen predecessor and an immutable redirect allow older
snapshots to resolve the same physical installation without collecting twice.
The SQLite transaction is committed by the existing exchange recovery journal.
Ambiguous attribution or merging different installations is not supported.
"""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from .measurement_history import DIRECTIONS, PREFIX, journal_key, validate_journal

MODE = 'journal_rebinding'
MARKER_PREFIX = 'verbrauchsmonitor_measurement_rebinding_'
ERROR = 'measurement_journal_rebinding_invalid'


def require(condition):
    if not condition:
        raise ValueError(ERROR)


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def marker_key(key):
    require(isinstance(key, str) and key.startswith(PREFIX))
    return MARKER_PREFIX + key[len(PREFIX):]


def resolve_identity(meter, direction, identity):
    """Resolve an installation's logical journal name through its audit chain."""
    previous = set()
    for event in meter.get('assignment_events', []):
        if event.get('mode') != MODE or event.get('command', {}).get('direction') != direction:
            continue
        marker = event['marker']
        if marker['before_identity'] == identity:
            require(identity not in previous and marker['after_identity'] != identity)
            previous.add(identity)
            identity = marker['after_identity']
            require(identity not in previous)
    return identity


def _marker_geometry(marker):
    require(isinstance(marker, dict) and set(marker) == {
        'version', 'transaction_id', 'meter_id', 'direction', 'before_identity',
        'after_identity', 'before_key', 'after_key', 'before_digest', 'at', 'reason'})
    require(type(marker['version']) is int and marker['version'] == 1)
    require(marker['before_identity'] != marker['after_identity'] and marker['transaction_id'])
    require(marker['before_key'] == journal_key(marker['meter_id'], marker['direction'], marker['before_identity']))
    require(marker['after_key'] == journal_key(marker['meter_id'], marker['direction'], marker['after_identity']))
    require(isinstance(marker['reason'], str) and bool(marker['reason'].strip()))
    require(datetime.fromisoformat(marker['at']).utcoffset() is not None)
    require(isinstance(marker['before_digest'], str) and len(marker['before_digest']) == 64)


def resolve_storage(key, fetch):
    """Follow exact persisted redirects; missing/cyclic links fail closed.

    ``fetch(key)`` returns a (present, JSON payload) pair. Callers use a single
    SQLite snapshot for the chain. No arbitrary aliases or journal merges.
    """
    visited = set()
    while True:
        require(key not in visited)
        visited.add(key)
        present, marker = fetch(marker_key(key))
        if not present:
            return key
        _marker_geometry(marker)
        require(marker['before_key'] == key)
        key = marker['after_key']
        present, _ = fetch(key)
        require(present)


def sql_fetch(connection, key):
    row = connection.execute('SELECT payload FROM vm_runtime_store WHERE store_key=?', (key,)).fetchone()
    return (True, json.loads(row[0])) if row is not None else (False, None)


def resolve_sql_key(connection, key):
    return resolve_storage(key, lambda item: sql_fetch(connection, item))


def validate_runtime(runtime):
    """Validate complete redirect graph and frozen evidence after portable import."""
    markers = {key: value for key, value in runtime.items() if key.startswith(MARKER_PREFIX)}
    targets = set()
    for key, marker in markers.items():
        _marker_geometry(marker)
        require(key == marker_key(marker['before_key']) and marker['after_key'] not in targets)
        targets.add(marker['after_key'])
        old, new = runtime.get(marker['before_key']), runtime.get(marker['after_key'])
        require(isinstance(old, dict) and isinstance(new, dict) and digest(old) == marker['before_digest'])
        require(old.get('installation_id') == marker['before_identity'] and new.get('installation_id') == marker['after_identity'])
        require(old.get('meter_id') == new.get('meter_id') == marker['meter_id'] and old.get('direction') == new.get('direction') == marker['direction'])
        require({k:v for k,v in old.items() if k not in ('installation_id', 'events')} ==
                {k:v for k,v in new.items() if k not in ('installation_id', 'events')})
        require(isinstance(new.get('events'), list) and new['events'][:len(old['events'])] == old['events'])
        validate_journal(old, now=datetime.fromisoformat(marker['at']))
        validate_journal(new)
        resolve_storage(marker['before_key'], lambda item: (item in runtime, runtime.get(item)))


def candidates(options, runtime):
    """Offer existing active journals; the stage performs the evidence checks."""
    from .manual_source import installation_identity
    return [(str(m['id']), d) for m in options.get('meters', []) if m.get('id')
            and m.get('meter_status', 'aktiv') == 'aktiv' and not m.get('exchange_prepared')
            for d in DIRECTIONS if m.get(f'{d}_entity')
            and isinstance(runtime.get(journal_key(m['id'], d, installation_identity(m, d))), dict)]


def stage(options, ledger, runtime, command, ident):
    """Build the exact confirmed configuration after-image without mutation."""
    from .historical_repair import _meter, _segments, _active_register_evidence
    from .manual_source import installation_identity, manual_direction
    from .measurement_validation import direction_meter_data, parse_reading
    require(set(command) == {'kind', 'meter_id', 'direction', 'reason', 'at'} and command['kind'] == 'journal_rebind')
    mid, direction, reason = command['meter_id'], command['direction'], command['reason']
    at = datetime.fromisoformat(command['at'])
    require(isinstance(ident, str) and bool(ident) and direction in DIRECTIONS and at.utcoffset() is not None)
    require(isinstance(reason, str) and reason == reason.strip() and bool(reason))
    validate_runtime(runtime)
    old_meter = _meter(options, mid)
    require(old_meter.get('meter_status', 'aktiv') == 'aktiv' and old_meter.get(f'{direction}_entity'))
    segments = [r for r in _segments(options, ledger).values()
                if str(r.get('meter_id')) == mid and r.get('direction') == direction]
    active = [r for r in segments if not r.get('removed_at')]
    opening = None
    if segments:
        require(len(active) == 1 and _active_register_evidence(old_meter, active[0]))
        installed = datetime.fromisoformat(active[0]['installed_at'])
        opening = parse_reading(active[0]['start_reading'])
    else:
        # Legacy initial register: only an explicit physical installation
        # timestamp qualifies; never derive it from a journal alone.
        view = direction_meter_data(old_meter, direction)
        require(not old_meter.get('meter_changes') and bool(view.get('installed_at')))
        installed = datetime.fromisoformat(view['installed_at'])
    require(installed.utcoffset() is not None and installed <= at)
    old_identity = installation_identity(old_meter, direction)
    old_key = journal_key(mid, direction, old_identity)
    require(marker_key(old_key) not in runtime)
    original = runtime.get(old_key)
    require(isinstance(original, dict) and original.get('meter_id') == mid and original.get('direction') == direction
            and original.get('installation_id') == old_identity)
    state = validate_journal(original, now=at)
    require(installed <= datetime.fromisoformat(original['installed_at']) <= at)
    require(state['mode'] == ('manual' if manual_direction(old_meter, direction) else 'automatic'))
    if opening is not None:
        require(all(parse_reading(row['value']) >= opening and
                    (datetime.fromisoformat(row['measured_at']) != installed or parse_reading(row['value']) == opening)
                    for row in state['readings']))
    new_identity = 'verified-journal:' + digest([mid, direction, old_identity, ident])
    new_key = journal_key(mid, direction, new_identity)
    require(new_key not in runtime and marker_key(new_key) not in runtime)
    marker = dict(version=1, transaction_id=ident, meter_id=mid, direction=direction,
                  before_identity=old_identity, after_identity=new_identity,
                  before_key=old_key, after_key=new_key, before_digest=digest(original), at=command['at'], reason=reason)
    _marker_geometry(marker)
    result = deepcopy(options)
    result.setdefault('physical_meter_periods', [])
    meter = _meter(result, mid)
    require(not any(e.get('id') == ident for m in result['meters'] for e in m.get('assignment_events', [])))
    meter['assignment_events'] = [*meter.get('assignment_events', []),
        dict(id=ident, mode=MODE, at=command['at'], command=deepcopy(command), marker=marker)]
    require(installation_identity(meter, direction) == new_identity)
    return result


def event_for(intent):
    events = [e for m in intent['after']['meters'] for e in m.get('assignment_events', [])
              if e.get('id') == intent['id'] and e.get('mode') == MODE]
    require(len(events) <= 1)
    return events[0] if events else None


def projected_journal(original, marker):
    """Copy all original observation events, including tombstones, unchanged."""
    require(digest(original) == marker['before_digest'])
    result = deepcopy(original)
    result['installation_id'] = marker['after_identity']
    validate_journal(result)
    return result

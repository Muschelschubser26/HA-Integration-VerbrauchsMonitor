"""Lossless detection and conservative repair of legacy segment-ID collisions.

A stable ID is not physical evidence. The raw source lists (including SQL
storage keys) are preserved, and independently identified segments may be repaired only if all effective
references can be retained without changing archived data or journal keys.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from .measurement_validation import parse_reading

MODE = 'register_collision_repair'
ERROR = 'register_collision_requires_evidence'
KEY = 'physical_meter_periods'


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def duplicate_ids(rows):
    """Count original payload IDs, never synthetic SQLite storage IDs."""
    counts = Counter(str(row['id']) for row in rows if row.get('id'))
    return {ident for ident, count in counts.items() if count > 1}


def merge_physical_rows(durable, configured):
    """Merge normal mirrors but reject conflicting stable register owners.

    Options may advance an existing segment from active to retired during a
    committed exchange. That is not an identity conflict. Changing its logical
    meter or direction without an audited identity repair is a conflict.
    """
    if duplicate_ids(durable) or duplicate_ids(configured):
        raise ValueError(ERROR)
    merged = {}
    for row in [*durable, *configured]:
        if not row.get("id"):
            continue
        key = str(row["id"])
        prior = merged.get(key)
        if prior is not None:
            for field in ("meter_id", "direction"):
                if prior.get(field) and row.get(field) and str(prior[field]) != str(row[field]):
                    raise ValueError(ERROR)
        merged[key] = row
    return merged


def raw_rows(connection):
    """Return every physical row with its exact persistent storage key."""
    return [{'storage_id': key, 'payload': json.loads(payload)} for key, payload in
            connection.execute('SELECT record_id,payload FROM vm_physical_meter_periods ORDER BY record_id')]


def conflicts(options, raw):
    """Do not classify an ordinary one-per-source mirror as a collision."""
    return duplicate_ids(options.get(KEY, [])) | duplicate_ids([r['payload'] for r in raw])


def require(condition):
    if not condition:
        raise ValueError(ERROR)


def _contains(value, ident):
    """Conservative reference inventory, including old event/selection IDs."""
    if isinstance(value, dict):
        return ident in value or any(_contains(item, ident) for item in value.values())
    if isinstance(value, list):
        return any(_contains(item, ident) for item in value)
    return isinstance(value, str) and value == ident


def _physical(row, options):
    installation = row.get('physical_installation_id') or row.get('installation_id')
    require(isinstance(installation, str) and bool(installation) and installation != row.get('id'))
    require(row.get('meter_id') and row.get('direction') in ('consumption', 'feed_in'))
    start = datetime.fromisoformat(row['installed_at'])
    require(start.utcoffset() is not None)
    opening, closing = parse_reading(row.get('start_reading')), parse_reading(row.get('end_reading'))
    require(opening is not None)
    if row.get('segment_status') == 'aktiv':
        # A current segment is proven by the independently stored directional
        # installation metadata, not by its (possibly colliding) segment ID.
        require(not row.get('removed_at') and row.get('end_reading') in (None, ''))
        matches = [m for m in options.get('meters', []) if str(m.get('id')) == str(row['meter_id'])]
        require(len(matches) == 1)
        meter = matches[0]; direction = row['direction']
        evidence = meter.get('physical_registers', {}).get(direction, {})
        require(meter.get('meter_status', 'aktiv') == 'aktiv' and meter.get(f'{direction}_entity')
                and evidence.get('installation_id') == installation and evidence.get('installed_at')
                and datetime.fromisoformat(evidence['installed_at']) == start
                and evidence.get('number', '') == row.get('physical_meter_number', ''))
        stop = None
    else:
        require(bool(row.get('removed_at')))
        stop = datetime.fromisoformat(row['removed_at'])
        require(stop.utcoffset() is not None and start < stop and closing is not None and closing >= opening)
    return str(row['meter_id']), row['direction'], installation, start, stop


def _disjoint(a, b):
    """Half-open installation intervals; a live register has no end date."""
    return ((a[4] is not None and a[4] <= b[3]) or
            (b[4] is not None and b[4] <= a[3]))


def _pinned_archive_row(archives, old_id, unique, physical):
    """An exact frozen full-row reference can keep its original ID.

    Never reinterpret a selected physical unit, a partial annual universe,
    an opaque reference or multiple different frozen rows. Such archives
    require a separate versioned reconciliation of their reference graph.
    """
    pinned = set()
    from .settlement_lifecycle import annual_final, lifecycle_state
    for archive in archives:
        if annual_final(archive) and lifecycle_state(archive)!='superseded' and any(archive.get(k) for k in ('annual_scope_snapshot','physical_selection_snapshot','meter_selection_snapshot')):
            scope=archive.get('annual_scope_snapshot') or {}
            maps=(archive.get('meter_directions_snapshot',{}),scope.get('meter_directions',{}),scope.get('logical_meter_directions',{}))
            for mid,direction,_,start,stop in physical:
                if any(mid in mapping for mapping in maps) and start.date().isoformat()<=archive['period_end'] and (stop is None or stop.date().isoformat()>=archive['period_start']):
                    raise ValueError(ERROR)
        if not _contains(archive, old_id):
            continue
        require(not any(archive.get(k) for k in ('annual_scope_snapshot', 'physical_selection_snapshot',
                    'meter_selection_snapshot', 'split_boundary_snapshot', 'partial_annual_archive_ids',
                    'boundary_batch_snapshot', 'coordinated_history_snapshot')))
        rows = [r for r in archive.get('physical_meter_periods_snapshot', []) if r.get('id') == old_id]
        require(len(rows) == 1 and any(rows[0] == r for r in unique))
        require(not _contains({k:v for k,v in archive.items() if k != 'physical_meter_periods_snapshot'}, old_id))
        require(not any(_contains(r, old_id) for r in archive.get('physical_meter_periods_snapshot', []) if r not in rows))
        pinned.add(encoded(rows[0]))
    require(len(pinned) <= 1)
    return next(iter(pinned), None)


def _stage_single(options, raw, ledger, runtime, command, ident):
    """Produce a deterministic repair, preserving both raw source pre-images.

    One collision group may be repaired at a time; other unresolved groups are
    deliberately not silently projected. Distinct readings for the same
    physical identity require a separate historical measurement correction.
    """
    require(set(command) == {'kind', 'segment_id', 'reason', 'at'} and command['kind'] == 'collision')
    reason = command['reason']
    require(isinstance(reason, str) and bool(reason.strip()) and reason == reason.strip())
    at = datetime.fromisoformat(command['at'])
    require(at.utcoffset() is not None and bool(ident))
    old_id = command['segment_id']
    require(isinstance(old_id, str) and old_id in conflicts(options, raw))
    before = [row for row in options.get(KEY, []) if str(row.get('id')) == old_id]
    sql = [row for row in raw if str(row['payload'].get('id')) == old_id]
    a = {encoded(row): row for row in before}
    b = {encoded(row['payload']): row['payload'] for row in sql}
    # One mirror may be an exact subset after a legacy import. Distinct
    # versions of the same row in diverging mirrors are never guessed.
    require(a.keys() <= b.keys() or b.keys() <= a.keys())
    unique = [row for _, row in sorted((a | b).items())]
    physical = [_physical(row, options) for row in unique]
    require(len({(p[1],p[2]) for p in physical}) == len(physical))
    require(all(p[3] <= at and (p[4] is None or p[4] <= at) for p in physical))
    mids = {p[0] for p in physical}
    meters = [m for m in options.get('meters', []) if str(m.get('id')) in mids]
    require(len(meters) == len(mids) and {str(m.get('id')) for m in meters}==mids and not any(m.get('exchange_prepared') for m in meters))
    # Keep a uniquely corroborated frozen reference on its original ID.
    # An unreferenced live segment may keep the ID, too; all other IDs are
    # generated deterministically. No opaque reference is ever remapped.
    pinned = _pinned_archive_row([*options.get('settlements', []), *ledger.get('settlements', [])], old_id, unique, physical)
    active = [encoded(row) for row, p in zip(unique, physical) if p[4] is None]
    if pinned is None and len(active) == 1:
        pinned = active[0]
    for value in (options.get('meters', []), ledger.get('bookings', []),
                  ledger.get('advance_rates', []), ledger.get('monthly_advances', []),
                  ledger.get('booking_history', []), runtime):
        require(not _contains(value, old_id))
    from .measurement_history import journal_key
    require(not any(journal_key(p[0],p[1],old_id) in runtime for p in physical))
    all_other = [row for row in options.get(KEY, []) if str(row.get('id')) != old_id]
    all_other += [r['payload'] for r in raw if str(r['payload'].get('id')) != old_id]
    # Distinct segments for one logical direction cannot overlap.
    for i, p in enumerate(physical):
        for q in physical[i+1:]:
            require(p[:2] != q[:2] or _disjoint(p,q))
        for row in all_other:
            if str(row.get('meter_id')) != p[0] or row.get('direction') != p[1]:
                continue
            start = datetime.fromisoformat(row['installed_at'])
            stop = datetime.fromisoformat(row['removed_at']) if row.get('removed_at') else None
            require(start.utcoffset() is not None and (stop is None or stop.utcoffset() is not None))
            require(_disjoint(p, (None, None, None, start, stop)))
    used = {str(r.get('id')) for r in all_other}
    used |= {r['storage_id'] for r in raw if r not in sql}
    replacements = []
    for row in unique:
        new = deepcopy(row)
        if len(unique) > 1 and encoded(row) != pinned:
            new['id'] = 'verified-segment:' + sha256(encoded([old_id, row]).encode()).hexdigest()
        require(new['id'] not in used)
        used.add(new['id'])
        replacements.append(new)
    result = deepcopy(options)
    result[KEY] = [deepcopy(row) for row in options.get(KEY, []) if str(row.get('id')) != old_id] + replacements
    event = {'id': ident, 'mode': MODE, 'at': command['at'], 'command': deepcopy(command),
             'original': {'options': deepcopy(before), 'sql': deepcopy(sql)},
             'replacement': deepcopy(replacements)}
    require(not any(e.get('id') == ident for m in result['meters'] for e in m.get('assignment_events', [])))
    for meter in result['meters']:
        if str(meter['id']) in mids:
            meter['assignment_events'] = [*meter.get('assignment_events', []), deepcopy(event)]
    return result


def collision_ids(command):
    """Return the explicitly confirmed collision groups (legacy commands included)."""
    if 'segment_ids' not in command:
        return {command['segment_id']}
    ids = command['segment_ids']
    require(isinstance(ids, list) and all(isinstance(i, str) and i for i in ids)
            and len(ids) >= 2 and ids == sorted(set(ids)))
    return set(ids)


def stage(options, raw, ledger, runtime, command, ident):
    """Stage one collision or an atomic, explicitly enumerated set of groups.

    Each group must independently pass the existing physical and reference
    checks. All original raw rows and their storage keys are preserved in one
    common audit. The operation has no side effects on failure, including when
    a later group is ambiguous. This is not a general archive-reference repair.
    """
    if 'segment_ids' not in command:
        return _stage_single(options, raw, ledger, runtime, command, ident)
    require(set(command) == {'kind', 'segment_ids', 'reason', 'at'} and command['kind'] == 'collision')
    ids = collision_ids(command)
    require(ids == conflicts(options, raw))
    result, projected = deepcopy(options), deepcopy(raw)
    replacements = []
    for index, old_id in enumerate(sorted(ids)):
        single = {'kind':'collision', 'segment_id':old_id, 'reason':command['reason'], 'at':command['at']}
        local_id = f'{ident}:group:{index}'
        result = _stage_single(result, projected, ledger, runtime, single, local_id)
        event = event_for({'id':local_id, 'after':result})
        require(event is not None)
        new = event['replacement']
        replacements.extend(deepcopy(new))
        # Simulate the exact SQL projection without mutating the input. Keep
        # other groups present so cross-group physical overlaps still fail.
        projected = [r for r in projected if str(r['payload'].get('id')) != old_id]
        projected.extend({'storage_id':r['id'], 'payload':deepcopy(r)} for r in new)
        projected.sort(key=lambda r:r['storage_id'])
        for meter in result['meters']:
            if any(e.get('id') == local_id for e in meter.get('assignment_events', [])):
                meter['assignment_events'] = [e for e in meter['assignment_events'] if e.get('id') != local_id]
    require(not conflicts(result, projected))
    affected = {str(r['meter_id']) for r in replacements}
    event = {'id':ident, 'mode':MODE, 'at':command['at'], 'command':deepcopy(command),
             'original': {'options':deepcopy([r for r in options.get(KEY, []) if str(r.get('id')) in ids]),
                          'sql':deepcopy([r for r in raw if str(r['payload'].get('id')) in ids])},
             'replacement':replacements}
    require(not any(e.get('id') == ident for m in result['meters'] for e in m.get('assignment_events', [])))
    for meter in result['meters']:
        if str(meter['id']) in affected:
            meter['assignment_events'] = [*meter.get('assignment_events', []), deepcopy(event)]
    return result


def event_for(intent):
    events = [event for meter in intent['after']['meters'] for event in meter.get('assignment_events', [])
              if event.get('id') == intent['id'] and event.get('mode') == MODE]
    if not events:
        return None
    require(all(event==events[0] for event in events))
    return events[0]


def matches(options, intent, phase):
    image = intent['before' if phase == 0 else 'after']
    return all(options.get(key, []) == image[key] for key in ('meters', KEY))

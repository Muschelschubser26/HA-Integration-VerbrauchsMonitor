"""Local, profile-based device discovery; no registry mapping lookups.

Profiles recognize a device from a combination of integration and sensor roles.
Unrecognized but plausible devices are offered separately for manual selection.
"""
import json
import re
from collections import defaultdict
from .measurement_validation import reading_in_kwh, power_in_w
from pathlib import Path
from collections.abc import Mapping


def default_profiles():
    """Load versioned, shipped recognition profiles (also seeded into SQLite)."""
    return json.loads(Path(__file__).with_name('reader_profiles.json').read_text(encoding='utf-8'))


def _attrs(state):
    return getattr(state, 'attributes', {}) or {}


def _name(value):
    return re.sub(r'[^a-z0-9]+', '_', str(value or '').casefold().replace('ä','ae').replace('ö','oe').replace('ü','ue')).strip('_')


def _names(entry, state):
    return [_name(value) for value in (getattr(entry, 'original_name', ''), getattr(entry, 'name', ''), getattr(entry, 'entity_id', ''), _attrs(state).get('friendly_name', '')) if value]


def _alias(entry, state, aliases):
    return any(name == alias or name.endswith('_' + alias) for name in _names(entry, state) for alias in aliases)


def _alias_rank(entry, state, aliases):
    """Prefer registry original name, then technical identity, then editable names."""
    sources = (getattr(entry, 'original_name', ''), getattr(entry, 'unique_id', ''),
               getattr(entry, 'name', ''), _attrs(state).get('friendly_name', ''),
               getattr(entry, 'entity_id', ''))
    for source_index, source in enumerate(sources):
        name = _name(source)
        for alias_index, alias in enumerate(aliases):
            if name == alias or name.endswith('_' + alias):
                return (source_index, alias_index)
    return None


def _profile_priority(group, profile):
    """Rank weak Tasmota signatures without treating them as confirmed roles."""
    if not any(getattr(entry, 'platform', None) in profile['platforms'] for entry, _ in group):
        return None
    eligible = [(entry, state) for entry, state in group if getattr(entry, 'platform', None) in profile['platforms']]
    for index, aliases in enumerate(profile.get('priority', []), 1):
        for entry, state in eligible:
            if index <= 2 and _alias(entry, state, aliases):
                return index
            if index == 3 and any('e320' in name.split('_') for name in _names(entry, state)):
                return index
            if index == 4 and any(_name(value).startswith('e') for value in (getattr(entry, 'original_name', ''), getattr(entry, 'name', '')) if value):
                return index
    return None


def decode_meter_number(raw, profile, group):
    """Decode only the demonstrated LGZ E320 SML format; unknown hex stays manual."""
    if not re.fullmatch(r'[0-9a-fA-F]{20}', raw):
        # Other long hexadecimal identifiers are not printable meter numbers.
        if re.fullmatch(r'[0-9a-fA-F]{12,}', raw) and re.search(r'[a-fA-F]', raw):
            return None
        return raw
    if not profile or profile.get('meter_number_decoder') != 'sml_lgz_e320':
        return None
    if not any('e320' in name.split('_') for entry, state in group for name in _names(entry, state)):
        return None
    data = bytes.fromhex(raw)
    if data[:5] != b'\x0a\x01LGZ':
        return None
    serial = int.from_bytes(data[5:], 'big')
    if serial > 9_999_999_999:
        return None
    return f'1LGZ{serial:010d}'


def _unit(entry, state):
    return str(_attrs(state).get('unit_of_measurement') or getattr(entry, 'unit_of_measurement', '') or '')


def _class(entry, state):
    return str(_attrs(state).get('device_class') or getattr(entry, 'original_device_class', '') or '')


def _energy(entry, state, relaxed=False):
    unit, cls = _unit(entry, state), _class(entry, state)
    state_class = _attrs(state).get('state_class', '')
    return ((bool(unit) and reading_in_kwh(1, unit) is not None) or (relaxed and not unit)) and cls in ('', 'energy') and (state_class in ('', 'total', 'total_increasing') or (relaxed and state_class == 'measurement'))


def _power(entry, state):
    return bool(_unit(entry, state)) and power_in_w(1, _unit(entry, state)) is not None and _class(entry, state) in ('', 'power')


def _profile_roles(group, profile):
    """Recognize a full sensor signature, not just energy/power or model name."""
    roles = defaultdict(list)
    ranked = defaultdict(list)
    if not any(getattr(entry, 'platform', None) in profile['platforms'] for entry, _ in group):
        return None
    for entry, state in group:
        if getattr(entry, 'platform', None) not in profile['platforms']:
            continue
        matched = []
        for role, aliases in profile['roles'].items():
            rank = _alias_rank(entry, state, aliases)
            if rank is None:
                continue
            if role in ('consumption_entity', 'feed_in_entity') and not _energy(entry, state, profile.get('allow_missing_counter_metadata', False)):
                continue
            if role.endswith('power_entity') and not _power(entry, state):
                continue
            matched.append((role, rank))
        if matched:
            # A user-assigned name cannot override a conflicting original role.
            best_rank = min(rank for _, rank in matched)
            best_roles = [(role, rank) for role, rank in matched if rank == best_rank]
            if len(best_roles) != 1:
                continue
            role, rank = best_roles[0]
            ranked[role].append((rank, entry.entity_id, state))
    for role, candidates in ranked.items():
        best = min(item[0] for item in candidates)
        roles[role] = [(entity, state) for rank, entity, state in candidates if rank == best]
    # Each profile declares its own sufficient combinations of unique roles.
    if not any(all(len(roles[role]) == 1 for role in combination) for combination in profile['match_any']):
        return None
    return roles


def _generic_roles(group):
    roles = defaultdict(list)
    for entry, state in group:
        if _alias(entry, state, ('meter_number', 'meter_serial', 'zaehlernummer', '96_1_0')):
            roles['meter_number'].append((entry.entity_id, state))
            continue
        # Explicit direction suffixes only; device names do not establish direction.
        imported = _alias(entry, state, ('e_in', '1_8_0', '1_7_0', 'energy_import', 'total_import', 'power_import'))
        exported = _alias(entry, state, ('e_out', '2_8_0', '2_7_0', 'energy_export', 'total_export', 'power_export'))
        if imported != exported:
            direction = 'consumption' if imported else 'feed_in'
            if _energy(entry, state):
                roles[direction + '_entity'].append((entry.entity_id, state))
            elif _power(entry, state):
                roles[direction + '_power_entity'].append((entry.entity_id, state))
        elif _power(entry, state):
            roles['shared_power_entity'].append((entry.entity_id, state))
    return roles


def discover_readers(entries, devices, states, used=(), profiles=None):
    """Return recognized profiles first, then possible devices; ambiguous fields stay empty.

    `devices` is a DeviceRegistry (async_get), never DeviceRegistry.devices.
    Plain mappings are accepted for isolated tests and non-HA callers only.
    """
    if profiles is None:
        profiles = default_profiles()
    lookup = devices.get if isinstance(devices, Mapping) else devices.async_get
    groups = defaultdict(list)
    used = set(used)
    for entry in entries:
        entity_id = getattr(entry, 'entity_id', '')
        device_id = getattr(entry, 'device_id', None)
        if not device_id or not entity_id.startswith('sensor.') or entity_id.startswith('sensor.verbrauchsmonitor_') or getattr(entry, 'platform', None) == 'verbrauchsmonitor' or getattr(entry, 'disabled_by', None) or str(getattr(entry, 'entity_category', '') or '').lower().endswith('diagnostic'):
            continue
        groups[device_id].append((entry, states.get(entity_id)))
    result = []
    for device_id, group in groups.items():
        device = lookup(device_id)
        if device is None:
            continue
        matches = [(p, roles) for p in profiles if (roles := _profile_roles(group, p)) is not None]
        profile, roles = matches[0] if len(matches) == 1 else (None, _generic_roles(group))
        priorities = [priority for p in profiles if (priority := _profile_priority(group, p)) is not None]
        priority = min(priorities, default=None)
        counters = [item for role in ('consumption_entity', 'feed_in_entity') for item in roles[role]]
        possible = counters or [(entry.entity_id, state) for entry, state in group if (bool(_unit(entry, state)) and reading_in_kwh(1, _unit(entry, state)) is not None and _class(entry, state) in ('', 'energy')) or _alias(entry, state, ('e_in', 'e_out', '1_8_0', '2_8_0', 'energy_import', 'energy_export'))]
        # Known and suspected devices remain visible even if their counters are occupied.
        # Audio and other non-meter devices must never enter the fallback solely via power.
        if not profile and priority is None and (not possible or all(entity in used for entity, _ in possible)):
            continue
        if not profile and priority is None and all(getattr(entry, 'platform', None) == 'sonos' for entry, _ in group):
            continue
        fields, units, occupied = {}, {}, {}
        raw_number = None
        for role, candidates in roles.items():
            if len(candidates) != 1:
                continue
            entity, state = candidates[0]
            if entity in used:
                occupied[role] = entity
                continue
            if role == 'meter_number':
                number = str(getattr(state, 'state', '') or '').strip()
                if number.lower() not in ('', 'unknown', 'unavailable', 'none'):
                    raw_number = number
                    converted = decode_meter_number(number, profile, group)
                    if converted is not None:
                        fields[role] = converted
            else:
                fields[role] = entity
                if profile and role in ('consumption_entity', 'feed_in_entity') and not _attrs(state).get('unit_of_measurement'):
                    units[entity] = profile['counter_unit']
        directions = [role for role in ('consumption_entity', 'feed_in_entity') if roles[role]]
        if len(directions) == 1 and fields.get('shared_power_entity'):
            fields.setdefault(directions[0].replace('_entity', '_power_entity'), fields.pop('shared_power_entity'))
        item = {'id': device_id, 'name': getattr(device,'name_by_user',None) or getattr(device,'name',None) or device_id, 'fields': fields, 'profile_id': profile['id'] if profile else None, 'units': units}
        if priority is not None:
            item['priority'] = priority
        if occupied:
            item['occupied'] = occupied
        if raw_number and profile and profile.get('meter_number_decoder'):
            item['raw_meter_number'] = raw_number
        result.append(item)
    return sorted(result, key=lambda item: (0 if item['profile_id'] else 1 if 'priority' in item else 2, item.get('priority', 99), item['name'].casefold(), item['id']))


# R0240: conservative, direction-specific picker policy. A matching name is
# evidence for ordering only; it is never sufficient to auto-assign a sensor.
PICKER_FIELDS = ('consumption_entity', 'feed_in_entity', 'consumption_power_entity', 'feed_in_power_entity')
_METER_WORDS = ('stromzaehler', 'stromzahler', 'energiezaehler', 'energiezahler', 'energymeter', 'smartmeter', 'electricitymeter')
_DIRECTION_WORDS = {
    'consumption': ('verbrauch', 'netzbezug', 'bezug', 'consumption', 'import'),
    'feed_in': ('einspeisung', 'rueckspeisung', 'ruckspeisung', 'feedin', 'export'),
}
# Require a matching pair of independent metadata values. A missing or
# contradictory value is never sufficient to exclude a sensor.
_UNRELATED = {
    'temperature': {'°c', '°f', 'k'}, 'humidity': {'%'}, 'illuminance': {'lx'},
    'battery': {'%'}, 'pressure': {'pa', 'hpa', 'kpa', 'bar', 'mbar', 'psi'},
    'carbon_dioxide': {'ppm'}, 'carbon_monoxide': {'ppm'}, 'wind_speed': {'m/s', 'km/h', 'mph'},
    'precipitation': {'mm', 'in'}, 'monetary': {'eur/l', '€/l', 'usd/gal'},
}


def _picker_rank(entry, state, role, profiles):
    """Return an ordered evidence rank, or None for a clearly unrelated sensor."""
    names = _names(entry, state)
    compact = [name.replace('_', '') for name in names]
    direction = 'feed_in' if role.startswith('feed_in') else 'consumption'
    power = role.endswith('power_entity')
    words = _DIRECTION_WORDS[direction]
    # Keep one-letter abbreviations from matching unrelated words.
    named_direction = any(word in name for name in compact for word in words if len(word) > 3)
    named_meter = any(word in name for name in compact for word in _METER_WORDS)
    unit, cls = _unit(entry, state), _class(entry, state).lower()
    known = False
    rank = 60
    for profile in profiles:
        if getattr(entry, 'platform', None) not in profile['platforms']:
            continue
        aliases = profile['roles'].get(role, [])
        if power:
            aliases = [*aliases, *profile['roles'].get('shared_power_entity', [])]
        # Match aliases before broad weak signatures, regardless of renamed ID.
        for index, alias in enumerate(aliases):
            if _alias(entry, state, [alias]):
                rank = min(rank, index + 1)
                known = True
        if not power and any('e320' in name.split('_') for name in names):
            rank = min(rank, 4)
        original = _name(getattr(entry, 'original_name', ''))
        if not power and (original.startswith('e') or any(name.split('_')[-1].startswith('e') for name in names if name)):
            rank = min(rank, 5)
        # Even another role is evidence that metadata may be misleading.
        known = known or any(_alias(entry, state, aliases) for aliases in profile['roles'].values())
    if not known and not named_meter and not named_direction and _attrs(state).get('state_class') != 'total_increasing' and unit.lower() in _UNRELATED.get(cls, ()):
        # Do not exclude when registry and state metadata explicitly disagree.
        original_class = str(getattr(entry, 'original_device_class', '') or '').lower()
        original_unit = str(getattr(entry, 'unit_of_measurement', '') or '').lower()
        if (not original_class or original_class == cls) and (not original_unit or original_unit == unit.lower()):
            return None
    if named_meter and named_direction:
        rank = min(rank, 10)
    elif named_direction:
        rank = min(rank, 12)
    elif named_meter:
        rank = min(rank, 14)
    if (power and ((bool(unit) and power_in_w(1, unit) is not None) or cls == 'power')) or (not power and ((bool(unit) and reading_in_kwh(1, unit) is not None) or cls == 'energy')):
        rank = min(rank, 20)
    return rank


def picker_candidates(entries, states, used=(), profiles=None):
    """Provide compact candidate data for ordered dropdowns, including YAML sensors.

    Disabled entries and entities occupied by a different active meter cannot
    be selected through the picker. Manual entry is validated separately.
    """
    from types import SimpleNamespace
    profiles = default_profiles() if profiles is None else profiles
    entries = {entry.entity_id: entry for entry in entries if entry.entity_id.startswith('sensor.')}
    live = states if isinstance(states, Mapping) else {state.entity_id: state for state in states.async_all('sensor')}
    for entity_id in live:
        if entity_id.startswith('sensor.') and entity_id not in entries:
            entries[entity_id] = SimpleNamespace(entity_id=entity_id)
    result = []
    for entity_id, entry in sorted(entries.items()):
        if getattr(entry, 'disabled_by', None):
            continue
        state = live.get(entity_id)
        ranks = {role: _picker_rank(entry, state, role, profiles) for role in PICKER_FIELDS}
        if all(rank is None for rank in ranks.values()):
            continue
        name = _attrs(state).get('friendly_name') or getattr(entry, 'name', None) or getattr(entry, 'original_name', None) or entity_id
        result.append({'id': entity_id, 'name': str(name), 'device': getattr(entry, 'device_id', None),
                       'ranks': ranks, 'occupied': entity_id in used})
    return result

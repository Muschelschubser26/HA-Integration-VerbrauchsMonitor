"""Derive a frozen archive correction from one confirmed journal proof revision.

The physical identity is obtained from persisted topology, never from a meter
number or an arbitrary equal raw value. Incomplete/ambiguous archives block
coupled mode. The independent documentary workflow remains available.
"""
from copy import deepcopy
from datetime import date
from zoneinfo import ZoneInfo

from .manual_source import installation_identity, retired_journal_meter
from .measurement_history import validate_journal
from .register_epochs import (PROOF, _event, eligible_segments, identity, plan_archive,
                              require, revision_proof, stamp)
from .settlement_lifecycle import annual_final, lifecycle_state


def physical_group(data, meter, journal):
    """Resolve one persisted physical register for the selected journal."""
    mid, direction = journal['meter_id'], journal['direction']
    require(str(meter['id']) == mid and installation_identity(meter, direction) == journal['installation_id'])
    segments = [row for row in data['physical_meter_periods']
                if str(row.get('meter_id')) == mid and row.get('direction') == direction]
    retired = meter.get('_vm_retired_segment')
    if retired:
        matches = [row for row in segments if str(row.get('id')) == retired['id']]
        require(len(matches) == 1 and retired_journal_meter(matches[0]) == meter)
    else:
        active = [row for row in data['meters'] if str(row.get('id')) == mid
                  and row.get('meter_status', 'aktiv') == 'aktiv' and not row.get('exchange_prepared')]
        require(len(active) == 1 and installation_identity(active[0], direction) == journal['installation_id'])
        require(active[0].get(f'{direction}_entity') == meter.get(f'{direction}_entity'))
        configured = active[0].get('physical_registers', {}).get(direction, {}).get('installation_id')
        require(configured == meter.get('physical_registers', {}).get(direction, {}).get('installation_id'))
        matches = [row for row in segments if not row.get('removed_at') and row.get('segment_status', 'aktiv') == 'aktiv'
                   and (not configured or identity(row) == str(configured))]
        # Legacy topology is acceptable only if the physical installation
        # has an explicit, identical timestamp and a unique persisted row.
        if not configured:
            known = meter.get('installed_at') or meter.get('exchange_datetime')
            require(known and 'T' in str(known))
            matches = [row for row in matches if stamp(row['installed_at']) == stamp(known)]
    require(len(matches) == 1 and identity(matches[0]))
    group = matches[0]
    require(stamp(group['installed_at']) <= stamp(journal['installed_at']))
    return identity(group)


def _overlap(a, b):
    return stamp(a['start_at']) <= stamp(b['end_at']) and stamp(b['start_at']) <= stamp(a['end_at'])


def _project(raw_events, segments, row, zone):
    """Attribute each event to the archive's single physical segment and date."""
    result = []
    period_start, period_end = date.fromisoformat(row['period_start']), date.fromisoformat(row['period_end'])
    for raw in raw_events:
        first, last = stamp(raw['start_at']), stamp(raw['end_at'])
        left, right = first.astimezone(zone).date(), last.astimezone(zone).date()
        if right < period_start or left > period_end:
            continue
        matches = [s for s in segments if stamp(s['installed_at']) <= last
                   and (not s.get('removed_at') or stamp(s['removed_at']) >= first)]
        if not matches:
            continue
        require(len(matches) == 1 and period_start <= left <= right <= period_end)
        segment = matches[0]
        event = {**raw, 'segment_id': str(segment['id']), 'installation_id': identity(segment),
                 'meter_id': str(segment['meter_id']), 'direction': segment['direction']}
        result.append(_event(segment, event, zone)[0])
    return result


def plan_coupled_archives(data, meter, old_journal, new_journal, command, *, legacy_timezone=None):
    """Return the complete replacement command list for the changed proof.

    This is deliberately deterministic, so the exact preview is checked again
    under the writer lock. Unrelated archive events are preserved. An existing
    conflicting event is never silently replaced by a journal certificate.
    """
    from .operational_epochs import observation_rows
    old_view, new_view = validate_journal(old_journal), validate_journal(new_journal)
    previous = next((r for r in old_view.get('register_epoch_evidence', [])
                     if r['id'] == command['replaces']), None)
    current = next((r for r in new_view.get('register_epoch_evidence', [])
                    if r['id'] == command['id']), None)
    require((command['replaces'] is None or previous is not None)
            and (command['window'] is None or (current is not None and not current['conflict'])))
    old_events = previous['window']['events'] if previous else []
    new_events = current['window']['events'] if current else []
    raw_events = old_events + new_events
    if not raw_events:
        return []
    # The absence of annual archives does not require a physical mapping.
    # For any possible relevant archive, demand a persisted physical identity.
    archives = [row for row in data['settlements'] if annual_final(row) and lifecycle_state(row) != 'superseded']
    if not archives:
        return []
    group = physical_group(data, meter, old_journal)
    direction = old_journal['direction']
    commands = []
    for row in archives:
        zone_name = row.get('accounting_timezone') or (row.get(PROOF) or {}).get('timezone') or legacy_timezone
        # Legacy records require an explicitly previewed timezone. The current
        # HA timezone can be offered, but never silently substituted here.
        segments = [s for s in row.get('physical_meter_periods_snapshot', [])
                    if s.get('direction') == direction and identity(s) == group]
        logical = (direction in row.get('meter_directions_snapshot', {}).get(old_journal['meter_id'], [])
                   or any(str(l.get('meter_id')) == old_journal['meter_id'] and l.get('direction') == direction
                          for l in row.get('result_snapshot', {}).get('lines', [])))
        if not segments and not logical:
            continue
        # A UTC-day envelope of one day on both sides is sufficient for the
        # initial potential-match test, including all civil timezone offsets.
        left, right = date.fromisoformat(row['period_start']), date.fromisoformat(row['period_end'])
        if not any(stamp(e['start_at']).date().toordinal() <= right.toordinal() + 1
                   and stamp(e['end_at']).date().toordinal() >= left.toordinal() - 1 for e in raw_events):
            continue
        require(zone_name is not None)
        zone = ZoneInfo(zone_name)
        actual = [e for e in raw_events if stamp(e['start_at']).astimezone(zone).date() <= right
                  and stamp(e['end_at']).astimezone(zone).date() >= left]
        if not actual:
            continue
        if not segments:
            # Same logical direction but a different, proven installation may
            # be harmless (e.g. a later exchange). Unknown topology is not.
            alternatives = [s for s in row.get('physical_meter_periods_snapshot', [])
                            if s.get('direction') == direction and str(s.get('meter_id')) == old_journal['meter_id']]
            require(bool(alternatives) and all(identity(s) and s.get('installed_at') for s in alternatives))
            require(all(not (stamp(s['installed_at']) <= stamp(e['end_at']) and
                            (not s.get('removed_at') or stamp(s['removed_at']) >= stamp(e['start_at'])))
                        for s in alternatives for e in actual))
            continue
        if not any(stamp(s['installed_at']) <= stamp(e['end_at']) and
                   (not s.get('removed_at') or stamp(s['removed_at']) >= stamp(e['start_at']))
                   for s in segments for e in actual):
            continue
        require(lifecycle_state(row) == 'active')
        eligible = eligible_segments(row)
        segments = [s for s in eligible if s.get('direction') == direction and identity(s) == group]
        require(bool(segments))
        old = _project(old_events, segments, row, zone)
        new = _project(new_events, segments, row, zone)
        if not old and not new:
            continue
        existing = deepcopy(row.get(PROOF, {}).get('events', []))
        # If a previously coupled event was independently altered, do not
        # erase it; the user must resolve that conflicting certificate first.
        for item in old:
            if item in existing:
                existing.remove(item)
            else:
                require(not any(e['segment_id'] == item['segment_id'] and _overlap(e, item) for e in existing))
        for item in new:
            if item not in existing:
                require(not any(e['segment_id'] == item['segment_id'] and _overlap(e, item) for e in existing))
                existing.append(item)
        existing.sort(key=lambda e: (e['start_at'], e['segment_id']))
        prior = row.get(PROOF)
        if existing == (prior or {}).get('events', []):
            continue
        evidence = (revision_proof(prior, existing, command['reason']) if prior else
                    dict(version=1, timezone=zone.key, reason=command['reason'], events=existing))
        plan_archive(row, evidence)
        # The new archive proof must also explain every effective original
        # journal observation, including the witnesses of an actual decrease.
        # A retraction cannot turn an observed reset into a fictitious normal
        # increasing span. Do not copy mutable journal data into the archive.
        from .register_epochs import _calculation_basis
        from .settlement_report import calculate_settlement
        source, readings = _calculation_basis(row)
        source[PROOF] = evidence
        observations = []
        for raw in observation_rows(new_view):
            at = stamp(raw['measured_at'])
            if raw.get('deleted') or not left <= at.astimezone(zone).date() <= right:
                continue
            matching = [s for s in segments if stamp(s['installed_at']) <= at and
                        (not s.get('removed_at') or at < stamp(s['removed_at']))]
            if matching:
                require(len(matching) == 1)
                observations.append(dict(meter_id=str(matching[0]['meter_id']), direction=direction,
                                         observed_at=at.isoformat(), value=raw['value']))
        source['register_observations_snapshot'] = observations
        calculate_settlement(source, readings)
        commands.append((deepcopy(row), evidence))
    return sorted(commands, key=lambda cmd: (cmd[0]['period_start'], str(cmd[0]['id'])))

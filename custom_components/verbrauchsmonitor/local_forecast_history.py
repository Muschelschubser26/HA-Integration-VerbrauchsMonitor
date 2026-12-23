"""Local, provenance-checked forecast history; no Recorder dependency.

Use measured samples and explicit journal decisions only. Unknown intervals
are not filled by interpolated counter states. A counter decrease or an
unresolved conflicting observation separates series rather than fabricating
energy across the discontinuity.
"""
from datetime import timedelta
from bisect import bisect_left, bisect_right
from .automatic_readings import _utc
from .manual_source import read_journal, installation_identity, retired_journal_meter, manual_direction
from .measurement_history import validate_journal
from .measurement_validation import parse_reading
from .meter_readings import valid_sample
from .acquisition_switch import source_windows, source_view_at


def _segments(meter, direction, journal, raw, start, end):
    """Split at ambiguous/deleted points and counter discontinuities."""
    points = {}
    def add(at, value):
        if start <= at <= end:
            if at not in points:
                points[at] = value
            elif points[at] != value:
                points[at] = None
    # Build immutable association windows once, not once per raw observation.
    # Equal-to-boundary samples belong to the following source, as before.
    try:
        windows = source_windows(meter, direction)
        bounds = [_utc(view["_vm_source_interval_end"]) for view in windows[:-1]]
        manual = [manual_direction(view, direction) for view in windows]
    except (ValueError, KeyError, TypeError, ArithmeticError):
        # Preserve the old per-observation fail-closed behaviour for malformed
        # legacy associations. A bad raw sample must not erase journal evidence.
        windows = None
    cutoff = end + timedelta(microseconds=1)
    max_age = end - start + timedelta(seconds=1)
    for sample in raw:
        try:
            at = _utc(sample['at'])
            if windows is None:
                view = source_view_at(meter, direction, at)
                is_manual = manual_direction(view, direction)
            else:
                index = bisect_right(bounds, at)
                view, is_manual = windows[index], manual[index]
            if not is_manual:
                value = valid_sample(sample, view, direction, cutoff, max_age)
                if value is not None:
                    add(at, value)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            continue
    excluded = []
    if journal:
        from .operational_epochs import observation_rows
        state = validate_journal(journal)
        rows = observation_rows(state)
        # Do not let a confirmed multi-wrap or disputed proof appear as a
        # normal increasing interval. The exact epoch calculation is owned by
        # accounting; exclude affected forecast intervals, never guess wraps.
        for evidence in state.get('register_epoch_evidence', []):
            window = evidence['window']
            items = [window] if evidence['conflict'] else window['events']
            excluded.extend((_utc(item['start_at']), _utc(item['end_at'])) for item in items)
        for row in rows:
            at = _utc(row['measured_at'])
            if not start <= at <= end:
                continue
            value = None if row.get('deleted') else parse_reading(row['value'])
            if row.get('deleted') or row.get('corrections'):
                points[at] = value
            else:
                add(at, value)
    excluded.sort()
    ends = [right for _, right in excluded]
    result, current = [], []
    for at, value in sorted(points.items()):
        # Epoch windows are nonoverlapping by journal validation. Inclusive
        # edges also prevent a zero-duration reset from being bridged.
        blocked = False
        if current and excluded:
            index = bisect_left(ends, current[-1][0])
            blocked = index < len(excluded) and excluded[index][0] <= at
        if value is None or (current and (blocked or value < current[-1][1])):
            if current:
                result.append(current)
            current = []
        if value is not None:
            current.append((at, value))
    if current:
        result.append(current)
    return result


def local_history(hass, meter, direction, start, end):
    """Return independent physical series and whether local evidence exists.

    This is synchronous executor work. Journal and raw observations are both
    local. Never query external statistics or cross a physical replacement.
    """
    from .database import archived_automatic_samples
    result, present = [], False
    identities = {installation_identity(meter, direction)}
    contexts = []
    for row in meter.get('vm_physical_meter_periods', []):
        if str(row.get('meter_id')) != str(meter['id']) or row.get('direction') != direction or not row.get('removed_at'):
            continue
        context = retired_journal_meter(row)
        stop = _utc(row['removed_at'])
        if context is None or not start < stop <= end:
            continue
        ident = installation_identity(context, direction)
        if ident in identities:
            raise ValueError('Ambiguous physical forecast installation')
        identities.add(ident)
        contexts.append((context, stop))
    contexts.append((meter, end))
    # All retired installations of this logical meter share the archive key.
    # Fetch once and let the existing physical/source identity checks filter.
    raw = archived_automatic_samples(hass, meter['id'], direction, start, end+timedelta(microseconds=1))
    present = bool(raw)
    for context, stop in contexts:
        journal = read_journal(hass, context, direction)
        present = present or bool(journal and journal.get('events'))
        result.extend(_segments(context, direction, journal, raw, start, stop))
    return result, present


def hourly_rows(segments):
    """Return only exact adjacent UTC hourly readings from one valid series.

    An isolated endpoint is not an hourly actual. A break inside an hour
    prevents evaluation, even if its first and last readings are present.
    """
    from datetime import timezone
    rows = []
    for group in segments:
        boundaries = [(at.astimezone(timezone.utc), value) for at, value in group
                      if not (at.astimezone(timezone.utc).minute or at.second or at.microsecond)]
        for (left, first), (right, last) in zip(boundaries, boundaries[1:]):
            if right-left == timedelta(hours=1):
                rows.append({'start': left, 'energy_delta': str(last-first)})
    return rows

"""Manage provable automatic observations without rewriting HA Recorder.

The local acquisition journal is the audit authority. Existing SQLite daily
snapshots are eligible only if the physical meter, direction, entity and
installation identity match. Active calculation anchors remain protected:
editing those requires a dedicated recalculation transaction, not a row edit.
"""
from datetime import datetime, timedelta, timezone, time
from hashlib import sha256
from decimal import Decimal
from .manual_source import (installation_identity, manual_direction, read_journal,
                            validate_observation_anchor)
from .measurement_history import validate_journal
from .measurement_validation import parse_reading, latest_explicit_exchange


class AutomaticReadingProtected(ValueError):
    """The observation is a live or billing/period anchor, not a free row."""


def _utc(value):
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Missing observation timezone")
    return stamp.astimezone(timezone.utc)


def _snapshot_row(sample, meter, direction, now):
    """Convert a retained raw observation only after physical identity checks."""
    from .meter_readings import valid_sample
    if not isinstance(sample, dict):
        return None
    try:
        stamp = _utc(sample["at"])
        from .acquisition_switch import source_view_at
        meter = source_view_at(meter, direction, stamp)
        if manual_direction(meter, direction):
            return None
        if stamp > now or (meter.get("_vm_retired_segment") and stamp > _utc(meter["_vm_retired_segment"]["removed_at"])):
            return None
        value = valid_sample(sample, meter, direction, now + timedelta(microseconds=1),
                             now - stamp + timedelta(seconds=1))
        if value is None or max(0, -value.as_tuple().exponent) > 6:
            return None
        validate_observation_anchor(meter, direction, stamp, value, now)
    except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError):
        return None
    key = f'{meter["id"]}/{direction}/{installation_identity(meter,direction)}/{sample["entity"]}/{stamp.isoformat()}'
    return {"id": "auto-" + sha256(key.encode()).hexdigest(), "measured_at": stamp.isoformat(),
            "value": format(value,"f"), "source":"automatic", "source_entity":sample["entity"],
            "deleted":False,"corrections":[],"snapshot":True}


def automatic_rows(hass, meter, direction, journal, now, recorder_rows=(), *, include_live=True):
    """Merge the journal and the retained exact SQLite samples without writing.

    Recorder rows are supplied only for a verified installation and selected interval. An existing row (including a deleted
    row) owns its timestamp, so a deleted observation cannot reappear through
    a raw snapshot. Manual observations never appear in the automatic menu.
    """
    from .database import runtime_store_get
    records = validate_journal(journal)["all_readings"] if journal else []
    occupied = {r["measured_at"] for r in records}
    rows = [r for r in records if r["source"] == "automatic" and not r["deleted"]]
    _, stored = runtime_store_get(hass, f"verbrauchsmonitor_daily_{meter['id']}_{direction}") if include_live else (None, None)
    samples = list(recorder_rows)
    if isinstance(stored,dict):
        samples.extend(stored.get(field) for field in ("last_valid_sample", "prior_valid_sample"))
    candidates, conflicts = {}, set()
    for sample in samples:
        row = _snapshot_row(sample, meter, direction, now)
        if not row or row["measured_at"] in occupied:
            continue
        stamp = row["measured_at"]
        previous = candidates.get(stamp)
        if previous is not None and (previous["id"] != row["id"] or Decimal(previous["value"]) != Decimal(row["value"])):
            conflicts.add(stamp)
        else:
            candidates.setdefault(stamp, row)
    rows.extend(row for stamp, row in candidates.items() if stamp not in conflicts)
    return sorted(rows, key=lambda row: row["measured_at"])


def _guard_anchors(hass,meter,direction,target,now):
    """Fail closed for live/current period anchors with no safe row-level rebase.

    Cumulative totals use opening and current values. Correcting an internal
    historical observation must not change those anchors or the raw source.
    A separate exchange/billing-boundary workflow already owns such anchors.
    """
    from .database import runtime_store_get
    stamp = _utc(target["measured_at"])
    value = parse_reading(target["value"])
    local = stamp.astimezone(now.tzinfo)
    if target.get("protected") or any(e.get("direction")==direction and _utc(e["at"])==stamp for e in meter.get("source_transition_events", [])):
        raise AutomaticReadingProtected("Acquisition boundary")
    retired = meter.get("_vm_retired_segment")
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    if retired and stamp >= _utc(retired["removed_at"]):
        raise AutomaticReadingProtected("Physical closing reading")
    if exchange and stamp == _utc(exchange["timestamp"]):
        raise AutomaticReadingProtected("Physical opening reading")
    # Date-only billing anchors deliberately use the whole day, because old
    # records do not prove which same-day reading served as the actual anchor.
    anchors = [meter.get(f"{direction}_baseline_period_start"),meter.get(f"{direction}_manual_history_start")]
    anchors.extend(r.get("period_start") for r in meter.get(f"{direction}_baseline_history",[]) if isinstance(r,dict))
    for assignment in meter.get("dated_contract_assignments",{}).get(direction,[]):
        anchors.extend([assignment.get("start"), assignment.get("end")])
    if any(str(a)[:10] == local.date().isoformat() for a in anchors if a):
        raise AutomaticReadingProtected("Billing opening reading")
    if retired:
        return
    _, daily=runtime_store_get(hass,f"verbrauchsmonitor_daily_{meter['id']}_{direction}")
    latest=(daily or {}).get("last_valid_sample")
    if not latest or not _snapshot_row(latest,meter,direction,now) or stamp >= _utc(latest["at"]):
        raise AutomaticReadingProtected("Current observation cannot be edited safely")
    keys={"daily":now.date(),"week":now.date()-timedelta(days=now.weekday()),"month":now.date().replace(day=1),"year":now.date().replace(month=1,day=1)}
    for period,day in keys.items():
        _, payload=runtime_store_get(hass,f"verbrauchsmonitor_{period}_{meter['id']}_{direction}")
        # Do not edit the possible opening day of a currently tracked
        # period when its anchor has not yet been restored from storage.
        if local.date() == day and (not isinstance(payload,dict) or
                payload.get("date" if period=="daily" else "period") != day.isoformat()):
            raise AutomaticReadingProtected("Unverified calendar-period opening")
        if not isinstance(payload,dict):
            continue
        if payload.get("date" if period=="daily" else "period") != day.isoformat():
            continue
        if value in (parse_reading(payload.get("baseline")),parse_reading(payload.get("last_current"))):
            raise AutomaticReadingProtected("Stored calendar-period anchor")
        period_start=payload.get("period_start_at")
        # Both the calendar opening and the persisted partial opening may be
        # represented by a date-only value. Never silently rebase a counter.
        if ((period != "daily" and local.date()==day) or (period_start and str(period_start)[:10]==local.date().isoformat())):
            raise AutomaticReadingProtected("Possible calendar-period opening")


def mutate_automatic(hass,meter,direction,target,event,now,recorder_rows=()):
    """Atomically import the selected original sample and append its mutation.

    The database lock also protects against a concurrent new sample or another
    editor replacing the target. Raw HA history and frozen reports are untouched.
    """
    from .database import _DB_WRITE_LOCK, append_measurement_events
    with _DB_WRITE_LOCK:
        journal=read_journal(hass,meter,direction)
        rows=automatic_rows(hass,meter,direction,journal,now,recorder_rows)
        if target not in rows or event.get("target_id")!=target["id"] or event.get("action") not in ("correct","delete"):
            raise ValueError("Stale or nonautomatic target")
        _guard_anchors(hass,meter,direction,target,now)
        if event["action"]=="correct":
            validate_observation_anchor(meter,direction,_utc(target["measured_at"]),event["value"],now)
            # Include neighboring raw observations even before they are
            # journaled; a correction may not create a decreasing counter.
            new=parse_reading(event["value"])
            for row in rows:
                if row["id"]==target["id"]: continue
                other=parse_reading(row["value"])
                if ((row["measured_at"]<target["measured_at"] and other>new) or
                    (row["measured_at"]>target["measured_at"] and other<new)):
                    raise ValueError("Correction conflicts with observed neighbor")
        if target.get("snapshot"):
            from .measurement_history import new_journal
            start=installation_start(meter,direction,now) or _utc(target["measured_at"])
            journal=journal or new_journal(meter["id"],direction,installation_identity(meter,direction),start,"automatic")
            original={"id":target["id"],"action":"observe","source":"automatic","source_entity":target["source_entity"],
                      "measured_at":target["measured_at"],"value":target["value"],"recorded_at":now.isoformat()}
            return append_measurement_events(hass,journal,[original,event],now)
        return append_measurement_events(hass,journal,[event],now,expected_target=target)


def installation_start(meter, direction, now):
    """Return a proven lower bound, never fabricate a Recorder installation."""
    from .measurement_validation import direction_meter_data
    meter = direction_meter_data(meter, direction)
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    physical = (exchange or {}).get("timestamp") or meter.get("installed_at") or meter.get("exchange_datetime") or meter.get("created_at")
    associated = meter.get(f"{direction}_source_associated_at")
    starts = []
    for raw in (physical, associated):
        if not raw or raw == "unknown":
            continue
        try:
            stamp = datetime.fromisoformat(str(raw))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=now.tzinfo)
                if len(str(raw)) == 10:
                    stamp += timedelta(days=1)
            starts.append(stamp.astimezone(timezone.utc))
        except (ValueError, TypeError, OverflowError):
            return None
    return max(starts) if starts else None


async def recorder_samples(hass, meter, direction, day, now, *, end_day=None):
    """Read proven intervals of every automatic source, without mixing them."""
    from .acquisition_switch import source_windows
    from .database import archived_automatic_samples
    from .backup_gate import async_database_job
    start = datetime.combine(day-timedelta(days=1), time.min, tzinfo=now.tzinfo)
    end = min(datetime.combine((end_day or day)+timedelta(days=2), time.min, tzinfo=now.tzinfo), now)
    # The archive is independent of Recorder retention. No ownership is
    # inferred here: automatic_rows validates each source/physical identity.
    rows = await async_database_job(hass, archived_automatic_samples, hass, meter['id'], direction, start, end)
    for view in source_windows(meter, direction):
        rows.extend(await _recorder_samples_one(hass, view, direction, day, now) if end_day is None else await _recorder_samples_one(hass, view, direction, day, now, end_day=end_day))
    return rows



async def daily_reading_overview(hass, meter, direction, journal, first, last, now, retained=()):
    """Read-only daily summary. Bound working memory and Recorder requests.

    Each chunk contains complete local days, with the same adjacent-day
    context and original-evidence validation as the correction workflow.
    Only the most recent valid observation per day is kept in the overview.
    Never use a summary as evidence for a correction or deletion.
    """
    from .backup_gate import async_database_job
    from functools import partial
    result = []
    cursor = first
    while cursor <= last:
        end = min(last, cursor + timedelta(days=30))
        raw = await recorder_samples(hass, meter, direction, cursor, now, end_day=end)
        rows = await async_database_job(
            hass, partial(automatic_rows, include_live=False),
            hass, meter, direction, journal, now, [*raw, *retained],
        )
        daily = {}
        for row in rows:
            local_day = datetime.fromisoformat(row["measured_at"]).astimezone(now.tzinfo).date()
            if cursor <= local_day <= end:
                daily[local_day] = row
        result.extend(daily[day] for day in sorted(daily))
        cursor = end + timedelta(days=1)
    return result

async def _recorder_samples_one(hass, meter, direction, day, now, *, end_day=None):
    """Retrieve bounded raw observations for one local day plus adjacent days.

    This is read-only. No synthetic Recorder start-state is requested and no
    records before a proven installation or after its removal are admitted.
    Adjacent days are used for validation, not presented in the selected list.
    """
    from .meter_readings import timestamped_sample
    if manual_direction(meter,direction):
        return []
    lower = installation_start(meter,direction,now)
    if lower is None:
        # For a legacy installation without a date, a matching persisted
        # observation proves at least the later part of the association.
        from .database import runtime_store_get
        from .backup_gate import async_database_job
        _, payload = await async_database_job(hass, runtime_store_get, hass, f"verbrauchsmonitor_daily_{meter['id']}_{direction}")
        proven = [_snapshot_row((payload or {}).get(k), meter, direction, now) for k in ("last_valid_sample", "prior_valid_sample")]
        instants = [_utc(row["measured_at"]) for row in proven if row]
        if not instants:
            return []
        lower = min(instants)
    start = datetime.combine(day-timedelta(days=1),time.min,tzinfo=now.tzinfo)
    end = datetime.combine((end_day or day)+timedelta(days=2),time.min,tzinfo=now.tzinfo)
    start = max(start, lower)
    end = min(end, now)
    if meter.get("_vm_source_interval_end"):
        end = min(end, _utc(meter["_vm_source_interval_end"]))
    if meter.get("_vm_retired_segment"):
        end = min(end, _utc(meter["_vm_retired_segment"]["removed_at"]))
    if start >= end:
        return []
    entity = meter.get(f"{direction}_entity")
    try:
        from homeassistant.components.recorder import get_instance, history
        result = await get_instance(hass).async_add_executor_job(
            history.get_significant_states, hass, start, end, [entity], None,
            False, False, False, False, False)
        rows = []
        for state in result.get(entity, []):
            sample=timestamped_sample(state,meter,direction)
            if sample and start <= _utc(sample["at"]) < end:
                rows.append(sample)
        return rows
    except (ImportError, AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return []


def mutation_index(journal):
    """Map corrected or tombstoned raw observations by instant and entity."""
    if not journal:
        return {}
    return {(r["measured_at"],r["source_entity"]): None if r["deleted"] else Decimal(r["value"])
            for r in validate_journal(journal)["all_readings"]
            if r["source"]=="automatic" and (r["deleted"] or r["corrections"])}


def meter_mutations(hass,meter,direction):
    """Return local overrides for every confirmed installation of a direction.

    Forecast history may span replacements; match source and exact UTC instant.
    An ambiguous physical boundary is not editable in the first place.
    """
    ids={installation_identity(meter,direction),"initial"}
    ids.update(str(c["exchange_id"]) for c in meter.get("meter_changes",[])
               if c.get("exchange_id") and c.get(f"new_{direction}_start_reading") is not None)
    overrides={}
    for identity in sorted(ids):
        overrides.update(mutation_index(read_journal(hass,meter,direction,installation_id=identity)))
    return overrides


def apply_state_overrides(overrides,states,source,*,start=None,end=None):
    """Use local corrections, retaining known points even after raw history purge.

    Additional persisted points are only admitted inside an explicit interval.
    Recorder's optional pre-interval start sample remains subject to overrides.
    """
    from .measurement_validation import reading_from_state
    from .manual_source import observation_time
    results=[]
    seen=set()
    for state in states:
        stamp=observation_time(state)
        value=reading_from_state(state)
        if stamp is not None and stamp.tzinfo is not None:
            key=(_utc(stamp).isoformat(),source)
            seen.add(key)
            value=overrides.get(key,value)
        if stamp is not None and stamp.tzinfo is not None and value is not None:
            results.append((stamp,value))
    if start is not None and end is not None:
        for (at,entity),value in overrides.items():
            if entity==source and value is not None and (at,entity) not in seen:
                stamp=_utc(at)
                if start <= stamp < end:
                    results.append((stamp,value))
    yield from sorted(results,key=lambda row:row[0])


def merge_acquisition_samples(meter, direction, journal, raw, start, end):
    """Merge effective journal values and in-window raw observations by instant.

    Confirmed/deleted journal instants always override Recorder. Ambiguous raw
    duplicates never contribute an arbitrary value to the forecast.
    """
    owned = {}
    for r in validate_journal(journal)['all_readings'] if journal else []:
        stamp = _utc(r['measured_at'])
        if start <= stamp <= end:
            owned[stamp] = None if r['deleted'] else parse_reading(r['value'])
    from .acquisition_switch import source_view_at
    from .meter_readings import valid_sample
    points = {}
    for sample in raw:
        try:
            stamp = _utc(sample['at'])
            if stamp in owned or not start <= stamp <= end:
                continue
            view = source_view_at(meter, direction, stamp)
            if manual_direction(view, direction):
                continue
            value = valid_sample(sample, view, direction, end+timedelta(microseconds=1), end-start+timedelta(seconds=1))
            if value is not None:
                if stamp not in points:
                    points[stamp] = value
                elif points[stamp] != value:
                    points[stamp] = None
        except (ValueError,TypeError,KeyError):
            continue
    points.update(owned)
    return [(stamp,value) for stamp,value in sorted(points.items()) if value is not None]


async def acquisition_forecast_samples(hass,meter,direction,now, *, lower=None, raw_lower=None):
    """Use actual observations across source changes on one physical register.

    Bound raw Recorder work to 90 days; keep longer exact local journal history.
    No cross-installation interpolation or unrelated long-term statistics.
    """
    from .backup_gate import async_database_job
    from .acquisition_switch import source_windows
    from .meter_readings import timestamped_sample
    journal = await async_database_job(hass,read_journal,hass,meter,direction)
    lower = lower if lower is not None else now - timedelta(days=366*2+7)
    raw_lower = raw_lower if raw_lower is not None else now - timedelta(days=90)
    raw = []
    try:
        from homeassistant.components.recorder import get_instance, history
        recorder = get_instance(hass)
        for view in source_windows(meter,direction):
            if manual_direction(view,direction):
                continue
            association = installation_start(view,direction,now)
            if association is None:
                continue
            start = max(raw_lower,association)
            end = min(now,_utc(view['_vm_source_interval_end'])) if view.get('_vm_source_interval_end') else now
            if start>=end:
                continue
            entity=view[f'{direction}_entity']
            result=await recorder.async_add_executor_job(history.get_significant_states,hass,start,end,[entity],None,False,False,False,False,False)
            for state in result.get(entity,[]):
                sample=timestamped_sample(state,view,direction)
                if sample and start<=_utc(sample['at'])<end:
                    raw.append(sample)
    except (ImportError,AttributeError,OSError,RuntimeError,ValueError,TypeError):
        pass
    return await async_database_job(hass,merge_acquisition_samples,meter,direction,journal,raw,lower,now)


def bounded_statistic_segments(rows, start, end):
    """Use complete hourly Recorder buckets from one proven association.

    ``sum`` is a Recorder accumulator, not a physical meter reading. Keep it
    in its own series; never subtract it from a journal/Recorder state. Split
    at missing hours, conflicting duplicates, counter resets and invalid data.
    """
    points = {}
    for row in rows:
        try:
            raw = row['start']
            at = datetime.fromtimestamp(raw, timezone.utc) if isinstance(raw, (int,float)) else _utc(raw)
            if at.minute or at.second or at.microsecond or not start <= at or at + timedelta(hours=1) > end:
                continue
            value = parse_reading(row.get('sum'))
            state = parse_reading(row.get('state'))
            # Require physical state as independent reset evidence. The sum
            # alone can conceal a reset or unrelated physical counter change.
            pair = (value, state) if value is not None and state is not None else None
            at += timedelta(hours=1)
            if at in points and points[at] != pair:
                points[at] = None
            else:
                points[at] = pair
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            continue
    result, current = [], []
    last = None
    for at, pair in sorted(points.items()):
        if pair is None or (last and (at-last[0] != timedelta(hours=1) or pair[0] < last[1][0] or pair[1] < last[1][1])):
            if current:
                result.append(current)
            current = []
        if pair is not None:
            current.append((at,pair[0]))
            last = (at,pair)
        else:
            last = None
    if current:
        result.append(current)
    return result


async def _older_statistics(hass, context, direction, start, end, samples, statistics_query):
    """Recover older nonoverlapping automatic evidence with a bounded query.

    Exact local evidence takes precedence. Do not recover superseded/deleted
    observations from aggregate Recorder statistics or bridge source changes.
    """
    if statistics_query is None or start >= end:
        return []
    from .backup_gate import async_database_job
    from .acquisition_switch import source_windows
    journal = await async_database_job(hass, read_journal, hass, context, direction)
    if journal and any(e.get('action') in ('correct','delete','boundary_correct') for e in journal['events']):
        return []
    # Only use statistics outside the entire span of the exact series. This
    # deliberately leaves uncertain interior gaps empty instead of estimating.
    if samples:
        end = min(end, samples[0][0])
    if start >= end:
        return []
    try:
        from homeassistant.components.recorder import get_instance, statistics
        recorder = get_instance(hass)
        series = []
        for view in source_windows(context,direction):
            if manual_direction(view,direction):
                continue
            association = installation_start(view,direction,end)
            if association is None:
                continue
            left = max(start,association)
            right = min(end,_utc(view['_vm_source_interval_end'])) if view.get('_vm_source_interval_end') else end
            if left >= right:
                continue
            entity=view[f'{direction}_entity']
            rows=await recorder.async_add_executor_job(statistics_query,statistics.statistics_during_period,hass,left,right,{entity},'hour',{'energy':'kWh'},{'sum','state'})
            series.extend(bounded_statistic_segments(rows.get(entity,[]),left,right))
        return series
    except (ImportError,AttributeError,OSError,RuntimeError,ValueError,TypeError):
        return []

async def physical_forecast_segments(hass, meter, direction, now, *, statistics_query=None):
    """Collect separately bounded, attributable evidence for each physical counter.

    Retired snapshots preserve historical source identities; missing snapshots
    are not reconstructed. All installations share one lookback and raw budget.
    """
    from .manual_source import retired_journal_meter
    lower = now - timedelta(days=366*2+7)
    raw_lower = now - timedelta(days=90)
    segments = []
    identities = {installation_identity(meter, direction)}
    for row in meter.get("vm_physical_meter_periods", []):
        if str(row.get("meter_id")) != str(meter["id"]) or row.get("direction") != direction or not row.get("removed_at"):
            continue
        context = retired_journal_meter(row)
        if context is None:
            continue
        end = _utc(row["removed_at"])
        if not lower < end <= now:
            continue
        identity = installation_identity(context, direction)
        if identity in identities:
            raise ValueError("Ambiguous physical forecast installation")
        identities.add(identity)
        start = lower
        if row.get("installed_at") not in (None, "", "unknown"):
            start = max(start, _utc(row["installed_at"]))
        if start >= end:
            continue
        samples = await acquisition_forecast_samples(hass, context, direction, end, lower=start, raw_lower=raw_lower)
        segments.extend(await _older_statistics(hass, context, direction, start, min(end,raw_lower), samples, statistics_query))
        segments.append(samples)
    samples = await acquisition_forecast_samples(hass, meter, direction, now, lower=lower, raw_lower=raw_lower)
    segments.extend(await _older_statistics(hass, meter, direction, lower, raw_lower, samples, statistics_query))
    segments.append(samples)
    return segments

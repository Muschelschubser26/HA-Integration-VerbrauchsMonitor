"""Manual acquisition adapter for the shared cumulative-counter calculations.

The SQLite observation journal is authoritative. A native HA source entity
publishes the latest explicitly observed value; its publication timestamp is
never substituted for the actual observation timestamp. Reserved source IDs
are derived from logical meter IDs, not user-editable names.
"""
from __future__ import annotations

from datetime import datetime, time, timezone
from decimal import Decimal
from hashlib import sha256
from .measurement_history import journal_key, new_journal, validate_journal, boundary_reading
from .measurement_validation import latest_explicit_exchange, parse_reading

SOURCE_PREFIX = "sensor.verbrauchsmonitor_manual_"
DIRECTIONS = ("consumption", "feed_in")


def manual_source_id(meter_id, direction):
    """Return a stable source entity ID for a logical counter direction."""
    if not meter_id or direction not in DIRECTIONS:
        raise ValueError("Invalid manual source identity")
    digest = sha256(f"{meter_id}/{direction}".encode()).hexdigest()[:24]
    return SOURCE_PREFIX + digest


def is_manual_source(source):
    return isinstance(source, str) and source.startswith(SOURCE_PREFIX)


def manual_direction(meter, direction):
    return (bool(meter.get("id")) and
            meter.get(f"{direction}_entity") == manual_source_id(meter["id"], direction))


def measurement_state(hass, source):
    """Resolve a configured source; never read an unrelated colliding entity."""
    if not source:
        return None
    state = hass.states.get(source)
    if is_manual_source(source) and (getattr(state, "attributes", {}) or {}).get("vm_manual_source") != source:
        return None
    return state


def observation_time(state):
    """Return the real measurement instant, not the manual sensor publish time."""
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    if attributes.get("vm_manual_source"):
        try:
            stamp = datetime.fromisoformat(attributes["vm_observed_at"])
            return stamp if stamp.tzinfo is not None else None
        except (KeyError, ValueError, TypeError):
            return None
    return getattr(state, "last_updated", None) or getattr(state, "last_changed", None)


def installation_identity(meter, direction):
    """Identify the current physical installation independently of its name/serial."""
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    from .journal_rebinding import resolve_identity
    return resolve_identity(meter, direction, str(exchange["exchange_id"]) if exchange else "initial")


def parse_observed_at(raw, now):
    """Accept explicit offsets or unambiguous HA-local wall time; reject future dates."""
    stamp = datetime.fromisoformat(str(raw))
    if now.tzinfo is None:
        raise ValueError("HA local time has no timezone")
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=now.tzinfo)
        if (stamp.replace(fold=0).utcoffset() != stamp.replace(fold=1).utcoffset()
                or stamp.astimezone(timezone.utc).astimezone(now.tzinfo).replace(tzinfo=None) != stamp.replace(tzinfo=None)):
            raise ValueError("Ambiguous measurement time")
    if stamp > now:
        raise ValueError("Future measurement")
    return stamp


def observed_form_time(values, now):
    """Use the current instant for a current-day reading without a time.

    Historic observations require their actual time: inventing midnight or
    today's clock for another date could change a tariff/register boundary.
    Legacy explicit timestamps remain accepted for in-flight forms.
    """
    if "measured_at" in values:
        return parse_observed_at(values["measured_at"], now)
    day = datetime.strptime(str(values["reading_date"]), "%Y-%m-%d").date()
    if not values.get("specify_time"):
        if day != now.date():
            raise ValueError("Historical reading requires its actual time")
        return now
    clock = str(values.get("reading_time") or "")
    if not clock:
        raise ValueError("Missing observation time")
    return parse_observed_at(f"{day.isoformat()}T{clock}", now)


def read_journal(hass, meter, direction, *, installation_id=None):
    """Read a known physical installation's journal without creating observations."""
    from .database import measurement_journal_get
    identity = installation_id if installation_id is not None else installation_identity(meter, direction)
    present, journal, resolved = measurement_journal_get(hass, journal_key(meter["id"], direction, identity))
    if not present:
        return None
    if (journal is None or journal.get("meter_id") != str(meter["id"]) or journal.get("direction") != direction
            or journal_key(meter["id"], direction, journal.get("installation_id")) != resolved):
        raise ValueError("Invalid current installation journal")
    validate_journal(journal)
    return journal


def forecast_samples(hass, meter, direction, now):
    """Return bounded, effective manual observations on the DB executor.

    The current physical installation is isolated from other installations;
    never infer missing counter transitions or read HA publication timestamps.
    """
    from datetime import timedelta
    journal = read_journal(hass, meter, direction)
    rows = validate_journal(journal)["readings"] if journal else []
    cutoff = now - timedelta(days=366 * 2 + 7)
    return [(row["measured_at"], row["value"]) for row in rows
            if row["source"] == "manual" and cutoff <= datetime.fromisoformat(row["measured_at"]) <= now]


def retired_journal_meter(segment):
    """Return a retired physical journal context only from confirmed history.

    The stored meter snapshot captures its original installation identity and
    sources. The segment end, not the current logical meter, bounds editing.
    No retired record is promoted back to active configuration.
    """
    if not isinstance(segment, dict) or segment.get("segment_status") != "getauscht":
        return None
    meter = segment.get("meter_snapshot")
    direction = segment.get("direction")
    if (not isinstance(meter, dict) or direction not in DIRECTIONS or not segment.get("id")
            or not segment.get("meter_id") or str(meter.get("id")) != str(segment["meter_id"])
            or not meter.get(f"{direction}_entity") or parse_reading(segment.get("end_reading")) is None):
        return None
    try:
        end = datetime.fromisoformat(str(segment["removed_at"]))
        if end.tzinfo is None or end.utcoffset() is None:
            return None
        exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
        if exchange and datetime.fromisoformat(exchange["timestamp"]) >= end:
            return None
    except (KeyError, ValueError, TypeError):
        return None
    return {**meter, "_vm_retired_segment": {"id": str(segment["id"]),
            "removed_at": end.isoformat(), "end_reading": str(segment["end_reading"]),
            "physical_meter_number": str(segment.get("physical_meter_number") or "")}}


def journal_for_entry(hass, meter, direction, stamp):
    """Get the journal or establish a lower bound from known installation evidence."""
    current = read_journal(hass, meter, direction)
    if current is not None:
        return current
    from .measurement_validation import direction_meter_data
    meter = direction_meter_data(meter, direction)
    raw = meter.get("installed_at") or meter.get("exchange_datetime") or meter.get(f"{direction}_manual_history_start")
    if raw and raw != "unknown":
        start = datetime.fromisoformat(str(raw))
        if start.tzinfo is None:
            start = start.replace(tzinfo=stamp.tzinfo)
        if stamp < start:
            raise ValueError("Measurement precedes known installation")
    else:
        # With no proven installation date the first supplied measurement is
        # the known lower bound; do not attach earlier data by guesswork.
        start = stamp
    return new_journal(meter["id"], direction, installation_identity(meter, direction), start,
                       "manual" if manual_direction(meter, direction) else "automatic")


def validate_observation_anchor(meter, direction, stamp, value, now):
    """Check physical opening and the applicable dated billing opening.

    A replacement may start at zero even when the previous logical billing
    opening was much higher. Do not compare across physical installations.
    Earlier readings in the same segment cannot exceed a confirmed opening.
    """
    value = parse_reading(value)
    if value is None:
        raise ValueError("Invalid measurement")
    retired = meter.get("_vm_retired_segment")
    if retired:
        end = parse_observed_at(retired["removed_at"], now)
        closing = parse_reading(retired["end_reading"])
        if closing is None or stamp > end or value > closing or (stamp == end and value != closing):
            raise ValueError("Conflicting retired physical closing reading")
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    installed = None
    if exchange:
        installed = parse_observed_at(exchange["timestamp"], now)
        opening = parse_reading(exchange.get(f"new_{direction}_start_reading"))
        if opening is None or stamp < installed or (stamp == installed and value != opening) or value < opening:
            raise ValueError("Conflicting physical opening reading")
    anchor = meter.get(f"{direction}_baseline_period_start") or meter.get(f"{direction}_manual_history_start")
    if anchor:
        opening_at = parse_observed_at(anchor, now)
        if installed is not None and opening_at <= installed:
            return
        opening = parse_reading(meter.get(f"previous_{direction}_reading"))
        if opening is None or (stamp == opening_at and value != opening) or (stamp > opening_at and value < opening) or (stamp < opening_at and value > opening):
            raise ValueError("Conflicting billing opening reading")


def latest_manual_observation(hass, meter, direction):
    """Latest effective recorded observation for the current physical installation."""
    journal = read_journal(hass, meter, direction)
    rows = validate_journal(journal)["readings"] if journal else []
    return rows[-1] if rows else None


def boundary_installation(meter, direction, cutoff):
    """Resolve the predecessor at a closing boundary, using real exchange instants.

    At the exact exchange instant the old meter closes. For a later boundary
    the replacement is authoritative. Ambiguous legacy/date-only exchanges
    must not select an arbitrary journal.
    """
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("Boundary needs a timezone")
    changes = []
    for change in meter.get("meter_changes", []):
        if change.get(f"{direction}_reading") is None and change.get(f"new_{direction}_start_reading") is None:
            continue
        if not change.get("exchange_id") or not change.get("timestamp"):
            raise ValueError("Undated physical exchange")
        stamp = datetime.fromisoformat(str(change["timestamp"]))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError("Undated physical exchange")
        changes.append((stamp, str(change["exchange_id"])))
    changes.sort()
    if len({at for at, _ in changes}) != len(changes) or len({identity for _, identity in changes}) != len(changes):
        raise ValueError("Ambiguous physical exchange")
    from .journal_rebinding import resolve_identity
    return resolve_identity(meter, direction, next((identity for at, identity in reversed(changes) if at < cutoff), "initial"))


def journal_boundary(hass, meter, direction, cutoff, *, historical=False):
    """Exact observed boundary and whether it has been deliberately deleted.

    A tombstone prevents Recorder fallback from resurrecting an invalid reading.
    Other nearby measurements never substitute for a missing manual boundary.
    """
    identity = boundary_installation(meter, direction, cutoff) if historical else None
    journal = read_journal(hass, meter, direction, installation_id=identity)
    if journal is None:
        return None, False
    exact = boundary_reading(journal, cutoff)
    if exact:
        return exact, False
    target = cutoff.astimezone(timezone.utc).isoformat()
    return None, any(row["deleted"] and row["measured_at"] == target
                     for row in validate_journal(journal)["all_readings"])


def sparse_period_value(journal, start, now):
    """Compute an exact delta to a measured observation, not an interpolated day.

    A missing opening observation or a latest reading from an earlier period
    means the period is unavailable. The actual ending instant is returned.
    """
    if not journal:
        return None, None
    first = boundary_reading(journal, start)
    rows = [r for r in validate_journal(journal)["readings"]
            if start <= datetime.fromisoformat(r["measured_at"]) <= now]
    if first is None or not rows:
        return None, None
    last = rows[-1]
    return Decimal(last["value"]) - Decimal(first["value"]), last["measured_at"]


def stage_manual_meter(item, directions, contracts, now, raw):
    """Stage optional manual directions in the ordinary creation wizard.

    An explicitly entered billing-start reading anchors the billing period;
    it is not represented as a new live observation at installation time.
    """
    for direction in directions:
        flag = raw.get(f"{direction}_manual", False)
        source = raw.get(f"{direction}_entity")
        if is_manual_source(source):
            raise ValueError("Reserved measurement source")
        if not flag:
            continue
        if source:
            raise ValueError("Select one acquisition source")
        value = parse_reading(raw.get(f"previous_{direction}_reading"))
        contract = next((c for c in contracts if str(c.get("id")) == str(item.get(f"{direction}_contract_id"))), None)
        from .settlement import settlement_periods
        period = settlement_periods(contract or {}, now.date()).get("interim")
        if value is None or period is None:
            raise ValueError("Manual meter requires an explicit billing opening")
        item[f"{direction}_entity"] = manual_source_id(item["id"], direction)
        item[f"{direction}_manual_history_start"] = datetime.combine(period[0], time.min, tzinfo=now.tzinfo).isoformat()
        item[f"{direction}_baseline_period_start"] = period[0].isoformat()
    return item


def frozen_manual_observations(hass, snapshot):
    """Freeze actual journal readings for the report's documentation table.

    This is supporting evidence, not a second calculation: the actual billing
    boundaries remain the verified values in result_snapshot. Only documented
    observations of the current physical installation within the report's
    inclusive local dates are selected. Archived reports never call this helper
    during rendering, so later corrections cannot modify their PDF.
    """
    from datetime import date
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(getattr(hass.config, "time_zone", "UTC") or "UTC")
    start,end=date.fromisoformat(snapshot["period_start"]),date.fromisoformat(snapshot["period_end"])
    result=[]
    for meter in snapshot.get("meters_snapshot",[]):
        for direction in snapshot.get("meter_directions_snapshot",{}).get(str(meter.get("id")),[]):
            if not manual_direction(meter,direction):
                continue
            journal=read_journal(hass,meter,direction)
            if not journal:
                continue
            for row in validate_journal(journal)["readings"]:
                stamp=datetime.fromisoformat(row["measured_at"]).astimezone(tz)
                if start<=stamp.date()<=end:
                    result.append({"meter_id":str(meter["id"]),"meter_name":str(meter.get("name") or meter["id"]),"direction":direction,
                                   "observed_at":stamp.isoformat(),"value":row["value"],"source":row["source"],"corrected":bool(row["corrections"])})
    return result


def manual_period_state(hass, meter, direction, period, start, now, stored):
    """Bridge exact manual observations and existing canonical period anchors.

    Never turn an unknown opening into an exact one. Keep the existing partial
    flag, physical offsets and applied exchanges when switching acquisition.
    Persistable state uses the identical format as the automatic period sensor.
    """
    from .measurement_validation import rebase_period_after_exchange
    journal = read_journal(hass, meter, direction)
    rows = validate_journal(journal)['readings'] if journal else []
    rows = [r for r in rows if start <= datetime.fromisoformat(r['measured_at']) <= now]
    if not rows:
        return None, None, None
    last = rows[-1]
    stamp = datetime.fromisoformat(last['measured_at'])
    # Preserve the established sparse-source rule: stale observations are not
    # published as today's/current period data.
    if stamp.astimezone(now.tzinfo).date() != now.date():
        return None, last['measured_at'], None
    key = 'date' if period == 'today' else 'period'
    partial_key = 'partial_day' if period == 'today' else 'partial'
    day = start.date().isoformat()
    changes = [r for r in meter.get('meter_changes', [])
               if r.get(f'new_{direction}_start_reading') is not None]
    state = None
    if (isinstance(stored, dict) and stored.get(key) == day and stored.get('measurement_unit') == 'kWh'
            and stored.get('period_start_at') and parse_reading(stored.get('baseline')) is not None):
        state, _ = rebase_period_after_exchange(stored, changes, direction, key, day)
        last_current = parse_reading(state.get('last_current'))
        if last_current is not None and parse_reading(last['value']) < last_current:
            return None, last['measured_at'], None
    else:
        # At a physical swap exactly at the start, the replacement opens the
        # period. In every other case require a true observed opening.
        exact = next((r for r in changes if datetime.fromisoformat(r['timestamp']) == start), None)
        if exact:
            opening = parse_reading(exact[f'new_{direction}_start_reading'])
            applied = [exact['exchange_id']]
        else:
            first, deleted = journal_boundary(hass, meter, direction, start, historical=True)
            opening = parse_reading(first['value']) if first and not deleted else None
            applied = []
        if opening is None:
            return None, last['measured_at'], None
        state = {key:day, 'baseline':float(opening), 'measurement_unit':'kWh', partial_key:False,
                 'offset':0.0, 'period_start_at':start.isoformat(), 'applied_exchange_ids':applied}
        state, _ = rebase_period_after_exchange(state, changes, direction, key, day)
    baseline = parse_reading(state.get('baseline'))
    offset = parse_reading(state.get('offset',0))
    current = parse_reading(last['value'])
    if baseline is None or offset is None or current < baseline:
        return None, last['measured_at'], None
    state['last_current'] = float(current)
    return offset+current-baseline, last['measured_at'], state

"""Dated, direction-specific contract assignment evidence.

Dates are local calendar boundaries (start inclusive, end exclusive). An
explicit boundary reading belongs to both adjacent assignments; it is not an
estimate derived from a current sensor. The persisted meter options are the
single authoritative timeline. Closed rows retain the meter snapshot required
for the old billing anchor. This module never changes its input dictionaries.
"""
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from .measurement_validation import parse_reading

DIRECTIONS = ("consumption", "feed_in")
KEY = "dated_contract_assignments"


def _day(value):
    if not isinstance(value, str):
        raise ValueError("Missing assignment date")
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("Invalid assignment date")
    return day


def physical_assignment_boundary(meter, direction, row, previous):
    """Prove a discontinuous counter at a midnight contract boundary.

    A date or a serial number alone cannot authorize different closing and
    opening values. Both values must match the same explicit physical event.
    """
    ident = row.get("physical_exchange_id")
    if not ident or previous is None or previous.get("end") != row.get("start"):
        return False
    matches = [c for c in meter.get("meter_changes", []) if c.get("exchange_id") == ident]
    if len(matches) != 1:
        return False
    change = matches[0]
    stamp = datetime.fromisoformat(change["timestamp"])
    return (stamp.utcoffset() is not None and stamp.time() == time.min
            and stamp.date().isoformat() == row["start"]
            and change.get("topology_exchange") is True
            and parse_reading(change.get(f"{direction}_reading")) == parse_reading(previous.get("closing"))
            and parse_reading(change.get(f"new_{direction}_start_reading")) == parse_reading(row.get("opening")))


def timeline(meter, direction):
    """Return validated rows; reject gaps, overlaps and malformed endpoints."""
    if direction not in DIRECTIONS:
        raise ValueError("Invalid assignment direction")
    raw = meter.get(KEY, {})
    if not isinstance(raw, dict) or set(raw) - set(DIRECTIONS):
        raise ValueError("Invalid assignment history")
    rows = raw.get(direction, [])
    if not isinstance(rows, list):
        raise ValueError("Invalid assignment rows")
    previous = None
    for row in rows:
        if not isinstance(row, dict) or not row.get("contract_id"):
            raise ValueError("Missing assignment contract")
        start = _day(row.get("start"))
        opening = parse_reading(row.get("opening"))
        if opening is None:
            raise ValueError("Missing assignment opening reading")
        stop = _day(row["end"]) if row.get("end") is not None else None
        closing = parse_reading(row.get("closing"))
        if stop is not None and (stop <= start or closing is None or not isinstance(row.get("meter_snapshot"), dict)):
            raise ValueError("Incomplete closed assignment")
        if stop is None and (row.get("closing") is not None or row.get("meter_snapshot") is not None):
            raise ValueError("Invalid open assignment")
        paired = physical_assignment_boundary(meter, direction, row, previous) if row.get("physical_exchange_id") else False
        if row.get("physical_exchange_id") and not paired:
            raise ValueError("Unverified physical assignment boundary")
        if previous is not None and (previous.get("end") != row["start"] or (parse_reading(previous.get("closing")) != opening and not paired)):
            raise ValueError("Discontinuous or overlapping assignment history")
        previous = row
    if rows and rows[-1].get("end") is not None:
        if (meter.get("meter_status") != "inaktiv" or
                meter.get("assignment_retired_at") != rows[-1]["end"]):
            raise ValueError("Missing open assignment")
    return rows


def record_switch(old, proposed, direction, old_id, new_id, effective, boundary, contracts, *, today, replacement_opening=None, exchange_id=None):
    """Return a new meter with one explicitly documented contract switch.

    The first timeline begins at a provable billing anchor, not an inferred
    historical installation date. Earlier requests remain unverified. A change
    on the same day as a physical exchange requires both explicit readings
    and the matching midnight physical event, never an inferred order.
    """
    start = _day(effective)
    value = parse_reading(boundary)
    if not old_id or not new_id or old_id == new_id or value is None or start > today:
        raise ValueError("Invalid contract switch")
    if old.get("contract_assignment_history"):
        raise ValueError("Undated legacy assignment history needs resolution")
    old_contract, new_contract = contracts.get(str(old_id)), contracts.get(str(new_id))
    if not old_contract or not new_contract:
        raise ValueError("Unknown contract")
    from .settlement import contract_billing_directions
    for contract in (old_contract, new_contract):
        supported = contract_billing_directions(contract)
        if supported and direction not in supported:
            raise ValueError("Contract does not support direction")
    if new_contract.get("contract_start") and start < _day(str(new_contract["contract_start"])[:10]):
        raise ValueError("Switch before new contract")
    if new_contract.get("contract_end") and start > _day(str(new_contract["contract_end"])[:10]):
        raise ValueError("Switch after new contract")
    if old_contract.get("contract_end") and (start - _day(str(old_contract["contract_end"])[:10])).days > 1:
        raise ValueError("Gap after old contract")
    # Retroactive changes before a confirmed billing baseline would require
    # rebuilding already billed data. Never modify that baseline silently.
    anchor_text = old.get(f"{direction}_baseline_period_start")
    if not anchor_text:
        # The pre-existing report engine recognizes the contract billing anchor
        # for explicitly supplied manual readings. Automatic defaults are not
        # sufficient evidence to create a new historical assignment.
        if old.get(f"{direction}_baseline_source") != "manual":
            raise ValueError("Missing dated billing anchor")
        anchor_text = old_contract.get("billing_period_start") or old_contract.get("billing_start") or old_contract.get("contract_start")
    anchor = _day(anchor_text)
    baseline = parse_reading(old.get(f"previous_{direction}_reading"))
    if old_contract.get("contract_start") and anchor < _day(str(old_contract["contract_start"])[:10]):
        raise ValueError("Opening precedes old contract")
    if baseline is None or start <= anchor:
        raise ValueError("Switch lacks a verified preceding anchor")
    new_value = parse_reading(replacement_opening) if exchange_id else value
    if new_value is None or (replacement_opening is not None and not exchange_id):
        raise ValueError("Missing replacement opening")
    if not exchange_id and (old.get(f"{direction}_entity") != proposed.get(f"{direction}_entity") or old.get("meter_number") != proposed.get("meter_number")):
        raise ValueError("Separate physical meter changes from contract switches")
    for change in old.get("meter_changes", []):
        day = str(change.get("date") or "")[:10]
        if day >= effective and change.get(f"{direction}_reading") is not None:
            raise ValueError("Physical exchange on or after assignment boundary")
    # Compare against the currently active counter's opening, not an earlier
    # physical counter's possibly higher cumulative reading.
    active_baseline = baseline
    for change in sorted(old.get("meter_changes", []), key=lambda r: str(r.get("timestamp") or r.get("date") or "")):
        if anchor.isoformat() <= str(change.get("date") or "")[:10] < effective:
            replacement = parse_reading(change.get(f"new_{direction}_start_reading"))
            if change.get(f"{direction}_reading") is not None:
                if replacement is None:
                    raise ValueError("Incomplete physical exchange evidence")
                active_baseline = replacement
    if value < active_baseline:
        raise ValueError("Decreasing assignment boundary reading")
    result = deepcopy(proposed)
    history = deepcopy(result.get(KEY, {}))
    rows = deepcopy(timeline(old, direction))
    if not rows:
        rows = [{"contract_id": str(old_id), "start": anchor.isoformat(), "opening": str(baseline), "end": None}]
    if rows[-1].get("end") or rows[-1]["contract_id"] != str(old_id) or _day(rows[-1]["start"]) > anchor:
        raise ValueError("Current link contradicts assignment history")
    snapshot = {k: deepcopy(v) for k, v in old.items() if k not in (KEY, "assignment_events")}
    snapshot[f"{direction}_baseline_period_start"] = anchor.isoformat()
    rows[-1].update(end=effective, closing=str(value), meter_snapshot=snapshot)
    rows.append({"contract_id": str(new_id), "start": effective, "opening": str(new_value), "end": None,
                 **({"physical_exchange_id": exchange_id} if exchange_id else {})})
    history[direction] = rows
    result[KEY] = history
    # Config-entry payloads are JSON. Do not lose Decimal precision on conversion.
    result[f"previous_{direction}_reading"] = float(new_value) if parse_reading(float(new_value)) == new_value else str(new_value)
    result[f"{direction}_baseline_period_start"] = effective
    result[f"{direction}_baseline_source"] = "manual"
    result[f"{direction}_baseline_updated_at"] = today.isoformat()
    result[f"{direction}_contract_id"] = str(new_id)
    timeline(result, direction)
    return result


def assignment_windows(meter, direction, contract_id, start, end):
    """Return clipped, verified assignment spans for a report's inclusive period.

    None means a legacy meter without dated history. An empty list means no
    overlapping assignment for that contract. Evidence before the first known
    anchor is never invented. Closed spans retain the historical meter snapshot;
    open spans use the current configuration.
    """
    rows = timeline(meter, direction)
    if not rows:
        return None
    if end < start:
        raise ValueError("Invalid settlement period")
    first, last = start.isoformat(), end.isoformat()
    if first < rows[0]["start"] and any(r["contract_id"] == str(contract_id) for r in rows):
        from .logical_topology import commission_day
        if commission_day(meter) != rows[0]["start"]:
            raise ValueError("Unverified assignment before first dated evidence")
    from .settlement import assignment_link
    if assignment_link(meter, direction) != rows[-1]["contract_id"]:
        raise ValueError("Current link contradicts assignment history")
    windows = []
    for row in rows:
        if row["contract_id"] != str(contract_id):
            continue
        start_date = max(start, _day(row["start"]))
        end_date = min(end, _day(row["end"]) - timedelta(days=1)) if row.get("end") else end
        if start_date > end_date:
            continue
        source = row["meter_snapshot"] if row.get("end") else meter
        source = {k: deepcopy(v) for k, v in source.items() if k != KEY}
        if str(source.get("id")) != str(meter.get("id")):
            raise ValueError("Assignment snapshot belongs to a different meter")
        window = {"meter_id": str(meter["id"]), "direction": direction,
                  "start": start_date.isoformat(), "end": end_date.isoformat(),
                  "meter_snapshot": source, "dated": True,
                  "assignment_start": row["start"], "assignment_end": row.get("end")}
        if start_date.isoformat() == row["start"]:
            window["opening"] = row["opening"]
            if row.get("physical_exchange_id"):
                window["physical_exchange_id"] = row["physical_exchange_id"]
        if row.get("end") and (end_date + timedelta(days=1)).isoformat() == row["end"]:
            window["closing"] = row["closing"]
        windows.append(window)
    return windows


def has_historical_assignment(options, contract_id):
    """Retain archives with actual assignment evidence, not unused master data."""
    contract_id = str(contract_id)
    for meter in options.get("meters", []):
        if meter.get("exchange_prepared") or meter.get("meter_status") == "tausch_vorbereitet":
            continue
        for direction in DIRECTIONS:
            raw = meter.get(KEY, {})
            rows = raw.get(direction, []) if isinstance(raw, dict) else []
            if isinstance(rows, list) and any(isinstance(row, dict) and str(row.get("contract_id")) == contract_id for row in rows):
                return True
            link = meter.get(f"{direction}_contract_id") or meter.get("contract_id")
            if str(link) == contract_id and meter.get(f"{direction}_entity") and parse_reading(meter.get(f"previous_{direction}_reading")) is not None:
                return True
    for segment in options.get("physical_meter_periods", []):
        source = segment.get("meter_snapshot") or {}
        direction = segment.get("direction")
        if str(segment.get("contract_id")) == contract_id or (direction in DIRECTIONS and str(source.get(f"{direction}_contract_id") or source.get("contract_id")) == contract_id):
            return True
    return False


def contract_at(meter, direction, day):
    """Resolve an unlabelled historical record only within verified coverage."""
    matches = [row["contract_id"] for row in timeline(meter, direction)
               if row["start"] <= day.isoformat() and (not row.get("end") or row["end"] > day.isoformat())]
    if len(matches) != 1:
        raise ValueError("Historical assignment is not uniquely known")
    return matches[0]


def validate_booking_target(options, booking):
    """Resolve an explicitly selected booking against the date's assignment.

    A current link cannot override a closed dated interval. Retired meters
    and contracts are eligible only with proven dated coverage. No payment
    is reassigned implicitly and no payment approval is introduced.
    """
    from .settlement import contract_billing_directions
    direction = booking.get("direction")
    if direction not in DIRECTIONS:
        raise ValueError("Invalid booking direction")
    day = _day(booking.get("date"))
    mid, cid = str(booking.get("meter_id")), str(booking.get("contract_id"))
    meters = [m for m in options.get("meters", []) if str(m.get("id")) == mid]
    contracts = {str(c["id"]): c for c in options.get("retired_contracts", []) if c.get("id")}
    active = {str(c["id"]): c for c in options.get("contracts", []) if c.get("id")}
    contracts.update(active)
    contract = contracts.get(cid)
    if len(meters) != 1 or not contract:
        raise ValueError("Unknown booking assignment")
    meter = meters[0]
    if meter.get("exchange_prepared") or meter.get("meter_status") == "tausch_vorbereitet":
        raise ValueError("Prepared meter cannot receive bookings")
    supported = contract_billing_directions(contract)
    if supported and direction not in supported:
        raise ValueError("Wrong booking contract direction")
    rows = timeline(meter, direction)
    if rows:
        if ((contract.get("contract_start") and day < _day(contract["contract_start"]))
                or (contract.get("contract_end") and day > _day(contract["contract_end"]))):
            raise ValueError("Booking date outside contract")
        if contract_at(meter, direction, day) != cid:
            raise ValueError("Booking date contradicts assignment history")
        if rows[-1].get("end") is None and effective_link(meter, direction, contracts) != rows[-1]["contract_id"]:
            raise ValueError("Current link contradicts assignment history")
    else:
        if (str(meter.get("meter_status", "aktiv")).lower() != "aktiv" or cid not in active
                or effective_link(meter, direction, contracts) != cid):
            raise ValueError("Historical assignment is not proven")
        # Retain the pre-existing rules for an undated current assignment,
        # including explicitly entered payments outside the contract dates.
        # Their accounting still follows the existing report-period rules.
        measured = set(meter.get("measurement_directions") or ()) or {
            d for d in DIRECTIONS if meter.get(f"{d}_contract_id") or meter.get(f"{d}_entity")
        } or supported or {"consumption"}
        if (direction not in measured or (direction == "feed_in" and not meter.get("feed_in_entity"))
                or ("deferred_direction_contracts" in meter and not meter.get(f"{direction}_entity"))):
            raise ValueError("Unconfigured booking direction")


def month_contract(meter, direction, month):
    """Reject unlabelled monthly records crossing a contract boundary."""
    from calendar import monthrange
    first = date.fromisoformat(month + "-01")
    last = first.replace(day=monthrange(first.year, first.month)[1])
    one = contract_at(meter, direction, first)
    rows = timeline(meter, direction)
    if contract_at(meter, direction, last) != one or any(first.isoformat() < r["start"] <= last.isoformat() for r in rows):
        raise ValueError("Monthly record crosses contract assignment boundary")
    return one


def effective_link(meter, direction, contracts):
    """Resolve an existing link, excluding unsupported generic legacy directions."""
    from .settlement import assignment_link, contract_billing_directions
    linked = assignment_link(meter, direction)
    if linked and not meter.get(f"{direction}_contract_id"):
        supported = contract_billing_directions(contracts.get(linked, {}))
        if supported and direction not in supported:
            return None
    return linked


def normalize_edited_links(old, item, submitted, contracts):
    """Translate the old generic selector into the actual directional links.

    Unchanged legacy shapes are preserved. When the old generic selection is
    changed, update every direction it represented, not an unrelated split
    direction. A modern direction-specific selection always wins.
    """
    from .settlement import contract_billing_directions, conflicting_assignment_ids
    if not old.get("id"):
        return item
    result = dict(item)
    changed_generic = "contract_id" in submitted and submitted["contract_id"] != old.get("contract_id")
    links = {}
    changed = False
    for direction in DIRECTIONS:
        key = f"{direction}_contract_id"
        if not old.get(f"{direction}_entity") or not item.get(f"{direction}_entity"):
            if item.get(key) and item.get(f"{direction}_entity"):
                links[direction] = str(item[key])
            continue
        before = effective_link(old, direction, contracts)
        if key in submitted:
            selected = str(submitted[key]) if submitted[key] else None
        elif changed_generic and before and (before == str(old.get("contract_id")) or not old.get("contract_id")):
            selected = str(submitted["contract_id"]) if submitted["contract_id"] else None
        else:
            selected = before
        if selected != before:
            if not selected or selected not in contracts or conflicting_assignment_ids(old):
                raise ValueError("Invalid or ambiguous contract selection")
            supported = contract_billing_directions(contracts[selected])
            if supported and direction not in supported:
                raise ValueError("Contract does not support direction")
            changed = True
        if selected:
            links[direction] = selected
    if changed:
        for direction, linked in links.items():
            result[f"{direction}_contract_id"] = linked
        result["contract_id"] = links.get("consumption") or links.get("feed_in")
    elif changed_generic and old.get("contract_id") and links:
        # Do not preserve an unrelated generic ID when no actual direction was
        # selected. It could otherwise prevent deletion of a former contract.
        raise ValueError("Generic selection does not represent a measured direction")
    return result


def changed_links(old, item, contracts):
    """Return existing measured contract transitions requiring a boundary."""
    changes = {}
    if not old.get("id"):
        return changes
    for direction in DIRECTIONS:
        if not old.get(f"{direction}_entity"):
            continue
        before = effective_link(old, direction, contracts)
        after = effective_link(item, direction, contracts)
        if before and old.get(KEY, {}).get(direction) and not item.get(f"{direction}_entity"):
            raise ValueError("An assigned direction cannot be detached without history")
        if before and before != after:
            if not after or not item.get(f"{direction}_entity"):
                raise ValueError("An assigned direction cannot be detached without history")
            changes[direction] = (before, after)
    return changes


def retire_meter(meter, effective, readings, contracts, *, today):
    """Close all measured directions at one confirmed boundary; keep every record.

    Use the same switch validation as a contract change. The temporary successor
    is never persisted. The final row is closed instead, with its original source.
    """
    if meter.get("meter_status", "aktiv") != "aktiv" or meter.get("exchange_prepared"):
        raise ValueError("Meter is not active")
    if meter.get("deferred_direction_contracts"):
        raise ValueError("Resolve reserved directions before retirement")
    result = deepcopy(meter)
    measured = [d for d in DIRECTIONS if meter.get(f"{d}_entity")]
    if not measured or set(readings) != set(measured) or set(meter.get(KEY, {})) - set(measured):
        raise ValueError("Missing retirement readings")
    temporary_id = "__retirement_boundary__"
    if temporary_id in contracts:
        raise ValueError("Reserved retirement identifier")
    for direction in measured:
        old_id = effective_link(meter, direction, contracts)
        if not old_id or old_id not in contracts:
            raise ValueError("Missing retirement contract")
        # A prospective successor with only a direction and a start date does
        # not change the actual contract dates, prices or stored history.
        checked = record_switch(meter, result, direction, old_id, temporary_id,
                                effective, readings[direction],
                                {**contracts, temporary_id: {"id": temporary_id,
                                    "primary_billing_type": direction, "contract_start": effective}},
                                today=today)
        result.setdefault(KEY, {})[direction] = checked[KEY][direction][:-1]
    result.update(meter_status="inaktiv", assignment_retired_at=effective)
    for direction in measured:
        timeline(result, direction)
    return result


def retirement_complete(meter):
    """Only a fully validated retirement may release active contract links."""
    if meter.get("meter_status") != "inaktiv" or not meter.get("assignment_retired_at") or meter.get("deferred_direction_contracts"):
        return False
    try:
        measured = [d for d in DIRECTIONS if meter.get(f"{d}_entity")]
        if not measured:
            return False
        from .settlement import assignment_link
        for direction in measured:
            rows = timeline(meter, direction)
            if not rows or rows[-1].get("end") != meter["assignment_retired_at"] or rows[-1]["contract_id"] != assignment_link(meter, direction):
                return False
        return True
    except (ValueError, KeyError, TypeError):
        return False


def validate_contract_edit(meters, contract):
    """Reject retroactive edits that would orphan proven assignment intervals.

    End dates may be extended or shortened as long as no verified closed
    interval is cut off. Open intervals can end at or after their start;
    their eventual confirmed boundary is entered in the assignment workflow.
    """
    from .settlement import contract_billing_directions
    linked = str(contract["id"])
    start = _day(contract["contract_start"]) if contract.get("contract_start") else None
    end = _day(contract["contract_end"]) if contract.get("contract_end") else None
    supported = contract_billing_directions(contract)
    for meter in meters:
        for direction in DIRECTIONS:
            for row in timeline(meter, direction):
                if row["contract_id"] != linked:
                    continue
                if supported and direction not in supported:
                    raise ValueError("Historical assignment direction would be lost")
                first = _day(row["start"])
                last = _day(row["end"]) - timedelta(days=1) if row.get("end") else first
                if (start and first < start) or (end and last > end):
                    raise ValueError("Contract edit excludes confirmed assignment")


def validate_ordinary_assignment_update(before, after):
    """Protect established assignments and audit history outside their workflow.

    A new logical meter or a genuinely uncommissioned direction may be assigned
    initially. Confirmed retirement may close a timeline, never change its link.
    Physical replacement preserves the logical ID. No UI selector is trusted.
    """
    from .settlement import conflicting_assignment_ids
    old_contracts = {str(c["id"]): c for c in [*before.get("retired_contracts", []), *before.get("contracts", [])]}
    new_contracts = {str(c["id"]): c for c in [*after.get("retired_contracts", []), *after.get("contracts", [])]}
    old_meters = {str(m["id"]): m for m in before.get("meters", []) if m.get("id")}
    new_meters = {str(m["id"]): m for m in after.get("meters", []) if m.get("id")}
    if len(new_meters) != len([m for m in after.get("meters", []) if m.get("id")]):
        raise ValueError("Duplicate meter identity")
    for ident, meter in new_meters.items():
        old = old_meters.get(ident)
        if not old or old.get("exchange_prepared"):
            continue
        for direction in DIRECTIONS:
            if not old.get(f"{direction}_entity") and not old.get(f"{direction}_contract_id"):
                continue
            previous = effective_link(old, direction, old_contracts)
            if not previous and direction in old.get("contract_reset_pending", []) and effective_link(meter, direction, new_contracts):
                raise ValueError("Reset assignment requires historical reconciliation")
            if previous and (effective_link(meter, direction, new_contracts) != previous
                    or (old.get(f"{direction}_entity") and not meter.get(f"{direction}_entity"))
                    or (direction in (old.get("measurement_directions") or []) and direction not in (meter.get("measurement_directions") or []))):
                raise ValueError("Use the dedicated contract assignment workflow")
        if conflicting_assignment_ids(meter) - conflicting_assignment_ids(old):
            raise ValueError("Conflicting assignment IDs")
        for key in ("contract_assignment_history", "contract_reset_pending"):
            if old.get(key) != meter.get(key):
                raise ValueError("Assignment history is protected")
        for key in (KEY, "assignment_events", "logical_commissioned_at", "temporal_advance_member_ranks"):
            if old.get(key) != meter.get(key):
                raise ValueError("Assignment history is protected")
    # Do not let an ordinary write hide a reassignment by removing the old ID
    # and adding the same source under a different logical ID.
    removed = [m for ident, m in old_meters.items() if ident not in new_meters and not m.get("exchange_prepared")]
    added = [m for ident, m in new_meters.items() if ident not in old_meters]
    for old in removed:
        for new in added:
            if {old.get(f"{d}_entity") for d in DIRECTIONS if old.get(f"{d}_entity")} & {new.get(f"{d}_entity") for d in DIRECTIONS if new.get(f"{d}_entity")}:
                raise ValueError("Logical meter identity is protected")


def assignment_proposal(old, direction, target_id, contracts):
    """Construct only a directional reassignment; never accept arbitrary meter input."""
    from .settlement import contract_billing_directions, conflicting_assignment_ids
    if (direction not in DIRECTIONS or not old.get(f"{direction}_entity") or conflicting_assignment_ids(old)
            or old.get("meter_status", "aktiv") != "aktiv" or old.get("exchange_prepared")):
        raise ValueError("Invalid assignment direction")
    previous = effective_link(old, direction, contracts)
    target_id = str(target_id)
    if not previous or target_id == previous or target_id not in contracts or previous not in contracts:
        raise ValueError("Invalid target contract")
    supported = contract_billing_directions(contracts[target_id])
    if supported and direction not in supported:
        raise ValueError("Incompatible target contract")
    item = deepcopy(old)
    for d in DIRECTIONS:
        if old.get(f"{d}_entity"):
            linked = effective_link(old, d, contracts)
            if linked:
                item[f"{d}_contract_id"] = linked
    item[f"{direction}_contract_id"] = target_id
    item["contract_id"] = item.get("consumption_contract_id") or item.get("feed_in_contract_id")
    for d in DIRECTIONS:
        if d != direction and old.get(f"{d}_entity") and effective_link(item, d, contracts) != effective_link(old, d, contracts):
            raise ValueError("Unrelated direction would change")
    return item, previous


def _correction_readings(old, direction, original_anchor, target_anchor, today):
    """Resolve only explicit, unambiguous dated billing readings.

    History entries without a period marker (e.g. superseded edits) do not
    prove a boundary. Never guess which of two different values is valid.
    Return a copy of the complete history and the selected provenance.
    """
    key = f"{direction}_baseline_history"
    history = deepcopy(old.get(key, []))
    current = {"period_start": original_anchor.isoformat(),
               "value": str(old[f"previous_{direction}_reading"]),
               "source": old.get(f"{direction}_baseline_source"),
               "date": old.get(f"{direction}_baseline_updated_at")}
    evidence = {original_anchor: current}
    for row in history:
        if not isinstance(row, dict):
            raise ValueError("Invalid historic baseline")
        if not row.get("period_start"):
            # Undated previous edits may be kept but cannot authorize a rebase.
            continue
        day = _day(row["period_start"])
        value = parse_reading(row.get("value"))
        if (day > today or value is None or
                row.get("source") not in ("manual", "routine", "automatic", "corrected")):
            raise ValueError("Unverified historic baseline")
        if day in evidence and parse_reading(evidence[day]["value"]) != value:
            raise ValueError("Conflicting historical opening readings")
        evidence.setdefault(day, row)
    if target_anchor not in evidence:
        raise ValueError("Target billing anchor differs without an exact reading")
    if target_anchor != original_anchor:
        if not any(row.get("period_start") == current["period_start"] and
                   parse_reading(row.get("value")) == parse_reading(current["value"]) for row in history):
            if current["source"] not in ("manual", "routine", "automatic", "corrected"):
                raise ValueError("Missing original baseline provenance")
            history.append(current)
    return history, evidence


def _correction_physical_evidence(old, item, direction, target_id, original_anchor,
                                  start, today, contract, physical_periods, evidence):
    """Keep physical records unchanged and require an independently valid chain.

    A retired snapshot with a conflicting contract within the new period is
    still unresolved evidence, not permission to rewrite physical history.
    """
    from .settlement import validate_assignment_evidence, assignment_link
    from .settlement_report import settlement_physical_pages
    records = {}
    for row in physical_periods:
        if str(row.get("meter_id")) != str(old["id"]) or row.get("direction") != direction:
            continue
        ident = row.get("id")
        if not ident or (ident in records and records[ident] != row):
            raise ValueError("Ambiguous physical history")
        records[ident] = row
    segments = list(records.values())
    changes = [r for r in old.get("meter_changes", []) if r.get(f"{direction}_reading") is not None
               or r.get(f"new_{direction}_start_reading") is not None]
    if segments and (len(segments) != len(changes) + 1 or
                     sum(not r.get("removed_at") for r in segments) != 1):
        raise ValueError("Incomplete physical exchange chain")
    seen = set()
    for change in changes:
        day = _day(str(change.get("date") or "")[:10])
        stamp = change.get("timestamp")
        old_value = parse_reading(change.get(f"{direction}_reading"))
        new_value = parse_reading(change.get(f"new_{direction}_start_reading"))
        if not stamp or day > today or old_value is None or new_value is None:
            raise ValueError("Incomplete physical exchange evidence")
        instant = datetime.fromisoformat(stamp)
        if instant.tzinfo is None or instant.date() != day or stamp in seen:
            raise ValueError("Ambiguous physical exchange timestamp")
        seen.add(stamp)
        if min(original_anchor, start) <= day <= max(original_anchor, start) and original_anchor != start:
            raise ValueError("Rebase across a physical exchange needs separate reconciliation")
        retired = [r for r in segments if r.get("removed_at") == stamp]
        installed = [r for r in segments if r.get("installed_at") == stamp]
        if (len(retired) != 1 or len(installed) != 1 or
                parse_reading(retired[0].get("end_reading")) != old_value or
                parse_reading(installed[0].get("start_reading")) != new_value):
            raise ValueError("Incomplete physical exchange chain")
    # Conversely a retired segment cannot introduce an unrecorded exchange.
    if any(r.get("removed_at") and not any(c.get("timestamp") == r["removed_at"] for c in changes)
           for r in segments):
        raise ValueError("Unrecorded physical exchange")
    for row in segments:
        installed_at, removed_at = row.get("installed_at"), row.get("removed_at")
        if installed_at and installed_at != "unknown":
            installed = datetime.fromisoformat(installed_at)
            if installed.tzinfo is None or installed.date() > today:
                raise ValueError("Invalid installation date")
            if removed_at and installed >= datetime.fromisoformat(removed_at):
                raise ValueError("Invalid physical interval")
        if not any(c.get("timestamp") == installed_at for c in changes):
            if installed_at and installed_at != "unknown" and installed.date() > min(start, original_anchor):
                raise ValueError("Opening precedes physical installation")
        opening = parse_reading(row.get("start_reading"))
        closing = parse_reading(row.get("end_reading"))
        if opening is None or (row.get("removed_at") and (closing is None or closing < opening)):
            raise ValueError("Invalid physical reading evidence")
        first_day = date.min if not installed_at or installed_at == "unknown" else installed.date()
        last_day = date.max if not removed_at else datetime.fromisoformat(removed_at).date()
        for day, proof in evidence.items():
            if min(start, original_anchor) <= day <= today and first_day <= day < last_day:
                value = parse_reading(proof["value"])
                if value < opening or (closing is not None and value > closing):
                    raise ValueError("Billing reading outside physical interval")
    validate_assignment_evidence(item, direction, str(target_id), start, today, segments)
    if segments or changes:
        # The report engine validates the ordered chain used for live and PDF
        # calculations. Only physical evidence already owned by the target
        # (or neutral) may enter this billing window.
        for row in segments:
            snapshot_link = assignment_link(row.get("meter_snapshot") or {}, direction)
            explicit_link = row.get("contract_id")
            if explicit_link and snapshot_link and str(explicit_link) != str(snapshot_link):
                raise ValueError("Contradictory physical contract evidence")
            link = explicit_link or snapshot_link
            if link and str(link) != str(target_id) and (not row.get("removed_at") or str(row["removed_at"])[:10] >= start.isoformat()):
                raise ValueError("Physical contract evidence conflicts")
        settlement_physical_pages({"period_start": start.isoformat(), "period_end": today.isoformat(),
            "contract_snapshot": contract, "tariffs_snapshot": contract.get("tariffs", contract.get("prices", [])) or [],
            "meters_snapshot": [item], "meter_directions_snapshot": {str(item["id"]): [direction]},
            "physical_meter_periods_snapshot": segments})
    return changes


def record_correction(old, direction, target_id, contracts, *, today, ledger, physical_periods=()):
    """Correct a proven initial assignment, without moving any financial entry.

    A different billing start is supported only with an exact stored baseline.
    Physical changes are accepted only with an intact matching chain and no
    contradictory contract evidence. Closed assignments, ambiguous readings or
    financial allocations need a separate explicit reconciliation. No raw
    measurements, period stores or archived statements are changed.
    """
    from .settlement import settlement_periods
    from .pricing import tariff_intervals
    item, previous = assignment_proposal(old, direction, target_id, contracts)
    if old.get("contract_assignment_history") or timeline(old, direction):
        raise ValueError("Historical assignment reconciliation required")
    old_contract, new_contract = contracts[previous], contracts[str(target_id)]
    anchor = old.get(f"{direction}_baseline_period_start")
    if not anchor and old.get(f"{direction}_baseline_source") == "manual":
        anchor = old_contract.get("billing_period_start") or old_contract.get("billing_start") or old_contract.get("contract_start")
    anchor = _day(anchor)
    if parse_reading(old.get(f"previous_{direction}_reading")) is None or anchor > today:
        raise ValueError("Missing proven opening reading")
    period = settlement_periods(new_contract, today).get("interim")
    if not period or not period[0] <= today <= period[1]:
        raise ValueError("No current target billing period")
    target_anchor = period[0]
    if new_contract.get("contract_start") and target_anchor < _day(str(new_contract["contract_start"])[:10]):
        raise ValueError("Target contract starts later")
    if new_contract.get("contract_end") and today > _day(str(new_contract["contract_end"])[:10]):
        raise ValueError("Target contract has ended")
    for key in ("bookings", "monthly_advances", "advance_rates"):
        for row in ledger.get(key, []):
            if (str(row.get("meter_id")) == str(old["id"]) and row.get("direction") == direction
                    and str(row.get("contract_id") or "") != str(target_id)):
                raise ValueError("Existing financial records need explicit reconciliation")
    history, evidence = _correction_readings(old, direction, anchor, target_anchor, today)
    # Never silently change the allocation of an overlapping final statement.
    for row in ledger.get("settlements", []):
        if (str(row.get("contract_id")) in (previous, str(target_id)) and row.get("status") == "finalized"
                and row.get("settlement_type") == "annual"
                and str(row.get("period_start", "")) <= today.isoformat()
                and str(row.get("period_end", "")) >= min(anchor, target_anchor).isoformat()):
            raise ValueError("Finalized statement requires a correction statement")
    if target_anchor != anchor:
        chosen = evidence[target_anchor]
        item[f"previous_{direction}_reading"] = str(chosen["value"])
        item[f"{direction}_baseline_source"] = chosen["source"]
        item[f"{direction}_baseline_updated_at"] = chosen.get("date")
        item[f"{direction}_baseline_history"] = history
    item[f"{direction}_baseline_period_start"] = target_anchor.isoformat()
    changes = _correction_physical_evidence(old, item, direction, target_id, anchor,
                                             target_anchor, today, new_contract, physical_periods, evidence)
    # With no physical exchange between the two baselines, cumulative readings
    # must be nondecreasing. Exact tariff boundaries must also be available.
    low, high = sorted((anchor, target_anchor))
    if not any(low <= _day(str(c["date"])[:10]) <= high for c in changes):
        if parse_reading(evidence[low]["value"]) > parse_reading(evidence[high]["value"]):
            raise ValueError("Decreasing opening readings")
    tariffs = new_contract.get("tariffs", new_contract.get("prices", [])) or []
    for boundary, _, _ in tariff_intervals(new_contract, tariffs, target_anchor, today)[1:]:
        if boundary not in evidence:
            raise ValueError("Missing target tariff boundary reading")
    # For exact readings in the same physical interval, require monotonicity.
    # A date-only tariff boundary on an exchange day is ambiguous here.
    exchange_days = sorted(_day(str(c["date"])[:10]) for c in changes)
    selected = sorted((d, parse_reading(row["value"])) for d, row in evidence.items()
                      if min(anchor, target_anchor) <= d <= today)
    if any(d in exchange_days for d, _ in selected):
        raise ValueError("Ambiguous reading on exchange day")
    for (d1, v1), (d2, v2) in zip(selected, selected[1:]):
        if not any(d1 < day < d2 for day in exchange_days) and v2 < v1:
            raise ValueError("Decreasing historic readings")
    return item, previous, target_anchor.isoformat()


def validate_assignment_intent(before, after, ident, mode, ledger):
    """Rebuild an authorized change at the durable-write boundary.

    A mode flag alone cannot authorize an arbitrary after-image. The single
    changed meter, preserved history and reconstructed result must agree.
    """
    from datetime import datetime
    if mode is None:
        validate_ordinary_assignment_update(before, after)
        return
    if mode == "historical_repair":
        from .historical_repair import validate_intent
        validate_intent(before, after, ident, ledger)
        return
    if mode == "logical_topology":
        from .logical_topology import validate_intent
        validate_intent(before, after, ident, ledger)
        return
    if mode == "topology_correction":
        from .reading_corrections import corrected_options, correction_fields
        proofs = [(m["id"], a) for m in after.get("meters", []) for a in m.get("reading_corrections", []) if a.get("id") == ident]
        if len(proofs) != 1:
            raise ValueError("Missing joint correction evidence")
        mid, proof = proofs[0]
        fields = correction_fields(before, mid, proof["exchange_id"])
        values = {k: proof["fields"].get(k, {}).get("after", v["value"]) for k, v in fields.items()}
        expected, audit = corrected_options(before, mid, proof["exchange_id"], values, proof["reason"], proof["at"], ident)
        if expected != after or audit != proof:
            raise ValueError("Unverified joint correction after-image")
        return
    if mode == "topology_assignment":
        from .topology_runtime import stage_topology
        commands = [c["combined_assignment_command"] for m in after.get("meters", [])
                    for c in m.get("meter_changes", []) if c.get("exchange_id") == ident and c.get("combined_assignment_command")]
        if not commands or any(c != commands[0] for c in commands):
            raise ValueError("Missing or inconsistent combined exchange proof")
        command = deepcopy(commands[0])
        command["at"] = datetime.fromisoformat(command["at"])
        command["now"] = datetime.fromisoformat(command["now"])
        if stage_topology(before, transaction=ident, **command) != after:
            raise ValueError("Unverified combined exchange after-image")
        return
    if mode not in ("assignment_switch", "assignment_correct", "assignment_retire"):
        raise ValueError("Unknown assignment operation")
    if ({k:v for k,v in before.items() if k not in ("meters", "physical_meter_periods")} != {k:v for k,v in after.items() if k not in ("meters", "physical_meter_periods")}
            or before.get("physical_meter_periods", []) != after.get("physical_meter_periods", [])):
        raise ValueError("Assignment operation must not alter physical segments")
    previous = {str(m["id"]): m for m in before.get("meters", [])}
    following = {str(m["id"]): m for m in after.get("meters", [])}
    if ([m["id"] for m in before.get("meters", [])] != [m["id"] for m in after.get("meters", [])] or previous.keys() != following.keys() or len(previous) != len(before.get("meters", []))
            or len(following) != len(after.get("meters", []))):
        raise ValueError("Assignment operation must retain all meters")
    changed = [key for key in previous if previous[key] != following[key]]
    if len(changed) != 1:
        raise ValueError("Exactly one meter must change")
    old, item = previous[changed[0]], following[changed[0]]
    events = item.get("assignment_events", [])
    if not events or events[:-1] != old.get("assignment_events", []):
        raise ValueError("Assignment audit missing or overwritten")
    event = events[-1]
    if event.get("id") != ident:
        raise ValueError("Wrong assignment transaction ID")
    now = datetime.fromisoformat(event["at"])
    if now.tzinfo is None:
        raise ValueError("Missing local assignment time")
    contracts = {str(c["id"]): c for c in before.get("contracts", [])}
    if mode == "assignment_retire":
        readings = {d: timeline(item, d)[-1]["closing"] for d in DIRECTIONS if old.get(f"{d}_entity")}
        expected = retire_meter(old, event["retired_at"], readings, contracts, today=now.date())
    else:
        if event.get("mode") != mode or len(event.get("changes", {})) != 1:
            raise ValueError("Wrong assignment audit mode")
        direction, change = next(iter(event["changes"].items()))
        target = change["after"]
        proposed, source = assignment_proposal(old, direction, target, contracts)
        if change["before"] != source:
            raise ValueError("Wrong assignment source")
        if mode == "assignment_correct":
            financial = {key: [*ledger.get(key, []), *before.get(key, [])]
                         for key in ("bookings", "monthly_advances", "advance_rates", "settlements")}
            expected, _, anchor = record_correction(old, direction, target, contracts, today=now.date(), ledger=financial,
                physical_periods=[*before.get("physical_meter_periods", []), *ledger.get("physical_meter_periods", [])])
            if anchor != change["effective_from"]:
                raise ValueError("Wrong correction anchor")
        else:
            boundary = timeline(item, direction)[-1]["opening"]
            expected = record_switch(old, proposed, direction, source, target, change["effective_from"], boundary, contracts, today=now.date())
    expected["assignment_events"] = deepcopy(events)
    if expected != item:
        raise ValueError("Unrelated or unverified assignment changes")


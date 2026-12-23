"""Calculate and present immutable, contract-scoped settlement reports."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from textwrap import wrap

from .ledger import (
    calculate_booking_adjustments,
    build_monthly_advance_groups,
    calculate_customer_balance,
)
from .measurement_validation import parse_reading
from .accounting_ownership import active_meter, owner_rank, billing_scope_key
from .billing_display import MissingBillingData
from .pricing import accounting_cutoff, accounting_cutoff_fields, calendar_base_charge, gross_decimal_from_net, tariff_intervals, directional_base_charge, annual_directional_base


def settlement_reading_rows(snapshot):
    """Return meter/direction pairs in the same order used by the entry form."""
    return [
        (str(meter["id"]), meter.get("name") or str(meter["id"]), direction)
        for meter in snapshot["meters_snapshot"]
        for direction in snapshot["meter_directions_snapshot"][str(meter["id"])]
    ]


def assignment_window_snapshots(snapshot):
    """Expand dated source windows into validated, single-row report inputs."""
    windows = snapshot.get("assignment_windows_snapshot")
    if windows is None:
        return []
    expected = {(mid, direction) for mid, _, direction in settlement_reading_rows(snapshot)}
    last_ends = {}
    children = []
    for window in windows:
        mid, direction = str(window["meter_id"]), window["direction"]
        start, end = window["start"], window["end"]
        key = mid, direction
        if (key not in expected or not snapshot["period_start"] <= start <= end <= snapshot["period_end"]
                or (key in last_ends and start <= last_ends[key])):
            raise ValueError("Invalid or overlapping settlement assignment window")
        last_ends[key] = end
        meter = window["meter_snapshot"]
        if str(meter.get("id")) != mid:
            raise ValueError("Assignment meter snapshot mismatch")
        if window.get("dated"):
            for field, required in (("opening", start == window.get("assignment_start")),
                    ("closing", window.get("assignment_end") == (date.fromisoformat(end) + timedelta(days=1)).isoformat())):
                if required != (parse_reading(window.get(field)) is not None):
                    raise ValueError("Incomplete assignment boundary evidence")
        child = {k: v for k, v in snapshot.items() if k not in ("assignment_windows_snapshot", "contract_only_bookings_snapshot", "selected_advance_scopes_snapshot", "temporal_advance_scopes_snapshot", "coordinated_dated_policy_version")}
        child.update(period_start=start, period_end=end, meters_snapshot=[meter],
                     meter_directions_snapshot={mid: [direction]}, bookings_snapshot=[],
                     monthly_advances_snapshot=[], advance_rates_snapshot=[], advance_owner=False,
                     physical_meter_periods_snapshot=[r for r in snapshot["physical_meter_periods_snapshot"]
                         if str(r.get("meter_id")) == mid and r.get("direction") == direction
                         and (str(r.get("installed_at") or "") in ("", "unknown") or str(r["installed_at"])[:10] <= end)
                         and (not r.get("removed_at") or str(r["removed_at"])[:10] >= start)])
        if window.get("physical_exchange_id"):
            # The successor's opening is already the new physical counter.
            # Exclude the retired counter at that exact boundary, otherwise
            # its closing delta would be charged twice (old and new contract).
            from datetime import datetime, time
            ident = window["physical_exchange_id"]
            changes = [c for c in meter.get("meter_changes", []) if c.get("exchange_id") == ident]
            if len(changes) != 1:
                raise ValueError("Missing physical assignment boundary")
            change = changes[0]
            stamp = datetime.fromisoformat(change["timestamp"])
            if (stamp.time() != time.min or stamp.date().isoformat() != start
                    or parse_reading(change.get(f"new_{direction}_start_reading")) != parse_reading(window.get("opening"))):
                raise ValueError("Invalid physical assignment opening")
            segments = child["physical_meter_periods_snapshot"]
            old = [r for r in segments if r.get("removed_at") == change["timestamp"]]
            new = [r for r in segments if r.get("installed_at") == change["timestamp"]]
            if (len(old) != 1 or len(new) != 1
                    or parse_reading(old[0].get("end_reading")) != parse_reading(change.get(f"{direction}_reading"))
                    or parse_reading(new[0].get("start_reading")) != parse_reading(window["opening"])):
                raise ValueError("Incomplete physical assignment evidence")
            child["physical_meter_periods_snapshot"] = [r for r in segments if r != old[0]]
            # Keep the exchange history for journal/source lookup. Only the
            # validated predecessor segment is outside this calculation.
            child["physical_assignment_opening_exchange_id"] = ident
        children.append(child)
    if set(last_ends) != expected or not children:
        raise ValueError("Missing settlement assignment window")
    return children


def _calculate_windowed_settlement(snapshot, readings, *, charge_base, epochs=None, energy_only=False):
    """Reuse the physical/tariff calculator for each dated assignment span.

    Energy and policy-2 base fees follow assigned days per physical consumption
    meter. Legacy fee grouping remains available for frozen older snapshots.
    Scheduled advances follow the billing scope; recorded bookings are applied
    once per original logical meter and direction, including late in-period ones.
    """
    from .settlement import assignment_link
    children = assignment_window_snapshots(snapshot)
    if len(children) != len(readings):
        raise ValueError("One reading row per assignment window is required")
    rows = settlement_reading_rows(snapshot)
    contract = snapshot["contract_snapshot"]
    start, end = date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"])
    def money(value):
        return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    result = {(mid, d): {"meter_id": mid, "meter_name": name, "direction": d,
                          "intervals": [], "physical_readings": [], "base_intervals": [],
                          "assignment_windows": []} for mid, name, d in rows}
    for window, child, row in zip(snapshot["assignment_windows_snapshot"], children, readings, strict=True):
        for field, position in (("opening", 0), ("closing", -1)):
            if field in window and (not row or parse_reading(str(row[position]).strip().replace(",", ".")) != parse_reading(window[field])):
                raise ValueError("Reading contradicts recorded contract assignment boundary")
        # Validate all exchange links, even for direct callers of the pure engine.
        settlement_physical_pages(child)
        # One shared proof ledger consumes events across all windows exactly once.
        line = calculate_settlement(child, [row], charge_base=False, _epochs=epochs, energy_only=energy_only)["lines"][0]
        dest = result[(line["meter_id"], line["direction"])]
        dest["intervals"].extend(line["intervals"])
        dest["assignment_windows"].append({k: window[k] for k in ("start", "end", "dated")})
        physical = line.get("physical_readings", [])
        if not physical and window.get("dated"):
            physical = [{"segment_id": "assignment:" + window["start"],
                         "meter_number": child["meters_snapshot"][0].get("meter_number", ""),
                         "start": window["start"], "end": window["end"],
                         "opening": line["intervals"][0]["opening"], "closing": line["intervals"][-1]["closing"],
                         "energy_kwh": line["energy_kwh"], "replaced": False}]
        dest["physical_readings"].extend(physical)
        # New snapshots retain the rounded physical tariff slices of each
        # verified assignment window. Legacy archived results remain unchanged.
        if snapshot.get("physical_window_policy_version") == 1 and line.get("physical_tariff_slices"):
            dest.setdefault("physical_tariff_slices", []).extend(line["physical_tariff_slices"])
    if energy_only:
        for line in result.values():
            line["energy_kwh"] = str(sum((Decimal(p["energy_kwh"]) for p in line["intervals"]), Decimal(0)))
        return {"lines": list(result.values())}
    meters = {str(m["id"]): m for m in snapshot["meters_snapshot"]}
    owners = advance_owners(snapshot)
    if charge_base and snapshot.get("billing_policy_version", 1) >= 2:
        for (mid, direction), line in result.items():
            for part in line["intervals"]:
                day = date.fromisoformat(part["start"])
                stop = date.fromisoformat(part["end"]) + timedelta(days=1)
                tariff = tariff_intervals(contract, snapshot["tariffs_snapshot"], day, stop - timedelta(days=1))[0][2]
                if direction == "feed_in" and not annual_directional_base(tariff, direction):
                    continue  # Preserve the frozen shape of fee-free archives.
                part["base_amount"] = str(directional_base_charge(tariff, direction, day, stop, accounting_cutoff(snapshot)))
                line["base_intervals"].append({"start": part["start"], "end": part["end"], "base_amount": part["base_amount"]})
    elif charge_base:
        for (direction, _), rank in owners.items():
            if direction != "consumption":
                continue
            base_owner = result[(rank[-1], direction)]
            for day, stop, tariff in tariff_intervals(contract, snapshot["tariffs_snapshot"], start, end):
                base_owner["base_intervals"].append({"start": day.isoformat(), "end": (stop-timedelta(days=1)).isoformat(),
                                                     "base_amount": str(calendar_base_charge(tariff, day, stop, accounting_cutoff(snapshot)))})
    for (mid, d), line in result.items():
        bookings = [b for b in snapshot["bookings_snapshot"] if str(b.get("meter_id")) == mid and b.get("direction") == d
                    and b.get("status", "assigned") == "assigned" and start.isoformat() <= str(b.get("date", ""))[:10] <= end.isoformat()
                    and (not b.get("contract_id") or str(b["contract_id"]) == str(contract.get("id")))]
        shared_defaults = {} if snapshot.get("billing_policy_version", 1) < 2 and snapshot.get("contract_only_bookings_snapshot") and billing_scope_key(meters[mid]) == ("contract", "") else None
        groups = effective_advance_groups(snapshot, mid, d, start, end, bookings,
                                          automatic=advance_is_owner(snapshot, mid, d, owners[(d, billing_scope_key(meters[mid]))][-1] == mid), replace_contract_default=True,
                                          default_months=shared_defaults)
        if shared_defaults:
            line["_shared_default_months"] = shared_defaults
        due_groups = effective_advance_groups(snapshot, mid, d, start, end, [], automatic=advance_is_owner(snapshot, mid, d, owners[(d, billing_scope_key(meters[mid]))][-1] == mid))
        credits, payments, charges, corrections = calculate_booking_adjustments(bookings=bookings, direction=d)
        line.update(energy_kwh=str(sum((Decimal(p["energy_kwh"]) for p in line["intervals"]), Decimal(0))),
                    energy_amount=str(money(sum((Decimal(p["energy_amount"]) for p in line["intervals"]), Decimal(0)))),
                    base_amount=str(money(sum((Decimal(p["base_amount"]) for p in line["base_intervals"]), Decimal(0)))),
                    advances=str(money(sum((Decimal(str(g["total"])) for g in groups), Decimal(0)))),
                    advances_due=str(money(sum((Decimal(str(g["total"])) for g in due_groups), Decimal(0)))),
                    advance_groups=groups, credits=str(money(credits)), payments=str(money(payments)),
                    charges=str(money(charges)), corrections=str(money(corrections)))
        line["balance"] = str(calculate_customer_balance(direction=d, energy_amount=line["energy_amount"], base_amount=line["base_amount"],
            advances=line["advances"], additional_payments=line["payments"], credits=line["credits"], extra_charges=line["charges"], corrections=line["corrections"]))
        add_compatibility_balance(line)
    lines = list(result.values())
    return {"version": 2, "lines": lines, "balances": {d: str(money(sum(Decimal(line["balance"]) for line in lines if line["direction"] == d))) for d in {direction for direction, _ in owners}}}


def _covering_physical_segment(segments, start, end):
    """Use a physical identity only with unique, complete installation coverage."""
    candidates = [s for s in segments
                  if (str(s.get("installed_at") or "") in ("", "unknown") or str(s["installed_at"])[:10] <= start)
                  and (not s.get("removed_at") or str(s["removed_at"])[:10] >= end)]
    if len(candidates) != 1:
        raise ValueError("Ambiguous physical meter history")
    return candidates[0]


def settlement_physical_pages(snapshot):
    """Plan editable physical sections in chronological order for each reading row.

    A missing installation date on the first retired meter is legitimate legacy
    data. Link replacements by exact exchange timestamps, not meter numbers.
    Dates at tariff boundaries follow the calculator's inclusive-day convention.
    """
    if "assignment_windows_snapshot" in snapshot:
        pages = []
        for index, (window, child) in enumerate(zip(snapshot["assignment_windows_snapshot"], assignment_window_snapshots(snapshot), strict=True)):
            for page in settlement_physical_pages(child):
                page.update(window_index=index, window_start=window["start"], window_end=window["end"],
                            fixed_opening=window.get("opening") if page["first"] else None,
                            fixed_closing=window.get("closing") if page["last"] else None,
                            assignment_closed=bool(window.get("assignment_end")))
                pages.append(page)
        return pages
    start, end = snapshot["period_start"], snapshot["period_end"]
    boundaries = [day.isoformat() for day, _, _ in tariff_intervals(
        snapshot["contract_snapshot"], snapshot["tariffs_snapshot"],
        date.fromisoformat(start), date.fromisoformat(end))[1:]]
    pages = []
    for meter_id, name, direction in settlement_reading_rows(snapshot):
        segments = [s for s in snapshot["physical_meter_periods_snapshot"]
                    if str(s["meter_id"]) == meter_id and s["direction"] == direction]
        exchanged = sorted((s for s in segments if s.get("removed_at")
                            and start <= s["removed_at"][:10] <= end), key=lambda s: s["removed_at"])
        # A known exchange must not disappear merely because a physical row is
        # missing. Reject inconsistent persisted histories before editable input.
        meter = next(m for m in snapshot["meters_snapshot"] if str(m["id"]) == meter_id)
        for change in meter.get("meter_changes", []):
            day = str(change.get("date", ""))[:10]
            old_key = f"{direction}_reading"
            new_key = f"new_{direction}_start_reading"
            if not (start <= day <= end and change.get(old_key) is not None):
                continue
            if (day == start and change.get("exchange_id")
                    and change["exchange_id"] == snapshot.get("physical_assignment_opening_exchange_id")):
                continue
            matches = [s for s in exchanged if (s["removed_at"] == change["timestamp"]
                       if change.get("timestamp") else s["removed_at"][:10] == day)]
            if len(matches) != 1 or parse_reading(matches[0].get("end_reading")) != parse_reading(change[old_key]):
                raise ValueError("Missing or inconsistent physical meter history")
            replacements = [s for s in segments if s.get("installed_at") == matches[0]["removed_at"]]
            if len(replacements) != 1 or (change.get(new_key) is not None and
                    parse_reading(replacements[0].get("start_reading")) != parse_reading(change[new_key])):
                raise ValueError("Inconsistent replacement reading")
        chain = []
        if exchanged:
            chain = list(exchanged)
            for i, old in enumerate(exchanged):
                matches = [s for s in segments if s.get("installed_at") == old["removed_at"]]
                if len(matches) != 1 or (i+1 < len(chain) and matches[0] != chain[i+1]):
                    raise ValueError("Incomplete physical meter history")
                if i+1 == len(chain):
                    chain.append(matches[0])
                    break
        elif snapshot.get("physical_window_policy_version") == 1 and segments:
            chain = [_covering_physical_segment(segments, start, end)]
        else:
            chain = [None]
        for i, segment in enumerate(chain):
            first, last = i == 0, i == len(chain)-1
            first_day = start if first else segment["installed_at"][:10]
            last_day = end if last else segment["removed_at"][:10]
            # Boundary on exchange day belongs to the predecessor: the engine
            # closes the previous tariff before processing the day's exchange.
            dates = [d for d in boundaries if (first or first_day < d) and d <= last_day]
            # A legacy shared exchange must be demonstrated by the very same
            # recorded event, rather than a coincident date or serial number.
            legacy_exchange_id = None
            if segment is not None:
                removed = segment.get("removed_at")
                stamp = removed or segment.get("installed_at")
                matches = [change for change in meter.get("meter_changes", [])
                           if stamp not in (None, "", "unknown") and change.get("timestamp") == stamp
                           and change.get(f"{direction}_reading" if removed else f"new_{direction}_start_reading") is not None
                           and change.get("exchange_id")]
                if len(matches) == 1:
                    legacy_exchange_id = str(matches[0]["exchange_id"])
            pages.append(dict(meter_id=meter_id, name=name, direction=direction,
                              segment=segment, first=first, last=last,
                              start=first_day, end=last_day, boundaries=dates,
                              legacy_exchange_id=legacy_exchange_id))
    return pages


def settlement_physical_inputs(snapshot, pages, values):
    """Build an isolated report source and ordered readings from edited pages.

    Editing a report must never modify the persistent physical meter history.
    The common calculator remains the sole source of sums and financial values.
    """
    from copy import deepcopy
    frozen = deepcopy(snapshot)
    if "assignment_windows_snapshot" in snapshot:
        children = assignment_window_snapshots(snapshot)
        grouped = {i: ([], []) for i in range(len(children))}
        for page, row in zip(pages, values, strict=True):
            grouped[page["window_index"]][0].append(page)
            grouped[page["window_index"]][1].append(row)
        readings = []
        all_segments = {str(r["id"]): r for r in frozen["physical_meter_periods_snapshot"]}
        for i, child in enumerate(children):
            edited, rows = settlement_physical_inputs(child, *grouped[i])
            if len(rows) != 1:
                raise ValueError("Missing assignment window readings")
            if snapshot["assignment_windows_snapshot"][i].get("dated") and edited["physical_meter_periods_snapshot"] != child["physical_meter_periods_snapshot"]:
                # Explicit physical corrections have their own audited flow.
                raise ValueError("Dated assignment requires recorded exchange boundaries")
            for record in edited["physical_meter_periods_snapshot"]:
                original = next(r for r in child["physical_meter_periods_snapshot"] if r["id"] == record["id"])
                if record != original:
                    if all_segments[str(record["id"])] != original:
                        raise ValueError("Conflicting physical reading corrections")
                    all_segments[str(record["id"])] = record
            readings.extend(rows)
        frozen["physical_meter_periods_snapshot"] = list(all_segments.values())
        return frozen, readings
    segments = {str(s["id"]): s for s in frozen["physical_meter_periods_snapshot"]}
    from .register_epochs import PROOF
    evidence = snapshot.get(PROOF, {}).get("events", [])
    rows = {}
    for page, row in zip(pages, values, strict=True):
        parsed = [parse_reading(str(v).strip().replace(",", ".")) for v in row]
        segment_id = str(page["segment"].get("id")) if page["segment"] else None
        documented = any(str(e["meter_id"]) == str(page["meter_id"]) and e["direction"] == page["direction"]
                         and (segment_id is None or str(e["segment_id"]) == segment_id) for e in evidence)
        if (len(parsed) != len(page["boundaries"])+2 or None in parsed
                or (not documented and any(a > b for a,b in zip(parsed,parsed[1:])))):
            raise ValueError("Invalid physical segment readings")
        key = page["meter_id"], page["direction"]
        target = rows.setdefault(key, [])
        if page["first"]:
            target.append(parsed[0])
        target.extend(parsed[1:-1])
        if page["last"]:
            target.append(parsed[-1])
        if page["segment"] is not None:
            segment = segments[str(page["segment"]["id"])]
            if not page["first"]:
                segment["start_reading"] = str(parsed[0])
            if not page["last"]:
                segment["end_reading"] = str(parsed[-1])
    return frozen, [rows[mid, direction] for mid, _, direction in settlement_reading_rows(snapshot)]


def advance_owners(snapshot):
    """Resolve payment ownership before any meter selection is applied."""
    from .settlement import assignment_link
    meters = {str(m["id"]): m for m in snapshot["meters_snapshot"]}
    dated = "assignment_windows_snapshot" in snapshot
    owners = {}
    for mid, _, direction in settlement_reading_rows(snapshot):
        meter = meters[mid]
        rank = owner_rank(meter, direction)
        if dated:
            eligible = (active_meter(meter) and meter.get(f"{direction}_entity")
                        and assignment_link(meter, direction) == str(snapshot["contract_snapshot"].get("id")))
            rank = (not bool(eligible), *rank)
        key = (direction, billing_scope_key(meter))
        if key not in owners or rank < owners[key]:
            owners[key] = rank
    return owners


def selected_advance_scope(snapshot, meter_id, direction):
    """Frozen shared scope; skipped participants influence allocation, not totals."""
    return next((scope for scope in snapshot.get("selected_advance_scopes_snapshot", [])
                 if scope["direction"] == direction and str(meter_id) in scope["meter_ids"]), None)


def advance_is_owner(snapshot, meter_id, direction, default):
    if "advance_owner" in snapshot:
        return snapshot["advance_owner"]
    scope = selected_advance_scope(snapshot, meter_id, direction)
    return scope["owner"] == str(meter_id) if scope is not None else default


def effective_advance_groups(snapshot, meter_id, direction, start, end, bookings, *, automatic=True, recorded_only=False, replace_contract_default=False, default_months=None):
    """Resolve effective advances; optionally collect actually applied shared defaults."""
    if recorded_only:
        return build_monthly_advance_groups(period_start=start, as_of=end, bookings=bookings, recorded_only=True)
    contract = snapshot["contract_snapshot"]
    # Explicit schedules are allocations of the contract's monthly amount.
    # If at least one exists for a due month, never also add the contract
    # default on a different meter. The caller supplies the complete scope.
    scope = selected_advance_scope(snapshot, meter_id, direction)
    from .temporal_advances import for_member, members_on
    temporal = for_member(snapshot,meter_id,direction)
    ids = set(scope["meter_ids"]) if scope is not None else set(map(str, snapshot.get("advance_meter_ids", {}).get(direction, [])))
    if not ids:
        meters = {str(m["id"]): m for m in snapshot.get("meters_snapshot", [])}
        target = meters.get(str(meter_id))
        ids = {str(mid) for mid, directions in snapshot.get("meter_directions_snapshot", {}).items()
               if direction in directions and (target is None or mid not in meters
                   or billing_scope_key(meters[mid]) == billing_scope_key(target))}
    if temporal is not None:
        ids = set(temporal['meter_ids'])
    ids.add(str(meter_id))
    def belongs(item):
        return (str(item.get("meter_id")) in ids and item.get("direction") == direction
                and (not item.get("contract_id") or not contract.get("id")
                     or str(item["contract_id"]) == str(contract["id"])) and not item.get("superseded"))
    key = "monthly_advance" if direction == "consumption" else "feed_in_monthly_advance"
    default = contract.get(key, contract.get("monthly_advance", 0) if direction == "feed_in" and contract.get("primary_billing_type") == "feed_in" else 0)
    default = gross_decimal_from_net(default or 0, contract.get("vat_rate", 19))
    def resolved_amounts(records, field):
        """Resolve legacy and explicitly bound versions independently of input order.

        Equal-priority conflicting records require reconciliation rather than
        silently picking whichever record happened to be loaded last.
        """
        grouped = {}
        for record in records:
            if not belongs(record) or not record.get(field):
                continue
            month = str(record[field])[:7]
            date.fromisoformat(month + "-01")
            value = Decimal(str(record.get("amount", 0)))
            if not value.is_finite() or value < 0:
                raise ValueError("Invalid historic advance allocation")
            key = str(record["meter_id"]), month
            priority = bool(record.get("contract_id"))
            grouped.setdefault(key, {}).setdefault(priority, set()).add(value)
        resolved = {}
        for key, candidates in grouped.items():
            values = candidates[max(candidates)]
            if len(values) != 1:
                raise ValueError("Conflicting historic advance allocation")
            resolved[key] = next(iter(values))
        return resolved
    rate_values = resolved_amounts(scope["rates"] if scope is not None else snapshot.get("advance_rates_snapshot", []), "effective_from")
    rates = sorted(rate_values.items(), key=lambda item: item[0][1])
    overrides = resolved_amounts(scope["overrides"] if scope is not None else snapshot.get("monthly_advances_snapshot", []), "month")
    # A recorded advance on any participating meter replaces the contract-wide
    # default for that month, but never another meter's explicit allocated rate.
    # Use this replacement for effective accounting, not for pure due schedules.
    booked_members = {}
    for booking in (scope["advance_bookings"] if scope is not None else snapshot.get("advance_bookings_snapshot", snapshot.get("bookings_snapshot", bookings))):
        day = str(booking.get("date", ""))[:10]
        if (replace_contract_default and belongs(booking) and booking.get("booking_type") == "advance"
                and booking.get("status", "assigned") == "assigned" and start.isoformat() <= day <= end.isoformat()):
            booked_members.setdefault(day[:7],set()).add(str(booking["meter_id"]))
    booked_months = set(booked_members)
    # Newly commissioned/retired independent areas are billed only on due
    # dates on which that area existed. Original, explicitly recorded payments
    # remain unchanged, including late payments. Legacy schedules are unchanged.
    target = next((m for m in snapshot.get("meters_snapshot", []) if str(m["id"]) == str(meter_id)), {})
    logical_lifecycle = "assignment_windows_snapshot" in snapshot and any(e.get("mode") == "logical_topology" for e in target.get("assignment_events", []))
    coordinated = [str(meter_id),direction] in snapshot.get('coordinated_dated_policy_version', [])
    if coordinated and temporal is None and len(ids)>1:
        raise ValueError('Unverified shared advance membership after historical correction')
    window_policy = logical_lifecycle or coordinated
    windows = [(date.fromisoformat(w["start"]), date.fromisoformat(w["end"]))
               for w in snapshot.get("assignment_windows_snapshot", [])
               if str(w["meter_id"]) == str(meter_id) and w["direction"] == direction] if window_policy else None
    if window_policy and not windows:
        raise ValueError("Missing logical payment coverage")
    cursor = start.replace(day=1)
    amounts = {}
    while cursor <= end:
        month = cursor.strftime("%Y-%m")
        explicit = {mid: amount for (mid, effective), amount in rates if effective <= month}
        explicit.update({mid: amount for (mid, key), amount in overrides.items() if key == month})
        if temporal is not None:
            participants = members_on(temporal,cursor)
            if cursor >= start and participants and booked_members.get(month,set()) - set(participants):
                # A late advance on a departed member may settle a previous
                # month. Do not silently use it to cancel a different due sum.
                raise ValueError("Unverified advance month after shared membership ended")
            explicit = {mid:amount for mid,amount in explicit.items() if mid in participants}
            eligible = str(meter_id) in participants
            use_default = bool(participants and participants[0]==str(meter_id) and not explicit and month not in booked_months)
        else:
            use_default = not explicit and automatic and month not in booked_months
            eligible = windows is None or any(first <= cursor <= last for first, last in windows)
        amounts[month] = (explicit.get(str(meter_id), 0) if explicit else default if use_default else 0) if eligible else 0
        if default_months is not None and use_default and eligible and cursor >= start:
            default_months[month] = str(Decimal(str(default)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
    return build_monthly_advance_groups(period_start=start, as_of=end, bookings=bookings,
        monthly_amounts=amounts, recorded_only=False)


def add_compatibility_balance(line):
    """Keep R0260 attribute consumers working with the single agreed balance.

    Due instalments count automatically. Explicit advance entries replace
    their month's schedule. Never create artificial ledger entries. Historic
    frozen results are not passed through this function or modified.
    """
    line["advances_with_plan"] = line["advances"]
    line["advance_groups_with_plan"] = line["advance_groups"]
    line["balance_with_plan"] = line["balance"]


def _include_contract_only_bookings(snapshot, result):
    """Add original contract-level financial records, not fabricated meter rows.

    This is an interim subtotal from the available data. Explicit advances
    are counted once on their original meter ID. A missing historical scope
    cannot establish whether a current inferred instalment covers the same
    obligation. Expose that limitation separately, never silently merge or
    overwrite the per-meter payment groups. No mutation of frozen inputs.
    """
    records = snapshot.get("contract_only_bookings_snapshot", [])
    if not records:
        return result
    if snapshot.get("settlement_type") != "interim":
        raise ValueError("Unverified historic measurement scope in annual settlement")
    def money(value):
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    contract_id = str(snapshot["contract_id"])
    start, end = snapshot["period_start"], snapshot["period_end"]
    seen = {str(b["id"]) for b in snapshot.get("bookings_snapshot", []) if b.get("id")}
    from .ledger import validate_booking_amount
    for booking in records:
        ident = str(booking.get("id") or "")
        if (not ident or ident in seen or str(booking.get("contract_id")) != contract_id
                or booking.get("direction") not in result["balances"]
                or not booking.get("meter_id")
                or booking.get("status", "assigned") != "assigned"
                or not start <= str(booking.get("date", ""))[:10] <= end
                or booking.get("booking_type") not in ("advance", "payment", "credit", "extra_charge", "correction")):
            raise ValueError("Invalid contract-only booking evidence")
        validate_booking_amount(booking_type=booking["booking_type"], amount=booking.get("amount"))
        date.fromisoformat(str(booking["date"])[:10])
        if booking["direction"] in snapshot["meter_directions_snapshot"].get(str(booking["meter_id"]), []):
            raise ValueError("Contract-only booking already has a measured allocation")
        seen.add(ident)
    if snapshot.get("billing_policy_version", 1) >= 2:
        # Unallocated records are evidence, not proof of a separate obligation.
        # Preserve them for reconciliation; never silently delete or reassign.
        for line in result["lines"]:
            line.pop("_shared_default_months", None)
        result["unallocated_booking_ids"] = {
            direction: [str(b["id"]) for b in records if b["direction"] == direction]
            for direction in sorted({b["direction"] for b in records})
        }
        result["incomplete_measurement_history"] = True
        return result
    adjustments = {}
    inferred_shared = {}
    # Strip transient calculation metadata even if a different direction has the
    # orphan booking. It is not part of the per-meter financial result.
    for line in result["lines"]:
        for month, value in line.pop("_shared_default_months", {}).items():
            key = line["direction"], month
            if key in inferred_shared:
                raise ValueError("Duplicate shared monthly default")
            inferred_shared[key] = Decimal(value)
    for direction in sorted({b["direction"] for b in records}):
        bookings = [b for b in records if b["direction"] == direction]
        # Sum advances by original meter/month, with the same cent rounding
        # as ordinary recorded advances; no scheduled amount for missing meters.
        grouped = {}
        for b in bookings:
            if b["booking_type"] == "advance":
                key = str(b["meter_id"]), str(b["date"])[:7]
                grouped[key] = grouped.get(key, Decimal(0)) + money(b["amount"])
        advances = sum((money(value) for value in grouped.values()), Decimal(0))
        credits, payments, charges, corrections = calculate_booking_adjustments(bookings=bookings, direction=direction)
        fields = dict(advances=advances, payments=payments, credits=credits, charges=charges, corrections=corrections)
        balance = calculate_customer_balance(direction=direction, energy_amount=0, advances=advances,
            additional_payments=payments, credits=credits, extra_charges=charges, corrections=corrections)
        # A recorded advance on an unknown old scope could be the same
        # obligation as the shared contract default in that month. Do not count
        # that inferred default in addition to the actual advance in the contract
        # subtotal. Preserve separately allocated schedules and all independent
        # meter defaults; never change their sensor/card results. The excluded
        # possible overlap remains visible and the subtotal is provisional.
        excluded = sum((inferred_shared.get((direction, month), Decimal(0)) for month in {key[1] for key in grouped}), Decimal(0))
        measured_balance = Decimal(result["balances"][direction])
        adjustments[direction] = {**{k: str(money(v)) for k, v in fields.items()},
                                  "balance": str(balance), "booking_ids": [str(b["id"]) for b in bookings],
                                  "advance_scope_unverified": bool(grouped),
                                  "excluded_shared_defaults": str(money(excluded)),
                                  "measured_balance": str(money(measured_balance))}
        signed_overlap = -excluded if direction == "consumption" else excluded
        result["balances"][direction] = str(money(measured_balance + balance + signed_overlap))
    result["contract_only_adjustments"] = adjustments
    result["incomplete_measurement_history"] = True
    return result


def freeze_physical_base_charges(snapshot, result):
    """Itemize the already-calculated tariff fee by physical installation.

    At an exchange the replacement owns the exchange calendar day. The
    differences of cumulative rounded fees conserve each frozen tariff amount,
    including a split archive's residual cent. Nothing is rounded twice.
    Old archive policies deliberately retain their original rendering.
    """
    if snapshot.get("billing_policy_version", 1) < 2:
        return result
    meters = {str(m["id"]): m for m in snapshot["meters_snapshot"]}
    for line in result["lines"]:
        direction = line["direction"]
        # Do not change the shape of older zero-fee feed-in archives.
        if direction == "feed_in" and not Decimal(line["base_amount"]):
            continue
        meter = meters[str(line["meter_id"])]
        physical = line.get("physical_readings") or [{
            "segment_id": str(meter["id"]), "meter_number": meter.get("meter_number", ""),
            "start": snapshot["period_start"], "end": snapshot["period_end"]}]
        items = []
        for part in line["intervals"]:
            first = date.fromisoformat(part["start"])
            stop = date.fromisoformat(part["end"]) + timedelta(days=1)
            total = Decimal(part["base_amount"])
            if not total:
                continue
            tariff = tariff_intervals(snapshot["contract_snapshot"], snapshot["tariffs_snapshot"], first, stop-timedelta(days=1))[0][2]
            annual = annual_directional_base(tariff, direction)
            cursor = first
            already = Decimal(0)
            for i, segment in enumerate(physical):
                left = max(first, date.fromisoformat(segment["start"]))
                right = min(stop, date.fromisoformat(segment["end"]) + timedelta(days=1))
                if i+1 < len(physical):
                    right = min(right, date.fromisoformat(physical[i+1]["start"]))
                if right <= left:
                    continue
                if left != cursor:
                    raise ValueError("Incomplete physical base charge coverage")
                partial = directional_base_charge(tariff, direction, first, right, accounting_cutoff(snapshot))
                cumulative = total if right == stop else (min(total, partial) if direction == "consumption" else max(total, partial))
                items.append({"segment_id": segment["segment_id"], "meter_number": segment.get("meter_number", ""),
                              "start": left.isoformat(), "end": (right-timedelta(days=1)).isoformat(),
                              "base_amount": str(cumulative-already), "vat_rate": part["vat_rate"],
                              "annual_base_gross": str(annual), "tariff_start": part["start"]})
                already = cumulative
                cursor = right
            if cursor != stop or already != total:
                raise ValueError("Incomplete physical base charge coverage")
        if sum((Decimal(item["base_amount"]) for item in items), Decimal(0)) != Decimal(line["base_amount"]):
            raise ValueError("Physical base charge total mismatch")
        line["physical_base_charges"] = items
    return result


def calculate_settlement(snapshot, readings, *, charge_base=True, _epochs=None, energy_only=False):
    """Freeze rounded line items from verified period and tariff boundary readings.

    Each reading row contains one reference reading followed by one closing
    reading per tariff interval. Physical exchanges close at the recorded old
    end reading and resume at the new start reading.
    """
    from .register_epochs import PROOF as epoch_proof, EpochPlan
    epochs = _epochs if _epochs is not None else (EpochPlan(snapshot) if epoch_proof in snapshot else None)
    if "assignment_windows_snapshot" in snapshot:
        result = _calculate_windowed_settlement(snapshot, readings, charge_base=charge_base, epochs=epochs, energy_only=energy_only)
        if not energy_only:
            result = freeze_physical_base_charges(snapshot, _include_contract_only_bookings(snapshot, result))
        if epochs is not None and _epochs is None:
            epochs.finish()
        return result
    contract = snapshot["contract_snapshot"]
    start = date.fromisoformat(snapshot["period_start"])
    end = date.fromisoformat(snapshot["period_end"])
    intervals = tariff_intervals(contract, snapshot["tariffs_snapshot"], start, end)
    rows = settlement_reading_rows(snapshot)
    if not rows or len(rows) != len(readings):
        raise ValueError("One reading row per meter and direction is required")

    def money(value):
        return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    lines = []
    # Contract defaults apply once per direction; explicitly configured per-meter
    # schedules remain separate. Historical inactive meters never duplicate defaults.
    meters = {str(m["id"]): m for m in snapshot["meters_snapshot"]}
    owners = {} if energy_only else advance_owners(snapshot)
    for (meter_id, name, direction), row in zip(rows, readings, strict=True):
        values = [parse_reading(str(value).strip().replace(",", ".")) for value in row]
        if len(values) != len(intervals) + 1 or None in values:
            raise ValueError("Invalid boundary readings")
        segments = [item for item in snapshot["physical_meter_periods_snapshot"]
                    if str(item["meter_id"]) == meter_id and item["direction"] == direction]
        parts = []
        # Present physical rows from the same boundary arithmetic as the tariff
        # calculation. Coalesce consecutive slices of one physical meter across
        # tariff boundaries, but never across a physical exchange.
        physical_readings = []
        physical_tariff_slices = []
        exchanges = sorted((item for item in segments if item.get("removed_at")
                            and start.isoformat() <= item["removed_at"][:10] <= end.isoformat()),
                           key=lambda item: item["removed_at"])
        if len({item["removed_at"] for item in exchanges}) != len(exchanges):
            raise ValueError("Ambiguous physical meter exchange")
        active = exchanges[0] if exchanges else None
        # A split child may lie entirely inside a former physical installation.
        # Its copied source history still proves that installation's identity.
        if not exchanges and (snapshot.get('split_boundary_snapshot') or snapshot.get('physical_window_policy_version') == 1) and segments:
            active = _covering_physical_segment(segments, start.isoformat(), end.isoformat())
        record_physical = active is not None
        if active is None and epochs is not None and epochs.has_line(meter_id, direction):
            # An existing ordinary archive need not have rendered a physical
            # breakdown, but an epoch still requires a unique register.
            active = _covering_physical_segment(segments, start.isoformat(), end.isoformat())

        def span_delta(segment, opening, closing, first_day, last_day):
            if epochs is not None:
                return epochs.delta(segment, opening, closing, first_day, last_day)
            if closing < opening:
                raise ValueError("Decreasing meter reading")
            return closing - opening

        def physical_slice(segment, opening, closing, first_day, last_day, energy, replaced=False, *, physical_readings=physical_readings, record_physical=record_physical):
            if not record_physical:
                return
            if segment is None:
                raise ValueError("Missing physical meter segment")
            identity = str(segment.get("id") or ("installed:" + str(segment["installed_at"]) if segment.get("installed_at") else "removed:" + str(segment.get("removed_at"))))
            physical_tariff_slices.append({"segment_id": identity, "meter_number": segment.get("physical_meter_number") or "",
                "start": first_day, "end": last_day, "opening": str(opening), "closing": str(closing),
                "energy_kwh": str(energy)})
            if physical_readings and physical_readings[-1]["segment_id"] == identity:
                row = physical_readings[-1]
                if Decimal(row["closing"]) != opening:
                    raise ValueError("Inconsistent physical boundary readings")
                row.update(closing=str(closing), end=last_day, replaced=replaced,
                           energy_kwh=str(Decimal(row["energy_kwh"]) + energy))
            else:
                physical_readings.append({"segment_id": identity, "meter_number": segment.get("physical_meter_number") or "",
                    "start": first_day, "end": last_day, "opening": str(opening), "closing": str(closing),
                    "energy_kwh": str(energy), "replaced": replaced})

        for (day, next_day, tariff), baseline, closing in zip(intervals, values[:-1], values[1:], strict=True):
            slice_index = len(physical_tariff_slices)
            changes = [item for item in exchanges if day.isoformat() <= item["removed_at"][:10] < next_day.isoformat()]
            delta, opening = Decimal(0), baseline
            slice_start = day.isoformat()
            for old in changes:
                candidates = [item for item in segments if item.get("installed_at") == old["removed_at"]]
                replacement = candidates[0] if len(candidates) == 1 else None
                old_end = parse_reading(old.get("end_reading"))
                new_start = parse_reading(replacement.get("start_reading")) if replacement else None
                if old_end is None or new_start is None or (epochs is None and old_end < opening):
                    raise ValueError("Incomplete or decreasing meter exchange")
                if active is not old:
                    raise ValueError("Discontinuous physical meter history")
                energy = span_delta(old, opening, old_end, slice_start, old["removed_at"][:10])
                physical_slice(old, opening, old_end, slice_start, old["removed_at"][:10], energy, True)
                delta += energy
                active = replacement
                slice_start = old["removed_at"][:10]
                opening = new_start
            slice_end = (next_day - timedelta(days=1)).isoformat()
            energy = span_delta(active, opening, closing, slice_start, slice_end)
            physical_slice(active, opening, closing, slice_start, slice_end, energy)
            delta += energy
            if energy_only:
                if delta < 0:
                    raise ValueError("Decreasing meter reading")
                parts.append({"start": day.isoformat(), "end": slice_end,
                              "opening": str(baseline), "closing": str(closing), "energy_kwh": str(delta)})
                continue
            price_key = "purchase_price_net" if direction == "consumption" else "feed_in_price_net"
            vat = tariff.get("vat_rate", 19)
            if tariff.get(price_key) in (None, ""):
                raise MissingBillingData("energy_price" if direction == "consumption" else "feed_in_price")
            price = gross_decimal_from_net(tariff.get(price_key), vat)
            base = gross_decimal_from_net(tariff.get("base_price_net", 0), vat)
            if delta < 0 or price is None or base is None:
                raise ValueError("Invalid tariff or decreasing meter reading")
            # Allocate each rounded tariff amount to its verified physical slices.
            # Cumulative rounding conserves the original logical-line total.
            cumulative = Decimal(0)
            allocated = Decimal(0)
            for physical in physical_tariff_slices[slice_index:]:
                cumulative += Decimal(physical["energy_kwh"])
                next_amount = money(cumulative * price / 100)
                physical.update(tariff_start=day.isoformat(), vat_rate=str(vat), gross_ct_kwh=str(price),
                                energy_amount=str(next_amount - allocated), base_amount="0.00")
                allocated = next_amount
            if record_physical and (cumulative != delta or allocated != money(delta * price / 100)):
                raise ValueError("Physical tariff allocation mismatch")
            parts.append({
                "start": day.isoformat(), "end": (next_day - timedelta(days=1)).isoformat(),
                "opening": str(baseline), "closing": str(closing), "energy_kwh": str(delta),
                "vat_rate": str(vat), "gross_ct_kwh": str(price),
                "energy_amount": str(money(delta * price / 100)),
                "base_amount": "0.00",
            })
        if energy_only:
            lines.append({"meter_id": meter_id, "meter_name": name, "direction": direction,
                          "intervals": parts, "energy_kwh": str(sum(Decimal(part["energy_kwh"]) for part in parts)),
                          **({"physical_readings": physical_readings} if record_physical else {})})
            continue
        bookings = [item for item in snapshot["bookings_snapshot"]
                    if str(item["meter_id"]) == meter_id and item["direction"] == direction
                    and item.get("status", "assigned") == "assigned"
                    and start.isoformat() <= str(item.get("date", ""))[:10] <= end.isoformat()
                    and (not item.get("contract_id") or not contract.get("id")
                         or str(item["contract_id"]) == str(contract["id"]))]
        credits, payments, charges, corrections = calculate_booking_adjustments(bookings=bookings, direction=direction)
        automatic = advance_is_owner(snapshot, meter_id, direction, owners[(direction, billing_scope_key(meters[meter_id]))][-1] == meter_id)
        shared_defaults = {} if snapshot.get("billing_policy_version", 1) < 2 and snapshot.get("contract_only_bookings_snapshot") and billing_scope_key(meters[meter_id]) == ("contract", "") else None
        frozen = next((row['amounts'] for row in snapshot.get('split_advance_amounts_snapshot', [])
                       if str(row['meter_id']) == meter_id and row['direction'] == direction), None)
        groups = (build_monthly_advance_groups(period_start=start, as_of=end, bookings=bookings, monthly_amounts=frozen)
                  if frozen is not None else effective_advance_groups(snapshot, meter_id, direction, start, end, bookings, automatic=automatic, replace_contract_default=True, default_months=shared_defaults))
        due_groups = effective_advance_groups(snapshot, meter_id, direction, start, end, [], automatic=automatic)
        advances = sum((Decimal(str(group["total"])) for group in groups), Decimal(0))
        lines.append({
            "meter_id": meter_id, "meter_name": name, "direction": direction,
            "intervals": parts, "energy_kwh": str(sum(Decimal(part["energy_kwh"]) for part in parts)),
            "energy_amount": str(sum(Decimal(part["energy_amount"]) for part in parts)),
            "advances": str(money(advances)), "payments": str(money(payments)),
            "advance_groups": groups,
            **({"_shared_default_months": shared_defaults} if shared_defaults else {}),
            "advances_due": str(money(sum((Decimal(str(group["total"])) for group in due_groups), Decimal(0)))),
            **({"physical_readings": physical_readings, "physical_tariff_slices": physical_tariff_slices} if record_physical else {}),
            "credits": str(money(credits)), "charges": str(money(charges)), "corrections": str(money(corrections)),
        })
    if epochs is not None and _epochs is None:
        epochs.finish()
    if energy_only:
        return {"lines": lines}
    # Each independent logical billing area gets its own base fee. A legacy
    # shared scope still receives exactly one fee across its participants.
    if charge_base:
        for line in lines:
            mid, direction = line["meter_id"], line["direction"]
            if snapshot.get("billing_policy_version", 1) < 2 and (direction != "consumption" or mid != owners[(direction, billing_scope_key(meters[mid]))][-1]):
                continue
            for part, (day, next_day, tariff) in zip(line["intervals"], intervals, strict=True):
                part["base_amount"] = str(directional_base_charge(tariff, direction, day, next_day, accounting_cutoff(snapshot)))
    for line in lines:
        line["base_amount"] = str(sum(Decimal(part["base_amount"]) for part in line["intervals"]))
        line["balance"] = str(calculate_customer_balance(
            direction=line["direction"], energy_amount=line["energy_amount"], base_amount=line["base_amount"],
            advances=line["advances"], additional_payments=line["payments"], credits=line["credits"],
            extra_charges=line["charges"], corrections=line["corrections"],
        ))
        add_compatibility_balance(line)
    totals = {
        direction: str(sum(Decimal(line["balance"]) for line in lines if line["direction"] == direction))
        for direction in {line["direction"] for line in lines}
    }
    return freeze_physical_base_charges(snapshot, _include_contract_only_bookings(snapshot, {"version": 1, "lines": lines, "balances": totals}))


def _live_dated_line(data, meter_id, direction, current, start, end, contract, as_of=None, *, energy_only=False):
    """Use exactly the historical source spans used by a manual report."""
    from .settlement import settlement_sources
    from .automatic_settlement import opening_reading
    meter = {**data, "id": str(meter_id), "measurement_directions": [direction]}
    other = "feed_in" if direction == "consumption" else "consumption"
    meter.pop(f"{other}_entity", None)
    meter.pop(f"{other}_contract_id", None)
    meter["dated_contract_assignments"] = {direction: data["dated_contract_assignments"][direction]}
    meter["contract_id"] = str(contract["id"])
    meter[f"{direction}_contract_id"] = str(contract["id"])
    physical = data.get("vm_physical_meter_periods", [])
    ledger = {key: ([] if energy_only else [r for r in data.get(key, []) if r.get("direction") == direction])
              for key in ("bookings", "monthly_advances", "advance_rates")}
    snapshot = settlement_sources(contract, {"meters": [meter], "physical_meter_periods": physical},
                                  ledger, "interim", start, end)
    snapshot.pop("contract_only_bookings_snapshot", None)
    if as_of is not None:
        snapshot.update(accounting_cutoff_fields(as_of))
    if not snapshot.get("assignment_windows_snapshot"):
        raise ValueError("No verified assignment in current period")
    rows = []
    for window, child in zip(snapshot["assignment_windows_snapshot"], assignment_window_snapshots(snapshot), strict=True):
        source = child["meters_snapshot"][0]
        a, b = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
        values = [window["opening"] if "opening" in window else opening_reading(child, source, direction)]
        history = {str(r.get("period_start")): r.get("value") for r in source.get(f"{direction}_baseline_history", [])}
        for boundary, _, _ in tariff_intervals(child["contract_snapshot"], child["tariffs_snapshot"], a, b)[1:]:
            value = history.get(boundary.isoformat())
            if parse_reading(value) is None:
                raise MissingBillingData("tariff_boundary_reading")
            values.append(value)
        if "closing" in window:
            values.append(window["closing"])
        elif not window.get("assignment_end") and b == end:
            values.append(current)
        else:
            raise ValueError("Missing historical closing reading")
        rows.append(values)
    schedule = data.get("vm_contract_advance_schedules", {}).get(direction, {})
    # The source collector already validated this meter's unlabelled records.
    # Other meters' unlabelled rates cannot be proved by this meter's timeline.
    for key in ("monthly_advances", "advance_rates"):
        if not energy_only and key in schedule:
            foreign = [r for r in schedule[key] if str(r.get("meter_id")) != str(meter_id)]
            if any(not r.get("contract_id") for r in foreign):
                raise ValueError("Unverified cross-meter advance schedule")
            snapshot[key + "_snapshot"].extend(foreign)
    snapshot["advance_meter_ids"] = {direction: schedule.get("meter_ids", [str(meter_id)])}
    snapshot["advance_owner"] = data.get("vm_advance_owners", {}).get(direction, True)
    snapshot["advance_bookings_snapshot"] = schedule.get("bookings", snapshot["bookings_snapshot"])
    if data.get("vm_live_epoch_context"):
        from .operational_epochs import attach_live_register_evidence
        attach_live_register_evidence(snapshot, data["vm_live_epoch_context"], as_of)
    return calculate_settlement(snapshot, rows, charge_base=data.get("vm_base_charge_owner", True), energy_only=energy_only)["lines"][0]


def live_settlement_line(data, meter_id, direction, current, start, end, as_of=None, *, energy_only=False):
    """Use the frozen-report engine for a live reading, never estimate missing boundaries.

    All values are cumulative kWh. A tariff change needs a documented reading
    at its boundary. Recorded physical exchanges use both segment readings.
    """
    contract = data.get("vm_direction_contracts", {}).get(direction) or data
    if not energy_only:
        from .payment_evidence import UNRESOLVED, affects_scope
        if affects_scope(data.get("vm_unresolved_payments", []), contract.get("id"), {direction}, start, end):
            raise ValueError(UNRESOLVED)
    if direction in data.get("vm_assignment_scope_errors", []):
        raise ValueError("Unverified contract assignment scope")
    scope = data.get("vm_assignment_scopes", {}).get(direction)
    if scope:
        if start.isoformat() != scope["snapshot"]["period_start"]:
            raise ValueError("Live period contradicts contract scope")
        return live_contract_lines(scope, direction, {str(meter_id): current}, end, meter_id=str(meter_id), as_of=as_of,
                                   epoch_context=data.get("vm_live_epoch_context"), energy_only=energy_only)[0]
    if contract.get("id"):
        from .settlement import validate_assignment_evidence
        validate_assignment_evidence({**data, "id": meter_id}, direction, str(contract["id"]), start, end,
                                     data.get("vm_physical_meter_periods", []))
    if data.get("dated_contract_assignments", {}).get(direction):
        return _live_dated_line(data, meter_id, direction, current, start, end, contract, as_of, energy_only=energy_only)
    tariffs = contract.get("tariffs", contract.get("prices", [])) or []
    intervals = tariff_intervals(contract, tariffs, start, end)
    if not intervals:
        raise ValueError("Invalid billing period")
    baseline = data.get(f"previous_{direction}_reading")
    if baseline is None:
        raise MissingBillingData("opening_reading")
    readings = [baseline]
    history = {str(item.get("period_start")): item.get("value")
               for item in data.get(f"{direction}_baseline_history", []) if item.get("period_start")}
    for boundary, _, _ in intervals[1:]:
        value = history.get(boundary.isoformat())
        if parse_reading(value) is None:
            raise MissingBillingData("tariff_boundary_reading")
        readings.append(value)
    readings.append(current)
    physical = [item for item in data.get("vm_physical_meter_periods", [])
                if str(item.get("meter_id")) == str(meter_id) and item.get("direction") == direction]
    exchanges = [item for item in physical if item.get("removed_at")]
    for change in data.get("meter_changes", []):
        day = str(change.get("date", ""))[:10]
        if not (start.isoformat() <= day <= end.isoformat() and change.get(f"{direction}_reading") is not None):
            continue
        matches = [item for item in exchanges if (item["removed_at"] == change["timestamp"] if change.get("timestamp") else item["removed_at"][:10] == day)]
        if len(matches) != 1 or parse_reading(matches[0].get("end_reading")) != parse_reading(change[f"{direction}_reading"]):
            raise ValueError("Missing or inconsistent physical meter history")
        if change.get(f"new_{direction}_start_reading") is not None:
            replacements = [item for item in physical if item.get("installed_at") == matches[0]["removed_at"]]
            if len(replacements) != 1 or parse_reading(replacements[0].get("start_reading")) != parse_reading(change[f"new_{direction}_start_reading"]):
                raise ValueError("Inconsistent replacement reading")
    schedule = data.get("vm_contract_advance_schedules", {}).get(direction, {})
    snapshot = {
        "contract_snapshot": contract, "tariffs_snapshot": tariffs,
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "billing_policy_version": 2,
        "meters_snapshot": [{"id": str(meter_id), "name": data.get("name", str(meter_id)), "meter_number": data.get("meter_number", "")}],
        "meter_directions_snapshot": {str(meter_id): [direction]},
        "physical_meter_periods_snapshot": physical,
        "bookings_snapshot": data.get("bookings", []),
        "monthly_advances_snapshot": schedule.get("monthly_advances", data.get("monthly_advances", [])),
        "advance_rates_snapshot": schedule.get("advance_rates", data.get("advance_rates", [])),
        "advance_meter_ids": {direction: schedule.get("meter_ids", [str(meter_id)])},
        "advance_bookings_snapshot": schedule.get("bookings", data.get("bookings", [])),
        "advance_owner": data.get("vm_advance_owners", {}).get(direction, True),
    }
    if as_of is not None:
        snapshot.update(accounting_cutoff_fields(as_of))
    if data.get("vm_live_epoch_context"):
        from .operational_epochs import attach_live_register_evidence
        attach_live_register_evidence(snapshot, data["vm_live_epoch_context"], as_of)
    return calculate_settlement(snapshot, [readings], charge_base=data.get("vm_base_charge_owner", True), energy_only=energy_only)["lines"][0]


def settlement_report_lines(snapshot, german):
    """Format the stored results in the requested display language."""
    def label(de, en):
        return de if german else en

    def day(value):
        return date.fromisoformat(value).strftime("%d.%m.%Y") if german else value

    def amount(value):
        return str(value).replace(".", ",") if german else str(value)

    if snapshot.get("settlement_type") == "historical":
        from .historical_statement import display_rows, status_text
        return [label("Historische Abrechnung", "Historical statement"), snapshot["contract_name"],
                f'{day(snapshot["period_start"])} – {day(snapshot["period_end"])}', status_text(snapshot,german),
                *[f"{name}: {value}" for name,value in display_rows(snapshot,german)]]
    annual = snapshot["settlement_type"] == "annual"
    title = label("Jahresabrechnung", "Annual settlement") if annual else label("Zwischenabrechnung", "Interim settlement")
    from .settlement_lifecycle import status_label
    state = status_label(snapshot, german)
    if state:
        title += ' – ' + state
    result = [title, snapshot["contract_name"],
              f'{day(snapshot["period_start"])} – {day(snapshot["period_end"])}',
              *([snapshot["settlement_number"]] if snapshot.get("settlement_number") else []), ""]
    if snapshot.get('replaces_settlement_number'):
        result.append(f'{label("Ursprüngliche Abrechnung", "Original settlement")}: {snapshot["replaces_settlement_number"]}')
    from .register_epochs import evidence_lines
    result.extend(evidence_lines(snapshot, german))
    for line in snapshot["result_snapshot"]["lines"]:
        direction = label("Verbrauch", "Consumption") if line["direction"] == "consumption" else label("Einspeisung", "Feed-in")
        result.append(f'{line["meter_name"]} – {direction}')
        for physical in line.get("physical_readings", []):
            result.append(f'{label("Zählernummer", "Meter number")}: {physical["meter_number"] or "–"}  {day(physical["start"])} – {day(physical["end"])}')
            result.append(f'  {amount(physical["opening"])} → {amount(physical["closing"])} kWh')
        for part in line["intervals"]:
            result.append(f'{day(part["start"])} – {day(part["end"])}   {amount(part["energy_kwh"])} kWh')
            result.append(f'  {amount(part["opening"])} → {amount(part["closing"])} kWh')
            result.append(f'  {amount(part["gross_ct_kwh"])} ct/kWh   {label("MwSt.", "VAT")} {amount(part["vat_rate"])} %')
            for field, de, en in (('split_energy_amount_rounding','Rundung Arbeitspreis','Energy rounding'),('split_base_amount_rounding','Rundung Grundpreis','Base charge rounding')):
                if part.get(field):
                    result.append(f'  {label(de,en)}: {amount(part[field])} EUR')
        for key, de, en in (
            ("energy_amount", "Energiebetrag brutto", "Gross energy amount"),
            ("base_amount", "Grundpreis brutto", "Gross base charge"),
            ("advances", "Abschläge", "Advances"),
            ("payments", "Sonderzahlungen", "Additional payments"),
            ("credits", "Gutschriften", "Credits"), ("charges", "Zusatzkosten", "Additional charges"),
            ("corrections", "Korrekturen", "Corrections"), ("balance", "Kontostand", "Customer balance"),
        ):
            groups = line.get("advance_groups", []) if key == "advances" else []
            if groups and sum(Decimal(str(group["total"])) for group in groups) == Decimal(line[key]):
                title = label("Geleistete Abschläge", "Paid advances") if line["direction"] == "consumption" else label("Erhaltene Abschläge", "Received advances")
                for group in groups:
                    period = settlement_month_label(group["from_month"], german)
                    if group["from_month"] != group["to_month"]:
                        period += " – " + settlement_month_label(group["to_month"], german)
                    detail = f' ({group["count"]} × {amount(group["monthly_amount"])} EUR)' if group["count"] > 1 else ""
                    result.append(f'  {title}: {period}{detail}: {amount(group["total"])} EUR')
            else:
                result.append(f'  {label(de, en)}: {amount(line[key])} EUR')
        if "balance_with_plan" in line and Decimal(line["advances_with_plan"]) != Decimal(line["advances"]):
            result.append(f'  {label("Abschläge inkl. Plan (nicht vollständig bestätigt)", "Advances including plan (not fully confirmed)")}: {amount(line["advances_with_plan"])} EUR')
            result.append(f'  {label("Saldo bei planmäßiger Zahlung", "Balance assuming scheduled payments")}: {amount(line["balance_with_plan"])} EUR')
        result.append("")
    for direction, adjustment in snapshot["result_snapshot"].get("contract_only_adjustments", {}).items():
        result.append(label("Historische Vertragsbuchungen ohne Zählerzuordnung", "Historical contract bookings without meter allocation"))
        result.append(label("Verbrauch", "Consumption") if direction == "consumption" else label("Einspeisung", "Feed-in"))
        for booking in snapshot.get("contract_only_bookings_snapshot", []):
            if booking.get("direction") != direction:
                continue
            kind = {"advance": label("Abschlag", "Advance"), "payment": label("Sonderzahlung", "Additional payment"),
                    "credit": label("Gutschrift", "Credit"), "extra_charge": label("Zusatzkosten", "Other charge"),
                    "correction": label("Korrektur", "Correction")}[booking["booking_type"]]
            result.append(f'  {day(str(booking["date"])[:10])} · {kind}: {amount(booking["amount"])} EUR · {booking["id"]}')
        result.append(label("Vorläufig: Zählerhistorie unvollständig; keine Zählerstände ergänzt.", "Provisional: meter history incomplete; no readings invented."))
        if adjustment["advance_scope_unverified"]:
            result.append(label("Historische Abschlagszuordnung nicht überprüfbar.", "Historical advance allocation cannot be verified."))
        if Decimal(adjustment.get("excluded_shared_defaults", 0)):
            result.append(f'{label("Möglicherweise bereits enthaltene gemeinsame Standardabschläge nicht zusätzlich angesetzt", "Possibly overlapping shared default advances not counted again")}: {amount(adjustment["excluded_shared_defaults"])} EUR')
        result.append(f'{label("Saldo dieser Buchungen", "Balance of these bookings")}: {amount(adjustment["balance"])} EUR')
    for direction, ids in snapshot["result_snapshot"].get("unallocated_booking_ids", {}).items():
        result.append(label("Historische Buchungen ohne eindeutige Zuordnung (nicht im Saldo enthalten)", "Historical bookings without verified allocation (excluded from balance)"))
        for booking in snapshot.get("contract_only_bookings_snapshot", []):
            if str(booking.get("id")) in ids:
                result.append(f'  {day(str(booking["date"])[:10])}: {amount(booking["amount"])} EUR · {booking["id"]}')
    for direction, de, en in (("consumption", "Saldo Verbrauch", "Consumption balance"),
                              ("feed_in", "Saldo Einspeisung", "Feed-in balance")):
        if direction in snapshot["result_snapshot"]["balances"]:
            result.append(f'{label(de, en)}{label(" (vorläufig)", " (provisional)") if direction in snapshot["result_snapshot"].get("contract_only_adjustments", {}) or direction in snapshot["result_snapshot"].get("unallocated_booking_ids", {}) else ""}: {amount(snapshot["result_snapshot"]["balances"][direction])} EUR')
    return result


def settlement_pdf(lines):
    """Render a paginated PDF with standard PDF fonts and WinAnsi encoding."""
    rows = [part for line in lines for part in (wrap(line, 76, break_on_hyphens=False) or [""])]
    page_streams = []
    for index in range(0, len(rows), 49):
        commands = [b"BT /F1 11 Tf 14 TL 44 795 Td"]
        for line in rows[index:index + 49]:
            encoded = line.replace("→", "->").encode("cp1252", errors="replace")
            commands.append(b"<" + encoded.hex().encode("ascii") + b"> Tj T*")
        page_streams.append(b"\n".join(commands + [b"ET"]))
    return write_settlement_pdf(page_streams)


def write_settlement_pdf(page_streams):
    """Serialize A4 page streams with the settlement's two standard fonts."""
    fonts = [
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding >>".encode()
        for font in ("Helvetica", "Helvetica-Bold")
    ]
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", *fonts]
    pages = []
    for payload in page_streams:
        page_id = len(objects) + 1
        pages.append(f"{page_id} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page_id + 1} 0 R >>".encode())
        objects.append(f"<< /Length {len(payload)} >>\nstream\n".encode() + payload + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(pages)}] >>".encode()
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        result.extend(f"{offset:010d} 00000 n \n".encode())
    result.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(result)


def settlement_month_label(value, german):
    """Localized calendar month without relying on process-wide locale."""
    months = (("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember") if german else
              ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"))
    month = date.fromisoformat(str(value)[:7] + "-01")
    return f"{months[month.month - 1]} {month.year}"


def live_contract_lines(scope, direction, current_readings, end, *, meter_id=None, as_of=None, epoch_context=None, energy_only=False):
    """Calculate every participant from the shared report snapshot at today's cutoff.

    Closed assignments use their confirmed boundary, never the active source
    of the successor contract. No separate cost formula is introduced.
    """
    from .automatic_settlement import opening_reading
    from copy import deepcopy
    source = scope["snapshot"]
    cutoff = end.isoformat()
    if not source["period_start"] <= cutoff <= source["period_end"]:
        raise ValueError("Forecast cutoff outside contract")
    snapshot = deepcopy(source)
    snapshot["period_end"] = cutoff
    if as_of is not None:
        snapshot.update(accounting_cutoff_fields(as_of))
    targets = set(scope["meter_ids"]) if meter_id is None else {str(meter_id)}
    if not targets <= set(scope["meter_ids"]):
        raise ValueError("Unknown participant")
    snapshot["meters_snapshot"] = [m for m in snapshot["meters_snapshot"] if str(m["id"]) in targets]
    snapshot["meter_directions_snapshot"] = {mid: [direction] for mid in scope["meter_ids"] if mid in targets}
    snapshot["advance_meter_ids"] = {direction: scope["meter_ids"]}
    if meter_id is not None:
        snapshot["advance_owner"] = str(meter_id) == scope["owner"]
    windows = []
    for window in snapshot.get("assignment_windows_snapshot", []):
        if window["direction"] != direction or window["meter_id"] not in targets or window["start"] > cutoff:
            continue
        if window["end"] > cutoff:
            window["end"] = cutoff
            window.pop("closing", None)
        windows.append(window)
    if not windows:
        raise ValueError("No contract assignment windows")
    # A full period cannot legitimately include a future assignment: switches
    # are only confirmed on or after their effective date.
    if {w["meter_id"] for w in windows} != targets:
        raise ValueError("Participant not assigned at forecast cutoff")
    snapshot["assignment_windows_snapshot"] = windows
    # Preserve the complete directional payment evidence when rendering one
    # participant. A recorded advance on another participant replaces the
    # shared default, not just when that participant is also rendered.
    snapshot["advance_bookings_snapshot"] = [] if energy_only else [r for r in source["bookings_snapshot"]
        if r.get("direction") == direction and str(r.get("date", ""))[:10] <= cutoff]
    snapshot["bookings_snapshot"] = [r for r in snapshot["advance_bookings_snapshot"]
                                     if str(r.get("meter_id")) in targets]
    rows = []
    for window, child in zip(windows, assignment_window_snapshots(snapshot), strict=True):
        meter = child["meters_snapshot"][0]
        a, b = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
        values = [window["opening"] if "opening" in window else opening_reading(child, meter, direction)]
        history = {str(r.get("period_start")): r.get("value") for r in meter.get(f"{direction}_baseline_history", [])}
        for boundary, _, _ in tariff_intervals(child["contract_snapshot"], child["tariffs_snapshot"], a, b)[1:]:
            reading = history.get(boundary.isoformat())
            if parse_reading(reading) is None:
                raise MissingBillingData("tariff_boundary_reading")
            values.append(reading)
        if "closing" in window:
            values.append(window["closing"])
        elif not window.get("assignment_end") and b == end:
            reading = current_readings.get(window["meter_id"])
            if parse_reading(reading) is None:
                raise ValueError("Missing active participant reading")
            values.append(reading)
        else:
            raise ValueError("Missing historical closing reading")
        rows.append(values)
    if epoch_context:
        from .operational_epochs import attach_live_register_evidence
        attach_live_register_evidence(snapshot, epoch_context, as_of)
    return calculate_settlement(snapshot, rows, charge_base=source.get("billing_policy_version", 1) >= 2 or meter_id is None or str(meter_id) == scope["owner"], energy_only=energy_only)["lines"]

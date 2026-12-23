"""Contract periods and versioned, contract-scoped settlement source archives."""
from calendar import monthrange
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from .accounting_ownership import active_meter, owner_rank, billing_scope_key


# The only absolute upper bound is the representable Gregorian calendar,
# not an assumed maximum contract length of one hundred years.
MAX_BILLING_PERIOD_MONTHS = (date.max.year - date.min.year) * 12 + 11


def billing_duration_months(value):
    """Parse an exact positive integer duration without arbitrary year limits."""
    try:
        months = Decimal(str(value))
        if (isinstance(value, bool) or not months.is_finite() or months != months.to_integral_value()
                or not 1 <= months <= MAX_BILLING_PERIOD_MONTHS):
            raise ValueError("Invalid billing duration")
        return int(months)
    except (InvalidOperation, TypeError, ArithmeticError) as err:
        raise ValueError("Invalid billing duration") from err


def billing_boundary(anchor, months, index=1):
    """Return the anchored calendar boundary (no iterative month drift)."""
    year, month = divmod(anchor.year * 12 + anchor.month - 1 + index * months, 12)
    if not date.min.year <= year <= date.max.year:
        raise ValueError("Billing boundary outside representable calendar")
    month += 1
    return date(year, month, min(anchor.day, monthrange(year, month)[1]))


def months_in_explicit_period(start, end):
    """Display the inclusive date-defined interval in anchored months.

    A started final month counts as one. This is informational only: it never
    replaces the recurring period duration or the exact settlement dates.
    """
    if start in (None, "") or end in (None, ""):
        return None
    first, last = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    if last < first:
        raise ValueError("Billing end precedes billing start")
    months = (last.year - first.year) * 12 + last.month - first.month
    return months + int(last >= billing_boundary(first, months, 1))


def editable_billing_duration(values, previous=12):
    """Preserve the normal cycle when the draft has explicit start/end dates.

    Never trust the inactive duration field as a new schedule. Contract end
    constrains the exact final period in settlement_periods, not its cadence.
    """
    anchor = values.get("billing_period_start") or values.get("contract_start")
    fixed = months_in_explicit_period(anchor, values.get("contract_end"))
    if fixed is not None:
        return billing_duration_months(previous if previous not in (None, "") else 12)
    return billing_duration_months(values.get("billing_period_months", previous))


def validate_contract_dates(contract: dict) -> dict[str, str]:
    """Validate entered dates without rewriting legacy records or history."""
    dates, errors = {}, {}
    for key in ("contract_start", "contract_end", "billing_period_start"):
        raw = contract.get(key)
        if raw in (None, ""):
            continue
        try:
            dates[key] = date.fromisoformat(str(raw))
        except (ValueError, TypeError):
            errors[key] = {"contract_start": "invalid_contract_start", "contract_end": "invalid_contract_end", "billing_period_start": "invalid_billing_period"}[key]
    start, end, billing = (dates.get(key) for key in ("contract_start", "contract_end", "billing_period_start"))
    if start and end and end < start:
        errors["contract_end"] = "contract_end_before_start"
    if billing and ((start and billing < start) or (end and billing > end)):
        errors["billing_period_start"] = "billing_start_outside_contract"
    return errors


def settlement_periods(contract: dict, today: date) -> dict[str, tuple[date, date]]:
    """Return inclusive current and previous periods from the original anchor."""
    raw_start = (
        contract.get("billing_period_start") or contract.get("billing_start")
        or contract.get("contract_start")
    )
    anchor = date.fromisoformat(str(raw_start))
    contract_start = contract.get("contract_start")
    first_billable_day = max(anchor, date.fromisoformat(str(contract_start))) if contract_start else anchor
    raw_months = contract.get("billing_period_months")
    months = billing_duration_months(12 if raw_months in (None, "") else raw_months)
    expiry = date.fromisoformat(str(contract["contract_end"])[:10]) if contract.get("contract_end") else None
    if expiry and expiry < first_billable_day:
        raise ValueError("Contract ends before first billable day")
    if today < first_billable_day:
        return {}
    expired = expiry is not None and today > expiry
    if expired:
        today = expiry

    def boundary(index: int) -> date:
        return billing_boundary(anchor, months, index)

    elapsed_months = (today.year - anchor.year) * 12 + today.month - anchor.month
    index = elapsed_months // months
    if today < boundary(index):
        index -= 1
    current_start = boundary(index)
    try:
        current_end = boundary(index + 1) - timedelta(days=1)
    except ValueError:
        # An explicitly documented expiry can bound a period whose next
        # regular boundary lies beyond the representable calendar. Never
        # invent an expiry or silently shorten an open contract.
        if expiry is None or expiry == date.max:
            raise
        current_end = expiry
    periods = {"interim": (max(current_start, first_billable_day), current_end)}
    if expiry is not None:
        start, end = periods["interim"]
        periods["interim"] = (start, min(end, expiry))
    if expired:
        return {"annual": periods["interim"]}
    if index > 0 and current_start > first_billable_day:
        periods["annual"] = (max(boundary(index - 1), first_billable_day), current_start - timedelta(days=1))
    return periods


def pending_live_period(data, direction, today):
    """Return the new contractual period when its opening proof is still pending.

    Never reinterpret a previous-period reading as the new opening. The
    calendar can advance while immutable archive and baseline remain unchanged.
    Dated assignments already starting within the period are not delayed.
    """
    contract = data.get("vm_direction_contracts", {}).get(direction) or {}
    if not contract or not (contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")):
        return None
    period = settlement_periods(contract, today).get("interim")
    marker = (data.get(f"{direction}_baseline_period_start") or data.get("billing_period_start")
              or contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start"))
    if period and marker and date.fromisoformat(str(marker)[:10]) < period[0]:
        return period
    return None


def historical_settlement_periods(contract, today):
    """Enumerate all ended periods from the original anchor, including expiry.

    This is only a date selector; missing boundary readings remain errors.
    """
    ended = settlement_periods(contract, today).get("annual")
    result = []
    while ended:
        result.append(ended)
        # No record-count limit: each step strictly decreases the date,
        # bounded by the contract start and Python's calendar range.
        if ended[0] == date.min:
            break
        previous = settlement_periods(contract, ended[0] - timedelta(days=1)).get("interim")
        if not previous or previous[1] >= ended[0]:
            break
        ended = previous
    return result


TARIFF_FIELDS = ("vat_rate", "base_price_net", "purchase_price_net", "feed_in_price_net", "feed_in_base_price_net")


def update_tariff_history(previous: dict, current: dict) -> list:
    """Date the initial tariff at contract start and retain recorded tariff changes."""
    history = sorted(
        previous.get("tariffs", previous.get("prices", [])) or [],
        key=lambda item: item["effective_from"],
    )
    start = current.get("contract_start")
    if not start:
        return history

    previous_start = previous.get("contract_start") or start
    if history and history[-1]["effective_from"] > previous_start:
        # A recorded later tariff already has its own date. Correct its values
        # without creating another boundary or rewriting earlier rates.
        effective = history[-1]["effective_from"]
    else:
        effective = start
        history = [item for item in history if item["effective_from"] != previous_start]
    tariff = {"effective_from": effective, **{key: current[key] for key in TARIFF_FIELDS if key in current}}
    from .tariff_correction import BASIS_FLAGS
    basis={key:bool(current[flag]) for key,flag in BASIS_FLAGS.items() if key in current and flag in current}
    if basis:
        tariff["price_basis"]=basis
    return sorted(
        [item for item in history if item["effective_from"] != effective] + [tariff],
        key=lambda item: item["effective_from"],
    )


def apply_scheduled_tariff(contract: dict, on: date) -> dict:
    """Promote a due tariff and retain both effective prices for settlements."""
    from .pricing import effective_next_prices, normalize_next_period_tariff
    contract = normalize_next_period_tariff(contract)
    pending = contract.get("next_period_tariff")
    if not pending or pending["effective_from"] > on.isoformat():
        return contract
    history = list(contract.get("tariffs", contract.get("prices", [])) or [])
    previous_start = pending["previous_period_start"]
    if not any(item["effective_from"] <= previous_start for item in history):
        history.append({"effective_from": contract.get("contract_start") or previous_start,
                        **{key: contract[key] for key in TARIFF_FIELDS if key in contract}})
    effective = pending["effective_from"]
    current = effective_next_prices(contract)
    history = [item for item in history if item["effective_from"] != effective]
    history.append({"effective_from": effective, **current})
    updated = {**contract, **current, "tariffs": sorted(history, key=lambda item: item["effective_from"]),
               "scheduled_tariff_effective_from": effective}
    updated.pop("next_period_tariff")
    return updated


def declared_contract_directions(contract: dict) -> set[str]:
    """The modern primary/secondary types supersede the legacy type alias."""
    directions = {str(contract.get(key) or "").strip().casefold()
                  for key in ("primary_billing_type", "secondary_billing_type")}
    directions &= {"consumption", "feed_in"}
    if directions:
        return directions
    return {str(contract.get("contract_type") or "").strip().casefold()} & {"consumption", "feed_in"}


def contract_billing_directions(contract: dict) -> set[str]:
    """Infer old records from tariffs only when no explicit type is stored."""
    return declared_contract_directions(contract) or {
        direction for direction, key in (("consumption", "purchase_price_net"), ("feed_in", "feed_in_price_net"))
        if contract.get(key) not in (None, "")}


def assignment_link(meter: dict, direction: str):
    """Return the stored link, not an inferred historic assignment."""
    explicit = meter.get(f"{direction}_contract_id")
    if explicit:
        return str(explicit)
    if direction in meter.get("contract_reset_pending", []):
        return None
    if "deferred_direction_contracts" in meter and not meter.get(f"{direction}_entity"):
        return None
    legacy = meter.get("contract_id")
    return str(legacy) if legacy else None


def conflicting_assignment_ids(meter: dict) -> set[str]:
    """Detect stale generic IDs without disallowing legitimate split meters.

    The generic ID may identify a fallback direction, or mirror one of the
    explicitly assigned directions. If every measured direction has an explicit
    ID, a different generic ID is contradictory, not a third contract.
    """
    directions = set(meter.get("measurement_directions") or []) or {
        direction for direction in ("consumption", "feed_in")
        if meter.get(f"{direction}_entity") or meter.get(f"{direction}_contract_id")}
    generic = meter.get("contract_id")
    links = {str(meter[f"{d}_contract_id"]) for d in directions if meter.get(f"{d}_contract_id")}
    if generic and links and str(generic) not in links and all(meter.get(f"{d}_contract_id") for d in directions):
        return links | {str(generic)}
    return set()


def validate_assignment_evidence(meter: dict, direction: str, contract_id: str,
                                 start: date, end: date, physical_records=()):
    """Fail closed when known legacy evidence contradicts the present link.

    This is not a reconstruction of past assignments. Legacy reset records do
    not contain a dated boundary reading; never invent one from the current
    contract, meter baseline or a historic physical exchange.
    """
    if contract_id in conflicting_assignment_ids(meter):
        raise ValueError("Conflicting current contract assignment")
    current = assignment_link(meter, direction)
    from .assignment_history import assignment_windows, timeline, contract_at
    if timeline(meter, direction):
        if meter.get("contract_assignment_history"):
            raise ValueError("Mixed dated and undated assignment evidence")
        # Physical retirement snapshots identify the assignment at the time of
        # removal, not for the entire lifetime of that physical counter.
        assignment_windows(meter, direction, contract_id, start, end)
        for row in physical_records:
            if str(row.get("meter_id")) != str(meter.get("id")) or row.get("direction") != direction:
                continue
            removed = str(row.get("removed_at") or "")[:10]
            historical_id = assignment_link(row.get("meter_snapshot") or {}, direction)
            if historical_id and start.isoformat() <= removed <= end.isoformat():
                # Midnight removal closes the preceding contract only when
                # the paired exchange is explicitly proven by the timeline.
                day = date.fromisoformat(removed)
                if any(r.get("physical_exchange_id") and r["start"] == removed
                       and any(c.get("exchange_id") == r["physical_exchange_id"] and c.get("timestamp") == row.get("removed_at")
                               for c in meter.get("meter_changes", [])) for r in timeline(meter, direction)):
                    day -= timedelta(days=1)
                if (row.get("logical_retirement_id") and any(
                        e.get("id") == row["logical_retirement_id"] and e.get("mode") == "logical_topology"
                        and e.get("role") == "predecessor" and e.get("effective") == removed
                        for e in meter.get("assignment_events", []))):
                    day -= timedelta(days=1)
                if contract_at(meter, direction, day) != historical_id:
                    raise ValueError("Physical snapshot contradicts dated assignment")
        return
    historical = {assignment_link(row, direction) for row in meter.get("contract_assignment_history", [])
                  if isinstance(row, dict)} - {None, current}
    if historical and (contract_id in historical or contract_id == current):
        raise ValueError("Undated historical contract assignment")
    # A retired physical segment can carry an exact snapshot of its old
    # assignment. It proves an inconsistency, not the date of a contract switch.
    first, last = start.isoformat(), end.isoformat()
    for row in physical_records:
        if str(row.get("meter_id")) != str(meter.get("id")) or row.get("direction") != direction:
            continue
        installed = str(row.get("installed_at") or "")[:10]
        removed = str(row.get("removed_at") or "")[:10]
        if (installed and installed != "unknown" and installed > last) or (removed and removed < first):
            continue
        old_meter = row.get("meter_snapshot") or {}
        historical_id = row.get("contract_id") or assignment_link(old_meter, direction)
        if historical_id and str(historical_id) != current and contract_id in (str(historical_id), current):
            raise ValueError("Historical physical meter contract assignment differs")


def resolve_direction_contract(meter: dict, contracts: dict, direction: str) -> dict:
    """Resolve one measured billing direction; never fall back from an invalid explicit ID."""
    measured = set(meter.get("measurement_directions") or [])
    if measured and direction not in measured:
        return {}
    if "deferred_direction_contracts" in meter and not meter.get(f"{direction}_entity"):
        return {}
    linked = assignment_link(meter, direction)
    if not linked or linked in conflicting_assignment_ids(meter):
        return {}
    from .assignment_history import timeline
    try:
        rows = timeline(meter, direction)
        if rows and (rows[-1]["contract_id"] != str(linked) or meter.get("contract_assignment_history")):
            return {}
    except (ValueError, TypeError, KeyError):
        return {}
    contract = contracts.get(str(linked), {})
    supported = contract_billing_directions(contract)
    if supported and direction not in supported:
        return {}
    return contract


def historical_booking_meters(configured, data, physical_records, contract_id, start, end):
    """Recover only independently verifiable retired logical meter snapshots.

    Never attach a booking to a different meter or derive a date/reading from
    a payment. An ambiguous/missing historical snapshot remains a hard error.
    Configured meters are authoritative; this function never mutates the ledger.
    """
    from .assignment_history import retirement_complete, assignment_windows
    result = list(configured)
    known = {str(m.get("id")) for m in result}
    candidates = [*data.get("meters", []),
                  *(row.get("meter_snapshot") for row in physical_records),
                  *(m for archive in data.get("settlements", []) for m in archive.get("meters_snapshot", []))]
    needed = {(str(b.get("meter_id")), b.get("direction")) for b in data.get("bookings", [])
              if b.get("status", "assigned") == "assigned" and str(b.get("contract_id")) == contract_id
              and start.isoformat() <= str(b.get("date") or "")[:10] <= end.isoformat()
              and b.get("booking_type") in ("advance", "payment", "credit", "extra_charge", "correction")
              and str(b.get("meter_id")) not in known}
    for mid in sorted({mid for mid, _ in needed}):
        directions = {d for m, d in needed if m == mid}
        eligible = []
        for candidate in candidates:
            if not isinstance(candidate, dict) or str(candidate.get("id")) != mid or not retirement_complete(candidate):
                continue
            if not all(d in ("consumption", "feed_in") and assignment_windows(candidate, d, contract_id, start, end) for d in directions):
                continue
            if candidate not in eligible:
                eligible.append(candidate)
        if len(eligible) == 1:
            result.append(eligible[0])
    return result


def settlement_sources(contract: dict, options: dict, data: dict, kind: str,
                       start: date, end: date, *, allow_unresolved_for_runtime=False) -> dict:
    """Collect matching meter directions and durable records as of archive creation."""
    if end < start:
        raise ValueError("Invalid settlement period")
    for key, invalid in (("contract_start", lambda day: start < day),
                         ("contract_end", lambda day: end > day)):
        if contract.get(key) and invalid(date.fromisoformat(str(contract[key])[:10])):
            raise ValueError("Settlement period outside contract")
    contract = apply_scheduled_tariff(contract, end)
    contract_id = str(contract["id"])
    legacy_meter_ids = {str(value) for value in contract.get("meter_ids", [])}
    explicit_directions = declared_contract_directions(contract)
    contract_directions = contract_billing_directions(contract) or {"consumption"}
    active_sources = {}
    for meter in options.get("meters", []):
        if not active_meter(meter):
            continue
        for direction in ("consumption", "feed_in"):
            if meter.get(f"{direction}_entity"):
                source = meter[f"{direction}_entity"]
                active_sources[source] = active_sources.get(source, 0) + 1
    from .assignment_history import assignment_windows, timeline, contract_at, month_contract
    from .register_collision import merge_physical_rows
    physical_records = merge_physical_rows(data.get("physical_meter_periods", []),
                                           options.get("physical_meter_periods", []))
    meters = []
    meter_directions = {}
    selected_windows = []
    dated = set()
    configured = {}
    evidence_records = list(physical_records.values())
    for meter in historical_booking_meters(options.get("meters", []), data, evidence_records, contract_id, start, end):
        if not meter.get("id") or meter.get("exchange_prepared") or meter.get("meter_status") == "tausch_vorbereitet":
            continue
        meter_id = str(meter["id"])
        if meter_id in configured:
            raise ValueError("Duplicate logical meter in settlement")
        configured[meter_id] = meter
        legacy_id = meter.get("contract_id")
        if not legacy_id and meter_id in legacy_meter_ids:
            legacy_id = contract_id
        # Check historical evidence even for a meter no longer linked to
        # this contract. Omitting it can produce a plausible partial invoice.
        for direction in ("consumption", "feed_in"):
            if direction in contract_directions:
                validate_assignment_evidence(meter, direction, contract_id, start, end, evidence_records)
        directions = []
        measured = set(meter.get("measurement_directions") or []) or {
            direction for direction in ("consumption", "feed_in")
            if meter.get(f"{direction}_entity") or meter.get(f"{direction}_contract_id")}
        for direction in ("consumption", "feed_in"):
            windows = assignment_windows(meter, direction, contract_id, start, end)
            if windows is not None:
                dated.add((meter_id, direction))
                if windows:
                    if explicit_directions and direction not in explicit_directions:
                        raise ValueError("Contract does not support assigned billing direction")
                    if (active_meter(meter)
                            and active_sources.get(meter.get(f"{direction}_entity"), 0) > 1):
                        raise ValueError("Duplicate active measurement source in settlement")
                    directions.append(direction)
                    selected_windows.extend(windows)
                continue
            if measured and direction not in measured:
                continue
            # New combined meters may reserve a future direction without
            # commissioning it. Legacy snapshots retain their existing semantics.
            if "deferred_direction_contracts" in meter and not meter.get(f"{direction}_entity"):
                continue
            link = meter.get(f"{direction}_contract_id")
            if link:
                matches = str(link) == contract_id
            elif direction in meter.get("contract_reset_pending", []):
                matches = False
            else:
                matches = str(legacy_id) == contract_id and direction in contract_directions
            if matches:
                if explicit_directions and direction not in explicit_directions:
                    raise ValueError("Contract does not support assigned billing direction")
                if (active_meter(meter)
                        and active_sources.get(meter.get(f"{direction}_entity"), 0) > 1):
                    raise ValueError("Duplicate active measurement source in settlement")
                directions.append(direction)
                selected_windows.append({"meter_id": meter_id, "direction": direction,
                    "start": start.isoformat(), "end": end.isoformat(), "meter_snapshot": meter, "dated": False})
        if directions:
            if meter_id in meter_directions:
                raise ValueError("Duplicate logical meter in settlement")
            meters.append(meter)
            meter_directions[meter_id] = directions

    def belongs(record: dict) -> bool:
        mid, direction = str(record.get("meter_id")), record.get("direction")
        if direction not in meter_directions.get(mid, ()):
            return False
        linked = record.get("contract_id")
        if linked:
            return str(linked) == contract_id
        if (mid, direction) in dated:
            meter = configured[mid]
            if record.get("date"):
                linked = contract_at(meter, direction, date.fromisoformat(str(record["date"])[:10]))
            elif record.get("month"):
                linked = month_contract(meter, direction, str(record["month"])[:7])
            elif record.get("effective_from"):
                # An undated contract binding for a recurring rate cannot
                # cross a later contract change without explicit evidence.
                raise ValueError("Recurring advance rate without historic contract ID")
            else:
                raise ValueError("Missing historical booking assignment")
            return linked == contract_id
        return True

    def physical_belongs(record):
        mid, direction = str(record.get("meter_id")), record.get("direction")
        if (mid, direction) in dated:
            return direction in meter_directions.get(mid, ())
        return belongs(record)

    # Unassigned money may belong to any of the contract's directions. A
    # complete report cannot silently treat this cash movement as zero.
    from .payment_evidence import UNRESOLVED, affects_scope, unresolved_payments
    if not allow_unresolved_for_runtime and affects_scope(unresolved_payments(data), contract_id, contract_directions, start, end):
        raise ValueError(UNRESOLVED)
    start_text, end_text = start.isoformat(), end.isoformat()
    # Explicitly contracted bookings remain financial evidence even when their
    # historical logical meter is no longer available. A booking is not evidence
    # of a measurement window, an opening reading or a shared billing scope.
    # Permit a clearly marked interim report from the available sources, but
    # do not automatically close an annual period with missing meter history.
    # Preserve the original records/IDs, never reassign them to a live meter.
    contract_only = []
    seen_bookings = set()
    for booking in data.get("bookings", []):
        if (booking.get("status", "assigned") != "assigned"
                or str(booking.get("contract_id")) != contract_id
                or booking.get("booking_type") not in ("advance", "payment", "credit", "extra_charge", "correction")
                or not start_text <= str(booking.get("date") or "")[:10] <= end_text):
            continue
        booking_id = booking.get("id")
        if booking_id:
            if str(booking_id) in seen_bookings:
                raise ValueError(f"Duplicate booking ID in settlement: {booking_id}")
            seen_bookings.add(str(booking_id))
        if belongs(booking):
            continue
        direction = booking.get("direction")
        if (kind != "interim" or not booking_id or not booking.get("meter_id")
                or direction not in contract_directions
                or not any(direction in dirs for dirs in meter_directions.values())):
            raise ValueError(f"Historical contract assignment missing for booking {booking.get('id', 'unknown')} (meter={booking.get('meter_id')}, direction={direction}, date={booking.get('date')})")
        # Reject malformed financial records instead of interpreting them as zero.
        from .ledger import validate_booking_amount
        validate_booking_amount(booking_type=booking["booking_type"], amount=booking.get("amount"))
        date.fromisoformat(str(booking["date"])[:10])
        contract_only.append(dict(booking))
    selected_bookings = [item for item in data.get("bookings", [])
        if item.get("status", "assigned") == "assigned"
        and start_text <= str(item.get("date") or "")[:10] <= end_text and belongs(item)]
    ids = [str(item["id"]) for item in [*selected_bookings, *contract_only] if item.get("id")]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate booking ID in settlement")
    # Options are authoritative for exchanges just committed by the options flow.
    physical = {
        key: record for key, record in physical_records.items()
        if physical_belongs(record)
        and (str(record.get("installed_at") or "") in ("", "unknown")
             or str(record["installed_at"])[:10] <= end_text)
        and (not record.get("removed_at") or str(record["removed_at"])[:10] >= start_text)
    }
    snapshot = {
        "contract_id": contract_id,
        "contract_name": contract.get("name", ""),
        "settlement_type": kind,
        "period_start": start_text,
        "period_end": end_text,
        "contract_snapshot": contract,
        "meters_snapshot": meters,
        "meter_directions_snapshot": meter_directions,
        "bookings_snapshot": selected_bookings,
        **({"contract_only_bookings_snapshot": contract_only} if contract_only else {}),
        "monthly_advances_snapshot": [
            item for item in data.get("monthly_advances", [])
            if start_text[:7] <= str(item.get("month") or "") <= end_text[:7] and belongs(item)
        ],
        "advance_rates_snapshot": [
            item for item in data.get("advance_rates", [])
            if str(item.get("effective_from") or "")[:7] <= end_text[:7] and belongs(item)
        ],
        "physical_meter_periods_snapshot": list(physical.values()),
        "tariffs_snapshot": contract.get("tariffs", contract.get("prices", [])),
        "source_snapshot_version": 3 if any(window["dated"] for window in selected_windows) else 2,
        "billing_policy_version": 2,
        "financial_display_version": 2,
        "pdf_layout_version": 7,
        **({"assignment_windows_snapshot": selected_windows, "physical_window_policy_version": 1} if any(window["dated"] for window in selected_windows) else {}),
    }
    # Versioned due-date policy applies only to newly collected evidence for
    # a confirmed corrected register; old archived calculations are unchanged.
    corrected = sorted({(str(m['id']),d) for m in meters for d in meter_directions[str(m['id'])]
                        if (str(m['id']),d) in dated and any(e.get('mode')=='coordinated_history' and e.get('command',{}).get('direction')==d
                                                                          for e in m.get('assignment_events',[]))})
    if corrected:
        snapshot['coordinated_dated_policy_version'] = [list(pair) for pair in corrected]
    from .temporal_advances import KEY as temporal_key, scopes
    temporal = scopes(snapshot)
    if temporal:
        snapshot[temporal_key] = temporal
    # Detach every nested source before preview, correction or persistence.
    return deepcopy(snapshot)


def has_dated_contract_assignment(meters, contract_id, direction):
    """Whether the contract has dated evidence in this measured direction."""
    from .assignment_history import KEY, timeline
    linked = str(contract_id)
    return any(any(r["contract_id"] == linked for r in timeline(m, direction))
               for m in meters if m.get(KEY, {}).get(direction))


def contract_assignment_scope(contract, options, ledger, direction, start, end, *, scope_key=None):
    """Use the same participant set and plan records as the PDF calculation.

    This is needed when a contract has dated assignments, including meters
    that have since left. Ordinary legacy contracts retain their old runtime
    path. The returned snapshot is a read-only runtime copy, never persisted.
    """
    linked = str(contract.get("id"))
    if not has_dated_contract_assignment(options.get("meters", []), linked, direction):
        return None
    snapshot = settlement_sources(contract, options, ledger, "interim", start, end, allow_unresolved_for_runtime=True)
    if not snapshot.get("assignment_windows_snapshot"):
        return None
    # Contract-only historical payments must not be assigned to any live meter.
    snapshot.pop("contract_only_bookings_snapshot", None)
    if scope_key is not None:
        ids_in_scope = {str(m["id"]) for m in snapshot["meters_snapshot"] if billing_scope_key(m) == scope_key}
        snapshot["meters_snapshot"] = [m for m in snapshot["meters_snapshot"] if str(m["id"]) in ids_in_scope]
        snapshot["meter_directions_snapshot"] = {mid: directions for mid, directions in snapshot["meter_directions_snapshot"].items() if mid in ids_in_scope}
        for name in ("assignment_windows_snapshot", "bookings_snapshot", "monthly_advances_snapshot", "advance_rates_snapshot", "physical_meter_periods_snapshot"):
            snapshot[name] = [r for r in snapshot[name] if str(r.get("meter_id")) in ids_in_scope]
        from .temporal_advances import KEY as temporal_key, relevant
        if temporal_key in snapshot:
            snapshot[temporal_key] = relevant(snapshot[temporal_key],ids_in_scope)
            if not snapshot[temporal_key]:
                snapshot.pop(temporal_key)
    ids = sorted(mid for mid, directions in snapshot["meter_directions_snapshot"].items() if direction in directions)
    active_meters = [m for m in snapshot["meters_snapshot"] if str(m["id"]) in ids
                     and m.get(f"{direction}_entity") and active_meter(m)
                     and assignment_link(m, direction) == linked]
    active = [str(m["id"]) for m in sorted(active_meters, key=lambda m: owner_rank(m, direction))]
    if not ids or not active:
        raise ValueError("Missing active contract participant")
    # Explicitly label the runtime copies of unlabelled records that the source
    # collector has already proved. Never change the durable ledger itself.
    schedule = {key: [{**r, "contract_id": linked} for r in snapshot[key + "_snapshot"]
                      if r.get("direction") == direction and str(r.get("meter_id")) in ids]
                for key in ("monthly_advances", "advance_rates")}
    return {"snapshot": snapshot, "active_ids": active, "meter_ids": ids,
            "owner": active[0], **schedule}

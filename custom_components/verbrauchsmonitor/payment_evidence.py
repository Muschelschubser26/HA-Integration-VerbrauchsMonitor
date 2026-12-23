"""Conservative payment-scope and physical-register evidence checks.

An unresolved booking is an existing cash movement, not an unpaid amount.
Never silently omit it from a supposedly complete balance, nor assign it by
guessing. These checks do not change the stored booking or archived statement.
"""
from datetime import date

UNRESOLVED = "settlement_unresolved_payment"


def unresolved_payments(ledger):
    """Include migration-review records without re-importing or counting them."""
    rows = [row for row in ledger.get("bookings", [])
            if row.get("status", "assigned") != "assigned"]
    rows.extend(ledger.get("migration", {}).get("anonymous_booking_review", {}).values())
    return rows


def affects_scope(rows, contract_id, directions, start, end, meter_ids=None):
    """True if any unresolved movement cannot be excluded from this scope.

    Explicit historic identity narrows a candidate; absent identity does not.
    Malformed dates are not interpreted as evidence that a movement is outside
    the period. A retired or unknown meter cannot exclude a contract-wide check.
    """
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("date") or "")[:10])
        except (ValueError, TypeError):
            day = None
        if day is not None and not start <= day <= end:
            continue
        evidence = row.get("legacy_assignment_evidence") or {}
        contracts = {str(value) for value in (row.get("contract_id"), evidence.get("contract_id")) if value}
        if contract_id and contracts and str(contract_id) not in contracts:
            continue
        known_directions = {value for value in (row.get("direction"), evidence.get("direction"))
                            if value in ("consumption", "feed_in")}
        if known_directions and not known_directions.intersection(directions):
            continue
        meters = {str(value) for value in (row.get("meter_id"), evidence.get("meter_id")) if value}
        if meter_ids is not None and meters and not meters.intersection(map(str, meter_ids)):
            continue
        return True
    return False


def validate_physical_payment_target(booking, physical_rows, options=None):
    """Validate an explicit physical booking target, without inferring one.

    Payment date may be later than removal (a posted correction). The logical
    contract/date association is validated independently by the ledger.
    """
    segment_id = booking.get("physical_segment_id")
    if not segment_id:
        return
    matches = [row for row in physical_rows if str(row.get("id")) == str(segment_id)]
    if (len(matches) != 1
            or str(matches[0].get("meter_id")) != str(booking.get("meter_id"))
            or matches[0].get("direction") != booking.get("direction")):
        raise ValueError("settlement_physical_payment_unallocated")

    if options is None:
        return
    from .settlement import settlement_periods
    from .assignment_history import assignment_windows
    meter = next((row for row in options.get("meters", []) if str(row.get("id")) == str(booking["meter_id"])), None)
    contract = next((row for key in ("contracts", "retired_contracts") for row in options.get(key, [])
                     if str(row.get("id")) == str(booking.get("contract_id"))), None)
    if meter is None or contract is None:
        raise ValueError("settlement_physical_payment_unallocated")
    day = date.fromisoformat(str(booking["date"])[:10])
    periods = settlement_periods(contract, day)
    period = next((p for p in periods.values() if p[0] <= day <= p[1]), None)
    segment = matches[0]
    if period is None:
        raise ValueError("settlement_physical_payment_unallocated")
    try:
        first = max(period[0], date.fromisoformat(str(segment["installed_at"])[:10]))
        last = min(period[1], date.fromisoformat(str(segment["removed_at"])[:10])) if segment.get("removed_at") else period[1]
    except (ValueError, KeyError, TypeError) as err:
        raise ValueError("settlement_physical_payment_unallocated") from err
    if first > last:
        raise ValueError("settlement_physical_payment_unallocated")
    windows = assignment_windows(meter, booking["direction"], str(contract["id"]), first, last)
    if windows is not None and not windows:
        raise ValueError("settlement_physical_payment_unallocated")

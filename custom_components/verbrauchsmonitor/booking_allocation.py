"""Evidence-based allocation of an existing payment; never estimate shares.

Allocation changes attribution, not the cash movement. The original amount,
booking date and type remain frozen in the audit. Every child has an explicit
logical meter and directional contract. All amounts are exact cents.
"""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import NAMESPACE_URL, uuid5

DIRECTIONS = {"consumption", "feed_in"}
TYPES = {"advance", "payment", "credit", "extra_charge", "correction"}
CENT = Decimal("0.01")


def exact_money(value):
    """Reject nonfinite, zero and fractional-cent allocations."""
    try:
        amount = Decimal(str(value))
        if (not amount.is_finite() or not amount
                or amount != amount.quantize(CENT, rounding=ROUND_HALF_UP)):
            raise ValueError("Invalid allocation amount")
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError) as err:
        raise ValueError("Invalid allocation amount") from err


def recorded_direction(original):
    """Return the recorded classification, falling back to legacy evidence."""
    direction = original.get("direction")
    if direction not in DIRECTIONS:
        direction = (original.get("legacy_assignment_evidence") or {}).get("direction")
    return direction if direction in DIRECTIONS else None


def allocation_rows(original, shares, evidence, *, direction_correction=False):
    """Create deterministic, conserving children from explicit evidence.

    This is also the persistent audit validator, independent of today's config.
    No cross-direction split is permitted. An explicitly evidenced correction
    of a misclassified original can move the entire cash movement to the
    other direction; it must never move only part of the amount.
    """
    if (not isinstance(evidence, str) or not evidence.strip()
            or not isinstance(shares, list) or not shares):
        raise ValueError("Missing allocation evidence or targets")
    ident = original.get("id")
    kind = original.get("booking_type")
    if not isinstance(ident, str) or not ident or kind not in TYPES:
        raise ValueError("Invalid original booking")
    day = date.fromisoformat(str(original.get("date", ""))[:10]).isoformat()
    total = exact_money(original.get("amount"))
    if total < 0 and kind != "correction":
        raise ValueError("Invalid original amount")
    known_direction = recorded_direction(original)
    if type(direction_correction) is not bool or (direction_correction and (
            len(shares) != 1 or known_direction is None)):
        raise ValueError("Invalid direction correction")
    direction = None
    targets = set()
    rows = []
    for share in shares:
        required = {"meter_id", "direction", "contract_id", "amount"}
        if not isinstance(share, dict) or set(share) not in (required, required | {"physical_segment_id"}):
            raise ValueError("Invalid allocation target")
        mid, d, cid = (share[k] for k in ("meter_id", "direction", "contract_id"))
        if (not isinstance(mid, str) or not mid or not isinstance(cid, str) or not cid
                or d not in DIRECTIONS or (known_direction and ((d != known_direction) != direction_correction))
                or (direction is not None and d != direction)):
            raise ValueError("Invalid allocation direction or target")
        direction = d
        physical = share.get("physical_segment_id")
        if "physical_segment_id" in share and (not isinstance(physical, str) or not physical):
            raise ValueError("Invalid physical allocation target")
        key = (mid, d, cid, physical)
        if key in targets or any(t[:3] == key[:3] and (t[3] is None or physical is None) for t in targets):
            raise ValueError("Duplicate or overlapping allocation target")
        targets.add(key)
        amount = exact_money(share["amount"])
        if (amount < 0) != (total < 0):
            raise ValueError("Allocation sign contradicts original")
        rows.append({"id": str(uuid5(NAMESPACE_URL, f"verbrauchsmonitor:allocation:{ident}:{len(rows)}")),
                     "meter_id": mid, "direction": d, "contract_id": cid,
                     "amount": str(amount), "date": day, "booking_type": kind,
                     "status": "assigned", "source": "manual", "allocation_source_id": ident,
                     "comment": original.get("comment", original.get("description", "")),
                     **({"physical_segment_id": physical} if physical else {})})
    if len(rows) == 1 and original.get("status", "assigned") == "assigned" and all(
            original.get(key) == rows[0].get(key) for key in ("meter_id", "direction", "contract_id", "physical_segment_id")):
        raise ValueError("Reassignment must change attribution")
    if sum((Decimal(row["amount"]) for row in rows), Decimal(0)) != total:
        raise ValueError("Allocation must conserve the original amount")
    return rows


def validate_allocation_target(options, row):
    """Require a proven directional assignment at the original payment date."""
    from .assignment_history import validate_booking_target, timeline
    validate_booking_target(options, row)
    meter = next(m for m in options["meters"] if str(m["id"]) == row["meter_id"])
    contracts = {str(c["id"]): c for key in ("retired_contracts", "contracts")
                 for c in options.get(key, []) if c.get("id")}
    contract = contracts[row["contract_id"]]
    day = date.fromisoformat(row["date"])
    if (contract.get("contract_start") and day < date.fromisoformat(str(contract["contract_start"])[:10])) or (
            contract.get("contract_end") and day > date.fromisoformat(str(contract["contract_end"])[:10])):
        raise ValueError("Allocation outside contract dates")
    if not timeline(meter, row["direction"]) and (meter.get("contract_assignment_history")
            or row["direction"] in meter.get("contract_reset_pending", [])):
        raise ValueError("Historical assignment is not proven")

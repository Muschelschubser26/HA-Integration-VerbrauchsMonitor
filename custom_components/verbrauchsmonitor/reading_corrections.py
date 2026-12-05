"""Validated corrections of logical billing anchors and physical exchange boundaries.

The options entry is the authoritative mutable source. The exchange journal
projects both the meter and segment changes into SQLite. Archived reports and
raw measurement samples are never rewritten by this module.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal

from .measurement_validation import parse_reading

DIRECTIONS = ("consumption", "feed_in")


def _decimal(value):
    value = parse_reading(value)
    if value is None:
        raise ValueError("Invalid meter reading")
    return value


def _pair(options, meter_id, change, direction):
    """Find both physical records by exact boundary, never by display name."""
    stamp = change.get("timestamp")
    if not stamp or not change.get("exchange_id"):
        raise ValueError("Unconfirmed exchange")
    rows = [r for r in options.get("physical_meter_periods", [])
            if str(r.get("meter_id")) == str(meter_id) and r.get("direction") == direction]
    old = [r for r in rows if r.get("removed_at") == stamp]
    new = [r for r in rows if r.get("installed_at") == stamp]
    if len(old) != 1 or len(new) != 1 or not old[0].get("id") or not new[0].get("id"):
        raise ValueError("Incomplete or ambiguous exchange segments")
    if (_decimal(old[0].get("end_reading")) != _decimal(change.get(f"{direction}_reading")) or
            _decimal(new[0].get("start_reading")) != _decimal(change.get(f"new_{direction}_start_reading"))):
        raise ValueError("Inconsistent exchange readings")
    return old[0], new[0]


def exchange_choices(options):
    """List complete confirmed swaps in descending chronological order."""
    result = []
    for meter in options.get("meters", []):
        if meter.get("exchange_prepared") or meter.get("meter_status", "aktiv") != "aktiv":
            continue
        for change in meter.get("meter_changes", []):
            directions = [d for d in DIRECTIONS if change.get(f"{d}_reading") is not None]
            if not directions:
                continue
            try:
                pairs = [_pair(options, meter["id"], change, d) for d in directions]
            except (ValueError, KeyError, TypeError):
                continue
            result.append({"meter_id": str(meter["id"]), "exchange_id": str(change["exchange_id"]),
                           "name": meter.get("name", ""), "timestamp": change["timestamp"],
                           "old_number": pairs[0][0].get("physical_meter_number", ""),
                           "new_number": pairs[0][1].get("physical_meter_number", "")})
    return sorted(result, key=lambda row: row["timestamp"], reverse=True)


def _target(options, meter_id, exchange_id):
    meters = [m for m in options.get("meters", []) if str(m.get("id")) == str(meter_id)
              and m.get("meter_status", "aktiv") == "aktiv" and not m.get("exchange_prepared")]
    if len(meters) != 1:
        raise ValueError("Missing active logical meter")
    meter = meters[0]
    matches = [c for c in meter.get("meter_changes", []) if c.get("exchange_id") == exchange_id]
    if len(matches) != 1:
        raise ValueError("Missing exchange")
    return meter, matches[0]


def billing_anchor(options, meter, direction):
    """Return the explicitly stored current logical billing anchor, if known."""
    contract_id = meter.get(f"{direction}_contract_id") or meter.get("contract_id")
    contract = next((c for c in options.get("contracts", []) if str(c.get("id")) == str(contract_id)), {})
    raw = meter.get(f"{direction}_baseline_period_start") or contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")
    try:
        return date.fromisoformat(str(raw)[:10]).isoformat()
    except (ValueError, TypeError):
        return None


def correction_fields(options, meter_id, exchange_id):
    """Expose exchange boundaries and documented billing anchors without duplication.

    Current anchors are exactly the values shown in the active-meter editor.
    A past anchor is only offered if explicitly dated in baseline history.
    """
    meter, change = _target(options, meter_id, exchange_id)
    fields = {}
    day = str(change.get("date") or change["timestamp"])[:10]
    for direction in DIRECTIONS:
        if change.get(f"{direction}_reading") is None:
            continue
        old, new = _pair(options, meter_id, change, direction)
        fields[f"old_{direction}_end"] = {"value": str(_decimal(old["end_reading"])), "kind": "end", "direction": direction}
        fields[f"new_{direction}_start"] = {"value": str(_decimal(new["start_reading"])), "kind": "start", "direction": direction}
        current = billing_anchor(options, meter, direction)
        key = f"previous_{direction}_reading"
        if meter.get(key) is not None:
            fields[f"{direction}_billing_start"] = {"value": str(_decimal(meter[key])), "kind": "billing", "direction": direction, "anchor": current}
        if current and current > day:
            historical = [r for r in meter.get(f"{direction}_baseline_history", [])
                          if r.get("period_start") and str(r["period_start"]) <= day and parse_reading(r.get("value")) is not None]
            if historical:
                anchor = max(str(r["period_start"]) for r in historical)
                reading = next(r["value"] for r in reversed(historical) if r["period_start"] == anchor)
                fields[f"{direction}_historical_start"] = {"value": str(_decimal(reading)), "kind": "historical", "direction": direction, "anchor": anchor}
    if not fields:
        raise ValueError("No correctable readings")
    return fields


def apply_billing_baseline(options, meter, direction, value, stamp, *, original=None):
    """Update the canonical logical billing opening and preserve its old value.

    The current baseline is not the physical opening unless the dates coincide.
    The historical record is not a second current value.
    """
    value = _decimal(value)
    key = f"previous_{direction}_reading"
    previous = original if original is not None else meter
    old = _decimal(previous.get(key, 0))
    src = f"{direction}_baseline_source"
    updated = f"{direction}_baseline_updated_at"
    history = f"{direction}_baseline_history"
    old_source = previous.get(src, "unknown")
    meter[history] = list(previous.get(history, []))
    if value == old:
        meter.setdefault(src, old_source)
        return
    # Audit entries are not effective tariff boundaries. Keep the prior editor's
    # manual/routine provenance and the explicitly confirmed correction source.
    meter[history].append({"value": str(previous.get(key, 0)), "source": old_source, "date": previous.get(updated)})
    meter.update({key: float(value) if original is not None else str(value),
                  src: ("corrected" if old_source == "routine" else "manual") if original is not None else "corrected",
                  updated: str(stamp)[:10]})


def _validate_chain(options, meter, direction, current_reading=None):
    """Check every known segment and dated billing boundary for this direction."""
    rows = [r for r in options.get("physical_meter_periods", [])
            if str(r.get("meter_id")) == str(meter["id"]) and r.get("direction") == direction]
    rows.sort(key=lambda r: str(r.get("removed_at") or "9999"))
    for index, row in enumerate(rows):
        opening = _decimal(row.get("start_reading"))
        closing = _decimal(row["end_reading"]) if row.get("removed_at") else parse_reading(current_reading)
        if closing is not None and closing < opening:
            raise ValueError("Closing below physical opening")
        if index and rows[index-1].get("removed_at") != row.get("installed_at"):
            raise ValueError("Non-contiguous physical history")
    anchors = {str(r["period_start"]): _decimal(r["value"]) for r in meter.get(f"{direction}_baseline_history", [])
               if r.get("period_start") and parse_reading(r.get("value")) is not None}
    anchor = billing_anchor(options, meter, direction)
    if anchor and meter.get(f"previous_{direction}_reading") is not None:
        anchors[anchor] = _decimal(meter[f"previous_{direction}_reading"])
    for day, value in anchors.items():
        matching = next((r for r in rows if (str(r.get("installed_at") or "unknown")[:10] <= day or r is rows[0])
                         and (not r.get("removed_at") or str(r["removed_at"])[:10] >= day)), None)
        if not matching:
            continue
        # First segment's start in legacy swaps was the then-current billing
        # opening, not necessarily its true installation reading. Do not treat
        # that synthetic opening as a lower bound for corrected billing anchors.
        if matching is not rows[0] and value < _decimal(matching["start_reading"]):
            raise ValueError("Billing opening below physical opening")
        close = parse_reading(matching.get("end_reading")) if matching.get("removed_at") else parse_reading(current_reading)
        if close is not None and value > close:
            raise ValueError("Billing opening above closing reading")


def corrected_options(options, meter_id, exchange_id, values, reason, stamp, correction_id, *, current_readings=None):
    """Return an isolated after-image; all edits are validated before persistence.

    Each transaction records before/after values and a stable ID on the logical
    meter. Physical and exchange representations are changed together. Runtime
    period reconciliation uses the boundary audit attached to the exchange.
    """
    if not isinstance(reason, str) or not reason.strip() or not correction_id:
        raise ValueError("Correction reason required")
    definitions = correction_fields(options, meter_id, exchange_id)
    if set(values) != set(definitions):
        raise ValueError("Incomplete correction inputs")
    result = deepcopy(dict(options))
    meter, change = _target(result, meter_id, exchange_id)
    if any(r.get("id") == correction_id for r in meter.get("reading_corrections", [])):
        raise ValueError("Duplicate correction")
    audit = {"id": correction_id, "exchange_id": exchange_id, "at": str(stamp), "reason": str(reason).strip(), "fields": {}}
    boundaries = {}
    for key, spec in definitions.items():
        old, new = _decimal(spec["value"]), _decimal(values[key])
        if old == new:
            continue
        direction, kind = spec["direction"], spec["kind"]
        audit["fields"][key] = {"before": str(old), "after": str(new), "anchor": spec.get("anchor")}
        if kind in ("end", "start"):
            old_segment, new_segment = _pair(result, meter_id, change, direction)
            if kind == "end":
                old_segment["end_reading"] = str(new)
                change[f"{direction}_reading"] = str(new)
            else:
                new_segment["start_reading"] = str(new)
                change[f"new_{direction}_start_reading"] = str(new)
            boundaries.setdefault(direction, {})[kind] = {"before": str(old), "after": str(new)}
        elif kind == "billing":
            apply_billing_baseline(result, meter, direction, new, stamp)
        else:
            hkey = f"{direction}_baseline_history"
            meter[hkey] = [*meter.get(hkey, []), {"period_start": spec["anchor"], "value": str(new), "source": "corrected", "date": str(stamp)[:10]}]
    if not audit["fields"]:
        raise ValueError("No changes")
    if boundaries:
        change.setdefault("boundary_corrections", []).append({"id": correction_id, "directions": boundaries})
    for direction in {spec["direction"] for spec in definitions.values()}:
        _validate_chain(result, meter, direction, (current_readings or {}).get(direction))
    meter.setdefault("reading_corrections", []).append(audit)
    return result, audit


def correction_accounting_line(options, meter_id, direction, current, ledger, today):
    """Prepare the same contract-scoped inputs as the live balance sensor."""
    from .pricing import billing_window
    from .settlement_report import live_settlement_line

    meter = next(m for m in options.get("meters", []) if str(m.get("id")) == str(meter_id))
    contract_id = meter.get(f"{direction}_contract_id") or meter.get("contract_id")
    contract = next((c for c in options.get("contracts", []) if str(c.get("id")) == str(contract_id)), None)
    if contract is None or current is None:
        raise ValueError("Missing observed live reading or contract")
    eligible = [m for m in options.get("meters", []) if not m.get("exchange_prepared") and m.get("meter_status", "aktiv") == "aktiv"
                and m.get(f"{direction}_entity") and (m.get(f"{direction}_contract_id") or m.get("contract_id")) == contract_id]
    owner = bool(eligible and str(eligible[0].get("id")) == str(meter_id))
    periods = {str(r["id"]): r for source in (ledger, options) for r in source.get("physical_meter_periods", []) if r.get("id")}
    data = {**meter, **contract, "name": meter.get("name"), "vm_direction_contracts": {direction: contract},
            "vm_physical_meter_periods": list(periods.values()), "vm_advance_owners": {direction: owner}, "vm_base_charge_owner": owner,
            **{key: [item for item in ledger.get(key, []) if str(item.get("meter_id")) == str(meter_id)
                      and (key != "bookings" or item.get("status", "assigned") == "assigned")
                      and (key != "monthly_advances" or not item.get("superseded"))
                      and (not item.get("contract_id") or str(item.get("contract_id")) == str(contract_id))]
               for key in ("bookings", "monthly_advances", "advance_rates")}}
    data["billing_period_start"] = billing_anchor(options, meter, direction)
    if not meter.get(f"{direction}_baseline_period_start"):
        data.pop("billing_period_end", None)
        data.pop("billing_end", None)
    start, end = billing_window(data, direction, today)
    if start is None or end != today or start > end:
        raise ValueError("No live billing window")
    return live_settlement_line(data, str(meter_id), direction, current, start, end)


def validate_runtime_correction(hass, options, meter_id, now):
    """Reject a correction that would make any known current period inconsistent.

    This is a read-only preflight. Startup reconciles the actual stored states
    with stable correction IDs; the journal protects configuration and segments.
    Raw Recorder samples and finalized settlement snapshots stay immutable.
    """
    from datetime import timedelta
    from .database import runtime_store_get
    from .measurement_validation import rebase_period_after_exchange
    from .const import DOMAIN
    meter = next(m for m in options.get("meters", []) if str(m.get("id")) == str(meter_id))
    today = now.date()
    keys = {"daily": today, "week": today - timedelta(days=today.weekday()),
            "month": today.replace(day=1), "year": today.replace(month=1, day=1)}
    for direction in DIRECTIONS:
        if not meter.get(f"{direction}_entity"):
            continue
        for period, key in keys.items():
            _, stored = runtime_store_get(hass, f"{DOMAIN}_{period}_{meter_id}_{direction}")
            if not isinstance(stored, dict):
                continue
            field = "date" if period == "daily" else "period"
            rebase_period_after_exchange(stored, meter.get("meter_changes", []), direction, field, key.isoformat())


def active_exchange_opening(options, meter, direction):
    """Return only the current physical segment and its confirmed exchange.

    Never infer a physical opening from the logical billing baseline. An
    incomplete history fails closed rather than changing an archived meter.
    """
    from .measurement_validation import latest_explicit_exchange
    change = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    if change is None:
        return None
    _, active = _pair(options, meter["id"], change, direction)
    if active.get("removed_at") or active.get("segment_status") != "aktiv":
        raise ValueError("Missing active physical segment")
    return change, active


def apply_active_opening(options, meter, direction, value, correction_id):
    """Update the active boundary and runtime correction audit, never the old anchor."""
    change, active = active_exchange_opening(options, meter, direction)
    before, after = _decimal(active["start_reading"]), _decimal(value)
    if before == after:
        return None
    active["start_reading"] = str(after)
    change[f"new_{direction}_start_reading"] = str(after)
    audit = {"before": str(before), "after": str(after)}
    change.setdefault("boundary_corrections", []).append({"id": correction_id + ":" + direction,
        "directions": {direction: {"start": audit}}})
    return audit


def billing_anchor_on_active_segment(options, meter, direction):
    """An active editor may only change a billing opening that belongs to it.

    A date-only billing anchor is at local midnight. A same-date exchange is
    still accounted for using the prior segment by the settlement engine.
    """
    from .measurement_validation import latest_explicit_exchange
    exchange = latest_explicit_exchange(meter.get("meter_changes", []), direction)
    if exchange is None:
        return True
    anchor = billing_anchor(options, meter, direction)
    return bool(anchor and anchor > str(exchange["timestamp"])[:10])


def baseline_editor_default(meter, direction):
    """Leave an unconfirmed zero blank, so an entered zero is distinguishable."""
    value = meter.get(f"previous_{direction}_reading", 0)
    source = meter.get(f"{direction}_baseline_source", "unknown")
    dated = meter.get(f"{direction}_baseline_updated_at")
    if parse_reading(value) == 0 and (source in ("unknown", "automatic") or (source == "manual" and not dated)):
        return ""
    return str(value).replace(".", ",")

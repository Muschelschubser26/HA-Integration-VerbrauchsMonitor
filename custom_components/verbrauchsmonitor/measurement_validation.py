"""Central validation for cumulative electricity meter readings.

Only finite, non-negative numeric values are accepted. A decrease is never
interpreted as a reset by itself; callers must separately confirm a configured
meter replacement before changing the meter segment.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import math


def parse_reading(value) -> Decimal | None:
    """Parse a Home Assistant state or stored value as a finite non-negative number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().lower() in {
        "", "unknown", "unavailable", "none", "null", "nan", "inf", "+inf", "-inf",
        "infinity", "+infinity", "-infinity",
    }:
        return None
    try:
        reading = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError, AttributeError):
        return None
    if not reading.is_finite() or reading < 0:
        return None
    try:
        if not math.isfinite(float(reading)):
            return None
    except (OverflowError, ValueError):
        return None
    return reading


# Exact ratios for established units avoid floating point errors at billing boundaries.
# HA's converters validate runtime unit support and cover additional future units.
_ENERGY_DIVISORS = {"Wh": "1000", "kWh": "1", "MWh": "0.001", "GWh": "0.000001",
                    "TWh": "0.000000001", "J": "3600000", "kJ": "3600",
                    "MJ": "3.6", "GJ": "0.0036"}
_POWER_DIVISORS = {"W": "1", "kW": "0.001", "MW": "0.000001",
                   "GW": "0.000000001", "TW": "0.000000000001"}
_CAL_DIVISORS = {"cal": "3600000", "kcal": "3600", "Mcal": "3.6", "Gcal": "0.0036"}


def _measurement_unit(unit, power=False):
    """Keep the SI prefix case significant; accept existing lowercase aliases only."""
    text = str(unit or "").strip()
    if not text:
        return "W" if power else "kWh"  # documented unitless-source convention
    aliases = {"w": "W", "kw": "kW"} if power else {"wh": "Wh", "kwh": "kWh"}
    return aliases.get(text, text)


def _convert_measurement(value, unit, *, power=False):
    """Convert at the source boundary, not on already canonical stored values.

    Negative power is valid (bidirectional readers); cumulative energy is not.
    HA-less regression tests use the exact ratios for the documented units.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        raw = Decimal(str(value).strip().replace(",", "."))
        if not raw.is_finite() or (not power and raw < 0) or not math.isfinite(float(raw)):
            return None
        unit = _measurement_unit(unit, power)
        target = "W" if power else "kWh"
        if unit == target:
            return raw
        try:
            from homeassistant.util.unit_conversion import EnergyConverter, PowerConverter
            converter = PowerConverter if power else EnergyConverter
            if unit not in converter.VALID_UNITS:
                return None
        except ImportError:
            converter = None
        divisors = _POWER_DIVISORS if power else _ENERGY_DIVISORS
        if unit in divisors:
            # Known SI ratios are exact. Validate against HA's converter when
            # installed, preserving Decimal arithmetic for cent-exact billing.
            divisor = Decimal(divisors[unit])
            if converter is not None:
                ha_divisor = converter.convert(1.0, target, unit)
                if not math.isclose(ha_divisor, float(divisor), rel_tol=1e-12):
                    return None
            result = raw * Decimal("0.001") if unit == "Wh" else raw / divisor
        elif not power and unit in _CAL_DIVISORS:
            result = raw * Decimal("4.184") / Decimal(_CAL_DIVISORS[unit])
        elif converter is not None:
            result = Decimal(str(converter.convert(float(raw), unit, target)))
        else:
            return None
        return result if result.is_finite() and math.isfinite(float(result)) else None
    except (InvalidOperation, ArithmeticError, TypeError, ValueError):
        return None


def reading_in_kwh(value, unit=None):
    """Normalize cumulative energy to kWh; reject incompatible units."""
    return _convert_measurement(value, unit)


def power_in_w(value, unit=None):
    """Normalize signed instantaneous power to W."""
    return _convert_measurement(value, unit, power=True)


def reading_from_state(state):
    """Use each HA state’s own unit, including historical states."""
    return reading_in_kwh(getattr(state, "state", None),
                          (getattr(state, "attributes", None) or {}).get("unit_of_measurement"))


def power_from_state(state):
    """Read an instantaneous HA power state in W."""
    return power_in_w(getattr(state, "state", None),
                      (getattr(state, "attributes", None) or {}).get("unit_of_measurement"))


def legacy_period_unit_pending(stored, state):
    """Defer an unmarked old store until the source unit can be inspected."""
    return bool(stored and stored.get("measurement_unit") != "kWh"
                and not (getattr(state, "attributes", None) or {}).get("unit_of_measurement")
                and reading_from_state(state) is None)


def legacy_period_unit_ambiguous(stored, state):
    """Old period baselines may be raw while exchange offsets are already kWh.

    Do not guess or rescale mixed persisted data. An explicit period reset is
    the safe recovery path; retain original records until the user chooses it.
    """
    unit = (getattr(state, "attributes", None) or {}).get("unit_of_measurement")
    return bool(stored and stored.get("measurement_unit") != "kWh" and unit
                and _measurement_unit(unit) != "kWh")


def validate_reading(value, last_accepted=None) -> tuple[Decimal | None, str]:
    """Validate syntax/range and monotonicity against the last accepted value."""
    reading = parse_reading(value)
    if reading is None:
        return None, "invalid"
    previous = parse_reading(last_accepted) if last_accepted is not None else None
    if previous is not None and reading < previous:
        return None, "decreased"
    return reading, "accepted"


def confirmed_meter_change(changes, *, direction: str, period_start, today,
                           baseline, previous_reading) -> bool:
    """Confirm a decrease only from a dated, direction-specific meter change.

    The change must belong to the active calendar period and contain a valid
    old-meter end reading not below the active period baseline. The original
    change record remains untouched for auditability.
    """
    from datetime import date

    if direction not in ("consumption", "feed_in"):
        return False
    try:
        start_date = date.fromisoformat(str(period_start)[:10])
        today_date = date.fromisoformat(str(today)[:10])
    except (TypeError, ValueError):
        return False
    baseline_value = parse_reading(baseline)
    previous_value = parse_reading(previous_reading)
    if baseline_value is None or previous_value is None:
        return False
    end_key = "consumption_reading" if direction == "consumption" else "feed_in_reading"
    for change in changes or []:
        if not isinstance(change, dict):
            continue
        try:
            change_date = date.fromisoformat(str(change.get("date", ""))[:10])
        except (TypeError, ValueError):
            continue
        end_reading = parse_reading(change.get(end_key))
        if start_date <= change_date <= today_date and end_reading is not None and end_reading >= baseline_value:
            return True
    return False


def direction_meter_data(data, direction):
    """Exclude documented pre-commissioning swaps from a direction's runtime view.

    Never remove actual readings or modify the persisted logical history. A
    later incomplete swap is still invalid, not silently ignored.
    """
    excluded = set(data.get("precommissioning_exchange_ids", {}).get(direction, []))
    result = data
    if excluded:
        result = {**data, "meter_changes": [row for row in data.get("meter_changes", [])
                  if not (isinstance(row, dict) and row.get("exchange_id") in excluded
                          and row.get(f"{direction}_reading") is None
                          and row.get(f"new_{direction}_start_reading") is None)]}
    physical = data.get("physical_registers", {}).get(direction)
    if physical:
        result = {**result, "meter_number": physical.get("number"),
                  "installed_at": physical.get("installed_at")}
    return result


def calculate_meter_exchange_delta(current_reading, baseline_reading, changes, *, direction: str, period_start, as_of) -> Decimal | None:
    """Calculate cumulative energy across physical meter resets in one billing period.

    Each confirmed exchange contributes the previous physical meter's final
    reading. The active meter contributes its current reading. Subtracting the
    logical billing baseline yields the sum of all physical-segment deltas.
    Missing or invalid segment end readings make the result unavailable rather
    than silently undercounting energy.
    """
    from datetime import date

    if direction not in ("consumption", "feed_in"):
        return None
    current = parse_reading(current_reading)
    baseline = parse_reading(baseline_reading)
    if current is None or baseline is None:
        return None
    try:
        start = date.fromisoformat(str(period_start)[:10])
        end = date.fromisoformat(str(as_of)[:10])
    except (TypeError, ValueError):
        return None
    end_key = "consumption_reading" if direction == "consumption" else "feed_in_reading"
    final_readings = []
    for change in changes or []:
        if not isinstance(change, dict):
            continue
        try:
            changed = date.fromisoformat(str(change.get("date", ""))[:10])
        except (TypeError, ValueError):
            continue
        if not start <= changed <= end:
            continue
        final = parse_reading(change.get(end_key))
        if final is None or final < 0:
            return None
        new_start = parse_reading(change.get(f"new_{direction}_start_reading", 0))
        if new_start is None:
            return None
        final_readings.append((str(change.get("timestamp") or changed.isoformat()), final, new_start))
    result = Decimal(0)
    opening = baseline
    for _, final, new_start in sorted(final_readings):
        if final < opening:
            return None
        result += final - opening
        opening = new_start
    if current < opening:
        return None
    result += current - opening
    return result if result.is_finite() and result >= 0 else None


def rebase_period_after_exchange(stored, changes, direction, period_field, period_key):
    """Reconcile a calendar counter with swaps and their audited corrections.

    A previously applied swap must never be applied a second time. Its later
    correction contributes only the difference to the corresponding completed
    segment. The most recent applied swap owns the current physical baseline;
    earlier swaps affect the accumulated offset instead. Corrections outside
    this period (including a manual reset) never enter its consumption.
    """
    from datetime import datetime
    result = dict(stored)
    applied = set(result.get("applied_exchange_ids", []))
    baseline = parse_reading(result.get("baseline"))
    if result.get(period_field) != period_key or baseline is None:
        return result, None
    opening = result.get("period_start_at") or period_key
    offset = parse_reading(result.get("offset", 0)) or Decimal(0)
    newest = None
    relevant = []
    for item in sorted((row for row in changes if isinstance(row, dict)), key=lambda row: str(row.get("timestamp", ""))):
        identity = item.get("exchange_id")
        new = parse_reading(item.get(f"new_{direction}_start_reading"))
        end = parse_reading(item.get(f"{direction}_reading"))
        if not identity or new is None or end is None:
            continue
        try:
            stamp = datetime.fromisoformat(item["timestamp"])
            start = datetime.fromisoformat(opening)
            if start.tzinfo is None:
                start = start.replace(tzinfo=stamp.tzinfo)
            if stamp < start:
                applied.add(identity)
                applied.update(f"correction:{r['id']}" for r in item.get("boundary_corrections", []) if r.get("id"))
                continue
        except (KeyError, ValueError, TypeError):
            continue
        relevant.append((item, identity, new, end))
    latest_applied = next((identity for _, identity, _, _ in reversed(relevant) if identity in applied), None)
    changed = False
    for item, identity, new, end in relevant:
        corrections = [r for r in item.get("boundary_corrections", []) if r.get("id")]
        if identity in applied:
            for correction in corrections:
                token = f"correction:{correction['id']}"
                if token in applied:
                    continue
                values = correction.get("directions", {}).get(direction, {})
                differences = {}
                for kind, pair in values.items():
                    before, after = parse_reading(pair.get("before")), parse_reading(pair.get("after"))
                    if before is None or after is None:
                        raise ValueError("Invalid persisted reading correction")
                    differences[kind] = after - before
                end_diff = differences.get("end", Decimal(0))
                start_diff = differences.get("start", Decimal(0))
                if values:
                    offset += end_diff
                    if identity == latest_applied:
                        old_baseline = baseline
                        baseline += start_diff
                        last = parse_reading(result.get("last_current"))
                        if last is not None and last < baseline:
                            # Only the unobserved opening placeholder can move
                            # with the corrected start. Real readings stay raw.
                            if last != old_baseline:
                                raise ValueError("Corrected opening exceeds period reading")
                            result["last_current"] = float(baseline)
                    else:
                        offset -= start_diff
                    changed = True
                    newest = item
                applied.add(token)
            continue
        if end < baseline:
            # Preserve the old fail-closed behavior for invalid legacy swaps,
            # but a newly corrected boundary must never silently undercount.
            if corrections:
                raise ValueError("Corrected final reading below period baseline")
            break
        offset += end - baseline
        baseline = new
        applied.add(identity)
        applied.update(f"correction:{r['id']}" for r in corrections)
        newest = item
        changed = True
        result["last_current"] = float(new)
    if changed:
        if baseline < 0 or offset < 0:
            raise ValueError("Correction makes period energy negative")
        result.update(baseline=float(baseline), offset=float(offset))
    if applied:
        result["applied_exchange_ids"] = sorted(applied)
    return result, newest


def observation_after_exchange(state, exchange):
    """Check timestamps only when recording evidence for historical boundaries.

    This is not a condition for accepting a live reading. After the user
    completes an exchange, the configured source is authoritative for live data.
    A cached observation from before the exchange must not be relabelled as
    a historical observation of the replacement meter.
    """
    from datetime import datetime
    if not exchange:
        return True
    try:
        stamp = datetime.fromisoformat(exchange["timestamp"])
        observed = getattr(state, "last_updated", None) or getattr(state, "last_changed", None)
        return observed is not None and observed >= stamp
    except (ValueError, KeyError, TypeError):
        return False


def latest_explicit_exchange(changes, direction):
    """Find the newest confirmed physical exchange for this direction."""
    return max((row for row in changes if isinstance(row, dict) and row.get("exchange_id") and
                row.get(f"new_{direction}_start_reading") is not None),
               key=lambda row: str(row.get("timestamp", "")), default=None)



def latest_reset_timestamp(*values):
    """Select a documented reset instant; never infer one from a calendar date.

    Compare real instants even when legacy records use different UTC offsets.
    Only full timestamps are evidence; bare calendar dates are not.
    """
    from datetime import datetime, timezone
    candidates = []
    for value in values:
        if not isinstance(value, str) or "T" not in value:
            continue
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            continue
        candidates.append((stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp, value))
    return max(candidates, default=(None, None))[1]


def capture_reset_evidence(meter, states):
    """Keep reset timestamps independently of source and physical identity.

    This is included in the journalled logical-meter record on exchange. Only
    attributes of its own eight period entities qualify, even after renames.
    """
    evidence = dict(meter.get("period_reset_evidence") or {})
    for state in states:
        attrs = getattr(state, "attributes", {})
        if str(attrs.get("meter_id")) != str(meter.get("id")):
            continue
        for direction in ("consumption", "feed_in"):
            if attrs.get("vm_role") not in {f"{direction}_{role}" for role in ("today", "week", "month", "year")}:
                continue
            stamp = latest_reset_timestamp(evidence.get(direction), attrs.get("last_reset_at"), attrs.get("last_reset"))
            if stamp:
                evidence[direction] = stamp
    return evidence

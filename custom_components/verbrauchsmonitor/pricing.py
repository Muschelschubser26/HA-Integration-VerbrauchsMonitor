"""Pure tariff arithmetic helpers."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def gross_decimal_from_net(net_value: object, vat_percent: object) -> Decimal | None:
    """Return the exact gross tariff as Decimal without binary-float conversion."""
    try:
        net = Decimal(str(net_value))
        vat = Decimal(str(vat_percent))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not net.is_finite() or not vat.is_finite() or net < 0 or not (0 <= vat <= 100):
        return None
    return net * (Decimal("1") + vat / Decimal("100"))


def gross_from_net(net_value: object, vat_percent: object) -> float | None:
    """Calculate gross value from a net value and VAT percentage.

    Returns None for missing or malformed inputs instead of inventing a value.
    """
    gross = gross_decimal_from_net(net_value, vat_percent)
    # Preserve tariff precision (up to six decimal places per kWh).
    # Monetary totals are rounded separately to cents in the ledger/sensors.
    return float(gross) if gross is not None else None


def accrued_annual_base_price(annual_gross: object, billing_start, now) -> Decimal:
    """Calculate annual base price accrued continuously from start to now.

    The interval is split at calendar-year boundaries so leap years are
    prorated with their actual 365/366-day length. This helper is shared by
    the live balance and forecast, keeping both values on the same time basis.
    """
    from datetime import datetime
    amount = Decimal(str(annual_gross or 0))
    if not amount.is_finite() or amount < 0:
        raise ValueError("annual base price must be a finite nonnegative amount")
    if not isinstance(billing_start, datetime) or not isinstance(now, datetime):
        raise TypeError("billing_start and now must be datetimes")
    if now <= billing_start:
        return Decimal("0.00")
    cursor = billing_start
    accrued = Decimal("0")
    while cursor < now:
        next_year = datetime(cursor.year + 1, 1, 1, tzinfo=cursor.tzinfo)
        segment_end = min(now, next_year)
        year_days = 366 if cursor.year % 4 == 0 and (cursor.year % 100 != 0 or cursor.year % 400 == 0) else 365
        # Billing proration follows local wall-clock elapsed time. The annual
        # denominator remains the actual Gregorian 365/366-day year length.
        seconds = Decimal(str((segment_end - cursor).total_seconds()))
        accrued += amount * seconds / Decimal(year_days * 86400)
        cursor = segment_end
    return accrued.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)



def tariff_intervals(contract, history, start, end):
    """Return effective tariffs over inclusive calendar dates; reject incomplete history."""
    from datetime import date, timedelta
    if end < start:
        return []
    stop = end + timedelta(days=1)
    if not history:
        return [(start, stop, contract)]
    tariffs = sorted(((date.fromisoformat(item["effective_from"]), item) for item in history), key=lambda entry: entry[0])
    previous = [entry for entry in tariffs if entry[0] <= start]
    if not previous or len({day for day, _ in tariffs}) != len(tariffs):
        raise ValueError("Incomplete tariff history")
    tariffs = [(start, previous[-1][1])] + [(day, item) for day, item in tariffs if start < day < stop]
    return [(day, following, tariff) for (day, tariff), following in zip(
        tariffs, [day for day, _ in tariffs[1:]] + [stop], strict=True
    )]


# Zero is valid for an existing free tariff, but not a new zero-price
# change on an ongoing contract. VAT (including zero percent) is independent.
FOLLOW_PRICE_FIELDS = {"base_price_net", "purchase_price_net", "feed_in_price_net", "feed_in_base_price_net"}


def valid_contract_end(contract):
    """Only a real, consistent date permits an explicit future zero price."""
    from datetime import date
    try:
        end = date.fromisoformat(str(contract["contract_end"]))
        start = contract.get("contract_start") or contract.get("billing_period_start")
        return not start or end >= date.fromisoformat(str(start))
    except (KeyError, ValueError, TypeError):
        return False


def normalize_next_period_tariff(contract):
    """Drop invalid legacy zero placeholders without altering current/history.

    Return the original object if nothing changes, allowing the startup path
    to persist only necessary changes. A real existing zero tariff can carry
    forward unchanged; malformed nonzero values remain validation errors.
    """
    pending = contract.get("next_period_tariff")
    if not pending or valid_contract_end(contract):
        return contract
    changes = pending.get("prices")
    if not isinstance(changes, dict):
        return contract
    valid = dict(changes)
    for key in FOLLOW_PRICE_FIELDS & changes.keys():
        raw = changes[key]
        if raw in (None, ""):
            continue
        try:
            value = Decimal(str(raw))
            current = Decimal(str(contract.get(key, 0)))
            if value.is_finite() and value == 0 and current.is_finite() and current > 0:
                valid.pop(key)
        except (InvalidOperation, ValueError, TypeError):
            continue
    if valid == changes:
        return contract
    updated = dict(contract)
    if valid:
        updated["next_period_tariff"] = {**pending, "prices": valid}
    else:
        updated.pop("next_period_tariff", None)
    return updated


def effective_next_prices(contract):
    """Validate complete next-period tariffs including unchanged current prices.

    Legacy absence of a base charge denotes zero; an explicit invalid amount
    or missing configured energy tariff must not be interpreted as zero.
    """
    from .settlement import TARIFF_FIELDS, contract_billing_directions
    contract = normalize_next_period_tariff(contract)
    current = {key: contract[key] for key in TARIFF_FIELDS if key in contract}
    directions = contract_billing_directions(contract)
    pending = contract.get("next_period_tariff") or {}
    changes = pending.get("prices", {})
    if not isinstance(changes, dict):
        raise ValueError("Invalid scheduled tariff")
    required = {"purchase_price_net" if d == "consumption" else "feed_in_price_net" for d in directions}
    if "consumption" in directions:
        required.add("base_price_net")
        current.setdefault("base_price_net", 0)
    for key, raw in changes.items():
        if key not in TARIFF_FIELDS:
            raise ValueError("Invalid scheduled tariff field")
        if raw not in (None, ""):
            current[key] = raw
    vat = current.get("vat_rate", 19)
    if gross_decimal_from_net(0, vat) is None:
        raise ValueError("Invalid VAT for next billing period")
    for key in (required | (set(current) - {"vat_rate"})):
        if gross_decimal_from_net(current.get(key), vat) is None:
            raise ValueError(f"Invalid next billing tariff: {key}")
    return current


def forecast_tariffs(contract, history, start):
    """Include a known future tariff without mutating measured cost history."""
    from datetime import date
    rows = [dict(row) for row in history or []]
    contract = normalize_next_period_tariff(contract)
    pending = contract.get("next_period_tariff")
    if not pending:
        return rows
    effective = date.fromisoformat(pending["effective_from"])
    if not rows:
        rows = [{**contract, "effective_from": min(start, date.fromisoformat(pending["previous_period_start"])).isoformat()}]
    earlier = [row for row in rows if date.fromisoformat(row["effective_from"]) < effective]
    if not earlier:
        raise ValueError("Missing preceding tariff")
    from .settlement import TARIFF_FIELDS
    changes = {}
    for key, raw in pending["prices"].items():
        if key not in TARIFF_FIELDS:
            raise ValueError("Invalid scheduled tariff field")
        if raw in (None, ""):
            continue
        if (gross_decimal_from_net(0, raw) if key == "vat_rate" else gross_decimal_from_net(raw, 0)) is None:
            raise ValueError("Invalid scheduled tariff")
        changes[key] = raw
    scheduled = {**max(earlier, key=lambda row: row["effective_from"]), **changes, "effective_from": effective.isoformat()}
    matches = [row for row in rows if row["effective_from"] == effective.isoformat()]
    if matches:
        if len(matches) != 1 or any(Decimal(str(matches[0].get(k, 19 if k == "vat_rate" else 0))) != Decimal(str(scheduled.get(k, 19 if k == "vat_rate" else 0))) for k in TARIFF_FIELDS):
            raise ValueError("Conflicting future tariff")
        return rows
    return sorted([*rows, scheduled], key=lambda row: row["effective_from"])


def projected_gross_energy_price(contract, history, start, end, as_of, direction):
    """Weight known prices by remaining local duration, not historic readings.

    The remaining energy model supplies a quantity rather than a daily curve.
    Uniform allocation is a forecast assumption only.
    """
    from datetime import datetime, time
    if direction not in ("consumption", "feed_in"):
        raise ValueError("Invalid forecast direction")
    key = "purchase_price_net" if direction == "consumption" else "feed_in_price_net"
    weighted = duration = Decimal(0)
    for first, stop, tariff in tariff_intervals(contract, history, start, end):
        a = max(as_of, datetime.combine(first, time.min, tzinfo=as_of.tzinfo))
        b = datetime.combine(stop, time.min, tzinfo=as_of.tzinfo)
        if b <= a:
            continue
        gross = gross_decimal_from_net(tariff.get(key, 0), tariff.get("vat_rate", 19))
        if gross is None:
            raise ValueError("Invalid future energy tariff")
        seconds = Decimal(str((b-a).total_seconds()))
        weighted += gross * seconds
        duration += seconds
    return weighted / duration if duration else Decimal(0)


def accounting_cutoff_fields(as_of):
    """Freeze a local accounting instant with its timezone for DST-safe replay."""
    if as_of is None:
        return {}
    result = {"accounting_as_of": as_of.isoformat()}
    zone = getattr(as_of.tzinfo, "key", None)
    if zone:
        result["accounting_timezone"] = zone
    return result


def accounting_cutoff(snapshot):
    """Read an optional cutoff; older archives retain full-day semantics."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    raw = snapshot.get("accounting_as_of")
    if raw is None:
        return None
    stamp = datetime.fromisoformat(raw)
    if snapshot.get("accounting_timezone"):
        if stamp.tzinfo is None:
            raise ValueError("Accounting timezone requires a timestamp offset")
        stamp = stamp.astimezone(ZoneInfo(snapshot["accounting_timezone"]))
    return stamp


def calendar_base_charge(tariff, start, stop, as_of=None):
    """Gross base charge for [start, stop), rounded once per tariff interval.

    Calendar years are prorated using actual days. With an explicit accounting
    instant the current local day is prorated by its elapsed fraction. Without
    a cutoff, closed intervals and legacy archives retain full-day semantics.
    Unlike the legacy forecast helper, this is not capped at one annual charge.
    """
    from datetime import date, datetime, time, timedelta, timezone
    from calendar import isleap
    if isinstance(as_of, str):
        as_of = datetime.fromisoformat(as_of)
    if as_of is not None and not isinstance(as_of, datetime):
        raise TypeError("Accounting cutoff must be a datetime")
    annual = gross_decimal_from_net(tariff.get("base_price_net", 0), tariff.get("vat_rate", 19))
    if annual is None:
        raise ValueError("Invalid base tariff")
    accrued = Decimal(0)
    while start < stop:
        boundary = min(date(start.year + 1, 1, 1), stop)
        days = Decimal((boundary - start).days)
        if as_of is not None:
            # Complete local days always cost one calendar-day share. The
            # current day's fraction uses real elapsed time (23/24/25 hours).
            day = as_of.date()
            days = Decimal(max(0, (min(boundary, day) - start).days))
            if start <= day < boundary:
                opening = datetime.combine(day, time.min, tzinfo=as_of.tzinfo)
                closing = datetime.combine(day + timedelta(days=1), time.min, tzinfo=as_of.tzinfo)
                instant = as_of
                if as_of.tzinfo is not None:
                    opening, closing, instant = (x.astimezone(timezone.utc) for x in (opening, closing, instant))
                days += Decimal(str((instant-opening).total_seconds())) / Decimal(str((closing-opening).total_seconds()))
        accrued += annual * days / Decimal(366 if isleap(start.year) else 365)
        start = boundary
    return accrued.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def annual_directional_base(tariff, direction):
    """Return the gross annual fee for the selected direction, as a magnitude.

    A legacy consumption base price never becomes a feed-in charge. Only the
    separately configured feed-in fee is eligible in that direction.
    """
    if direction not in ("consumption", "feed_in"):
        raise ValueError("Invalid billing direction")
    key = "base_price_net" if direction == "consumption" else "feed_in_base_price_net"
    value = gross_decimal_from_net(tariff.get(key, 0), tariff.get("vat_rate", 19))
    if value is None:
        raise ValueError("Invalid directional base tariff")
    return value


def directional_base_charge(tariff, direction, start, stop, as_of=None):
    """Signed contribution to costs/remuneration, rounded per tariff interval.

    A feed-in fee is deducted from the remuneration; it is not additional
    remuneration or an actual payment. Old tariffs lacking the new key have
    zero feed-in fee, even when their consumption price is nonzero.
    """
    if direction == "consumption":
        return calendar_base_charge(tariff, start, stop, as_of)
    if direction != "feed_in":
        raise ValueError("Invalid billing direction")
    return -calendar_base_charge({**tariff, "base_price_net": tariff.get("feed_in_base_price_net", 0)}, start, stop, as_of)


def billing_window(data, direction, today):
    """Resolve the actual reading anchor and inclusive cutoff, not a calendar-month approximation."""
    from calendar import monthrange
    from datetime import date, timedelta
    scope = data.get("vm_assignment_scopes", {}).get(direction)
    if scope:
        snapshot = scope["snapshot"]
        return date.fromisoformat(snapshot["period_start"]), min(today, date.fromisoformat(snapshot["period_end"]))
    if data.get("dated_contract_assignments", {}).get(direction):
        from .settlement import settlement_periods
        contract = data.get("vm_direction_contracts", {}).get(direction) or data
        marker = date.fromisoformat(data[f"{direction}_baseline_period_start"])
        period = settlement_periods(contract, marker).get("interim")
        if period is None:
            raise ValueError("Missing contractual billing period")
        return period[0], min(today, period[1])
    raw = (data.get(f"{direction}_baseline_period_start") or data.get("billing_period_start")
           or data.get("billing_start") or data.get("contract_start"))
    if not raw:
        return None, today
    start = date.fromisoformat(str(raw)[:10])
    # Never price energy from a baseline that predates its assigned contract.
    # A new opening reading is required; simply clipping the date would still
    # bill the earlier cumulative energy under the new tariff.
    if data.get("contract_start") and start < date.fromisoformat(str(data["contract_start"])[:10]):
        raise ValueError("Billing baseline precedes contract")
    duration = data.get("billing_period_months")
    if duration not in (None, ""):
        months = int(duration)
        if months < 1:
            raise ValueError("Invalid billing duration")
        year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
        month += 1
        today = min(today, date(year, month, min(start.day, monthrange(year, month)[1])) - timedelta(days=1))
    for key in ("billing_period_end", "billing_end", "contract_end"):
        if data.get(key):
            today = min(today, date.fromisoformat(str(data[key])[:10]))
    return start, today


def remaining_base_charge(contract, history, line, end, as_of):
    """Return the unaccrued tariff fees of an active billing line.

    Use cumulative interval rounding so the already charged and remaining
    amounts add up to the exact full-period charge, including today's fraction.
    """
    from datetime import date
    if as_of.date() > end:
        return Decimal("0.00")
    part = line["intervals"][-1]
    first = date.fromisoformat(part["start"])
    if date.fromisoformat(part["end"]) != as_of.date():
        return Decimal("0.00")
    intervals = tariff_intervals(contract, history, first, end)
    direction = line["direction"]
    full = sum((directional_base_charge(tariff, direction, a, b) for a,b,tariff in intervals), Decimal(0))
    difference = full - Decimal(part["base_amount"])
    return max(Decimal(0), difference) if direction == "consumption" else min(Decimal(0), difference)

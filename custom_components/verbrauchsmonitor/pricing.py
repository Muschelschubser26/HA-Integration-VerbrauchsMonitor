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
    return min(amount, accrued).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)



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


def calendar_base_charge(tariff, start, stop):
    """Gross base charge for [start, stop), rounded once per tariff interval.

    Calendar years are prorated using actual days. Unlike the legacy forecast
    helper, this is not capped at one year's charge for multi-year contracts.
    """
    from datetime import date
    from calendar import isleap
    annual = gross_decimal_from_net(tariff.get("base_price_net", 0), tariff.get("vat_rate", 19))
    if annual is None:
        raise ValueError("Invalid base tariff")
    accrued = Decimal(0)
    while start < stop:
        boundary = min(date(start.year + 1, 1, 1), stop)
        accrued += annual * Decimal((boundary - start).days) / Decimal(366 if isleap(start.year) else 365)
        start = boundary
    return accrued.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def billing_window(data, direction, today):
    """Resolve the actual reading anchor and inclusive cutoff, not a calendar-month approximation."""
    from calendar import monthrange
    from datetime import date, timedelta
    raw = (data.get(f"{direction}_baseline_period_start") or data.get("billing_period_start")
           or data.get("billing_start") or data.get("contract_start"))
    if not raw:
        return None, today
    start = date.fromisoformat(str(raw)[:10])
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

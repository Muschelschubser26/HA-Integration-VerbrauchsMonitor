"""Pure backend presentation values for live billing; never mutate archives."""
from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP


class MissingBillingData(ValueError):
    """A specifically verified missing billing input, not a generic failure."""

    def __init__(self, *fields):
        self.fields = fields
        super().__init__("Missing " + ", ".join(field.replace("_", " ") for field in fields))


def _seconds(start, end):
    if start.tzinfo is not None:
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    return Decimal(str((end - start).total_seconds()))


def billing_display(start: date, end: date, now: datetime, energy, base):
    """Use HA local calendar boundaries, actual elapsed seconds and exact cents.

    The average excludes bookings and one-off charges. A mean Gregorian month
    (365.2425/12 days) preserves the established fractional-month convention.
    The caller supplies financial line items calculated at this same instant.
    """
    opening = datetime.combine(start, time.min, tzinfo=now.tzinfo)
    closing = datetime.combine(end + timedelta(days=1), time.min, tzinfo=now.tzinfo)
    if closing <= opening:
        raise ValueError("Invalid display period")
    cutoff = max(opening, min(now, closing))
    elapsed = _seconds(opening, cutoff)
    total = _seconds(opening, closing)
    hundredths = (elapsed / total * 10000).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    months = (cutoff.year - start.year) * 12 + cutoff.month - start.month
    def anchor(n):
        year, month = divmod(start.year * 12 + start.month - 1 + n, 12)
        return datetime(year, month + 1, min(start.day, monthrange(year, month + 1)[1]), tzinfo=now.tzinfo)
    if anchor(months) > cutoff:
        months -= 1
    average = None if elapsed <= 0 else ((Decimal(str(energy)) + Decimal(str(base))) * Decimal('30.436875') * 86400 / elapsed).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    next_month = (now.date().replace(day=28) + timedelta(days=4)).replace(day=1)
    return {
        'vm_next_month': next_month.isoformat(),
        'vm_monthly_average': float(average) if average is not None else None,
        'vm_period_progress': {
            'elapsed_percent': float(hundredths / 100),
            'remaining_percent': float((10000 - hundredths) / 100),
            'months': months,
            'elapsed_days': float(_seconds(anchor(months), cutoff) / 86400),
            'remaining_days': float(_seconds(cutoff, closing) / 86400),
        },
    }


def power_display(consumption, feed_in):
    """Return the normalized feed-in magnitude and the existing color category."""
    feed = abs(feed_in) if feed_in is not None else None
    comparison = ''
    if feed is not None and feed > 0 and consumption is not None:
        difference = feed - consumption
        comparison = 'power-equal' if abs(difference) <= Decimal('.01') else 'power-higher' if difference > 0 else 'power-lower'
    return feed, comparison

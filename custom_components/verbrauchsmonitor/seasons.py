"""Global astronomical season calculation based on the HA location.

Season boundaries are the UTC instants of the March/June/September/December
solar events. The Meeus/USNO polynomial approximation is valid for years
1000–3000 and includes the periodic correction terms.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from functools import lru_cache

# JDE0 polynomial coefficients for March equinox, June solstice,
# September equinox and December solstice (Meeus, years 1000–3000).
_EVENT_COEFFICIENTS = (
    (2451623.80984, 365242.37404, 0.05169, -0.00411, -0.00057),
    (2451716.56767, 365241.62603, 0.00325, 0.00888, -0.00030),
    (2451810.21715, 365242.01767, -0.11575, 0.00337, 0.00078),
    (2451900.05952, 365242.74049, -0.06223, -0.00823, 0.00032),
)
_PERIODIC_TERMS = (
    (485, 324.96, 1934.136), (203, 337.23, 32964.467),
    (199, 342.08, 20.186), (182, 27.85, 445267.112),
    (156, 73.14, 45036.886), (136, 171.52, 22518.443),
    (77, 222.54, 65928.934), (74, 296.72, 3034.906),
    (70, 243.58, 9037.513), (58, 119.81, 33718.147),
    (52, 297.17, 150.678), (50, 21.02, 2281.226),
    (45, 247.54, 29929.562), (44, 325.15, 31555.956),
    (29, 60.93, 4443.417), (18, 155.12, 67555.328),
    (17, 288.79, 4562.452), (16, 198.04, 62894.029),
    (14, 199.76, 31436.921), (12, 95.39, 14577.848),
    (12, 287.11, 31931.756), (12, 320.81, 34777.259),
    (9, 227.73, 1222.114), (8, 15.45, 16859.074),
)


def _julian_day_to_utc(julian_day: float) -> datetime:
    """Convert a Julian day number to an aware UTC datetime."""
    unix_days = julian_day - 2440587.5
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(days=unix_days)


def _tt_offset(year,month):
    """Approximate TT−UTC; modern known leap-second era uses TAI+32.184s.

    For future/historical years use the standard polynomial approximation to
    delta-T. A civil-time approximation, not an observatory ephemeris.
    """
    if 2017 <= year <= 2026:
        return 69.184
    y=year+(month-.5)/12
    t=y-2000
    if 2005<=y<2050:
        return 62.92+0.32217*t+0.005589*t*t
    if 1986<=y<2005:
        return 63.86+0.3345*t-0.060374*t*t+0.0017275*t**3+0.000651814*t**4+0.00002373599*t**5
    if 2050<=y<2150:
        return -20+32*((y-1820)/100)**2-0.5628*(2150-y)
    if 1900<=y<1920:
        t=y-1900
        return -2.79+1.494119*t-0.0598939*t*t+0.0061966*t**3-0.000197*t**4
    if 1920<=y<1941:
        t=y-1920
        return 21.20+0.84493*t-0.076100*t*t+0.0020936*t**3
    if 1941<=y<1961:
        t=y-1950
        return 29.07+0.407*t-t*t/233+t**3/2547
    if 1961<=y<1986:
        t=y-1975
        return 45.45+1.067*t-t*t/260-t**3/718
    return -20+32*((y-1820)/100)**2


@lru_cache(maxsize=32)
def _season_event(year: int, event_index: int) -> datetime:
    """Return one astronomical season boundary as a UTC datetime."""
    if not 1000 <= year <= 3000:
        raise ValueError("Astronomical season calculation supports years 1000–3000")
    y = (year - 2000) / 1000
    c = _EVENT_COEFFICIENTS[event_index]
    jde0 = c[0] + c[1] * y + c[2] * y**2 + c[3] * y**3 + c[4] * y**4
    t = (jde0 - 2451545.0) / 36525
    w = math.radians(35999.373 * t - 2.47)
    delta_lambda = 1 + 0.0334 * math.cos(w) + 0.0007 * math.cos(2 * w)
    s = sum(a * math.cos(math.radians(b + c_ * t)) for a, b, c_ in _PERIODIC_TERMS)
    return _julian_day_to_utc(jde0 + (0.00001 * s) / delta_lambda) - timedelta(seconds=_tt_offset(year,(3,6,9,12)[event_index]))


def astronomical_season(now: datetime, latitude: float) -> str:
    """Return spring/summer/autumn/winter for either hemisphere.

    The latitude sign selects the hemisphere. At the equator, the northern
    astronomical convention is used deterministically.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if not math.isfinite(float(latitude)) or not -90 <= float(latitude) <= 90:
        raise ValueError("latitude must be between -90 and 90 degrees")
    instant = now.astimezone(timezone.utc)
    if not 1000 <= instant.year <= 3000:
        raise ValueError("Astronomical season calculation supports years 1000–3000")
    events = []
    for year in (instant.year - 1, instant.year, instant.year + 1):
        if 1000 <= year <= 3000:
            for index, season in enumerate(("spring", "summer", "autumn", "winter")):
                events.append((_season_event(year, index), season))
    north_season = max((item for item in events if item[0] <= instant), key=lambda item: item[0], default=(instant,"winter"))[1]
    if float(latitude) >= 0:
        return north_season
    return {"spring": "autumn", "summer": "winter", "autumn": "spring", "winter": "summer"}[north_season]


def current_ha_season(hass, now: datetime) -> str:
    """Resolve the current global astronomical season from HA core location."""
    latitude = getattr(hass.config, "latitude", None)
    longitude = getattr(hass.config, "longitude", None)
    if latitude is None or longitude is None:
        raise ValueError("Home Assistant location coordinates are not configured")
    # Longitude is validated as part of the location configuration even
    # though the global astronomical event is an absolute UTC instant.
    if not -180 <= float(longitude) <= 180:
        raise ValueError("Home Assistant longitude is invalid")
    return astronomical_season(now, float(latitude))


def next_season_event(now):
    """Return one upcoming UTC boundary, with no periodic polling."""
    instant=now.astimezone(timezone.utc)
    return min((event for year in (instant.year,instant.year+1) if 1000<=year<=3000
                for i in range(4) if (event:=_season_event(year,i))>instant), default=None)

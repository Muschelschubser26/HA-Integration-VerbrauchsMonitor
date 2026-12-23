"""Deterministic, direction-specific annual and monthly forecasts.

Manual journal and Recorder samples are evaluated independently per meter and
direction. Seasonal models normalize historical or solar profiles to observed
energy. Missing evidence is excluded, never silently replaced by zero.
"""
from __future__ import annotations
from collections import defaultdict
from itertools import pairwise
from datetime import date, datetime, time, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def season_for_month(month: int, hemisphere: str = "north") -> str:
    """Return the meteorological month group for the selected hemisphere."""
    north = {
        1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
        6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn",
        11: "autumn", 12: "winter",
    }
    if hemisphere not in ("north", "south"):
        raise ValueError("hemisphere must be 'north' or 'south'")
    if month not in range(1, 13):
        raise ValueError("month must be between 1 and 12")
    return north[month if hemisphere == "north" else ((month + 5) % 12) + 1]


def _history_points(samples, today, local_timezone, as_of):
    """Normalize a single counter series without merging different installations."""
    parsed = {}
    for timestamp, raw_value in samples or []:
        try:
            if isinstance(timestamp, datetime):
                when = timestamp
            elif isinstance(timestamp, (int, float)):
                when = datetime.fromtimestamp(timestamp, tz=timezone.utc)
            else:
                when = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            when = when.astimezone(timezone.utc)
            local_when = when.astimezone(local_timezone) if local_timezone else when
            if local_when.date() > today or (as_of is not None and when > as_of):
                continue
            value = raw_value if isinstance(raw_value, Decimal) else Decimal(str(raw_value))
            if value.is_finite() and value >= 0:
                parsed[when] = value
        except (TypeError, ValueError, ArithmeticError):
            continue
    return sorted(parsed.items())


def evaluate_history(samples, *, today: date, minimum_months: int = 12, max_interval_days: int = 14, local_timezone=None, as_of: datetime | None = None, segments=None) -> dict:
    """Evaluate cumulative counter samples without inventing missing values.

    Samples are ``(timestamp, value)`` pairs. Duplicate timestamps are
    collapsed, decreases are treated as meter resets/invalid intervals, and
    long intervals reduce coverage and plausibility. Up to 35 days can be
    accepted for a manual reading, but only within one calendar month.
    """
    # Segments carry independently measured physical counters. The same instant
    # can close one counter and open another with an entirely different value.
    # Never calculate an energy delta across those boundaries or missing data.
    series = [_history_points(group, today, local_timezone, as_of)
              for group in (segments if segments is not None else [samples])]
    series = sorted((group for group in series if group), key=lambda group: group[0][0])
    if any(left[-1][0] > right[0][0] for left, right in zip(series, series[1:])):
        raise ValueError("Overlapping physical forecast evidence")
    sample_count = sum(map(len, series))
    interval_count = sample_count - len(series)
    if not interval_count:
        return {"usable": False, "history_months": 0, "coverage_percent": 0, "gap_days_max": 0, "monthly_daily_kwh": {}, "sample_count": sample_count, "quality": 0}
    first, last = series[0][0][0], series[-1][-1][0]
    span_days = max(0.0, (last - first).total_seconds() / 86400)
    local_first = first.astimezone(local_timezone) if local_timezone else first
    local_last = last.astimezone(local_timezone) if local_timezone else last
    history_months = max(0, (local_last.year - local_first.year) * 12 + local_last.month - local_first.month - (local_last.day < local_first.day))
    valid_days = 0.0
    gap_days_max = max(((right[0][0] - left[-1][0]).total_seconds() / 86400
                        for left, right in zip(series, series[1:])), default=0.0)
    monthly_energy = defaultdict(Decimal)
    monthly_days = defaultdict(float)
    years_by_month = defaultdict(set)
    complete_month_candidates = defaultdict(Decimal)
    candidate_seconds = defaultdict(float)
    day_energy=defaultdict(Decimal)
    day_seconds=defaultdict(float)
    invalid = 0
    for (t1, v1), (t2, v2) in (interval for group in series for interval in pairwise(group)):
        duration = t2 - t1
        seconds = duration.total_seconds()
        days = seconds / 86400
        if days <= 0:
            continue
        gap_days_max = max(gap_days_max, days)
        delta = v2 - v1
        if delta < 0:
            invalid += 1
            continue
        # A cumulative interval is attributed to its midpoint month. This is
        # intentionally conservative; intervals crossing a month boundary
        # are not artificially split without intermediate readings.
        if days > max_interval_days:
            continue
        midpoint = t1 + duration / 2
        local_midpoint = midpoint.astimezone(local_timezone) if local_timezone else midpoint
        # Long intervals are evidence only if they belong to one calendar month.
        # Never invent a monthly split from a sparse meter reading.
        left = t1.astimezone(local_timezone) if local_timezone else t1
        right = (t2 - timedelta(microseconds=1)).astimezone(local_timezone) if local_timezone else t2 - timedelta(microseconds=1)
        same_month = (left.year, left.month) == (right.year, right.month)
        # Exact within-day intervals only. Crossing midnight without a
        # boundary reading cannot be assigned to either day.
        if left.date()==right.date():
            day_energy[left.date()]+=delta
            day_seconds[left.date()]+=seconds
        if days > 14 and not same_month:
            continue
        # Independent validation uses only completely observed months. No
        # interpolation and no scaled partial totals are accepted as actuals.
        if same_month:
            month_key = left.date().replace(day=1).isoformat()
            complete_month_candidates[month_key] += delta
            candidate_seconds[month_key] += seconds
        key = local_midpoint.month
        monthly_energy[key] += delta
        monthly_days[key] += days
        years_by_month[key].add(local_midpoint.year)
        if days <= max_interval_days:
            valid_days += days
    coverage = min(100.0, valid_days / max(span_days, 1.0) * 100)
    distinct_months = len(monthly_energy)
    plausible_ratio = max(0.0, 1 - invalid / max(interval_count, 1))
    gap_factor = 1.0 if gap_days_max <= 14 else max(0.0, 1 - (gap_days_max - 14) / 90)
    quality = int(round(coverage * 0.45 + plausible_ratio * 100 * 0.35 + gap_factor * 100 * 0.20))
    daily = {str(month): float(monthly_energy[month] / Decimal(str(monthly_days[month]))) for month in monthly_energy if monthly_days[month] > 0}
    two_cycle_months = sum(1 for years in years_by_month.values() if len(years) >= 2)
    enough = history_months >= minimum_months and coverage >= 50 and distinct_months >= 6 and invalid == 0
    complete = {}
    tz = local_timezone or timezone.utc
    for month_key, energy in complete_month_candidates.items():
        month_start = date.fromisoformat(month_key)
        next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        seconds = (datetime.combine(next_month, time.min, tzinfo=tz).astimezone(timezone.utc)
                   - datetime.combine(month_start, time.min, tzinfo=tz).astimezone(timezone.utc)).total_seconds()
        if abs(candidate_seconds[month_key] - seconds) < 1e-6:
            complete[month_key] = str(energy)
    from .historical_profile import complete_days
    profile=complete_days(day_energy,day_seconds,tz,today)
    return {"daily_profile":profile,"usable": enough, "history_months": history_months, "coverage_percent": round(coverage, 1), "gap_days_max": round(gap_days_max, 1), "monthly_daily_kwh": daily, "sample_count": sample_count, "quality": quality, "distinct_months": distinct_months, "two_cycle_months": two_cycle_months, "complete_month_energy": complete}


def seasonal_energy_projection(*, current_reading, baseline_reading, period_start: str,
                                today: date, period_months: int, history: dict,
                                season: str | None = None, hemisphere: str = "north",
                                direction: str = "consumption", latitude: float | None = None,
                                longitude: float | None = None, timezone_info=None,
                                orientations: list[str] | None = None,
                                as_of: datetime | None = None,
                                period_end_override: str | None = None) -> Decimal | None:
    """Legacy standalone absolute-rate projection (not used by live forecasts).

    Runtime forecasts use the observed-period-normalized ``_calendar_profile``.
    The measured counter delta is authoritative through ``as_of``. For the
    remainder, historical calendar-month rates are shaped by season and local
    solar geometry. When an aware ``as_of`` is supplied, only the remaining
    fraction of the current day is projected; the current day is never counted
    twice and the complete final billing day is included.
    """
    months = int(period_months or 12)
    history_months = int(history.get("history_months", 0))
    rates = history.get("monthly_daily_kwh") or {}
    if history_months < 12 or not rates or not history.get("usable", False):
        return None
    if history_months >= 24 and int(history.get("two_cycle_months", 0)) < 10:
        return None
    start = date.fromisoformat(str(period_start)[:10])
    observed = max(Decimal("0"), Decimal(str(current_reading)) - Decimal(str(baseline_reading or 0)))
    end_month_index = start.year * 12 + start.month - 1 + months
    period_end = (date.fromisoformat(str(period_end_override)[:10])
                  if period_end_override else
                  date(end_month_index // 12, end_month_index % 12 + 1, 1) - timedelta(days=1))
    end_month = period_end + timedelta(days=1)
    if as_of is not None and as_of.tzinfo is not None:
        projection_today = as_of.date()
        current_midnight = datetime.combine(projection_today, time.min, tzinfo=as_of.tzinfo)
        next_midnight = datetime.combine(projection_today + timedelta(days=1), time.min, tzinfo=as_of.tzinfo)
        day_seconds = (next_midnight.astimezone(timezone.utc) - current_midnight.astimezone(timezone.utc)).total_seconds()
        remaining_seconds = (next_midnight.astimezone(timezone.utc) - as_of.astimezone(timezone.utc)).total_seconds()
        current_day_fraction = max(0.0, min(1.0, remaining_seconds / day_seconds)) if day_seconds > 0 else 0.0
    else:
        projection_today = today
        current_day_fraction = 1.0
    if projection_today > period_end:
        return observed

    season_order = ("spring", "summer", "autumn", "winter")
    calendar_season_by_month = {month: season_for_month(month, hemisphere) for month in range(1, 13)}
    current_calendar_season = calendar_season_by_month[projection_today.month]
    selected_season = season if season in season_order else current_calendar_season
    season_shift = (season_order.index(selected_season) - season_order.index(current_calendar_season)) % 4
    seasonal_rates = {}
    for season_name in season_order:
        month_values = [Decimal(str(rates[str(month)])) for month, mapped in calendar_season_by_month.items()
                        if mapped == season_name and str(month) in rates]
        if month_values:
            seasonal_rates[season_name] = sum(month_values, Decimal("0")) / Decimal(len(month_values))

    projected = observed
    cursor = date(projection_today.year, projection_today.month, 1)
    while cursor < end_month:
        month_start = max(cursor, projection_today)
        month_end = min(
            date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1),
            end_month,
        )
        calendar_season = calendar_season_by_month[cursor.month]
        shifted_season = season_order[(season_order.index(calendar_season) + season_shift) % 4]
        monthly_rate = Decimal(str(rates[str(cursor.month)])) if str(cursor.month) in rates else seasonal_rates.get(calendar_season)
        if monthly_rate is None:
            return None
        seasonal_rate = seasonal_rates.get(shifted_season, monthly_rate)
        base_rate = monthly_rate * Decimal("0.75") + seasonal_rate * Decimal("0.25")
        for offset in range(max(0, (month_end - month_start).days)):
            day = month_start + timedelta(days=offset)
            fraction = current_day_fraction if day == projection_today else 1.0
            if fraction <= 0:
                continue
            solar_factor = 1.0
            if latitude is not None and longitude is not None and timezone_info is not None:
                from .forecast_model import historical_solar_adjustment
                solar_factor = historical_solar_adjustment(
                    day, direction=direction, latitude=float(latitude),
                    longitude=float(longitude), timezone_info=timezone_info,
                    orientations=orientations,
                )
            projected += base_rate * Decimal(str(solar_factor)) * Decimal(str(fraction))
        cursor = month_end
    return max(observed, projected)



def calendar_season_projection(*, observed_energy, today: date, period_end: date,
                               history: dict, hemisphere: str = "north",
                               as_of: datetime | None = None) -> Decimal | None:
    """Legacy standalone absolute-rate model without a billing start argument.

    Runtime forecasts use the observed-period-normalized ``_calendar_profile``.
    Unlike the monthly/solar model, this model uses only the historical average
    daily energy of the matching calendar season. It requires at least 12 months
    of usable history and never substitutes missing seasonal evidence with zero.
    """
    if not history.get("usable") or int(history.get("history_months", 0)) < 12:
        return None
    rates = history.get("monthly_daily_kwh") or {}
    if not rates or period_end < today:
        return None
    season_rates: dict[str, list[Decimal]] = defaultdict(list)
    for month_text, raw_rate in rates.items():
        try:
            month = int(month_text)
            rate = Decimal(str(raw_rate))
        except (TypeError, ValueError, ArithmeticError):
            continue
        if month not in range(1, 13) or not rate.is_finite() or rate < 0:
            continue
        season_rates[season_for_month(month, hemisphere)].append(rate)
    if not season_rates:
        return None
    # Require evidence for every season that will be projected.
    remaining_fraction = Decimal("1")
    if as_of is not None and as_of.tzinfo is not None:
        local_now = as_of
        midnight = datetime.combine(local_now.date(), time.min, tzinfo=local_now.tzinfo)
        next_midnight = datetime.combine(local_now.date() + timedelta(days=1), time.min, tzinfo=local_now.tzinfo)
        total = (next_midnight.astimezone(timezone.utc) - midnight.astimezone(timezone.utc)).total_seconds()
        left = (next_midnight.astimezone(timezone.utc) - local_now.astimezone(timezone.utc)).total_seconds()
        remaining_fraction = Decimal(str(max(0.0, min(1.0, left / total)))) if total else Decimal("0")
    projected = Decimal(str(max(0.0, float(observed_energy))))
    cursor = today
    while cursor <= period_end:
        season_name = season_for_month(cursor.month, hemisphere)
        values = season_rates.get(season_name)
        if not values:
            return None
        daily_rate = sum(values, Decimal("0")) / Decimal(len(values))
        fraction = remaining_fraction if cursor == today else Decimal("1")
        projected += daily_rate * fraction
        cursor += timedelta(days=1)
    return projected



def _calendar_profile(*, start, end, as_of, observed, history, hemisphere,
                      monthly, direction, latitude=None, longitude=None,
                      timezone_info=None, orientations=None, season=None):
    """Normalize historical rates to actual energy over the observed calendar.

    Return future daily energy or None when any relevant season is unknown.
    A genuine zero rate is valid; missing evidence is never zero. The runtime
    uses calendar seasons for rates, independent of the astronomical UI label.
    """
    if not history.get("usable") or int(history.get("history_months", 0)) < 12:
        return None
    if int(history.get("history_months", 0)) >= 24 and int(history.get("two_cycle_months", 0)) < 10:
        return None
    rates = {}
    for key, raw in (history.get("monthly_daily_kwh") or {}).items():
        month, value = int(key), Decimal(str(raw))
        if 1 <= month <= 12 and value.is_finite() and value >= 0:
            rates[month] = value
    seasons = defaultdict(list)
    for month, value in rates.items():
        seasons[season_for_month(month, hemisphere)].append(value)
    means = {key: sum(values, Decimal(0))/len(values) for key, values in seasons.items()}
    # Explicit date-only legacy callers can supply a scenario season. Live
    # aware calls must not shift meteorological months by an astronomical label.
    order = ("spring", "summer", "autumn", "winter")
    shift = 0
    if as_of.tzinfo is None and season in order and monthly:
        shift = (order.index(season) - order.index(season_for_month((as_of-timedelta(microseconds=1)).month, hemisphere))) % 4
    profile_months, profile_seasons = {}, {}
    if history.get("daily_profile"):
        from .historical_profile import model_rates, season_id
        profile_tz=as_of.tzinfo or timezone.utc
        try:
            profile_months,profile_seasons=model_rates(history["daily_profile"],profile_tz,hemisphere)
        except (ValueError,TypeError,ArithmeticError,KeyError):
            pass
    past = Decimal(0)
    future = {}
    cursor = start
    while cursor <= end:
        if cursor < as_of.date():
            fraction = Decimal(1)
        elif cursor > as_of.date():
            fraction = Decimal(0)
        else:
            a = datetime.combine(cursor, time.min, tzinfo=as_of.tzinfo)
            b = datetime.combine(cursor + timedelta(days=1), time.min, tzinfo=as_of.tzinfo)
            if as_of.tzinfo is not None:
                elapsed = (as_of.astimezone(timezone.utc)-a.astimezone(timezone.utc)).total_seconds()
                duration = (b.astimezone(timezone.utc)-a.astimezone(timezone.utc)).total_seconds()
            else:
                elapsed, duration = (as_of-a).total_seconds(), 86400
            fraction = Decimal(str(max(0.0, min(1.0, elapsed/duration))))
        name = season_for_month(cursor.month, hemisphere)
        seasonal = means.get(name)
        if seasonal is None:
            return None
        rate = seasonal
        if monthly:
            # Missing month falls back to actual evidence from its own season.
            shifted = means.get(order[(order.index(name)+shift)%4], seasonal)
            rate = rates.get(cursor.month, seasonal)*Decimal("0.75") + shifted*Decimal("0.25")
            if latitude is not None and longitude is not None and timezone_info is not None:
                from .forecast_model import historical_solar_adjustment
                rate *= Decimal(str(historical_solar_adjustment(cursor, direction=direction, latitude=latitude,
                    longitude=longitude, timezone_info=timezone_info, orientations=orientations)))
        if profile_months and cursor.month in profile_months:
            from .historical_profile import season_id
            observed_season=profile_seasons.get(season_id(cursor,profile_tz,hemisphere))
            empirical=profile_months[cursor.month]
            if observed_season is not None:
                empirical=empirical*Decimal("0.75")+observed_season*Decimal("0.25")
            rate=rate*Decimal("0.75")+empirical*Decimal("0.25")
        past += rate*fraction
        if fraction < 1:
            future[cursor] = rate*(1-fraction)
        cursor += timedelta(days=1)
    if past <= 0:
        return None
    scale = observed/past
    return {day: rate*scale for day, rate in future.items()}


def calibrate_model_weights(history, *, direction, latitude, longitude, local_timezone,
                            orientations=None, hemisphere="north"):
    """Return historical model errors from disjoint training/anchor/target months.

    Train on 12 fully observed months, normalize using the next three, then
    predict the following month. Require at least three comparable targets;
    otherwise keep the original evidence-based weighting. These are replay
    errors, not immutable live forecasts or an accuracy guarantee.
    """
    if not history.get("usable") or latitude is None or longitude is None or local_timezone is None:
        return {}
    from .forecast_model import profile_adjusted_projection
    actuals = {date.fromisoformat(key): Decimal(str(value))
               for key, value in history.get("complete_month_energy", {}).items()}
    def move_month(day, offset):
        index = day.year * 12 + day.month - 1 + offset
        return date(index // 12, index % 12 + 1, 1)
    errors = defaultdict(Decimal)
    actual_total = Decimal(0)
    count = 0
    for target in sorted(actuals)[-12:]:
        months = [move_month(target, offset) for offset in range(-15, 0)]
        if any(month not in actuals for month in months):
            continue
        train, anchor = months[:12], months[12:]
        observed = sum((actuals[month] for month in anchor), Decimal(0))
        actual = actuals[target]
        # Zero is valid, but an entirely zero validation interval carries no
        # evidence about the relative shape of seasonal forecasts.
        if observed <= 0:
            continue
        rates = {str(month.month): str(actuals[month] / (move_month(month, 1) - month).days)
                 for month in train}
        end = move_month(target, 1) - timedelta(days=1)
        as_of = datetime.combine(target, time.min, tzinfo=local_timezone)
        common = dict(start=anchor[0], end=end, as_of=as_of, observed=observed,
                      history={"usable": True, "history_months": 12, "monthly_daily_kwh": rates},
                      hemisphere=hemisphere, direction=direction)
        monthly = _calendar_profile(**common, monthly=True, latitude=latitude, longitude=longitude,
            timezone_info=local_timezone, orientations=orientations)
        seasonal = _calendar_profile(**common, monthly=False)
        if monthly is None or seasonal is None:
            continue
        solar = profile_adjusted_projection(observed_energy=float(observed), elapsed_days=(target-anchor[0]).days,
            remaining_days=(end-target).days+1, today=target, direction=direction,
            latitude=latitude, longitude=longitude, timezone_info=local_timezone,
            orientations=orientations, now=as_of)
        predictions = {"historical_monthly_seasonal": sum(monthly.values(), Decimal(0)),
                       "calendar_season": sum(seasonal.values(), Decimal(0)),
                       "solar_profile": max(Decimal(0), Decimal(str(solar))-observed)}
        for model, predicted in predictions.items():
            errors[model] += abs(predicted - actual)
        actual_total += actual
        count += 1
    if count < 3 or actual_total <= 0:
        return {}
    return {"count": count, "relative_error": {model: float(error / actual_total) for model, error in errors.items()}}


# Bump when replay logic or its model dependencies change. This cache is only
# a derived optimisation, never billing or measurement evidence.
CALIBRATION_CACHE_VERSION = 1


def _calibration_timezone_identity(tz):
    """Fingerprint standard timezone rules; unknown rules disable reuse."""
    from hashlib import sha256
    from zoneinfo import ZoneInfo, TZPATH
    from pathlib import Path
    if isinstance(tz, timezone):
        return ("fixed", str(tz), tz.utcoffset(None).total_seconds())
    if not isinstance(tz, ZoneInfo) or not tz.key:
        return None
    for root in TZPATH:
        try:
            return (tz.key, sha256((Path(root) / tz.key).read_bytes()).hexdigest())
        except OSError:
            continue
    try:
        from importlib.resources import files
        data = files("tzdata.zoneinfo").joinpath(*tz.key.split("/")).read_bytes()
        return (tz.key, sha256(data).hexdigest())
    except (ImportError, OSError):
        return None


def cached_model_calibration(history, *, cache=None, direction, latitude, longitude,
                             local_timezone, orientations=None, hemisphere="north"):
    """Return replay, disposable cache, hit; reuse exact inputs only.

    Complete-month evidence is recomputed from authoritative measurements on
    each history refresh. Corrections, gaps, configuration and timezone/model
    changes therefore invalidate affected replay results without a DB migration.
    """
    from hashlib import sha256
    from math import isfinite
    import json
    def digest(value):
        return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                 allow_nan=False).encode()).hexdigest()
    tz = _calibration_timezone_identity(local_timezone)
    key = digest([CALIBRATION_CACHE_VERSION, bool(history.get("usable")),
                  history.get("complete_month_energy", {}), direction, latitude,
                  longitude, tz, orientations, hemisphere]) if tz is not None else None
    if key is not None and isinstance(cache, dict) and cache.get("key") == key:
        value = cache.get("value")
        try:
            valid = isinstance(value, dict) and (not value or (
                set(value) == {"count", "relative_error"} and type(value["count"]) is int
                and value["count"] >= 3 and set(value["relative_error"]) == {
                    "historical_monthly_seasonal", "calendar_season", "solar_profile"}
                and all(type(v) in (int, float) and isfinite(v) and v >= 0
                        for v in value["relative_error"].values())))
            if valid and digest(value) == cache.get("checksum"):
                return value, cache, True
        except (TypeError, ValueError, OverflowError, AttributeError):
            pass
    result = calibrate_model_weights(history, direction=direction, latitude=latitude,
                                     longitude=longitude, local_timezone=local_timezone,
                                     orientations=orientations, hemisphere=hemisphere)
    return result, ({"key": key, "value": result, "checksum": digest(result)}
                    if key is not None else None), False


def reliability_score(*, history: dict, method: str) -> dict:
    """Return a deterministic, evidence-based reliability score.

    Missing or insufficient history is omitted. The active A/B aggregate is
    provided by forecast_model and does not penalize its absence.
    """
    history_months = int(history.get("history_months", 0) or 0)
    sample_count = int(history.get("sample_count", 0) or 0)
    usable = bool(history.get("usable"))
    coverage = float(history.get("coverage_percent", 0) or 0)
    if not usable or history_months < 12 or sample_count < 2 or coverage < 50:
        return {
            "forecast_reliability_percent": None,
            "forecast_reliability_level": None,
            "forecast_reliability_basis": "insufficient_history",
            "forecast_history_months": history_months,
            "forecast_reliability_available": False,
        }

    length_score = min(100.0, history_months / 24 * 100)
    interval_days = float(history.get("gap_days_max", 999) or 999)
    interval_score = 100.0 if interval_days <= 7 else max(0.0, 100.0 - (interval_days - 7) * 1.5)
    plausibility_score = max(0.0, min(100.0, float(history.get("quality", 0) or 0)))
    method_score = 100.0 if method == "seasonal_24m" else 90.0 if method == "seasonal_12m" else 65.0
    evidence = (
        length_score * 0.20
        + coverage * 0.25
        + interval_score * 0.15
        + plausibility_score * 0.20
        + method_score * 0.20
    )
    # Reflect the evidence directly; there is no artificial score floor.
    score = round(max(0.0, min(100.0, evidence)), 1)
    level = "high" if score >= 80 else "medium" if score >= 50 else "low"
    return {
        "forecast_reliability_percent": score,
        "forecast_reliability_level": level,
        "forecast_reliability_basis": "history_length_coverage_intervals_plausibility_method",
        "forecast_history_months": history_months,
        "forecast_reliability_available": True,
    }



def initial_reliability_state(*, now: datetime | None = None) -> dict:
    """Return an empty legacy-compatible state; no score is initialized."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return {"score": None, "last_evaluated": current.astimezone(timezone.utc).isoformat()}


def update_reliability_state(state: dict | None, *, history: dict, method: str,
                             now: datetime | None = None, interval_hours: int = 1,
                             max_change_per_day: float = 1.0) -> dict:
    """Recompute reliability directly from evidence; ignore legacy stored scores."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    result = reliability_score(history=history, method=method)
    updated = {"score": result["forecast_reliability_percent"], "last_evaluated": current.isoformat()}
    # The one-time installation seed is independent from measured reliability
    # and must survive every hourly/daily evidence refresh.
    if state and state.get("initial_score") is not None:
        updated["initial_score"] = state["initial_score"]
        if state.get("initial_score_created_at"):
            updated["initial_score_created_at"] = state["initial_score_created_at"]
    return updated


def apply_advance_recommendation_limit(*, result: dict, reliability: dict, history: dict) -> dict:
    """Limit the recommended advance relative to the established contract value.

    The unbounded calculated requirement remains available for transparency.
    Limits are applied independently for each meter and direction.
    """
    from copy import deepcopy

    updated = deepcopy(result)
    required = Decimal(str(result.get("recommended_monthly_advance_eur", 0) or 0))
    configured = Decimal(str(result.get("configured_monthly_advance_eur", 0) or 0))
    months = int(history.get("history_months", 0) or 0)
    score = int(reliability.get("forecast_reliability_percent", 0) or 0)

    if months >= 24 and score >= 90:
        limit = Decimal("75.00")
    elif months >= 12 and score >= 80:
        limit = Decimal("50.00")
    else:
        limit = Decimal("30.00")

    # Without a configured advance there is no meaningful baseline to limit
    # against. Keep the calculated value and expose that no limit was applied.
    if configured <= 0:
        recommended = required
        applied = False
        effective_limit = Decimal("0.00")
    else:
        difference = required - configured
        bounded_difference = max(-limit, min(limit, difference))
        recommended = max(Decimal("0.00"), configured + bounded_difference)
        applied = recommended != required
        effective_limit = limit

    updated["recommended_monthly_advance_eur"] = float(recommended.quantize(CENT, rounding=ROUND_HALF_UP))
    updated["uncapped_monthly_advance_eur"] = float(required.quantize(CENT, rounding=ROUND_HALF_UP))
    updated["advance_recommendation_limit_eur"] = float(effective_limit)
    updated["advance_recommendation_limit_applied"] = applied
    updated["advance_recommendation_history_months"] = months
    updated["advance_recommendation_reliability_percent"] = score
    return updated

def advance_recommendation(direction, signed_balance, future_scheduled, months_remaining):
    """Convert a signed account forecast into one replacement monthly plan."""
    signed_balance = Decimal(str(signed_balance))
    future_scheduled = Decimal(str(future_scheduled))
    # A new monthly advance replaces the remaining plan. Adding only the
    # uncovered shortfall would underpay, and clipping a surplus to zero would
    # discard a possible reduction. Convert the account sign back to the
    # direction-specific payment requirement and remove the old plan.
    remaining_payment_requirement = max(
        Decimal("0"), future_scheduled + (-signed_balance if direction == "consumption" else signed_balance)
    )
    planned_average = (future_scheduled / Decimal(months_remaining)).quantize(CENT, rounding=ROUND_HALF_UP) if months_remaining else Decimal("0.00")
    target = (remaining_payment_requirement / Decimal(months_remaining)).quantize(CENT, rounding=ROUND_HALF_UP) if months_remaining else Decimal("0.00")
    recommendation_available = months_remaining >= 2 and target != planned_average
    monthly_target = target if recommendation_available else Decimal("0.00")
    return {
        "recommended_monthly_advance_eur": float(monthly_target),
        "planned_remaining_monthly_average_eur": float(planned_average),
        "recommended_monthly_advance_change_eur": float(target - planned_average) if recommendation_available else None,
        "advance_recommendation_minimum_eur": 0.0,
        "advance_recommendation_final_period_protection": months_remaining < 2,
        "forecast_recommendation_available": recommendation_available,
        "forecast_recommendation_unavailable_reason": (
            "final_payment_period" if months_remaining < 2 else
            "no_remaining_payment_gap" if target == planned_average else None
        ),
    }


def calculate_forecast(*, direction: str, current_reading, baseline_reading,
                       period_start: str, today: date, price_net,
                       vat_rate=19, annual_base_price_net=0,
                       monthly_advance_net=0, feed_in_monthly_advance_net=0,
                       period_months=12, history=None, booked_advances=0,
                       future_scheduled_advances=0, season=None, hemisphere="north",
                       accrued_extra_charges=0, latitude=None, longitude=None,
                       local_timezone=None, feed_in_directions=None,
                       as_of: datetime | None = None, period_end_override: str | None = None,
                       additional_payments=0, credits=0, corrections=0,
                       actual_line=None, remaining_base_override=None, planned_elapsed_advances=None,
                       linear_only=False, project_remaining_energy=True, remaining_gross_price=None,
                       remaining_tariffs=None, period_references=None) -> dict:
    """Return a full-period forecast, including all time and account adjustments.

    ``as_of`` is the exact local instant represented by the current meter
    reading. The forecast covers the remaining part of that day through the
    final billing day, without dropping or double-counting a calendar day.
    """
    if direction not in ("consumption", "feed_in"):
        raise ValueError("Ungültiger Abrechnungsbereich")
    current, baseline = Decimal(str(current_reading)), Decimal(str(baseline_reading or 0))
    price, vat = Decimal(str(price_net or 0)), Decimal(str(vat_rate or 0))
    if not all(v.is_finite() for v in (current, baseline, price, vat)):
        raise ValueError("Nicht numerische Prognosegrundlage")
    if current < baseline or price < 0 or vat < 0 or vat > 100:
        raise ValueError("Ungültige Prognosegrundlage")
    start = date.fromisoformat(str(period_start)[:10])
    if start > today:
        raise ValueError("Abrechnungszeitraum beginnt in der Zukunft")
    billing_months = max(1, int(period_months or 12))
    end_month_index = start.year * 12 + start.month - 1 + billing_months
    period_end = (date.fromisoformat(str(period_end_override)[:10])
                  if period_end_override else
                  date(end_month_index // 12, end_month_index % 12 + 1, 1) - timedelta(days=1))
    if period_end < start:
        raise ValueError("Abrechnungsende liegt vor dem Abrechnungsbeginn")
    period_days = max(1, (period_end - start).days + 1)

    if as_of is None:
        # Compatibility for pure date-based callers: treat today as beginning
        # of day. Runtime callers always supply the actual aware local instant.
        as_of = datetime.combine(today + timedelta(days=1), time.min)
    if as_of.tzinfo is not None:
        start_dt = datetime.combine(start, time.min, tzinfo=as_of.tzinfo)
        end_exclusive = datetime.combine(period_end + timedelta(days=1), time.min, tzinfo=as_of.tzinfo)
    else:
        start_dt = datetime.combine(start, time.min)
        end_exclusive = datetime.combine(period_end + timedelta(days=1), time.min)
    if as_of.tzinfo is not None:
        # Home Assistant billing periods and daily profiles use local wall time.
        # Subtract aware datetimes with the same configured timezone so a DST
        # clock change does not create or remove a fraction of a billing day.
        elapsed_seconds = (as_of - start_dt).total_seconds()
        remaining_seconds = (end_exclusive - as_of).total_seconds()
        elapsed_days = min(float(period_days), max(1.0 / 86400.0, elapsed_seconds / 86400.0))
        remaining_days = max(0.0, remaining_seconds / 86400.0)
    else:
        # Date-only compatibility: the current day is considered fully elapsed.
        elapsed_days = min(float(period_days), max(1.0, (today - start).days + 1.0))
        remaining_days = max(0.0, float(period_days) - elapsed_days)
    delta = current - baseline
    history = history or {}
    # The contract's financial horizon remains unchanged, but unassigned days
    # must not dilute the observed energy rate. For discontinuous coverage use
    # a transparent elapsed-assignment average instead of seasonal models that
    # assume a continuous observation window.
    discontinuous = bool(linear_only or not project_remaining_energy)
    if actual_line and actual_line.get("assignment_windows"):
        spans = actual_line["assignment_windows"]
        covered = 0.0
        previous = None
        for span in spans:
            first = date.fromisoformat(span["start"])
            last = date.fromisoformat(span["end"])
            if first < start or last < first or last > min(today, period_end) or (previous and first <= previous):
                raise ValueError("Invalid forecast assignment coverage")
            a = datetime.combine(first, time.min, tzinfo=as_of.tzinfo)
            b = datetime.combine(last + timedelta(days=1), time.min, tzinfo=as_of.tzinfo)
            covered += max(0.0, (min(b, as_of) - a).total_seconds() / 86400)
            previous = last
        if covered + 1e-8 < elapsed_days:
            if covered <= 0:
                raise ValueError("Missing elapsed assignment coverage")
            elapsed_days = covered
            discontinuous = True
    model_results = {}
    daily_curves = {}
    seasonal_energy = None
    if not discontinuous:
        common = dict(start=start, end=period_end, as_of=as_of, observed=delta,
                      history=history, hemisphere=hemisphere, direction=direction)
        curve = _calendar_profile(**common, monthly=True, latitude=latitude, longitude=longitude,
            timezone_info=local_timezone, orientations=feed_in_directions, season=season)
        if curve is not None:
            daily_curves["historical_monthly_seasonal"] = curve
            seasonal_energy = delta + sum(curve.values(), Decimal(0))
            model_results["historical_monthly_seasonal"] = seasonal_energy
        curve = _calendar_profile(**common, monthly=False)
        if curve is not None:
            daily_curves["calendar_season"] = curve
            model_results["calendar_season"] = delta + sum(curve.values(), Decimal(0))
        if latitude is not None and longitude is not None and local_timezone is not None:
            from .forecast_model import profile_adjusted_projection
            curve = {}
            adjusted = profile_adjusted_projection(observed_energy=float(delta), elapsed_days=elapsed_days,
                remaining_days=remaining_days, today=today, direction=direction, latitude=float(latitude),
                longitude=float(longitude), timezone_info=local_timezone, orientations=feed_in_directions,
                now=as_of if as_of.tzinfo is not None else None, daily_out=curve)
            model_results["solar_profile"] = Decimal(str(adjusted))
            daily_curves["solar_profile"] = {day: Decimal(str(value)) for day, value in curve.items()}

    if model_results:
        # Evidence-weighted ensemble. Model 3 is deliberately conservative and
        # receives a lower weight; unavailable models do not enter the average.
        history_quality = max(0.10, min(1.0, float(history.get("quality", 0) or 0) / 100.0))
        weights = {
            "historical_monthly_seasonal": Decimal("0.40") * Decimal(str(history_quality)),
            "solar_profile": Decimal("0.40"),
            "calendar_season": Decimal("0.20") * Decimal(str(history_quality)),
        }
        validation = history.get("model_validation") or {}
        errors = validation.get("relative_error") or {}
        if int(validation.get("count", 0)) >= 3 and all(key in errors for key in weights):
            # Same held-out observations for all models; bound the adjustment
            # to avoid discarding a model because of a short exceptional season.
            for key, weight in weights.items():
                error = Decimal(str(errors[key]))
                if error.is_finite() and error >= 0:
                    weights[key] = weight * max(Decimal("0.20"), Decimal(1)/(1+3*error))
        active_weights = {key: weights[key] for key in model_results}
        active_weight = sum(active_weights.values(), Decimal("0"))
        normalized_weights = {key: weight / active_weight for key, weight in active_weights.items()}
        annual_energy = sum((value * normalized_weights[key] for key, value in model_results.items()), Decimal("0"))
        annual_energy = max(delta, annual_energy)
        method = (
            "seasonal_24m" if seasonal_energy is not None and int(history.get("history_months", 0)) >= 24
            else "seasonal_12m" if seasonal_energy is not None
            else "initial_profile_prior"
        )
    else:
        annual_energy = delta * Decimal(str(elapsed_days + remaining_days)) / Decimal(str(elapsed_days))
        method = "linear_elapsed_period_average"

    reference_info = {}
    if period_references and not discontinuous and project_remaining_energy:
        from .forecast_reference import historical_prior
        annual_energy, reference_info = historical_prior(period_references,period_days=period_days,
            observed=delta,annual=annual_energy,elapsed_days=elapsed_days,remaining_days=remaining_days)
    if not project_remaining_energy:
        annual_energy = delta
    gross_factor = Decimal(1) + vat / Decimal(100)
    accrued_energy_value = (delta * price / Decimal(100) * gross_factor).quantize(CENT, rounding=ROUND_HALF_UP)
    annual_base_gross = Decimal(str(annual_base_price_net or 0)) * gross_factor if direction == "consumption" else Decimal("0")
    try:
        from .pricing import accrued_annual_base_price
    except ImportError:  # standalone pure-module tests
        from importlib.util import module_from_spec, spec_from_file_location
        from pathlib import Path
        pricing_path = Path(__file__).with_name("pricing.py")
        pricing_spec = spec_from_file_location("vm_forecast_pricing", pricing_path)
        pricing_module = module_from_spec(pricing_spec)
        pricing_spec.loader.exec_module(pricing_module)
        accrued_annual_base_price = pricing_module.accrued_annual_base_price
    projected_base_value = accrued_annual_base_price(annual_base_gross, start_dt, end_exclusive)
    accrued_base = accrued_annual_base_price(annual_base_gross, start_dt, min(as_of, end_exclusive))
    if actual_line is not None:
        accrued_energy_value = Decimal(str(actual_line["energy_amount"]))
        accrued_base = Decimal(str(actual_line["base_amount"]))
    if remaining_base_override is not None:
        projected_base_value = accrued_base + Decimal(str(remaining_base_override))
    extra_charges_value = Decimal(str(accrued_extra_charges or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
    if not extra_charges_value.is_finite() or extra_charges_value < 0:
        raise ValueError("Ungültige bereits angefallene Zusatzkosten")

    # One-off extra charges are included once. They must not be extrapolated as
    # if they were recurring daily energy/base-price costs.
    # The monetary projection must use the same forecasted energy quantity
    # that was shaped by Recorder history, astronomical season, solar position,
    # sunrise/sunset and (for feed-in) the configured panel orientations.
    # A separate straight-line cost extrapolation here would silently discard
    # those model inputs even though annual_energy_kwh had used them.
    remaining_energy_kwh = max(Decimal("0"), annual_energy - delta)
    future_price = price * gross_factor if remaining_gross_price is None else Decimal(str(remaining_gross_price))
    if not future_price.is_finite() or future_price < 0:
        raise ValueError("Invalid future energy tariff")
    if remaining_tariffs and model_results and remaining_energy_kwh > 0:
        # Convert the very same ensemble energy curve to money at each tariff.
        combined = defaultdict(Decimal)
        for model, curve in daily_curves.items():
            for day, energy in curve.items():
                combined[day] += energy * normalized_weights[model]
        total = sum(combined.values(), Decimal(0))
        if total > 0:
            weighted = Decimal(0)
            for day, energy in combined.items():
                matching = [Decimal(str(gross)) for first, stop, gross in remaining_tariffs if first <= day < stop]
                if len(matching) != 1 or not matching[0].is_finite() or matching[0] < 0:
                    raise ValueError("Missing or invalid forecast tariff coverage")
                weighted += energy * matching[0]
            future_price = weighted / total
    remaining_energy_value = (remaining_energy_kwh * future_price / Decimal(100)).quantize(CENT, rounding=ROUND_HALF_UP)
    if reference_info:
        # Reprice historic energy at the applicable future tariff. Do not
        # extrapolate historic extras or book historical advances a second time.
        reference_info["forecast_reference_repriced_energy_eur"] = float(
            (Decimal(str(reference_info["forecast_reference_energy_kwh"]))*future_price/100).quantize(CENT,rounding=ROUND_HALF_UP))

    remaining_base_difference = projected_base_value - accrued_base
    remaining_base_value = (max(Decimal("0"), remaining_base_difference) if direction == "consumption"
                            else min(Decimal("0"), remaining_base_difference)).quantize(CENT, rounding=ROUND_HALF_UP)
    remaining_cost_value = remaining_energy_value + remaining_base_value
    annual_value = (
        accrued_energy_value + accrued_base + extra_charges_value
        + remaining_energy_value + remaining_base_value
    ).quantize(CENT, rounding=ROUND_HALF_UP)
    projected_energy_value = (accrued_energy_value + remaining_energy_value).quantize(CENT, rounding=ROUND_HALF_UP)

    booked = Decimal(str(booked_advances or 0))
    future_scheduled = Decimal(str(future_scheduled_advances or 0))
    additional = Decimal(str(additional_payments or 0))
    credit_amount = Decimal(str(credits or 0))
    correction_amount = Decimal(str(corrections or 0))
    if any(not value.is_finite() for value in (booked, future_scheduled, additional, credit_amount, correction_amount)):
        raise ValueError("Ungültige gebuchte oder erwartete Zahlungen")
    if any(value < 0 for value in (booked, future_scheduled, additional, credit_amount)):
        raise ValueError("Gebuchte Zahlungen und Gutschriften dürfen nicht negativ sein")

    # Apply the same customer-account sign convention as the live balance
    # sensor. Payments, credits and signed corrections are not discarded.
    direction_sign = Decimal(-1) if direction == "consumption" else Decimal(1)
    signed_balance = (
        direction_sign * (annual_value - booked - future_scheduled - additional)
        + credit_amount + correction_amount
    ).quantize(CENT, rounding=ROUND_HALF_UP)
    planned_elapsed = Decimal(str(actual_line.get("advances_with_plan", booked) if actual_line is not None
                                  else booked if planned_elapsed_advances is None else planned_elapsed_advances))
    if not planned_elapsed.is_finite() or planned_elapsed < 0:
        raise ValueError("Invalid elapsed planned advances")
    planned_balance = (signed_balance + (planned_elapsed - booked) * (1 if direction == "consumption" else -1)).quantize(CENT, rounding=ROUND_HALF_UP)
    months_remaining = 0
    cursor = date(today.year, today.month, 1)
    if cursor <= today:
        cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
    first_due = date(start.year, start.month, 1)
    if first_due < start:
        first_due = date(first_due.year + (first_due.month == 12), 1 if first_due.month == 12 else first_due.month + 1, 1)
    if cursor < first_due:
        cursor = first_due
    while cursor <= period_end:
        months_remaining += 1
        cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
    recommendation = advance_recommendation(direction, signed_balance, future_scheduled, months_remaining)
    if reference_info and recommendation["forecast_recommendation_available"]:
        reference_info["forecast_reference_advance_change_eur"] = float(
            (Decimal(str(recommendation["recommended_monthly_advance_eur"]))-Decimal(str(reference_info["forecast_reference_monthly_paid_eur"]))).quantize(CENT,rounding=ROUND_HALF_UP))
    configured = Decimal(str(monthly_advance_net or 0)) * gross_factor if direction == "consumption" else Decimal(str(feed_in_monthly_advance_net or 0))
    return {
        **reference_info,
        "annual_energy_kwh": float(annual_energy.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
        "forecast_models_used": sorted(model_results),
        "forecast_model_outputs_kwh": {key: float(value) for key, value in model_results.items()},
        "forecast_model_weights": {key: float(value) for key, value in normalized_weights.items()} if model_results else {},
        "forecast_model_validation": history.get("model_validation", {}),
        "annual_value_eur": float(annual_value),
        "forecast_energy_cost_total_eur": float(projected_energy_value),
        "forecast_base_price_total_eur": float(projected_base_value),
        "accrued_energy_cost_eur": float(accrued_energy_value),
        "accrued_base_price_eur": float(accrued_base),
        "accrued_extra_charges_eur": float(extra_charges_value),
        "remaining_energy_kwh": float(remaining_energy_kwh.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
        "remaining_energy_cost_eur": float(remaining_energy_value),
        "remaining_base_price_eur": float(remaining_base_value),
        "remaining_costs_including_base_price_eur": float(remaining_cost_value),
        "expected_year_end_balance_eur": float(signed_balance),
        "expected_year_end_balance_with_plan_eur": float(planned_balance),
        "configured_monthly_advance_eur": float(configured.quantize(CENT, rounding=ROUND_HALF_UP)),
        **recommendation,
        "booked_advances_eur": float(booked.quantize(CENT, rounding=ROUND_HALF_UP)),
        "future_scheduled_advances_eur": float(future_scheduled.quantize(CENT, rounding=ROUND_HALF_UP)),
        "additional_payments_eur": float(additional.quantize(CENT, rounding=ROUND_HALF_UP)),
        "credits_eur": float(credit_amount.quantize(CENT, rounding=ROUND_HALF_UP)),
        "corrections_eur": float(correction_amount.quantize(CENT, rounding=ROUND_HALF_UP)),
        "months_remaining": months_remaining,
        "method": method,
        "basis_days": round(elapsed_days, 6),
        "observed_daily_energy_kwh": float(delta / Decimal(str(elapsed_days))),
        "observed_monthly_energy_kwh": float(delta / Decimal(str(elapsed_days)) * Decimal("30.436875")),
        "remaining_days_fraction": round(remaining_days, 6),
        "period_days": period_days,
        "period_start": start.isoformat(),
        "period_end": period_end.isoformat(),
    }



def shared_assignment_forecast(scope, direction, current_readings, now):
    """Project a contract across active and former logical meter participants.

    Use a uniform linear energy projection for shared dated assignments so the
    aggregate is exactly the sum of the per-meter projected shares. A former
    participant contributes its verified historical costs and bookings but no
    future energy. The contract advance is recommended once, from the total.
    """
    from .settlement_report import live_contract_lines, effective_advance_groups
    from .pricing import tariff_intervals, calendar_base_charge, forecast_tariffs, projected_gross_energy_price, remaining_base_charge
    snapshot = scope["snapshot"]
    first, last = date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"])
    today = now.date()
    if not first <= today <= last:
        raise ValueError("Forecast outside contract period")
    contract = snapshot["contract_snapshot"]
    tariffs = snapshot["tariffs_snapshot"]
    price_key = "purchase_price_net" if direction == "consumption" else "feed_in_price_net"
    tariff = tariff_intervals(contract, tariffs, first, today)[-1][2]
    projected_tariffs = forecast_tariffs(contract, tariffs, first)
    future_price = projected_gross_energy_price(contract, projected_tariffs, first, last, now, direction)
    full_base = sum((calendar_base_charge(t, a, b) for a, b, t in
                     tariff_intervals(contract, projected_tariffs, first, last)), Decimal(0)) if direction == "consumption" else Decimal(0)
    result = {}
    for line in live_contract_lines(scope, direction, current_readings, today, as_of=now):
        mid = line["meter_id"]
        owner = mid == scope["owner"]
        future = today + timedelta(days=1)
        plan = effective_advance_groups(snapshot, mid, direction, future, last, [], automatic=owner) if future <= last else []
        scheduled = sum((Decimal(str(g["total"])) for g in plan), Decimal(0))
        result[mid] = calculate_forecast(direction=direction, current_reading=line["energy_kwh"],
            baseline_reading=0, period_start=first.isoformat(), today=today, price_net=tariff.get(price_key, 0),
            vat_rate=tariff.get("vat_rate", 19), period_end_override=last.isoformat(), as_of=now,
            actual_line=line, remaining_base_override=(remaining_base_charge(contract, projected_tariffs, line, last, now) if mid in scope["active_ids"] else Decimal(0)) if snapshot.get("billing_policy_version", 1) >= 2 else (max(Decimal(0), full_base - Decimal(line["base_amount"])) if owner else 0),
            booked_advances=line["advances"], future_scheduled_advances=scheduled, additional_payments=line["payments"],
            credits=line["credits"], corrections=line["corrections"], accrued_extra_charges=line["charges"],
            linear_only=True, project_remaining_energy=mid in scope["active_ids"], remaining_gross_price=future_price)
    if set(result) != set(scope["meter_ids"]):
        raise ValueError("Incomplete contract forecast")
    balance = sum((Decimal(str(row["expected_year_end_balance_eur"])) for row in result.values()), Decimal(0))
    schedule = sum((Decimal(str(row["future_scheduled_advances_eur"])) for row in result.values()), Decimal(0))
    months = result[scope["owner"]]["months_remaining"]
    planned_balance = sum((Decimal(str(row["expected_year_end_balance_with_plan_eur"])) for row in result.values()), Decimal(0))
    return {"lines": result, "expected_contract_end_balance_eur": float(balance),
            "expected_contract_end_balance_with_plan_eur": float(planned_balance),
            "contract_future_scheduled_advances_eur": float(schedule),
            **advance_recommendation(direction, balance, schedule, months)}

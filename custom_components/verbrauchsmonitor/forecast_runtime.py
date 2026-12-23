"""Share one active forecast computation between a meter's two output entities."""
from __future__ import annotations

import asyncio


BERLIN_COORDINATES = (52.52, 13.405)


def forecast_location(config):
    """Return latitude, longitude and whether an actual HA location is valid.

    Zero is a valid coordinate. Reject missing, nonfinite and out-of-range
    values as a pair; never modify Home Assistant's location configuration.
    """
    from math import isfinite
    try:
        raw = (getattr(config, "latitude", None), getattr(config, "longitude", None))
        if any(isinstance(v, bool) for v in raw):
            raise ValueError("Invalid coordinates")
        lat, lon = map(float, raw)
        if isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon, True
    except (ValueError, TypeError, OverflowError):
        pass
    return (*BERLIN_COORDINATES, False)


class ForecastGroup:
    """One group per logical meter and direction, scoped to a platform setup.

    Either entity may own the calculation (HA can disable one of the outputs).
    The second entity only publishes the same completed result under its own ID.
    No history, timers, storage writes or calculations are duplicated.
    """

    def __init__(self):
        self.owner = None
        self._members = []
        self._snapshot = None

    def attach(self, entity):
        """Register an enabled output and return whether it owns the work."""
        if entity in self._members:
            return False
        self._members.append(entity)
        if self.owner is None:
            self.owner = entity
            self._snapshot = None
            return True
        if self._snapshot is not None:
            self._copy_result(entity)
        return False

    def detach(self, entity):
        """Remove an output; promote a survivor after old callbacks are removed."""
        if entity not in self._members:
            return
        self._members.remove(entity)
        if self.owner is entity:
            self.owner = None
            self._snapshot = None
            if self._members:
                asyncio.get_running_loop().call_soon(self._promote)

    def _promote(self):
        if self.owner is None and self._members:
            self.owner = self._members[0]
            self.owner._start_forecast_owner()

    def publish(self, owner):
        """Distribute an atomic snapshot, without copying entity identity."""
        if owner is not self.owner:
            return
        self._snapshot = dict(owner._attr_extra_state_attributes)
        for member in self._members:
            if member is not owner:
                self._copy_result(member)

    def _copy_result(self, member):
        attrs = self._snapshot
        member._attr_extra_state_attributes = {**attrs, **member._forecast_identity_attributes}
        member._cached_native_value = (
            attrs.get("expected_year_end_balance_eur" if member._metric == "annual_balance"
                      else "recommended_monthly_advance_eur")
            if attrs.get("forecast_status") in ("ok", "stale") else None
        )
        member.async_write_ha_state()


def calculate_learning_update(rows, learning_state, meter_id, direction, now, utc_now,
                              daily_energy, latitude, longitude, orientations):
    """Merge hourly predictions/evaluations in an executor using captured inputs.

    Return a new persistent learning snapshot and its measured reliability;
    the caller alone owns storage writes and HA state publication.
    """
    from datetime import datetime, timedelta, timezone
    from .forecast_model import (
        build_hourly_forecasts, merge_forecast_records, merge_hourly_evaluations,
        evaluate_hourly_forecast, reliability_from_hourly_evaluations,
        learn_candidate_scale,
    )
    values = []
    exact_actuals = {}
    for row in rows:
        if "energy_delta" in row:
            from .measurement_validation import parse_reading
            stamp = row.get("start")
            value = parse_reading(row["energy_delta"])
            if isinstance(stamp, datetime) and stamp.utcoffset() is not None and value is not None:
                stamp = stamp.astimezone(timezone.utc)
                if not (stamp.minute or stamp.second or stamp.microsecond):
                    key = stamp.isoformat()
                    if key not in exact_actuals:
                        exact_actuals[key] = float(value)
                    elif exact_actuals[key] != float(value):
                        exact_actuals[key] = None
            continue
        stamp = row.get("start")
        value = row.get("sum") if row.get("sum") is not None else row.get("state")
        if stamp is not None and value is not None:
            try:
                # HA Recorder versions can provide aware datetimes or Unix
                # timestamps; normalize both before evaluating adjacent hours.
                if isinstance(stamp, (int, float)):
                    stamp = datetime.fromtimestamp(stamp, tz=timezone.utc)
                elif not isinstance(stamp, datetime):
                    stamp = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
                stamp = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
                value = float(value)
                from math import isfinite
                if isfinite(value) and value >= 0:
                    values.append((stamp, value))
            except (TypeError, ValueError, OverflowError, OSError):
                continue
    values.sort(key=lambda item: item[0])
    actual_by_hour = {}
    for (t1, v1), (t2, v2) in zip(values, values[1:]):
        interval_seconds = (t2 - t1).total_seconds()
        # Never attribute a multi-hour gap to one forecast hour.
        if abs(interval_seconds - 3600) <= 5 and v2 >= v1:
            # The delta between consecutive cumulative samples belongs
            # to the interval beginning at t1, not the ending timestamp.
            target = t1
            if getattr(target, "tzinfo", None) is None:
                target = target.replace(tzinfo=timezone.utc)
            target = target.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
            actual_by_hour[target.isoformat()] = max(0.0, v2 - v1)

    actual_by_hour.update({k:v for k,v in exact_actuals.items() if v is not None})
    for key, value in exact_actuals.items():
        if value is None:
            actual_by_hour.pop(key, None)

    forecasts = dict(learning_state.get("forecasts", {}))
    evaluations = dict(learning_state.get("evaluations", {}))
    additions = []
    for key, record in forecasts.items():
        target = datetime.fromisoformat(record["target_hour"])
        if target <= utc_now.replace(minute=0, second=0, microsecond=0) and record["target_hour"] in actual_by_hour:
            additions.append(evaluate_hourly_forecast(record, actual_by_hour[record["target_hour"]]))
    evaluations = merge_hourly_evaluations(evaluations, additions)

    new_records = []
    # Keep a multi-year evaluation record for long-term trend analysis.
    # Model adaptation remains bounded to recent data to avoid learning
    # obsolete household/plant behavior after structural changes.
    learning_cutoff = (utc_now - timedelta(days=90)).isoformat()
    recent_evaluations = [item for item in evaluations.values()
                          if item.get("target_hour", "") >= learning_cutoff]
    learning = learn_candidate_scale(recent_evaluations)
    model_scale = float(learning_state.get("model_scale", 1.0) or 1.0)
    model_version = int(learning_state.get("model_version", 1))
    if learning.get("adopted"):
        # The learned value is a correction relative to the currently
        # applied scale because stored predictions already include it.
        model_scale *= float(learning["scale"])
        model_version += 1
    if daily_energy > 0:
        new_records = build_hourly_forecasts(
            meter_id=meter_id, direction=direction, now=now,
            daily_energy=daily_energy, latitude=latitude,
            longitude=longitude, timezone_info=now.tzinfo,
            orientations=orientations,
            horizon_hours=24, model_version=model_version,
        )
        for record in new_records:
            record["predicted_value"] *= model_scale
    forecasts = merge_forecast_records(forecasts, new_records)
    # Discard only expired predictions; completed evaluations remain for trend metrics.
    cutoff = (utc_now - timedelta(days=90)).isoformat()
    forecasts = {k: v for k, v in forecasts.items() if v.get("target_hour", "") >= cutoff}
    evaluation_cutoff = (utc_now - timedelta(days=365 * 3)).isoformat()
    evaluations = {
        key: item for key, item in evaluations.items()
        if item.get("target_hour", "") >= evaluation_cutoff
    }
    learning_state = {
        "forecasts": forecasts, "evaluations": evaluations,
        "model_version": model_version,
        "model_scale": model_scale,
        "last_learning_result": learning,
        "last_cycle": utc_now.isoformat(),
    }
    measured = reliability_from_hourly_evaluations(list(evaluations.values()))
    return learning_state, measured

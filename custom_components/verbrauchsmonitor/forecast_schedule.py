"""Daily forecast/advance admission, independent of HA startup and source events.

One domain-wide worker, a persistent per-output result timestamp, and monotonic
start spacing prevent restarts, reloads or slow jobs from causing a work storm.
The scheduler does not own accounting inputs or manufacture measurements.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta, timezone
import logging
from time import monotonic

_LOGGER = logging.getLogger(__name__)
START_PROTECTION_SECONDS = 3600
JOB_SPACING_SECONDS = 300
MAX_AGE = timedelta(hours=25)
RETRY_SECONDS = 1800


def timestamp(value):
    """Return a timezone-aware timestamp or None for malformed old state."""
    try:
        result = datetime.fromisoformat(value)
        return result.astimezone(timezone.utc) if result.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def due(last, now, hour, minute, *, catchup=False):
    """Daily local boundary plus optional strict elapsed-age recovery."""
    last = timestamp(last)
    if last is None:
        return catchup or now.timetz().replace(tzinfo=None) >= time(hour, minute)
    current = now.astimezone(timezone.utc)
    if last > current:
        return catchup or now.timetz().replace(tzinfo=None) >= time(hour, minute)
    if catchup and current - last > MAX_AGE:
        return True
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return now >= target and last < target.astimezone(timezone.utc)


class ForecastSchedule:
    """One bounded scheduler for all meters and both dependent calculation phases."""

    def __init__(self, spawn, *, clock=monotonic, startup_delay=START_PROTECTION_SECONDS,
                 spacing=JOB_SPACING_SECONDS):
        self.spawn = spawn
        self.clock = clock
        self.not_before = clock() + startup_delay
        self.spacing = spacing
        self.last_started = None
        self.owners = {}
        self.retry_after = {}
        self.active = None
        self.task = None
        self.unsubscribe = None
        self.season_unsubscribe = None

    def add(self, owner):
        key = (str(owner._entry_id), owner._direction)
        self.owners[key] = owner
        self.retry_after.pop((key, 'forecast'), None)
        self.retry_after.pop((key, 'advance'), None)
        self.retry_after.pop((key, 'learning'), None)

        def remove():
            if self.owners.get(key) is not owner:
                return
            self.owners.pop(key, None)
            if self.active is owner and self.task is not None:
                self.task.cancel()
            if not self.owners and self.unsubscribe is not None:
                self.unsubscribe()
                self.unsubscribe = None
            if not self.owners and self.season_unsubscribe is not None:
                self.season_unsubscribe()
                self.season_unsubscribe = None
        return remove

    def tick(self, now):
        """Start at most one eligible job; never wait inside the startup queue."""
        tick = self.clock()
        if (tick < self.not_before or self.task is not None and not self.task.done()
                or self.last_started is not None and tick < self.last_started + self.spacing):
            return
        ordered = sorted(self.owners.items(), key=lambda item: item[0][1] != 'consumption')
        # Forecasts are dependency jobs. Do not start a monthly recommendation
        # on a result whose required new forecast has not completed.
        for phase in ('forecast', 'advance', 'learning'):
            for key, owner in ordered:
                if getattr(owner, '_forecast_initializing', True) or getattr(owner, '_forecast_removed', False):
                    continue
                if tick < self.retry_after.get((key, phase), 0):
                    continue
                if not owner._scheduled_due(phase, now):
                    continue
                self.last_started = tick
                self.active = owner
                self.task = self.spawn(self._run(key, owner, phase),
                                       f"vm scheduled {phase} {key[0]}/{key[1]}")
                return

    async def _run(self, key, owner, phase):
        try:
            if not await owner._async_scheduled_work(phase):
                self.retry_after[(key, phase)] = self.clock() + RETRY_SECONDS
            else:
                self.retry_after.pop((key, phase), None)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.retry_after[(key, phase)] = self.clock() + RETRY_SECONDS
            _LOGGER.exception("VerbrauchsMonitor: Geplante %s-Berechnung fehlgeschlagen", phase)
        finally:
            self.active = None
            self.task = None


def schedule_for(hass):
    """Keep the original boot gate and spacing across config-entry reloads."""
    key = "verbrauchsmonitor_forecast_schedule"
    data = getattr(hass, 'data', None)
    if isinstance(data, dict):
        schedule = data.get(key)
        if schedule is None:
            schedule = data[key] = ForecastSchedule(hass.async_create_background_task)
    else:
        schedule = getattr(hass, '_' + key, None)
        if schedule is None:
            schedule = ForecastSchedule(hass.async_create_background_task)
            setattr(hass, '_' + key, schedule)
    from homeassistant.core import callback
    from homeassistant.util import dt as dt_util
    if schedule.unsubscribe is None:
        from homeassistant.helpers.event import async_track_time_interval

        @callback
        def local_tick(now):
            schedule.tick(dt_util.as_local(now))

        schedule.unsubscribe = async_track_time_interval(hass, local_tick, timedelta(minutes=1))
    if schedule.season_unsubscribe is None:
        from .seasons import next_season_event
        try:
            from homeassistant.helpers.event import async_track_point_in_utc_time
        except ImportError:
            pass  # offline HA test stubs do not implement this helper
        else:
            @callback
            def change_season(now):
                schedule.season_unsubscribe = None
                for owner in tuple(schedule.owners.values()):
                    owner._publish_season(now)
                arm(now)

            def arm(now):
                boundary=next_season_event(now)
                if boundary is not None:
                    schedule.season_unsubscribe=async_track_point_in_utc_time(hass,change_season,boundary)

            arm(dt_util.now())
    return schedule


ADVANCE_FIELDS = (
    "recommended_monthly_advance_eur", "recommended_monthly_advance_change_eur",
    "planned_remaining_monthly_average_eur", "advance_recommendation_minimum_eur",
    "advance_recommendation_final_period_protection", "forecast_recommendation_available",
    "forecast_recommendation_unavailable_reason", "forecast_recommendation_is_initial",
    "uncapped_monthly_advance_eur", "advance_recommendation_limit_eur",
    "advance_recommendation_limit_applied", "advance_recommendation_history_months",
    "advance_recommendation_reliability_percent",
)


def advance_candidate(attributes):
    """Extract the exact recommendation already derived in the common backend."""
    return {k: attributes[k] for k in ADVANCE_FIELDS if k in attributes}


def overlay_advance(attributes, recommendation):
    """Publish only a due recommendation, never the freshly projected candidate."""
    for key in ADVANCE_FIELDS:
        attributes.pop(key, None)
    if isinstance(recommendation, dict):
        attributes.update(recommendation.get('attributes', {}))
        attributes['forecast_advance_calculated_at'] = recommendation.get('calculated_at')
    else:
        attributes.pop('forecast_advance_calculated_at', None)
        attributes.update(forecast_recommendation_available=False,
                          forecast_recommendation_unavailable_reason='scheduled')
    return attributes

"""Integration-wide maintenance, independent of configured registers/entities."""
import asyncio
from datetime import timedelta, timezone
import logging
import sqlite3
from time import monotonic

from .backup_gate import async_database_job, gate_for
from .capture_spool import async_replay, async_flush_retired
from .database_health import check_health

_LOGGER = logging.getLogger(__name__)
_ERRORS = (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RuntimeError)


def _notice(hass, key, de, en, detail=None):
    """One persistent, localized notification per problem; no warning spam."""
    from homeassistant.components import persistent_notification
    if detail is None:
        persistent_notification.async_dismiss(hass, key)
    else:
        german = not str(getattr(hass.config, 'language', 'de') or 'de').lower().startswith('en')
        persistent_notification.async_create(hass, (de if german else en) + '\n\n' + str(detail), 'VerbrauchsMonitor', key)


class CaptureMaintenance:
    """Retry durable receipts even after removal of every source/config entry."""

    def __init__(self, hass):
        self.hass = hass
        self.lock = asyncio.Lock()
        self.last_health_attempt = None
        self.health_not_before = monotonic() + 300
        self.last_capture_error = None
        self.capture_checked = False

    async def tick(self, now):
        if self.lock.locked():
            return
        async with self.lock:
            await self._replay()
            await self._health(now)

    async def _replay(self):
        error = None
        for operation in (async_flush_retired, async_replay):
            try:
                await operation(self.hass)
            except _ERRORS as err:
                error = err
        if error is not None:
            if self.last_capture_error != str(error):
                _LOGGER.warning('VerbrauchsMonitor: pending acquisition receipts retained: %s', error)
                _notice(self.hass, 'verbrauchsmonitor_capture_replay',
                        'Ausstehende Messwerte konnten noch nicht gespeichert werden. Die vorhandenen Belege bleiben erhalten; die Wiederholung erfolgt automatisch.',
                        'Pending readings could not yet be stored. Existing receipts are retained; retry is automatic.', error)
            self.last_capture_error = str(error)
        elif self.last_capture_error is not None or not self.capture_checked:
            self.last_capture_error = None
            _notice(self.hass, 'verbrauchsmonitor_capture_replay', '', '')
        self.capture_checked = True

    async def _health(self, now):
        # Check once after HA startup and once per subsequent UTC day.
        # The domain service survives entry reload; the persisted prior result
        # does not suppress the first check after an unexpected restart.
        day = now.astimezone(timezone.utc).date()
        # The full integrity scan is not part of acquisition or restore.
        # Keep replay immediate but defer this potentially expensive check.
        if monotonic() < self.health_not_before or self.last_health_attempt == day:
            return
        self.last_health_attempt = day
        try:
            result = await async_database_job(self.hass, check_health, self.hass)
        except _ERRORS as err:
            result = {'status': 'incomplete', 'detail': str(err)}
        # No missing-database warning for a genuinely fresh, unconfigured HA.
        if result['status'] == 'missing' and not result.get('last_success'):
            from .database import backup_path
            exists = await async_database_job(self.hass, lambda: backup_path(self.hass).exists())
            if not exists and not self.hass.config_entries.async_entries('verbrauchsmonitor'):
                return
        if result['status'] == 'ok':
            _notice(self.hass, 'verbrauchsmonitor_database_integrity', '', '')
        else:
            _LOGGER.warning('VerbrauchsMonitor: database integrity not confirmed: %s', result.get('detail'))
            _notice(self.hass, 'verbrauchsmonitor_database_integrity',
                    'Die automatische Datenbankintegritätsprüfung konnte keinen fehlerfreien Zustand bestätigen. Prüfe Datenbank und Sicherungen. Es wurde keine automatische Reparatur durchgeführt.',
                    'The automatic database integrity check could not confirm a healthy database. Check the database and backups. No automatic repair was performed.', result.get('detail') or result['status'])


def bind_maintenance(hass):
    """Install one HA-owned timer; survive config-entry reload/removal."""
    from homeassistant.helpers.event import async_track_time_interval
    gate = gate_for(hass)
    if not hasattr(gate, '_capture_maintenance'):
        service = CaptureMaintenance(hass)
        gate._capture_maintenance = service
        gate._capture_maintenance_unsubscribe = async_track_time_interval(hass, service.tick, timedelta(minutes=1))
    return gate._capture_maintenance

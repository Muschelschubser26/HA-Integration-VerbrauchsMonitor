"""Coordinate integration filesystem work with HA's backup lifecycle.

All admission happens on the HA event loop. Waiting callers consume no
executor threads. Cancellation of a caller does not release admission until
its non-cancellable executor operation has actually finished.
"""
import asyncio
from contextlib import asynccontextmanager


class BackupGate:
    """Per-HA-instance admission barrier, independent of SQLite's locks."""

    def __init__(self):
        self.open = asyncio.Event()
        self.open.set()
        self.idle = asyncio.Event()
        self.idle.set()
        self.active = 0
        self.slots = asyncio.Semaphore(2)  # bound HA executor occupancy

    @asynccontextmanager
    async def operation(self):
        while True:
            await self.open.wait()
            async with self.slots:
                # A backup may have started while waiting for an executor slot.
                if not self.open.is_set():
                    continue
                self.active += 1
                self.idle.clear()
                try:
                    yield
                finally:
                    self.active -= 1
                    if not self.active:
                        self.idle.set()
                return

    async def pause(self):
        self.open.clear()
        try:
            await self.idle.wait()
        except BaseException:
            self.resume()
            raise

    def resume(self):
        self.open.set()


def gate_for(hass):
    """Keep the barrier across config-entry reloads (not in entry data)."""
    data = getattr(hass, 'data', None)
    if isinstance(data, dict):
        key = 'verbrauchsmonitor_backup_gate'
        if key not in data:
            data[key] = BackupGate()
        return data[key]
    # Lightweight test adapters need not implement the HA data registry.
    if not hasattr(hass, '_vm_backup_gate'):
        hass._vm_backup_gate = BackupGate()
    return hass._vm_backup_gate


async def finish_operation(awaitable):
    """Keep the caller's admission until non-cancellable I/O really finishes."""
    job = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        while not job.done():
            try:
                await asyncio.shield(job)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not job.cancelled():
            job.exception()
        raise


async def async_database_job(hass, function, *args):
    """Submit a filesystem job only while admission is open."""
    async with gate_for(hass).operation():
        return await finish_operation(hass.async_add_executor_job(function, *args))

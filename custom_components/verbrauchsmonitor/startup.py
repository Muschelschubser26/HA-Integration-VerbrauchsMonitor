"""Entry-local, gated startup queue; all callbacks run on the HA event loop.

The platform may register entities at different times. Registration never awaits
restoration. A single worker prioritizes pending work and starts only when the
config-entry core setup has completed. An already-running job is not preempted.
"""
from __future__ import annotations

import asyncio
import heapq
import itertools
import logging
from time import monotonic

_LOGGER = logging.getLogger(__name__)


def timed_call(operation, *args):
    """Measure actual execution inside the executor, excluding queue delay."""
    started = monotonic()
    return operation(*args), monotonic() - started


class StartupQueue:
    """Schedule cancellable startup work, one active operation per config entry."""

    def __init__(self, spawn, *, balance_delay=15, balance_spacing=10):
        """Accept an HA background-task factory (coroutine, name)."""
        self._spawn = spawn
        self._pending = []
        self._jobs = {}
        self._sequence = itertools.count()
        self._worker = None
        self._active = None
        self._ready = False
        self._closed = False
        self._balance_delay = balance_delay
        self._balance_spacing = balance_spacing
        self._balance_jobs = {}
        self._balance_worker = None
        self._balance_active = None
        self._released_at = None
        self._last_balance_started = None

    def submit(self, key, priority, operation, *, label=None):
        """Queue a coroutine factory exactly once per pending/running identity.

        Return a cancellation callback owned by the entity. Duplicate requests
        share the original work; cancellation never cancels a different job.
        The optional display label is independent of the unique internal key.
        """
        if self._closed:
            return lambda: None
        if key in self._jobs:
            return lambda: None
        job = (priority, next(self._sequence), key, monotonic(), operation, label or key)
        self._jobs[key] = job
        heapq.heappush(self._pending, job)
        self._ensure_worker()

        def cancel():
            if self._jobs.get(key) is not job:
                return
            self._jobs.pop(key, None)
            if self._active is not None and self._active[0] is job:
                self._active[1].cancel()
        return cancel

    def release(self):
        """Allow the pending work to run after core platform setup finishes."""
        self._ready = True
        self._released_at = monotonic()
        self._ensure_worker()
        self._ensure_balance_worker()

    def submit_balance(self, meter, direction, operation):
        """Queue one meter's initial balances without holding the core queue."""
        key = (str(meter), direction)
        if self._closed or key in self._balance_jobs:
            return lambda: None
        self._balance_jobs[key] = operation
        self._ensure_balance_worker()

        def cancel():
            if self._balance_jobs.get(key) is operation:
                self._balance_jobs.pop(key, None)
            if self._balance_active and self._balance_active[0] == key:
                self._balance_active[1].cancel()
        return cancel

    def _ensure_balance_worker(self):
        if self._ready and self._balance_jobs and self._balance_worker is None and not self._closed:
            self._balance_worker = self._spawn(self._run_balances(), "vm initial balances")

    async def _run_balances(self):
        """At least 15 seconds after setup; ten seconds between meter starts."""
        try:
            await asyncio.sleep(0)
            while self._balance_jobs and not self._closed:
                due = self._released_at + self._balance_delay
                if self._last_balance_started is not None:
                    due = max(due, self._last_balance_started + self._balance_spacing)
                await asyncio.sleep(max(0, due - monotonic()))
                if not self._balance_jobs or self._closed:
                    return
                meter = next(iter(self._balance_jobs))[0]
                self._last_balance_started = monotonic()
                for key in [item for item in self._balance_jobs if item[0] == meter]:
                    operation = self._balance_jobs.get(key)
                    if operation is None:
                        continue
                    task = asyncio.create_task(operation())
                    self._balance_active = (key, task)
                    try:
                        await task
                    except asyncio.CancelledError:
                        if self._closed or asyncio.current_task().cancelling():
                            raise
                    except Exception:
                        _LOGGER.exception("VerbrauchsMonitor: Kontostandinitialisierung fehlgeschlagen")
                    finally:
                        if self._balance_jobs.get(key) is operation:
                            self._balance_jobs.pop(key, None)
                        self._balance_active = None
        finally:
            self._balance_worker = None

    def _ensure_worker(self):
        if self._ready and not self._closed and self._jobs and self._worker is None:
            self._worker = self._spawn(self._run(), "verbrauchsmonitor startup queue")

    async def _run(self):
        """Measure queue delay separately from active work; isolate failures."""
        try:
            # Even with HA's eager task factory, do not start a job inside
            # the releasing setup coroutine or entity-added callback.
            await asyncio.sleep(0)
            while self._pending and not self._closed:
                job = heapq.heappop(self._pending)
                _, _, key, queued, operation, label = job
                if self._jobs.get(key) is not job:
                    continue
                started = monotonic()
                task = None
                details = None
                try:
                    task = asyncio.create_task(operation(), name=f"vm startup {key}")
                    self._active = (job, task)
                    details = await task
                except asyncio.CancelledError:
                    if self._closed or asyncio.current_task().cancelling():
                        raise
                    # Entity removal cancels only its own active operation.
                except Exception:
                    _LOGGER.exception("VerbrauchsMonitor: Initialisierung fehlgeschlagen (%s)", label)
                finally:
                    elapsed = monotonic() - started
                    if _LOGGER.isEnabledFor(logging.DEBUG) and task is not None and task.done() and not task.cancelled() and task.exception() is None:
                        phases = ""
                        if isinstance(details, dict):
                            phases = "; " + ", ".join(f"{name} {duration:.2f} s" for name, duration in details.items())
                        _LOGGER.debug(
                            "VerbrauchsMonitor: Hintergrundinitialisierung %s: Ausführung %.2f s, Wartezeit %.2f s%s",
                            label, elapsed, started - queued, phases,
                        )
                    if self._jobs.get(key) is job:
                        self._jobs.pop(key, None)
                    self._active = None
                await asyncio.sleep(0)
        finally:
            self._worker = None

    def close(self):
        """Cancel active work and discard queued coroutine factories on unload."""
        self._closed = True
        self._jobs.clear()
        self._pending.clear()
        if self._active is not None:
            self._active[1].cancel()
        if self._worker is not None:
            self._worker.cancel()
        self._balance_jobs.clear()
        if self._balance_worker is not None:
            self._balance_worker.cancel()

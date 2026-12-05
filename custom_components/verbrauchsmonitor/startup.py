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

    def __init__(self, spawn):
        """Accept an HA background-task factory (coroutine, name)."""
        self._spawn = spawn
        self._pending = []
        self._jobs = {}
        self._sequence = itertools.count()
        self._worker = None
        self._active = None
        self._ready = False
        self._closed = False

    def submit(self, key, priority, operation):
        """Queue a coroutine factory exactly once per pending/running identity.

        Return a cancellation callback owned by the entity. Duplicate requests
        share the original work; cancellation never cancels a different job.
        """
        if self._closed:
            return lambda: None
        if key in self._jobs:
            return lambda: None
        job = (priority, next(self._sequence), key, monotonic(), operation)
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
        self._ensure_worker()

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
                _, _, key, queued, operation = job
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
                    _LOGGER.exception("VerbrauchsMonitor: Initialisierung fehlgeschlagen (%s)", key)
                finally:
                    elapsed = monotonic() - started
                    if (elapsed >= 10 or started - queued >= 60) and (task is None or not task.cancelled()):
                        phases = ""
                        if isinstance(details, dict):
                            phases = "; " + ", ".join(f"{name} {duration:.2f} s" for name, duration in details.items())
                        _LOGGER.warning(
                            "VerbrauchsMonitor: Hintergrundinitialisierung %s: Ausführung %.2f s, Wartezeit %.2f s%s",
                            key, elapsed, started - queued, phases,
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

"""Entry-owned source acquisition and conservative coverage tracking.

No entity is required. The local archive is authoritative; optional Recorder
history can supply genuine missing observations, but never certify coverage.
The recovery cursor persists, and chunks bound work, not the recovery horizon.
"""
import asyncio
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json
import logging
import sqlite3

from .backup_gate import async_database_job
from .manual_source import installation_identity
from .meter_readings import timestamped_sample, valid_sample
from .operational_epochs import EVIDENCE_CHANGED, stamp

_LOGGER = logging.getLogger(__name__)
_SOURCE_WARNING_DELAY = timedelta(seconds=60)
_ERRORS = (OSError, sqlite3.Error, ValueError, KeyError, TypeError, ArithmeticError, RuntimeError, ImportError)


class AcquisitionOwner:
    """Own one automatic register subscription for the entire entry lifetime."""

    def __init__(self, runtime):
        self.runtime = runtime
        self.hass = runtime.hass
        self.meter = runtime.meter
        self.direction = runtime.direction
        self.mid = str(self.meter['id'])
        self.source = self.meter[f'{self.direction}_entity']
        self.identity = installation_identity(self.meter, self.direction)
        context = [self.mid, self.direction, self.identity, self.source,
                   self.meter.get(f'{self.direction}_source_associated_at')]
        self.key = 'verbrauchsmonitor_capture_' + sha256(json.dumps(context).encode()).hexdigest()
        self.archive_key = f'verbrauchsmonitor_daily_{self.mid}_{self.direction}'
        self.state = None
        self.task = None
        self.closed = False
        self.unsubscribers = []
        self.cancel_start = lambda: None
        self.retry_reported = False
        self.last_error = None
        self.storage_failure_since = None
        self.status_changes = []
        self._source_warning_since = None
        self.source_label = f"{self.meter.get('name') or self.source} / {self.direction} ({self.source})"

    def bind(self, queue):
        """Subscribe before startup release, even if all VM entities are disabled."""
        from homeassistant.core import callback
        from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
        from homeassistant.util import dt as dt_util
        self.runtime._vm_entry_owned = True

        @callback
        def changed(event):
            count = len(self.status_changes)
            self.observe(event.data.get('new_state'), dt_util.utcnow())
            if len(self.status_changes) != count:
                tick(None)

        @callback
        def tick(_now):
            if self.runtime.started and not self.closed and (self.task is None or self.task.done()):
                self.task = self.hass.async_create_task(self.async_tick())

        self.unsubscribers = [async_track_state_change_event(self.hass, [self.source], changed),
                              self.hass.bus.async_listen(EVIDENCE_CHANGED, self.runtime.request_refresh),
                              async_track_time_interval(self.hass, tick, timedelta(minutes=1))]
        self.observe(self.hass.states.get(self.source), dt_util.utcnow())
        self.cancel_start = queue.submit(f'{self.mid}/{self.direction}/register_epochs', 0, self.async_start)

    def observe(self, state, now):
        """Queue every observed validity transition, including brief outages."""
        if self.closed:
            return
        self.runtime.observe(state)
        sample = timestamped_sample(state, self.meter, self.direction)
        valid = sample is not None and stamp(sample['at']) <= now
        previous = self.status_changes[-1][1] if self.status_changes else getattr(self, '_last_status', None)
        if valid != previous:
            self.status_changes.append((now.isoformat(), valid))
            self._last_status = valid

    async def async_start(self):
        await self.runtime.async_start()
        if not self.closed:
            # Coverage bookkeeping is separate from the prioritized startup
            # queue so a slow Recorder cannot postpone sensor initialization.
            self.task = self.hass.async_create_task(self.async_tick())

    async def _commit(self, state, kind=None, at=None, **details):
        from .database import commit_capture_checkpoint
        marker = None
        if kind:
            marker = {'store_key': self.archive_key, 'sample': {
                'at': at, 'capture_kind': kind, 'meter_id': self.mid,
                'direction': self.direction, 'installation_id': self.identity,
                'entity': self.source, **details}}
        await async_database_job(self.hass, commit_capture_checkpoint, self.hass, self.key, state, marker)
        self.state = state

    @staticmethod
    def _add_interval(state, first, last, previous=None, *, field='recovery'):
        if stamp(first) < stamp(last):
            item = {'start': first, 'end': last, 'cursor': first, 'previous': previous}
            pending = state.setdefault(field, [])
            if not any(row['start'] == first and row['end'] == last for row in pending):
                pending.append(item)

    async def _load(self, now):
        from .database import runtime_store_get
        _, saved = await async_database_job(self.hass, runtime_store_get, self.hass, self.key)
        from .capture_checkpoint import VERSION, validate
        state = deepcopy(saved) if saved is not None else {'schema_version': VERSION, 'recovery': [], 'last_check': None, 'missing_since': None}
        validate(state)
        state.setdefault('recorder_retry', [])
        prior = state.get('last_check')
        if prior and stamp(prior) < now:
            # This is a conservative interval of uncertain coverage, not a
            # claim that no readings exist or that the source was offline.
            self._add_interval(state, prior, now.isoformat(), state.get('last_sample'))
            await self._commit(state, 'restart_coverage_unverified', now.isoformat(), start=prior, end=now.isoformat())
        else:
            await self._commit(state)

    def _warn_source_if_due(self, since, now):
        """Debounce only logging; original availability evidence is never delayed."""
        if since and self._source_warning_since != since and now - stamp(since) >= _SOURCE_WARNING_DELAY:
            _LOGGER.warning('VerbrauchsMonitor: source unavailable for at least 60 seconds (%s)', self.source_label)
            self._source_warning_since = since

    async def _apply_status(self):
        while self.status_changes:
            at, valid = self.status_changes[0]
            state = deepcopy(self.state)
            if not valid and not state.get('missing_since'):
                state['missing_since'] = at
                previous = state.get('last_sample')
                if previous and stamp(previous['at']) <= stamp(at):
                    state['missing_previous'] = previous
                await self._commit(state, 'source_unavailable', at, start=at)
            elif valid and state.get('missing_since'):
                first = state['missing_since']
                previous = state.get('missing_previous')
                self._warn_source_if_due(first, stamp(at))
                self._add_interval(state, first, at, previous)
                state['missing_since'] = None
                state.pop('missing_previous', None)
                await self._commit(state, 'source_restored', at, start=first, end=at)
                self._source_warning_since = None
            self.status_changes.pop(0)

    async def _recover_chunk(self):
        """Read exact available Recorder states; persist before moving cursor."""
        if self.closed:
            return
        field = 'recovery' if self.state['recovery'] else 'recorder_retry'
        if not self.state.get(field):
            return
        from .capture_spool import stage, async_replay
        from .database import archived_automatic_samples, record_automatic_register_drop
        from homeassistant.util import dt as dt_util
        item = self.state[field][0]
        first, end = stamp(item['cursor']), stamp(item['end'])
        last = min(first + timedelta(days=1), end)
        if first >= last:
            raise ValueError('Invalid acquisition recovery interval')
        optional_failure = None
        try:
            from homeassistant.components.recorder import get_instance, history
            result = await get_instance(self.hass).async_add_executor_job(
                history.get_significant_states, self.hass, first, last, [self.source], None,
                False, False, False, False, False)
        except (ImportError, AttributeError) as err:
            # Recorder is optional (also in installations without any Recorder).
            optional_failure = 'unavailable'
            result = {}
        except Exception as err:  # Recorder-specific availability/SQL errors are external.
            optional_failure = 'retry'
            result = {}
            if not self.retry_reported:
                _LOGGER.warning('VerbrauchsMonitor: optional source recovery will retry (%s): %s', self.source_label, err)
                self.retry_reported = True
        if optional_failure == 'retry' and field == 'recorder_retry':
            return
        if optional_failure is None:
            self.retry_reported = False
        samples = []
        for raw in result.get(self.source, []):
            sample = timestamped_sample(raw, self.meter, self.direction)
            if sample and first <= stamp(sample['at']) < last and valid_sample(sample, self.meter, self.direction, last, last-first) is not None:
                samples.append(sample)
        await async_database_job(self.hass, stage, self.hass, self.mid, self.direction, samples)
        await async_replay(self.hass)
        # Detect provable decreases among recovered and already retained rows.
        # Never choose between contradictory samples at the same instant.
        stored = await async_database_job(self.hass, archived_automatic_samples, self.hass, self.mid, self.direction, first, last)
        groups = {}
        for sample in stored:
            value = valid_sample(sample, self.meter, self.direction, last, last-first)
            if value is not None:
                groups.setdefault(stamp(sample['at']), {})[value] = sample
        previous = item.get('previous')
        for _, group in sorted(groups.items()):
            if len(group) != 1:
                previous = None
                continue
            sample = next(iter(group.values()))
            if previous and stamp(previous['at']) < stamp(sample['at']):
                from .operational_epochs import automatic_drop_events
                now = dt_util.utcnow()
                if automatic_drop_events(self.meter, self.direction, previous, sample, now):
                    await async_database_job(self.hass, record_automatic_register_drop,
                                             self.hass, self.meter, self.direction, previous, sample, now)
                    self.runtime.request_refresh()
            previous = sample
        state = deepcopy(self.state)
        if last == end:
            state[field].pop(0)
        else:
            state[field][0].update(cursor=last.isoformat(), previous=previous)
        if optional_failure == 'retry':
            self._add_interval(state, first.isoformat(), last.isoformat(), item.get('previous'), field='recorder_retry')
        kind = 'recovery_local_only_coverage_unverified' if optional_failure else 'recovery_searched_coverage_unverified'
        await self._commit(state, kind, dt_util.utcnow().isoformat(),
                           start=first.isoformat(), end=last.isoformat(), observations=len(samples),
                           recorder_status=optional_failure or 'searched')

    async def async_tick(self):
        """Retry capture without requiring another source event; checkpoint health."""
        from homeassistant.util import dt as dt_util
        if self.closed:
            return
        try:
            now = dt_util.utcnow()
            self.observe(self.hass.states.get(self.source), now)
            if self.runtime.failed or self.runtime.raw_pending or self.runtime.pending:
                if self.runtime.failed and self.storage_failure_since is None:
                    self.storage_failure_since = now.isoformat()
                self.runtime.request_refresh()
            task = self.runtime.task
            if task is not None and task is not asyncio.current_task():
                await asyncio.shield(task)
            if self.state is None:
                await self._load(now)
            await self._apply_status()
            self._warn_source_if_due(self.state.get('missing_since'), dt_util.utcnow())
            if self.runtime.failed and self.storage_failure_since is None:
                self.storage_failure_since = now.isoformat()
            if self.storage_failure_since and not self.runtime.failed and not self.runtime.raw_pending and self.runtime.task is None:
                state = deepcopy(self.state)
                first = state.get('last_check') or self.storage_failure_since
                self._add_interval(state, first, now.isoformat(), state.get('last_sample'))
                await self._commit(state, 'storage_recovered_coverage_unverified', now.isoformat(), start=first, end=now.isoformat())
                self.storage_failure_since = None
            if (not self.runtime.failed and not self.runtime.raw_pending and not self.runtime.pending
                    and self.runtime.task is None and self.runtime.ready):
                state = deepcopy(self.state)
                prior = state.get('last_check')
                if prior is None or now - stamp(prior) >= timedelta(minutes=5):
                    state['last_check'] = now.isoformat()
                    sample = self.runtime.last
                    if sample and stamp(sample['at']) <= now:
                        state['last_sample'] = sample
                    await self._commit(state)
            await self._recover_chunk()
            self.last_error = None
        except _ERRORS as err:
            if self.storage_failure_since is None:
                self.storage_failure_since = dt_util.utcnow().isoformat()
            if self.last_error != str(err):
                _LOGGER.warning('VerbrauchsMonitor: capture checkpoint/recovery will retry (%s): %s', self.source_label, err)
            self.last_error = str(err)

    def close(self):
        """Stop accepting readings and retain unstaged data across removal."""
        if self.closed:
            return
        self.closed = True
        # Keep a copy before cancelling startup or unsubscribe callbacks. A
        # concurrent admitted stage may produce a duplicate receipt, which
        # content identity makes harmless. No raw row is silently discarded.
        from .capture_spool import retain_retired
        if self.runtime.raw_pending:
            retain_retired(self.hass, self.mid, self.direction, self.runtime.raw_pending)
        for unsubscribe in self.unsubscribers:
            unsubscribe()
        self.cancel_start()
        self.runtime.close()

    async def async_stop(self, _event=None):
        """Synchronize detached raw readings, even if close ran first."""
        from .capture_spool import async_flush_retired
        self.close()
        if self.task is not None and not self.task.done() and self.task is not asyncio.current_task():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        task = self.runtime.task
        if task is not None and task is not asyncio.current_task():
            await asyncio.gather(task, return_exceptions=True)
        capture = self.runtime.capture_task
        if capture is not None and not capture.done():
            await asyncio.gather(asyncio.shield(capture), return_exceptions=True)
        try:
            await async_flush_retired(self.hass)
        except _ERRORS as err:
            # Domain-owned maintenance retries even when there is no meter
            # left. The RAM batch is NOT acknowledged as durable on failure.
            _LOGGER.warning('VerbrauchsMonitor: detached capture still pending (%s): %s', self.source_label, err)
        self.runtime.raw_pending.clear()

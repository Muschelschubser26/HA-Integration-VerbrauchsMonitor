"""Coordinate automatic closing with durable acquisition and recovery.

Only new automatic archives participate. Existing immutable archives can be
used for rollover without reopening a historical capture job. A known pending
recovery interval must not exhaust the ordinary accounting retry budget.
"""
from datetime import datetime, date, time, timedelta, timezone
from contextlib import closing
from hashlib import sha256
import json
import sqlite3

from .backup_gate import async_database_job
from .const import DOMAIN
from .capture_spool import async_flush_retired, async_replay

WAIT = 'capture_recovery_pending'


def entry_runtime(hass, entry):
    return getattr(hass, 'data', {}).get(DOMAIN, {}).get(entry.entry_id)


def _overlaps(start, end, first, last):
    return datetime.fromisoformat(start) < last and datetime.fromisoformat(end) > first


def _bounds(period, now):
    return (datetime.combine(period[0], time.min, tzinfo=now.tzinfo),
            datetime.combine(period[1] + timedelta(days=1), time.min, tzinfo=now.tzinfo))


def _pending(owner, first, last):
    """Check only the unsettled period, not unrelated later source outages."""
    state = owner.state
    if state is None:
        return True
    if owner.last_error or owner.runtime.failed or owner.runtime.pending:
        return True
    if any(datetime.fromisoformat(sample['at']) < last for sample in owner.runtime.raw_pending):
        return True
    if any(datetime.fromisoformat(at) < last for at, _ in owner.status_changes):
        return True
    if state.get('missing_since') and datetime.fromisoformat(state['missing_since']) < last:
        return True
    # Initial local recovery must finish. A failed *optional* Recorder lookup
    # must not indefinitely block closing with independently proven boundaries.
    # Any late recovered raw evidence is still guarded at commit time.
    return any(_overlaps(row['cursor'], row['end'], first, last)
               for row in state.get('recovery', []))


def ensure_ready(hass, entry, pairs, period, now):
    """Reject a moving recovery cursor before calculating or publishing."""
    runtime = entry_runtime(hass, entry)
    if runtime is None:
        return
    first, last = _bounds(period, now)
    for owner in runtime.get('acquisition_owners', []):
        if (owner.mid, owner.direction) in pairs and _pending(owner, first, last):
            raise ValueError(WAIT)


async def prepare(hass, entry, pairs, period, now):
    """Drain detached and durable receipts before choosing closing readings."""
    if entry_runtime(hass, entry) is None:
        return False
    try:
        await async_flush_retired(hass)
        await async_replay(hass)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as err:
        raise ValueError(WAIT) from err
    ensure_ready(hass, entry, pairs, period, now)
    return True


def capture_pairs(snapshot):
    from .settlement_report import settlement_reading_rows
    return {(mid, direction) for mid, _, direction in settlement_reading_rows(snapshot)}


def boundary_windows(snapshot, now, max_age):
    """Fingerprint exactly the local raw observation windows used by billing.

    This is proportional to the number of tariff/assignment boundaries, not
    the lifetime size of the observation archive. Manual assignment anchors
    are already frozen in the settlement source snapshot.
    """
    from .pricing import tariff_intervals
    from .settlement_report import assignment_window_snapshots
    children = assignment_window_snapshots(snapshot) if 'assignment_windows_snapshot' in snapshot else [snapshot]
    windows = set()
    for child in children:
        start = date.fromisoformat(child['period_start'])
        end = date.fromisoformat(child['period_end'])
        for _, stop, _ in tariff_intervals(child['contract_snapshot'], child['tariffs_snapshot'], start, end):
            cutoff = datetime.combine(stop, time.min, tzinfo=now.tzinfo)
            if cutoff > now:
                continue
            first = (cutoff - max_age).astimezone(timezone.utc).isoformat()
            last = cutoff.astimezone(timezone.utc).isoformat()
            for mid, direction in capture_pairs(child):
                windows.add((f'verbrauchsmonitor_daily_{mid}_{direction}', first, last))
    return tuple(sorted(windows))


def boundary_token(hass, windows):
    """Read all relevant IDs in one SQLite snapshot, without any DB mutation."""
    from .database import database_path
    from .observation_archive import TABLE
    digest = sha256()
    with closing(sqlite3.connect(database_path(hass).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as connection:
        connection.execute('BEGIN')
        for key, first, last in windows:
            digest.update(json.dumps((key, first, last)).encode())
            for (ident,) in connection.execute(
                f"SELECT record_id FROM {TABLE} WHERE store_key=? AND observed_at>=? AND observed_at<? AND json_extract(payload,'$.capture_kind') IS NULL ORDER BY observed_at,record_id",
                (key, first, last)):
                digest.update(ident.encode())
    return digest.hexdigest()


def create_boundary_guard(hass, snapshot, period, now, max_age):
    """Freeze the raw input identity before collecting closing values."""
    windows = boundary_windows(snapshot, now, max_age)
    return (windows, boundary_token(hass, windows), capture_pairs(snapshot), *_bounds(period, now))


def verify_boundary_guard(hass, guard):
    """Called while holding the serialized archive/observation writer lock."""
    from .capture_spool import pending_for_period
    windows, expected, pairs, first, last = guard
    if pending_for_period(hass, pairs, first, last) or boundary_token(hass, windows) != expected:
        raise ValueError(WAIT)

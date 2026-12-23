"""Durable, idempotent acquisition inbox, separate from the primary database.

Only executor jobs may touch this directory. Acknowledgment means the file and
its directory entry have been synchronized, not merely queued in RAM. The
backup gate coordinates all calls with HA's backup lifecycle. No retention cap.
"""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import RLock
from tempfile import NamedTemporaryFile

_LOCK = RLock()
_REPLAY_LOCK = RLock()


def _directory(hass):
    from .data_paths import runtime_directory
    return runtime_directory(hass) / 'capture-inbox'


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stage(hass, meter_id, direction, samples):
    """Synchronize an immutable batch before attempting its SQLite commit."""
    if not samples:
        return
    from .observation_archive import validate
    if not meter_id or direction not in ('consumption', 'feed_in'):
        raise ValueError('Invalid capture identity')
    validate([{'store_key': f'verbrauchsmonitor_daily_{meter_id}_{direction}', 'sample': s} for s in samples])
    payload = json.dumps({'meter_id': meter_id, 'direction': direction, 'samples': samples},
                         ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    root = _directory(hass)
    with _LOCK:
        if not root.is_dir():
            from .data_paths import ensure_directory
            ensure_directory(root)
        target = root / (sha256(payload).hexdigest() + '.json')
        if target.exists():
            if target.read_bytes() != payload:
                raise ValueError('Capture inbox identity collision')
            _sync_dir(root)
            return
        tmp = None
        try:
            with NamedTemporaryFile(dir=root, prefix='.capture-', delete=False) as file:
                tmp = Path(file.name)
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, target)
            _sync_dir(root)
        finally:
            if tmp is not None and tmp.exists():
                tmp.unlink()


def _decode(raw):
    """Validate complete receipts including interrupted temporary writes."""
    from .observation_archive import validate
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {'meter_id', 'direction', 'samples'}
            or not isinstance(data['meter_id'], str) or not data['meter_id']
            or data['direction'] not in ('consumption', 'feed_in')
            or not isinstance(data['samples'], list) or not data['samples']):
        raise ValueError('Invalid capture receipt')
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if canonical != raw:
        raise ValueError('Incomplete or noncanonical capture receipt')
    validate([{'store_key': f"verbrauchsmonitor_daily_{data['meter_id']}_{data['direction']}", 'sample': sample}
              for sample in data['samples']])
    return data


def portable_observations(hass):
    """Snapshot durable receipts without acknowledging or replaying them.

    Call under the database writer lock, before reading its archive. A replay
    cannot commit between these two snapshots. Fail on damaged receipts.
    """
    root = _directory(hass)
    with _LOCK:
        if not root.is_dir():
            return []
        rows = []
        for path in sorted((*root.glob('*.json'), *root.glob('.capture-*'))):
            raw = path.read_bytes()
            if path.suffix == '.json' and path.stem != sha256(raw).hexdigest():
                raise ValueError('Capture inbox checksum mismatch')
            item = _decode(raw)
            key = f"verbrauchsmonitor_daily_{item['meter_id']}_{item['direction']}"
            rows.extend({'store_key': key, 'sample': sample} for sample in item['samples'])
        return rows


def replay(hass, batch_size=None):
    """Commit pending batches, including removed meters, then retire receipts.

    Return whether a further batch is necessary. A crash between SQL commit
    and unlink is harmless. Recover complete temporary files left before the
    atomic rename. Never delete or conceal a damaged receipt.
    """
    from .database import record_automatic_samples
    root = _directory(hass)
    error = None
    with _REPLAY_LOCK:
        # Never hold the filesystem lock across SQLite work. Fresh source
        # observations can be durably staged while the primary DB is locked.
        with _LOCK:
            if not root.is_dir():
                return False
            for path in root.glob('.capture-*'):
                try:
                    raw = path.read_bytes()
                    _decode(raw)
                    target = root / (sha256(raw).hexdigest() + '.json')
                    if target.exists() and target.read_bytes() != raw:
                        raise ValueError('Capture inbox identity collision')
                    with path.open('rb') as file:
                        os.fsync(file.fileno())
                    os.replace(path, target)
                    _sync_dir(root)
                except (ValueError, UnicodeError) as err:
                    # A partial receipt is not a valid reading. Preserve it,
                    # flag the fault, and continue committing other receipts.
                    error = err
            paths = sorted(root.glob('*.json'))
        processed = 0
        for path in paths:
            if batch_size is not None and processed >= batch_size:
                break
            with _LOCK:
                raw = path.read_bytes()
            try:
                if path.stem != sha256(raw).hexdigest():
                    raise ValueError('Capture inbox checksum mismatch')
                data = _decode(raw)
            except (ValueError, UnicodeError) as err:
                error = err
                continue
            record_automatic_samples(hass, data['meter_id'], data['direction'], data['samples'])
            with _LOCK:
                path.unlink()
                _sync_dir(root)
            processed += 1
        if error is not None:
            raise error
        return len(paths) > processed


async def async_replay(hass):
    """Serialize replay on the event loop; yield between bounded DB batches."""
    from .backup_gate import async_database_job, gate_for
    gate = gate_for(hass)
    if not hasattr(gate, '_capture_replay_lock'):
        gate._capture_replay_lock = asyncio.Lock()
    async with gate._capture_replay_lock:
        while await async_database_job(hass, replay, hass, 32):
            await asyncio.sleep(0)


def retain_retired(hass, meter_id, direction, samples):
    """Keep unacknowledged RAM observations across entry unload for retry.

    This is not a durable acknowledgment. The integration-wide retry service
    must persist them; a hardware failure before staging remains unavoidable.
    """
    from .backup_gate import gate_for
    gate = gate_for(hass)
    if not hasattr(gate, '_retired_capture_batches'):
        gate._retired_capture_batches = []
    if samples:
        gate._retired_capture_batches.append((meter_id, direction, list(samples)))


async def async_flush_retired(hass):
    """Stage detached registers without consulting live configuration."""
    from .backup_gate import async_database_job, gate_for
    gate = gate_for(hass)
    if not hasattr(gate, '_retired_capture_lock'):
        gate._retired_capture_lock = asyncio.Lock()
    async with gate._retired_capture_lock:
        batches = getattr(gate, '_retired_capture_batches', [])
        error = None
        for batch in list(batches):
            meter_id, direction, samples = batch
            try:
                await async_database_job(hass, stage, hass, meter_id, direction, samples)
            except (OSError, ValueError, TypeError, KeyError) as err:
                error = err
            else:
                batches.remove(batch)
        if error is not None:
            raise error


def pending_for_period(hass, pairs, first, last):
    """Check staged evidence at the commit boundary; no guessed attribution.

    A damaged receipt is an unresolved capture failure. Only inspect the
    inbox, never the full historical archive. A later receipt remains valid
    evidence for subsequent review, not permission to rewrite an archive.
    """
    from datetime import datetime
    root = _directory(hass)
    with _LOCK:
        if not root.is_dir():
            return False
        for path in (*root.glob('*.json'), *root.glob('.capture-*')):
            try:
                raw = path.read_bytes()
                if path.suffix == '.json' and path.stem != sha256(raw).hexdigest():
                    return True
                item = _decode(raw)
                if (item['meter_id'], item['direction']) not in pairs:
                    continue
                for sample in item['samples']:
                    at = datetime.fromisoformat(sample['at'])
                    if at.utcoffset() is None or first <= at < last:
                        return True
            except (ValueError, KeyError, TypeError, OSError):
                return True
    return False

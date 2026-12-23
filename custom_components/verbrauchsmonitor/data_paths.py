"""Private runtime paths and restart-safe migration of former locations.

The primary database remains in the configuration root. HA-managed storage is
not relocated by this module. Run migration before starting measurement tasks.
"""
from pathlib import Path
import hashlib
import errno
import os
import shutil


def data_directory(config_root: Path) -> Path:
    """Return the HACS-preserved directory, never a public HTTP directory."""
    return config_root / 'custom_components' / 'verbrauchsmonitor' / 'data'


def backup_directory(primary: Path) -> Path:
    return data_directory(primary.parent) / 'backup'


def runtime_directory(hass) -> Path:
    return data_directory(Path(hass.config.path('verbrauchsmonitor.db')).parent)


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def ensure_directory(path: Path) -> None:
    """Create and synchronize each new directory entry, rejecting symlinks."""
    if path.is_symlink():
        raise ValueError(f'Unsafe runtime directory: {path.name}')
    if path.is_dir():
        return
    if path.exists():
        raise ValueError(f'Runtime directory is not a directory: {path.name}')
    ensure_directory(path.parent)
    path.mkdir(exist_ok=True)
    sync_directory(path.parent)


def _digest(path: Path) -> str:
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def _move_verified(source: Path, target: Path, *, preserve_conflict=False) -> None:
    """Publish a verified copy without overwrite, then retire its source.

    If a restart occurs between publication and unlink, identical bytes make
    the next invocation safe. Conflicting capture receipts fail closed.
    Other conflicts are retained under deterministic recovery filenames.
    """
    if source.is_symlink() or not source.is_file():
        raise ValueError(f'Unsafe legacy runtime file: {source.name}')
    ensure_directory(target.parent)
    checksum = _digest(source)
    if target.is_symlink():
        raise ValueError(f'Unsafe runtime destination: {target.name}')
    if target.exists() and (not target.is_file() or _digest(target) != checksum):
        if not preserve_conflict:
            raise ValueError(f'Conflicting capture receipt: {source.name}')
        target = target.parent / f'{target.stem}-legacy-{checksum}{target.suffix}'
    if target.is_symlink():
        raise ValueError(f'Unsafe runtime destination: {target.name}')
    if not target.exists():
        # Normally both locations are on the same filesystem. A hard link
        # avoids copying large immutable backups; source remains until synced.
        try:
            os.link(source, target)
        except FileExistsError:
            pass
        except OSError as err:
            if err.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.EMLINK):
                raise
            # Cross-filesystem fallback. A deterministic temporary name allows
            # cleanup of interrupted copies while the original still exists.
            temporary = target.parent / ('.vm-move-' + hashlib.sha256(
                (target.name + checksum).encode()).hexdigest())
            if temporary.is_symlink():
                raise ValueError('Unsafe runtime migration temporary file')
            temporary.unlink(missing_ok=True)
            try:
                with temporary.open('xb') as handle, source.open('rb') as origin:
                    shutil.copyfileobj(origin, handle)
                    handle.flush()
                    shutil.copystat(source, temporary)
                    os.fsync(handle.fileno())
                if _digest(temporary) != checksum:
                    raise ValueError('Legacy runtime copy verification failed')
                try:
                    os.link(temporary, target)
                except FileExistsError:
                    pass
            finally:
                temporary.unlink(missing_ok=True)
    if target.is_symlink() or not target.is_file() or _digest(target) != checksum or _digest(source) != checksum:
        raise ValueError('Legacy runtime migration verification failed')
    with target.open('rb') as handle:
        os.fsync(handle.fileno())
    sync_directory(target.parent)
    source.unlink()
    sync_directory(source.parent)


def _move_tree(source: Path, target: Path, *, preserve_conflict=False) -> None:
    if source.is_symlink():
        raise ValueError(f'Unsafe legacy runtime directory: {source.name}')
    if not source.exists():
        return
    if not source.is_dir():
        raise ValueError(f'Invalid legacy runtime directory: {source.name}')
    for child in sorted(source.iterdir()):
        if child.is_dir() and not child.is_symlink():
            _move_tree(child, target / child.name, preserve_conflict=preserve_conflict)
        else:
            _move_verified(child, target / child.name, preserve_conflict=preserve_conflict)
    source.rmdir()
    sync_directory(source.parent)


def migrate_legacy_paths(hass) -> None:
    """Migrate every known historical private path, without a version cutoff.

    Call under the database admission gate before acquisition starts. Keep old
    files on any error; never move the primary database or its SQLite journals.
    Legacy HA Store data is handled by the existing verified Store migration.
    """
    root = Path(hass.config.path('verbrauchsmonitor.db')).parent
    data = data_directory(root)
    for directory in (root / "custom_components", data.parent, data):
        if directory.is_symlink():
            raise ValueError(f"Unsafe runtime directory: {directory.name}")
    ensure_directory(data)
    # Capture first: no pending receipt may be silently dropped on conflict.
    _move_tree(root / 'verbrauchsmonitor-capture-inbox', data / 'capture-inbox')
    old_data = root / 'verbrauchsmonitor'
    if old_data.is_symlink():
        raise ValueError('Unsafe legacy data directory')
    _move_tree(old_data / 'export', data / 'export', preserve_conflict=True)
    if old_data.is_dir() and not old_data.is_symlink() and not any(old_data.iterdir()):
        old_data.rmdir()
        sync_directory(root)
    status = root / 'verbrauchsmonitor-database-health.json'
    if status.exists() or status.is_symlink():
        _move_verified(status, data / 'database-health.json', preserve_conflict=True)
    # Only known VM backup names. If a backup still has a SQLite sidecar,
    # refuse to split the database from its journal; keep it for recovery.
    backups = sorted(set(root.glob('verbrauchsmonitor-backup*.db')) | set(root.glob('verbrauchsmonitor-pre-*.db')))
    for source in backups:
        if any(Path(str(source) + suffix).exists() or Path(str(source) + suffix).is_symlink()
               for suffix in ('-wal', '-shm', '-journal')):
            raise ValueError(f'Legacy backup has SQLite recovery files: {source.name}')
        _move_verified(source, data / 'backup' / source.name, preserve_conflict=True)
    for source in sorted(root.glob('.verbrauchsmonitor-import-*')):
        _move_tree(source, data / 'recovery' / source.name, preserve_conflict=True)
    # Interrupted old backup/diagnostic writes are not published as valid data.
    # Preserve them separately rather than discard unverified bytes.
    for pattern in ('verbrauchsmonitor-backup.db.tmp', '.verbrauchsmonitor-backup-*.tmp',
                    '.verbrauchsmonitor-migration-*.tmp', '.vm-health-*'):
        for source in sorted(root.glob(pattern)):
            _move_verified(source, data / 'recovery' / source.name, preserve_conflict=True)

"""Read-only periodic SQLite health check; results survive a damaged primary.

A separate status file is diagnostic only. Never repair, restore, delete, or
replace the database automatically. A bounded executor slice protects HA's
backup barrier; an interrupted check is explicitly *not* a successful check.
"""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from time import monotonic

from .data_paths import runtime_directory, ensure_directory

STATUS_FILE = 'database-health.json'
CHECK_BUDGET_SECONDS = 15


def read_health(hass):
    """Return the last durable diagnostic or an explicit unknown state."""
    try:
        result = json.loads((runtime_directory(hass) / STATUS_FILE).read_text(encoding='utf-8'))
        if not isinstance(result, dict) or result.get('version') != 1 or result.get('status') not in ('ok', 'error', 'incomplete', 'missing'):
            raise ValueError('Invalid database health record')
        return result
    except (OSError, ValueError, TypeError):
        return {'version': 1, 'status': 'unknown', 'checked_at': None}


def _save(hass, result):
    """Replace diagnostic atomically, retaining prior successful check time."""
    from .capture_spool import _sync_dir
    target = (runtime_directory(hass) / STATUS_FILE)
    ensure_directory(target.parent)
    tmp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=target.parent, prefix='.vm-health-', delete=False) as file:
            tmp = Path(file.name)
            json.dump(result, file, ensure_ascii=False, sort_keys=True)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, target)
        _sync_dir(target.parent)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def check_health(hass, *, full=True, budget=CHECK_BUDGET_SECONDS):
    """Verify a read-only consistent SQLite view, including foreign keys.

    Use a real integrity check, not just file existence. Busy/timeout states
    remain distinguishable from detected corruption. Never invoke migration or
    primary creation here. SQLite's progress handler bounds long scans.
    """
    from .database import database_path, SQLITE_SCHEMA_VERSION, _CORE_TABLES, _tables
    path = database_path(hass)
    previous = read_health(hass)
    result = {'version': 1, 'checked_at': datetime.now(timezone.utc).isoformat(),
              'check': 'full' if full else 'quick', 'status': 'incomplete',
              'last_success': previous.get('last_success'),
              'last_full_success': previous.get('last_full_success')}
    deadline = monotonic() + budget
    try:
        if not path.is_file():
            result.update(status='missing', detail='Primary SQLite database missing')
        else:
            with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=min(2, max(0, budget)))) as connection:
                connection.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
                connection.execute('PRAGMA query_only=ON')
                connection.execute('BEGIN')
                version = connection.execute('PRAGMA user_version').fetchone()[0]
                if version != SQLITE_SCHEMA_VERSION:
                    result.update(status='incomplete', detail=f'Unexpected SQLite schema {version}')
                elif not (_CORE_TABLES | {'vm_runtime_store', 'vm_reader_profiles', 'vm_automatic_observations'}) <= _tables(connection):
                    result.update(status='error', detail='Required SQLite tables missing')
                else:
                    command = 'PRAGMA integrity_check' if full else 'PRAGMA quick_check'
                    # No error-list cap is used to infer success: any non-ok
                    # result is a failure, even if further errors exist.
                    findings = connection.execute(command).fetchall()
                    if findings != [('ok',)]:
                        result.update(status='error', detail=str(findings[0][0]) if findings else 'Empty integrity result')
                    elif connection.execute('PRAGMA foreign_key_check').fetchone() is not None:
                        result.update(status='error', detail='Foreign key integrity check failed')
                    elif not connection.execute('SELECT 1 FROM vm_state WHERE id=1').fetchone():
                        result.update(status='error', detail='Missing primary state record')
                    else:
                        result.update(status='ok', detail='ok', last_success=result['checked_at'])
                        if full:
                            result['last_full_success'] = result['checked_at']
    except sqlite3.Error as err:
        code = (getattr(err, 'sqlite_errorcode', 0) or 0) & 255
        result.update(status='error' if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB) else 'incomplete', detail=str(err))
    except (OSError, ValueError) as err:
        result.update(status='incomplete', detail=str(err))
    _save(hass, result)
    return result

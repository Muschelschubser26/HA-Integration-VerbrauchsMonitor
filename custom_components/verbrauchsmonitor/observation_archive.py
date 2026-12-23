"""Append-only preservation of the automatic observations captured by VM.

This store is documentary evidence, not a second billing engine. Retain the
exact original payload even when its physical attribution is ambiguous; only
existing attribution and correction checks may admit it for calculation.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
from decimal import Decimal

PREFIX = 'verbrauchsmonitor_daily_'
FIELD = 'automatic_observations'
TABLE = 'vm_automatic_observations'


def _decimal(value):
    if isinstance(value, Decimal):
        return format(value, 'f')
    raise TypeError('Invalid observation payload')


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=_decimal, allow_nan=False)


def _record(row):
    if (not isinstance(row, dict) or set(row) != {'store_key', 'sample'}
            or not isinstance(row['store_key'], str) or not row['store_key'].startswith(PREFIX)
            or not isinstance(row['sample'], dict) or not row['sample']):
        raise ValueError('Invalid automatic observation archive record')
    sample = row['sample']
    # Never invent a timezone or time for a legacy observation. The original
    # payload remains exportable, but cannot be found by a dated lookup.
    try:
        instant = datetime.fromisoformat(sample['at'])
        at = instant.astimezone(timezone.utc).isoformat() if instant.utcoffset() is not None else None
    except (KeyError, ValueError, TypeError, OverflowError):
        at = None
    text = _encoded(sample)
    ident = sha256(_encoded(row).encode()).hexdigest()
    return ident, row['store_key'], at, text


def validate(rows):
    """Validate the entire incoming portable collection before any write."""
    if not isinstance(rows, list):
        raise ValueError('Invalid automatic observation archive')
    for row in rows:
        _record(row)


def append(connection, rows):
    """Union original observations; preserve conflicting payloads at one time."""
    for row in rows:
        record = _record(row)
        result = connection.execute(f'INSERT OR IGNORE INTO {TABLE}(record_id,store_key,observed_at,payload) VALUES(?,?,?,?)', record)
        if result.rowcount == 0:
            existing = connection.execute(f'SELECT record_id,store_key,observed_at,payload FROM {TABLE} WHERE record_id=?', (record[0],)).fetchone()
            if existing != record:
                raise ValueError('Automatic observation archive identity collision')


def archive_daily(connection, key, payload):
    """Retain both original samples before they can be replaced by a baseline."""
    if isinstance(key, str) and key.startswith(PREFIX) and isinstance(payload, dict):
        from .manual_source import is_manual_source
        append(connection, ({'store_key': key, 'sample': sample}
                            for name in ('prior_valid_sample', 'last_valid_sample')
                            if isinstance((sample := payload.get(name)), dict) and sample
                            and not is_manual_source(sample.get('entity'))))


def create(connection):
    """Schema migration 2 -> 3: seed existing raw observations, no reconstruction."""
    connection.execute(f'CREATE TABLE {TABLE} (record_id TEXT PRIMARY KEY, store_key TEXT NOT NULL, observed_at TEXT, payload TEXT NOT NULL)')
    connection.execute(f'CREATE INDEX idx_vm_automatic_observations_lookup ON {TABLE}(store_key,observed_at)')
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_runtime_store'").fetchone():
        for key, raw in connection.execute("SELECT store_key,payload FROM vm_runtime_store WHERE store_key LIKE 'verbrauchsmonitor_daily_%'"):
            archive_daily(connection, key, json.loads(raw))


def export(connection):
    """Return the complete collection, including unattributable legacy rows."""
    return [{'store_key': key, 'sample': json.loads(raw)} for key, raw in connection.execute(
        f'SELECT store_key,payload FROM {TABLE} ORDER BY store_key,observed_at,record_id')]


def lookup(connection, key, start, end):
    """Select an exact time range, without a quantity cap or guessed anchors."""
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError('Automatic observation lookup requires aware timestamps')
    first, last = (t.astimezone(timezone.utc).isoformat() for t in (start, end))
    return [json.loads(raw) for (raw,) in connection.execute(
        f"SELECT payload FROM {TABLE} WHERE store_key=? AND observed_at>=? AND observed_at<? AND json_extract(payload,'$.capture_kind') IS NULL ORDER BY observed_at,record_id",
        (key, first, last))]


def capture_audit(connection, key, start, end):
    """Return documentary coverage events, never billing readings."""
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError('Capture audit requires aware timestamps')
    first, last = (t.astimezone(timezone.utc).isoformat() for t in (start, end))
    return [json.loads(raw) for (raw,) in connection.execute(
        f"SELECT payload FROM {TABLE} WHERE store_key=? AND observed_at>=? AND observed_at<? AND json_extract(payload,'$.capture_kind') IS NOT NULL ORDER BY observed_at,record_id",
        (key, first, last))]

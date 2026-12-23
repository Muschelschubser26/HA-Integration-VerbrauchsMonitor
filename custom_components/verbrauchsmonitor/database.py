"""Local SQLite persistence for historical billing data.

Live Home Assistant sensor states are deliberately never written here. The
integration stores its validated domain payload in a transactional SQLite
snapshot. JSON remains the portable import/export format.
"""
from __future__ import annotations

import copy
import hashlib
import os
import tempfile
import threading
from functools import wraps, lru_cache
from contextlib import closing
import json
import re
import sqlite3
import uuid
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime, timezone
from pathlib import Path
from homeassistant.core import HomeAssistant

from .migrations import migrate_payload, migrate_sqlite, migration_path
from .data_paths import backup_directory, runtime_directory, ensure_directory, migrate_legacy_paths

SCHEMA_VERSION = 4
SQLITE_SCHEMA_VERSION = 3
_DB_WRITE_LOCK = threading.RLock()


def _serialized_db_write(function):
    """Serialize complete read-modify-write operations across executor threads."""
    @wraps(function)
    def wrapper(*args, **kwargs):
        with _DB_WRITE_LOCK:
            return function(*args, **kwargs)
    return wrapper


_EMPTY = {
    "schema_version": SCHEMA_VERSION,
    "contracts": [],
    "meters": [],
    "bookings": [],
    "physical_meter_periods": [],
    "advance_rates": [],
    "monthly_advances": [],
    "settlements": [],
    "migration": {"legacy_bookings_imported": False},
}


def database_path(hass: HomeAssistant) -> Path:
    """Return the primary SQLite database path in the HA configuration root."""
    return Path(hass.config.path("verbrauchsmonitor.db"))


def backup_path(hass: HomeAssistant) -> Path:
    """Return the single rolling SQLite backup path."""
    return backup_directory(database_path(hass)) / "verbrauchsmonitor-backup.db"


def _legacy_json_path(hass: HomeAssistant) -> Path:
    """Return the former JSON store path used by releases before SQLite."""
    return Path(hass.config.path(".storage", "verbrauchsmonitor_data.json"))


def _payload_1_to_2(data):
    """Introduce physical history and dated advance rates (legacy JSON)."""
    for key in ("contracts", "meters", "bookings", "physical_meter_periods", "advance_rates"):
        data.setdefault(key, [])
    data.setdefault("migration", {"legacy_bookings_imported": False})


def _payload_2_to_3(data):
    """Introduce monthly advance overrides; preserve legacy fields."""
    _payload_1_to_2(data)
    data.setdefault("monthly_advances", [])


def _payload_3_to_4(data):
    """Introduce frozen settlements; accept sparse historical snapshots."""
    _payload_2_to_3(data)
    data.setdefault("settlements", [])


_PAYLOAD_MIGRATIONS = {1: _payload_1_to_2, 2: _payload_2_to_3, 3: _payload_3_to_4}


def _normalize(data: dict) -> dict:
    """Upgrade and validate the domain payload independently of SQLite schema."""
    if not isinstance(data, dict) or type(data.get("schema_version", 1)) is not int or data.get("schema_version", 1) < 1:
        raise ValueError("Ungültige Datenbank")
    if data.get("schema_version", 1) != SCHEMA_VERSION:
        data = migrate_payload(data, SCHEMA_VERSION, _PAYLOAD_MIGRATIONS)
    for key in ("contracts", "meters", "bookings", "physical_meter_periods", "advance_rates", "monthly_advances", "settlements"):
        if not isinstance(data.get(key), list):
            raise ValueError(f"Ungültiger Datenbankbereich: {key}")
    data.setdefault("migration", {"legacy_bookings_imported": False})
    if "reader_profiles" in data:
        _validate_reader_profiles(data["reader_profiles"])
    if "runtime_store" in data and (not isinstance(data["runtime_store"], dict) or any(not isinstance(key, str) or not key.startswith("verbrauchsmonitor_") for key in data["runtime_store"])):
        raise ValueError("Invalid runtime store export")
    from .observation_archive import FIELD, validate
    if FIELD in data:
        validate(data[FIELD])
    _validate_booking_history(data)
    from .historical_statement import clean, plausibility
    for row in data['settlements']:
        if row.get('settlement_type') == 'historical':
            if not isinstance(row.get('historical_values'),dict) or not isinstance(row.get('contract_snapshot'),dict) or not row.get('contract_id') or clean(row['historical_values']) != row['historical_values'] or date.fromisoformat(row['period_end']) < date.fromisoformat(row['period_start']):
                raise ValueError('Invalid historical statement')
            if 'historical_review' in row and row['historical_review'] != plausibility(row['historical_values']):
                raise ValueError('Invalid historical review snapshot')
    _assign_settlement_numbers(data)
    if any(any(key in row for key in ("lifecycle", "replaces_settlement_id", "split_boundary_snapshot", "split_advance_amounts_snapshot", "split_archive_ids", "boundary_batch_snapshot", "coordinated_history_snapshot", "register_epoch_snapshot", "register_epoch_batch_snapshot"))
           for row in data["settlements"]):
        from .settlement_lifecycle import validate_history
        validate_history(data["settlements"])
    if any('physical_selection_snapshot' in row or 'annual_scope_snapshot' in row or 'partial_annual_archive_ids' in row or 'partial_annual_complete' in row
           for row in data['settlements']):
        from .annual_selection import validate_scoped_history
        validate_scoped_history(data['settlements'])
    return data


def _booking_snapshot(item):
    """Use exactly the JSON representation persisted in SQLite."""
    return json.loads(json.dumps(item, default=_json_default, allow_nan=False))


def _validate_booking_history(data):
    """Validate the optional additive audit; legacy ledgers need no migration."""
    history = data.get("booking_history", [])
    if not isinstance(history, list):
        raise ValueError("Invalid booking history")
    seen, deleted, latest = set(), set(), {}
    first, allocations = {}, {}
    for event in history:
        if not isinstance(event, dict) or set(event) not in ({"id", "booking_id", "at", "before", "after"},
                {"id", "booking_id", "at", "before", "after", "allocation"}):
            raise ValueError("Invalid booking history event")
        ident, booking_id = event["id"], event["booking_id"]
        if not isinstance(ident, str) or not ident or ident in seen or not isinstance(booking_id, str) or not booking_id or booking_id in deleted:
            raise ValueError("Invalid booking history identity")
        seen.add(ident)
        if not isinstance(event["at"], str) or datetime.fromisoformat(event["at"]).utcoffset() is None:
            raise ValueError("Invalid booking history timestamp")
        before, after = event["before"], event["after"]
        if (not isinstance(before, dict) or str(before.get("id")) != booking_id
                or (booking_id in latest and latest[booking_id] != before)):
            raise ValueError("Invalid previous booking")
        first.setdefault(booking_id, before)
        if "allocation" in event:
            from .booking_allocation import allocation_rows
            allocation = event["allocation"]
            if (after is not None or not isinstance(allocation, dict)
                    or set(allocation) not in ({"shares", "evidence", "children"},
                                               {"shares", "evidence", "children", "direction_correction"})
                    or ("direction_correction" in allocation and allocation["direction_correction"] is not True)):
                raise ValueError("Invalid booking allocation audit")
            children = allocation_rows(before, allocation["shares"], allocation["evidence"],
                                       direction_correction=allocation.get("direction_correction", False))
            if children != allocation["children"]:
                raise ValueError("Invalid booking allocation audit")
            for child in children:
                cid = child["id"]
                if cid in allocations or cid in first or cid == booking_id:
                    raise ValueError("Duplicate allocation identity")
                allocations[cid] = child
        if after is None:
            deleted.add(booking_id)
        elif not isinstance(after, dict) or str(after.get("id")) != booking_id or before == after:
            raise ValueError("Invalid edited booking")
        latest[booking_id] = after
    active = {}
    if latest or allocations:
        for row in data["bookings"]:
            ident = str(row.get("id"))
            if ident in latest or ident in allocations:
                active.setdefault(ident, []).append(row)
    for ident, after in latest.items():
        matches = active.get(ident, [])
        if after is None and matches:
            raise ValueError("Deleted booking identity cannot be reused")
        if after is not None and (len(matches) != 1 or _booking_snapshot(matches[0]) != after):
            raise ValueError("Current booking contradicts correction history")
    for ident, expected in allocations.items():
        actual = first.get(ident)
        if actual is None:
            matches = active.get(ident, [])
            actual = _booking_snapshot(matches[0]) if len(matches) == 1 else None
        if actual != expected:
            raise ValueError("Missing or modified allocation child")


def _protect_booking_history(previous, incoming):
    """An ordinary save or portable import cannot discard recorded changes."""
    events = previous.get("booking_history", [])
    if incoming.get("booking_history", [])[:len(events)] != events:
        raise ValueError("Booking history would be rolled back")


def _audit_booking_change(data, before, after):
    """Append original and resulting booking, without counting audit as cash."""
    data.setdefault("booking_history", []).append({
        "id": str(uuid.uuid4()), "booking_id": str(before["id"]),
        "at": datetime.now(timezone.utc).isoformat(),
        "before": _booking_snapshot(before), "after": _booking_snapshot(after),
    })


def _assign_settlement_numbers(data):
    """Assign missing archive identifiers without changing frozen financial inputs."""
    records = data["settlements"]
    sequence = max(0, int(data.get("settlement_sequence", 0)))
    seen = set()
    for record in records:
        number = record.get("settlement_number")
        if number:
            match = re.fullmatch(r"(?:JA|ZA|HA)-(?:V|E|VE)-[0-9]{8}-([0-9]{4,})", str(number))
            if not match or number in seen:
                raise ValueError("Invalid or duplicate settlement number")
            seen.add(number)
            sequence = max(sequence, int(match[1]))
    for record in sorted(records, key=lambda row: (str(row.get("created_at") or row.get("period_end") or ""), str(row.get("id") or ""))):
        if not record.get("settlement_number"):
            sequence += 1
            record["settlement_number"] = settlement_number(record, sequence)
    if sequence or "settlement_sequence" in data:
        data["settlement_sequence"] = sequence
    # New directional documents are independently identified but committed
    # together to keep cancellation, replacement and rollover atomic.
    from .settlement_directions import document_index
    for record in records:
        if record.get("billing_policy_version", 1) >= 2 and record.get("result_snapshot"):
            index = document_index(record)
            if "directional_documents_snapshot" in record and record["directional_documents_snapshot"] != index:
                raise ValueError("Invalid directional document identity")
            record["directional_documents_snapshot"] = index


def _json_default(value):
    """Serialize exact monetary Decimals as strings, never binary floats."""
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(f"Nicht JSON-serialisierbarer Datentyp: {type(value).__name__}")


def prepare_backup_files(hass):
    """Recover/checkpoint any WAL left after an unclean shutdown.

    HA's async admission barrier has already drained every integration job.
    Retain WAL and FULL durability for normal operation. No sidecar is
    explicitly removed: SQLite alone owns the journal and its recovery.
    """
    path = database_path(hass)
    with _DB_WRITE_LOCK:
        if path.is_file() and path.with_name(path.name + "-wal").exists():
            with closing(sqlite3.connect(path, timeout=5)) as connection:
                busy, _, _ = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if busy:
                    raise sqlite3.OperationalError("VerbrauchsMonitor WAL checkpoint busy")


_CORE_TABLES = frozenset({"vm_state", "vm_contracts", "vm_meters", "vm_bookings",
                          "vm_physical_meter_periods", "vm_advance_rates",
                          "vm_monthly_advances", "vm_migration_state"})


def _tables(connection):
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _sqlite_0_to_1(connection):
    """R115: establish the original authoritative transactional snapshot."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS vm_state ("
        "id INTEGER PRIMARY KEY CHECK (id = 1), "
        "payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )


def _sqlite_1_to_2(connection):
    """R169: project legacy snapshot to relational tables without changing its payload."""
    statements = """
                CREATE TABLE IF NOT EXISTS vm_contracts (
                    record_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vm_meters (
                    record_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL DEFAULT '',
                    contract_id TEXT REFERENCES vm_contracts(record_id) ON DELETE SET NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vm_bookings (
                    record_id TEXT PRIMARY KEY,
                    meter_id TEXT REFERENCES vm_meters(record_id) ON DELETE SET NULL,
                    contract_id TEXT REFERENCES vm_contracts(record_id) ON DELETE SET NULL,
                    direction TEXT, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vm_physical_meter_periods (
                    record_id TEXT PRIMARY KEY,
                    meter_id TEXT REFERENCES vm_meters(record_id) ON DELETE SET NULL,
                    direction TEXT NOT NULL, installed_at TEXT, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vm_advance_rates (
                    record_id TEXT PRIMARY KEY,
                    meter_id TEXT REFERENCES vm_meters(record_id) ON DELETE SET NULL,
                    contract_id TEXT REFERENCES vm_contracts(record_id) ON DELETE SET NULL,
                    direction TEXT NOT NULL,
                    effective_from TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vm_monthly_advances (
                    record_id TEXT PRIMARY KEY,
                    meter_id TEXT REFERENCES vm_meters(record_id) ON DELETE SET NULL,
                    direction TEXT NOT NULL, month TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vm_migration_state (
                    state_key TEXT PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_vm_meters_contract ON vm_meters(contract_id);
                CREATE INDEX IF NOT EXISTS idx_vm_bookings_meter_direction ON vm_bookings(meter_id, direction);
                CREATE INDEX IF NOT EXISTS idx_vm_periods_meter_direction ON vm_physical_meter_periods(meter_id, direction);
                CREATE INDEX IF NOT EXISTS idx_vm_rates_lookup ON vm_advance_rates(meter_id, direction, effective_from);
                CREATE INDEX IF NOT EXISTS idx_vm_monthly_lookup ON vm_monthly_advances(meter_id, direction, month);
            """
    for statement in statements.split(";"):
        if statement.strip():
            connection.execute(statement)
    row = connection.execute("SELECT payload FROM vm_state WHERE id = 1").fetchone()
    if row:
        legacy = json.loads(row[0])
        _normalize(copy.deepcopy(legacy))
        _sync_domain_tables(connection, legacy)


def _sqlite_2_to_3(connection):
    """Preserve captured automatic samples independently of rolling baselines."""
    from .observation_archive import create
    create(connection)


_SQLITE_MIGRATIONS = {0: _sqlite_0_to_1, 1: _sqlite_1_to_2, 2: _sqlite_2_to_3}


def _require_primary_or_fresh(path: Path) -> None:
    """Never initialize over evidence of a lost primary database.

    A rolling backup can lag runtime data or contain a pending exchange, so
    silently restoring it would also be unsafe. Require a coherent HA restore.
    Private migration staging directories have no such files.
    """
    if path.exists() or path.name != "verbrauchsmonitor.db":
        return
    candidates = (
        backup_directory(path) / "verbrauchsmonitor-backup.db",
        *path.parent.glob("verbrauchsmonitor-backup-[0-9]*.db"),
        *path.parent.glob("verbrauchsmonitor-pre-*.db"),
        path.with_name("verbrauchsmonitor-backup.db"),
        *backup_directory(path).glob("*.db"),
        *(path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")),
    )
    if any(candidate.exists() or candidate.is_symlink() for candidate in candidates):
        raise ValueError("Primary database missing but backup or journal exists; restore a consistent Home Assistant backup")


def _connect(path: Path) -> sqlite3.Connection:
    """Open SQLite; apply all missing schema steps atomically under the DB lock."""
    with _DB_WRITE_LOCK:
        return _connect_locked(path)


def _connect_locked(path: Path) -> sqlite3.Connection:
    """Validate the schema before changing it; retain an immutable migration backup."""
    _require_primary_or_fresh(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    database_existed = path.is_file()
    connection = sqlite3.connect(path, timeout=30)
    try:
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        migration_path(current_version, SQLITE_SCHEMA_VERSION, _SQLITE_MIGRATIONS)
        tables = _tables(connection)
        if current_version >= 2 and not _CORE_TABLES <= tables:
            raise ValueError("SQLite schema incomplete; refusing to recreate missing historical tables")
        if current_version == SQLITE_SCHEMA_VERSION and not {"vm_automatic_observations", "vm_runtime_store", "vm_reader_profiles"} <= tables:
            raise ValueError("SQLite schema incomplete; refusing to recreate missing observation or runtime history")
        if current_version == 1 and "vm_state" not in tables:
            raise ValueError("SQLite legacy snapshot missing")
        if current_version == 0 and tables and "vm_state" not in tables:
            raise ValueError("Unrecognized SQLite database")
        if current_version < 2 and database_existed:
            # Older interrupted upgrades may have created empty projections.
            # Never discard populated projections of ambiguous authority.
            for table in sorted((tables & _CORE_TABLES) - {"vm_state"}):
                if connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("Conflicting legacy SQLite projection; migration stopped")
        if current_version < SQLITE_SCHEMA_VERSION and database_existed:
            _create_migration_backup(path, f"sqlite-{current_version}",
                                     legacy_name="verbrauchsmonitor-pre-r169-backup.db" if current_version < 2 else None)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = FULL")
        if current_version == SQLITE_SCHEMA_VERSION and {"vm_runtime_store", "vm_reader_profiles"} <= tables:
            existing = dict(connection.execute("SELECT profile_id,version FROM vm_reader_profiles"))
            if all(existing.get(profile["id"], 0) >= profile["version"] for profile in _builtin_reader_profiles()):
                return connection
        # All DDL, domain backfill and schema markers commit together.
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            migrate_sqlite(connection, SQLITE_SCHEMA_VERSION, _SQLITE_MIGRATIONS)
            _ensure_reader_profiles(connection)
            connection.execute("CREATE TABLE IF NOT EXISTS vm_runtime_store (store_key TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            if current_version < SQLITE_SCHEMA_VERSION:
                if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise sqlite3.DatabaseError("SQLite migration integrity check failed")
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.DatabaseError("SQLite migration foreign key check failed")
        return connection
    except BaseException:
        connection.close()
        raise


@lru_cache(maxsize=1)
def _builtin_reader_profiles():
    return json.loads(Path(__file__).with_name("reader_profiles.json").read_text(encoding="utf-8"))


def _validate_reader_profiles(profiles):
    if not isinstance(profiles, list):
        raise ValueError("Invalid reader profile catalog")
    seen = set()
    allowed = {"consumption_entity", "feed_in_entity", "consumption_power_entity", "feed_in_power_entity", "shared_power_entity", "meter_number"}
    for profile in profiles:
        if not isinstance(profile, dict) or not re.fullmatch(r"[a-z0-9_]+", str(profile.get("id", ""))) or profile["id"] in seen:
            raise ValueError("Invalid or duplicate reader profile ID")
        seen.add(profile["id"])
        if type(profile.get("version")) is not int or profile["version"] < 1:
            raise ValueError("Invalid reader profile version")
        platforms = profile.get("platforms")
        roles = profile.get("roles")
        if not isinstance(platforms, list) or not platforms or not all(isinstance(v, str) and v for v in platforms):
            raise ValueError("Invalid reader profile platforms")
        if not isinstance(roles, dict) or not roles or not set(roles) <= allowed or not all(isinstance(v, list) and v and all(isinstance(x, str) and x for x in v) for v in roles.values()):
            raise ValueError("Invalid reader profile roles")
        match_any = profile.get("match_any")
        if not isinstance(match_any, list) or not match_any or not all(isinstance(group, list) and group and all(isinstance(role, str) and role in roles for role in group) and any(role in ("consumption_entity", "feed_in_entity") for role in group) for group in match_any):
            raise ValueError("Invalid reader profile signature")
        priority = profile.get("priority", [])
        if not isinstance(priority, list) or not all(isinstance(group, list) and group and all(isinstance(alias, str) and alias for alias in group) for group in priority):
            raise ValueError("Invalid reader profile priority")
        if profile.get("meter_number_decoder") not in (None, "sml_lgz_e320"):
            raise ValueError("Invalid reader profile decoder")
        if profile.get("counter_unit") not in ("Wh", "kWh", "MWh"):
            raise ValueError("Invalid reader profile unit")
    return profiles


def _store_reader_profiles(connection, profiles):
    for profile in _validate_reader_profiles(profiles):
        connection.execute("INSERT INTO vm_reader_profiles(profile_id,version,payload) VALUES(?,?,?) ON CONFLICT(profile_id) DO UPDATE SET version=excluded.version,payload=excluded.payload WHERE excluded.version > vm_reader_profiles.version", (profile["id"], profile["version"], json.dumps(profile, ensure_ascii=False, sort_keys=True)))


def _ensure_reader_profiles(connection):
    connection.execute("CREATE TABLE IF NOT EXISTS vm_reader_profiles (profile_id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL)")
    profiles = _builtin_reader_profiles()
    existing = dict(connection.execute("SELECT profile_id,version FROM vm_reader_profiles"))
    pending = [profile for profile in profiles if existing.get(profile["id"], 0) < profile["version"]]
    if pending:
        _store_reader_profiles(connection, pending)


def _read_reader_profiles(connection):
    return _validate_reader_profiles([json.loads(row[0]) for row in connection.execute("SELECT payload FROM vm_reader_profiles ORDER BY profile_id")])


@_serialized_db_write
def load_reader_profiles(hass):
    """Return the versioned profile catalog on an executor thread."""
    with closing(_connect(database_path(hass))) as connection:
        return _read_reader_profiles(connection)



def runtime_store_get(hass, key):
    """Return (present, payload); JSON null is a durable deletion tombstone."""
    path = database_path(hass)
    if path.exists():
        # A healthy WAL database supports concurrent read snapshots. Do not
        # acquire the write lock or perform schema/profile maintenance here.
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > SQLITE_SCHEMA_VERSION:
                raise ValueError("Unsupported SQLite schema version")
            if version == SQLITE_SCHEMA_VERSION and connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_runtime_store'").fetchone():
                row = connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()
                return (True, json.loads(row[0])) if row is not None else (False, None)
    with _DB_WRITE_LOCK:
        if not path.exists():
            load_data(hass)
        with closing(_connect(path)) as connection:
            row = connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()
            return (True, json.loads(row[0])) if row is not None else (False, None)


def measurement_journal_get(hass, key):
    """Resolve a confirmed journal redirect and read its canonical row in one snapshot."""
    from .journal_rebinding import resolve_sql_key, sql_fetch
    path = database_path(hass)
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > SQLITE_SCHEMA_VERSION:
                raise ValueError("Unsupported SQLite schema version")
            if version == SQLITE_SCHEMA_VERSION and connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_runtime_store'").fetchone():
                connection.execute("BEGIN")
                resolved = resolve_sql_key(connection, key)
                present, journal = sql_fetch(connection, resolved)
                return present, journal, resolved
    with _DB_WRITE_LOCK:
        if not path.exists():
            load_data(hass)
        with closing(_connect(path)) as connection:
            resolved = resolve_sql_key(connection, key)
            present, journal = sql_fetch(connection, resolved)
            return present, journal, resolved


def _protect_epoch_journal(previous, replacement):
    """Protect every persisted observation, correction and tombstone.

    Journal replacement is append-only, including journals without register
    epochs. Dedicated identity rebinding uses its own audited transaction.
    """
    from .measurement_history import validate_journal
    if previous is not None:
        if (not isinstance(previous, dict) or not isinstance(replacement, dict)
                or {k:v for k,v in previous.items() if k != 'events'} !=
                   {k:v for k,v in replacement.items() if k != 'events'}
                or not isinstance(replacement.get('events'), list)
                or replacement['events'][:len(previous['events'])] != previous['events']):
            raise ValueError('Write would roll back historical measurement evidence')
    if replacement is not None:
        # Ordinary persisted journals have already passed the acquisition or
        # correction clock checks. Check internal chronology, not the current
        # wall clock (e.g. after restoring a backup or correcting system time).
        # Preserve the existing stricter check for register evidence.
        from .journal_epoch_evidence import ACTION
        from .operational_epochs import RAW_ACTION
        has_epoch = any(isinstance(row, dict) and row.get('action') in (ACTION, RAW_ACTION)
                        for row in replacement.get('events', []))
        validate_journal(replacement, now=datetime.now(timezone.utc) if has_epoch else None)


@_serialized_db_write
def runtime_store_put(hass, key, payload, *, only_missing=False):
    """Persist one state independently of the ledger; avoid unchanged writes."""
    if not isinstance(key, str) or not key.startswith("verbrauchsmonitor_"):
        raise ValueError("Invalid runtime store key")
    path = database_path(hass)
    if not path.exists():
        load_data(hass)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=_json_default, allow_nan=False)
    with closing(_connect(path)) as connection, connection:
        from .measurement_history import PREFIX
        from .journal_rebinding import MARKER_PREFIX, resolve_sql_key
        if key.startswith(MARKER_PREFIX) or (key.startswith(PREFIX) and resolve_sql_key(connection, key) != key):
            raise ValueError("Frozen measurement journal or rebinding marker")
        if key.startswith(PREFIX):
            from .journal_rebinding import sql_fetch
            _, prior = sql_fetch(connection, key)
            if not (only_missing and prior is not None):
                _protect_epoch_journal(prior, payload)
        from .observation_archive import PREFIX as DAILY_PREFIX, archive_daily
        if key.startswith(DAILY_PREFIX):
            old = connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()
            if old:
                archive_daily(connection, key, json.loads(old[0]))
        if only_missing:
            connection.execute("INSERT OR IGNORE INTO vm_runtime_store(store_key,payload) VALUES(?,?)", (key, encoded))
        else:
            connection.execute("INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload WHERE payload<>excluded.payload", (key, encoded))
        result = json.loads(connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()[0])
        archive_daily(connection, key, result)
        return result


@_serialized_db_write
def append_period_reset_history(hass, record):
    """Upsert one reset attempt without discarding earlier audit evidence.

    Both read and write occur under the database writer lock, so concurrent
    attempts cannot replace each other's records. Legacy payload metadata is
    preserved; a malformed history must not be silently overwritten.
    """
    key = "verbrauchsmonitor_period_reset_history"
    if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not record["id"]:
        raise ValueError("Invalid reset audit identity")
    _, payload = runtime_store_get(hass, key)
    if payload is None:
        payload = {"entries": []}
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError("Invalid reset audit history")
    entries = list(payload["entries"])
    matches = [i for i, item in enumerate(entries) if isinstance(item, dict) and item.get("id") == record["id"]]
    if len(matches) > 1:
        raise ValueError("Duplicate reset audit identity")
    if matches:
        entries[matches[0]] = record
    else:
        entries.append(record)
    return runtime_store_put(hass, key, {**payload, "entries": entries})


def append_measurement_event(hass, journal, event, now, *, expected_target=None):
    """Persist one observation or audit event using the atomic batch writer."""
    return append_measurement_events(hass,journal,[event],now,expected_target=expected_target)


@_serialized_db_write
def append_measurement_events(hass, journal, events, now, *, expected_target=None):
    """Commit a validated batch once; reject stale selected rows under the lock."""
    from .measurement_history import journal_key, append_event, validate_journal
    _require_no_pending_exchange(hass)
    key = journal_key(journal["meter_id"], journal["direction"], journal["installation_id"])
    validate_journal(journal, now=now)
    present, existing = runtime_store_get(hass, key)
    if present and existing is None:
        raise ValueError("Measurement journal was deleted")
    if present:
        if {k:v for k,v in existing.items() if k != "events"} != {k:v for k,v in journal.items() if k != "events"}:
            raise ValueError("Measurement installation identity changed")
        journal = existing
    elif journal["events"]:
        raise ValueError("New journal must start empty")
    if expected_target is not None and expected_target not in validate_journal(journal)["readings"]:
        raise ValueError("Selected measurement changed")
    for event in events:
        if event.get("action") in ("boundary_correct", "register_epoch_evidence", "register_raw_observation"):
            raise ValueError("Use the coordinated physical correction workflow")
        journal=append_event(journal,event,now=now)
    return runtime_store_put(hass, key, journal)


@_serialized_db_write
def record_journal_epoch_evidence(hass, expected, event, now, *, confirmed=False, meter_context=None):
    """Persist a confirmed historical proof without changing live readings.

    Compare the entire selected journal under the writer lock. An identical
    retry is safe; a concurrent edit or an identity redirect requires reselect.
    """
    from .measurement_history import journal_key, append_event, validate_journal
    from .journal_epoch_evidence import ACTION
    if confirmed is not True or event.get('action') != ACTION:
        raise ValueError('Historical register evidence requires confirmation')
    _require_no_pending_exchange(hass)
    key = journal_key(expected['meter_id'], expected['direction'], expected['installation_id'])
    present, current, resolved = measurement_journal_get(hass, key)
    if resolved != key or not present or current is None:
        raise ValueError('Historical measurement journal changed')
    validate_journal(expected, now=now)
    if meter_context is not None:
        from .journal_epoch_evidence import validate_meter_window
        validate_meter_window(expected, event.get('window'), meter_context, expected['direction'])
    planned = append_event(expected, event, now=now)
    if current == planned:
        return copy.deepcopy(current)
    if current != expected:
        raise ValueError('Historical measurement journal changed')
    return runtime_store_put(hass, key, planned)


@_serialized_db_write
def record_automatic_register_drop(hass, meter, direction, previous, current, now):
    """Persist a real same-installation decrease without guessing the cause.

    Both raw readings commit together. Capture retries are idempotent and do
    not write again. Ordinary monotone acquisition remains unchanged.
    """
    from .operational_epochs import automatic_drop_events
    from .manual_source import journal_for_entry
    from .measurement_history import append_event, journal_key
    events = automatic_drop_events(meter, direction, previous, current, now)
    if not events:
        return None
    _require_no_pending_exchange(hass)
    first = datetime.fromisoformat(events[0]['measured_at'])
    journal = journal_for_entry(hass, meter, direction, first)
    key = journal_key(journal['meter_id'], journal['direction'], journal['installation_id'])
    saved = journal
    known = {event['id']: event for event in journal['events']}
    for event in events:
        prior = known.get(event['id'])
        if prior is not None:
            if {k:v for k,v in prior.items() if k != 'recorded_at'} != {k:v for k,v in event.items() if k != 'recorded_at'}:
                raise ValueError('Conflicting raw register observation identity')
            continue
        journal = append_event(journal, event, now=now)
    if journal != saved:
        return runtime_store_put(hass, key, journal)
    return copy.deepcopy(journal)


@_serialized_db_write
def preview_coupled_journal_epoch(hass, expected, event, now, meter_context, *, legacy_timezone=None):
    """Plan every attributable affected archive without changing persistent data."""
    from .coupled_epoch import plan_coupled_archives
    from .measurement_history import journal_key, append_event
    from .journal_epoch_evidence import ACTION, validate_meter_window
    if event.get('action') != ACTION:
        raise ValueError('Historical register evidence required')
    _require_no_pending_exchange(hass)
    key = journal_key(expected['meter_id'], expected['direction'], expected['installation_id'])
    if measurement_journal_get(hass, key) != (True, expected, key):
        raise ValueError('Historical measurement journal changed')
    validate_meter_window(expected, event.get('window'), meter_context, expected['direction'])
    planned = append_event(expected, event, now=now)
    return plan_coupled_archives(load_data(hass), meter_context, expected, planned, event, legacy_timezone=legacy_timezone)


@_serialized_db_write
def record_coupled_journal_epoch(hass, expected, event, now, meter_context, commands, *, confirmed=False, legacy_timezone=None):
    """Apply an explicitly previewed journal/annual archive correction atomically.

    Stale or incomplete affected-archive sets are rejected before any write.
    Exact retries verify both sides, including the complete replacement batch.
    """
    from .measurement_history import journal_key, append_event
    from .journal_epoch_evidence import ACTION, validate_meter_window
    if confirmed is not True or event.get('action') != ACTION or not isinstance(commands, list):
        raise ValueError('Coupled register correction requires confirmation')
    _require_no_pending_exchange(hass)
    key = journal_key(expected['meter_id'], expected['direction'], expected['installation_id'])
    validate_meter_window(expected, event.get('window'), meter_context, expected['direction'])
    planned = append_event(expected, event, now=now)
    state = measurement_journal_get(hass, key)
    if state == (True, expected, key):
        if preview_coupled_journal_epoch(hass, expected, event, now, meter_context, legacy_timezone=legacy_timezone) != commands:
            raise ValueError('Affected archives changed; review correction again')
        if not commands:
            return record_journal_epoch_evidence(hass, expected, event, now, confirmed=True, meter_context=meter_context), []
    elif state != (True, planned, key):
        raise ValueError('Historical measurement journal changed')
    elif not commands:
        return copy.deepcopy(planned), []
    replacements = _correct_settlement_register_epoch_batch(
        hass, commands, confirmed=True, journal_update=(key, expected, planned))
    return copy.deepcopy(planned), replacements


@_serialized_db_write
def verify_runtime_migration(hass, key, expected):
    """Optimize and independently verify the committed payload before cleanup."""
    path = database_path(hass)
    if runtime_store_get(hass, key) != (True, expected):
        return False
    with closing(_connect(path)) as connection:
        connection.execute("PRAGMA optimize")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            return False
    return runtime_store_get(hass, key) == (True, expected)


def _runtime_store_export(hass):
    with closing(_connect(database_path(hass))) as connection:
        return {key: json.loads(value) for key,value in connection.execute("SELECT store_key,payload FROM vm_runtime_store ORDER BY store_key")}


@_serialized_db_write
def record_automatic_samples(hass, meter_id, direction, samples):
    """Store actual source observations in one transaction, without repricing."""
    from .observation_archive import append
    if not samples:
        return
    if direction not in ('consumption', 'feed_in') or not meter_id:
        raise ValueError('Missing automatic observation identity')
    path = database_path(hass)
    if not path.exists():
        load_data(hass)
    key = f"verbrauchsmonitor_daily_{meter_id}_{direction}"
    with closing(_connect(path)) as connection, connection:
        append(connection, ({'store_key': key, 'sample': sample} for sample in samples))


def archived_automatic_samples(hass, meter_id, direction, start, end):
    """Read retained source observations; callers still verify physical identity."""
    from .observation_archive import lookup
    path = database_path(hass)
    if not path.exists():
        _require_primary_or_fresh(path)
        return []
    with closing(_connect(path)) as connection:
        return lookup(connection, f"verbrauchsmonitor_daily_{meter_id}_{direction}", start, end)




def archived_period_anchor(hass, meter, direction, start, end):
    """Find the first proven local period reading without materializing a year.

    This is only an anchor for the current physical/source interval. Exact
    correction/tombstone decisions win; contradictory original values stop
    selection rather than silently choosing a value. End is inclusive.
    """
    from .meter_readings import valid_sample
    from .manual_source import read_journal, boundary_installation, installation_identity
    from .acquisition_switch import source_view_at
    from .automatic_readings import mutation_index
    from .observation_archive import TABLE
    from datetime import timedelta
    if start.utcoffset() is None or end.utcoffset() is None or start > end:
        return None
    if boundary_installation(meter, direction, start + timedelta(microseconds=1)) != installation_identity(meter, direction):
        return None
    source = meter.get(f'{direction}_entity')
    if source_view_at(meter, direction, start).get(f'{direction}_entity') != source:
        return None
    path = database_path(hass)
    if not path.exists():
        _require_primary_or_fresh(path)
        return None
    overrides = mutation_index(read_journal(hass, meter, direction))
    first, last = (t.astimezone(timezone.utc).isoformat() for t in (start, end))
    cutoff = end + timedelta(microseconds=1)
    found = None
    with closing(_connect(path)) as connection:
        for at, raw in connection.execute(
                f"SELECT observed_at,payload FROM {TABLE} WHERE store_key=? AND observed_at>=? AND observed_at<=? AND json_extract(payload,'$.capture_kind') IS NULL ORDER BY observed_at,record_id",
                (f'verbrauchsmonitor_daily_{meter["id"]}_{direction}', first, last)):
            if found is not None and at != found[0]:
                break
            sample = json.loads(raw)
            value = valid_sample(sample, meter, direction, cutoff, cutoff-start)
            if value is None:
                continue
            value = overrides.get((at, source), value)
            if value is None:
                continue
            if found is not None and found[1] != value:
                raise ValueError('Conflicting local period opening observations')
            found = (at, value)
    return found

@_serialized_db_write
def commit_capture_checkpoint(hass, key, state, marker):
    """Atomically advance coverage state and preserve its documentary event."""
    from .observation_archive import append
    from .capture_checkpoint import PREFIX, validate
    if not key.startswith(PREFIX):
        raise ValueError('Invalid capture checkpoint identity')
    validate(state)
    path = database_path(hass)
    if not path.exists():
        load_data(hass)
    encoded = json.dumps(state, ensure_ascii=False, sort_keys=True, allow_nan=False)
    with closing(_connect(path)) as connection, connection:
        if marker is not None:
            append(connection, [marker])
        connection.execute("INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload", (key, encoded))


def capture_audit(hass, meter_id, direction, start, end):
    """Read recorded capture gaps and recovery attempts; not consumption data."""
    from .observation_archive import capture_audit as lookup
    path = database_path(hass)
    if not path.exists():
        _require_primary_or_fresh(path)
        return []
    with closing(_connect(path)) as connection:
        return lookup(connection, f'verbrauchsmonitor_daily_{meter_id}_{direction}', start, end)

def _sync_domain_tables(connection: sqlite3.Connection, data: dict) -> None:
    """Synchronize separated domain tables from one validated snapshot.

    All replacement statements run in the caller's SQLite transaction. The
    separated tables are the read authority for these record collections;
    vm_state remains a compatibility snapshot for rollback and JSON export.
    """
    tables = (
        "vm_bookings", "vm_physical_meter_periods", "vm_advance_rates",
        "vm_monthly_advances", "vm_migration_state",
    )
    for table in tables:
        connection.execute(f"DELETE FROM {table}")

    def payload(record: dict) -> str:
        return json.dumps(record, ensure_ascii=False, sort_keys=True, default=_json_default)

    seen_ids: dict[str, set[str]] = {}

    def storage_id(record: dict, prefix: str, index: int) -> str:
        # Legacy records without IDs and duplicate legacy IDs remain lossless.
        # Synthetic storage keys are deterministic and never alter payloads.
        base = str(record.get("id") or f"legacy-{prefix}-{index}")
        used = seen_ids.setdefault(prefix, set())
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}#{suffix}"
            suffix += 1
        used.add(candidate)
        return candidate

    # Config-entry options are the live authority for these two domains.
    # Empty lists in an ordinary ledger write must not erase their projection.
    contract_entries = {row[0]: row[1] for row in connection.execute("SELECT record_id, entry_id FROM vm_contracts")}
    meter_entries = {row[0]: row[1] for row in connection.execute("SELECT record_id, entry_id FROM vm_meters")}
    if data.get("contracts") or data.get("meters"):
        connection.execute("DELETE FROM vm_meters")
    if data.get("contracts"):
        connection.execute("DELETE FROM vm_contracts")
    for index, record in enumerate(data.get("contracts", [])):
        record_id = storage_id(record, "contract", index)
        connection.execute("INSERT INTO vm_contracts(record_id,entry_id,payload) VALUES(?,?,?)", (record_id, contract_entries.get(record_id, ""), payload(record)))
    known_contracts = {row[0] for row in connection.execute("SELECT record_id FROM vm_contracts")}
    for index, record in enumerate(data.get("meters", [])):
        contract_id = str(record.get("contract_id")) if record.get("contract_id") is not None else None
        if contract_id not in known_contracts:
            contract_id = None
        record_id = storage_id(record, "meter", index)
        connection.execute("INSERT INTO vm_meters(record_id,entry_id,contract_id,payload) VALUES(?,?,?,?)", (record_id, meter_entries.get(record_id, ""), contract_id, payload(record)))
    known_meters = {row[0] for row in connection.execute("SELECT record_id FROM vm_meters")}
    for index, record in enumerate(data.get("bookings", [])):
        meter_id = str(record.get("meter_id")) if record.get("meter_id") is not None else None
        contract_id = str(record.get("contract_id")) if record.get("contract_id") is not None else None
        connection.execute("INSERT INTO vm_bookings(record_id,meter_id,contract_id,direction,payload) VALUES(?,?,?,?,?)", (storage_id(record, "booking", index), meter_id if meter_id in known_meters else None, contract_id if contract_id in known_contracts else None, record.get("direction"), payload(record)))
    for index, record in enumerate(data.get("physical_meter_periods", [])):
        meter_id = str(record.get("meter_id")) if record.get("meter_id") is not None else None
        connection.execute("INSERT INTO vm_physical_meter_periods(record_id,meter_id,direction,installed_at,payload) VALUES(?,?,?,?,?)", (storage_id(record, "period", index), meter_id if meter_id in known_meters else None, str(record.get("direction", "")), record.get("installed_at"), payload(record)))
    for index, record in enumerate(data.get("advance_rates", [])):
        meter_id = str(record.get("meter_id")) if record.get("meter_id") is not None else None
        contract_id = str(record.get("contract_id")) if record.get("contract_id") is not None else None
        connection.execute("INSERT INTO vm_advance_rates(record_id,meter_id,contract_id,direction,effective_from,payload) VALUES(?,?,?,?,?,?)", (storage_id(record, "rate", index), meter_id if meter_id in known_meters else None, contract_id if contract_id in known_contracts else None, str(record.get("direction", "")), str(record.get("effective_from", "")), payload(record)))
    for index, record in enumerate(data.get("monthly_advances", [])):
        meter_id = str(record.get("meter_id")) if record.get("meter_id") is not None else None
        connection.execute("INSERT INTO vm_monthly_advances(record_id,meter_id,direction,month,payload) VALUES(?,?,?,?,?)", (storage_id(record, "monthly-advance", index), meter_id if meter_id in known_meters else None, str(record.get("direction", "")), str(record.get("month", "")), payload(record)))
    migration = data.get("migration", {})
    connection.execute("INSERT INTO vm_migration_state(state_key,payload) VALUES('integration',?)", (payload(migration),))


@_serialized_db_write
def sync_config_entries(hass: HomeAssistant, entries) -> None:
    """Project all configured contracts and meters into relational tables.

    Config-entry options remain authoritative. The projection uses nullable
    foreign keys for unresolved legacy links while preserving the full option
    payload unchanged.
    """
    path = database_path(hass)
    entries = list(entries)
    configured_periods = []
    has_configured_periods = False
    for entry in entries:
        options = entry.options
        if "physical_meter_periods" in options:
            has_configured_periods = True
            configured_periods.extend(
                dict(record) for record in options.get("physical_meter_periods", [])
                if isinstance(record, dict)
            )
    with closing(_connect(path)) as connection:
        with connection:
            def encoded(item):
                return json.dumps(item, ensure_ascii=False, sort_keys=True, default=_json_default)
            for e in entries:
                key = f"verbrauchsmonitor_purged_contracts_{e.entry_id}"
                row = connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()
                if row and purge_recovery_options(e.options, json.loads(row[0])) != dict(e.options):
                    raise ValueError("contract_purge_recovery_required")
            expected_contracts = {(str(c["id"]), str(e.entry_id), encoded(c))
                for e in entries for c in e.options.get("contracts", []) if c.get("id") is not None}
            known = {row[0] for row in expected_contracts}
            expected_meters = {(str(m["id"]), str(e.entry_id), str(m.get("contract_id")) if str(m.get("contract_id")) in known else None, encoded(m))
                for e in entries for m in e.options.get("meters", []) if m.get("id") is not None}
            existing_contracts = set(connection.execute("SELECT record_id,entry_id,payload FROM vm_contracts"))
            existing_meters = set(connection.execute("SELECT record_id,entry_id,contract_id,payload FROM vm_meters"))
            # Inspect payload identities before any ID-keyed projection, including
            # the fast path. SQL suffix keys do not establish register identity.
            from .register_collision import raw_rows, duplicate_ids, merge_physical_rows, ERROR
            physical_rows = raw_rows(connection)
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_exchange_journal'").fetchone():
                for pending_id, raw_after in connection.execute("SELECT exchange_id,after_payload FROM vm_exchange_journal WHERE status='prepared'"):
                    from .register_collision import event_for
                    from .coordinated_history import event_for as coordinated_event
                    pending = {'id':pending_id, 'after':json.loads(raw_after)}
                    from .journal_rebinding import event_for as rebinding_event
                    from .tariff_correction import event_for as tariff_event
                    if event_for(pending) or coordinated_event(pending) or rebinding_event(pending) or tariff_event(pending):
                        raise ValueError(ERROR)
            # Reject contradictions before projecting away historic evidence.
            merge_physical_rows([r['payload'] for r in physical_rows], configured_periods)
            existing_periods = dict(connection.execute("SELECT record_id,payload FROM vm_physical_meter_periods"))
            if (expected_contracts == existing_contracts and expected_meters == existing_meters
                    and all(item.get("id") and existing_periods.get(str(item["id"])) == encoded(item) for item in configured_periods)
                    and not any(e.options.get("retired_contracts") for e in entries)):
                return
            connection.execute("DELETE FROM vm_meters")
            connection.execute("DELETE FROM vm_contracts")
            for entry in entries:
                entry_id = str(entry.entry_id)
                retired = entry.options.get("retired_contracts", [])
                if retired:
                    key = f"verbrauchsmonitor_retired_contracts_{entry_id}"
                    previous = connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()
                    archived = {str(c["id"]): c for c in (json.loads(previous[0]) if previous else []) if c.get("id")}
                    archived.update({str(c["id"]): c for c in retired if c.get("id")})
                    payload = json.dumps(list(archived.values()), ensure_ascii=False, sort_keys=True, default=_json_default, allow_nan=False)
                    connection.execute("INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload WHERE payload<>excluded.payload", (key,payload))
                for contract in entry.options.get("contracts", []):
                    if contract.get("id") is None:
                        continue
                    connection.execute(
                        "INSERT INTO vm_contracts(record_id,entry_id,payload) VALUES(?,?,?)",
                        (str(contract["id"]), entry_id, json.dumps(contract, ensure_ascii=False, sort_keys=True, default=_json_default)),
                    )
            known_contracts = {row[0] for row in connection.execute("SELECT record_id FROM vm_contracts")}
            for entry in entries:
                entry_id = str(entry.entry_id)
                for meter in entry.options.get("meters", []):
                    if meter.get("id") is None:
                        continue
                    contract_id = str(meter.get("contract_id")) if meter.get("contract_id") is not None else None
                    if contract_id not in known_contracts:
                        contract_id = None
                    connection.execute(
                        "INSERT INTO vm_meters(record_id,entry_id,contract_id,payload) VALUES(?,?,?,?)",
                        (str(meter["id"]), entry_id, contract_id, json.dumps(meter, ensure_ascii=False, sort_keys=True, default=_json_default)),
                    )
            # Rebuild ledger relationship columns against the freshly projected
            # config-entry IDs. Keep the option-backed parent tables untouched.
            snapshot_row = connection.execute("SELECT payload FROM vm_state WHERE id = 1").fetchone()
            snapshot = json.loads(snapshot_row[0]) if snapshot_row else copy.deepcopy(_EMPTY)
            snapshot["contracts"] = []
            snapshot["meters"] = []
            # A compatibility snapshot may be older than normalized history.
            # Reproject only from the actual read authority, never stale copies.
            for key in ("bookings", "physical_meter_periods", "advance_rates", "monthly_advances"):
                snapshot[key] = [json.loads(row[0]) for row in connection.execute(f"SELECT payload FROM vm_{key} ORDER BY rowid")]
            migration = connection.execute("SELECT payload FROM vm_migration_state WHERE state_key='integration'").fetchone()
            if migration:
                snapshot["migration"] = json.loads(migration[0])
            if has_configured_periods:
                # Config-entry options are the transactionally committed
                # source for exchange segments. Merge by stable ID with
                # existing ledger history, then project them to SQLite.
                merged_periods = {
                    str(item.get("id")): item
                    for item in snapshot.get("physical_meter_periods", [])
                    if isinstance(item, dict) and item.get("id")
                }
                from collections import Counter
                # Exact unkeyed mirrors are paired by their full payload and
                # multiplicity. No generated ID, lost row or repeated append.
                unkeyed = [item for item in snapshot["physical_meter_periods"] if not item.get("id")]
                mirrored = Counter(encoded(item) for item in unkeyed)
                for item in configured_periods:
                    if item.get("id"):
                        merged_periods[str(item["id"])] = item
                    elif mirrored[encoded(item)]:
                        mirrored[encoded(item)] -= 1
                    else:
                        unkeyed.append(item)
                snapshot["physical_meter_periods"] = unkeyed + list(merged_periods.values())
            _sync_domain_tables(connection, snapshot)


def _read(path: Path, *, persist_migration=False) -> dict:
    """Read the current snapshot, or return an empty validated structure."""
    if not path.exists():
        _require_primary_or_fresh(path)
        return copy.deepcopy(_EMPTY)
    with closing(_connect(path)) as connection:
        with connection:
            connection.execute("BEGIN")
            row = connection.execute("SELECT payload FROM vm_state WHERE id = 1").fetchone()
            if row is None:
                data = copy.deepcopy(_EMPTY)
            else:
                try:
                    data = json.loads(row[0])
                except (TypeError, json.JSONDecodeError) as err:
                    raise ValueError("SQLite-Datenbank enthält einen ungültigen Datenbestand") from err
            # R169 read-path cutover for persisted domain records. The snapshot
            # is retained as rollback/export metadata, while normalized tables
            # are authoritative for the separated record collections.
            for key, table in (
                ("contracts", "vm_contracts"),
                ("meters", "vm_meters"),
                ("bookings", "vm_bookings"),
                ("physical_meter_periods", "vm_physical_meter_periods"),
                ("advance_rates", "vm_advance_rates"),
                ("monthly_advances", "vm_monthly_advances"),
            ):
                rows = connection.execute(f"SELECT payload FROM {table} ORDER BY rowid").fetchall()
                data[key] = [json.loads(item[0]) for item in rows]
            migration_rows = connection.execute("SELECT payload FROM vm_migration_state WHERE state_key='integration'").fetchone()
            if migration_rows:
                data["migration"] = json.loads(migration_rows[0])
    old_version = data.get("schema_version", 1)
    needs_number_migration = any(not item.get("settlement_number") for item in data.get("settlements", []))
    normalized = _normalize(data)
    if persist_migration and (needs_number_migration or old_version != SCHEMA_VERSION):
        _create_migration_backup(path, f"payload-{old_version}",
                                 legacy_name="verbrauchsmonitor-pre-r234-backup.db" if needs_number_migration else None)
        _write(path, normalized)
    return normalized



def _sync_backup_file(path: Path) -> None:
    """Flush a completed SQLite copy before publishing its filename."""
    with path.open('rb') as handle:
        os.fsync(handle.fileno())


def _sync_backup_directory(path: Path) -> None:
    """Make atomic backup publication durable on the HA filesystem."""
    from .capture_spool import _sync_dir
    _sync_dir(path.parent)


def _create_backup(source: Path, target: Path) -> None:
    """Create a transactionally consistent replacement of the backup database."""
    if not source.exists():
        return
    ensure_directory(target.parent)
    temporary = target.with_name(target.name + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(source, timeout=30)) as source_connection:
            with closing(sqlite3.connect(temporary, timeout=30)) as target_connection:
                source_connection.backup(target_connection)
        _sync_backup_file(temporary)
        temporary.replace(target)
        _sync_backup_directory(target)
    finally:
        temporary.unlink(missing_ok=True)


def _create_migration_backup(source: Path, label: str, *, legacy_name=None) -> Path:
    """Verify a consistent immutable snapshot before changing any schema.

    Preserve historic filenames on first use; restored, different source data
    gets a separate content-addressed backup. A retry never overwrites a copy.
    Called under the serialized DB writer and the async backup admission gate.
    """
    directory = backup_directory(source)
    ensure_directory(directory)
    fd, filename = tempfile.mkstemp(prefix=".verbrauchsmonitor-migration-", suffix=".tmp", dir=directory)
    os.close(fd)
    temporary = Path(filename)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as origin:
            with closing(sqlite3.connect(temporary, timeout=30)) as target:
                origin.backup(target)
                if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise sqlite3.DatabaseError("Migration backup integrity check failed")
        _sync_backup_file(temporary)
        def digest(path):
            with path.open("rb") as handle:
                return hashlib.file_digest(handle, "sha256").hexdigest()
        checksum = digest(temporary)
        destination = directory / f"verbrauchsmonitor-pre-{label}-{checksum}.db"
        if legacy_name:
            legacy = directory / legacy_name
            if not legacy.exists():
                try:
                    os.link(temporary, legacy)
                    _sync_backup_directory(legacy)
                    return legacy
                except FileExistsError:
                    pass
            if legacy.is_file() and not legacy.is_symlink() and digest(legacy) == checksum:
                return legacy
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if not destination.is_file() or destination.is_symlink() or digest(destination) != checksum:
                raise ValueError("Migration backup name conflicts with existing data")
        _sync_backup_directory(destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def _checkpoint_destructive_write(path: Path, reason: str) -> Path:
    """Retain a verified, content-addressed preimage outside rolling backups.

    No automatic retention limit. A failed checkpoint aborts the destructive
    operation; later ordinary writes cannot replace this recovery point.
    """
    return _create_migration_backup(path, f"operation-{reason}")


def _import_legacy_json(path: Path, data: dict) -> None:
    """Publish the first SQLite database only after complete, verified import.

    A crash or failed transaction cannot leave an empty primary database that
    would mask the still-existing legacy JSON on the next restart.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # Use a private staging directory so existing backup names and SQLite
    # sidecars can never collide with those of the production database.
    staging = backup_directory(path).parent / "recovery"
    ensure_directory(staging)
    with tempfile.TemporaryDirectory(prefix=".verbrauchsmonitor-import-", dir=staging) as directory:
        candidate = Path(directory) / path.name
        _write(candidate, data, update_backup=False)
        if _read(candidate) != data:
            raise ValueError("Legacy JSON migration verification failed")
        with closing(sqlite3.connect(candidate)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("Legacy JSON migration integrity check failed")
            busy, _, _ = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if busy:
                raise sqlite3.DatabaseError("Legacy JSON checkpoint busy")
        os.link(candidate, path)
    _create_backup(path, backup_directory(path) / "verbrauchsmonitor-backup.db")


def _write(path: Path, data: dict, *, update_backup: bool = True, purge_contract_id=None, journal_update=None) -> None:
    """Persist one complete validated snapshot in a SQLite transaction."""
    with _DB_WRITE_LOCK:
        normalized = _normalize(dict(data))
        reader_profiles = normalized.pop("reader_profiles", None)
        runtime_store = normalized.pop("runtime_store", None)
        from .observation_archive import FIELD, append as append_observations, archive_daily
        observations = normalized.pop(FIELD, None)
        payload = json.dumps(normalized, ensure_ascii=False, sort_keys=True, default=_json_default)
        with closing(_connect(path)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO vm_state (id, payload, updated_at) VALUES (1, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                    (payload, datetime.now(timezone.utc).isoformat()),
                )
                _sync_domain_tables(connection, normalized)
                if purge_contract_id is not None:
                    connection.execute("DELETE FROM vm_contracts WHERE record_id=?", (str(purge_contract_id),))
                if reader_profiles is not None:
                    _store_reader_profiles(connection, reader_profiles)
                if journal_update is not None:
                    # Journal and archive replacement share the same SQLite commit.
                    # Check the canonical preimage inside the transaction, not just
                    # during the earlier preview under the process writer lock.
                    from .journal_rebinding import resolve_sql_key, sql_fetch
                    key, expected, planned = journal_update
                    if (runtime_store is not None or resolve_sql_key(connection, key) != key
                            or sql_fetch(connection, key) != (True, expected)):
                        raise ValueError("Historical measurement journal changed")
                    _protect_epoch_journal(expected, planned)
                    encoded = json.dumps(planned, ensure_ascii=False, sort_keys=True,
                                         default=_json_default, allow_nan=False)
                    connection.execute("UPDATE vm_runtime_store SET payload=? WHERE store_key=?", (encoded, key))
                if observations is not None:
                    append_observations(connection, observations)
                if runtime_store is not None:
                    for key, old in connection.execute("SELECT store_key,payload FROM vm_runtime_store WHERE store_key LIKE 'verbrauchsmonitor_daily_%'"):
                        archive_daily(connection, key, json.loads(old))
                    for key, value in runtime_store.items():
                        archive_daily(connection, key, value)
                    # Runtime imports may replace presentation baselines, but
                    # must not erase the current acquisition recovery cursor.
                    from .capture_checkpoint import merge, validate
                    runtime_store = dict(runtime_store)
                    for key, old in connection.execute("SELECT store_key,payload FROM vm_runtime_store WHERE store_key LIKE 'verbrauchsmonitor_capture_%'"):
                        runtime_store[key] = merge(json.loads(old), runtime_store.get(key))
                    for key, value in runtime_store.items():
                        if key.startswith('verbrauchsmonitor_capture_'):
                            validate(value)
                    connection.execute("DELETE FROM vm_runtime_store")
                    connection.executemany("INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?)", [(key,json.dumps(value,ensure_ascii=False,sort_keys=True,default=_json_default,allow_nan=False)) for key,value in runtime_store.items()])
        if update_backup:
            _create_backup(path, backup_directory(path) / "verbrauchsmonitor-backup.db")


@_serialized_db_write
def load_data(hass: HomeAssistant) -> dict:
    """Migrate legacy JSON safely; remove only a verified identical source."""
    path = database_path(hass)
    legacy = _legacy_json_path(hass)
    _require_primary_or_fresh(path)
    if not path.exists():
        if legacy.is_file():
            try:
                legacy_data = _normalize(json.loads(legacy.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError, ValueError) as err:
                raise ValueError(f"Alte JSON-Datenbank konnte nicht übernommen werden: {err}") from err
            _import_legacy_json(path, legacy_data)
        else:
            _write(path, copy.deepcopy(_EMPTY))
    current = _read(path, persist_migration=True)
    if legacy.is_file():
        try:
            source = legacy.read_bytes()
            expected = _normalize(json.loads(source))
            if expected == current:
                with closing(_connect(path)) as connection:
                    connection.execute("PRAGMA optimize")
                    valid = connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                if valid and _read(path) == expected and legacy.read_bytes() == source:
                    legacy.unlink()
        except (OSError, ValueError, sqlite3.Error):
            # Never delete an unreadable or unverifiable source.
            pass
    return current

@_serialized_db_write
def prepare_runtime_paths(hass):
    """Move legacy runtime files before services and domain maintenance start."""
    migrate_legacy_paths(hass)


@_serialized_db_write
def ensure_upgrade_ready(hass):
    """Complete required persistent migrations before recovery or registry changes."""
    path = database_path(hass)
    _require_primary_or_fresh(path)
    migrate_legacy_paths(hass)
    if _legacy_json_path(hass).is_file():
        load_data(hass)
    if not path.exists():
        return
    with closing(_connect(path)) as connection:
        row = connection.execute("SELECT json_type(payload, '$.schema_version'), json_extract(payload, '$.schema_version') FROM vm_state WHERE id=1").fetchone()
    if row is None:
        return
    kind, version = row
    if kind is None:  # pre-versioned JSON
        version = 1
    elif kind != "integer" or version < 1:
        raise ValueError("Invalid domain schema version")
    migration_path(version, SCHEMA_VERSION, _PAYLOAD_MIGRATIONS)
    if version != SCHEMA_VERSION:
        load_data(hass)


@_serialized_db_write
def migrate_legacy_bookings(
    hass: HomeAssistant,
    entry_id: str,
    bookings: list[dict],
    meters: list[dict] | None = None,
) -> dict:
    """Import and safely reconcile legacy bookings without guessing assignments.

    A legacy booking is assigned only when it already identifies a valid
    direction and exactly one configured logical meter supports that
    direction. Ambiguous or incomplete records remain unresolved.
    """
    p = database_path(hass)
    data = load_data(hass)
    original = copy.deepcopy(data)
    migration = data.setdefault("migration", {})
    imported_entries = migration.setdefault("legacy_entries", [])
    known = {str(item.get("id")): item for item in data["bookings"]}
    configured_meters = list(meters or [])
    audited_ids = {event["booking_id"] for event in data.get("booking_history", [])}

    # Missing legacy identifiers formerly created a new random ID at every
    # startup. A stable content/occurrence key preserves even two identical
    # original payments as two records, without importing either one twice.
    occurrences = {}
    for old in bookings or []:
        if old.get("id"):
            original_id = str(old["id"])
        else:
            digest = hashlib.sha256(_exchange_json(old).encode("utf-8")).hexdigest()
            occurrences[digest] = occurrences.get(digest, 0) + 1
            original_id = f"anonymous-{digest}-{occurrences[digest]}"
        legacy_id = f"legacy-{entry_id}-{original_id}"
        if legacy_id in audited_ids:
            # Never re-import an explicitly edited or deleted legacy record.
            continue
        existing = known.get(legacy_id)
        # Prior releases did not record stable anonymous source identities.
        # Once an entry has been migrated, an unknown anonymous source must
        # not be counted again: keep prior ledger rows, flag the source for
        # explicit reconciliation, and never invent a second cash movement.
        if not old.get("id") and existing is None and entry_id in imported_entries:
            migration.setdefault("anonymous_booking_review", {})[legacy_id] = copy.deepcopy(old)
            continue
        # Once a legacy record is durably assigned, later configuration edits
        # must not silently move the payment to another contract or meter.
        if existing and (existing.get("source") == "manual" or (
                existing.get("status") == "assigned" and existing.get("contract_id")
                and existing.get("meter_id") and existing.get("direction") in ("consumption", "feed_in"))):
            continue
        item = dict(old) if existing is None else {**dict(old), **existing}
        direction = old.get("direction") if old.get("direction") in ("consumption", "feed_in") else (existing or {}).get("direction")
        meter_id = old.get("meter_id") or (existing or {}).get("meter_id")
        explicit_contract = old.get("contract_id") or (existing or {}).get("contract_id")

        def candidate_contract(meter):
            if meter.get("exchange_prepared") or meter.get("meter_status") == "tausch_vorbereitet":
                return None
            measured = set(meter.get("measurement_directions") or ()) or {
                d for d in ("consumption", "feed_in") if meter.get(f"{d}_entity") or meter.get(f"{d}_contract_id")}
            if direction not in ("consumption", "feed_in") or (measured and direction not in measured):
                return None
            if meter.get("dated_contract_assignments", {}).get(direction):
                try:
                    from .assignment_history import contract_at
                    proven = contract_at(meter, direction, date.fromisoformat(str(item.get("date") or "")[:10]))
                except (ValueError, KeyError, TypeError):
                    return None
                if explicit_contract and str(explicit_contract) != str(proven):
                    return None
                return proven
            if meter.get("contract_assignment_history") and not explicit_contract:
                return None
            if direction in meter.get("contract_reset_pending", []):
                return None
            linked = meter.get(f"{direction}_contract_id") or meter.get("contract_id")
            # Retain explicit historic contract evidence for the original
            # logical meter even if its undated current assignment differs.
            if meter_id and explicit_contract:
                return explicit_contract
            if explicit_contract and str(linked) != str(explicit_contract):
                return None
            return linked

        candidates = [(m, candidate_contract(m)) for m in configured_meters
                      if m.get("id") and (str(m["id"]) == str(meter_id) if meter_id
                         else bool(m.get(f"{direction}_entity")))]
        candidates = [(m, cid) for m, cid in candidates if cid]
        if len(candidates) == 1:
            meter, contract_id = candidates[0]
            meter_id, status = meter["id"], "assigned"
        else:
            # An explicitly named, missing meter is NOT a reason to redirect
            # the payment to a different currently active meter.
            item["legacy_assignment_evidence"] = {"meter_id": meter_id,
                "contract_id": explicit_contract, "direction": direction}
            meter_id = contract_id = None
            status = "unresolved"

        item.update({
            "id": legacy_id,
            "legacy_id": original_id,
            "source": "r039",
            "status": status,
            "meter_id": meter_id,
            "direction": direction if status == "assigned" else None,
            "contract_id": contract_id if status == "assigned" else None,
            "comment": old.get("comment", old.get("description", "")),
        })
        if existing is None:
            data["bookings"].append(item)
        elif item != existing:
            data["bookings"] = [item if record.get("id") == legacy_id else record for record in data["bookings"]]
        known[legacy_id] = item

    if entry_id not in imported_entries:
        imported_entries.append(entry_id)
    migration["legacy_bookings_imported"] = True
    if data != original:
        _write(p, data)
    return data

# The exchange intent is deliberately outside vm_state and vm_runtime_store:
# ordinary ledger writes and runtime-store exports cannot erase the journal.
_EXCHANGE_KEYS = ("meters", "physical_meter_periods")


def exchange_state(options, *, include_contracts=False):
    """Capture affected option domains; legacy two-domain intents stay readable."""
    keys=(*_EXCHANGE_KEYS, "contracts") if include_contracts else _EXCHANGE_KEYS
    return {key: copy.deepcopy(options.get(key, [])) for key in keys}


def _exchange_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_json_default, allow_nan=False)


@_serialized_db_write
def prepare_exchange_intent(hass, entry_id, exchange_id, before, after, assignment_mode=None):
    """Durably record a confirmed exchange before changing HA options."""
    path = database_path(hass)
    if not path.exists() or _legacy_json_path(hass).is_file():
        load_data(hass)
    from .assignment_history import validate_assignment_intent
    # Verify the exact change while holding the serialized database-write lock.
    from .register_collision import MODE as collision_mode, duplicate_ids, raw_rows, ERROR
    from .coordinated_history import MODE as coordinated_mode
    from .journal_rebinding import MODE as rebinding_mode
    from .tariff_correction import MODE as tariff_mode
    if assignment_mode == tariff_mode:
        from .tariff_correction import plan, event_for, ERROR as plan_error
        proof = event_for({"id":exchange_id,"after":exchange_state(after,include_contracts=True)})
        with closing(_connect(path)) as connection:
            current_contracts = {key:json.loads(payload) for key,payload in connection.execute(
                "SELECT record_id,payload FROM vm_contracts WHERE entry_id=?", (str(entry_id),))}
        if current_contracts != {str(c["id"]):c for c in before.get("contracts", [])}:
            raise ValueError(plan_error)
        if proof is None or plan(before,_read(path),proof["command"],exchange_id)[0] != after:
            raise ValueError(plan_error)
        _create_migration_backup(path,"tariff-correction")
    elif assignment_mode == rebinding_mode:
        from .journal_rebinding import stage, event_for, ERROR as rebind_error
        proof = event_for({'id':exchange_id, 'after':exchange_state(after)})
        with closing(_connect(path)) as connection:
            if duplicate_ids([r['payload'] for r in raw_rows(connection)]):
                raise ValueError(ERROR)
            runtime = {k:json.loads(v) for k,v in connection.execute('SELECT store_key,payload FROM vm_runtime_store')}
        if proof is None or stage(before, _read(path), runtime, proof['command'], exchange_id) != after:
            raise ValueError(rebind_error)
        _create_migration_backup(path, 'journal-rebinding')
    elif assignment_mode == coordinated_mode:
        from .coordinated_history import stage, event_for, ERROR as plan_error
        proof = event_for({'id':exchange_id, 'after':exchange_state(after)})
        with closing(_connect(path)) as connection:
            runtime = {k:json.loads(v) for k,v in connection.execute('SELECT store_key,payload FROM vm_runtime_store')}
            current_contracts={key:json.loads(payload) for key,payload in connection.execute('SELECT record_id,payload FROM vm_contracts WHERE entry_id=?',(str(entry_id),))}
        expected_contracts={str(c['id']):c for c in before.get('contracts',[])}
        if len(expected_contracts)!=len(before.get('contracts',[])) or current_contracts!=expected_contracts:
            raise ValueError(plan_error)
        if proof is None or stage(before,_read(path),proof['command'],exchange_id,runtime,getattr(hass.config,'time_zone','UTC') or 'UTC')[0]!=after:
            raise ValueError(plan_error)
        _create_migration_backup(path,'coordinated-history')
    elif assignment_mode == collision_mode:
        from .register_collision import stage, event_for
        proof = event_for({'id': exchange_id, 'after': exchange_state(after)})
        if proof is None:
            raise ValueError(ERROR)
        with closing(_connect(path)) as connection:
            raw = raw_rows(connection)
            runtime = {k: json.loads(v) for k,v in connection.execute("SELECT store_key,payload FROM vm_runtime_store")}
        if stage(before, raw, _read(path), runtime, proof['command'], exchange_id) != after:
            raise ValueError(ERROR)
        _create_migration_backup(path, 'register-collision')
    else:
        for image in (before, after):
            if any(duplicate_ids(image.get(key, [])) for key in _EXCHANGE_KEYS):
                raise ValueError(ERROR)
        with closing(_connect(path)) as connection:
            if duplicate_ids([r['payload'] for r in raw_rows(connection)]):
                raise ValueError(ERROR)
        validate_assignment_intent(before, after, exchange_id, assignment_mode,
                                   _read(path) if assignment_mode in ("assignment_correct", "logical_topology", "historical_repair") else {})
    include_contracts = assignment_mode in (coordinated_mode, tariff_mode)
    before, after = exchange_state(before, include_contracts=include_contracts), exchange_state(after, include_contracts=include_contracts)
    with closing(_connect(path)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS vm_exchange_journal ("
                           "sequence INTEGER PRIMARY KEY AUTOINCREMENT, exchange_id TEXT UNIQUE NOT NULL, "
                           "entry_id TEXT NOT NULL, before_payload TEXT NOT NULL, after_payload TEXT NOT NULL, "
                           "status TEXT NOT NULL CHECK(status IN ('prepared','projected')))")
        existing = connection.execute("SELECT entry_id,before_payload,after_payload FROM vm_exchange_journal WHERE exchange_id=?", (exchange_id,)).fetchone()
        values = (str(entry_id), _exchange_json(before), _exchange_json(after))
        if existing:
            if existing != values:
                raise ValueError("Conflicting exchange transaction ID")
            return
        if connection.execute("SELECT 1 FROM vm_exchange_journal WHERE entry_id=? AND status='prepared'", (str(entry_id),)).fetchone():
            raise ValueError("An exchange transaction is already pending")
        from .acquisition_switch import project_transitions
        project_transitions(connection, {"id": exchange_id, "before": before, "after": after}, verify_only=True)
        from .topology_runtime import project_topology_observations, project_topology_corrections
        intent = {"id": exchange_id, "before": before, "after": after}
        project_topology_observations(connection, intent, verify_only=True)
        project_topology_corrections(connection, intent, verify_only=True)
        from .logical_topology import project_observations
        project_observations(connection, intent, verify_only=True)
        connection.execute("INSERT INTO vm_exchange_journal(exchange_id,entry_id,before_payload,after_payload,status) VALUES(?,?,?,?,'prepared')", (exchange_id, *values))


@_serialized_db_write
def exchange_intents(hass, entry_id):
    """Read confirmed intents in commit order, without creating a database on startup."""
    path = database_path(hass)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_exchange_journal'").fetchone():
            return []
        return [{"id": key, "before": json.loads(before), "after": json.loads(after), "status": status}
                for key, before, after, status in connection.execute("SELECT exchange_id,before_payload,after_payload,status FROM vm_exchange_journal WHERE entry_id=? ORDER BY sequence", (str(entry_id),))]


def _exchange_changes(intent, key):
    """Select only records changed by this transaction; unrelated edits survive."""
    before = {str(item["id"]): item for item in intent["before"][key] if item.get("id")}
    after = {str(item["id"]): item for item in intent["after"][key] if item.get("id")}
    changed = {record_id for record_id in before.keys() | after.keys()
               if _exchange_json(before.get(record_id)) != _exchange_json(after.get(record_id))}
    return ({record_id: before.get(record_id) for record_id in changed},
            {record_id: after.get(record_id) for record_id in changed})


def _exchange_matches(options, intent, phase):
    from .register_collision import event_for, matches, duplicate_ids
    from .coordinated_history import event_for as coordinated_event
    from .tariff_correction import event_for as tariff_event
    if tariff_event(intent):
        image = intent["before" if phase == 0 else "after"]
        return exchange_state(options,include_contracts=True) == image
    if event_for(intent) or coordinated_event(intent):
        image=intent['before' if phase==0 else 'after']
        return matches(options, intent, phase) and ('contracts' not in image or options.get('contracts',[])==image['contracts'])
    for key in _EXCHANGE_KEYS:
        wanted = _exchange_changes(intent, key)[phase]
        if duplicate_ids(options.get(key, [])) & wanted.keys():
            return False
        current = {str(item["id"]): item for item in options.get(key, []) if item.get("id")}
        for record_id, value in wanted.items():
            if _exchange_json(current.get(record_id)) == _exchange_json(value):
                continue
            # A freshly prepared candidate may not yet have reached HA's
            # delayed disk save. Its confirmed intent is sufficient, provided
            # the active predecessor and every other affected record match.
            if (phase == 0 and key == "meters" and record_id not in current
                    and isinstance(value, dict)
                    and (value.get("exchange_prepared") or value.get("meter_status") == "tausch_vorbereitet")
                    and _exchange_changes(intent, key)[1].get(record_id) is None):
                continue
            return False
    return True


def exchange_recovery_action(options, intent):
    """Replay exact affected pre-images; never overwrite a conflicting edit."""
    if _exchange_matches(options, intent, 0):
        return "replay"
    if _exchange_matches(options, intent, 1):
        return "verify" if intent["status"] == "prepared" else "skip"
    if intent["status"] == "projected":
        from .tariff_correction import event_for as tariff_event, EVENTS
        event = tariff_event(intent)
        if event:
            cid = event["command"]["contract_id"]
            contract = next((c for c in options.get("contracts",[]) if str(c.get("id"))==cid), None)
            if contract is None or event in contract.get(EVENTS,[]):
                return "skip"
            raise ValueError("Tariff correction conflicts with current configuration")
        # Later edits and later exchanges preserve the original event ID.
        # Explicit deletion of all affected meters is also authoritative.
        before, after = _exchange_changes(intent, "meters")
        current = {str(item["id"]): item for item in options.get("meters", []) if item.get("id")}
        if (any(change.get("exchange_id") == intent["id"]
                for item in current.values() for change in item.get("meter_changes", []))
                or any(correction.get("id") == intent["id"]
                       for item in current.values() for correction in item.get("reading_corrections", []))
                or any(event.get("id") == intent["id"]
                       for item in current.values() for event in item.get("assignment_events", []))
                or any(event.get("id") == intent["id"]
                       for item in current.values() for event in item.get("source_transition_events", []))):
            return "skip"
        if not (set(before) | set(after)) & current.keys():
            return "skip"
    raise ValueError("Meter exchange conflicts with current configuration")


def apply_exchange_intent(options, intent):
    """Apply the durable after-image to matching affected records only."""
    if exchange_recovery_action(options, intent) != "replay":
        raise ValueError("Exchange pre-image does not match")
    result = dict(options)
    from .register_collision import event_for
    from .coordinated_history import event_for as coordinated_event
    from .tariff_correction import event_for as tariff_event
    if event_for(intent) or coordinated_event(intent) or tariff_event(intent):
        result.update(copy.deepcopy(intent['after']))
        return result
    for key in _EXCHANGE_KEYS:
        before, after = _exchange_changes(intent, key)
        seen = set()
        rows = []
        for item in options.get(key, []):
            record_id = str(item.get("id"))
            if record_id not in before:
                rows.append(item)
            elif after.get(record_id) is not None:
                rows.append(copy.deepcopy(after[record_id]))
            seen.add(record_id)
        for item in intent["after"][key]:
            record_id = str(item.get("id"))
            if record_id in after and record_id not in seen:
                rows.append(copy.deepcopy(item))
                seen.add(record_id)
        # If there were no concurrent unrelated changes, restore the original
        # intended order as well, including legacy records without IDs.
        if _exchange_json(options.get(key, [])) == _exchange_json(intent["before"][key]):
            rows = copy.deepcopy(intent["after"][key])
        result[key] = rows
    return result


@_serialized_db_write
def discard_unapplied_exchange_intent(hass, entry_id, exchange_id):
    """Cancel an intent known not to have changed HA options in this process."""
    with closing(_connect(database_path(hass))) as connection, connection:
        connection.execute("DELETE FROM vm_exchange_journal WHERE entry_id=? AND exchange_id=? AND status='prepared'", (str(entry_id), exchange_id))


@_serialized_db_write
def finish_exchange_intent(hass, entry_id, exchange_id, entries):
    """Project committed options, verify every affected record, then mark completion.

    Repeating the operation after an interruption is harmless: record IDs and
    the option payload are stable; the projection uses a SQLite transaction.
    The projected intent remains durable to cover delayed HA disk persistence.
    """
    intent = next((item for item in exchange_intents(hass, entry_id) if item["id"] == exchange_id), None)
    if intent is None:
        raise ValueError("Missing exchange transaction")
    entry = next((item for item in entries if str(item.entry_id) == str(entry_id)), None)
    if entry is None or not _exchange_matches(entry.options, intent, 1):
        raise ValueError("Exchange configuration has not been committed")
    from .register_collision import event_for
    from .coordinated_history import event_for as coordinated_event
    from .journal_rebinding import event_for as rebinding_event
    from .tariff_correction import event_for as tariff_event
    if tariff_event(intent):
        _finish_tariff_correction(hass, entry, intent)
        return
    if rebinding_event(intent):
        _finish_journal_rebinding(hass, entry, intent)
        return
    if coordinated_event(intent):
        _finish_coordinated_history(hass, entry, intent)
        return
    if event_for(intent):
        _finish_register_collision(hass, entry, intent)
        return
    sync_config_entries(hass, entries)
    with closing(_connect(database_path(hass))) as connection, connection:
        meters = dict(connection.execute("SELECT record_id,payload FROM vm_meters WHERE entry_id=?", (str(entry_id),)))
        expected = {str(item["id"]): _exchange_json(item) for item in entry.options.get("meters", []) if item.get("id")}
        if meters != expected:
            raise ValueError("Exchange meter projection differs from committed configuration")
        periods = dict(connection.execute("SELECT record_id,payload FROM vm_physical_meter_periods"))
        if any(periods.get(str(item["id"])) != _exchange_json(item) for item in entry.options.get("physical_meter_periods", []) if item.get("id")):
            raise ValueError("Exchange segment projection differs from committed configuration")
        from .acquisition_switch import project_transitions
        project_transitions(connection, intent)
        from .topology_runtime import project_topology_observations, project_topology_corrections
        project_topology_observations(connection, intent)
        project_topology_corrections(connection, intent)
        from .logical_topology import project_observations
        project_observations(connection, intent)
        connection.execute("UPDATE vm_exchange_journal SET status='projected' WHERE exchange_id=? AND entry_id=?", (exchange_id, str(entry_id)))


def _finish_journal_rebinding(hass, entry, intent):
    """Publish the canonical journal, frozen predecessor and config atomically."""
    from .journal_rebinding import event_for, marker_key, stage, projected_journal, validate_runtime, ERROR
    event = event_for(intent)
    marker = event['marker']; mid = marker['meter_id']
    before = {**entry.options, **intent['before']}
    old_meter, = [m for m in intent['before']['meters'] if str(m['id']) == mid]
    new_meter, = [m for m in intent['after']['meters'] if str(m['id']) == mid]
    if old_meter == new_meter:
        raise ValueError(ERROR)
    path = database_path(hass)
    with closing(_connect(path)) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute('SELECT payload,entry_id FROM vm_meters WHERE record_id=?', (mid,)).fetchone()
        if row is None or row[1] != str(entry.entry_id):
            raise ValueError(ERROR)
        stored = json.loads(row[0])
        runtime = {k:json.loads(v) for k,v in connection.execute('SELECT store_key,payload FROM vm_runtime_store')}
        redirect = marker_key(marker['before_key'])
        if redirect in runtime:
            # A committed retry must not replace later observations in the
            # new journal. The complete prefix and frozen original are audited.
            if runtime[redirect] != marker or event not in stored.get('assignment_events', []):
                raise ValueError(ERROR)
            validate_runtime(runtime)
        else:
            if stored != old_meter or exchange_state(stage(before, _read(path), runtime, event['command'], intent['id'])) != intent['after']:
                raise ValueError(ERROR)
            replacement = projected_journal(runtime[marker['before_key']], marker)
            runtime[redirect] = marker
            runtime[marker['after_key']] = replacement
            validate_runtime(runtime)
            connection.executemany('INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?)',
                                   [(redirect,_exchange_json(marker)),(marker['after_key'],_exchange_json(replacement))])
            connection.execute('UPDATE vm_meters SET payload=? WHERE record_id=? AND entry_id=?',
                               (_exchange_json(new_meter),mid,str(entry.entry_id)))
            state = connection.execute('SELECT payload FROM vm_state WHERE id=1').fetchone()
            if state:
                data = json.loads(state[0])
                data['meters'] = [new_meter if str(m.get('id')) == mid else m for m in data['meters']]
                connection.execute('UPDATE vm_state SET payload=? WHERE id=1', (_exchange_json(data),))
        connection.execute("UPDATE vm_exchange_journal SET status='projected' WHERE exchange_id=? AND entry_id=?",
                           (intent['id'],str(entry.entry_id)))


def _finish_tariff_correction(hass, entry, intent):
    """Atomically project corrected tariffs and immutable archive successors."""
    from .tariff_correction import event_for, plan, digest, ERROR
    from .settlement_lifecycle import lifecycle_state, validate_history
    event = event_for(intent)
    cid = event["command"]["contract_id"]
    path = database_path(hass)
    before = {**entry.options, **intent["before"]}
    previous = next(c for c in intent["before"]["contracts"] if str(c["id"]) == cid)
    updated = next(c for c in intent["after"]["contracts"] if str(c["id"]) == cid)
    with closing(_connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        stored = connection.execute("SELECT payload FROM vm_contracts WHERE entry_id=? AND record_id=?",
                                    (str(entry.entry_id),cid)).fetchone()
        if not stored:
            raise ValueError(ERROR)
        stored = json.loads(stored[0])
        data = _read(path)
        by_id = {r["id"]:r for r in data["settlements"] if r.get("id")}
        parent_rows = [by_id[i] for i in event["parents"]]
        if stored == updated and all(lifecycle_state(r) == "superseded" for r in parent_rows):
            # Previous transaction completed; its immutable replacements are
            # validated before marking the recovered intent projected.
            validate_history(data["settlements"])
        else:
            if stored != previous or digest(parent_rows) != event["original_digest"]:
                raise ValueError(ERROR)
            after, originals, replacements = plan(before,data,event["command"],intent["id"])
            if exchange_state(after,include_contracts=True) != intent["after"] or originals != parent_rows or digest(replacements) != event["replacement_digest"]:
                raise ValueError(ERROR)
            now = datetime.now(timezone.utc).isoformat()
            for old,new in zip(parent_rows,replacements,strict=True):
                child_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "verbrauchsmonitor:tariff:"+intent["id"]+":"+old["id"]))
                if child_id in by_id:
                    raise ValueError(ERROR)
                new.update(id=child_id,created_at=now,replaces_settlement_id=old["id"],
                           replaces_settlement_number=old["settlement_number"])
                old["lifecycle"] = dict(cancelled_at=now,reopened_at=now,reason="Tariff correction / Preiskorrektur",replacement_id=child_id)
            data["settlements"].extend(replacements)
            data["contracts"] = [updated if str(c.get("id"))==cid else c for c in data["contracts"]]
            _assign_settlement_numbers(data)
            validate_history(data["settlements"])
            connection.execute("UPDATE vm_contracts SET payload=? WHERE entry_id=? AND record_id=?",
                               (_exchange_json(updated),str(entry.entry_id),cid))
            connection.execute("INSERT INTO vm_state(id,payload,updated_at) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
                               (_exchange_json(data),now))
        connection.execute("UPDATE vm_exchange_journal SET status='projected' WHERE exchange_id=? AND entry_id=?",(intent["id"],str(entry.entry_id)))


def _finish_coordinated_history(hass, entry, intent):
    """Publish archive successors, live baseline and durable marker atomically.

    HA options have already accepted the exact after-image; SQLite either has
    the old complete state or the complete new state. No intermediate archive
    writes or ledger reassignments are permitted.
    """
    from .coordinated_history import stage, event_for, ERROR, PROOF, _ADMIN, digest
    from .settlement_lifecycle import lifecycle_state, validate_history
    event = event_for(intent); mid = event['command']['meter_id']
    path = database_path(hass)
    old_meter, = [m for m in intent['before']['meters'] if str(m['id'])==mid]
    new_meter, = [m for m in intent['after']['meters'] if str(m['id'])==mid]
    before = {**entry.options, **intent['before']}
    with closing(_connect(path)) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        data = _read(path)
        row = connection.execute('SELECT payload,entry_id FROM vm_meters WHERE record_id=?',(mid,)).fetchone()
        if row is None or row[1]!=str(entry.entry_id):
            raise ValueError(ERROR)
        meter=json.loads(row[0])
        include_contracts='contracts' in intent['before']
        before_contracts,after_contracts={},{}
        if include_contracts:
            before_contracts={str(c['id']):c for c in intent['before']['contracts']}
            after_contracts={str(c['id']):c for c in intent['after']['contracts']}
            if before_contracts.keys()!=after_contracts.keys():
                raise ValueError(ERROR)
            if len(before_contracts)!=len(intent['before']['contracts']) or len(after_contracts)!=len(intent['after']['contracts']):
                raise ValueError(ERROR)
            stored_contracts={key:json.loads(payload) for key,payload in connection.execute('SELECT record_id,payload FROM vm_contracts WHERE entry_id=?',(str(entry.entry_id),))}
        by_id={r['id']:r for r in data['settlements'] if r.get('id')}
        originals=[by_id[i] for i in event['parents']]
        if meter==new_meter and all(lifecycle_state(r)=='superseded' for r in originals):
            if include_contracts and stored_contracts!=after_contracts:
                raise ValueError(ERROR)
            children=[by_id.get(r['lifecycle'].get('replacement_id')) for r in originals]
            if any(not c or c.get(PROOF,{}).get('command')!=event['command'] for c in children):
                raise ValueError(ERROR)
            if digest([{k:v for k,v in c.items() if k not in _ADMIN-{PROOF}} for c in children])!=event['replacement_digest']:
                raise ValueError(ERROR)
            validate_history(data['settlements'])
        else:
            if meter!=old_meter or digest(originals)!=event['original_digest'] or (include_contracts and stored_contracts!=before_contracts):
                raise ValueError(ERROR)
            runtime = {k:json.loads(v) for k,v in connection.execute('SELECT store_key,payload FROM vm_runtime_store')}
            after,actual,planned=stage(before,data,event['command'],intent['id'],runtime,getattr(hass.config,'time_zone','UTC') or 'UTC')
            if exchange_state(after,include_contracts=include_contracts)!=intent['after'] or actual!=originals or digest(planned)!=event['replacement_digest']:
                raise ValueError(ERROR)
            now=event['at']
            for old,new in zip(originals,planned,strict=True):
                child_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'verbrauchsmonitor:history:'+intent['id']+':'+old['id']))
                if child_id in by_id:
                    raise ValueError(ERROR)
                new.update(id=child_id,created_at=now,replaces_settlement_id=old['id'],replaces_settlement_number=old['settlement_number'])
                old['lifecycle']=dict(cancelled_at=now,reopened_at=now,reason=event['command']['reason'],replacement_id=child_id)
            data['settlements'].extend(planned)
            data['meters']=[new_meter if str(m['id'])==mid else m for m in data['meters']]
            if include_contracts:
                for cid,new in after_contracts.items():
                    if new!=before_contracts[cid]:
                        connection.execute('UPDATE vm_contracts SET payload=? WHERE record_id=? AND entry_id=?',(_exchange_json(new),cid,str(entry.entry_id)))
                data['contracts']=[after_contracts.get(str(c['id']),c) for c in data['contracts']]
            _assign_settlement_numbers(data)
            validate_history(data['settlements'])
            payload=_exchange_json(data)
            connection.execute('UPDATE vm_meters SET payload=? WHERE record_id=?',(_exchange_json(new_meter),mid))
            connection.execute('INSERT INTO vm_state(id,payload,updated_at) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at',(payload,now))
        connection.execute("UPDATE vm_exchange_journal SET status='projected' WHERE exchange_id=? AND entry_id=?",(intent['id'],str(entry.entry_id)))


def _finish_register_collision(hass, entry, intent):
    """Commit the exact raw row repair and durable marker together in SQLite.

    HA may still be persisting options. Replay accepts only the exact old or
    committed after-image. Other rows, journals and archives are untouched.
    """
    from .register_collision import event_for, raw_rows, stage, collision_ids, ERROR
    entry_id = entry.entry_id
    event = event_for(intent)
    old = event['original']['sql']
    old_ids = collision_ids(event['command'])
    new = event['replacement']
    ids = old_ids | {r['id'] for r in new}
    with closing(_connect(database_path(hass))) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        affected = [r for r in raw_rows(connection) if str(r['payload'].get('id')) in ids or r['storage_id'] in ids]
        target = sorted([{'storage_id': r['id'], 'payload': r} for r in new], key=lambda r:r['storage_id'])
        before_meters = {str(m['id']):m for m in intent['before']['meters']}
        changed = {str(m['id']):m for m in intent['after']['meters'] if m != before_meters.get(str(m['id']))}
        if set(changed)!={str(item['meter_id']) for item in new}:
            raise ValueError(ERROR)
        images={}
        for mid,meter in changed.items():
            row=connection.execute('SELECT payload,entry_id FROM vm_meters WHERE record_id=?',(mid,)).fetchone()
            if row is None or row[1]!=str(entry_id):
                raise ValueError(ERROR)
            images[mid]=json.loads(row[0])
        if affected==old and all(images[mid]==before_meters[mid] for mid in changed):
            runtime = {k:json.loads(v) for k,v in connection.execute('SELECT store_key,payload FROM vm_runtime_store')}
            before = {**entry.options, **intent['before']}
            if exchange_state(stage(before,raw_rows(connection),_read(database_path(hass)),runtime,event['command'],intent['id'])) != intent['after']:
                raise ValueError(ERROR)
            for item in old:
                connection.execute('DELETE FROM vm_physical_meter_periods WHERE record_id=?', (item['storage_id'],))
            for item in new:
                connection.execute('INSERT INTO vm_physical_meter_periods(record_id,meter_id,direction,installed_at,payload) VALUES(?,?,?,?,?)',
                                   (item['id'], str(item['meter_id']), item['direction'], item['installed_at'], _exchange_json(item)))
        elif affected!=target or images!=changed:
            # The SQL rows cannot be independently repaired without every
            # affected meter's audit and projected marker in the same commit.
            raise ValueError(ERROR)
        for mid,meter in changed.items():
            connection.execute('UPDATE vm_meters SET payload=? WHERE record_id=?',(_exchange_json(meter),mid))
        # The normalized tables are read authority. Keep the compatibility
        # snapshot lossless as well, without touching unrelated domains.
        state = connection.execute('SELECT payload FROM vm_state WHERE id=1').fetchone()
        if state:
            payload = json.loads(state[0])
            payload['physical_meter_periods'] = [json.loads(r[0]) for r in connection.execute('SELECT payload FROM vm_physical_meter_periods ORDER BY rowid')]
            payload['meters'] = [changed.get(str(m.get('id')),m) for m in payload.get('meters', [])]
            connection.execute('UPDATE vm_state SET payload=? WHERE id=1', (_exchange_json(payload),))
        connection.execute("UPDATE vm_exchange_journal SET status='projected' WHERE exchange_id=? AND entry_id=?", (intent['id'], str(entry_id)))


@_serialized_db_write
def register_collision_sources(hass):
    """Read exact SQL rows and reference inputs under the shared writer lock."""
    from .register_collision import raw_rows
    path = database_path(hass)
    if not path.exists():
        return [], copy.deepcopy(_EMPTY), {}
    with closing(_connect(path)) as connection:
        rows = raw_rows(connection)
        runtime = {k: json.loads(v) for k,v in connection.execute('SELECT store_key,payload FROM vm_runtime_store')}
    return rows, _read(path), runtime


@_serialized_db_write
def prepare_startup_ledger(hass, entry, entries):
    """Load accounting inputs once on normal restart; migrate only actual legacy bookings."""
    if entry.options.get("bookings"):
        migrate_legacy_bookings(hass, entry.entry_id, list(entry.options["bookings"]), list(entry.options.get("meters", [])))
    elif not database_path(hass).exists() or _legacy_json_path(hass).is_file():
        load_data(hass)
    sync_config_entries(hass, entries)
    # The sensor platform needs only normalized accounting tables, not frozen
    # invoices or the entire serialized history. Open one read snapshot.
    data = {}
    with closing(sqlite3.connect(database_path(hass).as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
        connection.execute("BEGIN")
        for key in ("bookings", "monthly_advances", "advance_rates", "physical_meter_periods"):
            data[key] = [json.loads(row[0]) for row in connection.execute(f"SELECT payload FROM vm_{key} ORDER BY rowid")]
        data["_startup_daily_samples"] = {key: json.loads(payload) for key, payload in connection.execute(
            "SELECT store_key,payload FROM vm_runtime_store WHERE store_key LIKE 'verbrauchsmonitor_daily_%' "
            "OR store_key LIKE 'verbrauchsmonitor_week_%' OR store_key LIKE 'verbrauchsmonitor_month_%' "
            "OR store_key LIKE 'verbrauchsmonitor_year_%'")}
    return data


def _require_no_pending_assignment_correction(hass):
    """Prevent a financial write racing a confirmed retroactive reassignment.

    A physical exchange has no such financial dependency. The existing journal
    is used without a schema migration; the matching new audit event identifies
    the pending operation. The caller holds the database write lock.
    """
    path = database_path(hass)
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_exchange_journal'").fetchone():
            return
        for ident, raw in connection.execute("SELECT exchange_id,after_payload FROM vm_exchange_journal WHERE status='prepared'"):
            from .tariff_correction import event_for as tariff_event
            if tariff_event({"id":ident,"after":json.loads(raw)}):
                raise ValueError("A tariff correction is pending; retry after recovery")
            if any(e.get("id") == ident and e.get("mode") in ("assignment_correct", "logical_topology", "historical_repair", "register_collision_repair", "coordinated_history", "journal_rebinding")
                   for meter in json.loads(raw).get("meters", []) for e in meter.get("assignment_events", [])):
                raise ValueError("A contract assignment correction is pending; retry after recovery")


def _protect_epoch_archive_history(previous, incoming):
    """A complete, otherwise valid payload may not erase an audited correction."""
    from .register_epochs import PROOF, ERROR
    ids = {str(row['id']) for row in previous['settlements'] if PROOF in row}
    ids.update(str(row['replaces_settlement_id']) for row in previous['settlements'] if PROOF in row)
    replacements = {str(row.get('id')): row for row in incoming['settlements']}
    for row in previous['settlements']:
        if str(row.get('id')) not in ids:
            continue
        new = replacements.get(str(row['id']))
        if (not new or {k:v for k,v in row.items() if k != 'lifecycle'} != {k:v for k,v in new.items() if k != 'lifecycle'}
                or any(new.get('lifecycle', {}).get(k) != v for k,v in row.get('lifecycle', {}).items())):
            raise ValueError(ERROR)


@_serialized_db_write
def save_data(hass: HomeAssistant, data: dict) -> dict:
    """Persist a validated database payload atomically."""
    _require_no_pending_assignment_correction(hass)
    normalized = _validate_import(dict(data))
    previous = _read(database_path(hass))
    _protect_booking_history(previous, normalized)
    _protect_epoch_archive_history(previous, normalized)
    if "runtime_store" in normalized and database_path(hass).exists():
        runtime = _runtime_store_export(hass)
        incoming = normalized["runtime_store"]
        _protect_journal_rebindings(runtime, incoming)
        from .measurement_history import PREFIX
        for key in runtime.keys() | incoming.keys():
            if key.startswith(PREFIX):
                _protect_epoch_journal(runtime.get(key), incoming.get(key))
    _write(database_path(hass), normalized)
    return normalized

@_serialized_db_write
def add_booking(hass: HomeAssistant, booking: dict, *, expected=None, options=None) -> dict:
    """Persist a booking, retaining previous values for explicit edits.

    ``expected`` is the record shown in the UI ({} for a new ID); a stale
    dialog cannot overwrite concurrent changes. Identical retries are no-ops.
    The optional configuration enables authoritative dated assignment checks
    for the UI, while legacy low-level callers retain their original contract.
    """
    _require_no_pending_assignment_correction(hass)
    p = database_path(hass)
    data = _read(p)
    item = dict(booking)
    item.setdefault("id", str(uuid.uuid4()))
    item["status"] = "assigned"
    if not item.get("id") or not item.get("meter_id") or item.get("direction") not in ("consumption", "feed_in"):
        raise ValueError("Zähler und Abrechnungsbereich müssen zugeordnet sein")
    if options is not None:
        _require_no_pending_exchange(hass)
        from .assignment_history import validate_booking_target
        validate_booking_target(options, item)
        from .ledger import validate_booking_amount
        if item.get("booking_type") not in ("advance", "payment", "credit", "extra_charge", "correction"):
            raise ValueError("Invalid booking type")
        validate_booking_amount(booking_type=item["booking_type"], amount=item["amount"])
    if item.get("physical_segment_id"):
        from .payment_evidence import validate_physical_payment_target
        from .register_collision import merge_physical_rows
        physical = merge_physical_rows(data.get("physical_meter_periods", []),
                                       (options or {}).get("physical_meter_periods", []))
        validate_physical_payment_target(item, physical.values(), options)
    else:
        item.pop("physical_segment_id", None)
    matches = [b for b in data["bookings"] if str(b.get("id")) == str(item["id"])]
    if len(matches) > 1:
        raise ValueError("Ambiguous booking ID")
    previous = matches[0] if matches else None
    if previous is not None and _booking_snapshot(previous) == _booking_snapshot(item):
        return item
    if expected is not None and _booking_snapshot(previous or {}) != _booking_snapshot(expected):
        raise ValueError("Booking changed while dialog was open")
    if previous is not None:
        _audit_booking_change(data, previous, item)
        data["bookings"] = [item if b is previous else b for b in data["bookings"]]
    else:
        data["bookings"].append(item)
    _write(p, data)
    return item


def _stage_booking_allocation(data, booking_id, shares, evidence, *, expected, options,
                              direction_correction=False):
    """Apply one fully evidenced allocation to an isolated in-memory ledger."""
    from .booking_allocation import allocation_rows, validate_allocation_target
    matches = [row for row in data["bookings"] if str(row.get("id")) == str(booking_id)]
    if not isinstance(expected, dict) or expected.get("id") != booking_id:
        raise ValueError("Invalid original booking")
    children = allocation_rows(expected, shares, evidence, direction_correction=direction_correction)
    allocation = _booking_snapshot({"shares": shares, "evidence": evidence, "children": children,
                                    **({"direction_correction": True} if direction_correction else {})})
    if not matches:
        if any(event["booking_id"] == booking_id and event["before"] == _booking_snapshot(expected)
               and event.get("allocation") == allocation for event in data.get("booking_history", [])):
            return children, False
        raise ValueError("Booking changed while dialog was open")
    if len(matches) != 1 or _booking_snapshot(matches[0]) != _booking_snapshot(expected):
        raise ValueError("Booking changed while dialog was open")
    used = {str(row.get("id")) for row in data["bookings"]} | {
        event["booking_id"] for event in data.get("booking_history", [])}
    for child in children:
        if child["id"] in used:
            raise ValueError("Duplicate allocation identity")
        validate_allocation_target(options, child)
        if child.get("physical_segment_id"):
            from .payment_evidence import validate_physical_payment_target
            from .register_collision import merge_physical_rows
            physical = merge_physical_rows(data.get("physical_meter_periods", []),
                                           options.get("physical_meter_periods", []))
            validate_physical_payment_target(child, physical.values(), options)
    _audit_booking_change(data, matches[0], None)
    data["booking_history"][-1]["allocation"] = allocation
    data["bookings"] = [row for row in data["bookings"] if row is not matches[0]] + children
    return children, True



@_serialized_db_write
def allocate_bookings(hass, commands, *, options, confirmed=False):
    """Commit an independent set of historical payment attributions together.

    Each source must be unique and match its confirmed original. No partial
    commit on a stale/invalid source. Existing invoice snapshots are immutable.
    An exact repeat of the entire already-applied set is harmless; a mixture
    of previously applied and new corrections requires a fresh confirmation.
    """
    if confirmed is not True or not isinstance(commands, list) or not commands:
        raise ValueError("Booking allocation requires confirmation")
    required = {'booking_id', 'shares', 'evidence', 'expected'}
    if any(not isinstance(cmd, dict) or not required <= cmd.keys()
           or cmd.keys() - required - {'direction_correction'} for cmd in commands):
        raise ValueError("Invalid allocation command")
    ids = [cmd['booking_id'] for cmd in commands]
    if any(not isinstance(ident, str) or not ident for ident in ids) or len(set(ids)) != len(ids):
        raise ValueError("Duplicate allocation source")
    _require_no_pending_assignment_correction(hass)
    _require_no_pending_exchange(hass)
    path = database_path(hass)
    data = _read(path)
    results = {}
    changed = []
    for cmd in commands:
        # Do not let a batch consume a child generated by another command.
        children, applied = _stage_booking_allocation(data, **cmd, options=options)
        if set(ids) & {child['id'] for child in children}:
            raise ValueError("Dependent allocation sources")
        results[cmd['booking_id']] = children
        changed.append(applied)
    if any(changed) and not all(changed):
        raise ValueError("Mixed new and already applied allocations")
    if all(changed):
        _write(path, data)
    return copy.deepcopy(results)


def allocate_booking(hass, booking_id, shares, evidence, *, expected, options, confirmed=False,
                     direction_correction=False):
    """Retain the single-payment API using the same atomic batch path."""
    command = dict(booking_id=booking_id, shares=shares, evidence=evidence,
                   expected=expected, direction_correction=direction_correction)
    return allocate_bookings(hass, [command], options=options, confirmed=confirmed)[booking_id]


@_serialized_db_write
def delete_booking(hass: HomeAssistant, booking_id: str, *, expected, confirmed=False):
    """Remove a booking from active totals with an atomic, auditable tombstone."""
    if confirmed is not True:
        raise ValueError("Booking deletion requires confirmation")
    _require_no_pending_assignment_correction(hass)
    p = database_path(hass)
    data = _read(p)
    matches = [b for b in data["bookings"] if str(b.get("id")) == str(booking_id)]
    if not matches:
        # A repeated confirmed deletion is safe, but an unknown ID is not.
        if any(e["booking_id"] == str(booking_id) and e["after"] is None and e["before"] == _booking_snapshot(expected)
               for e in data.get("booking_history", [])):
            return
        raise ValueError("Booking no longer exists")
    if len(matches) != 1 or _booking_snapshot(matches[0]) != _booking_snapshot(expected):
        raise ValueError("Booking changed while dialog was open")
    _audit_booking_change(data, matches[0], None)
    data["bookings"] = [b for b in data["bookings"] if b is not matches[0]]
    _write(p, data)


def load_settlement(hass: HomeAssistant, settlement_id: str) -> dict | None:
    """Fetch one immutable archive without materializing unrelated domain tables."""
    path = database_path(hass)
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > SQLITE_SCHEMA_VERSION:
                raise ValueError("Unsupported SQLite schema version")
            if version == SQLITE_SCHEMA_VERSION:
                row = connection.execute("SELECT item.value FROM vm_state, json_each(vm_state.payload, '$.settlements') AS item WHERE vm_state.id=1 AND CAST(json_extract(item.value, '$.id') AS TEXT)=? LIMIT 1", (str(settlement_id),)).fetchone()
                if row is None:
                    return None
                archive = json.loads(row[0])
                if archive.get("settlement_number"):
                    return archive
    # Old schema or missing archive number must use the established migration.
    return next((item for item in load_data(hass)["settlements"] if str(item.get("id")) == str(settlement_id)), None)


@_serialized_db_write
def create_settlement(hass: HomeAssistant, settlement: dict, expected_options=None, *, replacement_id=None, capture_guard=None) -> dict:
    """Persist an immutable settlement source snapshot with a unique ID."""
    _require_no_pending_assignment_correction(hass)
    data = load_data(hass)
    from .settlement_lifecycle import annual_final, lifecycle_state, overlaps, period_key, validate_replacement
    item = copy.deepcopy(settlement)
    from .annual_selection import selected_pairs, intersecting_scope
    if item.get('physical_selection_snapshot'):
        from .physical_settlement import validate_record, verify_fresh, choose_units
        validate_record(item)
        if expected_options is not None:
            from .settlement import settlement_sources
            from datetime import date
            contract = next((c for c in expected_options.get('contracts', []) if str(c.get('id')) == str(item['contract_id'])), None)
            if contract is None:
                raise ValueError('assignment_changed')
            fresh = settlement_sources(contract, expected_options, data, item['settlement_type'], date.fromisoformat(item['period_start']), date.fromisoformat(item['period_end']))
            from .settlement_report import settlement_physical_pages
            versions = {row['annual_scope_snapshot'].get('identity_version',1) for row in data['settlements']
                        if item['settlement_type']=='annual' and annual_final(row)
                        and lifecycle_state(row)!='superseded' and row.get('physical_selection_snapshot')
                        and (row['contract_id'],row['period_start'],row['period_end'])==(item['contract_id'],item['period_start'],item['period_end'])}
            if len(versions)>1:
                raise ValueError('settlement_selection_shared')
            required = next(iter(versions)) if versions else choose_units(settlement_physical_pages(fresh))[1]
            if item['physical_selection_snapshot']['version'] != required:
                raise ValueError('assignment_changed')
            verify_fresh(item, fresh)
    elif item.get('meter_selection_snapshot') and item.get('settlement_type') == 'annual':
        if not annual_final(item):
            raise ValueError('settlement_lifecycle_invalid')
        selected_pairs(item)
        if expected_options is not None:
            # Recheck the financial inputs under the serialized write lock.
            # The dialog's calculation may have raced a booking/rate update.
            # Editable physical readings are separate from financial evidence.
            from .settlement import settlement_sources
            from .settlement_selection import select_meters
            from datetime import date
            contract = next((c for c in expected_options.get('contracts', [])
                             if str(c.get('id')) == str(item['contract_id'])), None)
            if contract is None:
                raise ValueError('assignment_changed')
            fresh = settlement_sources(contract, expected_options, data, 'annual',
                                       date.fromisoformat(item['period_start']), date.fromisoformat(item['period_end']))
            skipped = set(fresh['meter_directions_snapshot']) - set(item['meter_directions_snapshot'])
            selected = select_meters(fresh, skipped)
            for key, value in selected.items():
                if key == 'physical_meter_periods_snapshot':
                    # Confirmed readings may differ from stored readings in a
                    # statement draft; all other physical identity is fixed.
                    identity = lambda rows: [{k: v for k, v in r.items() if k not in ('start_reading', 'end_reading')} for r in rows]
                    if identity(item.get(key, [])) != identity(value):
                        raise ValueError('assignment_changed')
                elif item.get(key) != value:
                    raise ValueError('assignment_changed')
    elif 'annual_scope_snapshot' in item:
        raise ValueError('settlement_lifecycle_invalid')
    if any(key in item for key in ('lifecycle','replaces_settlement_id','replaces_settlement_number','split_boundary_snapshot','split_advance_amounts_snapshot','split_archive_ids','partial_annual_archive_ids','partial_annual_complete','boundary_batch_snapshot','coordinated_history_snapshot','register_epoch_batch_snapshot')):
        raise ValueError('settlement_lifecycle_invalid')
    if replacement_id is not None and (item.get('automatic') or not annual_final(item)):
        raise ValueError('settlement_lifecycle_invalid')
    item.setdefault("id", str(uuid.uuid4()))
    item.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    item.setdefault("status", "snapshot")
    if item.get("settlement_type") == "interim":
        item["preview_disclaimer_version"] = 2
    if not item.get("contract_id") or not item.get("period_start") or not item.get("period_end"):
        raise ValueError("Vertrag und Abrechnungszeitraum sind erforderlich")
    if any(str(old.get("id")) == str(item["id"]) for old in data["settlements"]):
        raise ValueError("Abrechnung mit dieser ID existiert bereits")
    if item.get("automatic") and item.get("status") == "finalized":
        from .automatic_settlement import archived_period
        from .settlement import settlement_sources
        from datetime import date
        period = date.fromisoformat(item["period_start"]), date.fromisoformat(item["period_end"])
        existing = archived_period(data, item["contract_id"], period)
        if existing is not None:
            return copy.deepcopy(existing)
        if capture_guard is not None:
            from .settlement_capture import verify_boundary_guard
            verify_boundary_guard(hass, capture_guard)
        if expected_options is None:
            raise ValueError("assignment_changed")
        fresh = settlement_sources(item["contract_snapshot"], expected_options, data, "annual", *period)
        if any(item.get(key) != value for key, value in fresh.items()):
            raise ValueError("assignment_changed")
    from .operational_epochs import verify_archive_register_evidence
    if replacement_id is not None and 'register_epoch_snapshot' in item:
        raise ValueError('settlement_epoch_unsupported')
    verify_archive_register_evidence(hass, item, (expected_options or data).get('meters', []))
    # Freeze supporting manual evidence only for new reports involving the
    # native manual source. Existing automatic-only and archived PDFs retain
    # their original byte-stable format.
    if any(str(m.get(f"{direction}_entity") or "").startswith("sensor.verbrauchsmonitor_manual_")
           for m in item.get("meters_snapshot",[]) for direction in ("consumption","feed_in")):
        from .manual_source import frozen_manual_observations
        rows=frozen_manual_observations(hass,item)
        if rows:
            item["manual_observations_snapshot"]=rows
    if "register_epoch_snapshot" in item:
        from .register_epochs import _calculation_basis
        _calculation_basis(item)
    if item.get("status") == "finalized":
        # A retry of the same confirmed inputs returns the original archive.
        def content(record):
            return {key: value for key, value in record.items() if key not in {"id", "created_at", "settlement_number", "replaces_settlement_id", "replaces_settlement_number", "directional_documents_snapshot"}}

        pending = content(item)
        existing = next((old for old in data["settlements"] if lifecycle_state(old) == 'active'
                         and old.get('replaces_settlement_id') == replacement_id and content(old) == pending), None)
        if existing is not None:
            return copy.deepcopy(existing)
    if annual_final(item):
        contract_id, start, end = period_key(item)
        if item.get('physical_selection_snapshot'):
            booking_ids = {str(b['id']) for b in item.get('bookings_snapshot', []) if b.get('id')}
            for old in data['settlements']:
                if old.get('id') == replacement_id or lifecycle_state(old) == 'superseded' or not overlaps(old, contract_id, start, end):
                    continue
                if booking_ids & {str(b['id']) for b in old.get('bookings_snapshot', []) if b.get('id')}:
                    raise ValueError('settlement_selection_shared')
        intersecting = [old for old in data['settlements'] if overlaps(old, contract_id, start, end)
                        and lifecycle_state(old) != 'superseded' and intersecting_scope(old, item)]
        if any(lifecycle_state(old) == 'active' for old in intersecting):
            raise ValueError('multiple_finalized_archives')
        unresolved = [old for old in intersecting if lifecycle_state(old) != 'superseded']
        if unresolved or replacement_id is not None:
            if (len(unresolved) != 1 or unresolved[0].get('id') != replacement_id
                    or lifecycle_state(unresolved[0]) != 'reopened'):
                raise ValueError('settlement_lifecycle_invalid')
            original = unresolved[0]
            if 'register_epoch_snapshot' in original:
                raise ValueError('settlement_epoch_unsupported')
            validate_replacement(original, item)
            original['lifecycle'] = {**original['lifecycle'], 'replacement_id': item['id']}
            item['replaces_settlement_id'] = original['id']
            item['replaces_settlement_number'] = original['settlement_number']
    item.pop("settlement_number", None)
    data["settlements"].append(item)
    _assign_settlement_numbers(data)
    _write(database_path(hass), data)
    return copy.deepcopy(item)



@_serialized_db_write
def save_historical_statement(hass, contract, start, end, values, *, expected=None):
    """Archive original evidence without creating measurements or financial postings."""
    from .historical_statement import clean, plausibility
    _require_no_pending_assignment_correction(hass)
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    if end < start or not contract.get('id'):
        raise ValueError('Invalid historical statement period')
    data = load_data(hass)
    values = clean(values)
    now = datetime.now(timezone.utc).isoformat()
    if expected is not None:
        old = next((r for r in data['settlements'] if r.get('id') == expected.get('id')), None)
        if old != expected or old.get('settlement_type') != 'historical':
            raise ValueError('Historical statement changed')
        record = copy.deepcopy(old)
        record.setdefault('historical_revisions', []).append({'at': now, 'contract_id': old['contract_id'],
            'contract_snapshot': old['contract_snapshot'], 'period_start': old['period_start'],
            'period_end': old['period_end'], 'values': old['historical_values'],
            **({'review': old['historical_review']} if 'historical_review' in old else {})})
    else:
        record = {'id': str(uuid.uuid4()), 'created_at': now, 'settlement_type': 'historical',
                  'status': 'documentary', 'pdf_layout_version': 7, 'result_snapshot': {'lines': [], 'balances': {}}}
    record.update(contract_id=str(contract['id']), contract_name=contract.get('name') or '–',
                  contract_snapshot=copy.deepcopy(contract), period_start=start.isoformat(),
                  period_end=end.isoformat(), historical_values=values, historical_review=plausibility(values))
    # Different original invoices may overlap or cover the same period.
    # Reject only identical content from a different archive record.
    if any(r.get("settlement_type") == "historical" and r.get("id") != record["id"]
           and all(r.get(k) == record[k] for k in
                   ("contract_id", "period_start", "period_end", "historical_values"))
           for r in data["settlements"]):
        raise ValueError("Duplicate historical statement")
    if expected is None:
        data["settlements"].append(record)
    else:
        data["settlements"][data["settlements"].index(old)] = record
    _assign_settlement_numbers(data)
    _write(database_path(hass), data)
    return copy.deepcopy(record)


def _contract_reference(value, contract_id):
    """Find exact nested references conservatively, including map keys."""
    if isinstance(value, dict):
        return contract_id in value or any(_contract_reference(item, contract_id) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contract_reference(item, contract_id) for item in value)
    return isinstance(value, str) and value == contract_id


def purge_recovery_options(options, ids):
    """Reconcile a durable deletion marker before projecting config-entry options."""
    ids = set(map(str, ids))
    for key in ("meters", "physical_meter_periods", "bookings"):
        if any(_contract_reference(options.get(key, []), cid) for cid in ids):
            raise ValueError("contract_purge_history")
    result = dict(options)
    for key in ("contracts", "retired_contracts"):
        if key in result:
            result[key] = [row for row in result[key] if str(row.get("id")) not in ids]
    return result


def purged_contract_ids(hass, entry_id):
    """Read deletion tombstones without creating a database on fresh install."""
    if not database_path(hass).exists():
        return []
    _, ids = runtime_store_get(hass, f"verbrauchsmonitor_purged_contracts_{entry_id}")
    return ids or []


@_serialized_db_write
def purge_unreferenced_contract(hass, entry_id, contract_id, entries, confirmation, *, german=True):
    """Purge exclusively attributable data, never shared meter histories.

    SQLite commits the removal and minimal recovery marker together. HA's
    option projection is reconciled on the next setup. Existing backups remain.
    Contracts still referenced in immutable/shared history are deliberately
    rejected until a verified history-detachment workflow is implemented.
    """
    if confirmation != ("Löschen" if german else "Delete"):
        raise ValueError("contract_purge_confirmation")
    _require_no_pending_exchange(hass)
    cid = str(contract_id)
    entries = list(entries)
    owner = next((entry for entry in entries if str(entry.entry_id) == str(entry_id)), None)
    if not owner:
        raise ValueError("contract_not_found")
    contract = next((row for key in ("contracts", "retired_contracts") for row in owner.options.get(key, []) if str(row.get("id")) == cid), None)
    if contract is None:
        raise ValueError("contract_not_found")
    for entry in entries:
        if str(entry.entry_id) != str(entry_id) and _contract_reference(entry.options, cid):
            raise ValueError("contract_purge_history")
        if any(_contract_reference(entry.options.get(key, []), cid) for key in ("meters", "physical_meter_periods", "bookings")):
            raise ValueError("contract_purge_history")
    if contract.get("meter_ids"):
        raise ValueError("contract_purge_history")
    path = database_path(hass)
    data = load_data(hass)
    if any(_contract_reference(data.get(key, []), cid) for key in ("meters", "physical_meter_periods", "booking_history")):
        raise ValueError("contract_purge_history")
    if any(str(row.get('contract_id')) == cid and (row.get('lifecycle') or row.get('replaces_settlement_id'))
           for row in data['settlements']):
        raise ValueError('contract_purge_history')
    for key in ("contracts", "bookings", "advance_rates", "monthly_advances", "settlements"):
        if any(str(row.get("id" if key == "contracts" else "contract_id")) != cid and _contract_reference(row, cid) for row in data[key]):
            raise ValueError("contract_purge_history")
    with closing(_connect(path)) as connection:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_exchange_journal'").fetchone():
            for before, after in connection.execute("SELECT before_payload,after_payload FROM vm_exchange_journal"):
                if _contract_reference(json.loads(before), cid) or _contract_reference(json.loads(after), cid):
                    raise ValueError("contract_purge_history")
    runtime = _runtime_store_export(hass)
    for key, value in list(runtime.items()):
        if key.startswith("verbrauchsmonitor_retired_contracts_"):
            runtime[key] = [row for row in value or [] if str(row.get("id")) != cid]
        elif key.startswith(f"verbrauchsmonitor_auto_{entry_id}_{cid}_"):
            del runtime[key]
        elif not key.startswith("verbrauchsmonitor_purged_contracts_") and _contract_reference(value, cid):
            raise ValueError("contract_purge_history")
    for key in ("bookings", "advance_rates", "monthly_advances", "settlements"):
        data[key] = [row for row in data[key] if str(row.get("contract_id")) != cid]
    data["contracts"] = [row for row in data["contracts"] if str(row.get("id")) != cid]
    marker = f"verbrauchsmonitor_purged_contracts_{entry_id}"
    runtime[marker] = sorted(set(runtime.get(marker, [])) | {cid})
    data["runtime_store"] = runtime
    _checkpoint_destructive_write(path, "contract-purge")
    _create_backup(path, backup_path(hass))
    _write(path, data, update_backup=False, purge_contract_id=cid)
    return purge_recovery_options(owner.options, [cid])


@_serialized_db_write
def change_settlement_lifecycle(hass, settlement_id, action, *, confirmed=False, reason=None):
    """Record cancellation/reopening in one SQLite write; never change ledger or anchors."""
    from .settlement_lifecycle import transition, lifecycle_state, period_key, overlaps
    if confirmed is not True:
        raise ValueError('settlement_lifecycle_invalid')
    _require_no_pending_exchange(hass)
    data = load_data(hass)
    matches = [row for row in data['settlements'] if str(row.get('id')) == str(settlement_id)]
    if len(matches) != 1:
        raise ValueError('settlement_lifecycle_invalid')
    row = matches[0]
    from .annual_selection import intersecting_scope
    contract_id, start, end = period_key(row)
    if any(other is not row and overlaps(other, contract_id, start, end)
           and lifecycle_state(other) != 'superseded' and intersecting_scope(other, row) for other in data['settlements']):
        raise ValueError('multiple_finalized_archives')
    row['lifecycle'] = transition(row, action, reason)
    _write(database_path(hass), data)
    return copy.deepcopy(row)


@_serialized_db_write
def split_settlement_archive(hass, settlement_id, split_day, readings, *, confirmed=False, expected_archive=None):
    """Commit two new immutable reports and the parent link in one transaction."""
    from .settlement_lifecycle import lifecycle_state, period_key, overlaps
    from .settlement_split import plan_split
    if confirmed is not True or expected_archive is None:
        raise ValueError('settlement_lifecycle_invalid')
    _require_no_pending_exchange(hass)
    data = load_data(hass)
    original = next((row for row in data['settlements'] if str(row.get('id')) == str(settlement_id)), None)
    if original is None or original.get('annual_scope_snapshot'):
        # Temporal splitting a scoped closure needs a separate coverage proof.
        raise ValueError('settlement_lifecycle_invalid')
    if lifecycle_state(expected_archive) != 'reopened':
        raise ValueError('settlement_lifecycle_invalid')
    children = plan_split(expected_archive, split_day, readings)
    previous_ids = (original.get('lifecycle') or {}).get('replacement_ids')
    if previous_ids:
        # A retry after successful SQLite commit must not create another pair.
        previous = [next(row for row in data['settlements'] if row['id'] == ident) for ident in previous_ids]
        ignored = {'id','created_at','settlement_number','replaces_settlement_id','replaces_settlement_number','lifecycle','directional_documents_snapshot'}
        if any({k:v for k,v in a.items() if k not in ignored} != {k:v for k,v in b.items() if k not in ignored} for a,b in zip(previous,children,strict=True)):
            raise ValueError('settlement_lifecycle_invalid')
        return copy.deepcopy(previous)
    if original != expected_archive or lifecycle_state(original) != 'reopened':
        raise ValueError('settlement_lifecycle_invalid')
    cid,start,end = period_key(original)
    if any(other is not original and overlaps(other,cid,start,end) and lifecycle_state(other) != 'superseded' for other in data['settlements']):
        raise ValueError('multiple_finalized_archives')
    now = datetime.now(timezone.utc).isoformat()
    for child in children:
        child.update(id=str(uuid.uuid4()),created_at=now,replaces_settlement_id=original['id'],replaces_settlement_number=original['settlement_number'])
    original['lifecycle'] = {**original['lifecycle'],'replacement_ids':[row['id'] for row in children]}
    data['settlements'].extend(children)
    _assign_settlement_numbers(data)
    _write(database_path(hass), data)
    return copy.deepcopy(children)


@_serialized_db_write
def correct_settlement_boundaries(hass, expected_archives, readings, reason, *, confirmed=False):
    """Replace complete adjacent reports atomically; retain every original.

    No writes occur until all source evidence, coverage and calculated results
    have passed. A retry of the identical confirmed command returns its batch.
    """
    from .settlement_batch_correction import plan_batch, equivalent
    from .settlement_lifecycle import lifecycle_state, period_key, overlaps, validate_history
    if confirmed is not True:
        raise ValueError('settlement_lifecycle_invalid')
    _require_no_pending_exchange(hass)
    data = load_data(hass)
    originals = sorted(expected_archives,key=lambda row:period_key(row)[1])
    if any(lifecycle_state(row)!='active' for row in originals):
        raise ValueError('settlement_lifecycle_invalid')
    planned = plan_batch(originals,readings,reason)
    by_id = {r['id']:r for r in data['settlements'] if r.get('id')}
    current = [by_id[row['id']] for row in originals]
    if all(lifecycle_state(row)=='superseded' for row in current):
        existing = [by_id.get((row.get('lifecycle') or {}).get('replacement_id')) for row in current]
        if all(row and equivalent(expected,row) for expected,row in zip(planned,existing,strict=True)):
            return copy.deepcopy(existing)
        raise ValueError('settlement_lifecycle_invalid')
    if current!=originals:
        raise ValueError('settlement_lifecycle_invalid')
    cross_contract = planned[0]['boundary_batch_snapshot']['version'] in (2, 4)
    for row in current:
        cid,start,end = period_key(row)
        if any(other is not row and overlaps(other,cid,start,end) and lifecycle_state(other)!='superseded' for other in data['settlements']):
            raise ValueError('multiple_finalized_archives')
        if cross_contract:
            from .settlement_lifecycle import annual_final
            keys = {(str(l['meter_id']), l['direction']) for l in row['result_snapshot']['lines']}
            for other in data['settlements']:
                if other is row or not annual_final(other) or lifecycle_state(other)=='superseded':
                    continue
                _, first, last = period_key(other)
                if start <= last and first <= end:
                    other_keys = {(str(l['meter_id']), l['direction']) for l in other.get('result_snapshot', {}).get('lines', [])}
                    if not other_keys or keys & other_keys:
                        raise ValueError('multiple_finalized_archives')
    now = datetime.now(timezone.utc).isoformat()
    for original,replacement in zip(current,planned,strict=True):
        replacement.update(id=str(uuid.uuid4()),created_at=now,replaces_settlement_id=original['id'],replaces_settlement_number=original['settlement_number'])
        original['lifecycle'] = dict(cancelled_at=now,reopened_at=now,reason=reason.strip(),replacement_id=replacement['id'])
    data['settlements'].extend(planned)
    _assign_settlement_numbers(data)
    validate_history(data['settlements'])
    _write(database_path(hass),data)
    return copy.deepcopy(planned)


def correct_settlement_register_epochs(hass, expected_archive, evidence, *, confirmed=False):
    """Compatibility entry point for one independently corrected archive."""
    return correct_settlement_register_epoch_batch(hass, [(expected_archive, evidence)], confirmed=confirmed)[0]


@_serialized_db_write
def correct_settlement_register_epoch_batch(hass, commands, *, confirmed=False):
    """Replace independently reconstructable archives in one commit."""
    return _correct_settlement_register_epoch_batch(hass, commands, confirmed=confirmed)


def _correct_settlement_register_epoch_batch(hass, commands, *, confirmed=False, journal_update=None):
    """Replace multiple independently reconstructable archives in one commit.

    No live baseline, physical installation, contract or payment is changed.
    Validate the whole command before modifying the private database payload.
    Exact retries of the whole batch are idempotent; partial retries fail closed.
    """
    from .register_epochs import (PROOF, BATCH, ERROR, plan_archive, equivalent, stamp, identity,
                                  attach_batch, validate_group_evidence, batch_members, proof_digest)
    from .settlement_lifecycle import annual_final, lifecycle_state, period_key, overlaps, validate_history
    if confirmed is not True or not isinstance(commands, (list, tuple)) or not commands:
        raise ValueError(ERROR)
    _require_no_pending_exchange(hass)
    if any(not isinstance(cmd, (list, tuple)) or len(cmd) != 2 or not isinstance(cmd[0], dict) for cmd in commands):
        raise ValueError(ERROR)
    expected = [cmd[0] for cmd in commands]
    ids = {row.get('id') for row in expected}
    if None in ids or len(ids) != len(expected) or any(lifecycle_state(row) != 'active' for row in expected):
        raise ValueError(ERROR)
    planned = [plan_archive(row, evidence) for row, evidence in commands]
    validate_group_evidence(planned)
    data = load_data(hass)
    by_id = {row['id']: row for row in data['settlements'] if row.get('id')}
    originals = [by_id.get(row['id']) for row in expected]
    if any(row is None for row in originals):
        raise ValueError(ERROR)
    if any(lifecycle_state(row) == 'superseded' for row in originals):
        replacements = [by_id.get(row.get('lifecycle', {}).get('replacement_id')) for row in originals]
        if not all(new and equivalent(plan, new) and {k:v for k,v in old.items() if k != 'lifecycle'} == wanted
                   for new, plan, old, wanted in zip(replacements, planned, originals, expected, strict=True)):
            raise ValueError(ERROR)
        if len(replacements) == 1:
            if BATCH in replacements[0]:
                raise ValueError(ERROR)
        else:
            group_id = proof_digest(batch_members(replacements))
            if not all(new.get(BATCH, {}).get('id') == group_id for new in replacements):
                raise ValueError(ERROR)
        if journal_update is not None:
            key, _, planned_journal = journal_update
            if measurement_journal_get(hass, key) != (True, planned_journal, key):
                raise ValueError(ERROR)
        return copy.deepcopy(replacements)
    if originals != expected:
        raise ValueError(ERROR)
    for original, plan in zip(originals, planned, strict=True):
        cid, start, end = period_key(original)
        pairs = {(str(l['meter_id']), l['direction']) for l in original['result_snapshot']['lines']}
        checked = set(plan[PROOF].get('checked_segments', [e['segment_id'] for e in plan[PROOF]['events']]))
        registers = {(identity(s), s['direction']) for s in plan['physical_meter_periods_snapshot'] if str(s.get('id')) in checked}
        for other in data['settlements']:
            if other is original or not annual_final(other) or lifecycle_state(other) == 'superseded':
                continue
            _, left, right = period_key(other)
            if left > end or right < start:
                continue
            other_pairs = {(str(l['meter_id']), l['direction']) for l in other.get('result_snapshot', {}).get('lines', [])}
            other_registers = {(identity(s), s['direction']) for s in other.get('physical_meter_periods_snapshot', []) if identity(s)}
            if overlaps(other, cid, start, end):
                from .annual_selection import intersecting_scope
                if intersecting_scope(original, other):
                    raise ValueError('multiple_finalized_archives')
                # Disjoint physical/logical scopes share the original period;
                # the completed replacement set is revalidated by _write.
                continue
            if pairs & other_pairs or registers & other_registers:
                raise ValueError('multiple_finalized_archives')
    now = datetime.now(timezone.utc)
    if any(stamp(event['end_at']) > now for plan in planned for event in plan[PROOF]['events']):
        raise ValueError(ERROR)
    at = now.isoformat()
    for original, plan in zip(originals, planned, strict=True):
        plan.update(id=str(uuid.uuid4()), created_at=at, replaces_settlement_id=original['id'],
                    replaces_settlement_number=original['settlement_number'])
        original['lifecycle'] = dict(cancelled_at=at, reopened_at=at, reason=plan[PROOF]['reason'], replacement_id=plan['id'])
    if len(planned) > 1:
        attach_batch(planned)
    data['settlements'].extend(planned)
    _assign_settlement_numbers(data)
    validate_history(data['settlements'])
    if journal_update is None:
        _write(database_path(hass), data)
    else:
        _write(database_path(hass), data, journal_update=journal_update)
    return copy.deepcopy(planned)


@_serialized_db_write
def delete_settlements(hass: HomeAssistant, settlement_ids: list[str], *, expected=None) -> int:
    """Delete only explicitly selected settlement snapshots."""
    _require_no_pending_assignment_correction(hass)
    selected = {str(value) for value in settlement_ids}
    if not selected:
        raise ValueError("Keine Abrechnung ausgewählt")
    data = load_data(hass)
    if expected is not None and not any(row == expected and str(row.get('id')) in selected for row in data['settlements']):
        raise ValueError('Stale settlement selection')
    from .settlement_lifecycle import protected_archive
    if any(str(row.get('id')) in selected and protected_archive(row) for row in data['settlements']):
        raise ValueError('settlement_lifecycle_invalid')
    before = len(data["settlements"])
    data["settlements"] = [item for item in data["settlements"] if str(item.get("id")) not in selected]
    removed = before - len(data["settlements"])
    if removed != len(selected):
        raise ValueError("Mindestens eine ausgewählte Abrechnung wurde nicht gefunden")
    _checkpoint_destructive_write(database_path(hass), "settlement-delete")
    _write(database_path(hass), data)
    return removed


def assigned_bookings(hass: HomeAssistant, meter_id: str, direction: str) -> list[dict]:
    """Return bookings assigned to the requested meter and billing direction."""
    data=load_data(hass)
    return [dict(b) for b in data["bookings"] if b.get("status") == "assigned" and b.get("meter_id") == meter_id and b.get("direction") == direction]

def status(hass: HomeAssistant, config_entries=None) -> dict:
    """Return database metadata and counts from their authoritative stores.

    Contracts and logical meters live in ConfigEntry options, not in SQLite.
    Historical records and bookings remain counted from the local ledger.
    """
    p=database_path(hass)
    from .database_health import read_health
    health = read_health(hass)
    try:
        data=load_data(hass)
        with closing(_connect(p)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            reader_profiles = len(_read_reader_profiles(connection))
            capture_checkpoints = [json.loads(payload) for (payload,) in connection.execute(
                "SELECT payload FROM vm_runtime_store WHERE store_key LIKE 'verbrauchsmonitor_capture_%'")]
        inbox = runtime_directory(hass) / 'capture-inbox'
        capture_status = {
            'registers_with_checkpoint': len(capture_checkpoints),
            'checkpoints_marked_unavailable': sum(bool(row.get('missing_since')) for row in capture_checkpoints if isinstance(row, dict)),
            'pending_recovery_intervals': sum(len(row.get('recovery', [])) + len(row.get('recorder_retry', [])) for row in capture_checkpoints if isinstance(row, dict)),
            'durable_inbox_batches': sum(1 for _ in inbox.glob('*.json')) if inbox.is_dir() else 0,
            'unresolved_temporary_receipts': sum(1 for _ in inbox.glob('.capture-*')) if inbox.is_dir() else 0,
        }
        if integrity != "ok":
            raise sqlite3.DatabaseError(f"SQLite-Integritätsprüfung fehlgeschlagen: {integrity}")
        entries = list(config_entries or [])
        configured_contracts = sum(len(entry.options.get("contracts", [])) for entry in entries)
        configured_meters = sum(len(entry.options.get("meters", [])) for entry in entries)
        # Count actual configured meter-reading source entities, not helper
        # records or SQLite rows. A logical meter may have consumption,
        # feed-in, or both directions configured.
        configured_readings = sum(
            1
            for entry in entries
            for meter in entry.options.get("meters", [])
            for key in ("consumption_entity", "feed_in_entity")
            if meter.get(key)
        )
        backup = backup_path(hass)
        active_meters = [
            str(meter.get("name") or meter.get("meter_number") or meter.get("id") or "Stromzähler")
            for entry in entries for meter in entry.options.get("meters", [])
            if meter.get("meter_status", "aktiv") == "aktiv" and not meter.get("exchange_prepared")
        ] if config_entries is not None else []
        return {"status":"ok", "integrity_check":integrity, "exists":p.exists(), "size_bytes":p.stat().st_size if p.exists() else 0,
          "backup_exists":backup.is_file(),
          "backup_size_bytes":backup.stat().st_size if backup.is_file() else 0,
          "last_backup":datetime.fromtimestamp(backup.stat().st_mtime, timezone.utc).isoformat() if backup.is_file() else None,
          "active_meter_names":active_meters,
          "schema_version":SCHEMA_VERSION, "reader_profiles":reader_profiles, "capture_status":capture_status, "automatic_integrity":health,
          "contracts":configured_contracts if config_entries is not None else len(data['contracts']),
          "meters":configured_meters if config_entries is not None else len(data['meters']),
          "meter_readings":configured_readings if config_entries is not None else 0,
          "bookings":len(data['bookings']), "unresolved_bookings":sum(1 for b in data['bookings'] if b.get('status')=='unresolved'),
          "physical_meter_periods":len(data['physical_meter_periods']), "advance_rates":len(data['advance_rates']), "monthly_advances":len(data['monthly_advances']),
          "last_modified":datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat() if p.exists() else None}
    except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError) as err: return {"status":"error", "message":str(err), "automatic_integrity":health}

@_serialized_db_write
def optimize(hass: HomeAssistant) -> dict:
    """Rewrite the local data file in its normalized compact representation."""
    p = database_path(hass)
    load_data(hass)
    with closing(_connect(p)) as connection:
        connection.execute("PRAGMA optimize")
    return status(hass)
_MANUAL_BACKUP = re.compile(r"verbrauchsmonitor-backup-([0-9]{3,})\.db\Z")


def list_manual_backups(hass):
    """Return only regular, canonically numbered manual backups, newest first."""
    directory = backup_directory(database_path(hass))
    if not directory.exists():
        return []
    result = []
    for path in directory.iterdir():
        match = _MANUAL_BACKUP.fullmatch(path.name)
        if match and not path.is_symlink() and path.is_file():
            number = int(match.group(1))
            if number > 0 and path.name == f"verbrauchsmonitor-backup-{number:03d}.db":
                result.append((number, path.name))
    return [name for _, name in sorted(result, reverse=True)]


@_serialized_db_write
def create_manual_backup(hass):
    """Optimize, take a WAL-consistent snapshot, verify and publish without overwrite."""
    from .capture_spool import portable_observations
    from .observation_archive import append as append_observations
    pending = portable_observations(hass)
    result = optimize(hass)
    if result.get("status") != "ok":
        raise ValueError("Database optimization or integrity check failed")
    source = database_path(hass)
    directory = backup_directory(source)
    ensure_directory(directory)
    # Include occupied paths even when they are not valid backup files.
    numbers = [int(m.group(1)) for path in directory.iterdir()
               if (m := _MANUAL_BACKUP.fullmatch(path.name))]
    number = max(numbers, default=0) + 1
    fd, filename = tempfile.mkstemp(prefix=".verbrauchsmonitor-backup-", suffix=".tmp", dir=directory)
    os.close(fd)
    temporary = Path(filename)
    try:
        with closing(sqlite3.connect(source, timeout=30)) as origin, closing(sqlite3.connect(temporary, timeout=30)) as target:
            origin.backup(target)
            with target:
                append_observations(target, pending)
            if (target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                raise sqlite3.DatabaseError("Backup integrity check failed")
        _sync_backup_file(temporary)
        while True:
            destination = directory / f"verbrauchsmonitor-backup-{number:03d}.db"
            try:
                # Atomic no-overwrite publication, on the same filesystem.
                os.link(temporary, destination)
                break
            except FileExistsError:
                number += 1
        _sync_backup_directory(destination)
        return {"path": str(destination), "name": destination.name, "size_bytes": destination.stat().st_size}
    finally:
        temporary.unlink(missing_ok=True)


@_serialized_db_write
def delete_manual_backup(hass, name):
    """Delete only a selected, existing numbered manual backup, never the active DB."""
    if not isinstance(name, str) or name not in list_manual_backups(hass):
        raise ValueError("Invalid or missing manual backup")
    path = backup_directory(database_path(hass)) / name
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid manual backup")
    path.unlink()
    return name


def export_directory(hass: HomeAssistant) -> Path:
    """Return the private export directory outside Home Assistant's public www tree."""
    return runtime_directory(hass) / "export"


def remove_legacy_public_export(hass: HomeAssistant) -> bool:
    """Remove only the known legacy export artifact from HA's public www tree."""
    legacy = Path(hass.config.path("www", "verbrauchsmonitor", "verbrauchsmonitor-datenbank.json"))
    temporary = legacy.with_suffix(".tmp")
    removed = False
    for candidate in (legacy, temporary):
        try:
            existed = candidate.exists()
            candidate.unlink(missing_ok=True)
            removed = removed or existed
        except OSError:
            # Keep setup resilient; the warning is logged by the caller.
            raise
    return removed


@_serialized_db_write
def export_database_payload(hass: HomeAssistant) -> str:
    """Build a consistent portable JSON export in memory for authenticated downloads."""
    _require_no_pending_exchange(hass)
    from .capture_spool import portable_observations
    from .observation_archive import FIELD, export, _record
    pending = portable_observations(hass)
    data = load_data(hass)
    data["reader_profiles"] = load_reader_profiles(hass)
    data["runtime_store"] = _runtime_store_export(hass)
    with closing(_connect(database_path(hass))) as connection:
        observations = export(connection)
        from .observation_archive import TABLE
        unique = {_record(row)[0]: row for row in pending}
        observations.extend(row for ident, row in unique.items()
            if not connection.execute(f"SELECT 1 FROM {TABLE} WHERE record_id=?", (ident,)).fetchone())
    if observations:
        data[FIELD] = observations
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, default=_json_default) + "\n"


def export_database(hass: HomeAssistant) -> str:
    """Explicit file export for the existing manual import workflow."""
    payload = export_database_payload(hass)
    export_dir = export_directory(hass)
    ensure_directory(export_dir)
    target = export_dir / "verbrauchsmonitor-datenbank.json"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=export_dir,
                                         prefix=".vm-export-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
        _sync_backup_directory(target)
        return target.name
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _require_no_pending_exchange(hass):
    """Prevent a destructive database operation during a confirmed exchange."""
    path = database_path(hass)
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
        if (connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_exchange_journal'").fetchone()
                and connection.execute("SELECT 1 FROM vm_exchange_journal WHERE status='prepared'").fetchone()):
            raise ValueError("A confirmed meter exchange is pending; recover it before import or reset")


@_serialized_db_write
def import_database(hass: HomeAssistant, source: str, expected_options=None) -> dict:
    """Validate and persist a JSON import from the private export directory."""
    _require_no_pending_exchange(hass)
    base = export_directory(hass).resolve()
    candidate = (base / str(source)).resolve()
    if candidate.parent != base or not candidate.is_file():
        raise ValueError("Importdatei nicht gefunden oder nicht zulässig")
    raw = json.loads(candidate.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Invalid import payload")
    for key in ("contracts", "meters", "bookings", "physical_meter_periods", "advance_rates", "monthly_advances", "settlements"):
        if key in raw and (not isinstance(raw[key], list) or any(not isinstance(row, dict) for row in raw[key])):
            raise ValueError(f"Invalid import record: {key}")
    p=database_path(hass); p.parent.mkdir(parents=True,exist_ok=True)
    current = _read(p)
    from .register_collision import duplicate_ids, ERROR
    if expected_options is not None:
        expected_options = list(expected_options)
    if duplicate_ids(current["physical_meter_periods"]) or (expected_options is not None and duplicate_ids([row for opts in expected_options for row in opts.get("physical_meter_periods",[])])):
        raise ValueError(ERROR)
    if isinstance(raw, dict):
        raw["settlement_sequence"] = max(int(raw.get("settlement_sequence", 0)), current.get("settlement_sequence", 0))
        old_numbers = {str(item.get("id")): item.get("settlement_number") for item in current["settlements"]}
        if isinstance(raw.get("settlements"), list):
            for item in raw["settlements"]:
                if isinstance(item, dict) and not item.get("settlement_number") and old_numbers.get(str(item.get("id"))):
                    item["settlement_number"] = old_numbers[str(item["id"])]
    data = _validate_import(raw)
    _validate_portable_import(data)
    _protect_booking_history(current, data)
    incoming_archives = {str(row.get('id')): row for row in data['settlements']}
    for old in current['settlements']:
        if old.get('lifecycle') or old.get('replaces_settlement_id'):
            new = incoming_archives.get(str(old.get('id')))
            if (not new or {k:v for k,v in old.items() if k != 'lifecycle'} != {k:v for k,v in new.items() if k != 'lifecycle'}
                    or any(new.get('lifecycle', {}).get(k) != v for k,v in old.get('lifecycle', {}).items())):
                raise ValueError('Import would roll back settlement lifecycle')
    if expected_options is not None:
        for key in ("contracts", "meters"):
            if any(not row.get("id") for row in data[key]):
                raise ValueError(f"Missing import identity: {key}")
            configured = {str(row["id"]): row for options in expected_options for row in options.get(key, [])}
            imported = {str(row["id"]): row for row in data[key]}
            if configured != imported:
                raise ValueError(f"Import conflicts with current configuration: {key}")
        configured_periods = {str(row["id"]): row for options in expected_options for row in options.get("physical_meter_periods", [])}
        imported_periods = {str(row["id"]): row for row in data["physical_meter_periods"] if row.get("id")}
        if any(imported_periods.get(key) != row for key, row in configured_periods.items()):
            raise ValueError("Import conflicts with current physical meter history")
    if p.exists():
        current_runtime = _runtime_store_export(hass)
        # Portable imports must not erase or roll back an observation audit.
        if "runtime_store" in data:
            incoming = data["runtime_store"]
            _protect_journal_rebindings(current_runtime, incoming)
            for key, previous in current_runtime.items():
                if not key.startswith("verbrauchsmonitor_measurement_history_"):
                    continue
                replacement = incoming.get(key)
                if (not isinstance(replacement, dict)
                        or {k:v for k,v in previous.items() if k != "events"} != {k:v for k,v in replacement.items() if k != "events"}
                        or replacement["events"][:len(previous["events"])] != previous["events"]):
                    raise ValueError("Import would roll back measurement history")
        markers = {key: value for key, value in current_runtime.items() if key.startswith("verbrauchsmonitor_purged_contracts_")}
        if markers:
            incoming_runtime = data.get("runtime_store", current_runtime)
            for key, ids in markers.items():
                for cid in ids or []:
                    if any(_contract_reference(data.get(area, []), cid) for area in ("contracts", "meters", "bookings", "physical_meter_periods", "advance_rates", "monthly_advances", "settlements", "booking_history")) or any(_contract_reference(value, cid) for store, value in incoming_runtime.items() if not store.startswith("verbrauchsmonitor_purged_contracts_")):
                        raise ValueError("Import contains a previously purged contract")
                if "runtime_store" in data:
                    data["runtime_store"][key] = sorted(set(data["runtime_store"].get(key, [])) | set(ids or []))
    if p.exists():
        _checkpoint_destructive_write(p, "import")
        _create_backup(p, backup_path(hass))
    _write(p,data,update_backup=False)
    return status(hass)
def _validate_import(data):
    """Validate and normalize a portable JSON import payload."""
    return _normalize(data)


def _protect_journal_rebindings(previous, incoming):
    """Ordinary saves/imports may not discard redirects or frozen originals."""
    from .journal_rebinding import MARKER_PREFIX, validate_runtime
    validate_runtime(incoming)
    for key, marker in previous.items():
        if not key.startswith(MARKER_PREFIX):
            continue
        if incoming.get(key) != marker:
            raise ValueError("Import would roll back measurement identity history")
        for journal_key in (marker['before_key'], marker['after_key']):
            old = previous[journal_key]
            new = incoming.get(journal_key)
            if (not isinstance(new, dict) or
                    {k:v for k,v in old.items() if k != 'events'} !=
                    {k:v for k,v in new.items() if k != 'events'} or
                    new.get('events', [])[:len(old['events'])] != old['events']):
                raise ValueError("Import would roll back rebound measurement events")



def _validate_portable_import(data):
    """Reject duplicate IDs and invalid amounts before replacing the database."""
    for key in ("contracts", "meters", "bookings", "physical_meter_periods", "advance_rates", "monthly_advances", "settlements"):
        seen = set()
        for row in data[key]:
            identity = row.get("id")
            if identity not in (None, ""):
                identity = str(identity)
                if identity in seen:
                    raise ValueError(f"Duplicate import ID: {key}")
                seen.add(identity)
            if key in ("bookings", "advance_rates", "monthly_advances"):
                try:
                    amount = Decimal(str(row["amount"]))
                except (KeyError, ArithmeticError, ValueError, TypeError) as err:
                    raise ValueError(f"Invalid import amount: {key}") from err
                if not amount.is_finite() or (amount < 0 and (key != "bookings" or row.get("booking_type") != "correction")):
                    raise ValueError(f"Invalid import amount: {key}")
    for key, payload in data.get("runtime_store", {}).items():
        if key.startswith("verbrauchsmonitor_measurement_history_"):
            from .measurement_history import journal_key, validate_journal
            validate_journal(payload, now=datetime.now(timezone.utc))
            if journal_key(payload["meter_id"], payload["direction"], payload["installation_id"]) != key:
                raise ValueError("Mismatched measurement journal identity")
    from .journal_rebinding import validate_runtime
    validate_runtime(data.get("runtime_store", {}))


@_serialized_db_write
def reset_database(hass: HomeAssistant) -> dict:
    """Reset the integration database using the requested reset scope."""
    _require_no_pending_exchange(hass)
    path=database_path(hass)
    if path.exists():
        _checkpoint_destructive_write(path, "reset")
        _create_backup(path, backup_path(hass))
    empty = copy.deepcopy(_EMPTY)
    empty["settlement_sequence"] = _read(path).get("settlement_sequence", 0)
    _write(path, empty, update_backup=False)
    # Reset only the persisted database projection. Config-entry options are
    # untouched and will repopulate these two tables on the next setup.
    with closing(_connect(path)) as connection:
        with connection:
            connection.execute("DELETE FROM vm_meters")
            connection.execute("DELETE FROM vm_contracts")
    return status(hass)


@_serialized_db_write
def record_physical_meter_periods(hass: HomeAssistant, records: list[dict]) -> list[dict]:
    """Append a group of physical meter segments in one SQLite transaction."""
    _require_no_pending_assignment_correction(hass)
    prepared = []
    required = ("meter_id", "direction", "installed_at", "start_reading")
    for record in records:
        if not isinstance(record, dict) or any(record.get(key) in (None, "") for key in required):
            raise ValueError("Unvollständiger Zählerabschnitt")
        if record.get("direction") not in ("consumption", "feed_in"):
            raise ValueError("Ungültiger Messbereich")
        start = Decimal(str(record["start_reading"]))
        if not start.is_finite() or start < 0:
            raise ValueError("Ungültiger Startzählerstand")
        if record.get("end_reading") not in (None, ""):
            end = Decimal(str(record["end_reading"]))
            if not end.is_finite() or end < start:
                raise ValueError("Ungültiger Endzählerstand")
        item = dict(record)
        item.setdefault("physical_meter_number", "")
        item.setdefault("id", str(uuid.uuid4()))
        prepared.append(item)
    if not prepared:
        raise ValueError("Keine Zählerabschnitte übergeben")
    ids = [str(item["id"]) for item in prepared]
    if len(ids) != len(set(ids)):
        raise ValueError("Doppelte IDs innerhalb der Zählerabschnittsgruppe")
    p = database_path(hass)
    data = _read(p)
    existing = {str(item.get("id")) for item in data["physical_meter_periods"]}
    if any(str(item["id"]) in existing for item in prepared):
        raise ValueError("Zählerabschnitt ist bereits vorhanden")
    data["physical_meter_periods"].extend(prepared)
    _write(p, data)
    return prepared


def record_physical_meter_period(hass: HomeAssistant, record: dict) -> dict:
    """Store one historical physical meter segment, never a live reading."""
    return record_physical_meter_periods(hass, [record])[0]

@_serialized_db_write
def record_advance_rate(hass: HomeAssistant, *, meter_id: str, direction: str, effective_from: str, amount: float, contract_id: str) -> dict:
    """Store a monthly amount effective from a calendar month (ISO YYYY-MM)."""
    _require_no_pending_assignment_correction(hass)
    if direction not in ("consumption", "feed_in"): raise ValueError("Ungültiger Abrechnungsbereich")
    month=str(effective_from)[:7]
    if len(month)!=7 or month[4]!="-": raise ValueError("Gültigkeitsbeginn muss YYYY-MM sein")
    date.fromisoformat(month + "-01")
    value = Decimal(str(amount))
    if not value.is_finite() or value < 0:
        raise ValueError("Abschlag muss endlich und nicht negativ sein")
    item={"id":str(uuid.uuid4()),"meter_id":meter_id,"direction":direction,"contract_id":contract_id,"effective_from":month,"amount":float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))}
    p=database_path(hass); data=_read(p)
    data["advance_rates"]=[x for x in data["advance_rates"] if not (x.get("meter_id")==meter_id and x.get("direction")==direction and x.get("contract_id")==contract_id and x.get("effective_from")==month)]+[item]
    _write(p,data); return item

def calculate_scheduled_advances(data: dict, *, meter_id: str, direction: str, start_month: str, end_month: str, contract_id: str | None = None) -> float:
    """Calculate scheduled monthly amounts using the rate valid in each month."""
    from datetime import date
    start=date.fromisoformat(str(start_month)[:7]+"-01"); end=date.fromisoformat(str(end_month)[:7]+"-01")
    if end < start: return 0.0
    rates=sorted((r for r in data.get("advance_rates",[]) if r.get("meter_id")==meter_id and r.get("direction")==direction and (contract_id is None or r.get("contract_id") in (None, "", contract_id))),key=lambda r:r.get("effective_from",""))
    total=0.0; cursor=start
    while cursor<=end:
        key=cursor.strftime("%Y-%m"); valid=[r for r in rates if r.get("effective_from","")<=key]
        if valid: total+=float(valid[-1].get("amount",0))
        cursor=date(cursor.year+1,1,1) if cursor.month==12 else date(cursor.year,cursor.month+1,1)
    return round(total,2)


def get_monthly_advance(data: dict, *, meter_id: str, direction: str, month: str, default: float = 0.0, contract_id: str | None = None) -> float:
    """Return the exact monthly override, falling back to the legacy rate/default."""
    key = str(month)[:7]
    records = [
        x for x in data.get("monthly_advances", [])
        if x.get("meter_id") == meter_id
        and x.get("direction") == direction
        and x.get("month") == key
        and (contract_id is None or x.get("contract_id") in (None, "", contract_id))
        and not x.get("superseded")
    ]
    if records:
        latest = next((r for r in reversed(records) if r.get("contract_id") == contract_id), records[-1]) if contract_id is not None else records[-1]
        amount = float(latest.get("amount", 0))
        # R128's feed-in editor incorrectly prefilled months with zero because
        # it read the default from the meter instead of the contract. If such
        # a legacy zero was saved, use the non-zero contract default until the
        # user explicitly edits that month. New manual records are tagged
        # below, so a deliberately entered zero remains a valid override.
        if (
            direction == "feed_in"
            and amount == 0
            and float(default or 0) > 0
            and latest.get("source") != "manual"
        ):
            return float(default)
        return amount
    rates = [x for x in data.get("advance_rates", []) if x.get("meter_id") == meter_id and x.get("direction") == direction and x.get("effective_from", "") <= key and (contract_id is None or x.get("contract_id") in (None, "", contract_id))]
    return float(sorted(rates, key=lambda x: (x.get("effective_from", ""), contract_id is not None and x.get("contract_id") == contract_id))[-1]["amount"]) if rates else float(default or 0)

def next_distinct_monthly_advance(records: list[dict], *, meter_id: str, direction: str, after_month: str, current_amount: float) -> dict | None:
    """Return the next future amount transition, not repeated monthly rows.

    Manual advance changes are persisted for each month through the billing
    period. Consecutive rows with the currently active amount are not a new
    pending change and must not keep the dialog notice visible.
    """
    current = Decimal(str(current_amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    candidates = sorted(
        (item for item in records
         if item.get("meter_id") == meter_id
         and item.get("direction") == direction
         and item.get("source") == "manual"
         and not item.get("superseded")
         and str(item.get("month", "")) > str(after_month)),
        key=lambda item: str(item.get("month", "")),
    )
    for item in candidates:
        amount = Decimal(str(item.get("amount", 0))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if amount != current:
            return item
    return None


@_serialized_db_write
def record_monthly_advances(hass: HomeAssistant, *, meter_id: str, direction: str, contract_id: str, amounts: dict[str, float]) -> list[dict]:
    """Atomically save changed monthly advances and retain every prior version.

    All input values are validated before the database is modified. Unchanged
    month values are ignored, so submitting an untouched form does not create
    audit records or update the database snapshot.
    """
    from decimal import Decimal, ROUND_HALF_UP
    from datetime import date, datetime, timezone

    if direction not in ("consumption", "feed_in"):
        raise ValueError("Ungültiger Abrechnungsbereich")

    _require_no_pending_assignment_correction(hass)
    validated: dict[str, Decimal] = {}
    for month, amount in amounts.items():
        key = str(month)[:7]
        if len(key) != 7 or key[4] != "-" or not key[:4].isdigit() or not key[5:].isdigit() or not 1 <= int(key[5:]) <= 12:
            raise ValueError("Monat muss YYYY-MM sein")
        date.fromisoformat(key + "-01")
        value = Decimal(str(amount))
        if not value.is_finite() or value < 0:
            raise ValueError("Abschlag darf nicht negativ sein")
        validated[key] = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    data = _read(database_path(hass))
    records = data.setdefault("monthly_advances", [])
    now = datetime.now(timezone.utc).isoformat()
    changed: list[dict] = []

    # Validate first, then update the in-memory snapshot, then commit once.
    for key, value in validated.items():
        existing = next((x for x in reversed(records) if x.get("meter_id") == meter_id and x.get("direction") == direction and x.get("contract_id") == contract_id and x.get("month") == key and not x.get("superseded")), None)
        if existing and Decimal(str(existing.get("amount", 0))) == value:
            continue
        if existing:
            existing["superseded"] = True
            existing["superseded_at"] = now
        item = {
            "id": str(uuid.uuid4()), "meter_id": meter_id,
            "direction": direction, "contract_id": contract_id,
            "month": key, "amount": float(value), "created_at": now,
            "source": "manual",
            "supersedes": existing.get("id") if existing else None,
        }
        records.append(item)
        changed.append(item)

    if changed:
        _write(database_path(hass), data)
    return changed


@_serialized_db_write
def migrate_legacy_zero_feed_in_advances(
    hass: HomeAssistant, *, meter_id: str, contract_id: str, default_gross_amount: float,
) -> dict:
    """Repair R128/R129 feed-in editor zero overrides exactly once per meter/contract.

    Earlier releases could save the empty/default feed-in editor values as manual
    zero overrides even though the contract had a positive payout advance. The user
    confirmed those historical zeros were not intentional. This one-time migration
    replaces only the latest active zero value for each affected month with the
    contract's gross payout amount, retaining every old row in the audit history.

    A persistent migration marker prevents later intentional zero overrides from
    being rewritten on subsequent editor openings.
    """
    from decimal import Decimal, ROUND_HALF_UP
    from datetime import date, datetime, timezone

    default = Decimal(str(default_gross_amount or 0))
    if not default.is_finite() or default <= 0:
        return {"migrated": 0, "already_migrated": False, "skipped": "no_positive_contract_default"}
    default = default.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    data = _read(database_path(hass))
    migration = data.setdefault("migration", {})
    completed = migration.setdefault("r131_feed_in_zero_advance_repairs", [])
    marker = f"{meter_id}:{contract_id}"
    if marker in completed:
        return {"migrated": 0, "already_migrated": True}

    records = data.setdefault("monthly_advances", [])
    active_by_month: dict[str, list[dict]] = {}
    for record in records:
        if (record.get("meter_id") == meter_id
                and record.get("contract_id") == contract_id
                and record.get("direction") == "feed_in"
                and not record.get("superseded")):
            active_by_month.setdefault(str(record.get("month", ""))[:7], []).append(record)

    now = datetime.now(timezone.utc).isoformat()
    migrated = 0
    for month, active in active_by_month.items():
        if not month or not active:
            continue
        latest = active[-1]
        try:
            latest_amount = Decimal(str(latest.get("amount", 0) or 0))
        except Exception:  # malformed legacy data must not be silently rewritten
            continue
        if latest_amount != 0:
            continue
        # Preserve the complete history, including duplicate active legacy rows.
        for record in active:
            record["superseded"] = True
            record["superseded_at"] = now
        replacement = {
            "id": str(uuid.uuid4()),
            "meter_id": meter_id,
            "direction": "feed_in",
            "contract_id": contract_id,
            "month": month,
            "amount": float(default),
            "created_at": now,
            "source": "migration_r131_contract_default",
            "migration_reason": "legacy_feed_in_editor_saved_contract_default_as_zero",
            "supersedes": latest.get("id"),
        }
        records.append(replacement)
        migrated += 1

    completed.append(marker)
    migration["r131_feed_in_zero_advance_repairs"] = completed
    _write(database_path(hass), data)
    return {"migrated": migrated, "already_migrated": False}


def record_monthly_advance(hass: HomeAssistant, *, meter_id: str, direction: str, contract_id: str, month: str, amount: float) -> dict | None:
    """Save one month using the same atomic validation and audit semantics."""
    changed = record_monthly_advances(
        hass, meter_id=meter_id, direction=direction, contract_id=contract_id,
        amounts={month: amount},
    )
    if changed:
        return changed[0]
    return get_monthly_advance_record(
        load_data(hass), meter_id=meter_id, direction=direction, month=month, contract_id=contract_id,
    )


def get_monthly_advance_record(data: dict, *, meter_id: str, direction: str, month: str, contract_id: str | None = None) -> dict | None:
    """Return the active audit record for one meter, direction and month."""
    key = str(month)[:7]
    return next((x for x in reversed(data.get("monthly_advances", []))
                 if x.get("meter_id") == meter_id and x.get("direction") == direction
                 and x.get("month") == key and not x.get("superseded")
                 and (contract_id is None or x.get("contract_id") == contract_id)), None)



def settlement_number(archive: dict, sequence: int) -> str:
    """Build the stable display identifier; the UUID remains the primary key."""
    kind = {"annual":"JA", "historical":"HA"}.get(archive.get("settlement_type"), "ZA")
    directions = {d for values in archive.get("meter_directions_snapshot", {}).values() for d in values}
    if not directions:
        directions = {line.get("direction") for line in (archive.get("result_snapshot") or {}).get("lines", [])}
    if not directions:
        contract = archive.get("contract_snapshot") or {}
        directions = {contract.get("primary_billing_type") or contract.get("contract_type") or "consumption"}
    direction = "VE" if {"consumption", "feed_in"} <= directions else "E" if "feed_in" in directions else "V"
    day = str(archive.get("created_at") or archive.get("period_end") or "")[:10]
    try:
        stamp = date.fromisoformat(day).strftime("%Y%m%d")
    except ValueError:
        stamp = "00000000"  # unknown legacy creation date, never invent a date
    return f"{kind}-{direction}-{stamp}-{sequence:04d}"

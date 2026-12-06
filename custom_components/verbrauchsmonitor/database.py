"""Local SQLite persistence for historical billing data.

Live Home Assistant sensor states are deliberately never written here. The
integration stores its validated domain payload in a transactional SQLite
snapshot. JSON remains the portable import/export format.
"""
from __future__ import annotations

import copy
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

SCHEMA_VERSION = 4
SQLITE_SCHEMA_VERSION = 2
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
    return Path(hass.config.path("verbrauchsmonitor-backup.db"))


def _legacy_json_path(hass: HomeAssistant) -> Path:
    """Return the former JSON store path used by releases before SQLite."""
    return Path(hass.config.path(".storage", "verbrauchsmonitor_data.json"))


def _normalize(data: dict) -> dict:
    """Upgrade and validate the domain payload independently of SQLite schema."""
    if not isinstance(data, dict):
        raise ValueError("Ungültige Datenbank")
    version = data.get("schema_version", 1)
    if version == 1:
        data = {**_EMPTY, **data, "schema_version": SCHEMA_VERSION}
        data.setdefault("physical_meter_periods", [])
        data.setdefault("advance_rates", [])
        data.setdefault("monthly_advances", [])
        data.setdefault("settlements", [])
        data.setdefault("migration", {"legacy_bookings_imported": False})
    elif version == 2:
        data = {**_EMPTY, **data, "schema_version": SCHEMA_VERSION}
        data.setdefault("monthly_advances", [])
        data.setdefault("settlements", [])
    elif version == 3:
        data = {**_EMPTY, **data, "schema_version": SCHEMA_VERSION}
        data.setdefault("settlements", [])
    elif version != SCHEMA_VERSION:
        raise ValueError("Unbekannte oder ungültige Datenbankversion")
    for key in ("contracts", "meters", "bookings", "physical_meter_periods", "advance_rates", "monthly_advances", "settlements"):
        if not isinstance(data.get(key), list):
            raise ValueError(f"Ungültiger Datenbankbereich: {key}")
    data.setdefault("migration", {"legacy_bookings_imported": False})
    if "reader_profiles" in data:
        _validate_reader_profiles(data["reader_profiles"])
    if "runtime_store" in data and (not isinstance(data["runtime_store"], dict) or any(not isinstance(key, str) or not key.startswith("verbrauchsmonitor_") for key in data["runtime_store"])):
        raise ValueError("Invalid runtime store export")
    _assign_settlement_numbers(data)
    return data


def _assign_settlement_numbers(data):
    """Assign missing archive identifiers without changing frozen financial inputs."""
    records = data["settlements"]
    sequence = max(0, int(data.get("settlement_sequence", 0)))
    seen = set()
    for record in records:
        number = record.get("settlement_number")
        if number:
            match = re.fullmatch(r"(?:JA|ZA)-(?:V|E|VE)-[0-9]{8}-([0-9]{4,})", str(number))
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


def _connect(path: Path) -> sqlite3.Connection:
    """Open a configured SQLite connection and ensure the minimal schema exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    database_existed = path.is_file()
    connection = sqlite3.connect(path, timeout=30)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = FULL")
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version == SQLITE_SCHEMA_VERSION:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if {"vm_runtime_store", "vm_reader_profiles", "vm_state"} <= tables:
                existing = dict(connection.execute("SELECT profile_id,version FROM vm_reader_profiles"))
                if all(existing.get(profile["id"], 0) >= profile["version"] for profile in _builtin_reader_profiles()):
                    return connection
        connection.execute(
            "CREATE TABLE IF NOT EXISTS vm_state ("
            "id INTEGER PRIMARY KEY CHECK (id = 1), "
            "payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version > SQLITE_SCHEMA_VERSION:
            connection.close()
            raise ValueError("SQLite-Datenbank wurde mit einer neueren Integration-Version erstellt")
        if current_version < 2 and database_existed:
            # Preserve the exact pre-migration database before changing even its
            # schema-version marker. This backup is never replaced automatically.
            migration_backup = path.with_name("verbrauchsmonitor-pre-r169-backup.db")
            if not migration_backup.exists():
                _create_backup(path, migration_backup)
        if current_version < 1:
            # R115: the original transactional snapshot is the compatibility
            # source. It is intentionally retained during the staged migration.
            connection.execute("PRAGMA user_version = 1")
            current_version = 1
        if current_version < 2:
            # R169: introduce separated domain tables. Every table keeps the
            # complete original record as JSON while exposing stable relationship
            # columns for integrity checks and future indexed queries. The legacy
            # snapshot remains available for rollback and portable export.
            connection.executescript("""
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
            """)
            # Backfill atomically from the pre-existing snapshot. Re-running this
            # migration is safe because the tables are rebuilt from that snapshot.
            row = connection.execute("SELECT payload FROM vm_state WHERE id = 1").fetchone()
            if row:
                try:
                    legacy_payload = json.loads(row[0])
                except (TypeError, json.JSONDecodeError) as err:
                    connection.close()
                    raise ValueError("SQLite-Migration abgebrochen: bestehender Datenbestand ist ungültig") from err
                _sync_domain_tables(connection, legacy_payload)
            connection.execute("PRAGMA user_version = 2")
        # R0236: additive, rollback-compatible profile catalog in the same DB.
        # Never reset the catalog during ordinary financial snapshot writes.
        _ensure_reader_profiles(connection)
        # Additive table; older releases can still read the financial schema.
        connection.execute("CREATE TABLE IF NOT EXISTS vm_runtime_store (store_key TEXT PRIMARY KEY, payload TEXT NOT NULL)")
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
    connection.commit()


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
        if only_missing:
            connection.execute("INSERT OR IGNORE INTO vm_runtime_store(store_key,payload) VALUES(?,?)", (key, encoded))
        else:
            connection.execute("INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?) ON CONFLICT(store_key) DO UPDATE SET payload=excluded.payload WHERE payload<>excluded.payload", (key, encoded))
        return json.loads(connection.execute("SELECT payload FROM vm_runtime_store WHERE store_key=?", (key,)).fetchone()[0])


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
            expected_contracts = {(str(c["id"]), str(e.entry_id), encoded(c))
                for e in entries for c in e.options.get("contracts", []) if c.get("id") is not None}
            known = {row[0] for row in expected_contracts}
            expected_meters = {(str(m["id"]), str(e.entry_id), str(m.get("contract_id")) if str(m.get("contract_id")) in known else None, encoded(m))
                for e in entries for m in e.options.get("meters", []) if m.get("id") is not None}
            existing_contracts = set(connection.execute("SELECT record_id,entry_id,payload FROM vm_contracts"))
            existing_meters = set(connection.execute("SELECT record_id,entry_id,contract_id,payload FROM vm_meters"))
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
            if has_configured_periods:
                # Config-entry options are the transactionally committed
                # source for exchange segments. Merge by stable ID with
                # existing ledger history, then project them to SQLite.
                merged_periods = {
                    str(item.get("id")): item
                    for item in [*snapshot.get("physical_meter_periods", []), *(json.loads(row[0]) for row in connection.execute("SELECT payload FROM vm_physical_meter_periods"))]
                    if isinstance(item, dict) and item.get("id")
                }
                for item in configured_periods:
                    merged_periods[str(item.get("id") or uuid.uuid4())] = item
                snapshot["physical_meter_periods"] = list(merged_periods.values())
            _sync_domain_tables(connection, snapshot)


def _read(path: Path, *, persist_migration=False) -> dict:
    """Read the current snapshot, or return an empty validated structure."""
    if not path.exists():
        return copy.deepcopy(_EMPTY)
    with closing(_connect(path)) as connection:
        with connection:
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
    needs_number_migration = any(not item.get("settlement_number") for item in data.get("settlements", []))
    normalized = _normalize(data)
    if persist_migration and needs_number_migration:
        migration_backup = path.with_name("verbrauchsmonitor-pre-r234-backup.db")
        if not migration_backup.exists():
            _create_backup(path, migration_backup)
        _write(path, normalized)
    return normalized


def _create_backup(source: Path, target: Path) -> None:
    """Create a transactionally consistent replacement of the backup database."""
    if not source.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(source, timeout=30)) as source_connection:
            with closing(sqlite3.connect(temporary, timeout=30)) as target_connection:
                source_connection.backup(target_connection)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _write(path: Path, data: dict, *, update_backup: bool = True) -> None:
    """Persist one complete validated snapshot in a SQLite transaction."""
    with _DB_WRITE_LOCK:
        normalized = _normalize(dict(data))
        reader_profiles = normalized.pop("reader_profiles", None)
        runtime_store = normalized.pop("runtime_store", None)
        payload = json.dumps(normalized, ensure_ascii=False, sort_keys=True, default=_json_default)
        with closing(_connect(path)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO vm_state (id, payload, updated_at) VALUES (1, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                    (payload, datetime.now(timezone.utc).isoformat()),
                )
                _sync_domain_tables(connection, normalized)
                if reader_profiles is not None:
                    _store_reader_profiles(connection, reader_profiles)
                if runtime_store is not None:
                    connection.execute("DELETE FROM vm_runtime_store")
                    connection.executemany("INSERT INTO vm_runtime_store(store_key,payload) VALUES(?,?)", [(key,json.dumps(value,ensure_ascii=False,sort_keys=True,default=_json_default,allow_nan=False)) for key,value in runtime_store.items()])
        if update_backup:
            _create_backup(path, path.with_name("verbrauchsmonitor-backup.db"))


@_serialized_db_write
def load_data(hass: HomeAssistant) -> dict:
    """Migrate legacy JSON safely; remove only a verified identical source."""
    path = database_path(hass)
    legacy = _legacy_json_path(hass)
    if not path.exists():
        if legacy.is_file():
            try:
                legacy_data = _normalize(json.loads(legacy.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError, ValueError) as err:
                raise ValueError(f"Alte JSON-Datenbank konnte nicht übernommen werden: {err}") from err
            _write(path, legacy_data)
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

    for old in bookings or []:
        original_id = str(old.get("id") or uuid.uuid4())
        legacy_id = f"legacy-{entry_id}-{original_id}"
        existing = known.get(legacy_id)
        # Re-read the original config-entry payload on every setup. This
        # restores direction metadata that older migration code may have
        # cleared, while preserving any user edits already made in the ledger.
        item = dict(old) if existing is None else {**dict(old), **existing}
        direction = (
            old.get("direction")
            if old.get("direction") in ("consumption", "feed_in")
            else (existing or {}).get("direction")
        )
        meter_id = old.get("meter_id") or (existing or {}).get("meter_id")
        meter = next((m for m in configured_meters if meter_id and str(m.get("id")) == str(meter_id)), None)
        if meter is None and direction:
            candidates = [
                m for m in configured_meters
                if (m.get("consumption_entity") if direction == "consumption" else m.get("feed_in_entity"))
            ]
            if len(candidates) == 1:
                meter = candidates[0]
                meter_id = meter.get("id")
        if meter and direction:
            contract_id = meter.get("contract_id")
            status = "assigned"
        else:
            meter_id = None
            contract_id = None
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
        data["bookings"] = [record for record in data["bookings"] if record.get("id") != legacy_id]
        data["bookings"].append(item)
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


def exchange_state(options):
    """Return the exact two option domains modified by an exchange."""
    return {key: copy.deepcopy(options.get(key, [])) for key in _EXCHANGE_KEYS}


def _exchange_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_json_default, allow_nan=False)


@_serialized_db_write
def prepare_exchange_intent(hass, entry_id, exchange_id, before, after):
    """Durably record a confirmed exchange before changing HA options."""
    path = database_path(hass)
    if not path.exists() or _legacy_json_path(hass).is_file():
        load_data(hass)
    before, after = exchange_state(before), exchange_state(after)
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
    for key in _EXCHANGE_KEYS:
        wanted = _exchange_changes(intent, key)[phase]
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
        # Later edits and later exchanges preserve the original event ID.
        # Explicit deletion of all affected meters is also authoritative.
        before, after = _exchange_changes(intent, "meters")
        current = {str(item["id"]): item for item in options.get("meters", []) if item.get("id")}
        if (any(change.get("exchange_id") == intent["id"]
                for item in current.values() for change in item.get("meter_changes", []))
                or any(correction.get("id") == intent["id"]
                       for item in current.values() for correction in item.get("reading_corrections", []))):
            return "skip"
        if not (set(before) | set(after)) & current.keys():
            return "skip"
    raise ValueError("Meter exchange conflicts with current configuration")


def apply_exchange_intent(options, intent):
    """Apply the durable after-image to matching affected records only."""
    if exchange_recovery_action(options, intent) != "replay":
        raise ValueError("Exchange pre-image does not match")
    result = dict(options)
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
    sync_config_entries(hass, entries)
    with closing(_connect(database_path(hass))) as connection, connection:
        meters = dict(connection.execute("SELECT record_id,payload FROM vm_meters WHERE entry_id=?", (str(entry_id),)))
        expected = {str(item["id"]): _exchange_json(item) for item in entry.options.get("meters", []) if item.get("id")}
        if meters != expected:
            raise ValueError("Exchange meter projection differs from committed configuration")
        periods = dict(connection.execute("SELECT record_id,payload FROM vm_physical_meter_periods"))
        if any(periods.get(str(item["id"])) != _exchange_json(item) for item in entry.options.get("physical_meter_periods", []) if item.get("id")):
            raise ValueError("Exchange segment projection differs from committed configuration")
        connection.execute("UPDATE vm_exchange_journal SET status='projected' WHERE exchange_id=? AND entry_id=?", (exchange_id, str(entry_id)))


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


@_serialized_db_write
def save_data(hass: HomeAssistant, data: dict) -> dict:
    """Persist a validated database payload atomically."""
    normalized=_validate_import(dict(data)); _write(database_path(hass), normalized); return normalized

@_serialized_db_write
def add_booking(hass: HomeAssistant, booking: dict) -> dict:
    """Persist a validated booking in the local database."""
    p=database_path(hass); data=_read(p); item=dict(booking)
    item.setdefault("id", str(uuid.uuid4())); item["status"]="assigned"
    if not item.get("meter_id") or item.get("direction") not in ("consumption", "feed_in"):
        raise ValueError("Zähler und Abrechnungsbereich müssen zugeordnet sein")
    data["bookings"]=[b for b in data["bookings"] if b.get("id") != item["id"]]+[item]
    _write(p,data); return item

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
def create_settlement(hass: HomeAssistant, settlement: dict, expected_options=None) -> dict:
    """Persist an immutable settlement source snapshot with a unique ID."""
    data = load_data(hass)
    item = copy.deepcopy(settlement)
    item.setdefault("id", str(uuid.uuid4()))
    item.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    item.setdefault("status", "snapshot")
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
        if expected_options is None:
            raise ValueError("assignment_changed")
        fresh = settlement_sources(item["contract_snapshot"], expected_options, data, "annual", *period)
        if any(item.get(key) != value for key, value in fresh.items()):
            raise ValueError("assignment_changed")
    if item.get("status") == "finalized":
        # A retry of the same confirmed inputs returns the original archive.
        def content(record):
            return {key: value for key, value in record.items() if key not in {"id", "created_at", "settlement_number"}}

        pending = content(item)
        existing = next((old for old in data["settlements"] if content(old) == pending), None)
        if existing is not None:
            return copy.deepcopy(existing)
    item.pop("settlement_number", None)
    data["settlements"].append(item)
    _assign_settlement_numbers(data)
    _write(database_path(hass), data)
    return copy.deepcopy(item)


@_serialized_db_write
def delete_settlements(hass: HomeAssistant, settlement_ids: list[str]) -> int:
    """Delete only explicitly selected settlement snapshots."""
    selected = {str(value) for value in settlement_ids}
    if not selected:
        raise ValueError("Keine Abrechnung ausgewählt")
    data = load_data(hass)
    before = len(data["settlements"])
    data["settlements"] = [item for item in data["settlements"] if str(item.get("id")) not in selected]
    removed = before - len(data["settlements"])
    if removed != len(selected):
        raise ValueError("Mindestens eine ausgewählte Abrechnung wurde nicht gefunden")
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
    try:
        data=load_data(hass)
        with closing(_connect(p)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            reader_profiles = len(_read_reader_profiles(connection))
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
          "schema_version":SCHEMA_VERSION, "reader_profiles":reader_profiles,
          "contracts":configured_contracts if config_entries is not None else len(data['contracts']),
          "meters":configured_meters if config_entries is not None else len(data['meters']),
          "meter_readings":configured_readings if config_entries is not None else 0,
          "bookings":len(data['bookings']), "unresolved_bookings":sum(1 for b in data['bookings'] if b.get('status')=='unresolved'),
          "physical_meter_periods":len(data['physical_meter_periods']), "advance_rates":len(data['advance_rates']), "monthly_advances":len(data['monthly_advances']),
          "last_modified":datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat() if p.exists() else None}
    except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError) as err: return {"status":"error", "message":str(err)}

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
    directory = database_path(hass).parent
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
    result = optimize(hass)
    if result.get("status") != "ok":
        raise ValueError("Database optimization or integrity check failed")
    source = database_path(hass)
    # Include occupied paths even when they are not valid backup files.
    numbers = [int(m.group(1)) for path in source.parent.iterdir()
               if (m := _MANUAL_BACKUP.fullmatch(path.name))]
    number = max(numbers, default=0) + 1
    fd, filename = tempfile.mkstemp(prefix=".verbrauchsmonitor-backup-", suffix=".tmp", dir=source.parent)
    os.close(fd)
    temporary = Path(filename)
    try:
        with closing(sqlite3.connect(source, timeout=30)) as origin, closing(sqlite3.connect(temporary, timeout=30)) as target:
            origin.backup(target)
            if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("Backup integrity check failed")
        while True:
            destination = source.with_name(f"verbrauchsmonitor-backup-{number:03d}.db")
            try:
                # Atomic no-overwrite publication, on the same filesystem.
                os.link(temporary, destination)
                break
            except FileExistsError:
                number += 1
        return {"path": str(destination), "name": destination.name, "size_bytes": destination.stat().st_size}
    finally:
        temporary.unlink(missing_ok=True)


@_serialized_db_write
def delete_manual_backup(hass, name):
    """Delete only a selected, existing numbered manual backup, never the active DB."""
    if not isinstance(name, str) or name not in list_manual_backups(hass):
        raise ValueError("Invalid or missing manual backup")
    path = database_path(hass).parent / name
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid manual backup")
    path.unlink()
    return name


def export_directory(hass: HomeAssistant) -> Path:
    """Return the private export directory outside Home Assistant's public www tree."""
    return Path(hass.config.path("verbrauchsmonitor", "export"))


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
    data = load_data(hass)
    data["reader_profiles"] = load_reader_profiles(hass)
    data["runtime_store"] = _runtime_store_export(hass)
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, default=_json_default) + "\n"


def export_database(hass: HomeAssistant) -> str:
    """Explicit file export for the existing manual import workflow."""
    payload = export_database_payload(hass)
    export_dir = export_directory(hass)
    export_dir.mkdir(parents=True, exist_ok=True)
    target = export_dir / "verbrauchsmonitor-datenbank.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(target)
    return target.name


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
def import_database(hass: HomeAssistant, source: str) -> dict:
    """Validate and persist a JSON import from the private export directory."""
    _require_no_pending_exchange(hass)
    base = export_directory(hass).resolve()
    candidate = (base / str(source)).resolve()
    if candidate.parent != base or not candidate.is_file():
        raise ValueError("Importdatei nicht gefunden oder nicht zulässig")
    raw = json.loads(candidate.read_text(encoding="utf-8"))
    p=database_path(hass); p.parent.mkdir(parents=True,exist_ok=True)
    current = _read(p)
    if isinstance(raw, dict):
        raw["settlement_sequence"] = max(int(raw.get("settlement_sequence", 0)), current.get("settlement_sequence", 0))
        old_numbers = {str(item.get("id")): item.get("settlement_number") for item in current["settlements"]}
        if isinstance(raw.get("settlements"), list):
            for item in raw["settlements"]:
                if isinstance(item, dict) and not item.get("settlement_number") and old_numbers.get(str(item.get("id"))):
                    item["settlement_number"] = old_numbers[str(item["id"])]
    data = _validate_import(raw)
    if p.exists():
        _create_backup(p, backup_path(hass))
    _write(p,data,update_backup=False)
    return status(hass)
def _validate_import(data):
    """Validate and normalize a portable JSON import payload."""
    return _normalize(data)

@_serialized_db_write
def reset_database(hass: HomeAssistant) -> dict:
    """Reset the integration database using the requested reset scope."""
    _require_no_pending_exchange(hass)
    path=database_path(hass)
    if path.exists():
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
    prepared = []
    required = ("meter_id", "direction", "physical_meter_number", "installed_at", "start_reading")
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
            if not end.is_finite() or end < 0:
                raise ValueError("Ungültiger Endzählerstand")
        item = dict(record)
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
    if direction not in ("consumption", "feed_in"): raise ValueError("Ungültiger Abrechnungsbereich")
    month=str(effective_from)[:7]
    if len(month)!=7 or month[4]!="-": raise ValueError("Gültigkeitsbeginn muss YYYY-MM sein")
    value=float(amount)
    if value < 0: raise ValueError("Abschlag darf nicht negativ sein")
    item={"id":str(uuid.uuid4()),"meter_id":meter_id,"direction":direction,"contract_id":contract_id,"effective_from":month,"amount":round(value,2)}
    p=database_path(hass); data=_read(p)
    data["advance_rates"]=[x for x in data["advance_rates"] if not (x.get("meter_id")==meter_id and x.get("direction")==direction and x.get("effective_from")==month)]+[item]
    _write(p,data); return item

def calculate_scheduled_advances(data: dict, *, meter_id: str, direction: str, start_month: str, end_month: str) -> float:
    """Calculate scheduled monthly amounts using the rate valid in each month."""
    from datetime import date
    start=date.fromisoformat(str(start_month)[:7]+"-01"); end=date.fromisoformat(str(end_month)[:7]+"-01")
    if end < start: return 0.0
    rates=sorted((r for r in data.get("advance_rates",[]) if r.get("meter_id")==meter_id and r.get("direction")==direction),key=lambda r:r.get("effective_from",""))
    total=0.0; cursor=start
    while cursor<=end:
        key=cursor.strftime("%Y-%m"); valid=[r for r in rates if r.get("effective_from","")<=key]
        if valid: total+=float(valid[-1].get("amount",0))
        cursor=date(cursor.year+1,1,1) if cursor.month==12 else date(cursor.year,cursor.month+1,1)
    return round(total,2)


def get_monthly_advance(data: dict, *, meter_id: str, direction: str, month: str, default: float = 0.0) -> float:
    """Return the exact monthly override, falling back to the legacy rate/default."""
    key = str(month)[:7]
    records = [
        x for x in data.get("monthly_advances", [])
        if x.get("meter_id") == meter_id
        and x.get("direction") == direction
        and x.get("month") == key
        and not x.get("superseded")
    ]
    if records:
        latest = records[-1]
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
    rates = [x for x in data.get("advance_rates", []) if x.get("meter_id") == meter_id and x.get("direction") == direction and x.get("effective_from", "") <= key]
    return float(sorted(rates, key=lambda x: x.get("effective_from", ""))[-1]["amount"]) if rates else float(default or 0)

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

    validated: dict[str, Decimal] = {}
    for month, amount in amounts.items():
        key = str(month)[:7]
        if len(key) != 7 or key[4] != "-" or not key[:4].isdigit() or not key[5:].isdigit() or not 1 <= int(key[5:]) <= 12:
            raise ValueError("Monat muss YYYY-MM sein")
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
        existing = next((x for x in reversed(records) if x.get("meter_id") == meter_id and x.get("direction") == direction and x.get("month") == key and not x.get("superseded")), None)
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
        load_data(hass), meter_id=meter_id, direction=direction, month=month,
    )


def get_monthly_advance_record(data: dict, *, meter_id: str, direction: str, month: str) -> dict | None:
    """Return the active audit record for one meter, direction and month."""
    key = str(month)[:7]
    return next((x for x in reversed(data.get("monthly_advances", []))
                 if x.get("meter_id") == meter_id and x.get("direction") == direction
                 and x.get("month") == key and not x.get("superseded")), None)



def settlement_number(archive: dict, sequence: int) -> str:
    """Build the stable display identifier; the UUID remains the primary key."""
    kind = "JA" if archive.get("settlement_type") == "annual" else "ZA"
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

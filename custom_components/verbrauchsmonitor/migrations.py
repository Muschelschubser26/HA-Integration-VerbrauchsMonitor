"""Version-based migrations, independent of published integration revisions."""

import sqlite3


def migration_path(current, target, steps):
    """Resolve all required transitions before writing; reject gaps and downgrades."""
    if type(current) is not int or type(target) is not int or not 0 <= current <= target:
        raise ValueError(f"Unsupported schema version: {current!r} (target {target!r})")
    path = []
    for version in range(current, target):
        step = steps.get(version)
        if not callable(step):
            raise ValueError(f"Missing migration from schema {version} to {version + 1}")
        path.append((version + 1, step))
    return path


def migrate_payload(data, target, steps):
    """Apply domain payload transitions to a private copy, retaining unknown keys."""
    from copy import deepcopy
    current = data.get("schema_version", 1)
    path = migration_path(current, target, steps)
    result = deepcopy(data)
    for version, step in path:
        step(result)
        result["schema_version"] = version
    return result


def migrate_sqlite(connection, target, steps):
    """Apply the complete path in the caller's transaction; steps must not commit."""
    if not connection.in_transaction:
        raise RuntimeError("SQLite migrations require an active transaction")
    current = connection.execute("PRAGMA user_version").fetchone()[0]
    path = migration_path(current, target, steps)

    def authorize(action, arg1, arg2, database, source):
        # Reject commits *before* they can escape the outer transaction.
        # executescript() implicitly commits on legacy sqlite3 connections.
        if action in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_PRAGMA and arg1.lower() == "user_version" and arg2 is not None:
            return sqlite3.SQLITE_DENY
        if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    for version, step in path:
        # This connection is owned by the integration; there is no other
        # authorizer to preserve. Remove the guard before the caller rolls back.
        connection.set_authorizer(authorize)
        try:
            step(connection)
            if not connection.in_transaction:
                raise RuntimeError("Migration committed outside its transaction")
        finally:
            connection.set_authorizer(None)
        connection.execute(f"PRAGMA user_version = {version}")

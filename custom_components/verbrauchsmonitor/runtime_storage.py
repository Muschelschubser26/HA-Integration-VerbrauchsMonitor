"""SQLite-backed period, reset and forecast state with one-time HA Store migration.

Legacy files are removed only after verified migration. Conflicts are retained.
"""
from functools import partial
from pathlib import Path


def _load_snapshot(hass, key, path):
    """Return the SQL value and legacy-file existence in one executor job."""
    from .database import runtime_store_get
    present, payload = runtime_store_get(hass, key)
    return present, payload, path.is_file()


class Store:
    """Subset of HA Store used by this integration; all database I/O is off-loop."""

    def __init__(self, hass, version, key):
        if version != 1 or not key.startswith("verbrauchsmonitor_"):
            raise ValueError("Unsupported runtime store")
        self.hass = hass
        self.key = key
        self.version = version

    async def async_load(self):
        from .database import runtime_store_put
        path = Path(self.hass.config.path(".storage", self.key))
        present, payload, legacy_exists = await self.hass.async_add_executor_job(_load_snapshot, self.hass, self.key, path)
        if present and not legacy_exists:
            return payload
        # HA owns decoding/version validation of its old Store format.
        from homeassistant.helpers.storage import Store as LegacyStore
        old = LegacyStore(self.hass, self.version, self.key)
        legacy = await old.async_load()
        if not present:
            payload = await self.hass.async_add_executor_job(partial(runtime_store_put, self.hass, self.key, legacy, only_missing=True))
        if legacy is not None and payload == legacy and await self.hass.async_add_executor_job(path.is_file):
            from .database import verify_runtime_migration
            if await self.hass.async_add_executor_job(verify_runtime_migration, self.hass, self.key, legacy):
                await old.async_remove()
        return payload

    async def async_save(self, payload):
        from .database import runtime_store_put
        await self.hass.async_add_executor_job(runtime_store_put, self.hass, self.key, payload)

    async def async_remove(self):
        await self.async_save(None)

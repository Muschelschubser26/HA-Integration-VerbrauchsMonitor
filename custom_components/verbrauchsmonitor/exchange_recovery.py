"""Coordinate confirmed physical exchanges with Home Assistant's options store.

SQLite holds the durable intent; HA still owns config-entry persistence.
Serializing recovery with confirmation prevents replay during an active commit.
"""
from asyncio import Lock
from copy import deepcopy
from types import SimpleNamespace

from .backup_gate import async_database_job
from .const import DOMAIN


def exchange_lock(hass, entry_id):
    """Return the event-loop-owned lock, including across platform reloads."""
    return hass.data.setdefault(f"{DOMAIN}_exchange_locks", {}).setdefault(str(entry_id), Lock())


def snapshot_entries(hass):
    """Capture stable option payloads on the HA event loop for SQLite workers."""
    return [SimpleNamespace(entry_id=entry.entry_id, options=deepcopy(dict(entry.options)))
            for entry in hass.config_entries.async_entries(DOMAIN)]


async def async_recover_exchanges(hass, entry):
    """Replay confirmed exchanges before entities or registry changes are loaded.

    A prepared intent is never silently discarded on restart. Conflicting
    changes raise an error so inconsistent readings cannot be collected.
    """
    from .database import (exchange_intents, exchange_recovery_action,
                           apply_exchange_intent, finish_exchange_intent,
                           purged_contract_ids, purge_recovery_options, ensure_upgrade_ready)
    async with exchange_lock(hass, entry.entry_id):
        await async_database_job(hass, ensure_upgrade_ready, hass)
        ids = await async_database_job(hass, purged_contract_ids, hass, entry.entry_id)
        if ids:
            recovered = purge_recovery_options(entry.options, ids)
            if recovered != dict(entry.options):
                hass.config_entries.async_update_entry(entry, options=recovered)
        intents = await async_database_job(hass, exchange_intents, hass, entry.entry_id)
        for intent in intents:
            action = exchange_recovery_action(entry.options, intent)
            if action == "skip":
                continue
            if action == "replay":
                hass.config_entries.async_update_entry(entry, options=apply_exchange_intent(entry.options, intent))
            await async_database_job(hass, finish_exchange_intent, hass, entry.entry_id,
                                              intent["id"], snapshot_entries(hass))

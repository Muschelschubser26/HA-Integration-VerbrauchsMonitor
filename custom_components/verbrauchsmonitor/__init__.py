"""VerbrauchsMonitor integration."""
from __future__ import annotations
import json
import logging
from time import monotonic
import voluptuous as vol
from calendar import monthrange
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .backup_gate import async_database_job
from .const import DOMAIN, PLATFORMS, CONFIG_ENTRY_VERSION, CONFIG_ENTRY_MINOR_VERSION
from .frontend import async_register_card
from .database import status as db_status, optimize as db_optimize, export_database, import_database, remove_legacy_public_export
from .registry_cleanup import expected_sensor_unique_ids, expected_entity_ids
from .api import DatabaseExportView, SettlementPdfView, BillingPeriodPreviewView
from .service_security import async_register_admin_service
from .startup import StartupQueue

_LOGGER = logging.getLogger(__name__)

# Configuration is exclusively managed through Home Assistant config entries.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up integration-wide resources."""
    # The maintenance timer also runs without an active config entry. It must
    # not replay or report on the new directory before legacy files are moved.
    from .database import prepare_runtime_paths
    try:
        await async_database_job(hass, prepare_runtime_paths, hass)
    except (OSError, ValueError):
        _LOGGER.exception("VerbrauchsMonitor: Migration der Laufzeitdateien fehlgeschlagen; Originale bleiben erhalten")
        return False
    await async_register_card(hass)
    try:
        await async_database_job(hass, remove_legacy_public_export, hass)
    except OSError:
        _LOGGER.exception("VerbrauchsMonitor: Alter öffentlicher Datenbankexport konnte nicht entfernt werden")
    hass.http.register_view(DatabaseExportView())
    hass.http.register_view(SettlementPdfView())
    hass.http.register_view(BillingPeriodPreviewView())

    async def handle_status(call):
        """Return the current local database status through the registered integration service."""
        entries = [entry for entry in hass.config_entries.async_entries(DOMAIN)]
        return await async_database_job(hass, db_status, hass, entries)
    async def handle_optimize(call):
        """Run the local database optimization operation in the executor."""
        return await async_database_job(hass, db_optimize, hass)
    async def handle_export(call):
        """Export the integration database to the requested service response."""
        filename = await async_database_job(hass, export_database, hass)
        return {"filename": filename, "download_url": "/api/verbrauchsmonitor/database/export"}
    async def handle_import(call: ServiceCall):
        """Validate and import a supplied database payload."""
        try:
            from copy import deepcopy
            options = [deepcopy(dict(entry.options)) for entry in hass.config_entries.async_entries(DOMAIN)]
            result=await async_database_job(hass, import_database, hass, call.data["filename"], options)
        except (OSError, ValueError, json.JSONDecodeError) as err:
            raise HomeAssistantError(f"Datenbankimport fehlgeschlagen: {err}") from err
        return result
    # All data-management operations are administrator-only. These services
    # expose or modify contracts, meter readings, payments and database files.
    async_register_admin_service(hass, DOMAIN, "database_status", handle_status, supports_response=SupportsResponse.ONLY)
    async_register_admin_service(hass, DOMAIN, "database_optimize", handle_optimize, supports_response=SupportsResponse.OPTIONAL)
    async_register_admin_service(hass, DOMAIN, "database_export", handle_export, supports_response=SupportsResponse.ONLY)
    async_register_admin_service(
        hass, DOMAIN, "database_import", handle_import,
        schema=vol.Schema({vol.Required("filename"): vol.All(str, vol.Length(min=1, max=128))}),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def handle_set_baseline(call: ServiceCall):
        """Update a meter's previous-period closing reading and reload entities."""
        entry_id = call.data["entry_id"]
        meter_id = call.data["meter_id"]
        direction = call.data["direction"]
        if direction not in ("consumption", "feed_in"):
            raise HomeAssistantError("Ungültige Abrechnungsrichtung")
        from decimal import Decimal
        value = Decimal(str(call.data["value"]))
        if not value.is_finite() or value < 0 or max(0, -value.as_tuple().exponent) > 6:
            raise HomeAssistantError("Zählerstände müssen gültig sein und dürfen höchstens sechs Nachkommastellen haben")
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise HomeAssistantError("VerbrauchsMonitor-Konfiguration nicht gefunden")
        key = "previous_consumption_reading" if direction == "consumption" else "previous_feed_in_reading"
        meters = [dict(m) for m in entry.options.get("meters", [])]
        target = next((m for m in meters if m.get("id") == meter_id), None)
        if target is None:
            raise HomeAssistantError("Zähler nicht gefunden")
        if direction == "feed_in" and not target.get("feed_in_entity"):
            raise HomeAssistantError("Für diesen Zähler ist keine Einspeisung konfiguriert")
        from .measurement_validation import latest_explicit_exchange
        if latest_explicit_exchange(target.get("meter_changes", []), direction):
            raise HomeAssistantError("Nach Zählertausch bitte die Zählerstandskorrektur verwenden / Use the meter reading correction after exchange")
        from homeassistant.util import dt as dt_util
        old_value = target.get(key, "0")
        source_key = "feed_in_baseline_source" if direction == "feed_in" else "consumption_baseline_source"
        date_key = "feed_in_baseline_updated_at" if direction == "feed_in" else "consumption_baseline_updated_at"
        history_key = "feed_in_baseline_history" if direction == "feed_in" else "consumption_baseline_history"
        previous_source = target.get(source_key, "manual")
        history = list(target.get(history_key, []))
        if str(old_value) != str(value):
            history.append({"value": str(old_value), "source": previous_source, "date": target.get(date_key)})
        target[key] = str(value)
        target[source_key] = "corrected" if previous_source == "routine" else "manual"
        target[date_key] = dt_util.now().date().isoformat()
        target[history_key] = history
        from .settlement import settlement_periods

        contract_id = target.get(f"{direction}_contract_id") or target.get("contract_id")
        contract = next((item for item in entry.options.get("contracts", [])
                         if item.get("id") == contract_id), {})
        if contract.get("scheduled_tariff_effective_from"):
            period = settlement_periods(contract, dt_util.now().date()).get("interim")
            if period:
                target[f"{direction}_baseline_period_start"] = period[0].isoformat()
                if direction == "consumption":
                    target["billing_period_start"] = period[0].isoformat()
                    target["billing_period_end"] = period[1].isoformat()
        from .assignment_history import validate_ordinary_assignment_update
        updated_options = {**dict(entry.options), "meters": meters}
        validate_ordinary_assignment_update(entry.options, updated_options)
        hass.config_entries.async_update_entry(entry, options=updated_options)

    async_register_admin_service(
        hass, DOMAIN, "set_billing_baseline", handle_set_baseline,
        schema=vol.Schema({
            vol.Required("entry_id"): str, vol.Required("meter_id"): str,
            vol.Required("direction"): vol.In(("consumption", "feed_in")),
            vol.Required("value"): vol.Coerce(str),
        }),
    )

    async def handle_update_contract(call: ServiceCall):
        """Update supported tariff fields from the billing card, values are gross."""
        from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
        entry = hass.config_entries.async_get_entry(call.data["entry_id"])
        if entry is None or entry.domain != DOMAIN:
            raise HomeAssistantError("VerbrauchsMonitor-Konfiguration nicht gefunden")
        contract_id = str(call.data["contract_id"])
        contracts = [dict(item) for item in entry.options.get("contracts", [])]
        contract = next((item for item in contracts if item.get("id") == contract_id), None)
        if contract is None:
            raise HomeAssistantError("Vertrag nicht gefunden")
        try:
            vat = Decimal(str(call.data.get("vat_rate_percent", contract.get("vat_rate", 19))))
            if not vat.is_finite() or vat < 0 or vat > 100:
                raise ValueError
            factor = Decimal(1) + vat / Decimal(100)
            mapping = {
                "purchase_price_gross_ct_kwh": "purchase_price_net",
                "feed_in_price_gross_ct_kwh": "feed_in_price_net",
                "base_price_gross": "base_price_net",
                "monthly_advance_gross": "monthly_advance",
            }
            for incoming, stored in mapping.items():
                if incoming not in call.data:
                    continue
                value = Decimal(str(call.data[incoming]))
                if not value.is_finite() or value < 0 or max(0, -value.as_tuple().exponent) > 6:
                    raise ValueError
                # Keep exact decimal text in options; Decimal(str(...)) is used by calculations.
                net_value = value / factor if factor else value
                contract[stored] = str(net_value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
            contract["vat_rate"] = float(vat)
        except (InvalidOperation, ValueError, TypeError, ArithmeticError):
            raise HomeAssistantError("Ungültige Vertrags- oder Tarifwerte") from None
        options = {**dict(entry.options), "contracts": contracts}
        # The billing card edits the previous-period closing readings in the
        # same save operation as contract tariffs. Keep meter baselines central.
        if "previous_consumption_reading" in call.data or "previous_feed_in_reading" in call.data:
            meters = [dict(item) for item in options.get("meters", [])]
            meter = next((item for item in meters if item.get("id") == call.data.get("meter_id")), None)
            if meter is None:
                raise HomeAssistantError("Zähler nicht gefunden")
            for incoming, stored in (("previous_consumption_reading", "previous_consumption_reading"), ("previous_feed_in_reading", "previous_feed_in_reading")):
                if incoming in call.data:
                    from .measurement_validation import latest_explicit_exchange
                    direction = "feed_in" if stored == "previous_feed_in_reading" else "consumption"
                    if latest_explicit_exchange(meter.get("meter_changes", []), direction):
                        raise HomeAssistantError("Nach Zählertausch bitte die Zählerstandskorrektur verwenden / Use the meter reading correction after exchange")
                    raw = str(call.data[incoming]).strip().replace(" ", "")
                    raw = raw.replace(".", "").replace(",", ".") if "," in raw else raw
                    value = Decimal(raw)
                    if not value.is_finite() or value < 0:
                        raise HomeAssistantError("Ungültiger Endzählerstand")
                    if max(0, -value.as_tuple().exponent) > 6:
                        raise HomeAssistantError("Zählerstände dürfen höchstens sechs Nachkommastellen haben")
                    source_key = "feed_in_baseline_source" if stored == "previous_feed_in_reading" else "consumption_baseline_source"
                    date_key = "feed_in_baseline_updated_at" if stored == "previous_feed_in_reading" else "consumption_baseline_updated_at"
                    history_key = "feed_in_baseline_history" if stored == "previous_feed_in_reading" else "consumption_baseline_history"
                    old_value = meter.get(stored, "0")
                    previous_source = meter.get(source_key, "manual")
                    history = list(meter.get(history_key, []))
                    if str(old_value) != str(value):
                        history.append({"value": str(old_value), "source": previous_source, "date": meter.get(date_key)})
                    meter[stored] = str(value)
                    meter[source_key] = "corrected" if previous_source == "routine" else "manual"
                    from homeassistant.util import dt as dt_util
                    meter[date_key] = dt_util.now().date().isoformat()
                    meter[history_key] = history
            options["meters"] = meters
        # Meter-change records are stored per logical meter. Each record is
        # dated and carries independent end readings; this supports multiple
        # replacements in one billing period without overwriting earlier ones.
        if "meter_changes" in call.data:
            import uuid
            raw_changes = call.data["meter_changes"]
            if not isinstance(raw_changes, list):
                raise HomeAssistantError("Ungültige Zählerwechsel-Liste")
            meters = [dict(item) for item in options.get("meters", [])]
            meter = next((item for item in meters if item.get("id") == call.data.get("meter_id")), None)
            if meter is None:
                raise HomeAssistantError("Zähler nicht gefunden")
            if any(change.get("exchange_id") for change in meter.get("meter_changes", [])):
                raise HomeAssistantError("Bestätigte Zählerwechsel sind geschützt / Confirmed exchanges are protected")
            changes = []
            for record in raw_changes:
                if not isinstance(record, dict):
                    raise HomeAssistantError("Ungültiger Zählerwechsel")
                date = str(record.get("date", ""))[:10]
                if len(date) != 10:
                    raise HomeAssistantError("Für jeden Zählerwechsel ist ein Datum erforderlich")
                from datetime import date as date_type
                date_type.fromisoformat(date)
                item = {"id": str(record.get("id") or uuid.uuid4()), "date": date}
                for key in ("consumption_reading", "feed_in_reading"):
                    value = record.get(key)
                    if value not in (None, ""):
                        number = Decimal(str(value))
                        if not number.is_finite() or number < 0:
                            raise HomeAssistantError("Zählerwechselwerte müssen gültige nichtnegative Zahlen sein")
                        item[key] = float(number)
                if "consumption_reading" not in item:
                    raise HomeAssistantError("Verbrauchs-Endstand fehlt")
                if meter.get("feed_in_entity") and "feed_in_reading" not in item:
                    raise HomeAssistantError("Einspeisungs-Endstand fehlt")
                changes.append(item)
            changes.sort(key=lambda item: item["date"])
            meter["meter_changes"] = changes
            options["meters"] = meters
        from .assignment_history import validate_ordinary_assignment_update
        try:
            validate_ordinary_assignment_update(entry.options, options)
        except (ValueError, KeyError, TypeError) as err:
            raise HomeAssistantError("Vertragszuordnung ist gesperrt / Contract assignment is locked") from err
        hass.config_entries.async_update_entry(entry, options=options)

    async_register_admin_service(
        hass, DOMAIN, "update_contract", handle_update_contract,
        schema=vol.Schema({
            vol.Required("entry_id"): str, vol.Required("contract_id"): str,
            vol.Optional("vat_rate_percent"): vol.Coerce(str),
            vol.Optional("purchase_price_gross_ct_kwh"): vol.Coerce(str),
            vol.Optional("feed_in_price_gross_ct_kwh"): vol.Coerce(str),
            vol.Optional("base_price_gross"): vol.Coerce(str),
            vol.Optional("monthly_advance_gross"): vol.Coerce(str),
            vol.Optional("previous_consumption_reading"): vol.Coerce(str),
            vol.Optional("previous_feed_in_reading"): vol.Coerce(str),
            vol.Optional("meter_id"): str,
            vol.Optional("meter_changes"): [vol.Schema({
                vol.Optional("id"): str,
                vol.Required("date"): str,
                vol.Optional("consumption_reading"): vol.Coerce(str),
                vol.Optional("feed_in_reading"): vol.Coerce(str),
            })],
        }),
    )
    # Domain-owned, not entity- or config-entry-owned: durable receipts can
    # belong to meters that were removed before the primary DB recovered.
    from .capture_maintenance import bind_maintenance
    bind_maintenance(hass)
    return True


def _period_start_for_date(anchor: date, period_months: int, today: date) -> date | None:
    """Return the latest recurring billing-period start at or before today."""
    if period_months < 1 or anchor > today:
        return None
    month_delta = (today.year - anchor.year) * 12 + today.month - anchor.month
    period_index = month_delta // period_months
    target_month_index = anchor.year * 12 + anchor.month - 1 + period_index * period_months
    year, month_zero = divmod(target_month_index, 12)
    month = month_zero + 1
    day = min(anchor.day, monthrange(year, month)[1])
    return date(year, month, day)


async def _async_apply_routine_baselines(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Capture current readings exactly on a new billing-period start date.

    This is deliberately not a meter replacement. It updates the logical
    billing baseline independently for consumption and feed-in and preserves
    the previous value and its provenance in the meter options.
    """
    from homeassistant.util import dt as dt_util
    today = dt_util.now().date()
    from .settlement import apply_scheduled_tariff, settlement_periods

    options = dict(entry.options)
    previous = options.get("contracts", [])
    updated = [apply_scheduled_tariff(item, today) for item in previous]
    contracts = {str(item.get("id")): item for item in updated}
    meters = [dict(item) for item in options.get("meters", [])]
    changed = any(old is not new for old, new in zip(previous, updated, strict=True))
    for meter in meters:
        for direction, entity_key, reading_key in (
            ("consumption", "consumption_entity", "previous_consumption_reading"),
            ("feed_in", "feed_in_entity", "previous_feed_in_reading"),
        ):
            contract_id = meter.get(f"{direction}_contract_id") or meter.get("contract_id")
            contract = contracts.get(str(contract_id), {})
            try:
                current = settlement_periods(contract, today).get("interim")
            except (TypeError, ValueError, OverflowError):
                continue
            # A later reading must not be used as if it were the boundary value.
            current_period_start = current[0] if current else None
            if current_period_start != today:
                continue
            period_marker = today.isoformat()
            period_key = f"{direction}_baseline_period_start"
            if meter.get(period_key) == period_marker:
                continue
            entity_id = meter.get(entity_key)
            if not entity_id:
                continue
            state = hass.states.get(entity_id)
            if state is None or state.state in ("unknown", "unavailable"):
                continue
            try:
                from .measurement_validation import reading_from_state
                reading = reading_from_state(state)
                if reading is None:
                    continue
            except (InvalidOperation, ValueError):
                continue
            source_key = f"{direction}_baseline_source"
            date_key = f"{direction}_baseline_updated_at"
            history_key = f"{direction}_baseline_history"
            history = list(meter.get(history_key, []))
            old_value = meter.get(reading_key, "0")
            # A new billing period is a distinct historical event even when
            # the numerical reading happens to be unchanged.
            previous_period = settlement_periods(contract, today).get("annual")
            history.append({
                "value": str(old_value), "source": meter.get(source_key, "manual"),
                "date": meter.get(date_key), "period_start": meter.get(period_key) or (
                    previous_period[0].isoformat() if previous_period and
                    previous_period[0].isoformat() == str(contract.get("billing_period_start") or
                    contract.get("billing_start") or contract.get("contract_start"))[:10] else None
                ),
            })
            meter[reading_key] = str(reading)
            meter[source_key] = "routine"
            meter[date_key] = period_marker
            meter[history_key] = history
            meter[period_key] = period_marker
            meter["billing_period_start"] = period_marker
            meter["billing_period_end"] = current[1].isoformat()
            changed = True
    if changed:
        hass.config_entries.async_update_entry(entry, options={**options, "meters": meters, "contracts": updated})
    return changed


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a configured VerbrauchsMonitor entry."""
    setup_started = monotonic()
    # The first-run wizard stages all values in ConfigEntry.data and commits
    # them to options only after its final confirmation. Move that committed
    # payload once, before entities or database migrations read the options.
    staged_setup = entry.data.get("initial_setup")
    if isinstance(staged_setup, dict):
        options = dict(entry.options)
        for key in ("contracts", "meters", "contract_partners", "contract_id_history"):
            if key in staged_setup and key not in options:
                options[key] = staged_setup[key]
        hass.config_entries.async_update_entry(
            entry,
            data={key: value for key, value in entry.data.items() if key != "initial_setup"},
            options=options,
        )
        entry = hass.config_entries.async_get_entry(entry.entry_id) or entry
    # Recover confirmed exchanges before registry cleanup or sensor reads.
    # Failure deliberately prevents setup of inconsistent measurement sources.
    from .exchange_recovery import async_recover_exchanges
    import sqlite3
    try:
        await async_recover_exchanges(hass, entry)
    except (OSError, sqlite3.OperationalError) as err:
        from homeassistant.exceptions import ConfigEntryNotReady
        raise ConfigEntryNotReady("VerbrauchsMonitor database temporarily unavailable") from err
    except Exception:
        _LOGGER.exception("VerbrauchsMonitor: Zählertausch-Wiederherstellung fehlgeschlagen; Start abgebrochen")
        raise
    # Register the Lovelace resource from the config-entry path as well.
    # Registration is idempotent, so this also repairs a missing resource after upgrades.
    # Retry resource registration only after the measured platform setup.
    # Integration-wide async_setup already registers the resource.
    # Remove orphaned sensor registry entries left behind by renamed meters or
    # disabled optional sources. Only this integration's sensor entities for
    # this config entry are considered; unrelated entities are never touched.
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    expected_ids = expected_sensor_unique_ids(entry.options, entry.entry_id)
    canonical_entity_ids = expected_entity_ids(entry.options)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if registry_entry.platform != DOMAIN or registry_entry.domain != "sensor":
            continue
        if registry_entry.unique_id not in expected_ids:
            registry.async_remove(registry_entry.entity_id)
            continue
        target_entity_id = canonical_entity_ids.get(registry_entry.unique_id)
        if target_entity_id and registry_entry.entity_id != target_entity_id and registry.async_get(target_entity_id) is None:
            registry.async_update_entity(registry_entry.entity_id, new_entity_id=target_entity_id)

    # Remove stale device-registry records owned by this integration entry.
    # Active logical meter IDs are retained; obsolete legacy devices (including
    # the long-retired "Weitere Werte" device) are removed together with their
    # stale entity-registry entries above.
    from homeassistant.helpers import device_registry as dr
    device_registry = dr.async_get(hass)
    active_meter_ids = {str(m.get("id")) for m in entry.options.get("meters", []) if m.get("id")}
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        integration_identifiers = {identifier for identifier in device.identifiers if identifier[0] == DOMAIN}
        if not integration_identifiers:
            continue
        keep = any(identifier[1] in active_meter_ids for identifier in integration_identifiers)
        if device.name == "Weitere Werte" or not keep:
            device_registry.async_remove_device(device.id)

    # R039 global bookings are imported once into the durable ledger and remain
    # unresolved until the user assigns meter + direction. Never auto-allocate.
    from .database import prepare_startup_ledger
    registry_elapsed = monotonic() - setup_started
    database_started = monotonic()
    try:
        ledger = await async_database_job(hass,
            prepare_startup_ledger, hass, entry, list(hass.config_entries.async_entries(DOMAIN)))
    except (OSError, sqlite3.OperationalError) as err:
        from homeassistant.exceptions import ConfigEntryNotReady
        raise ConfigEntryNotReady("VerbrauchsMonitor database temporarily unavailable") from err
    database_elapsed = monotonic() - database_started
    # R169: keep contracts and logical meters in dedicated SQLite domain
    # tables as well as in their existing config-entry authority. Pass the
    # complete current entry set so stale projections can be reconciled safely.
    hass.data.setdefault(DOMAIN, {})
    # Share one ledger snapshot across platform setup; discard it after setup.
    platform_started = monotonic()
    startup = StartupQueue(lambda coro, name: entry.async_create_background_task(hass, coro, name))
    runtime = {"entry": entry, "setup_ledger": ledger, "startup_queue": startup}
    hass.data[DOMAIN][entry.entry_id] = runtime
    entry.async_on_unload(startup.close)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        for owner in runtime.get("acquisition_owners", []):
            owner.close()
        startup.close()
        raise
    finally:
        runtime.pop("setup_ledger", None)
    platform_elapsed = monotonic() - platform_started
    # R0240: never roll forward the old billing baseline before its immutable
    # archive exists. Run boundary checks outside sensor platform setup.
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    from homeassistant.helpers.event import async_track_time_change
    from homeassistant.util import dt as dt_util
    from .automatic_settlement import AutomaticSettlement
    scheduler = AutomaticSettlement(hass, entry)
    entry.async_on_unload(async_track_time_change(hass, scheduler.tick, minute=range(0, 60, 5), second=0))
    # Journal edits are durable before the event; coalesce them into the next
    # existing five-minute tick instead of spawning an additional worker.
    from homeassistant.core import callback
    @callback
    def _billing_evidence_changed(event):
        scheduler.request_retry(event)
    from .operational_epochs import EVIDENCE_CHANGED
    for event_type in ("verbrauchsmonitor_manual_reading_changed", "verbrauchsmonitor_automatic_reading_changed", "verbrauchsmonitor_settlement_evidence_changed", EVIDENCE_CHANGED):
        entry.async_on_unload(hass.bus.async_listen(event_type, _billing_evidence_changed))
    elapsed = monotonic() - setup_started
    # R0245: startup latency is accepted for this release. Retain the
    # measurements in memory without a threshold warning or INFO log.
    runtime["startup_timings"] = {"total": elapsed, "registry": registry_elapsed,
                                  "database": database_elapsed, "platform": platform_elapsed,
                                  "sensor_build": runtime.get("sensor_build_elapsed", 0),
                                  "platform_other": max(0, platform_elapsed - runtime.get("sensor_build_elapsed", 0))}
    # No restoration, history request or accounting calculation runs before
    # the complete platform setup has returned. Do not defer forwarding itself.
    startup.submit("automatic_settlement", 30, lambda: scheduler.tick(dt_util.now()))
    startup.submit("frontend_registration", 200, lambda: async_register_card(hass))
    startup.release()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an integration entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        for owner in runtime.get("acquisition_owners", []):
            await owner.async_stop()
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unloaded


def _entry_v1_to_v2(data, options):
    """Convert the historical per-meter entry, retaining original data and IDs.

    Old flat options override old flat data. Already-central options remain
    authoritative. Copy known historical fields without recalculating prices.
    """
    flat = {**data, **options}
    if not flat.get("meter_name"):
        return
    if ("contracts" in options) != ("meters" in options):
        raise ValueError("Incomplete central configuration in legacy entry")
    contract_id = "legacy_contract"
    meter_id = "legacy_meter"
    contract = {"id": contract_id, "name": flat.get("contract_name") or "Altvertrag",
        "contract_number": flat.get("contract_number", ""),
        "purchase_price_net": flat.get("purchase_price_net", 0),
        "feed_in_price_net": flat.get("feed_in_price_net", 0),
        "vat_rate": flat.get("vat_rate", 19), "base_price_net": flat.get("base_price_net", 0),
        "base_price_period": flat.get("base_price_period", "monthly"),
        "monthly_advance": flat.get("monthly_advance", 0)}
    for key in ("contract_start", "contract_end", "billing_start", "billing_end",
                "billing_period_start", "billing_period_end", "billing_period_months",
                "feed_in_monthly_advance", "tariff_history", "monthly_advance_includes_vat"):
        if key in flat:
            contract[key] = flat[key]
    meter = {"id": meter_id, "name": flat["meter_name"],
             "meter_number": flat.get("meter_number", ""), "contract_id": contract_id}
    for key in ("consumption_entity", "consumption_power_entity", "feed_in_entity",
                "feed_in_power_entity", "previous_consumption_reading", "previous_feed_in_reading",
                "meter_changes", "forecast_consumption_enabled", "forecast_feed_in_enabled"):
        if key in flat:
            meter[key] = flat[key]
    for key in ("outdoor_illuminance_entity", "outdoor_temperature_entity",
                "outdoor_wind_direction_entity", "daily_precipitation_entity", "outdoor_humidity_entity",
                "bookings", "physical_meter_periods"):
        if key in flat:
            options.setdefault(key, flat[key])
    options.setdefault("contracts", [contract])
    options.setdefault("meters", [meter])


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Upgrade directly from any supported config schema, never by release number."""
    from copy import deepcopy
    from .migrations import migration_path

    try:
        minor = getattr(entry, "minor_version", 1)
        if type(minor) is not int or not 1 <= minor <= CONFIG_ENTRY_MINOR_VERSION:
            raise ValueError("Unsupported config entry minor version")
        # Version zero was historically accepted as a pre-versioned flat entry.
        steps = {0: lambda data, options: None, 1: _entry_v1_to_v2}
        path = migration_path(entry.version, CONFIG_ENTRY_VERSION, steps)
        if not path:
            return True
        data, options = deepcopy(dict(entry.data)), deepcopy(dict(entry.options))
        for _, step in path:
            step(data, options)
        # Commit only after every transformation succeeds. Keep the original
        # legacy data in HA's entry for fields not understood by this release.
        hass.config_entries.async_update_entry(entry, data=data, options=options,
            version=CONFIG_ENTRY_VERSION, minor_version=CONFIG_ENTRY_MINOR_VERSION,
            title="VerbrauchsMonitor")
        return True
    except (TypeError, ValueError, KeyError) as err:
        _LOGGER.error("VerbrauchsMonitor: config migration stopped: %s", err)
        return False


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Reload entities after central options have changed."""
    await hass.config_entries.async_reload(entry.entry_id)
    return True

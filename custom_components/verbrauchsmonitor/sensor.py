"""Sensor mirrors for configured VerbrauchsMonitor source entities."""
from __future__ import annotations

import asyncio
from .update_schedule import LatestUpdate, LIVE, DAILY, LONG_PERIOD, BALANCE
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .backup_gate import async_database_job
from .billing_display import billing_display, MissingBillingData, power_display
from .runtime_storage import Store
from .manual_source import manual_direction, manual_source_id, is_manual_source, measurement_state, observation_time
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval, async_track_time_change
from homeassistant.util import dt as dt_util
from types import SimpleNamespace
import logging
import sqlite3
from time import monotonic
from decimal import Decimal, ROUND_HALF_UP

_LOGGER = logging.getLogger(__name__)

def _is_transient_unavailable_state(state) -> bool:
    """Return True for missing or temporarily unavailable source states.

    Home Assistant commonly exposes configured source entities as unknown or
    unavailable during startup/reload. These are not measurement failures and
    must not trigger warning spam or modify persisted meter references.
    """
    return state is None or getattr(state, "state", None) in ("unknown", "unavailable")

from .const import (
    DOMAIN,
    CONF_CONSUMPTION_ENTITY,
    CONF_METER_NAME,
    CONF_METER_NUMBER,
    CONF_FEED_IN_ENTITY,
    CONF_FEED_IN_POWER_ENTITY,
    CONF_OUTDOOR_ILLUMINANCE_ENTITY,
    CONF_OUTDOOR_TEMPERATURE_ENTITY,
    CONF_OUTDOOR_WIND_DIRECTION_ENTITY,
    CONF_DAILY_PRECIPITATION_ENTITY,
    CONF_OUTDOOR_HUMIDITY_ENTITY,
    CONF_CONTRACT_NAME,
    CONF_CONTRACT_NUMBER,
    CONF_CONTRACT_START,
    CONF_CONTRACT_END,
    CONF_PURCHASE_PRICE_NET,
    CONF_FEED_IN_PRICE_NET,
    CONF_VAT_RATE,
    CONF_BASE_PRICE_NET,
    CONF_BASE_PRICE_PERIOD,
    CONF_MONTHLY_ADVANCE,
    CONF_BILLING_START,
    CONF_BILLING_END,
    ROLE_CONFIG,
)
from .pricing import gross_from_net
from .reliability import environmental_reliability_factors
from .naming import slugify_meter_name, meter_entity_object_ids
from .measurement_validation import (confirmed_meter_change, parse_reading, validate_reading,
                                     rebase_period_after_exchange, latest_reset_timestamp, direction_meter_data,
                                     reading_from_state, power_from_state, legacy_period_unit_ambiguous, legacy_period_unit_pending)



def _normalize_learning_state(value):
    """Validate persisted learning data without resetting valid history.

    Store payloads are versioned independently from the integration release.
    Unknown metadata is retained so future releases can extend the schema
    without discarding records written by a newer compatible implementation.
    """
    if not isinstance(value, dict):
        return {"forecasts": {}, "evaluations": {}, "model_version": 1, "model_scale": 1.0}
    state = dict(value)
    forecasts = state.get("forecasts")
    evaluations = state.get("evaluations")
    state["forecasts"] = forecasts if isinstance(forecasts, dict) else {}
    state["evaluations"] = evaluations if isinstance(evaluations, dict) else {}
    try:
        state["model_version"] = max(1, int(state.get("model_version", 1)))
    except (TypeError, ValueError):
        state["model_version"] = 1
    try:
        scale = float(state.get("model_scale", 1.0))
        state["model_scale"] = scale if 0.1 <= scale <= 10.0 else 1.0
    except (TypeError, ValueError):
        state["model_scale"] = 1.0
    # Keep only structurally valid records; do not discard the remaining history
    # because one damaged row exists. The original Store remains untouched until
    # the next successful, complete learning-cycle save.
    state["forecasts"] = {key: row for key, row in state["forecasts"].items()
                          if isinstance(key, str) and isinstance(row, dict)
                          and row.get("target_hour") and row.get("meter_id")
                          and row.get("direction") in ("consumption", "feed_in")}
    state["evaluations"] = {key: row for key, row in state["evaluations"].items()
                            if isinstance(key, str) and isinstance(row, dict)
                            and row.get("target_hour") and row.get("meter_id")
                            and row.get("direction") in ("consumption", "feed_in")
                            and row.get("predicted") is not None and row.get("actual") is not None}
    return state



async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create mirrors only for configured sources and enabled features."""
    started = monotonic()
    from .settlement import resolve_direction_contract
    from .accounting_ownership import contract_participants, is_owner, advance_schedule, billing_scope_key
    contracts = {str(c.get("id")): c for c in entry.options.get("contracts", [])}
    from .database import load_data
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    ledger = runtime.get("setup_ledger")
    if ledger is None:
        ledger = await async_database_job(hass, load_data, hass)
    entities = []
    from .payment_evidence import unresolved_payments
    pending_payments = unresolved_payments(ledger)
    from .media import is_released
    configured_meters = [meter for meter in entry.options.get("meters", []) if is_released(meter)]
    assignment_scopes = {}
    for meter in configured_meters:
        # Prepared exchange candidates are persisted for the exchange workflow,
        # but must never create a second live card or duplicate entity set.
        if meter.get("meter_status") == "tausch_vorbereitet" or meter.get("exchange_prepared"):
            continue
        if meter.get("meter_status") == "getauscht":
            continue
        meter_status = str(meter.get("meter_status", "aktiv")).strip().lower()
        if meter_status != "aktiv":
            # Inactive and historical meters remain stored but expose no live entities.
            continue
        contract = contracts.get(str(meter.get("contract_id")), {})
        # Only explicitly assigned records for this logical meter and direction
        # are exposed to its calculation; unresolved legacy bookings are excluded.
        meter_bookings = [b for b in ledger.get("bookings", []) if b.get("status") == "assigned" and b.get("meter_id") == meter.get("id")]
        monthly_records = [r for r in ledger.get("monthly_advances", []) if r.get("meter_id") == meter.get("id") and not r.get("superseded")]
        merged = {
            **contract, **meter,
            CONF_METER_NAME: meter.get("name", "Stromzähler"),
            "bookings": meter_bookings,
            "vm_unresolved_payments": pending_payments,
            "monthly_advances": monthly_records,
            "advance_rates": [r for r in ledger.get("advance_rates", []) if r.get("meter_id") == meter.get("id")],
            # Shared optional environmental entities are copied into each
            # logical meter's calculation context; their readings remain
            # read-only and are never persisted as meter measurements.
            **{
                key: entry.options.get(key)
                for key in (
                    CONF_OUTDOOR_TEMPERATURE_ENTITY,
                    CONF_OUTDOOR_ILLUMINANCE_ENTITY,
                    CONF_OUTDOOR_WIND_DIRECTION_ENTITY,
                    CONF_DAILY_PRECIPITATION_ENTITY,
                    CONF_OUTDOOR_HUMIDITY_ENTITY,
                )
                if entry.options.get(key)
            },
        }
        # Backward compatibility: older feed-in-only contracts stored their
        # payout advance in the generic monthly_advance field. Migrate it in
        # memory only when that field cannot belong to a consumption area.
        if (
            merged.get("primary_billing_type") == "feed_in"
            and merged.get("secondary_billing_type") != "consumption"
            and merged.get("feed_in_monthly_advance") in (None, "")
            and merged.get("monthly_advance") not in (None, "")
        ):
            merged["feed_in_monthly_advance"] = merged.get("monthly_advance")
        # Normalize legacy scalar/global orientation values into the
        # canonical per-meter multi-select. Empty is a valid explicit choice.
        legacy_directions = merged.get("feed_in_directions")
        if legacy_directions is None:
            legacy_directions = merged.get("compass_directions")
        if legacy_directions is None:
            legacy_single = merged.get("feed_in_orientation")
            legacy_directions = [legacy_single] if legacy_single in ("north", "east", "south", "west") else ["south"]
        if isinstance(legacy_directions, str):
            legacy_directions = [legacy_directions]
        merged["feed_in_directions"] = list(dict.fromkeys(
            value for value in (legacy_directions or [])
            if value in ("north", "east", "south", "west")
        ))
        merged.pop("feed_in_orientation", None)
        merged.pop("compass_directions", None)
        # Keep persisted exchanges immutable during runtime calculations.
        from copy import deepcopy
        merged["meter_changes"] = deepcopy(meter.get("meter_changes", []))
        merged["hub_entry_id"] = entry.entry_id
        consumption_contract = resolve_direction_contract(meter, contracts, "consumption")
        effective = consumption_contract.get("scheduled_tariff_effective_from")
        if effective:
            # Only the two scheduled consumption prices override legacy meter
            # values. Keep feed-in and payment settings on their own path.
            for key in (CONF_PURCHASE_PRICE_NET, CONF_BASE_PRICE_NET):
                if key in consumption_contract:
                    merged[key] = consumption_contract[key]
            merged["scheduled_consumption_baseline_missing"] = (
                str(meter.get("consumption_baseline_period_start") or "") < effective
            )
        # Direction-specific contract prices and periods are authoritative;
        # unrelated legacy contract bookings must not enter this balance.
        merged["vm_direction_contracts"] = {
            direction: resolve_direction_contract(meter, contracts, direction)
            for direction in ("consumption", "feed_in")
        }
        merged["vm_contract_reset_unassigned"] = [direction for direction in ("consumption", "feed_in")
            if meter.get(f"{direction}_entity") and not merged["vm_direction_contracts"].get(direction)
            and (contracts or direction in meter.get("contract_reset_pending", [])
                 or meter.get(f"{direction}_contract_id") or meter.get("contract_id"))]
        feed_in_contract = merged["vm_direction_contracts"]["feed_in"]
        effective_feed_in = feed_in_contract.get("scheduled_tariff_effective_from")
        if effective_feed_in:
            if CONF_FEED_IN_PRICE_NET in feed_in_contract:
                merged[CONF_FEED_IN_PRICE_NET] = feed_in_contract[CONF_FEED_IN_PRICE_NET]
            merged["scheduled_feed_in_baseline_missing"] = str(meter.get("feed_in_baseline_period_start") or "") < effective_feed_in
        merged["vm_physical_meter_periods"] = list({str(record["id"]): record
            for source in (ledger, entry.options) for record in source.get("physical_meter_periods", [])
            if record.get("id") and str(record.get("meter_id")) == str(meter.get("id"))}.values())
        merged["vm_advance_owners"] = {}
        merged["vm_contract_advance_schedules"] = {}
        for direction in ("consumption", "feed_in"):
            linked_id = merged["vm_direction_contracts"][direction].get("id")
            candidates = contract_participants(configured_meters, meter, contracts, direction)
            merged["vm_advance_owners"][direction] = is_owner(candidates, meter.get("id"), direction)
            merged["vm_contract_advance_schedules"][direction] = advance_schedule(candidates, ledger, direction, linked_id)

        merged["vm_base_charge_owner"] = True
        # The former participants' schedules must not disappear merely because
        # they have switched away. Reuse the report collector and its ownership
        # rule once per contract/direction/period during this setup.
        merged["vm_assignment_scopes"] = {}
        merged["vm_assignment_scope_errors"] = []
        from .settlement import contract_assignment_scope, has_dated_contract_assignment, settlement_periods
        for direction, assigned in merged["vm_direction_contracts"].items():
            if not assigned or not meter.get(f"{direction}_entity"):
                continue
            if not any(m.get("dated_contract_assignments", {}).get(direction) for m in configured_meters):
                continue
            try:
                if not has_dated_contract_assignment(configured_meters, assigned["id"], direction):
                    continue
                period = settlement_periods(assigned, dt_util.now().date()).get("interim")
                if not period:
                    raise ValueError("Missing current contract period")
                first, last = period
                key = (str(assigned["id"]), direction, first, last, billing_scope_key(meter))
                if key not in assignment_scopes:
                    assignment_scopes[key] = contract_assignment_scope(assigned, entry.options, ledger, direction, first, last, scope_key=billing_scope_key(meter))
                scope = assignment_scopes[key]
                if scope is None:
                    continue
                if str(meter["id"]) not in scope["active_ids"]:
                    raise ValueError("Current meter missing from report scope")
                merged["vm_assignment_scopes"][direction] = scope
                merged["vm_contract_advance_schedules"][direction] = {**{k: scope[k] for k in ("meter_ids", "monthly_advances", "advance_rates")},
                    "bookings": scope["snapshot"]["bookings_snapshot"]}
                merged["vm_advance_owners"][direction] = scope["owner"] == str(meter["id"])
                if direction == "consumption":
                    merged["vm_base_charge_owner"] = True
            except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError):
                merged["vm_assignment_scope_errors"].append(direction)
        meter_entry = SimpleNamespace(entry_id=meter.get("id", entry.entry_id), data=merged, vm_reset_cache={}, vm_reset_lock=asyncio.Lock())
        from .operational_epochs import RegisterEpochRuntime
        meter_entry.vm_epoch_runtime = {
            direction: RegisterEpochRuntime(hass, merged, direction,
                ledger.get("_startup_daily_samples", {}).get(f"{DOMAIN}_daily_{meter_entry.entry_id}_{direction}", {}).get("last_valid_sample"))
            for direction in ("consumption", "feed_in")
            if merged.get(f"{direction}_entity") and not is_manual_source(merged[f"{direction}_entity"])
        }
        # Acquisition belongs to the config entry, not enabled entity instances.
        # Standalone diagnostic fixtures retain their entity-owned fallback.
        if runtime.get("startup_queue") is not None and hasattr(entry, "async_on_unload"):
            from .acquisition_runtime import AcquisitionOwner
            for acquisition in meter_entry.vm_epoch_runtime.values():
                owner = AcquisitionOwner(acquisition)
                owner.bind(runtime["startup_queue"])
                runtime.setdefault("acquisition_owners", []).append(owner)
                entry.async_on_unload(owner.close)
                if hasattr(hass.bus, "async_listen_once"):
                    entry.async_on_unload(hass.bus.async_listen_once("homeassistant_stop", owner.async_stop))
        has_feed_in = bool(merged.get(CONF_FEED_IN_ENTITY))
        meter_entities = _build_meter_entities(meter_entry, has_feed_in)
        for entity in meter_entities:
            if isinstance(entity, (VerbrauchsMonitorDailyEnergySensor, VerbrauchsMonitorPeriodEnergySensor)):
                period = getattr(entity, "_period", "daily")
                stored = ledger.get("_startup_daily_samples", {}).get(f"{DOMAIN}_{period}_{meter_entry.entry_id}_{entity._direction}")
                if stored:
                    _seed_period_sensor(entity, stored, dt_util.now(), hass.states.get(entity._source))
        entities.extend(meter_entities)

        # Gross tariff sensors are separate native entities. Resolve the
        # direction-specific contract first; legacy single-contract meters
        # continue to use contract_id without changing their stored data.
        consumption_contract_id = resolve_direction_contract(meter, contracts, "consumption").get("id")
        feed_in_contract_id = resolve_direction_contract(meter, contracts, "feed_in").get("id")
        if meter.get(CONF_CONSUMPTION_ENTITY):
            price_contract = contracts.get(str(consumption_contract_id), {})
            if price_contract.get(CONF_PURCHASE_PRICE_NET) not in (None, ""):
                entities.append(VerbrauchsMonitorGrossPriceSensor(
                    hass, meter, price_contract, "consumption"
                ))
        if meter.get(CONF_FEED_IN_ENTITY):
            price_contract = contracts.get(str(feed_in_contract_id), {})
            if price_contract.get(CONF_FEED_IN_PRICE_NET) not in (None, ""):
                entities.append(VerbrauchsMonitorGrossPriceSensor(
                    hass, meter, price_contract, "feed_in"
                ))
    if entities:
        from .startup import StartupQueue
        startup = runtime.get("startup_queue")
        if startup is None:
            # Standalone platform setup (e.g. diagnostic harness).
            startup = StartupQueue(hass.async_create_background_task)
            startup.release()
        for entity in entities:
            entity._vm_startup_queue = startup
        entities.sort(key=lambda entity: isinstance(entity, VerbrauchsMonitorForecastSensor))
        async_add_entities(entities)
    elapsed = monotonic() - started
    runtime["sensor_build_elapsed"] = elapsed
    if _LOGGER.isEnabledFor(logging.DEBUG):
        _LOGGER.debug("VerbrauchsMonitor: Sensorregistrierung vorbereiten dauerte %.2f s (%d Entitäten)", elapsed, len(entities))


def _energy_statistics(query, hass, start, end, sources, period, units, types):
    """Run on Recorder's executor; skip incompatible or ambiguous statistics."""
    from homeassistant.components.recorder import statistics
    metadata_fn = getattr(statistics, "get_metadata", None)
    if metadata_fn is not None:
        metadata = metadata_fn(hass, statistic_ids=sources)
        checked = set()
        from .measurement_validation import reading_in_kwh
        for source in sources:
            info = metadata.get(source)
            if not info:
                continue
            unit = info[1].get("unit_of_measurement")
            live_unit = (getattr(hass.states.get(source), "attributes", None) or {}).get("unit_of_measurement")
            if unit and reading_in_kwh(1, unit) is not None:
                # HA's converter requires a recognized, case-sensitive unit.
                from homeassistant.util.unit_conversion import EnergyConverter
                if unit in EnergyConverter.VALID_UNITS:
                    checked.add(source)
            elif not unit and not live_unit:
                checked.add(source)  # explicit unitless convention
        sources = checked
    return query(hass, start, end, sources, period, units, types) if sources else {}


def _seed_period_sensor(entity, stored, now, source_state=None):
    """Publish the last valid current-period value before the queued restore.

    This is strictly read-only; the asynchronous restore still reconciles
    current observations, resets and history before subscriptions are installed.
    """
    period = getattr(entity, "_period", None)
    field = "period" if period else "date"
    key = _period_key_and_start(now, period)[0] if period else now.date().isoformat()
    if not isinstance(stored, dict) or stored.get(field) != key:
        return
    if legacy_period_unit_ambiguous(stored, source_state) or legacy_period_unit_pending(stored, source_state):
        entity._last_reset_at = latest_reset_timestamp(stored.get("last_reset_at"),
            entity._data.get("period_reset_evidence", {}).get(entity._direction))
        return
    stored, _ = rebase_period_after_exchange(stored, entity._data.get("meter_changes", []), entity._direction, field, key)
    baseline = parse_reading(stored.get("baseline"))
    current = parse_reading(stored.get("last_current"))
    offset = parse_reading(stored.get("offset", 0))
    if baseline is None or current is None or current < baseline or offset is None:
        return
    entity._baseline = float(baseline)
    entity._current = entity._last_current = float(current)
    entity._offset = float(offset)
    entity._period_start_at = stored.get("period_start_at")
    entity._last_reset_at = latest_reset_timestamp(stored.get("last_reset_at"),
        entity._data.get("period_reset_evidence", {}).get(entity._direction))
    entity._applied_exchange_ids = stored.get("applied_exchange_ids", [])
    if period:
        entity._period_key = key
        entity._partial = bool(stored.get("partial"))
    else:
        entity._baseline_date = key
        entity._baseline_partial = bool(stored.get("partial_day"))
    entity._ready = True


def _feed_in_orientations(data: dict) -> list[str]:
    """Return all valid compass orientations configured for this feed-in meter."""
    directions = data.get("feed_in_directions")
    if directions is None:
        legacy = data.get("feed_in_orientation")
        directions = [legacy] if legacy in ("north", "east", "south", "west") else []
    if isinstance(directions, str):
        directions = [directions]
    return list(dict.fromkeys(
        value for value in (directions or [])
        if value in ("north", "east", "south", "west")
    ))


def _build_meter_entities(entry, has_feed_in):
    """Build native sensor entities only for configured, released media."""
    from .media import media_for
    try:
        media_for(entry.data)
    except (ValueError, KeyError, TypeError):
        return []
    entities = []
    has_consumption = bool(entry.data.get(CONF_CONSUMPTION_ENTITY))
    for config_key, (role, label, icon) in ROLE_CONFIG.items():
        source = entry.data.get(config_key)
        if source:
            entities.append(VerbrauchsMonitorMirrorSensor(entry, source, role, label, icon))
    if has_consumption:
        entities.append(VerbrauchsMonitorBalanceSensor(entry, "consumption"))
        if manual_direction(entry.data,"consumption"):
            entities.insert(0,VerbrauchsMonitorManualSource(entry,"consumption"))
            entities.extend(VerbrauchsMonitorManualPeriod(entry,"consumption",period) for period in ("today","week","month","year"))
        else:
            entities.append(VerbrauchsMonitorDailyEnergySensor(entry, "consumption"))
            entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "consumption", "week"))
            entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "consumption", "month"))
            entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "consumption", "year"))
    if has_feed_in:
        entities.append(VerbrauchsMonitorBalanceSensor(entry, "feed_in"))
        if manual_direction(entry.data,"feed_in"):
            entities.insert(0,VerbrauchsMonitorManualSource(entry,"feed_in"))
            entities.extend(VerbrauchsMonitorManualPeriod(entry,"feed_in",period) for period in ("today","week","month","year"))
        else:
            entities.append(VerbrauchsMonitorDailyEnergySensor(entry, "feed_in"))
            entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "feed_in", "week"))
            entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "feed_in", "month"))
            entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "feed_in", "year"))
    if entry.data.get("forecast_consumption_enabled", True):
        if has_consumption:
            entities.extend(_build_forecast_entities(entry, "consumption"))
    if (
        has_feed_in
        and entry.data.get("forecast_feed_in_enabled", False)
    ):
        entities.extend(_build_forecast_entities(entry, "feed_in"))
    return entities


def _build_forecast_entities(entry, direction):
    """Expose two stable entities backed by one forecast runtime per direction."""
    from .forecast_runtime import ForecastGroup
    group = ForecastGroup()
    entities = [
        VerbrauchsMonitorForecastSensor(entry, direction, "annual_balance"),
        VerbrauchsMonitorForecastSensor(entry, direction, "monthly_advance"),
    ]
    for entity in entities:
        entity._vm_forecast_group = group
    return entities


async def _async_migrate_entity_id(entity, hass=None) -> None:
    """Move a registered entity to its canonical suggested object ID safely.

    Home Assistant does not automatically rename an existing registry entry
    when ``suggested_object_id`` changes. This migration keeps the unique ID
    (and therefore the entity's registry identity) while correcting old IDs.
    A conflicting target is never overwritten.
    """
    from homeassistant.helpers import entity_registry as er

    suggested = getattr(entity, "entity_id", None)
    object_id = getattr(entity, "_attr_suggested_object_id", None)
    if not suggested or not object_id:
        return
    target = f"sensor.{object_id}"
    if suggested == target:
        return
    registry = er.async_get(hass or entity.hass)
    target_entry = registry.async_get(target)
    current_entry = registry.async_get(suggested)
    if current_entry is None:
        return
    if target_entry is not None and target_entry.unique_id != current_entry.unique_id:
        _LOGGER.error(
            "VerbrauchsMonitor: Entitäts-ID-Migration übersprungen; Ziel %s ist bereits durch eine andere Entität belegt",
            target,
        )
        return
    registry.async_update_entity(suggested, new_entity_id=target)



class VerbrauchsMonitorGrossPriceSensor(SensorEntity):
    """Expose the active direction-specific gross tariff as a HA sensor.

    Stored tariff values are cents per kWh (net). The state is converted to
    the Home Assistant configured currency per kWh; exact cents and VAT are
    also retained as attributes for automations and diagnostics.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    # The sensor exposes the tariff in the same unit used by the billing card.
    # The exact unrounded value remains available in attributes for calculations.
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:cash"

    def __init__(self, hass, meter: dict, contract: dict, direction: str) -> None:
        self._direction = direction
        self._price_key = CONF_PURCHASE_PRICE_NET if direction == "consumption" else CONF_FEED_IN_PRICE_NET
        self._price_contract = dict(contract)
        self._net_price = contract.get(self._price_key)
        self._vat_rate = contract.get(CONF_VAT_RATE, 19)
        name = str(meter.get("name") or meter.get("meter_name") or "Stromzähler")
        slug = slugify_meter_name(name)
        role = "consumption_gross_price" if direction == "consumption" else "feed_in_gross_price"
        self._attr_unique_id = f"{meter.get('id', 'meter')}_{role}"
        self._attr_suggested_object_id = meter_entity_object_ids(name)[role]
        self._attr_translation_key = ("consumption_gross_price" if direction == "consumption"
                                      else "feed_in_gross_price")
        currency = getattr(hass.config, "currency", None) or "EUR"
        currency = getattr(currency, "value", currency)
        currency = str(currency).strip().upper()
        if not currency.isalpha() or len(currency) != 3:
            currency = "EUR"
        self._currency = currency
        self._attr_native_unit_of_measurement = "ct/kWh"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, str(meter.get("id", "meter")))},
            "name": name,
            "manufacturer": "Muschelschubser26 & ChatGPT",
            "model": "VerbrauchsMonitor",
        }
        meter_id = str(meter.get("id", "meter"))
        self._attr_extra_state_attributes = {
            "vm_role": role,
            "meter_id": meter_id,
            "card_meter_id": meter_id,
            "meter_name": name,
            "card_meter_name": name,
            "meter_status": str(meter.get("meter_status", "aktiv")).strip().lower(),
            "direction": direction,
            "currency": currency,
            "net_price_ct_kwh": self._net_price,
            "vat_rate_percent": self._vat_rate,
            "contract_id": contract.get("id"),
            "contract_name": contract.get("name"),
        }
        self._apply_calendar_price(dt_util.now().date())

    def _apply_calendar_price(self, today):
        """Use the effective tariff without moving the historical reading anchor."""
        from .settlement import apply_scheduled_tariff
        try:
            contract = apply_scheduled_tariff(self._price_contract, today)
            # The actual day's tariff, not an optional adopted contract default,
            # is the price used by the same live accounting ledger.
            history = contract.get("tariffs", contract.get("prices", [])) or []
            from .pricing import tariff_intervals
            current = tariff_intervals(contract, history, today, today)[0][2] if history and any(
                row["effective_from"] <= today.isoformat() for row in history) else contract
            self._net_price = current.get(self._price_key)
            self._vat_rate = current.get(CONF_VAT_RATE, 19)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            self._net_price = None
        self._attr_extra_state_attributes.update(net_price_ct_kwh=self._net_price, vat_rate_percent=self._vat_rate)
        self._attr_native_value = self._calculate_value()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_change(self.hass, self._calendar_price_changed, hour=0, minute=0, second=0))

    @callback
    def _calendar_price_changed(self, now):
        self._apply_calendar_price(now.date())
        self.async_write_ha_state()

    def _calculate_value(self):
        """Calculate gross cents/kWh; retain the exact currency/kWh value."""
        gross_ct = gross_from_net(self._net_price, self._vat_rate)
        if gross_ct is None:
            self._attr_extra_state_attributes["gross_price_ct_kwh"] = None
            self._attr_extra_state_attributes["gross_price_currency_kwh"] = None
            return None
        self._attr_extra_state_attributes["gross_price_ct_kwh"] = gross_ct
        self._attr_extra_state_attributes["gross_price_currency_kwh"] = round(float(gross_ct) / 100.0, 8)
        return float(gross_ct)


class VerbrauchsMonitorManualSource(SensorEntity):
    """Publish the latest effective journal observation under a stable source ID."""
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_native_unit_of_measurement = "kWh"
    _attr_device_class = "energy"
    _attr_entity_registry_visible_default = False

    def __init__(self,entry,direction):
        self._meter=dict(entry.data,id=entry.entry_id)
        self._direction=direction
        self._source=manual_source_id(entry.entry_id,direction)
        self._attr_unique_id=f"{entry.entry_id}_manual_{direction}"
        self._attr_suggested_object_id=self._source.split('.',1)[1]
        self._attr_name="Manual · " + ("Verbrauch" if direction=="consumption" else "Einspeisung")
        self._attr_native_value=None
        self._attr_extra_state_attributes={"vm_manual_source":self._source}
        self._lock=asyncio.Lock()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        self.async_on_remove(self.hass.bus.async_listen("verbrauchsmonitor_manual_reading_changed",self._changed))
        await self._refresh()

    async def _changed(self,event):
        if event.data.get("meter_id")==str(self._meter["id"]) and event.data.get("direction")==self._direction:
            await self._refresh()

    async def _refresh(self):
        from .manual_source import latest_manual_observation
        async with self._lock:
            try:
                row=await async_database_job(self.hass,latest_manual_observation,self.hass,self._meter,self._direction)
            except (ValueError,TypeError,OSError) as err:
                _LOGGER.warning("VerbrauchsMonitor: Manuelle Ablesung nicht verfügbar: %s",err)
                row=None
            self._attr_native_value=float(row["value"]) if row else None
            self._attr_extra_state_attributes={"vm_manual_source":self._source,"vm_observed_at":row["measured_at"] if row else None}
            self.async_write_ha_state()


class VerbrauchsMonitorManualPeriod(SensorEntity):
    """Sparse measurements never synthesize calendar-period counter boundaries."""
    _attr_has_entity_name=False
    _attr_should_poll=False
    _attr_native_unit_of_measurement="kWh"
    _attr_device_class="energy"
    _attr_suggested_display_precision=3

    def __init__(self,entry,direction,period):
        self._meter=dict(entry.data,id=entry.entry_id)
        self._direction=direction
        self._period=period
        self._source=manual_source_id(entry.entry_id,direction)
        name=entry.data.get(CONF_METER_NAME,"Stromzähler")
        self._attr_unique_id=f"{entry.entry_id}_{slugify_meter_name(name)}_{direction}_{period}"
        self._attr_suggested_object_id=meter_entity_object_ids(name)[f"{direction}_{period}"]
        self._attr_name=_daily_sensor_display_name(direction) if period=="today" else {"week":"Wochen","month":"Monats","year":"Jahres"}[period]+("Verbrauch" if direction=="consumption" else "Einspeisung")
        self._attr_device_info={"identifiers":{(DOMAIN,entry.entry_id)},"name":name,"manufacturer":"Muschelschubser26 & ChatGPT","model":"VerbrauchsMonitor"}
        self._attr_native_value=None
        self._lock=asyncio.Lock()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        self.async_on_remove(async_track_state_change_event(self.hass,[self._source],self._refresh))
        self.async_on_remove(async_track_time_change(self.hass,self._refresh,hour=0,minute=0,second=0))
        await self._refresh()

    async def _refresh(self,event=None):
        from datetime import datetime,time,timedelta
        from .manual_source import manual_period_state
        async with self._lock:
            now=dt_util.now(); day=now.date()
            start=day if self._period=="today" else day-timedelta(days=day.weekday()) if self._period=="week" else day.replace(day=1) if self._period=="month" else day.replace(month=1,day=1)
            try:
                from .database import runtime_store_get, runtime_store_put
                key=f"{DOMAIN}_{'daily' if self._period=='today' else self._period}_{self._meter['id']}_{self._direction}"
                _, stored=await async_database_job(self.hass,runtime_store_get,self.hass,key)
                value,stamp,updated=await async_database_job(self.hass,manual_period_state,self.hass,self._meter,self._direction,self._period,datetime.combine(start,time.min,tzinfo=now.tzinfo),now,stored)
                if updated is not None and updated!=stored:
                    await async_database_job(self.hass,runtime_store_put,self.hass,key,updated)
            except (ValueError,TypeError,OSError,ArithmeticError):
                value=stamp=updated=None
            self._attr_native_value=float(value) if value is not None else None
            self._attr_extra_state_attributes={"vm_observed_at":stamp,"period_start":start.isoformat(),"partial_period":value is None or bool((updated or {}).get("partial_day" if self._period=="today" else "partial"))}
            self.async_write_ha_state()


class VerbrauchsMonitorMirrorSensor(SensorEntity):
    """Live mirror in canonical units, exposing source and tariff metadata."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: ConfigEntry,
        source_entity: str,
        role: str,
        label: str,
        icon: str,
    ) -> None:
        """Initialize the sensor entity with its config entry, meter data and sensor description."""
        self._source = source_entity
        self._entry_id = entry.entry_id
        self._direction = "feed_in" if role.startswith("feed_in") else "consumption"
        self._billing_data = None if role.endswith("_power") else _billing_direction_data(entry, self._direction)
        # These are role-defined entities, not generic mirrors of source metadata.
        # A physical energy counter is cumulative, even if a source incorrectly
        # declares measurement. Keep attributes stable during source outages.
        is_power = role.endswith("_power")
        self._epoch_runtime = None if is_power else getattr(entry, "vm_epoch_runtime", {}).get(
            "feed_in" if role.startswith("feed_in") else "consumption")
        self._power_sources = (entry.data.get("consumption_power_entity"), entry.data.get(CONF_FEED_IN_POWER_ENTITY)) if is_power else ()
        self._attr_native_unit_of_measurement = "W" if is_power else "kWh"
        self._attr_device_class = "power" if is_power else "energy"
        self._attr_state_class = "measurement" if is_power else (None if is_manual_source(source_entity) else "total_increasing")
        self._attr_unique_id = f"{entry.entry_id}_{role}"
        meter_name = entry.data.get(CONF_METER_NAME, "Stromzähler")
        self._attr_suggested_object_id = meter_entity_object_ids(meter_name)[role]
        self._attr_name = label
        self._attr_icon = icon
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": entry.data.get(CONF_METER_NAME, "Stromzähler"),
            "manufacturer": "Muschelschubser26 & ChatGPT",
            "model": "VerbrauchsMonitor",
        }
        self._attr_extra_state_attributes = {
            "vm_role": role,
            "source_entity": source_entity,
            "meter_number": entry.data.get("physical_registers", {}).get("feed_in" if role.startswith("feed_in") else "consumption", {}).get("number", entry.data.get(CONF_METER_NUMBER)),
            "meter_name": entry.data.get(CONF_METER_NAME),
            "meter_status": entry.data.get("meter_status", "aktiv"),
            "meter_id": entry.entry_id,
            "hub_entry_id": entry.data.get("hub_entry_id"),
            "contract_name": entry.data.get(CONF_CONTRACT_NAME),
            "contract_number": entry.data.get(CONF_CONTRACT_NUMBER),
            "contract_id": entry.data.get("contract_id"),
            "contract_start": entry.data.get(CONF_CONTRACT_START),
            "contract_end": entry.data.get(CONF_CONTRACT_END),
            "purchase_price_net_ct_kwh": entry.data.get(CONF_PURCHASE_PRICE_NET, 0),
            "purchase_price_gross_ct_kwh": gross_from_net(
                entry.data.get(CONF_PURCHASE_PRICE_NET, 0),
                entry.data.get(CONF_VAT_RATE, 19),
            ),
            "vat_rate_percent": entry.data.get(CONF_VAT_RATE, 19),
            "base_price_net": entry.data.get(CONF_BASE_PRICE_NET, 0),
            "base_price_gross": gross_from_net(
                entry.data.get(CONF_BASE_PRICE_NET, 0),
                entry.data.get(CONF_VAT_RATE, 19),
            ),
            "base_price_period": entry.data.get(CONF_BASE_PRICE_PERIOD, "annual"),
            "base_price_is_annual": True,
            "monthly_advance_net": entry.data.get(CONF_MONTHLY_ADVANCE, 0),
            "previous_consumption_reading": entry.data.get("previous_consumption_reading", 0),
            "previous_feed_in_reading": entry.data.get("previous_feed_in_reading", 0),
            "consumption_baseline_source": entry.data.get("consumption_baseline_source", "unknown"),
            "consumption_baseline_updated_at": entry.data.get("consumption_baseline_updated_at"),
            "feed_in_baseline_source": entry.data.get("feed_in_baseline_source", "unknown"),
            "feed_in_baseline_updated_at": entry.data.get("feed_in_baseline_updated_at"),
            "consumption_baseline_history": entry.data.get("consumption_baseline_history", []),
            "feed_in_baseline_history": entry.data.get("feed_in_baseline_history", []),
            "meter_changes": entry.data.get("meter_changes", []),
            "billing_period_start": entry.data.get("billing_period_start") or entry.data.get("billing_start"),
            "billing_period_months": entry.data.get("billing_period_months", 12),
            "forecast_consumption_enabled": entry.data.get("forecast_consumption_enabled", True),
            "forecast_feed_in_enabled": entry.data.get("forecast_feed_in_enabled", False),
            # The card reads one direction-specific gross monthly advance.
            # Feed-in payouts are stored separately from consumption advances.
            "monthly_advance_gross": gross_from_net(
                entry.data.get(
                    "feed_in_monthly_advance"
                    if self._source == entry.data.get(CONF_FEED_IN_ENTITY)
                    else CONF_MONTHLY_ADVANCE,
                    0,
                ),
                entry.data.get(CONF_VAT_RATE, 19),
            ),
            "bookings": [b for b in entry.data.get("bookings", []) if b.get("direction") == ("consumption" if self._source == entry.data.get(CONF_CONSUMPTION_ENTITY) else "feed_in")],
            "billing_start": entry.data.get(CONF_BILLING_START),
            "billing_end": entry.data.get(CONF_BILLING_END),
        }
        if (
            entry.data.get(CONF_FEED_IN_ENTITY)
            or entry.data.get(CONF_FEED_IN_POWER_ENTITY)
        ):
            self._attr_extra_state_attributes.update(
                {
                    "feed_in_price_net_ct_kwh": entry.data.get(
                        CONF_FEED_IN_PRICE_NET, 0
                    ),
                    "feed_in_price_gross_ct_kwh": gross_from_net(
                        entry.data.get(CONF_FEED_IN_PRICE_NET, 0),
                        entry.data.get(CONF_VAT_RATE, 19),
                    ),
                }
            )

    async def async_added_to_hass(self) -> None:
        """Subscribe to the selected source entity."""
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        self._copy_source_state()
        self._live_updates = LatestUpdate(LIVE)
        self.async_on_remove(self._live_updates.close)
        self._published_live = self._live_signature()
        self._last_live = self._published_live
        _bind_epoch_runtime(self)
        if self._billing_data is not None:
            self._billing_energy_task = None
            self._billing_energy_request = None
            self._billing_energy_ticket = object()
            self.async_on_remove(self._close_billing_energy)
            _subscribe_epoch_accounting(self, self._invalidate_billing_energy)
            self.async_on_remove(async_track_time_change(
                self.hass, self._billing_energy_midnight, hour=0, minute=0, second=0))
            self._request_billing_energy()
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, list(dict.fromkeys([self._source, *(source for source in self._power_sources if source)])), self._async_source_changed
            )
        )

    @callback
    def _async_source_changed(self, event) -> None:
        """Update the mirror when its source changes."""
        self._copy_source_state()
        signature = self._live_signature()
        previous = self._last_live
        self._last_live = signature
        if signature == previous:
            return
        if signature == self._published_live:
            self._live_updates.cancel()
            return
        urgent = (signature[1:3] != previous[1:3] or is_manual_source(self._source)
                  or (not self._power_sources and previous[0] is not None
                      and signature[0] is not None and signature[0] < previous[0]))
        if urgent and self._billing_data is not None:
            self._clear_billing_energy()
        self._live_updates.request(self._publish_live, immediate=urgent)

    def _live_signature(self):
        """Compare relevant normalized values, including paired power display."""
        attrs = self._attr_extra_state_attributes
        return (self._attr_native_value, attrs.get("source_status"), attrs.get("source_unit"),
                attrs.get("vm_power_display"), attrs.get("vm_power_comparison"),
                attrs.get("vm_observed_at") if is_manual_source(self._source) else None)

    def _publish_live(self):
        self._published_live = self._last_live
        if self._billing_data is not None and self._attr_extra_state_attributes.get("vm_billing_energy_reading") != self._attr_native_value:
            self._clear_billing_energy()
        # Raw state must be observable before any billing-period computation.
        self.async_write_ha_state()
        if self._billing_data is not None:
            self._request_billing_energy()

    def _clear_billing_energy(self):
        self._billing_energy_ticket = object()
        self._billing_energy_request = None
        attrs = self._attr_extra_state_attributes
        for key in ("vm_billing_energy_kwh", "vm_billing_energy_reading",
                    "vm_billing_energy_start", "vm_billing_energy_end"):
            attrs.pop(key, None)

    def _close_billing_energy(self):
        self._clear_billing_energy()
        if self._billing_energy_task is not None:
            self._billing_energy_task.cancel()

    @callback
    def _billing_energy_midnight(self, _now):
        self._invalidate_billing_energy()

    def _invalidate_billing_energy(self):
        """Clear outdated derived data on a new period or register generation."""
        self._clear_billing_energy()
        # Do not publish a staged raw reading before its own deadline.
        if self._live_signature() == self._published_live:
            self.async_write_ha_state()
            self._request_billing_energy()

    def _request_billing_energy(self):
        """One latest quantity job per direction; no balance or Recorder dependency."""
        if self._attr_native_value is None or self._live_updates.closed:
            return
        runtime = self._epoch_runtime
        if runtime is not None and not runtime.ready:
            return
        data = self._billing_data
        generation = runtime.generation if runtime is not None else None
        if runtime is not None and runtime.special:
            data = {**data, "vm_live_epoch_context": runtime.calculation_context()}
        state = measurement_state(self.hass, self._source)
        current = reading_from_state(state)
        if current is None or float(current) != self._published_live[0]:
            return
        observed = observation_time(state) if is_manual_source(self._source) else None
        self._billing_energy_request = (self._billing_energy_ticket, generation,
                                        data, current, dt_util.now(), observed)
        if self._billing_energy_task is None or self._billing_energy_task.done():
            self._billing_energy_task = self.hass.async_create_background_task(
                self._async_billing_energy(), f"vm billing energy {self._entry_id}/{self._direction}")

    async def _async_billing_energy(self):
        try:
            while self._billing_energy_request is not None and not self._live_updates.closed:
                ticket, generation, data, current, now, observed = self._billing_energy_request
                self._billing_energy_request = None
                attrs = await self.hass.async_add_executor_job(
                    _billing_energy_snapshot, data, self._entry_id, self._direction, current, now, observed)
                runtime = self._epoch_runtime
                if (ticket is not self._billing_energy_ticket or self._live_updates.closed
                        or (runtime is not None and (not runtime.ready or runtime.generation != generation))
                        or self._billing_energy_request is not None or now.date() != dt_util.now().date()):
                    continue
                target = self._attr_extra_state_attributes
                changed = any(target.get(key) != value for key, value in attrs.items())
                target.update(attrs)
                # If a newer raw reading is waiting, its publication carries
                # this derived result; never bypass the raw reading's gate.
                if changed and self._live_signature() == self._published_live:
                    self.async_write_ha_state()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Abrechnungsmenge konnte nicht aktualisiert werden (%s/%s)",
                              self._entry_id, self._direction)
        finally:
            self._billing_energy_task = None

    @callback
    def _epoch_evidence_changed(self, event):
        self._epoch_runtime.request_refresh(event)

    def _copy_source_state(self) -> None:
        """Publish a normalized state without inventing fallback values."""
        state = measurement_state(self.hass,self._source)
        attrs = self._attr_extra_state_attributes
        if self._billing_data is not None:
            for key in ("vm_current_reading_source", "vm_current_reading_date", "vm_observed_at"):
                attrs.pop(key, None)
        if self._power_sources:
            consumption, feed = (power_from_state(measurement_state(self.hass, source)) if source else None for source in self._power_sources)
            feed, comparison = power_display(consumption, feed)
            display = feed if self._attr_extra_state_attributes["vm_role"] == "feed_in_power" else consumption
            self._attr_extra_state_attributes.update(vm_power_display=float(display) if display is not None else None, vm_power_comparison=comparison)
        if state is None or state.state in ("unknown", "unavailable"):
            self._attr_native_value = None
            self._attr_extra_state_attributes["source_status"] = (
                "missing" if state is None else state.state
            )
            return
        role = self._attr_extra_state_attributes.get("vm_role", "")
        is_power = role.endswith("_power")
        value = power_from_state(state) if is_power else reading_from_state(state)
        self._attr_extra_state_attributes["source_unit"] = state.attributes.get("unit_of_measurement")
        self._attr_native_value = float(value) if value is not None else None
        if value is None:
            self._attr_extra_state_attributes["source_status"] = "invalid"
            return
        if self._billing_data is not None:
            if is_manual_source(self._source):
                stamp = observation_time(state)
                now = dt_util.now()
                if stamp is None or stamp > now:
                    self._attr_native_value = None
                    attrs["source_status"] = "invalid"
                    return
                stamp = stamp.astimezone(now.tzinfo)
                attrs.update(vm_current_reading_source="manual", vm_current_reading_date=stamp.date().isoformat(),
                             vm_observed_at=stamp.isoformat())
            else:
                attrs["vm_current_reading_source"] = "automatic"
        attrs["source_status"] = "ok"


def _billing_energy_snapshot(data, entry_id, direction, current, now, observed=None):
    """Pure quantity snapshot using the exact settlement boundary/epoch engine.

    This path deliberately skips tariffs' monetary arithmetic, booking sums
    and payment planning; it requires the same evidence for the energy spans.
    """
    from datetime import date
    from .pricing import billing_window
    from .settlement import pending_live_period
    from .settlement_report import live_settlement_line
    empty = dict(vm_billing_energy_kwh=None, vm_billing_energy_reading=None,
                 vm_billing_energy_start=None, vm_billing_energy_end=None)
    try:
        if (current is None or direction in data.get("vm_contract_reset_unassigned", [])
                or pending_live_period(data, direction, now.date())
                or data.get(f"scheduled_{direction}_baseline_missing")):
            return empty
        period_data = dict(data)
        if not any(period_data.get(key) for key in ("billing_period_months", "billing_period_end", "billing_end", "contract_end")):
            period_data["billing_period_months"] = 12
        start, end = billing_window(period_data, direction, date.max)
        if (start is None or not start <= now.date() <= end or
                (observed is not None and (observed > now or observed.astimezone(now.tzinfo).date() < start))):
            return empty
        line = live_settlement_line(data, entry_id, direction, current, start, now.date(),
                                    as_of=now, energy_only=True)
        return dict(vm_billing_energy_kwh=float(Decimal(line["energy_kwh"])),
                    vm_billing_energy_reading=float(current), vm_billing_energy_start=start.isoformat(),
                    vm_billing_energy_end=end.isoformat())
    except (MissingBillingData, TypeError, ValueError, ArithmeticError, KeyError, IndexError):
        return empty


def _daily_sensor_display_name(direction: str) -> str:
    """Return a device-view-safe name that is not reduced to only '(heute)' by HA."""
    if direction == "consumption":
        return "TagesVerbrauch"
    if direction == "feed_in":
        return "TagesEinspeisung"
    raise ValueError(f"Unsupported daily energy direction: {direction}")


def _daily_initial_baseline(current: float | None) -> tuple[float | None, bool]:
    """Use a real current reading as a disclosed partial-day baseline if needed."""
    if current is None or current < 0 or current == float("inf"):
        return None, False
    return float(current), True


def _is_legacy_daily_entity_name(name: str | None, original_name: str | None = None) -> bool:
    """Identify only known generated placeholders; retain deliberate user names."""
    legacy_names = {
        "(heute)", "heute", "(today)", "today",
        "verbrauch (heute)", "einspeisung (heute)",
        "tagesverbrauch (heute)", "tages-einspeisung (heute)",
    }
    current = (name or "").strip().casefold()
    original = (original_name or "").strip().casefold()
    return current in legacy_names or (name is None and original in legacy_names)


def _daily_energy_delta(current: float | None, baseline: float | None) -> float | None:
    """Return a non-negative daily counter delta; reject missing/reset values."""
    if current is None or baseline is None:
        return None
    delta = current - baseline
    return round(delta, 3) if delta >= 0 else None


def _infer_daily_baseline_from_statistics(current_reading: float, statistic_points: list[tuple[object, float]]) -> float | None:
    """Infer the cumulative meter baseline from valid same-day statistics sums."""
    valid = [(stamp, value) for stamp, value in statistic_points
             if stamp is not None and value is not None and value >= 0]
    valid.sort(key=lambda item: item[0])
    if len(valid) < 2 or current_reading is None or current_reading < 0:
        return None
    daily_delta = valid[-1][1] - valid[0][1]
    if daily_delta < 0:
        return None
    baseline = current_reading - daily_delta
    return baseline if baseline >= 0 else None


async def _async_load_central_meter_reset(hass, meter_id: str, direction: str):
    """Recover the latest documented reset for one logical meter/direction.

    Check independent sources even if a central record exists: a stale or
    malformed record must not suppress valid evidence. Calendar period starts
    are not reset timestamps. One failed source must not hide another.
    """
    key = f"{DOMAIN}_meter_reset_{meter_id}_{direction}"
    matches = []
    initial_candidates = []
    central_stamp = None
    try:
        payload = await Store(hass, 1, key).async_load()
        if isinstance(payload, dict):
            central_stamp = latest_reset_timestamp(payload.get("last_reset_at"))
            matches.append(central_stamp)
    except Exception:  # noqa: BLE001 - other sources can still recover the metadata.
        _LOGGER.exception("VerbrauchsMonitor: zentralen Rücksetzzeitpunkt konnte nicht gelesen werden (%s/%s)", meter_id, direction)
    try:
        history = await Store(hass, 1, f"{DOMAIN}_period_reset_history").async_load()
        entries = history.get("entries", []) if isinstance(history, dict) else []
        for record in entries if isinstance(entries, list) else []:
            if not isinstance(record, dict) or record.get("status") != "completed":
                continue
            created_at = latest_reset_timestamp(record.get("created_at"))
            selections = record.get("selections")
            if created_at is None or not isinstance(selections, list):
                continue
            for selection in selections:
                if (isinstance(selection, dict)
                        and str(selection.get("meter_id")) == str(meter_id)
                        and selection.get("direction") == direction):
                    matches.append(created_at)
    except Exception:  # noqa: BLE001 - independent period stores remain usable.
        _LOGGER.exception("VerbrauchsMonitor: Rücksetz-Historie konnte nicht gelesen werden (%s/%s)", meter_id, direction)
    for period in ("daily", "week", "month", "year"):
        try:
            row = await Store(hass, 1, f"{DOMAIN}_{period}_{meter_id}_{direction}").async_load()
            if isinstance(row, dict):
                matches.append(row.get("last_reset_at"))
                # Older releases recorded the actual first partial baseline but
                # not the common tracking timestamp. Never use calendar boundaries.
                if (row.get("partial_day") or row.get("partial")) and parse_reading(row.get("baseline")) is not None:
                    candidate = latest_reset_timestamp(row.get("period_start_at"))
                    if candidate:
                        initial_candidates.append(candidate)
        except Exception:  # noqa: BLE001 - one unreadable period must not hide the others.
            _LOGGER.exception("VerbrauchsMonitor: Rücksetzzeitpunkt konnte nicht aus Periodenspeicher gelesen werden (%s/%s/%s)", meter_id, direction, period)
    stamp = latest_reset_timestamp(*matches)
    if stamp is None and initial_candidates:
        from datetime import datetime, timezone
        def instant(value):
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        stamp = min(initial_candidates, key=instant)
    if stamp is not None and stamp != central_stamp:
        try:
            await Store(hass, 1, key).async_save({"last_reset_at": stamp, "source": "period_reset_history"})
        except Exception:  # noqa: BLE001 - retain usable evidence even if repair cannot be saved.
            _LOGGER.exception("VerbrauchsMonitor: wiederhergestellter Rücksetzzeitpunkt konnte nicht gespeichert werden (%s/%s)", meter_id, direction)
    return stamp


async def _async_initial_meter_reset(entity):
    """Share one reset lookup among the four period entities in this setup.

    This cache belongs to one freshly constructed logical meter and is never
    used by runtime reset operations or carried across an integration reload.
    """
    cache = getattr(entity, "_startup_reset_cache", None)
    lock = getattr(entity, "_startup_reset_lock", None)
    if cache is None or lock is None:
        return latest_reset_timestamp(await _async_load_central_meter_reset(entity.hass, entity._entry_id, entity._direction),
            entity._data.get("period_reset_evidence", {}).get(entity._direction))
    async with lock:
        if entity._direction not in cache:
            cache[entity._direction] = await _async_load_central_meter_reset(entity.hass, entity._entry_id, entity._direction)
        return latest_reset_timestamp(cache[entity._direction],
            entity._data.get("period_reset_evidence", {}).get(entity._direction))


def _note_first_period_measurement(entity):
    """Set the shared start once on the first valid measurement of a new direction.

    No calendar rollover or physical exchange may create a replacement stamp.
    The first period save persists it; other period sensors share the startup cache.
    """
    if not getattr(entity, "_tracking_can_initialize", False):
        return
    if not entity._ready or entity._current is None:
        return
    cache = getattr(entity, "_startup_reset_cache", None)
    stamp = latest_reset_timestamp(entity._last_reset_at, cache.get(entity._direction) if cache is not None else None)
    if stamp is None:
        stamp = dt_util.now().isoformat()
    entity._last_reset_at = stamp
    if cache is not None:
        cache[entity._direction] = stamp
    entity._tracking_can_initialize = False


def _schedule_sensor_restore(entity, coroutine, label, priority=20, *, identity=None):
    """Enqueue startup work without awaiting it; cancel on entity removal."""
    queue = getattr(entity, "_vm_startup_queue", None)
    if queue is not None:
        entity.async_on_remove(queue.submit(identity or label, priority, coroutine, label=label))
        return
    # Compatibility for individually constructed entities/test fixtures.
    async def restore():
        started = monotonic()
        try:
            details = await coroutine()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Initialisierung fehlgeschlagen (%s)", label)
        else:
            if _LOGGER.isEnabledFor(logging.DEBUG):
                phases = ""
                if isinstance(details, dict):
                    phases = "; " + ", ".join(f"{name} {duration:.2f} s" for name, duration in details.items())
                _LOGGER.debug("VerbrauchsMonitor: Hintergrundinitialisierung %s dauerte %.2f s%s",
                              label, monotonic() - started, phases)
    hass = entity.hass or getattr(getattr(entity, "platform", None), "hass", None)
    task = hass.async_create_background_task(restore(), f"vm restore {label}")
    entity.async_on_remove(task.cancel)


def _publish_restored_meter(entity, initial_state):
    """Catch up with live changes that happened during the historical lookup."""
    state = entity.hass.states.get(entity._source) if entity._source else None
    if state is not None and state is not initial_state and not _is_transient_unavailable_state(state):
        entity._changed(SimpleNamespace(data={"new_state": state}))
    entity.async_write_ha_state()


def _bind_epoch_runtime(entity):
    """Share one direct acquisition subscription across enabled consumers.

    Disabled mirror entities must not prevent accounting or period sensors
    from initializing. Register the source listener before the startup gate
    opens; release it only after the last consumer is removed.
    """
    runtime = getattr(entity, "_epoch_runtime", None)
    if runtime is None:
        return
    if getattr(runtime, "_vm_entry_owned", False):
        return
    from .operational_epochs import EVIDENCE_CHANGED
    hass = entity.hass or getattr(entity.platform, "hass", None)
    users = getattr(runtime, "_vm_users", None)
    if users is None:
        users = runtime._vm_users = set()
    if entity in users:
        return
    if not users:
        runtime.closed = False
        runtime.ready = False
        runtime.started = False
        runtime._refresh_requested = True
        source = runtime.meter[f"{runtime.direction}_entity"]
        @callback
        def changed(event):
            runtime.observe(event.data.get("new_state"))
        runtime._vm_unsubscribe = [
            async_track_state_change_event(hass, [source], changed),
            hass.bus.async_listen(EVIDENCE_CHANGED, runtime.request_refresh),
        ]
        runtime.observe(measurement_state(hass, source))
        label = f"{runtime.meter['id']}/{runtime.direction}/register_epochs"
        queue = getattr(entity, "_vm_startup_queue", None)
        if queue is not None:
            runtime._vm_cancel_start = queue.submit(label, 0, runtime.async_start)
        else:
            task = hass.async_create_background_task(runtime.async_start(), f"vm restore {label}")
            runtime._vm_cancel_start = task.cancel
    users.add(entity)
    def detach():
        users.discard(entity)
        if not users:
            runtime.close()
            runtime._vm_cancel_start()
            for unsubscribe in runtime._vm_unsubscribe:
                unsubscribe()
    entity.async_on_remove(detach)


def _subscribe_epoch_accounting(entity, refresh):
    runtime = getattr(entity, "_epoch_runtime", None)
    if runtime is None:
        return
    from .operational_epochs import RUNTIME_CHANGED
    @callback
    def changed(event):
        if runtime.matches(event):
            refresh()
    entity.async_on_remove(entity.hass.bus.async_listen(RUNTIME_CHANGED, changed))



async def _restore_local_period_anchor(entity, key, start, *, daily):
    """Restore an exact or explicitly partial period from the own archive.

    The entry-owned runtime only exists in actual automatic acquisition; legacy
    standalone/manual paths retain their existing handling. Never manufacture a
    midnight value from a later observation.
    """
    runtime = getattr(entity, '_epoch_runtime', None)
    if runtime is None or not getattr(runtime, '_vm_entry_owned', False):
        return False
    try:
        from .database import archived_period_anchor
        from .operational_epochs import stamp
        from .backup_gate import async_database_job
        row = await async_database_job(entity.hass, archived_period_anchor,
            entity.hass, runtime.meter, runtime.direction, start, dt_util.now())
    except (ImportError, AttributeError, OSError):
        return False
    except (ValueError, KeyError, TypeError, ArithmeticError):
        # Do not let Recorder pick a side of a contradictory local anchor.
        entity._ready = False
        return True
    if row is None:
        return False
    at, value = row
    value = float(value)
    if entity._last_current is not None and value < entity._last_current and not runtime.special:
        return False
    entity._baseline = value
    entity._period_start_at = at
    entity._offset = 0.0
    entity._ready = True
    if daily:
        entity._baseline_date = key
        entity._baseline_partial = stamp(at) != stamp(start)
        await entity._save_baseline()
    else:
        entity._period_key = key
        entity._partial = stamp(at) != stamp(start)
        await entity._save()
    return True

def _independent_period_capture(entity):
    """Only throttle derived checkpoints if an entry-owned raw archive exists."""
    runtime = getattr(entity, "_epoch_runtime", None)
    return bool(runtime and getattr(runtime, "_vm_entry_owned", False)
                and runtime.ready and not getattr(runtime, "_capture_error", None))


def _derived_updates(entity):
    """Separate calendar publication deadlines from source capture."""
    if not hasattr(entity, "_derived_updates"):
        entity._derived_updates = LatestUpdate(LONG_PERIOD if hasattr(entity, "_period") else DAILY)
        entity.async_on_remove(entity._derived_updates.close)
    return entity._derived_updates


def _subscribe_epoch_period(entity):
    runtime = getattr(entity, "_epoch_runtime", None)
    if runtime is None:
        return
    from .operational_epochs import RUNTIME_CHANGED

    @callback
    def refresh(event):
        if runtime.matches(event):
            entity._changed(SimpleNamespace(data={"new_state": measurement_state(entity.hass, entity._source)}))
    entity.async_on_remove(entity.hass.bus.async_listen(RUNTIME_CHANGED, refresh))
    def remove():
        task = getattr(entity, "_epoch_calculation_task", None)
        if task is not None:
            task.cancel()
    entity.async_on_remove(remove)
    _epoch_period_update(entity, measurement_state(entity.hass, entity._source))


def _epoch_period_update(entity, state):
    """Coalesce evidence-backed period calculations; never publish a guessed delta."""
    runtime = getattr(entity, "_epoch_runtime", None)
    if runtime is None:
        return False
    runtime.observe(state)
    if not runtime.special:
        if getattr(entity, "_epoch_signature", None) is not None:
            _derived_updates(entity).cancel()
            entity._epoch_ticket = None
            entity._epoch_signature = None
            entity._epoch_calculation_request = None
        return False
    from .meter_readings import timestamped_sample
    from .operational_epochs import stamp
    sample = timestamped_sample(state, runtime.meter, runtime.direction)
    now = dt_util.now()
    daily = not hasattr(entity, "_period")
    key = now.date().isoformat() if daily else _period_key_and_start(now, entity._period)[0]
    valid = (runtime.ready and sample is not None and not getattr(entity, "_legacy_unit_blocked", False)
             and dt_util.as_local(stamp(sample["at"])).date().isoformat() >= key)
    signature = (getattr(runtime, "generation", None), key, valid,
                 Decimal(str(sample["value"])) if valid else None)
    previous = getattr(entity, "_epoch_signature", None)
    if signature == previous:
        return True
    entity._epoch_signature = signature
    urgent = previous is None or previous[:3] != signature[:3] or (valid and signature[3] < previous[3])
    if urgent:
        entity._epoch_ticket = object()
        _derived_updates(entity).cancel()
        entity._epoch_calculation_request = None
        entity._epoch_value = None
    if not valid:
        entity.async_write_ha_state()
        return True
    _derived_updates(entity).request(
        lambda: _calculate_epoch_period(entity, state, sample, key, daily, runtime, signature),
        immediate=urgent)
    return True


def _calculate_epoch_period(entity, state, sample, key, daily, runtime, signature):
    """Compute only a current, validated sample. Never re-observe delayed samples."""
    from .operational_epochs import period_energy_from_context
    if not runtime.ready or runtime.generation != signature[0] or not runtime.special:
        return
    now = dt_util.now()
    if key != (now.date().isoformat() if daily else _period_key_and_start(now, entity._period)[0]):
        return
    key_attr = "_baseline_date" if daily else "_period_key"
    save = entity._save_baseline if daily else entity._save
    if getattr(entity, key_attr) != key:
        setattr(entity, key_attr, key)
        entity._baseline = float(sample["value"])
        entity._current = entity._last_current = entity._baseline
        entity._period_start_at = sample["at"]
        entity._offset = 0.0
        entity._ready = True
        if daily:
            entity._baseline_partial = True
        else:
            entity._partial = True
        if not daily:
            entity.hass.async_create_task(save())
    # Persist the actual latest raw sample for restart-safe drop capture. Do
    # not rebase the period or discard an unresolved decrease.
    if daily:
        entity._current = entity._last_current = float(sample["value"])
        entity._remember_sample(state)
        entity.hass.async_create_task(save())
    if not entity._ready or entity._baseline is None or not entity._period_start_at:
        entity.async_write_ha_state()
        return True
    entity._epoch_calculation_request = (entity._epoch_ticket, runtime.generation, runtime.calculation_context(),
        entity._period_start_at, sample["at"], entity._baseline, sample["value"], entity._offset)

    async def calculate():
        while entity._epoch_calculation_request is not None:
            request = entity._epoch_calculation_request
            entity._epoch_calculation_request = None
            ticket, generation, *args = request
            value = await entity.hass.async_add_executor_job(period_energy_from_context, *args)
            if (runtime.ready and runtime.special and generation == runtime.generation
                    and ticket is entity._epoch_ticket and entity._epoch_calculation_request is None
                    and not entity._derived_updates.closed):
                entity._epoch_value = None if value is None else round(float(value), 6)
                entity.async_write_ha_state()
    task = getattr(entity, "_epoch_calculation_task", None)
    if task is None or task.done():
        entity._epoch_calculation_task = entity.hass.async_create_task(calculate())


def _wait_for_legacy_unit(entity, stored):
    """Defer restoring old baselines until the first usable source metadata."""
    entity._ready = False
    entity._last_reset_at = latest_reset_timestamp(stored.get("last_reset_at"),
        entity._data.get("period_reset_evidence", {}).get(entity._direction))
    cancel = None

    def unsubscribe():
        nonlocal cancel
        if cancel is not None:
            remove_listener, cancel = cancel, None
            remove_listener()

    @callback
    def resume(event):
        if legacy_period_unit_pending(stored, event.data.get("new_state")):
            return
        unsubscribe()
        task = entity.hass.async_create_task(entity._async_restore_startup())
        entity.async_on_remove(task.cancel)
    cancel = async_track_state_change_event(entity.hass, [entity._source], resume)
    entity.async_on_remove(unsubscribe)
    entity.async_write_ha_state()


class VerbrauchsMonitorDailyEnergySensor(SensorEntity):
    """Daily energy delta from a cumulative meter, with a persistent midnight baseline."""

    _attr_has_entity_name = False
    _attr_native_unit_of_measurement = "kWh"
    _attr_suggested_display_precision = 3
    # A daily cumulative energy value may reset at local midnight.
    # total_increasing is the supported energy state class; HA detects the reset.
    _attr_state_class = "total_increasing"
    _attr_device_class = "energy"
    _attr_icon = "mdi:counter"
    _attr_should_poll = False

    def __init__(self, entry, direction: str) -> None:
        self._data = direction_meter_data(entry.data, direction)
        self._startup_reset_cache = getattr(entry, "vm_reset_cache", None)
        self._startup_reset_lock = getattr(entry, "vm_reset_lock", None)
        self._entry_id = entry.entry_id
        self._direction = direction
        self._epoch_runtime = getattr(entry, "vm_epoch_runtime", {}).get(direction)
        self._source = entry.data.get(CONF_CONSUMPTION_ENTITY if direction == "consumption" else CONF_FEED_IN_ENTITY)
        name = entry.data.get(CONF_METER_NAME, "Stromzähler")
        slug = slugify_meter_name(name)
        self._attr_unique_id = f"{entry.entry_id}_{slug}_{direction}_today"
        role = "consumption_today" if direction == "consumption" else "feed_in_today"
        self._attr_suggested_object_id = meter_entity_object_ids(name)[role]
        # Avoid the device-name prefix: HA strips matching prefixes in device views.
        self._attr_name = _daily_sensor_display_name(direction)
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": name,
            "manufacturer": "Muschelschubser26 & ChatGPT",
            "model": "VerbrauchsMonitor",
        }
        self._store = None
        self._baseline = None
        self._baseline_date = None
        self._period_start_at = None
        self._last_reset_at = None
        self._current = None
        self._ready = False
        self._baseline_partial = False
        self._offset = 0.0
        self._last_current = None
        self._last_valid_sample = None
        self._prior_valid_sample = None

    async def async_added_to_hass(self):
        """Restore baseline and subscribe to source and local-midnight events."""
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        _bind_epoch_runtime(self)
        # R155 initially registered the entity with an abbreviated registry name
        # on some HA versions. Correct only that known generated label; preserve
        # any deliberate user rename.
        from homeassistant.helpers import entity_registry as er
        registry = er.async_get(self.hass)
        registry_entry = registry.async_get(self.entity_id)
        expected_name = _daily_sensor_display_name(self._direction)
        if registry_entry is not None and _is_legacy_daily_entity_name(
            registry_entry.name, getattr(registry_entry, "original_name", None)
        ):
            # Correct only the known legacy generated placeholder. Explicit
            # user-defined names are deliberately left untouched.
            registry.async_update_entity(self.entity_id, name=expected_name)
        _schedule_sensor_restore(self, self._async_restore_startup, f"{self._entry_id}/{self._direction}/day", priority=20)

    async def _async_restore_startup(self):
        """Load persisted state before subscribing or publishing period values."""
        self._store = Store(self.hass, 1, f"{DOMAIN}_daily_{self._entry_id}_{self._direction}")
        stored = await self._store.async_load() or {}
        self._tracking_can_initialize = not stored and not any(
            isinstance(change, dict) and (change.get(f"{self._direction}_reading") is not None
            or change.get(f"new_{self._direction}_start_reading") is not None)
            for change in self._data.get("meter_changes", []))
        self._last_valid_sample = stored.get("last_valid_sample")
        self._prior_valid_sample = stored.get("prior_valid_sample")
        today = dt_util.now().date().isoformat()
        state = measurement_state(self.hass,self._source) if self._source else None
        self._current = self._valid_reading(reading_from_state(state))
        if legacy_period_unit_pending(stored, state):
            _wait_for_legacy_unit(self, stored)
            return
        if legacy_period_unit_ambiguous(stored, state):
            self._legacy_unit_blocked = True
            self._ready = False
            self._last_reset_at = latest_reset_timestamp(await _async_initial_meter_reset(self), stored.get("last_reset_at"))
            _LOGGER.warning("VerbrauchsMonitor: unklare Einheit alter Zeitraumwerte (%s/%s); Rücksetzung nach Prüfung erforderlich", self._entry_id, self._direction)
            self.async_write_ha_state()
            return
        stored, exchange = rebase_period_after_exchange(
            stored, self._data.get("meter_changes", []), self._direction, "date", today)
        self._applied_exchange_ids = stored.get("applied_exchange_ids", [])
        self._baseline = self._valid_reading(stored.get("baseline"))
        self._baseline_date = stored.get("date")
        self._period_start_at = stored.get("period_start_at") or (f"{self._baseline_date}T00:00:00" if self._baseline_date else None)
        # The tracking timestamp belongs to the logical meter/direction, not today's baseline.
        self._last_reset_at = latest_reset_timestamp(await _async_initial_meter_reset(self), stored.get("last_reset_at"))
        stored_last = self._valid_reading(stored.get("last_current"))
        if stored_last is None:
            stored_last = self._baseline
        self._last_current = stored_last
        if self._current is not None and stored_last is not None and self._current < stored_last:
            if not self._confirmed_meter_change(stored_last):
                _LOGGER.warning("VerbrauchsMonitor: rückläufiger Startwert ignoriert (%s): %s < %s", self._source, self._current, stored_last)
                self._current = stored_last
        if stored.get("date") == today and self._valid_reading(stored.get("baseline")) is not None:
            self._baseline = float(stored["baseline"])
            self._baseline_date = today
            self._baseline_partial = bool(stored.get("partial_day", False))
            self._offset = max(0.0, float(stored.get("offset", 0.0) or 0.0))
            self._last_current = self._valid_reading(stored.get("last_current"))
            if self._last_current is None:
                self._last_current = self._valid_reading(stored.get("baseline"))
            self._ready = True
            if self._current is not None and self._last_current is not None and self._current < self._last_current:
                if self._confirmed_meter_change(self._last_current):
                    self._apply_meter_change(self._current, self._last_current)
                    await self._save_baseline()
                else:
                    _LOGGER.warning("VerbrauchsMonitor: rückläufiger Messwert beim Start ignoriert (%s, %s)", self._source, self._current)
                    self._current = self._last_current
            elif self._current is not None:
                self._last_current = self._current
        else:
            await self._restore_midnight_baseline(today)
        if state is not None and self._valid_reading(reading_from_state(state)) == self._current:
            self._remember_sample(state)
            if self._last_valid_sample is not None:
                await self._save_baseline()
        if exchange is not None or (stored and stored.get("measurement_unit") != "kWh" and self._ready and self._current is not None):
            await self._save_baseline()
        if self._source:
            self.async_on_remove(async_track_state_change_event(self.hass, [self._source], self._changed))
        self.async_on_remove(async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=0))
        _subscribe_epoch_period(self)
        _publish_restored_meter(self, state)

    @staticmethod
    def _valid_reading(value):
        """Compatibility float wrapper around the central strict parser."""
        reading = parse_reading(value)
        return float(reading) if reading is not None else None

    def _confirmed_meter_change(self, previous_reading):
        """Delegate meter-change confirmation to the shared validation module."""
        period_start = getattr(self, "_period_key", None) or getattr(self, "_baseline_date", None)
        today = dt_util.now().date()
        # A physical exchange may be entered several days after the reader is
        # moved. Accept only explicitly identified exchange records from the
        # recent past; older unrelated meter-change history cannot confirm a reset.
        from datetime import date, timedelta
        recent = [str(item.get("date", ""))[:10] for item in self._data.get("meter_changes", [])
                  if isinstance(item, dict) and item.get("exchange_id")]
        recent_dates = []
        for value in recent:
            try:
                parsed = date.fromisoformat(value)
                if today - timedelta(days=31) <= parsed <= today:
                    recent_dates.append(parsed)
            except ValueError:
                continue
        if recent_dates:
            period_start = min([date.fromisoformat(str(period_start)[:10])] + recent_dates).isoformat()
        return confirmed_meter_change(
            [item for item in self._data.get("meter_changes", [])
             if item.get(f"new_{self._direction}_start_reading") is None], direction=self._direction,
            period_start=period_start, today=today,
            baseline=self._baseline, previous_reading=previous_reading,
        )

    async def _restore_midnight_baseline(self, today: str):
        """Use a locally captured anchor before optional Recorder recovery; never invent a baseline."""
        if not self._source:
            return
        from datetime import datetime, time
        midnight = dt_util.as_local(datetime.combine(dt_util.now().date(), time.min, tzinfo=dt_util.now().tzinfo))
        if await _restore_local_period_anchor(self, today, midnight, daily=True):
            return
        try:
            from homeassistant.components.recorder import get_instance, history
            recorder_instance = get_instance(self.hass)
            rows = await recorder_instance.async_add_executor_job(
                history.get_significant_states,
                self.hass,
                midnight,
                None,
                [self._source],
                None,
                True,
                False,
                False,
                False,
                False,
            )
            states = rows.get(self._source, []) if isinstance(rows, dict) else []
            from .automatic_readings import meter_mutations, apply_state_overrides
            from .backup_gate import async_database_job
            overrides = await async_database_job(self.hass,meter_mutations,self.hass,{**self._data,"id":self._entry_id},self._direction)
            candidates = [self._valid_reading(value) for _,value in apply_state_overrides(overrides,states,self._source,start=midnight,end=dt_util.now())]
            candidates = [value for value in candidates if value is not None]
            if self._last_current is not None:
                candidates = [value for value in candidates if value >= self._last_current]
            if candidates:
                self._baseline = candidates[0]
                self._baseline_date = today
                self._period_start_at = dt_util.now().isoformat()
                self._baseline_partial = False
                self._ready = True
                await self._save_baseline()
                return
            # Significant-state history can be empty for sources whose changes
            # are represented only in long-term statistics. Reconstruct the
            # midnight baseline from the cumulative statistics sum instead.
            try:
                # Aggregated Recorder statistics cannot be patched by exact
                # local corrections; use the documented partial-day fallback.
                if overrides:
                    raise ValueError("Corrected raw history requires exact observations")
                from homeassistant.components.recorder import statistics
                rows = await recorder_instance.async_add_executor_job(
                    _energy_statistics, statistics.statistics_during_period,
                    self.hass, midnight, dt_util.utcnow(), {self._source},
                    "hour", {"energy": "kWh"}, {"sum"},
                )
                points = [
                    (item.get("start"), self._valid_reading(item.get("sum")))
                    for item in rows.get(self._source, [])
                    if isinstance(item, dict) and item.get("start") is not None
                ]
                current_state = measurement_state(self.hass,self._source)
                current_reading = self._valid_reading(reading_from_state(current_state))
                inferred = _infer_daily_baseline_from_statistics(current_reading, points)
                if inferred is not None:
                    self._baseline = inferred
                    self._baseline_date = today
                    self._period_start_at = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
                    self._baseline_partial = False
                    self._current = current_reading
                    self._ready = True
                    await self._save_baseline()
            except Exception:  # noqa: BLE001, S110 - optional statistics fallback; detailed history and partial baseline follow.
                pass
        except Exception:  # noqa: BLE001, S110 - Recorder is optional; partial baseline below is the documented fallback.
            pass

        # A real current meter reading is a safe partial-day baseline when no
        # midnight history exists. The sensor can then rise from this point;
        # attributes explicitly disclose that earlier usage today is missing.
        if not self._ready:
            baseline, partial = _daily_initial_baseline(self._current)
            if baseline is not None:
                self._baseline = baseline
                self._baseline_date = today
                self._period_start_at = dt_util.now().isoformat()
                self._baseline_partial = partial
                self._ready = True
                await self._save_baseline()

    def _remember_sample(self, state):
        from .meter_readings import timestamped_sample
        sample = timestamped_sample(state, {**self._data, "id": self._entry_id}, self._direction)
        if sample is not None:
            previous = self._last_valid_sample
            if previous:
                from datetime import datetime
                try:
                    if datetime.fromisoformat(previous["at"]).replace(second=0, microsecond=0) < datetime.fromisoformat(sample["at"]).replace(second=0, microsecond=0):
                        self._prior_valid_sample = previous
                except (KeyError, ValueError, TypeError):
                    pass
            self._last_valid_sample = sample

    def _save_baseline(self):
        """Capture the exact observation before scheduling the asynchronous save."""
        _note_first_period_measurement(self)
        return self._store.async_save({
            "date": self._baseline_date,
            "measurement_unit": "kWh",
            "baseline": self._baseline,
            "partial_day": self._baseline_partial,
            "offset": self._offset,
            "last_current": self._last_current,
            "last_valid_sample": self._last_valid_sample,
            "prior_valid_sample": self._prior_valid_sample,
            "period_start_at": self._period_start_at,
            "last_reset_at": self._last_reset_at,
            "applied_exchange_ids": getattr(self, "_applied_exchange_ids", []),
        })

    @callback
    def _changed(self, event):
        state = event.data.get("new_state")
        if _epoch_period_update(self, state):
            self._period_checkpoint_pending = False
            return
        if _is_transient_unavailable_state(state):
            return
        value, status = validate_reading(reading_from_state(state), self._current)
        urgent = (status == "decreased" or not self._ready
                  or self._baseline_date != dt_util.now().date().isoformat()
                  or getattr(self, "_tracking_can_initialize", False))
        if status == "decreased":
            if self._confirmed_meter_change(self._current):
                value = reading_from_state(state)
                self._apply_meter_change(float(value), self._current)
                self._remember_sample(state)
                self.hass.async_create_task(self._save_baseline())
            else:
                _LOGGER.warning("VerbrauchsMonitor: rückläufiger Messwert ignoriert (%s): %s < %s", self._source, state.state, self._current)
                return
        elif status == "accepted":
            if not urgent and self._current == self._last_current == float(value):
                return
            now = dt_util.now()
            today = now.date().isoformat()
            if self._baseline_date != today or not self._ready:
                self._baseline = float(value)
                self._baseline_date = today
                self._period_start_at = now.isoformat()
                self._baseline_partial = True
                self._offset = 0.0
                self._ready = True
            self._current = float(value)
            self._last_current = float(value)
            self._remember_sample(state)
            if urgent or not _independent_period_capture(self):
                self._period_checkpoint_pending = False
                self.hass.async_create_task(self._save_baseline())
            else:
                self._period_checkpoint_pending = True
        else:
            _LOGGER.warning("VerbrauchsMonitor: ungültiger Messwert ignoriert (%s): %r", self._source, state.state if state else None)
            return
        _note_first_period_measurement(self)
        if urgent:
            self._period_checkpoint_pending = False
        _derived_updates(self).request(self._publish_daily, immediate=urgent)

    def _publish_daily(self):
        if getattr(self, "_period_checkpoint_pending", False):
            self._period_checkpoint_pending = False
            self.hass.async_create_task(self._save_baseline())
        self.async_write_ha_state()

    def _apply_meter_change(self, new_reading, last_reading):
        """Close the previous daily meter segment using its recorded end reading."""
        if self._ready and self._baseline is not None:
            end_key = "consumption_reading" if self._direction == "consumption" else "feed_in_reading"
            today = dt_util.now().date().isoformat()
            changes = [item for item in self._data.get("meter_changes", []) if isinstance(item, dict)]
            today_changes = [item for item in changes if str(item.get("date", ""))[:10] == today]
            recent_exchange = [item for item in changes if item.get("exchange_id") and str(item.get("date", ""))[:10] < today]
            if today_changes:
                ends = [self._valid_reading(item.get(end_key)) for item in today_changes]
                ends = [value for value in ends if value is not None]
                end_reading = ends[-1] if ends else last_reading
                if end_reading >= self._baseline:
                    self._offset += end_reading - self._baseline + new_reading
            elif recent_exchange:
                # The exchange happened on an earlier day. Its unmeasured gap
                # must not be fabricated as today's consumption; start a partial
                # day from the first observed reading on the new physical meter.
                self._offset = 0.0
        self._baseline = new_reading
        self._current = new_reading
        self._last_current = new_reading
        self._baseline_partial = True
        self._ready = True

    @callback
    def _midnight(self, now):
        """Start a new daily interval using the current cumulative meter reading."""
        _derived_updates(self).cancel()
        self._period_checkpoint_pending = False
        state = measurement_state(self.hass,self._source) if self._source else None
        if _epoch_period_update(self, state):
            return
        value, status = validate_reading(reading_from_state(state), self._last_current)
        if status == "decreased":
            if self._confirmed_meter_change(self._last_current):
                value = reading_from_state(state)
                self._apply_meter_change(float(value), self._last_current)
            else:
                _LOGGER.warning("VerbrauchsMonitor: rückläufiger Messwert beim Tageswechsel ignoriert (%s)", self._source)
                return
        elif status == "invalid":
            self._ready = False
            _note_first_period_measurement(self)
            self.async_write_ha_state()
            return
        value = float(value)
        self._baseline = value
        self._current = value
        self._last_current = value
        self._remember_sample(state)
        self._offset = 0.0
        self._baseline_date = dt_util.now().date().isoformat()
        self._period_start_at = dt_util.now().isoformat()
        self._baseline_partial = False
        self._ready = True
        self.hass.async_create_task(self._save_baseline())
        _note_first_period_measurement(self)
        self.async_write_ha_state()

    @property
    def native_value(self):
        if getattr(self, "_epoch_runtime", None) is not None and self._epoch_runtime.special:
            return getattr(self, "_epoch_value", None) if self._epoch_runtime.ready else None
        if not self._ready or self._baseline is None or self._current is None:
            return None
        delta = _daily_energy_delta(self._current, self._baseline)
        return None if delta is None else round(self._offset + delta, 6)

    @property
    def extra_state_attributes(self):
        return {
            "source_entity": self._source,
            "direction": self._direction,
            "vm_role": f"{self._direction}_today",
            "meter_id": self._entry_id,
            "card_meter_id": self._entry_id,
            "meter_name": self._data.get(CONF_METER_NAME, "Stromzähler"),
            "card_meter_name": self._data.get(CONF_METER_NAME, "Stromzähler"),
            "meter_status": str(self._data.get("meter_status", "aktiv")).strip().lower(),
            "baseline_date": self._baseline_date,
            "period_start": self._period_start_at or (f"{self._baseline_date}T00:00:00" if self._baseline_date else None),
            "last_reset": self._last_reset_at,
            "last_reset_at": self._last_reset_at,
            "period_start_at": self._period_start_at,
            "period_type": "day",
            "baseline_reading": self._baseline,
            "baseline_available": self._ready,
            "partial_day": self._baseline_partial,
            "daily_value_increases_with_source_counter": True,
            "unavailable_reason": ("legacy_unit_ambiguous" if getattr(self, "_legacy_unit_blocked", False) else None if self._ready else "midnight_baseline_not_recovered"),
        }


def _period_key_and_start(now, period: str):
    """Return the local calendar period key and its timezone-aware start."""
    from datetime import datetime, time, timedelta
    local_now = dt_util.as_local(now)
    if period == "week":
        start_date = local_now.date() - timedelta(days=local_now.date().weekday())
    elif period == "month":
        start_date = local_now.date().replace(day=1)
    elif period == "year":
        start_date = local_now.date().replace(month=1, day=1)
    else:
        raise ValueError(f"Unsupported energy period: {period}")
    start = dt_util.as_local(datetime.combine(start_date, time.min, tzinfo=local_now.tzinfo))
    return start_date.isoformat(), start


class VerbrauchsMonitorPeriodEnergySensor(SensorEntity):
    """Persistent calendar-month/year delta from a cumulative meter reading.

    Period baselines are stored independently for each meter and direction. A
    missed boundary is recovered from Recorder where possible; otherwise the
    sensor starts a disclosed partial period from the first available reading.
    """
    _attr_has_entity_name = False
    _attr_native_unit_of_measurement = "kWh"
    _attr_suggested_display_precision = 3
    _attr_state_class = "total_increasing"
    _attr_device_class = "energy"
    _attr_icon = "mdi:counter"
    _attr_should_poll = False
    # Long calendar periods do not need a state-machine write for every
    # source report; the independent acquisition retains original observations.
    _publication_interval = LONG_PERIOD

    def __init__(self, entry, direction: str, period: str) -> None:
        self._entry_id = entry.entry_id
        self._data = direction_meter_data(entry.data, direction)
        self._startup_reset_cache = getattr(entry, "vm_reset_cache", None)
        self._startup_reset_lock = getattr(entry, "vm_reset_lock", None)
        self._direction = direction
        self._epoch_runtime = getattr(entry, "vm_epoch_runtime", {}).get(direction)
        self._period = period
        self._source = entry.data.get(CONF_CONSUMPTION_ENTITY if direction == "consumption" else CONF_FEED_IN_ENTITY)
        name = entry.data.get(CONF_METER_NAME, "Stromzähler")
        slug = slugify_meter_name(name)
        self._attr_unique_id = f"{entry.entry_id}_{slug}_{direction}_{period}"
        role = f"{direction}_{period}"
        self._attr_suggested_object_id = meter_entity_object_ids(name)[role]
        period_label = {"week": "Wochen", "month": "Monats", "year": "Jahres"}[period]
        self._attr_name = f"{period_label}Verbrauch" if direction == "consumption" else f"{period_label}Einspeisung"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)}, "name": name,
            "manufacturer": "Muschelschubser26 & ChatGPT", "model": "VerbrauchsMonitor",
        }
        self._store = Store(entry.hass, 1, f"{DOMAIN}_{period}_{entry.entry_id}_{direction}") if hasattr(entry, "hass") else None
        self._baseline = None
        self._current = None
        self._period_key = None
        self._period_start_at = None
        self._last_reset_at = None
        self._partial = False
        self._offset = 0.0
        self._last_current = None
        self._ready = False
        self._period_publish_handle = None
        self._period_last_published = None
        self._period_publication_cleanup_registered = False

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        _bind_epoch_runtime(self)
        self._register_period_publication_cleanup()
        _schedule_sensor_restore(self, self._async_restore_startup, f"{self._entry_id}/{self._direction}/{self._period}", priority=20)

    async def _async_restore_startup(self):
        """Load persisted state before subscribing or publishing period values."""
        self._register_period_publication_cleanup()
        self._store = Store(self.hass, 1, f"{DOMAIN}_{self._period}_{self._entry_id}_{self._direction}")
        today_key, period_start = _period_key_and_start(dt_util.now(), self._period)
        state = measurement_state(self.hass,self._source) if self._source else None
        self._current = self._valid_reading(reading_from_state(state))
        stored = await self._store.async_load() or {}
        self._tracking_can_initialize = not stored and not any(
            isinstance(change, dict) and (change.get(f"{self._direction}_reading") is not None
            or change.get(f"new_{self._direction}_start_reading") is not None)
            for change in self._data.get("meter_changes", []))
        if legacy_period_unit_pending(stored, state):
            _wait_for_legacy_unit(self, stored)
            return
        if legacy_period_unit_ambiguous(stored, state):
            self._legacy_unit_blocked = True
            self._ready = False
            self._last_reset_at = latest_reset_timestamp(await _async_initial_meter_reset(self), stored.get("last_reset_at"))
            _LOGGER.warning("VerbrauchsMonitor: unklare Einheit alter Zeitraumwerte (%s/%s); Rücksetzung nach Prüfung erforderlich", self._entry_id, self._direction)
            self.async_write_ha_state()
            return
        stored, exchange = rebase_period_after_exchange(
            stored, self._data.get("meter_changes", []), self._direction, "period", today_key)
        self._applied_exchange_ids = stored.get("applied_exchange_ids", [])
        self._baseline = self._valid_reading(stored.get("baseline"))
        self._period_key = stored.get("period")
        self._period_start_at = stored.get("period_start_at") or (period_start.isoformat() if self._period_key else None)
        self._last_reset_at = latest_reset_timestamp(await _async_initial_meter_reset(self), stored.get("last_reset_at"))
        stored_last = self._valid_reading(stored.get("last_current"))
        if stored_last is None:
            stored_last = self._baseline
        self._last_current = stored_last
        if self._current is not None and stored_last is not None and self._current < stored_last:
            if not self._confirmed_meter_change(stored_last):
                _LOGGER.warning("VerbrauchsMonitor: rückläufiger Startwert ignoriert (%s): %s < %s", self._source, self._current, stored_last)
                self._current = stored_last
        if stored.get("period") == today_key and self._valid_reading(stored.get("baseline")) is not None:
            self._baseline = float(stored["baseline"])
            self._period_key = today_key
            self._partial = bool(stored.get("partial", False))
            self._offset = max(0.0, float(stored.get("offset", 0.0) or 0.0))
            self._last_current = self._valid_reading(stored.get("last_current"))
            if self._last_current is None:
                self._last_current = self._valid_reading(stored.get("baseline"))
            self._ready = True
            if self._current is not None and self._last_current is not None and self._current < self._last_current:
                if self._confirmed_meter_change(self._last_current):
                    self._apply_meter_change(self._current, self._last_current)
                    await self._save()
                else:
                    _LOGGER.warning("VerbrauchsMonitor: rückläufiger Messwert beim Start ignoriert (%s, %s)", self._source, self._current)
                    self._current = self._last_current
            elif self._current is not None:
                self._last_current = self._current
        else:
            await self._restore_period_baseline(today_key, period_start)
        if exchange is not None or (stored and stored.get("measurement_unit") != "kWh" and self._ready and self._current is not None):
            await self._save()
        if self._source:
            self.async_on_remove(async_track_state_change_event(self.hass, [self._source], self._changed))
        # One lightweight check at local midnight; the persisted period key
        # decides whether this sensor actually needs a rollover.
        self.async_on_remove(async_track_time_change(self.hass, self._boundary, hour=0, minute=0, second=0))
        _subscribe_epoch_period(self)
        _publish_restored_meter(self, state)

    @staticmethod
    def _valid_reading(value):
        """Compatibility float wrapper around the central strict parser."""
        reading = parse_reading(value)
        return float(reading) if reading is not None else None

    def _confirmed_meter_change(self, previous_reading):
        """Confirm a current-period or recently backdated physical exchange."""
        period_start = getattr(self, "_period_key", None) or getattr(self, "_baseline_date", None)
        from datetime import date, timedelta
        today = dt_util.now().date()
        recent_dates = []
        for item in self._data.get("meter_changes", []):
            if not isinstance(item, dict) or not item.get("exchange_id"):
                continue
            try:
                changed = date.fromisoformat(str(item.get("date", ""))[:10])
                if today - timedelta(days=31) <= changed <= today:
                    recent_dates.append(changed)
            except ValueError:
                continue
        if recent_dates:
            period_start = min([date.fromisoformat(str(period_start)[:10])] + recent_dates).isoformat()
        return confirmed_meter_change(
            [item for item in self._data.get("meter_changes", [])
             if item.get(f"new_{self._direction}_start_reading") is None], direction=self._direction,
            period_start=period_start, today=today,
            baseline=self._baseline, previous_reading=previous_reading,
        )

    async def _restore_period_baseline(self, period_key, period_start):
        if not self._source:
            return
        if await _restore_local_period_anchor(self, period_key, period_start, daily=False):
            return
        try:
            from homeassistant.components.recorder import get_instance, history
            recorder = get_instance(self.hass)
            rows = await recorder.async_add_executor_job(
                history.get_significant_states, self.hass, period_start, None,
                [self._source], None, True, False, False, False, False,
            )
            from .automatic_readings import meter_mutations, apply_state_overrides
            from .backup_gate import async_database_job
            overrides = await async_database_job(self.hass,meter_mutations,self.hass,{**self._data,"id":self._entry_id},self._direction)
            values = [self._valid_reading(value) for _,value in apply_state_overrides(overrides,rows.get(self._source, []),self._source,start=period_start,end=dt_util.now())]
            values = [value for value in values if value is not None]
            if self._last_current is not None:
                values = [value for value in values if value >= self._last_current]
            if values:
                self._baseline = values[0]
                self._period_key = period_key
                self._period_start_at = period_start.isoformat()
                self._partial = False
                self._ready = True
                await self._save()
                return
        except Exception:  # noqa: BLE001, S110 - unavailable Recorder history; partial-period fallback is used.
            pass
        if self._current is not None:
            self._baseline = self._current
            self._period_key = period_key
            self._period_start_at = dt_util.now().isoformat()
            self._partial = True
            self._ready = True
            await self._save()

    async def _save(self):
        _note_first_period_measurement(self)
        await self._store.async_save({
            "period": self._period_key, "baseline": self._baseline,
            "measurement_unit": "kWh",
            "partial": self._partial, "offset": self._offset,
            "last_current": self._last_current,
            "period_start_at": self._period_start_at,
            "last_reset_at": self._last_reset_at,
            "applied_exchange_ids": getattr(self, "_applied_exchange_ids", []),
        })

    def _register_period_publication_cleanup(self):
        if not self._period_publication_cleanup_registered:
            self.async_on_remove(self._cancel_period_publication)
            self._period_publication_cleanup_registered = True

    @callback
    def _cancel_period_publication(self):
        handle, self._period_publish_handle = self._period_publish_handle, None
        if handle is not None:
            handle.cancel()

    @callback
    def _flush_period_publication(self):
        """Publish the latest in-memory period value, not an old event."""
        self._period_publish_handle = None
        self._period_last_published = asyncio.get_running_loop().time()
        if getattr(self, "_period_checkpoint_pending", False):
            self._period_checkpoint_pending = False
            self.hass.async_create_task(self._save())
        self.async_write_ha_state()

    @callback
    def _publish_period_update(self, *, immediate=False):
        """Coalesce normal HA publications, but never defer a new baseline."""
        loop = asyncio.get_running_loop()
        last = self._period_last_published
        if immediate or last is None or loop.time() >= last + self._publication_interval:
            self._cancel_period_publication()
            self._flush_period_publication()
        elif self._period_publish_handle is None:
            self._period_publish_handle = loop.call_at(
                last + self._publication_interval, self._flush_period_publication)

    @callback
    def _changed(self, event):
        state = event.data.get("new_state")
        if _epoch_period_update(self, state):
            self._period_checkpoint_pending = False
            self._cancel_period_publication()
            self._period_last_published = None
            return
        if _is_transient_unavailable_state(state):
            return
        value, status = validate_reading(reading_from_state(state), self._current)
        if status == "invalid":
            _LOGGER.warning("VerbrauchsMonitor: ungültiger Messwert ignoriert (%s): %r", self._source, state.state if state else None)
            return
        if status == "decreased":
            if self._confirmed_meter_change(self._current):
                value = float(reading_from_state(state))
                current_key, _ = _period_key_and_start(dt_util.now(), self._period)
                if self._period_key != current_key:
                    self._baseline = value
                    self._current = value
                    self._last_current = value
                    self._period_key = current_key
                    self._period_start_at = dt_util.now().isoformat()
                    self._offset = 0.0
                    self._partial = True
                    self._ready = True
                else:
                    self._apply_meter_change(value, self._current)
                self._period_checkpoint_pending = False
                self.hass.async_create_task(self._save())
                _note_first_period_measurement(self)
                self._publish_period_update(immediate=True)
            else:
                _LOGGER.warning("VerbrauchsMonitor: rückläufiger Messwert ignoriert (%s): %s < %s", self._source, state.state, self._current)
            return
        value = float(value)
        current_key, _ = _period_key_and_start(dt_util.now(), self._period)
        if self._period_key != current_key:
            # A boundary may have passed while HA was down or the source was
            # unavailable. Start the new period at the first valid reading.
            self._baseline = value
            self._current = value
            self._last_current = value
            self._period_key = current_key
            self._period_start_at = dt_util.now().isoformat()
            self._offset = 0.0
            self._partial = True
            self._ready = True
            self._period_checkpoint_pending = False
            self.hass.async_create_task(self._save())
            _note_first_period_measurement(self)
            self._publish_period_update(immediate=True)
            return
        # Identical reading reports (e.g. changes to source attributes) do
        # not change this derived snapshot. Raw capture above remains intact.
        if (self._ready and self._baseline is not None and
                self._current == self._last_current == value and
                not getattr(self, "_tracking_can_initialize", False)):
            return
        self._current = value
        self._last_current = value
        initial = not self._ready and self._baseline is None
        if initial:
            key, _ = _period_key_and_start(dt_util.now(), self._period)
            self._baseline = value
            self._period_key = key
            self._period_start_at = dt_util.now().isoformat()
            self._partial = True
            self._ready = True
        first_tracking = getattr(self, "_tracking_can_initialize", False)
        _note_first_period_measurement(self)
        if initial or first_tracking or not _independent_period_capture(self):
            self.hass.async_create_task(self._save())
            self._period_checkpoint_pending = False
        else:
            self._period_checkpoint_pending = True
        self._publish_period_update(immediate=initial or first_tracking)

    def _apply_meter_change(self, new_reading, last_reading):
        """Close the previous meter segment and continue with the replacement."""
        if self._ready and self._baseline is not None:
            end_key = "consumption_reading" if self._direction == "consumption" else "feed_in_reading"
            from datetime import date as date_type
            today = dt_util.now().date()
            candidates = []
            for change in self._data.get("meter_changes", []):
                try:
                    change_date = date_type.fromisoformat(str(change.get("date", ""))[:10])
                    end_reading = self._valid_reading(change.get(end_key))
                    period_start_date = date_type.fromisoformat(self._period_key) if self._period_key else today
                    if period_start_date <= change_date <= today and end_reading is not None:
                        candidates.append((change_date, end_reading))
                except (TypeError, ValueError):
                    continue
            end_reading = sorted(candidates, key=lambda item: item[0])[-1][1] if candidates else None
            if end_reading is not None and end_reading >= self._baseline:
                self._offset += end_reading - self._baseline + new_reading
            else:
                exchange_before_period = False
                for change in self._data.get("meter_changes", []):
                    if not isinstance(change, dict) or not change.get("exchange_id"):
                        continue
                    try:
                        changed = date_type.fromisoformat(str(change.get("date", ""))[:10])
                    except (TypeError, ValueError):
                        continue
                    if changed < period_start_date:
                        exchange_before_period = True
                        break
                if exchange_before_period:
                    # The physical exchange predates this calendar period. Its
                    # missing interval must not be carried into the new period.
                    self._offset = 0.0
        self._baseline = new_reading
        self._current = new_reading
        self._last_current = new_reading
        self._partial = True
        self._ready = True

    @callback
    def _boundary(self, now):
        """Apply a calendar rollover once, without invalidating a sensor.

        If the source has no valid value at midnight, keep the last persisted
        state. The first later valid source update establishes the new baseline.
        """
        state = measurement_state(self.hass,self._source) if self._source else None
        if _epoch_period_update(self, state):
            self._period_checkpoint_pending = False
            self._cancel_period_publication()
            self._period_last_published = None
            return
        value, status = validate_reading(reading_from_state(state), self._last_current)
        key, _ = _period_key_and_start(dt_util.now(), self._period)
        if status == "decreased":
            if not self._confirmed_meter_change(self._last_current):
                _LOGGER.warning("VerbrauchsMonitor: rückläufiger Messwert beim Periodenwechsel ignoriert (%s)", self._source)
                return
            value = reading_from_state(state)
        elif status == "invalid":
            return
        value = float(value)
        if key == self._period_key:
            return
        if value is None:
            # Do not erase the old baseline or mark the entity unavailable.
            # _changed() will complete the rollover on the next valid reading.
            return
        self._baseline = value
        self._current = value
        self._last_current = value
        self._period_key = key
        self._period_start_at = dt_util.now().isoformat()
        self._partial = False
        self._offset = 0.0
        self._ready = True
        self._period_checkpoint_pending = False
        self.hass.async_create_task(self._save())
        _note_first_period_measurement(self)
        self._publish_period_update(immediate=True)

    @property
    def native_value(self):
        if getattr(self, "_epoch_runtime", None) is not None and self._epoch_runtime.special:
            return getattr(self, "_epoch_value", None) if self._epoch_runtime.ready else None
        if not self._ready or self._baseline is None or self._current is None or self._current < self._baseline:
            return None
        return round(self._offset + self._current - self._baseline, 6)

    @property
    def extra_state_attributes(self):
        return {"source_entity": self._source, "direction": self._direction, "period": self._period,
                "vm_role": f"{self._direction}_{self._period}",
                "period_type": self._period,
                "period_start": self._period_start_at or (self._period_key if self._period_key else None),
                "last_reset": self._last_reset_at,
                "last_reset_at": self._last_reset_at,
                "period_start_at": self._period_start_at,
                "period_key": self._period_key, "baseline_reading": self._baseline,
                "partial_period": self._partial, "completed_meter_segments_kwh": self._offset, "baseline_available": self._ready,
                "unavailable_reason": "legacy_unit_ambiguous" if getattr(self, "_legacy_unit_blocked", False) else None,
                "meter_id": self._entry_id, "card_meter_id": self._entry_id,
                "meter_name": self._data.get(CONF_METER_NAME, "Stromzähler"),
                "card_meter_name": self._data.get(CONF_METER_NAME, "Stromzähler"),
                "meter_status": str(self._data.get("meter_status", "aktiv")).strip().lower()}


def _billing_direction_data(entry, direction):
    """Use the same assigned contract and period for balance and forecast."""
    contract = entry.data.get("vm_direction_contracts", {}).get(direction) or {}
    data = dict(direction_meter_data(entry.data, direction))
    for key in (CONF_VAT_RATE, CONF_BASE_PRICE_NET, CONF_PURCHASE_PRICE_NET, CONF_FEED_IN_PRICE_NET,
                "monthly_advance", "feed_in_monthly_advance", "contract_start", "contract_end", "billing_period_months"):
        if key in contract:
            data[key] = contract[key]
    if contract:
        marker = entry.data.get(f"{direction}_baseline_period_start")
        data["billing_period_start"] = marker or contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")
        # A directional contract's duration is authoritative. A previous
        # meter-side cutoff must not shorten a revised contract period.
        for key in ("contract_start", "contract_end", "billing_period_months"):
            if key not in contract:
                data.pop(key, None)
        data.pop("billing_start", None)
        for key in ("billing_period_end", "billing_end"):
            data.pop(key, None)
            if not contract.get("billing_period_months") and not marker and contract.get(key):
                data[key] = contract[key]
        data["bookings"] = [booking for booking in entry.data.get("bookings", [])
                                  if not booking.get("contract_id") or str(booking.get("contract_id")) == str(contract.get("id"))]
        data["monthly_advances"] = [record for record in entry.data.get("monthly_advances", [])
                                          if not record.get("contract_id") or str(record.get("contract_id")) == str(contract.get("id"))]
        data["advance_rates"] = [record for record in entry.data.get("advance_rates", [])
                                      if not record.get("contract_id") or str(record.get("contract_id")) == str(contract.get("id"))]
    return data


class VerbrauchsMonitorBalanceSensor(SensorEntity):
    """Calculated per-meter period balance based on the previous billing reading."""
    _attr_has_entity_name = False
    _attr_native_unit_of_measurement = "€"
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:cash"
    _attr_should_poll = False

    def __init__(self, entry, direction: str, has_feed_in: bool = False) -> None:
        """Initialize the sensor entity with its config entry, meter data and sensor description."""
        self._data = _billing_direction_data(entry, direction)
        self._entry_id = entry.entry_id
        self._direction = direction
        self._epoch_runtime = getattr(entry, "vm_epoch_runtime", {}).get(direction)
        name = entry.data.get(CONF_METER_NAME, "Stromzähler")
        slug = slugify_meter_name(name)
        self._source = entry.data.get(CONF_CONSUMPTION_ENTITY) if direction == "consumption" else entry.data.get(CONF_FEED_IN_ENTITY)
        self._baseline = float(entry.data.get("previous_consumption_reading" if direction == "consumption" else "previous_feed_in_reading", 0) or 0)
        self._attr_unique_id = f"{entry.entry_id}_{slug}_{direction}_kontostand"
        suffix = {"consumption": "Verbrauch", "feed_in": "Einspeisung"}[direction]
        object_id = meter_entity_object_ids(name)[f"{direction}_balance"]
        self._attr_suggested_object_id = object_id
        self._attr_name = f"Kontostand {suffix}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": name, "manufacturer": "Muschelschubser26 & ChatGPT", "model": "VerbrauchsMonitor"}
        self._attr_extra_state_attributes = {
            "vm_role": f"{direction}_balance",
            "meter_id": entry.entry_id,
            "hub_entry_id": entry.data.get("hub_entry_id"),
            "direction": direction,
            "meter_name": name,
            "meter_status": entry.data.get("meter_status", "aktiv"),
            "meter_number": entry.data.get("physical_registers", {}).get(direction, {}).get("number", entry.data.get(CONF_METER_NUMBER)),
            "contract_name": entry.data.get(CONF_CONTRACT_NAME),
            "contract_number": entry.data.get(CONF_CONTRACT_NUMBER),
            "baseline_reading": self._baseline,
            "billing_status": "initializing" if self._source else "missing_source",
            "vm_balance_reconciled": False,
        }
        self._balance_static_attrs = dict(self._attr_extra_state_attributes)

    async def async_added_to_hass(self):
        """Register a lightweight entity; account after platform setup."""
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        _bind_epoch_runtime(self)
        self._balance_task = None
        self._balance_updates = LatestUpdate(BALANCE)
        self._balance_dirty = False
        self._balance_clock_handle = None
        self._balance_initializing = True
        self._balance_last_started = None
        self._balance_removed = False
        self.async_on_remove(self._cancel_balance_refresh)
        queue = getattr(self, "_vm_startup_queue", None)
        if queue is not None:
            self.async_on_remove(queue.submit_balance(self._entry_id, self._direction, self._async_initialize_balance))
        else:
            _schedule_sensor_restore(self, self._async_initialize_balance,
                                     f"{self._entry_id}/{self._direction}/balance", priority=10)

    async def _async_initialize_balance(self):
        """Subscribe before reading, so changes during initial I/O are retained."""
        if self._source:
            self.async_on_remove(async_track_state_change_event(self.hass, [self._source], self._changed))
        self.async_on_remove(async_track_time_change(
            self.hass, self._periodic_accounting_refresh, hour=0, minute=0, second=0
        ))
        _subscribe_epoch_accounting(self, self._request_balance_refresh)
        try:
            await self._async_calculate_balance()
        finally:
            self._balance_initializing = False
        if self._balance_dirty:
            self._request_balance_refresh()

    def _cancel_balance_refresh(self):
        """Stop publication and cancel the coalesced worker on entity removal."""
        self._balance_removed = True
        self._balance_updates.close()
        if self._balance_clock_handle is not None:
            self._balance_clock_handle.cancel()
            self._balance_clock_handle = None
        if self._balance_task is not None:
            self._balance_task.cancel()

    def _request_balance_refresh(self, *, immediate=True):
        """Schedule one accounting job for changed readings or explicit corrections."""
        self._balance_updates.request(self._start_balance, immediate=immediate)

    def _start_balance(self):
        if self._balance_removed:
            return
        self._balance_dirty = True
        if not self._balance_initializing and self._balance_task is None:
            self._balance_task = self.hass.async_create_background_task(
                self._async_drain_balance(), f"vm balance {self._entry_id}/{self._direction}")

    async def _async_drain_balance(self):
        try:
            await asyncio.sleep(0)
            while self._balance_dirty and not self._balance_removed:
                # Serialize expensive live recalculations across this HA instance.
                lock = self.hass.data.setdefault(DOMAIN + "_live_balance_lock", asyncio.Lock())
                async with lock:
                    self._balance_dirty = False
                    await self._async_calculate_balance()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Kontostandaktualisierung fehlgeschlagen (%s/%s)", self._entry_id, self._direction)
        finally:
            self._balance_task = None

    @callback
    def _periodic_accounting_refresh(self, now):
        """Refresh date-dependent accounting lines at local midnight."""
        self._request_balance_refresh()

    @callback
    def _changed(self, event):
        """Ignore attribute noise and bypass the normal delay for invalidations."""
        state = measurement_state(self.hass, self._source)
        key = self._balance_input(state)
        old = getattr(self, "_last_balance_input", None)
        if key == old:
            return
        self._last_balance_input = key
        urgent = (old is None or key[1:] != old[1:] or key[0] is None
                  or old[0] is None or key[0] < old[0] or is_manual_source(self._source))
        self._request_balance_refresh(immediate=urgent)

    def _balance_input(self, state):
        """Use normalized counter and validity, never a reporting timestamp."""
        return (reading_from_state(state), _is_transient_unavailable_state(state),
                (getattr(state, "attributes", None) or {}).get("unit_of_measurement"),
                observation_time(state) if is_manual_source(self._source) else None)

    async def _async_calculate_balance(self):
        """Capture HA inputs on-loop; apply one complete executor result on-loop."""
        from copy import deepcopy
        from .meter_readings import current_reading
        self._balance_last_started = monotonic()
        if getattr(self, "_balance_clock_handle", None) is not None:
            self._balance_clock_handle.cancel()
            self._balance_clock_handle = None
        self._balance_updates.cancel()
        self._balance_updates.last = asyncio.get_running_loop().time()
        state = measurement_state(self.hass,self._source) if self._source else None
        input_key = self._last_balance_input = self._balance_input(state)
        runtime = getattr(self, "_epoch_runtime", None)
        if runtime is not None:
            runtime.observe(state)
        unavailable = _is_transient_unavailable_state(state) or bool(runtime and not runtime.ready)
        now = dt_util.now()
        stamp = observation_time(state) if is_manual_source(self._source) else None
        manual = is_manual_source(self._source)
        current = None if unavailable else current_reading(state)
        if manual and (stamp is None or stamp > now):
            unavailable = True
        observed = stamp.astimezone(now.tzinfo) if manual and stamp is not None and not unavailable else None
        data = deepcopy(self._data)
        generation = runtime.generation if runtime else None
        if runtime and runtime.special and runtime.ready:
            data["vm_live_epoch_context"] = runtime.calculation_context()
        value, attrs = await self.hass.async_add_executor_job(
            self._calculate_native_value, data, self._entry_id, self._direction,
            current, now, unavailable, observed,
        )
        if (runtime and generation != runtime.generation) or now.date() != dt_util.now().date():
            self._balance_dirty = True
            return
        self._epoch_accounting_generation = generation
        if not self._balance_removed:
            if attrs.get("billing_status") == "calculation_error" and self._attr_extra_state_attributes.get("vm_billing_error") != attrs.get("vm_billing_error"):
                _LOGGER.warning("VerbrauchsMonitor: Abrechnung nicht berechenbar (%s/%s): %s", self._entry_id, self._direction, attrs.get("vm_billing_error"))
            # Do not publish a completed calculation after a loss/reset of its source.
            latest = self._balance_input(measurement_state(self.hass, self._source) if self._source else None)
            initial = input_key
            if latest[1:] != initial[1:] or (latest[0] is not None and current is not None and latest[0] < current) or (latest[0] is None and current is not None):
                self._balance_dirty = True
                return
            self._attr_extra_state_attributes = {**self._balance_static_attrs, **attrs}
            self._cached_native_value = value
            self.async_write_ha_state()
            # Only time-dependent charges require a wakeup with a quiet source.
            if (attrs.get("vm_annual_base_gross") and self._data.get("vm_base_charge_owner", True)
                    and not self._balance_dirty and self._balance_updates.handle is None):
                self._balance_clock_handle = asyncio.get_running_loop().call_later(60, self._clock_balance_refresh)

    def _clock_balance_refresh(self):
        self._balance_clock_handle = None
        self._request_balance_refresh(immediate=False)

    @property
    def native_value(self):
        """Return the last completed accounting result without recalculation."""
        runtime = getattr(self, "_epoch_runtime", None)
        return None if runtime and (not runtime.ready or getattr(self,"_epoch_accounting_generation",None) != runtime.generation) else getattr(self, "_cached_native_value", None)

    @staticmethod
    def _calculate_native_value(data, entry_id, direction, current, today, unavailable, observed=None):
        """Calculate an isolated accounting snapshot, without accessing HA or entity state."""
        from datetime import date, datetime, time
        from decimal import Decimal
        from .pricing import billing_window, gross_from_net, annual_directional_base, tariff_intervals
        attrs = {"vm_balance_reconciled": False, "billing_status": "calculation_error"}
        original_today = today
        now = today if isinstance(today, datetime) else datetime.combine(today, time.min)
        today = now.date()
        contract = data.get("vm_direction_contracts", {}).get(direction) or {}
        attrs["vm_contract_id"] = contract.get("id")
        attrs["vm_base_charge_owner"] = (direction == "consumption" or bool((contract or data).get("feed_in_base_price_net"))) and data.get("vm_base_charge_owner", True)
        attrs["vm_advance_owner"] = data.get("vm_advance_owners", {}).get(direction, True)
        attrs["vm_advance_meter_ids"] = data.get("vm_contract_advance_schedules", {}).get(direction, {}).get("meter_ids", [str(entry_id)])
        try:
            from .settlement_report import live_settlement_line
            from .settlement import pending_live_period
            pending_period = pending_live_period(data, direction, today)
            if pending_period:
                attrs.update(vm_billing_period_start=pending_period[0].isoformat(),
                             vm_billing_period_end=pending_period[1].isoformat(),
                             billing_status="settlement_pending")
                if current is not None and not unavailable:
                    attrs["vm_current_reading"] = float(current)
                return None, attrs
            period_data = dict(data)
            if not any(period_data.get(key) for key in ("billing_period_months", "billing_period_end", "billing_end", "contract_end")):
                period_data["billing_period_months"] = 12
            planned_start, planned_end = billing_window(period_data, direction, date.max)
            if planned_start is not None:
                attrs.update(vm_billing_period_start=planned_start.isoformat(), vm_billing_period_end=planned_end.isoformat())
            missing = []
            from .payment_evidence import affects_scope
            if (planned_start is not None and affects_scope(
                    data.get("vm_unresolved_payments", []), contract.get("id"), {direction},
                    planned_start, min(planned_end, today))):
                attrs["billing_status"] = "unresolved_payment"
                if current is not None and not unavailable:
                    attrs["vm_current_reading"] = float(current)
                return None, attrs
            if direction in data.get("vm_assignment_scope_errors", []):
                attrs["billing_status"] = "assignment_conflict"
                return None, attrs
            if direction in data.get("vm_contract_reset_unassigned", []):
                missing.append("contract")
            if planned_start is None:
                missing.append("billing_start")
            if data.get(f"scheduled_{direction}_baseline_missing"):
                missing.append("tariff_boundary_reading")
            if not data.get("vm_assignment_scopes", {}).get(direction) and not data.get("dated_contract_assignments", {}).get(direction):
                if data.get(f"previous_{direction}_reading") is None:
                    missing.append("opening_reading")
                effective = contract or data
                price_key = "purchase_price_net" if direction == "consumption" else "feed_in_price_net"
                if not (effective.get("tariffs") or effective.get("prices")) and effective.get(price_key) in (None, ""):
                    missing.append("energy_price" if direction == "consumption" else "feed_in_price")
            if current is not None and not unavailable:
                attrs["vm_current_reading"] = float(current)
                if observed is None and data.get(f"{direction}_entity") and not is_manual_source(data.get(f"{direction}_entity")):
                    attrs["vm_current_reading_source"] = "automatic"
                if observed is not None:
                    attrs["vm_current_reading_source"] = "manual"
                    attrs["vm_current_reading_date"] = observed.date().isoformat()
            if missing:
                attrs.update(billing_status="missing_data", vm_missing_billing_fields=missing)
                return None, attrs
            if unavailable or current is None:
                attrs["billing_status"] = "missing_source" if unavailable and not data.get(f"{direction}_entity") else "source_unavailable" if unavailable else "invalid_reading"
                return None, attrs
            attrs["vm_current_reading"] = float(current)
            stale = observed is not None and observed.date() < today
            if stale:
                attrs["vm_observed_at"] = observed.isoformat()
            # Acquisition timestamps describe measurement evidence, not the
            # financial cutoff. Both source types use the same local clock.
            as_of = now
            start_date, cutoff = billing_window(period_data, direction, as_of.date())
            if start_date is None or start_date > cutoff or cutoff != as_of.date():
                attrs["billing_status"] = "period_inactive"
                return None, attrs
            if observed is not None and observed.date() < start_date:
                attrs["billing_status"] = "manual_reading_outdated"
                return None, attrs
            start_text = start_date.isoformat()
            line = live_settlement_line(data, entry_id, direction, current, start_date, cutoff,
                                        as_of=as_of if isinstance(original_today, datetime) else None)
            energy_delta = Decimal(line["energy_kwh"])
            energy_amount = Decimal(line["energy_amount"])
            base_gross = Decimal(line["base_amount"])
            price = Decimal(line["intervals"][-1]["gross_ct_kwh"])
            # Restrict payments to the applicable billing period.
            period_end = cutoff.isoformat()
            direction_bookings = [
                b for b in data.get("bookings", [])
                if b.get("direction") == direction
                and b.get("status", "assigned") == "assigned"
            ]
            advances = Decimal(line["advances"])
            attrs["monthly_advances_due"] = float(Decimal(line["advances_due"]))
            attrs["monthly_advances_paid"] = float(advances)
            attrs["monthly_advance_groups"] = line["advance_groups"]
            attrs["vm_advances_with_plan"] = float(Decimal(line["advances_with_plan"]))
            attrs["vm_advance_groups_with_plan"] = line["advance_groups_with_plan"]
            attrs["vm_balance_with_plan"] = float(Decimal(line["balance_with_plan"]))

            credits = Decimal(line["credits"])
            additional_payments = Decimal(line["payments"])
            extra_charges = Decimal(line["charges"])
            corrections = Decimal(line["corrections"])
            from .ledger import financial_display_totals
            financial = financial_display_totals([line])
            final_balance = Decimal(line["balance"])
            relevant_bookings = [booking for booking in direction_bookings
                                 if start_text <= str(booking.get("date", ""))[:10] <= period_end]
            # Expose the exact backend line items to the card. The frontend
            # must not independently recalculate tariffs or period costs.
            attrs.update({
                "vm_energy_delta": float(energy_delta),
                "vm_physical_readings": line.get("physical_readings", []),
                "vm_energy_amount": float(energy_amount),
                "vm_base_amount": float(base_gross),
                "vm_extra_charges": float(extra_charges),
                "vm_total_costs": float(financial["cost_total"]),
                "vm_gross_tariff_ct_kwh": float(price),
                "vm_money_rounding": "ROUND_HALF_UP_per_line_item",
                "vm_credits": float(credits),
                "vm_additional_payments": float(additional_payments),
                "vm_corrections": float(corrections),
                "vm_advances": float(advances),
                "vm_account_corrections": float(corrections),
                "vm_monthly_advances_paid": float(advances),
                "vm_balance_reconciled": True,
                "billing_status": "manual_snapshot" if stale else "ok",
                "vm_display_balance": float(final_balance),
                "vm_payments_total": float(financial["payment_total"]),
                "vm_annual_base_gross": float(annual_directional_base(
                    tariff_intervals(contract or data, (contract or data).get("tariffs", (contract or data).get("prices", [])),
                                     start_date, cutoff)[-1][2], direction)),
                "vm_baseline_reading": float(Decimal(line["intervals"][0]["opening"])),
                "vm_current_reading": float(current),
                "vm_additional_payment_count": sum(b.get("booking_type") == "payment" and Decimal(str(b.get("amount", 0))) != 0 for b in relevant_bookings),
                "vm_correction_count": sum(b.get("booking_type") == "correction" and Decimal(str(b.get("amount", 0))) != 0 for b in relevant_bookings),
                "vm_billing_start": start_text,
                "vm_billing_cutoff": cutoff.isoformat(),
                "vm_accounting_as_of": as_of.isoformat(),
            })
            attrs.update(billing_display(planned_start, planned_end, as_of, energy_amount, base_gross))
            # The measurement date remains visible for stale readings. The
            # financial amount is the current cutoff based on that last reading.
            return float(final_balance), attrs
        except MissingBillingData as exc:
            attrs.update(billing_status="missing_data", vm_missing_billing_fields=list(exc.fields))
            return None, attrs
        except (TypeError, ValueError, ArithmeticError, KeyError, IndexError) as exc:
            attrs.update(billing_status="calculation_error", vm_balance_reconciled=False,
                         vm_billing_error=f"{type(exc).__name__}: {exc}")
            return None, attrs


class VerbrauchsMonitorForecastSensor(SensorEntity):
    """Expose one independent forecast value for one meter and direction."""
    _attr_has_entity_name = False
    _attr_native_unit_of_measurement = "€"
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:chart-timeline-variant"
    _attr_should_poll = False

    def __init__(self, entry, direction: str, metric: str) -> None:
        # Keep the logical meter ID: it is part of the persistent reliability
        # storage key and must exist before async_added_to_hass is called.
        """Initialize the sensor entity with its config entry, meter data and sensor description."""
        self._entry_id = entry.entry_id
        self._data = _billing_direction_data(entry, direction)
        self._direction = direction
        self._epoch_runtime = getattr(entry, "vm_epoch_runtime", {}).get(direction)
        self._metric = metric
        if metric == "monthly_advance":
            self._attr_suggested_display_precision = 0
        self._source = self._data.get(CONF_CONSUMPTION_ENTITY if direction == "consumption" else CONF_FEED_IN_ENTITY)
        self._environment_entities = [
            self._data.get(key) for key in (
                CONF_OUTDOOR_TEMPERATURE_ENTITY,
                CONF_OUTDOOR_ILLUMINANCE_ENTITY,
                CONF_OUTDOOR_WIND_DIRECTION_ENTITY,
                CONF_DAILY_PRECIPITATION_ENTITY,
                CONF_OUTDOOR_HUMIDITY_ENTITY,
            ) if self._data.get(key)
        ]
        # Home Assistant reads native_value synchronously while writing entity state.
        # Keep that property O(1): the forecast is calculated asynchronously and
        # the latest completed result is cached here.
        self._cached_native_value = None
        self._forecast_refresh_lock = asyncio.Lock()
        self._reliability_progress_percent = 0
        self._reliability_progress_pending = True
        name = self._data.get(CONF_METER_NAME, "Stromzähler")
        label = "Jahresprognose" if metric == "annual_balance" else "Monatlicher Abschlag empfohlen"
        suffix = "Verbrauch" if direction == "consumption" else "Einspeisung"
        self._attr_unique_id = f"{entry.entry_id}_{direction}_prognose_{metric}"
        self._attr_name = f"{label} {suffix}"
        # Card routing metadata must be present on every forecast output,
        # including before initialization and after restoring older snapshots.
        self._forecast_identity_attributes = {
            "meter_name": name,
            "card_meter_id": entry.entry_id,
            "card_meter_name": name,
            "meter_id": entry.entry_id,
            "meter_status": str(entry.data.get("meter_status", "aktiv")).strip().lower(),
            "direction": direction,
            "vm_role": f"{direction}_forecast_{metric}",
        }
        self._attr_extra_state_attributes = {
            **self._forecast_identity_attributes,
            "forecast_method": "linear_elapsed_period_average",
            "forecast_status": "scheduled", "forecast_recommendation_available": False,
            "forecast_recommendation_unavailable_reason": "scheduled",
        }
        self._attr_suggested_object_id = (f"verbrauchsmonitor_{slugify_meter_name(name)}_{'verbrauch' if direction == 'consumption' else 'einspeisung'}_jahresbilanz_prognose" if metric == "annual_balance" else f"verbrauchsmonitor_{slugify_meter_name(name)}_{'verbrauch' if direction == 'consumption' else 'einspeisung'}_monatsabschlag_prognose")
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": name, "manufacturer": "Muschelschubser26 & ChatGPT", "model": "VerbrauchsMonitor"}

    async def async_added_to_hass(self):
        """Initialize persistent forecast state and register live refresh callbacks."""
        await super().async_added_to_hass()
        # During platform startup the Entity.hass reference can briefly be
        # unset while the platform already owns the Home Assistant instance.
        # Prefer the entity reference, then use the owning platform as a safe
        # lifecycle fallback instead of passing None to HA event helpers.
        hass = self.hass or getattr(self.platform, "hass", None)
        if hass is None:
            raise RuntimeError("Forecast sensor was added without a Home Assistant instance")
        await _async_migrate_entity_id(self, hass)
        _bind_epoch_runtime(self)
        group = getattr(self, "_vm_forecast_group", None)
        if group is not None:
            self.async_on_remove(lambda: group.detach(self))
            if not group.attach(self):
                return
        self._start_forecast_owner()

    def _start_forecast_owner(self):
        """Initialize shared storage and queue work for the active group owner."""
        hass = self.hass or getattr(self.platform, "hass", None)
        self._history = {}
        # Legacy synthetic reliability storage is intentionally no longer read.
        # No synthetic starting score is stored; only proven evaluations are persisted.
        self._reliability_state = None
        from datetime import datetime, timezone
        self._reliability_started_at = datetime.now(timezone.utc)
        learning_key = f"{DOMAIN}_{self._entry_id}_{self._direction}_hourly_learning"
        self._learning_store = Store(hass, 1, learning_key)
        self._learning_backup_store = Store(hass, 1, f"{learning_key}_backup")
        self._forecast_result_store = Store(hass, 1, f"{DOMAIN}_{self._entry_id}_{self._direction}_forecast_result")
        self._last_forecast_snapshot = None
        self._forecast_calibration_cache = None
        self._period_forecasts = {}
        self._forecast_last_saved = None
        self._forecast_pending = set()
        self._forecast_task = None
        self._forecast_dirty = False
        self._forecast_recommendation = None
        self._learning_last_cycle = None
        from .forecast_schedule import schedule_for
        self._forecast_scheduler = schedule_for(hass)
        self.async_on_remove(self._forecast_scheduler.add(self))
        self._forecast_initializing = True
        self._learning_state = None
        self._forecast_removed = False
        self.async_on_remove(self._cancel_forecast_work)
        _schedule_sensor_restore(self, self._async_initialize_forecast,
                                 self._forecast_job_label("Wiederherstellung"), priority=100,
                                 identity=f"{self._entry_id}/{self._direction}/forecast")

    async def _async_initialize_forecast(self):
        """Restore existing results without calculating history or learning."""
        hass = self.hass or getattr(self.platform, "hass", None)
        started = monotonic()
        try:
            if self._source:
                if hasattr(getattr(hass, "bus", None), "async_listen"):
                    self.async_on_remove(hass.bus.async_listen("verbrauchsmonitor_automatic_reading_changed", self._automatic_reading_changed))
                    self.async_on_remove(hass.bus.async_listen("verbrauchsmonitor_manual_reading_changed", self._automatic_reading_changed))
                await self._async_load_automatic_overrides()
                await self._async_restore_forecast_result()
            self._publish_season(dt_util.now())
        finally:
            self._forecast_initializing = False
        return {"Wiederherstellung": monotonic() - started}

    def _forecast_job_label(self, phase):
        return (f"{self._forecast_identity_attributes['meter_name']} / "
                f"{'Verbrauch' if self._direction == 'consumption' else 'Einspeisung'} / {phase}")

    @callback
    def _automatic_reading_changed(self, event):
        """Real persisted corrections invalidate the old forecast, not raw events."""
        if event.data.get("meter_id") == str(self._entry_id) and event.data.get("direction") == self._direction:
            self._request_forecast_work("history")

    async def _async_load_automatic_overrides(self):
        """Load persisted correction evidence off the event loop."""
        from .automatic_readings import meter_mutations
        self._automatic_overrides = await async_database_job(self.hass, meter_mutations, self.hass,
            {**self._data, "id": self._entry_id}, self._direction)
        if is_manual_source(self._source):
            from .manual_source import read_journal
            import hashlib
            import json
            journal = await async_database_job(self.hass, read_journal, self.hass,
                {**self._data, "id": self._entry_id}, self._direction)
            self._manual_forecast_digest = hashlib.sha256(
                json.dumps(journal, sort_keys=True, default=str).encode()).hexdigest()
        return self._automatic_overrides

    def _cancel_forecast_work(self):
        self._forecast_removed = True
        self._forecast_pending.clear()

    def _request_forecast_work(self, kind):
        """Coalesce explicit corrections. Normal sample/weather changes are not jobs."""
        if self._forecast_removed or kind not in ("history", "correction"):
            return
        self._forecast_dirty = True
        self._forecast_pending.add("history")
        self._last_forecast_snapshot = None
        self._forecast_recommendation = None
        self._cached_native_value = None
        self._invalidate_forecast_display()

    def _invalidate_forecast_display(self):
        """Remove invalid financial values instead of exposing an old result."""
        self._cached_native_value = None
        self._attr_extra_state_attributes = {
            **self._forecast_identity_attributes, "forecast_status": "invalid_basis",
            "forecast_stale": False, "forecast_recommendation_available": False,
            "forecast_recommendation_unavailable_reason": "scheduled"}
        self._publish_forecast()

    def _scheduled_due(self, phase, now):
        """Current valid results survive reboot; only due work is admitted."""
        from .forecast_schedule import due, timestamp
        if not self._source:
            return False
        snapshot = self._last_forecast_snapshot or {}
        attrs = snapshot.get("attributes", {})
        stamp = attrs.get("forecast_calculated_at")
        forecast_due = self._forecast_dirty or not snapshot or due(stamp, now, 0, 5, catchup=True)
        if phase == "forecast":
            return forecast_due
        if forecast_due or not snapshot or timestamp(stamp) is None:
            return False
        if phase == "learning":
            if is_manual_source(self._source) or "learning_profile" not in snapshot:
                return False
            from datetime import timedelta
            previous = timestamp(self._learning_last_cycle)
            return previous is None or now.astimezone(previous.tzinfo) - previous >= timedelta(hours=1)
        rec = self._forecast_recommendation or {}
        return due(rec.get("calculated_at"), now, 0, 35)

    def _has_unresolved_payments(self, now):
        """A missing attribution must not produce a financial forecast."""
        rows = self._data.get("vm_unresolved_payments", [])
        if not rows:
            return False
        from .payment_evidence import affects_scope
        from .pricing import billing_window
        try:
            start, end = billing_window(self._data, self._direction, now.date())
            contract = self._data.get("vm_direction_contracts", {}).get(self._direction) or self._data
            return start is not None and affects_scope(rows, contract.get("id"), {self._direction}, start, end)
        except (ValueError, KeyError, TypeError, OverflowError):
            return True

    async def _async_scheduled_work(self, phase):
        """Retain a successful result until the next complete commit."""
        if self._has_unresolved_payments(dt_util.now()):
            self._last_forecast_snapshot = None
            self._forecast_recommendation = None
            self._invalidate_forecast_display()
            return False
        from .forecast_schedule import advance_candidate, overlay_advance
        from copy import deepcopy
        if phase == "learning":
            # The separate learning cycle changes only the durable model, never
            # the already published daily financial snapshot.
            snapshot = self._last_forecast_snapshot
            if not snapshot or self._forecast_dirty:
                return False
            if not await self._async_ensure_learning_state():
                return False
            from .forecast_schedule import timestamp
            from datetime import timedelta
            previous = timestamp(self._learning_state.get("last_cycle"))
            now = dt_util.now()
            if previous is not None and now.astimezone(previous.tzinfo) - previous < timedelta(hours=1):
                self._learning_last_cycle = previous.isoformat()
                return True
            attrs = dict(self._attr_extra_state_attributes)
            self._history["monthly_daily_kwh"] = deepcopy(snapshot["learning_profile"])
            try:
                await self._async_hourly_learning(publish=False)
                cycle = self._learning_state.get("last_cycle")
                self._learning_last_cycle = cycle
                return cycle is not None and cycle != (previous.isoformat() if previous else None)
            finally:
                if self._forecast_dirty:
                    self._invalidate_forecast_display()
                else:
                    self._attr_extra_state_attributes = attrs
        if phase == "advance":
            snapshot = self._last_forecast_snapshot
            if not snapshot or self._forecast_dirty:
                return False
            previous_attrs = dict(self._attr_extra_state_attributes)
            previous_value = self._cached_native_value
            previous_history = self._history
            try:
                await self._async_load_automatic_overrides()
                history = snapshot.get("forecast_history")
                if isinstance(history, dict):
                    self._history = deepcopy(history)
                else:
                    # Older valid snapshots can be restored without migration.
                    # Evaluate history once at the scheduled recommendation,
                    # never on startup or by reusing an old numerical candidate.
                    await self._async_refresh_history(publish=False)
                await self._async_refresh_forecast_value()
                if (self._forecast_removed or self._forecast_dirty
                        or self._attr_extra_state_attributes.get("forecast_status") != "ok"):
                    return False
                recommendation = {"attributes": advance_candidate(self._attr_extra_state_attributes),
                                  "calculated_at": dt_util.now().isoformat(),
                                  "basis_at": self._attr_extra_state_attributes.get("forecast_reading_at")}
                cached_history = deepcopy(self._history)
            finally:
                self._history = previous_history
                if self._forecast_dirty:
                    self._invalidate_forecast_display()
                else:
                    self._attr_extra_state_attributes = previous_attrs
                    self._cached_native_value = previous_value
            if not recommendation["attributes"]:
                return False
            updated = {**snapshot, "forecast_history": cached_history, "recommendation": recommendation,
                       "attributes": overlay_advance(dict(snapshot["attributes"]), recommendation)}
            await self._forecast_result_store.async_save(updated)
            if self._forecast_removed or self._forecast_dirty:
                return False
            self._last_forecast_snapshot = updated
            self._forecast_recommendation = recommendation
            overlay_advance(self._attr_extra_state_attributes, recommendation)
            self._cached_native_value = self._attr_extra_state_attributes.get(
                "expected_year_end_balance_eur" if self._metric == "annual_balance" else "recommended_monthly_advance_eur")
            self._publish_forecast()
            return True

        # Corrections arriving during evaluation trigger another queued job;
        # never persist the obsolete result as a current, successful snapshot.
        self._forecast_dirty = False
        self._forecast_pending.clear()
        previous = self._last_forecast_snapshot
        previous_attrs = dict(self._attr_extra_state_attributes)
        previous_value = self._cached_native_value
        try:
            await self._async_load_automatic_overrides()
            await self._async_ensure_learning_state()
            await self._async_refresh_history(publish=False)
            await self._async_load_period_references()
            await self._async_refresh_forecast_value()
            if self._forecast_removed or self._forecast_dirty:
                if self._forecast_dirty:
                    self._invalidate_forecast_display()
                return False
            if self._attr_extra_state_attributes.get("forecast_status") != "ok":
                if previous is not None:
                    self._attr_extra_state_attributes = previous_attrs
                    self._cached_native_value = previous_value
                else:
                    self._publish_forecast()
                return False
            self._attr_extra_state_attributes.update(
                forecast_stale=False, forecast_calculated_at=dt_util.now().isoformat())
            self._attr_extra_state_attributes.pop("forecast_error", None)
            candidate = advance_candidate(self._attr_extra_state_attributes)
            overlay_advance(self._attr_extra_state_attributes, self._forecast_recommendation)
            period_forecasts = dict(getattr(self,"_period_forecasts",{}))
            attrs = self._attr_extra_state_attributes
            contract_id = (self._data.get("vm_direction_contracts",{}).get(self._direction) or {}).get("id")
            if contract_id and attrs.get("period_start") and attrs.get("period_end") and attrs.get("annual_energy_kwh") is not None:
                period_forecasts[attrs["period_start"]+"|"+attrs["period_end"]] = {
                    "contract_id":str(contract_id),"annual_energy_kwh":attrs["annual_energy_kwh"],
                    "calculated_at":attrs["forecast_calculated_at"]}
            committed = {"fingerprint_version": 2, "period_forecasts":period_forecasts, "fingerprint": self._forecast_fingerprint(),
                         "attributes": dict(self._attr_extra_state_attributes),
                         "advance_candidate": candidate,
                         "recommendation": self._forecast_recommendation,
                         "learning_profile": deepcopy(self._history.get("monthly_daily_kwh", {})),
                         "forecast_history": deepcopy(self._history),
                         "calibration_cache": self._forecast_calibration_cache}
            # Keep the last published value while the durable commit is pending.
            self._attr_extra_state_attributes = previous_attrs
            self._cached_native_value = previous_value
            await self._forecast_result_store.async_save(committed)
            if self._forecast_dirty or self._forecast_removed:
                if self._forecast_dirty:
                    self._invalidate_forecast_display()
                return False
            self._last_forecast_snapshot = committed
            self._period_forecasts = period_forecasts
            self._attr_extra_state_attributes = committed["attributes"].copy()
            self._cached_native_value = self._attr_extra_state_attributes.get(
                "expected_year_end_balance_eur" if self._metric == "annual_balance" else "recommended_monthly_advance_eur")
            self._publish_forecast()
            return True
        except BaseException:
            if self._forecast_dirty and not self._forecast_removed:
                self._invalidate_forecast_display()
            if not self._forecast_dirty and previous is not None and not self._forecast_removed:
                self._attr_extra_state_attributes = previous_attrs
                self._cached_native_value = previous_value
            raise

    def _publish_forecast(self):
        """Publish the owner's complete result and update the second entity."""
        if getattr(self, "_forecast_removed", False):
            return
        self.async_write_ha_state()
        group = getattr(self, "_vm_forecast_group", None)
        if group is not None:
            group.publish(self)

    def _publish_season(self, now):
        """Update only the display metadata; no learning, storage or forecasts."""
        from .seasons import current_ha_season
        try:
            season=current_ha_season(self.hass,now)
        except (ValueError,AttributeError,TypeError):
            return
        attrs=self._attr_extra_state_attributes
        if attrs.get("forecast_current_season")==season:
            return
        attrs["forecast_current_season"]=season
        attrs["forecast_season_source"]="home_assistant_location_astronomical"
        self._publish_forecast()

    def _forecast_fingerprint(self, *, legacy=False):
        """Reject restored forecasts after any relevant financial/source change."""
        import hashlib
        import json
        keys = ("consumption_entity", "feed_in_entity", "vm_direction_contracts",
                "billing_period_start", "billing_period_end", "billing_end", "billing_period_months",
                "contract_start", "contract_end", "consumption_baseline_period_start", "feed_in_baseline_period_start",
                "previous_consumption_reading", "previous_feed_in_reading", "meter_changes",
                "physical_registers", "source_transition_events", "bookings", "monthly_advances", "advance_rates", "vm_advance_owners", "vm_base_charge_owner",
                "vm_contract_advance_schedules", "dated_contract_assignments", "vm_physical_meter_periods",
                "vm_assignment_scopes", "vm_assignment_scope_errors",
                "vat_rate", "purchase_price_net", "feed_in_price_net", "base_price_net", "monthly_advance", "feed_in_monthly_advance",
                "vm_contract_reset_unassigned", "scheduled_consumption_baseline_missing", "scheduled_feed_in_baseline_missing")
        payload = {key: self._data.get(key) for key in keys}
        if not legacy:
            direction = self._direction
            other = "feed_in" if direction == "consumption" else "consumption"
            for key in (f"{other}_entity", f"{other}_baseline_period_start",
                        f"previous_{other}_reading", f"scheduled_{other}_baseline_missing"):
                payload.pop(key, None)
            for key in ("vm_direction_contracts", "physical_registers", "vm_advance_owners",
                        "vm_contract_advance_schedules", "dated_contract_assignments",
                        "vm_assignment_scopes"):
                value = payload.get(key)
                if isinstance(value, dict):
                    payload[key] = value.get(direction)
            for key in ("vm_contract_reset_unassigned", "vm_assignment_scope_errors"):
                if isinstance(payload.get(key), list):
                    payload[key] = direction in payload[key]
            for key in ("bookings", "monthly_advances", "advance_rates",
                        "source_transition_events", "vm_physical_meter_periods"):
                if isinstance(payload.get(key), list):
                    # An undirected historical record may still be relevant.
                    payload[key] = [row for row in payload[key] if not isinstance(row, dict)
                                    or row.get("direction") in (None, "", direction)]
            if direction == "consumption":
                payload.pop("feed_in_price_net", None)
                payload.pop("feed_in_monthly_advance", None)
            else:
                for key in ("purchase_price_net","base_price_net","monthly_advance","vm_base_charge_owner"):
                    payload.pop(key, None)
            for key in ("billing_start", "tariff_history", "base_price_period", "monthly_advance_includes_vat",
                        "meter_number", "installed_at", f"{direction}_source_associated_at"):
                payload[key] = self._data.get(key)
            if direction == "feed_in":
                payload["orientations"] = _feed_in_orientations(self._data)
        # Do not restore a legacy forecast that exposes a payment gap as the
        # recommended total advance. All other restore semantics stay intact.
        payload["advance_recommendation_version"] = 7
        payload["seasonal_model_version"] = 3
        overrides=getattr(self,"_automatic_overrides",{})
        if overrides:
            payload["automatic_reading_overrides"]=[(at,entity,value) for (at,entity),value in sorted(overrides.items())]
        if not legacy and is_manual_source(self._source):
            payload["manual_journal_digest"] = getattr(self, "_manual_forecast_digest", None)
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

    def _apply_stale_forecast(self, snapshot):
        """Publish a clearly labelled, period-valid previous result."""
        if is_manual_source(self._source) and not getattr(self, "_manual_forecast_digest", None):
            return False
        from datetime import date
        from .pricing import billing_window
        from math import isfinite
        if not isinstance(snapshot, dict) or self._has_unresolved_payments(dt_util.now()):
            return False
        version = snapshot.get("fingerprint_version", 1)
        if version not in (1, 2) or (version == 1 and is_manual_source(self._source)):
            return False
        if snapshot.get("fingerprint") != self._forecast_fingerprint(legacy=version == 1):
            return False
        attrs = snapshot.get("attributes")
        if not isinstance(attrs, dict) or attrs.get("forecast_status") != "ok":
            return False
        if self._direction in self._data.get("vm_contract_reset_unassigned", []) or self._data.get(f"scheduled_{self._direction}_baseline_missing"):
            return False
        try:
            from .settlement import pending_live_period
            if pending_live_period(self._data, self._direction, dt_util.now().date()):
                return False
            start, end = billing_window(self._data, self._direction, date.max)
            if not start or not start <= dt_util.now().date() <= end or attrs.get("period_end") != end.isoformat():
                return False
            value = float(attrs["expected_year_end_balance_eur"])
            if not isfinite(value):
                return False
            from .forecast_schedule import timestamp, advance_candidate, overlay_advance, MAX_AGE
            calculated = timestamp(attrs.get("forecast_calculated_at"))
            if calculated is None or calculated > dt_util.now().astimezone(calculated.tzinfo):
                return False
            if "recommendation" not in snapshot:
                snapshot["advance_candidate"] = advance_candidate(attrs)
                snapshot["recommendation"] = {"attributes": advance_candidate(attrs),
                    "calculated_at": attrs.get("forecast_calculated_at"), "basis_at": attrs.get("forecast_calculated_at")}
            self._forecast_recommendation = snapshot.get("recommendation")
            attrs = overlay_advance(dict(attrs), self._forecast_recommendation)
            stale = dt_util.now().astimezone(calculated.tzinfo) - calculated > MAX_AGE
            value = attrs.get("expected_year_end_balance_eur" if self._metric == "annual_balance" else "recommended_monthly_advance_eur")
            if value is not None and not isfinite(float(value)):
                return False
        except (ValueError, KeyError, TypeError, OverflowError):
            return False
        # Stored forecasts may predate routing metadata or a meter rename.
        # Current configuration, never the saved snapshot, owns identity.
        self._attr_extra_state_attributes.update({**attrs, **self._forecast_identity_attributes,
                                                  "forecast_status": "stale" if stale else "ok", "forecast_stale": stale})
        self._cached_native_value = value
        return True

    async def _async_restore_forecast_result(self):
        """Recover the last result before expensive Recorder/history work."""
        try:
            snapshot = await self._forecast_result_store.async_load()
            if isinstance(snapshot, dict):
                self._forecast_calibration_cache = snapshot.get("calibration_cache")
                saved_periods = snapshot.get("period_forecasts")
                if isinstance(saved_periods,dict):
                    self._period_forecasts = saved_periods
            if not self._forecast_dirty and self._apply_stale_forecast(snapshot):
                self._last_forecast_snapshot = snapshot
                try:
                    self._attr_extra_state_attributes["forecast_current_season"]=self._configured_season()
                except (ValueError,AttributeError,TypeError):
                    pass
                self._publish_forecast()
        except Exception:
            _LOGGER.warning("VerbrauchsMonitor: Gespeicherte Prognose konnte nicht geladen werden (%s/%s)", self._entry_id, self._direction, exc_info=True)

    async def _async_load_period_references(self):
        """Read completed reports only in scheduled model work, never at boot."""
        contract = (self._data.get("vm_direction_contracts",{}).get(self._direction) or {})
        if not contract.get("id"):
            return
        from .pricing import billing_window
        from datetime import date
        from .database import load_data
        from .forecast_reference import references
        from functools import partial
        try:
            start,end=billing_window(self._data,self._direction,date.max)
            if start is None or end is None:
                return
            ledger=await async_database_job(self.hass,load_data,self.hass)
            self._history["period_references"]=await self.hass.async_add_executor_job(partial(
                references,ledger.get("settlements",[]),getattr(self,"_period_forecasts",{}),
                meter_id=self._entry_id,direction=self._direction,contract_id=contract["id"],
                current_start=start,current_end=end))
        except (ValueError,KeyError,TypeError,ArithmeticError,OSError,AttributeError):
            # Old installs can have no complete, comparable archive; the
            # established meter/history model remains fully usable.
            self._history.pop("period_references",None)

    async def _async_ensure_learning_state(self):
        """Recover transient load failures without overwriting existing history."""
        if getattr(self, "_learning_state", None) is not None:
            return True
        try:
            self._learning_state = await self._async_load_learning_state()
            return True
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Lernspeicher vorübergehend nicht verfügbar (%s/%s)", self._entry_id, self._direction)
            return False

    async def _async_load_learning_state(self):
        """Restore learning from primary storage, falling back to its backup."""
        primary_raw = await self._learning_store.async_load()
        primary = await self.hass.async_add_executor_job(_normalize_learning_state, primary_raw)
        primary_has_history = bool(primary["forecasts"] or primary["evaluations"])
        backup_store = getattr(self, "_learning_backup_store", None)
        if backup_store is None or primary_has_history:
            return primary
        backup_raw = await backup_store.async_load()
        backup = await self.hass.async_add_executor_job(_normalize_learning_state, backup_raw)
        backup_has_history = bool(backup["forecasts"] or backup["evaluations"])
        if not primary_has_history and backup_has_history:
            _LOGGER.warning(
                "VerbrauchsMonitor: Stelle Lernhistorie aus Sicherung wieder her (%s, %s)",
                self._entry_id, self._direction,
            )
            await self._learning_store.async_save(backup)
            return backup
        return primary

    @callback
    def _periodic_refresh(self, now):
        """Refresh the two-year Recorder evidence once per day."""
        self._request_forecast_work("history")

    @callback
    def _periodic_hourly_learning(self, now):
        """Schedule hourly learning safely from Home Assistant's event loop."""
        self._request_forecast_work("learning")

    @callback
    def _periodic_season_refresh(self, now):
        """Refresh season- and solar-dependent forecast values at least hourly."""
        self._request_forecast_work("refresh")

    @callback
    def _changed(self, event):
        """Refresh the live forecast when the source meter changes.

        Recorder history is deliberately not reloaded for every source update;
        its bounded daily refresh avoids repeated two-year history queries.
        """
        # Routine source events do not invalidate the current daily forecast.
        return

    async def _async_hourly_learning(self, *, publish=True):
        """Persist immutable hourly predictions and compare with proven local actuals.

        This runs once per logical meter/direction (the active forecast owner),
        keeping consumption and feed-in learning histories completely separate.
        """
        self._learning_timings = {}
        if is_manual_source(self._source) or not self._source or not getattr(self, "_learning_store", None):
            return
        if not await self._async_ensure_learning_state():
            return
        try:
            from datetime import timedelta
            now = dt_util.now()
            utc_now = dt_util.utcnow()
            start = utc_now - timedelta(days=4)
            if self._data.get("meter_changes") or self._data.get("source_transition_events"):
                from .automatic_readings import installation_start
                association = installation_start(self._data, self._direction, now)
                if association is None:
                    return
                # Recorder hourly buckets must lie entirely inside the current
                # source association. Do not compare a partially observed hour.
                hour = association.replace(minute=0, second=0, microsecond=0)
                start = max(start, hour if hour == association else hour + timedelta(hours=1))
                if start >= utc_now:
                    return
            from .local_forecast_history import local_history, hourly_rows
            from .backup_gate import async_database_job
            from .startup import timed_call
            started = monotonic()
            (local, present), executed = await async_database_job(self.hass, timed_call, local_history, self.hass,
                {**self._data, "id": self._entry_id}, self._direction, start, utc_now)
            self._learning_timings["Lokale Stundenhistorie"] = executed
            self._learning_timings["Stundenhistorie Wartezeit"] = max(0, monotonic() - started - executed)
            started = monotonic()
            actuals = await self.hass.async_add_executor_job(hourly_rows, local)
            self._learning_timings["Stundenintervalle inkl. Wartezeit"] = monotonic() - started
            if not present and not getattr(self, "_automatic_overrides", {}):
                # Legacy installations may have only Recorder history. A missing
                # Recorder must not stop prediction creation or local learning.
                started = monotonic()
                try:
                    from homeassistant.components.recorder import get_instance, statistics
                    recorder = get_instance(self.hass)
                    rows = await recorder.async_add_executor_job(
                        _energy_statistics, statistics.statistics_during_period, self.hass, start, utc_now,
                        {self._source}, "hour", {"energy": "kWh"}, {"sum", "state"})
                    actuals = rows.get(self._source, [])
                except (ImportError, AttributeError, OSError, RuntimeError, TypeError, ValueError):
                    pass
                finally:
                    self._learning_timings["Recorder-Stundenhistorie inkl. Wartezeit"] = monotonic() - started
            # Use this meter/direction's recent measured daily profile as scale.
            # The generic solar/household prior only distributes that energy by hour.
            daily_rates = list((self._history.get("monthly_daily_kwh") or {}).values())
            daily_energy = (sum(float(x) for x in daily_rates) / len(daily_rates)) if daily_rates else 0.0
            state = measurement_state(self.hass,self._source)
            if state and state.state not in ("unknown", "unavailable") and daily_energy <= 0:
                try:
                    # First-install scale: use elapsed billing-period energy only.
                    period_start = self._data.get("billing_period_start") or self._data.get("billing_start")
                    baseline = float(self._data.get("previous_consumption_reading" if self._direction == "consumption" else "previous_feed_in_reading", 0) or 0)
                    if period_start:
                        from datetime import date
                        from .measurement_validation import calculate_meter_exchange_delta
                        from .meter_readings import current_reading
                        observed = current_reading(state)
                        observed_energy = calculate_meter_exchange_delta(
                            observed, baseline, self._data.get("meter_changes", []),
                            direction=self._direction, period_start=period_start, as_of=now.date(),
                        )
                        if observed_energy is None:
                            observed_energy = max(Decimal(0), observed - Decimal(str(baseline))) if observed is not None and not self._data.get("meter_changes") else Decimal(0)
                        days = max(1, (now.date() - date.fromisoformat(str(period_start)[:10])).days + 1)
                        daily_energy = max(0.0, float(observed_energy) / days)
                except (TypeError, ValueError):
                    daily_energy = 0.0
            from .forecast_runtime import calculate_learning_update, forecast_location
            latitude, longitude, _ = forecast_location(self.hass.config)
            started = monotonic()
            (self._learning_state, measured), executed = await self.hass.async_add_executor_job(
                timed_call, calculate_learning_update, actuals, self._learning_state,
                self._entry_id, self._direction, now, utc_now, daily_energy,
                latitude, longitude, _feed_in_orientations(self._data),
            )
            self._learning_timings["Lernmodell"] = executed
            self._learning_timings["Lernmodell Executorwartezeit"] = max(0, monotonic() - started - executed)
            started = monotonic()
            await self._learning_store.async_save(self._learning_state)
            # Keep a second persistent copy; both stores use Home Assistant's
            # atomic SQLite runtime-state writes and remain independent of integration updates.
            await self._learning_backup_store.async_save(self._learning_state)
            self._learning_timings["Lernspeicherung"] = monotonic() - started
            self._attr_extra_state_attributes.update({
                "forecast_hourly_evaluation_count": measured["count"],
                "forecast_hourly_mae": measured["mae"],
                "forecast_hourly_relative_error_percent": measured["relative_error_percent"],
                "forecast_hourly_bias": measured["bias"],
                "forecast_measured_reliability_percent": measured["score"],
                "forecast_measured_reliability_available": measured["available"],
                "forecast_learning_model_version": self._learning_state["model_version"],
                "forecast_hourly_pending_count": len(self._learning_state["forecasts"]),
            })
            if measured["available"]:
                self._attr_extra_state_attributes["forecast_reliability_percent"] = measured["score"]
                self._attr_extra_state_attributes["forecast_reliability_basis"] = measured["basis"]
                self._attr_extra_state_attributes["forecast_reliability_available"] = True
                self._attr_extra_state_attributes["forecast_reliability_is_initial"] = False
            if publish:
                await self._async_refresh_forecast_and_write()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("VerbrauchsMonitor: Stündlicher Prognose-Lernzyklus fehlgeschlagen (%s, %s)", self._entry_id, self._direction)

    async def _async_refresh_history(self, *, publish=True):
        """Prefer the own observation archive; optional legacy history is fallback."""
        from datetime import timedelta
        self._history_timings = {}
        if self._source and (not is_manual_source(self._source)
                or self._data.get("source_transition_events") or self._data.get("physical_registers")
                or self._data.get("meter_changes")):
            from .local_forecast_history import local_history
            from .backup_gate import async_database_job
            from .forecast import evaluate_history
            from .startup import timed_call
            from functools import partial
            now = dt_util.now()
            try:
                started = monotonic()
                (segments, present), executed = await async_database_job(self.hass, timed_call, local_history, self.hass,
                    {**self._data, "id": self._entry_id}, self._direction, now-timedelta(days=366*2+7), now)
                self._history_timings["Lokale Historienabfrage und Prüfung"] = executed
                self._history_timings["Lokale Historie Wartezeit"] = max(0, monotonic() - started - executed)
                if present:
                    started = monotonic()
                    self._history, executed = await self.hass.async_add_executor_job(timed_call, partial(
                        evaluate_history, None, segments=segments, today=now.date(),
                        local_timezone=now.tzinfo, as_of=now))
                    self._history_timings["Historienauswertung"] = executed
                    self._history_timings["Historienauswertung Executorwartezeit"] = max(0, monotonic() - started - executed)
                    self._history["history_source"] = "local_observation_archive"
                    await self._async_calibrate_forecast_models()
                    if publish:
                        await self._async_refresh_forecast_and_write()
                    return
            except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, ArithmeticError):
                # A local data conflict is not permission to choose other data.
                _LOGGER.exception("VerbrauchsMonitor: Lokale Prognosehistorie nicht lesbar")
                self._history = {}
                if publish:
                    await self._async_refresh_forecast_and_write()
                return
        if (self._data.get("source_transition_events") or self._data.get("physical_registers")
                or self._data.get("meter_changes")):
            # Proven associations only: a newly selected sensor may have
            # measured a different counter before its installation.
            from .automatic_readings import physical_forecast_segments
            from .forecast import evaluate_history
            from functools import partial
            now = dt_util.now()
            try:
                started = monotonic()
                segments = await physical_forecast_segments(self.hass,{**self._data,"id":self._entry_id},self._direction,now,statistics_query=_energy_statistics)
                self._history_timings["Quellenwechsel-Historie inkl. Wartezeit"] = monotonic() - started
                started = monotonic()
                self._history = await self.hass.async_add_executor_job(partial(evaluate_history,None,segments=segments,today=now.date(),max_interval_days=35,local_timezone=now.tzinfo,as_of=now))
                self._history_timings["Historienauswertung inkl. Wartezeit"] = monotonic() - started
                self._history["history_source"]="acquisition_journal_and_recorder"
                await self._async_calibrate_forecast_models()
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: Quellenwechsel-Prognosehistorie nicht lesbar (%s/%s)",self._entry_id,self._direction)
                self._history={}
            if publish:
                await self._async_refresh_forecast_and_write()
            return
        if is_manual_source(self._source):
            # Read effective observations, never Recorder publication timestamps
            # or interpolated readings. Corrections/deletions trigger this path.
            from .manual_source import forecast_samples
            from .backup_gate import async_database_job
            from .forecast import evaluate_history
            from functools import partial
            now = dt_util.now()
            try:
                started = monotonic()
                samples = await async_database_job(self.hass, forecast_samples, self.hass,
                    {**self._data, "id": self._entry_id}, self._direction, now)
                self._history_timings["Manuelle Historie inkl. Wartezeit"] = monotonic() - started
                started = monotonic()
                self._history = await self.hass.async_add_executor_job(partial(
                    evaluate_history, samples, today=now.date(), max_interval_days=35,
                    local_timezone=now.tzinfo, as_of=now))
                self._history_timings["Historienauswertung inkl. Wartezeit"] = monotonic() - started
                self._history["history_source"] = "manual_journal"
                await self._async_calibrate_forecast_models()
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: Manuelle Prognosehistorie nicht lesbar (%s/%s)", self._entry_id, self._direction)
                self._history = {}
            if publish:
                await self._async_refresh_forecast_and_write()
            return

        if not self._source:
            return
        try:
            from datetime import timedelta
            from homeassistant.components.recorder import history
            from .automatic_readings import apply_state_overrides
            overrides = await self._async_load_automatic_overrides()
            end = dt_util.utcnow()
            start = end - timedelta(days=366 * 2 + 7)
            samples = []
            recorder_started = monotonic()
            # Long-term statistics survive the normal detailed-history purge.
            # They are available for cumulative sensors with a supported
            # state_class (total/total_increasing); unsupported entities fall
            # back to the detailed Recorder history below.
            try:
                if overrides:
                    raise ValueError("Local corrections require raw history")
                from homeassistant.components.recorder import statistics
                from homeassistant.components.recorder import get_instance
                recorder = get_instance(self.hass)
                statistic_rows = await recorder.async_add_executor_job(
                    _energy_statistics, statistics.statistics_during_period, self.hass, start, end,
                    {self._source}, "hour", {"energy": "kWh"}, {"sum", "state"}
                )
                for row in statistic_rows.get(self._source, []):
                    timestamp = row.get("start")
                    value = row.get("sum") if row.get("sum") is not None else row.get("state")
                    if timestamp is not None and value is not None:
                        samples.append((timestamp, value))
            except Exception:  # noqa: BLE001, S110 - not every source has statistics metadata; detailed history is the fallback.
                pass
            if len(samples) < 2:
                samples = []
                from homeassistant.components.recorder import get_instance
                recorder = get_instance(self.hass)
                states = await recorder.async_add_executor_job(
                    history.get_significant_states, self.hass, start, end, [self._source],
                    None, True, False, False, False, False
                )
                for timestamp,value in apply_state_overrides(overrides,states.get(self._source, []),self._source,start=start,end=end):
                    if timestamp is not None:
                        samples.append((timestamp, value))
            from .forecast import evaluate_history
            from functools import partial
            from .startup import timed_call
            self._history_timings["Recorder-Abfrage inkl. Wartezeit"] = monotonic() - recorder_started
            evaluation_started = monotonic()
            now = dt_util.now()
            self._history, executed = await self.hass.async_add_executor_job(
                timed_call, partial(evaluate_history, samples, today=now.date(), local_timezone=now.tzinfo, as_of=now))
            self._history["history_source"] = "recorder"
            self._history_timings["Historienauswertung"] = executed
            self._history_timings["Historienauswertung Executorwartezeit"] = max(0, monotonic() - evaluation_started - executed)
            await self._async_calibrate_forecast_models()
            history_months = int(self._history.get("history_months", 0) or 0)
            if history_months >= 24 and int(self._history.get("two_cycle_months", 0) or 0) >= 10 and self._history.get("usable"):
                reliability_method = "seasonal_24m"
            elif history_months >= 12 and self._history.get("usable"):
                reliability_method = "seasonal_12m"
            else:
                reliability_method = "linear_elapsed_period_average"
            current_season = self._configured_season()
            self._attr_extra_state_attributes["forecast_current_season"] = current_season
            self._attr_extra_state_attributes["forecast_season_source"] = "local_astronomical_calculation"
            from .forecast_model import solar_position, daylight_hours
            now_local = dt_util.now()
            from .forecast_runtime import forecast_location
            latitude, longitude, _ = forecast_location(self.hass.config)
            solar = solar_position(now_local, latitude, longitude)
            self._attr_extra_state_attributes.update({
                "forecast_solar_elevation_deg": round(solar["elevation_deg"], 2),
                "forecast_solar_azimuth_deg": round(solar["azimuth_deg"], 2),
                "forecast_daylight_hours": round(daylight_hours(now_local.date(), latitude), 2),
                "forecast_solar_phase": "daylight" if solar["daylight"] else "twilight" if solar["twilight"] else "dark",
            })
        except (ImportError, AttributeError, TypeError, ValueError):
            # Recorder disabled/unavailable: the calculation transparently uses linear fallback.
            self._history = {}
        except Exception:  # noqa: BLE001
            _LOGGER.exception("VerbrauchsMonitor: Recorder-Historie für Prognose nicht lesbar")
            self._history = {}
        if publish:
            await self._async_refresh_forecast_and_write()

    async def _async_calibrate_forecast_models(self):
        """Reuse replay results only for identical, freshly verified model inputs."""
        from .forecast import cached_model_calibration
        from .startup import timed_call
        from functools import partial
        from .forecast_runtime import forecast_location
        latitude, longitude, _ = forecast_location(self.hass.config)
        started = monotonic()
        (validation, cache, reused), executed = await self.hass.async_add_executor_job(timed_call, partial(
            cached_model_calibration, self._history,
            cache=getattr(self, "_forecast_calibration_cache", None), direction=self._direction,
            latitude=latitude, longitude=longitude,
            local_timezone=dt_util.now().tzinfo, orientations=_feed_in_orientations(self._data),
            hemisphere="south" if latitude is not None and float(latitude) < 0 else "north"))
        self._history["model_validation"] = validation
        self._forecast_calibration_cache = cache
        self._history_timings["Modellkalibrierung (Cache)" if reused else "Modellkalibrierung"] = executed
        self._history_timings["Modellkalibrierung Executorwartezeit"] = max(0, monotonic() - started - executed)

    def _configured_season(self):
        """Resolve the current astronomical season from HA's global location."""
        from .seasons import current_ha_season
        return current_ha_season(self.hass, dt_util.now())

    def _booked_advances(self, period_start, as_of):
        """Return effective due advances including explicit monthly replacements."""
        return self._advance_total(period_start, as_of, recorded_only=False)

    def _planned_elapsed_advances(self, period_start, as_of):
        """Compatibility calculation; effective advances use the same cutoff."""
        return self._advance_total(period_start, as_of, recorded_only=False)

    def _advance_total(self, period_start, as_of, *, recorded_only):
        """Resolve the requested advance total using the common report engine."""
        from .settlement_report import effective_advance_groups
        from datetime import date
        bookings = [
            b for b in self._data.get("bookings", [])
            if b.get("direction") == self._direction and b.get("status", "assigned") == "assigned"
        ]
        end = self._data.get("billing_period_end") or self._data.get(CONF_BILLING_END)
        if end:
            as_of = min(as_of, date.fromisoformat(str(end)[:10]))
        contract = self._data.get("vm_direction_contracts", {}).get(self._direction) or self._data
        bookings = [b for b in bookings if not b.get("contract_id") or not contract.get("id") or str(b["contract_id"]) == str(contract["id"])]
        schedule = self._data.get("vm_contract_advance_schedules", {}).get(self._direction, {})
        scope = self._data.get("vm_assignment_scopes", {}).get(self._direction, {})
        temporal = scope.get("snapshot", {}).get("temporal_advance_scopes_snapshot", [])
        groups = effective_advance_groups({"contract_snapshot": contract,
            "temporal_advance_scopes_snapshot": temporal,
            "monthly_advances_snapshot": schedule.get("monthly_advances", self._data.get("monthly_advances", [])),
            "advance_rates_snapshot": schedule.get("advance_rates", self._data.get("advance_rates", [])),
            "advance_meter_ids": {self._direction: schedule.get("meter_ids", [self._entry_id])},
            "advance_bookings_snapshot": schedule.get("bookings", bookings)},
            self._entry_id, self._direction, period_start, as_of, bookings,
            automatic=self._data.get("vm_advance_owners", {}).get(self._direction, True),
            recorded_only=recorded_only, replace_contract_default=not recorded_only)
        return sum((Decimal(str(g["total"])) for g in groups), Decimal(0))

    @property
    def native_value(self):
        """Return the last asynchronously calculated value without blocking HA."""
        runtime = getattr(self, "_epoch_runtime", None)
        return None if runtime and runtime.special else self._cached_native_value

    async def _async_refresh_forecast_and_write(self):
        """Refresh the cached forecast and publish its new state."""
        await self._async_refresh_forecast_value()
        status = self._attr_extra_state_attributes.get("forecast_status")
        snapshot = getattr(self, "_last_forecast_snapshot", None)
        if status == "ok":
            self._attr_extra_state_attributes.update(forecast_stale=False, forecast_calculated_at=dt_util.now().isoformat())
            self._attr_extra_state_attributes.pop("forecast_error", None)
            if getattr(self, "_forecast_result_store", None) is not None:
                self._last_forecast_snapshot = {"fingerprint_version": 2, "fingerprint": self._forecast_fingerprint(),
                    "attributes": dict(self._attr_extra_state_attributes),
                    "calibration_cache": getattr(self, "_forecast_calibration_cache", None)}
        elif not (status in ("source_unavailable", "calculation_error") and snapshot and self._apply_stale_forecast(snapshot)):
            self._attr_extra_state_attributes["forecast_stale"] = False
        self._publish_forecast()
        if status == "ok" and getattr(self, "_forecast_result_store", None) is not None:
            now = monotonic()
            if self._forecast_last_saved is None or now - self._forecast_last_saved >= 900:
                self._forecast_last_saved = now
                try:
                    await self._forecast_result_store.async_save(self._last_forecast_snapshot)
                except Exception:
                    _LOGGER.warning("VerbrauchsMonitor: Prognose konnte nicht gesichert werden (%s/%s)", self._entry_id, self._direction, exc_info=True)

    def _set_reliability_progress(self, value: int, *, complete: bool = False) -> None:
        """Publish monotonic progress for the current reliability calculation.

        Progress describes completed calculation phases, never the reliability
        score itself. The maximum is retained while a refresh is pending so a
        queued entity update cannot make the visible progress move backwards.
        """
        value = max(0, min(100, int(value)))
        self._reliability_progress_percent = max(
            int(getattr(self, "_reliability_progress_percent", 0)), value
        )
        self._reliability_progress_pending = not complete
        self._attr_extra_state_attributes.update({
            "forecast_reliability_progress_percent": self._reliability_progress_percent,
            "forecast_reliability_pending": not complete,
        })

    async def _async_refresh_forecast_value(self):
        """Recalculate the forecast off the event loop and publish a cached value.

        The synchronous native_value property is called during Home Assistant
        state writes. Recorder-independent forecast projection can be expensive,
        so all pure forecast-model work is delegated to the executor.
        """
        if self._has_unresolved_payments(dt_util.now()):
            self._last_forecast_snapshot = None
            self._forecast_recommendation = None
            self._invalidate_forecast_display()
            return
        runtime = getattr(self, "_epoch_runtime", None)
        if runtime is not None:
            runtime.observe(measurement_state(self.hass,self._source))
            if runtime.special:
                self._cached_native_value = None
                self._attr_extra_state_attributes["forecast_status"] = "register_epoch_unavailable"
                self._set_reliability_progress(100, complete=True)
                return
        if self._direction in self._data.get("vm_contract_reset_unassigned", []):
            self._cached_native_value = None
            self._attr_extra_state_attributes["forecast_status"] = "missing_contract"
            self._set_reliability_progress(100, complete=True)
            return
        if self._data.get(f"scheduled_{self._direction}_baseline_missing"):
            self._cached_native_value = None
            self._attr_extra_state_attributes["forecast_status"] = "missing_scheduled_tariff_baseline"
            self._set_reliability_progress(100, complete=True)
            return
        from .settlement import pending_live_period
        try:
            pending_period = pending_live_period(self._data, self._direction, dt_util.now().date())
        except (ValueError, TypeError, KeyError, OverflowError):
            pending_period = None  # ordinary calculation handles invalid contract data
        if pending_period:
            self._cached_native_value = None
            self._attr_extra_state_attributes.update(forecast_status="settlement_pending",
                                                     period_start=pending_period[0].isoformat(),
                                                     period_end=pending_period[1].isoformat())
            self._set_reliability_progress(100, complete=True)
            return
        if not self._source:
            self._cached_native_value = None
            self._set_reliability_progress(100, complete=True)
            return
        async with self._forecast_refresh_lock:
            self._forecast_timings = {}
            # Progress is monotonic for the lifetime of this sensor. A queued
            # entity update may keep the spinner active, but never resets it.
            self._set_reliability_progress(5)
            state = measurement_state(self.hass,self._source)
            if state is None or state.state in ("unknown", "unavailable"):
                self._cached_native_value = None
                self._attr_extra_state_attributes["forecast_status"] = "source_unavailable"
                self._set_reliability_progress(100, complete=True)
                return
            stamp = None
            if is_manual_source(self._source):
                stamp=observation_time(state)
                now=dt_util.now()
                if stamp is None or stamp > now:
                    self._cached_native_value=None
                    self._attr_extra_state_attributes["forecast_status"]="source_unavailable"
                    self._set_reliability_progress(100,complete=True)
                    return
            start = (self._data.get("billing_period_start") or self._data.get("billing_start")
                     or self._data.get(CONF_CONTRACT_START))
            if not start:
                self._cached_native_value = None
                self._attr_extra_state_attributes["forecast_status"] = "missing_period_start"
                self._set_reliability_progress(100, complete=True)
                return
            self._set_reliability_progress(20)
            try:
                from datetime import date as _date, datetime, timedelta
                from decimal import Decimal as _Decimal
                from .forecast import calculate_forecast
                from .forecast_model import (
                    reliability_from_hourly_evaluations, resolve_forecast_reliability,
                    solar_position, daylight_hours, sunrise_sunset,
                )

                now_local = dt_util.now()
                now_date = now_local.date()
                current_season = self._configured_season()
                self._attr_extra_state_attributes.update({
                    "forecast_current_season": current_season,
                    "forecast_season_source": "home_assistant_location_astronomical",
                })
                period_start_date = _date.fromisoformat(str(start)[:10])
                period_length = max(1, int(self._data.get("billing_period_months", 12) or 12))
                vat = _Decimal(str(self._data.get(CONF_VAT_RATE, 19) or 0))
                vat_factor = _Decimal(1) + vat / _Decimal(100)
                default_gross = (
                    _Decimal(str(self._data.get("monthly_advance", 0) or 0)) * vat_factor
                    if self._direction == "consumption"
                    else _Decimal(str(self._data.get("feed_in_monthly_advance", 0) or 0)) * vat_factor
                )
                overrides = {
                    str(item.get("month")): _Decimal(str(item.get("amount", 0)))
                    for item in self._data.get("monthly_advances", [])
                    if item.get("direction") == self._direction and item.get("month")
                    and not item.get("superseded")
                }
                configured_period_end = (
                    self._data.get("billing_period_end") or self._data.get("billing_end")
                    or self._data.get(CONF_BILLING_END) or self._data.get(CONF_CONTRACT_END)
                )
                end_month_index = period_start_date.year * 12 + period_start_date.month - 1 + period_length
                end_month_start = _date(end_month_index // 12, end_month_index % 12 + 1, 1)
                end_date = (
                    _date.fromisoformat(str(configured_period_end)[:10])
                    if configured_period_end else end_month_start - timedelta(days=1)
                )
                schedule_total = _Decimal("0")
                schedule_month_count = 0
                cursor = _date(period_start_date.year, period_start_date.month, 1)
                # A due date exists only when the first of the month lies
                # inside the billing period, matching calculate_advance_total.
                if cursor < period_start_date:
                    cursor = _date(cursor.year + (cursor.month == 12),
                                   1 if cursor.month == 12 else cursor.month + 1, 1)
                while cursor <= end_date:
                    schedule_total += overrides.get(cursor.strftime("%Y-%m"), default_gross)
                    schedule_month_count += 1
                    cursor = _date(cursor.year + (cursor.month == 12),
                                   1 if cursor.month == 12 else cursor.month + 1, 1)
                average_gross = schedule_total / _Decimal(max(1, schedule_month_count))
                cursor = _date(now_date.year, now_date.month, 1)
                if cursor <= now_date:
                    cursor = _date(cursor.year + (cursor.month == 12),
                                   1 if cursor.month == 12 else cursor.month + 1, 1)
                remaining_schedule = _Decimal("0")
                while cursor <= end_date:
                    remaining_schedule += overrides.get(cursor.strftime("%Y-%m"), default_gross)
                    cursor = _date(cursor.year + (cursor.month == 12),
                                   1 if cursor.month == 12 else cursor.month + 1, 1)

                price = (self._data.get(CONF_PURCHASE_PRICE_NET, 0)
                         if self._direction == "consumption"
                         else self._data.get(CONF_FEED_IN_PRICE_NET, 0))
                accrued_extra_charges = _Decimal("0")
                from .ledger import calculate_booking_adjustments
                period_bookings = [
                    booking for booking in self._data.get("bookings", [])
                    if booking.get("direction") == self._direction
                    and booking.get("status", "assigned") == "assigned"
                    and str(booking.get("date", ""))[:10] >= period_start_date.isoformat()
                    and str(booking.get("date", ""))[:10] <= now_date.isoformat()
                ]
                booking_credits, booking_payments, booking_extra_charges, booking_corrections = calculate_booking_adjustments(
                    bookings=period_bookings, direction=self._direction
                )
                # Only one-off extra charges are added once to the forecast.
                # Credits, extra payments and signed corrections are applied
                # separately using the same account sign convention as balance.
                accrued_extra_charges = booking_extra_charges
                local_timezone = dt_util.get_time_zone(self.hass.config.time_zone) or now_local.tzinfo
                from .forecast_runtime import forecast_location
                latitude, longitude, location_known = forecast_location(self.hass.config)
                from .measurement_validation import calculate_meter_exchange_delta
                forecast_baseline = self._data.get(
                    "previous_consumption_reading" if self._direction == "consumption"
                    else "previous_feed_in_reading", 0)
                from .meter_readings import current_reading
                observed = current_reading(state)
                observed_at = stamp or observation_time(state)
                self._attr_extra_state_attributes["forecast_reading_at"] = observed_at.isoformat() if observed_at else now_local.isoformat()
                actual_line = None
                remaining_base = None
                remaining_gross_price = None
                remaining_tariffs = None
                if self._data.get("vm_direction_contracts", {}).get(self._direction):
                    from .pricing import billing_window, tariff_intervals, calendar_base_charge, forecast_tariffs, projected_gross_energy_price, gross_decimal_from_net, remaining_base_charge
                    from .settlement_report import live_settlement_line, effective_advance_groups
                    contract = self._data["vm_direction_contracts"][self._direction]
                    scoped = self._data.get("vm_assignment_scopes", {}).get(self._direction)
                    if scoped:
                        contract = scoped["snapshot"]["contract_snapshot"]
                    period_start_date, end_date = billing_window(self._data, self._direction, _date.max)
                    if not period_start_date <= now_date <= end_date:
                        raise ValueError("Forecast outside current billing period")
                    if stamp is not None and stamp.astimezone(now_local.tzinfo).date() < period_start_date:
                        raise ValueError("Reading precedes forecast period")
                    start = period_start_date.isoformat()
                    actual_line = await self.hass.async_add_executor_job(
                        live_settlement_line, self._data, self._entry_id, self._direction,
                        observed, period_start_date, now_date, now_local)
                    forecast_energy = _Decimal(actual_line["energy_kwh"])
                    tariffs = contract.get("tariffs", contract.get("prices", [])) or []
                    projected_tariffs = forecast_tariffs(contract, tariffs, period_start_date)
                    remaining_gross_price = projected_gross_energy_price(contract, projected_tariffs, period_start_date, end_date,
                        now_local, self._direction)
                    tariff_key = CONF_PURCHASE_PRICE_NET if self._direction == "consumption" else CONF_FEED_IN_PRICE_NET
                    remaining_tariffs = [(first, stop, gross_decimal_from_net(tariff.get(tariff_key, 0), tariff.get(CONF_VAT_RATE, 19)))
                        for first, stop, tariff in tariff_intervals(contract, projected_tariffs, period_start_date, end_date)]
                    if self._data.get("vm_base_charge_owner", True):
                        remaining_base = remaining_base_charge(contract, projected_tariffs, actual_line, end_date, now_local)
                    else:
                        remaining_base = _Decimal(0)
                    current_tariff = tariff_intervals(contract, tariffs, period_start_date, now_date)[-1][2]
                    price = current_tariff.get(CONF_PURCHASE_PRICE_NET if self._direction == "consumption" else CONF_FEED_IN_PRICE_NET, 0)
                    vat = _Decimal(str(current_tariff.get(CONF_VAT_RATE, 19)))
                    vat_factor = _Decimal(1) + vat / _Decimal(100)
                    accrued_extra_charges = actual_line["charges"]
                    booking_payments, booking_credits, booking_corrections = (actual_line[key] for key in ("payments", "credits", "corrections"))
                    future_start = now_date + timedelta(days=1)
                    schedule = self._data.get("vm_contract_advance_schedules", {}).get(self._direction, {})
                    scope = self._data.get("vm_assignment_scopes", {}).get(self._direction, {})
                    future_groups = effective_advance_groups({"contract_snapshot": contract,
                        "temporal_advance_scopes_snapshot": scope.get("snapshot", {}).get("temporal_advance_scopes_snapshot", []),
                        "monthly_advances_snapshot": schedule.get("monthly_advances", self._data.get("monthly_advances", [])),
                        "advance_rates_snapshot": schedule.get("advance_rates", self._data.get("advance_rates", [])),
                        "advance_meter_ids": {self._direction: schedule.get("meter_ids", [self._entry_id])}},
                        self._entry_id, self._direction, future_start, end_date, [],
                        automatic=self._data.get("vm_advance_owners", {}).get(self._direction, True)) if future_start <= end_date else []
                    remaining_schedule = sum((_Decimal(str(g["total"])) for g in future_groups), _Decimal(0))
                else:
                    forecast_energy = calculate_meter_exchange_delta(
                        observed, forecast_baseline, self._data.get("meter_changes", []),
                        direction=self._direction, period_start=start, as_of=now_date,
                    )
                    if forecast_energy is None:
                        raise ValueError("Invalid cumulative exchange reading")
                scope = self._data.get("vm_assignment_scopes", {}).get(self._direction)
                shared = bool(scope and len(scope["meter_ids"]) > 1)
                forecast_args = {
                    "linear_only": shared,
                    "direction": self._direction,
                    "current_reading": str(forecast_energy),
                    "baseline_reading": "0",
                    "period_start": start, "today": now_date, "price_net": price,
                    "as_of": now_local,
                    "period_end_override": end_date.isoformat(),
                    "vat_rate": vat, "annual_base_price_net": self._data.get(CONF_BASE_PRICE_NET, 0),
                    "monthly_advance_net": average_gross / vat_factor if self._direction == "consumption" else self._data.get(CONF_MONTHLY_ADVANCE, 0),
                    "feed_in_monthly_advance_net": average_gross if self._direction == "feed_in" else self._data.get("feed_in_monthly_advance", 0),
                    "period_months": period_length, "history": self._history,
                    "booked_advances": actual_line["advances"] if actual_line is not None else self._booked_advances(period_start_date, now_date),
                    "actual_line": actual_line, "remaining_base_override": remaining_base,
                    "remaining_gross_price": remaining_gross_price,
                    "remaining_tariffs": remaining_tariffs,
                    "period_references": self._history.get("period_references"),
                    "planned_elapsed_advances": self._planned_elapsed_advances(period_start_date, now_date) if actual_line is None else None,
                    "future_scheduled_advances": remaining_schedule,
                    "season": current_season,
                    "hemisphere": "south" if float(latitude) < 0 else "north",
                    "latitude": latitude, "longitude": longitude,
                    "local_timezone": local_timezone,
                    "feed_in_directions": _feed_in_orientations(self._data),
                    "accrued_extra_charges": accrued_extra_charges,
                    "additional_payments": booking_payments,
                    "credits": booking_credits,
                    "corrections": booking_corrections,
                }
                from functools import partial
                from .startup import timed_call
                model_started = monotonic()
                result, executed = await self.hass.async_add_executor_job(
                    timed_call, partial(calculate_forecast, **forecast_args)
                )
                # Individual forecasts remain individual meter shares. A contract
                # recommendation must include every former and current participant
                # and is exposed exactly once on the current lead meter.
                result["forecast_contract_scope"] = None
                result["expected_contract_end_balance_eur"] = None
                result["expected_contract_end_balance_with_plan_eur"] = None
                result["contract_future_scheduled_advances_eur"] = None
                if shared:
                    result.update(forecast_contract_scope="shared", forecast_recommendation_available=False,
                                  forecast_recommendation_unavailable_reason="shared_contract_owner",
                                  recommended_monthly_advance_eur=0.0, recommended_monthly_advance_change_eur=None)
                    if str(self._entry_id) == scope["owner"]:
                        result["forecast_contract_scope"] = "owner"
                        try:
                            from .forecast import shared_assignment_forecast
                            readings = {str(m["id"]): current_reading(measurement_state(self.hass, m.get(f"{self._direction}_entity")))
                                        for m in scope["snapshot"]["meters_snapshot"] if str(m["id"]) in scope["active_ids"]}
                            readings[str(self._entry_id)] = observed
                            aggregate = await self.hass.async_add_executor_job(shared_assignment_forecast, scope, self._direction, readings, now_local)
                            result.update({k: v for k, v in aggregate.items() if k != "lines"})
                        except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError):
                            result["forecast_recommendation_unavailable_reason"] = "shared_contract_data_incomplete"
                self._forecast_timings["Prognosemodell"] = executed
                self._forecast_timings["Prognosemodell Executorwartezeit"] = max(0, monotonic() - model_started - executed)
                self._set_reliability_progress(65)

                hourly_evaluations = [] if getattr(self,"_automatic_overrides",{}) else list((getattr(self, "_learning_state", {}) or {}).get("evaluations", {}).values())
                from .reliability import derive_impact_weights
                impact_weights = derive_impact_weights(result)
                reliability_started = monotonic()
                reliability, executed = await self.hass.async_add_executor_job(timed_call, partial(resolve_forecast_reliability,
                    initial_score=None,
                    initial_created_at=getattr(self, "_reliability_started_at", None),
                    now=now_local,
                    evaluations=hourly_evaluations,
                    history={
                        **self._history,
                        "context_coverage_percent": 100.0 * sum((
                            bool(self._source),
                            location_known,
                            bool(period_start_date and end_date),
                            self._data.get(CONF_BASE_PRICE_NET) is not None,
                            self._data.get(CONF_PURCHASE_PRICE_NET) is not None,
                            bool(booking_payments),
                            bool(remaining_schedule),
                            bool(self._history.get("sample_count")),
                        )) / 8.0,
                    },
                    method=result.get("method", "linear_elapsed_period_average"),
                    provisional_hours=0.25,
                    reliability_context={
                        "billing_period_start": period_start_date,
                        "billing_period_end": end_date,
                        # A: measurable source-data freshness. Time of day,
                        # season and solar position influence the forecast
                        # model but are not proof of forecast reliability.
                        "forecast_factors": {
                            "meter_freshness": (
                                max(0.0, min(100.0, 100.0 * (1.0 - max(
                                    0.0, (now_local - (stamp or state.last_updated)).total_seconds()
                                ) / (7.0 * 86400.0))))
                                if state.last_updated and state.state not in ("unknown", "unavailable", "none", "")
                                else None
                            ),
                            **environmental_reliability_factors(
                                self.hass, self._data, dt_util.utcnow()
                            ),
                        },
                        # B: only objectively verifiable financial inputs.
                        # Optional bookings and future plans are not treated
                        # as paid amounts or as an automatic quality bonus.
                        "financial_factors": {
                            "valid_energy_tariff": (
                                100.0 if price is not None and _Decimal(str(price)) >= 0 else None
                            ),
                            "valid_billing_period": (
                                100.0 if period_start_date < end_date else None
                            ),
                            "valid_vat": (
                                100.0 if _Decimal("0") <= vat <= _Decimal("100") else None
                            ),
                        },
                        # Euro-impact weights; a zero-impact module is omitted.
                        # Weights are derived from actual forecast euros, not
                        # from the mere presence of a booking or a fixed split.
                        **impact_weights,
                    },
                ))
                self._forecast_timings["Zuverlässigkeit"] = executed
                self._forecast_timings["Zuverlässigkeit Executorwartezeit"] = max(0, monotonic() - reliability_started - executed)
                self._set_reliability_progress(90)
                reliability.update({
                    "forecast_recommendation_available": bool(
                        result.get("forecast_recommendation_available")
                    ),
                    "forecast_recommendation_unavailable_reason": result.get(
                        "forecast_recommendation_unavailable_reason"
                    ),
                    "forecast_recommendation_is_initial": bool(reliability.get("forecast_reliability_is_initial", False)),
                    "forecast_reliability_start_value": None,
                    "forecast_reliability_last_evaluated": (
                        self._reliability_state.get("last_evaluated") if self._reliability_state else None
                    ),
                })
                if latitude is not None and longitude is not None:
                    solar = solar_position(now_local, latitude, longitude)
                    solar_events = sunrise_sunset(now_date, latitude, longitude, local_timezone)
                    solar_attrs = {
                        "forecast_solar_position_used": True,
                        "forecast_solar_elevation_deg": round(solar["elevation_deg"], 2),
                        "forecast_solar_azimuth_deg": round(solar["azimuth_deg"], 2),
                        "forecast_solar_daylight_hours": round(daylight_hours(now_date, latitude), 2),
                        "forecast_sunrise_local": solar_events["sunrise"].isoformat() if solar_events["sunrise"] else None,
                        "forecast_sunset_local": solar_events["sunset"].isoformat() if solar_events["sunset"] else None,
                        "forecast_solar_polar_day": solar_events["polar_day"],
                        "forecast_solar_directions_used": _feed_in_orientations(self._data) if self._direction == "feed_in" else [],
                        "forecast_feed_in_orientation": _feed_in_orientations(self._data) if self._direction == "feed_in" else None,
                    }
                else:
                    solar_attrs = {"forecast_solar_position_used": False}

                self._attr_extra_state_attributes.update(result)
                self._attr_extra_state_attributes.update(solar_attrs)
                self._attr_extra_state_attributes.update(reliability)
                self._attr_extra_state_attributes.update({
                    "expected_future_advances_eur": float(remaining_schedule.quantize(_Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "forecast_history_used": bool(self._history.get("usable")),
                    "forecast_history_coverage_percent": self._history.get("coverage_percent", 0),
                    "forecast_history_gap_days_max": self._history.get("gap_days_max", 0),
                    "forecast_history_sample_count": self._history.get("sample_count", 0),
                    "forecast_status": "ok",
                })
                self._cached_native_value = (
                    result["expected_year_end_balance_eur"] if self._metric == "annual_balance"
                    else result["recommended_monthly_advance_eur"]
                )
                self._set_reliability_progress(100, complete=True)
            except (TypeError, ValueError, ArithmeticError) as err:
                self._cached_native_value = None
                self._attr_extra_state_attributes["forecast_status"] = "invalid_basis"
                self._attr_extra_state_attributes["forecast_error"] = str(err)
                self._set_reliability_progress(100, complete=True)
            except Exception as err:  # noqa: BLE001
                self._cached_native_value = None
                _LOGGER.exception(
                    "VerbrauchsMonitor: Prognoseberechnung fehlgeschlagen (%s, %s)",
                    self._entry_id, self._direction,
                )
                self._attr_extra_state_attributes["forecast_status"] = "calculation_error"
                self._attr_extra_state_attributes["forecast_error"] = f"{type(err).__name__}: {err}"
                self._set_reliability_progress(100, complete=True)

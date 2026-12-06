"""Sensor mirrors for configured VerbrauchsMonitor source entities."""
from __future__ import annotations

import asyncio
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .backup_gate import async_database_job
from .runtime_storage import Store
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval, async_track_time_change
from homeassistant.util import dt as dt_util
from types import SimpleNamespace
import logging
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
    contracts = {c.get("id"): c for c in entry.options.get("contracts", [])}
    from .database import load_data
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    ledger = runtime.get("setup_ledger")
    if ledger is None:
        ledger = await async_database_job(hass, load_data, hass)
    entities = []
    configured_meters = entry.options.get("meters", [])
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
        contract = contracts.get(meter.get("contract_id"), {})
        # Only explicitly assigned records for this logical meter and direction
        # are exposed to its calculation; unresolved legacy bookings are excluded.
        meter_bookings = [b for b in ledger.get("bookings", []) if b.get("status") == "assigned" and b.get("meter_id") == meter.get("id")]
        monthly_records = [r for r in ledger.get("monthly_advances", []) if r.get("meter_id") == meter.get("id") and not r.get("superseded")]
        merged = {
            **contract, **meter,
            CONF_METER_NAME: meter.get("name", "Stromzähler"),
            "bookings": meter_bookings,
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
        consumption_contract = contracts.get(meter.get("consumption_contract_id") or meter.get("contract_id"), {})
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
            direction: contracts.get(meter.get(f"{direction}_contract_id") or (None if direction in meter.get("contract_reset_pending", []) else meter.get("contract_id")), {})
            for direction in ("consumption", "feed_in")
        }
        merged["vm_contract_reset_unassigned"] = [direction for direction in meter.get("contract_reset_pending", [])
            if not merged["vm_direction_contracts"].get(direction)]
        linked = meter.get("consumption_contract_id") or meter.get("contract_id")
        eligible = [candidate for candidate in configured_meters
                    if candidate.get("consumption_entity")
                    and not candidate.get("exchange_prepared")
                    and str(candidate.get("meter_status", "aktiv")).lower() == "aktiv"
                    and (candidate.get("consumption_contract_id") or candidate.get("contract_id")) == linked]
        merged["vm_physical_meter_periods"] = list({str(record["id"]): record
            for source in (ledger, entry.options) for record in source.get("physical_meter_periods", [])
            if record.get("id") and str(record.get("meter_id")) == str(meter.get("id"))}.values())
        merged["vm_advance_owners"] = {}
        for direction in ("consumption", "feed_in"):
            linked_id = meter.get(f"{direction}_contract_id") or meter.get("contract_id")
            candidates = [m for m in configured_meters if m.get(f"{direction}_entity")
                          and not m.get("exchange_prepared") and str(m.get("meter_status", "aktiv")).lower() == "aktiv"
                          and (m.get(f"{direction}_contract_id") or m.get("contract_id")) == linked_id]
            merged["vm_advance_owners"][direction] = not candidates or candidates[0].get("id") == meter.get("id")
        merged["vm_base_charge_owner"] = not linked or not eligible or eligible[0].get("id") == meter.get("id")
        meter_entry = SimpleNamespace(entry_id=meter.get("id", entry.entry_id), data=merged, vm_reset_cache={}, vm_reset_lock=asyncio.Lock())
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
        consumption_contract_id = meter.get("consumption_contract_id") or meter.get("contract_id")
        feed_in_contract_id = meter.get("feed_in_contract_id") or meter.get("contract_id")
        if meter.get(CONF_CONSUMPTION_ENTITY):
            price_contract = contracts.get(consumption_contract_id, {})
            if price_contract.get(CONF_PURCHASE_PRICE_NET) not in (None, ""):
                entities.append(VerbrauchsMonitorGrossPriceSensor(
                    hass, meter, price_contract, "consumption"
                ))
        if meter.get(CONF_FEED_IN_ENTITY):
            price_contract = contracts.get(feed_in_contract_id, {})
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
    if elapsed >= 8:
        _LOGGER.warning("VerbrauchsMonitor: Sensorregistrierung vorbereiten dauerte %.2f s (%d Entitäten)", elapsed, len(entities))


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
    """Build native sensor entities only for directions configured on this physical meter."""
    entities = []
    has_consumption = bool(entry.data.get(CONF_CONSUMPTION_ENTITY))
    for config_key, (role, label, icon) in ROLE_CONFIG.items():
        source = entry.data.get(config_key)
        if source:
            entities.append(VerbrauchsMonitorMirrorSensor(entry, source, role, label, icon))
    if has_consumption:
        entities.append(VerbrauchsMonitorBalanceSensor(entry, "consumption"))
        entities.append(VerbrauchsMonitorDailyEnergySensor(entry, "consumption"))
        entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "consumption", "week"))
        entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "consumption", "month"))
        entities.append(VerbrauchsMonitorPeriodEnergySensor(entry, "consumption", "year"))
    if has_feed_in:
        entities.append(VerbrauchsMonitorBalanceSensor(entry, "feed_in"))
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
        self._attr_native_value = self._calculate_value()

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
        # These are role-defined entities, not generic mirrors of source metadata.
        # A physical energy counter is cumulative, even if a source incorrectly
        # declares measurement. Keep attributes stable during source outages.
        is_power = role.endswith("_power")
        self._attr_native_unit_of_measurement = "W" if is_power else "kWh"
        self._attr_device_class = "power" if is_power else "energy"
        self._attr_state_class = "measurement" if is_power else "total_increasing"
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
            "meter_number": entry.data.get(CONF_METER_NUMBER),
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
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self._source], self._async_source_changed
            )
        )

    @callback
    def _async_source_changed(self, event) -> None:
        """Update the mirror when its source changes."""
        self._copy_source_state()
        self.async_write_ha_state()

    def _copy_source_state(self) -> None:
        """Publish a normalized state without inventing fallback values."""
        state = self.hass.states.get(self._source)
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
        self._attr_extra_state_attributes["source_status"] = "ok"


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


def _schedule_sensor_restore(entity, coroutine, label, priority=20):
    """Enqueue startup work without awaiting it; cancel on entity removal."""
    queue = getattr(entity, "_vm_startup_queue", None)
    if queue is not None:
        entity.async_on_remove(queue.submit(label, priority, coroutine))
        return
    # Compatibility for individually constructed entities/test fixtures.
    async def restore():
        started = monotonic()
        try:
            await coroutine()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Initialisierung fehlgeschlagen (%s)", label)
        finally:
            elapsed = monotonic() - started
            if elapsed >= 10:
                _LOGGER.warning("VerbrauchsMonitor: Hintergrundinitialisierung %s dauerte %.2f s", label, elapsed)
    hass = entity.hass or getattr(getattr(entity, "platform", None), "hass", None)
    task = hass.async_create_background_task(restore(), f"vm restore {label}")
    entity.async_on_remove(task.cancel)


def _publish_restored_meter(entity, initial_state):
    """Catch up with live changes that happened during the historical lookup."""
    state = entity.hass.states.get(entity._source) if entity._source else None
    if state is not None and state is not initial_state and not _is_transient_unavailable_state(state):
        entity._changed(SimpleNamespace(data={"new_state": state}))
    entity.async_write_ha_state()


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
        state = self.hass.states.get(self._source) if self._source else None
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
        """Recover today's first reading from Recorder; never invent a zero baseline."""
        if not self._source:
            return
        try:
            from homeassistant.components.recorder import get_instance, history
            from datetime import datetime, time
            midnight = dt_util.as_local(datetime.combine(dt_util.now().date(), time.min, tzinfo=dt_util.now().tzinfo))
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
            candidates = [self._valid_reading(reading_from_state(item)) for item in states]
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
                current_state = self.hass.states.get(self._source)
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

    async def _save_baseline(self):
        _note_first_period_measurement(self)
        await self._store.async_save({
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
        if _is_transient_unavailable_state(state):
            return
        value, status = validate_reading(reading_from_state(state), self._current)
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
            self.hass.async_create_task(self._save_baseline())
        else:
            _LOGGER.warning("VerbrauchsMonitor: ungültiger Messwert ignoriert (%s): %r", self._source, state.state if state else None)
            return
        _note_first_period_measurement(self)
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
        state = self.hass.states.get(self._source) if self._source else None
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

    def __init__(self, entry, direction: str, period: str) -> None:
        self._entry_id = entry.entry_id
        self._data = direction_meter_data(entry.data, direction)
        self._startup_reset_cache = getattr(entry, "vm_reset_cache", None)
        self._startup_reset_lock = getattr(entry, "vm_reset_lock", None)
        self._direction = direction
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

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        await _async_migrate_entity_id(self)
        _schedule_sensor_restore(self, self._async_restore_startup, f"{self._entry_id}/{self._direction}/{self._period}", priority=20)

    async def _async_restore_startup(self):
        """Load persisted state before subscribing or publishing period values."""
        self._store = Store(self.hass, 1, f"{DOMAIN}_{self._period}_{self._entry_id}_{self._direction}")
        today_key, period_start = _period_key_and_start(dt_util.now(), self._period)
        state = self.hass.states.get(self._source) if self._source else None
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
        try:
            from homeassistant.components.recorder import get_instance, history
            recorder = get_instance(self.hass)
            rows = await recorder.async_add_executor_job(
                history.get_significant_states, self.hass, period_start, None,
                [self._source], None, True, False, False, False, False,
            )
            values = [self._valid_reading(reading_from_state(item)) for item in rows.get(self._source, [])]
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

    @callback
    def _changed(self, event):
        state = event.data.get("new_state")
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
                self.hass.async_create_task(self._save())
                _note_first_period_measurement(self)
                self.async_write_ha_state()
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
            self.hass.async_create_task(self._save())
            _note_first_period_measurement(self)
            self.async_write_ha_state()
            return
        self._current = value
        self._last_current = value
        self.hass.async_create_task(self._save())
        if not self._ready and self._baseline is None:
            key, _ = _period_key_and_start(dt_util.now(), self._period)
            self._baseline = value
            self._period_key = key
            self._period_start_at = dt_util.now().isoformat()
            self._partial = True
            self._ready = True
            self.hass.async_create_task(self._save())
        _note_first_period_measurement(self)
        self.async_write_ha_state()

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
        state = self.hass.states.get(self._source) if self._source else None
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
        self.hass.async_create_task(self._save())
        _note_first_period_measurement(self)
        self.async_write_ha_state()

    @property
    def native_value(self):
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
        if marker != entry.data.get("billing_period_start") or not marker:
            data.pop("billing_period_end", None)
            data.pop("billing_end", None)
        data["bookings"] = [booking for booking in entry.data.get("bookings", [])
                                  if not booking.get("contract_id") or str(booking.get("contract_id")) == str(contract.get("id"))]
        data["monthly_advances"] = [record for record in entry.data.get("monthly_advances", [])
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
            "meter_number": entry.data.get(CONF_METER_NUMBER),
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
        self._balance_task = None
        self._balance_dirty = False
        self._balance_initializing = True
        self._balance_last_started = None
        self._balance_removed = False
        self.async_on_remove(self._cancel_balance_refresh)
        _schedule_sensor_restore(self, self._async_initialize_balance,
                                 f"{self._entry_id}/{self._direction}/balance", priority=10)

    async def _async_initialize_balance(self):
        """Subscribe before reading, so changes during initial I/O are retained."""
        if self._source:
            self.async_on_remove(async_track_state_change_event(self.hass, [self._source], self._changed))
        self.async_on_remove(async_track_time_change(
            self.hass, self._periodic_accounting_refresh, hour=0, minute=0, second=0
        ))
        try:
            await self._async_calculate_balance()
        finally:
            self._balance_initializing = False
        if self._balance_dirty:
            self._request_balance_refresh()

    def _cancel_balance_refresh(self):
        """Stop publication and cancel the coalesced worker on entity removal."""
        self._balance_removed = True
        if self._balance_task is not None:
            self._balance_task.cancel()

    def _request_balance_refresh(self):
        """Coalesce rapid readings; at most one calculation per second."""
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
                if self._balance_last_started is not None:
                    await asyncio.sleep(max(0, 1 - (monotonic() - self._balance_last_started)))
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
        """Coalesce live source changes without blocking the state callback."""
        self._request_balance_refresh()

    async def _async_calculate_balance(self):
        """Capture HA inputs on-loop; apply one complete executor result on-loop."""
        from copy import deepcopy
        from .meter_readings import current_reading
        self._balance_last_started = monotonic()
        state = self.hass.states.get(self._source) if self._source else None
        unavailable = _is_transient_unavailable_state(state)
        current = None if unavailable else current_reading(state)
        value, attrs = await self.hass.async_add_executor_job(
            self._calculate_native_value, deepcopy(self._data), self._entry_id, self._direction,
            current, dt_util.now().date(), unavailable,
        )
        if not self._balance_removed:
            self._attr_extra_state_attributes = {**self._balance_static_attrs, **attrs}
            self._cached_native_value = value
            self.async_write_ha_state()

    @property
    def native_value(self):
        """Return the last completed accounting result without recalculation."""
        return getattr(self, "_cached_native_value", None)

    @staticmethod
    def _calculate_native_value(data, entry_id, direction, current, today, unavailable):
        """Calculate an isolated accounting snapshot, without accessing HA or entity state."""
        attrs = {}
        from datetime import date
        from decimal import Decimal
        attrs["vm_balance_reconciled"] = False
        attrs["billing_status"] = "billing_data_incomplete"
        if direction in data.get("vm_contract_reset_unassigned", []):
            attrs["billing_status"] = "missing_contract"
            return None, attrs
        if direction == "consumption" and data.get("scheduled_consumption_baseline_missing"):
            attrs["billing_status"] = "missing_scheduled_tariff_baseline"
            return None, attrs
        if unavailable:
            attrs["billing_status"] = "source_unavailable"
            return None, attrs
        try:
            from .pricing import billing_window
            from .settlement_report import live_settlement_line
            start_date, cutoff = billing_window(data, direction, today)
            # The header uses the contract-specific full period, not the live cutoff.
            planned_start, planned_end = billing_window({**data, "billing_period_months": data.get("billing_period_months") or 12}, direction, date.max)
            if planned_start is not None:
                attrs.update(vm_billing_period_start=planned_start.isoformat(), vm_billing_period_end=planned_end.isoformat())
            if current is None or start_date is None or start_date > cutoff or cutoff != today:
                return None, attrs
            start_text = start_date.isoformat()
            line = live_settlement_line(data, entry_id, direction, current, start_date, cutoff)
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
            attrs["monthly_advances_due"] = float(advances)
            attrs["monthly_advances_paid"] = float(advances)
            attrs["monthly_advance_groups"] = line["advance_groups"]

            credits = Decimal(line["credits"])
            additional_payments = Decimal(line["payments"])
            extra_charges = Decimal(line["charges"])
            corrections = Decimal(line["corrections"])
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
                "vm_total_costs": float(energy_amount + base_gross + extra_charges),
                "vm_gross_tariff_ct_kwh": float(price),
                "vm_money_rounding": "ROUND_HALF_UP_per_line_item",
                "vm_credits": float(credits),
                "vm_additional_payments": float(additional_payments),
                "vm_corrections": float(corrections),
                "vm_advances": float(advances),
                "vm_account_corrections": float(corrections),
                "vm_monthly_advances_paid": float(advances),
                "vm_balance_reconciled": True,
                "billing_status": "ok",
                "vm_current_reading": float(current),
                "vm_additional_payment_count": sum(b.get("booking_type") == "payment" and Decimal(str(b.get("amount", 0))) != 0 for b in relevant_bookings),
                "vm_correction_count": sum(b.get("booking_type") == "correction" and Decimal(str(b.get("amount", 0))) != 0 for b in relevant_bookings),
                "vm_billing_start": start_text,
                "vm_billing_cutoff": cutoff.isoformat(),
            })
            return float(final_balance), attrs
        except (TypeError, ValueError, ArithmeticError):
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
        self._metric = metric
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
        self._reliability_state = None
        from datetime import datetime, timezone
        self._reliability_started_at = datetime.now(timezone.utc)
        learning_key = f"{DOMAIN}_{self._entry_id}_{self._direction}_hourly_learning"
        self._learning_store = Store(hass, 1, learning_key)
        self._learning_backup_store = Store(hass, 1, f"{learning_key}_backup")
        self._forecast_result_store = Store(hass, 1, f"{DOMAIN}_{self._entry_id}_{self._direction}_forecast_result")
        self._last_forecast_snapshot = None
        self._forecast_last_saved = None
        self._forecast_pending = set()
        self._forecast_task = None
        self._forecast_initializing = True
        self._learning_state = None
        self._forecast_removed = False
        self.async_on_remove(self._cancel_forecast_work)
        _schedule_sensor_restore(self, self._async_initialize_forecast,
                                 f"{self._entry_id}/{self._direction}/forecast", priority=100)

    async def _async_initialize_forecast(self):
        """Restore once per direction; subscribe and publish one common result."""
        hass = self.hass or getattr(self.platform, "hass", None)
        timings = {}
        try:
            started = monotonic()
            if self._source:
                from datetime import timedelta
                tracked_entities = list(dict.fromkeys([self._source, *self._environment_entities]))
                self.async_on_remove(async_track_state_change_event(hass, tracked_entities, self._changed))
                self.async_on_remove(async_track_time_interval(hass, self._periodic_refresh, timedelta(days=1)))
                self.async_on_remove(async_track_time_interval(hass, self._periodic_hourly_learning, timedelta(hours=1)))
                self.async_on_remove(async_track_time_interval(hass, self._periodic_season_refresh, timedelta(hours=1)))
                await self._async_restore_forecast_result()
                await self._async_ensure_learning_state()
                timings["Lernspeicher"] = monotonic() - started
                started = monotonic()
                await self._async_refresh_history(publish=False)
                timings["Recorder/History"] = monotonic() - started
                timings.update(getattr(self, "_history_timings", {}))
                started = monotonic()
                await self._async_hourly_learning(publish=False)
                timings["Lernzyklus"] = monotonic() - started
            # No synthetic starting score is stored. One calculation feeds both outputs.
            # State events during loading are already covered by its fresh input.
            self._forecast_pending.discard("refresh")
            started = monotonic()
            await self._async_refresh_forecast_and_write()
            timings["Prognose"] = monotonic() - started
            timings.update(getattr(self, "_forecast_timings", {}))
        finally:
            self._forecast_initializing = False
        if self._forecast_pending:
            self._request_forecast_work("refresh")
        return timings

    def _cancel_forecast_work(self):
        """Cancel runtime work on removal; the startup queue cancels restoration."""
        self._forecast_removed = True
        self._forecast_pending.clear()
        if self._forecast_task is not None:
            self._forecast_task.cancel()

    def _request_forecast_work(self, kind):
        """Coalesce callbacks into a single bounded, serialized runtime worker."""
        if self._forecast_removed:
            return
        self._forecast_pending.add(kind)
        if not self._forecast_initializing and self._forecast_task is None:
            self._forecast_task = self.hass.async_create_background_task(
                self._async_drain_forecast(), f"vm forecast {self._entry_id}/{self._direction}")

    async def _async_drain_forecast(self):
        """Process each pending history/learning request once, then calculate once."""
        try:
            await asyncio.sleep(0)
            while self._forecast_pending and not self._forecast_removed:
                pending = set(self._forecast_pending)
                self._forecast_pending.clear()
                if "history" in pending:
                    await self._async_refresh_history(publish=False)
                if "learning" in pending:
                    await self._async_hourly_learning(publish=False)
                # Updates received during data loading are covered by the new
                # reading captured by this calculation; updates during the
                # calculation remain queued for the next iteration.
                self._forecast_pending.discard("refresh")
                await self._async_refresh_forecast_and_write()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Prognoseaktualisierung fehlgeschlagen (%s/%s)", self._entry_id, self._direction)
        finally:
            self._forecast_task = None

    def _publish_forecast(self):
        """Publish the owner's complete result and update the second entity."""
        if getattr(self, "_forecast_removed", False):
            return
        self.async_write_ha_state()
        group = getattr(self, "_vm_forecast_group", None)
        if group is not None:
            group.publish(self)

    def _forecast_fingerprint(self):
        """Reject restored forecasts after any relevant financial/source change."""
        import hashlib
        import json
        keys = ("consumption_entity", "feed_in_entity", "vm_direction_contracts",
                "billing_period_start", "billing_period_end", "billing_end", "billing_period_months",
                "contract_start", "contract_end", "consumption_baseline_period_start", "feed_in_baseline_period_start",
                "previous_consumption_reading", "previous_feed_in_reading", "meter_changes",
                "bookings", "monthly_advances", "advance_rates", "vm_advance_owners", "vm_base_charge_owner",
                "vat_rate", "purchase_price_net", "feed_in_price_net", "base_price_net", "monthly_advance", "feed_in_monthly_advance",
                "vm_contract_reset_unassigned", "scheduled_consumption_baseline_missing")
        payload = {key: self._data.get(key) for key in keys}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

    def _apply_stale_forecast(self, snapshot):
        """Publish a clearly labelled, period-valid previous result."""
        from datetime import date
        from .pricing import billing_window
        from math import isfinite
        if not isinstance(snapshot, dict) or snapshot.get("fingerprint") != self._forecast_fingerprint():
            return False
        attrs = snapshot.get("attributes")
        if not isinstance(attrs, dict) or attrs.get("forecast_status") != "ok":
            return False
        if self._direction in self._data.get("vm_contract_reset_unassigned", []) or (self._direction == "consumption" and self._data.get("scheduled_consumption_baseline_missing")):
            return False
        try:
            start, end = billing_window(self._data, self._direction, date.max)
            if not start or not start <= dt_util.now().date() <= end or attrs.get("period_end") != end.isoformat():
                return False
            metric = "expected_year_end_balance_eur" if self._metric == "annual_balance" else "recommended_monthly_advance_eur"
            value = float(attrs[metric])
            if not isfinite(value):
                return False
        except (ValueError, KeyError, TypeError, OverflowError):
            return False
        # Stored forecasts may predate routing metadata or a meter rename.
        # Current configuration, never the saved snapshot, owns identity.
        self._attr_extra_state_attributes.update({**attrs, **self._forecast_identity_attributes,
                                                  "forecast_status": "stale", "forecast_stale": True})
        self._cached_native_value = value
        return True

    async def _async_restore_forecast_result(self):
        """Recover the last result before expensive Recorder/history work."""
        try:
            snapshot = await self._forecast_result_store.async_load()
            if self._apply_stale_forecast(snapshot):
                self._last_forecast_snapshot = snapshot
                self._publish_forecast()
        except Exception:
            _LOGGER.warning("VerbrauchsMonitor: Gespeicherte Prognose konnte nicht geladen werden (%s/%s)", self._entry_id, self._direction, exc_info=True)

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
        self._request_forecast_work("refresh")

    async def _async_hourly_learning(self, *, publish=True):
        """Persist immutable hourly predictions and compare them with Recorder actuals.

        This runs once per logical meter/direction (the active forecast owner),
        keeping consumption and feed-in learning histories completely separate.
        """
        if not self._source or not getattr(self, "_learning_store", None):
            return
        if not await self._async_ensure_learning_state():
            return
        try:
            from datetime import timedelta
            from homeassistant.components.recorder import statistics
            from homeassistant.util import dt as dt_util
            now = dt_util.now()
            utc_now = dt_util.utcnow()
            start = utc_now - timedelta(days=4)
            from homeassistant.components.recorder import get_instance
            recorder = get_instance(self.hass)
            rows = await recorder.async_add_executor_job(
                _energy_statistics, statistics.statistics_during_period, self.hass, start, utc_now,
                {self._source}, "hour", {"energy": "kWh"}, {"sum", "state"}
            )
            # Use this meter/direction's recent measured daily profile as scale.
            # The generic solar/household prior only distributes that energy by hour.
            daily_rates = list((self._history.get("monthly_daily_kwh") or {}).values())
            daily_energy = (sum(float(x) for x in daily_rates) / len(daily_rates)) if daily_rates else 0.0
            state = self.hass.states.get(self._source)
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
            from .forecast_runtime import calculate_learning_update
            self._learning_state, measured = await self.hass.async_add_executor_job(
                calculate_learning_update, rows.get(self._source, []), self._learning_state,
                self._entry_id, self._direction, now, utc_now, daily_energy,
                self.hass.config.latitude, self.hass.config.longitude, _feed_in_orientations(self._data),
            )
            await self._learning_store.async_save(self._learning_state)
            # Keep a second persistent copy; both stores use Home Assistant's
            # atomic SQLite runtime-state writes and remain independent of integration updates.
            await self._learning_backup_store.async_save(self._learning_state)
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
        """Load this meter/direction history daily through Recorder, off the event loop."""
        if not self._source:
            return
        try:
            from datetime import timedelta
            from homeassistant.components.recorder import history
            from homeassistant.util import dt as dt_util
            end = dt_util.utcnow()
            start = end - timedelta(days=366 * 2 + 7)
            samples = []
            recorder_started = monotonic()
            self._history_timings = {}
            # Long-term statistics survive the normal detailed-history purge.
            # They are available for cumulative sensors with a supported
            # state_class (total/total_increasing); unsupported entities fall
            # back to the detailed Recorder history below.
            try:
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
                for item in states.get(self._source, []):
                    timestamp = getattr(item, "last_updated", None) or getattr(item, "last_changed", None)
                    value = reading_from_state(item)
                    if timestamp is not None and value is not None:
                        samples.append((timestamp, value))
            from .forecast import evaluate_history
            from functools import partial
            from .startup import timed_call
            self._history_timings["Recorder-Abfrage inkl. Wartezeit"] = monotonic() - recorder_started
            evaluation_started = monotonic()
            self._history, executed = await self.hass.async_add_executor_job(
                timed_call, partial(evaluate_history, samples, today=dt_util.now().date()))
            self._history_timings["Historienauswertung"] = executed
            self._history_timings["Historienauswertung Executorwartezeit"] = max(0, monotonic() - evaluation_started - executed)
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
            solar = solar_position(now_local, self.hass.config.latitude, self.hass.config.longitude)
            self._attr_extra_state_attributes.update({
                "forecast_solar_elevation_deg": round(solar["elevation_deg"], 2),
                "forecast_solar_azimuth_deg": round(solar["azimuth_deg"], 2),
                "forecast_daylight_hours": round(daylight_hours(now_local.date(), self.hass.config.latitude), 2),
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

    def _configured_season(self):
        """Resolve the current astronomical season from HA's global location."""
        from homeassistant.util import dt as dt_util
        from .seasons import current_ha_season
        return current_ha_season(self.hass, dt_util.now())

    def _booked_advances(self, period_start, as_of):
        """Return automatically effective advances using the report engine."""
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
        groups = effective_advance_groups({"contract_snapshot": contract,
            "monthly_advances_snapshot": self._data.get("monthly_advances", []),
            "advance_rates_snapshot": self._data.get("advance_rates", [])},
            self._entry_id, self._direction, period_start, as_of, bookings,
            automatic=self._data.get("vm_advance_owners", {}).get(self._direction, True))
        return sum((Decimal(str(g["total"])) for g in groups), Decimal(0))

    @property
    def native_value(self):
        """Return the last asynchronously calculated value without blocking HA."""
        return self._cached_native_value

    async def _async_refresh_forecast_and_write(self):
        """Refresh the cached forecast and publish its new state."""
        await self._async_refresh_forecast_value()
        status = self._attr_extra_state_attributes.get("forecast_status")
        snapshot = getattr(self, "_last_forecast_snapshot", None)
        if status == "ok":
            self._attr_extra_state_attributes.update(forecast_stale=False, forecast_calculated_at=dt_util.now().isoformat())
            self._attr_extra_state_attributes.pop("forecast_error", None)
            if getattr(self, "_forecast_result_store", None) is not None:
                self._last_forecast_snapshot = {"fingerprint": self._forecast_fingerprint(),
                    "attributes": dict(self._attr_extra_state_attributes)}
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
        if self._direction in self._data.get("vm_contract_reset_unassigned", []):
            self._cached_native_value = None
            self._attr_extra_state_attributes["forecast_status"] = "missing_contract"
            self._set_reliability_progress(100, complete=True)
            return
        if self._direction == "consumption" and self._data.get("scheduled_consumption_baseline_missing"):
            self._cached_native_value = None
            self._attr_extra_state_attributes["forecast_status"] = "missing_scheduled_tariff_baseline"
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
            state = self.hass.states.get(self._source)
            if state is None or state.state in ("unknown", "unavailable"):
                self._cached_native_value = None
                self._attr_extra_state_attributes["forecast_status"] = "source_unavailable"
                self._set_reliability_progress(100, complete=True)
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
                from homeassistant.util import dt as dt_util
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
                latitude = self.hass.config.latitude
                longitude = self.hass.config.longitude
                from .measurement_validation import calculate_meter_exchange_delta
                forecast_baseline = self._data.get(
                    "previous_consumption_reading" if self._direction == "consumption"
                    else "previous_feed_in_reading", 0)
                from .meter_readings import current_reading
                observed = current_reading(state)
                actual_line = None
                remaining_base = None
                if self._data.get("vm_direction_contracts", {}).get(self._direction):
                    from .pricing import billing_window, tariff_intervals, calendar_base_charge
                    from .settlement_report import live_settlement_line, effective_advance_groups
                    contract = self._data["vm_direction_contracts"][self._direction]
                    period_start_date, end_date = billing_window(self._data, self._direction, _date.max)
                    if not period_start_date <= now_date <= end_date:
                        raise ValueError("Forecast outside current billing period")
                    start = period_start_date.isoformat()
                    actual_line = await self.hass.async_add_executor_job(
                        live_settlement_line, self._data, self._entry_id, self._direction,
                        observed, period_start_date, now_date)
                    forecast_energy = _Decimal(actual_line["energy_kwh"])
                    tariffs = contract.get("tariffs", contract.get("prices", [])) or []
                    if self._direction == "consumption" and self._data.get("vm_base_charge_owner", True):
                        full_base = sum((calendar_base_charge(tariff, day, stop) for day, stop, tariff in
                                         tariff_intervals(contract, tariffs, period_start_date, end_date)), _Decimal(0))
                        remaining_base = max(_Decimal(0), full_base - _Decimal(actual_line["base_amount"]))
                    else:
                        remaining_base = _Decimal(0)
                    current_tariff = tariff_intervals(contract, tariffs, period_start_date, now_date)[-1][2]
                    price = current_tariff.get(CONF_PURCHASE_PRICE_NET if self._direction == "consumption" else CONF_FEED_IN_PRICE_NET, 0)
                    vat = _Decimal(str(current_tariff.get(CONF_VAT_RATE, 19)))
                    vat_factor = _Decimal(1) + vat / _Decimal(100)
                    accrued_extra_charges = actual_line["charges"]
                    booking_payments, booking_credits, booking_corrections = (actual_line[key] for key in ("payments", "credits", "corrections"))
                    future_start = now_date + timedelta(days=1)
                    future_groups = effective_advance_groups({"contract_snapshot": contract,
                        "monthly_advances_snapshot": self._data.get("monthly_advances", []),
                        "advance_rates_snapshot": self._data.get("advance_rates", [])},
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
                forecast_args = {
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
                self._forecast_timings["Prognosemodell"] = executed
                self._forecast_timings["Prognosemodell Executorwartezeit"] = max(0, monotonic() - model_started - executed)
                self._set_reliability_progress(65)

                hourly_evaluations = list((getattr(self, "_learning_state", {}) or {}).get("evaluations", {}).values())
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
                            latitude is not None and longitude is not None,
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
                                    0.0, (now_local - state.last_updated).total_seconds()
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

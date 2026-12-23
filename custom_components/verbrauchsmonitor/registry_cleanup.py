"""Registry expectations matching the actual configured native sensors."""
from __future__ import annotations

from .const import ROLE_CONFIG
from .naming import slugify_meter_name, meter_entity_object_ids


def expected_sensor_unique_ids(options: dict, fallback_entry_id: str) -> set[str]:
    """Keep every registered live sensor, including all eight period sensors."""
    return set(expected_entity_ids(options, fallback_entry_id))


def expected_entity_ids(options: dict, fallback_entry_id: str = "") -> dict[str, str]:
    """Map native unique IDs to canonical entity IDs; prepared meters own none."""
    expected: dict[str, str] = {}
    contracts = {c.get("id"): c for c in options.get("contracts", [])}
    for meter in options.get("meters", []):
        if meter.get("exchange_prepared") or str(meter.get("meter_status", "aktiv")).strip().lower() != "aktiv":
            continue
        meter_id = str(meter.get("id") or fallback_entry_id)
        if not meter_id:
            continue
        name = str(meter.get("name") or "Stromzähler")
        slug = slugify_meter_name(name)
        ids = meter_entity_object_ids(name)
        for config_key, (role, _label, _icon) in ROLE_CONFIG.items():
            if meter.get(config_key):
                expected[f"{meter_id}_{role}"] = f"sensor.{ids[role]}"
        for direction, price_key in (("consumption", "purchase_price_net"), ("feed_in", "feed_in_price_net")):
            if not meter.get(f"{direction}_entity"):
                continue
            from .manual_source import manual_direction, manual_source_id
            if manual_direction(meter,direction):
                expected[f"{meter_id}_manual_{direction}"]=manual_source_id(meter_id,direction)
            expected[f"{meter_id}_{slug}_{direction}_kontostand"] = f"sensor.{ids[f'{direction}_balance']}"
            for period in ("today", "week", "month", "year"):
                expected[f"{meter_id}_{slug}_{direction}_{period}"] = f"sensor.{ids[f'{direction}_{period}']}"
            contract = contracts.get(meter.get(f"{direction}_contract_id") or meter.get("contract_id"), {})
            if contract.get(price_key) not in (None, ""):
                role = f"{direction}_gross_price"
                expected[f"{meter_id}_{role}"] = f"sensor.{ids[role]}"
            if meter.get(f"forecast_{direction}_enabled", direction == "consumption"):
                for metric in ("annual_balance", "monthly_advance"):
                    role = f"{direction}_prognose_{metric}"
                    expected[f"{meter_id}_{role}"] = f"sensor.verbrauchsmonitor_{slug}_{role}"
    return expected

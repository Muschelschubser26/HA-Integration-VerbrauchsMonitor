"""Internal media catalogue without enabling water or gas billing."""
from dataclasses import dataclass
from enum import IntEnum


class Medium(IntEnum):
    ELECTRICITY = 1
    WATER = 2
    GAS = 3


@dataclass(frozen=True)
class MediaDefinition:
    medium: Medium
    menu_step: str
    meter_unit: str
    billing_unit: str
    directions: tuple[str, ...]
    parameter_keys: tuple[str, ...]
    enabled: bool = False


CATALOG = {
    Medium.ELECTRICITY: MediaDefinition(Medium.ELECTRICITY,"meters","kWh","kWh",("consumption","feed_in"),("purchase_price_net","base_price_net","feed_in_price_net","vat_rate"),True),
    Medium.WATER: MediaDefinition(Medium.WATER,"water_meters","m³","m³",("consumption",),("purchase_price_net","base_price_net","vat_rate","wastewater_enabled","wastewater_price_net","wastewater_base_price_net","wastewater_vat_rate","wastewater_deduction_m3")),
    Medium.GAS: MediaDefinition(Medium.GAS,"gas_meters","m³","kWh",("consumption",),("calorific_value","volume_correction_factor","purchase_price_net","base_price_net","vat_rate")),
}


def enabled_media():
    return tuple(m for m in CATALOG.values() if m.enabled)


def media_for(record):
    """Existing records have an implicit stable electricity ID."""
    media=CATALOG[Medium(record.get("medium_id",Medium.ELECTRICITY))]
    if not media.enabled:
        raise ValueError("Medium not released")
    return media



def is_released(record):
    """Treat disabled and unknown media as unavailable, never as electricity."""
    try:
        media_for(record)
    except (ValueError, KeyError, TypeError):
        return False
    return True


def long_date(day,german=True):
    """Locale-independent display format; internal ISO keys unchanged."""
    months=("Januar","Februar","März","April","Mai","Juni","Juli","August","September","Oktober","November","Dezember") if german else ("January","February","March","April","May","June","July","August","September","October","November","December")
    return f"{day.day:02d}. {months[day.month-1]} {day.year}" if german else f"{day.day:02d} {months[day.month-1]} {day.year}"

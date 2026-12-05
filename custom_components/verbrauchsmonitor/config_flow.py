"""Central configuration flow for VerbrauchsMonitor."""
from __future__ import annotations
import uuid
import asyncio
import logging
from sqlite3 import Error as SQLiteError
from collections.abc import Mapping
import hashlib
import json
from functools import partial
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from .runtime_storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.helpers import selector
from .partner_validation import normalize_partner_name
from .navigation import install_navigation
from .settlement import settlement_periods, settlement_sources, update_tariff_history
from .const import (
    DOMAIN, RELEASE_VERSION, RELEASE_STAGE, RELEASE_REVISION,
    CONF_OUTDOOR_ILLUMINANCE_ENTITY, CONF_OUTDOOR_TEMPERATURE_ENTITY,
    CONF_OUTDOOR_WIND_DIRECTION_ENTITY, CONF_DAILY_PRECIPITATION_ENTITY,
    CONF_OUTDOOR_HUMIDITY_ENTITY,
)

_LOGGER = logging.getLogger(__name__)


class _MeterFormSchema(vol.Schema):
    """Permit explicit clearing of optional entity selectors, not required ones."""

    def with_visible_schema(self, schema):
        """Preserve clearing semantics after HA adds suggested draft values."""
        return type(self)(schema.schema)

    def __call__(self, data):
        if not isinstance(data, dict):
            return super().__call__(data)
        optional = {str(getattr(key, "schema", key)) for key in self.schema if isinstance(key, vol.Optional)}
        cleared = {key for key in ("consumption_entity", "consumption_power_entity", "feed_in_entity", "feed_in_power_entity")
                   if key in optional and key in data and data[key] in (None, "")}
        validated = super().__call__({key: value for key, value in data.items() if key not in cleared})
        return {**validated, **dict.fromkeys(cleared, "")}


def _combined_meter_errors(values):
    """Require one counter/power pair; never activate a power-only billing area."""
    directions = ("consumption", "feed_in")
    if not any(values.get(f"{d}_entity") and values.get(f"{d}_power_entity") for d in directions):
        return {"base": "complete_measurement_direction"}
    return {f"{d}_entity": "power_requires_counter" for d in directions
            if values.get(f"{d}_power_entity") and not values.get(f"{d}_entity")}


def _direction_order(record):
    """Consumption first, combined next, feed-in last; stable within each group."""
    directions = set(record.get("measurement_directions") or ())
    for direction in ("consumption", "feed_in"):
        if record.get(f"{direction}_entity") or record.get(f"{direction}_contract_id"):
            directions.add(direction)
    for key in ("primary_billing_type", "secondary_billing_type", "contract_type", "direction"):
        if record.get(key) in ("consumption", "feed_in"):
            directions.add(record[key])
    return 0 if directions == {"consumption"} else 1 if "consumption" in directions else 2 if "feed_in" in directions else 3


def _settlement_direction_order(record):
    """Presentation only: sort stored settlements by their archived direction."""
    number = str(record.get("settlement_number") or "").split("-")
    code = number[1] if len(number) > 1 else ""
    return {"V": 0, "VE": 1, "E": 2}.get(code, 3)


def _active_meter(meter):
    """Only installed meters may participate in billing or live measurements."""
    return str(meter.get("meter_status", "aktiv")).lower() == "aktiv" and not meter.get("exchange_prepared")


def _manageable_meter(meter):
    """Prepared replacements are administrative records, not live meters."""
    return _active_meter(meter) or (meter.get("meter_status") != "getauscht" and (meter.get("meter_status") == "tausch_vorbereitet" or bool(meter.get("exchange_prepared"))))


def format_amount_de(value):
    """Format a monetary value with German decimal and thousands separators."""
    try:
        amount = Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        amount = Decimal("0.00")
    return f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")



def _feed_in_monthly_advance_net(contract: dict) -> Decimal:
    """Return the canonical net feed-in advance with safe legacy fallback.

    Older feed-in-only contracts stored their payout advance in the generic
    ``monthly_advance`` field. That fallback is valid only when the contract
    has no consumption billing area; otherwise it could mix two directions.
    """
    value = contract.get("feed_in_monthly_advance")
    if value in (None, ""):
        if (
            (contract.get("primary_billing_type") or contract.get("contract_type")) == "feed_in"
            and contract.get("secondary_billing_type") != "consumption"
        ):
            value = contract.get("monthly_advance", 0)
        else:
            value = 0
    try:
        amount = Decimal(str(value or 0))
        return amount if amount.is_finite() and amount >= 0 else Decimal(0)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(0)

def format_tariff_de(value):
    """Format monetary tariff inputs to cents with a German decimal comma."""
    try:
        amount = Decimal(str(value if value not in (None, "") else 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        text = format(amount, ".2f")
        return text.replace(".", ",")
    except (InvalidOperation, ValueError, TypeError):
        return "0,0"


def format_feed_in_tariff_de(value):
    """Format feed-in tariff inputs without losing six-decimal precision."""
    try:
        amount = Decimal(str(value if value not in (None, "") else 0)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return format(amount, ".6f").replace(".", ",")
    except (InvalidOperation, ValueError, TypeError):
        return "0"

def _date_default(value):
    """Normalize legacy German dates and ISO dates for HA DateSelector defaults."""
    if not value:
        return None
    text = str(value).strip()
    if len(text) == 10 and text[2] == ".":
        day, month, year = text.split(".")
        return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    return text[:10]

def _entity():
    """Create the Home Assistant sensor entity selector used by configuration forms."""
    return selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))

def _num(minimum=0, maximum=1000000, step=0.01):
    """Create a Home Assistant-compatible bounded numeric selector.

    NumberSelector step values are restricted by Home Assistant's selector
    schema. High-precision tariff values must therefore not use this selector;
    they are collected as text and parsed/validated by ``_parse_tariff_input``.
    This helper deliberately rejects unsupported steps instead of emitting a
    schema that fails only when Home Assistant opens the next form.
    """
    if isinstance(step, (int, float, Decimal)):
        numeric_step = Decimal(str(step))
        if numeric_step < Decimal("0.001"):
            raise ValueError("Number selector step must be at least 0.001")
    return selector.NumberSelector(selector.NumberSelectorConfig(min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX))


def _parse_localized_meter_reading(value):
    """Parse meter readings with German decimal comma (and accept decimal dot).

    If both separators occur, dots are treated as German thousands separators
    and the comma as decimal separator. A lone dot remains a decimal separator
    for compatibility with values already entered using the previous UI.
    """
    if isinstance(value, (int, float, Decimal)):
        parsed = Decimal(str(value))
    else:
        text = str(value or "").strip().replace("\u00a0", "").replace(" ", "")
        if not text:
            raise InvalidOperation
        if "," in text:
            text = text.replace(".", "").replace(",", ".")
        parsed = Decimal(text)
    if not parsed.is_finite() or parsed < 0 or parsed > Decimal("1000000"):
        raise InvalidOperation
    return float(parsed)

def _parse_tariff_input(value):
    """Parse a tariff with comma/dot decimal notation and max. 6 decimals."""
    text = str(value if value is not None else "0").strip().replace("\u00a0", "").replace(" ", "")
    if not text:
        raise InvalidOperation
    if "," in text:
        if "." in text:
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", ".")
    parsed = Decimal(text)
    if not parsed.is_finite() or parsed < 0 or parsed > Decimal("1000000"):
        raise InvalidOperation
    if max(0, -parsed.as_tuple().exponent) > 6:
        raise InvalidOperation
    return float(parsed)


def _parse_localized_amount(value):
    """Parse monetary values using German comma or decimal-point notation."""
    text = str(value or "0").strip().replace("\u00a0", "").replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    number = Decimal(text)
    if not number.is_finite():
        raise InvalidOperation
    return float(number)

def _select(options):
    """Create a dropdown selector for the supplied option list."""
    return selector.SelectSelector(selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN, custom_value=False))


def _apply_optional_entities(item, old, user_input):
    """Persist optional entity selectors without redundant enable switches.

    A missing selector value preserves the previous value (HA may omit an
    untouched optional field); an explicit None/empty value removes it.
    """
    optional_sources = (
        "consumption_power_entity",
        "feed_in_entity",
        "feed_in_power_entity",
        "outdoor_illuminance_entity",
    )
    for entity_key in optional_sources:
        if entity_key in user_input:
            value = user_input.get(entity_key)
            if value is None or str(value).strip().lower() in ("", "none"):
                item.pop(entity_key, None)
            else:
                item[entity_key] = value
        elif old.get(entity_key):
            item[entity_key] = old[entity_key]
        else:
            item.pop(entity_key, None)

    # Remove legacy switch keys from existing entries as well.
    for legacy_key in ("use_consumption_power", "use_feed_in_counter", "use_feed_in_power", "use_outdoor_illuminance"):
        item.pop(legacy_key, None)

    if not item.get("feed_in_entity"):
        item.pop("feed_in_entity", None)
        item.pop("feed_in_power_entity", None)
        item.pop("previous_feed_in_reading", None)
        item.pop("feed_in_orientation", None)
        item.pop("feed_in_directions", None)
        item.pop("compass_directions", None)
    return item

def _month_field_label(month: str, hass) -> str:
    """Return a localized human-readable month label for dynamic form fields."""
    from datetime import date
    parsed = date.fromisoformat(f"{month}-01")
    language = str(getattr(getattr(hass, "config", None), "language", "de") or "de").lower()
    # Keep field IDs readable; Home Assistant's form labels are the schema keys.
    names_de = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
    names_en = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
    names = names_en if language.startswith("en") else names_de
    return f"{names[parsed.month - 1]} {parsed.year}"


class _SetupWizardMixin:
    """Shared staged setup wizard for first install and existing installations.

    The wizard stages changes in memory. Existing installation data is copied
    first and merged only after the final confirmation, so opening/cancelling
    the wizard never mutates the active configuration.
    """

    def _labels(self, german, english):
        """Return UI labels in the Home Assistant configured language.

        Options flows can be constructed before every Home Assistant attribute
        is available in isolated/recovery contexts. German is the documented
        fallback and therefore must never make form construction fail.
        """
        language = getattr(getattr(getattr(self, "hass", None), "config", None), "language", "de")
        return english if str(language or "de").lower().startswith("en") else german

    async def async_step_user(self, user_input=None):
        """Start the guided first-time setup; no data is saved before Finish."""
        if self.hass.config_entries.async_entries(DOMAIN):
            return self.async_abort(reason="already_configured")
        if user_input is not None:
            self._setup_data = {"directions": user_input["directions"], "contracts": [], "meters": [], "contract_partners": []}
            self._setup_data["needs_consumption"] = user_input["directions"] in ("both", "consumption")
            self._setup_data["needs_feed_in"] = user_input["directions"] in ("both", "feed_in")
            return await self.async_step_setup_partner()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required("directions", default="both"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=[
                    {"value": "both", "label": "Verbrauch und Einspeisung"},
                    {"value": "consumption", "label": "Nur Verbrauch"},
                    {"value": "feed_in", "label": "Nur Einspeisung"},
                ], mode=selector.SelectSelectorMode.LIST, multiple=False)
            )}),
        )

    async def async_step_setup_partner(self, user_input=None):
        """Validate and stage one contract partner, then advance safely.

        Names deliberately accept Unicode letters and digits only. Validation
        is repeated in the flow handler because frontend validation alone is
        not a trust boundary. No partner is persisted before final Finish.
        """
        self._setup_data = getattr(self, "_setup_data", None) or {
            "directions": "both", "contracts": [], "meters": [],
            "contract_partners": [], "needs_consumption": True,
            "needs_feed_in": True,
        }
        raw_partners = self._setup_data.get("contract_partners")
        # Legacy entries may contain null or a malformed value instead of a
        # list. Normalize this optional collection before any iteration.
        self._setup_data["contract_partners"] = (
            [dict(item) for item in raw_partners if isinstance(item, dict)]
            if isinstance(raw_partners, list)
            else ([dict(raw_partners)] if isinstance(raw_partners, dict) else [])
        )
        # Legacy partner records may have a display name but no internal ID.
        # They remain selectable by entering their name; an ID is assigned only
        # in the staged copy when that record is actually reused.
        if user_input is not None:
            raw_partner_name = str(user_input.get("partner_name", "") or "").strip()
            existing_partner_id = str(user_input.get("existing_partner_id", "") or "").strip()
            partners = self._setup_data["contract_partners"]
            valid_ids = {str(item.get("id")) for item in partners if item.get("id")}
            try:
                partner_name = normalize_partner_name(raw_partner_name) if raw_partner_name else ""
            except ValueError:
                return self.async_show_form(
                    step_id="setup_partner", data_schema=self._setup_partner_schema(),
                    errors={"base": "invalid_partner_name"},
                )
            if partner_name:
                # Reuse an existing partner with the same normalized name;
                # this prevents duplicate partner records on repeated runs.
                normalized = partner_name.casefold()
                partner = next((
                    item for item in partners
                    if str(item.get("name", "")).strip().casefold() == normalized
                ), None)
                if partner is None:
                    partner = {"id": str(uuid.uuid4()), "name": partner_name}
                    partners.append(partner)
                elif not partner.get("id"):
                    # Repair the staged legacy record instead of raising
                    # KeyError when older installations stored name-only rows.
                    partner["id"] = str(uuid.uuid4())
                self._setup_data["partner_id"] = str(partner["id"])
            elif existing_partner_id:
                if existing_partner_id not in valid_ids:
                    return self.async_show_form(
                        step_id="setup_partner", data_schema=self._setup_partner_schema(),
                        errors={"base": "select_existing_partner"},
                    )
                self._setup_data["partner_id"] = existing_partner_id
            elif partners:
                return self.async_show_form(
                    step_id="setup_partner", data_schema=self._setup_partner_schema(),
                    errors={"base": "partner_required"},
                )
            else:
                return self.async_show_form(
                    step_id="setup_partner", data_schema=self._setup_partner_schema(),
                    errors={"base": "partner_required"},
                )

            # A failure while building the next form must be logged with its
            # traceback, not reduced to Home Assistant's generic error banner.
            try:
                if self._setup_data.get("needs_consumption"):
                    selected_consumption = self._setup_data.get("consumption_contract_id")
                    if selected_consumption:
                        return await self.async_step_setup_contract_consumption({"existing_contract_id": selected_consumption})
                    return await self.async_step_setup_contract_consumption()
                if self._setup_data.get("needs_feed_in"):
                    selected_feed_in = self._setup_data.get("feed_in_contract_id")
                    if selected_feed_in:
                        return await self.async_step_setup_contract_feed_in({"existing_contract_id": selected_feed_in})
                    return await self.async_step_setup_contract_feed_in()
                return await self.async_step_setup_meter_mode()
            except Exception:  # noqa: BLE001 - flow boundary: retain staged data and show a recoverable error
                _LOGGER.exception("VerbrauchsMonitor: Fehler beim Wechsel vom Vertragspartner zum nächsten Wizard-Schritt")
                return self.async_show_form(
                    step_id="setup_partner", data_schema=self._setup_partner_schema(),
                    errors={"base": "partner_transition_failed"},
                )
        return self.async_show_form(step_id="setup_partner", data_schema=self._setup_partner_schema())

    def _setup_partner_schema(self):
        """Build a Home-Assistant-serializable contract-partner form.

        Only native Home Assistant selectors and primitive voluptuous types
        may be exposed by ``async_show_form``. A custom Python callable as the
        schema value cannot be converted to the frontend selector schema and
        causes the frontend to show the generic "Unknown error occurred" when
        this step is opened. Therefore the text selector is deliberately
        unvalidated at schema-serialization time; ``async_step_setup_partner``
        performs the authoritative Unicode alphanumeric validation after the
        form is submitted.

        Existing partners are reused by normalized name, so no dynamic
        selector is required and malformed legacy rows cannot prevent the
        wizard from opening.
        """
        # A plain ``str`` is the most compatible Home Assistant form type.
        # Avoid selector conversion here: the previous TextSelector and custom
        # validator variants both caused frontend-flow failures on some HA
        # versions even though isolated method tests passed.
        return vol.Schema({vol.Required("partner_name"): str})

    @staticmethod
    def _setup_contracts_for_direction(contracts, direction):
        """Return existing contracts that actually contain the requested billing area."""
        result = []
        for item in contracts if isinstance(contracts, list) else []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            billing_types = {
                str(item.get(key) or "").strip().casefold()
                for key in ("contract_type", "primary_billing_type", "secondary_billing_type")
            }
            # Older records may encode the direction only through their price field.
            if direction == "consumption" and ("consumption" in billing_types or ("feed_in" not in billing_types and "purchase_price_net" in item)):
                result.append(item)
            elif direction == "feed_in" and ("feed_in" in billing_types or "feed_in_price_net" in item):
                result.append(item)
        return result

    def _setup_contract_schema(self, direction, selected_contract_id=None):
        """Build the directional contract form using the earlier contract selection.

        Existing contracts are selected on the preceding wizard page. Their
        stored values are used as defaults here and their IDs are reused by
        ``_setup_add_contract`` without modifying the original records.
        """
        is_consumption = direction == "consumption"
        existing = self._setup_contracts_for_direction(self._setup_data.get("contracts", []), direction)
        # Existing contracts are selected once in setup_wizard_contracts.
        # The following directional form only displays their values; it must
        # not repeat the selector or offer a skip option.
        selected_contract_id = selected_contract_id or self._setup_data.get(f"{direction}_contract_id")
        selected = next((item for item in existing if str(item.get("id") or "") == str(selected_contract_id or "")), None)

        def _float_default(value, fallback=0):
            try:
                number = float(value if value not in (None, "") else fallback)
                return number if number == number and abs(number) != float("inf") else fallback
            except (TypeError, ValueError):
                return fallback

        def _tariff_default(value):
            try:
                return f"{Decimal(str(value if value not in (None, "") else 0)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP):.6f}".replace(".", ",")
            except (InvalidOperation, ValueError, TypeError):
                return "0,000000"

        def _display_default(value, includes_vat):
            try:
                amount = Decimal(str(value if value not in (None, "") else 0))
                vat = Decimal(str(selected.get("vat_rate", 19) if selected else 19))
                shown = amount * (Decimal(1) + vat / Decimal(100)) if includes_vat else amount
                return float(shown.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
            except (InvalidOperation, ValueError, TypeError, ArithmeticError):
                return 0.0

        fields = {
            vol.Optional("contract_name", default=(selected.get("name") if selected else ("Stromverbrauch" if is_consumption else "Stromeinspeisung"))): str,
            vol.Optional("provider", default=(selected.get("provider", "") if selected else "")): str,
            vol.Optional("contract_number", default=(selected.get("contract_number", "") if selected else "")): str,
            vol.Required("billing_period_months", default=int(_float_default(selected.get("billing_period_months"), 12) if selected else 12)): _num(1, 1200, 1),
            vol.Required("vat_rate", default=_float_default(selected.get("vat_rate"), 19) if selected else 19): _num(0, 100, 0.1),
            vol.Required("base_price_net", default=_display_default(selected.get("base_price_net"), bool(selected.get("base_price_includes_vat", False))) if selected else 0): _num(0, 100000, 0.01),
            vol.Required("base_price_includes_vat", default=bool(selected.get("base_price_includes_vat", False)) if selected else False): bool,
            vol.Required(
                "purchase_price_net" if is_consumption else "feed_in_price_net",
                default=_tariff_default(_display_default(selected.get("purchase_price_net" if is_consumption else "feed_in_price_net"), bool(selected.get("purchase_price_includes_vat" if is_consumption else "feed_in_price_includes_vat", not is_consumption))) if selected else 0),
            ): str,
            vol.Required("purchase_price_includes_vat" if is_consumption else "feed_in_price_includes_vat", default=bool(selected.get("purchase_price_includes_vat" if is_consumption else "feed_in_price_includes_vat", False)) if selected else False): bool,
            vol.Required("monthly_advance" if is_consumption else "feed_in_monthly_advance", default=_display_default(selected.get("monthly_advance" if is_consumption else "feed_in_monthly_advance"), bool(selected.get("monthly_advance_includes_vat", False))) if selected else 0): _num(0, 100000, 0.01),
            vol.Required("monthly_advance_includes_vat", default=bool(selected.get("monthly_advance_includes_vat", False)) if selected else False): bool,
        }
        if selected:
            contract_start = _date_default(selected.get("contract_start"))
            billing_start = _date_default(selected.get("billing_period_start") or selected.get("billing_start"))
            fields[vol.Optional("contract_start", default=contract_start) if contract_start else vol.Optional("contract_start")] = selector.DateSelector(selector.DateSelectorConfig())
            fields[vol.Optional("billing_period_start", default=billing_start) if billing_start else vol.Optional("billing_period_start")] = selector.DateSelector(selector.DateSelectorConfig())
        else:
            fields[vol.Optional("contract_start")] = selector.DateSelector(selector.DateSelectorConfig())
            fields[vol.Optional("billing_period_start")] = selector.DateSelector(selector.DateSelectorConfig())
        return vol.Schema(fields)

    def _setup_add_contract(self, direction, values):
        """Normalize and stage one directional contract without persisting it."""
        selected_existing = self._setup_data.get(f"{direction}_contract_id")
        if selected_existing:
            match = next((item for item in self._setup_data.get("contracts", []) if str(item.get("id")) == str(selected_existing)), None)
            if not match or match not in self._setup_contracts_for_direction(self._setup_data.get("contracts", []), direction):
                _LOGGER.warning("VerbrauchsMonitor: Ungültige vorgemerkte Vertragsauswahl (direction=%s)", direction)
                return None
            # Reuse the selected contract unchanged. The form is only a
            # confirmation/display of its values; it must not duplicate it.
            return str(selected_existing)
        partner_id = self._setup_data.get("partner_id")
        contract_id = str(uuid.uuid4())
        is_consumption = direction == "consumption"
        selected_partner = next((
            item for item in self._setup_data.get("contract_partners", [])
            if isinstance(item, dict) and str(item.get("id") or "") == str(partner_id or "")
        ), {})
        contract = {
            "id": contract_id,
            "provider": str(values.get("provider") or selected_partner.get("name", "")).strip(),
            "name": str(values.get("contract_name") or ("Stromverbrauch" if is_consumption else "Stromeinspeisung")).strip(),
            "contract_number": str(values.get("contract_number", "")).strip(),
            "contract_partner_id": partner_id,
            "contract_type": direction,
            "primary_billing_type": direction,
            "vat_rate": float(values.get("vat_rate", 19)),
            "billing_period_months": int(values.get("billing_period_months", 12)),
            "base_price_net": float(values.get("base_price_net", 0)),
        }
        if values.get("contract_start"):
            contract["contract_start"] = values["contract_start"]
        if values.get("billing_period_start"):
            contract["billing_period_start"] = values["billing_period_start"]
            contract["billing_start"] = values["billing_period_start"]
        vat_factor = Decimal(1) + Decimal(str(contract["vat_rate"])) / Decimal(100)
        def _wizard_net_value(value, includes_vat):
            amount = Decimal(str(value if value not in (None, "") else 0))
            net = amount / vat_factor if includes_vat else amount
            return float(net.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP))
        contract["base_price_net"] = _wizard_net_value(values.get("base_price_net", 0), values.get("base_price_includes_vat", False))
        contract["base_price_includes_vat"] = bool(values.get("base_price_includes_vat", False))
        contract["monthly_advance_includes_vat"] = bool(values.get("monthly_advance_includes_vat", False))
        if is_consumption:
            contract["purchase_price_net"] = _wizard_net_value(values.get("purchase_price_net", 0), values.get("purchase_price_includes_vat", False))
            contract["purchase_price_includes_vat"] = bool(values.get("purchase_price_includes_vat", False))
            contract["monthly_advance"] = _wizard_net_value(values.get("monthly_advance", 0), values.get("monthly_advance_includes_vat", False))
        else:
            contract["feed_in_price_net"] = _wizard_net_value(values.get("feed_in_price_net", 0), values.get("feed_in_price_includes_vat", False))
            contract["feed_in_price_includes_vat"] = bool(values.get("feed_in_price_includes_vat", False))
            contract["feed_in_monthly_advance"] = _wizard_net_value(values.get("feed_in_monthly_advance", 0), values.get("monthly_advance_includes_vat", False))
        self._setup_data["contracts"].append(contract)
        self._setup_data[f"{direction}_contract_id"] = contract_id
        return contract_id

    async def async_step_setup_contract_consumption(self, user_input=None):
        """Confirm or enter the consumption contract selected by the first wizard pages."""
        selected_id = self._setup_data.get("consumption_contract_id")
        if user_input is not None:
            if not selected_id and (not str(user_input.get("contract_name", "")).strip() or not str(user_input.get("contract_number", "")).strip()):
                return self.async_show_form(step_id="setup_contract_consumption", data_schema=self._setup_contract_schema("consumption"), errors={"base": "required_contract_identity"})
            try:
                values = dict(user_input)
                values["purchase_price_net"] = _parse_tariff_input(values.get("purchase_price_net", "0"))
            except (InvalidOperation, ValueError, TypeError):
                return self.async_show_form(step_id="setup_contract_consumption", data_schema=self._setup_contract_schema("consumption"), errors={"base": "invalid_tariff_input"})
            self._setup_add_contract("consumption", values)
            if self._setup_data["needs_feed_in"]:
                if self._setup_data.get("feed_in_contract_id"):
                    return await self.async_step_setup_contract_feed_in()
                if not self._setup_data.get("partner_id"):
                    return await self.async_step_setup_partner()
                return await self.async_step_setup_contract_feed_in()
            if self._setup_data["directions"] != "both":
                self._setup_data["meter_specs"] = [self._setup_data["directions"]]
                self._setup_data["meter_index"] = 0
                return await self.async_step_setup_meter()
            return await self.async_step_setup_meter_mode()
        return self.async_show_form(step_id="setup_contract_consumption", data_schema=self._setup_contract_schema("consumption", selected_id))

    async def async_step_setup_contract_feed_in(self, user_input=None):
        """Confirm or enter the feed-in contract selected by the first wizard pages."""
        selected_id = self._setup_data.get("feed_in_contract_id")
        if user_input is not None:
            if not selected_id and (not str(user_input.get("contract_name", "")).strip() or not str(user_input.get("contract_number", "")).strip()):
                return self.async_show_form(step_id="setup_contract_feed_in", data_schema=self._setup_contract_schema("feed_in"), errors={"base": "required_contract_identity"})
            try:
                values = dict(user_input)
                values["feed_in_price_net"] = _parse_tariff_input(values.get("feed_in_price_net", "0"))
            except (InvalidOperation, ValueError, TypeError):
                return self.async_show_form(step_id="setup_contract_feed_in", data_schema=self._setup_contract_schema("feed_in"), errors={"base": "invalid_tariff_input"})
            self._setup_add_contract("feed_in", values)
            if self._setup_data["directions"] != "both":
                self._setup_data["meter_specs"] = [self._setup_data["directions"]]
                self._setup_data["meter_index"] = 0
                return await self.async_step_setup_meter()
            return await self.async_step_setup_meter_mode()
        return self.async_show_form(step_id="setup_contract_feed_in", data_schema=self._setup_contract_schema("feed_in", selected_id))

    async def async_step_setup_meter_mode(self, user_input=None):
        """Choose one bidirectional physical meter or separate directional meters."""
        if user_input is not None:
            self._setup_data["meter_mode"] = user_input["meter_mode"]
            self._setup_data["meter_index"] = 0
            if self._setup_data["directions"] == "both":
                self._setup_data["meter_specs"] = (["both"] if user_input["meter_mode"] == "combined" else ["consumption", "feed_in"])
            else:
                self._setup_data["meter_specs"] = [self._setup_data["directions"]]
            return await self.async_step_setup_meter()
        options = [{"value": "combined", "label": self._labels(
            "Ein physischer Zähler für beide Messrichtungen", "One physical meter for both measurement directions"
        )}]
        if self._setup_data["directions"] == "both":
            options.append({"value": "separate", "label": self._labels(
                "Zwei getrennte physische Zähler", "Two separate physical meters"
            )})
        return self.async_show_form(step_id="setup_meter_mode", data_schema=vol.Schema({
            vol.Required("meter_mode", default="combined"): selector.SelectSelector(selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.LIST, multiple=False))
        }))

    async def _show_reader_form(self, *, step_id, data_schema, **kwargs):
        """Attach discovery only to forms containing live entity selectors."""
        fields = {str(getattr(key, "schema", getattr(key, "name", key))) for key in data_schema.schema}
        if fields.intersection({"consumption_entity", "feed_in_entity"}):
            kwargs["description_placeholders"] = await self._reader_placeholders(step_id == "meter_edit")
            if fields.issuperset({"consumption_entity", "feed_in_entity"}) and (
                step_id == "setup_meter" or "deferred_direction_contracts" in getattr(self, "_meter_edit_data", {})
            ):
                kwargs["description_placeholders"]["vm_combined_meter"] = "1"
        return self.async_show_form(step_id=step_id, data_schema=data_schema, **kwargs)

    async def _reader_placeholders(self, editing=False):
        """Expose local reader discovery to the scoped HA form adapter only."""
        from .reader_discovery import discover_readers, picker_candidates
        candidates = None
        registry = None
        used = set()
        profiles = None
        try:
            from homeassistant.helpers import entity_registry, device_registry
            registry = entity_registry.async_get(self.hass)
            devices = device_registry.async_get(self.hass)
            entries = self.config_entry.options.get("meters", []) if getattr(self, "_setup_existing_entry", False) or editing else []
            old_id = getattr(self, "_meter_edit_id", None) if editing else None
            staged = getattr(self, "_setup_data", {}).get("meters", []) if not editing else []
            used = {m.get(k) for m in [*entries, *staged] if _active_meter(m) and m.get("id") != old_id
                    for k in ("consumption_entity", "feed_in_entity", "consumption_power_entity", "feed_in_power_entity") if m.get(k)}
            from .database import load_reader_profiles
            profiles = await self.hass.async_add_executor_job(load_reader_profiles, self.hass)
            readers = discover_readers(registry.entities.values(), devices, self.hass.states, used, profiles)
        except (ImportError, AttributeError, TypeError, OSError, SQLiteError, ValueError):
            readers = []  # Native manual form remains available on older HA or in tests.
        # A ranking failure must never remove a working reader discovery result.
        try:
            if registry is not None:
                candidates = picker_candidates(registry.entities.values(), self.hass.states, used, profiles)
        except (AttributeError, TypeError, OSError, SQLiteError, ValueError):
            candidates = None
        self._reader_candidates = readers
        return {"vm_readers": json.dumps(readers, ensure_ascii=False), "vm_reader_edit": "1" if editing else "0",
                **({"vm_picker_candidates": json.dumps(candidates, ensure_ascii=False)} if candidates is not None else {})}

    def _unknown_meter_entities(self, values):
        """Reject nonexistent IDs, not registered temporarily unavailable sensors."""
        from .reader_discovery import PICKER_FIELDS
        try:
            from homeassistant.helpers import entity_registry
            registry = entity_registry.async_get(self.hass)
        except (ImportError, AttributeError):
            return []  # Isolated tests / legacy HA without registry support.
        return [key for key in PICKER_FIELDS if values.get(key) and
                (not str(values[key]).startswith("sensor.") or
                 (self.hass.states.get(values[key]) is None and registry.async_get(values[key]) is None))]

    def _meter_unit_errors(self, values):
        """Reject explicit incompatible units without rejecting unavailable sources."""
        from .measurement_validation import reading_in_kwh, power_in_w
        from .reader_discovery import PICKER_FIELDS
        errors = {}
        for key in PICKER_FIELDS:
            entity = values.get(key)
            if not entity:
                continue
            state = self.hass.states.get(entity)
            unit = (getattr(state, "attributes", None) or {}).get("unit_of_measurement")
            converter = power_in_w if key.endswith("power_entity") else reading_in_kwh
            if unit and converter(1, unit) is None:
                errors[key] = "meter_entity_unit_invalid"
        return errors

    def _record_reader_identity(self, item, old=None):
        """Store the raw profile identity separately from the editable printed number."""
        readers = getattr(self, "_reader_candidates", [])
        selected = {item.get(key) for key in ("consumption_entity", "feed_in_entity") if item.get(key)}
        matches = [reader for reader in readers if selected and selected <= {reader["fields"].get(key) for key in ("consumption_entity", "feed_in_entity")}]
        if len(matches) == 1 and matches[0].get("raw_meter_number"):
            item["reader_raw_meter_number"] = matches[0]["raw_meter_number"]
            item["reader_profile_id"] = matches[0]["profile_id"]
        elif readers or (old and any(item.get(key) != old.get(key) for key in ("consumption_entity", "feed_in_entity"))):
            item.pop("reader_raw_meter_number", None)
            item.pop("reader_profile_id", None)
        return item

    def _setup_meter_schema(self, spec, exchange_prepared=False):
        """Build the meter form; prepared replacements contain identity only.

        A prepared physical meter must not subscribe to live HA entities or
        contribute readings before the actual exchange. Those are assigned in
        the dedicated meter-exchange workflow after the old meter is closed.
        """
        fields = {
            vol.Required("name"): str,
            vol.Required("meter_number"): str,
        }
        if exchange_prepared:
            if spec in ("both", "feed_in"):
                fields[vol.Optional("feed_in_directions", default=["south"])] = selector.SelectSelector(
                    selector.SelectSelectorConfig(options=[
                        {"value": "north", "label": self._labels("Norden", "North")},
                        {"value": "east", "label": self._labels("Osten", "East")},
                        {"value": "south", "label": self._labels("Süden", "South")},
                        {"value": "west", "label": self._labels("Westen", "West")},
                    ], mode=selector.SelectSelectorMode.LIST, multiple=True)
                )
            return vol.Schema(fields)
        if spec in ("both", "consumption"):
            fields[(vol.Optional if spec == "both" else vol.Required)("consumption_entity")] = _entity()
            fields[vol.Optional("previous_consumption_reading", default="")] = selector.TextSelector(selector.TextSelectorConfig())
            fields[vol.Optional("consumption_power_entity")] = _entity()
        if spec in ("both", "feed_in"):
            fields[(vol.Optional if spec == "both" else vol.Required)("feed_in_entity")] = _entity()
            fields[vol.Optional("previous_feed_in_reading", default="")] = selector.TextSelector(selector.TextSelectorConfig())
            fields[vol.Optional("feed_in_power_entity")] = _entity()
            fields[vol.Optional("feed_in_directions", default=["south"])] = selector.SelectSelector(selector.SelectSelectorConfig(options=[
                {"value": "north", "label": self._labels("Norden", "North")},
                {"value": "east", "label": self._labels("Osten", "East")},
                {"value": "south", "label": self._labels("Süden", "South")},
                {"value": "west", "label": self._labels("Westen", "West")},
            ], mode=selector.SelectSelectorMode.LIST, multiple=True))
        return _MeterFormSchema(fields)

    async def async_step_setup_meter(self, user_input=None):
        """Collect meter entities/readings; stage them until the final confirmation."""
        if self._setup_data.get("exchange_prepared") and getattr(self, "_setup_existing_entry", False):
            return await self.async_step_setup_exchange_predecessor()
        specs = self._setup_data["meter_specs"]
        index = self._setup_data["meter_index"]
        spec = specs[index]
        step_id = "setup_meter"
        if user_input is not None:
            name = str(user_input.get("name", "")).strip()
            if not name or not str(user_input.get("meter_number", "")).strip():
                return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, bool(self._setup_data.get("exchange_prepared", False))), errors={"base": "required_meter_name"})
            exchange_prepared = bool(self._setup_data.get("exchange_prepared", False))
            item = {
                "id": str(uuid.uuid4()),
                "name": name,
                "meter_number": str(user_input.get("meter_number", "")).strip(),
                "measurement_directions": list(spec_directions := (["consumption", "feed_in"] if spec == "both" else [spec])),
                "meter_status": "tausch_vorbereitet" if exchange_prepared else "aktiv",
                "exchange_prepared": exchange_prepared,
                **({"replacement_for_meter_id": self._setup_data.get("replacement_for_meter_id")} if exchange_prepared else {}),
            }
            if not exchange_prepared:
                item.update(user_input)
                if spec == "both":
                    errors = _combined_meter_errors(item)
                    if errors:
                        return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec), errors=errors)
                    # Keep the preselected contract for future commissioning,
                    # not as an active billing assignment or zero-valued sensor.
                    item["deferred_direction_contracts"] = {}
                    spec_directions = [d for d in spec_directions if item.get(f"{d}_entity")]
                    item["measurement_directions"] = spec_directions
                    for direction in ("consumption", "feed_in"):
                        if direction not in spec_directions:
                            item["deferred_direction_contracts"][direction] = self._setup_data.get(f"{direction}_contract_id")
                            for key in (f"{direction}_entity", f"{direction}_power_entity", f"previous_{direction}_reading"):
                                item.pop(key, None)
                    if "feed_in" not in spec_directions:
                        item.pop("feed_in_directions", None)
                try:
                    if "consumption_entity" in item:
                        raw = item.get("previous_consumption_reading")
                        item["previous_consumption_reading"] = _parse_localized_meter_reading(raw) if raw not in (None, "") else 0
                        item["consumption_baseline_source"] = "manual" if raw not in (None, "") else "automatic"
                        if raw not in (None, ""):
                            item["consumption_baseline_updated_at"] = dt_util.now().date().isoformat()
                    if "feed_in_entity" in item:
                        raw = item.get("previous_feed_in_reading")
                        item["previous_feed_in_reading"] = _parse_localized_meter_reading(raw) if raw not in (None, "") else 0
                        item["feed_in_baseline_source"] = "manual" if raw not in (None, "") else "automatic"
                        if raw not in (None, ""):
                            item["feed_in_baseline_updated_at"] = dt_util.now().date().isoformat()
                except (InvalidOperation, ValueError, TypeError):
                    return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, False), errors={"base": "invalid_reading"})
                if "feed_in_entity" in item:
                    item["feed_in_directions"] = item.get("feed_in_directions") or ["south"]
            elif "feed_in" in spec_directions:
                item["feed_in_directions"] = list(user_input.get("feed_in_directions") or ["south"])
            for direction in spec_directions:
                key = f"{direction}_contract_id"
                item[key] = self._setup_data.get(key)
            item["contract_id"] = item.get("consumption_contract_id") or item.get("feed_in_contract_id")
            item = {k: v for k, v in item.items() if v not in (None, "")}
            # Never permit one HA source entity to be counted by two physical
            # meters or by both directions. Existing meters are part of the
            # staged baseline, so the check also protects established setups.
            used_entities = {
                str(meter.get(entity_key))
                for meter in self._setup_data.get("meters", [])
                if isinstance(meter, dict) and _active_meter(meter)
                for entity_key in ("consumption_entity", "feed_in_entity", "consumption_power_entity", "feed_in_power_entity")
                if meter.get(entity_key)
            }
            proposed_entities = [
                str(item[key]) for key in ("consumption_entity", "feed_in_entity") if item.get(key)
            ]
            if len(proposed_entities) != len(set(proposed_entities)) or any(item.get(key) in used_entities for key in ("consumption_entity", "feed_in_entity", "consumption_power_entity", "feed_in_power_entity")):
                return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, bool(self._setup_data.get("exchange_prepared", False))), errors={"base": "duplicate_meter_entity"})
            invalid = self._unknown_meter_entities(item)
            errors = self._meter_unit_errors(item)
            errors.update({key: "meter_entity_not_found" for key in invalid})
            if errors:
                return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, exchange_prepared), errors=errors)
            self._record_reader_identity(item)
            self._setup_data["meters"].append(item)
            index += 1
            self._setup_data["meter_index"] = index
            if index < len(specs):
                return await self.async_step_setup_meter()
            return await self.async_step_setup_summary()
        return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, bool(self._setup_data.get("exchange_prepared", False))))

    async def async_step_setup_summary(self, user_input=None):
        """Read-only summary; the only write occurs after Fertigstellen."""
        if user_input is not None:
            if not getattr(self, "_setup_existing_entry", False) and self.hass.config_entries.async_entries(DOMAIN):
                return self.async_abort(reason="already_configured")
            staged = {key: value for key, value in self._setup_data.items() if key not in ("needs_consumption", "needs_feed_in", "meter_index", "meter_specs", "meter_mode")}
            if getattr(self, "_setup_existing_entry", False):
                # Preserve all existing records; only append newly staged IDs.
                current = dict(self.config_entry.options)
                merged = {}
                for key in ("contracts", "meters", "contract_partners"):
                    raw_existing = current.get(key, [])
                    existing = [dict(item) for item in raw_existing if isinstance(item, dict)] if isinstance(raw_existing, list) else ([dict(raw_existing)] if isinstance(raw_existing, dict) else [])
                    known = {str(item.get("id")) for item in existing if item.get("id")}
                    additions = []
                    for staged_item in staged.get(key, []):
                        if not isinstance(staged_item, dict):
                            continue
                        staged_id = str(staged_item.get("id") or "")
                        if staged_id and staged_id in known:
                            continue
                        # Upgrade a legacy name-only partner in place. Do not
                        # append a duplicate just because the old row lacked ID.
                        if key == "contract_partners":
                            staged_name = str(staged_item.get("name") or "").strip().casefold()
                            legacy_match = next((
                                index for index, row in enumerate(existing)
                                if not row.get("id")
                                and str(row.get("name") or "").strip().casefold() == staged_name
                                and staged_name
                            ), None)
                            if legacy_match is not None:
                                existing[legacy_match] = {**existing[legacy_match], **dict(staged_item)}
                                known.add(staged_id)
                                continue
                        additions.append(dict(staged_item))
                        if staged_id:
                            known.add(staged_id)
                    merged[key] = existing + additions
                if staged.get("exchange_prepared"):
                    from .naming import replacement_meter_number
                    existing_ids = {str(item.get("id")) for item in current.get("meters", [])}
                    reserved = [item.get("meter_number") for item in current.get("meters", []) if item.get("exchange_prepared") or item.get("meter_status") == "tausch_vorbereitet"]
                    for candidate in merged["meters"]:
                        if str(candidate.get("id")) not in existing_ids and candidate.get("exchange_prepared"):
                            predecessor = next((item for item in current.get("meters", []) if str(item.get("id")) == str(candidate.get("replacement_for_meter_id")) and item.get("meter_status", "aktiv") == "aktiv" and not item.get("exchange_prepared")), None)
                            if not predecessor:
                                return self.async_abort(reason="exchange_preview_stale")
                            candidate["meter_number"] = replacement_meter_number(reserved)
                            reserved.append(candidate.get("meter_number"))
                if staged.get("exchange_prepared"):
                    candidate = next((item for item in merged["meters"] if str(item.get("id")) not in existing_ids and item.get("exchange_prepared")), None)
                    if candidate is None:
                        return self.async_abort(reason="exchange_preview_stale")
                    self.hass.config_entries.async_update_entry(self.config_entry, options={**current, **merged})
                    self._setup_replacement_number = candidate["meter_number"]
                    return await self.async_step_setup_exchange_success()
                return await self._save(**merged)
            return self.async_create_entry(title="VerbrauchsMonitor", data={"initial_setup": staged})
        contracts = self._setup_data.get("contracts", [])
        meters = self._setup_data.get("meters", [])
        labels = {"both": self._labels("Verbrauch und Einspeisung", "Consumption and feed-in"),
                  "consumption": self._labels("Verbrauch", "Consumption"), "feed_in": self._labels("Einspeisung", "Feed-in")}
        direction_label = labels[self._setup_data["directions"]]
        if self._setup_data.get("meter_mode") == "combined" and meters and "deferred_direction_contracts" in meters[-1]:
            active = meters[-1]["measurement_directions"]
            direction_label = labels["both" if len(active) == 2 else active[0]]
        partner = (self._setup_data.get("contract_partners") or [{}])[0].get("name") or self._labels("Nicht angegeben", "Not specified")
        lines = [f'{self._labels("Messrichtungen", "Measurement directions")}: {direction_label}',
                 f'{self._labels("Vertragspartner", "Contract partner")}: {partner}',
                 f'{self._labels("Verträge", "Contracts")}: {len(contracts)}',
                 f'{self._labels("Physische Zähler", "Physical meters")}: {len(meters)}']
        lines.extend(f'• {c.get("name")} ({labels.get(c.get("contract_type"), labels["feed_in"])})' for c in contracts)
        for meter in meters:
            directions = meter.get("measurement_directions") or [d for d in ("consumption", "feed_in") if meter.get(f"{d}_entity")]
            marker = self._labels(" – für Zählertausch vorbereitet", " – prepared for replacement") if meter.get("meter_status") == "tausch_vorbereitet" or meter.get("exchange_prepared") else ""
            lines.append(f'• {meter.get("name")} ({meter.get("meter_number", "")}) – {", ".join(labels[d] for d in directions if d in labels)}{marker}')
        return self.async_show_form(step_id="setup_summary", data_schema=vol.Schema({}), description_placeholders={"summary": "\n".join(lines)})



@install_navigation
class VerbrauchsMonitorConfigFlow(_SetupWizardMixin, config_entries.ConfigFlow, domain=DOMAIN):
    """One integration-wide hub entry, not one entry per meter."""
    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Return the options-flow handler for an existing integration entry."""
        return VerbrauchsMonitorOptionsFlow()

@install_navigation
class VerbrauchsMonitorOptionsFlow(_SetupWizardMixin, config_entries.OptionsFlow):
    """Grouped central administration for contracts, meters, billing and database."""
    async def async_step_init(self, user_input=None):
        """Show and process the initial contract and meter management menu."""
        return self.async_show_menu(step_id="init", menu_options=["contracts", "meters", "meter_exchange_menu", "billing", "settlement", "forecast", "data_management", "about"])

    @staticmethod
    def _normalize_setup_direction(raw_direction):
        """Normalize selector payloads across HA frontend/API variants.

        Depending on the selector and frontend version a single selection may
        arrive as a scalar, a one-item list, or an option mapping. Unwrap these
        representations recursively, but reject ambiguous multi-selections.
        """
        for _ in range(4):
            if isinstance(raw_direction, (list, tuple)):
                if len(raw_direction) != 1:
                    return ""
                raw_direction = raw_direction[0]
                continue
            if isinstance(raw_direction, dict):
                raw_direction = (
                    raw_direction.get("value")
                    or raw_direction.get("id")
                    or raw_direction.get("label")
                    or raw_direction.get("name")
                )
                continue
            break
        if raw_direction is None or isinstance(raw_direction, (dict, list, tuple)):
            return ""
        direction = str(raw_direction).strip().casefold()
        aliases = {
            "both": "both", "consumption": "consumption", "feed_in": "feed_in",
            "verbrauch und einspeisung": "both", "nur verbrauch": "consumption",
            "nur einspeisung": "feed_in",
            "consumption and feed-in": "both", "consumption only": "consumption",
            "feed-in only": "feed_in",
        }
        return aliases.get(direction, "")

    @staticmethod
    def _setup_existing_records(options, key):
        """Return defensive copies of valid records from possibly legacy options."""
        value = options.get(key) if isinstance(options, dict) else None
        if isinstance(value, list):
            return [dict(item) for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            return [dict(value)]
        return []

    async def async_step_setup_wizard(self, user_input=None):
        """Select regular meter setup or preparation of a replacement."""
        if user_input is None:
            return self.async_show_form(
                step_id="setup_wizard",
                data_schema=self._setup_wizard_schema(),
            )
        if not isinstance(user_input, dict):
            _LOGGER.error(
                "VerbrauchsMonitor: Ungültige Formulardaten im Zähler-Wizard (type=%s)",
                type(user_input).__name__,
            )
            return self.async_show_form(
                step_id="setup_wizard",
                data_schema=self._setup_wizard_schema(),
                errors={"base": "invalid_setup_direction"},
            )

        if "setup_action" in user_input:
            if user_input["setup_action"] not in ("new", "exchange"):
                return self.async_show_form(step_id="setup_wizard", data_schema=self._setup_wizard_schema(), errors={"base": "invalid_setup_direction"})
            user_input = {"exchange_prepared": user_input["setup_action"] == "exchange"}
        if not user_input.get("exchange_prepared") and "directions" not in user_input:
            return await self.async_step_setup_wizard_directions()
        raw_direction = "both" if user_input.get("exchange_prepared") else user_input.get("directions", "both")
        direction = self._normalize_setup_direction(raw_direction)
        if direction not in ("both", "consumption", "feed_in"):
            _LOGGER.warning(
                "VerbrauchsMonitor: Ungültige Messrichtungs-Auswahl im Zähler-Wizard (raw=%r)",
                raw_direction,
            )
            return self.async_show_form(
                step_id="setup_wizard",
                data_schema=self._setup_wizard_schema(),
                errors={"base": "invalid_setup_direction"},
            )

        try:
            config_entry = self.config_entry
            raw_options = config_entry.options
            if raw_options is None:
                options = {}
            elif isinstance(raw_options, Mapping):
                options = dict(raw_options)
            else:
                raise TypeError(
                    "OptionsFlow options must implement collections.abc.Mapping, "
                    f"got {type(raw_options).__name__}"
                )
            self._setup_existing_entry = True
            self._setup_data = {
                "directions": direction,
                "contracts": self._setup_existing_records(options, "contracts"),
                "meters": self._setup_existing_records(options, "meters"),
                "contract_partners": self._setup_existing_records(options, "contract_partners"),
                "needs_consumption": direction in ("both", "consumption"),
                "needs_feed_in": direction in ("both", "feed_in"),
                "exchange_prepared": bool(user_input.get("exchange_prepared", False)),
            }
            if self._setup_data["exchange_prepared"]:
                return await self.async_step_setup_exchange_predecessor()
            # The next screen contains only the chosen direction(s) and their
            # corresponding existing-contract selectors. It never repeats all
            # three measurement-direction choices.
            return await self.async_step_setup_wizard_contracts()
        except Exception:  # noqa: BLE001 - flow boundary; traceback is required for diagnosis
            _LOGGER.exception(
                "VerbrauchsMonitor: Start des Zähler-Wizards fehlgeschlagen (entry_id=%s)",
                getattr(getattr(self, "config_entry", None), "entry_id", "unbekannt"),
            )
            return self.async_show_form(
                step_id="setup_wizard",
                data_schema=self._setup_wizard_schema(),
                errors={"base": "setup_start_failed"},
            )

    async def async_step_setup_exchange_predecessor(self, user_input=None):
        """Require an active predecessor meter for every prepared replacement."""
        active = [m for m in self.config_entry.options.get("meters", []) if m.get("meter_status", "aktiv") == "aktiv" and not m.get("exchange_prepared")]
        if not active:
            return self.async_abort(reason="exchange_candidates_missing")
        schema = vol.Schema({vol.Required("replacement_for_meter_id"): _select([
            {"value": str(m["id"]), "label": f'{m.get("name", "Zähler")} – {m.get("meter_number", "")}' }
            for m in sorted(active, key=_direction_order)
        ])})
        from .naming import replacement_meter_number
        options = self.config_entry.options
        reserved = [m.get("meter_number") for m in options.get("meters", []) if m.get("exchange_prepared") or m.get("meter_status") == "tausch_vorbereitet"]
        number = replacement_meter_number(reserved)
        if user_input is None:
            return self.async_show_form(step_id="setup_exchange_predecessor", data_schema=schema, description_placeholders={"replacement_number": number})
        selected = str(user_input.get("replacement_for_meter_id", ""))
        if selected not in {str(m.get("id")) for m in active}:
            return self.async_show_form(step_id="setup_exchange_predecessor", data_schema=schema, errors={"base": "exchange_predecessor_required"}, description_placeholders={"replacement_number": number})
        self._setup_data["replacement_for_meter_id"] = selected
        old = next(m for m in active if str(m["id"]) == selected)
        directions = list(old.get("measurement_directions") or [
            d for d in ("consumption", "feed_in") if old.get(f"{d}_entity")
        ])
        if not directions or any(d not in ("consumption", "feed_in") for d in directions):
            return self.async_show_form(step_id="setup_exchange_predecessor", data_schema=schema, errors={"base": "exchange_predecessor_required"}, description_placeholders={"replacement_number": number})
        candidate = {
            "id": str(uuid.uuid4()), "name": old.get("name") or self._labels("Zähler", "Meter"),
            "meter_number": number, "measurement_directions": directions,
            "meter_status": "tausch_vorbereitet", "exchange_prepared": True,
            "replacement_for_meter_id": selected,
        }
        for key in ("contract_id", "consumption_contract_id", "feed_in_contract_id"):
            if old.get(key):
                candidate[key] = old[key]
        self._setup_data["directions"] = "both" if len(directions) == 2 else directions[0]
        self._setup_data["meters"].append(candidate)
        return await self.async_step_setup_summary({})

    async def async_step_setup_exchange_success(self, user_input=None):
        """Acknowledge the saved preparation, without creating a second meter."""
        if user_input is not None:
            return await self.async_step_meters()
        return self.async_show_form(step_id="setup_exchange_success", data_schema=vol.Schema({}),
                                    description_placeholders={"replacement_number": self._setup_replacement_number})

    async def async_step_setup_wizard_contracts(self, user_input=None):
        """Select existing contracts for only the measurement direction(s) chosen before."""
        setup_data = getattr(self, "_setup_data", None)
        if not isinstance(setup_data, dict):
            return await self.async_step_setup_wizard()

        contracts = setup_data.get("contracts", [])
        required_directions = [
            direction for direction in ("consumption", "feed_in")
            if setup_data.get(f"needs_{direction}")
        ]
        allowed_ids = {
            direction: {str(item["id"]) for item in self._setup_contracts_for_direction(contracts, direction)}
            for direction in required_directions
        }
        errors = {}
        selected_contracts = {}
        if any(not ids for ids in allowed_ids.values()):
            errors["base"] = "no_matching_contracts"
        elif user_input is not None:
            for direction in ("consumption", "feed_in"):
                field = f"existing_{direction}_contract_id"
                selected = str(user_input.get(field) or "")
                if direction in allowed_ids:
                    if selected in allowed_ids[direction]:
                        selected_contracts[f"{direction}_contract_id"] = selected
                    else:
                        errors[field] = "select_existing_contract"
                elif selected:
                    errors["base"] = "select_existing_contract"

        if user_input is None or errors:
            return self.async_show_form(
                step_id="setup_wizard_contracts",
                data_schema=self._setup_wizard_contract_schema(),
                errors=errors,
                description_placeholders={
                    "directions": self._labels(
                        {"both": "Verbrauch und Einspeisung", "consumption": "Nur Verbrauch", "feed_in": "Nur Einspeisung"}[setup_data["directions"]],
                        {"both": "Consumption and feed-in", "consumption": "Consumption only", "feed_in": "Feed-in only"}[setup_data["directions"]],
                    )
                },
            )

        setup_data.update(selected_contracts)
        if setup_data["directions"] == "both":
            return await self.async_step_setup_meter_mode()
        setup_data["meter_specs"] = [setup_data["directions"]]
        setup_data["meter_index"] = 0
        return await self.async_step_setup_meter()

    def _setup_wizard_schema(self):
        """Choose the setup action directly, without a separate checkbox form."""
        return vol.Schema({vol.Required("setup_action", default="new"): selector.SelectSelector(selector.SelectSelectorConfig(options=[
            {"value": "new", "label": self._labels("Neuen Stromzähler einrichten", "Configure a new electricity meter")},
            {"value": "exchange", "label": self._labels("Stromzähler für einen Zählertausch vorbereiten", "Prepare a replacement electricity meter")},
        ], mode=selector.SelectSelectorMode.LIST, multiple=False))})

    async def async_step_setup_wizard_directions(self, user_input=None):
        """Only a newly created logical meter requires a direction selection."""
        if user_input is not None and self._normalize_setup_direction(user_input.get("directions")) in ("both", "consumption", "feed_in"):
            return await self.async_step_setup_wizard({"directions": user_input["directions"], "exchange_prepared": False})
        return self.async_show_form(step_id="setup_wizard_directions", data_schema=vol.Schema({
            vol.Required("directions", default="both"): selector.SelectSelector(selector.SelectSelectorConfig(options=[
                {"value": "both", "label": self._labels("Verbrauch und Einspeisung", "Consumption and feed-in")},
                {"value": "consumption", "label": self._labels("Nur Verbrauch", "Consumption only")},
                {"value": "feed_in", "label": self._labels("Nur Einspeisung", "Feed-in only")},
            ], mode=selector.SelectSelectorMode.LIST, multiple=False)),
        }), errors={"base": "invalid_setup_direction"} if user_input is not None else {})

    def _setup_wizard_contract_schema(self):
        """Build contract selectors only for the already selected direction(s)."""
        setup_data = getattr(self, "_setup_data", {}) or {}
        contracts = setup_data.get("contracts", [])
        fields = {}
        if setup_data.get("needs_consumption"):
            consumption = self._setup_contracts_for_direction(contracts, "consumption")
            if consumption:
                fields[vol.Required("existing_consumption_contract_id")] = _select([
                    {"value": str(item["id"]), "label": f'{item.get("name", "Vertrag")} – {item.get("provider", "")} ({item.get("contract_number", "")})'}
                    for item in consumption
                ])
        if setup_data.get("needs_feed_in"):
            feed_in = self._setup_contracts_for_direction(contracts, "feed_in")
            if feed_in:
                fields[vol.Required("existing_feed_in_contract_id")] = _select([
                    {"value": str(item["id"]), "label": f'{item.get("name", "Vertrag")} – {item.get("provider", "")} ({item.get("contract_number", "")})'}
                    for item in feed_in
                ])
        return vol.Schema(fields)

    async def _save(self, **changes):
        """Persist the complete options payload through the OptionsFlow result.

        Returning an empty options-flow payload after updating the entry directly
        caused Home Assistant to replace the stored options with an empty dict.
        The options-flow result is the authoritative persistence mechanism.
        """
        options = {**dict(self.config_entry.options), **changes}
        # Outdoor illuminance is a hub-wide additional value, never meter-specific.
        if "meters" in options:
            options["meters"] = [
                {key: value for key, value in meter.items() if key != "outdoor_illuminance_entity"}
                for meter in options["meters"]
            ]
        # Home Assistant commits this complete payload when the OptionsFlow
        # finishes. Do not call async_update_entry here: that can trigger the
        # reload listener while the flow is still completing.
        return self.async_create_entry(title="", data=options)

    async def async_step_contracts(self, user_input=None):
        """Choose an action once, then continue without asking for it again."""
        contracts = list(self.config_entry.options.get("contracts", []))
        if not contracts and user_input is None:
            self._contract_action = "new"
            self._contract_edit_id = str(uuid.uuid4())
            self._contract_edit_data = {}
            self._contract_prices_direction_selected = False
            return await self.async_step_contract_wizard_identity()
        if user_input is not None:
            action = user_input.get("action", "new")
            self._contract_action = action
            if action == "new":
                self._contract_edit_id = str(uuid.uuid4())
                self._contract_edit_data = {}
                self._contract_prices_direction_selected = False
                return await self.async_step_contract_wizard_identity()
            return await self.async_step_contract_select()
        return self.async_show_form(step_id="contracts", data_schema=self._contract_action_schema())

    def _contract_action_schema(self):
        """Build the schema for contract creation, editing or removal actions."""
        actions = [
            {"value": "new", "label": self._labels("Neuen Vertrag anlegen", "Create contract")},
            {"value": "edit", "label": self._labels("Vertrag bearbeiten", "Edit contract")},
            {"value": "delete", "label": self._labels("Vertrag löschen", "Delete contract")},
        ]
        return vol.Schema({vol.Required("action", default="new"): selector.SelectSelector(
            selector.SelectSelectorConfig(options=actions, mode=selector.SelectSelectorMode.DROPDOWN)
        )})

    async def async_step_contract_select(self, user_input=None):
        """Select the contract for the previously chosen edit/delete action."""
        contracts = list(self.config_entry.options.get("contracts", []))
        action = getattr(self, "_contract_action", None)
        if action not in ("edit", "delete"):
            return await self.async_step_contracts()
        if not contracts:
            return self.async_abort(reason="no_contracts")
        description = self._labels("Wähle den Vertrag aus, den du bearbeiten möchtest.", "Select the contract you want to edit.") if action == "edit" else self._labels("Wähle den Vertrag aus, den du löschen möchtest.", "Select the contract you want to delete.")
        if user_input is not None:
            selected = user_input.get("selected")
            if not selected or not any(c.get("id") == selected for c in contracts):
                return self.async_show_form(step_id="contract_select", data_schema=self._contract_selection_schema(contracts), description_placeholders={"action_description": description}, errors={"base": "select_contract"})
            if action == "delete":
                self._contract_delete_id = selected
                return await self.async_step_contract_delete_confirm()
            self._contract_edit_id = selected
            self._contract_edit_data = dict(next(c for c in contracts if c.get("id") == selected))
            self._contract_prices_direction_selected = False
            return await self.async_step_contract_wizard_identity()
        return self.async_show_form(step_id="contract_select", data_schema=self._contract_selection_schema(contracts), description_placeholders={"action_description": description})

    def _contract_selection_schema(self, contracts):
        """Build the selector schema for choosing an existing contract."""
        opts = [{"value": c["id"], "label": f'{c.get("name", self._labels("Vertrag", "Contract"))} ({c.get("contract_number", "")})'} for c in sorted(contracts, key=_direction_order)]
        return vol.Schema({vol.Required("selected", default=opts[0]["value"]): _select(opts)})

    async def async_step_contract_delete_confirm(self, user_input=None):
        """Require a separate confirmation before deleting a contract."""
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self.async_show_form(step_id="contract_delete_confirm", data_schema=self._reset_confirm_schema(), errors={"base": "reset_confirmation_required"})
            selected = getattr(self, "_contract_delete_id", None)
            current = self.config_entry.options.get("contracts", [])
            if not selected or not any(c.get("id") == selected for c in current):
                return await self.async_step_contracts()
            if any(m.get(key) == selected for m in self.config_entry.options.get("meters", []) for key in ("contract_id", "consumption_contract_id", "feed_in_contract_id")):
                return self.async_abort(reason="contract_in_use")
            contracts = [c for c in current if c.get("id") != selected]
            self.hass.config_entries.async_update_entry(self.config_entry, options={**dict(self.config_entry.options), "contracts": contracts})
            self._contract_delete_id = None
            return await self.async_step_contract_delete_success()
        return self.async_show_form(step_id="contract_delete_confirm", data_schema=vol.Schema({vol.Required("confirm", default=False): bool}))

    async def async_step_contract_delete_success(self, user_input=None):
        """Acknowledge deletion without closing the configuration dialog."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="contract_delete_success", data_schema=vol.Schema({}))

    def _contract_schema(self, contracts, show_selector=True):
        """Build the input schema for creating or editing contract data."""
        opts = [
            {
                "value": c["id"],
                "label": f'{c.get("name", self._labels("Vertrag", "Contract"))} ({c.get("contract_number", "")})'.strip(),
            }
            for c in contracts
        ]
        actions = [
            {"value": "new", "label": self._labels("Neuen Vertrag anlegen", "Create contract")},
            {"value": "edit", "label": self._labels("Vertrag bearbeiten", "Edit contract")},
            {"value": "delete", "label": self._labels("Vertrag löschen", "Delete contract")},
        ]
        fields = {
            vol.Required("action", default="new"): selector.SelectSelector(selector.SelectSelectorConfig(options=actions, mode=selector.SelectSelectorMode.DROPDOWN)),
        }
        if show_selector and opts:
            # Preselect the first existing contract for edit/delete. The user
            # can still choose another one explicitly in the dropdown.
            fields[vol.Optional("selected", default=opts[0]["value"])] = _select(opts)
        return vol.Schema(fields)

    async def async_step_contract_wizard_identity(self, user_input=None):
        """Wizard step 1: contract identity and billing-period dates/duration."""
        data = dict(getattr(self, "_contract_edit_data", {}))
        if user_input is not None:
            if not str(user_input.get("provider", "")).strip() or not str(user_input.get("name", "")).strip() or not str(user_input.get("contract_number", "")).strip():
                return self.async_show_form(step_id="contract_wizard_identity", data_schema=self._contract_identity_schema(user_input), errors={"base": "required_identity"})
            identity = {**data, **user_input}
            try:
                identity["contract_start"] = date.fromisoformat(str(user_input.get("contract_start") or "")).isoformat()
            except ValueError:
                return self.async_show_form(
                    step_id="contract_wizard_identity",
                    data_schema=self._contract_identity_schema(identity),
                    errors={"contract_start": "invalid_contract_start"},
                )
            if getattr(self, "_contract_action", None) == "new" and not identity.get("contract_switch_prepared"):
                identity.pop("contract_switch_prepared", None)
            identity["contract_end"] = user_input.get("contract_end") or None
            if getattr(self, "_contract_action", None) == "new":
                identity["billing_period_start"] = identity["contract_start"]
            else:
                identity["billing_period_start"] = user_input.get("billing_period_start") or None
            try:
                months = max(1, int(identity.get("billing_period_months", 12) or 12))
                identity["billing_period_months"] = months
                start_text = identity.get("billing_period_start") or identity.get("billing_start") or identity.get("contract_start")
                if start_text:
                    start_date = date.fromisoformat(str(start_text)[:10])
                    from calendar import monthrange
                    # Preserve the day where possible; otherwise use the month's last day.
                    end_month_index = start_date.month - 1 + months
                    end_year = start_date.year + end_month_index // 12
                    end_month = end_month_index % 12 + 1
                    from datetime import timedelta
                    end_date = date(end_year, end_month, min(start_date.day, monthrange(end_year, end_month)[1])) - timedelta(days=1)
                    identity["billing_period_end"] = end_date.isoformat()
                    identity["billing_end"] = end_date.isoformat()
                identity["billing_start"] = identity.get("billing_period_start")
            except (ValueError, TypeError, OverflowError):
                return self.async_show_form(step_id="contract_wizard_identity", data_schema=self._contract_identity_schema(identity), errors={"base": "invalid_billing_period"})
            self._contract_edit_data = identity
            try:
                return await self.async_step_contract_wizard_prices()
            except Exception:  # noqa: BLE001 - retain diagnostic traceback in HA logs
                _LOGGER.exception("VerbrauchsMonitor: Fehler beim Übergang Vertragsassistent Schritt 1 -> 2 (contract_id=%s)", getattr(self, "_contract_edit_id", "unknown"))
                return self.async_show_form(step_id="contract_wizard_identity", data_schema=self._contract_identity_schema(identity), errors={"base": "contract_flow_internal_error"})
        return self.async_show_form(step_id="contract_wizard_identity", data_schema=self._contract_identity_schema(data))

    def _contract_identity_schema(self, data=None):
        """Build step-one fields and preserve values while editing a contract."""
        data = data or {}
        fields = {}
        if getattr(self, "_contract_action", None) == "new":
            fields[vol.Optional("contract_switch_prepared", default=data.get("contract_switch_prepared", False))] = bool
        fields.update({
            vol.Required("provider", default=str(data.get("provider", ""))): str,
            vol.Required("name", default=str(data.get("name", ""))): str,
            vol.Required("contract_number", default=data.get("contract_number", "")): str,
        })
        start_default = _date_default(data.get("contract_start"))
        if not start_default and getattr(self, "_contract_action", None) == "new":
            today = dt_util.now().date()
            start_default = date(today.year + (today.month == 12), today.month % 12 + 1, 1).isoformat()
        start_marker = vol.Required("contract_start", default=start_default) if start_default else vol.Required("contract_start")
        fields[start_marker] = selector.DateSelector(selector.DateSelectorConfig())
        for key in (("contract_end",) if getattr(self, "_contract_action", None) == "new" else ("contract_end", "billing_period_start")):
            stored = data.get(key) or (data.get("billing_start") if key == "billing_period_start" else None)
            default = _date_default(stored)
            marker = vol.Optional(key, default=default) if default else vol.Optional(key)
            fields[marker] = selector.DateSelector(selector.DateSelectorConfig())
        # The billing-period duration belongs immediately below its start date.
        fields[vol.Required("billing_period_months", default=data.get("billing_period_months", 12))] = _num(1, 1200, 1)
        return vol.Schema(fields)

    def _next_period_price_defaults(self, contract):
        """Format pending and current prices using the existing VAT choices."""
        pending = (contract.get("next_period_tariff") or {}).get("prices", {})
        factor = Decimal(1) + Decimal(str(contract.get("vat_rate", 19) or 0)) / 100
        return {
            f"next_{name}_input": format_tariff_de(
                Decimal(str(pending.get(f"{name}_net", contract.get(f"{name}_net") or 0)))
                * (factor if contract.get(f"{name}_includes_vat") else 1)
            )
            for name in ("base_price", "purchase_price")
        }

    def _stage_next_period_prices(self, merged, original, user_input, today):
        """Record explicit price differences for the next recurring boundary."""
        defaults = self._next_period_price_defaults(original)
        stored = (original.get("next_period_tariff") or {}).get("prices", {})
        factor = Decimal(1) + Decimal(str(merged.get("vat_rate", 19) or 0)) / 100
        prices = {}
        for name in ("base_price", "purchase_price"):
            field, net_key = f"next_{name}_input", f"{name}_net"
            raw = user_input.get(field)
            if raw is None or not str(raw).strip():
                continue
            value = Decimal(str(_parse_tariff_input(raw)))
            if net_key not in stored and value == Decimal(defaults[field].replace(",", ".")):
                continue
            if merged.get(f"{name}_includes_vat"):
                value /= factor
            value = value.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP)
            if value != Decimal(str(merged[net_key])):
                prices[net_key] = str(value)
        merged.pop("next_period_tariff", None)
        if prices:
            from datetime import timedelta

            start, end = settlement_periods(merged, today)["interim"]
            effective = (end + timedelta(days=1)).isoformat()
            if merged.get("contract_end") and effective > str(merged["contract_end"])[:10]:
                raise ValueError("No following contract period")
            merged["next_period_tariff"] = {
                "effective_from": effective, "previous_period_start": start.isoformat(), "prices": prices,
            }

    async def async_step_contract_wizard_prices(self, user_input=None):
        """Wizard step 2: billing areas and all prices; saving finishes the wizard."""
        data = getattr(self, "_contract_edit_data", {})
        if user_input is not None:
            merged = {**data, **user_input}
            try:
                primary = merged.get("primary_billing_type", "consumption")
                vat = Decimal(str(merged.get("vat_rate", 19) or 0))
                factor = Decimal(1) + vat / Decimal(100)
                secondary = merged.get("secondary_billing_type", "")
                has_consumption = primary == "consumption" or secondary == "consumption"
                has_feed_in = primary == "feed_in" or secondary == "feed_in"

                def net_input(raw, target, includes, formatter):
                    """Keep exact stored prices when their displayed value was submitted unchanged."""
                    amount = Decimal(str(_parse_tariff_input(raw)))
                    multiplier = factor if includes else Decimal(1)
                    stored = data.get(target)
                    if stored is not None:
                        displayed = formatter(Decimal(str(stored)) * multiplier)
                        if amount == Decimal(displayed.replace(",", ".")):
                            return stored
                    return str((amount / multiplier).quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP))

                # Form values are always interpreted in the unit indicated by
                # their VAT checkbox. Persisted values remain net; defaults are
                # converted back to the selected input representation below.
                if has_consumption:
                    for source, target, includes in (("base_price_input", "base_price_net", "base_price_includes_vat"), ("purchase_price_input", "purchase_price_net", "purchase_price_includes_vat"), ("monthly_advance_input", "monthly_advance", "monthly_advance_includes_vat")):
                        merged[target] = net_input(merged.get(source, 0), target, merged.get(includes), format_tariff_de)
                else:
                    # A feed-in-only contract has its own monthly payout advance.
                    # Persist it separately from the consumption advance so a
                    # shared meter can never mix the two billing directions.
                    raw_advance = Decimal(str(_parse_tariff_input(merged.get("monthly_advance_input", merged.get("feed_in_monthly_advance", merged.get("monthly_advance", 0))))))
                    net_advance = raw_advance / factor if merged.get("monthly_advance_includes_vat") else raw_advance
                    merged["feed_in_monthly_advance"] = str(net_advance.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP))
                    merged.pop("monthly_advance", None)
                    merged["base_price_net"] = 0.0
                    merged.pop("purchase_price_net", None)
                if has_feed_in:
                    merged["feed_in_price_net"] = net_input(
                        merged.get("feed_in_price_input", merged.get("feed_in_price_net", 0)),
                        "feed_in_price_net", merged.get("feed_in_price_includes_vat", True),
                        format_feed_in_tariff_de,
                    )
                else:
                    merged.pop("feed_in_price_net", None)
                if "secondary_billing_type" in merged and merged["secondary_billing_type"] == primary:
                    raise ValueError("duplicate_billing_type")
            except (InvalidOperation, ValueError, TypeError, ArithmeticError):
                _LOGGER.warning("VerbrauchsMonitor: Ungültiger Preis im Vertragsassistenten (contract_id=%s)", getattr(self, "_contract_edit_id", "new"))
                return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(merged, preserve_inputs=True), errors={"base": "invalid_tariff"})
            secondary = merged.get("secondary_billing_type", "")
            if not secondary:
                merged.pop("secondary_billing_type", None)
            # Input fields are transient UI values. Persist only canonical net
            # amounts so reopening the form always derives the display value
            # from the authoritative stored amount and VAT flag.
            for transient in ("base_price_input", "purchase_price_input", "monthly_advance_input", "feed_in_price_input"):
                merged.pop(transient, None)
            contract_id = getattr(self, "_contract_edit_id", str(uuid.uuid4()))
            merged["id"] = contract_id
            contracts = list(self.config_entry.options.get("contracts", []))
            previous = next((item for item in contracts if item.get("id") == contract_id), {})
            merged.pop("tariff_effective_from", None)  # Discard obsolete form data on legacy entries.
            history = update_tariff_history(previous, merged)
            if history:
                merged["tariffs"] = history
            next_fields = ("next_base_price_input", "next_purchase_price_input")
            if has_consumption and any(field in user_input for field in next_fields):
                try:
                    self._stage_next_period_prices(merged, data, user_input, dt_util.now().date())
                except (KeyError, ValueError, ArithmeticError, OverflowError):
                    return self.async_show_form(
                        step_id="contract_wizard_prices",
                        data_schema=self._contract_prices_schema(merged, preserve_inputs=True),
                        errors={"base": "invalid_next_period_tariff"},
                    )
            elif not has_consumption:
                merged.pop("next_period_tariff", None)
            for field in next_fields:
                merged.pop(field, None)
            contracts = [item for item in contracts if item.get("id") != contract_id] + [merged]
            try:
                self.hass.config_entries.async_update_entry(self.config_entry, options={**dict(self.config_entry.options), "contracts": contracts})
                return await self.async_step_contract_save_success()
            except Exception:  # noqa: BLE001 - do not discard entered values on a save failure
                _LOGGER.exception("VerbrauchsMonitor: Fehler beim Speichern des Vertrags (contract_id=%s)", contract_id)
                return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(merged), errors={"base": "contract_flow_internal_error"})
        return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(data))

    async def async_step_contract_save_success(self, user_input=None):
        """Return to the main menu after a successful contract save."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="contract_save_success", data_schema=vol.Schema({}))

    def _contract_prices_schema(self, data=None, preserve_inputs=False):
        """Build step two; persisted net values are re-presented in the selected unit."""
        data = data or {}
        def input_value(key, net_key, includes_key, default_includes):
            """Normalize the submitted value for the matching configuration field."""
            if preserve_inputs and key in data:
                return data[key]
            net = Decimal(str(data.get(net_key, 0) or 0))
            includes = data.get(includes_key, default_includes)
            gross_or_net = net * (factor if includes else Decimal(1))
            return gross_or_net.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        primary = data.get("primary_billing_type", "consumption")
        schema_vat = Decimal(str(data.get("vat_rate", 19) or 0))
        factor = Decimal(1) + schema_vat / Decimal(100)
        fields = {
            vol.Required("primary_billing_type", default=primary): selector.SelectSelector(selector.SelectSelectorConfig(options=[{"value":"consumption","label":self._labels("Verbrauch","Consumption")},{"value":"feed_in","label":self._labels("Einspeisung","Feed-in")}], mode=selector.SelectSelectorMode.DROPDOWN, custom_value=False)),
            vol.Required("vat_rate", default=data.get("vat_rate", 19)): _num(0, 100, 0.1),
        }
        has_consumption = primary == "consumption" or data.get("secondary_billing_type") == "consumption"
        has_feed_in = primary == "feed_in" or data.get("secondary_billing_type") == "feed_in"
        if has_consumption:
            next_prices = self._next_period_price_defaults(data)
            if preserve_inputs:
                next_prices.update({key: data[key] for key in next_prices if key in data})
            fields.update({
                vol.Required("base_price_input", default=format_tariff_de(input_value("base_price_input", "base_price_net", "base_price_includes_vat", False))): str,
                vol.Optional("next_base_price_input", default=next_prices["next_base_price_input"]): str,
                vol.Required("base_price_includes_vat", default=data.get("base_price_includes_vat", False)): bool,
                vol.Required("purchase_price_input", default=format_tariff_de(input_value("purchase_price_input", "purchase_price_net", "purchase_price_includes_vat", False))): str,
                vol.Optional("next_purchase_price_input", default=next_prices["next_purchase_price_input"]): str,
                vol.Required("purchase_price_includes_vat", default=data.get("purchase_price_includes_vat", False)): bool,
                vol.Required("monthly_advance_input", default=format_tariff_de(input_value("monthly_advance_input", "monthly_advance", "monthly_advance_includes_vat", True))): str,
                vol.Required("monthly_advance_includes_vat", default=data.get("monthly_advance_includes_vat", True)): bool,
            })
        if has_feed_in:
            fields.update({
                vol.Required("feed_in_price_input", default=format_feed_in_tariff_de(input_value("feed_in_price_input", "feed_in_price_net", "feed_in_price_includes_vat", True))): str,
                vol.Required("feed_in_price_includes_vat", default=data.get("feed_in_price_includes_vat", True)): bool,
                vol.Required("monthly_advance_input", default=format_tariff_de(
                    input_value(
                        "monthly_advance_input",
                        "monthly_advance" if has_consumption else "feed_in_monthly_advance",
                        "monthly_advance_includes_vat",
                        True,
                    ) if has_consumption else input_value(
                        "monthly_advance_input",
                        "feed_in_monthly_advance" if "feed_in_monthly_advance" in data else "monthly_advance",
                        "monthly_advance_includes_vat",
                        True,
                    )
                )): str,
                vol.Required("monthly_advance_includes_vat", default=data.get("monthly_advance_includes_vat", True)): bool,
            })
        return vol.Schema(fields)

    async def async_step_meters(self, user_input=None):
        """Choose only the meter action; object selection is a separate step."""
        all_meters = [dict(m) for m in self.config_entry.options.get("meters", [])]
        if user_input is None:
            return self.async_show_form(
                step_id="meters",
                data_schema=self._meter_select_schema(all_meters, include_action=True),
            )
        action = user_input.get("action", "new")
        if action == "new":
            self._meter_edit_id = str(uuid.uuid4())
            self._meter_edit_data = {}
            return await self.async_step_setup_wizard()
        if action not in ("edit", "delete"):
            return self.async_show_form(
                step_id="meters",
                data_schema=self._meter_select_schema(all_meters, include_action=True),
                errors={"base": "invalid_meter_action"},
            )
        candidates = [
            meter for meter in all_meters
            if (_active_meter(meter) if action == "edit" else _manageable_meter(meter))
        ]
        if not candidates:
            return self.async_show_form(
                step_id="meters",
                data_schema=self._meter_select_schema(all_meters, include_action=True),
                errors={"base": "no_active_meters"},
            )
        self._meter_management_action = action
        self._meter_management_candidates = candidates
        return await self.async_step_meter_select()

    async def async_step_meter_select(self, user_input=None):
        """Edit installed meters only; prepared candidates may still be deleted."""
        candidates = getattr(self, "_meter_management_candidates", [])
        action = getattr(self, "_meter_management_action", None)
        if action not in ("edit", "delete") or not candidates:
            return await self.async_step_meters()
        schema = self._meter_select_schema(candidates, include_action=False)
        if user_input is None:
            return self.async_show_form(step_id="meter_select", data_schema=schema)
        selected = str(user_input.get("selected") or "")
        old = next((meter for meter in candidates if str(meter.get("id")) == selected), None)
        current = next((meter for meter in self.config_entry.options.get("meters", []) if str(meter.get("id")) == selected), None)
        if old is None or current is None or not (_active_meter(current) if action == "edit" else _manageable_meter(current)):
            return self.async_show_form(
                step_id="meter_select", data_schema=schema,
                errors={"base": "select_meter"},
            )
        self._meter_management_candidates = []
        if action == "delete":
            self._meter_delete_id = selected
            self._meter_delete_data = dict(old)
            return await self.async_step_meter_delete_confirm()
        self._meter_management_action = None
        self._meter_edit_id = selected
        self._meter_edit_data = dict(current)
        return await self.async_step_meter_edit()

    async def async_step_meter_delete_confirm(self, user_input=None):
        """Require confirmation before removing an active or prepared meter configuration."""
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self._meter_delete_confirmation({"base": "reset_confirmation_required"})
            selected = str(getattr(self, "_meter_delete_id", ""))
            meters = [dict(m) for m in self.config_entry.options.get("meters", [])]
            current = next((m for m in meters if str(m.get("id")) == selected), None)
            if current is None or not _manageable_meter(current):
                return self.async_abort(reason="meter_not_found")
            updated = [m for m in meters if str(m.get("id")) != selected]
            # Commit the validated deletion without ending the options flow.
            # The entry update listener reloads the integration, not this dialog.
            options = {**dict(self.config_entry.options), "meters": updated}
            self.hass.config_entries.async_update_entry(self.config_entry, options=options)
            self._meter_delete_id = None
            self._meter_delete_data = {}
            self._meter_management_action = None
            return await self.async_step_meter_delete_success()
        return self._meter_delete_confirmation()

    def _meter_delete_confirmation(self, errors=None):
        item = getattr(self, "_meter_delete_data", {})
        return self.async_show_form(
            step_id="meter_delete_confirm",
            errors=errors,
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={"meter": f"{item.get('name', '')} – {item.get('meter_number', '')}", "meter_status": self._labels("aktive", "active") if _active_meter(item) else self._labels("für den Austausch vorbereitete", "prepared replacement")},
        )

    async def async_step_meter_delete_success(self, user_input=None):
        """Acknowledge a committed deletion and return to the main menu."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="meter_delete_success", data_schema=vol.Schema({}))

    async def async_step_meter_exchange_menu(self, user_input=None):
        """Separate a new physical exchange from correction of an existing one."""
        return self.async_show_menu(step_id="meter_exchange_menu", menu_options=["meter_exchange", "reading_correction_select"])

    async def async_step_reading_correction_empty(self, user_input=None):
        """No unambiguous completed exchange is available for correction."""
        if user_input is not None:
            return await self.async_step_meter_exchange_menu()
        return self.async_show_form(step_id="reading_correction_empty", data_schema=vol.Schema({}))

    async def async_step_reading_correction_select(self, user_input=None):
        """Select an existing completed exchange by stable logical/event IDs."""
        from copy import deepcopy
        from .reading_corrections import exchange_choices
        options = self.config_entry.options
        choices = exchange_choices(options)
        if not choices:
            return await self.async_step_reading_correction_empty()
        rows = {f"{r['meter_id']}|{r['exchange_id']}": r for r in choices}
        labels = [{"value": key, "label": f"{r['name']} – {self._correction_date(r['timestamp'])} – {r['old_number']} → {r['new_number']}"}
                  for key, r in rows.items()]
        if user_input is not None and user_input.get("exchange") in rows:
            self._exchange_correction_target = rows[user_input["exchange"]]
            self._exchange_correction_return = "meter_exchange_menu"
            self._exchange_correction_before = deepcopy(dict(options))
            self._exchange_correction_id = str(uuid.uuid4())
            self._exchange_correction_draft = {}
            self._exchange_correction_after = None
            return await self.async_step_reading_correction_edit()
        return self.async_show_form(step_id="reading_correction_select", data_schema=vol.Schema({
            vol.Required("exchange", default=labels[0]["value"]): _select(labels)}),
            errors={"base": "select_meter"} if user_input is not None else {})

    def _correction_date(self, stamp):
        """Use local date notation for a stored exchange or billing anchor."""
        from datetime import datetime
        try:
            value = datetime.fromisoformat(str(stamp))
            return value.strftime(self._labels("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M") if len(str(stamp)) > 10 else self._labels("%d.%m.%Y", "%Y-%m-%d"))
        except (ValueError, TypeError):
            return str(stamp or "–")

    def _correction_kwh(self, value):
        """Localized decimal input/output without ambiguous grouping."""
        text = format(Decimal(str(value)), "f")
        return self._labels(text.replace(".", ","), text)

    def _correction_field_label(self, spec):
        direction = self._labels("Verbrauch", "Consumption") if spec["direction"] == "consumption" else self._labels("Einspeisung", "Feed-in")
        names = {"end": self._labels("Endstand alter Zähler", "Old meter final reading"),
                 "start": self._labels("Anfangsstand neuer Zähler", "New meter opening reading"),
                 "billing": self._labels("Aktueller Abrechnungsbeginn", "Current billing opening"),
                 "historical": self._labels("Historischer Referenzstand", "Historical reference reading")}
        return f"{names[spec['kind']]} – {direction}" + (f" ({self._correction_date(spec['anchor'])})" if spec.get("anchor") else "")

    async def _correction_observations(self, options, meter_id):
        """Use the configured live reading or a last valid historical sample.

        The confirmed exchange selects the authoritative live source. Its
        cached state may predate the exchange; do not make a timestamped
        historical sample out of that state. Never substitute the opening.
        """
        from .meter_readings import valid_sample, current_reading
        from .database import runtime_store_get
        from datetime import timedelta
        meter = next(m for m in options.get("meters", []) if str(m.get("id")) == str(meter_id))
        now = dt_util.now()
        observed = {}
        for direction in ("consumption", "feed_in"):
            if not meter.get(f"{direction}_entity"):
                continue
            _, payload = await self.hass.async_add_executor_job(runtime_store_get, self.hass, f"{DOMAIN}_daily_{meter_id}_{direction}")
            sample = (payload or {}).get("last_valid_sample")
            previous = valid_sample(sample, meter, direction, now + timedelta(microseconds=1), timedelta(days=36600))
            state = self.hass.states.get(meter[f"{direction}_entity"])
            fresh = current_reading(state)
            values = [v for v in (previous, fresh) if v is not None]
            if values:
                observed[direction] = max(values)
        return observed

    async def async_step_reading_correction_edit(self, user_input=None):
        """Edit physical and logical boundary readings without changing identities."""
        from .reading_corrections import corrected_options, correction_fields, validate_runtime_correction
        from .database import load_data
        target = getattr(self, "_exchange_correction_target", None)
        before = getattr(self, "_exchange_correction_before", None)
        if not target or before is None or before != dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        mid, eid = target["meter_id"], target["exchange_id"]
        try:
            definitions = correction_fields(before, mid, eid)
        except (ValueError, TypeError, KeyError):
            return self.async_abort(reason="exchange_preview_stale")
        draft = user_input or getattr(self, "_exchange_correction_draft", {})
        fields = {vol.Required(key, default=draft.get(key, self._correction_kwh(spec["value"]))): selector.TextSelector(selector.TextSelectorConfig()) for key, spec in definitions.items()}
        fields[vol.Required("reason", default=draft.get("reason", ""))] = selector.TextSelector(selector.TextSelectorConfig())
        errors = {}
        if user_input is not None:
            self._exchange_correction_draft = dict(user_input)
            try:
                values = {key: _parse_localized_meter_reading(user_input.get(key)) for key in definitions}
                now = dt_util.now()
                observed = await self._correction_observations(before, mid)
                after, audit = corrected_options(before, mid, eid, values, user_input.get("reason", ""), now.isoformat(), self._exchange_correction_id, current_readings=observed)
                await self.hass.async_add_executor_job(validate_runtime_correction, self.hass, after, mid, now)
                ledger = await self.hass.async_add_executor_job(load_data, self.hass)
                preview = self._correction_preview(before, after, target, definitions, audit, observed, ledger, now.date())
                if before != dict(self.config_entry.options):
                    return self.async_abort(reason="exchange_preview_stale")
            except (ValueError, TypeError, KeyError, ArithmeticError, InvalidOperation):
                errors["base"] = "reading_correction_invalid"
            except (OSError, SQLiteError):
                errors["base"] = "database_error"
            else:
                self._exchange_correction_after = after
                self._exchange_correction_audit = audit
                self._exchange_correction_preview = preview
                self._exchange_correction_day = now.date().isoformat()
                self._exchange_correction_ledger = self._correction_ledger_key(ledger, mid)
                return await self.async_step_reading_correction_confirm()
        anchors = "\n".join(self._correction_field_label(spec) for spec in definitions.values() if spec.get("anchor")) or "–"
        return self.async_show_form(step_id="reading_correction_edit", data_schema=vol.Schema(fields), errors=errors,
            description_placeholders={"meter": escape(target["name"]), "old": escape(target["old_number"]), "new": escape(target["new_number"]),
                                      "date": self._correction_date(target["timestamp"]), "anchors": anchors})

    @staticmethod
    def _correction_ledger_key(ledger, meter_id):
        """Detect financial changes while a confirmation is open."""
        from copy import deepcopy
        return deepcopy({key: [r for r in ledger.get(key, []) if str(r.get("meter_id")) == str(meter_id)]
                         for key in ("bookings", "monthly_advances", "advance_rates", "physical_meter_periods")})

    def _correction_preview(self, before, after, target, definitions, audit, observed, ledger, today):
        """Use the production accounting engine for both preview snapshots."""
        from .reading_corrections import correction_accounting_line
        mid = target["meter_id"]
        lines = [f"**{escape(target['name'])} – {self._correction_date(target['timestamp'])}**",
                 f"{escape(target['old_number'])} → {escape(target['new_number'])}", ""]
        for key, values in audit["fields"].items():
            lines.append(f"{self._correction_field_label(definitions[key])}: {self._correction_kwh(values['before'])} → **{self._correction_kwh(values['after'])} kWh**  ")
        for direction in ("consumption", "feed_in"):
            if not any(spec["direction"] == direction for spec in definitions.values()):
                continue
            label = self._labels("Verbrauch", "Consumption") if direction == "consumption" else self._labels("Einspeisung", "Feed-in")
            lines.extend(["", f"**{label} – {self._labels('aktuelle Abrechnung', 'current settlement')}**"])
            try:
                old = correction_accounting_line(before, mid, direction, observed.get(direction), ledger, today)
            except (ValueError, TypeError, ArithmeticError, KeyError):
                lines.append(self._labels("Vollständige Live-Berechnung momentan nicht verfügbar; keine Werte geschätzt.", "Complete live calculation is currently unavailable; no values have been estimated."))
                continue
            # A valid before-image must not become an invalid after-image.
            new = correction_accounting_line(after, mid, direction, observed.get(direction), ledger, today)
            for key, caption, unit in (("energy_kwh", self._labels("Energie im Abrechnungszeitraum", "Energy in billing period"), "kWh"),
                                           ("energy_amount", self._labels("Energiekosten/-erlöse", "Energy costs/revenue"), "€"),
                                           ("balance", self._labels("Kontostand", "Balance"), "€")):
                fmt = self._correction_kwh if unit == "kWh" else lambda value: self._labels(format_amount_de(value), f"{Decimal(value):,.2f}")
                lines.append(f"{caption}: {fmt(old[key])} → **{fmt(new[key])} {unit}**  ")
        lines.extend(["", f"{self._labels('Begründung', 'Reason')}: {escape(audit['reason'])}"])
        return "\n".join(lines)

    async def async_step_reading_correction_confirm(self, user_input=None):
        """Persist only confirmed, still-current correction after-images."""
        from .reading_corrections import corrected_options, validate_runtime_correction
        from .exchange_recovery import exchange_lock, snapshot_entries
        from .database import prepare_exchange_intent, finish_exchange_intent, discard_unapplied_exchange_intent, load_data
        before = getattr(self, "_exchange_correction_before", None)
        after = getattr(self, "_exchange_correction_after", None)
        target = getattr(self, "_exchange_correction_target", None)
        if before is None or after is None or not target or before != dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        if user_input is None or user_input.get("confirm_correction") is not True:
            return self.async_show_form(step_id="reading_correction_confirm", data_schema=vol.Schema({vol.Required("confirm_correction", default=False): bool}),
                errors={"base": "reset_confirmation_required"} if user_input is not None else {},
                description_placeholders={"preview": self._exchange_correction_preview})
        mid, eid = target["meter_id"], target["exchange_id"]
        correction_id = self._exchange_correction_id
        intent_written = False
        try:
            async with exchange_lock(self.hass, self.config_entry.entry_id):
                if before != dict(self.config_entry.options) or self._exchange_correction_day != dt_util.now().date().isoformat():
                    return self.async_abort(reason="exchange_preview_stale")
                from .reading_corrections import correction_fields
                definitions = correction_fields(before, mid, eid)
                values = {key: self._exchange_correction_audit["fields"].get(key, {}).get("after", spec["value"]) for key, spec in definitions.items()}
                observed = await self._correction_observations(before, mid)
                checked, _ = corrected_options(before, mid, eid, values, self._exchange_correction_audit["reason"],
                    self._exchange_correction_audit["at"], correction_id, current_readings=observed)
                if checked != after:
                    return self.async_abort(reason="exchange_preview_stale")
                await self.hass.async_add_executor_job(validate_runtime_correction, self.hass, after, mid, dt_util.now())
                if before != dict(self.config_entry.options):
                    return self.async_abort(reason="exchange_preview_stale")
                ledger = await self.hass.async_add_executor_job(load_data, self.hass)
                if self._correction_ledger_key(ledger, mid) != self._exchange_correction_ledger:
                    return self.async_abort(reason="exchange_preview_stale")
                intent_written = True  # even a failed return may have committed the journal
                await self.hass.async_add_executor_job(prepare_exchange_intent, self.hass, self.config_entry.entry_id, correction_id, before, after)
                if before != dict(self.config_entry.options):
                    await self.hass.async_add_executor_job(discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, correction_id)
                    return self.async_abort(reason="exchange_preview_stale")
                self.hass.config_entries.async_update_entry(self.config_entry, options=after)
                await self.hass.async_add_executor_job(finish_exchange_intent, self.hass, self.config_entry.entry_id, correction_id, snapshot_entries(self.hass))
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: meter reading correction not verified complete")
            if intent_written:
                try:
                    from .database import exchange_intents
                    if await self.hass.config_entries.async_reload(self.config_entry.entry_id):
                        intents = await self.hass.async_add_executor_job(exchange_intents, self.hass, self.config_entry.entry_id)
                        if any(r["id"] == correction_id and r["status"] == "projected" for r in intents):
                            return await self.async_step_reading_correction_success()
                except Exception:
                    _LOGGER.exception("VerbrauchsMonitor: recovery of meter reading correction failed")
            return self.async_abort(reason="exchange_commit_failed")
        return await self.async_step_reading_correction_success()

    async def async_step_reading_correction_success(self, user_input=None):
        """Acknowledgement never repeats a committed correction."""
        if user_input is not None:
            if getattr(self, "_exchange_correction_return", None) == "meters":
                return await self.async_step_meters()
            return await self.async_step_meter_exchange_menu()
        return self.async_show_form(step_id="reading_correction_success", data_schema=vol.Schema({}))

    async def async_step_meter_exchange_unavailable(self, user_input=None):
        """Offer a return to the menu when an exchange cannot be performed."""
        if user_input is not None:
            return await self.async_step_meter_exchange_menu()
        return self.async_show_form(step_id="meter_exchange_unavailable", data_schema=vol.Schema({}))

    async def async_step_meter_exchange(self, user_input=None):
        """Select one prepared replacement, one active logical meter and the exchange timestamp."""
        meters = [dict(item) for item in self.config_entry.options.get("meters", [])]
        prepared_all = [m for m in meters if m.get("meter_status") == "tausch_vorbereitet" or m.get("exchange_prepared")]
        active_all = [m for m in meters if m.get("meter_status", "aktiv") == "aktiv" and not m.get("exchange_prepared")]

        def directions(meter):
            """Return the physical meter's measured directions for safe matching."""
            result = set(meter.get("measurement_directions") or [])
            if not result:
                if meter.get("consumption_entity"):
                    result.add("consumption")
                if meter.get("feed_in_entity"):
                    result.add("feed_in")
            return frozenset(result)

        compatible_pairs = [
            (new_meter, old_meter)
            for new_meter in prepared_all
            for old_meter in active_all
            if directions(new_meter) and directions(new_meter) == directions(old_meter)
            and (not new_meter.get("replacement_for_meter_id") or str(new_meter.get("replacement_for_meter_id")) == str(old_meter.get("id")))
        ]
        prepared_ids = {str(new_meter.get("id")) for new_meter, _ in compatible_pairs}
        active_ids = {str(old_meter.get("id")) for _, old_meter in compatible_pairs}
        prepared = [meter for meter in prepared_all if str(meter.get("id")) in prepared_ids]
        active = [meter for meter in active_all if str(meter.get("id")) in active_ids]
        if user_input is None:
            if not prepared or not active:
                return await self.async_step_meter_exchange_unavailable()
            return self.async_show_form(step_id="meter_exchange", data_schema=vol.Schema({
                vol.Required("new_meter_id"): _select([{"value": str(m["id"]), "label": f'{m.get("name", "Zähler")} – {m.get("meter_number", "")}' } for m in sorted(prepared, key=_direction_order)]),
                vol.Required("old_meter_id"): _select([{"value": str(m["id"]), "label": f'{m.get("name", "Zähler")} – {m.get("meter_number", "")}' } for m in sorted(active, key=_direction_order)]),
                vol.Required("exchange_datetime", default=dt_util.now().replace(second=0, microsecond=0, tzinfo=None).isoformat(sep=" ", timespec="minutes")): selector.TextSelector(selector.TextSelectorConfig()),
            }))
        new_id, old_id = str(user_input["new_meter_id"]), str(user_input["old_meter_id"])
        if new_id == old_id:
            return self.async_show_form(step_id="meter_exchange", data_schema=vol.Schema({}), errors={"base": "exchange_same_meter"})
        try:
            from datetime import datetime
            stamp = datetime.fromisoformat(str(user_input["exchange_datetime"]))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=dt_util.now().tzinfo)
                # Reject nonexistent or ambiguous local wall times; explicit offsets remain accepted.
                from datetime import timezone
                if stamp.astimezone(timezone.utc).astimezone(stamp.tzinfo).replace(tzinfo=None) != stamp.replace(tzinfo=None) or stamp.replace(fold=1).utcoffset() != stamp.replace(fold=0).utcoffset():
                    raise ValueError("ambiguous or nonexistent local time")
        except (TypeError, ValueError):
            return self.async_show_form(step_id="meter_exchange", data_schema=vol.Schema({}), errors={"base": "exchange_invalid_datetime"})
        new_meter = next((m for m in prepared if str(m.get("id")) == new_id), None)
        old_meter = next((m for m in active if str(m.get("id")) == old_id), None)
        if new_meter is None or old_meter is None or directions(new_meter) != directions(old_meter):
            return self.async_show_form(step_id="meter_exchange", data_schema=vol.Schema({}), errors={"base": "exchange_invalid_selection"})
        self._exchange_context = {"new_id": new_id, "old_id": old_id, "exchange_datetime": stamp.isoformat()}
        self._exchange_new_config = {}
        self._exchange_historical_readings = {}
        return await self.async_step_meter_exchange_config()

    async def async_step_meter_exchange_config(self, user_input=None):
        """Commission the replacement with inherited sources and entered start readings."""
        context = getattr(self, "_exchange_context", None)
        if not context:
            return self.async_abort(reason="exchange_preview_stale")
        meters = [dict(item) for item in self.config_entry.options.get("meters", [])]
        new_meter = next((m for m in meters if str(m.get("id")) == context["new_id"]), None)
        old_meter = next((m for m in meters if str(m.get("id")) == context["old_id"]), None)
        if not new_meter or not old_meter:
            return self.async_abort(reason="exchange_preview_stale")
        directions = set(new_meter.get("measurement_directions") or []) or {d for d in ("consumption", "feed_in") if old_meter.get(f"{d}_entity")}
        fields = {}
        draft = user_input if user_input is not None else getattr(self, "_exchange_new_config", {})
        if user_input is None and not getattr(self, "_exchange_new_config", {}):
            from datetime import datetime
            stamp = datetime.fromisoformat(context["exchange_datetime"])
            self._exchange_historical_readings = await self._exchange_readings_before(old_meter, stamp)
        for direction in ("consumption", "feed_in"):
            if direction not in directions:
                continue
            start_key = f"new_previous_{direction}_reading"
            end_key = f"old_{direction}_end_reading"
            start_default = draft.get(start_key, "0")
            if not isinstance(start_default, str):
                start_default = self._labels(str(start_default).replace(".", ","), str(start_default))
            fields[vol.Required(start_key, default=start_default)] = selector.TextSelector(selector.TextSelectorConfig())
            historical = getattr(self, "_exchange_historical_readings", {}).get(direction)
            default = draft.get(end_key)
            if default is None and historical:
                default = historical[0]
            if default is not None and str(default) != "":
                if not isinstance(default, str):
                    default = self._labels(str(default).replace(".", ","), str(default))
                marker = vol.Required(end_key, default=default)
            else:
                marker = vol.Required(end_key)
            fields[marker] = selector.TextSelector(selector.TextSelectorConfig())
        if user_input is None:
            return self.async_show_form(step_id="meter_exchange_config", data_schema=vol.Schema(fields))
        config = {}
        try:
            for direction, entity_key, reading_key, power_key, end_key in (
                ("consumption", "new_consumption_entity", "new_previous_consumption_reading", "new_consumption_power_entity", "old_consumption_end_reading"),
                ("feed_in", "new_feed_in_entity", "new_previous_feed_in_reading", "new_feed_in_power_entity", "old_feed_in_end_reading"),
            ):
                if direction not in directions:
                    continue
                entity_id = str(old_meter.get(f"{direction}_entity") or "").strip()
                if not entity_id:
                    raise ValueError(f"missing_{direction}_entity")
                reading = _parse_localized_meter_reading(user_input.get(reading_key, "0"))
                config[entity_key] = entity_id
                config[reading_key] = reading
                if old_meter.get(f"{direction}_power_entity"):
                    config[power_key] = old_meter[f"{direction}_power_entity"]
                config[end_key] = _parse_localized_meter_reading(user_input.get(end_key))
                # Reject an end reading lower than the confirmed start of the active physical segment.
                segment = next((row for row in reversed(self.config_entry.options.get("physical_meter_periods", []))
                    if str(row.get("meter_id")) == context["old_id"] and row.get("direction") == direction
                    and row.get("segment_status") == "aktiv" and not row.get("removed_at")), None)
                minimum = (segment or {}).get("start_reading", old_meter.get(f"previous_{direction}_reading", 0))
                if minimum is not None and Decimal(str(config[end_key])) < Decimal(str(minimum)):
                    raise ValueError("closing reading below segment start")
        except (InvalidOperation, ValueError, TypeError):
            return self.async_show_form(step_id="meter_exchange_config", data_schema=vol.Schema(fields), errors={"base": "exchange_invalid_commissioning"})
        proposed = [config.get(key) for key in ("new_consumption_entity", "new_feed_in_entity") if config.get(key)]
        if len(proposed) != len(set(proposed)):
            return self.async_show_form(step_id="meter_exchange_config", data_schema=vol.Schema(fields), errors={"base": "duplicate_meter_entity"})
        used = {
            str(m.get(key)) for m in meters
            if str(m.get("id")) not in (context["old_id"], context["new_id"])
            and m.get("meter_status", "aktiv") == "aktiv" and not m.get("exchange_prepared")
            for key in ("consumption_entity", "feed_in_entity") if m.get(key)
        }
        if any(entity in used for entity in proposed):
            return self.async_show_form(step_id="meter_exchange_config", data_schema=vol.Schema(fields), errors={"base": "duplicate_meter_entity"})
        self._exchange_new_config = config
        self._exchange_ledger = {}
        try:
            from .database import load_data
            self._exchange_ledger = await self.hass.async_add_executor_job(load_data, self.hass)
        except (ImportError, AttributeError, OSError, ValueError):
            pass  # An incomplete preview must not invent a balance.
        self._exchange_fingerprint = self._meter_exchange_fingerprint()
        try:
            stamp = dt_util.parse_datetime(context["exchange_datetime"])
            self._exchange_preview = self._build_meter_exchange_preview(old_meter, new_meter, stamp)
        except (ValueError, InvalidOperation):
            return self.async_show_form(step_id="meter_exchange_config", data_schema=vol.Schema(fields), errors={"base": "exchange_reading_unavailable"})
        return await self.async_step_meter_exchange_preview()

    def _meter_exchange_fingerprint(self):
        """Hash all options relevant to preview so stale previews cannot be confirmed."""
        raw = json.dumps(dict(self.config_entry.options), ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def _exchange_readings_before(self, meter, stamp):
        """Resolve cutoff readings off-loop before constructing the preview."""
        from .meter_readings import historical_reading
        result = {}
        for direction in ("consumption", "feed_in"):
            if meter.get(f"{direction}_entity") and getattr(self, "_exchange_new_config", {}).get(f"old_{direction}_end_reading") is None:
                reading = await historical_reading(self.hass, meter, direction, stamp, allow_unchanged=True)
                if reading is not None:
                    result[direction] = reading
        return result

    def _build_meter_exchange_preview(self, old_meter, new_meter, stamp):
        """Build a read-only exchange preview with manual, stored or historical readings."""
        def end_reading(direction):
            manual_key = "old_consumption_end_reading" if direction == "consumption" else "old_feed_in_end_reading"
            if getattr(self, "_exchange_new_config", {}).get(manual_key) is not None:
                value = Decimal(str(self._exchange_new_config[manual_key]))
                historical = getattr(self, "_exchange_historical_readings", {}).get(direction)
                if historical and value == historical[0]:
                    return value, historical[1]
                return value, self._labels("manuell", "manual")
            historical = getattr(self, "_exchange_historical_readings", {}).get(direction)
            if historical is not None:
                return historical
            raise ValueError(self._labels("Kein gültiger Zählerstand vor dem Tauschzeitpunkt vorhanden.", "No valid meter reading before the exchange timestamp is available."))
        readings = {}
        for direction in ("consumption", "feed_in"):
            if not old_meter.get(f"{direction}_entity"):
                continue
            value, source = end_reading(direction)
            readings[direction] = {"value": str(value), "source": source}
        # Capture the eight live calendar-period values and current accounting
        # outputs. They are read-only and become part of the preview fingerprint.
        from .naming import meter_entity_object_ids
        object_ids = meter_entity_object_ids(old_meter.get("name", "Stromzähler"))
        period_values = {}
        for key in ("consumption_today", "consumption_week", "consumption_month", "consumption_year",
                    "feed_in_today", "feed_in_week", "feed_in_month", "feed_in_year"):
            if not old_meter.get("feed_in_entity" if key.startswith("feed_in_") else "consumption_entity"):
                continue
            entity_id = f"sensor.{object_ids[key]}"
            state = self.hass.states.get(entity_id)
            period_values[key] = state.state if state and state.state not in ("unknown", "unavailable") else None
        balance_values = {}
        for direction, role in (("consumption", "consumption_balance"), ("feed_in", "feed_in_balance")):
            if not old_meter.get(f"{direction}_entity"):
                continue
            entity_id = f"sensor.{object_ids[role]}"
            state = self.hass.states.get(entity_id)
            balance_values[direction] = {
                "state": state.state if state and state.state not in ("unknown", "unavailable") else None,
                "attributes": dict(state.attributes) if state else {},
            }
        # At the instant of replacement the new segment contributes zero.
        # Use the same tariff/ledger engine as the card and saved settlement.
        from .pricing import billing_window
        from .settlement_report import live_settlement_line
        contracts = {str(c.get("id")): c for c in self.config_entry.options.get("contracts", [])}
        ledger = getattr(self, "_exchange_ledger", {})
        financial_projection = {}
        for direction, reading in readings.items():
            contract_id = old_meter.get(f"{direction}_contract_id") or old_meter.get("contract_id")
            contract = contracts.get(str(contract_id), {})
            eligible = [m for m in self.config_entry.options.get("meters", []) if _active_meter(m)
                        and m.get(f"{direction}_entity") and (m.get(f"{direction}_contract_id") or m.get("contract_id")) == contract_id]
            owner = not eligible or str(eligible[0].get("id")) == str(old_meter.get("id"))
            periods = {str(item["id"]): item for source in (ledger, self.config_entry.options)
                       for item in source.get("physical_meter_periods", []) if item.get("id")}
            data = {**contract, **old_meter, "name": old_meter.get("name"),
                    "vm_direction_contracts": {direction: contract},
                    "vm_physical_meter_periods": list(periods.values()),
                    "vm_advance_owners": {direction: owner}, "vm_base_charge_owner": owner,
                    **{key: [item for item in ledger.get(key, []) if str(item.get("meter_id")) == str(old_meter.get("id"))
                              and (key != "bookings" or item.get("status") == "assigned")
                              and (key != "monthly_advances" or not item.get("superseded"))
                              and (key == "advance_rates" or not item.get("contract_id") or str(item.get("contract_id")) == str(contract_id))]
                       for key in ("bookings", "monthly_advances", "advance_rates")}}
            data["billing_period_start"] = old_meter.get(f"{direction}_baseline_period_start") or contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")
            if contract and not old_meter.get(f"{direction}_baseline_period_start"):
                data.pop("billing_period_end", None)
                data.pop("billing_end", None)
            try:
                start, end = billing_window(data, direction, stamp.date())
                if not contract or start is None or not ledger:
                    raise ValueError("Missing accounting inputs")
                line = live_settlement_line(data, str(old_meter.get("id")), direction, reading["value"], start, end)
                financial_projection[direction] = {"status": "calculated", "energy_kwh": line["energy_kwh"],
                    "energy_amount": line["energy_amount"], "projected_balance": line["balance"],
                    **{key: line[key] for key in ("base_amount", "advances", "payments", "credits", "charges", "corrections")}}
            except (TypeError, ValueError, ArithmeticError, KeyError):
                financial_projection[direction] = {"status": "calculation_unavailable"}
        return {"old": dict(old_meter), "new": dict(new_meter), "new_config": dict(getattr(self, "_exchange_new_config", {})), "stamp": stamp.isoformat(),
                "readings": readings, "period_values": period_values, "balance_values": balance_values,
                "financial_projection": financial_projection}

    async def async_step_meter_exchange_preview(self, user_input=None):
        """Show the complete exchange preview without editable meter fields."""
        if self._meter_exchange_fingerprint() != self._exchange_fingerprint:
            return self.async_abort(reason="exchange_preview_stale")
        if user_input is not None:
            if not user_input.get("confirm_preview"):
                return self.async_abort(reason="exchange_cancelled")
            return await self.async_step_meter_exchange_confirm()
        preview = self._exchange_preview
        old, new = preview["old"], preview["new"]
        def number(value, digits):
            if value is None or value in ("", "–"):
                return "–"
            try:
                amount = Decimal(str(value))
                if not amount.is_finite():
                    return "–"
                text = f"{amount:,.{digits}f}"
                return self._labels(text.translate(str.maketrans({",": ".", ".": ","})), text)
            except (ValueError, ArithmeticError, TypeError):
                return "–"
        contracts = {str(c.get("id")): c for c in self.config_entry.options.get("contracts", [])}
        names = []
        for direction in preview["readings"]:
            contract = contracts.get(str(old.get(f"{direction}_contract_id") or old.get("contract_id")))
            if contract:
                name = str(contract.get("name") or contract.get("contract_number") or self._labels("Unbenannter Vertrag", "Unnamed contract"))
                if name not in names:
                    names.append(name)
        contract_names = " / ".join(names) or "–"
        lines = [
            f'{self._labels("Alter Zähler", "Old meter")}: {old.get("name")} ({old.get("meter_number")})',
            f'{self._labels("Neuer Zähler", "New meter")}: {new.get("name")} ({new.get("meter_number")})',
            f'{self._labels("Zeitpunkt", "Timestamp")}: {preview["stamp"][:16].replace("T", " ")}', 
            f'{self._labels("Vertrag", "Contract")}: {contract_names}',
            f'{self._labels("Verbrauchs-Entität", "Consumption entity")}: {old.get("consumption_entity")}',
            f'{self._labels("Einspeisungs-Entität", "Feed-in entity")}: {old.get("feed_in_entity") or "–"}',
        ]
        for direction, result in preview["readings"].items():
            lines.append(f'{self._labels("Endstand Verbrauch", "Consumption final reading") if direction == "consumption" else self._labels("Endstand Einspeisung", "Feed-in final reading")}: {number(result["value"], 3)} kWh ({result["source"]})')
        lines.append(self._labels("Aktuelle Zeitraumwerte:", "Current period values:"))
        period_labels = {"consumption_today":"Tagesverbrauch", "consumption_week":"Wochenverbrauch", "consumption_month":"Monatsverbrauch", "consumption_year":"Jahresverbrauch", "feed_in_today":"Tageseinspeisung", "feed_in_week":"Wocheneinspeisung", "feed_in_month":"Monatseinspeisung", "feed_in_year":"Jahreseinspeisung"}
        for key, value in preview["period_values"].items():
            lines.append(f'{self._labels(period_labels[key], key.replace("_", " "))}: {number(value, 3)} kWh')
        lines.append(self._labels("Aktuelle Kontostände:", "Current account balances:"))
        for direction, item in preview["balance_values"].items():
            attrs = item.get("attributes", {})
            title = self._labels("Verbrauch", "Consumption") if direction == "consumption" else self._labels("Einspeisung", "Feed-in")
            lines.append(f'{title}: {number(item.get("state"), 2)} € | {self._labels("Energiekosten/-erlöse", "Energy costs/revenue")}: {number(attrs.get("vm_energy_amount"), 2)} € | {self._labels("Grundpreis", "Base price")}: {number(attrs.get("vm_base_amount"), 2)} € | {self._labels("Abschläge", "Advances")}: {number(attrs.get("vm_advances"), 2)} € | {self._labels("Zahlungen", "Payments")}: {number(attrs.get("vm_additional_payments"), 2)} € | {self._labels("Gutschriften", "Credits")}: {number(attrs.get("vm_credits"), 2)} €')
            lines.append(f'{self._labels("Zusatzkosten", "Additional charges")}: {number(attrs.get("vm_extra_charges"), 2)} € | {self._labels("Korrekturen", "Corrections")}: {number(attrs.get("vm_corrections"), 2)} €')
        lines.append(self._labels("Voraussichtliche Berechnung nach Zählertausch:", "Projected calculation after exchange:"))
        for direction, item in preview["financial_projection"].items():
            title = self._labels("Verbrauch", "Consumption") if direction == "consumption" else self._labels("Einspeisung", "Feed-in")
            if item.get("status") == "calculated":
                lines.append(f'{title}: {number(item["energy_kwh"], 3)} kWh | {self._labels("Energiekosten/-erlöse", "Energy costs/revenue")}: {number(item["energy_amount"], 2)} € | {self._labels("Voraussichtlicher Kontostand", "Projected account balance")}: {number(item.get("projected_balance"), 2)} €')
                lines.append(" | ".join(f"{self._labels(de, en)}: {number(item.get(key), 2)} €" for key, de, en in (
                    ("base_amount", "Grundpreis", "Base price"), ("advances", "Abschläge", "Advances"),
                    ("payments", "Zahlungen", "Payments"), ("credits", "Gutschriften", "Credits"),
                    ("charges", "Zusatzkosten", "Additional charges"), ("corrections", "Korrekturen", "Corrections"))))
            else:
                lines.append(f'{title}: {self._labels("Die Vorschau kann mit den vorhandenen Abrechnungsdaten nicht berechnet werden.", "The preview cannot be calculated from the available billing data.")}')
        lines.append("")
        lines.append(self._labels("Der logische Zähler, Vertrag, Abrechnungsbereich und die HA-Entitäten bleiben erhalten. Die neue physische Zählernummer ersetzt die alte.", "The logical meter, contract, billing area and HA entities remain unchanged. The new physical meter number replaces the old one."))
        return self.async_show_form(step_id="meter_exchange_preview", data_schema=vol.Schema({
            vol.Required("confirm_preview", default=False): bool
        }), description_placeholders={"preview": "\n".join(lines)})

    async def async_step_meter_exchange_preview_confirm(self, user_input=None):
        """Compatibility alias for translated flow step naming."""
        return await self.async_step_meter_exchange_confirm(user_input)

    async def async_step_meter_exchange_confirm(self, user_input=None):
        """Commit only after explicit confirmation and a fresh fingerprint check."""
        if user_input is None:
            return self.async_show_form(step_id="meter_exchange_confirm", data_schema=vol.Schema({
                vol.Required("confirm_exchange", default=False): bool
            }))
        if user_input.get("confirm_exchange") is not True:
            return self.async_abort(reason="exchange_cancelled")
        from .exchange_recovery import exchange_lock
        self._exchange_commit_id = None
        async with exchange_lock(self.hass, self.config_entry.entry_id):
            result = await self._async_commit_meter_exchange()
        if result.get("reason") == "exchange_commit_failed" and self._exchange_commit_id:
            # Never keep collecting against an unresolved physical assignment.
            # Reload outside the exchange lock: setup takes the same lock.
            try:
                if await self.hass.config_entries.async_reload(self.config_entry.entry_id):
                    from .database import exchange_intents
                    intents = await self.hass.async_add_executor_job(exchange_intents, self.hass, self.config_entry.entry_id)
                    if (any(row["id"] == self._exchange_commit_id and row["status"] == "projected" for row in intents)
                            and any(change.get("exchange_id") == self._exchange_commit_id for meter in self.config_entry.options.get("meters", []) for change in meter.get("meter_changes", []))):
                        return await self.async_step_meter_exchange_success()
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: automatische Wiederaufnahme des Zählertauschs fehlgeschlagen")
        return result

    async def _async_commit_meter_exchange(self):
        """Validate and commit the confirmed physical swap under the entry lock."""
        if self._meter_exchange_fingerprint() != self._exchange_fingerprint:
            return self.async_abort(reason="exchange_preview_stale")
        from datetime import date
        current_old = next((m for m in self.config_entry.options.get("meters", []) if str(m.get("id")) == self._exchange_context["old_id"]), None)
        current_new = next((m for m in self.config_entry.options.get("meters", []) if str(m.get("id")) == self._exchange_context["new_id"]), None)
        current_stamp = dt_util.parse_datetime(self._exchange_context["exchange_datetime"])
        if current_old is None or current_new is None or current_stamp is None:
            return self.async_abort(reason="exchange_preview_stale")
        try:
            from .database import load_data
            self._exchange_ledger = await self.hass.async_add_executor_job(load_data, self.hass)
            if self._meter_exchange_fingerprint() != self._exchange_fingerprint:
                return self.async_abort(reason="exchange_preview_stale")
            current_preview = self._build_meter_exchange_preview(current_old, current_new, current_stamp)
        except (ValueError, InvalidOperation, OSError, SQLiteError):
            return self.async_abort(reason="exchange_preview_stale")
        # Live consumption/period displays are a preview only; a sensor update
        # between screens must not invalidate the confirmed physical readings.
        frozen_keys = ("old", "new", "new_config", "stamp", "readings", "financial_projection")
        if any(current_preview[key] != self._exchange_preview[key] for key in frozen_keys):
            return self.async_abort(reason="exchange_preview_stale")
        context = self._exchange_context
        meters = [dict(item) for item in self.config_entry.options.get("meters", [])]
        old = next((m for m in meters if str(m.get("id")) == context["old_id"] and m.get("meter_status", "aktiv") == "aktiv"), None)
        new = next((m for m in meters if str(m.get("id")) == context["new_id"] and (m.get("meter_status") == "tausch_vorbereitet" or m.get("exchange_prepared"))), None)
        if old is None or new is None:
            return self.async_abort(reason="exchange_preview_stale")
        preview = self._exchange_preview
        stamp = dt_util.parse_datetime(context["exchange_datetime"])
        if stamp is None:
            return self.async_abort(reason="exchange_invalid_datetime")
        exchange_date = stamp.date().isoformat()
        # Keep the old logical meter ID and all linked bookings/advances. Only its physical identity changes.
        old_snapshot = dict(old)
        old_number = old.get("meter_number", "")
        old_raw_number = old.pop("reader_raw_meter_number", None)
        old.pop("reader_profile_id", None)
        old_name = old.get("name", "")
        old_installed_at = str(old.get("installed_at") or old.get("created_at") or "unknown")
        # Retain known reset metadata in the same recoverable logical meter.
        from .measurement_validation import capture_reset_evidence
        states = getattr(self.hass, "states", None)
        candidates = states.async_all("sensor") if hasattr(states, "async_all") else (states.values() if isinstance(states, Mapping) else [])
        evidence = capture_reset_evidence(old, candidates)
        if evidence:
            old["period_reset_evidence"] = evidence
        old["meter_number"] = new.get("meter_number", "")
        # A provisional physical identity stays explicit until corrected; never invent a different number.
        old["name"] = old_name or new.get("name", "")
        commissioned = dict(getattr(self, "_exchange_new_config", {}))
        if "consumption" in set(new.get("measurement_directions") or []):
            old["consumption_entity"] = commissioned["new_consumption_entity"]
            # Keep the logical billing-period baseline unchanged. The new
            # physical segment start is archived separately below.
            old["consumption_power_entity"] = commissioned.get("new_consumption_power_entity")
        else:
            for key in ("consumption_entity", "consumption_power_entity", "previous_consumption_reading"):
                old.pop(key, None)
        if "feed_in" in set(new.get("measurement_directions") or []):
            old["feed_in_entity"] = commissioned["new_feed_in_entity"]
            # Preserve the billing baseline; physical start readings belong
            # to the append-only physical meter segment history.
            old["feed_in_power_entity"] = commissioned.get("new_feed_in_power_entity")
            # Keep the existing logical meter orientation, including an explicit empty selection.
        else:
            for key in ("feed_in_entity", "feed_in_power_entity", "previous_feed_in_reading"):
                old.pop(key, None)
        old["measurement_directions"] = list(new.get("measurement_directions") or [])
        old["meter_status"] = "aktiv"
        old["exchange_prepared"] = False
        old["installed_at"] = context["exchange_datetime"]
        change = {"id": str(uuid.uuid4()), "exchange_id": str(uuid.uuid4()),
                  "date": exchange_date, "timestamp": context["exchange_datetime"],
                  "old_meter_number": old_number, "new_meter_number": old["meter_number"]}
        if "consumption" in preview["readings"]:
            change["consumption_reading"] = float(Decimal(preview["readings"]["consumption"]["value"]))
            change["new_consumption_start_reading"] = commissioned["new_previous_consumption_reading"]
        if "feed_in" in preview["readings"]:
            change["feed_in_reading"] = float(Decimal(preview["readings"]["feed_in"]["value"]))
            change["new_feed_in_start_reading"] = commissioned["new_previous_feed_in_reading"]
        changes = list(old.get("meter_changes", []))
        if any(str(item.get("timestamp") or "") >= context["exchange_datetime"] or (not item.get("timestamp") and str(item.get("date", ""))[:10] == exchange_date) for item in changes):
            return self.async_abort(reason="exchange_date_conflict")
        changes.append(change)
        changes.sort(key=lambda item: (str(item.get("timestamp") or item.get("date", "")), str(item.get("id", ""))))
        old["meter_changes"] = changes
        # Stage both physical segments in the same OptionsFlow result as the
        # active logical-meter update. The setup listener projects this committed
        # history into SQLite; logical meter references remain stable.
        records = []
        existing_periods = [dict(item) for item in self.config_entry.options.get("physical_meter_periods", []) if isinstance(item, dict)]
        for direction, start_key, end_key in (("consumption", "previous_consumption_reading", "consumption_reading"), ("feed_in", "previous_feed_in_reading", "feed_in_reading")):
            if direction not in preview["readings"]:
                continue
            end_value = preview["readings"][direction]["value"]
            active_segment = next((item for item in reversed(existing_periods)
                if str(item.get("meter_id")) == str(context["old_id"])
                and item.get("direction") == direction and item.get("segment_status") == "aktiv"), None)
            physical_start = active_segment.get("start_reading") if active_segment else old.get(start_key, 0)
            records.append({**(active_segment or {}), "id": active_segment["id"] if active_segment else str(uuid.uuid4()), "meter_id": context["old_id"], "direction": direction,
                "physical_meter_number": old_number, "installed_at": old_installed_at,
                **({"reader_raw_meter_number": old_raw_number} if old_raw_number else {}),
                "start_reading": str(physical_start), "end_reading": end_value, "meter_snapshot": old_snapshot,
                "removed_at": context["exchange_datetime"], "segment_status": "getauscht", "exchange_id": change["id"]})
            records.append({"id": str(uuid.uuid4()), "meter_id": context["old_id"], "direction": direction,
                "physical_meter_number": old.get("meter_number", ""), "installed_at": context["exchange_datetime"],
                "start_reading": str(commissioned.get("new_previous_consumption_reading" if direction == "consumption" else "new_previous_feed_in_reading", 0)), "segment_status": "aktiv", "exchange_id": change["id"],
                "source_candidate_id": context["new_id"], "physical_meter_name": new.get("name", "")})
        # The candidate is consumed into the active logical meter. Its physical
        # identity remains traceable in the SQLite segment history, so retaining
        # a second options meter would create an unwanted duplicate logical meter.
        updated = [old if str(item.get("id")) == context["old_id"] else item for item in meters if str(item.get("id")) != context["new_id"]]
        # Keep the exchange records in the same config-entry options update as
        # the active-meter change. The setup listener projects this committed
        # history to SQLite, avoiding a DB-first orphan if the options flow is
        # cancelled or fails before committing.
        physical_periods = [dict(item) for item in self.config_entry.options.get("physical_meter_periods", [])]
        replacements = {str(record["id"]): record for record in records}
        physical_periods = [record for record in physical_periods if str(record.get("id")) not in replacements]
        physical_periods.extend(records)
        # Write-ahead intent before mutating HA configuration. The same intent
        # is replayed at startup if either HA or SQLite was interrupted.
        from .database import prepare_exchange_intent, finish_exchange_intent, discard_unapplied_exchange_intent
        from .exchange_recovery import snapshot_entries
        before = dict(self.config_entry.options)
        after = {**before, "meters": updated, "physical_meter_periods": physical_periods}
        self._exchange_commit_id = change["exchange_id"]
        try:
            await self.hass.async_add_executor_job(prepare_exchange_intent, self.hass, self.config_entry.entry_id, change["exchange_id"], before, after)
            if dict(self.config_entry.options) != before:
                # No HA mutation has occurred in this flow. Discard only its
                # uncommitted intent; never cancel a partially applied exchange.
                await self.hass.async_add_executor_job(discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, change["exchange_id"])
                return self.async_abort(reason="exchange_preview_stale")
            self.hass.config_entries.async_update_entry(self.config_entry, options=after)
            await self.hass.async_add_executor_job(finish_exchange_intent, self.hass, self.config_entry.entry_id, change["exchange_id"], snapshot_entries(self.hass))
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Zählertausch nicht bestätigt abgeschlossen")
            return self.async_abort(reason="exchange_commit_failed")
        return await self.async_step_meter_exchange_success()

    async def async_step_meter_exchange_success(self, user_input=None):
        """Acknowledge only a verified SQLite projection of the exchange."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="meter_exchange_success", data_schema=vol.Schema({}))

    def _meter_select_schema(self, meters, action="new", include_action=True):
        """Build either the action selector or the follow-up meter selector."""
        fields = {}
        if include_action:
            actions = [
                {"value": "new", "label": self._labels("Neuen Stromzähler anlegen", "Create electricity meter")},
                {"value": "edit", "label": self._labels("Stromzähler bearbeiten", "Edit electricity meter")},
                {"value": "delete", "label": self._labels("Stromzähler löschen", "Delete electricity meter")},
            ]
            fields[vol.Required("action", default="new")] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=actions, mode=selector.SelectSelectorMode.DROPDOWN)
            )
        elif meters:
            options = [{"value": str(meter["id"]), "label": (f"{meter.get('name', '')} – {meter.get('meter_number', '')} ({self._labels('vorbereitet', 'prepared')})" if not _active_meter(meter) else meter.get("name", self._labels("Stromzähler", "Electricity meter")))} for meter in sorted(meters, key=_direction_order)]
            fields[vol.Required("selected", default=options[0]["value"])] = _select(options)
        return vol.Schema(fields)

    async def async_step_meter_edit(self, user_input=None):
        """Create or edit one meter with translated, entity-based selectors."""
        meters = list(self.config_entry.options.get("meters", []))
        contracts = list(self.config_entry.options.get("contracts", []))
        old = getattr(self, "_meter_edit_data", {})
        meter_id = getattr(self, "_meter_edit_id", str(uuid.uuid4()))
        if old.get("id") and not _active_meter(old):
            return self.async_abort(reason="meter_not_found")
        if old.get("id") and next((m for m in meters if str(m.get("id")) == str(old["id"])), None) != old:
            return self.async_abort(reason="exchange_preview_stale")
        from .reading_corrections import active_exchange_opening, billing_anchor_on_active_segment, baseline_editor_default
        try:
            physical = {d: active_exchange_opening(self.config_entry.options, old, d)
                        for d in ("consumption", "feed_in")} if old.get("id") else {}
        except (ValueError, KeyError, TypeError):
            return self.async_abort(reason="exchange_preview_stale")
        if user_input is not None:
            name = str(user_input.get("name", "")).strip()
            number = str(user_input.get("meter_number", "")).strip()
            consumption_entity = user_input.get("consumption_entity")
            contract_id = user_input.get("contract_id")
            errors = {}
            if not name:
                errors["name"] = "required"
            if not number:
                errors["meter_number"] = "required"
            combined = "deferred_direction_contracts" in old
            effective = {**old, **user_input}
            feed_only = not combined and (set(old.get("measurement_directions") or []) == {"feed_in"} or bool(old.get("feed_in_entity") and not old.get("consumption_entity")))
            if combined:
                # After a physical exchange the previously valid configuration
                # may have optional power sources. Unrelated edits remain allowed;
                # adding/removing a source must satisfy the combined-meter rule.
                if any(effective.get(f"{d}{suffix}") != old.get(f"{d}{suffix}")
                       for d in ("consumption", "feed_in") for suffix in ("_entity", "_power_entity")):
                    errors.update(_combined_meter_errors(effective))
                for direction in ("consumption", "feed_in"):
                    source = f"{direction}_entity"
                    if old.get(source) and not effective.get(source):
                        # Ordinary editing must not discard an active billing area.
                        errors[source] = "required"
                    if not old.get(source) and effective.get(source):
                        key = f"{direction}_contract_id"
                        allowed = {str(c["id"]) for c in self._setup_contracts_for_direction(contracts, direction)}
                        selected = user_input.get(key, old["deferred_direction_contracts"].get(direction))
                        if selected not in allowed:
                            errors[key] = "select_existing_contract"
            else:
                if not consumption_entity and not feed_only:
                    errors["consumption_entity"] = "required"
                if feed_only and not user_input.get("feed_in_entity", old.get("feed_in_entity")):
                    errors["feed_in_entity"] = "required"
            reset_pending = old.get("contract_reset_pending", [])
            if reset_pending:
                for direction in reset_pending:
                    key = f"{direction}_contract_id"
                    allowed = {str(c["id"]) for c in self._setup_contracts_for_direction(contracts, direction)}
                    selected = user_input.get(key, "")
                    if selected and str(selected) not in allowed:
                        errors[key] = "invalid_contract"
            else:
                if contracts and not contract_id:
                    errors["contract_id"] = "required"
                if contract_id and not any(c.get("id") == contract_id for c in contracts):
                    errors["contract_id"] = "invalid_contract"
            normalized_readings = {}
            for field in ("previous_consumption_reading", "previous_feed_in_reading"):
                if field == "previous_consumption_reading" and (feed_only or (combined and not effective.get("consumption_entity"))):
                    continue
                # Feed-in baseline is only relevant when a feed-in counter exists.
                if field == "previous_feed_in_reading" and not (user_input.get("feed_in_entity", old.get("feed_in_entity"))):
                    continue
                direction = "consumption" if field == "previous_consumption_reading" else "feed_in"
                if physical.get(direction):
                    # No archived billing anchor can be submitted by the active editor.
                    opening_key = f"active_{direction}_start_reading"
                    try:
                        normalized_readings[opening_key] = _parse_localized_meter_reading(user_input.get(opening_key, physical[direction][1]["start_reading"]))
                    except (InvalidOperation, ValueError, TypeError):
                        errors[opening_key] = "invalid_reading"
                    if not billing_anchor_on_active_segment(self.config_entry.options, old, direction):
                        continue
                try:
                    raw = user_input.get(field, old.get(field, 0))
                    normalized_readings[field] = _parse_localized_meter_reading(raw) if raw not in (None, "") else 0
                except (InvalidOperation, ValueError, TypeError):
                    errors[field] = "invalid_reading"
            proposed = [user_input.get(f"{direction}_entity", old.get(f"{direction}_entity")) for direction in ("consumption", "feed_in")]
            proposed = [value for value in proposed if value]
            used = {m.get(key) for m in meters if str(m.get("id")) != str(meter_id)
                    and m.get("meter_status", "aktiv") == "aktiv" and not m.get("exchange_prepared")
                    for key in ("consumption_entity", "feed_in_entity", "consumption_power_entity", "feed_in_power_entity") if m.get(key)}
            if len(set(proposed)) != len(proposed) or any(user_input.get(key, old.get(key)) in used for key in ("consumption_entity", "feed_in_entity", "consumption_power_entity", "feed_in_power_entity")):
                errors["base"] = "duplicate_meter_entity"
            errors.update(self._meter_unit_errors({**old, **user_input}))
            errors.update({key: "meter_entity_not_found" for key in self._unknown_meter_entities({**old, **user_input})})
            if errors:
                return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(contracts, {**old, **user_input}), errors=errors)
            item = {**old, **user_input, **normalized_readings, "id": meter_id, "name": name, "meter_number": number}
            for direction, pair in physical.items():
                if pair and not billing_anchor_on_active_segment(self.config_entry.options, old, direction):
                    key = f"previous_{direction}_reading"
                    if key in old:
                        item[key] = old[key]
                    else:
                        item.pop(key, None)
            if reset_pending:
                item.pop("contract_id", None)
                for direction in reset_pending:
                    key = f"{direction}_contract_id"
                    selected = user_input.get(key, "")
                    if selected:
                        item[key] = selected
                    else:
                        item.pop(key, None)
                # Keep the marker so an unassigned direction is never silently billed via the other direction.
            if combined:
                pending = dict(old["deferred_direction_contracts"])
                item["measurement_directions"] = [d for d in ("consumption", "feed_in") if effective.get(f"{d}_entity")]
                for direction in ("consumption", "feed_in"):
                    key = f"{direction}_contract_id"
                    if direction not in item["measurement_directions"]:
                        item.pop(key, None)
                        item.pop(f"previous_{direction}_reading", None)
                        item.pop(f"{direction}_power_entity", None)
                    elif not old.get(f"{direction}_entity"):
                        item[key] = user_input.get(key, pending.get(direction))
                        pending.pop(direction, None)
                        # Earlier physical exchanges did not involve this direction.
                        # Record the exact confirmed IDs, without altering history.
                        exclusions = dict(item.get("precommissioning_exchange_ids", {}))
                        ids = [row["exchange_id"] for row in old.get("meter_changes", [])
                               if row.get("exchange_id") and row.get("timestamp")
                               and row.get(f"{direction}_reading") is None
                               and row.get(f"new_{direction}_start_reading") is None]
                        if ids:
                            exclusions[direction] = ids
                            item["precommissioning_exchange_ids"] = exclusions
                item["deferred_direction_contracts"] = pending
            self._record_reader_identity(item, old)
            # A prepared exchange meter is stored but deliberately not exposed as a live logical meter.
            # The explicit flags distinguish an intentionally entered zero end reading from no manual value.
            # Editing an active meter must never change its lifecycle into a prepared exchange meter.
            item["exchange_prepared"] = False
            item["meter_status"] = "aktiv"
            for field in ("exchange_end_consumption", "exchange_end_feed_in", "exchange_end_consumption_manual", "exchange_end_feed_in_manual"):
                item.pop(field, None)
            # Manual baseline input is marked separately; routine-origin values become corrections.
            from homeassistant.util import dt as dt_util
            for direction, reading_key in (("consumption", "previous_consumption_reading"), ("feed_in", "previous_feed_in_reading")):
                if reading_key not in normalized_readings:
                    continue
                if combined and not old.get(f"{direction}_entity"):
                    raw = user_input.get(reading_key)
                    item[f"{direction}_baseline_source"] = "manual" if raw not in (None, "") else "automatic"
                    if raw not in (None, ""):
                        item[f"{direction}_baseline_updated_at"] = dt_util.now().date().isoformat()
                    continue
                from .reading_corrections import apply_billing_baseline
                apply_billing_baseline(self.config_entry.options, item, direction, normalized_readings[reading_key],
                                       dt_util.now().isoformat(), original=old)
                if baseline_editor_default(old, direction) == "" and user_input.get(reading_key) not in (None, ""):
                    item[f"{direction}_baseline_source"] = "manual"
                    item[f"{direction}_baseline_updated_at"] = dt_util.now().date().isoformat()
            # Optional selectors are authoritative when explicitly cleared;
            # no separate "use ..." switches are needed.
            item = _apply_optional_entities(item, old, user_input)
            # After an exchange a historical direction cannot be detached by
            # clearing an optional selector in the ordinary active editor.
            for direction, pair in physical.items():
                if pair and not item.get(f"{direction}_entity"):
                    return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(contracts, old), errors={"base": "reading_correction_invalid"})
            item = {
                key: value
                for key, value in item.items()
                if value not in (None, "")
                or key in ("previous_consumption_reading", "previous_feed_in_reading")
            }
            if item.get("feed_in_entity"):
                # A feed-in meter may use any combination of compass directions,
                # or no explicit direction. New meters default to south; an
                # explicitly empty selection remains empty and is preserved.
                raw_directions = user_input.get("feed_in_directions", None)
                if raw_directions is None and "feed_in_directions" in old:
                    raw_directions = old.get("feed_in_directions")
                if raw_directions is None and "compass_directions" in old:
                    raw_directions = old.get("compass_directions")
                if raw_directions is None and old.get("feed_in_orientation") in ("north", "east", "south", "west"):
                    raw_directions = [old["feed_in_orientation"]]
                if raw_directions is None:
                    # The first meter form cannot show this field until the
                    # optional feed-in entity has been selected. Ask for the
                    # per-meter directions in a follow-up step, defaulting south.
                    self._meter_pending_item = item
                    return await self.async_step_meter_feed_in_directions()
                if isinstance(raw_directions, str):
                    raw_directions = [raw_directions]
                item["feed_in_directions"] = list(dict.fromkeys(
                    direction for direction in (raw_directions or [])
                    if direction in ("north", "east", "south", "west")
                ))
                item.pop("feed_in_orientation", None)
                item.pop("compass_directions", None)
            meters = [meter for meter in meters if meter.get("id") != meter_id] + [item]
            return await self._save_edited_meter(meters, old, item)
        return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(contracts, old))

    async def _save_edited_meter(self, meters, old, item):
        """Share canonical billing anchors and journal edits to completed histories."""
        from copy import deepcopy
        from .measurement_validation import parse_reading
        from .reading_corrections import billing_anchor, _validate_chain, active_exchange_opening, apply_active_opening, billing_anchor_on_active_segment
        from .exchange_recovery import exchange_lock, snapshot_entries
        from .database import prepare_exchange_intent, finish_exchange_intent, discard_unapplied_exchange_intent
        before = deepcopy(dict(self.config_entry.options))
        if old.get("id") and next((m for m in before.get("meters", []) if m.get("id") == old["id"]), None) != old:
            return self.async_abort(reason="exchange_preview_stale")
        periods = deepcopy(before.get("physical_meter_periods", []))
        changes = deepcopy(item.get("meter_changes", []))
        latest = max((change for change in changes if change.get("exchange_id") and change.get("timestamp")),
                     key=lambda change: change["timestamp"], default=None)
        ident = str(uuid.uuid4())
        if changes:
            item["meter_changes"] = changes
        audit_fields = {}
        staged = {**before, "physical_meter_periods": periods}
        try:
            for direction in ("consumption", "feed_in"):
                opening_key = f"active_{direction}_start_reading"
                value = item.pop(opening_key, None)
                # Ignore obsolete inputs from a pre-upgrade open editor.
                item.pop(f"confirm_{direction}_source", None)
                pair = active_exchange_opening(staged, item, direction)
                if not pair:
                    continue
                # The physical editor cannot alter a historical logical anchor.
                if not billing_anchor_on_active_segment(before, old, direction):
                    for key in (f"previous_{direction}_reading", f"{direction}_baseline_source",
                                f"{direction}_baseline_updated_at", f"{direction}_baseline_history"):
                        if key in old:
                            item[key] = deepcopy(old[key])
                        else:
                            item.pop(key, None)
                if value is not None:
                    audit = apply_active_opening(staged, item, direction, value, ident)
                    if audit:
                        audit_fields[opening_key] = audit
                if item.get(f"{direction}_entity") != old.get(f"{direction}_entity"):
                    audit_fields[f"{direction}_source"] = {"before": old.get(f"{direction}_entity"), "after": item.get(f"{direction}_entity")}
        except (ValueError, KeyError, TypeError, ArithmeticError):
            return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(before.get("contracts", []), old), errors={"base": "reading_correction_invalid"})
        changed_number = item.get("meter_number") != old.get("meter_number")
        if changed_number:
            if latest and latest.get("new_meter_number") == old.get("meter_number"):
                latest["new_meter_number"] = item["meter_number"]
            if changes:
                item["meter_changes"] = changes
            for record in periods:
                if (str(record.get("meter_id")) == str(item.get("id"))
                        and record.get("segment_status") == "aktiv" and not record.get("removed_at")
                        and record.get("physical_meter_number") == old.get("meter_number")):
                    record["physical_meter_number"] = item["meter_number"]
        for direction in ("consumption", "feed_in"):
            key = f"previous_{direction}_reading"
            previous, value = parse_reading(old.get(key)), parse_reading(item.get(key))
            if previous is not None and value is not None and (previous != value or old.get(f"{direction}_baseline_source") != item.get(f"{direction}_baseline_source")):
                audit_fields[f"{direction}_billing_start"] = {"before": str(previous), "after": str(value),
                                                               "anchor": billing_anchor(before, item, direction)}
        if not latest or (not audit_fields and not changed_number):
            ordered = [item if m.get("id") == item["id"] else m for m in before.get("meters", [])]
            if not any(m.get("id") == item["id"] for m in ordered):
                ordered.append(item)
            return await self._save(meters=ordered, **({"physical_meter_periods": periods} if changed_number else {}))
        # Changes after a completed exchange need the same durable commit as
        # the historical correction form; ordinary pre-exchange editing stays unchanged.
        now = dt_util.now()
        if changed_number:
            audit_fields["active_meter_number"] = {"before": str(old.get("meter_number", "")), "after": str(item.get("meter_number", ""))}
        item["reading_corrections"] = [*old.get("reading_corrections", []),
            {"id": ident, "exchange_id": latest["exchange_id"], "at": now.isoformat(),
             "reason": "active_meter_edit", "fields": audit_fields}]
        # Preserve the original ordering of logical meters and therefore the
        # designated contract owner when editing a physical meter.
        after = {**before, "meters": [item if m.get("id") == item["id"] else m for m in before["meters"]],
                 "physical_meter_periods": periods}
        attempted = False
        try:
            async with exchange_lock(self.hass, self.config_entry.entry_id):
                if before != dict(self.config_entry.options):
                    return self.async_abort(reason="exchange_preview_stale")
                observed = await self._correction_observations(before, item["id"])
                for direction in ("consumption", "feed_in"):
                    if any(k in audit_fields for k in (f"{direction}_billing_start", f"active_{direction}_start_reading")):
                        _validate_chain(after, item, direction, observed.get(direction))
                from .reading_corrections import validate_runtime_correction
                await self.hass.async_add_executor_job(validate_runtime_correction, self.hass, after, item["id"], now)
                if before != dict(self.config_entry.options):
                    return self.async_abort(reason="exchange_preview_stale")
                attempted = True
                await self.hass.async_add_executor_job(prepare_exchange_intent, self.hass, self.config_entry.entry_id, ident, before, after)
                if before != dict(self.config_entry.options):
                    await self.hass.async_add_executor_job(discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, ident)
                    return self.async_abort(reason="exchange_preview_stale")
                self.hass.config_entries.async_update_entry(self.config_entry, options=after)
                await self.hass.async_add_executor_job(finish_exchange_intent, self.hass, self.config_entry.entry_id, ident, snapshot_entries(self.hass))
        except (ValueError, TypeError, KeyError, ArithmeticError):
            if not attempted and dict(self.config_entry.options) == before:
                return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(before.get("contracts", []), old), errors={"base": "reading_correction_invalid"})
            _LOGGER.exception("VerbrauchsMonitor: active meter correction not verified complete")
            return self.async_abort(reason="exchange_commit_failed")
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: active meter correction not verified complete")
            return self.async_abort(reason="exchange_commit_failed")
        self._exchange_correction_return = "meters"
        return await self.async_step_reading_correction_success()

    async def async_step_meter_feed_in_directions(self, user_input=None):
        """Choose zero or more compass directions for this feed-in meter."""
        if user_input is not None:
            raw = user_input.get("feed_in_directions", [])
            if isinstance(raw, str):
                raw = [raw]
            item = dict(self._meter_pending_item)
            item["feed_in_directions"] = list(dict.fromkeys(
                direction for direction in (raw or [])
                if direction in ("north", "east", "south", "west")
            ))
            item.pop("feed_in_orientation", None)
            item.pop("compass_directions", None)
            meters = list(self.config_entry.options.get("meters", []))
            meter_id = str(item.get("id"))
            old = next((meter for meter in meters if str(meter.get("id")) == meter_id), {})
            meters = [meter for meter in meters if str(meter.get("id")) != meter_id] + [item]
            return await self._save_edited_meter(meters, old, item)
        return self.async_show_form(
            step_id="meter_feed_in_directions",
            data_schema=vol.Schema({
                vol.Optional("feed_in_directions", default=["south"]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": "north", "label": self._labels("Norden", "North")},
                            {"value": "east", "label": self._labels("Osten", "East")},
                            {"value": "south", "label": self._labels("Süden", "South")},
                            {"value": "west", "label": self._labels("Westen", "West")},
                        ],
                        mode=selector.SelectSelectorMode.LIST,
                        multiple=True,
                    )
                )
            }),
        )

    def _meter_edit_schema(self, contracts, data=None):
        """Build the input schema for creating or editing a logical meter."""
        data = data or {}
        if data.get("meter_status") == "tausch_vorbereitet" or data.get("exchange_prepared"):
            return vol.Schema({
                vol.Required("name", default=data.get("name", "")): str,
                vol.Required("meter_number", default=data.get("meter_number", "")): str,
            })
        contract_options = [{"value": c["id"], "label": c.get("name", "Vertrag")} for c in sorted(contracts, key=_direction_order)]
        fields = {
            vol.Required("name", default=data.get("name", "")): str,
            vol.Required("meter_number", default=data.get("meter_number", "")): str,
            vol.Required("contract_id", default=data.get("contract_id")): _select(contract_options),
            vol.Required("consumption_entity", default=data.get("consumption_entity")): _entity(),
            vol.Required("previous_consumption_reading", default=str(data.get("previous_consumption_reading", 0)).replace(".", ",")): selector.TextSelector(selector.TextSelectorConfig()),
        }
        if data.get("contract_reset_pending"):
            fields = {key: value for key, value in fields.items() if str(getattr(key, "schema", getattr(key, "name", key))) != "contract_id"}
            for direction in data["contract_reset_pending"]:
                key = f"{direction}_contract_id"
                choices = [{"value": "", "label": self._labels("Kein Vertrag zugeordnet", "No contract assigned")}]
                choices.extend({"value": str(c["id"]), "label": c.get("name", str(c["id"]))} for c in self._setup_contracts_for_direction(contracts, direction))
                fields[vol.Optional(key, default=data.get(key, ""))] = _select(choices)
        combined = "deferred_direction_contracts" in data
        if combined:
            optional_counter = vol.Optional("consumption_entity", **({"default": data["consumption_entity"]} if data.get("consumption_entity") else {}))
            fields = {optional_counter if str(getattr(key, "schema", getattr(key, "name", key))) == "consumption_entity" else key: value
                      for key, value in fields.items()}
            for direction in data["deferred_direction_contracts"]:
                key = f"{direction}_contract_id"
                choices = [{"value": "", "label": self._labels("Kein Vertrag zugeordnet", "No contract assigned")}]
                choices.extend({"value": str(c["id"]), "label": c.get("name", str(c["id"]))} for c in self._setup_contracts_for_direction(contracts, direction))
                selected = data.get(key, data["deferred_direction_contracts"].get(direction))
                fields[vol.Optional(key, default=selected if selected in {c["value"] for c in choices} else "")] = _select(choices)
        elif set(data.get("measurement_directions") or []) == {"feed_in"} or (data.get("feed_in_entity") and not data.get("consumption_entity")):
            fields = {key: value for key, value in fields.items() if str(getattr(key, "schema", getattr(key, "name", key))) not in ("consumption_entity", "previous_consumption_reading")}
        # Do not pass None as an EntitySelector default. Optional selectors are
        # only included with a default when a real entity is currently stored.
        for key in ("consumption_power_entity", "feed_in_entity", "feed_in_power_entity"):
            if data.get(key):
                fields[vol.Optional(key, default=data[key])] = _entity()
            else:
                fields[vol.Optional(key)] = _entity()
        if data.get("feed_in_entity"):
            fields[vol.Optional("previous_feed_in_reading", default=str(data.get("previous_feed_in_reading", 0)).replace(".", ","))] = selector.TextSelector(selector.TextSelectorConfig())
            legacy_directions = data.get("feed_in_directions")
            if legacy_directions is None:
                legacy_directions = data.get("compass_directions")
            if isinstance(legacy_directions, str):
                legacy_directions = [legacy_directions]
            if legacy_directions is None:
                legacy_single = data.get("feed_in_orientation")
                legacy_directions = [legacy_single] if legacy_single in ("north", "east", "south", "west") else ["south"]
            selected_directions = [
                direction for direction in (legacy_directions or [])
                if direction in ("north", "east", "south", "west")
            ]
            orientation_options = [
                {"value": "north", "label": self._labels("Norden", "North")},
                {"value": "east", "label": self._labels("Osten", "East")},
                {"value": "south", "label": self._labels("Süden", "South")},
                {"value": "west", "label": self._labels("Westen", "West")},
            ]
            fields[vol.Optional("feed_in_directions", default=selected_directions)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=orientation_options,
                    mode=selector.SelectSelectorMode.LIST,
                    multiple=True,
                )
            )
        else:
            fields[vol.Optional("previous_feed_in_reading", default="0")] = selector.TextSelector(selector.TextSelectorConfig())
        from .reading_corrections import active_exchange_opening, billing_anchor_on_active_segment, baseline_editor_default
        for direction in ("consumption", "feed_in"):
            pair = active_exchange_opening(self.config_entry.options, data, direction) if data.get("id") else None
            key = f"previous_{direction}_reading"
            # Replace only this direction's logical billing input, at the same position.
            updated = {}
            for marker, validator in fields.items():
                if str(getattr(marker, "schema", getattr(marker, "name", marker))) == key:
                    if not pair or billing_anchor_on_active_segment(self.config_entry.options, data, direction):
                        if combined and direction in data["deferred_direction_contracts"] and not data.get(f"{direction}_entity"):
                            default = ""
                        else:
                            default = data.get(key) if key in data and data.get(key) not in (None, "") and not data.get("id") else baseline_editor_default(data, direction)
                        updated[vol.Optional(key, default=default)] = validator
                    if pair:
                        updated[vol.Required(f"active_{direction}_start_reading", default=data.get(f"active_{direction}_start_reading", self._correction_kwh(pair[1]["start_reading"])))] = selector.TextSelector(selector.TextSelectorConfig())
                else:
                    updated[marker] = validator
            fields = updated
        return _MeterFormSchema(fields)

    def _current_season(self):
        """Return the global astronomical season at the configured HA location."""
        from homeassistant.util import dt as dt_util
        from .seasons import current_ha_season
        return current_ha_season(self.hass, dt_util.now())

    def _valid_environment_entities(self, key):
        """Offer compatible read-only numerical entities across HA domains."""
        from .reliability import ENVIRONMENT_DOMAINS, normalized_environment_value
        valid = {state.entity_id for domain in ENVIRONMENT_DOMAINS
                 for state in self.hass.states.async_all(domain)
                 if normalized_environment_value(key, state) is not None}
        # Do not silently drop an existing configuration when its source is
        # temporarily unavailable (or was configured by an older release).
        current = self.config_entry.options.get(key)
        if current and current.split(".", 1)[0] in ENVIRONMENT_DOMAINS:
            valid.add(current)
        return sorted(valid)

    async def async_step_forecast(self, user_input=None):
        """Configure enabled forecasts; feed-in orientation belongs to each meter."""
        meters = [dict(m) for m in self.config_entry.options.get("meters", [])]
        if not any(_active_meter(m) and (m.get("consumption_entity") or m.get("feed_in_entity")) for m in meters):
            return self.async_abort(reason="no_meters")
        options = []
        defaults = []
        for meter in meters:
            if not _active_meter(meter):
                continue
            mid = str(meter.get("id"))
            consumption = f"{mid}|consumption"
            if meter.get("consumption_entity"):
                options.append({"value": consumption, "label": f"{meter.get('name', 'Stromzähler')} {self._labels('– Verbrauch', '– Consumption')}"})
            if meter.get("consumption_entity") and meter.get("forecast_consumption_enabled", True):
                defaults.append(consumption)
            # A feed-in forecast remains available even when no compass
            # direction is assigned; the model then uses a neutral all-directions prior.
            if meter.get("feed_in_entity"):
                feed_in = f"{mid}|feed_in"
                options.append({"value": feed_in, "label": f"{meter.get('name', 'Stromzähler')} {self._labels('– Einspeisung', '– Feed-in')}"})
                if meter.get("forecast_feed_in_enabled", False):
                    defaults.append(feed_in)
        if user_input is not None:
            enabled = set(user_input.get("enabled_forecasts", []))
            for meter in meters:
                if not _active_meter(meter):
                    continue
                mid = str(meter.get("id"))
                meter["forecast_consumption_enabled"] = bool(meter.get("consumption_entity") and f"{mid}|consumption" in enabled)
                meter["forecast_feed_in_enabled"] = bool(
                    meter.get("feed_in_entity") and f"{mid}|feed_in" in enabled
                )
                # Normalize legacy scalar and global list settings to the
                # per-meter multi-select field without forcing a selection.
                legacy = meter.get("feed_in_directions")
                if legacy is None:
                    legacy = meter.get("compass_directions")
                if legacy is None:
                    scalar = meter.get("feed_in_orientation")
                    legacy = [scalar] if scalar in ("north", "east", "south", "west") else ["south"]
                if isinstance(legacy, str):
                    legacy = [legacy]
                meter["feed_in_directions"] = list(dict.fromkeys(
                    value for value in (legacy or [])
                    if value in ("north", "east", "south", "west")
                ))
                meter.pop("feed_in_orientation", None)
                meter.pop("compass_directions", None)
            options_update = dict(self.config_entry.options)
            options_update["meters"] = meters
            for key in (
                CONF_OUTDOOR_TEMPERATURE_ENTITY,
                CONF_OUTDOOR_ILLUMINANCE_ENTITY,
                CONF_OUTDOOR_WIND_DIRECTION_ENTITY,
                CONF_DAILY_PRECIPITATION_ENTITY,
                CONF_OUTDOOR_HUMIDITY_ENTITY,
            ):
                value = user_input.get(key)
                if value:
                    options_update[key] = value
                else:
                    options_update.pop(key, None)
            return self.async_create_entry(title="", data=options_update)
        fields = {
            vol.Optional("enabled_forecasts", default=defaults): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.LIST, multiple=True)
            )
        }
        # Optional environmental entities improve context quality when present.
        # They are stored in config-entry options and never required for forecasts.
        for key in (
            CONF_OUTDOOR_TEMPERATURE_ENTITY,
            CONF_OUTDOOR_ILLUMINANCE_ENTITY,
            CONF_OUTDOOR_WIND_DIRECTION_ENTITY,
            CONF_DAILY_PRECIPITATION_ENTITY,
            CONF_OUTDOOR_HUMIDITY_ENTITY,
        ):
            current_entity = self.config_entry.options.get(key)
            entity_key = (
                vol.Optional(key, default=current_entity)
                if current_entity else vol.Optional(key)
            )
            allowed_entities = self._valid_environment_entities(key)
            fields[entity_key] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["sensor", "number", "input_number"], include_entities=allowed_entities)
            )
        season = self._current_season()
        season_labels = {"spring": ("Frühling", "Spring"), "summer": ("Sommer", "Summer"),
                         "autumn": ("Herbst", "Autumn"), "winter": ("Winter", "Winter")}
        de, en = season_labels[season]
        step_id = "forecast_single" if len(options) == 1 else "forecast"
        return self.async_show_form(step_id=step_id, data_schema=vol.Schema(fields), description_placeholders={
            "current_season": self._labels(de, en)
        })

    async def async_step_forecast_single(self, user_input=None):
        """Use the same settings form with the singular label for one option."""
        return await self.async_step_forecast(user_input)

    async def async_step_settlement(self, user_input=None):
        """Show settlement actions, including the guarded delete workflow."""
        return self.async_show_menu(
            step_id="settlement",
            menu_options=["settlement_create", "settlement_view", "settlement_delete", "automatic_settlement", "settlement_back"],
        )

    async def async_step_automatic_settlement(self, user_input=None):
        """Read-only explanation of bounded automatic period closing."""
        if user_input is not None:
            return await self.async_step_settlement()
        return self.async_show_form(step_id="automatic_settlement", data_schema=vol.Schema({}))

    async def async_step_settlement_back(self, user_input=None):
        """Return from settlement actions to the main management menu."""
        return await self.async_step_init()

    async def async_step_settlement_create(self, user_input=None):
        """Step 1: select the contract for the new settlement."""
        contracts = list(self.config_entry.options.get("contracts", []))
        if not contracts:
            return self.async_abort(reason="no_contracts")
        choices = [
            {
                "value": str(contract.get("id")),
                "label": str(contract.get("name") or contract.get("contract_number") or contract.get("id")),
            }
            for contract in sorted(contracts, key=_direction_order) if contract.get("id")
        ]
        if user_input is None:
            return self.async_show_form(
                step_id="settlement_create",
                data_schema=vol.Schema({
                    vol.Required("contract_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
                    )
                }),
            )
        contract_id = str(user_input.get("contract_id", ""))
        if not any(str(contract.get("id")) == contract_id for contract in contracts):
            return self.async_show_form(
                step_id="settlement_create",
                data_schema=vol.Schema({
                    vol.Required("contract_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
                    )
                }),
                errors={"base": "contract_not_found"},
            )
        self._settlement_contract_id = contract_id
        return await self.async_step_settlement_create_period()

    def _settlement_context(self):
        """Resolve the selected contract and periods using Home Assistant local time."""
        contract = next(
            (item for item in self.config_entry.options.get("contracts", [])
             if str(item.get("id")) == getattr(self, "_settlement_contract_id", None)),
            None,
        )
        today = dt_util.now().date()
        try:
            periods = settlement_periods(contract, today) if contract else {}
            if "interim" in periods:
                start, _ = periods["interim"]
                periods["interim"] = (start, today)
        except (ValueError, TypeError, OverflowError):
            periods = {}
        return contract, today, periods

    def _settlement_period_label(self, start, end):
        """Format both inclusive dates for the configured UI language."""
        pattern = self._labels("%d.%m.%Y", "%Y-%m-%d")
        return f"{start.strftime(pattern)} – {end.strftime(pattern)}"

    async def async_step_settlement_create_period(self, user_input=None):
        """Show the previous and current periods before the settlement type is chosen."""
        if user_input and user_input.get("settlement_type") == "back":
            return await self.async_step_settlement_create()
        contract, _, periods = self._settlement_context()
        if contract is None:
            return await self.async_step_settlement_create()

        annual = self._labels("Jahresabrechnung", "Annual settlement")
        interim = self._labels("Zwischenabrechnung", "Interim settlement")
        labels = {"annual": annual, "interim": interim}
        choices = [
            {"value": kind, "label": f"{labels[kind]} ({self._settlement_period_label(*periods[kind])})"}
            for kind in ("annual", "interim") if kind in periods
        ]
        schema = vol.Schema({
            vol.Required("settlement_type"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
            )
        })
        kind = (user_input or {}).get("settlement_type")
        if kind in periods:
            self._settlement_type = kind
            self._settlement_period = periods[kind]
            return await self.async_step_settlement_create_confirm()
        return self.async_show_form(
            step_id="settlement_create_period", data_schema=schema,
            description_placeholders={
                kind: self._settlement_period_label(*periods[kind]) if kind in periods
                else self._labels("Nicht möglich", "Not possible")
                for kind in labels
            },
            errors={"base": "invalid_period"} if user_input or not periods else {},
        )

    async def async_step_settlement_create_confirm(self, user_input=None):
        """Validate the displayed period before saving its immutable source data."""
        from .database import load_data

        if user_input and user_input.get("back"):
            return await self.async_step_settlement_create_period()
        contract, today, periods = self._settlement_context()
        kind = getattr(self, "_settlement_type", None)
        if kind not in periods or periods[kind] != getattr(self, "_settlement_period", None):
            return await self.async_step_settlement_create_period()

        start, period_end = periods[kind]
        end = period_end
        schema = {}
        step_id = "settlement_create_confirm"
        if kind == "interim":
            step_id = "settlement_create_interim"
            end = today
            schema[vol.Required("period_end", default=today.isoformat())] = selector.DateSelector()

        errors = {}
        if user_input is not None:
            if kind == "interim":
                try:
                    end = date.fromisoformat(str(user_input.get("period_end", "")))
                    if not start <= end <= today:
                        raise ValueError("Invalid cutoff")
                except ValueError:
                    errors["base"] = "invalid_period"
            if not errors:
                options = self.config_entry.options
                try:
                    data = await self.hass.async_add_executor_job(load_data, self.hass)
                    snapshot = settlement_sources(
                        contract, options, data, kind, start, end,
                    )
                    from copy import deepcopy
                    self._pending_settlement = deepcopy(snapshot)
                    self._vm_completed_settlement_id = None
                    self._settlement_meter_index = 0
                    self._settlement_reading_drafts = {}
                    self._settlement_show_live = kind == "interim" and end == today
                    return await self.async_step_settlement_readings()
                except (OSError, SQLiteError, ValueError):
                    _LOGGER.exception("Could not load settlement source data")
                    errors["base"] = "database_error"

        return self.async_show_form(
            step_id=step_id, data_schema=vol.Schema(schema), errors=errors,
            description_placeholders={"period": self._settlement_period_label(start, period_end)},
        )

    async def async_step_settlement_create_interim(self, user_input=None):
        """Dispatch the interim confirmation form to the shared save step."""
        return await self.async_step_settlement_create_confirm(user_input)

    @staticmethod
    def _settlement_opening_reading(snapshot, meter, direction):
        """Suggest the saved reference reading only at its billing anchor."""
        from .automatic_settlement import opening_reading
        try:
            return format(opening_reading(snapshot, meter, direction), "f")
        except (ValueError, TypeError, KeyError):
            return ""

    def _settlement_live_reading(self, meter, direction):
        """Read the associated cumulative energy entity and convert it to kWh."""
        from .meter_readings import current_reading
        entity_id = meter.get(f"{direction}_entity")
        state = self.hass.states.get(entity_id) if entity_id else None
        value = current_reading(state)
        return format(value, "f") if value is not None else ""

    def _settlement_format_reading(self, value):
        """Format editable numeric readings without grouping separators."""
        return self._labels(str(value).replace(".", ","), str(value))

    async def _async_settlement_physical_readings(self, pages, user_input=None):
        """Review each physical segment; keep edits private to this report."""
        from .database import create_settlement, load_data
        from .measurement_validation import parse_reading
        from .settlement_report import calculate_settlement, settlement_physical_inputs
        snapshot = self._pending_settlement
        index = self._settlement_meter_index
        page = pages[index]
        drafts = self._settlement_reading_drafts
        direction = page["direction"]
        meter = next(m for m in snapshot["meters_snapshot"] if str(m["id"]) == page["meter_id"])
        segment = page["segment"]
        live = self._settlement_show_live and page["last"]
        close_role = "current" if live else "closing"
        last = index == len(pages)-1
        step_id = "settlement_readings" if last else "settlement_readings_next"
        boundaries = page["boundaries"]
        def values(form, p):
            d = p["direction"]
            role = "current" if self._settlement_show_live and p["last"] else "closing"
            return [form.get(f"{d}_opening", ""), *(
                str(form.get(f"{d}_changes", "")).split(";") if p["boundaries"] else []),
                form.get(f"{d}_{role}", "")]
        if user_input and user_input.get("back"):
            if any(k != "back" for k in user_input):
                drafts[index] = dict(user_input)
            if index:
                self._settlement_meter_index -= 1
                return await self.async_step_settlement_readings()
            return await self.async_step_settlement_create_confirm()
        errors = {}
        if user_input is not None:
            drafts[index] = dict(user_input)
            parsed = [parse_reading(str(v).strip().replace(",", ".")) for v in values(user_input, page)]
            for role, value in (("opening", parsed[0]), (close_role, parsed[-1])):
                if value is None:
                    errors[f"{direction}_{role}"] = "settlement_reading_required"
            if boundaries and (len(parsed) != len(boundaries)+2 or None in parsed[1:-1]):
                errors[f"{direction}_changes"] = "settlement_tariff_readings_required"
            if not errors and any(a > b for a,b in zip(parsed,parsed[1:])):
                errors[f"{direction}_{close_role}"] = "settlement_reading_decreased"
            if not errors and not last:
                self._settlement_meter_index += 1
                return await self.async_step_settlement_readings()
            if not errors:
                try:
                    data = await self.hass.async_add_executor_job(load_data, self.hass)
                    contract, _, periods = self._settlement_context()
                    kind = snapshot["settlement_type"]
                    if not contract or periods.get(kind) != self._settlement_period:
                        return await self.async_step_settlement_create()
                    fresh = settlement_sources(contract, self.config_entry.options, data, kind,
                        date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"]))
                    if fresh != snapshot:
                        self._pending_settlement = fresh
                        self._settlement_meter_index = 0
                        self._settlement_reading_drafts = {}
                        return await self.async_step_settlement_readings()
                    frozen, readings = settlement_physical_inputs(snapshot, pages, [values(drafts[i], p) for i,p in enumerate(pages)])
                    result = await self.hass.async_add_executor_job(calculate_settlement, frozen, readings)
                    archive = await self.hass.async_add_executor_job(create_settlement, self.hass,
                        {**frozen, "result_snapshot": result, "status": "finalized", "created_at": dt_util.now().isoformat()})
                except ValueError:
                    errors["base"] = "settlement_invalid_sources"
                except (OSError, SQLiteError):
                    _LOGGER.exception("Could not save final settlement")
                    errors["base"] = "database_error"
                except Exception:
                    _LOGGER.exception("Unexpected error while creating settlement")
                    errors["base"] = "settlement_unexpected_error"
                else:
                    self._pending_settlement = None
                    return self._settlement_created(archive)
        defaults = {
            "opening": self._settlement_opening_reading(snapshot, meter, direction) if page["first"] else segment.get("start_reading", ""),
            close_role: self._settlement_live_reading(meter, direction) if live else (
                segment.get("end_reading", "") if not page["last"] else ""),
        }
        if boundaries:
            history = {str(item.get("period_start")): item.get("value") for item in meter.get(f"{direction}_baseline_history", [])}
            defaults["changes"] = "; ".join(str(history.get(day, "")) for day in boundaries)
        fields = {}
        for role, suggested in defaults.items():
            key = f"{direction}_{role}"
            default = drafts.get(index, {}).get(key, self._settlement_format_reading(suggested if suggested is not None else ""))
            fields[vol.Optional(key, default=default) if default != "" else vol.Optional(key)] = selector.TextSelector(selector.TextSelectorConfig())
        pattern = self._labels("%d.%m.%Y", "%Y-%m-%d")
        fmt = lambda value: date.fromisoformat(value).strftime(pattern)
        name = page["name"]
        if segment:
            status = self._labels("Ausgetauschter Zähler", "Replaced meter") if not page["last"] or segment.get("removed_at") else self._labels("Aktiver Zähler", "Active meter")
            name += f" · {self._labels('Zählernummer', 'Meter number')}: {segment.get('physical_meter_number') or '–'} · {status}"
        changes = ", ".join(fmt(day) for day in boundaries)
        return self.async_show_form(step_id=step_id, data_schema=vol.Schema(fields), errors=errors,
            description_placeholders={"meter": name, "position": str(index+1), "total": str(len(pages)),
                "start": fmt(page["start"]), "end": fmt(page["end"]),
                "changes": self._labels(f" Tarifwechsel am {changes}. Stände mit Strichpunkten trennen.",
                    f" Tariff changes on {changes}. Separate readings with semicolons.") if changes else ""})

    async def async_step_settlement_readings_next(self, user_input=None):
        """Advance through meters without finalizing the settlement."""
        return await self.async_step_settlement_readings(user_input)

    async def async_step_settlement_readings(self, user_input=None):
        """Serialize submissions so double clicks cannot archive duplicate reports."""
        if user_input is None:
            return await self._settlement_readings_impl()
        if not hasattr(self, "_vm_settlement_submit_lock"):
            self._vm_settlement_submit_lock = asyncio.Lock()
        async with self._vm_settlement_submit_lock:
            if self._pending_settlement is None:
                # A concurrent/retried submission must never save a second
                # report or lose the PDF marker from the committed response.
                completed_id = getattr(self, "_vm_completed_settlement_id", None)
                if completed_id is not None:
                    return self._settlement_completion_menu(completed_id)
                return await self.async_step_settlement()
            return await self._settlement_readings_impl(user_input)

    async def _settlement_readings_impl(self, user_input=None):
        """Collect separate, editable opening and closing values per direction."""
        from .database import create_settlement, load_data
        from .measurement_validation import parse_reading
        from .settlement_report import calculate_settlement, settlement_reading_rows, settlement_physical_pages

        snapshot = self._pending_settlement
        try:
            pages = settlement_physical_pages(snapshot)
        except ValueError:
            return self.async_abort(reason="settlement_invalid_sources")
        if any(page["segment"] is not None for page in pages):
            return await self._async_settlement_physical_readings(pages, user_input)
        rows = settlement_reading_rows(snapshot)
        if not rows:
            return self.async_abort(reason="settlement_no_meters")
        meter_ids = list(dict.fromkeys(meter_id for meter_id, _, _ in rows))
        index = self._settlement_meter_index
        drafts = self._settlement_reading_drafts
        meter_id = meter_ids[index]
        if user_input and user_input.get("back"):
            drafts[meter_id] = dict(user_input)
            if index:
                self._settlement_meter_index -= 1
                return await self.async_step_settlement_readings()
            return await self.async_step_settlement_create_confirm()
        meter = next(item for item in snapshot["meters_snapshot"] if str(item["id"]) == meter_id)
        directions = snapshot["meter_directions_snapshot"][meter_id]
        live = self._settlement_show_live
        boundaries = sorted({
            str(tariff.get("effective_from", ""))
            for tariff in snapshot["tariffs_snapshot"]
            if snapshot["period_start"] < str(tariff.get("effective_from", "")) <= snapshot["period_end"]
        })
        last = index == len(meter_ids) - 1
        step_id = "settlement_readings" if last else "settlement_readings_next"
        close_role = "current" if live else "closing"

        def values(form, direction):
            changes = form.get(f"{direction}_changes", "").split(";") if boundaries else []
            return [form.get(f"{direction}_opening", ""), *changes, form.get(f"{direction}_{close_role}", "")]

        errors = {}
        if user_input is not None:
            drafts[meter_id] = dict(user_input)
            for direction in directions:
                readings = values(user_input, direction)
                parsed = [parse_reading(str(reading).strip().replace(",", ".")) for reading in readings]
                for key, reading in (("opening", parsed[0]), (close_role, parsed[-1])):
                    if reading is None:
                        errors[f"{direction}_{key}"] = "settlement_reading_required"
                if boundaries and (len(parsed) != len(boundaries) + 2 or None in parsed[1:-1]):
                    errors[f"{direction}_changes"] = "settlement_tariff_readings_required"
                exchanged = any(
                    str(segment["meter_id"]) == meter_id and segment["direction"] == direction
                    and segment.get("removed_at")
                    and snapshot["period_start"] <= segment["removed_at"][:10] <= snapshot["period_end"]
                    for segment in snapshot["physical_meter_periods_snapshot"]
                )
                if not exchanged and None not in parsed and any(a > b for a, b in zip(parsed, parsed[1:])):
                    field = "changes" if boundaries else close_role
                    errors[f"{direction}_{field}"] = "settlement_reading_decreased"
            if not errors and not last:
                self._settlement_meter_index += 1
                return await self.async_step_settlement_readings()

        if user_input is not None and not errors:
            try:
                readings = [values(drafts[row_meter_id], direction) for row_meter_id, _, direction in rows]
                data = await self.hass.async_add_executor_job(load_data, self.hass)
                contract, _, periods = self._settlement_context()
                kind = snapshot["settlement_type"]
                if not contract or periods.get(kind) != self._settlement_period:
                    return await self.async_step_settlement_create()
                fresh = settlement_sources(
                    contract, self.config_entry.options, data, kind,
                    date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"]),
                )
                if fresh != snapshot:
                    self._pending_settlement = fresh
                    self._settlement_meter_index = 0
                    self._settlement_reading_drafts = {}
                    return await self.async_step_settlement_readings()
                result = await self.hass.async_add_executor_job(
                    calculate_settlement, snapshot, readings,
                )
                archive = await self.hass.async_add_executor_job(
                    create_settlement, self.hass, {**snapshot, "result_snapshot": result, "status": "finalized", "created_at": dt_util.now().isoformat()},
                )
            except ValueError:
                errors["base"] = "settlement_invalid_sources"
            except (OSError, SQLiteError):
                _LOGGER.exception("Could not save final settlement")
                errors["base"] = "database_error"
            except Exception:
                _LOGGER.exception("Unexpected error while creating settlement")
                errors["base"] = "settlement_unexpected_error"
            else:
                self._pending_settlement = None
                return self._settlement_created(archive)

        draft = drafts.get(meter_id, {})
        fields = {}
        for direction in directions:
            defaults = {
                "opening": self._settlement_opening_reading(snapshot, meter, direction),
                **({"changes": "; ".join(str({str(item.get("period_start")): item.get("value") for item in meter.get(f"{direction}_baseline_history", [])}.get(day, "")) for day in boundaries)} if boundaries else {}),
                close_role: self._settlement_live_reading(meter, direction) if live else "",
            }
            for role, suggested in defaults.items():
                key = f"{direction}_{role}"
                default = draft.get(key, self._settlement_format_reading(suggested))
                marker = vol.Optional(key, default=default) if default else vol.Optional(key)
                fields[marker] = selector.TextSelector(selector.TextSelectorConfig())
        start = date.fromisoformat(snapshot["period_start"])
        end = date.fromisoformat(snapshot["period_end"])
        pattern = self._labels("%d.%m.%Y", "%Y-%m-%d")
        change_dates = ", ".join(date.fromisoformat(day).strftime(pattern) for day in boundaries)
        return self.async_show_form(
            step_id=step_id, data_schema=vol.Schema(fields), errors=errors,
            description_placeholders={
                "meter": meter.get("name") or meter_id,
                "position": str(index + 1), "total": str(len(meter_ids)),
                "start": start.strftime(pattern), "end": end.strftime(pattern),
                "changes": self._labels(
                    f" Tarifwechsel am {change_dates}. Die Stände in dieser Reihenfolge mit Strichpunkten trennen.",
                    f" Tariff changes on {change_dates}. Separate readings in this order with semicolons.",
                ) if change_dates else "",
            },
        )

    def _settlement_created(self, archive):
        """Remember the committed archive before preparing the browser response."""
        self._vm_completed_settlement_id = str(archive["id"])
        return self._settlement_completion_menu(self._vm_completed_settlement_id)

    def _settlement_completion_menu(self, archive_id):
        """Return to actions and notify the scoped browser adapter of a saved PDF.

        HA menu results may contain an explicit None for description_placeholders.
        Normalize that value without modifying a mapping owned by the flow manager.
        If the presentation fails after commit, the same flow can retry the
        presentation without calculating or writing the archive again.
        """
        try:
            result = self.async_show_menu(step_id="settlement", menu_options=[
                "settlement_create", "settlement_view", "settlement_delete", "automatic_settlement", "settlement_back"])
            result = dict(result)
            placeholders = dict(result.get("description_placeholders") or {})
            placeholders["vm_created_settlement_id"] = archive_id
            result["description_placeholders"] = placeholders
            return result
        except Exception:
            _LOGGER.exception("Settlement saved, but completion menu could not be displayed")
            return self.async_show_form(step_id="settlement_readings", data_schema=vol.Schema({}),
                errors={"base": "settlement_saved_open_failed"},
                description_placeholders={"meter": "–", "position": "1", "total": "1",
                    "start": "–", "end": "–", "changes": ""})

    def _settlement_result(self, selected):
        """Show the saved result using the standard options form."""
        from datetime import timedelta
        from urllib.parse import quote

        details = self._labels(
            "Dieses Quellenarchiv enthält noch kein Abrechnungsergebnis.",
            "This source archive does not yet contain a calculated settlement.",
        )
        if selected.get("result_snapshot"):
            from homeassistant.components.http.auth import async_sign_path

            language = self._labels("de", "en")
            archive_id = quote(str(selected["id"]), safe="")
            url = async_sign_path(
                self.hass, f"/api/verbrauchsmonitor/settlement/{archive_id}/{language}?mode=preview",
                timedelta(minutes=5),
            )
            link = self._labels("Abrechnung öffnen", "Open settlement")
            details = f"[{link}]({url})"
        return self.async_show_form(
            step_id="settlement_view_result", data_schema=vol.Schema({}),
            description_placeholders={"details": details},
        )

    async def async_step_settlement_view(self, user_input=None):
        """Select and display a stored immutable settlement snapshot."""
        from .database import load_data
        settlements = (await self.hass.async_add_executor_job(load_data, self.hass)).get("settlements", [])
        if not settlements:
            return self.async_abort(reason="no_settlements")
        choices = [{"value": str(x.get("id")), "label": f"{x.get('settlement_number') or x.get('id')} · {x.get('contract_name') or x.get('contract_id')} – {x.get('period_start')} – {x.get('period_end')}"} for x in sorted(settlements, key=_settlement_direction_order)]
        if user_input is None:
            return self.async_show_form(step_id="settlement_view", data_schema=vol.Schema({
                vol.Required("settlement_id"): selector.SelectSelector(selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN))
            }), description_placeholders={"vm_settlement_ids": json.dumps([str(x["id"]) for x in settlements if x.get("result_snapshot") and x.get("id")])})
        selected = next((x for x in settlements if str(x.get("id")) == str(user_input.get("settlement_id"))), None)
        if selected is None:
            return self.async_abort(reason="settlement_not_found")
        return self._settlement_result(selected)

    async def async_step_settlement_view_result(self, user_input=None):
        """Return after viewing the selected archived settlement."""
        return await self.async_step_settlement()

    async def async_step_settlement_delete(self, user_input=None):
        """Delete only explicitly selected archived settlements after confirmation."""
        from .database import load_data
        self._settlement_delete_ids = []
        settlements = (await self.hass.async_add_executor_job(load_data, self.hass)).get("settlements", [])
        if not settlements:
            return self.async_abort(reason="no_settlements")
        choices = [{"value": str(x.get("id")), "label": f"{x.get('settlement_number') or x.get('id')} · {x.get('contract_name') or x.get('contract_id')} – {x.get('period_start')} – {x.get('period_end')}"} for x in sorted(settlements, key=_settlement_direction_order)]
        selected = (user_input or {}).get("settlement_ids") or []
        if isinstance(selected, str):
            selected = [selected]
        available_ids = {choice["value"] for choice in choices}
        if not selected or not available_ids.issuperset(map(str, selected)):
            return self.async_show_form(
                step_id="settlement_delete",
                data_schema=vol.Schema({
                    vol.Optional("settlement_ids", default=[]): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=choices, multiple=True, mode=selector.SelectSelectorMode.DROPDOWN)
                    ),
                }),
                errors={"base": "select_settlement"} if user_input is not None else {},
            )
        self._settlement_delete_ids = [str(x) for x in selected]
        names = [f"{x.get('contract_name') or x.get('contract_id')} ({x.get('period_start')} – {x.get('period_end')})" for x in settlements if str(x.get("id")) in self._settlement_delete_ids]
        self._settlement_delete_names = names
        return self._settlement_delete_confirmation()

    def _settlement_delete_confirmation(self, errors=None):
        return self.async_show_form(
            step_id="settlement_delete_confirm",
            data_schema=vol.Schema({
                vol.Required("confirm", default=False): bool,
            }),
            description_placeholders={"selected": "\n".join(self._settlement_delete_names)}, errors=errors,
        )

    async def async_step_settlement_delete_confirm(self, user_input=None):
        """Apply deletion only when the explicit delete action was confirmed."""
        if (user_input or {}).get("action") == "cancel":
            return await self.async_step_settlement_delete()
        if not getattr(self, "_settlement_delete_ids", None):
            return await self.async_step_settlement_delete()
        if (user_input or {}).get("confirm") is not True:
            return self._settlement_delete_confirmation({"base": "reset_confirmation_required"})
        from .database import delete_settlements
        from functools import partial
        await self.hass.async_add_executor_job(partial(delete_settlements, self.hass, self._settlement_delete_ids))
        self._settlement_delete_ids = []
        return await self.async_step_settlement()

    async def async_step_billing(self, user_input=None):
        """Offer monthly advances and booking management with action feedback."""
        feedback = getattr(self, "_billing_feedback", "")
        self._billing_feedback = ""
        return self.async_show_menu(
            step_id="billing",
            menu_options=["advance_change", "advance_meter", "billing_bookings", "billing_back"],
            description_placeholders={"feedback": feedback},
        )

    async def async_step_billing_back(self, user_input=None):
        """Return from monthly advances and bookings to the main menu."""
        return await self.async_step_init()

    def _advance_change_contracts(self, meter):
        """Resolve the contract for each configured billing direction of a meter."""
        contracts = {str(item["id"]): item for item in self.config_entry.options.get("contracts", []) if item.get("id")}
        directions = ("consumption", "feed_in")
        legacy = contracts.get(str(meter.get("contract_id")))
        legacy_directions = {
            direction for direction in directions
            if self._setup_contracts_for_direction([legacy], direction)
        }
        measured = set(meter.get("measurement_directions") or ()) or {
            direction for direction in directions
            if meter.get(f"{direction}_contract_id") or meter.get(f"{direction}_entity")
        } or legacy_directions or {"consumption"}
        resolved = {}
        for direction in directions:
            if direction not in measured:
                continue
            linked = meter.get(f"{direction}_contract_id")
            contract = contracts.get(str(linked)) if linked else (
                legacy if not legacy_directions or direction in legacy_directions else None
            )
            if contract:
                resolved[direction] = contract
        return resolved

    def _advance_change_direction_label(self, direction):
        """Return the localized billing area name."""
        return self._labels("Verbrauch", "Consumption") if direction == "consumption" else self._labels("Einspeisung", "Feed-in")

    async def async_step_advance_change(self, user_input=None):
        """Show contract names in the meter selection and select the billing direction."""
        meters = {str(meter["id"]): meter for meter in self.config_entry.options.get("meters", []) if meter.get("id") and _active_meter(meter)}
        if not meters:
            return self.async_abort(reason="no_meters")
        selected = str((user_input or {}).get("meter_id", ""))
        if selected in meters:
            self._change_advance_meter_id = selected
            return await self.async_step_advance_change_direction()

        choices = []
        for meter_id, meter in sorted(meters.items(), key=lambda item: _direction_order(item[1])):
            name = meter.get("name") or self._labels("Stromzähler", "Electricity meter")
            linked = [
                f"{self._advance_change_direction_label(direction)}: {str(contract.get('name') or contract['id'])}"
                for direction, contract in self._advance_change_contracts(meter).items()
            ]
            choices.append({"value": meter_id, "label": f"{name} – {' · '.join(linked)}" if linked else name})
        return self.async_show_form(step_id="advance_change", data_schema=vol.Schema({
            vol.Required("meter_id"): _select(choices)
        }), errors={"meter_id": "select_meter"} if user_input is not None else {},
            description_placeholders={})

    async def async_step_advance_change_direction(self, user_input=None):
        """Select consumption or feed-in for the advance change."""
        meter = next((m for m in self.config_entry.options.get("meters", [])
                      if str(m.get("id")) == self._change_advance_meter_id and _active_meter(m)), None)
        if meter is None:
            return await self.async_step_advance_change()
        contracts = self._advance_change_contracts(meter)
        if not contracts:
            return self.async_abort(reason="no_contracts")
        directions = [
            {"value": direction, "label": self._advance_change_direction_label(direction)}
            for direction in contracts
        ]
        if len(directions) == 1:
            self._change_advance_direction = directions[0]["value"]
            return await self.async_step_advance_change_value()
        if user_input is not None and user_input.get("direction") in contracts:
            self._change_advance_direction = user_input["direction"]
            return await self.async_step_advance_change_value()
        return self.async_show_form(
            step_id="advance_change_direction", data_schema=vol.Schema({vol.Required("direction"): _select(directions)}),
            errors={"direction": "select_existing_contract"} if user_input is not None else {},
        )

    async def async_step_advance_change_value(self, user_input=None):
        """Set a new amount effective from the selected future month onward."""
        from datetime import date
        from .database import load_data, get_monthly_advance, record_monthly_advances, next_distinct_monthly_advance
        from .pricing import gross_from_net

        meter = next((m for m in self.config_entry.options.get("meters", [])
                      if str(m.get("id")) == self._change_advance_meter_id and _active_meter(m)), None)
        if meter is None:
            return await self.async_step_advance_change()
        direction = self._change_advance_direction
        contract = self._advance_change_contracts(meter).get(direction)
        if contract is None:
            return self.async_abort(reason="no_contracts")
        start_text = contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")
        if not start_text:
            return self.async_abort(reason="missing_billing_start")
        start = date.fromisoformat(str(start_text)[:10])
        duration = max(1, int(contract.get("billing_period_months", 12) or 12))
        start_index = start.year * 12 + start.month - 1
        from homeassistant.util import dt as dt_util
        today = dt_util.now().date()
        next_index = today.year * 12 + today.month
        next_month = date(next_index // 12, next_index % 12 + 1, 1)
        choices = []
        cursor = next_month
        # The current month is deliberately excluded. Offer the next seven
        # calendar months even when this crosses a billing-period boundary.
        while len(choices) < 7:
            key = cursor.strftime("%Y-%m")
            german_months = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
            english_months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
            is_german = str(self.hass.config.language).lower().startswith("de")
            month_name = german_months[cursor.month - 1] if is_german else english_months[cursor.month - 1]
            choices.append({"value": key, "label": f"{month_name} {cursor.year}"})
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        if not choices:
            return self.async_abort(reason="no_future_billing_month")
        ledger = await self.hass.async_add_executor_job(load_data, self.hass)
        net_advance = contract.get("monthly_advance", 0) if direction == "consumption" else _feed_in_monthly_advance_net(contract)
        default = gross_from_net(net_advance, contract.get("vat_rate", 19))
        current_key = today.strftime("%Y-%m")
        current_amount = get_monthly_advance(ledger, meter_id=self._change_advance_meter_id, direction=direction, month=current_key, default=default)
        active_changes = [
            x for x in ledger.get("monthly_advances", [])
            if x.get("meter_id") == self._change_advance_meter_id
            and x.get("direction") == direction
            and x.get("source") == "manual"
            and not x.get("superseded")
        ]
        current_changes = [x for x in active_changes if x.get("month", "") <= current_key]
        latest_change = max(current_changes, key=lambda x: x.get("month", ""), default=None)
        current_label = self._labels(
            f"Aktueller Abschlag: {format_amount_de(current_amount)} €",
            f"Current monthly advance: {format_amount_de(current_amount)} €",
        )
        if latest_change:
            effective = date.fromisoformat(latest_change["month"] + "-01").strftime("%B %Y")
            current_label = self._labels(
                f"Aktueller Abschlag (seit {effective}): {format_amount_de(current_amount)} €",
                f"Current monthly advance (since {effective}): {format_amount_de(current_amount)} €",
            )
        # Monthly overrides are stored month by month through the billing
        # period. Only show the next real amount transition; once it becomes
        # the current amount, identical continuation rows are suppressed.
        next_change = next_distinct_monthly_advance(
            active_changes,
            meter_id=self._change_advance_meter_id,
            direction=direction,
            after_month=current_key,
            current_amount=current_amount,
        )
        scheduled_label = self._labels("", "")
        if next_change is not None and next_change["month"] == next_month.strftime("%Y-%m"):
            future_amount = next_change.get("amount", 0)
            current_label = self._labels(
                f"Aktueller Abschlag: {format_amount_de(current_amount)} € (zukünftig {format_amount_de(future_amount)} €)",
                f"Current monthly advance: €{current_amount:,.2f} (future amount €{float(future_amount):,.2f})",
            )
        elif next_change is not None:
            effective_date = date.fromisoformat(next_change["month"] + "-01")
            german_months = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
            english_months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
            month_name_de = f"{german_months[effective_date.month - 1]} {effective_date.year}"
            month_name_en = f"{english_months[effective_date.month - 1]} {effective_date.year}"
            scheduled_label = self._labels(
                f"Bereits vorgemerkter Abschlag: Ab {month_name_de}: {format_amount_de(next_change.get('amount', 0))} €",
                f"Advance already scheduled: From {month_name_en}: {format_amount_de(next_change.get('amount', 0))} €",
            )
        save_notice = getattr(self, "_advance_change_notice", "")
        if hasattr(self, "_advance_change_notice"):
            del self._advance_change_notice
        if user_input is not None:
            try:
                amount = _parse_localized_amount(user_input["amount"])
                if amount < 0:
                    raise InvalidOperation
                selected = date.fromisoformat(user_input["effective_month"] + "-01")
                allowed_months = {choice["value"] for choice in choices}
                if selected.strftime("%Y-%m") not in allowed_months or selected <= date(today.year, today.month, 1):
                    raise ValueError("effective_month_must_be_future")
                # Resolve the billing period containing the selected month.
                # A new period starts every configured duration, anchored to
                # the contract's original billing-period start month.
                selected_index = selected.year * 12 + selected.month - 1
                period_number = max(0, (selected_index - start_index) // duration)
                period_end_index = start_index + (period_number + 1) * duration - 1
                values = {}
                cursor = selected
                while cursor.year * 12 + cursor.month - 1 <= period_end_index:
                    values[cursor.strftime("%Y-%m")] = amount
                    cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
                await self.hass.async_add_executor_job(partial(record_monthly_advances, self.hass, meter_id=self._change_advance_meter_id, direction=direction, contract_id=str(contract["id"]), amounts=values))
            except (InvalidOperation, ValueError, TypeError, KeyError):
                return self.async_show_form(
                    step_id="advance_change_value",
                    data_schema=self._advance_change_schema(choices, current_label),
                    errors={"base": "invalid_advance_amount"},
                    description_placeholders={"current_advance": current_label, "scheduled_advance": scheduled_label, "save_notice": save_notice},
                )
            self._billing_feedback = self._labels(
                "Abschlagsänderung wurde gespeichert.",
                "Monthly advance change was saved.",
            )
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return await self.async_step_billing()
        return self.async_show_form(
            step_id="advance_change_value",
            data_schema=self._advance_change_schema(choices, current_label),
            description_placeholders={"current_advance": current_label, "scheduled_advance": scheduled_label, "save_notice": save_notice},
        )

    def _advance_change_schema(self, choices, current_label):
        """Build the effective-month and new-amount form."""
        return vol.Schema({
            vol.Required("effective_month", default=choices[0]["value"]): _select(choices),
            vol.Required("amount"): selector.TextSelector(selector.TextSelectorConfig()),
        })

    async def async_step_advance_meter(self, user_input=None):
        """Select the logical meter whose monthly advances are to be edited."""
        meters = [m for m in self.config_entry.options.get("meters", []) if _active_meter(m)]
        if not meters:
            return self.async_abort(reason="no_meters")
        if user_input is not None:
            selected = str(user_input.get("meter_id", ""))
            meter = next((m for m in meters if str(m.get("id")) == selected), None)
            if meter is None:
                return await self.async_step_advance_meter()
            self._advance_meter_id = selected
            directions = [{"value": "consumption", "label": self._labels("Verbrauch", "Consumption")}]
            if meter.get("feed_in_entity"):
                directions.append({"value": "feed_in", "label": self._labels("Einspeisung", "Feed-in")})
            if len(directions) == 1:
                self._advance_direction = directions[0]["value"]
                return await self.async_step_advance_months()
            return self.async_show_form(step_id="advance_direction", data_schema=vol.Schema({vol.Required("direction"): _select(directions)}))
        return self.async_show_form(step_id="advance_meter", data_schema=vol.Schema({
            vol.Required("meter_id"): _select([{"value": str(m.get("id")), "label": m.get("name", self._labels("Stromzähler", "Electricity meter"))} for m in sorted(meters, key=_direction_order)])
        }))

    async def async_step_advance_direction(self, user_input=None):
        """Select consumption or feed-in for monthly advance editing."""
        if user_input is not None:
            self._advance_direction = user_input["direction"]
            return await self.async_step_advance_months()
        meter = next((m for m in self.config_entry.options.get("meters", []) if str(m.get("id")) == self._advance_meter_id and _active_meter(m)), None)
        if meter is None:
            return await self.async_step_advance_meter()
        options = [{"value": "consumption", "label": self._labels("Verbrauch", "Consumption")}]
        if meter.get("feed_in_entity"):
            options.append({"value": "feed_in", "label": self._labels("Einspeisung", "Feed-in")})
        return self.async_show_form(step_id="advance_direction", data_schema=vol.Schema({vol.Required("direction"): _select(options)}))

    async def async_step_advance_months(self, user_input=None):
        """Show and save monthly advance values for the selected meter and direction."""
        from datetime import date
        from .database import (
            load_data, get_monthly_advance, record_monthly_advances,
            migrate_legacy_zero_feed_in_advances,
        )
        meter = next((m for m in self.config_entry.options.get("meters", []) if str(m.get("id")) == self._advance_meter_id and _active_meter(m)), None)
        if meter is None:
            return await self.async_step_advance_meter()
        contract = next(c for c in self.config_entry.options.get("contracts", []) if c.get("id") == meter.get("contract_id"))
        start_text = contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")
        if not start_text:
            return self.async_abort(reason="missing_billing_start")
        start = date.fromisoformat(str(start_text)[:10])
        from homeassistant.util import dt as dt_util
        today = dt_util.now().date()
        duration = max(1, int(contract.get("billing_period_months", 12) or 12))
        months = []
        cursor = date(start.year, start.month, 1)
        for _ in range(duration):
            if cursor > date(today.year, today.month, 1):
                break
            months.append(cursor.strftime("%Y-%m"))
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        if not months:
            return self.async_abort(reason="no_current_billing_month")
        ledger = await self.hass.async_add_executor_job(load_data, self.hass)
        if self._advance_direction == "feed_in":
            # Contract amounts are stored net; the editor and monthly ledger use
            # the actual gross payout, exactly like the consumption editor. R131
            # repairs the legacy zero overrides created by the old feed-in form.
            from .pricing import gross_from_net
            feed_in_net = _feed_in_monthly_advance_net(contract)
            contract_default_gross = gross_from_net(
                feed_in_net, contract.get("vat_rate", 19)
            )
            migration_result = await self.hass.async_add_executor_job(
                partial(
                    migrate_legacy_zero_feed_in_advances, self.hass,
                    meter_id=self._advance_meter_id,
                    contract_id=str(meter.get("contract_id")),
                    default_gross_amount=contract_default_gross,
                )
            )
            if migration_result.get("migrated"):
                _LOGGER.warning(
                    "VerbrauchsMonitor: %s fehlerhafte historische Einspeisungs-Abschläge "
                    "auf den vertraglichen Bruttobetrag zurückgeführt (Zähler %s)",
                    migration_result["migrated"], self._advance_meter_id,
                )
                ledger = await self.hass.async_add_executor_job(load_data, self.hass)
        if user_input is not None:
            try:
                # Parse and validate the complete form before making any write.
                # A single database transaction prevents partial month updates.
                amounts = {}
                for month in months:
                    field_label = _month_field_label(month, self.hass)
                    amount = _parse_localized_amount(user_input[field_label])
                    if amount < 0:
                        raise InvalidOperation
                    amounts[month] = amount
                await self.hass.async_add_executor_job(partial(record_monthly_advances, self.hass,
                    meter_id=self._advance_meter_id, direction=self._advance_direction,
                    contract_id=str(meter.get("contract_id")), amounts=amounts))
            except (InvalidOperation, ValueError, TypeError, KeyError):
                return self.async_show_form(step_id="advance_months", data_schema=self._advance_month_schema(months, ledger), errors={"base": "invalid_advance_amount"})
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return await self.async_step_billing()
        return self.async_show_form(step_id="advance_months", data_schema=self._advance_month_schema(months, ledger))

    def _advance_month_schema(self, months, ledger):
        """Build the localized form schema for monthly advance values."""
        from .database import get_monthly_advance
        meter = next((m for m in self.config_entry.options.get("meters", []) if str(m.get("id")) == self._advance_meter_id and _active_meter(m)), None)
        if meter is None:
            return vol.Schema({})
        contract = next(c for c in self.config_entry.options.get("contracts", []) if c.get("id") == meter.get("contract_id"))
        if self._advance_direction == "consumption":
            from .pricing import gross_from_net
            default = gross_from_net(contract.get("monthly_advance", 0), contract.get("vat_rate", 19))
        else:
            # Feed-in monthly advances are stored net on the contract. The
            # monthly editor works with the actual payout amount (gross), just
            # like the consumption editor.
            from .pricing import gross_from_net
            default = gross_from_net(
                _feed_in_monthly_advance_net(contract),
                contract.get("vat_rate", 19),
            )
        fields = {}
        for month in months:
            value = get_monthly_advance(ledger, meter_id=self._advance_meter_id, direction=self._advance_direction, month=month, default=default)
            fields[vol.Required(_month_field_label(month, self.hass), default=format_amount_de(value))] = selector.TextSelector(selector.TextSelectorConfig())
        return vol.Schema(fields)

    async def async_step_billing_bookings(self, user_input=None):
        """Ask only for the action; all following inputs are action-specific."""
        if user_input is not None:
            action = user_input.get("action", "new")
            if action == "new":
                self._booking_edit_id = str(uuid.uuid4())
                self._booking_edit_data = {}
                return await self.async_step_booking_edit()
            if action in ("edit", "delete"):
                self._booking_action = action
                return await self.async_step_booking_select()
        return self.async_show_form(
            step_id="billing_bookings",
            data_schema=self._booking_action_schema(),
        )

    def _booking_action_schema(self):
        """Build the action-only first step of booking management."""
        actions = [
            {"value": "new", "label": self._labels("Neue Buchung anlegen", "Create booking")},
            {"value": "edit", "label": self._labels("Buchung bearbeiten", "Edit booking")},
            {"value": "delete", "label": self._labels("Buchung löschen", "Delete booking")},
        ]
        return vol.Schema({
            vol.Required("action", default="new"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=actions, mode=selector.SelectSelectorMode.DROPDOWN)
            )
        })

    async def async_step_booking_select(self, user_input=None):
        """Select an existing booking only after edit/delete was chosen."""
        from .database import load_data
        ledger = await self.hass.async_add_executor_job(load_data, self.hass)
        bookings = list(ledger.get("bookings", []))
        step_id = "booking_select_delete" if getattr(self, "_booking_action", "edit") == "delete" else "booking_select_edit"
        if not bookings:
            return self.async_abort(reason="no_bookings")
        if user_input is not None:
            selected = str(user_input.get("selected") or "")
            item = next((b for b in bookings if str(b.get("id")) == selected), None)
            if item is None:
                return self.async_show_form(
                    step_id=step_id,
                    data_schema=self._booking_select_schema(bookings),
                    errors={"base": "select_booking"},
                )
            if getattr(self, "_booking_action", "edit") == "delete":
                self._booking_delete_id = selected
                self._booking_delete_data = dict(item)
                return await self.async_step_booking_delete_confirm()
            self._booking_edit_id = selected
            self._booking_edit_data = dict(item)
            return await self.async_step_booking_edit()
        return self.async_show_form(
            step_id=step_id,
            data_schema=self._booking_select_schema(bookings),
        )

    async def async_step_booking_select_delete(self, user_input=None):
        """Continue the selected delete flow."""
        return await self.async_step_booking_select(user_input)

    async def async_step_booking_select_edit(self, user_input=None):
        """Continue the selected edit flow."""
        return await self.async_step_booking_select(user_input)

    def _booking_select_schema(self, bookings):
        """Build the booking selector for the previously selected action."""
        options = [
            {
                "value": str(b.get("id")),
                "label": (
                    f"{(str(b.get('date',''))[8:10] + '.' + str(b.get('date',''))[5:7] + '.' + str(b.get('date',''))[:4]) if len(str(b.get('date',''))) >= 10 else b.get('date','')}"
                    f" – {format_amount_de(b.get('amount', 0))} €"
                    f" – {self._labels('Zugeordnet' if b.get('status') == 'assigned' else 'Ungeklärt', 'Assigned' if b.get('status') == 'assigned' else 'Unresolved')}"
                    f" – {b.get('comment') or b.get('description','')}"
                ),
            }
            for b in bookings
        ]
        return vol.Schema({
            vol.Required("selected"): _select(options)
        })

    async def async_step_booking_delete_confirm(self, user_input=None):
        """Delete a selected booking only after an explicit confirmation."""
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self._booking_delete_confirmation({"base": "reset_confirmation_required"})
            from .database import load_data, save_data
            ledger = await self.hass.async_add_executor_job(load_data, self.hass)
            booking_id = str(getattr(self, "_booking_delete_id", ""))
            ledger["bookings"] = [
                item for item in ledger.get("bookings", [])
                if str(item.get("id")) != booking_id
            ]
            await self.hass.async_add_executor_job(save_data, self.hass, ledger)
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return await self.async_step_billing_bookings()
        return self._booking_delete_confirmation()

    def _booking_delete_confirmation(self, errors=None):
        item = getattr(self, "_booking_delete_data", {})
        label = (
            f"{item.get('date', '')} – {format_amount_de(item.get('amount', 0))} € – "
            f"{item.get('comment') or item.get('description', '')}"
        )
        return self.async_show_form(
            step_id="booking_delete_confirm",
            errors=errors,
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={"booking": label},
        )

    async def async_step_booking_edit(self, user_input=None):
        """Select and process an existing booking for editing or deletion."""
        data = getattr(self, "_booking_edit_data", {})
        if user_input is not None:
            try:
                amount = _parse_localized_amount(user_input.get("amount", "0"))
                booking_type = user_input.get("booking_type", "payment")
                from .ledger import validate_booking_amount
                amount = validate_booking_amount(booking_type=booking_type, amount=amount)
            except (InvalidOperation, ValueError, TypeError):
                return self.async_show_form(step_id="booking_edit", data_schema=self._booking_edit_schema(data), errors={"base": "invalid_amount"})
            meter = next((m for m in self.config_entry.options.get("meters", []) if m.get("id") == user_input.get("meter_id")), None)
            contract = next((c for c in self.config_entry.options.get("contracts", []) if c.get("id") == user_input.get("contract_id")), None)
            if meter is None or not _active_meter(meter) or contract is None or contract.get("id") != self._advance_change_contracts(meter).get(user_input.get("direction", "consumption"), {}).get("id"):
                return self.async_show_form(step_id="booking_edit", data_schema=self._booking_edit_schema(data), errors={"base": "invalid_assignment"})
            if user_input.get("direction") == "feed_in" and not meter.get("feed_in_entity"):
                return self.async_show_form(step_id="booking_edit", data_schema=self._booking_edit_schema(data), errors={"base": "invalid_assignment"})
            item = {**data, **user_input, "amount": amount, "id": self._booking_edit_id,
                    "description": user_input.get("comment", ""), "status": "assigned", "source": "manual"}
            from .database import add_booking
            try:
                await self.hass.async_add_executor_job(add_booking, self.hass, item)
            except Exception:
                _LOGGER.exception(
                    "VerbrauchsMonitor: Manuelle Buchung konnte nicht dauerhaft gespeichert werden "
                    "(booking_id=%s, meter_id=%s, direction=%s)",
                    self._booking_edit_id,
                    item.get("meter_id"),
                    item.get("direction"),
                )
                return self.async_show_form(
                    step_id="booking_edit",
                    data_schema=self._booking_edit_schema(data),
                    errors={"base": "save_failed"},
                )
            # Sensor attributes are loaded from the durable ledger at setup.
            # Reload immediately so the dashboard reflects the saved booking.
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return await self.async_step_billing_bookings()
        return self.async_show_form(step_id="booking_edit", data_schema=self._booking_edit_schema(data))

    def _booking_edit_schema(self, data=None):
        """Build the form schema for editing an existing booking."""
        data = data or {}
        meters = [m for m in self.config_entry.options.get("meters", []) if _active_meter(m)]
        meter_options = [{"value": m.get("id"), "label": f"{m.get('name','Zähler')} ({m.get('meter_number','')})"} for m in sorted(meters, key=_direction_order)]
        contracts = list(self.config_entry.options.get("contracts", []))
        contract_options = [{"value": c.get("id"), "label": f"{c.get('name','Vertrag')} ({c.get('contract_number','')})"} for c in sorted(contracts, key=_direction_order)]
        return vol.Schema({
            vol.Required("meter_id", default=data.get("meter_id") or (meter_options[0]["value"] if meter_options else "")): _select(meter_options),
            vol.Required("direction", default=data.get("direction", "consumption")): selector.SelectSelector(selector.SelectSelectorConfig(options=[{"value":"consumption","label":self._labels("Verbrauch","Consumption")},{"value":"feed_in","label":self._labels("Einspeisung","Feed-in")}], mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required("contract_id", default=data.get("contract_id") or (contract_options[0]["value"] if contract_options else "")): _select(contract_options),
            vol.Required("date", default=data.get("date") or ""): selector.DateSelector(),
            vol.Required("amount", default=str(data.get("amount", 0)).replace(".", ",")): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Optional("comment", default=data.get("comment", data.get("description", ""))): str,
            vol.Required("booking_type", default=data.get("booking_type", "payment")): selector.SelectSelector(selector.SelectSelectorConfig(options=[
                                {"value": "advance", "label": self._labels("Abschlagszahlung", "Regular advance payment")},
                                {"value": "payment", "label": self._labels("Sonderzahlung", "Additional payment")},
                {"value": "credit", "label": self._labels("Gutschrift", "Credit")},
                {"value": "extra_charge", "label": self._labels("Zusatzkosten", "Extra charge")},
                {"value": "correction", "label": self._labels("Korrektur", "Correction")},
                            ], mode=selector.SelectSelectorMode.DROPDOWN)),
        })

    def _database_size_kib(self, size):
        """Format the physical byte count as localized binary kilobytes."""
        value = format(Decimal(size or 0) / Decimal(1024), ".2f").rstrip("0").rstrip(".")
        return self._labels(value.replace(".", ","), value) + " KiB"

    async def async_step_database(self, user_input=None):
        """Show database information and offer explicit database actions."""
        from .database import database_path, status
        config_entries = self.hass.config_entries.async_entries(DOMAIN)
        details = await self.hass.async_add_executor_job(status, self.hass, config_entries)
        if details.get("status") == "ok":
            modified = details.get("last_modified")
            if modified:
                from homeassistant.util import dt as dt_util
                parsed_modified = dt_util.parse_datetime(str(modified))
                local_modified = dt_util.as_local(parsed_modified) if parsed_modified else None
                modified = local_modified.strftime("%d.%m.%Y, %H:%M:%S Uhr") if local_modified else str(modified)
            else:
                modified = self._labels("Noch keine Datenbankdatei vorhanden", "No database file yet")
            backup_modified = details.get("last_backup")
            if backup_modified:
                from homeassistant.util import dt as dt_util
                parsed_backup = dt_util.parse_datetime(str(backup_modified))
                local_backup = dt_util.as_local(parsed_backup) if parsed_backup else None
                backup_modified = local_backup.strftime("%d.%m.%Y, %H:%M:%S Uhr") if local_backup else str(backup_modified)
            else:
                backup_modified = self._labels("Noch keine Sicherung vorhanden", "No backup yet")
            active_names = details.get("active_meter_names", [])
            active_summary = ", ".join(active_names) if active_names else self._labels("Keine aktiven Stromzähler", "No active electricity meters")
            db_path = str(database_path(self.hass))
            info = (
                f"{self._labels('**Datenbank:**', '**Database:**')} {db_path}\n\n"
                f"Status: OK (SQLite: {details.get('integrity_check', 'unbekannt')})\n{self._labels('Dateigröße:', 'File size:')} {self._database_size_kib(details.get('size_bytes', 0))}\n"
                f"{self._labels('Schema-Version:', 'Schema version:')} {details.get('schema_version')}\n"
                f"{self._labels('Verträge:', 'Contracts:')} {details.get('contracts', 0)}\n"
                f"{self._labels('Zähler gesamt:', 'Meters total:')} {details.get('meters', 0)}\n{self._labels('Aktive Stromzähler:', 'Active electricity meters:')} {active_summary}\n"
                f"{self._labels('Zählerstände:', 'Meter readings:')} {details.get('meter_readings', 0)}\n"
                f"{self._labels('Buchungen:', 'Bookings:')} {details.get('bookings', 0)}\n"
                f"{self._labels('Lesekopfprofile', 'Reader profiles')}: {details.get('reader_profiles', 0)}\n\n"
                f"{self._labels('Letzte Änderung:', 'Last modified:')} {modified}\n"
                f"{self._labels('Letzte erfolgreiche Datensicherung:', 'Last successful backup:')} {backup_modified}\n"
                f"{self._labels('Sicherungsgröße:', 'Backup size:')} {self._database_size_kib(details.get('backup_size_bytes', 0))}"
            )
        else:
            info = f"Datenbankfehler: {details.get('message', 'Unbekannter Fehler')}"
        return self.async_show_menu(
            step_id="database",
            menu_options=["database_optimize", "database_backup", "database_reset", "database_back"],
            description_placeholders={"database_info": info, "feedback": getattr(self, "_database_feedback", "")},
        )

    async def async_step_database_backup(self, user_input=None):
        """Offer manual backup actions without touching automatic backups."""
        return self.async_show_menu(step_id="database_backup", menu_options=["database_backup_create", "database_backup_delete", "database_backup_back"])

    async def async_step_database_backup_back(self, user_input=None):
        return await self.async_step_database()

    async def async_step_database_backup_create(self, user_input=None):
        """Create and verify the snapshot off the HA event loop."""
        from .database import create_manual_backup
        if user_input is None:
            return self.async_show_form(step_id="database_backup_create", data_schema=vol.Schema({}))
        try:
            result = await self.hass.async_add_executor_job(create_manual_backup, self.hass)
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Manuelles Backup fehlgeschlagen")
            return self.async_show_form(step_id="database_backup_create", data_schema=vol.Schema({}), errors={"base": "database_error"})
        self._database_backup_result = result["path"] + " – " + str(result["size_bytes"]) + " Byte"
        return await self.async_step_database_backup_success()

    async def async_step_database_backup_delete(self, user_input=None):
        from .database import list_manual_backups
        names = await self.hass.async_add_executor_job(list_manual_backups, self.hass)
        selected = (user_input or {}).get("backup")
        if selected and selected in names:
            self._database_backup_selected = selected
            return await self.async_step_database_backup_delete_confirm()
        if not names:
            return self.async_show_form(step_id="database_backup_empty", data_schema=vol.Schema({}))
        return self.async_show_form(step_id="database_backup_delete", data_schema=vol.Schema({vol.Required("backup"): selector.SelectSelector(selector.SelectSelectorConfig(options=names, mode=selector.SelectSelectorMode.DROPDOWN))}), errors={"base": "backup_selection_invalid"} if user_input is not None else {})

    async def async_step_database_backup_empty(self, user_input=None):
        return await self.async_step_database_backup()

    async def async_step_database_backup_delete_confirm(self, user_input=None):
        from .database import delete_manual_backup
        selected = getattr(self, "_database_backup_selected", "")
        errors = {}
        if user_input is not None:
            if user_input.get("confirm") is not True:
                errors = {"base": "reset_confirmation_required"}
            else:
                try:
                    await self.hass.async_add_executor_job(delete_manual_backup, self.hass, selected)
                except Exception:
                    _LOGGER.exception("VerbrauchsMonitor: Manuelles Backup konnte nicht gelöscht werden")
                    errors = {"base": "database_error"}
                else:
                    self._database_backup_result = selected
                    self._database_backup_selected = None
                    return await self.async_step_database_backup_delete_success()
        return self.async_show_form(step_id="database_backup_delete_confirm", data_schema=self._reset_confirm_schema(), errors=errors, description_placeholders={"backup": selected})

    async def async_step_database_backup_success(self, user_input=None):
        if user_input is not None:
            return await self.async_step_database_backup()
        return self.async_show_form(step_id="database_backup_success", data_schema=vol.Schema({}), description_placeholders={"backup": self._database_backup_result})

    async def async_step_database_backup_delete_success(self, user_input=None):
        if user_input is not None:
            return await self.async_step_database_backup()
        return self.async_show_form(step_id="database_backup_delete_success", data_schema=vol.Schema({}), description_placeholders={"backup": self._database_backup_result})

    async def async_step_database_back(self, user_input=None):
        """Return from database information to the data-management menu."""
        return await self.async_step_data_management()

    async def async_step_database_optimize(self, user_input=None):
        """Run the requested local database optimization action."""
        if user_input is not None:
            try:
                from .database import optimize as optimize_database
                await self.hass.async_add_executor_job(optimize_database, self.hass)
                self._database_feedback = "Datenbank erfolgreich optimiert."
            except Exception:  # noqa: BLE001
                _LOGGER.exception("VerbrauchsMonitor: Datenbankoptimierung fehlgeschlagen")
                self._database_feedback = "Datenbankoptimierung fehlgeschlagen. Details stehen im Home-Assistant-Protokoll."
            return await self.async_step_database()
        return self.async_show_form(step_id="database_optimize", data_schema=vol.Schema({}))

    async def async_step_database_reset(self, user_input=None):
        """Present the available database reset scopes and their consequences."""
        self._reset_scopes = ["database"]
        return await self.async_step_database_reset_confirm()

    async def async_step_database_reset_confirm(self, user_input=None):
        """Require explicit confirmation before executing a destructive reset."""
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self.async_show_form(step_id="database_reset_confirm", data_schema=self._reset_confirm_schema(), errors={"base": "reset_confirmation_required"})
            from .database import reset_database
            try:
                await self.hass.async_add_executor_job(reset_database, self.hass)
                return await self.async_step_data_reset_success()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("VerbrauchsMonitor: Datenbankreset fehlgeschlagen")
                self._database_feedback = "Datenbankreset fehlgeschlagen. Details stehen im Home-Assistant-Protokoll."
            return await self.async_step_database()
        return self.async_show_form(step_id="database_reset_confirm", data_schema=self._reset_confirm_schema())

    async def async_step_data_management(self, user_input=None):
        """Navigate directly to reset scopes or database administration."""
        return self.async_show_menu(step_id="data_management", menu_options=["reset_data", "period_reset_history", "recorder_entities", "database", "data_management_back"])

    async def async_step_data_management_back(self, user_input=None):
        """Return from data management to the main management menu."""
        return await self.async_step_init()

    def _recorder_entity_groups(self) -> list[tuple[str, list[str]]]:
        """Return only integration-owned energy and annual-balance entities.

        External source entities and foreign integration entities are excluded.
        """
        from .naming import meter_entity_object_ids, slugify_meter_name
        consumption: list[str] = []
        feed_in: list[str] = []
        for meter in self.config_entry.options.get("meters", []):
            if not _active_meter(meter):
                continue
            name = str(meter.get("name") or meter.get("meter_name") or "Stromzähler")
            ids = meter_entity_object_ids(name)
            if meter.get("consumption_entity"):
                consumption.extend([
                    f"sensor.{ids['consumption_today']}",
                    f"sensor.{ids['consumption_month']}",
                    f"sensor.{ids['consumption_year']}",
                ])
                if meter.get("forecast_consumption_enabled", True):
                    consumption.append(f"sensor.verbrauchsmonitor_{slugify_meter_name(name)}_verbrauch_jahresbilanz_prognose")
            if meter.get("feed_in_entity"):
                feed_in.extend([
                    f"sensor.{ids['feed_in_today']}",
                    f"sensor.{ids['feed_in_month']}",
                    f"sensor.{ids['feed_in_year']}",
                ])
                if meter.get("forecast_feed_in_enabled", False):
                    feed_in.append(f"sensor.verbrauchsmonitor_{slugify_meter_name(name)}_einspeisung_jahresbilanz_prognose")
        # Canonical IDs are the fallback; respect user-renamed registry entities.
        try:
            from homeassistant.helpers import entity_registry as er
            registry = er.async_get(self.hass)
            actual = {}
            # Only use a known canonical-to-unique mapping; do not guess by display name.
            for meter in self.config_entry.options.get("meters", []):
                if not _active_meter(meter):
                    continue
                name = str(meter.get("name") or meter.get("meter_name") or "Stromzähler")
                slug = slugify_meter_name(name)
                mid = meter.get("id")
                ids = meter_entity_object_ids(name)
                for direction, suffix in (("consumption", "verbrauch"), ("feed_in", "einspeisung")):
                    pairs = [(ids[f"{direction}_{period}"], f"{mid}_{slug}_{direction}_{period}") for period in ("today", "month", "year")]
                    pairs.append((f"verbrauchsmonitor_{slug}_{suffix}_jahresbilanz_prognose", f"{mid}_{direction}_prognose_annual_balance"))
                    for canonical, unique in pairs:
                        entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique)
                        if entity_id:
                            actual[f"sensor.{canonical}"] = entity_id
            consumption = [actual.get(item, item) for item in consumption]
            feed_in = [actual.get(item, item) for item in feed_in]
        except (ImportError, AttributeError, TypeError):
            pass
        return [(label, list(dict.fromkeys(items))) for label, items in
                ((self._labels("Verbrauch", "Consumption"), consumption), (self._labels("Einspeisung", "Feed-in"), feed_in)) if items]

    def _recorder_entity_ids(self) -> list[str]:
        """Return the flattened list of integration-owned Recorder entities."""
        return [entity_id for _label, items in self._recorder_entity_groups() for entity_id in items]

    async def async_step_recorder_entities(self, user_input=None):
        """Choose the YAML indentation variant for Recorder entity lists."""
        return self.async_show_menu(
            step_id="recorder_entities",
            menu_options=["recorder_entities_plain", "recorder_entities_include", "recorder_entities_back"],
        )

    async def async_step_recorder_entities_back(self, user_input=None):
        """Return from Recorder entity formats to data management."""
        return await self.async_step_data_management()

    async def _show_recorder_entity_list(self, step_id: str, indent: str):
        """Show the agreed YAML fragment with real line breaks."""
        groups = self._recorder_entity_groups()
        lines = ["##", "########################", "##  VerbrauchsMonitor", "########################", "##"]
        for topic, entity_ids in groups:
            lines.append(f"      # note: {topic}")
            lines.extend(f"      - {entity_id}" for entity_id in entity_ids)
            lines.append("")
        lines.append("########################")
        content = "\n".join(lines)
        if step_id == "recorder_entities_plain":
            content = "\n".join(line[6:] if line.startswith("      ") else line for line in lines)
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({
                vol.Required("entities", default=content): selector.TextSelector(
                    selector.TextSelectorConfig(multiline=True)
                )
            }),
        )

    async def async_step_recorder_entities_plain(self, user_input=None):
        """Display entities without leading indentation for recorder.yaml."""
        if user_input is not None:
            return await self.async_step_recorder_entities()
        return await self._show_recorder_entity_list("recorder_entities_plain", "")

    async def async_step_recorder_entities_include(self, user_input=None):
        """Display entities as an include-ready YAML fragment."""
        if user_input is not None:
            return await self.async_step_recorder_entities()
        return await self._show_recorder_entity_list("recorder_entities_include", "  ")

    async def async_step_reset_data(self, user_input=None):
        """Select reset scopes without changing existing reset workflows."""
        if user_input is not None:
            selected = [key for key in ("contracts", "meters", "forecasts", "periods") if user_input.get(key)]
            if not selected:
                return self.async_show_form(step_id="reset_data", data_schema=self._reset_schema(), errors={"base": "reset_select_at_least_one"})
            self._reset_scopes = selected
            self._selected_period_resets = []
            self._selected_forecasts_for_reset = []
            self._period_reset_sources = {}
            self._period_reset_labels = {}
            if "periods" in selected:
                return await self.async_step_period_reset_select()
            if "forecasts" in selected:
                return await self.async_step_forecast_reset_select()
            return await self.async_step_data_management_confirm()
        return self.async_show_form(step_id="reset_data", data_schema=self._reset_schema())

    def _reset_schema(self):
        """Build the reset-scope selection schema."""
        return vol.Schema({
            vol.Optional("contracts", default=False): bool,
            vol.Optional("meters", default=False): bool,
            vol.Optional("forecasts", default=False): bool,
            vol.Optional("periods", default=False): bool,
        })

    async def async_step_period_reset_select(self, user_input=None):
        """Select meter and energy direction for a four-period counter reset."""
        choices = []
        self._period_reset_sources = {}
        self._period_reset_labels = {}
        for meter in self.config_entry.options.get("meters", []):
            if not _active_meter(meter):
                continue
            meter_id = str(meter.get("id") or "")
            name = str(meter.get("name") or meter.get("meter_name") or "Stromzähler")
            source = meter.get("consumption_entity")
            if meter_id and source:
                value = f"{meter_id}|consumption"
                choices.append({"value": value, "label": f"{name} – {self._labels('Verbrauch', 'Consumption')}"})
                self._period_reset_sources[value] = source
                self._period_reset_labels[value] = f"{name} – {self._labels('Verbrauch', 'Consumption')}"
            source = meter.get("feed_in_entity")
            if meter_id and source:
                value = f"{meter_id}|feed_in"
                choices.append({"value": value, "label": f"{name} – {self._labels('Einspeisung', 'Feed-in')}"})
                self._period_reset_sources[value] = source
                self._period_reset_labels[value] = f"{name} – {self._labels('Einspeisung', 'Feed-in')}"
        if user_input is not None:
            selected = list(user_input.get("selected_periods", []))
            if not selected:
                return self.async_show_form(step_id="period_reset_select", data_schema=self._period_reset_schema(choices), errors={"base": "reset_select_at_least_one"})
            valid = set(self._period_reset_sources)
            self._selected_period_resets = [value for value in selected if value in valid]
            if not self._selected_period_resets:
                return self.async_show_form(step_id="period_reset_select", data_schema=self._period_reset_schema(choices), errors={"base": "reset_select_at_least_one"})
            if "forecasts" in getattr(self, "_reset_scopes", []):
                return await self.async_step_forecast_reset_select()
            return await self.async_step_data_management_confirm()
        if not choices:
            return self.async_show_form(step_id="period_reset_select", data_schema=self._period_reset_schema([]), errors={"base": "reset_no_period_sources"})
        return self.async_show_form(step_id="period_reset_select", data_schema=self._period_reset_schema(choices))

    def _period_reset_schema(self, choices):
        """Render the meter/direction list as a multi-select checkbox list."""
        choices = sorted(choices, key=lambda item: item["value"].endswith("|feed_in"))
        return vol.Schema({vol.Required("selected_periods"): selector.SelectSelector(
            selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.LIST, multiple=True)
        )})

    async def _async_append_period_reset_history(self, record):
        """Append a durable, bounded audit record for each reset attempt."""
        store = Store(self.hass, 1, f"{DOMAIN}_period_reset_history")
        payload = await store.async_load() or {"entries": []}
        entries = payload.get("entries") if isinstance(payload, dict) else []
        if not isinstance(entries, list):
            entries = []
        record_id = record.get("id")
        if record_id:
            entries = [item for item in entries if not isinstance(item, dict) or item.get("id") != record_id]
        entries.append(record)
        await store.async_save({"entries": entries[-500:]})

    async def async_step_period_reset_history(self, user_input=None):
        """Show the persistent history of meter/direction period resets."""
        store = Store(self.hass, 1, f"{DOMAIN}_period_reset_history")
        payload = await store.async_load() or {"entries": []}
        entries = payload.get("entries", []) if isinstance(payload, dict) else []
        lines = []
        rows = []
        for item in reversed(entries[-100:] if isinstance(entries, list) else []):
            if not isinstance(item, dict):
                continue
            for selection in item.get("selections", []):
                if not isinstance(selection, dict):
                    continue
                rows.append({"created_at": item.get("created_at"), "meter": selection.get("meter_name"), "direction": selection.get("direction"), "status": item.get("status"), "reading": selection.get("baseline_reading")})
                lines.append(
                    f"{item.get('created_at', '–')} | {selection.get('meter_name', 'Stromzähler')} | "
                    f"{selection.get('direction_label', selection.get('direction', '–'))} | "
                    f"{item.get('status', '–')} | Zählerstand: {selection.get('baseline_reading', '–')} kWh"
                )
        content = "\n".join(lines) if lines else self._labels("Noch keine Rücksetzungen gespeichert.", "No resets recorded yet.")
        if user_input is not None:
            return await self.async_step_data_management()
        return self.async_show_form(
            step_id="period_reset_history",
            description_placeholders={"vm_history_rows": json.dumps(rows, ensure_ascii=False)},
            data_schema=vol.Schema({vol.Required("history", default=content): selector.TextSelector(selector.TextSelectorConfig(multiline=True))}),
        )

    async def _async_reset_period_stores(self):
        """Set all selected daily/weekly/monthly/yearly baselines to current readings.

        All sources are validated before the first Store write. The reset changes
        only the period baselines; it does not delete meter-change segments,
        contracts, bookings, tariffs, or billing history.
        """
        from datetime import timedelta
        now = dt_util.now()
        today = now.date()
        week_start = today - timedelta(days=today.weekday())
        period_keys = {
            "daily": today.isoformat(),
            "week": week_start.isoformat(),
            "month": today.replace(day=1).isoformat(),
            "year": today.replace(month=1, day=1).isoformat(),
        }
        prepared = []
        old_payloads = {}
        new_payloads = {}
        for selected in getattr(self, "_selected_period_resets", []):
            meter_id, direction = selected.split("|", 1)
            source = self._period_reset_sources.get(selected)
            state = self.hass.states.get(source) if source else None
            from .measurement_validation import reading_from_state
            normalized = reading_from_state(state)
            if normalized is None:
                raise ValueError(f"Ungültiger oder nicht verfügbarer Zählerstand: {source or meter_id}")
            reading = float(normalized)
            prepared.append((meter_id, direction, reading))

        for meter_id, direction, reading in prepared:
            stores = {
                f"verbrauchsmonitor_daily_{meter_id}_{direction}": {
                    "date": period_keys["daily"], "baseline": reading, "measurement_unit": "kWh",
                    "partial_day": True, "offset": 0.0, "last_current": reading,
                    "period_start_at": now.isoformat(), "last_reset_at": now.isoformat(),
                }
            }
            for period in ("week", "month", "year"):
                stores[f"verbrauchsmonitor_{period}_{meter_id}_{direction}"] = {
                    "period": period_keys[period], "baseline": reading, "measurement_unit": "kWh",
                    "partial": True, "offset": 0.0, "last_current": reading,
                    "period_start_at": now.isoformat(), "last_reset_at": now.isoformat(),
                }
            # Canonical physical-meter reset timestamp, independent of calendar rollovers.
            stores[f"verbrauchsmonitor_meter_reset_{meter_id}_{direction}"] = {
                "last_reset_at": now.isoformat(),
                "baseline_reading": reading,
                "meter_id": meter_id,
                "direction": direction,
                "source": "explicit_period_reset",
            }
            new_payloads.update(stores)

        # Capture the old state before writing so a storage error can roll back
        # every selected period store rather than leave a mixed reset state.
        for key in new_payloads:
            old_payloads[key] = await Store(self.hass, 1, key).async_load()
        # Keep a durable snapshot of the exact previous period stores. This is
        # stored in SQLite alongside the period baseline rows.
        backup_payload = {
            "created_at": now.isoformat(),
            "selected": list(getattr(self, "_selected_period_resets", [])),
            "stores": old_payloads,
        }
        await Store(self.hass, 1, f"{DOMAIN}_period_reset_backup").async_save(backup_payload)

        # Audit data contains the exact previous values and the shared new
        # baseline. A pending record is persisted before any reset write.
        record = {
            "id": str(uuid.uuid4()),
            "created_at": now.isoformat(),
            "status": "in_progress",
            "selections": [],
            "previous_period_stores": old_payloads,
        }
        meter_names = {str(m.get("id")): str(m.get("name") or m.get("meter_name") or "Stromzähler")
                       for m in self.config_entry.options.get("meters", [])}
        for meter_id, direction, reading in prepared:
            record["selections"].append({
                "meter_id": meter_id, "meter_name": meter_names.get(meter_id, "Stromzähler"),
                "direction": direction, "direction_label": "Verbrauch" if direction == "consumption" else "Einspeisung",
                "baseline_reading": reading,
            })
        await self._async_append_period_reset_history(record)

        written = []
        try:
            for key, payload in new_payloads.items():
                await Store(self.hass, 1, key).async_save(payload)
                written.append(key)
            record["status"] = "completed"
            await self._async_append_period_reset_history(record)
        except Exception:
            rollback_errors = []
            for key in reversed(written):
                store = Store(self.hass, 1, key)
                previous = old_payloads.get(key)
                try:
                    if previous is None:
                        await store.async_remove()
                    else:
                        await store.async_save(previous)
                except Exception as rollback_error:  # noqa: BLE001 - attempt every rollback independently
                    rollback_errors.append((key, rollback_error))
                    _LOGGER.exception("VerbrauchsMonitor: Rollback des Perioden-Stores %s fehlgeschlagen", key)
            record["status"] = "rollback_incomplete" if rollback_errors else "rolled_back"
            if rollback_errors:
                record["rollback_errors"] = [key for key, _error in rollback_errors]
            try:
                await self._async_append_period_reset_history(record)
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: Reset-Rollback konnte nicht in der Historie protokolliert werden")
            raise

    def _period_reset_dependency_text(self):
        """Describe real shared-source dependencies for the selected directions."""
        meters = list(self.config_entry.options.get("meters", []))
        selected = set(getattr(self, "_selected_period_resets", []))
        selected_sources = {
            self._period_reset_sources.get(value)
            for value in selected
            if self._period_reset_sources.get(value)
        }
        shared = []
        for source in sorted(selected_sources):
            users = []
            for meter in meters:
                meter_name = str(meter.get("name") or meter.get("meter_name") or "Stromzähler")
                if meter.get("consumption_entity") == source:
                    users.append(f"{meter_name} – {self._labels('Verbrauch', 'Consumption')}")
                if meter.get("feed_in_entity") == source:
                    users.append(f"{meter_name} – {self._labels('Einspeisung', 'Feed-in')}")
            if len(users) > 1:
                shared.append(f"{source}: {', '.join(users)}")
        if shared:
            return self._labels("Gemeinsam verwendete Messquellen erkannt: ", "Shared measurement sources detected: ") + "; ".join(shared) + self._labels(". Alle betroffenen logischen Zuordnungen müssen gemeinsam betrachtet werden.", ". Consider all affected logical assignments together.")
        return self._labels("Keine mehrfach zugeordneten Messquellen unter den ausgewählten Bereichen erkannt. Je Auswahl werden Tag, Woche, Monat und Jahr gemeinsam auf denselben aktuellen Quellzählerstand gesetzt. Der Periodenreset allein lässt Zählerstände, Zählerwechsel-Historie, Verträge, Tarife, Zahlungen und Abrechnungen unverändert.", "No shared sources detected among the selections. Day, week, month and year use the same current source reading as their baseline. The period reset alone preserves readings, meter exchange history, contracts, tariffs, payments and settlements.")

    async def async_step_forecast_reset_select(self, user_input=None):
        """Select exact meter/direction forecasts before the destructive confirmation."""
        meters = [m for m in self.config_entry.options.get("meters", []) if _active_meter(m)]
        choices = []
        for meter in meters:
            mid = str(meter.get("id"))
            # Reset selection covers every configured reading, regardless of
            # whether its forecast is currently enabled.
            if meter.get("consumption_entity") or "previous_consumption_reading" in meter:
                choices.append({"value": f"{mid}|consumption", "label": f"{meter.get('name', 'Stromzähler')} – {self._labels('Verbrauch', 'Consumption')}"})
            if meter.get("feed_in_entity") or "previous_feed_in_reading" in meter:
                choices.append({"value": f"{mid}|feed_in", "label": f"{meter.get('name', 'Stromzähler')} – {self._labels('Einspeisung', 'Feed-in')}"})
        choices.sort(key=lambda item: (not item["value"].endswith("|consumption"), item["label"]))
        if user_input is not None:
            selected_forecasts = [value for value in user_input.get("selected_forecasts", []) if value in {item["value"] for item in choices}]
            if not selected_forecasts:
                return self.async_show_form(step_id="forecast_reset_select", data_schema=self._forecast_reset_schema(choices), errors={"base": "reset_select_at_least_one"})
            self._selected_forecasts_for_reset = selected_forecasts
            return await self.async_step_data_management_confirm()
        if not choices:
            self._selected_forecasts_for_reset = []
            return await self.async_step_data_management_confirm()
        return self.async_show_form(step_id="forecast_reset_select", data_schema=self._forecast_reset_schema(choices))

    def _forecast_reset_schema(self, choices):
        """Build the selection schema for resetting forecast state."""
        return vol.Schema({vol.Required("selected_forecasts"): selector.SelectSelector(
            selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.LIST, multiple=True)
        )})

    async def async_step_data_management_confirm(self, user_input=None):
        """Confirm and execute the selected data-management operation."""
        scopes = list(getattr(self, "_reset_scopes", []))
        if not scopes or any(scope not in ("contracts", "meters", "forecasts", "periods") for scope in scopes):
            return await self.async_step_reset_data()
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self._reset_warning_form(scopes, {"base": "reset_confirmation_required"})
            from copy import deepcopy
            options = deepcopy(dict(self.config_entry.options))
            if "periods" in scopes:
                try:
                    await self._async_reset_period_stores()
                except ValueError as err:
                    _LOGGER.warning("VerbrauchsMonitor: Periodenreset abgebrochen: %s", err)
                    return self._reset_warning_form(scopes, {"base": "reset_period_source_unavailable"})
                except Exception:  # noqa: BLE001 - Store write failures are surfaced to the user.
                    _LOGGER.exception("VerbrauchsMonitor: Periodenreset konnte nicht gespeichert werden")
                    return self._reset_warning_form(scopes, {"base": "reset_period_write_failed"})
            if "contracts" in scopes:
                from .contract_reset import detach_contracts
                detach_contracts(options)
            if "meters" in scopes: options["meters"] = []
            if "forecasts" in scopes:
                # Reset only the selected meter/direction forecasts. Global
                # seasonal preferences are removed only when every active
                # forecast was selected; billing and payment data stay intact.
                selected_forecasts = set(getattr(self, "_selected_forecasts_for_reset", []))
                active_forecasts = set()
                for meter in options.get("meters", []):
                    mid = str(meter.get("id"))
                    if meter.get("forecast_consumption_enabled", True):
                        active_forecasts.add(f"{mid}|consumption")
                    if meter.get("feed_in_entity") and meter.get("forecast_feed_in_enabled", False):
                        active_forecasts.add(f"{mid}|feed_in")
                    if f"{mid}|consumption" in selected_forecasts:
                        meter["forecast_consumption_enabled"] = False
                    if f"{mid}|feed_in" in selected_forecasts:
                        meter["forecast_feed_in_enabled"] = False
                if active_forecasts and active_forecasts.issubset(selected_forecasts):
                    options.pop("forecast_season_mode", None)
                    options.pop("forecast_manual_season", None)
            # A changed options marker forces Home Assistant to reload the
            # config entry even when the user only reset Store-backed period
            # values and no visible option was edited. This recreates all
            # period sensor objects from the freshly written baselines.
            if "periods" in scopes:
                options["_period_reset_generation"] = dt_util.utcnow().isoformat()
            # Commit the validated reset without closing the options dialog.
            self.hass.config_entries.async_update_entry(self.config_entry, options=options)
            self._reset_scopes = []
            return await self.async_step_data_reset_success()
        return self._reset_warning_form(scopes)

    def _reset_warning_form(self, scopes, errors=None):
        """Explain exact selected scope, including dependencies and affected items."""
        opts = self.config_entry.options
        lines = []
        if "contracts" in scopes:
            names = ", ".join(str(c.get("name") or c.get("id")) for c in opts.get("contracts", [])) or "–"
            lines.append(self._labels("Vertragszuordnungen werden aufgehoben; bisherige Vertragsdaten bleiben historisch erhalten: ", "Contract assignments will be cleared; previous contract data is retained in history: ") + names)
        if "meters" in scopes:
            names = "\n".join(f"{m.get('name', '')} ({m.get('meter_number', '–')})" for m in opts.get("meters", [])) or "–"
            lines.append(self._labels("Alle Zählerkonfigurationen einschließlich vorbereiteter Zähler werden entfernt:\n", "All meter configurations including prepared replacements will be removed:\n") + names)
        if "forecasts" in scopes:
            selected = set(getattr(self, "_selected_forecasts_for_reset", []))
            names = [f"{m.get('name', '')} – {self._labels('Verbrauch','Consumption') if direction == 'consumption' else self._labels('Einspeisung','Feed-in')}" for m in opts.get("meters", []) for direction in ("consumption", "feed_in") if f"{m.get('id')}|{direction}" in selected]
            lines.append(self._labels("Ausgewählte Prognosen werden deaktiviert: ", "Selected forecasts will be disabled: ") + (", ".join(names) or "–"))
        if "periods" in scopes:
            names = ", ".join(getattr(self, "_period_reset_labels", {}).get(value, value.replace("|", " – ")) for value in getattr(self, "_selected_period_resets", [])) or "–"
            lines.append(self._labels("Tag, Woche, Monat und Jahr werden gemeinsam auf null gesetzt. Betroffene Zählerstände: ", "Day, week, month and year will be reset to zero together. Affected readings: ") + names)
            lines.append(self._period_reset_dependency_text())
            if "meters" in scopes:
                lines.append(self._labels("Hinweis: Der gleichzeitige Zählerreset entfernt auch die ausgewählten Zählerkonfigurationen.", "The simultaneous meter reset also removes the selected meter configurations."))
        lines.append(self._labels("Lesekopfprofile bleiben erhalten.", "Reader profiles are retained."))
        return self.async_show_form(step_id="data_management_confirm", data_schema=self._reset_confirm_schema(), errors=errors, description_placeholders={"details": "\n\n".join(lines)})

    async def async_step_data_reset_success(self, user_input=None):
        """Acknowledge a completed reset and return to the main menu."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="data_reset_success", data_schema=vol.Schema({}))

    def _reset_confirm_schema(self):
        """Build the explicit confirmation form for a reset operation."""
        return vol.Schema({vol.Required("confirm", default=False): bool})

    async def async_step_about(self, user_input=None):
        """Display informational metadata without changing stored options."""
        if user_input is not None:
            return self.async_show_menu(step_id="init", menu_options=["contracts", "meters", "meter_exchange_menu", "billing", "settlement", "forecast", "data_management", "about"])
        return self.async_show_form(
            step_id="about",
            data_schema=vol.Schema({}),
            description_placeholders={"version": RELEASE_VERSION, "revision": RELEASE_REVISION, "stage": RELEASE_STAGE},
        )

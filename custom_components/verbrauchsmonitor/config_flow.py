"""Central configuration flow for VerbrauchsMonitor."""
from __future__ import annotations
import uuid
import asyncio
import logging
from sqlite3 import Error as SQLiteError
from collections.abc import Mapping
from copy import deepcopy
import hashlib
import json
from functools import partial
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from .backup_gate import async_database_job
from .runtime_storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.helpers import selector
from .partner_validation import normalize_partner_name
from .navigation import install_navigation
from .settlement import (settlement_periods, settlement_sources, update_tariff_history, validate_contract_dates, contract_billing_directions,
                         billing_boundary, editable_billing_duration, MAX_BILLING_PERIOD_MONTHS)
from .const import (
    DOMAIN, RELEASE_VERSION, RELEASE_STAGE, RELEASE_REVISION,
    CONFIG_ENTRY_VERSION, CONFIG_ENTRY_MINOR_VERSION,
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


class _BillingFormSchema(vol.Schema):
    """Keep deliberate clearing of optional date fields across native validation."""

    def with_visible_schema(self, schema):
        return type(self)(schema.schema)

    def __call__(self, data):
        if not isinstance(data, dict):
            return super().__call__(data)
        optional = {str(getattr(key, "schema", key)) for key in self.schema if isinstance(key, vol.Optional)}
        cleared = {key for key in ("contract_end", "billing_period_start", "invoice_date")
                   if key in optional and key in data and data[key] in (None, "")}
        validated = super().__call__({key: value for key, value in data.items() if key not in cleared})
        return {**validated, **dict.fromkeys(cleared, "")}


def _combined_meter_errors(values):
    """Require one counter/power pair; never activate a power-only billing area."""
    directions = ("consumption", "feed_in")
    from .manual_source import manual_direction
    if not any(values.get(f"{d}_entity") and (values.get(f"{d}_power_entity") or manual_direction(values,d)) for d in directions):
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


_NO_SETTLEMENT = "__vm_no_settlement__"


def _settlement_created_order(record):
    """Sort by creation instant, then global sequence; tolerate legacy archives."""
    number = str(record.get("settlement_number") or "")
    parts = number.rsplit("-", 2)
    try:
        sequence = int(parts[-1])
    except (ValueError, IndexError):
        sequence = -1
    try:
        created = datetime.fromisoformat(str(record.get("created_at") or ""))
    except (ValueError, TypeError):
        try:
            created = datetime.strptime(parts[-2], "%Y%m%d")
        except (ValueError, IndexError):
            created = datetime.min
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created.astimezone(timezone.utc), sequence, number, str(record.get("id") or "")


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
    """Create a Home Assistant-compatible numeric BOX selector.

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
    bounds = {"min": minimum, **({"max": maximum} if maximum is not None else {})}
    return selector.NumberSelector(selector.NumberSelectorConfig(**bounds, step=step, mode=selector.NumberSelectorMode.BOX))


def _parse_localized_decimal(value):
    """Strictly parse supported decimal notation; never repair malformed grouping."""
    import re
    if value is None or isinstance(value, bool):
        raise InvalidOperation
    if isinstance(value, (int, float, Decimal)):
        parsed = Decimal(str(value))
    else:
        text = str(value).strip().replace("\u00a0", " ").replace("\u202f", " ")
        if re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]+)?", text):
            text = text.replace(",", ".")
        elif re.fullmatch(r"[+-]?[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+", text):
            text = text.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]+)?", text):
            text = text.replace(" ", "").replace(",", ".")
        else:
            raise InvalidOperation
        parsed = Decimal(text)
    if not parsed.is_finite():
        raise InvalidOperation
    return parsed


def _parse_localized_meter_reading(value):
    """Accept only finite, nonnegative readings in the supported precision."""
    parsed = _parse_localized_decimal(value)
    if parsed < 0 or max(0, -parsed.as_tuple().exponent) > 6:
        raise InvalidOperation
    converted = float(parsed)
    if Decimal(str(converted)) != parsed:
        raise InvalidOperation
    return converted


def _parse_tariff_input(value):
    """Parse a tariff with up to six decimals."""
    parsed = _parse_localized_decimal(0 if value is None else value)
    if parsed < 0 or max(0, -parsed.as_tuple().exponent) > 6:
        raise InvalidOperation
    converted = float(parsed)
    if Decimal(str(converted)) != parsed:
        raise InvalidOperation
    return converted


def _parse_localized_amount(value):
    """Parse a monetary value without silently altering invalid grouping."""
    parsed = _parse_localized_decimal(0 if value is None else value)
    converted = float(parsed)
    if Decimal(str(converted)) != parsed:
        raise InvalidOperation
    return converted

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
            if direction in contract_billing_directions(item):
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
            vol.Optional("service_location", default=(selected.get("service_location", "") if selected else "")): str,
        }
        for key in ("contract_start", "contract_end"):
            default = _date_default(selected.get(key)) if selected else None
            fields[vol.Optional(key, default=default) if default else vol.Optional(key)] = selector.DateSelector(selector.DateSelectorConfig())
        fields[vol.Required("billing_period_months", default=int(_float_default(selected.get("billing_period_months"), 12) if selected else 12))] = _num(1, MAX_BILLING_PERIOD_MONTHS, 1)
        billing_start = _date_default(selected.get("billing_period_start") or selected.get("billing_start")) if selected else None
        fields[vol.Optional("billing_period_start", default=billing_start) if billing_start else vol.Optional("billing_period_start")] = selector.DateSelector(selector.DateSelectorConfig())
        fields.update({
            vol.Required("vat_rate", default=_float_default(selected.get("vat_rate"), 19) if selected else 19): _num(0, 100, 0.1),
            vol.Required("base_price_net", default=_display_default(selected.get("base_price_net" if is_consumption else "feed_in_base_price_net"), bool(selected.get("base_price_includes_vat", False))) if selected else 0): _num(0, None, 0.01),
            vol.Required("base_price_includes_vat", default=bool(selected.get("base_price_includes_vat", False)) if selected else False): bool,
            vol.Required(
                "purchase_price_net" if is_consumption else "feed_in_price_net",
                default=_tariff_default(_display_default(selected.get("purchase_price_net" if is_consumption else "feed_in_price_net"), bool(selected.get("purchase_price_includes_vat" if is_consumption else "feed_in_price_includes_vat", not is_consumption))) if selected else 0),
            ): str,
            vol.Required("purchase_price_includes_vat" if is_consumption else "feed_in_price_includes_vat", default=bool(selected.get("purchase_price_includes_vat" if is_consumption else "feed_in_price_includes_vat", False)) if selected else False): bool,
            vol.Required("monthly_advance" if is_consumption else "feed_in_monthly_advance", default=_display_default(selected.get("monthly_advance" if is_consumption else "feed_in_monthly_advance"), bool(selected.get("monthly_advance_includes_vat", False))) if selected else 0): _num(0, None, 0.01),
            vol.Required("monthly_advance_includes_vat", default=bool(selected.get("monthly_advance_includes_vat", False)) if selected else False): bool,
        })
        return _BillingFormSchema(fields)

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
        # Do not rely on selector limits for validation. A BOX without a
        # maximum accepts values beyond the old artificial amount ceiling.
        try:
            values = dict(values)
            if validate_contract_dates(values):
                raise ValueError('Invalid contract period dates')
            months = editable_billing_duration(values)
            anchor = values.get('billing_period_start') or values.get('contract_start')
            if anchor:
                billing_boundary(date.fromisoformat(str(anchor)), months)
            for field in ('base_price_net', 'monthly_advance', 'feed_in_monthly_advance'):
                if field in values:
                    values[field] = _parse_localized_amount(values[field])
                    if values[field] < 0:
                        raise ValueError('Invalid negative monetary value')
            vat = _parse_localized_amount(values.get('vat_rate', 19))
            if not 0 <= vat <= 100:
                raise ValueError('Invalid tax rate')
        except (ValueError, TypeError, ArithmeticError):
            return None
        partner_id = self._setup_data.get("partner_id")
        from .contract_identity import allocate
        contract_id = allocate(self._setup_data, extra=getattr(self, "_setup_reserved_contract_ids", ()))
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
            "service_location": str(values.get("service_location") or "").strip(),
            "contract_partner_id": partner_id,
            "contract_type": direction,
            "primary_billing_type": direction,
            "vat_rate": vat,
            "billing_period_months": months,
            "base_price_net": float(values.get("base_price_net", 0)),
        }
        if values.get("contract_start"):
            contract["contract_start"] = values["contract_start"]
        if values.get("contract_end"):
            contract["contract_end"] = values["contract_end"]
        if values.get("billing_period_start"):
            contract["billing_period_start"] = values["billing_period_start"]
            contract["billing_start"] = values["billing_period_start"]
        vat_factor = Decimal(1) + Decimal(str(contract["vat_rate"])) / Decimal(100)
        def _wizard_net_value(value, includes_vat):
            amount = Decimal(str(value if value not in (None, "") else 0))
            net = amount / vat_factor if includes_vat else amount
            return float(net.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP))
        try:
            contract["base_price_net"] = _wizard_net_value(values.get("base_price_net", 0), values.get("base_price_includes_vat", False))
            contract["base_price_includes_vat"] = bool(values.get("base_price_includes_vat", False))
            contract["monthly_advance_includes_vat"] = bool(values.get("monthly_advance_includes_vat", False))
            if is_consumption:
                contract["purchase_price_net"] = _wizard_net_value(values.get("purchase_price_net", 0), values.get("purchase_price_includes_vat", False))
                contract["purchase_price_includes_vat"] = bool(values.get("purchase_price_includes_vat", False))
                contract["monthly_advance"] = _wizard_net_value(values.get("monthly_advance", 0), values.get("monthly_advance_includes_vat", False))
            else:
                contract["feed_in_base_price_net"] = contract["base_price_net"]
                contract["base_price_net"] = 0.0
                contract["feed_in_price_net"] = _wizard_net_value(values.get("feed_in_price_net", 0), values.get("feed_in_price_includes_vat", False))
                contract["feed_in_price_includes_vat"] = bool(values.get("feed_in_price_includes_vat", False))
                contract["feed_in_monthly_advance"] = _wizard_net_value(values.get("feed_in_monthly_advance", 0), values.get("monthly_advance_includes_vat", False))
        except (ValueError, TypeError, ArithmeticError):
            return None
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
            if not selected_id:
                errors = validate_contract_dates(values)
                if errors:
                    return self.async_show_form(step_id="setup_contract_consumption", data_schema=self._setup_contract_schema("consumption"), errors=errors)
            if self._setup_add_contract("consumption", values) is None:
                return self.async_show_form(step_id="setup_contract_consumption", data_schema=self._setup_contract_schema("consumption", selected_id), errors={"base": "invalid_contract"})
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
            if not selected_id:
                errors = validate_contract_dates(values)
                if errors:
                    return self.async_show_form(step_id="setup_contract_feed_in", data_schema=self._setup_contract_schema("feed_in"), errors=errors)
            if self._setup_add_contract("feed_in", values) is None:
                return self.async_show_form(step_id="setup_contract_feed_in", data_schema=self._setup_contract_schema("feed_in", selected_id), errors={"base": "invalid_contract"})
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
                step_id in ("setup_meter", "setup_meter_manual") or "deferred_direction_contracts" in getattr(self, "_meter_edit_data", {})
            ):
                kwargs["description_placeholders"]["vm_combined_meter"] = "1"
        if step_id in ("setup_meter", "setup_meter_manual"):
            kwargs.setdefault("description_placeholders", {})["vm_acquisition"] = getattr(self, "_setup_acquisition", "automatic")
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
            profiles = await async_database_job(self.hass, load_reader_profiles, self.hass)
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
        from .manual_source import manual_direction
        return [key for key in PICKER_FIELDS if values.get(key) and not any(key == f"{d}_entity" and manual_direction(values,d) for d in ("consumption","feed_in")) and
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
        from .manual_source import is_manual_source
        selected = {item.get(key) for key in ("consumption_entity", "feed_in_entity") if item.get(key) and not is_manual_source(item.get(key))}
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
            mode_flag = "auto" if getattr(self, "_setup_acquisition", "automatic") == "manual" else "manual"
            fields[vol.Optional(f"consumption_{mode_flag}", default=False)] = bool
            fields[vol.Optional("consumption_entity")] = _entity()
            fields[vol.Optional("previous_consumption_reading", default="")] = selector.TextSelector(selector.TextSelectorConfig())
            fields[vol.Optional("consumption_power_entity")] = _entity()
        if spec in ("both", "feed_in"):
            mode_flag = "auto" if getattr(self, "_setup_acquisition", "automatic") == "manual" else "manual"
            fields[vol.Optional(f"feed_in_{mode_flag}", default=False)] = bool
            fields[vol.Optional("feed_in_entity")] = _entity()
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
        step_id = "setup_meter_manual" if getattr(self, "_setup_acquisition", "automatic") == "manual" else "setup_meter"
        if user_input is not None:
            name = str(user_input.get("name", "")).strip()
            if not name:
                return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, bool(self._setup_data.get("exchange_prepared", False))), errors={"base": "required_meter_name"})
            exchange_prepared = bool(self._setup_data.get("exchange_prepared", False))
            number = str(user_input.get("meter_number") or "").strip()
            if not number:
                return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, exchange_prepared), errors={"meter_number": "required"})
            # The acquisition checkbox is authoritative. Hidden draft sensor
            # fields are deliberately ignored, not written to the configuration.
            user_input = dict(user_input)
            if not exchange_prepared:
                for direction in ("consumption", "feed_in") if spec == "both" else (spec,):
                    if getattr(self, "_setup_acquisition", "automatic") == "manual":
                        user_input[f"{direction}_manual"] = not user_input.pop(f"{direction}_auto", False)
                    if user_input.get(f"{direction}_manual"):
                        user_input.pop(f"{direction}_entity", None)
                        user_input.pop(f"{direction}_power_entity", None)
            item = {
                "id": str(uuid.uuid4()),
                "name": name,
                "meter_number": str(user_input.get("meter_number", "")).strip(),
                "measurement_directions": list(spec_directions := (["consumption", "feed_in"] if spec == "both" else [spec])),
                "meter_status": "tausch_vorbereitet" if exchange_prepared else "aktiv",
                "exchange_prepared": exchange_prepared,
                **({"billing_scope": "meter"} if not exchange_prepared else {}),
                **({"replacement_for_meter_id": self._setup_data.get("replacement_for_meter_id")} if exchange_prepared else {}),
            }
            if not exchange_prepared:
                item.update(user_input)
                item.update(name=name, meter_number=number)
                from .manual_source import stage_manual_meter
                try:
                    raw = dict(user_input)
                    for d in spec_directions:
                        item[f"{d}_contract_id"] = self._setup_data.get(f"{d}_contract_id")
                        if raw.get(f"{d}_manual"):
                            raw[f"previous_{d}_reading"] = _parse_localized_meter_reading(raw.get(f"previous_{d}_reading"))
                    if any(raw.get(f"{d}_manual") for d in spec_directions):
                        stage_manual_meter(item, spec_directions, self._setup_data["contracts"], dt_util.now(), raw)
                    else:
                        from .manual_source import is_manual_source
                        if any(is_manual_source(raw.get(f"{d}_entity")) for d in spec_directions):
                            raise ValueError("Reserved source")
                    if spec != "both" and not item.get(f"{spec}_entity"):
                        raise ValueError("Missing source")
                    for d in spec_directions:
                        item.pop(f"{d}_manual", None)
                except (InvalidOperation, ValueError, TypeError, KeyError):
                    return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec), errors={"base":"manual_source_invalid"})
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
                            for key in (f"{direction}_entity", f"{direction}_power_entity", f"previous_{direction}_reading",f"{direction}_contract_id"):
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
            if not exchange_prepared:
                # This is the first proven association of the configured source,
                # not an assertion about the physical meter's earlier lifetime.
                for d in spec_directions:
                    if item.get(f"{d}_entity"):
                        item[f"{d}_source_associated_at"] = dt_util.now().isoformat()
            self._setup_data["meters"].append(item)
            index += 1
            self._setup_data["meter_index"] = index
            if index < len(specs):
                return await self.async_step_setup_meter()
            return await self.async_step_setup_summary()
        return await self._show_reader_form(step_id=step_id, data_schema=self._setup_meter_schema(spec, bool(self._setup_data.get("exchange_prepared", False))))

    async def async_step_setup_meter_manual(self, user_input=None):
        """Localized step ID; use exactly the same schema and save path."""
        return await self.async_step_setup_meter(user_input)

    async def async_step_setup_summary(self, user_input=None):
        """Read-only summary; the only write occurs after Fertigstellen."""
        if user_input is not None:
            if not getattr(self, "_setup_existing_entry", False) and self.hass.config_entries.async_entries(DOMAIN):
                return self.async_abort(reason="already_configured")
            staged = {key: value for key, value in self._setup_data.items() if key not in ("needs_consumption", "needs_feed_in", "meter_index", "meter_specs", "meter_mode")}
            if getattr(self, "_setup_existing_entry", False):
                # Preserve all existing records; only append newly staged IDs.
                current = dict(self.config_entry.options)
                from .contract_identity import used_ids
                initial_ids = getattr(self, "_setup_original_contract_ids", {str(c["id"]) for c in current.get("contracts", []) if c.get("id")})
                new_ids = {str(c["id"]) for c in staged.get("contracts", []) if c.get("id")} - initial_ids
                if new_ids & used_ids(current):
                    return self.async_abort(reason="exchange_preview_stale")
                merged = {"contract_id_history": sorted(used_ids(current) | new_ids)}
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
                    from .assignment_history import validate_ordinary_assignment_update
                    try:
                        validate_ordinary_assignment_update(current, {**current, **merged})
                    except (ValueError, KeyError, TypeError):
                        return self.async_abort(reason="assignment_locked")
                    candidate = next((item for item in merged["meters"] if str(item.get("id")) not in existing_ids and item.get("exchange_prepared")), None)
                    if candidate is None:
                        return self.async_abort(reason="exchange_preview_stale")
                    self.hass.config_entries.async_update_entry(self.config_entry, options={**current, **merged})
                    self._setup_replacement_number = candidate["meter_number"]
                    return await self.async_step_setup_exchange_success()
                return await self._save(**merged)
            from .contract_identity import used_ids
            staged["contract_id_history"] = sorted(used_ids(staged))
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
    VERSION = CONFIG_ENTRY_VERSION
    MINOR_VERSION = CONFIG_ENTRY_MINOR_VERSION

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
        return self.async_show_menu(step_id="init", menu_options=["contracts", "meter_type", "billing", "settlement", "forecast", "data_management", "about"])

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
            self._setup_acquisition = "automatic"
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
            if user_input["setup_action"] not in ("new", "new_manual", "exchange"):
                return self.async_show_form(step_id="setup_wizard", data_schema=self._setup_wizard_schema(), errors={"base": "invalid_setup_direction"})
            self._setup_acquisition = "manual" if user_input["setup_action"] == "new_manual" else "automatic"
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
            from .contract_identity import used_ids
            self._setup_reserved_contract_ids = sorted(used_ids(options))
            self._setup_original_contract_ids = {str(c["id"]) for c in options.get("contracts", []) if c.get("id")}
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
            {"value": "new", "label": self._labels("Neuen Stromzähler einrichten – Automatische Zählerablesung", "Configure a new electricity meter – Automatic reading")},
            {"value": "new_manual", "label": self._labels("Neuen Stromzähler einrichten – Manuelle Zählerablesung", "Configure a new electricity meter – Manual reading")},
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
        from .assignment_history import validate_ordinary_assignment_update
        try:
            validate_ordinary_assignment_update(self.config_entry.options, options)
            previous = {str(m.get('id')):m for m in self.config_entry.options.get('meters', [])}
            for m in options.get('meters', []):
                old = previous.get(str(m.get('id')))
                if old and any(m.get(k)!=old.get(k) for k in ('physical_registers','source_transition_events')):
                    raise ValueError('Protected register history')
        except (ValueError, KeyError, TypeError):
            return self.async_abort(reason="assignment_locked")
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
        if not contracts and not self.config_entry.options.get("retired_contracts") and user_input is None:
            self._contract_action = "new"
            self._contract_edit_id = None
            self._contract_edit_data = {}
            self._contract_prices_direction_selected = False
            return await self.async_step_contract_wizard_identity()
        if user_input is not None:
            action = user_input.get("action", "new")
            self._contract_action = action
            if action == "new":
                self._contract_edit_id = None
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
        if self.config_entry.options.get("contracts"):
            actions[2:2] = [
                {"value":"correct","label":self._labels("Tarifdaten korrigieren","Correct tariff data")},
                {"value":"duplicate","label":self._labels("Vertrag duplizieren","Duplicate contract")},
            ]
        return vol.Schema({vol.Required("action", default="new"): selector.SelectSelector(
            selector.SelectSelectorConfig(options=actions, mode=selector.SelectSelectorMode.DROPDOWN)
        )})

    async def async_step_contract_select(self, user_input=None):
        """Select the contract for the previously chosen edit/delete action."""
        contracts = list(self.config_entry.options.get("contracts", []))
        action = getattr(self, "_contract_action", None)
        if action == "delete":
            active = {str(c.get("id")) for c in contracts}
            contracts.extend({**c, "_archived_display": True} for c in self.config_entry.options.get("retired_contracts", []) if str(c.get("id")) not in active)
        if action not in ("edit", "delete", "correct", "duplicate"):
            return await self.async_step_contracts()
        if not contracts:
            return self.async_abort(reason="no_contracts")
        description = self._labels("Wähle den Vertrag aus, den du bearbeiten möchtest.", "Select the contract you want to edit.") if action == "edit" else self._labels("Wähle den Vertrag aus, den du löschen möchtest.", "Select the contract you want to delete.")
        if action == "correct":
            description = self._labels("Wähle den Vertrag für die Tarifkorrektur.","Select the contract for tariff correction.")
        elif action == "duplicate":
            description = self._labels("Wähle die Vorlage für den neuen Vertrag.","Select the template for the new contract.")
        if user_input is not None:
            selected = user_input.get("selected")
            if not selected or not any(c.get("id") == selected for c in contracts):
                return self.async_show_form(step_id="contract_select", data_schema=self._contract_selection_schema(contracts), description_placeholders={"action_description": description}, errors={"base": "select_contract"})
            if action == "delete":
                self._contract_delete_id = selected
                return await self.async_step_contract_delete_mode()
            source = next(c for c in contracts if c.get("id") == selected)
            if action == "correct":
                self._contract_correction_before = deepcopy(dict(self.config_entry.options))
                self._contract_correction_source = deepcopy(source)
                self._contract_correction_id = None
                return await self.async_step_contract_tariff_period()
            if action == "duplicate":
                from .contract_identity import clone_defaults
                self._contract_edit_id = None
                self._contract_edit_data = clone_defaults(source, self.config_entry.options, self._labels(True,False))
            else:
                self._contract_edit_id = selected
                self._contract_edit_data = dict(source)
            self._contract_prices_direction_selected = False
            return await self.async_step_contract_wizard_identity()
        return self.async_show_form(step_id="contract_select", data_schema=self._contract_selection_schema(contracts), description_placeholders={"action_description": description})

    def _contract_selection_schema(self, contracts):
        """Build the selector schema for choosing an existing contract."""
        opts = [{"value": c["id"], "label": f'{c.get("name", self._labels("Vertrag", "Contract"))} ({c.get("contract_number", "")})' + (self._labels(" (archiviert)", " (archived)") if c.get("_archived_display") else "")} for c in sorted(contracts, key=_direction_order)]
        if getattr(self,"_contract_action",None) in ("correct","duplicate"):
            opts.insert(0, {"value":"__vm_no_selection__", "label":self._labels("Bitte Vertrag auswählen", "Please select a contract")})
            marker = vol.Required("selected", default="__vm_no_selection__")
        else:
            marker = vol.Required("selected", default=opts[0]["value"])
        return vol.Schema({marker: _select(opts)})

    async def async_step_contract_tariff_period(self, user_input=None):
        """One dropdown of current and past billing periods for the selected contract."""
        from .tariff_correction import periods
        try:
            available = periods(self._contract_correction_source, dt_util.now().date())
        except (ValueError, TypeError, ArithmeticError):
            available = []
        choices = [{"value":a.isoformat()+"|"+b.isoformat(),
                    "label":self._labels(a.strftime("%d.%m.%Y")+" – "+b.strftime("%d.%m.%Y"),a.isoformat()+" – "+b.isoformat())} for a,b in available]
        if not choices:
            return self.async_abort(reason="no_settlements")
        if user_input and user_input.get("period") in {c["value"] for c in choices}:
            self._contract_correction_period = user_input["period"].split("|")
            return await self.async_step_contract_tariff_segments()
        return self.async_show_form(step_id="contract_tariff_period",
                                    data_schema=vol.Schema({vol.Required("period", default="__vm_no_selection__"):_select([{"value":"__vm_no_selection__","label":self._labels("Bitte Abrechnungszeitraum auswählen","Please select a billing period")},*choices])}), errors={"base":"invalid_billing_period"} if user_input is not None else {})

    def _contract_tariff_date_label(self, start, end):
        from .media import long_date
        german=self._labels(True,False)
        return long_date(date.fromisoformat(str(start)),german)+" – "+long_date(date.fromisoformat(str(end)),german)

    async def async_step_contract_tariff_segments(self, user_input=None):
        """Choose individual uniform tariff spans."""
        from datetime import timedelta
        from .tariff_correction import segments, fields_for, value_at, price_basis
        start,end = self._contract_correction_period
        contract = self._contract_correction_source
        try:
            spans = list(segments(contract,date.fromisoformat(start),date.fromisoformat(end)))
        except (ValueError,TypeError,ArithmeticError):
            return self.async_abort(reason="tariff_correction_evidence")
        choices = []
        pages = {}
        for a,b,row in spans:
            first,last = a.isoformat(),(b-timedelta(days=1)).isoformat()
            key = first+"|"+last
            pages[key] = (first,last)
            choices.append({"value":key,"label":self._contract_tariff_date_label(first,last)})
        schema=vol.Schema({vol.Required("segments", default=[]):selector.SelectSelector(selector.SelectSelectorConfig(
            options=choices,mode=selector.SelectSelectorMode.DROPDOWN,multiple=True,custom_value=False))})
        if user_input is not None:
            chosen=user_input.get("segments",[])
            if not isinstance(chosen,list) or not chosen or len(set(chosen))!=len(chosen) or set(chosen)-set(pages):
                return self.async_show_form(step_id="contract_tariff_segments",data_schema=schema,errors={"base":"tariff_select_segments"})
            self._contract_correction_pages=[pages[k] for k in sorted(chosen)]
            self._contract_correction_index=0
            self._contract_correction_edits=[]
            return await self.async_step_contract_tariff_fields()
        return self.async_show_form(step_id="contract_tariff_segments",data_schema=schema)

    def _contract_tariff_label(self,key):
        labels={
            "vat_rate":("Mehrwertsteuer (%)","VAT (%)"),
            "purchase_price_net":("Arbeitspreis (ct/kWh)","Energy price (ct/kWh)"),
            "base_price_net":("Grundpreis (€/Jahr)","Annual base price (€/year)"),
            "feed_in_price_net":("Einspeisevergütung (ct/kWh)","Feed-in tariff (ct/kWh)"),
            "feed_in_base_price_net":("Grundpreis Einspeisung (€/Jahr)","Annual feed-in base price (€/year)"),
        }
        return self._labels(*labels[key])

    def _contract_tariff_page(self):
        a,b=self._contract_correction_pages[self._contract_correction_index]
        return {"period":self._contract_tariff_date_label(a,b),
                "page":str(self._contract_correction_index+1),
                "pages":str(len(self._contract_correction_pages))}

    async def async_step_contract_tariff_fields(self,user_input=None):
        """Select price types explicitly; unchanged types are never overwritten."""
        from .tariff_correction import fields_for
        allowed=fields_for(self._contract_correction_source)
        schema=vol.Schema({vol.Required("price_fields", default=[]):selector.SelectSelector(selector.SelectSelectorConfig(
            options=[{"value":k,"label":self._contract_tariff_label(k)} for k in allowed],
            mode=selector.SelectSelectorMode.DROPDOWN,multiple=True,custom_value=False))})
        if user_input is not None:
            fields=user_input.get("price_fields",[])
            if not isinstance(fields,list) or not fields or set(fields)-set(allowed) or len(set(fields))!=len(fields):
                return self.async_show_form(step_id="contract_tariff_fields",data_schema=schema,
                    description_placeholders=self._contract_tariff_page(),errors={"base":"invalid_tariff"})
            self._contract_correction_fields=[k for k in allowed if k in fields]
            return await self.async_step_contract_tariff_values()
        return self.async_show_form(step_id="contract_tariff_fields",data_schema=schema,description_placeholders=self._contract_tariff_page())

    async def async_step_contract_tariff_values(self,user_input=None):
        """One page per selected time span; native back navigation keeps the draft."""
        from .tariff_correction import segments, value_at, price_basis, entered_net
        start,end=self._contract_correction_pages[self._contract_correction_index]
        contract=self._contract_correction_source
        spans=segments(contract,date.fromisoformat(start),date.fromisoformat(end))
        fields={}
        draft=user_input or {}
        for field,val in (("correction_start",start),("correction_end",end)):
            fields[vol.Required(field,default=draft.get(field,val))]=selector.DateSelector(selector.DateSelectorConfig())
        row=spans[0][2]
        for key in self._contract_correction_fields:
            gross=price_basis(row,key,contract)
            value=value_at(row,key)
            if gross:
                value *= 1 + value_at(row,"vat_rate") / 100
            # Validated user inputs retain at most six places; original exact
            # net is retained if its displayed representation is unchanged.
            default=format(value.quantize(Decimal("0.000001"),rounding=ROUND_HALF_UP).normalize(),"f")
            default=self._labels(default.replace(".",","),default)
            fields[vol.Required(key,default=draft.get(key,default))]=str
            if key!="vat_rate":
                fields[vol.Required(key+"_gross",default=draft.get(key+"_gross",gross))]=bool
            fields[vol.Required("adopt_"+key,default=draft.get("adopt_"+key,True))]=bool
        schema=vol.Schema(fields)
        if user_input is not None:
            errors={}
            try:
                first=date.fromisoformat(str(draft.get("correction_start",start))).isoformat()
                last=date.fromisoformat(str(draft.get("correction_end",end))).isoformat()
                if not start<=first<=last<=end:
                    raise ValueError
            except (ValueError,TypeError):
                errors["base"]="invalid_billing_period"
            values,adopt,basis={},{},{}
            try:
                vat=Decimal(str(_parse_tariff_input(draft["vat_rate"]))) if "vat_rate" in self._contract_correction_fields else value_at(row,"vat_rate")
                if not 0<=vat<=100:
                    raise ValueError
            except (ValueError,TypeError,ArithmeticError,KeyError):
                errors["vat_rate"]="invalid_tariff"
                vat=value_at(row,"vat_rate")
            for key in self._contract_correction_fields:
                try:
                    raw=draft.get(key)
                    if raw is None or not str(raw).strip():
                        raise ValueError
                    value=Decimal(str(_parse_tariff_input(raw)))
                    gross=bool(draft.get(key+"_gross",False)) if key!="vat_rate" else False
                    value=entered_net(row,key,value,gross,vat)
                    if value!=value_at(row,key) or (key!="vat_rate" and gross!=price_basis(row,key,contract)):
                        values[key]=str(value)
                        if key!="vat_rate":
                            basis[key]=gross
                        if draft.get("adopt_"+key,True):
                            adopt[key]=True
                except (ValueError,TypeError,ArithmeticError):
                    errors[key]="invalid_tariff"
            if not errors:
                if values:
                    self._contract_correction_edits.append({"start":first,"end":last,"values":values,"adopt":list(adopt),"basis":basis})
                self._contract_correction_index+=1
                if self._contract_correction_index<len(self._contract_correction_pages):
                    return await self.async_step_contract_tariff_fields()
                return await self.async_step_contract_tariff_confirm()
            return self.async_show_form(step_id="contract_tariff_values",data_schema=schema,
                description_placeholders=self._contract_tariff_page(),errors=errors)
        return self.async_show_form(step_id="contract_tariff_values",data_schema=schema,description_placeholders=self._contract_tariff_page())

    async def async_step_contract_tariff_confirm(self,user_input=None):
        """Preview and commit all selected edits together, or change nothing."""
        from .tariff_correction import plan, MODE
        from .database import load_data
        edits=self._contract_correction_edits
        if not edits:
            return await self.async_step_contract_save_success()
        before=self._contract_correction_before
        command={"contract_id":str(self._contract_correction_source["id"]),
            "start":self._contract_correction_period[0],"end":self._contract_correction_period[1],
            "today":dt_util.now().date().isoformat(),"edits":edits}
        ident=getattr(self,"_contract_correction_id",None) or str(uuid.uuid4())
        self._contract_correction_id=ident
        details="\n".join(self._contract_tariff_date_label(e["start"],e["end"])+": "+", ".join(
            self._contract_tariff_label(k)+" = "+self._labels(v.replace(".",","),v)+(self._labels(" netto"," net") if k!="vat_rate" else "") for k,v in e["values"].items()) for e in edits)
        errors={}
        try:
            if dict(self.config_entry.options)!=before:
                raise ValueError
            ledger=await async_database_job(self.hass,load_data,self.hass)
            after, originals, _=await self.hass.async_add_executor_job(plan,before,ledger,command,ident)
            details+="\n"+self._labels("Ersatzabrechnungen: ","Replacement settlements: ")+str(len(originals))
            if user_input and user_input.get("confirm") is True:
                await self._commit_register_change(before,after,ident,MODE)
                return await self.async_step_contract_save_success()
        except (ValueError,KeyError,TypeError,ArithmeticError,OSError,SQLiteError):
            errors["base"]="tariff_correction_evidence"
        return self.async_show_form(step_id="contract_tariff_confirm",
            data_schema=vol.Schema({vol.Required("confirm",default=False):bool}),
            description_placeholders={"details":details},errors=errors)

    async def async_step_contract_delete_mode(self, user_input=None):
        """Choose archival (default) or explicitly confirmed permanent removal."""
        cid = getattr(self, "_contract_delete_id", None)
        options = self.config_entry.options
        active = next((c for c in options.get("contracts", []) if c.get("id") == cid), None)
        archived = next((c for c in options.get("retired_contracts", []) if c.get("id") == cid), None)
        if active is None and archived is None:
            return await self.async_step_contract_select()
        if active is None:
            return await self.async_step_contract_purge_confirm()
        choices = [{"value": "archive", "label": self._labels("Vertrag archivieren", "Archive contract")},
                   {"value": "purge", "label": self._labels("Vertrag inkl. sämtlichen Daten löschen", "Delete contract and all its data")}]
        if user_input and user_input.get("delete_mode") == "archive":
            return await self.async_step_contract_delete_confirm()
        if user_input and user_input.get("delete_mode") == "purge":
            return await self.async_step_contract_purge_confirm()
        return self.async_show_form(step_id="contract_delete_mode", data_schema=vol.Schema({vol.Required("delete_mode", default="__vm_no_selection__"): _select([{"value":"__vm_no_selection__","label":self._labels("Aktion auswählen","Select action")},*choices])}))

    async def async_step_contract_purge_confirm(self, user_input=None):
        """Require exact localized text, independently of the frontend button."""
        from .database import purge_unreferenced_contract, purge_recovery_options
        from .backup_gate import gate_for, finish_operation
        from .exchange_recovery import snapshot_entries, exchange_lock
        cid = getattr(self, "_contract_delete_id", None)
        options = self.config_entry.options
        contract = next((c for key in ("contracts", "retired_contracts") for c in options.get(key, []) if c.get("id") == cid), None)
        if contract is None:
            return await self.async_step_contract_select()
        german = self._labels(True, False)
        token = self._labels("Löschen", "Delete")
        errors = {}
        if user_input is not None:
            if not isinstance(user_input.get("confirm_text"), str) or user_input["confirm_text"].strip().casefold() != token.casefold():
                errors["base"] = "contract_purge_confirmation"
            else:
                try:
                    async with exchange_lock(self.hass, self.config_entry.entry_id):
                        async with gate_for(self.hass).operation():
                            from functools import partial
                            await finish_operation(self.hass.async_add_executor_job(partial(purge_unreferenced_contract, self.hass, self.config_entry.entry_id, cid, snapshot_entries(self.hass), token, german=german)))
                            result = purge_recovery_options(self.config_entry.options, [cid])
                            self.hass.config_entries.async_update_entry(self.config_entry, options=result)
                except ValueError as err:
                    errors["base"] = str(err) if str(err) in {"contract_purge_history", "contract_not_found", "contract_purge_confirmation"} else "database_error"
                except (OSError, SQLiteError):
                    _LOGGER.exception("VerbrauchsMonitor: endgültige Vertragslöschung fehlgeschlagen")
                    errors["base"] = "database_error"
                else:
                    self._contract_delete_id = None
                    return await self.async_step_contract_delete_success()
        return self.async_show_form(step_id="contract_purge_confirm", data_schema=vol.Schema({vol.Required("confirm_text", default=""): selector.TextSelector(selector.TextSelectorConfig())}),
            errors=errors, description_placeholders={"contract": str(contract.get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")), "word": token})

    async def async_step_contract_delete_confirm(self, user_input=None):
        """Require a separate confirmation before deleting a contract."""
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self.async_show_form(step_id="contract_delete_confirm", data_schema=self._reset_confirm_schema(), errors={"base": "reset_confirmation_required"})
            selected = getattr(self, "_contract_delete_id", None)
            from .backup_gate import gate_for
            from .exchange_recovery import exchange_lock
            from copy import deepcopy
            # Serialize with assignment changes and physical/logical exchanges.
            async with exchange_lock(self.hass, self.config_entry.entry_id), gate_for(self.hass).operation():
                options = dict(self.config_entry.options)
                current = options.get("contracts", [])
                if not selected or not any(c.get("id") == selected for c in current):
                    return await self.async_step_contracts()
                from .assignment_history import retirement_complete
                if any(m.get(key) == selected for m in options.get("meters", [])
                       if not retirement_complete(m)
                       for key in ("contract_id", "consumption_contract_id", "feed_in_contract_id")) or any(
                        selected in (m.get("deferred_direction_contracts") or {}).values()
                        for m in options.get("meters", [])):
                    return self.async_abort(reason="contract_in_use")
                contracts = [c for c in current if c.get("id") != selected]
                # Remove from active configuration, not from historical records.
                archived = {str(c["id"]): c for c in options.get("retired_contracts", []) if c.get("id")}
                archived[str(selected)] = deepcopy(next(c for c in current if c.get("id") == selected))
                self.hass.config_entries.async_update_entry(self.config_entry, options={**options,
                    "contracts": contracts, "retired_contracts": list(archived.values())})
            self._contract_delete_id = None
            return await self.async_step_contract_archive_success()
        return self.async_show_form(step_id="contract_delete_confirm", data_schema=vol.Schema({vol.Required("confirm", default=False): bool}))

    async def async_step_contract_archive_success(self, user_input=None):
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="contract_archive_success", data_schema=vol.Schema({}))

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
            if "service_location" in user_input:
                identity["service_location"] = str(user_input["service_location"] or "").strip()
            try:
                identity["contract_start"] = date.fromisoformat(str(user_input.get("contract_start") or "")).isoformat()
            except ValueError:
                return self.async_show_form(
                    step_id="contract_wizard_identity",
                    data_schema=self._contract_identity_schema(identity),
                    errors={"contract_start": "invalid_contract_start"},
                )
            identity["contract_end"] = user_input.get("contract_end") or None
            if getattr(self, "_contract_action", None) == "new":
                identity["billing_period_start"] = identity["contract_start"]
            else:
                identity["billing_period_start"] = user_input.get("billing_period_start") or None
            errors = validate_contract_dates(identity)
            if errors:
                return self.async_show_form(step_id="contract_wizard_identity", data_schema=self._contract_identity_schema(identity), errors=errors)
            try:
                months = editable_billing_duration(identity, data.get("billing_period_months", 12))
                identity["billing_period_months"] = months
                start_text = identity.get("billing_period_start") or identity.get("contract_start")
                if start_text:
                    start_date = date.fromisoformat(str(start_text)[:10])
                    from datetime import timedelta
                    end_date = billing_boundary(start_date, months) - timedelta(days=1)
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
        fields.update({
            vol.Required("provider", default=str(data.get("provider", ""))): str,
            vol.Required("name", default=str(data.get("name", ""))): str,
            vol.Required("contract_number", default=data.get("contract_number", "")): str,
            vol.Optional("service_location", default=data.get("service_location", "")): str,
        })
        start_default = _date_default(data.get("contract_start"))
        if not start_default and getattr(self, "_contract_action", None) == "new":
            today = dt_util.now().date()
            start_default = date(today.year + (today.month == 12), today.month % 12 + 1, 1).isoformat()
        start_marker = vol.Required("contract_start", default=start_default) if start_default else vol.Required("contract_start")
        fields[start_marker] = selector.DateSelector(selector.DateSelectorConfig())
        end_default = _date_default(data.get("contract_end"))
        fields[vol.Optional("contract_end", default=end_default) if end_default else vol.Optional("contract_end")] = selector.DateSelector(selector.DateSelectorConfig())
        # The user-approved order places the duration immediately after the end.
        fields[vol.Required("billing_period_months", default=data.get("billing_period_months", 12))] = _num(1, MAX_BILLING_PERIOD_MONTHS, 1)
        if getattr(self, "_contract_action", None) != "new":
            billing_default = _date_default(data.get("billing_period_start") or data.get("billing_start"))
            fields[vol.Optional("billing_period_start", default=billing_default) if billing_default else vol.Optional("billing_period_start")] = selector.DateSelector(selector.DateSelectorConfig())
        return _BillingFormSchema(fields)

    def _next_period_price_defaults(self, contract):
        """Show valid next-period values, or the current price if no change exists."""
        from .pricing import normalize_next_period_tariff
        contract = normalize_next_period_tariff(contract)
        pending = (contract.get("next_period_tariff") or {}).get("prices", {})
        factor = Decimal(1) + Decimal(str(contract.get("vat_rate", 19) or 0)) / 100
        names = []
        pure_feed = contract_billing_directions(contract) == {"feed_in"}
        if contract.get("primary_billing_type", "consumption") == "consumption" or contract.get("secondary_billing_type") == "consumption":
            names.extend(("base_price", "purchase_price"))
        elif pure_feed:
            names.append("base_price")
        if contract.get("primary_billing_type") == "feed_in" or contract.get("secondary_billing_type") == "feed_in":
            names.append("feed_in_price")
        result = {}
        for name in names:
            key = "feed_in_base_price_net" if pure_feed and name == "base_price" else f"{name}_net"
            raw = pending.get(key)
            selected = contract.get(key, 0) if raw in (None, "") else raw
            try:
                value = Decimal(str(selected))
                if not value.is_finite() or value < 0:
                    raise ValueError("Invalid pending tariff")
            except (InvalidOperation, ValueError, TypeError):
                # Display invalid legacy text so the user can explicitly clear
                # or correct it; do not make the entire wizard inaccessible.
                result[f"next_{name}_input"] = "" if selected is None else str(selected)
                continue
            includes = contract.get(f"{name}_includes_vat", name == "feed_in_price")
            formatter = format_feed_in_tariff_de if name == "feed_in_price" else format_tariff_de
            result[f"next_{name}_input"] = formatter(value * (factor if includes else 1))
        return result

    def _stage_next_period_prices(self, merged, original, user_input, today):
        """Keep exact valid net prices; blank fields mean carry current prices forward.

        Only changed prices require a scheduled record. Omitted inputs preserve an
        existing valid schedule; explicitly cleared inputs cancel that difference.
        Zero cannot replace an ongoing tariff unless a contract end exists.
        Legacy zero placeholders are normalized before comparing UI defaults.
        """
        from datetime import timedelta
        from .pricing import normalize_next_period_tariff, valid_contract_end
        normalized = normalize_next_period_tariff({**original, "contract_end": merged.get("contract_end")})
        defaults = self._next_period_price_defaults(normalized)
        stored = (normalized.get("next_period_tariff") or {}).get("prices", {})
        factor = Decimal(1) + Decimal(str(merged.get("vat_rate", 19) or 0)) / 100
        prices = {}
        names = self._next_period_price_defaults(merged).keys()
        for field in names:
            name = field.removeprefix("next_").removesuffix("_input")
            net_key = "feed_in_base_price_net" if contract_billing_directions(merged) == {"feed_in"} and name == "base_price" else f"{name}_net"
            current = Decimal(str(merged.get(net_key, 0)))
            raw = user_input.get(field)
            if field not in user_input:
                value = Decimal(str(stored.get(net_key, current))) if stored.get(net_key) not in (None, "") else current
            elif raw is None or not str(raw).strip():
                value = current
            else:
                entered = Decimal(str(_parse_tariff_input(raw)))
                if entered == 0 and current != 0 and not valid_contract_end(merged):
                    raise ValueError("Zero future tariff requires contract end")
                old_default = defaults.get(field)
                try:
                    previous_display = Decimal(old_default.replace(",", ".")) if old_default else None
                except InvalidOperation:
                    previous_display = None
                if previous_display is not None and previous_display.is_finite() and entered == previous_display:
                    # No explicit change: carry the edited current price, or
                    # preserve the exact previously scheduled net amount.
                    value = Decimal(str(stored[net_key])) if stored.get(net_key) not in (None, "") else current
                else:
                    value = entered / factor if merged.get(f"{name}_includes_vat", name == "feed_in_price") else entered
                    value = value.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP)
            if not value.is_finite() or value < 0:
                raise ValueError("Invalid next period tariff")
            if value == 0 and current != 0 and not valid_contract_end(merged):
                raise ValueError("Zero future tariff requires contract end")
            if value != current:
                prices[net_key] = str(value)
        merged.pop("next_period_tariff", None)
        if prices:
            # Future contracts have no current period yet; use their first day.
            anchor = date.fromisoformat(str(merged.get("billing_period_start") or merged.get("billing_start") or merged.get("contract_start")))
            periods = settlement_periods(merged, max(today, anchor))
            start, end = periods.get("interim") or periods["annual"]
            effective = (end + timedelta(days=1)).isoformat()
            if merged.get("contract_end") and effective > str(merged["contract_end"])[:10]:
                # A zero entered for an ending contract is a marker, not a
                # tariff extending beyond the actual contractual end.
                if all(Decimal(value) == 0 for value in prices.values()):
                    return
                raise ValueError("No following contract period")
            merged["next_period_tariff"] = {"effective_from": effective, "previous_period_start": start.isoformat(), "prices": prices}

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
                if primary not in ("consumption", "feed_in") or secondary not in ("", None, "consumption", "feed_in") or not vat.is_finite() or not 0 <= vat <= 100:
                    raise ValueError("invalid_contract_type_or_vat")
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
                    merged.pop("feed_in_base_price_net", None)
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
                    # Explicitly entered independent fee; never inherit a legacy
                    # consumption base price from a formerly mixed contract.
                    if "base_price_input" in user_input:
                        merged["feed_in_base_price_net"] = net_input(merged["base_price_input"], "feed_in_base_price_net", merged.get("base_price_includes_vat"), format_tariff_de)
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
            contract_id = getattr(self, "_contract_edit_id", None)
            allocating = contract_id is None
            if allocating:
                from .contract_identity import allocate
                contract_id = allocate(self.config_entry.options, merged.get("copied_from_contract_id"))
            merged["id"] = contract_id
            contracts = list(self.config_entry.options.get("contracts", []))
            previous = next((item for item in contracts if item.get("id") == contract_id), {})
            # A linked direction cannot disappear as a side effect of changing
            # a contract's type. The meter assignment must be resolved first.
            supported = {d for d, enabled in (("consumption", has_consumption), ("feed_in", has_feed_in)) if enabled}
            if previous:
                for meter in self.config_entry.options.get("meters", []):
                    for direction, assigned in self._advance_change_contracts(meter).items():
                        if assigned.get("id") == contract_id and direction not in supported:
                            return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(merged, preserve_inputs=True), errors={"base": "contract_in_use"})
            if previous:
                from .assignment_history import validate_contract_edit
                try:
                    validate_contract_edit(self.config_entry.options.get("meters", []), merged)
                except (ValueError, KeyError, TypeError, ArithmeticError):
                    return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(merged, preserve_inputs=True), errors={"base": "assignment_contract_period_conflict"})
            if "contract_type" in merged:
                merged["contract_type"] = primary
            merged.pop("tariff_effective_from", None)  # Discard obsolete form data on legacy entries.
            history = update_tariff_history(previous, merged)
            if previous:
                from .tariff_correction import prospective_history
                try:
                    history = prospective_history(previous, merged, dt_util.now().date(), self.config_entry.options.get("meters", []))
                except (ValueError, KeyError, TypeError, ArithmeticError):
                    return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(merged), errors={"base":"tariff_correction_evidence"})
            if history:
                merged["tariffs"] = history
            next_fields = ("next_base_price_input", "next_purchase_price_input", "next_feed_in_price_input")
            if any(field in user_input for field in next_fields) or previous.get("next_period_tariff"):
                try:
                    self._stage_next_period_prices(merged, data, user_input, dt_util.now().date())
                except (KeyError, ValueError, ArithmeticError, OverflowError):
                    return self.async_show_form(
                        step_id="contract_wizard_prices",
                        data_schema=self._contract_prices_schema(merged, preserve_inputs=True),
                        errors={"base": "invalid_next_period_tariff"},
                    )
            from .pricing import effective_next_prices
            try:
                effective_next_prices(merged)
            except (ValueError, KeyError, TypeError, ArithmeticError):
                return self.async_show_form(step_id="contract_wizard_prices", data_schema=self._contract_prices_schema(merged, preserve_inputs=True), errors={"base": "invalid_next_period_tariff"})
            for field in next_fields:
                merged.pop(field, None)
            contracts = [item for item in contracts if item.get("id") != contract_id] + [merged]
            try:
                from .assignment_history import validate_ordinary_assignment_update
                draft = {**dict(self.config_entry.options), "contracts": contracts}
                if allocating:
                    from .contract_identity import used_ids
                    draft["contract_id_history"] = sorted(used_ids(self.config_entry.options) | {contract_id})
                validate_ordinary_assignment_update(self.config_entry.options, draft)
                self.hass.config_entries.async_update_entry(self.config_entry, options=draft)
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
        if has_feed_in and not has_consumption:
            next_prices = self._next_period_price_defaults(data)
            if preserve_inputs and "next_base_price_input" in data:
                next_prices["next_base_price_input"] = data["next_base_price_input"]
            fields.update({
                vol.Required("base_price_input", default=format_tariff_de(input_value("base_price_input", "feed_in_base_price_net", "base_price_includes_vat", False))): str,
                vol.Optional("next_base_price_input", default=next_prices.get("next_base_price_input", "0,00")): str,
                vol.Required("base_price_includes_vat", default=data.get("base_price_includes_vat", False)): bool,
            })
        if has_feed_in:
            next_prices = self._next_period_price_defaults(data)
            if preserve_inputs and "next_feed_in_price_input" in data:
                next_prices["next_feed_in_price_input"] = data["next_feed_in_price_input"]
            fields.update({
                vol.Required("feed_in_price_input", default=format_feed_in_tariff_de(input_value("feed_in_price_input", "feed_in_price_net", "feed_in_price_includes_vat", True))): str,
                vol.Optional("next_feed_in_price_input", default=next_prices["next_feed_in_price_input"]): str,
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

    async def async_step_meter_type(self, user_input=None):
        """Show only released media; electricity keeps the existing workflow."""
        return self.async_show_menu(step_id="meter_type", menu_options=["meters"])

    async def async_step_meters(self, user_input=None):
        """Choose only the meter action; object selection is a separate step."""
        from .media import is_released
        all_meters = [dict(m) for m in self.config_entry.options.get("meters", []) if is_released(m)]
        if user_input is None:
            return self.async_show_form(
                step_id="meters",
                data_schema=self._meter_select_schema(all_meters, include_action=True),
                description_placeholders={"vm_meter_action_groups": json.dumps(self._meter_action_groups(), ensure_ascii=False)},
            )
        action = user_input.get("action", "new")
        if action == "new":
            self._meter_edit_id = str(uuid.uuid4())
            self._meter_edit_data = {}
            return await self.async_step_setup_wizard()
        if action in ("assignment_correct", "assignment_switch"):
            self._meter_assignment_mode = action
            self._meter_assignment_switches = {}
            return await self.async_step_meter_assignment_select()
        if action == "exchange":
            return await self.async_step_meter_exchange()
        if action == "historical_repair":
            return await self.async_step_historical_repair()
        if action == "logical_topology":
            return await self.async_step_logical_topology()
        if action == "topology_exchange":
            return await self.async_step_topology_exchange()
        if action == "source_switch":
            return await self.async_step_source_switch()
        if action == "journal_epoch_evidence":
            return await self.async_step_meter_epoch_select()
        if action == "exchange_correct":
            from .reading_corrections import exchange_choices
            if not exchange_choices(self.config_entry.options):
                return await self.async_step_meters()
            return await self.async_step_reading_correction_select()
        if action in ("reading_add", "reading_list", "reading_correct", "reading_delete", "automatic_list", "automatic_correct", "automatic_delete"):
            self._meter_reading_action = action
            self._meter_reading_context = None
            self._meter_reading_selection = None
            self._meter_reading_target = None
            self._meter_reading_day = None
            self._meter_reading_end_day = None
            self._meter_reading_hour = "all"
            self._meter_reading_show_retired = False
            return await self.async_step_meter_reading_select()
        if action not in ("edit", "delete"):
            return self.async_show_form(
                step_id="meters",
                data_schema=self._meter_select_schema(all_meters, include_action=True),
                description_placeholders={"vm_meter_action_groups": json.dumps(self._meter_action_groups(), ensure_ascii=False)},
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
                description_placeholders={"vm_meter_action_groups": json.dumps(self._meter_action_groups(), ensure_ascii=False)},
                errors={"base": "no_active_meters"},
            )
        self._meter_management_action = action
        self._meter_management_candidates = candidates
        return await self.async_step_meter_select()

    def _reading_candidates(self):
        """Offer active and confirmed retired physical journals per direction."""
        from .manual_source import retired_journal_meter, installation_identity
        options = self.config_entry.options
        candidates = {f"{m['id']}:{d}": (m,d) for m in options.get("meters", [])
                      if _active_meter(m) for d in ("consumption","feed_in") if m.get(f"{d}_entity")}
        known = {(str(m["id"]),d,installation_identity(m,d)) for m,d in candidates.values()}
        for segment in options.get("physical_meter_periods", []):
            meter = retired_journal_meter(segment)
            if meter is None:
                continue
            direction = segment["direction"]
            identity = (str(meter["id"]),direction,installation_identity(meter,direction))
            if identity in known:
                continue
            known.add(identity)
            candidates[f"{meter['id']}:{direction}:{segment['id']}"] = (meter,direction)
        return candidates

    def _meter_epoch_candidates(self):
        """Resolve existing journals on the database executor, not the event loop."""
        from .manual_source import read_journal
        result = {}
        for key, (meter, direction) in self._reading_candidates().items():
            journal = read_journal(self.hass, meter, direction)
            if journal is not None:
                result[key] = (meter, direction, journal)
        return result

    async def async_step_meter_epoch_select(self, user_input=None):
        """Select an existing, uniquely attributed physical measurement journal."""
        try:
            candidates = await async_database_job(self.hass, self._meter_epoch_candidates)
        except (ValueError, KeyError, TypeError, OSError, SQLiteError):
            return self.async_abort(reason='database_error')
        if not candidates:
            return self.async_abort(reason='journal_epoch_no_journals')
        if user_input is not None and user_input.get('selected') in candidates:
            key = user_input['selected']
            meter, direction, journal = deepcopy(candidates[key])
            self._meter_epoch_context = key
            self._meter_epoch_selection = (meter, direction)
            self._meter_epoch_journal = journal
            return await self.async_step_meter_epoch_mode()
        choices = []
        for key, (meter, direction, _) in candidates.items():
            name = meter.get('name') or self._labels('Unbenannter Zähler','Unnamed meter')
            number = meter.get('meter_number') or ''
            label = self._labels('Verbrauch','Consumption') if direction == 'consumption' else self._labels('Einspeisung','Feed-in')
            retired = meter.get('_vm_retired_segment')
            if retired:
                number = retired['physical_meter_number'] or number
                label += ' · ' + self._labels('Ausgetauscht','Replaced') + ' ' + retired['removed_at']
            choices.append(dict(value=key, label=f'{name} · {number} · {label}'))
        return self.async_show_form(step_id='meter_epoch_select', data_schema=vol.Schema({
            vol.Required('selected', default=choices[0]['value']): _select(choices)}),
            errors={'base':'journal_epoch_invalid'} if user_input is not None else {})

    def _meter_epoch_details(self, proof):
        """Present only verified energy; retain the reason and raw evidence."""
        window = proof['window']
        amount = self._labels('Widersprüchlich – keine freigegebene Energiemenge','Conflicting – no verified energy') if proof['conflict'] else self._settlement_format_reading(proof['energy_kwh']) + ' kWh'
        rows = [f"{window['start_at']} – {window['end_at']} · {amount}",
                f"{self._labels('Grund','Reason')}: {proof['reason']}",
                f"{self._settlement_format_reading(window['opening'])} → {self._settlement_format_reading(window['closing'])} kWh"]
        for event in window['events']:
            kind = self._labels('Zählerreset','Register reset') if event['kind']=='reset' else self._labels('Zählerüberlauf','Register rollover')
            text = f"{kind} · {event['start_at']} – {event['end_at']} · {self._settlement_format_reading(event['before'])} → {self._settlement_format_reading(event['after'])} kWh"
            if event['kind']=='rollover':
                text += f" · {self._labels('Registerumfang','Register modulus')}: {self._settlement_format_reading(event['modulus'])} kWh × {event['wraps']}"
            rows.extend((text,event['reason']))
        for row in window['observations']:
            rows.append(f"{row['observed_at']} · {self._settlement_format_reading(row['value'])} kWh · {row['source']}")
        return '\n'.join(escape(row) for row in rows)

    async def async_step_meter_epoch_mode(self, user_input=None):
        """Stage a new proof, revision or documented retraction without writing."""
        from .measurement_history import validate_journal
        journal = getattr(self,'_meter_epoch_journal',None)
        if journal is None:
            return await self.async_step_meter_epoch_select()
        state = await self.hass.async_add_executor_job(validate_journal,journal)
        proofs = {row['id']:row for row in state.get('register_epoch_evidence',[])}
        errors = {}
        if user_input is not None:
            target = user_input.get('target')
            mode = user_input.get('mode')
            reason = str(user_input.get('reason') or '').strip()
            if reason and ((target == '__vm_new__' and mode == 'save') or (target in proofs and mode in ('save','retract'))):
                self._meter_epoch_previous = deepcopy(proofs.get(target))
                self._meter_epoch_reason = reason
                self._meter_epoch_command_id = str(uuid.uuid4())
                self._meter_epoch_events = []
                self._meter_epoch_observations = []
                if mode == 'retract':
                    try:
                        await self._meter_epoch_prepare(None)
                    except (ValueError, KeyError, TypeError, ArithmeticError):
                        errors['base']='journal_epoch_invalid'
                    else:
                        return await self.async_step_meter_epoch_confirm()
                else:
                    return await self.async_step_meter_epoch_window()
            errors['base']='journal_epoch_invalid'
        choices=[dict(value='__vm_new__',label=self._labels('Neuer Nachweis','New evidence'))]
        for row in proofs.values():
            window=row['window']
            status=self._labels('Widersprüchlich','Conflicting') if row['conflict'] else self._settlement_format_reading(row['energy_kwh'])+' kWh'
            choices.append(dict(value=row['id'],label=f"{window['start_at']} – {window['end_at']} · {status}"))
        details='\n\n'.join(self._meter_epoch_details(row) for row in proofs.values()) or self._labels('Noch keine Nachweise vorhanden.','No evidence yet.')
        return self.async_show_form(step_id='meter_epoch_mode',data_schema=vol.Schema({
            vol.Required('target',default='__vm_new__'):_select(choices),
            vol.Required('mode',default='save'):_select([dict(value='save',label=self._labels('Erfassen oder vollständig ersetzen','Record or replace completely')),dict(value='retract',label=self._labels('Widerrufen','Retract'))]),
            vol.Required('reason'):str}),description_placeholders={'details':details},errors=errors)

    async def async_step_meter_epoch_window(self, user_input=None):
        """Define actual observation endpoints, never an estimated live baseline."""
        from .register_epochs import reading, stamp, require
        from .journal_epoch_evidence import validate_meter_window
        previous=getattr(self,'_meter_epoch_previous',None)
        defaults=previous['window'] if previous else {}
        errors={}
        if user_input is not None:
            try:
                window=dict(start_at=stamp(user_input['start_at']).isoformat(),end_at=stamp(user_input['end_at']).isoformat(),
                            opening=str(reading(user_input['opening'])),closing=str(reading(user_input['closing'])),events=[],observations=[])
                require(stamp(self._meter_epoch_journal['installed_at']) <= stamp(window['start_at']) < stamp(window['end_at']) <= dt_util.now())
                if previous:
                    require(all(stamp(window[k])==stamp(defaults[k]) for k in ('start_at','end_at')))
                meter,direction=self._meter_epoch_selection
                validate_meter_window(self._meter_epoch_journal,window,meter,direction)
                self._meter_epoch_window=window
                return await self.async_step_meter_epoch_event()
            except (ValueError,KeyError,TypeError,ArithmeticError):
                errors['base']='journal_epoch_invalid'
        fields={}
        for key in ('start_at','end_at','opening','closing'):
            default=defaults.get(key)
            if key in ('opening','closing') and default is not None:
                default=self._settlement_format_reading(default)
            fields[vol.Required(key,default=default) if default is not None else vol.Required(key)]=str
        return self.async_show_form(step_id='meter_epoch_window',data_schema=vol.Schema(fields),errors=errors)

    async def _meter_epoch_prepare(self, window):
        """Replay the complete candidate and hold the immutable confirmation draft."""
        from .measurement_history import append_event, validate_journal
        from .journal_epoch_evidence import ACTION, validate_meter_window
        meter,direction=self._meter_epoch_selection
        validate_meter_window(self._meter_epoch_journal,window,meter,direction)
        now=dt_util.now()
        previous=self._meter_epoch_previous
        event=dict(id=self._meter_epoch_command_id,action=ACTION,recorded_at=now.isoformat(),
                   reason=self._meter_epoch_reason,replaces=previous['id'] if previous else None,window=deepcopy(window))
        planned=await self.hass.async_add_executor_job(partial(append_event,self._meter_epoch_journal,event,now=now))
        state=await self.hass.async_add_executor_job(validate_journal,planned)
        self._meter_epoch_preview=next((row for row in state.get('register_epoch_evidence',[]) if row['id']==event['id']),None)
        self._meter_epoch_command=event
        # Freeze the complete affected archive set before the confirmation.
        # Documentary mode remains available even when archival attribution
        # is ambiguous. A stale selection never silently falls back to it.
        from .database import preview_coupled_journal_epoch
        from .register_epochs import plan_archive
        zone = str(getattr(self.hass.config, 'time_zone', None) or now.tzinfo)
        self._meter_epoch_timezone = zone
        self._meter_epoch_archive_commands = None
        self._meter_epoch_archive_previews = []
        try:
            commands = await async_database_job(self.hass, partial(preview_coupled_journal_epoch, legacy_timezone=zone),
                                                self.hass, self._meter_epoch_journal, event, now, meter)
            previews = await self.hass.async_add_executor_job(lambda: [plan_archive(old, proof) for old, proof in commands])
            self._meter_epoch_archive_commands = commands
            self._meter_epoch_archive_previews = previews
        except (ValueError, KeyError, TypeError, ArithmeticError):
            # Keep the original confirmation draft; no archive was changed.
            pass

    async def async_step_meter_epoch_event(self,user_input=None):
        """Collect one or more certified register transitions in the selected span."""
        from .register_epochs import stamp, reading, require
        from .journal_epoch_evidence import validate_meter_window
        errors={}
        if user_input is not None:
            try:
                first=stamp(user_input['start_at']); last=stamp(user_input.get('end_at') or user_input['start_at'])
                kind=user_input['kind']; reason=str(user_input.get('evidence') or '').strip()
                require(kind in ('reset','rollover') and bool(reason))
                event=dict(kind=kind,start_at=first.isoformat(),end_at=last.isoformat(),before=str(reading(user_input['before'])),after=str(reading(user_input['after'])),reason=reason)
                if kind=='rollover':
                    count=str(user_input.get('wraps') or '').strip(); require(count.isdecimal())
                    event.update(modulus=str(reading(user_input['modulus'])),wraps=int(count))
                    require(event['wraps']>0 and reading(event['modulus'])>0 and max(reading(event['before']),reading(event['after']))<reading(event['modulus']))
                    require((event['wraps']==1 and reading(event['after'])<reading(event['before'])) or first<last)
                else:
                    require(not user_input.get('wraps') and not user_input.get('modulus') and first==last and reading(event['after'])<reading(event['before']))
                window=deepcopy(self._meter_epoch_window)
                require(stamp(window['start_at'])<first<=last<stamp(window['end_at']))
                events=[*self._meter_epoch_events,event]
                require(all(last<stamp(old['start_at']) or stamp(old['end_at'])<first for old in self._meter_epoch_events))
                window['events']=events
                if user_input.get('add_another') is True:
                    self._meter_epoch_events=events
                    return await self.async_step_meter_epoch_event()
                if user_input.get('add_observation') is True:
                    self._meter_epoch_events=events
                    return await self.async_step_meter_epoch_observation()
                await self._meter_epoch_prepare(window)
            except (ValueError,KeyError,TypeError,ArithmeticError):
                errors['base']='journal_epoch_invalid'
            else:
                return await self.async_step_meter_epoch_confirm()
        details='\n'.join(escape(f"{row['start_at']} · {row['before']} → {row['after']} kWh · {row['reason']}") for row in self._meter_epoch_events)
        return self.async_show_form(step_id='meter_epoch_event',data_schema=vol.Schema({
            vol.Required('kind',default='reset'):_select([dict(value='reset',label=self._labels('Zählerreset','Register reset')),dict(value='rollover',label=self._labels('Zählerüberlauf','Register rollover'))]),
            vol.Required('start_at'):str,vol.Optional('end_at'):str,vol.Required('before'):str,vol.Required('after'):str,
            vol.Optional('modulus'):str,vol.Optional('wraps'):str,vol.Required('evidence'):str,
            vol.Required('add_another',default=False):bool,vol.Required('add_observation',default=False):bool}),description_placeholders={'details':details},errors=errors)

    async def async_step_meter_epoch_observation(self,user_input=None):
        """Retain additional original measurements in the proof, not the live counter."""
        from .register_epochs import stamp, reading, require
        errors={}
        if user_input is not None:
            try:
                window=deepcopy(self._meter_epoch_window)
                at=stamp(user_input['observed_at']);source=str(user_input.get('source') or '').strip()
                require(stamp(window['start_at'])<=at<=stamp(window['end_at']) and bool(source))
                row=dict(observed_at=at.isoformat(),value=str(reading(user_input['value'])),source=source)
                observations=[*self._meter_epoch_observations,row]
                window.update(events=deepcopy(self._meter_epoch_events),observations=observations)
                if user_input.get('add_another') is True:
                    # Reject contradictory input immediately rather than stage a
                    # second value for the same actual instant.
                    require(all(stamp(old['observed_at'])!=at or reading(old['value'])==reading(row['value']) for old in self._meter_epoch_observations))
                    self._meter_epoch_observations=observations
                    return await self.async_step_meter_epoch_observation()
                await self._meter_epoch_prepare(window)
            except (ValueError,KeyError,TypeError,ArithmeticError):
                errors['base']='journal_epoch_invalid'
            else:
                return await self.async_step_meter_epoch_confirm()
        details='\n'.join(escape(f"{row['observed_at']} · {row['value']} kWh · {row['source']}") for row in self._meter_epoch_observations)
        return self.async_show_form(step_id='meter_epoch_observation',data_schema=vol.Schema({
            vol.Required('observed_at'):str,vol.Required('value'):str,vol.Required('source'):str,
            vol.Required('add_another',default=False):bool}),description_placeholders={'details':details},errors=errors)

    async def async_step_meter_epoch_confirm(self,user_input=None):
        """Compare the physical context and journal again before atomic persistence."""
        from .database import record_journal_epoch_evidence, record_coupled_journal_epoch
        errors={}
        if user_input is not None:
            if user_input.get('confirm') is not True:
                errors['base']='reset_confirmation_required'
            else:
                try:
                    pair=self._reading_candidates().get(self._meter_epoch_context)
                    if pair != self._meter_epoch_selection:
                        raise ValueError('Historical physical context changed')
                    commands = self._meter_epoch_archive_commands
                    apply_archives = user_input.get('apply_archives', bool(commands)) is True
                    if apply_archives:
                        if commands is None:
                            raise ValueError('Coupled archive preview unavailable')
                        _, replacements = await async_database_job(self.hass, partial(record_coupled_journal_epoch, confirmed=True,
                                legacy_timezone=self._meter_epoch_timezone), self.hass, self._meter_epoch_journal,
                                self._meter_epoch_command, dt_util.now(), pair[0], commands)
                        self._meter_epoch_saved_archives = len(replacements)
                    else:
                        await async_database_job(self.hass,partial(record_journal_epoch_evidence,confirmed=True,meter_context=pair[0]),
                                                 self.hass,self._meter_epoch_journal,self._meter_epoch_command,dt_util.now())
                        self._meter_epoch_saved_archives = 0
                except (ValueError,KeyError,TypeError,ArithmeticError):
                    errors['base']='journal_epoch_invalid'
                except (OSError,SQLiteError):
                    errors['base']='database_error'
                else:
                    from .operational_epochs import EVIDENCE_CHANGED
                    if hasattr(getattr(self.hass, "bus", None), "async_fire"):
                        self.hass.bus.async_fire(EVIDENCE_CHANGED, {"meter_id": str(pair[0]["id"]), "direction": self._meter_epoch_journal["direction"]})
                    return await self.async_step_meter_epoch_saved()
        details=[]
        if self._meter_epoch_previous:
            details.extend((self._labels('Bisheriger Nachweis (bleibt erhalten):','Previous evidence (retained):'),self._meter_epoch_details(self._meter_epoch_previous)))
        if self._meter_epoch_preview:
            details.extend((self._labels('Neuer Nachweis:','New evidence:'),self._meter_epoch_details(self._meter_epoch_preview)))
        else:
            details.append(self._labels('Nachweis widerrufen; ursprüngliche Daten bleiben erhalten.','Retract evidence; original data is retained.'))
        commands = self._meter_epoch_archive_commands
        fields = {}
        if commands is None:
            details.append(self._labels('Gekoppelte Abrechnungskorrektur nicht eindeutig möglich. Du kannst den Nachweis separat speichern; die Archive bleiben unverändert.',
                                       'Coupled settlement correction cannot be verified. You can save the evidence separately; archives remain unchanged.'))
        elif commands:
            details.append(self._labels('Betroffene Abrechnungen (Ersatzabrechnungen bei Bestätigung):', 'Affected settlements (replacements on confirmation):'))
            for (old, proof), preview in zip(commands, self._meter_epoch_archive_previews, strict=True):
                details.append(escape(f"{old['settlement_number']} · {old['period_start']} – {old['period_end']} · {proof['timezone']}"))
                for direction in ('consumption','feed_in'):
                    from decimal import Decimal
                    before = [Decimal(str(line['energy_kwh'])) for line in old['result_snapshot']['lines'] if line['direction'] == direction]
                    after = [Decimal(str(line['energy_kwh'])) for line in preview['result_snapshot']['lines'] if line['direction'] == direction]
                    if before and after:
                        label = self._labels('Verbrauch','Consumption') if direction == 'consumption' else self._labels('Einspeisung','Feed-in')
                        details.append(f"{label}: {self._settlement_format_reading(str(sum(before)))} → {self._settlement_format_reading(str(sum(after)))} kWh")
            fields[vol.Required('apply_archives',default=True)] = bool
        else:
            details.append(self._labels('Keine zu korrigierende Jahresabrechnung gefunden.','No annual settlement requires correction.'))
        fields[vol.Required('confirm',default=False)] = bool
        return self.async_show_form(step_id='meter_epoch_confirm',data_schema=vol.Schema(fields),description_placeholders={'details':'\n\n'.join(details)},errors=errors)

    async def async_step_meter_epoch_saved(self,user_input=None):
        if user_input is not None:
            return await self.async_step_meters()
        count = getattr(self, '_meter_epoch_saved_archives', 0)
        details = self._labels(f'Ersatzabrechnungen erstellt: {count}', f'Replacement settlements created: {count}')
        return self.async_show_form(step_id='meter_epoch_saved',data_schema=vol.Schema({}),description_placeholders={'details':details})

    def _manual_reading_candidates(self, candidates):
        """Executor: only journals containing effective manual observations."""
        from .manual_source import read_journal
        from .measurement_history import validate_journal
        result = {}
        for key, (meter, direction) in candidates.items():
            journal = read_journal(self.hass, meter, direction)
            if journal and any(row["source"] == "manual" for row in validate_journal(journal)["readings"]):
                result[key] = (meter, direction)
        return result

    def _automatic_reading_action(self):
        return getattr(self, "_meter_reading_action", "").startswith("automatic_")

    def _reading_step(self, suffix):
        return f"automatic_reading_{suffix}" if self._automatic_reading_action() else f"meter_reading_{suffix}"

    def _reading_label(self, row):
        stamp = datetime.fromisoformat(row["measured_at"]).astimezone(dt_util.now().tzinfo)
        # Seconds are displayed; duplicate labels are disambiguated in the selector.
        fmt=self._labels("%d.%m.%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S")
        clock=stamp.strftime(fmt)
        if stamp.replace(fold=0).utcoffset() != stamp.replace(fold=1).utcoffset():
            clock += stamp.strftime(" %z")
        amount=format(Decimal(str(row['value'])), ",f")
        if self._labels(True, False):
            amount=amount.translate(str.maketrans(".,", ",."))
        return f"{clock} · {amount} kWh"

    async def async_step_meter_reading_select(self, user_input=None):
        """Select physical installation and direction, never a prepared replacement."""
        from .manual_source import manual_direction
        from .settlement import resolve_direction_contract
        candidates = self._reading_candidates()
        if self._automatic_reading_action():
            from .acquisition_switch import has_automatic_history
            candidates = {key: pair for key, pair in candidates.items() if has_automatic_history(*pair)}
        elif getattr(self, "_meter_reading_action", "") != "reading_add":
            try:
                candidates = await async_database_job(self.hass, self._manual_reading_candidates, candidates)
            except (ValueError, KeyError, TypeError, OSError, SQLiteError):
                return self.async_abort(reason="database_error")
        # A separate selector entry reveals historical installations; active
        # installations are always first and the retired ones newest first.
        retired = {k: v for k, v in candidates.items() if v[0].get("_vm_retired_segment")}
        active = {k: v for k, v in candidates.items() if k not in retired}
        show_retired = getattr(self, "_meter_reading_show_retired", False)
        if user_input and user_input.get("selected") == "__vm_show_retired__" and retired:
            self._meter_reading_show_retired = show_retired = True
            user_input = None
        if user_input and user_input.get("selected") == "__vm_hide_retired__":
            self._meter_reading_show_retired = show_retired = False
            user_input = None
        candidates = dict(active)
        if show_retired:
            candidates.update(sorted(retired.items(), key=lambda item: datetime.fromisoformat(item[1][0]["_vm_retired_segment"]["removed_at"]), reverse=True))
        if not candidates and not retired:
            message = self._labels("Keine passenden Zähler vorhanden.", "No matching meters available.") if self._automatic_reading_action() or self._meter_reading_action == "reading_add" else self._labels("Keine manuell eingetragenen Zählerstände vorhanden.", "No manually entered meter readings.")
            return self.async_show_form(step_id=self._reading_step("list"), data_schema=vol.Schema({}), description_placeholders={"readings": message})
        contracts = {str(c["id"]): c for c in self.config_entry.options.get("contracts", []) if c.get("id")}
        choices = []
        for key,(m,d) in candidates.items():
            contract = resolve_direction_contract(m, contracts, d)
            label = f"{m.get('name') or self._labels('Unbekannter Zähler','Unknown meter')} · {self._labels('Verbrauch','Consumption') if d=='consumption' else self._labels('Einspeisung','Feed-in')}"
            if contract.get("name"):
                label += f" · {contract['name']}"
            retired = m.get("_vm_retired_segment")
            if retired:
                end = datetime.fromisoformat(retired["removed_at"]).astimezone(dt_util.now().tzinfo)
                label += f" · {self._labels('Ausgetauschter Zähler','Replaced meter')} {retired['physical_meter_number']} · {end.strftime(self._labels('%d.%m.%Y %H:%M','%Y-%m-%d %H:%M'))}"
            choices.append({"value":key,"label":label})
        if user_input and user_input.get("selected") in candidates:
            from copy import deepcopy
            self._meter_reading_context = user_input["selected"]
            self._meter_reading_selection = deepcopy(candidates[self._meter_reading_context])
            self._meter_reading_target = None
            self._meter_reading_evidence = []
            self._meter_reading_list_snapshot = None
            self._meter_reading_page_ids = None
            self._meter_reading_page = 0
            if self._automatic_reading_action():
                return await self.async_step_automatic_reading_date()
            return await self.async_step_meter_reading_value()
        if retired:
            choices.append({"value": "__vm_hide_retired__" if show_retired else "__vm_show_retired__", "label": self._labels("Ausgetauschte Stromzähler ausblenden", "Hide replaced electricity meters") if show_retired else self._labels("Ausgetauschte Stromzähler anzeigen", "Show replaced electricity meters")})
        return self.async_show_form(step_id=self._reading_step("select"), data_schema=vol.Schema({vol.Required("selected",default=choices[0]["value"]):_select(choices)}))

    async def async_step_automatic_reading_select(self, user_input=None):
        return await self.async_step_meter_reading_select(user_input)

    async def async_step_automatic_reading_date(self,user_input=None):
        """Select inclusive local dates; keep the exact evidence timestamps."""
        now=dt_util.now()
        pair=self._reading_candidates().get(getattr(self,"_meter_reading_context",None))
        if pair is None or pair != self._meter_reading_selection:
            return await self.async_step_meter_reading_select()
        meter,direction=pair
        retired=meter.get("_vm_retired_segment")
        last_day=min(now.date(),datetime.fromisoformat(retired["removed_at"]).astimezone(now.tzinfo).date()) if retired else now.date()
        from .settlement import resolve_direction_contract, settlement_periods
        from .automatic_readings import installation_start
        contracts={str(c["id"]):c for k in ("retired_contracts","contracts") for c in self.config_entry.options.get(k,[]) if c.get("id")}
        contract=resolve_direction_contract(meter,contracts,direction)
        try:
            period=settlement_periods(contract,last_day).get("interim")
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
            period=None
        installed=installation_start(meter,direction,now)
        first_day=period[0] if period else (installed.astimezone(now.tzinfo).date() if installed else last_day)
        first_day=min(first_day,last_day)
        day=getattr(self,"_meter_reading_day",None) or first_day.isoformat()
        end_day=getattr(self,"_meter_reading_end_day",None) or last_day.isoformat()
        errors={}
        if user_input is not None:
            try:
                # Accept old in-flight steps without exposing the old hour selector.
                day=date.fromisoformat(str(user_input.get("from_date",user_input.get("day"))))
                end_day=date.fromisoformat(str(user_input.get("to_date",user_input.get("day"))))
                if not day<=end_day<=last_day:
                    raise ValueError("Invalid measurement interval")
                self._meter_reading_day=day.isoformat()
                self._meter_reading_end_day=end_day.isoformat()
                self._meter_reading_hour="all"
                self._meter_reading_target=None
                self._meter_reading_evidence=[]
                self._meter_reading_list_snapshot=None
                self._meter_reading_page_ids=None
                self._meter_reading_page=0
                context=await self._reading_context_data()
                if context is None:
                    return await self.async_step_meter_reading_select()
                return await self._meter_reading_value_impl(context=context)
            except (ValueError,TypeError,KeyError,OSError,SQLiteError):
                errors["base"]="automatic_reading_date_invalid"
        return self.async_show_form(step_id="automatic_reading_date",data_schema=vol.Schema({
            vol.Required("from_date",default=str(day)):selector.DateSelector(selector.DateSelectorConfig()),
            vol.Required("to_date",default=str(end_day)):selector.DateSelector(selector.DateSelectorConfig())}),errors=errors)

    async def _reading_context_data(self):
        from .manual_source import read_journal
        from .measurement_history import validate_journal
        from .automatic_readings import automatic_rows, recorder_samples, daily_reading_overview
        current = self._reading_candidates().get(getattr(self,"_meter_reading_context",None))
        if not current or current != getattr(self,"_meter_reading_selection",None):
            return None
        meter,direction=current
        # A read-only daily list is a session snapshot. Reopening the date
        # selection invalidates it. Edit/delete paths never use this cache.
        cache_key = (getattr(self, "_meter_reading_context", None),
                     getattr(self, "_meter_reading_day", None),
                     getattr(self, "_meter_reading_end_day", None))
        cached = getattr(self, "_meter_reading_list_snapshot", None)
        if self._meter_reading_action == "automatic_list" and cached and cached[0] == cache_key:
            return meter, direction, None, cached[1], []
        journal=await async_database_job(self.hass,read_journal,self.hass,meter,direction)
        raw=[]
        if self._automatic_reading_action():
            from .acquisition_switch import has_automatic_history
            if not has_automatic_history(meter, direction):
                return None
            now=dt_util.now()
            day=date.fromisoformat(self._meter_reading_day)
            hour=self._meter_reading_hour
            end_day=date.fromisoformat(getattr(self,"_meter_reading_end_day",None) or self._meter_reading_day)
            from .database import runtime_store_get
            _, daily = await async_database_job(self.hass, runtime_store_get, self.hass, f"verbrauchsmonitor_daily_{meter['id']}_{direction}")
            retained = [daily[k] for k in ("last_valid_sample", "prior_valid_sample") if isinstance(daily.get(k), dict)] if isinstance(daily, dict) else []
            if self._meter_reading_action == "automatic_list":
                rows = await daily_reading_overview(self.hass,meter,direction,journal,day,end_day,now,retained)
                self._meter_reading_list_snapshot = (cache_key, rows)
                self._meter_reading_evidence = []
                return meter,direction,None,rows,[]
            raw=await recorder_samples(self.hass,meter,direction,day,now) if day==end_day else await recorder_samples(self.hass,meter,direction,day,now,end_day=end_day)
            raw = [*getattr(self, "_meter_reading_evidence", []), *raw, *retained]
            # Deduplicate exact raw observations; a durable journal/tombstone still wins.
            raw = list({json.dumps(x, sort_keys=True, ensure_ascii=False, default=str): x for x in raw if isinstance(x, dict)}.values())
            rows=await async_database_job(self.hass,partial(automatic_rows, include_live=False),self.hass,meter,direction,journal,now,raw)
            def selected(row):
                stamp=datetime.fromisoformat(row["measured_at"]).astimezone(now.tzinfo)
                return day<=stamp.date()<=end_day and (hour=="all" or stamp.hour==int(hour))
            rows=[row for row in rows if selected(row)]
            self._meter_reading_evidence=deepcopy(raw)
        else:
            rows=[r for r in validate_journal(journal)["readings"] if r["source"]=="manual"] if journal else []
        return meter,direction,journal,rows,raw

    async def async_step_meter_reading_value(self, user_input=None):
        return await self._meter_reading_value_impl(user_input)

    async def _meter_reading_value_impl(self, user_input=None, *, context=None):
        """Capture manual observations or select a source-specific edit target."""
        from .manual_source import journal_for_entry, observed_form_time, validate_observation_anchor
        from .database import append_measurement_event
        action=self._meter_reading_action
        now=dt_util.now()
        errors={}
        try:
            if context is None:
                context=await self._reading_context_data()
        except (ValueError,TypeError,OSError,SQLiteError) as err:
            _LOGGER.warning("VerbrauchsMonitor: Zählerstandshistorie nicht lesbar: %s",err)
            return self.async_abort(reason="database_error")
        if context is None:
            return await self.async_step_meter_reading_select()
        meter,direction,journal,rows,raw=context
        # Pagination is presentation only. Keep the initial stable observation
        # identities and never discard history or authorize a stale selection.
        if action != "reading_add":
            page_size = 200
            by_id = {r["id"]: r for r in rows}
            if getattr(self, "_meter_reading_page_ids", None) is None:
                self._meter_reading_page_ids = [r["id"] for r in reversed(rows)]
                self._meter_reading_page = 0
            ids = self._meter_reading_page_ids
            pages = max(1, (len(ids) + page_size - 1) // page_size)
            page = min(getattr(self, "_meter_reading_page", 0), pages - 1)
            requested = (user_input or {}).get("page_action" if action.endswith("_list") else "target_id")
            if requested in ("__vm_previous_page__", "__vm_next_page__"):
                page = max(0, min(pages-1, page + (1 if requested == "__vm_next_page__" else -1)))
                user_input = None
            self._meter_reading_page = page
            visible = [by_id[ident] for ident in ids[page*page_size:(page+1)*page_size] if ident in by_id]
            choices = [{"value":r["id"], "label":self._reading_label(r)} for r in visible]
            # Include stable IDs in selection, while disambiguating identical
            # display labels on the page without exposing technical IDs.
            from collections import Counter
            counts=Counter(c["label"] for c in choices)
            seen=Counter()
            for choice in choices:
                label=choice["label"]
                if counts[label]>1:
                    seen[label]+=1
                    choice["label"]=f"{label} ({seen[label]}/{counts[label]})"
            moves = []
            if page > 0:
                moves.append({"value":"__vm_previous_page__", "label":self._labels("Vorherige Seite", "Previous page")})
            if page+1 < pages:
                moves.append({"value":"__vm_next_page__", "label":self._labels("Nächste Seite", "Next page")})
            page_label = self._labels(f"Seite {page+1} von {pages} · {len(ids)} Messwerte", f"Page {page+1} of {pages} · {len(ids)} readings") 
            if action.endswith("_list") or (not choices and not moves):
                if user_input is not None:
                    return await self.async_step_meters()
                empty=self._labels("Keine automatisch erfassten Zählerstände im verfügbaren Verlauf.","No automatically recorded meter readings in the available history.") if self._automatic_reading_action() else self._labels("Keine manuell eingetragenen Zählerstände.","No manually entered meter readings.")
                displayed="\n\n".join(c["label"] for c in choices) or empty
                fields = {vol.Required("page_action", default="__vm_done__"): _select([{"value":"__vm_done__","label":self._labels("Anzeige beenden","Close list")}, *moves])} if moves else {}
                return self.async_show_form(step_id=self._reading_step("list"),data_schema=vol.Schema(fields),description_placeholders={"readings":(page_label+"\n\n" if page_label else "")+displayed})
            if user_input is not None:
                target=next((r for r in visible if r["id"]==user_input.get("target_id")),None)
                if target is not None:
                    from copy import deepcopy
                    self._meter_reading_target=deepcopy(target)
                    return await self.async_step_meter_reading_change()
                errors["base"]="automatic_reading_unavailable" if self._automatic_reading_action() else "manual_reading_invalid"
            return self.async_show_form(step_id=self._reading_step("target"),data_schema=vol.Schema({vol.Required("target_id",default="__vm_no_selection__"):_select([{"value":"__vm_no_selection__","label":self._labels("Zählerstand auswählen","Select reading")},*moves,*choices])}),errors=errors,description_placeholders={"page":page_label})
        default_stamp = meter.get("_vm_retired_segment", {}).get("removed_at") or now.isoformat(timespec="seconds")
        default_local=datetime.fromisoformat(default_stamp).astimezone(now.tzinfo)
        historical=default_local.date()!=now.date()
        fields={
            vol.Required("reading_date",default=default_local.date().isoformat()):selector.DateSelector(selector.DateSelectorConfig()),
            vol.Optional("specify_time",default=historical):bool,
            vol.Optional("reading_time",default=default_local.strftime("%H:%M:%S")):selector.TimeSelector(selector.TimeSelectorConfig()),
            vol.Required("reading"):str,
        }
        if user_input is not None:
            try:
                stamp=observed_form_time(user_input,now)
                value=_parse_localized_meter_reading(user_input["reading"])
                validate_observation_anchor(meter,direction,stamp,value,now)
                journal=await async_database_job(self.hass,journal_for_entry,self.hass,meter,direction,stamp)
                event=dict(id=str(uuid.uuid4()),recorded_at=now.isoformat(),action="observe",measured_at=stamp.isoformat(),value=str(value),source="manual")
                if self._reading_candidates().get(self._meter_reading_context) != self._meter_reading_selection:
                    return await self.async_step_meter_reading_select()
                await async_database_job(self.hass,append_measurement_event,self.hass,journal,event,now)
                if not meter.get("_vm_retired_segment"):
                    self.hass.bus.async_fire("verbrauchsmonitor_manual_reading_changed",{"meter_id":str(meter["id"]),"direction":direction})
                else:
                    self.hass.bus.async_fire("verbrauchsmonitor_settlement_evidence_changed", {"meter_id":str(meter["id"]), "direction":direction})
                return await self.async_step_meter_reading_saved()
            except (InvalidOperation,ValueError,KeyError,TypeError,OSError,SQLiteError) as err:
                _LOGGER.warning("VerbrauchsMonitor: Zählerstand nicht gespeichert: %s",err)
                errors["base"]="manual_reading_invalid"
        return self.async_show_form(step_id="meter_reading_value",data_schema=vol.Schema(fields),errors=errors)

    async def async_step_meter_reading_target(self,user_input=None):
        return await self.async_step_meter_reading_value(user_input)

    async def async_step_automatic_reading_target(self,user_input=None):
        return await self.async_step_meter_reading_value(user_input)

    async def async_step_meter_reading_change(self,user_input=None):
        """Confirm one immutable observation; reject stale and cross-source targets."""
        from .manual_source import parse_observed_at, validate_observation_anchor
        from .database import append_measurement_event
        from .automatic_readings import mutate_automatic, AutomaticReadingProtected
        target=getattr(self,"_meter_reading_target",None)
        errors={}
        action=self._meter_reading_action
        deleting=action.endswith("_delete")
        now=dt_util.now()
        try:
            context=await self._reading_context_data()
            if context is None:
                return await self.async_step_meter_reading_select()
            meter,direction,journal,rows,raw=context
            if target not in rows:
                self._meter_reading_target=None
                return await self._meter_reading_value_impl({"target_id": "__vm_no_selection__"}, context=context)
            if user_input is not None:
                event=dict(id=str(uuid.uuid4()),recorded_at=now.isoformat(),action="delete" if deleting else "correct",target_id=target["id"])
                if deleting:
                    if user_input.get("confirm") is not True:
                        raise ValueError("Deletion confirmation required")
                    event["confirmed"]=True
                else:
                    event["value"]=str(_parse_localized_meter_reading(user_input["reading"]))
                    validate_observation_anchor(meter,direction,parse_observed_at(target["measured_at"],now),event["value"],now)
                if self._reading_candidates().get(self._meter_reading_context) != self._meter_reading_selection:
                    return await self.async_step_meter_reading_select()
                from .manual_source import installation_identity
                stamp = parse_observed_at(target['measured_at'], now)
                from .journal_rebinding import resolve_identity
                if any(c.get('topology_exchange') and c.get(f'{direction}_reading') is not None and datetime.fromisoformat(c['timestamp'])==stamp for c in meter.get('meter_changes', [])) or any(e.get('direction')==direction and resolve_identity(meter,direction,e.get('installation_id'))==installation_identity(meter,direction) and datetime.fromisoformat(e['at'])==stamp for e in meter.get('source_transition_events', [])) or (meter.get('_vm_retired_segment') and datetime.fromisoformat(meter['_vm_retired_segment']['removed_at'])==stamp):
                    raise ValueError('Protected confirmed register boundary')
                if self._automatic_reading_action():
                    await async_database_job(self.hass,mutate_automatic,self.hass,meter,direction,target,event,now,raw)
                    self.hass.bus.async_fire("verbrauchsmonitor_automatic_reading_changed",{"meter_id":str(meter["id"]),"direction":direction})
                else:
                    await async_database_job(self.hass,partial(append_measurement_event,self.hass,journal,event,now,expected_target=target))
                    if not meter.get("_vm_retired_segment"):
                        self.hass.bus.async_fire("verbrauchsmonitor_manual_reading_changed",{"meter_id":str(meter["id"]),"direction":direction})
                    else:
                        self.hass.bus.async_fire("verbrauchsmonitor_settlement_evidence_changed", {"meter_id":str(meter["id"]), "direction":direction})
                return await self.async_step_meter_reading_saved()
        except AutomaticReadingProtected:
            errors["base"]="automatic_reading_protected"
        except (InvalidOperation,ValueError,KeyError,TypeError,OSError,SQLiteError) as err:
            _LOGGER.warning("VerbrauchsMonitor: Zählerstand nicht gespeichert: %s",err)
            errors["base"]="automatic_reading_invalid" if self._automatic_reading_action() else "manual_reading_invalid"
        if not target:
            return await self.async_step_meter_reading_value()
        fields={vol.Required("confirm",default=False):bool} if deleting else {vol.Required("reading",default=self._correction_kwh(target["value"])):str}
        return self.async_show_form(step_id=self._reading_step("delete" if deleting else "correct"),data_schema=vol.Schema(fields),errors=errors,description_placeholders={"reading":self._reading_label(target)})

    async def async_step_meter_reading_correct(self,user_input=None):
        return await self.async_step_meter_reading_change(user_input)

    async def async_step_meter_reading_delete(self,user_input=None):
        return await self.async_step_meter_reading_change(user_input)

    async def async_step_automatic_reading_correct(self,user_input=None):
        return await self.async_step_meter_reading_change(user_input)

    async def async_step_automatic_reading_delete(self,user_input=None):
        return await self.async_step_meter_reading_change(user_input)

    async def async_step_meter_reading_list(self,user_input=None):
        return await self.async_step_meter_reading_value(user_input)

    async def async_step_automatic_reading_list(self,user_input=None):
        return await self.async_step_meter_reading_list(user_input)

    async def async_step_meter_reading_saved(self,user_input=None):
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id=self._reading_step("saved"),data_schema=vol.Schema({}))

    async def async_step_automatic_reading_saved(self,user_input=None):
        return await self.async_step_meter_reading_saved(user_input)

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
            self._meter_delete_data = dict(current)
            self._meter_delete_requires_retirement = False
            return await self.async_step_meter_delete_confirm()
        self._meter_management_action = None
        self._meter_edit_id = selected
        self._meter_edit_data = dict(current)
        return await self.async_step_meter_edit()

    async def async_step_meter_delete_confirm(self, user_input=None):
        """Require confirmation before removing an active or prepared meter configuration."""
        selected = str(getattr(self, "_meter_delete_id", ""))
        meters = [dict(m) for m in self.config_entry.options.get("meters", [])]
        current = next((m for m in meters if str(m.get("id")) == selected), None)
        if current is None or not _manageable_meter(current):
            return self.async_abort(reason="meter_not_found")
        # Reuse the established retirement form for a booked legacy meter.
        # Recheck at confirmation so new payments cannot become orphaned.
        if _active_meter(current) and not current.get("dated_contract_assignments") and self.config_entry.options.get("contracts") and any(current.get(f"{d}_entity") for d in ("consumption", "feed_in")):
            from .database import load_data
            try:
                ledger = await async_database_job(self.hass, load_data, self.hass)
            except (ValueError, OSError, SQLiteError):
                return self.async_abort(reason="database_error")
            self._meter_delete_requires_retirement = any(str(row.get("meter_id")) == selected
                for key in ("bookings", "monthly_advances", "advance_rates", "physical_meter_periods")
                for row in ledger.get(key, []))
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self._meter_delete_confirmation({"base": "reset_confirmation_required"})
            if current.get("dated_contract_assignments") or getattr(self, "_meter_delete_requires_retirement", False):
                return await self._retire_dated_meter(current, user_input)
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
        fields = {vol.Required("confirm", default=False): bool}
        if item.get("dated_contract_assignments") or getattr(self, "_meter_delete_requires_retirement", False):
            fields[vol.Required("assignment_retirement_date", default=dt_util.now().date().isoformat())] = selector.DateSelector()
            for direction in ("consumption", "feed_in"):
                if item.get(f"{direction}_entity"):
                    fields[vol.Required(f"assignment_{direction}_reading")] = selector.TextSelector(selector.TextSelectorConfig())
        return self.async_show_form(
            step_id="meter_delete_confirm",
            errors=errors,
            data_schema=vol.Schema(fields),
            description_placeholders={"meter": f"{item.get('name', '')} – {item.get('meter_number', '')}", "meter_status": self._labels("aktive", "active") if _active_meter(item) else self._labels("für den Austausch vorbereitete", "prepared replacement")},
        )

    async def _retire_dated_meter(self, current, user_input):
        """Archive an installed meter without destroying assignment evidence."""
        from copy import deepcopy
        from .assignment_history import retire_meter
        from .measurement_validation import parse_reading
        from .meter_readings import current_reading
        from .backup_gate import gate_for, finish_operation
        from .exchange_recovery import exchange_lock, snapshot_entries
        from .database import prepare_exchange_intent, finish_exchange_intent, discard_unapplied_exchange_intent
        before = deepcopy(dict(self.config_entry.options))
        if next((m for m in before.get("meters", []) if m.get("id") == current.get("id")), None) != current:
            return self.async_abort(reason="exchange_preview_stale")
        now = dt_util.now()
        try:
            readings = {}
            for direction in ("consumption", "feed_in"):
                if not current.get(f"{direction}_entity"):
                    continue
                raw = str(user_input.get(f"assignment_{direction}_reading", "")).strip().replace(" ", "").replace("\u00a0", "")
                if "," in raw:
                    raw = raw.replace(".", "").replace(",", ".")
                reading = parse_reading(raw)
                observed = current_reading(self.hass.states.get(current[f"{direction}_entity"]))
                if reading is None or (observed is not None and reading > observed):
                    raise ValueError("Invalid retirement reading")
                readings[direction] = reading
            archived = retire_meter(current, user_input.get("assignment_retirement_date"), readings,
                                    {str(c["id"]): c for c in before.get("contracts", [])}, today=now.date())
        except (ValueError, KeyError, TypeError, ArithmeticError):
            return self._meter_delete_confirmation({"base": "assignment_invalid_boundary"})
        ident = str(uuid.uuid4())
        archived["assignment_events"] = [*current.get("assignment_events", []),
            {"id": ident, "at": now.isoformat(), "retired_at": archived["assignment_retired_at"]}]
        after = {**before, "meters": [archived if m.get("id") == current["id"] else m for m in before["meters"]],
                 "physical_meter_periods": deepcopy(before.get("physical_meter_periods", []))}
        try:
            async with exchange_lock(self.hass, self.config_entry.entry_id), gate_for(self.hass).operation():
                if dict(self.config_entry.options) != before:
                    return self.async_abort(reason="exchange_preview_stale")
                await finish_operation(self.hass.async_add_executor_job(prepare_exchange_intent, self.hass, self.config_entry.entry_id, ident, before, after, "assignment_retire"))
                if dict(self.config_entry.options) != before:
                    await finish_operation(self.hass.async_add_executor_job(discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, ident))
                    return self.async_abort(reason="exchange_preview_stale")
                self.hass.config_entries.async_update_entry(self.config_entry, options=after)
                await finish_operation(self.hass.async_add_executor_job(finish_exchange_intent, self.hass, self.config_entry.entry_id, ident, snapshot_entries(self.hass)))
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: meter retirement commit not verified")
            return self.async_abort(reason="exchange_commit_failed")
        self._meter_delete_id = None
        self._meter_delete_data = {}
        self._meter_management_action = None
        return await self.async_step_meter_delete_success()

    async def async_step_meter_delete_success(self, user_input=None):
        """Acknowledge a committed deletion and return to the main menu."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="meter_delete_success", data_schema=vol.Schema({}))

    async def async_step_meter_exchange_menu(self, user_input=None):
        """Separate a new physical exchange from correction of an existing one."""
        return await self.async_step_meters()

    async def async_step_reading_correction_empty(self, user_input=None):
        """No unambiguous completed exchange is available for correction."""
        if user_input is not None:
            return await self.async_step_meters()
        return self.async_show_form(step_id="reading_correction_empty", data_schema=vol.Schema({}))

    async def async_step_reading_correction_select(self, user_input=None):
        """Select an existing completed exchange by stable logical/event IDs."""
        from copy import deepcopy
        from .reading_corrections import exchange_choices
        options = self.config_entry.options
        choices = exchange_choices(options)
        if not choices:
            return await self.async_step_meters()
        rows = {f"{r['meter_id']}|{r['exchange_id']}": r for r in choices}
        labels = [{"value": key, "label": f"{r['name']} – {self._correction_date(r['timestamp'])} – {r['old_number']} → {r['new_number']}"}
                  for key, r in rows.items()]
        if user_input is not None and user_input.get("exchange") in rows:
            self._exchange_correction_target = rows[user_input["exchange"]]
            self._exchange_correction_return = "meters"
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
            _, payload = await async_database_job(self.hass, runtime_store_get, self.hass, f"{DOMAIN}_daily_{meter_id}_{direction}")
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
                await async_database_job(self.hass, validate_runtime_correction, self.hass, after, mid, now)
                ledger = await async_database_job(self.hass, load_data, self.hass)
                preview = self._correction_preview(before, after, target, definitions, audit, observed, ledger, now)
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
                await async_database_job(self.hass, validate_runtime_correction, self.hass, after, mid, dt_util.now())
                if before != dict(self.config_entry.options):
                    return self.async_abort(reason="exchange_preview_stale")
                ledger = await async_database_job(self.hass, load_data, self.hass)
                if self._correction_ledger_key(ledger, mid) != self._exchange_correction_ledger:
                    return self.async_abort(reason="exchange_preview_stale")
                intent_written = True  # even a failed return may have committed the journal
                assignment_mode = "topology_correction" if any(
                    m.get("dated_contract_assignments") != next((r.get("dated_contract_assignments") for r in before.get("meters", []) if r.get("id") == m.get("id")), None)
                    for m in after.get("meters", [])) else None
                await async_database_job(self.hass, prepare_exchange_intent, self.hass, self.config_entry.entry_id, correction_id, before, after, assignment_mode)
                if before != dict(self.config_entry.options):
                    await async_database_job(self.hass, discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, correction_id)
                    return self.async_abort(reason="exchange_preview_stale")
                self.hass.config_entries.async_update_entry(self.config_entry, options=after)
                await async_database_job(self.hass, finish_exchange_intent, self.hass, self.config_entry.entry_id, correction_id, snapshot_entries(self.hass))
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: meter reading correction not verified complete")
            if intent_written:
                try:
                    from .database import exchange_intents
                    if await self.hass.config_entries.async_reload(self.config_entry.entry_id):
                        intents = await async_database_job(self.hass, exchange_intents, self.hass, self.config_entry.entry_id)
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
            return await self.async_step_meters()
        return self.async_show_form(step_id="reading_correction_success", data_schema=vol.Schema({}))

    async def _commit_register_change(self, before, after, ident, assignment_mode=None):
        """Use the existing recoverable options intent and hold backup admission."""
        from .exchange_recovery import exchange_lock, snapshot_entries
        from .backup_gate import gate_for, finish_operation
        from .database import prepare_exchange_intent, finish_exchange_intent, discard_unapplied_exchange_intent
        async with exchange_lock(self.hass, self.config_entry.entry_id), gate_for(self.hass).operation():
            if before != dict(self.config_entry.options):
                raise ValueError("Stale configuration")
            await finish_operation(self.hass.async_add_executor_job(prepare_exchange_intent, self.hass, self.config_entry.entry_id, ident, before, after, assignment_mode))
            if before != dict(self.config_entry.options):
                await finish_operation(self.hass.async_add_executor_job(discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, ident))
                raise ValueError("Stale configuration")
            self.hass.config_entries.async_update_entry(self.config_entry, options=after)
            await finish_operation(self.hass.async_add_executor_job(finish_exchange_intent, self.hass, self.config_entry.entry_id, ident, snapshot_entries(self.hass)))

    async def async_step_historical_repair(self, user_input=None):
        """Select a conflicting dated assignment or retired register grouping."""
        from .historical_repair import assignment_candidates, register_candidates
        from .register_collision import conflicts
        from .database import register_collision_sources
        before = deepcopy(dict(self.config_entry.options))
        try:
            raw, ledger, runtime = await async_database_job(self.hass, register_collision_sources, self.hass)
        except (OSError, SQLiteError, ValueError):
            return self.async_abort(reason='exchange_commit_failed')
        meters = {str(m['id']): m for m in before.get('meters', []) if m.get('id')}
        choices = {}
        for mid, direction in assignment_candidates(before):
            label = self._labels('Vertragszuordnung', 'Contract assignment')
            d = self._labels('Verbrauch','Consumption') if direction == 'consumption' else self._labels('Einspeisung','Feed-in')
            choices[f'a:{mid}:{direction}'] = (dict(kind='assignment', meter_id=mid, direction=direction), f"{label} · {meters[mid].get('name') or self._labels('Unbenannter Zähler','Unnamed meter')} · {d}")
        for mid in register_candidates(before):
            if mid in meters:
                label = self._labels('Physische Registerzuordnung', 'Physical register grouping')
                choices[f'r:{mid}'] = (dict(kind='register', meter_id=mid), f"{label} · {meters[mid].get('name') or self._labels('Unbenannter Zähler','Unnamed meter')}")
        from .journal_rebinding import candidates as journal_candidates
        for mid, direction in journal_candidates(before, runtime):
            label = self._labels("Aktives Messjournal zuordnen", "Assign active measurement journal")
            d = self._labels("Verbrauch", "Consumption") if direction == "consumption" else self._labels("Einspeisung", "Feed-in")
            choices[f"j:{mid}:{direction}"] = (dict(kind="journal_rebind", meter_id=mid, direction=direction), f"{label} · {meters[mid].get('name') or self._labels('Unbenannter Zähler','Unnamed meter')} · {d}")
        collision_groups = sorted(conflicts(before, raw))
        if len(collision_groups) > 1:
            label = self._labels("Alle doppelten Registerzuordnungen gemeinsam prüfen", "Review all duplicate register assignments together")
            choices["collision:all"] = (dict(kind="collision", segment_ids=collision_groups), f"{label} · {len(collision_groups)}")
        for index, ident in enumerate(collision_groups, 1):
            label = self._labels('Doppelte Registerzuordnung', 'Duplicate register assignment')
            evidence = [r for r in [*before.get('physical_meter_periods', []), *(item['payload'] for item in raw)] if str(r.get('id')) == ident]
            names = sorted({str(meters.get(str(r.get('meter_id')), {}).get('name') or self._labels('Unbenannter Zähler','Unnamed meter')) for r in evidence})
            numbers = sorted({str(r['physical_meter_number']) for r in evidence if r.get('physical_meter_number')})
            choices[f'd:{ident}'] = (dict(kind='collision', segment_id=ident), f"{label} {index}/{len(collision_groups)} · {', '.join(names + numbers)}")
        from .coordinated_history import candidates as coordinated_candidates
        for (mid, direction, day), mode in coordinated_candidates(before, ledger).items():
            label = self._labels('Abrechnungsgrenze', 'Settlement boundary')
            d = self._labels('Verbrauch','Consumption') if direction=='consumption' else self._labels('Einspeisung','Feed-in')
            choices[f'c:{mid}:{direction}:{day}'] = (dict(kind='coordinated',meter_id=mid,direction=direction,boundary_date=day),f"{label} · {meters[mid].get('name') or self._labels('Unbenannter Zähler','Unnamed meter')} · {d} · {day}")
        if not choices:
            return self.async_abort(reason="historical_repair_no_candidates")
        if user_input is not None and user_input.get('selected') in choices:
            command = choices[user_input['selected']][0]
            self._meter_historical_before = before
            self._meter_historical_command = {**command, 'at': dt_util.now().isoformat()}
            self._meter_historical_ident = str(uuid.uuid4())
            self._meter_historical_boundaries = []
            if command['kind'] == 'assignment':
                return await self.async_step_historical_repair_boundary()
            if command['kind'] in ('collision', 'journal_rebind'):
                return await self.async_step_historical_repair_evidence()
            if command['kind'] == 'coordinated':
                return await self.async_step_historical_repair_coordinated()
            return await self.async_step_historical_repair_register()
        return self.async_show_form(step_id='historical_repair', data_schema=vol.Schema({
            vol.Required('selected'): _select([{'value': key, 'label': label} for key, (_, label) in choices.items()])
        }), errors={'base':'historical_repair_invalid'} if user_input is not None else {})

    async def async_step_historical_repair_boundary(self, user_input=None):
        """Collect each original conflicting boundary separately with a native form."""
        from .historical_repair import assignment_rows
        from .settlement import assignment_link
        from .measurement_validation import parse_reading
        before = getattr(self, '_meter_historical_before', None)
        command = getattr(self, '_meter_historical_command', None)
        if not before or not command or before != dict(self.config_entry.options):
            return self.async_abort(reason='exchange_preview_stale')
        meter = next(m for m in before['meters'] if str(m['id']) == command['meter_id'])
        rows = assignment_rows(meter, command['direction'])
        index = len(self._meter_historical_boundaries)
        if index >= len(rows)-1:
            self._meter_historical_command['boundaries'] = deepcopy(self._meter_historical_boundaries)
            return await self.async_step_historical_repair_evidence()
        left, right = rows[index:index+2]
        if user_input is not None:
            try:
                day = date.fromisoformat(user_input['boundary_date']).isoformat()
                values = {k: parse_reading(str(user_input[k]).replace(',', '.')) for k in ('closing','opening')}
                if any(v is None for v in values.values()):
                    raise ValueError('Invalid reading')
            except (ValueError, KeyError, TypeError):
                pass
            else:
                selected_contract = user_input.get('contract_id', left['contract_id'])
                if selected_contract == assignment_link(left['meter_snapshot'], command['direction']):
                    self._meter_historical_boundaries.append(dict(date=day, contract_id=selected_contract, **{k:str(v) for k,v in values.items()}))
                    return await self.async_step_historical_repair_boundary()
        contracts = {str(c['id']): c.get('name') or self._labels('Unbenannter Vertrag','Unnamed contract') for c in [*before.get('retired_contracts', []), *before.get('contracts', [])]}
        detail = f"{index+1}/{len(rows)-1} · {escape(str(contracts.get(left['contract_id'],self._labels('Unbekannter Vertrag','Unknown contract'))))} → {escape(str(contracts.get(right['contract_id'],self._labels('Unbekannter Vertrag','Unknown contract'))))}\n{escape(str(left.get('end')))} / {escape(str(right['start']))}"
        return self.async_show_form(step_id='historical_repair_boundary', data_schema=vol.Schema({
            vol.Required('contract_id', default=left['contract_id'] if left['contract_id'] in contracts else assignment_link(left['meter_snapshot'], command['direction'])): _select([{'value':cid,'label':str(name)} for cid,name in contracts.items()]),
            vol.Required('boundary_date', default=right['start']): selector.DateSelector(),
            vol.Required('closing', default=str(left.get('closing') or '')): str,
            vol.Required('opening', default=str(right['opening'])): str,
        }), description_placeholders={'details': detail}, errors={'base':'historical_repair_invalid'} if user_input is not None else {})

    async def async_step_historical_repair_register(self, user_input=None):
        """Select proven historical or current registers of one physical installation."""
        from .historical_repair import register_candidates
        before = getattr(self, '_meter_historical_before', None)
        command = getattr(self, '_meter_historical_command', None)
        if not before or not command or before != dict(self.config_entry.options):
            return self.async_abort(reason='exchange_preview_stale')
        rows = register_candidates(before).get(command['meter_id'], [])
        choices = []
        for row in rows:
            d = self._labels('Verbrauch','Consumption') if row['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
            choices.append({'value': row['id'], 'label': f"{d} · {row.get('physical_meter_number') or '—'} · {row.get('installed_at') or '—'} → {row.get('removed_at') or self._labels('aktiv','active')}"})
        self._disambiguate_display_choices(choices)
        if user_input is not None:
            ids = user_input.get('segment_ids', [])
            if isinstance(ids,list) and ids and len(ids)==len(set(ids)) and set(ids) <= {c['value'] for c in choices}:
                self._meter_historical_command['segment_ids'] = list(ids)
                return await self.async_step_historical_repair_evidence()
        return self.async_show_form(step_id='historical_repair_register', data_schema=vol.Schema({
            vol.Required('segment_ids'): selector.SelectSelector(selector.SelectSelectorConfig(options=choices,multiple=True,mode=selector.SelectSelectorMode.LIST))
        }), errors={'base':'historical_repair_invalid'} if user_input is not None else {})

    async def async_step_historical_repair_coordinated(self, user_input=None):
        """Collect a proven boundary and optionally a confirmed contractual date."""
        from .assignment_history import timeline
        from .measurement_validation import parse_reading
        before = getattr(self,'_meter_historical_before',None)
        command = getattr(self,'_meter_historical_command',None)
        if not before or not command or before != dict(self.config_entry.options):
            return self.async_abort(reason='exchange_preview_stale')
        meter = next(m for m in before['meters'] if str(m['id'])==command['meter_id'])
        rows = timeline(meter,command['direction'])
        dated = bool(rows)
        from .settlement import assignment_link
        from .coordinated_history import _SCHEDULE
        contract = next((c for c in before.get('contracts', []) if str(c.get('id'))==assignment_link(meter,command['direction'])),None) if not dated else None
        if user_input is not None:
            try:
                day = date.fromisoformat(user_input.get('new_date') or command['boundary_date']).isoformat()
                value = parse_reading(str(user_input['reading']).replace(',','.'))
                current = None if dated else parse_reading(str(user_input['current_reading']).replace(',','.'))
                if value is None or (not dated and (current is None or current < value)):
                    raise ValueError('Invalid reading')
                schedule=None
                if user_input.get('adjust_period_plan'):
                    if not contract or day==command['boundary_date']:
                        raise ValueError('No outer date correction')
                    schedule={k:deepcopy(contract[k]) for k in _SCHEDULE if k in contract}
                    for key in ('contract_start','billing_period_start','contract_end'):
                        if user_input.get(key):
                            schedule[key]=date.fromisoformat(user_input[key]).isoformat()
                            if key == 'billing_period_start' and 'billing_start' in schedule:
                                schedule['billing_start']=schedule[key]
                        elif key in ('contract_end','billing_period_start') and key in user_input:
                            schedule.pop(key, None)
                            if key == 'billing_period_start':
                                schedule.pop('billing_start', None)
                    if validate_contract_dates(schedule):
                        raise ValueError('Invalid contract period dates')
                    if 'billing_period_months' in user_input:
                        schedule['billing_period_months']=editable_billing_duration(
                            {**schedule, 'billing_period_months': user_input['billing_period_months']},
                            contract.get('billing_period_months',12))
            except (ValueError,KeyError,TypeError):
                pass
            else:
                self._meter_historical_command = {k:v for k,v in command.items() if k!='schedule'} | {'new_date':day,'reading':str(value),'current_reading':None if dated else str(current)}
                if schedule is not None:
                    self._meter_historical_command['schedule']=schedule
                return await self.async_step_historical_repair_evidence()
        fields = {vol.Required('new_date',default=command['boundary_date']): selector.DateSelector()}
        fields[vol.Required('reading')] = str
        if not dated:
            fields[vol.Required('current_reading')] = str
            if contract:
                fields[vol.Optional('adjust_period_plan',default=False)]=bool
                for key in ('contract_start','contract_end'):
                    current=contract.get(key)
                    field=vol.Optional(key,default=current) if current else vol.Optional(key)
                    fields[field]=selector.DateSelector()
                fields[vol.Optional('billing_period_months',default=int(contract.get('billing_period_months') or 12))]=_num(1,MAX_BILLING_PERIOD_MONTHS,1)
                current=contract.get('billing_period_start') or contract.get('billing_start')
                fields[vol.Optional('billing_period_start',default=current) if current else vol.Optional('billing_period_start')]=selector.DateSelector()
        return self.async_show_form(step_id='historical_repair_coordinated',data_schema=_BillingFormSchema(fields),description_placeholders={'details':escape(command['boundary_date'])},errors={'base':'historical_repair_invalid'} if user_input is not None else {})

    async def async_step_historical_repair_evidence(self, user_input=None):
        """Rebuild the preview against committed ledger evidence off the event loop."""
        from .historical_repair import stage
        from .database import load_data
        before = getattr(self, '_meter_historical_before', None)
        command = getattr(self, '_meter_historical_command', None)
        if not before or not command or before != dict(self.config_entry.options):
            return self.async_abort(reason='exchange_preview_stale')
        errors = {}
        if user_input is not None:
            command = {**command, 'reason':str(user_input.get('reason','')).strip()}
            try:
                if command['kind'] == 'collision':
                    from .register_collision import stage as stage_collision
                    from .database import register_collision_sources
                    raw, ledger, runtime = await async_database_job(self.hass, register_collision_sources, self.hass)
                    after = await self.hass.async_add_executor_job(stage_collision,before,raw,ledger,runtime,command,self._meter_historical_ident)
                elif command['kind']=='journal_rebind':
                    from .journal_rebinding import stage as rebind_stage
                    from .database import register_collision_sources
                    _, ledger, runtime = await async_database_job(self.hass, register_collision_sources, self.hass)
                    after = await self.hass.async_add_executor_job(rebind_stage,before,ledger,runtime,command,self._meter_historical_ident)
                elif command['kind']=='coordinated':
                    from .coordinated_history import stage as coordinated_stage
                    from .database import register_collision_sources
                    _, ledger, runtime = await async_database_job(self.hass,register_collision_sources,self.hass)
                    after, originals, planned = await self.hass.async_add_executor_job(coordinated_stage,before,ledger,command,self._meter_historical_ident,runtime,getattr(self.hass.config,'time_zone','UTC') or 'UTC')
                    self._meter_historical_previews = list(zip(originals,planned,strict=True))
                else:
                    ledger = await async_database_job(self.hass,load_data,self.hass)
                    after = await self.hass.async_add_executor_job(stage,before,ledger,command,self._meter_historical_ident)
            except (ValueError, KeyError, TypeError, ArithmeticError):
                errors['base']='historical_repair_invalid'
            except (OSError, SQLiteError):
                errors['base']='database_error'
            else:
                self._meter_historical_command = command
                self._meter_historical_after = after
                return await self.async_step_historical_repair_confirm()
        return self.async_show_form(step_id='historical_repair_evidence', data_schema=vol.Schema({vol.Required('reason'):str}), errors=errors)

    async def async_step_historical_repair_confirm(self, user_input=None):
        """Commit the exact confirmed preview via the existing recovery journal."""
        before = getattr(self, '_meter_historical_before', None)
        after = getattr(self, '_meter_historical_after', None)
        command = getattr(self, '_meter_historical_command', None)
        if not before or not after or not command or before != dict(self.config_entry.options):
            return self.async_abort(reason='exchange_preview_stale')
        errors = {}
        if user_input is not None:
            if user_input.get('confirm') is not True:
                errors['base']='reset_confirmation_required'
            else:
                try:
                    await self._commit_register_change(before,after,self._meter_historical_ident,assignment_mode={'collision':'register_collision_repair','coordinated':'coordinated_history','journal_rebind':'journal_rebinding'}.get(command['kind'],'historical_repair'))
                except ValueError:
                    errors['base']='historical_repair_invalid'
                except Exception:
                    _LOGGER.exception('VerbrauchsMonitor: historical repair not verified')
                    return self.async_abort(reason='exchange_commit_failed')
                else:
                    return await self.async_step_meter_assignment_success()
        if command['kind']=='assignment':
            names = {str(c['id']): c.get('name') or self._labels('Unbenannter Vertrag','Unnamed contract') for c in [*before.get('retired_contracts', []), *before.get('contracts', [])]}
            details = '\n'.join(f"{names.get(b.get('contract_id'), self._labels('Unbekannter Vertrag','Unknown contract'))} · {b['date']} · {b['closing']} / {b['opening']} kWh" for b in command['boundaries'])
        elif command['kind']=='coordinated':
            details = f"{command['boundary_date']} → {command['new_date']} · {command['reading']} kWh"
            if command['current_reading'] is not None:
                first = any(old['period_start']==command['boundary_date'] for old,_ in self._meter_historical_previews)
                details += '\n' + (self._labels('Erster historischer Anfangsstand wird korrigiert.', 'First historical opening reading will be corrected.') if first else self._labels('Laufender Anfangsstand wird korrigiert.', 'Current opening reading will be corrected.'))
            if command.get('schedule') is not None:
                old_plan=next(c for c in before['contracts'] if str(c['id'])==str(self._meter_historical_previews[0][0]['contract_id']))
                new_plan=command['schedule']
                details += '\n' + self._labels('Vertragsperiodenplan:', 'Contract period plan:')
                for key,de,en in (('contract_start','Vertragsbeginn','Contract start'),('billing_period_start','Abrechnungsbeginn','Billing start'),('contract_end','Vertragsende','Contract end'),('billing_period_months','Abrechnungsdauer (Monate)','Billing duration (months)')):
                    if key in old_plan or key in new_plan:
                        details += f"\n{self._labels(de,en)}: {old_plan.get(key,'–')} → {new_plan.get(key,'–')}"
            for old,new in self._meter_historical_previews:
                a,b = old['result_snapshot']['lines'][0],new['result_snapshot']['lines'][0]
                details += f"\n{old['contract_snapshot'].get('name') or self._labels('Unbekannter Vertrag','Unknown contract')} · {old['period_start']} – {old['period_end']} → {new['period_start']} – {new['period_end']} · {a['energy_kwh']} → {b['energy_kwh']} kWh · {a['balance']} → {b['balance']} €"
        elif command['kind']=='journal_rebind':
            details = self._labels('Alle ursprünglichen Beobachtungen und Korrekturen bleiben erhalten. Nur die Journalidentität wird geändert.', 'All original observations and corrections are preserved. Only the journal identity changes.')
        elif command['kind']=='collision':
            from .register_collision import event_for
            event = event_for({'id':self._meter_historical_ident,'after':after})
            original = event['original']
            from .register_collision import collision_ids
            details = self._labels('Betroffene Registergruppen:', 'Affected register groups:') + f' {len(collision_ids(command))}'
            details += '\n' + self._labels('Kopien in Konfiguration / SQLite:', 'Copies in configuration / SQLite:') + f" {len(original['options'])} / {len(original['sql'])}"
            for row in event['replacement']:
                direction = self._labels('Verbrauch','Consumption') if row['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
                details += f"\n{direction} · {row.get('physical_meter_number') or '—'} · {row['installed_at']} → {row.get('removed_at') or self._labels('aktiv','active')} · {row['start_reading']} → {row.get('end_reading') or '—'} kWh"
        else:
            chosen = set(command['segment_ids'])
            details = '\n'.join(f"{self._labels('Verbrauch','Consumption') if r['direction']=='consumption' else self._labels('Einspeisung','Feed-in')} · {r.get('physical_meter_number') or '—'} · {r.get('installed_at') or '—'} – {r.get('removed_at') or self._labels('aktiv','active')}" for r in after.get('physical_meter_periods', []) if r.get('id') in chosen)
        return self.async_show_form(step_id='historical_repair_confirm', data_schema=vol.Schema({vol.Required('confirm',default=False):bool}), description_placeholders={'details':escape(details)+'\n\n'+escape(command['reason'])}, errors=errors)

    def _logical_topology_candidates(self, options):
        """Offer commissioned areas; the backend validates complete shared scopes."""
        return {str(m["id"]):m for m in options.get("meters", []) if _active_meter(m)
                and not m.get("deferred_direction_contracts")
                and any(m.get(f"{d}_entity") for d in ("consumption", "feed_in"))}

    async def async_step_logical_topology(self, user_input=None):
        """Choose one predecessor for a split or two for a merge."""
        from datetime import time
        before=deepcopy(dict(self.config_entry.options))
        candidates=self._logical_topology_candidates(before)
        if not candidates:
            return await self.async_step_meter_exchange_unavailable()
        now=dt_util.now()
        choices=[{"value":mid,"label":str(m.get("name") or self._labels("Unbenannter Bereich","Unnamed area"))} for mid,m in candidates.items()]
        excluded = [str(m.get("name") or self._labels("Unbenannter Bereich","Unnamed area")) for m in before.get("meters",[]) if _active_meter(m) and m.get("deferred_direction_contracts")]
        if user_input is not None:
            try:
                ids=user_input["selected_meters"]
                if not isinstance(ids,list) or len(ids) not in (1,2) or len(set(ids))!=len(ids) or set(ids)-candidates.keys():
                    raise ValueError("Invalid predecessors")
                day=date.fromisoformat(user_input["effective_date"])
                at=datetime.combine(day,time.min,tzinfo=now.tzinfo)
                if at>now:
                    raise ValueError("Future transition")
                self._exchange_logical_before=before
                self._exchange_logical_args={"predecessors":ids,"at":at,"transaction":str(uuid.uuid4())}
                return await self.async_step_logical_topology_readings()
            except (ValueError,TypeError,KeyError):
                pass
        return self.async_show_form(step_id="logical_topology",data_schema=vol.Schema({
            vol.Required("selected_meters"):selector.SelectSelector(selector.SelectSelectorConfig(options=choices,multiple=True,mode=selector.SelectSelectorMode.LIST)),
            vol.Required("effective_date",default=now.date().isoformat()):selector.DateSelector(selector.DateSelectorConfig())}),
            description_placeholders={"excluded": (self._labels("Nicht auswählbar (Vertragszuordnung ausstehend): ","Unavailable (contract assignment pending): ") + ", ".join(excluded)) if excluded else ""},
            errors={"base":"logical_topology_invalid"} if user_input is not None else {})

    async def async_step_logical_topology_readings(self,user_input=None):
        """Collect verified predecessor readings and evidence first."""
        return await self._logical_topology_form(user_input, successors=False)

    async def async_step_logical_topology_successors(self,user_input=None):
        """Collect new areas only after the previous readings have been checked."""
        return await self._logical_topology_form(user_input, successors=True)

    async def _logical_topology_form(self,user_input=None, *, successors):
        """Stage both forms; the final confirmation remains the only write."""
        from .logical_topology import stage_logical_transition, DIRECTIONS
        from .settlement import contract_billing_directions
        from .measurement_validation import reading_from_state
        before=getattr(self,"_exchange_logical_before",None); args=getattr(self,"_exchange_logical_args",None)
        if before is None or not args or before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        old=[self._logical_topology_candidates(before)[mid] for mid in args["predecessors"]]
        count=3-len(old); directions=[d for d in DIRECTIONS if any(m.get(f"{d}_entity") for m in old)]
        fields={}; choices={}; labels=[]
        from html import escape
        for i,m in enumerate(old,1):
            labels.append(f"{i}: {escape(str(m.get('name') or self._labels('Unbenannter Bereich','Unnamed area')))}")
            for d in directions:
                if m.get(f"{d}_entity"):
                    fields[vol.Required(f"old_{i}_{d}")]=str
        for d in directions:
            choices[d]=[{"value":"__none__","label":self._labels("Nicht vorhanden","Not configured")},
                        *[{"value":str(c["id"]),"label":str(c.get("name") or self._labels("Unbenannter Vertrag","Unnamed contract"))} for c in before.get("contracts",[]) if d in contract_billing_directions(c)]]
        for i in range(1,count+1):
            fields[vol.Required(f"new_{i}_name")]=str
            fields[vol.Optional(f"new_{i}_number")]=str
            for d in directions:
                fields[vol.Required(f"new_{i}_{d}_contract",default="__none__")]=_select(choices[d])
                fields[vol.Optional(f"new_{i}_{d}_opening")]=str
                fields[vol.Required(f"new_{i}_{d}_manual",default=False)]=bool
                fields[vol.Optional(f"new_{i}_{d}_entity")]=_entity()
        fields[vol.Required("evidence")]=str
        from .accounting_ownership import billing_scope_key
        if any(billing_scope_key(m)[0]=='contract' for m in old):
            fields[vol.Optional("shared_finance",default=False)]=bool
        page = "logical_topology_successors" if successors else "logical_topology_readings"
        old_fields = {k:v for k,v in fields.items() if not str(getattr(k,"schema",getattr(k,"name",k))).startswith("new_")}
        new_fields = {k:v for k,v in fields.items() if str(getattr(k,"schema",getattr(k,"name",k))).startswith("new_")}
        if not successors and user_input is not None and "new_1_name" not in user_input:
            try:
                if not str(user_input["evidence"]).strip():
                    raise ValueError("Missing evidence")
                for k in old_fields:
                    if str(getattr(k,"schema",getattr(k,"name",k))).startswith("old_") and _parse_localized_decimal(user_input[str(getattr(k,"schema",getattr(k,"name",k)))]) < 0:
                        raise ValueError("Negative reading")
                self._exchange_logical_old_input = dict(user_input)
                return await self.async_step_logical_topology_successors()
            except (ValueError,TypeError,KeyError,ArithmeticError):
                return self.async_show_form(step_id=page,data_schema=vol.Schema(old_fields),description_placeholders={"predecessors":" / ".join(labels)},errors={"base":"logical_topology_invalid"})
        if successors and user_input is not None:
            user_input={**getattr(self,"_exchange_logical_old_input",{}),**user_input}
        if user_input is not None:
            try:
                closings={str(m["id"]):{d:format(_parse_localized_decimal(user_input[f"old_{i}_{d}"]),"f") for d in directions if m.get(f"{d}_entity")} for i,m in enumerate(old,1)}
                successors=[]
                for i in range(1,count+1):
                    registers={}
                    for d in directions:
                        prefix=f"new_{i}_{d}_"; cid=user_input[prefix+"contract"]
                        if cid=="__none__":
                            if user_input.get(prefix+"opening") not in (None,"") or user_input.get(prefix+"entity") or user_input.get(prefix+"manual"):
                                raise ValueError("Unused register values")
                            continue
                        opening=format(_parse_localized_decimal(user_input[prefix+"opening"]),"f")
                        manual=user_input[prefix+"manual"]; entity=user_input.get(prefix+"entity") or ""
                        if not manual:
                            value=reading_from_state(self.hass.states.get(entity))
                            if value is None or value<Decimal(opening):
                                raise ValueError("Invalid automatic opening")
                        registers[d]={"contract_id":cid,"opening":opening,"manual":manual,"entity":entity}
                    successors.append({"name":user_input[f"new_{i}_name"],"number":user_input.get(f"new_{i}_number") or "","registers":registers})
                command={**args,"closings":closings,"successors":successors,"now":dt_util.now(),"evidence":user_input["evidence"]}
                if user_input.get("shared_finance") is True:
                    from .database import load_data
                    from .temporal_advances import fingerprint
                    ledger=await async_database_job(self.hass,load_data,self.hass)
                    command.update(shared_finance=True,shared_finance_fingerprint=fingerprint(ledger))
                after=stage_logical_transition(before,**command)
                if command.get("shared_finance"):
                    from .logical_topology import validate_intent
                    await self.hass.async_add_executor_job(validate_intent,before,after,command["transaction"],ledger)
                self._exchange_logical_command=command; self._exchange_logical_after=after
                lines=[]; names={str(c["id"]):str(c.get("name") or self._labels("Unbenannter Vertrag","Unnamed contract")) for c in before.get("contracts",[])}
                direction_label=lambda d:self._labels("Verbrauch","Consumption") if d=="consumption" else self._labels("Einspeisung","Feed-in")
                for m in old:
                    lines.append(escape(str(m.get("name") or self._labels("Unbenannter Bereich","Unnamed area")))+" — "+self._labels("Endstand","Closing reading")+": "+", ".join(f"{direction_label(d)} {self._correction_kwh(v)} kWh" for d,v in closings[str(m["id"])].items()))
                for spec in successors:
                    lines.append(escape(spec["name"])+" — "+self._labels("Anfangsstand","Opening reading")+": "+", ".join(f"{direction_label(d)} {self._correction_kwh(r['opening'])} kWh ({escape(names[r['contract_id']])})" for d,r in spec["registers"].items()))
                if command.get("shared_finance"):
                    lines.append(self._labels("Gemeinsame Abschläge: Fällige Altabschläge bleiben ihren bisherigen Mitgliedern zugeordnet. Ab dem Stichtag gelten die expliziten Raten der verbleibenden Mitglieder; ohne explizite Raten wird der Vertragsabschlag einmal berücksichtigt. Neue unabhängige Bereiche verwenden ihre eigenen Verträge. Bestätige diese Regel nur, wenn sie den Vertragsunterlagen entspricht.",
                        "Shared advances: previous due instalments retain their members. From the effective date, remaining members' explicit rates apply; without explicit rates the contract advance is counted once. New independent areas use their own contracts. Confirm this rule only if it matches the contract evidence."))
                self._exchange_logical_preview=args["at"].date().isoformat()+"\n\n"+"\n\n".join(lines)+"\n\n"+escape(command["evidence"])
                return await self.async_step_logical_topology_confirm()
            except (ValueError,TypeError,KeyError,ArithmeticError):
                pass
        return self.async_show_form(step_id=page,data_schema=vol.Schema(new_fields if successors else old_fields),description_placeholders={"predecessors":" / ".join(labels)},errors={"base":"logical_topology_invalid"} if user_input is not None else {})

    async def async_step_logical_topology_confirm(self,user_input=None):
        """Store the verified transition atomically without moving historic bookings."""
        from .logical_topology import stage_logical_transition
        before=getattr(self,"_exchange_logical_before",None); after=getattr(self,"_exchange_logical_after",None); command=getattr(self,"_exchange_logical_command",None)
        if before is None or after is None or not command or before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        if user_input is not None and user_input.get("confirm") is True:
            try:
                if stage_logical_transition(before,**command)!=after:
                    raise ValueError("Changed logical transition preview")
                await self._commit_register_change(before,after,command["transaction"],assignment_mode="logical_topology")
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: logical transition not verified")
                return self.async_abort(reason="exchange_commit_failed")
            return await self.async_step_logical_topology_success()
        return self.async_show_form(step_id="logical_topology_confirm",data_schema=vol.Schema({vol.Required("confirm",default=False):bool}),description_placeholders={"preview":self._exchange_logical_preview},errors={"base":"reset_confirmation_required"} if user_input is not None else {})

    async def async_step_logical_topology_success(self,user_input=None):
        """Acknowledge only a verified transition."""
        if user_input is not None:
            return await self.async_step_meters()
        return self.async_show_form(step_id="logical_topology_success",data_schema=vol.Schema({}))

    async def async_step_topology_exchange(self, user_input=None):
        """Select physical installations, rather than deleting logical meters."""
        from .topology_runtime import groups, selected_registers, physical_number
        from .manual_source import parse_observed_at
        before = deepcopy(dict(self.config_entry.options))
        available = groups(before)
        if not available:
            return await self.async_step_meter_exchange_unavailable()
        choices = []
        for ident, registers in available.items():
            label = " / ".join(dict.fromkeys(str(m.get("name") or self._labels("Stromzähler", "Electricity meter")) for m,d in registers))
            number = physical_number(*registers[0])
            choices.append({"value":ident,"label":f"{label} · {number}" if number else label})
        schema = vol.Schema({
            vol.Required("selected_groups"):selector.SelectSelector(selector.SelectSelectorConfig(options=choices,multiple=True,mode=selector.SelectSelectorMode.LIST)),
            vol.Required("replacement_count"):_select([{"value":"1","label":self._labels("Ein physischer Zähler", "One physical meter")},{"value":"2","label":self._labels("Zwei physische Zähler", "Two physical meters")}]),
            vol.Required("exchange_date",default=dt_util.now().date().isoformat()):selector.DateSelector(selector.DateSelectorConfig()),
            vol.Required("exchange_time",default="08:00:00"):selector.TimeSelector(selector.TimeSelectorConfig())})
        if user_input is not None:
            try:
                selected=user_input["selected_groups"]
                registers=selected_registers(before,selected)
                count=int(user_input["replacement_count"])
                if count not in (1,2) or count>len(registers):
                    raise ValueError("Invalid replacement count")
                local_now=dt_util.now()
                if "exchange_datetime" in user_input:
                    stamp=parse_observed_at(user_input["exchange_datetime"],local_now).astimezone(local_now.tzinfo)
                else:
                    from datetime import time
                    wall=datetime.combine(date.fromisoformat(user_input["exchange_date"]), time.fromisoformat(user_input["exchange_time"]))
                    if wall.tzinfo is not None:
                        raise ValueError("Unexpected time offset")
                    stamp=wall.replace(tzinfo=local_now.tzinfo)
                    # Reject nonexistent or ambiguous civil times rather than invent a timestamp.
                    if stamp.utcoffset()!=stamp.replace(fold=1).utcoffset():
                        raise ValueError("Ambiguous or nonexistent local time")
                self._exchange_topology_before=before
                self._exchange_topology_args=dict(group_ids=selected,replacement_count=count,at=stamp,transaction=str(uuid.uuid4()))
                return await self.async_step_topology_exchange_readings()
            except (ValueError,TypeError,KeyError):
                pass
        return self.async_show_form(step_id="topology_exchange",data_schema=schema,errors={"base":"topology_invalid"} if user_input is not None else {})

    async def async_step_topology_exchange_readings(self, user_input=None):
        """Require both observed boundaries for every affected register."""
        from .topology_runtime import selected_registers, stage_topology, register_direction
        before=getattr(self,"_exchange_topology_before",None)
        args=getattr(self,"_exchange_topology_args",None)
        if before is None or args is None or before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        registers=selected_registers(before,args["group_ids"])
        fields={}
        for key in registers if args["replacement_count"]==2 else ("combined",):
            fields[vol.Optional(f"{key}_number")]=str
        for slot in registers:
            d = register_direction(slot)
            fields[vol.Required(f"{slot}_closing")]=str
            fields[vol.Required(f"{slot}_opening")]=str
            fields[vol.Required(f"{slot}_manual",default=False)]=bool
            fields[vol.Optional(f"{slot}_entity")]=_entity()
            fields[vol.Optional(f"{slot}_power_entity")]=_entity()
            if args["at"].hour == args["at"].minute == args["at"].second == args["at"].microsecond == 0:
                from .assignment_history import effective_link
                from .settlement import contract_billing_directions
                contracts = {str(c["id"]): c for c in before.get("contracts", [])}
                current = effective_link(registers[slot], d, contracts)
                candidates = [{"value": cid, "label": str(c.get("name") or self._labels("Vertrag", "Contract"))}
                              for cid, c in contracts.items() if cid != current and d in contract_billing_directions(c)]
                if candidates:
                    fields[vol.Optional(f"{slot}_target_contract")]=_select(candidates)
        if user_input is not None:
            try:
                values=dict(user_input)
                for slot in registers:
                    for key in (f"{slot}_closing",f"{slot}_opening"):
                        values[key]=str(_parse_localized_meter_reading(values[key]))
                after=stage_topology(before,**args,now=dt_util.now(),fields=values)
                old_ids={str(m["id"]) for m in registers.values()}
                for m in after["meters"]:
                    if str(m["id"]) in old_ids and (self._unknown_meter_entities(m) or self._meter_unit_errors(m)):
                        raise ValueError("Invalid measurement entity")
                self._exchange_topology_after=after
                self._exchange_topology_now=datetime.fromisoformat(next(c["recorded_at"] for m in after["meters"] for c in m.get("meter_changes",[]) if c.get("exchange_id")==args["transaction"]))
                self._exchange_topology_values=values
                lines=[]
                for slot,m in registers.items():
                    d = register_direction(slot)
                    name=m.get("name") or self._labels("Stromzähler","Electricity meter")
                    new=next(x for x in after["meters"] if x["id"]==m["id"])
                    from .topology_runtime import physical_number
                    lines.append(f"**{escape(name)} · {self._labels('Verbrauch','Consumption') if d=='consumption' else self._labels('Einspeisung','Feed-in')}**: {escape(str(physical_number(m,d)))} → {escape(str(physical_number(new,d)))} · {self._correction_kwh(values[slot+'_closing'])} / {self._correction_kwh(values[slot+'_opening'])} kWh")
                from .assignment_history import effective_link
                contracts = {str(c["id"]): c for c in before.get("contracts", [])}
                for slot, m in registers.items():
                    d = register_direction(slot)
                    new = next(x for x in after["meters"] if x["id"] == m["id"])
                    old_id, new_id = effective_link(m, d, contracts), effective_link(new, d, contracts)
                    if old_id != new_id:
                        lines.append(f"{self._labels('Vertragswechsel', 'Contract change')}: {escape(str(contracts[old_id].get('name') or self._labels('Bisheriger Vertrag','Previous contract')))} → {escape(str(contracts[new_id].get('name') or self._labels('Neuer Vertrag','New contract')))}")
                self._exchange_topology_preview="\n\n".join(lines)
                return await self.async_step_topology_exchange_confirm()
            except (ValueError,KeyError,TypeError,ArithmeticError):
                pass
        labels = []
        for slot, meter in registers.items():
            d = register_direction(slot)
            if d + '_2' in registers:
                direction_label = self._labels('Verbrauch','Consumption') if d == 'consumption' else self._labels('Einspeisung','Feed-in')
                labels.append(f"{direction_label} {2 if slot.endswith('_2') else 1}: {escape(str(meter.get('name') or self._labels('Stromzähler','Electricity meter')))}")
        return self.async_show_form(step_id="topology_exchange_readings",data_schema=vol.Schema(fields),description_placeholders={"registers": "\n\n".join(labels)},errors={"base":"topology_invalid"} if user_input is not None else {})

    async def async_step_topology_exchange_confirm(self,user_input=None):
        """Commit all physical changes together, never on a partial selection."""
        before=getattr(self,"_exchange_topology_before",None)
        after=getattr(self,"_exchange_topology_after",None)
        args=getattr(self,"_exchange_topology_args",None)
        if before is None or after is None or not args or before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        if user_input is not None and user_input.get("confirm") is True:
            try:
                from .topology_runtime import stage_topology
                checked=stage_topology(before,**args,now=self._exchange_topology_now,fields=self._exchange_topology_values)
                if checked!=after:
                    raise ValueError("Changed topology preview")
                mode = "topology_assignment" if any(c.get("combined_assignment_command") and c.get("exchange_id") == args["transaction"] for m in after["meters"] for c in m.get("meter_changes", [])) else None
                await self._commit_register_change(before,after,args["transaction"],assignment_mode=mode)
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: topology exchange not verified")
                return self.async_abort(reason="exchange_commit_failed")
            return await self.async_step_meter_exchange_success()
        return self.async_show_form(step_id="topology_exchange_confirm",data_schema=vol.Schema({vol.Required("confirm",default=False):bool}),description_placeholders={"preview":self._exchange_topology_preview},errors={"base":"reset_confirmation_required"} if user_input is not None else {})

    async def async_step_source_switch(self,user_input=None):
        """Select exactly one unchanged physical counter register."""
        before=deepcopy(dict(self.config_entry.options))
        candidates={f"{m['id']}:{d}":(m,d) for m in before.get("meters",[]) if _active_meter(m) for d in ("consumption","feed_in") if m.get(f"{d}_entity")}
        if not candidates:
            return await self.async_step_meter_exchange_unavailable()
        if user_input is not None and user_input.get("selected") in candidates:
            self._exchange_source_before=before
            self._exchange_source_meter,self._exchange_source_direction=candidates[user_input["selected"]]
            return await self.async_step_source_switch_mode()
        choices=[{"value":k,"label":f"{m.get('name') or self._labels('Stromzähler','Electricity meter')} · {self._labels('Verbrauch','Consumption') if d=='consumption' else self._labels('Einspeisung','Feed-in')}"} for k,(m,d) in candidates.items()]
        return self.async_show_form(step_id="source_switch",data_schema=vol.Schema({vol.Required("selected"):_select(choices)}),errors={"base":"source_switch_invalid"} if user_input is not None else {})

    async def async_step_source_switch_mode(self,user_input=None):
        from .manual_source import manual_direction
        meter=getattr(self,"_exchange_source_meter",None)
        direction=getattr(self,"_exchange_source_direction",None)
        if not meter or self._exchange_source_before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        modes=[{"value":"automatic","label":self._labels("Automatisch", "Automatic")}]
        if not manual_direction(meter,direction):
            modes.append({"value":"manual","label":self._labels("Manuell", "Manual")})
        if user_input is not None and user_input.get("mode") in {row["value"] for row in modes}:
            self._exchange_source_mode=user_input["mode"]
            return await self.async_step_source_switch_boundary()
        return self.async_show_form(step_id="source_switch_mode",data_schema=vol.Schema({vol.Required("mode"):_select(modes)}),errors={"base":"source_switch_invalid"} if user_input is not None else {})

    async def async_step_source_switch_boundary(self,user_input=None):
        """Require explicit manual evidence or a valid timestamped automatic reading."""
        from .manual_source import manual_source_id, measurement_state, observation_time, journal_for_entry, parse_observed_at
        from .measurement_validation import reading_from_state
        from .acquisition_switch import stage_switch
        meter=getattr(self,"_exchange_source_meter",None); d=getattr(self,"_exchange_source_direction",None)
        before=getattr(self,"_exchange_source_before",None)
        if not meter or before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        manual=self._exchange_source_mode=="manual"
        fields={vol.Required("reading"):str,vol.Required("measured_at",default=dt_util.now().isoformat(timespec="seconds")):str} if manual else {vol.Required("source_entity"):_entity()}
        if user_input is not None:
            try:
                now=dt_util.now()
                if manual:
                    source=manual_source_id(meter["id"],d)
                    stamp=parse_observed_at(user_input["measured_at"],now)
                    value=Decimal(str(_parse_localized_meter_reading(user_input["reading"])))
                else:
                    source=user_input["source_entity"]
                    state=measurement_state(self.hass,source)
                    stamp,value=observation_time(state),reading_from_state(state)
                    if stamp is None or value is None:
                        raise ValueError("No valid automatic measurement")
                old_state=measurement_state(self.hass,meter[f"{d}_entity"])
                old_stamp,old_value=observation_time(old_state),reading_from_state(old_state)
                if old_stamp is not None and old_value is not None and (stamp<old_stamp or value<old_value):
                    raise ValueError("New reading precedes last valid observation")
                journal=await async_database_job(self.hass,journal_for_entry,self.hass,meter,d,stamp)
                ident=str(uuid.uuid4())
                after=stage_switch(before,meter["id"],d,source=source,observed_at=stamp,value=value,now=now,ident=ident,journal=journal)
                self._exchange_source_after=after
                self._exchange_source_id=ident
                self._exchange_source_preview=f"{escape(meter.get('name') or self._labels('Stromzähler','Electricity meter'))} · {self._labels('Manuell','Manual') if manual else self._labels('Automatisch','Automatic')} · {self._correction_kwh(value)} kWh · {stamp.strftime(self._labels('%d.%m.%Y %H:%M:%S','%Y-%m-%d %H:%M:%S'))}"
                return await self.async_step_source_switch_confirm()
            except (ValueError,KeyError,TypeError,ArithmeticError,OSError,SQLiteError):
                pass
        return self.async_show_form(step_id="source_switch_boundary",data_schema=vol.Schema(fields),errors={"base":"source_switch_invalid"} if user_input is not None else {})

    async def async_step_source_switch_confirm(self,user_input=None):
        before=getattr(self,"_exchange_source_before",None);after=getattr(self,"_exchange_source_after",None)
        if before is None or after is None or before!=dict(self.config_entry.options):
            return self.async_abort(reason="exchange_preview_stale")
        if user_input is not None and user_input.get("confirm") is True:
            try:
                await self._commit_register_change(before,after,self._exchange_source_id)
            except Exception:
                _LOGGER.exception("VerbrauchsMonitor: acquisition switch not verified")
                return self.async_abort(reason="exchange_commit_failed")
            return await self.async_step_source_switch_success()
        return self.async_show_form(step_id="source_switch_confirm",data_schema=vol.Schema({vol.Required("confirm",default=False):bool}),description_placeholders={"preview":self._exchange_source_preview},errors={"base":"reset_confirmation_required"} if user_input is not None else {})

    async def async_step_source_switch_success(self,user_input=None):
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="source_switch_success",data_schema=vol.Schema({}))

    async def async_step_meter_exchange_unavailable(self, user_input=None):
        """Offer a return to the menu when an exchange cannot be performed."""
        if user_input is not None:
            return await self.async_step_meters()
        return self.async_show_form(step_id="meter_exchange_unavailable", data_schema=vol.Schema({}))

    async def async_step_meter_exchange(self, user_input=None):
        """Select one prepared replacement, one active logical meter and the exchange timestamp."""
        meters = [dict(item) for item in self.config_entry.options.get("meters", [])]
        prepared_all = [m for m in meters if m.get("meter_status") == "tausch_vorbereitet" or m.get("exchange_prepared")]
        from .manual_source import manual_direction
        active_all = [m for m in meters if m.get("meter_status", "aktiv") == "aktiv" and not m.get("exchange_prepared") and not m.get("physical_registers") and not any(manual_direction(m,d) for d in ("consumption","feed_in"))]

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
        if new_meter is None or old_meter is None or (new_meter, old_meter) not in compatible_pairs:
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
            self._exchange_ledger = await async_database_job(self.hass, load_data, self.hass)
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
            from .accounting_ownership import contract_participants, is_owner, advance_schedule
            eligible = contract_participants(self.config_entry.options.get("meters", []), old_meter, contracts, direction)
            owner = is_owner(eligible, old_meter.get("id"), direction)
            periods = {str(item["id"]): item for source in (ledger, self.config_entry.options)
                       for item in source.get("physical_meter_periods", []) if item.get("id")}
            data = {**contract, **old_meter, "name": old_meter.get("name"),
                    "vm_direction_contracts": {direction: contract},
                    "vm_physical_meter_periods": list(periods.values()),
                    "vm_advance_owners": {direction: owner}, "vm_base_charge_owner": owner,
                    "vm_contract_advance_schedules": {direction: advance_schedule(eligible, ledger, direction, contract_id)},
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
                line = live_settlement_line(data, str(old_meter.get("id")), direction, reading["value"], start, end, as_of=stamp)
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
                    intents = await async_database_job(self.hass, exchange_intents, self.hass, self.config_entry.entry_id)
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
            self._exchange_ledger = await async_database_job(self.hass, load_data, self.hass)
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
        from .accounting_ownership import billing_scope_key
        old.setdefault("billing_scope", billing_scope_key(old)[0])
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
            await async_database_job(self.hass, prepare_exchange_intent, self.hass, self.config_entry.entry_id, change["exchange_id"], before, after)
            if dict(self.config_entry.options) != before:
                # No HA mutation has occurred in this flow. Discard only its
                # uncommitted intent; never cancel a partially applied exchange.
                await async_database_job(self.hass, discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, change["exchange_id"])
                return self.async_abort(reason="exchange_preview_stale")
            self.hass.config_entries.async_update_entry(self.config_entry, options=after)
            await async_database_job(self.hass, finish_exchange_intent, self.hass, self.config_entry.entry_id, change["exchange_id"], snapshot_entries(self.hass))
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Zählertausch nicht bestätigt abgeschlossen")
            return self.async_abort(reason="exchange_commit_failed")
        return await self.async_step_meter_exchange_success()

    async def async_step_meter_exchange_success(self, user_input=None):
        """Acknowledge only a verified SQLite projection of the exchange."""
        if user_input is not None:
            return await self.async_step_meters()
        return self.async_show_form(step_id="meter_exchange_success", data_schema=vol.Schema({}))

    def _meter_action_groups(self):
        """Keep the native selector valid; grouping is a presentation enhancement."""
        from .reading_corrections import exchange_choices
        def option(value, german, english):
            return {"value": value, "label": self._labels(german, english)}
        groups = [
            {"label": "", "options": [
                option("new", "Neuen Stromzähler anlegen", "Create electricity meter"),
                option("edit", "Stromzähler bearbeiten", "Edit electricity meter"),
                option("delete", "Stromzähler löschen", "Delete electricity meter"),
                option("assignment_correct", "Falsche Vertragszuordnung korrigieren", "Correct incorrect contract assignment"),
                option("assignment_switch", "Vertragswechsel durchführen", "Switch contract")]},
            {"label": "", "options": [option("exchange", "Zählertausch durchführen", "Replace meter"),
                option("topology_exchange", "Zähler ersetzen, aufteilen oder zusammenführen", "Replace, split or merge physical meters"),
                option("source_switch", "Erfassungsart oder Messquelle wechseln", "Switch acquisition mode or measurement source"),
                option("journal_epoch_evidence", "Historische Zählerresets und Überläufe dokumentieren", "Document historical register resets and rollovers")]},
            {"label": self._labels("Automatische Zählerstandserfassung", "Automatic meter readings"), "options": [
                option("automatic_list", "Automatisch erfasste Zählerstände anzeigen", "View automatically recorded meter readings"),
                option("automatic_correct", "Automatisch erfassten Zählerstand korrigieren", "Correct automatically recorded meter reading"),
                option("automatic_delete", "Automatisch erfassten Zählerstand löschen", "Delete automatically recorded meter reading")]},
            {"label": self._labels("Manuelle Zählerstandserfassung", "Manual meter readings"), "options": [
                option("reading_add", "Zählerstand manuell eintragen", "Enter meter reading manually"),
                option("reading_list", "Manuell eingetragene Zählerstände anzeigen", "View manually entered meter readings"),
                option("reading_correct", "Manuell eingetragenen Zählerstand korrigieren", "Correct manually entered meter reading"),
                option("reading_delete", "Manuell eingetragenen Zählerstand löschen", "Delete manually entered meter reading")]},
        ]
        # Also offer the repair entry for database-only legacy collisions,
        # which may have no surviving historical segment in HA options.
        if self.config_entry.options.get('meters'):
            groups[1]["options"].append(option("historical_repair", "Historische Zuordnung nach Nachweis korrigieren", "Repair historical assignment with evidence"))
        if self._logical_topology_candidates(self.config_entry.options):
            groups[1]["options"].append(option("logical_topology", "Logische Abrechnungsbereiche aufteilen oder zusammenführen", "Split or merge logical billing areas"))
        if exchange_choices(self.config_entry.options):
            groups[1]["options"].append(option("exchange_correct", "Zählerstände eines Zählertauschs korrigieren", "Correct meter exchange readings"))
        return groups

    def _meter_select_schema(self, meters, action="new", include_action=True):
        """Build either the action selector or the follow-up meter selector."""
        fields = {}
        if include_action:
            actions = [item for group in self._meter_action_groups() for item in group["options"]]
            fields[vol.Required("action", default=action)] = _select(actions)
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
            consumption_entity = user_input.get("consumption_entity", old.get("consumption_entity"))
            contract_id = user_input.get("contract_id", old.get("contract_id"))
            errors = {}
            if old.get("id"):
                # Reject forged submissions as well as native selector changes.
                from .assignment_history import effective_link
                known = {str(c["id"]): c for c in contracts}
                protected = ("id", "meter_status", "exchange_prepared", "dated_contract_assignments", "assignment_events", "contract_assignment_history", "contract_reset_pending", "deferred_direction_contracts", "physical_registers", "source_transition_events")
                if any(key in user_input and user_input[key] != old.get(key) for key in protected):
                    errors["base"] = "assignment_locked"
                for d in ("consumption", "feed_in"):
                    linked = effective_link(old, d, known)
                    key = f"{d}_contract_id"
                    if old.get(f"{d}_entity") and linked and key in user_input and str(user_input[key] or "") != linked:
                        errors["base"] = "assignment_locked"
                if old.get("contract_id") and "contract_id" in user_input and str(user_input["contract_id"] or "") != str(old["contract_id"]):
                    errors["base"] = "assignment_locked"
                if errors:
                    return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(contracts, old), errors=errors)
            if not name:
                errors["name"] = "required"
            combined = "deferred_direction_contracts" in old
            effective = {**old, **user_input}
            from .manual_source import is_manual_source
            if old.get("physical_registers") and number != old.get("meter_number", ""):
                errors["meter_number"] = "topology_locked"
            for d in ("consumption","feed_in"):
                key=f"{d}_entity"
                if effective.get(key)!=old.get(key) and (old.get(key) or is_manual_source(effective.get(key))):
                    errors[key]="manual_source_transition_unsupported"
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
                directional_selection = any(user_input.get(f"{d}_contract_id", old.get(f"{d}_contract_id")) for d in ("consumption", "feed_in"))
                if contracts and not contract_id and not directional_selection:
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
                        if physical[direction][0].get("topology_exchange") and Decimal(str(normalized_readings[opening_key])) != Decimal(str(physical[direction][1]["start_reading"])):
                            errors[opening_key] = "topology_locked"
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
            for d in ("consumption", "feed_in"):
                if item.get(f"{d}_entity") != old.get(f"{d}_entity") or number != old.get("meter_number", ""):
                    item[f"{d}_source_associated_at"] = dt_util.now().isoformat()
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
            from .accounting_ownership import billing_scope_key
            item.setdefault("billing_scope", billing_scope_key(old)[0])
            item["exchange_prepared"] = False
            item["meter_status"] = "aktiv"
            for field in ("exchange_end_consumption", "exchange_end_feed_in", "exchange_end_consumption_manual", "exchange_end_feed_in_manual"):
                item.pop(field, None)
            # Manual baseline input is marked separately; routine-origin values become corrections.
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
            from .assignment_history import normalize_edited_links
            try:
                item = normalize_edited_links(old, item, user_input, {str(c["id"]): c for c in contracts})
            except (ValueError, KeyError, TypeError):
                return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(contracts, old), errors={"base": "assignment_invalid_selection"})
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
        from .assignment_history import validate_ordinary_assignment_update
        proposed = {**before, "meters": [item if m.get("id") == item.get("id") else m for m in before.get("meters", [])]}
        try:
            validate_ordinary_assignment_update(before, proposed)
        except (ValueError, KeyError, TypeError):
            return await self._show_reader_form(step_id="meter_edit", data_schema=self._meter_edit_schema(before.get("contracts", []), old), errors={"base": "assignment_locked"})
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
                await async_database_job(self.hass, validate_runtime_correction, self.hass, after, item["id"], now)
                if before != dict(self.config_entry.options):
                    return self.async_abort(reason="exchange_preview_stale")
                attempted = True
                await async_database_job(self.hass, prepare_exchange_intent, self.hass, self.config_entry.entry_id, ident, before, after)
                if before != dict(self.config_entry.options):
                    await async_database_job(self.hass, discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, ident)
                    return self.async_abort(reason="exchange_preview_stale")
                self.hass.config_entries.async_update_entry(self.config_entry, options=after)
                await async_database_job(self.hass, finish_exchange_intent, self.hass, self.config_entry.entry_id, ident, snapshot_entries(self.hass))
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

    async def async_step_meter_assignment_select(self, user_input=None):
        """Select an existing measured direction for an explicitly chosen operation."""
        from .assignment_history import effective_link, assignment_proposal
        options = self.config_entry.options
        contracts = {str(c["id"]): c for c in options.get("contracts", [])}
        choices = {}
        mode = getattr(self, "_meter_assignment_mode", None)
        if mode not in ("assignment_correct", "assignment_switch"):
            return self.async_abort(reason="assignment_locked")
        for meter in options.get("meters", []):
            if not _active_meter(meter):
                continue
            for d in ("consumption", "feed_in"):
                link = effective_link(meter, d, contracts)
                if meter.get(f"{d}_entity") and link in contracts:
                    for target in contracts:
                        try:
                            assignment_proposal(meter, d, target, contracts)
                        except (ValueError, KeyError, TypeError):
                            continue
                        choices[f"{meter['id']}:{d}"] = (meter, d, link)
                        break
        if not choices:
            return self.async_abort(reason="assignment_no_successor" if mode == "assignment_switch" else "assignment_no_target")
        schema = vol.Schema({vol.Required("selected"): _select([{"value": k, "label": f"{m.get('name') or self._labels('Unbenannter Zähler','Unnamed meter')} · {self._labels('Verbrauch','Consumption') if d=='consumption' else self._labels('Einspeisung','Feed-in')} · {contracts[link].get('name') or self._labels('Unbenannter Vertrag','Unnamed contract')}"} for k,(m,d,link) in choices.items()])})
        if user_input is not None:
            selected = choices.get(user_input.get("selected"))
            if selected is not None:
                self._meter_assignment_old, self._meter_assignment_direction, _ = deepcopy(selected)
                self._meter_assignment_switches = None
                self._meter_assignment_contracts = deepcopy(contracts)
                return await self.async_step_meter_assignment_target()
        return self.async_show_form(step_id="meter_assignment_select", data_schema=schema, errors={"base": "assignment_invalid_selection"} if user_input is not None else {})

    async def async_step_meter_assignment_target(self, user_input=None):
        """Only compatible, different, existing contracts can be selected."""
        from .assignment_history import assignment_proposal
        old = getattr(self, "_meter_assignment_old", None)
        d = getattr(self, "_meter_assignment_direction", None)
        contracts = getattr(self, "_meter_assignment_contracts", None)
        if not old or d not in ("consumption", "feed_in") or not contracts or getattr(self, "_meter_assignment_mode", None) not in ("assignment_correct", "assignment_switch"):
            return self.async_abort(reason="assignment_locked")
        choices = {}
        for cid, contract in contracts.items():
            try:
                choices[cid] = assignment_proposal(old, d, cid, contracts)
            except (ValueError, KeyError, TypeError):
                continue
        if not choices:
            return self.async_abort(reason="assignment_no_successor" if self._meter_assignment_mode == "assignment_switch" else "assignment_no_target")
        schema = vol.Schema({vol.Required("target_contract"): _select([{"value": cid, "label": contracts[cid].get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")} for cid in choices])})
        if user_input is not None and user_input.get("target_contract") in choices:
            target = user_input["target_contract"]
            self._meter_assignment_item, previous = choices[target]
            self._meter_assignment_switches = {d: (previous, target)}
            return await self.async_step_meter_assignment_boundary()
        return self.async_show_form(step_id="meter_assignment_target", data_schema=schema, errors={"base": "assignment_invalid_selection"} if user_input is not None else {})

    async def async_step_meter_assignment_boundary(self, user_input=None):
        """Commit a dated contract change only with explicit boundary readings."""
        from copy import deepcopy
        from .assignment_history import record_switch, record_correction, assignment_proposal
        from .measurement_validation import parse_reading
        from .meter_readings import current_reading
        from .backup_gate import gate_for, finish_operation
        from .exchange_recovery import exchange_lock, snapshot_entries
        from .database import prepare_exchange_intent, finish_exchange_intent, discard_unapplied_exchange_intent
        mode = getattr(self, "_meter_assignment_mode", None)
        if mode not in ("assignment_correct", "assignment_switch"):
            return self.async_abort(reason="assignment_locked")
        old = getattr(self, "_meter_assignment_old", None)
        switches = getattr(self, "_meter_assignment_switches", None)
        contracts = getattr(self, "_meter_assignment_contracts", None)
        if not old or not switches or not contracts:
            return self.async_abort(reason="assignment_locked")
        now = dt_util.now()
        correction = mode == "assignment_correct"
        step = "meter_assignment_correction" if correction else "meter_assignment_boundary"
        fields = {}
        errors = {}
        if correction:
            fields[vol.Required("confirm", default=False)] = bool
        else:
            for d in switches:
                fields[vol.Required(f"assignment_{d}_date", default=now.date().isoformat())] = selector.DateSelector()
                fields[vol.Required(f"assignment_{d}_reading")] = selector.TextSelector(selector.TextSelectorConfig())
        if user_input is not None:
            before = deepcopy(dict(self.config_entry.options))
            if (next((m for m in before.get("meters", []) if m.get("id") == old["id"]), None) != old
                    or {str(c["id"]): c for c in before.get("contracts", [])} != contracts):
                return self.async_abort(reason="exchange_preview_stale")
            item = deepcopy(old)
            if len(switches) != 1:
                return self.async_abort(reason="assignment_locked")
            direction, (previous, target) = next(iter(switches.items()))
            try:
                item, verified_previous = assignment_proposal(old, direction, target, contracts)
                if previous != verified_previous:
                    raise ValueError("Stale source contract")
            except (ValueError, KeyError, TypeError):
                return self.async_abort(reason="assignment_locked")
            # A contract change is not a physical meter correction. Keep both
            # transaction types separate, including the unaffected direction.
            try:
                if correction:
                    if user_input.get("confirm") is not True:
                        raise ValueError("Confirmation required")
                    from .database import load_data
                    ledger = await async_database_job(self.hass, load_data, self.hass)
                    ledger = {**ledger, **{key: [*ledger.get(key, []), *before.get(key, [])] for key in ("bookings", "monthly_advances", "advance_rates", "settlements")}}
                    item, _, anchor = record_correction(old, direction, target, contracts, today=now.date(), ledger=ledger,
                        physical_periods=[*before.get("physical_meter_periods", []), *ledger.get("physical_meter_periods", [])])
                for d, (previous, following) in (() if correction else switches.items()):
                    raw = user_input.get(f"assignment_{d}_reading")
                    text = str(raw if raw is not None else "").strip().replace("\u00a0", "").replace(" ", "")
                    if "," in text:
                        text = text.replace(".", "").replace(",", ".")
                    boundary = parse_reading(text)
                    if boundary is None:
                        errors[f"assignment_{d}_reading"] = "invalid_reading"
                        continue
                    observed = current_reading(self.hass.states.get(old[f"{d}_entity"]))
                    if observed is not None and boundary > observed:
                        errors[f"assignment_{d}_reading"] = "invalid_reading"
                        continue
                    item = record_switch(old, item, d, previous, following, user_input.get(f"assignment_{d}_date"), boundary, contracts, today=now.date())
            except (ValueError, KeyError, TypeError, ArithmeticError):
                errors["base"] = "assignment_correction_blocked" if correction else "assignment_invalid_boundary"
            if not errors:
                ident = str(uuid.uuid4())
                item["assignment_events"] = [*old.get("assignment_events", []), {"id": ident, "at": now.isoformat(),
                    "mode": mode, "changes": {d: {"before": a, "after": b, "effective_from": anchor if correction else user_input[f"assignment_{d}_date"]} for d, (a, b) in switches.items()}}]
                after = {**before, "meters": [item if m.get("id") == old["id"] else m for m in before["meters"]],
                         "physical_meter_periods": deepcopy(before.get("physical_meter_periods", []))}
                try:
                    # The existing durable write-ahead journal covers the
                    # same two options domains as a physical exchange. Hold
                    # backup admission across the whole commit, not only SQL.
                    async with exchange_lock(self.hass, self.config_entry.entry_id), gate_for(self.hass).operation():
                        if dict(self.config_entry.options) != before:
                            return self.async_abort(reason="exchange_preview_stale")
                        await finish_operation(self.hass.async_add_executor_job(prepare_exchange_intent, self.hass, self.config_entry.entry_id, ident, before, after, mode))
                        if dict(self.config_entry.options) != before:
                            await finish_operation(self.hass.async_add_executor_job(discard_unapplied_exchange_intent, self.hass, self.config_entry.entry_id, ident))
                            return self.async_abort(reason="exchange_preview_stale")
                        self.hass.config_entries.async_update_entry(self.config_entry, options=after)
                        await finish_operation(self.hass.async_add_executor_job(finish_exchange_intent, self.hass, self.config_entry.entry_id, ident, snapshot_entries(self.hass)))
                except Exception:
                    _LOGGER.exception("VerbrauchsMonitor: contract assignment commit not verified")
                    return self.async_abort(reason="exchange_commit_failed")
                self._meter_assignment_mode = None
                self._meter_assignment_switches = None
                return await self.async_step_meter_assignment_success()
        schema = vol.Schema(fields)
        if user_input:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors,
            description_placeholders={"assignment": " · ".join([old.get("name") or self._labels("Unbekannter Zähler", "Unknown meter"), *[f"{contracts[a].get('name') or self._labels('Unbekannter Vertrag','Unknown contract')} → {contracts[b].get('name') or self._labels('Unbekannter Vertrag','Unknown contract')}" for a,b in switches.values()]])})

    async def async_step_meter_assignment_correction(self, user_input=None):
        """Separate confirmation screen for an incorrect initial link."""
        if getattr(self, "_meter_assignment_mode", None) != "assignment_correct":
            return self.async_abort(reason="assignment_locked")
        return await self.async_step_meter_assignment_boundary(user_input)



    async def async_step_meter_assignment_success(self, user_input=None):
        """Acknowledge a verified durable assignment switch."""
        if user_input is not None:
            return await self.async_step_meters()
        return self.async_show_form(step_id="meter_assignment_success", data_schema=vol.Schema({}))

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
            original = getattr(self, "_meter_edit_data", {})
            if original.get("id") and old != original:
                return self.async_abort(reason="exchange_preview_stale")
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
                vol.Optional("meter_number", default=data.get("meter_number", "")): str,
            })
        contract_options = [{"value": c["id"], "label": c.get("name", "Vertrag")} for c in sorted(contracts, key=_direction_order)]
        fields = {
            vol.Required("name", default=data.get("name", "")): str,
            vol.Optional("meter_number", default=data.get("meter_number", "")): str,
            vol.Required("contract_id", default=data.get("contract_id")): _select(contract_options),
            vol.Required("consumption_entity", default=data.get("consumption_entity")): _entity(),
            vol.Required("previous_consumption_reading", default=str(data.get("previous_consumption_reading", 0)).replace(".", ",")): selector.TextSelector(selector.TextSelectorConfig()),
        }
        if data.get("contract_reset_pending"):
            fields = {key: value for key, value in fields.items() if str(getattr(key, "schema", getattr(key, "name", key))) != "contract_id"}
            for direction in data["contract_reset_pending"]:
                key = f"{direction}_contract_id"
                choices = [{"value": "", "label": self._labels("Kein Vertrag zugeordnet", "No contract assigned")}]
                choices.extend({"value": str(c["id"]), "label": c.get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")} for c in self._setup_contracts_for_direction(contracts, direction))
                fields[vol.Optional(key, default=data.get(key, ""))] = _select(choices)
        combined = "deferred_direction_contracts" in data
        if combined:
            optional_counter = vol.Optional("consumption_entity", **({"default": data["consumption_entity"]} if data.get("consumption_entity") else {}))
            fields = {optional_counter if str(getattr(key, "schema", getattr(key, "name", key))) == "consumption_entity" else key: value
                      for key, value in fields.items()}
            for direction in data["deferred_direction_contracts"]:
                key = f"{direction}_contract_id"
                choices = [{"value": "", "label": self._labels("Kein Vertrag zugeordnet", "No contract assigned")}]
                choices.extend({"value": str(c["id"]), "label": c.get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")} for c in self._setup_contracts_for_direction(contracts, direction))
                selected = data.get(key, data["deferred_direction_contracts"].get(direction))
                fields[vol.Optional(key, default=selected if selected in {c["value"] for c in choices} else "")] = _select(choices)
        elif set(data.get("measurement_directions") or []) == {"feed_in"} or (data.get("feed_in_entity") and not data.get("consumption_entity")):
            fields = {key: value for key, value in fields.items() if str(getattr(key, "schema", getattr(key, "name", key))) not in ("consumption_entity", "previous_consumption_reading")}
        if data.get("id") and data.get("consumption_entity") and data.get("feed_in_entity") and not data.get("contract_reset_pending"):
            from .assignment_history import effective_link
            known = {str(c["id"]): c for c in contracts}
            fields = {key: value for key, value in fields.items()
                      if str(getattr(key, "schema", getattr(key, "name", key))) != "contract_id"}
            for direction in ("consumption", "feed_in"):
                choices = [{"value": "", "label": self._labels("Kein Vertrag zugeordnet", "No contract assigned")}]
                choices.extend({"value": str(c["id"]), "label": c.get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")}
                               for c in contracts if not contract_billing_directions(c) or direction in contract_billing_directions(c))
                fields[vol.Optional(f"{direction}_contract_id", default=effective_link(data, direction, known) or "")] = _select(choices)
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
        # A manual direction is an internal source, not a selectable external
        # reader. Present the current acquisition mode in the existing field;
        # a change requires the separate, not-yet-supported transition flow.
        from .manual_source import manual_direction
        for direction in ("consumption", "feed_in"):
            if manual_direction(data, direction):
                key = f"{direction}_entity"
                fields = {marker: (_select([{"value": data[key], "label": self._labels("Manuell", "Manual")}])
                                   if str(getattr(marker, "schema", getattr(marker, "name", marker))) == key else validator)
                          for marker, validator in fields.items()}
        if data.get("id"):
            from .assignment_history import effective_link
            known = {str(c["id"]): c for c in contracts}
            locked = {f"{d}_contract_id": effective_link(data, d, known) for d in ("consumption", "feed_in") if data.get(f"{d}_entity")}
            if data.get("contract_id"):
                locked["contract_id"] = str(data["contract_id"])
            fields = {marker: (_select([{"value": linked, "label": known.get(linked, {}).get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")}])
                               if (linked := locked.get(str(getattr(marker, "schema", getattr(marker, "name", marker))))) else validator)
                      for marker, validator in fields.items()}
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
        """Show the three billing management categories."""
        self._settlement_epoch_staged = []
        return self._settlement_action_menu()

    def _settlement_action_menu(self):
        return self.async_show_menu(
            step_id="settlement",
            menu_options=["settlement_current", "historical_statements", "settlement_annual"],
        )

    async def async_step_settlement_current(self, user_input=None):
        """Create, display or delete statements using the existing workflows."""
        return self._settlement_current_menu()

    def _settlement_current_menu(self):
        return self.async_show_menu(
            step_id="settlement_current",
            menu_options=["settlement_create", "settlement_view", "settlement_delete"],
        )

    async def async_step_settlement_annual(self, user_input=None):
        """Manage and correct archived annual settlements."""
        self._settlement_epoch_staged = []
        return self.async_show_menu(
            step_id="settlement_annual",
            menu_options=["settlement_cancel", "settlement_reopen", "settlement_split", "settlement_batch", "settlement_epoch"],
        )

    def _historical_statement_contracts(self):
        """Current and archived contracts available for recording originals."""
        return {str(c["id"]): c for key in ("contracts", "retired_contracts")
                for c in self.config_entry.options.get(key, []) if c.get("id")}

    async def _historical_statement_records(self):
        """Only documentary originals are managed by this subflow."""
        from .database import load_data
        data = await async_database_job(self.hass, load_data, self.hass)
        return [r for r in data["settlements"] if r.get("settlement_type") == "historical"]

    def _historical_statement_menu(self):
        """Use native menu rows, not a single action dropdown.

        Without contracts, previously archived originals remain manageable.
        """
        if self._historical_statement_contracts():
            return self.async_show_menu(step_id="historical_statements", menu_options=[
                "historical_statement_new", "historical_statement_manage_edit",
                "historical_statement_manage_delete"])
        return self.async_show_menu(step_id="historical_statements", menu_options=[
            "historical_statement_manage_edit", "historical_statement_manage_delete"])

    async def _historical_statement_after_change(self, saved=None):
        """Return to the native menu after a successful durable write."""
        self._settlement_historical_action = None
        self._settlement_historical_old = None
        try:
            records = [saved] if saved is not None else await self._historical_statement_records()
        except (OSError, SQLiteError, ValueError):
            _LOGGER.error("VerbrauchsMonitor: Historisches Abrechnungsarchiv nach Änderung nicht lesbar")
            return self._settlement_action_menu()
        return self._historical_statement_menu() if records else self._settlement_action_menu()

    async def async_step_historical_statements(self, user_input=None):
        """Skip the action menu only when the documentary archive is empty."""
        self._settlement_historical_old = None
        self._settlement_historical_action = None
        try:
            records = await self._historical_statement_records()
        except (OSError, SQLiteError, ValueError):
            return self.async_abort(reason="database_error")
        if records:
            return self._historical_statement_menu()
        return await self.async_step_historical_statement_new()

    async def async_step_historical_statement_new(self, user_input=None):
        """Start a new original. Never reuse the previous editor's selection."""
        self._settlement_historical_old = None
        self._settlement_historical_action = "new"
        return await self.async_step_historical_statement_edit()

    async def async_step_historical_statement_manage_edit(self, user_input=None):
        """Native menu route for modifying a stored original."""
        self._settlement_historical_old = None
        self._settlement_historical_action = "edit"
        return await self.async_step_historical_statement_select()

    async def async_step_historical_statement_manage_delete(self, user_input=None):
        """Native menu route for deleting one explicitly selected original."""
        self._settlement_historical_old = None
        self._settlement_historical_action = "delete"
        return await self.async_step_historical_statement_select()

    async def async_step_historical_statement_select(self, user_input=None):
        try:
            records = await self._historical_statement_records()
        except (OSError, SQLiteError, ValueError):
            return self.async_abort(reason="database_error")
        if not records:
            return self.async_abort(reason="no_settlements")
        action = getattr(self, "_settlement_historical_action", None)
        if action not in {"edit", "delete"}:
            return self._historical_statement_menu()
        chosen = next((r for r in records if r.get("id") and
                       str(r["id"]) == str((user_input or {}).get("settlement_id"))), None)
        if chosen:
            self._settlement_historical_old = chosen
            if action == "delete":
                return await self.async_step_historical_statement_delete()
            return await self.async_step_historical_statement_modify()
        return self.async_show_form(step_id="historical_statement_select", data_schema=vol.Schema({
            vol.Required("settlement_id"): _select(self._archived_settlement_choices(records, placeholder=False))
        }), errors={"base": "select_settlement"} if user_input is not None else {},
            description_placeholders={"vm_require_settlement": "yes"})

    async def async_step_historical_statement_edit(self, user_input=None):
        """New-original editor; submissions cannot accidentally edit an older record."""
        if getattr(self, "_settlement_historical_action", None) != "new":
            return await self.async_step_historical_statements()
        return await self._historical_statement_form(user_input, old=None)

    async def async_step_historical_statement_modify(self, user_input=None):
        """Edit the explicitly selected original, retaining its immutable evidence."""
        old = getattr(self, "_settlement_historical_old", None)
        if not old or getattr(self, "_settlement_historical_action", None) != "edit":
            return await self.async_step_historical_statements()
        return await self._historical_statement_form(user_input, old=old)

    async def _historical_statement_form(self, user_input, *, old):
        from .historical_statement import FIELDS
        from .database import save_historical_statement
        step_id = "historical_statement_modify" if old else "historical_statement_edit"
        previous = old or {}
        contracts = self._historical_statement_contracts()
        if previous.get("contract_id") and previous.get("contract_snapshot"):
            # A later master-data change must not silently replace the archived
            # original's contract evidence when other invoice fields are edited.
            contracts[str(previous["contract_id"])] = previous["contract_snapshot"]
        if not contracts:
            return self.async_abort(reason="no_contracts")
        defaults = {**previous, **previous.get("historical_values", {}), **(user_input or {})}
        fields = {}
        def marker(key, required=False):
            value = defaults.get(key)
            cls = vol.Required if required else vol.Optional
            return cls(key, default=value) if value not in (None, "") else cls(key)
        fields[marker("contract_id", True)] = _select([
            {"value": cid, "label": c.get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")}
            for cid, c in contracts.items()])
        for key in ("period_start", "period_end"):
            fields[marker(key, True)] = selector.DateSelector(selector.DateSelectorConfig())
        for key, _, _, unit in FIELDS:
            fields[marker(key)] = selector.DateSelector(selector.DateSelectorConfig()) if unit == "date" else str
        errors = {}
        if user_input is not None:
            try:
                # Missing optional fields preserve existing evidence; an explicit
                # empty value clears it. Zero is a valid original amount.
                raw = {**previous.get("historical_values", {}), **user_input}
                values = {key: (format(_parse_localized_decimal(raw[key]), "f") if unit not in ("text", "date") else raw[key])
                          for key, _, _, unit in FIELDS if raw.get(key) not in (None, "")}
                saved = await async_database_job(self.hass, partial(save_historical_statement, expected=old),
                    self.hass, contracts[str(user_input["contract_id"])], user_input["period_start"],
                    user_input["period_end"], values)
                return await self._historical_statement_after_change(saved)
            except (ValueError, TypeError, KeyError, ArithmeticError, OSError, SQLiteError):
                errors["base"] = "historical_statement_invalid"
        return self.async_show_form(step_id=step_id, data_schema=_BillingFormSchema(fields), errors=errors)

    async def async_step_historical_statement_delete(self, user_input=None):
        from .database import delete_settlements
        old = getattr(self, "_settlement_historical_old", None)
        if not old or getattr(self, "_settlement_historical_action", None) != "delete":
            return await self._historical_statement_after_change()
        errors = {}
        if user_input is not None:
            try:
                if user_input.get("confirm") is not True:
                    raise ValueError("Not confirmed")
                await async_database_job(self.hass, partial(delete_settlements, expected=old), self.hass, [old["id"]])
                return await self._historical_statement_after_change()
            except (ValueError, OSError, SQLiteError):
                errors["base"] = "historical_statement_invalid"
        return self.async_show_form(step_id="historical_statement_delete",
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={"statement": self._archived_settlement_choices([old], placeholder=False)[0]["label"]},
            errors=errors)

    async def async_step_automatic_settlement(self, user_input=None):
        """Read-only explanation of automatic period closing and pending recovery."""
        if user_input is not None:
            return await self.async_step_settlement()
        return self.async_show_form(step_id="automatic_settlement", data_schema=vol.Schema({}))

    async def async_step_settlement_back(self, user_input=None):
        """Return from settlement actions to the main management menu."""
        return await self.async_step_init()

    def _settlement_contract_choices(self):
        """Retired contract master data remain available to reports, not assignment selectors."""
        options = self.config_entry.options
        from .assignment_history import has_historical_assignment
        active = {str(c["id"]): c for c in options.get("contracts", []) if c.get("id")}
        archived = {str(c["id"]): c for c in options.get("retired_contracts", [])
                    if c.get("id") and has_historical_assignment(options, str(c["id"]))}
        return list({**archived, **active}.values())

    async def async_step_settlement_create(self, user_input=None):
        """Step 1: select the contract for the new settlement."""
        contracts = self._settlement_contract_choices()
        if not contracts:
            return self.async_abort(reason="no_contracts")
        active_ids = {str(c.get("id")) for c in self.config_entry.options.get("contracts", [])}
        choices = [
            {
                "value": str(contract.get("id")),
                "label": str(contract.get("name") or contract.get("contract_number") or self._labels("Unbekannter Vertrag", "Unknown contract"))
                         + (self._labels(" (archiviert)", " (archived)") if str(contract.get("id")) not in active_ids else ""),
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
        self._settlement_reopened_periods = {}
        return await self.async_step_settlement_create_period()

    def _settlement_context(self):
        """Resolve the selected contract and periods using Home Assistant local time."""
        contract = next(
            (item for item in self._settlement_contract_choices()
             if str(item.get("id")) == getattr(self, "_settlement_contract_id", None)),
            None,
        )
        today = dt_util.now().date()
        try:
            periods = settlement_periods(contract, today) if contract else {}
            if contract:
                from .settlement import historical_settlement_periods
                for older in historical_settlement_periods(contract, today)[1:]:
                    periods[f"annual:{older[0].isoformat()}"] = older
            for key, period in getattr(self, '_settlement_reopened_periods', {}).items():
                if period not in periods.values():
                    periods[key] = period
            if "interim" in periods:
                start, end = periods["interim"]
                periods["interim"] = (start, min(today, end))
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
        from .database import load_data
        from .settlement_lifecycle import lifecycle_state, period_key
        try:
            data = await async_database_job(self.hass, load_data, self.hass)
            self._settlement_reopened_periods = {f"annual:reopened:{row['id']}": period_key(row)[1:]
                for row in data.get('settlements', []) if str(row.get('contract_id')) == str(contract['id']) and lifecycle_state(row) == 'reopened'}
            _, _, periods = self._settlement_context()
        except (OSError, SQLiteError, ValueError, KeyError, TypeError):
            _LOGGER.exception('Could not read reopened settlement periods')
            self._settlement_reopened_periods = {}
            _, _, periods = self._settlement_context()

        annual = self._labels("Jahresabrechnung", "Annual settlement")
        interim = self._labels("Zwischenabrechnung", "Interim settlement")
        labels = {"annual": annual, "interim": interim}
        choices = [
            {"value": key, "label": f"{labels[key.split(':')[0]]} ({self._settlement_period_label(*periods[key])})"}
            for key in ("annual", "interim", *(key for key in periods if key.startswith("annual:"))) if key in periods
        ]
        schema = vol.Schema({
            vol.Required("settlement_type"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
            )
        })
        kind = (user_input or {}).get("settlement_type")
        if kind in periods:
            self._settlement_period_key = kind
            self._settlement_type = kind.split(":")[0]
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
        key = getattr(self, "_settlement_period_key", kind)
        if key not in periods or periods[key] != getattr(self, "_settlement_period", None):
            return await self.async_step_settlement_create_period()

        start, period_end = periods[key]
        end = period_end
        schema = {}
        step_id = "settlement_create_confirm"
        if kind == "interim":
            step_id = "settlement_create_interim"
            end = period_end
            schema[vol.Required("period_end", default=period_end.isoformat())] = selector.DateSelector()

        errors = {}
        if user_input is not None:
            if kind == "interim":
                try:
                    end = date.fromisoformat(str(user_input.get("period_end", "")))
                    if not start <= end <= period_end:
                        raise ValueError("Invalid cutoff")
                except ValueError:
                    errors["base"] = "invalid_period"
            if not errors:
                options = self.config_entry.options
                try:
                    data = await async_database_job(self.hass, load_data, self.hass)
                    snapshot = settlement_sources(
                        contract, options, data, kind, start, end,
                    )
                    self._settlement_initialize_readings(snapshot, data, kind, start, end, today)
                    return await self.async_step_settlement_readings()
                except (ValueError, KeyError, TypeError, ArithmeticError) as err:
                    _LOGGER.warning("VerbrauchsMonitor: Abrechnung nicht möglich (Vertrag=%s, Zeitraum=%s–%s): %s: %s", self._settlement_contract_id, start, end, type(err).__name__, err)
                    errors["base"] = str(err) if str(err) == "settlement_unresolved_payment" else "settlement_invalid_sources"
                except (OSError, SQLiteError):
                    _LOGGER.exception("Could not load settlement source data")
                    errors["base"] = "database_error"

        return self.async_show_form(
            step_id=step_id, data_schema=vol.Schema(schema), errors=errors,
            description_placeholders={"period": self._settlement_period_label(start, period_end),
                                      "vm_billing_preview_start": start.isoformat()},
        )

    def _settlement_initialize_readings(self, snapshot, data, kind, start, end, today):
        """Keep already closed meters out of subsequent annual selection pages."""
        from copy import deepcopy
        from .settlement_lifecycle import lifecycle_state, overlaps
        from .settlement_report import settlement_physical_pages
        from .physical_settlement import units, choose_units, unit_key, validate_record, compare_proofs
        pages = settlement_physical_pages(snapshot)
        physical_units = None
        identity_version = 2
        if ('assignment_windows_snapshot' not in snapshot or snapshot.get('physical_window_policy_version') == 1) and any(page['segment'] is not None for page in pages):
            try:
                physical_units, identity_version = choose_units(pages)
            except ValueError:
                pass  # Only logical-chain selection is safe without device identity.
        self._settlement_prior_physical_proofs = {}
        self._settlement_replacement_id = None
        locked = set()
        if kind == 'annual':
            existing = [row for row in data.get('settlements', [])
                        if overlaps(row, snapshot['contract_id'], start, end)
                        and lifecycle_state(row) != 'superseded']
            reopened = [row for row in existing if lifecycle_state(row) == 'reopened'
                        and row['period_start'] == start.isoformat() and row['period_end'] == end.isoformat()]
            if len(reopened) > 1:
                raise ValueError('settlement_lifecycle_invalid')
            scoped = [row for row in existing if row.get('annual_scope_snapshot')]
            if scoped and scoped[0]['annual_scope_snapshot'].get('version') == 2:
                identity_version = scoped[0]['annual_scope_snapshot'].get('identity_version', 1)
                physical_units = units(pages, identity_version)
                if physical_units != scoped[0]['annual_scope_snapshot'].get('units'):
                    raise ValueError('settlement_selection_shared')
                for row in scoped:
                    if row in reopened:
                        continue
                    _, proof = validate_record(row)
                    compare_proofs(self._settlement_prior_physical_proofs, proof)
                    for mid, dirs in proof.items():
                        self._settlement_prior_physical_proofs.setdefault(mid, {}).update(dirs)
            elif existing:
                physical_units = None
            if reopened:
                self._settlement_replacement_id = reopened[0]['id']
                if reopened[0].get('physical_selection_snapshot'):
                    locked = set(physical_units) - set(reopened[0]['physical_selection_snapshot']['selected'])
                elif reopened[0].get('annual_scope_snapshot'):
                    locked = set(snapshot['meter_directions_snapshot']) - set(reopened[0]['meter_directions_snapshot'])
            elif any(row.get('annual_scope_snapshot') for row in existing):
                from .annual_selection import coverage
                _, covered, full = coverage(existing)
                from .annual_selection import pairs
                expected = ({(k,d) for k,v in physical_units.items() for d in v['segments']} if physical_units is not None else pairs(snapshot['meter_directions_snapshot']))
                if full != expected:
                    raise ValueError('settlement_selection_shared')
                locked = {mid for mid, _ in covered}
        self._settlement_physical_units = physical_units
        self._settlement_physical_identity_version = identity_version
        self._pending_settlement = deepcopy(snapshot)
        self._vm_completed_settlement_id = None
        self._settlement_locked = locked
        self._settlement_skipped = set(locked)
        self._settlement_reading_drafts = {}
        self._settlement_show_live = kind == 'interim' and end == today
        pages = settlement_physical_pages(snapshot)
        if physical_units is not None:
            identifiers = [unit_key(page, identity_version) for page in pages]
        elif 'assignment_windows_snapshot' in snapshot or any(page['segment'] is not None for page in pages):
            identifiers = [page['meter_id'] for page in pages]
        else:
            identifiers = list(dict.fromkeys(page['meter_id'] for page in pages))
        first = next((i for i, mid in enumerate(identifiers) if mid not in locked), None)
        if first is None:
            raise ValueError('multiple_finalized_archives')
        self._settlement_meter_index = first

    def _settlement_can_skip(self, snapshot):
        """A reopened annual record must retain precisely its original scope."""
        units = getattr(self, '_settlement_physical_units', None)
        return (not getattr(self, '_settlement_replacement_id', None)
                and snapshot.get('billing_policy_version', 1) >= 2
                and len(set(units if units is not None else snapshot['meter_directions_snapshot']) - getattr(self, '_settlement_locked', set())) > 1)

    async def _settlement_commit_archive(self, record, contract):
        """Archive first; advance selected annual anchors only after durable commit.

        The automatic settlement worker can recover the same selected anchors
        after a crash between SQLite commit and the options projection.
        """
        from .database import create_settlement
        from copy import deepcopy
        options = deepcopy(dict(self.config_entry.options))
        replacement = getattr(self, '_settlement_replacement_id', None)
        scoped = bool(record.get('annual_scope_snapshot'))
        new_options = None
        physical = bool(record.get('physical_selection_snapshot'))
        if scoped and replacement is None:
            from .automatic_settlement import next_options
            from datetime import timedelta
            expiry = contract.get('contract_end')
            if not expiry or str(expiry)[:10] > record['period_end']:
                new_options = options if physical else next_options(options, contract, record,
                    date.fromisoformat(record['period_end']) + timedelta(days=1))
        if scoped or physical or replacement is not None:
            archive = await async_database_job(self.hass, partial(create_settlement, replacement_id=replacement),
                                               self.hass, record, options if scoped or physical else None)
        else:
            archive = await async_database_job(self.hass, create_settlement, self.hass, record)
        if new_options is not None and dict(self.config_entry.options) == options:
            # Once the last selected scope is closed, apply the common tariff
            # carry-forward immediately, not only on a later automatic run.
            # A committed archive is authoritative if recovery is interrupted.
            try:
                from .automatic_settlement import baseline_archive
                from .database import load_data
                latest = await async_database_job(self.hass, load_data, self.hass)
                proof = baseline_archive(latest, record['contract_id'],
                                         (date.fromisoformat(record['period_start']), date.fromisoformat(record['period_end'])))
                if proof and (physical or proof.get('partial_annual_complete')):
                    new_options = next_options(options, contract, proof,
                                               date.fromisoformat(record['period_end']) + timedelta(days=1))
                if dict(self.config_entry.options) == options and new_options != options:
                    self.hass.config_entries.async_update_entry(self.config_entry, options=new_options)
            except (ValueError, KeyError, TypeError, ArithmeticError, OSError, SQLiteError):
                _LOGGER.warning('VerbrauchsMonitor: Abrechnung gespeichert; Fortschreibung der Zählerreferenzen benötigt Wiederherstellung.', exc_info=True)
        return archive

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

    @staticmethod
    def _settlement_accounting_cutoff(snapshot):
        """Freeze the same financial clock as the live card, only for today's interim statement."""
        now = dt_util.now()
        if snapshot.get("settlement_type") == "interim" and snapshot["period_end"] == now.date().isoformat():
            from .pricing import accounting_cutoff_fields
            return {**snapshot, **accounting_cutoff_fields(now)}
        return snapshot

    def _settlement_live_reading(self, meter, direction):
        """Read the associated cumulative energy entity and convert it to kWh."""
        from .meter_readings import current_reading
        entity_id = meter.get(f"{direction}_entity")
        from .manual_source import measurement_state, observation_time, is_manual_source
        state = measurement_state(self.hass, entity_id)
        if is_manual_source(entity_id):
            stamp = observation_time(state)
            if stamp is None or stamp.astimezone(dt_util.now().tzinfo).date() != dt_util.now().date():
                return ""
        value = current_reading(state)
        return format(value, "f") if value is not None else ""

    async def _settlement_journal_reading(self,meter,direction,day,*,closing=False):
        """Use exact stored observations; leave missing historical boundaries blank."""
        from .manual_source import journal_boundary
        from datetime import datetime,time,timedelta
        cutoff=datetime.combine(date.fromisoformat(str(day)[:10])+timedelta(days=int(closing)),time.min,tzinfo=dt_util.now().tzinfo)
        try:
            row,_=await async_database_job(self.hass,lambda: journal_boundary(self.hass,meter,direction,cutoff,historical=True))
            return row["value"] if row else ""
        except (ValueError,TypeError,OSError,SQLiteError) as err:
            _LOGGER.warning("VerbrauchsMonitor: Historischer Zählerstand nicht verfügbar: %s",err)
            return ""

    def _settlement_history_notice(self, snapshot):
        """Warn before creating an interim statement with incomplete measurement evidence."""
        if not snapshot.get("contract_only_bookings_snapshot"):
            return ""
        return self._labels(
            " Historische Vertragsbuchungen ohne eindeutige Zählerzuordnung werden separat angezeigt, aber nicht in den Saldo eingerechnet. Die Zwischenabrechnung bleibt vorläufig, bis die Zuordnung geklärt ist.",
            " Historical contract bookings without verified meter allocation are listed separately, but not included in the balance. The interim statement remains provisional until allocation is resolved.")

    def _settlement_format_reading(self, value):
        """Format editable numeric readings without grouping separators."""
        return self._labels(str(value).replace(".", ","), str(value))

    async def _settlement_proven_epoch_line(self, snapshot, meter_id, direction, segment_id=None):
        """Allow a falling draft only when documented evidence covers its register.

        The final calculation and locked archive commit independently validate
        the exact readings and the full set of frozen register events.
        """
        from .operational_epochs import freeze_archive_register_evidence
        from .register_epochs import PROOF
        try:
            frozen = await async_database_job(self.hass, partial(freeze_archive_register_evidence, as_of=dt_util.now()), self.hass, self._settlement_accounting_cutoff(snapshot), self.config_entry.options.get('meters', []))
            return any(str(e['meter_id']) == str(meter_id) and e['direction'] == direction
                       and (segment_id is None or str(e['segment_id']) == str(segment_id))
                       for e in frozen.get(PROOF, {}).get('events', []))
        except (ValueError, KeyError, TypeError, ArithmeticError, OSError, SQLiteError):
            return False

    async def _async_settlement_physical_readings(self, pages, user_input=None):
        """Review each physical segment; keep edits private to this report."""
        from .database import create_settlement, load_data
        from .measurement_validation import parse_reading
        from .settlement_report import calculate_settlement, settlement_physical_inputs, assignment_window_snapshots
        snapshot = self._pending_settlement
        index = self._settlement_meter_index
        page = pages[index]
        drafts = self._settlement_reading_drafts
        from .physical_settlement import unit_key, prepare_source, record as physical_record, prior_page_values
        universe = getattr(self, '_settlement_physical_units', None)
        identity_version = getattr(self, '_settlement_physical_identity_version', 2)
        key_for = (lambda p: unit_key(p, identity_version)) if universe is not None else lambda p: p['meter_id']
        direction = page["direction"]
        source = assignment_window_snapshots(snapshot)[page["window_index"]] if "window_index" in page else snapshot
        meter = next(m for m in source["meters_snapshot"] if str(m["id"]) == page["meter_id"])
        segment = page["segment"]
        def is_live(p):
            return self._settlement_show_live and p["last"] and not p.get("assignment_closed") and p.get("window_end", snapshot["period_end"]) == snapshot["period_end"]
        live = is_live(page)
        close_role = "current" if live else "closing"
        last = not any(key_for(p) not in getattr(self, "_settlement_locked", set()) for p in pages[index+1:])
        step_id = "settlement_readings" if last else "settlement_readings_next"
        boundaries = page["boundaries"]
        def values(form, p):
            d = p["direction"]
            role = "current" if is_live(p) else "closing"
            return [form.get(f"{d}_opening", ""), *(
                str(form.get(f"{d}_changes", "")).split(";") if p["boundaries"] else []),
                form.get(f"{d}_{role}", "")]
        async def suggested_values(p):
            d = p['direction']
            src = assignment_window_snapshots(snapshot)[p['window_index']] if 'window_index' in p else snapshot
            m = next(m for m in src['meters_snapshot'] if str(m['id']) == p['meter_id'])
            seg = p['segment']
            role = 'current' if is_live(p) else 'closing'
            previous = prior_page_values(p, getattr(self, '_settlement_prior_physical_proofs', {}))
            if previous is not None:
                return {d+'_opening': previous[0], d+'_'+role: previous[-1], **({d+'_changes': '; '.join(previous[1:-1])} if p['boundaries'] else {})}
            result = {
                d+'_opening': p.get('fixed_opening') if p.get('fixed_opening') is not None else (self._settlement_opening_reading(src,m,d) if p['first'] else seg.get('start_reading','')),
                d+'_'+role: p.get('fixed_closing') if p.get('fixed_closing') is not None else (self._settlement_live_reading(m,d) if is_live(p) else (seg.get('end_reading','') if not p['last'] else await self._settlement_journal_reading(m,d,p.get('window_end',snapshot['period_end']),closing=True))),
            }
            if p['boundaries']:
                history = {str(item.get('period_start')):item.get('value') for item in m.get(f'{d}_baseline_history',[])}
                result[d+'_changes'] = '; '.join([str(history.get(day) if history.get(day) not in (None,'') else await self._settlement_journal_reading(m,d,day)) for day in p['boundaries']])
            return result
        if user_input and user_input.get("back"):
            if any(k != "back" for k in user_input):
                drafts[index] = dict(user_input)
            previous = next((i for i in range(index-1, -1, -1)
                             if key_for(pages[i]) not in getattr(self, '_settlement_locked', set())), None)
            if previous is not None:
                self._settlement_meter_index = previous
                return await self.async_step_settlement_readings()
            return await self.async_step_settlement_create_confirm()
        errors = {}
        skipped = set(getattr(self, '_settlement_skipped', set()))
        skipping = bool(user_input and user_input.get('vm_navigation') == 'skip_meter')
        if skipping and user_input.get('draft', {}).get('vm_position', str(index+1)) != str(index+1):
            return await self.async_step_settlement_readings()
        if skipping:
            if not self._settlement_can_skip(snapshot):
                errors['base'] = 'settlement_selection_annual'
            else:
                skipped.add(key_for(page))
        if user_input is not None and not skipping:
            skipped.discard(key_for(page))
            drafts[index] = dict(user_input)
            parsed = [parse_reading(str(v).strip().replace(",", ".")) for v in values(user_input, page)]
            for role, value in (("opening", parsed[0]), (close_role, parsed[-1])):
                if value is None:
                    errors[f"{direction}_{role}"] = "settlement_reading_required"
            for role, value, fixed in (("opening", parsed[0], page.get("fixed_opening")), (close_role, parsed[-1], page.get("fixed_closing"))):
                if fixed is not None and value != parse_reading(fixed):
                    errors[f"{direction}_{role}"] = "assignment_invalid_boundary"
            if boundaries and (len(parsed) != len(boundaries)+2 or None in parsed[1:-1]):
                errors[f"{direction}_changes"] = "settlement_tariff_readings_required"
            if (not errors and any(a > b for a,b in zip(parsed,parsed[1:]))
                    and not await self._settlement_proven_epoch_line(snapshot, page["meter_id"], direction, segment.get("id") if segment else None)):
                errors[f"{direction}_{close_role}"] = "settlement_reading_decreased"
        if user_input is not None and not errors:
            following = next((i for i in range(index+1, len(pages)) if key_for(pages[i]) not in skipped), None)
            if following is not None:
                self._settlement_skipped = skipped
                self._settlement_meter_index = following
                return await self.async_step_settlement_readings()
            try:
                from .settlement_selection import selected_pages
                physical_selection = universe is not None and bool(skipped)
                if physical_selection:
                    chosen_units = set(universe) - skipped
                    if not chosen_units:
                        raise ValueError('settlement_selection_empty')
                    selected = prepare_source(snapshot, universe, chosen_units)
                    # Preserve original indices for drafts, but remap window indices
                    # to the filtered source before building its reading rows.
                    _, chosen = selected_pages(snapshot, pages, set(snapshot['meter_directions_snapshot']) - set(selected['meter_directions_snapshot']))
                else:
                    selected, chosen = selected_pages(snapshot, pages, skipped)
            except ValueError as err:
                errors['base'] = str(err)
            if not errors:
                try:
                    data = await async_database_job(self.hass, load_data, self.hass)
                    contract, _, periods = self._settlement_context()
                    kind = snapshot["settlement_type"]
                    if not contract or periods.get(getattr(self, "_settlement_period_key", kind)) != self._settlement_period:
                        return await self.async_step_settlement_create()
                    fresh = settlement_sources(contract, self.config_entry.options, data, kind,
                        date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"]))
                    if fresh != snapshot:
                        self._settlement_initialize_readings(fresh, data, kind,
                            date.fromisoformat(fresh['period_start']), date.fromisoformat(fresh['period_end']), dt_util.now().date())
                        return await self.async_step_settlement_readings()
                    supplied = [values(await suggested_values(pages[i]) if physical_selection and key_for(p) in skipped else drafts[i], p) for i,p in chosen]
                    from .operational_epochs import freeze_archive_register_evidence
                    selected = self._settlement_accounting_cutoff(selected)
                    selected = await async_database_job(self.hass, partial(freeze_archive_register_evidence, as_of=dt_util.now()), self.hass, selected, self.config_entry.options.get('meters', []))
                    frozen, readings = settlement_physical_inputs(selected, [p for _, p in chosen], supplied)
                    frozen = await async_database_job(self.hass, partial(freeze_archive_register_evidence, as_of=dt_util.now()), self.hass, frozen, self.config_entry.options.get('meters', []))
                    if physical_selection:
                        record = await self.hass.async_add_executor_job(physical_record, snapshot, frozen, readings, universe, chosen_units, identity_version)
                    else:
                        result = await self.hass.async_add_executor_job(calculate_settlement, frozen, readings)
                        record = {**frozen, 'result_snapshot': result}
                    record.update(status='finalized', created_at=dt_util.now().isoformat())
                    archive = await self._settlement_commit_archive(record, contract)
                except (ValueError, KeyError, TypeError, ArithmeticError) as err:
                    _LOGGER.warning("VerbrauchsMonitor: Abrechnung nicht möglich (Vertrag=%s, Zeitraum=%s–%s): %s: %s", snapshot.get("contract_id"), snapshot.get("period_start"), snapshot.get("period_end"), type(err).__name__, err)
                    errors["base"] = str(err) if str(err) in ("settlement_physical_payment_unallocated", "settlement_physical_scope_unsupported", "settlement_selection_shared", "settlement_unresolved_payment") else "settlement_invalid_sources"
                except (OSError, SQLiteError):
                    _LOGGER.exception("Could not save final settlement")
                    errors["base"] = "database_error"
                except Exception:
                    _LOGGER.exception("Unexpected error while creating settlement")
                    errors["base"] = "settlement_unexpected_error"
                else:
                    self._pending_settlement = None
                    return self._settlement_created(archive)
        defaults = await suggested_values(page)
        fields = {}
        for key, suggested in defaults.items():
            default = drafts.get(index, {}).get(key, self._settlement_format_reading(suggested if suggested is not None else ""))
            fields[vol.Optional(key, default=default) if default != "" else vol.Optional(key)] = selector.TextSelector(selector.TextSelectorConfig())
        pattern = self._labels("%d.%m.%Y", "%Y-%m-%d")
        fmt = lambda value: date.fromisoformat(value).strftime(pattern)
        name = page["name"]
        if segment:
            status = self._labels("Ausgetauschter Zähler", "Replaced meter") if not page["last"] or segment.get("removed_at") else self._labels("Aktiver Zähler", "Active meter")
            name += f" · {self._labels('Zählernummer', 'Meter number')}: {segment.get('physical_meter_number') or '–'} · {status}"
            if identity_version == 3 and not segment.get('physical_installation_id'):
                name += " · " + self._labels("Registerabschnitt (Gerätezuordnung nicht belegt)",
                                             "Register segment (physical device not verified)")
        changes = ", ".join(fmt(day) for day in boundaries)
        return self.async_show_form(step_id=step_id, data_schema=vol.Schema(fields), errors=errors,
            description_placeholders={"meter": name, "position": str(index+1), "total": str(len(pages)),
                "start": fmt(page["start"]), "end": fmt(page["end"]),
                "vm_skip_meter": "yes" if self._settlement_can_skip(snapshot) else "no",
                "changes": self._labels(f" Tarifwechsel am {changes}. Stände mit Strichpunkten trennen.",
                    f" Tariff changes on {changes}. Separate readings with semicolons.") + self._settlement_history_notice(snapshot) if changes else self._settlement_history_notice(snapshot)})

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
                return await self.async_step_settlement_current()
            return await self._settlement_readings_impl(user_input)

    async def _settlement_readings_impl(self, user_input=None):
        """Collect separate, editable opening and closing values per direction."""
        from .database import create_settlement, load_data
        from .measurement_validation import parse_reading
        from .settlement_report import calculate_settlement, settlement_reading_rows, settlement_physical_pages

        snapshot = self._pending_settlement
        try:
            pages = settlement_physical_pages(snapshot)
        except (ValueError, KeyError, TypeError, ArithmeticError) as err:
            _LOGGER.warning("VerbrauchsMonitor: Abrechnungsdaten ungültig (Vertrag=%s, Zeitraum=%s–%s): %s: %s", snapshot.get("contract_id"), snapshot.get("period_start"), snapshot.get("period_end"), type(err).__name__, err)
            return self.async_abort(reason="settlement_invalid_sources")
        if "assignment_windows_snapshot" in snapshot or any(page["segment"] is not None for page in pages):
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
            previous = next((i for i in range(index-1, -1, -1)
                             if meter_ids[i] not in getattr(self, '_settlement_locked', set())), None)
            if previous is not None:
                self._settlement_meter_index = previous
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
        last = not any(mid not in getattr(self, "_settlement_locked", set()) for mid in meter_ids[index+1:])
        step_id = "settlement_readings" if last else "settlement_readings_next"
        close_role = "current" if live else "closing"

        def values(form, direction):
            changes = form.get(f"{direction}_changes", "").split(";") if boundaries else []
            return [form.get(f"{direction}_opening", ""), *changes, form.get(f"{direction}_{close_role}", "")]

        errors = {}
        skipped = set(getattr(self, '_settlement_skipped', set()))
        skipping = bool(user_input and user_input.get('vm_navigation') == 'skip_meter')
        if skipping and user_input.get('draft', {}).get('vm_position', str(index+1)) != str(index+1):
            return await self.async_step_settlement_readings()
        if skipping:
            if not self._settlement_can_skip(snapshot):
                errors['base'] = 'settlement_selection_annual'
            else:
                skipped.add(meter_id)
        if user_input is not None and not skipping:
            skipped.discard(meter_id)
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
                if (not exchanged and None not in parsed and any(a > b for a, b in zip(parsed, parsed[1:]))
                        and not await self._settlement_proven_epoch_line(snapshot, meter_id, direction)):
                    field = "changes" if boundaries else close_role
                    errors[f"{direction}_{field}"] = "settlement_reading_decreased"
        if user_input is not None and not errors:
            following = next((i for i in range(index+1, len(meter_ids)) if meter_ids[i] not in skipped), None)
            if following is not None:
                self._settlement_skipped = skipped
                self._settlement_meter_index = following
                return await self.async_step_settlement_readings()
            from .settlement_selection import select_meters
            try:
                selected = select_meters(snapshot, skipped)
            except ValueError as err:
                errors['base'] = str(err)

        if user_input is not None and not errors:
            try:
                readings = [values(drafts[row_meter_id], direction) for row_meter_id, _, direction in rows if row_meter_id not in skipped]
                data = await async_database_job(self.hass, load_data, self.hass)
                contract, _, periods = self._settlement_context()
                kind = snapshot["settlement_type"]
                if not contract or periods.get(getattr(self, "_settlement_period_key", kind)) != self._settlement_period:
                    return await self.async_step_settlement_create()
                fresh = settlement_sources(
                    contract, self.config_entry.options, data, kind,
                    date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"]),
                )
                if fresh != snapshot:
                    self._settlement_initialize_readings(fresh, data, kind,
                        date.fromisoformat(fresh['period_start']), date.fromisoformat(fresh['period_end']), dt_util.now().date())
                    return await self.async_step_settlement_readings()
                selected = self._settlement_accounting_cutoff(selected)
                from .operational_epochs import freeze_archive_register_evidence
                selected = await async_database_job(self.hass, partial(freeze_archive_register_evidence, as_of=dt_util.now()), self.hass, selected, self.config_entry.options.get('meters', []))
                result = await async_database_job(self.hass,
                    calculate_settlement, selected, readings,
                )
                record = {**selected, "result_snapshot": result, "status": "finalized", "created_at": dt_util.now().isoformat()}
                archive = await self._settlement_commit_archive(record, contract)
            except (ValueError, KeyError, TypeError, ArithmeticError) as err:
                _LOGGER.warning("VerbrauchsMonitor: Abrechnung nicht möglich (Vertrag=%s, Zeitraum=%s–%s): %s: %s", snapshot.get("contract_id"), snapshot.get("period_start"), snapshot.get("period_end"), type(err).__name__, err)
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
            history = {str(item.get("period_start")):item.get("value") for item in meter.get(f"{direction}_baseline_history",[])}
            defaults = {
                "opening": self._settlement_opening_reading(snapshot, meter, direction),
                **({"changes": "; ".join([str(history.get(day) if history.get(day) not in (None, "") else await self._settlement_journal_reading(meter,direction,day)) for day in boundaries])} if boundaries else {}),
                close_role: self._settlement_live_reading(meter, direction) if live else await self._settlement_journal_reading(meter,direction,snapshot["period_end"],closing=True),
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
                "meter": meter.get("name") or self._labels("Unbekannter Zähler", "Unknown meter"),
                "position": str(index + 1), "total": str(len(meter_ids)),
                "start": start.strftime(pattern), "end": end.strftime(pattern),
                "vm_skip_meter": "yes" if self._settlement_can_skip(snapshot) else "no",
                "changes": (self._labels(
                    f" Tarifwechsel am {change_dates}. Die Stände in dieser Reihenfolge mit Strichpunkten trennen.",
                    f" Tariff changes on {change_dates}. Separate readings in this order with semicolons.",
                ) if change_dates else "") + self._settlement_history_notice(snapshot),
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
            result = self._settlement_current_menu()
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
        from .settlement_lifecycle import status_label
        state = status_label(selected, self._labels(True, False))
        if state:
            details = f"**{state}**\n\n{details}"
        return self.async_show_form(
            step_id="settlement_view_result", data_schema=vol.Schema({}),
            description_placeholders={"details": details},
        )

    def _archived_settlement_choices(self, records, *, show_status=False, placeholder=True):
        """Central localized archive picker; the placeholder is never an archive ID."""
        from .settlement_lifecycle import status_label
        german = self._labels(True, False)
        def display_date(value):
            try:
                day = date.fromisoformat(str(value)[:10])
                return day.strftime("%d.%m.%Y" if german else "%Y-%m-%d")
            except (ValueError, TypeError):
                return str(value or "–")
        choices = []
        if placeholder:
            choices.append({"value": _NO_SETTLEMENT, "label": self._labels("Abrechnung auswählen", "Select settlement")})
        for row in sorted(records, key=_settlement_created_order, reverse=True):
            if not row.get("id"):
                continue
            status = status_label(row, german) if show_status and row.get("lifecycle") else ""
            label = f"{row.get('settlement_number') or self._labels("Historische Abrechnung", "Historical settlement")} · {row.get('contract_name') or self._labels('Unbekannter Vertrag','Unknown contract')} – {display_date(row.get('period_start'))} – {display_date(row.get('period_end'))}"
            choices.append({"value": str(row['id']), "label": f"{status} · {label}" if status else label})
        return choices

    async def async_step_settlement_view(self, user_input=None):
        """Select and display a stored immutable settlement snapshot."""
        from .database import load_data
        settlements = (await async_database_job(self.hass, load_data, self.hass)).get("settlements", [])
        if not settlements:
            return self.async_abort(reason="no_settlements")
        choices = self._archived_settlement_choices(settlements, show_status=True, placeholder=False)
        selected = next((x for x in settlements if x.get("id") and str(x["id"]) == str((user_input or {}).get("settlement_id"))), None)
        if selected is None:
            return self.async_show_form(step_id="settlement_view", data_schema=vol.Schema({
                vol.Required("settlement_id"): selector.SelectSelector(selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN))
            }), errors={"base": "select_settlement"} if user_input is not None else {},
                description_placeholders={"vm_settlement_ids": json.dumps([str(x["id"]) for x in sorted(settlements,key=lambda x:(str(x.get("historical_values",{}).get("invoice_date") or x.get("period_end") or ""),_settlement_created_order(x))) if x.get("result_snapshot") and x.get("id")]), "vm_require_settlement": "yes"})
        return self._settlement_result(selected)

    async def async_step_settlement_view_result(self, user_input=None):
        """Return after viewing the selected archived settlement."""
        return await self.async_step_settlement_current()

    async def async_step_settlement_cancel(self, user_input=None):
        """Cancel a finalized annual statement without deleting its calculation."""
        return await self._settlement_lifecycle_form('cancel', user_input)

    async def async_step_settlement_reopen(self, user_input=None):
        """Explicitly reopen one previously cancelled statement for manual reissue."""
        return await self._settlement_lifecycle_form('reopen', user_input)

    async def _settlement_lifecycle_form(self, action, user_input):
        from .database import load_data, change_settlement_lifecycle
        from .settlement_lifecycle import annual_final, lifecycle_state
        state = 'active' if action == 'cancel' else 'cancelled'
        data = await async_database_job(self.hass, load_data, self.hass)
        candidates = [row for row in data.get('settlements', []) if annual_final(row)
                      and row.get('result_snapshot') and lifecycle_state(row) == state]
        if not candidates:
            return self.async_abort(reason='no_settlements')
        choices = self._archived_settlement_choices(candidates)
        fields = {vol.Required('settlement_id', default=_NO_SETTLEMENT): selector.SelectSelector(selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN))}
        if action == 'cancel':
            fields[vol.Required('reason')] = selector.TextSelector(selector.TextSelectorConfig())
        fields[vol.Required('confirm', default=False)] = bool
        errors = {}
        if user_input is not None:
            if user_input.get('confirm') is not True:
                errors['base'] = 'reset_confirmation_required'
            elif str(user_input.get('settlement_id')) not in {str(row['id']) for row in candidates}:
                errors['base'] = 'select_settlement'
            else:
                try:
                    await async_database_job(self.hass, partial(change_settlement_lifecycle, confirmed=True,
                        reason=user_input.get('reason')), self.hass, user_input['settlement_id'], action)
                except (ValueError, KeyError, TypeError, ArithmeticError) as err:
                    errors['base'] = str(err) if str(err) in ('settlement_reason_required', 'settlement_boundary_changed') else 'settlement_lifecycle_invalid'
                except (OSError, SQLiteError):
                    _LOGGER.exception('Could not store settlement lifecycle event')
                    errors['base'] = 'database_error'
                else:
                    return await self.async_step_settlement_annual()
        return self.async_show_form(step_id=f'settlement_{action}', data_schema=vol.Schema(fields), errors=errors, description_placeholders={'vm_require_settlement': 'yes'})

    async def async_step_settlement_split(self, user_input=None):
        """Select a reopened annual statement and an interior month boundary."""
        from .database import load_data
        from .settlement_lifecycle import lifecycle_state
        from .settlement_split import split_rows
        data = await async_database_job(self.hass, load_data, self.hass)
        candidates = [row for row in data.get('settlements', []) if lifecycle_state(row) == 'reopened']
        if not candidates:
            return self.async_abort(reason='no_settlements')
        choices = self._archived_settlement_choices(candidates)
        errors = {}
        if user_input is not None:
            selected = next((row for row in candidates if str(row['id']) == str(user_input.get('settlement_id'))), None)
            try:
                if selected is None:
                    raise ValueError('settlement_lifecycle_invalid')
                day = date.fromisoformat(str(user_input.get('split_day', '')))
                rows = split_rows(selected,day)
            except (ValueError, KeyError, TypeError, ArithmeticError) as err:
                errors['base'] = str(err) if str(err) in ('settlement_split_unsupported','settlement_lifecycle_invalid') else 'settlement_split_unsupported'
            else:
                self._settlement_split_archive = deepcopy(selected)
                self._settlement_split_day = day.isoformat()
                self._settlement_split_rows = rows
                return await self.async_step_settlement_split_readings()
        return self.async_show_form(step_id='settlement_split',data_schema=vol.Schema({
            vol.Required('settlement_id', default=_NO_SETTLEMENT): selector.SelectSelector(selector.SelectSelectorConfig(options=choices,mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required('split_day'): selector.DateSelector(),
        }),errors=errors, description_placeholders={'vm_require_settlement': 'yes'})

    async def async_step_settlement_split_readings(self, user_input=None):
        """Collect one exact boundary value per meter and billing direction."""
        from .settlement_split import plan_split
        archive = getattr(self,'_settlement_split_archive',None)
        if not archive:
            return await self.async_step_settlement_split()
        rows = self._settlement_split_rows
        details = []
        for i,row in enumerate(rows,1):
            label = self._labels('Verbrauch','Consumption') if row['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
            known = self._settlement_format_reading(row['value']) if row['value'] is not None else '–'
            name = row['meter_name']
            if row.get('meter_number'):
                name += f" ({row['meter_number']})"
            details.append(f"{i}. {name} · {label}: {known} kWh ({self._settlement_format_reading(row['min'])} – {self._settlement_format_reading(row['max'])})")
        errors = {}
        if user_input is not None:
            readings = str(user_input.get('readings','')).split(';')
            try:
                children = await self.hass.async_add_executor_job(plan_split,archive,self._settlement_split_day,readings)
            except (ValueError,KeyError,TypeError,ArithmeticError) as err:
                errors['base'] = str(err) if str(err) in ('settlement_split_readings','settlement_split_totals','settlement_split_unsupported','settlement_boundary_changed') else 'settlement_split_unsupported'
            else:
                self._settlement_split_values = readings
                self._settlement_split_preview = children
                return await self.async_step_settlement_split_confirm()
        default = '; '.join(self._settlement_format_reading(row['value']) if row['value'] is not None else '' for row in rows)
        return self.async_show_form(step_id='settlement_split_readings',data_schema=vol.Schema({vol.Required('readings',default=default):selector.TextSelector(selector.TextSelectorConfig())}),
            description_placeholders={'day':date.fromisoformat(self._settlement_split_day).strftime(self._labels('%d.%m.%Y','%Y-%m-%d')), 'rows':'\n'.join(details)},errors=errors)

    async def async_step_settlement_split_confirm(self, user_input=None):
        """Persist both reports together only after explicit confirmation."""
        from .database import split_settlement_archive
        children = getattr(self,'_settlement_split_preview',None)
        if not children:
            return await self.async_step_settlement_split()
        descriptions=[]
        for row in children:
            amounts=[]
            for direction,value in row['result_snapshot']['balances'].items():
                label = self._labels('Verbrauch','Consumption') if direction=='consumption' else self._labels('Einspeisung','Feed-in')
                amounts.append(f"{label}: {self._settlement_format_reading(value)} {getattr(self.hass.config,'currency','EUR')}")
            descriptions.append(self._settlement_period_label(date.fromisoformat(row['period_start']),date.fromisoformat(row['period_end']))+' · '+', '.join(amounts))
        errors={}
        if user_input is not None:
            if user_input.get('confirm') is not True:
                errors['base']='reset_confirmation_required'
            else:
                archive=self._settlement_split_archive
                try:
                    await async_database_job(self.hass,partial(split_settlement_archive,confirmed=True,expected_archive=archive),self.hass,archive['id'],self._settlement_split_day,self._settlement_split_values)
                except (ValueError,KeyError,TypeError,ArithmeticError):
                    errors['base']='settlement_lifecycle_invalid'
                except (OSError,SQLiteError):
                    _LOGGER.exception('Could not persist split settlements')
                    errors['base']='database_error'
                else:
                    return await self.async_step_settlement_annual()
        return self.async_show_form(step_id='settlement_split_confirm',data_schema=vol.Schema({vol.Required('confirm',default=False):bool}),description_placeholders={'details':'\n\n'.join(descriptions)},errors=errors)

    async def async_step_settlement_batch(self, user_input=None):
        """Select all adjacent finalized annual reports for one correction."""
        from .database import load_data
        from .settlement_lifecycle import annual_final, lifecycle_state
        from .settlement_batch_correction import boundary_rows
        data = await async_database_job(self.hass,load_data,self.hass)
        candidates = [row for row in data.get('settlements',[]) if annual_final(row) and lifecycle_state(row)=='active' and row.get('result_snapshot')]
        if len(candidates)<2:
            return self.async_abort(reason='no_settlements')
        errors = {}
        if user_input is not None:
            selected = user_input.get('settlement_ids',[])
            rows = [row for row in candidates if row['id'] in selected]
            reason = str(user_input.get('reason','')).strip()
            try:
                if len(rows)!=len(selected) or not reason:
                    raise ValueError('settlement_batch_unsupported')
                evidence = await self.hass.async_add_executor_job(boundary_rows,rows)
            except (ValueError, KeyError, TypeError, ArithmeticError):
                errors['base']='settlement_batch_unsupported'
            else:
                self._settlement_batch_archives=deepcopy(rows)
                self._settlement_batch_evidence=evidence
                self._settlement_batch_reason=reason
                return await self.async_step_settlement_batch_readings()
        return self.async_show_form(step_id='settlement_batch',data_schema=vol.Schema({
            vol.Required('settlement_ids'): selector.SelectSelector(selector.SelectSelectorConfig(options=self._archived_settlement_choices(candidates,placeholder=False),multiple=True,mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required('reason'): selector.TextSelector(selector.TextSelectorConfig()),
        }),errors=errors)

    async def async_step_settlement_batch_readings(self,user_input=None):
        """Collect a proven reading at every common boundary."""
        from .settlement_batch_correction import plan_batch
        archives=getattr(self,'_settlement_batch_archives',None)
        if not archives:
            return await self.async_step_settlement_batch()
        evidence=self._settlement_batch_evidence
        errors={}
        if user_input is not None:
            readings=str(user_input.get('readings','')).split(';')
            try:
                preview=await self.hass.async_add_executor_job(plan_batch,archives,readings,self._settlement_batch_reason)
            except (ValueError,KeyError,TypeError,ArithmeticError):
                errors['base']='settlement_batch_unsupported'
            else:
                self._settlement_batch_values=readings
                self._settlement_batch_preview=preview
                return await self.async_step_settlement_batch_confirm()
        details=[]
        for item in evidence:
            label=self._labels('Verbrauch','Consumption') if item['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
            day=date.fromisoformat(item['date']).strftime(self._labels('%d.%m.%Y','%Y-%m-%d'))
            if item['value'] is None:
                previous = self._settlement_format_reading(item['previous_closing'])
                following = self._settlement_format_reading(item['next_opening'])
                conflict = self._labels('Widerspruch – vorheriger Endstand / folgender Anfangsstand', 'Conflict – previous closing / following opening')
                details.append(f"{day} · {item['meter_name']} · {label}: {conflict}: {previous} / {following} kWh")
            else:
                details.append(f"{day} · {item['meter_name']} · {label}: {self._settlement_format_reading(item['value'])} kWh")
        return self.async_show_form(step_id='settlement_batch_readings',data_schema=vol.Schema({
            vol.Required('readings',default='; '.join(self._settlement_format_reading(item['value']) if item['value'] is not None else '' for item in evidence)): selector.TextSelector(selector.TextSelectorConfig()),
        }),description_placeholders={'rows':'\n'.join(details)},errors=errors)

    async def async_step_settlement_batch_confirm(self,user_input=None):
        """Preview old/new balances and persist all replacements atomically."""
        from .database import correct_settlement_boundaries
        preview=getattr(self,'_settlement_batch_preview',None)
        if not preview:
            return await self.async_step_settlement_batch()
        archives=self._settlement_batch_archives
        by_id={row['id']:row for row in archives}
        descriptions=[]
        currency=getattr(self.hass.config,'currency','EUR')
        for new, ident in zip(preview,preview[0]['boundary_batch_snapshot']['parents'],strict=True):
            old=by_id[ident]
            label=self._settlement_period_label(date.fromisoformat(new['period_start']),date.fromisoformat(new['period_end']))
            balances=[]
            for direction,value in new['result_snapshot']['balances'].items():
                title=self._labels('Verbrauch','Consumption') if direction=='consumption' else self._labels('Einspeisung','Feed-in')
                old_value=old['result_snapshot']['balances'][direction]
                balances.append(f"{title}: {self._settlement_format_reading(old_value)} → {self._settlement_format_reading(value)} {currency}")
            descriptions.append(escape(str(new['contract_snapshot'].get('name') or new['contract_id']))+' · '+label+' · '+', '.join(balances))
        errors={}
        if user_input is not None:
            if user_input.get('confirm') is not True:
                errors['base']='reset_confirmation_required'
            else:
                try:
                    await async_database_job(self.hass,partial(correct_settlement_boundaries,confirmed=True),self.hass,archives,self._settlement_batch_values,self._settlement_batch_reason)
                except (ValueError,KeyError,TypeError,ArithmeticError):
                    errors['base']='settlement_batch_unsupported'
                except (OSError,SQLiteError):
                    _LOGGER.exception('Could not persist corrected settlement boundaries')
                    errors['base']='database_error'
                else:
                    return await self.async_step_settlement_annual()
        return self.async_show_form(step_id='settlement_batch_confirm',data_schema=vol.Schema({vol.Required('confirm',default=False):bool}),description_placeholders={'details':'\n\n'.join(descriptions)},errors=errors)

    async def async_step_settlement_epoch(self, user_input=None):
        """Select a reproducible full annual archive for a register correction."""
        from .database import load_data
        from .register_epochs import eligible_segments, PROOF, revision_proof, plan_archive
        from .settlement_lifecycle import lifecycle_state

        def candidates():
            result = {}
            for row in load_data(self.hass).get('settlements', []):
                if lifecycle_state(row) != 'active':
                    continue
                try:
                    segments = eligible_segments(row)
                except (ValueError, KeyError, TypeError, ArithmeticError):
                    continue
                result[str(row['id'])] = (row, segments)
            return result

        staged = getattr(self, '_settlement_epoch_staged', [])
        available = await async_database_job(self.hass, candidates)
        available = {key: value for key, value in available.items() if key not in {str(item[0]['id']) for item in staged}}
        if not available:
            return self.async_abort(reason='no_settlements')
        self._settlement_epoch_can_stage = len(available) > 1
        errors = {}
        if user_input is not None:
            selected = available.get(str(user_input.get('settlement_id')))
            reason = str(user_input.get('reason') or '').strip()
            mode = user_input.get('revision_mode', 'append')
            if selected and reason and mode in ('append', 'replace', 'retract') and (mode == 'append' or PROOF in selected[0]):
                self._settlement_epoch_archive, self._settlement_epoch_segments = deepcopy(selected)
                previous = self._settlement_epoch_archive.get(PROOF, {})
                now = dt_util.now()
                zone = getattr(self.hass.config, 'time_zone', None) or getattr(now.tzinfo, 'key', None) or str(now.tzinfo)
                self._settlement_epoch_timezone = previous.get('timezone') or self._settlement_epoch_archive.get('accounting_timezone') or str(zone)
                self._settlement_epoch_reason = reason
                self._settlement_epoch_mode = mode
                self._settlement_epoch_stage_more = user_input.get('add_archive') is True and self._settlement_epoch_can_stage
                self._settlement_epoch_events = deepcopy(previous.get('events', [])) if mode == 'append' else []
                if mode == 'retract':
                    proof = revision_proof(previous, [], reason)
                    try:
                        preview = await async_database_job(self.hass, plan_archive, self._settlement_epoch_archive, proof)
                    except (ValueError, KeyError, TypeError, ArithmeticError):
                        errors['base'] = 'settlement_epoch_unsupported'
                    else:
                        return await self._settlement_epoch_preview_ready(preview)
                else:
                    return await self.async_step_settlement_epoch_event()
            errors['base'] = 'settlement_epoch_unsupported'
        details = '\n'.join(escape(f"{old['settlement_number']} · {proof['reason']}") for old, proof, _ in staged)
        return self.async_show_form(step_id='settlement_epoch', data_schema=vol.Schema({
            vol.Required('settlement_id', default=_NO_SETTLEMENT): selector.SelectSelector(selector.SelectSelectorConfig(
                options=self._archived_settlement_choices([row for row, _ in available.values()]), mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required('reason'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Required('revision_mode', default='append'): _select([
                {'value':'append','label':self._labels('Ereignisse ergänzen','Add events')},
                {'value':'replace','label':self._labels('Bisherige Nachweise vollständig ersetzen','Replace all previous evidence')},
                {'value':'retract','label':self._labels('Bisherige Nachweise vollständig widerrufen','Retract all previous evidence')}]),
            **({vol.Optional('add_archive', default=False): bool} if self._settlement_epoch_can_stage else {}),
        }), errors=errors, description_placeholders={'vm_require_settlement': 'yes', 'details': details})

    async def _settlement_epoch_preview_ready(self, preview):
        """Stage a verified archive or display the shared final confirmation."""
        self._settlement_epoch_proof = preview['register_epoch_snapshot']
        self._settlement_epoch_preview = preview
        if getattr(self, '_settlement_epoch_stage_more', False):
            staged = list(getattr(self, '_settlement_epoch_staged', []))
            staged.append(deepcopy((self._settlement_epoch_archive, self._settlement_epoch_proof, preview)))
            self._settlement_epoch_staged = staged
            self._settlement_epoch_stage_more = False
            return await self.async_step_settlement_epoch()
        return await self.async_step_settlement_epoch_confirm()

    def _settlement_epoch_description(self, event, *, archive=None, zone_name=None):
        """Localized raw-register proof; a reset is not a physical replacement."""
        from .register_epochs import stamp
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(zone_name or self._settlement_epoch_timezone)
        first = stamp(event['start_at']).astimezone(zone).isoformat(sep=' ', timespec='seconds')
        last = stamp(event['end_at']).astimezone(zone).isoformat(sep=' ', timespec='seconds')
        segments = self._settlement_epoch_segments if archive is None else archive['physical_meter_periods_snapshot']
        segment = next(s for s in segments if str(s['id']) == event['segment_id'])
        direction = self._labels('Verbrauch','Consumption') if event['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
        kind = self._labels('Zählerreset','Register reset') if event['kind']=='reset' else self._labels('Zählerüberlauf','Register rollover')
        text = f"{segment.get('physical_meter_number') or self._labels('Zählernummer unbekannt','Unknown meter number')} · {direction} · {kind}: {first}"
        if first != last:
            text += f" – {last}"
        text += f" · {self._settlement_format_reading(event['before'])} → {self._settlement_format_reading(event['after'])} kWh"
        if event['kind'] == 'rollover':
            text += f" · {self._labels('Registerumfang','Register modulus')}: {self._settlement_format_reading(event['modulus'])} kWh · {self._labels('Anzahl','Count')}: {event['wraps']}"
        return escape(text + '\n' + event['reason'])

    async def async_step_settlement_epoch_event(self, user_input=None):
        """Stage one or more documented discontinuities without writing data."""
        from .register_epochs import PROOF, EpochPlan, identity, plan_archive, stamp, revision_proof
        from zoneinfo import ZoneInfo
        archive = getattr(self, '_settlement_epoch_archive', None)
        if archive is None:
            return await self.async_step_settlement_epoch()
        segments = self._settlement_epoch_segments
        choices = []
        for segment in segments:
            direction = self._labels('Verbrauch','Consumption') if segment['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
            name = next((m.get('name') for m in archive['meters_snapshot'] if str(m['id'])==str(segment['meter_id'])), None)
            choices.append({'value':str(segment['id']), 'label':f"{name or self._labels('Unbenannter Zähler','Unnamed meter')} · {direction} · {segment.get('physical_meter_number') or self._labels('Zählernummer unbekannt','Unknown meter number')} · {str(segment['installed_at'])[:10]} – {str(segment.get('removed_at') or '–')[:10]}"})
        errors = {}
        if user_input is not None:
            try:
                segment = next(s for s in segments if str(s['id']) == str(user_input.get('segment_id')))
                zone = ZoneInfo(self._settlement_epoch_timezone)
                now = dt_util.now().astimezone(zone)
                first = stamp(user_input['start_at'])
                last = stamp(user_input.get('end_at') or user_input['start_at'])
                if last > now:
                    raise ValueError('settlement_epoch_unsupported')
                event = dict(segment_id=str(segment['id']), installation_id=identity(segment), meter_id=str(segment['meter_id']), direction=segment['direction'],
                             kind=user_input['kind'], start_at=first.isoformat(), end_at=last.isoformat(),
                             before=user_input['before'], after=user_input['after'], reason=user_input['evidence'])
                if event['kind'] == 'rollover':
                    count = str(user_input.get('wraps') or '').strip()
                    if not count.isdecimal():
                        raise ValueError('settlement_epoch_unsupported')
                    event.update(modulus=user_input.get('modulus'), wraps=int(count))
                elif user_input.get('modulus') or user_input.get('wraps'):
                    raise ValueError('settlement_epoch_unsupported')
                events = [*self._settlement_epoch_events, event]
                previous = archive.get(PROOF)
                if previous and (getattr(self, '_settlement_epoch_mode', 'append') == 'replace' or previous['version'] == 2):
                    proof = revision_proof(previous, events, self._settlement_epoch_reason)
                else:
                    proof = dict(version=1, timezone=self._settlement_epoch_timezone, reason=self._settlement_epoch_reason, events=events)
                plan = await self.hass.async_add_executor_job(EpochPlan, {**archive, PROOF:proof})
                normalized = plan.evidence()
                if user_input.get('add_another') is True:
                    self._settlement_epoch_events = normalized['events']
                    return await self.async_step_settlement_epoch_event()
                preview = await self.hass.async_add_executor_job(plan_archive, archive, normalized)
            except (StopIteration, ValueError, KeyError, TypeError, ArithmeticError, OSError):
                errors['base'] = 'settlement_epoch_unsupported'
            else:
                return await self._settlement_epoch_preview_ready(preview)
        details = '\n\n'.join(self._settlement_epoch_description(event) for event in self._settlement_epoch_events) or self._labels('Noch keine Ereignisse vorgemerkt.','No events staged yet.')
        return self.async_show_form(step_id='settlement_epoch_event', data_schema=vol.Schema({
            vol.Required('segment_id'): selector.SelectSelector(selector.SelectSelectorConfig(options=choices,mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required('kind',default='reset'): selector.SelectSelector(selector.SelectSelectorConfig(options=[
                {'value':'reset','label':self._labels('Zählerreset','Register reset')},
                {'value':'rollover','label':self._labels('Zählerüberlauf','Register rollover')}],mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required('start_at'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Optional('end_at'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Required('before'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Required('after'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Optional('modulus'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Optional('wraps'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Required('evidence'): selector.TextSelector(selector.TextSelectorConfig()),
            vol.Required('add_another',default=False): bool,
        }), description_placeholders={'details':details,'timezone':escape(self._settlement_epoch_timezone)},errors=errors)

    async def async_step_settlement_epoch_confirm(self, user_input=None):
        """Show actual energy and balance differences; commit only on confirmation."""
        from .database import correct_settlement_register_epoch_batch
        preview = getattr(self, '_settlement_epoch_preview', None)
        if not preview:
            return await self.async_step_settlement_epoch()
        original = self._settlement_epoch_archive
        proof = self._settlement_epoch_proof
        items = [*getattr(self, '_settlement_epoch_staged', []), (original, proof, preview)]
        details = []
        for original, proof, preview in items:
            details.append(escape(f"{original['settlement_number']} · {original['period_start']} – {original['period_end']} · {proof['reason']}"))
            old_lines = {(str(l['meter_id']),l['direction']):l for l in original['result_snapshot']['lines']}
            for line in preview['result_snapshot']['lines']:
                old = old_lines[str(line['meter_id']),line['direction']]
                direction = self._labels('Verbrauch','Consumption') if line['direction']=='consumption' else self._labels('Einspeisung','Feed-in')
                details.append(escape(f"{line['meter_name']} · {direction}: {self._settlement_format_reading(old['energy_kwh'])} → {self._settlement_format_reading(line['energy_kwh'])} kWh"))
            currency = getattr(self.hass.config,'currency','EUR')
            for direction, value in preview['result_snapshot']['balances'].items():
                name = self._labels('Saldo Verbrauch','Consumption balance') if direction=='consumption' else self._labels('Saldo Einspeisung','Feed-in balance')
                details.append(escape(f"{name}: {self._settlement_format_reading(original['result_snapshot']['balances'][direction])} → {self._settlement_format_reading(value)} {currency}"))
            if proof['version'] == 2:
                details.append(self._labels('Bisherige Nachweise (bleiben im Archiv):', 'Previous evidence (remains archived):'))
                details.extend(self._settlement_epoch_description(event, archive=original, zone_name=proof['timezone']) for event in original['register_epoch_snapshot']['events'])
                details.append(self._labels('Neue gültige Nachweise:', 'New effective evidence:'))
                if not proof['events']:
                    details.append(self._labels('Keine Registerereignisse – vollständiger Widerruf.', 'No register events – complete retraction.'))
            details.extend(self._settlement_epoch_description(event, archive=original, zone_name=proof['timezone']) for event in proof['events'])
        errors = {}
        if user_input is not None:
            if user_input.get('confirm') is not True:
                errors['base'] = 'reset_confirmation_required'
            else:
                try:
                    await async_database_job(self.hass,partial(correct_settlement_register_epoch_batch,confirmed=True),self.hass,[(old, evidence) for old, evidence, _ in items])
                except (ValueError, KeyError, TypeError, ArithmeticError):
                    errors['base'] = 'settlement_epoch_unsupported'
                except (OSError, SQLiteError):
                    _LOGGER.exception('Could not persist historical register correction')
                    errors['base'] = 'database_error'
                else:
                    return await self.async_step_settlement_annual()
        return self.async_show_form(step_id='settlement_epoch_confirm',data_schema=vol.Schema({vol.Required('confirm',default=False):bool}),
                                    description_placeholders={'details':'\n\n'.join(details)},errors=errors)

    async def async_step_settlement_delete(self, user_input=None):
        """Delete only explicitly selected archived settlements after confirmation."""
        from .database import load_data
        from .settlement_lifecycle import protected_archive
        self._settlement_delete_ids = []
        settlements = (await async_database_job(self.hass, load_data, self.hass)).get("settlements", [])
        settlements = [row for row in settlements if not protected_archive(row) and row.get("settlement_type") != "historical"]
        if not settlements:
            return self.async_abort(reason="no_settlements")
        choices = self._archived_settlement_choices(settlements, placeholder=False)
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
        names = [c["label"] for c in choices if c["value"] in self._settlement_delete_ids]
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
        try:
            await async_database_job(self.hass, partial(delete_settlements, self.hass, self._settlement_delete_ids))
        except ValueError:
            return self._settlement_delete_confirmation({'base': 'settlement_lifecycle_invalid'})
        except (OSError, SQLiteError):
            _LOGGER.exception('Could not delete settlement')
            return self._settlement_delete_confirmation({'base': 'database_error'})
        self._settlement_delete_ids = []
        return await self.async_step_settlement_current()

    async def async_step_billing(self, user_input=None):
        """Offer monthly advances and booking management with action feedback."""
        feedback = getattr(self, "_billing_feedback", "")
        self._billing_feedback = ""
        return self.async_show_menu(
            step_id="billing",
            menu_options=["advance_change", "advance_meter", "billing_bookings"],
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
            if "deferred_direction_contracts" in meter and not meter.get(f"{direction}_entity"):
                continue
            linked = meter.get(f"{direction}_contract_id")
            contract = contracts.get(str(linked)) if linked else (
                legacy if direction not in meter.get("contract_reset_pending", []) and (not legacy_directions or direction in legacy_directions) else None
            )
            if contract:
                supported = contract_billing_directions(contract)
                if not supported or direction in supported:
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
                f"{self._advance_change_direction_label(direction)}: {str(contract.get('name') or self._labels('Unbekannter Vertrag','Unknown contract'))}"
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
        from homeassistant.util import dt as dt_util
        today = dt_util.now().date()
        next_index = today.year * 12 + today.month
        next_month = date(next_index // 12, next_index % 12 + 1, 1)
        choices = []
        cursor = next_month
        # The current month is deliberately excluded. Offer the next seven
        # calendar months even when this crosses a billing-period boundary.
        expiry = date.fromisoformat(str(contract["contract_end"])[:10]) if contract.get("contract_end") else None
        first_due = max(start, date.fromisoformat(str(contract.get("contract_start") or start)[:10]))
        for _ in range(7):
            if expiry and cursor > expiry:
                break
            if cursor < first_due:
                cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
                continue
            key = cursor.strftime("%Y-%m")
            german_months = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
            english_months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
            is_german = str(self.hass.config.language).lower().startswith("de")
            month_name = german_months[cursor.month - 1] if is_german else english_months[cursor.month - 1]
            choices.append({"value": key, "label": f"{month_name} {cursor.year}"})
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        if not choices:
            return self.async_abort(reason="no_future_billing_month")
        ledger = await async_database_job(self.hass, load_data, self.hass)
        net_advance = contract.get("monthly_advance", 0) if direction == "consumption" else _feed_in_monthly_advance_net(contract)
        default = gross_from_net(net_advance, contract.get("vat_rate", 19))
        current_key = today.strftime("%Y-%m")
        current_amount = get_monthly_advance(ledger, meter_id=self._change_advance_meter_id, direction=direction, month=current_key, default=default, contract_id=str(contract["id"]))
        active_changes = [
            x for x in ledger.get("monthly_advances", [])
            if x.get("meter_id") == self._change_advance_meter_id
            and x.get("direction") == direction
            and x.get("contract_id") in (None, "", str(contract["id"]))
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
                # Use the actual inclusive contract period, including partial
                # months, leap days and early expiry, not a month-index estimate.
                _, period_end = settlement_periods(contract, selected)["interim"]
                values = {}
                cursor = selected
                while cursor <= period_end:
                    values[cursor.strftime("%Y-%m")] = amount
                    cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
                await async_database_job(self.hass, partial(record_monthly_advances, self.hass, meter_id=self._change_advance_meter_id, direction=direction, contract_id=str(contract["id"]), amounts=values))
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
            directions = [{"value": d, "label": self._advance_change_direction_label(d)} for d in self._advance_change_contracts(meter)]
            if not directions:
                return self.async_abort(reason="no_contracts")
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
        options = [{"value": d, "label": self._advance_change_direction_label(d)} for d in self._advance_change_contracts(meter)]
        if not options:
            return self.async_abort(reason="no_contracts")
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
        contract = self._advance_change_contracts(meter).get(self._advance_direction)
        if contract is None:
            return self.async_abort(reason="no_contracts")
        start_text = contract.get("billing_period_start") or contract.get("billing_start") or contract.get("contract_start")
        if not start_text:
            return self.async_abort(reason="missing_billing_start")
        start = date.fromisoformat(str(start_text)[:10])
        from homeassistant.util import dt as dt_util
        today = dt_util.now().date()
        try:
            periods = settlement_periods(contract, today)
        except (ValueError, TypeError, OverflowError):
            return self.async_abort(reason="missing_billing_start")
        period = periods.get("interim") or periods.get("annual")
        if not period:
            return self.async_abort(reason="no_current_billing_month")
        start, end = period
        months = []
        cursor = date(start.year, start.month, 1)
        if cursor < start:
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        while cursor <= min(today, end):
            months.append(cursor.strftime("%Y-%m"))
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        if not months:
            return self.async_abort(reason="no_current_billing_month")
        ledger = await async_database_job(self.hass, load_data, self.hass)
        if self._advance_direction == "feed_in":
            # Contract amounts are stored net; the editor and monthly ledger use
            # the actual gross payout, exactly like the consumption editor. R131
            # repairs the legacy zero overrides created by the old feed-in form.
            from .pricing import gross_from_net
            feed_in_net = _feed_in_monthly_advance_net(contract)
            contract_default_gross = gross_from_net(
                feed_in_net, contract.get("vat_rate", 19)
            )
            migration_result = await async_database_job(self.hass, 
                partial(
                    migrate_legacy_zero_feed_in_advances, self.hass,
                    meter_id=self._advance_meter_id,
                    contract_id=str(contract["id"]),
                    default_gross_amount=contract_default_gross,
                )
            )
            if migration_result.get("migrated"):
                _LOGGER.warning(
                    "VerbrauchsMonitor: %s fehlerhafte historische Einspeisungs-Abschläge "
                    "auf den vertraglichen Bruttobetrag zurückgeführt (Zähler %s)",
                    migration_result["migrated"], self._advance_meter_id,
                )
                ledger = await async_database_job(self.hass, load_data, self.hass)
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
                await async_database_job(self.hass, partial(record_monthly_advances, self.hass,
                    meter_id=self._advance_meter_id, direction=self._advance_direction,
                    contract_id=str(contract["id"]), amounts=amounts))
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
        contract = self._advance_change_contracts(meter).get(self._advance_direction)
        if contract is None:
            return vol.Schema({})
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
            value = get_monthly_advance(ledger, meter_id=self._advance_meter_id, direction=self._advance_direction, month=month, default=default, contract_id=str(contract["id"]))
            fields[vol.Required(_month_field_label(month, self.hass), default=format_amount_de(value))] = selector.TextSelector(selector.TextSelectorConfig())
        return vol.Schema(fields)

    async def async_step_billing_bookings(self, user_input=None):
        """Ask only for the action; all following inputs are action-specific."""
        if user_input is not None:
            action = user_input.get("action", "new")
            if action == "new":
                self._booking_edit_id = str(uuid.uuid4())
                self._booking_edit_data = {}
                from .database import load_data
                ledger = await async_database_job(self.hass, load_data, self.hass)
                self._booking_physical_periods = ledger.get("physical_meter_periods", [])
                return await self.async_step_booking_edit()
            if action in ("allocate", "reassign", "reassign_batch"):
                self._booking_batch_originals = []
                self._booking_batch_commands = []
                self._booking_allocation_mode = "reassign" if action == "reassign_batch" else action
                if action == "reassign_batch":
                    return await self.async_step_booking_batch_select()
                return await self.async_step_booking_allocation_select()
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
            {"value": "allocate", "label": self._labels("Gemeinsame Zahlung aufteilen", "Allocate shared payment")},
            {"value": "reassign", "label": self._labels("Zahlungszuordnung mit Nachweis korrigieren", "Correct payment attribution with evidence")},
            {"value": "reassign_batch", "label": self._labels("Mehrere Zahlungszuordnungen gemeinsam korrigieren", "Correct multiple payment attributions together")},
        ]
        return vol.Schema({
            vol.Required("action", default="new"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=actions, mode=selector.SelectSelectorMode.DROPDOWN)
            )
        })

    async def async_step_booking_allocation_select(self, user_input=None):
        """Select one original cash movement; no implied amount or attribution."""
        from .database import load_data
        from .booking_allocation import exact_money, TYPES
        ledger = await async_database_job(self.hass, load_data, self.hass)
        self._booking_physical_periods = ledger.get("physical_meter_periods", [])
        reassign = getattr(self, "_booking_allocation_mode", "allocate") == "reassign"
        candidates = []
        for row in ledger.get("bookings", []):
            try:
                if row.get("booking_type") not in TYPES or not row.get("id"):
                    continue
                amount = exact_money(row.get("amount"))
                if (not reassign and abs(amount) < Decimal("0.02")) or (amount < 0 and row["booking_type"] != "correction"):
                    continue
                date.fromisoformat(str(row.get("date", ""))[:10])
            except (ValueError, TypeError):
                continue
            candidates.append(row)
        if not candidates:
            return self.async_abort(reason="no_bookings")
        if user_input is not None:
            item = next((row for row in candidates if str(row["id"]) == user_input.get("selected")), None)
            if item is not None:
                self._booking_allocation_original = deepcopy(item)
                self._booking_allocation_shares = []
                if len(self._booking_allocation_targets()) >= (1 if reassign else 2):
                    return await self.async_step_booking_allocation_share()
        return self.async_show_form(step_id="booking_allocation_select",
            data_schema=self._booking_select_schema(candidates),
            errors={"base": "invalid_assignment"} if user_input is not None else None)

    def _booking_allocation_targets(self):
        """List only dated, configured targets not already used in this draft."""
        from .booking_allocation import validate_allocation_target
        original = self._booking_allocation_original
        shares = self._booking_allocation_shares
        direction = (shares[0]["direction"] if shares else original.get("direction"))
        if direction not in ("consumption", "feed_in"):
            direction = (original.get("legacy_assignment_evidence") or {}).get("direction")
        options = self.config_entry.options
        contracts = {str(c["id"]): c for key in ("retired_contracts", "contracts")
                     for c in options.get(key, []) if c.get("id")}
        used = {(s["meter_id"], s["direction"], s["contract_id"], s.get("physical_segment_id")) for s in shares}
        from .register_collision import merge_physical_rows
        from .payment_evidence import validate_physical_payment_target
        try:
            physical = merge_physical_rows(getattr(self, "_booking_physical_periods", []), options.get("physical_meter_periods", []))
        except ValueError:
            return {}
        targets = {}
        for meter in options.get("meters", []):
            if not meter.get("id"):
                continue
            mid = str(meter["id"])
            for d in ("consumption", "feed_in"):
                # A full, evidenced correction may fix an incorrectly recorded
                # direction. A split remains confined to the original direction.
                if (direction in ("consumption", "feed_in") and direction != d
                        and getattr(self, "_booking_allocation_mode", "allocate") != "reassign"):
                    continue
                for cid, contract in contracts.items():
                    base_target = {"meter_id": mid, "direction": d, "contract_id": cid}
                    try:
                        validate_allocation_target(options, {**base_target, "date": str(original["date"])[:10]})
                    except (ValueError, TypeError, KeyError):
                        continue
                    name = self._labels("Verbrauch", "Consumption") if d == "consumption" else self._labels("Einspeisung", "Feed-in")
                    label = f"{meter.get('name', mid)} ({meter.get('meter_number', '')}) · {name} · {contract.get('name', cid)} ({contract.get('contract_number', '')})"
                    choices = [(None, label)]
                    matching = [(sid, row) for sid, row in physical.items() if str(row.get("meter_id")) == mid and row.get("direction") == d]
                    if len(matching) > 1 or original.get("physical_segment_id"):
                        for sid, row in matching:
                            target = {**base_target, "date": str(original["date"])[:10], "physical_segment_id": sid}
                            try:
                                validate_physical_payment_target(target, physical.values(), options)
                            except (ValueError, TypeError, KeyError):
                                continue
                            number = row.get("physical_meter_number") or row.get("meter_number") or self._labels("Zähler", "Meter")
                            span = str(row.get("installed_at") or "")[:10] + " – " + (str(row.get("removed_at") or "")[:10] or self._labels("aktiv", "active"))
                            choices.append((sid, label + " · " + str(number) + " · " + span))
                    for sid, display in choices:
                        key = (mid, d, cid, sid)
                        if key in used or any(u[:3] == key[:3] and (u[3] is None or sid is None) for u in used):
                            continue
                        target = {**base_target, **({"physical_segment_id": sid} if sid else {})}
                        if (getattr(self, "_booking_allocation_mode", "allocate") == "reassign"
                                and original.get("status", "assigned") == "assigned"
                                and all(original.get(k) == target.get(k) for k in (*base_target, "physical_segment_id"))):
                            continue
                        targets[json.dumps([mid, d, cid] + ([sid] if sid else []), ensure_ascii=False)] = (target, display)
        return targets

    def _booking_allocation_amount(self, amount):
        formatted = format_amount_de(amount)
        return self._labels(formatted, formatted.translate(str.maketrans(".,", ",."))) + " €"

    async def async_step_booking_allocation_share(self, user_input=None):
        """Enter one evidenced share; automatically stop at the exact total."""
        from .booking_allocation import exact_money
        original = self._booking_allocation_original
        shares = self._booking_allocation_shares
        targets = self._booking_allocation_targets()
        remaining = exact_money(original["amount"]) - sum((Decimal(row["amount"]) for row in shares), Decimal(0))
        error = None
        if user_input is not None:
            try:
                target = targets[user_input["target"]][0]
                amount = exact_money(_parse_localized_decimal(user_input["amount"]))
                if (amount < 0) != (remaining < 0) or abs(amount) > abs(remaining):
                    raise ValueError("Invalid share")
                reassign = getattr(self, "_booking_allocation_mode", "allocate") == "reassign"
                if reassign and (shares or amount != remaining):
                    raise ValueError("Reassignment requires the entire original amount")
                if not reassign and not shares and amount == remaining:
                    raise ValueError("At least two targets required")
                draft = [*shares, {**target, "amount": str(amount)}]
                self._booking_allocation_shares = draft
                if amount == remaining:
                    if getattr(self, "_booking_batch_originals", []):
                        return await self.async_step_booking_batch_evidence()
                    return await self.async_step_booking_allocation_confirm()
                if self._booking_allocation_targets():
                    return await self.async_step_booking_allocation_share()
                self._booking_allocation_shares = shares
                raise ValueError("No further eligible target")
            except (ValueError, InvalidOperation, KeyError, TypeError):
                error = {"base": "invalid_allocation"}
        return self.async_show_form(step_id="booking_allocation_share", errors=error,
            description_placeholders={"booking": self._booking_display_label(original, detailed=True),
                "remaining": self._booking_allocation_amount(remaining), "number": str(len(shares)+1)},
            data_schema=vol.Schema({vol.Required("target"): _select([{"value": k, "label": v[1]} for k,v in targets.items()]),
                vol.Required("amount"): selector.TextSelector(selector.TextSelectorConfig())}))

    async def async_step_booking_batch_select(self, user_input=None):
        """Select several existing cash movements, preserving their preimages."""
        from .database import load_data
        from .booking_allocation import TYPES, exact_money
        ledger = await async_database_job(self.hass, load_data, self.hass)
        self._booking_physical_periods = ledger.get("physical_meter_periods", [])
        candidates = {}
        for row in ledger.get("bookings", []):
            try:
                if not row.get("id") or row.get("booking_type") not in TYPES:
                    continue
                amount = exact_money(row.get("amount"))
                if amount < 0 and row["booking_type"] != "correction":
                    continue
                date.fromisoformat(str(row["date"])[:10])
                self._booking_allocation_original = deepcopy(row)
                self._booking_allocation_shares = []
                if self._booking_allocation_targets():
                    candidates[str(row['id'])] = row
            except (ValueError, KeyError, TypeError, ArithmeticError):
                continue
        if len(candidates) < 2:
            return self.async_abort(reason="no_bookings")
        if user_input is not None:
            ids = user_input.get('selected', [])
            if isinstance(ids,list) and len(ids)>=2 and len(ids)==len(set(ids)) and set(ids)<=candidates.keys():
                self._booking_batch_originals = [deepcopy(candidates[i]) for i in ids]
                self._booking_batch_commands = []
                self._booking_allocation_original = deepcopy(self._booking_batch_originals[0])
                self._booking_allocation_shares = []
                return await self.async_step_booking_allocation_share()
        choices = self._booking_choices(candidates.values())
        return self.async_show_form(step_id='booking_batch_select',
            data_schema=vol.Schema({vol.Required('selected'): selector.SelectSelector(selector.SelectSelectorConfig(options=choices,multiple=True,mode=selector.SelectSelectorMode.DROPDOWN))}),
            errors={"base":"invalid_allocation"} if user_input is not None else None)

    async def async_step_booking_batch_evidence(self, user_input=None):
        """Stage one proven full reattribution without changing the ledger."""
        from .booking_allocation import allocation_rows, recorded_direction
        original = self._booking_allocation_original
        shares = self._booking_allocation_shares
        direction = recorded_direction(original)
        correction = direction is not None and shares[0]['direction'] != direction
        rows = allocation_rows(original, shares, 'preview', direction_correction=correction)
        error = None
        if user_input is not None:
            evidence = str(user_input.get('evidence') or '').strip()
            if evidence:
                self._booking_batch_commands.append(dict(booking_id=original['id'], expected=deepcopy(original),
                    shares=deepcopy(shares), evidence=evidence, direction_correction=correction))
                index = len(self._booking_batch_commands)
                if index == len(self._booking_batch_originals):
                    return await self.async_step_booking_batch_confirm()
                self._booking_allocation_original = deepcopy(self._booking_batch_originals[index])
                self._booking_allocation_shares = []
                return await self.async_step_booking_allocation_share()
            error = {'base':'invalid_allocation'}
        return self.async_show_form(step_id='booking_batch_evidence', errors=error,
            description_placeholders={'booking':self._booking_display_label(original),'target':self._booking_display_label(rows[0]),
                'number':str(len(self._booking_batch_commands)+1),'total':str(len(self._booking_batch_originals))},
            data_schema=vol.Schema({vol.Required('evidence'):selector.TextSelector(selector.TextSelectorConfig())}))

    async def async_step_booking_batch_confirm(self, user_input=None):
        """Confirm every payment preimage and target in one durable operation."""
        from .booking_allocation import allocation_rows
        from .database import allocate_bookings
        commands = deepcopy(self._booking_batch_commands)
        if len(commands)<2 or len(commands)!=len(self._booking_batch_originals):
            return await self.async_step_booking_batch_select()
        summary=[]
        for cmd in commands:
            children=allocation_rows(cmd['expected'],cmd['shares'],cmd['evidence'],direction_correction=cmd['direction_correction'])
            summary.append(self._booking_display_label(cmd['expected'])+' → '+self._booking_display_label(children[0])+'\n'+escape(cmd['evidence']))
        error=None
        if user_input is not None:
            if user_input.get('confirm') is not True:
                error={'base':'reset_confirmation_required'}
            else:
                try:
                    from .exchange_recovery import exchange_lock
                    from .backup_gate import gate_for, finish_operation
                    async with exchange_lock(self.hass,self.config_entry.entry_id):
                        async with gate_for(self.hass).operation():
                            await finish_operation(self.hass.async_add_executor_job(partial(allocate_bookings,self.hass,commands,
                                options=deepcopy(self.config_entry.options),confirmed=True)))
                except (ValueError,TypeError,KeyError,AttributeError):
                    error={'base':'invalid_allocation'}
                except Exception:
                    _LOGGER.exception('VerbrauchsMonitor: booking batch could not be saved')
                    error={'base':'save_failed'}
                else:
                    self._booking_batch_originals=[]
                    self._booking_batch_commands=[]
                    await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                    return await self.async_step_billing_bookings()
        return self.async_show_form(step_id='booking_batch_confirm',errors=error,
            description_placeholders={'details':'\n\n'.join(summary)},
            data_schema=vol.Schema({vol.Required('confirm',default=False):bool}))

    async def async_step_booking_allocation_confirm(self, user_input=None):
        """Show exact conserved shares before a single durable ledger commit."""
        from .booking_allocation import allocation_rows, recorded_direction
        from .database import allocate_booking
        original = self._booking_allocation_original
        shares = self._booking_allocation_shares
        direction = recorded_direction(original)
        direction_correction = (getattr(self, "_booking_allocation_mode", "allocate") == "reassign"
                                and len(shares) == 1 and direction is not None
                                and shares[0]["direction"] != direction)
        rows = allocation_rows(original, shares, "preview", direction_correction=direction_correction)
        error = None
        if user_input is not None:
            if user_input.get("confirm") is not True:
                error = {"base": "reset_confirmation_required"}
            else:
                try:
                    from .exchange_recovery import exchange_lock
                    from .backup_gate import gate_for, finish_operation
                    async with exchange_lock(self.hass, self.config_entry.entry_id):
                        async with gate_for(self.hass).operation():
                            await finish_operation(self.hass.async_add_executor_job(partial(allocate_booking, self.hass, original["id"],
                                shares, user_input.get("evidence", "").strip(), expected=original,
                                options=deepcopy(self.config_entry.options), confirmed=True,
                                direction_correction=direction_correction)))
                except (ValueError, TypeError, KeyError, AttributeError):
                    error = {"base": "invalid_allocation"}
                except Exception:
                    _LOGGER.exception("VerbrauchsMonitor: booking allocation could not be saved")
                    error = {"base": "save_failed"}
                else:
                    await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                    return await self.async_step_billing_bookings()
        summary = "\n".join("- " + self._booking_display_label(row) for row in rows)
        if direction_correction:
            labels = {"consumption": self._labels("Verbrauch", "Consumption"),
                      "feed_in": self._labels("Einspeisung", "Feed-in")}
            summary = (self._labels("Korrektur der falsch erfassten Energierichtung: ",
                                    "Correction of the incorrectly recorded energy direction: ")
                       + labels[direction] + " → " + labels[shares[0]["direction"]] + "\n\n" + summary)
        return self.async_show_form(step_id="booking_allocation_confirm", errors=error,
            description_placeholders={"booking": self._booking_display_label(original, detailed=True),
                "shares": summary},
            data_schema=vol.Schema({vol.Required("evidence", default=(user_input or {}).get("evidence", "")): selector.TextSelector(selector.TextSelectorConfig()),
                                    vol.Required("confirm", default=False): bool}))

    async def async_step_booking_select(self, user_input=None):
        """Select an existing booking only after edit/delete was chosen."""
        from .database import load_data
        ledger = await async_database_job(self.hass, load_data, self.hass)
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
            self._booking_physical_periods = ledger.get("physical_meter_periods", [])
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

    def _booking_display_label(self, booking, *, detailed=False):
        """Use a human-readable label even for unresolved historic allocations."""
        options = self.config_entry.options
        meters = {str(m.get("id")): m for m in options.get("meters", [])}
        contracts = {str(c.get("id")): c for c in [*options.get("retired_contracts", []), *options.get("contracts", [])]}
        meter = meters.get(str(booking.get("meter_id")), {})
        contract = contracts.get(str(booking.get("contract_id")), {})
        try:
            day = date.fromisoformat(str(booking.get("date", ""))[:10])
            stamp = self._labels(day.strftime("%d.%m.%Y"), day.isoformat())
        except ValueError:
            stamp = self._labels("Datum unbekannt", "Date unknown")
        amount = format_amount_de(booking.get("amount", 0))
        amount = self._labels(amount, amount.translate(str.maketrans(".,", ",.")))
        assigned = booking.get("status") == "assigned" and bool(meter) and bool(contract)
        status = self._labels("Zugeordnet", "Assigned") if assigned else self._labels("Zuordnung prüfen", "Check allocation")
        physical_label = None
        if booking.get("physical_segment_id"):
            from .register_collision import merge_physical_rows
            try:
                physical = merge_physical_rows(getattr(self, "_booking_physical_periods", []), options.get("physical_meter_periods", []))
                segment = physical.get(str(booking["physical_segment_id"]))
            except ValueError:
                segment = None
            if segment:
                number = segment.get("physical_meter_number") or segment.get("meter_number") or self._labels("Zähler", "Meter")
                physical_label = str(number) + " · " + str(segment.get("installed_at") or "")[:10] + " – " + (str(segment.get("removed_at") or "")[:10] or self._labels("aktiv", "active"))
            else:
                physical_label = self._labels("Physische Zuordnung prüfen", "Check physical allocation")
        if detailed:
            from html import escape
            pairs = [(self._labels("Buchungsdatum", "Payment date"), stamp),
                (self._labels("Betrag", "Amount"), amount + " €"),
                (self._labels("Zähler", "Meter"), meter.get("name")),
                (self._labels("Vertrag", "Contract"), contract.get("name")),
                (self._labels("Physischer Zähler", "Physical meter"), physical_label),
                (self._labels("Status", "Status"), status),
                (self._labels("Bemerkung", "Note"), booking.get("comment") or booking.get("description"))]
            return "  \n".join(f"**{label}:** {escape(str(value))}" for label, value in pairs if value)
        return " · ".join(str(part) for part in (stamp, amount + " €", status,
            meter.get("name"), contract.get("name"), physical_label, booking.get("comment") or booking.get("description")) if part)

    @staticmethod
    def _disambiguate_display_choices(result):
        """Preserve distinct selector values for equal human-readable labels."""
        from collections import Counter
        counts = Counter(item["label"] for item in result)
        seen = Counter()
        for item in result:
            label = item["label"]
            if counts[label] > 1:
                seen[label] += 1
                item["label"] += f" ({seen[label]}/{counts[label]})"
        return result

    def _booking_choices(self, rows):
        """Disambiguate identical business labels without exposing identifiers."""
        return self._disambiguate_display_choices([{"value": str(row["id"]), "label": self._booking_display_label(row)} for row in rows])

    def _booking_select_schema(self, bookings):
        """Keep technical identities exclusively in the selector values."""
        options = self._booking_choices(sorted(bookings, key=lambda row: (str(row.get("date") or ""), str(row.get("id") or "")), reverse=True))
        return vol.Schema({vol.Required("selected",default="__vm_no_selection__"): _select([{"value":"__vm_no_selection__","label":self._labels("Buchung auswählen","Select booking")},*options])})

    async def async_step_booking_delete_confirm(self, user_input=None):
        """Delete a selected booking only after an explicit confirmation."""
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return self._booking_delete_confirmation({"base": "reset_confirmation_required"})
            from .database import delete_booking
            try:
                await async_database_job(self.hass, partial(delete_booking, self.hass,
                    str(getattr(self, "_booking_delete_id", "")),
                    expected=getattr(self, "_booking_delete_data", {}), confirmed=True))
            except (ValueError, OSError):
                return self._booking_delete_confirmation({"base": "save_failed"})
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return await self.async_step_billing_bookings()
        return self._booking_delete_confirmation()

    def _booking_delete_confirmation(self, errors=None):
        item = getattr(self, "_booking_delete_data", {})
        label = self._booking_display_label(item, detailed=True)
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
            from .assignment_history import validate_booking_target
            try:
                validate_booking_target(self.config_entry.options, user_input)
            except (ValueError, KeyError, TypeError):
                return self.async_show_form(step_id="booking_edit", data_schema=self._booking_edit_schema(data), errors={"base": "invalid_assignment"})
            item = {**data, **user_input, "amount": amount, "id": self._booking_edit_id,
                    "description": user_input.get("comment", ""), "status": "assigned", "source": "manual"}
            if item.get("physical_segment_id") == "__vm_no_selection__":
                item.pop("physical_segment_id")
            from .database import add_booking
            try:
                await async_database_job(self.hass, partial(add_booking, self.hass, item,
                    expected=data, options=self.config_entry.options))
            except ValueError as err:
                return self.async_show_form(step_id="booking_edit", data_schema=self._booking_edit_schema(data),
                    errors={"base": str(err) if str(err) == "settlement_physical_payment_unallocated" else "invalid_assignment"})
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
        from .assignment_history import KEY
        options = self.config_entry.options
        meters = [m for m in options.get("meters", []) if _active_meter(m)
                  or (m.get("meter_status") == "inaktiv" and m.get(KEY))]
        meter_options = [{"value": m.get("id"), "label": f"{m.get('name','Zähler')} ({m.get('meter_number','')})"} for m in sorted(meters, key=_direction_order)]
        contracts_by_id = {str(c["id"]): c for c in [*options.get("retired_contracts", []), *options.get("contracts", [])] if c.get("id")}
        contracts = list(contracts_by_id.values())
        contract_options = [{"value": c.get("id"), "label": f"{c.get('name','Vertrag')} ({c.get('contract_number','')})"} for c in sorted(contracts, key=_direction_order)]
        fields = {
            vol.Required("meter_id", **({"default": data["meter_id"]} if data.get("meter_id") in {m["value"] for m in meter_options} else ({"default": meter_options[0]["value"]} if not data and meter_options else {}))): _select(meter_options),
            vol.Required("direction", **({"default": data["direction"]} if data.get("direction") in ("consumption", "feed_in") else ({"default": "consumption"} if not data else {}))): selector.SelectSelector(selector.SelectSelectorConfig(options=[{"value":"consumption","label":self._labels("Verbrauch","Consumption")},{"value":"feed_in","label":self._labels("Einspeisung","Feed-in")}], mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Required("contract_id", **({"default": data["contract_id"]} if data.get("contract_id") in {c["value"] for c in contract_options} else ({"default": contract_options[0]["value"]} if not data and contract_options else {}))): _select(contract_options),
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
        }
        from .register_collision import merge_physical_rows
        from collections import Counter
        try:
            physical = merge_physical_rows(getattr(self, "_booking_physical_periods", []),
                                           options.get("physical_meter_periods", []))
        except ValueError:
            physical = {}
        counts = Counter((str(row.get("meter_id")), row.get("direction")) for row in physical.values())
        meter_names = {str(m.get("id")): m.get("name", "") for m in meters}
        choices = []
        for sid, row in sorted(physical.items(), key=lambda item: (str(item[1].get("installed_at") or ""), item[0])):
            mid, direction = str(row.get("meter_id")), row.get("direction")
            if mid not in meter_names or direction not in ("consumption", "feed_in"):
                continue
            if counts[(mid, direction)] < 2 and sid != data.get("physical_segment_id"):
                continue
            direction_label = self._labels("Verbrauch", "Consumption") if direction == "consumption" else self._labels("Einspeisung", "Feed-in")
            first = str(row.get("installed_at") or "")[:10]
            last = str(row.get("removed_at") or "")[:10]
            label = " · ".join(filter(None, (meter_names[mid], direction_label, row.get("physical_meter_number") or row.get("meter_number"),
                first + " – " + (last or self._labels("aktiv", "active")))))
            choices.append({"value": sid, "label": label})
        if choices:
            choices = [{"value": "__vm_no_selection__", "label": self._labels("Keine ausdrückliche Zuordnung", "No explicit allocation")},
                       *self._disambiguate_display_choices(choices)]
            prior = data.get("physical_segment_id")
            field = vol.Optional("physical_segment_id", **({"default": prior} if prior in {row["value"] for row in choices} else {}))
            fields[field] = _select(choices)
        return vol.Schema(fields)

    def _database_size_kib(self, size):
        """Format the physical byte count as localized binary kilobytes."""
        value = format(Decimal(size or 0) / Decimal(1024), ".2f").rstrip("0").rstrip(".")
        return self._labels(value.replace(".", ","), value) + " KiB"

    async def async_step_database(self, user_input=None):
        """Show database information and offer explicit database actions."""
        from .database import database_path, status
        config_entries = self.hass.config_entries.async_entries(DOMAIN)
        details = await async_database_job(self.hass, status, self.hass, config_entries)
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
        health = details.get('automatic_integrity', {})
        state = health.get('status', 'unknown')
        states = {'ok': ('OK', 'OK'), 'error': ('Fehler', 'Error'),
                  'incomplete': ('Nicht abgeschlossen', 'Incomplete'),
                  'missing': ('Datenbank fehlt', 'Database missing'),
                  'unknown': ('Noch nicht geprüft', 'Not checked yet')}
        info += "\n\n" + self._labels('Automatische Integritätsprüfung:', 'Automatic integrity check:') + " " + self._labels(*states.get(state, states['unknown']))
        for field, de, en in (('checked_at', 'Letzter Prüfversuch:', 'Last check attempt:'),
                              ('last_success', 'Letzte erfolgreiche Prüfung:', 'Last successful check:')):
            if health.get(field):
                from homeassistant.util import dt as dt_util
                parsed = dt_util.parse_datetime(str(health[field]))
                stamp = dt_util.as_local(parsed) if parsed else None
                formatted = stamp.strftime(self._labels('%d.%m.%Y, %H:%M:%S Uhr', '%Y-%m-%d, %H:%M:%S')) if stamp else str(health[field])
                info += "\n" + self._labels(de, en) + " " + formatted
        return self.async_show_menu(
            step_id="database",
            menu_options=["database_optimize", "database_backup", "database_reset"],
            description_placeholders={"database_info": info, "feedback": getattr(self, "_database_feedback", ""), "vm_feedback_kind": getattr(self, "_database_feedback_kind", "")},
        )

    async def async_step_database_backup(self, user_input=None):
        """Offer manual backup actions without touching automatic backups."""
        return self.async_show_menu(step_id="database_backup", menu_options=["database_backup_create", "database_backup_delete"])

    async def async_step_database_backup_back(self, user_input=None):
        return await self.async_step_database()

    async def async_step_database_backup_create(self, user_input=None):
        """Create and verify the snapshot off the HA event loop."""
        from .database import create_manual_backup
        if user_input is None:
            return self.async_show_form(step_id="database_backup_create", data_schema=vol.Schema({}))
        try:
            result = await async_database_job(self.hass, create_manual_backup, self.hass)
        except Exception:
            _LOGGER.exception("VerbrauchsMonitor: Manuelles Backup fehlgeschlagen")
            return self.async_show_form(step_id="database_backup_create", data_schema=vol.Schema({}), errors={"base": "database_error"})
        self._database_backup_result = result["path"] + " – " + str(result["size_bytes"]) + " Byte"
        return await self.async_step_database_backup_success()

    async def async_step_database_backup_delete(self, user_input=None):
        from .database import list_manual_backups
        names = await async_database_job(self.hass, list_manual_backups, self.hass)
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
                    await async_database_job(self.hass, delete_manual_backup, self.hass, selected)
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
                await async_database_job(self.hass, optimize_database, self.hass)
                self._database_feedback = self._labels("**Datenbank erfolgreich optimiert.**", "**Database successfully optimized.**")
                self._database_feedback_kind = "success"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("VerbrauchsMonitor: Datenbankoptimierung fehlgeschlagen")
                self._database_feedback = self._labels("**Datenbankoptimierung fehlgeschlagen. Details stehen im Home-Assistant-Protokoll.**", "**Database optimization failed. See the Home Assistant log.**")
                self._database_feedback_kind = "error"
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
                await async_database_job(self.hass, reset_database, self.hass)
                return await self.async_step_data_reset_success()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("VerbrauchsMonitor: Datenbankreset fehlgeschlagen")
                self._database_feedback = self._labels("**Datenbankreset fehlgeschlagen. Details stehen im Home-Assistant-Protokoll.**", "**Database reset failed. See the Home Assistant log.**")
                self._database_feedback_kind = "error"
            return await self.async_step_database()
        return self.async_show_form(step_id="database_reset_confirm", data_schema=self._reset_confirm_schema())

    async def async_step_data_management(self, user_input=None):
        """Navigate directly to reset scopes or database administration."""
        return self.async_show_menu(step_id="data_management", menu_options=["reset_data", "period_reset_history", "recorder_entities", "database"])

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
            menu_options=["recorder_entities_plain", "recorder_entities_include"],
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
        """Migrate the legacy store, then update the unlimited audit atomically."""
        from .database import append_period_reset_history
        store = Store(self.hass, 1, f"{DOMAIN}_period_reset_history")
        await store.async_load()
        await async_database_job(self.hass, append_period_reset_history, self.hass, record)

    async def async_step_period_reset_history(self, user_input=None):
        """Show the persistent history of meter/direction period resets."""
        store = Store(self.hass, 1, f"{DOMAIN}_period_reset_history")
        payload = await store.async_load() or {"entries": []}
        entries = payload.get("entries", []) if isinstance(payload, dict) else []
        lines = []
        rows = []
        for item in reversed(entries if isinstance(entries, list) else []):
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
            if ({"meters", "contracts"}.intersection(scopes)
                    and any(m.get("dated_contract_assignments") for m in options.get("meters", []))):
                return self._reset_warning_form(scopes, {"base": "assignment_history_protected"})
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
            names = ", ".join(str(c.get("name") or self._labels("Unbekannter Vertrag", "Unknown contract")) for c in opts.get("contracts", [])) or "–"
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
            return self.async_show_menu(step_id="init", menu_options=["contracts", "meter_type", "billing", "settlement", "forecast", "data_management", "about"])
        return self.async_show_form(
            step_id="about",
            data_schema=vol.Schema({}),
            description_placeholders={"version": RELEASE_VERSION.split("-")[0], "revision": RELEASE_REVISION, "stage": RELEASE_STAGE},
        )

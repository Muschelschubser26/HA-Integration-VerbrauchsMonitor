"""Contract periods and versioned, contract-scoped settlement source archives."""
from calendar import monthrange
from datetime import date, timedelta


def settlement_periods(contract: dict, today: date) -> dict[str, tuple[date, date]]:
    """Return inclusive current and previous periods from the original anchor."""
    raw_start = (
        contract.get("billing_period_start") or contract.get("billing_start")
        or contract.get("contract_start")
    )
    anchor = date.fromisoformat(str(raw_start))
    contract_start = contract.get("contract_start")
    first_billable_day = max(anchor, date.fromisoformat(str(contract_start))) if contract_start else anchor
    months = int(contract.get("billing_period_months") or 12)
    if not 1 <= months <= 1200:
        raise ValueError("Invalid billing duration")
    if today < first_billable_day:
        return {}

    def boundary(index: int) -> date:
        year, month = divmod(anchor.year * 12 + anchor.month - 1 + index * months, 12)
        month += 1
        return date(year, month, min(anchor.day, monthrange(year, month)[1]))

    elapsed_months = (today.year - anchor.year) * 12 + today.month - anchor.month
    index = elapsed_months // months
    if today < boundary(index):
        index -= 1
    current_start = boundary(index)
    periods = {"interim": (max(current_start, first_billable_day), boundary(index + 1) - timedelta(days=1))}
    if index > 0 and current_start > first_billable_day:
        periods["annual"] = (max(boundary(index - 1), first_billable_day), current_start - timedelta(days=1))
    return periods


TARIFF_FIELDS = ("vat_rate", "base_price_net", "purchase_price_net", "feed_in_price_net")


def update_tariff_history(previous: dict, current: dict) -> list:
    """Date the initial tariff at contract start and retain recorded tariff changes."""
    history = sorted(
        previous.get("tariffs", previous.get("prices", [])) or [],
        key=lambda item: item["effective_from"],
    )
    start = current.get("contract_start")
    if not start:
        return history

    previous_start = previous.get("contract_start") or start
    if history and history[-1]["effective_from"] > previous_start:
        # A recorded later tariff already has its own date. Correct its values
        # without creating another boundary or rewriting earlier rates.
        effective = history[-1]["effective_from"]
    else:
        effective = start
        history = [item for item in history if item["effective_from"] != previous_start]
    tariff = {"effective_from": effective, **{key: current[key] for key in TARIFF_FIELDS if key in current}}
    return sorted(
        [item for item in history if item["effective_from"] != effective] + [tariff],
        key=lambda item: item["effective_from"],
    )


def apply_scheduled_tariff(contract: dict, on: date) -> dict:
    """Promote a due tariff and retain both effective prices for settlements."""
    pending = contract.get("next_period_tariff")
    if not pending or pending["effective_from"] > on.isoformat():
        return contract
    history = list(contract.get("tariffs", contract.get("prices", [])) or [])
    previous_start = pending["previous_period_start"]
    if not any(item["effective_from"] <= previous_start for item in history):
        history.append({"effective_from": contract.get("contract_start") or previous_start,
                        **{key: contract[key] for key in TARIFF_FIELDS if key in contract}})
    effective = pending["effective_from"]
    current = {key: contract[key] for key in TARIFF_FIELDS if key in contract}
    current.update(pending["prices"])
    history = [item for item in history if item["effective_from"] != effective]
    history.append({"effective_from": effective, **current})
    updated = {**contract, **current, "tariffs": sorted(history, key=lambda item: item["effective_from"]),
               "scheduled_tariff_effective_from": effective}
    updated.pop("next_period_tariff")
    return updated


def settlement_sources(contract: dict, options: dict, data: dict, kind: str,
                       start: date, end: date) -> dict:
    """Collect matching meter directions and durable records as of archive creation."""
    contract = apply_scheduled_tariff(contract, end)
    contract_id = str(contract["id"])
    legacy_meter_ids = {str(value) for value in contract.get("meter_ids", [])}
    contract_directions = {
        contract.get("primary_billing_type"),
        contract.get("contract_type"),
        contract.get("secondary_billing_type"),
    }
    if not contract_directions.intersection(("consumption", "feed_in")):
        if "feed_in_price_net" in contract:
            contract_directions.add("feed_in")
        if "purchase_price_net" in contract or "feed_in" not in contract_directions:
            contract_directions.add("consumption")
    meters = []
    meter_directions = {}
    for meter in options.get("meters", []):
        if not meter.get("id") or meter.get("exchange_prepared") or meter.get("meter_status") == "tausch_vorbereitet":
            continue
        meter_id = str(meter["id"])
        legacy_id = meter.get("contract_id")
        if not legacy_id and meter_id in legacy_meter_ids:
            legacy_id = contract_id
        directions = []
        for direction in ("consumption", "feed_in"):
            # New combined meters may reserve a future direction without
            # commissioning it. Legacy snapshots retain their existing semantics.
            if "deferred_direction_contracts" in meter and not meter.get(f"{direction}_entity"):
                continue
            link = meter.get(f"{direction}_contract_id")
            if link:
                matches = str(link) == contract_id
            else:
                matches = str(legacy_id) == contract_id and direction in contract_directions
            if matches:
                directions.append(direction)
        if directions:
            meters.append(meter)
            meter_directions[meter_id] = directions

    def belongs(record: dict) -> bool:
        directions = meter_directions.get(str(record.get("meter_id")), ())
        linked_contract = record.get("contract_id")
        return record.get("direction") in directions and (
            not linked_contract or str(linked_contract) == contract_id
        )

    start_text, end_text = start.isoformat(), end.isoformat()
    # Options are authoritative for exchanges just committed by the options flow.
    physical = {
        str(record["id"]): record for source in (data, options)
        for record in source.get("physical_meter_periods", [])
        if record.get("id") and belongs(record)
        and (str(record.get("installed_at") or "") in ("", "unknown")
             or str(record["installed_at"])[:10] <= end_text)
        and (not record.get("removed_at") or str(record["removed_at"])[:10] >= start_text)
    }
    return {
        "contract_id": contract_id,
        "contract_name": contract.get("name", ""),
        "settlement_type": kind,
        "period_start": start_text,
        "period_end": end_text,
        "contract_snapshot": contract,
        "meters_snapshot": meters,
        "meter_directions_snapshot": meter_directions,
        "bookings_snapshot": [
            item for item in data.get("bookings", [])
            if belongs(item) and item.get("status", "assigned") == "assigned"
            and start_text <= str(item.get("date") or "")[:10] <= end_text
        ],
        "monthly_advances_snapshot": [
            item for item in data.get("monthly_advances", [])
            if belongs(item) and start_text[:7] <= str(item.get("month") or "") <= end_text[:7]
        ],
        "advance_rates_snapshot": [
            item for item in data.get("advance_rates", [])
            if belongs(item) and str(item.get("effective_from") or "")[:7] <= end_text[:7]
        ],
        "physical_meter_periods_snapshot": list(physical.values()),
        "tariffs_snapshot": contract.get("tariffs", contract.get("prices", [])),
        "source_snapshot_version": 2,
    }


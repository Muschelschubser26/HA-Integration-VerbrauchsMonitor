"""Separate independent logical billing areas from legacy shared contracts.

New wizard-created meters have their own billing area; acquisition mode does
not determine it. Legacy genuinely shared contract allocations remain intact.
Physical replacement retains the logical meter ID and therefore its scope.
"""
from .manual_source import is_manual_source


def active_meter(meter):
    """Use the same installed-meter criterion as the entity platform."""
    return (str(meter.get('meter_status', 'aktiv')).strip().lower() == 'aktiv'
            and not meter.get('exchange_prepared'))


def owner_rank(meter, direction):
    """Prefer active measured sources, then automatic acquisition, then stable ID."""
    source = meter.get(f'{direction}_entity')
    return (not active_meter(meter), not bool(source), is_manual_source(source), str(meter.get('id')))


def billing_scope_key(meter):
    """Resolve persisted scope, including the previous independent-meter wizard.

    Older records without the wizard lifecycle markers retain shared-contract
    semantics. Explicit shared scope always takes precedence.
    """
    scope = meter.get("billing_scope")
    independent = scope == "meter" or (scope is None
        and meter.get("exchange_prepared") is False
        and bool(meter.get("measurement_directions")))
    return ("meter", str(meter["id"])) if independent else ("contract", "")


def contract_participants(meters, meter, contracts, direction):
    """Resolve the same directional contract; never group unrelated missing IDs."""
    from .settlement import resolve_direction_contract
    contract_id = resolve_direction_contract(meter, contracts, direction).get('id')
    if not contract_id:
        return [meter]
    return [candidate for candidate in meters
            if candidate.get('id') and active_meter(candidate)
            and candidate.get(f'{direction}_entity')
            and billing_scope_key(candidate) == billing_scope_key(meter)
            and resolve_direction_contract(candidate, contracts, direction).get('id') == contract_id]


def is_owner(participants, meter_id, direction):
    """Exactly one owner within the validated participant set."""
    return bool(participants) and min((owner_rank(m, direction) for m in participants))[-1] == str(meter_id)


def advance_schedule(participants, ledger, direction, contract_id):
    """Collect scoped records, including explicit allocations on other participants."""
    ids = {str(m.get('id')) for m in participants}
    return {"meter_ids": sorted(ids), **{
        key: [record for record in ledger.get(key, [])
              if str(record.get("meter_id")) in ids and record.get("direction") == direction
              and (not record.get("contract_id") or str(record["contract_id"]) == str(contract_id))]
        for key in ("monthly_advances", "advance_rates", "bookings")}}

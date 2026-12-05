"""Independent contract reset; preserve physical and financial history."""
from copy import deepcopy


def detach_contracts(options):
    """Retire contract snapshots and remove only active meter assignments.

    The caller owns a draft of options and commits it after confirmation.
    Existing settlement snapshots, ledger records and period stores are untouched.
    """
    archived = {str(c["id"]): c for c in options.get("retired_contracts", []) if c.get("id")}
    for contract in options.get("contracts", []):
        if contract.get("id"):
            archived[str(contract["id"])] = deepcopy(contract)
    options["retired_contracts"] = list(archived.values())
    options["contracts"] = []
    for meter in options.get("meters", []):
        # Preserve the old assignments alongside the retired contract data.
        links = {key: meter[key] for key in ("contract_id", "consumption_contract_id", "feed_in_contract_id") if meter.get(key)}
        if links:
            meter.setdefault("contract_assignment_history", []).append(links)
            meter["contract_reset_pending"] = [d for d in ("consumption", "feed_in") if meter.get(f"{d}_entity")]
        for key in ("contract_id", "consumption_contract_id", "feed_in_contract_id"):
            meter.pop(key, None)

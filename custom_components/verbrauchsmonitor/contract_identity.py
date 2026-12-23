"""Stable new contract identities and isolated configuration copies."""
from copy import deepcopy
from .settlement import assignment_link

# Explicit configuration allowlist: transaction history and readings are not
# configuration, even if an old release stored them inside the contract.
COPY_FIELDS = frozenset({
    "provider", "name", "contract_number", "service_location", "contract_partner_id", "contract_start",
    "contract_end", "billing_period_start", "billing_period_months", "billing_start",
    "billing_end", "billing_period_end", "primary_billing_type", "secondary_billing_type",
    "contract_type", "vat_rate", "base_price_net",
    "purchase_price_net", "feed_in_price_net", "feed_in_base_price_net",
    "monthly_advance", "feed_in_monthly_advance", "base_price_includes_vat",
    "purchase_price_includes_vat", "feed_in_price_includes_vat",
    "monthly_advance_includes_vat", "next_period_tariff",
})


def used_ids(options, extra=()):
    return {str(x) for x in options.get("contract_id_history", [])} | {
        str(c["id"]) for group in ("contracts","retired_contracts")
        for c in options.get(group,[]) if c.get("id")} | set(map(str,extra))


def allocate(options, source=None, extra=()):
    used = used_ids(options, extra)
    i = 1
    while True:
        candidate = (f"{source}_kopie" + (f"_{i}" if i>1 else "")) if source else f"vertrag_{i:03d}"
        if candidate not in used:
            return candidate
        i += 1


def clone_defaults(source, options, german=True):
    data = {k:deepcopy(v) for k,v in source.items() if k in COPY_FIELDS}
    name = str(source.get("name") or ("Vertrag" if german else "Contract"))
    names = {c.get("name") for c in options.get("contracts", [])}
    i = 1
    while True:
        suffix = ("Kopie" if german else "Copy") + (f" {i}" if i>1 else "")
        data["name"] = f"{name} ({suffix})"
        if data["name"] not in names:
            break
        i += 1
    data["copied_from_contract_id"] = str(source["id"])
    # The meter binding is owned by each physical/logical meter. Preserve its
    # selection as a suggestion, not a simultaneous second billing assignment.
    data["suggested_meter_assignments"] = [
        {"meter_id":str(m["id"]), "direction":d} for m in options.get("meters",[]) if m.get("id")
        for d in ("consumption","feed_in") if str(assignment_link(m,d)) == str(source["id"])]
    return data

"""Explicit, audited tariff corrections. Dates are inclusive; money stays net.

The calculation never invents historical readings or changes ledger entries.
The journal shares the existing configuration/SQLite recovery mechanism.
"""
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json

from .settlement import TARIFF_FIELDS, contract_billing_directions, settlement_periods, historical_settlement_periods
from .pricing import tariff_intervals, gross_decimal_from_net

MODE = "tariff_correction"
EVENTS = "tariff_correction_events"
ERROR = "tariff_correction_evidence"
FINANCIAL = ("energy_kwh", "advances", "advances_due", "advance_groups", "payments", "credits", "charges", "corrections")


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def fields_for(contract):
    directions = contract_billing_directions(contract)
    fields = ["vat_rate"]
    if "consumption" in directions:
        fields += ["purchase_price_net", "base_price_net"]
    if "feed_in" in directions:
        fields += ["feed_in_price_net", "feed_in_base_price_net"]
    return fields


def periods(contract, today):
    current = settlement_periods(contract, today).get("interim")
    return ([current] if current else []) + historical_settlement_periods(contract, today)


def rows_for(contract):
    rows = deepcopy(contract.get("tariffs", contract.get("prices", [])) or [])
    if not rows:
        first = contract.get("contract_start") or contract.get("billing_period_start") or contract.get("billing_start")
        rows = [{"effective_from": first, **{k: contract[k] for k in TARIFF_FIELDS if k in contract}}]
    rows.sort(key=lambda row: row["effective_from"])
    dates = [date.fromisoformat(r["effective_from"]) for r in rows]
    if len(set(dates)) != len(dates):
        raise ValueError(ERROR)
    return rows


def segments(contract, start, end):
    return tariff_intervals(contract, rows_for(contract), start, end)


def normalized(key, value):
    n = Decimal(str(value))
    if not n.is_finite() or n < 0 or (key == "vat_rate" and n > 100):
        raise ValueError(ERROR)
    return n


def effective(rows, day):
    matches = [r for r in rows if r["effective_from"] <= day.isoformat()]
    if not matches:
        raise ValueError(ERROR)
    return matches[-1]


def value_at(row, key):
    return normalized(key, row.get(key, 19 if key == "vat_rate" else 0))


BASIS_FLAGS = {
    "base_price_net":"base_price_includes_vat",
    "purchase_price_net":"purchase_price_includes_vat",
    "feed_in_price_net":"feed_in_price_includes_vat",
    "feed_in_base_price_net":"base_price_includes_vat",
}


def price_basis(row, key, contract=None):
    """Use the frozen input representation; old rows may lack provenance."""
    if key not in BASIS_FLAGS:
        return False
    return bool(row.get("price_basis",{}).get(key, row.get(BASIS_FLAGS[key], (contract or {}).get(BASIS_FLAGS[key],False))))


def entered_net(row,key,amount,gross,vat):
    """Validate and normalize gross entries using the selected historical VAT."""
    amount=normalized(key,amount)
    previous=value_at(row,key)
    if key=="vat_rate":
        return amount
    if not gross:
        return previous if amount==previous.quantize(Decimal("0.000001"),rounding=ROUND_HALF_UP) else amount
    factor=1+normalized("vat_rate",vat)/100
    if vat==value_at(row,"vat_rate") and amount==(previous*factor).quantize(Decimal("0.000001"),rounding=ROUND_HALF_UP):
        return previous
    return (amount/factor).quantize(Decimal("0.000000000001"),rounding=ROUND_HALF_UP)


def overlay(contract, edits):
    """Split at the union of original and edited boundaries, preserving all other fields."""
    old = rows_for(contract)
    dates = {date.fromisoformat(r["effective_from"]) for r in old}
    old_dates = set(dates)
    for edit in edits:
        a, b = date.fromisoformat(edit["start"]), date.fromisoformat(edit["end"])
        if b < a or a < min(old_dates):
            raise ValueError(ERROR)
        dates.add(a)
        if b < date.max:
            dates.add(b + timedelta(days=1))
    result = []
    for day in sorted(dates):
        base = effective(old, day)
        row = {**base, "effective_from": day.isoformat()}
        for edit in edits:
            if edit["start"] <= day.isoformat() <= edit["end"]:
                for k, v in edit["values"].items():
                    if k not in fields_for(contract):
                        raise ValueError(ERROR)
                    row[k] = str(normalized(k, v))
                if edit.get("basis"):
                    row["price_basis"] = {**row.get("price_basis",{}), **edit["basis"]}
        # Keep documented boundaries even when the corrected rate is identical.
        # Avoid creating an artificial reading requirement for no-op edits.
        if day not in old_dates and result and all(value_at(row, k) == value_at(result[-1], k) for k in TARIFF_FIELDS) and row.get("price_basis",{})==result[-1].get("price_basis",{}):
            continue
        result.append(row)
    return result


def correct_contract(contract, edits, today):
    """Correct selected dates; optionally carry individual changed values forward.
    
    Future scheduled prices retain priority. A VAT adoption preserves regular
    gross advance amounts, rather than silently changing booked payments.
    """
    edits = deepcopy(edits)
    ordered = sorted(edits, key=lambda e: e["start"])
    adoption = {}
    adoption_basis = {}
    applicable = fields_for(contract)
    for i, edit in enumerate(ordered):
        if not edit["values"] or set(edit["values"]) - set(applicable):
            raise ValueError(ERROR)
        if i and ordered[i-1]["end"] >= edit["start"]:
            raise ValueError(ERROR)
        if set(edit.get("adopt", [])) - set(edit["values"]):
            raise ValueError(ERROR)
        basis=edit.get("basis",{})
        if not isinstance(basis,dict) or set(basis)-set(edit["values"]) or any(k not in BASIS_FLAGS or type(v) is not bool for k,v in basis.items()):
            raise ValueError(ERROR)
        for key in edit.get("adopt", []):
            if key in basis:
                if key in adoption_basis and adoption_basis[key]!=basis[key]:
                    raise ValueError(ERROR)
                adoption_basis[key]=basis[key]
            value = normalized(key, edit["values"][key])
            if key in adoption and adoption[key] != value:
                raise ValueError(ERROR)
            adoption[key] = value
    updated = deepcopy(contract)
    corrected = overlay(contract, ordered)
    if adoption:
        # Adopt the setting from today, without altering unrelated fields or
        # any future explicit tariff change. If the selected period already
        # covers today, do not manufacture a duplicate boundary.
        original = rows_for(contract)
        future = [date.fromisoformat(r["effective_from"]) for r in original if r["effective_from"] > today.isoformat()]
        pending = contract.get("next_period_tariff") or {}
        if pending.get("effective_from") and pending["effective_from"] > today.isoformat():
            future.append(date.fromisoformat(pending["effective_from"]))
        last = min(future) - timedelta(days=1) if future else date.max
        updated["tariffs"] = corrected
        corrected = overlay(updated, [{"start": today.isoformat(), "end": last.isoformat(),
                                      "values": {k:str(v) for k,v in adoption.items()}, "basis":adoption_basis}])
        previous_vat = value_at(contract, "vat_rate")
        for key, value in adoption.items():
            updated[key] = str(value)
        for key,gross in adoption_basis.items():
            updated[BASIS_FLAGS[key]]=gross
        if "vat_rate" in adoption and previous_vat != adoption["vat_rate"]:
            factor = (1 + previous_vat / 100) / (1 + adoption["vat_rate"] / 100)
            for key in ("monthly_advance", "feed_in_monthly_advance"):
                if key in updated:
                    updated[key] = str(Decimal(str(updated[key])) * factor)
    updated["tariffs"] = corrected
    # Keep one canonical history, never leave an obsolete prices alias active.
    updated.pop("prices", None)
    return updated


def event_for(intent):
    events = [event for contract in intent["after"].get("contracts", [])
              for event in contract.get(EVENTS, []) if event.get("id") == intent["id"]]
    if len(events) > 1:
        raise ValueError(ERROR)
    return events[0] if events else None


def _replacement(row, edits):
    """Recalculate a frozen report from its verified boundaries, not today's ledger."""
    from .settlement_report import calculate_settlement, settlement_reading_rows
    from .settlement_lifecycle import validate_replacement
    # These proofs have independent invariants and need a dedicated correction
    # workflow. Never partially apply a correction to an unsupported archive.
    unsupported = ("annual_scope_snapshot", "physical_selection_snapshot", "assignment_windows_snapshot",
                   "register_epoch_snapshot", "register_epoch_batch_snapshot", "boundary_batch_snapshot",
                   "coordinated_history_snapshot", "split_boundary_snapshot", "split_advance_amounts_snapshot")
    if any(key in row for key in unsupported) or not row.get("result_snapshot") or row["result_snapshot"].get("incomplete_measurement_history"):
        raise ValueError(ERROR)
    admin = {"id", "created_at", "settlement_number", "lifecycle", "replaces_settlement_id",
             "replaces_settlement_number", "directional_documents_snapshot", "tariff_correction_snapshot", "result_snapshot"}
    source = {k:deepcopy(v) for k,v in row.items() if k not in admin}
    contract = {"billing_period_start":source["period_start"], **source["contract_snapshot"], "tariffs": source["tariffs_snapshot"]}
    start, end = date.fromisoformat(row["period_start"]), date.fromisoformat(row["period_end"])
    clipped = [{**edit, "start":max(edit["start"], row["period_start"]), "end":min(edit["end"], row["period_end"])}
               for edit in edits if edit["start"] <= row["period_end"] and edit["end"] >= row["period_start"]]
    if not clipped:
        return None
    corrected = overlay(contract, clipped)
    original_lines = {(str(l["meter_id"]), l["direction"]):l for l in row["result_snapshot"]["lines"]}
    before_readings, after_readings = [], []
    original_intervals = tariff_intervals(contract, rows_for(contract), start, end)
    new_intervals = tariff_intervals(contract, corrected, start, end)
    if original_intervals == new_intervals:
        return None
    for mid, _, direction in settlement_reading_rows(source):
        line = original_lines[str(mid),direction]
        parts = line["intervals"]
        evidence = {p["start"]:p["opening"] for p in parts}
        evidence[(end+timedelta(days=1)).isoformat()] = parts[-1]["closing"]
        before_readings.append([evidence[a.isoformat()] for a,_,_ in original_intervals]+[parts[-1]["closing"]])
        try:
            after_readings.append([evidence[a.isoformat()] for a,_,_ in new_intervals]+[parts[-1]["closing"]])
        except KeyError as exc:
            raise ValueError(ERROR) from exc
    if calculate_settlement(source, before_readings) != row["result_snapshot"]:
        raise ValueError(ERROR)
    # Keep the original contract's payment parameters. Only tariff snapshots
    # change; paid advances and other monetary evidence are frozen.
    source["tariffs_snapshot"] = corrected
    source["result_snapshot"] = calculate_settlement(source, after_readings)
    for line in source["result_snapshot"]["lines"]:
        original = original_lines[str(line["meter_id"]), line["direction"]]
        if any(line.get(k) != original.get(k) for k in FINANCIAL):
            raise ValueError(ERROR)
    validate_replacement(row, source)
    source["tariff_correction_snapshot"] = {"version":1,"edits":deepcopy(clipped)}
    return source


def plan(before, ledger, command, ident):
    """Return exact options after-image and immutable report replacements."""
    from .settlement_lifecycle import annual_final, lifecycle_state
    cid = command["contract_id"]
    today = date.fromisoformat(command["today"])
    active = [c for c in before.get("contracts", []) if str(c.get("id")) == cid]
    if len(active) != 1:
        raise ValueError(ERROR)
    old = active[0]
    start, end = date.fromisoformat(command["start"]), date.fromisoformat(command["end"])
    if (start,end) not in periods(old,today):
        raise ValueError(ERROR)
    edits = command["edits"]
    if any(not start.isoformat() <= e["start"] <= e["end"] <= end.isoformat() for e in edits):
        raise ValueError(ERROR)
    new = correct_contract(old, edits, today)
    originals, replacements = [], []
    for row in ledger.get("settlements", []):
        if str(row.get("contract_id")) != cid or not annual_final(row) or lifecycle_state(row) != "active":
            continue
        if row["period_end"] < start.isoformat() or row["period_start"] > end.isoformat():
            continue
        replacement = _replacement(row, edits)
        if replacement is not None:
            originals.append(deepcopy(row))
            replacements.append(replacement)
    # Verify newly introduced live tariff boundaries against stored evidence.
    from .settlement import assignment_link
    current = settlement_periods(old,today).get("interim")
    if current:
        a,b=current
        old_boundaries = {first for first,_,_ in segments(old,a,b)}
        new_boundaries = {first for first,_,_ in segments(new,a,b)}
        for boundary in sorted(new_boundaries-old_boundaries):
            if boundary > today:
                continue
            for meter in before.get("meters", []):
                for direction in ("consumption","feed_in"):
                    if str(assignment_link(meter,direction)) != cid or not meter.get(f"{direction}_entity"):
                        continue
                    history = meter.get(f"{direction}_baseline_history", [])
                    if not any(r.get("period_start") == boundary.isoformat() and r.get("value") is not None for r in history):
                        raise ValueError(ERROR)
    event = {"id":ident,"mode":MODE,"command":deepcopy(command),
             "old_tariffs":rows_for(old),"parents":[r["id"] for r in originals],
             "original_digest":digest(originals),"replacement_digest":digest(replacements)}
    new[EVENTS] = [*old.get(EVENTS, []),event]
    after = {**before, "contracts":[new if str(c.get("id")) == cid else c for c in before["contracts"]]}
    return after, originals, replacements


def prospective_history(previous, merged, today, meters):
    """Ordinary edits do not rewrite historic prices.

    New dates require measured boundary evidence if a meter already bills this
    contract. A new/future contract can revise its first price freely.
    """
    from .settlement import assignment_link
    rows = rows_for(previous)
    old_start = date.fromisoformat(rows[0]["effective_from"])
    new_start = date.fromisoformat(merged.get("contract_start") or rows[0]["effective_from"])
    changed = {k:str(value_at(merged,k)) for k in fields_for(merged) if value_at(previous,k)!=value_at(merged,k)}
    basis={key:price_basis(merged,key) for key in fields_for(merged) if key in BASIS_FLAGS and price_basis(merged,key)!=price_basis(previous,key)}
    for key in basis:
        changed.setdefault(key,str(value_at(merged,key)))
    if not changed:
        return deepcopy(previous.get("tariffs", previous.get("prices", [])) or [])
    effective_day = max(today,new_start)
    if effective_day <= old_start:
        return overlay(previous,[{"start":old_start.isoformat(),"end":date.max.isoformat(),"values":changed,"basis":basis}])
    for m in meters:
        for d in ("consumption","feed_in"):
            if str(assignment_link(m,d)) != str(previous.get("id")) or not m.get(f"{d}_entity"):
                continue
            if not any(r.get("period_start")==effective_day.isoformat() and r.get("value") is not None
                       for r in m.get(f"{d}_baseline_history",[])):
                # Current period's existing opening is also exact evidence.
                if (m.get(f"{d}_baseline_period_start")!=effective_day.isoformat() or m.get(f"previous_{d}_reading") is None):
                    raise ValueError(ERROR)
    future = [date.fromisoformat(row["effective_from"]) for row in rows if row["effective_from"]>effective_day.isoformat()]
    end = min(future)-timedelta(days=1) if future else date.max
    return overlay(previous,[{"start":effective_day.isoformat(),"end":end.isoformat(),"values":changed,"basis":basis}])

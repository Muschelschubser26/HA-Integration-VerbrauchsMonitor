"""Read-only directional documents from an immutable contract settlement.

The shared archive is the atomic lifecycle unit; each document has its own
stable number and contains only the relevant directional financial evidence.
Legacy combined archives retain their original default rendering.
"""
from copy import deepcopy
from uuid import NAMESPACE_URL, uuid5

DIRECTIONS = ("consumption", "feed_in")


def document_directions(archive):
    """Return supported directional documents in stable presentation order."""
    lines = archive.get("result_snapshot", {}).get("lines", [])
    return [d for d in DIRECTIONS if any(line.get("direction") == d for line in lines)]


def document_index(archive):
    """Stable persisted identities; the frozen lines are stored only once."""
    directions = document_directions(archive)
    number = archive["settlement_number"]
    return {d: {"id": str(uuid5(NAMESPACE_URL, f'verbrauchsmonitor:{archive["id"]}:{d}')),
                "settlement_number": number.replace("-VE-", "-V-" if d == "consumption" else "-E-", 1) if len(directions) == 2 else number}
            for d in directions}


def directional_document(archive, direction):
    """Project frozen data without calculating, modifying or saving the ledger."""
    if direction not in document_directions(archive):
        raise ValueError("Settlement direction unavailable")
    doc = deepcopy(archive)
    result = doc["result_snapshot"]
    result["lines"] = [line for line in result["lines"] if line["direction"] == direction]
    result["balances"] = {direction: result["balances"][direction]}
    for key in ("contract_only_adjustments", "unallocated_booking_ids"):
        if key in result:
            result[key] = {d: v for d, v in result[key].items() if d == direction}
    if "incomplete_measurement_history" in result:
        result["incomplete_measurement_history"] = bool(result.get("unallocated_booking_ids") or result.get("contract_only_adjustments"))
    ids = {str(line["meter_id"]) for line in result["lines"]}
    doc["meters_snapshot"] = [m for m in doc.get("meters_snapshot", []) if str(m["id"]) in ids]
    doc["meter_directions_snapshot"] = {mid: [direction] for mid in sorted(ids)}
    for key in ("bookings_snapshot", "contract_only_bookings_snapshot", "monthly_advances_snapshot", "advance_rates_snapshot", "physical_meter_periods_snapshot", "assignment_windows_snapshot", "manual_observations_snapshot"):
        if key in doc:
            doc[key] = [row for row in doc[key] if row.get("direction") == direction]
    if 'register_epoch_snapshot' in doc:
        events = [e for e in doc['register_epoch_snapshot']['events'] if e['direction'] == direction]
        proof = doc['register_epoch_snapshot']
        checked = [sid for sid in proof.get('checked_segments', []) if sid in {str(s.get('id')) for s in doc.get('physical_meter_periods_snapshot', [])}]
        if events or checked:
            proof['events'] = events
            if proof['version'] == 2:
                proof['checked_segments'] = checked
        else:
            doc.pop('register_epoch_snapshot')
    number = doc.get("settlement_number")
    if number and len(document_directions(archive)) == 2:
        doc["settlement_number"] = number.replace("-VE-", "-V-" if direction == "consumption" else "-E-", 1)
    document = archive.get("directional_documents_snapshot", {}).get(direction)
    if document:
        doc["settlement_number"] = document["settlement_number"]
        doc["document_id"] = document["id"]
    doc.pop("directional_documents_snapshot", None)
    doc.pop("register_epoch_batch_snapshot", None)
    doc["document_direction"] = direction
    return doc

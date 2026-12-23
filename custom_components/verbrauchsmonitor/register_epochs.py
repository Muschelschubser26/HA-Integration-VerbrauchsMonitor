"""Evidence-backed physical register discontinuities in frozen settlements.

A reset/rollover is not a meter exchange or a reset of a dashboard period.
Raw register readings remain raw. Only the energy delta inside the proven
physical installation and tariff slice changes. No guessed wraps, interpolation,
new physical identities, or live counter offsets are introduced here.
"""
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .measurement_validation import parse_reading

PROOF = "register_epoch_snapshot"
BATCH = "register_epoch_batch_snapshot"
ERROR = "settlement_epoch_unsupported"
_ADMIN = {"id", "created_at", "settlement_number", "lifecycle",
          "replaces_settlement_id", "replaces_settlement_number",
          "directional_documents_snapshot", "automatic", BATCH, "coordinated_history_snapshot", "boundary_batch_snapshot"}
# These workflows require their own coordinated financial/identity validation.
# Reject instead of silently copying evidence into another physical scope.
_UNSUPPORTED = {"physical_selection_snapshot", "split_boundary_snapshot", "split_advance_amounts_snapshot",
                "partial_annual_archive_ids", "partial_annual_complete", "split_archive_ids"}


def proof_digest(proof):
    """Stable identity of the complete prior confirmed evidence."""
    return sha256(json.dumps(proof, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def revision_proof(previous, events, reason):
    """Explicit restatement, retaining the complete former scope for checks."""
    require(isinstance(previous, dict) and isinstance(events, list))
    checked = set(previous.get("checked_segments", [])) | {e["segment_id"] for e in previous["events"]} | {e["segment_id"] for e in events}
    return dict(version=2, timezone=previous["timezone"], reason=reason, events=deepcopy(events),
                previous_digest=proof_digest(previous), checked_segments=sorted(checked))


def require(condition):
    if not condition:
        raise ValueError(ERROR)


def stamp(value):
    """Use actual instants, never ambiguous local wall times or date-only data."""
    result = datetime.fromisoformat(str(value))
    require(result.utcoffset() is not None)
    return result.astimezone(timezone.utc)


def reading(value):
    """Exact measured kWh values, with the established six-digit precision."""
    result = parse_reading(value.replace(",", ".") if isinstance(value, str) else value)
    require(result is not None and max(0, -result.as_tuple().exponent) <= 6)
    return result


def identity(segment):
    """An explicit persisted segment ID is required, not just a serial number."""
    return str(segment.get("physical_installation_id") or segment.get("installation_id") or segment.get("id") or "")


def _zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, TypeError, ValueError) as err:
        raise ValueError(ERROR) from err


def _event(segment, raw, zone):
    """Normalize one confirmed discontinuity with a closed evidence interval."""
    require(isinstance(raw, dict))
    required = {"segment_id", "installation_id", "meter_id", "direction", "kind",
                "start_at", "end_at", "before", "after", "reason"}
    kind = raw.get("kind")
    require(kind in ("reset", "rollover") and set(raw) == (required | ({"modulus", "wraps"} if kind == "rollover" else set())))
    require(raw["segment_id"] == str(segment["id"]) and raw["installation_id"] == identity(segment)
            and raw["meter_id"] == str(segment["meter_id"]) and raw["direction"] == segment["direction"])
    require(isinstance(raw["reason"], str) and bool(raw["reason"].strip()))
    first, last = stamp(raw["start_at"]), stamp(raw["end_at"])
    installed = stamp(segment["installed_at"])
    removed = stamp(segment["removed_at"]) if segment.get("removed_at") else None
    # The physical installation and the discontinuity are different events.
    # Exact coincidences with exchanges are intentionally not guessed.
    require(installed < first <= last and (removed is None or last < removed))
    # The existing tariff/exchange calculator assigns exchanges by local date.
    # A legacy timestamp stored under a different day is not safe to combine.
    for key in ("installed_at", "removed_at"):
        if segment.get(key):
            require(stamp(segment[key]).astimezone(zone).date().isoformat() == str(segment[key])[:10])
    before, after = reading(raw["before"]), reading(raw["after"])
    normalized = {**raw, "start_at": first.isoformat(), "end_at": last.isoformat(),
                  "before": str(before), "after": str(after), "reason": raw["reason"].strip()}
    if kind == "reset":
        # Same instant: both sides of the reset are known, no unmeasured energy
        # between an earlier observation and the actual reset is attributed.
        require(first == last and after < before)
        adjustment = before - after
    else:
        modulus = reading(raw["modulus"])
        wraps = raw["wraps"]
        require(type(wraps) is int and wraps > 0 and modulus > 0 and before < modulus and after < modulus)
        require((wraps == 1 and after < before) or first < last)
        adjustment = modulus * wraps
        require(after + adjustment >= before)
        normalized.update(modulus=str(modulus), wraps=wraps)
    return normalized, first, last, before, after, adjustment


def check_raw_samples(samples, opening, closing, events, modulus=None):
    """Verify actual ordered samples against confirmed register transitions.

    Shared by archived accounting and the isolated historical journal evidence
    projection. Interior readings constrain minimum wraps, not their timing.
    """
    if not samples:
        return
    if modulus is not None:
        require(all(value < modulus for _, value in samples))
    index, current = 0, opening
    for event, first, last, before, after, _ in events:
        while index < len(samples) and samples[index][0] < first:
            value = samples[index][1]
            require(current <= value <= before)
            current = value
            index += 1
        require(current <= before)
        values = [before]
        while index < len(samples) and samples[index][0] <= last:
            at, value = samples[index]
            if first == last:
                require(value in (before, after))
            else:
                require((at != first or value == before) and (at != last or value == after))
                values.append(value)
            index += 1
        if event["kind"] == "rollover" and first < last:
            values.append(after)
            require(sum(a > b for a, b in zip(values, values[1:])) <= event["wraps"])
        current = after
    for _, value in samples[index:]:
        require(current <= value <= closing)
        current = value
    require(current <= closing)


class EpochPlan:
    """Single-use proof ledger for one calculation; every event is consumed once."""
    def __init__(self, snapshot):
        proof = snapshot[PROOF]
        require(isinstance(proof, dict) and type(proof.get("version")) is int and proof["version"] in (1, 2))
        self.version = proof["version"]
        keys = {"version", "timezone", "reason", "events"}
        if self.version == 2:
            keys |= {"previous_digest", "checked_segments"}
        require(set(proof) == keys and isinstance(proof["reason"], str) and bool(proof["reason"].strip())
                and isinstance(proof["events"], list) and (self.version == 2 or bool(proof["events"])))
        self.previous_digest = proof.get("previous_digest")
        if self.version == 2:
            require(isinstance(self.previous_digest, str) and len(self.previous_digest) == 64
                    and all(c in "0123456789abcdef" for c in self.previous_digest)
                    and isinstance(proof["checked_segments"], list) and bool(proof["checked_segments"])
                    and all(isinstance(s, str) and s for s in proof["checked_segments"])
                    and sorted(set(proof["checked_segments"])) == proof["checked_segments"])
        require(not (_UNSUPPORTED & snapshot.keys()) and not snapshot.get("contract_only_bookings_snapshot"))
        if "annual_scope_snapshot" in snapshot:
            require(snapshot["annual_scope_snapshot"].get("version") == 1)
        self.zone = _zone(proof["timezone"])
        require(not snapshot.get("accounting_timezone") or snapshot["accounting_timezone"] == self.zone.key)
        self.reason = proof["reason"].strip()
        self.by_segment = {}
        self.moduli = {}
        self.used = set()
        self.events = []
        segments = snapshot["physical_meter_periods_snapshot"]
        rows = {str(s["id"]): s for s in segments if s.get("id")}
        require(len(rows) == sum(bool(s.get("id")) for s in segments))
        expected = {(str(mid), d) for mid, directions in snapshot["meter_directions_snapshot"].items() for d in directions}
        start, end = date.fromisoformat(snapshot["period_start"]), date.fromisoformat(snapshot["period_end"])
        require(start <= end)
        for raw in proof["events"]:
            require(isinstance(raw, dict) and raw.get("segment_id") in rows)
            segment = rows[raw["segment_id"]]
            entry = _event(segment, raw, self.zone)
            event, first, last, before, after, _ = entry
            require((event["meter_id"], event["direction"]) in expected
                    and start <= first.astimezone(self.zone).date() <= last.astimezone(self.zone).date() <= end)
            # A duplicated physical register identity assigned to overlapping
            # segments is not enough evidence to choose one of them.
            for other in segments:
                if other is segment or other.get("direction") != segment["direction"] or identity(other) != identity(segment):
                    continue
                left = stamp(other["installed_at"])
                right = stamp(other["removed_at"]) if other.get("removed_at") else None
                require(last < left or (right is not None and right < first))
            sid = event["segment_id"]
            self.by_segment.setdefault(sid, []).append(entry)
            if event["kind"] == "rollover":
                modulus = Decimal(event["modulus"])
                require(self.moduli.get(sid, modulus) == modulus)
                self.moduli[sid] = modulus
        for sid, events in self.by_segment.items():
            events.sort(key=lambda e: e[1])
            for i, entry in enumerate(events):
                event, first, last, before, after, _ = entry
                if i:
                    require(events[i-1][2] < first)
                modulus = self.moduli.get(sid)
                if modulus is not None:
                    require(before < modulus and after < modulus)
                self.events.append(event)
        self.events.sort(key=lambda e: (e["start_at"], e["segment_id"]))
        self.checked = set(proof.get("checked_segments", self.by_segment))
        require(set(self.by_segment) <= self.checked <= rows.keys())
        self.checked_lines = {(str(rows[s]["meter_id"]), rows[s]["direction"]) for s in self.checked}
        require(self.checked_lines <= expected)
        self.visited = set()
        cutoff = snapshot.get("accounting_as_of")
        if cutoff:
            require(all(stamp(event["end_at"]) <= stamp(cutoff) for event in self.events))
        self.observations = self._frozen_observations(snapshot, segments)

    def _frozen_observations(self, snapshot, segments):
        """Use frozen actual samples only, never synthesize journal readings.

        A frozen sample must belong to a unique physical installation. Samples
        outside the corrected lines do not participate. Automatic closing
        observations must precede their nominal boundary, and a discontinuity
        after the last sample cannot be assigned to that closing reading.
        """
        affected = self.checked_lines
        grouped = {}
        def add(mid, direction, row):
            when = stamp(row["observed_at"])
            value = reading(row["value"])
            matches = [s for s in segments if str(s["meter_id"]) == mid and s["direction"] == direction
                       and stamp(s["installed_at"]) <= when
                       and (not s.get("removed_at") or when < stamp(s["removed_at"]))]
            require(len(matches) == 1 and matches[0].get("id"))
            ident = str(matches[0]["id"])
            if ident in self.checked:
                existing = grouped.setdefault(ident, {})
                require(when not in existing or existing[when] == value)
                existing[when] = value
        for row in [*snapshot.get("manual_observations_snapshot", []), *snapshot.get("register_observations_snapshot", [])]:
            mid, direction = str(row["meter_id"]), row["direction"]
            if (mid, direction) in affected:
                add(mid, direction, row)
        for source in snapshot.get("reading_provenance", []):
            mid, direction = str(source["meter_id"]), source["direction"]
            if (mid, direction) not in affected:
                continue
            for row in source["readings"]:
                if "observed_at" not in row:
                    continue  # configured opening, not an actual timestamped sample
                when = stamp(row["observed_at"])
                if row.get("boundary"):
                    boundary = datetime.combine(date.fromisoformat(row["boundary"]), time.min, tzinfo=self.zone).astimezone(timezone.utc)
                    require(when < boundary)
                    require(not any(e["meter_id"] == mid and e["direction"] == direction
                                    and when < stamp(e["end_at"]) < boundary for e in self.events))
                add(mid, direction, row)
        return {ident: sorted(values.items()) for ident, values in grouped.items()}

    def _check_samples(self, sid, opening, closing, first_day, last_day, events):
        """Every documented observation must be consistent with a raw epoch.

        During a proven rollover interval, raw readings constrain the minimum
        number of wraps. Outside that interval monotonicity is required. A
        same-instant reset sample may be either of the two evidenced values.
        """
        samples = [(at, value) for at, value in self.observations.get(sid, [])
                   if first_day <= at.astimezone(self.zone).date() <= last_day]
        check_raw_samples(samples, opening, closing, events, self.moduli.get(sid))

    def evidence(self):
        """Canonical JSON proof independent of the order of UI entry."""
        result = {"version": self.version, "timezone": self.zone.key, "reason": self.reason,
                  "events": deepcopy(self.events)}
        if self.version == 2:
            result.update(previous_digest=self.previous_digest, checked_segments=sorted(self.checked))
        return result

    def has_line(self, meter_id, direction):
        return (meter_id, direction) in self.checked_lines

    def delta(self, segment, opening, closing, first_day, last_day):
        """Calculate an exact raw-register span; reject gaps and tariff ambiguity."""
        sid = str(segment.get("id")) if segment else None
        events = self.by_segment.get(sid, ())
        if sid not in self.checked:
            if closing < opening:
                raise ValueError("Decreasing meter reading")
            return closing - opening
        self.visited.add(sid)
        modulus = self.moduli.get(sid)
        if modulus is not None:
            require(opening < modulus and closing < modulus)
        first_day, last_day = date.fromisoformat(first_day), date.fromisoformat(last_day)
        boundary = datetime.combine(first_day, time.min, tzinfo=self.zone).astimezone(timezone.utc)
        selected = [entry for entry in events if first_day <= entry[1].astimezone(self.zone).date() <= last_day]
        require(all(entry[2].astimezone(self.zone).date() <= last_day for entry in selected))
        self._check_samples(sid, opening, closing, first_day, last_day, selected)
        current = opening
        total = Decimal(0)
        for event, first, last, before, after, adjustment in selected:
            key = (sid, first)
            require(key not in self.used and before >= current)
            # At exact tariff/period opening the raw value is the pre-event
            # reading, just as for a confirmed physical exchange at midnight.
            if first == boundary:
                require(before == opening)
            total += before - current + (after + adjustment - before)
            current = after
            self.used.add(key)
        require(closing >= current)
        return total + closing - current

    def finish(self):
        require(len(self.used) == len(self.events) and self.visited == self.checked)


def _source(row):
    return {k: deepcopy(v) for k, v in row.items() if k not in _ADMIN | {"result_snapshot"}}


def _readings(row):
    """Recover exactly the original reading matrix, including assignment windows."""
    from .settlement_report import settlement_reading_rows, assignment_window_snapshots
    lines = {(str(l["meter_id"]), l["direction"]): l for l in row["result_snapshot"]["lines"]}
    order = settlement_reading_rows(row)
    require(len(order) == len(lines) == len(row["result_snapshot"]["lines"]) and bool(order))
    if "assignment_windows_snapshot" in row:
        children = assignment_window_snapshots(row)
        values, used = [], set()
        for child in children:
            mid, _, direction = settlement_reading_rows(child)[0]
            parts = []
            for i, part in enumerate(lines[mid, direction]["intervals"]):
                if child["period_start"] <= part["start"] <= part["end"] <= child["period_end"]:
                    key = (mid, direction, i)
                    require(key not in used)
                    used.add(key)
                    parts.append(part)
            require(bool(parts) and parts[0]["start"] == child["period_start"] and parts[-1]["end"] == child["period_end"])
            values.append([parts[0]["opening"], *[p["closing"] for p in parts]])
        require(len(used) == sum(len(line["intervals"]) for line in lines.values()))
        return values
    values = []
    for mid, _, direction in order:
        parts = lines[mid, direction]["intervals"]
        require(bool(parts))
        values.append([parts[0]["opening"], *[p["closing"] for p in parts]])
    return values


def _calculation_basis(row):
    """Use the frozen full-chain inputs of a physical partial statement."""
    from .physical_settlement import validate_record
    from .annual_selection import selected_pairs
    from .settlement_report import calculate_settlement
    if "physical_selection_snapshot" in row:
        validate_record(row)
        evidence = row["physical_selection_snapshot"]
        source = deepcopy(evidence["source"])
        require(source.get(PROOF) == row.get(PROOF))
        return source, deepcopy(evidence["readings"])
    if "annual_scope_snapshot" in row:
        selected_pairs(row)
    source, values = _source(row), _readings(row)
    require(calculate_settlement(source, values) == row["result_snapshot"])
    return source, values


def eligible_segments(row):
    """Offer only explicit, time-stamped segments of replayable annual archives."""
    from .settlement_lifecycle import annual_final
    require(annual_final(row) and not ((_UNSUPPORTED - {"physical_selection_snapshot"}) & row.keys())
            and not row.get("result_snapshot", {}).get("incomplete_measurement_history")
            and not row.get("contract_only_bookings_snapshot"))
    source, _ = _calculation_basis(row)
    result = []
    for segment in source.get("physical_meter_periods_snapshot", []):
        if not segment.get("id") or not identity(segment):
            continue
        try:
            stamp(segment["installed_at"])
            if segment.get("removed_at"):
                stamp(segment["removed_at"])
        except (ValueError, KeyError, TypeError):
            continue
        if (segment["direction"] in source["meter_directions_snapshot"].get(str(segment["meter_id"]), [])
                and str(segment["installed_at"])[:10] <= source["period_end"]
                and (not segment.get("removed_at") or str(segment["removed_at"])[:10] >= source["period_start"])):
            result.append(deepcopy(segment))
    require(bool(result) and len({str(s["id"]) for s in result}) == len(result))
    return result


def plan_archive(original, proof):
    """Create a deterministic replacement; all non-energy evidence stays frozen."""
    from .settlement_report import calculate_settlement
    eligible_segments(original)
    source, readings = _calculation_basis(original)
    source[PROOF] = deepcopy(proof)
    plan = EpochPlan(source)
    source[PROOF] = plan.evidence()
    previous = original.get(PROOF)
    current = source[PROOF]
    if current["version"] == 2:
        require(previous is not None and current == revision_proof(previous, current["events"], current["reason"])
                and current["events"] != previous["events"])
    elif previous is not None:
        require(previous["version"] == 1 and previous["timezone"] == current["timezone"]
                and len(current["events"]) > len(previous["events"])
                and all(event in current["events"] for event in previous["events"]))
    result = calculate_settlement(source, readings)
    if "physical_selection_snapshot" in original:
        from .physical_settlement import project, validate_record
        evidence = deepcopy(original["physical_selection_snapshot"])
        evidence["source"] = source
        partial, bookings, _ = project(source, result, evidence["scope"]["units"], evidence["selected"])
        replacement = {**_source(original), PROOF: current, "physical_selection_snapshot": evidence,
                       "result_snapshot": partial, "bookings_snapshot": bookings}
        require(bookings == original["bookings_snapshot"])
        validate_record(replacement)
        return replacement
    replacement = {**source, "result_snapshot": result}
    if "annual_scope_snapshot" in original:
        from .annual_selection import selected_pairs
        require(selected_pairs(replacement) == selected_pairs(original))
    return replacement


def equivalent(expected, stored):
    return expected == {**_source(stored), "result_snapshot": stored["result_snapshot"]}


def batch_members(children):
    """Manifest records each replacement, without duplicating all proofs."""
    return sorted([dict(parent=row["replaces_settlement_id"], child=row["id"],
                        proof_digest=proof_digest(row[PROOF])) for row in children], key=lambda item: item["parent"])


def attach_batch(children):
    """Bind all replacement records to one immutable transaction manifest."""
    require(len(children) > 1)
    members = batch_members(children)
    leader = members[0]["child"]
    tag = dict(version=1, id=proof_digest(members), leader=leader)
    for child in children:
        child[BATCH] = {**tag, **({"members": members} if child["id"] == leader else {})}


def validate_batches(records):
    """All manifest members must be present, with their original proofs."""
    groups = {}
    for row in records:
        if BATCH not in row:
            continue
        require(PROOF in row)
        tag = row[BATCH]
        require(isinstance(tag, dict) and tag.get("version") == 1 and isinstance(tag.get("id"), str)
                and isinstance(tag.get("leader"), str))
        groups.setdefault(tag["id"], []).append(row)
    for group_id, children in groups.items():
        members = batch_members(children)
        require(len(members) > 1 and len({m["parent"] for m in members}) == len(members)
                and proof_digest(members) == group_id)
        leader = members[0]["child"]
        tag = dict(version=1, id=group_id, leader=leader)
        for child in children:
            expected = {**tag, **({"members": members} if child["id"] == leader else {})}
            require(child[BATCH] == expected)
        validate_group_evidence(children)


def validate_group_evidence(children):
    """A physical register cannot have inconsistent capacities or reused events."""
    epochs = {}
    shared = set()
    for child in children:
        proof = child[PROOF]
        physical = child.get("physical_selection_snapshot")
        for event in proof["events"]:
            key = event["installation_id"], event["direction"]
            if physical:
                # A partial physical statement carries the full logical chain
                # as its calculation evidence. Identical observations are
                # shared evidence, not another meter event or energy charge.
                marker = (child["contract_id"], child["period_start"], child["period_end"],
                          proof_digest(physical["scope"]), proof["timezone"], proof_digest(event))
                if marker in shared:
                    continue
                shared.add(marker)
            epochs.setdefault(key, []).append((proof["timezone"], event))
    for entries in epochs.values():
        require(len({zone for zone, _ in entries}) == 1)
        require(len({reading(e["modulus"]) for _, e in entries if e["kind"] == "rollover"}) <= 1)
        ordered = sorted((stamp(e["start_at"]), stamp(e["end_at"])) for _, e in entries)
        require(all(a[1] < b[0] for a, b in zip(ordered, ordered[1:])))


def validate_archives(records):
    """Replay every replacement from its immutable parent and evidence."""
    by_id = {str(r["id"]): r for r in records if r.get("id")}
    validate_batches(records)
    # The physical capacity and confirmed transitions belong to the register,
    # not the correction transaction. Check the effective proofs across all
    # historical periods, including independently committed corrections.
    # Superseded/retracted evidence remains auditable via its original batch
    # and parent replay below, but must not constrain the current proof.
    from .settlement_lifecycle import annual_final, lifecycle_state
    validate_group_evidence([row for row in records
                             if PROOF in row and annual_final(row) and lifecycle_state(row) == 'active'])
    for child in records:
        if PROOF not in child:
            # An epoch correction must never be silently discarded by generic
            # reissue, splitting, or another historical repair workflow.
            parent = by_id.get(str(child.get("replaces_settlement_id")))
            require(not parent or PROOF not in parent)
            continue
        parent = by_id.get(str(child.get("replaces_settlement_id")))
        if not child.get("replaces_settlement_id"):
            from .operational_epochs import ORIGIN
            origin = child.get(ORIGIN)
            require(origin == dict(version=1, proof_digest=proof_digest(child[PROOF]),
                                   observations_digest=proof_digest(child.get('register_observations_snapshot'))))
            require(child[PROOF]['version'] == 1 and BATCH not in child)
            require(all(stamp(event['end_at']) <= stamp(child['created_at']) for event in child[PROOF]['events']))
            _calculation_basis(child)
            continue
        require(parent and parent.get("lifecycle", {}).get("replacement_id") == child.get("id"))
        require(parent["lifecycle"]["reason"] == child[PROOF]["reason"])
        created = stamp(child["created_at"])
        require(all(stamp(event["end_at"]) <= created for event in child[PROOF]["events"]))
        require(equivalent(plan_archive(parent, child[PROOF]), child))


def evidence_lines(archive, german):
    """Localized, exact correction evidence for confirmation and archived reports.

    This is presentation only: it never supplies a value to the calculator.
    Time stamps keep their explicit UTC offset to disambiguate DST transitions.
    """
    proof = archive.get(PROOF)
    if not proof:
        return []
    label = lambda de, en: de if german else en
    zone = _zone(proof['timezone'])
    segments = {str(s['id']): s for s in archive['physical_meter_periods_snapshot']}
    def display_time(value):
        return stamp(value).astimezone(zone).strftime('%d.%m.%Y %H:%M:%S %z' if german else '%Y-%m-%d %H:%M:%S %z')
    def value(raw):
        return str(raw).replace('.', ',') if german else str(raw)
    result = [f"{label('Grund der Registerkorrektur', 'Reason for register correction')}: {proof['reason']}"]
    if proof['version'] == 2:
        result.append(label('Ersetzt frühere Registerereignisnachweise; Original bleibt im Archiv.', 'Supersedes earlier register evidence; original remains archived.'))
    for event in proof['events']:
        segment = segments[event['segment_id']]
        kind = label('Physischer Zählerreset', 'Physical register reset') if event['kind'] == 'reset' else label('Registerüberlauf', 'Register rollover')
        direction = label('Verbrauch', 'Consumption') if event['direction'] == 'consumption' else label('Einspeisung', 'Feed-in')
        period = display_time(event['start_at'])
        if event['start_at'] != event['end_at']:
            period += ' – ' + display_time(event['end_at'])
        result.append(f"{kind} · {direction} · {segment.get('physical_meter_number') or event['segment_id']} · {period}")
        details = f"{label('Zählerstand vorher/nachher', 'Reading before/after')}: {value(event['before'])} / {value(event['after'])} kWh"
        if event['kind'] == 'rollover':
            details += f" · {label('Registerumfang', 'Modulus')}: {value(event['modulus'])} kWh · {label('Anzahl Überläufe', 'Wrap count')}: {event['wraps']}"
        result.extend([details, f"{label('Nachweis', 'Evidence')}: {event['reason']}"])
    return result

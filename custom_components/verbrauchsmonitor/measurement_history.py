"""Append-only meter observation journal, independent of source type.

This is the persistence/validation foundation for manual and automatic sources.
A physical installation, not merely a display name or entity ID, identifies a
monotone sequence. No generated observations are treated as measurements.
The manual source adapter and reading dialogs consume this journal; automatic
Recorder observations are not comprehensively imported.
"""
from __future__ import annotations

from bisect import bisect_left
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from .measurement_validation import parse_reading

DIRECTIONS = ("consumption", "feed_in")
SOURCES = ("manual", "automatic")
PREFIX = "verbrauchsmonitor_measurement_history_"


def _timestamp(value):
    """Normalize an unambiguous ISO timestamp to UTC; reject naive values."""
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Measurement requires an aware timestamp")
    return stamp.astimezone(timezone.utc)


def _reading(value):
    """Canonical exact kWh value, no rounding to a fabricated observation."""
    parsed = parse_reading(value)
    if parsed is None or max(0, -parsed.as_tuple().exponent) > 6:
        raise ValueError("Invalid measurement reading")
    return format(parsed, "f")


def journal_key(meter_id, direction, installation_id):
    """Stable key, safe even for arbitrary legacy IDs or reused meter numbers."""
    if not meter_id or not installation_id or direction not in DIRECTIONS:
        raise ValueError("Missing measurement identity")
    digest = sha256(json.dumps([str(meter_id),direction,str(installation_id)],separators=(",", ":")).encode()).hexdigest()
    return PREFIX + digest


def new_journal(meter_id, direction, installation_id, installed_at, initial_mode):
    """Create a source-independent journal anchored to a physical installation."""
    journal_key(meter_id, direction, installation_id)
    if initial_mode not in SOURCES:
        raise ValueError("Invalid measurement mode")
    return dict(version=1, meter_id=str(meter_id), direction=direction,
                installation_id=str(installation_id), installed_at=_timestamp(installed_at).isoformat(),
                initial_mode=initial_mode, events=[])


def _replay(journal, *, now=None):
    """Replay immutable events into effective readings and mode history.

    Corrections/deletions target stable original observation IDs. A deleted ID
    stays tombstoned; replay of the original event never recreates it. Mode
    events require an actual observation at the transition, and are not
    generated on an unavailable reader. Invalid combinations fail closed.
    """
    if not isinstance(journal, dict) or journal.get("version") != 1:
        raise ValueError("Invalid measurement journal version")
    journal_key(journal.get("meter_id"),journal.get("direction"),journal.get("installation_id"))
    installed = _timestamp(journal["installed_at"])
    upper = _timestamp(now) if now is not None else None
    mode = journal.get("initial_mode")
    if mode not in SOURCES or not isinstance(journal.get("events"),list):
        raise ValueError("Invalid measurement journal")
    records, seen, transitions = {}, {}, []
    protected_ids = set()
    epoch_evidence = {}
    raw_epoch_records = []
    epoch_view = None
    from .operational_epochs import RAW_ACTION, raw_record, effective_raw_rows
    # Maintain a sorted timestamp index instead of sorting the entire journal
    # after each event. Only neighbors of an inserted/corrected reading can
    # violate monotonicity when the previous state was already validated.
    timestamps, active_ids = [], []
    transition_ids = set()

    def check_neighbors(index):
        value = Decimal(records[active_ids[index]]["value"])
        if ((index and Decimal(records[active_ids[index-1]]["value"]) > value)
                or (index+1 < len(active_ids) and value > Decimal(records[active_ids[index+1]]["value"]))):
            raise ValueError("Duplicate timestamp or decreasing physical counter")

    last_mode_at = installed
    last_recorded_at = installed
    for event in journal["events"]:
        if not isinstance(event,dict) or not isinstance(event.get("id"),str) or not event["id"] or event["id"] in seen:
            raise ValueError("Duplicate or missing measurement event ID")
        eid, action = event["id"],event.get("action")
        recorded = _timestamp(event["recorded_at"])
        if recorded < last_recorded_at or (upper is not None and recorded > upper):
            raise ValueError("Invalid measurement audit chronology")
        last_recorded_at = recorded
        seen[eid] = event
        if action == "observe":
            measured = _timestamp(event["measured_at"])
            if not installed <= measured <= recorded:
                raise ValueError("Observation outside physical installation")
            source = event.get("source")
            if source not in SOURCES or (source=="automatic" and not event.get("source_entity")):
                raise ValueError("Invalid observation source")
            if event.get("protected"):
                protected_ids.add(eid)
            records[eid] = {"id":eid,"measured_at":measured.isoformat(),"value":_reading(event["value"]),
                            "source":source,"source_entity":event.get("source_entity"),"deleted":False,"corrections":[]}
            stamp = records[eid]["measured_at"]
            index = bisect_left(timestamps, stamp)
            if index < len(timestamps) and timestamps[index] == stamp:
                raise ValueError("Duplicate timestamp or decreasing physical counter")
            timestamps.insert(index, stamp)
            active_ids.insert(index, eid)
            check_neighbors(index)
        elif action == RAW_ACTION:
            # Unexplained decreases are raw evidence, not adjustments to the
            # monotone legacy view. They are never discarded on later rises.
            raw_epoch_records.append(raw_record(event, installed, recorded))
        elif action in ("correct","delete","boundary_correct"):
            target = records.get(event.get("target_id"))
            if target is None or target["deleted"]:
                raise ValueError("Unknown or deleted observation")
            if action == "boundary_correct":
                # Only the coordinated exchange transaction may append this
                # event. Replay/import still verifies the exact previous value.
                if (not event.get("exchange_id") or not event.get("correction_id")
                        or not isinstance(event.get("reason"), str) or not event["reason"].strip()
                        or _timestamp(event["measured_at"]) != _timestamp(target["measured_at"])
                        or _reading(event["previous"]) != target["value"]):
                    raise ValueError("Invalid audited boundary correction")
                protected_ids.add(target["id"])
            elif target["id"] in protected_ids:
                raise ValueError("Confirmed register boundary requires its own correction workflow")
            if target["id"] in transition_ids and action=="delete":
                raise ValueError("Cannot delete acquisition-mode boundary")
            if action in ("correct", "boundary_correct"):
                target["corrections"].append({"event_id":eid,"previous":target["value"],"recorded_at":recorded.isoformat()})
                target["value"]=_reading(event["value"])
                check_neighbors(bisect_left(timestamps, target["measured_at"]))
            else:
                if event.get("confirmed") is not True:
                    raise ValueError("Deletion confirmation required")
                target["deleted"]=True
                target["deleted_by"]=eid
                index = bisect_left(timestamps, target["measured_at"])
                timestamps.pop(index)
                active_ids.pop(index)
        elif action == "mode":
            when = _timestamp(event["measured_at"])
            target = records.get(event.get("reading_id"))
            new_mode = event.get("mode")
            if (new_mode not in SOURCES or new_mode==mode or not last_mode_at <= when <= recorded
                    or not target or target["deleted"] or _timestamp(target["measured_at"])!=when
                    or target["source"]!=new_mode):
                raise ValueError("Invalid acquisition-mode transition")
            transitions.append(dict(at=when.isoformat(),previous=mode,mode=new_mode,reading_id=target["id"]))
            transition_ids.add(target["id"])
            mode=new_mode;last_mode_at=when
        elif action == "register_epoch_evidence":
            from .journal_epoch_evidence import apply_evidence
            apply_evidence(journal, event, epoch_evidence, effective_raw_rows(records.values(), raw_epoch_records), recorded)
            # Geometry and cross-window consistency are mandatory at every
            # evidence revision. Ordinary observations may expose a conflict,
            # but cannot change that geometry; evaluate those once at the end.
            from .journal_epoch_evidence import validate_evidence
            epoch_view = validate_evidence(journal, epoch_evidence, effective_raw_rows(records.values(), raw_epoch_records))
        else:
            raise ValueError("Unknown measurement event")
        # Every intermediate mutation is checked above; an invalid row cannot
        # be hidden by a later correction in an imported journal.
    result = {"readings":[records[eid] for eid in active_ids],"all_readings":list(records.values()),"mode":mode,"transitions":transitions}
    if raw_epoch_records:
        result['register_raw_observations'] = raw_epoch_records
    if epoch_view is not None:
        from .journal_epoch_evidence import validate_evidence
        result['register_epoch_evidence'] = validate_evidence(journal, epoch_evidence, effective_raw_rows(records.values(), raw_epoch_records))
    return result


def validate_journal(journal, *, now=None):
    """Validate complete replay and return a read-only effective view."""
    try:
        return _replay(journal,now=now)
    except (KeyError, TypeError, ArithmeticError, OverflowError) as err:
        raise ValueError("Invalid measurement journal data") from err


def append_event(journal, event, *, now):
    """Stage one event, or idempotently accept an identical retry.

    The caller persists only the returned journal after the full validation.
    No caller object is changed on failure.
    """
    validate_journal(journal,now=now)
    result=deepcopy(journal)
    previous=next((row for row in result["events"] if row["id"]==event.get("id")),None)
    if previous is not None:
        if previous!=event:
            raise ValueError("Conflicting measurement event ID")
        return result
    result["events"].append(deepcopy(event))
    validate_journal(result,now=now)
    return result


def boundary_reading(journal, cutoff):
    """Return only a measured, nondeleted observation at the exact cutoff.

    No interpolation, extrapolation or later reading is substituted. Sparse
    manual data can thus never fabricate a daily/monthly billing boundary.
    """
    target=_timestamp(cutoff).isoformat()
    return next((row for row in validate_journal(journal)["readings"] if row["measured_at"]==target),None)

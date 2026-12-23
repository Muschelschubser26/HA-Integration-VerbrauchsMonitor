"""Validate topology changes before any meter or ledger is modified.

This pure planner supports simultaneous physical and directional changes.
The production topology assistant uses this planner for same-contract physical
changes. Simultaneous contract reassignment requires separate financial evidence.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal
from copy import deepcopy
from .measurement_validation import parse_reading

DIRECTIONS = {"consumption", "feed_in"}


def _timestamp(value):
    stamp = datetime.fromisoformat(str(value))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("An unambiguous exchange timestamp is required")
    return stamp


def _index(rows, label):
    """Validate nonempty unique physical installation IDs."""
    result = {}
    for row in rows:
        identity = row.get("installation_id")
        if not isinstance(identity, str) or not identity or identity in result:
            raise ValueError(f"Invalid or duplicate {label} installation")
        result[identity] = row
    return result


def _registers(rows, *, closing=False):
    """Index logical/directional registers, independent of physical grouping."""
    result = {}
    sources = set()
    for identity, row in rows.items():
        installed = _timestamp(row["installed_at"])
        seen = set()
        for register in row["registers"]:
            meter_id, direction = register.get("meter_id"), register.get("direction")
            key = (meter_id, direction)
            if not isinstance(meter_id, str) or not meter_id or direction not in DIRECTIONS or key in result:
                raise ValueError("Duplicate or missing logical register")
            seen.add(key)
            reading = parse_reading(register.get("closing" if closing else "opening"))
            if reading is None:
                raise ValueError("Missing valid exchange boundary reading")
            if closing:
                opening = parse_reading(register.get("opening"))
                if opening is None or reading < opening:
                    raise ValueError("Decreasing physical counter")
            source = register.get("source_entity")
            if source:
                if source in sources:
                    raise ValueError("Duplicate measurement source")
                sources.add(source)
            if not isinstance(register.get("contract_id"),str) or not register["contract_id"]:
                raise ValueError("Unassigned register")
            result[key] = (identity, installed, register, reading)
        # A device may expose multiple independent registers of the same
        # direction. They must be separately identifiable measurement sources;
        # a single aggregate register cannot represent two logical areas.
        for direction in DIRECTIONS:
            same = [r for r in row["registers"] if r["direction"] == direction]
            if len(same) > 1 and any(not r.get("source_entity") for r in same):
                raise ValueError("Independent measurement sources required")
        if not seen:
            raise ValueError("Installation has no register")
    return result


def plan_exchange(before, after, *, at, contracts):
    """Build a non-mutating plan with explicit before/after boundary readings.

    Logical IDs and directions must survive (1→2, 2→1, 1→1). The caller must
    resolve contract validity and exact dates before persistence; no historical
    record or open period is rewritten here.
    """
    instant = _timestamp(at)
    old_installations = _index(before, "old")
    new_installations = _index(after, "new")
    if old_installations.keys() & new_installations.keys():
        raise ValueError("Replacement needs new physical installation identity")
    old, new = _registers(old_installations, closing=True), _registers(new_installations)
    if not old or old.keys() != new.keys():
        raise ValueError("Every logical register must continue exactly once")
    plan=[]
    for key in sorted(old):
        old_id, installed, previous, close = old[key]
        new_id, new_start, successor, opening = new[key]
        if installed >= instant or new_start != instant:
            raise ValueError("Invalid installation/exchange chronology")
        # A midnight exchange closes the predecessor on the previous
        # contractual day. Mid-day exchanges still require both contracts
        # to be valid on the exchange date.
        previous_day = instant.date() - timedelta(days=1) if instant.time() == time.min else instant.date()
        for register, cutoff in ((previous, previous_day if previous["contract_id"] != successor["contract_id"] else instant.date()),
                                 (successor, instant.date())):
            contract=contracts.get(register["contract_id"])
            if not contract or key[1] not in contract["directions"]:
                raise ValueError("Invalid directional contract")
            if contract.get("start") and cutoff < datetime.fromisoformat(contract["start"]).date():
                raise ValueError("Contract not yet effective")
            if contract.get("end") and cutoff > datetime.fromisoformat(contract["end"]).date():
                raise ValueError("Contract expired")
        plan.append(dict(meter_id=key[0],direction=key[1],old_installation_id=old_id,
                         new_installation_id=new_id,old_closing=format(close,"f"),new_opening=format(opening,"f"),
                         old_contract_id=previous["contract_id"],new_contract_id=successor["contract_id"],
                         at=instant.isoformat(),new_source=successor.get("source_entity")))
    return {"at":instant.isoformat(),"registers":plan,"before":deepcopy(before),"after":deepcopy(after)}

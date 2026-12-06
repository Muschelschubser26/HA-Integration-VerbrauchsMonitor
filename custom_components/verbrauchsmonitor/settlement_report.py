"""Calculate and present immutable, contract-scoped settlement reports."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from textwrap import wrap

from .ledger import (
    calculate_booking_adjustments,
    build_monthly_advance_groups,
    calculate_customer_balance,
)
from .measurement_validation import parse_reading
from .pricing import calendar_base_charge, gross_decimal_from_net, tariff_intervals


def settlement_reading_rows(snapshot):
    """Return meter/direction pairs in the same order used by the entry form."""
    return [
        (str(meter["id"]), meter.get("name") or str(meter["id"]), direction)
        for meter in snapshot["meters_snapshot"]
        for direction in snapshot["meter_directions_snapshot"][str(meter["id"])]
    ]


def settlement_physical_pages(snapshot):
    """Plan editable physical sections in chronological order for each reading row.

    A missing installation date on the first retired meter is legitimate legacy
    data. Link replacements by exact exchange timestamps, not meter numbers.
    Dates at tariff boundaries follow the calculator's inclusive-day convention.
    """
    start, end = snapshot["period_start"], snapshot["period_end"]
    boundaries = [day.isoformat() for day, _, _ in tariff_intervals(
        snapshot["contract_snapshot"], snapshot["tariffs_snapshot"],
        date.fromisoformat(start), date.fromisoformat(end))[1:]]
    pages = []
    for meter_id, name, direction in settlement_reading_rows(snapshot):
        segments = [s for s in snapshot["physical_meter_periods_snapshot"]
                    if str(s["meter_id"]) == meter_id and s["direction"] == direction]
        exchanged = sorted((s for s in segments if s.get("removed_at")
                            and start <= s["removed_at"][:10] <= end), key=lambda s: s["removed_at"])
        # A known exchange must not disappear merely because a physical row is
        # missing. Reject inconsistent persisted histories before editable input.
        meter = next(m for m in snapshot["meters_snapshot"] if str(m["id"]) == meter_id)
        for change in meter.get("meter_changes", []):
            day = str(change.get("date", ""))[:10]
            old_key = f"{direction}_reading"
            new_key = f"new_{direction}_start_reading"
            if not (start <= day <= end and change.get(old_key) is not None):
                continue
            matches = [s for s in exchanged if (s["removed_at"] == change["timestamp"]
                       if change.get("timestamp") else s["removed_at"][:10] == day)]
            if len(matches) != 1 or parse_reading(matches[0].get("end_reading")) != parse_reading(change[old_key]):
                raise ValueError("Missing or inconsistent physical meter history")
            replacements = [s for s in segments if s.get("installed_at") == matches[0]["removed_at"]]
            if len(replacements) != 1 or (change.get(new_key) is not None and
                    parse_reading(replacements[0].get("start_reading")) != parse_reading(change[new_key])):
                raise ValueError("Inconsistent replacement reading")
        chain = []
        if exchanged:
            chain = list(exchanged)
            for i, old in enumerate(exchanged):
                matches = [s for s in segments if s.get("installed_at") == old["removed_at"]]
                if len(matches) != 1 or (i+1 < len(chain) and matches[0] != chain[i+1]):
                    raise ValueError("Incomplete physical meter history")
                if i+1 == len(chain):
                    chain.append(matches[0])
                    break
        else:
            chain = [None]
        for i, segment in enumerate(chain):
            first, last = i == 0, i == len(chain)-1
            first_day = start if first else segment["installed_at"][:10]
            last_day = end if last else segment["removed_at"][:10]
            # Boundary on exchange day belongs to the predecessor: the engine
            # closes the previous tariff before processing the day's exchange.
            dates = [d for d in boundaries if (first or first_day < d) and d <= last_day]
            pages.append(dict(meter_id=meter_id, name=name, direction=direction,
                              segment=segment, first=first, last=last,
                              start=first_day, end=last_day, boundaries=dates))
    return pages


def settlement_physical_inputs(snapshot, pages, values):
    """Build an isolated report source and ordered readings from edited pages.

    Editing a report must never modify the persistent physical meter history.
    The common calculator remains the sole source of sums and financial values.
    """
    from copy import deepcopy
    frozen = deepcopy(snapshot)
    segments = {str(s["id"]): s for s in frozen["physical_meter_periods_snapshot"]}
    rows = {}
    for page, row in zip(pages, values, strict=True):
        parsed = [parse_reading(str(v).strip().replace(",", ".")) for v in row]
        if len(parsed) != len(page["boundaries"])+2 or None in parsed or any(a > b for a,b in zip(parsed,parsed[1:])):
            raise ValueError("Invalid physical segment readings")
        key = page["meter_id"], page["direction"]
        target = rows.setdefault(key, [])
        if page["first"]:
            target.append(parsed[0])
        target.extend(parsed[1:-1])
        if page["last"]:
            target.append(parsed[-1])
        if page["segment"] is not None:
            segment = segments[str(page["segment"]["id"])]
            if not page["first"]:
                segment["start_reading"] = str(parsed[0])
            if not page["last"]:
                segment["end_reading"] = str(parsed[-1])
    return frozen, [rows[mid, direction] for mid, _, direction in settlement_reading_rows(snapshot)]


def effective_advance_groups(snapshot, meter_id, direction, start, end, bookings, *, automatic=True):
    """Resolve frozen monthly rates and overrides, replacing—not adding—explicit advances."""
    contract = snapshot["contract_snapshot"]
    def belongs(item):
        return (str(item.get("meter_id")) == str(meter_id) and item.get("direction") == direction
                and (not item.get("contract_id") or not contract.get("id")
                     or str(item["contract_id"]) == str(contract["id"])) and not item.get("superseded"))
    key = "monthly_advance" if direction == "consumption" else "feed_in_monthly_advance"
    default = contract.get(key, contract.get("monthly_advance", 0) if direction == "feed_in" and contract.get("primary_billing_type") == "feed_in" else 0)
    default = gross_decimal_from_net(default or 0, contract.get("vat_rate", 19))
    rates = sorted((r for r in snapshot.get("advance_rates_snapshot", []) if belongs(r)), key=lambda r: r.get("effective_from", ""))
    overrides = {str(r["month"]): r.get("amount", 0) for r in snapshot.get("monthly_advances_snapshot", []) if belongs(r) and r.get("month")}
    cursor = start.replace(day=1)
    amounts = {}
    while cursor <= end:
        month = cursor.strftime("%Y-%m")
        valid = [r for r in rates if str(r.get("effective_from", ""))[:7] <= month]
        amounts[month] = overrides.get(month, valid[-1].get("amount", 0) if valid else default if automatic else 0)
        cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
    return build_monthly_advance_groups(period_start=start, as_of=end, bookings=bookings,
        monthly_amounts=amounts, recorded_only=not (automatic or rates or overrides))


def calculate_settlement(snapshot, readings, *, charge_base=True):
    """Freeze rounded line items from verified period and tariff boundary readings.

    Each reading row contains one reference reading followed by one closing
    reading per tariff interval. Physical exchanges close at the recorded old
    end reading and resume at the new start reading.
    """
    contract = snapshot["contract_snapshot"]
    start = date.fromisoformat(snapshot["period_start"])
    end = date.fromisoformat(snapshot["period_end"])
    intervals = tariff_intervals(contract, snapshot["tariffs_snapshot"], start, end)
    rows = settlement_reading_rows(snapshot)
    if not rows or len(rows) != len(readings):
        raise ValueError("One reading row per meter and direction is required")

    def money(value):
        return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    lines = []
    # Contract defaults apply once per direction; explicitly configured per-meter
    # schedules remain separate. Historical inactive meters never duplicate defaults.
    owners = {}
    for mid, _, d in rows:
        meter = next(m for m in snapshot["meters_snapshot"] if str(m["id"]) == mid)
        if d not in owners or str(meter.get("meter_status", "aktiv")).lower() == "aktiv":
            if d not in owners or owners[d][1] != "aktiv":
                owners[d] = (mid, str(meter.get("meter_status", "aktiv")).lower())
    for (meter_id, name, direction), row in zip(rows, readings, strict=True):
        values = [parse_reading(str(value).strip().replace(",", ".")) for value in row]
        if len(values) != len(intervals) + 1 or None in values:
            raise ValueError("Invalid boundary readings")
        segments = [item for item in snapshot["physical_meter_periods_snapshot"]
                    if str(item["meter_id"]) == meter_id and item["direction"] == direction]
        parts = []
        # Present physical rows from the same boundary arithmetic as the tariff
        # calculation. Coalesce consecutive slices of one physical meter across
        # tariff boundaries, but never across a physical exchange.
        physical_readings = []
        exchanges = sorted((item for item in segments if item.get("removed_at")
                            and start.isoformat() <= item["removed_at"][:10] <= end.isoformat()),
                           key=lambda item: item["removed_at"])
        if len({item["removed_at"] for item in exchanges}) != len(exchanges):
            raise ValueError("Ambiguous physical meter exchange")
        active = exchanges[0] if exchanges else None
        def physical_slice(segment, opening, closing, first_day, last_day, replaced=False, *, physical_readings=physical_readings, exchanges=exchanges):
            if not exchanges:
                return
            if segment is None:
                raise ValueError("Missing physical meter segment")
            identity = str(segment.get("id") or ("installed:" + str(segment["installed_at"]) if segment.get("installed_at") else "removed:" + str(segment.get("removed_at"))))
            if physical_readings and physical_readings[-1]["segment_id"] == identity:
                row = physical_readings[-1]
                if Decimal(row["closing"]) != opening:
                    raise ValueError("Inconsistent physical boundary readings")
                row.update(closing=str(closing), end=last_day, replaced=replaced,
                           energy_kwh=str(Decimal(row["energy_kwh"]) + closing - opening))
            else:
                physical_readings.append({"segment_id": identity, "meter_number": segment.get("physical_meter_number") or "",
                    "start": first_day, "end": last_day, "opening": str(opening), "closing": str(closing),
                    "energy_kwh": str(closing - opening), "replaced": replaced})

        for (day, next_day, tariff), baseline, closing in zip(intervals, values[:-1], values[1:], strict=True):
            changes = [item for item in exchanges if day.isoformat() <= item["removed_at"][:10] < next_day.isoformat()]
            delta, opening = Decimal(0), baseline
            slice_start = day.isoformat()
            for old in changes:
                candidates = [item for item in segments if item.get("installed_at") == old["removed_at"]]
                replacement = candidates[0] if len(candidates) == 1 else None
                old_end = parse_reading(old.get("end_reading"))
                new_start = parse_reading(replacement.get("start_reading")) if replacement else None
                if old_end is None or new_start is None or old_end < opening:
                    raise ValueError("Incomplete or decreasing meter exchange")
                if active is not old:
                    raise ValueError("Discontinuous physical meter history")
                physical_slice(old, opening, old_end, slice_start, old["removed_at"][:10], True)
                delta += old_end - opening
                active = replacement
                slice_start = old["removed_at"][:10]
                opening = new_start
            if closing < opening:
                raise ValueError("Decreasing meter reading")
            physical_slice(active, opening, closing, slice_start, (next_day - timedelta(days=1)).isoformat())
            delta += closing - opening
            price_key = "purchase_price_net" if direction == "consumption" else "feed_in_price_net"
            vat = tariff.get("vat_rate", 19)
            price = gross_decimal_from_net(tariff.get(price_key), vat)
            base = gross_decimal_from_net(tariff.get("base_price_net", 0), vat)
            if delta < 0 or price is None or base is None:
                raise ValueError("Invalid tariff or decreasing meter reading")
            parts.append({
                "start": day.isoformat(), "end": (next_day - timedelta(days=1)).isoformat(),
                "opening": str(baseline), "closing": str(closing), "energy_kwh": str(delta),
                "vat_rate": str(vat), "gross_ct_kwh": str(price),
                "energy_amount": str(money(delta * price / 100)),
                "base_amount": "0.00",
            })
        bookings = [item for item in snapshot["bookings_snapshot"]
                    if str(item["meter_id"]) == meter_id and item["direction"] == direction
                    and item.get("status", "assigned") == "assigned"
                    and start.isoformat() <= str(item.get("date", ""))[:10] <= end.isoformat()
                    and (not item.get("contract_id") or not contract.get("id")
                         or str(item["contract_id"]) == str(contract["id"]))]
        credits, payments, charges, corrections = calculate_booking_adjustments(bookings=bookings, direction=direction)
        automatic = snapshot.get("advance_owner", owners[direction][0] == meter_id)
        groups = effective_advance_groups(snapshot, meter_id, direction, start, end, bookings, automatic=automatic)
        advances = sum((Decimal(str(group["total"])) for group in groups), Decimal(0))
        lines.append({
            "meter_id": meter_id, "meter_name": name, "direction": direction,
            "intervals": parts, "energy_kwh": str(sum(Decimal(part["energy_kwh"]) for part in parts)),
            "energy_amount": str(sum(Decimal(part["energy_amount"]) for part in parts)),
            "advances": str(money(advances)), "payments": str(money(payments)),
            "advance_groups": groups,
            **({"physical_readings": physical_readings} if exchanges else {}),
            "credits": str(money(credits)), "charges": str(money(charges)), "corrections": str(money(corrections)),
        })
    # The supplier charges a fixed base price once per consumption contract.
    consumption_ids = [str(meter["id"]) for meter in snapshot["meters_snapshot"]
                       if meter.get("consumption_entity") and str(meter.get("meter_status", "aktiv")).lower() == "aktiv"]
    consumption = next((line for line in lines if line["direction"] == "consumption" and line["meter_id"] in consumption_ids), None)
    if consumption is None:
        consumption = next((line for line in lines if line["direction"] == "consumption"), None)
    if consumption and charge_base:
        for part, (day, next_day, tariff) in zip(consumption["intervals"], intervals, strict=True):
            part["base_amount"] = str(calendar_base_charge(tariff, day, next_day))
    for line in lines:
        line["base_amount"] = str(sum(Decimal(part["base_amount"]) for part in line["intervals"]))
        line["balance"] = str(calculate_customer_balance(
            direction=line["direction"], energy_amount=line["energy_amount"], base_amount=line["base_amount"],
            advances=line["advances"], additional_payments=line["payments"], credits=line["credits"],
            extra_charges=line["charges"], corrections=line["corrections"],
        ))
    totals = {
        direction: str(sum(Decimal(line["balance"]) for line in lines if line["direction"] == direction))
        for direction in {line["direction"] for line in lines}
    }
    return {"version": 1, "lines": lines, "balances": totals}


def live_settlement_line(data, meter_id, direction, current, start, end):
    """Use the frozen-report engine for a live reading, never estimate missing boundaries.

    All values are cumulative kWh. A tariff change needs a documented reading
    at its boundary. Recorded physical exchanges use both segment readings.
    """
    contract = data.get("vm_direction_contracts", {}).get(direction) or data
    tariffs = contract.get("tariffs", contract.get("prices", [])) or []
    intervals = tariff_intervals(contract, tariffs, start, end)
    if not intervals:
        raise ValueError("Invalid billing period")
    baseline = data.get(f"previous_{direction}_reading")
    if baseline is None:
        raise ValueError("Missing opening reading")
    readings = [baseline]
    history = {str(item.get("period_start")): item.get("value")
               for item in data.get(f"{direction}_baseline_history", []) if item.get("period_start")}
    for boundary, _, _ in intervals[1:]:
        value = history.get(boundary.isoformat())
        if parse_reading(value) is None:
            raise ValueError("Missing tariff boundary reading")
        readings.append(value)
    readings.append(current)
    physical = [item for item in data.get("vm_physical_meter_periods", [])
                if str(item.get("meter_id")) == str(meter_id) and item.get("direction") == direction]
    exchanges = [item for item in physical if item.get("removed_at")]
    for change in data.get("meter_changes", []):
        day = str(change.get("date", ""))[:10]
        if not (start.isoformat() <= day <= end.isoformat() and change.get(f"{direction}_reading") is not None):
            continue
        matches = [item for item in exchanges if (item["removed_at"] == change["timestamp"] if change.get("timestamp") else item["removed_at"][:10] == day)]
        if len(matches) != 1 or parse_reading(matches[0].get("end_reading")) != parse_reading(change[f"{direction}_reading"]):
            raise ValueError("Missing or inconsistent physical meter history")
        if change.get(f"new_{direction}_start_reading") is not None:
            replacements = [item for item in physical if item.get("installed_at") == matches[0]["removed_at"]]
            if len(replacements) != 1 or parse_reading(replacements[0].get("start_reading")) != parse_reading(change[f"new_{direction}_start_reading"]):
                raise ValueError("Inconsistent replacement reading")
    snapshot = {
        "contract_snapshot": contract, "tariffs_snapshot": tariffs,
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "meters_snapshot": [{"id": str(meter_id), "name": data.get("name", str(meter_id))}],
        "meter_directions_snapshot": {str(meter_id): [direction]},
        "physical_meter_periods_snapshot": physical,
        "bookings_snapshot": data.get("bookings", []),
        "monthly_advances_snapshot": data.get("monthly_advances", []),
        "advance_rates_snapshot": data.get("advance_rates", []),
        "advance_owner": data.get("vm_advance_owners", {}).get(direction, True),
    }
    return calculate_settlement(snapshot, [readings], charge_base=data.get("vm_base_charge_owner", True))["lines"][0]


def settlement_report_lines(snapshot, german):
    """Format the stored results in the requested display language."""
    def label(de, en):
        return de if german else en

    def day(value):
        return date.fromisoformat(value).strftime("%d.%m.%Y") if german else value

    def amount(value):
        return str(value).replace(".", ",") if german else str(value)

    annual = snapshot["settlement_type"] == "annual"
    title = label("Jahresabrechnung", "Annual settlement") if annual else label("Zwischenabrechnung", "Interim settlement")
    result = [title, snapshot["contract_name"],
              f'{day(snapshot["period_start"])} – {day(snapshot["period_end"])}',
              *([snapshot["settlement_number"]] if snapshot.get("settlement_number") else []), ""]
    for line in snapshot["result_snapshot"]["lines"]:
        direction = label("Verbrauch", "Consumption") if line["direction"] == "consumption" else label("Einspeisung", "Feed-in")
        result.append(f'{line["meter_name"]} – {direction}')
        for physical in line.get("physical_readings", []):
            result.append(f'{label("Zählernummer", "Meter number")}: {physical["meter_number"] or "–"}  {day(physical["start"])} – {day(physical["end"])}')
            result.append(f'  {amount(physical["opening"])} → {amount(physical["closing"])} kWh')
        for part in line["intervals"]:
            result.append(f'{day(part["start"])} – {day(part["end"])}   {amount(part["energy_kwh"])} kWh')
            result.append(f'  {amount(part["opening"])} → {amount(part["closing"])} kWh')
            result.append(f'  {amount(part["gross_ct_kwh"])} ct/kWh   {label("MwSt.", "VAT")} {amount(part["vat_rate"])} %')
        for key, de, en in (
            ("energy_amount", "Energiebetrag brutto", "Gross energy amount"),
            ("base_amount", "Grundpreis brutto", "Gross base charge"),
            ("advances", "Abschläge", "Advances"),
            ("payments", "Sonderzahlungen", "Additional payments"),
            ("credits", "Gutschriften", "Credits"), ("charges", "Zusatzkosten", "Additional charges"),
            ("corrections", "Korrekturen", "Corrections"), ("balance", "Kontostand", "Customer balance"),
        ):
            groups = line.get("advance_groups", []) if key == "advances" else []
            if groups and sum(Decimal(str(group["total"])) for group in groups) == Decimal(line[key]):
                title = label("Geleistete Abschläge", "Paid advances") if line["direction"] == "consumption" else label("Erhaltene Abschläge", "Received advances")
                for group in groups:
                    period = settlement_month_label(group["from_month"], german)
                    if group["from_month"] != group["to_month"]:
                        period += " – " + settlement_month_label(group["to_month"], german)
                    detail = f' ({group["count"]} × {amount(group["monthly_amount"])} EUR)' if group["count"] > 1 else ""
                    result.append(f'  {title}: {period}{detail}: {amount(group["total"])} EUR')
            else:
                result.append(f'  {label(de, en)}: {amount(line[key])} EUR')
        result.append("")
    for direction, de, en in (("consumption", "Saldo Verbrauch", "Consumption balance"),
                              ("feed_in", "Saldo Einspeisung", "Feed-in balance")):
        if direction in snapshot["result_snapshot"]["balances"]:
            result.append(f'{label(de, en)}: {amount(snapshot["result_snapshot"]["balances"][direction])} EUR')
    return result


def settlement_pdf(lines):
    """Render a paginated PDF with standard PDF fonts and WinAnsi encoding."""
    rows = [part for line in lines for part in (wrap(line, 76, break_on_hyphens=False) or [""])]
    page_streams = []
    for index in range(0, len(rows), 49):
        commands = [b"BT /F1 11 Tf 14 TL 44 795 Td"]
        for line in rows[index:index + 49]:
            encoded = line.replace("→", "->").encode("cp1252", errors="replace")
            commands.append(b"<" + encoded.hex().encode("ascii") + b"> Tj T*")
        page_streams.append(b"\n".join(commands + [b"ET"]))
    return write_settlement_pdf(page_streams)


def write_settlement_pdf(page_streams):
    """Serialize A4 page streams with the settlement's two standard fonts."""
    fonts = [
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding >>".encode()
        for font in ("Helvetica", "Helvetica-Bold")
    ]
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", *fonts]
    pages = []
    for payload in page_streams:
        page_id = len(objects) + 1
        pages.append(f"{page_id} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page_id + 1} 0 R >>".encode())
        objects.append(f"<< /Length {len(payload)} >>\nstream\n".encode() + payload + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(pages)}] >>".encode()
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        result.extend(f"{offset:010d} 00000 n \n".encode())
    result.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(result)


def settlement_month_label(value, german):
    """Localized calendar month without relying on process-wide locale."""
    months = (("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember") if german else
              ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"))
    month = date.fromisoformat(str(value)[:7] + "-01")
    return f"{months[month.month - 1]} {month.year}"

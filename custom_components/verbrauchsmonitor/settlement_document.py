"""A4 settlement document based on the approved VerbrauchsMonitor sample."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import floor

from .pricing import gross_decimal_from_net
from .settlement_report import settlement_month_label, write_settlement_pdf


class SettlementLayout:
    """Compact A4 layout; retain readable type and paginate long tables."""

    def __init__(self, title, page_label):
        self.title = title
        self.page_label = page_label
        self.pages = []
        self.commands = []
        self.y = 0
        self.new_page()

    def text(self, x, y, value, size=9, bold=False, color="0.14 0.23 0.27"):
        encoded = str(value).encode("cp1252", errors="replace").hex()
        self.commands.append(f"BT {color} rg /F{2 if bold else 1} {size} Tf 1 0 0 1 {x} {y} Tm <{encoded}> Tj ET")

    def box(self, x, y, width, height, color):
        self.commands.append(f"{color} rg 0.79 0.83 0.85 RG {x} {y} {width} {height} re B")

    def new_page(self):
        if self.commands:
            self.finish_page()
        self.text(42, 807, "VerbrauchsMonitor", 19, True)
        self.text(42, 790, self.title, 10)
        self.y = 776

    def finish_page(self):
        self.text(42, 28, f"VerbrauchsMonitor · {self.title}", 8)
        self.text(502, 28, f"{self.page_label} {len(self.pages) + 1}", 8)
        self.pages.append("\n".join(self.commands).encode("ascii"))
        self.commands = []

    def ensure(self, height):
        if self.y - height < 53:
            self.new_page()

    def metadata(self, fields):
        for left, right in zip(fields[::2], fields[1::2], strict=True):
            cells = [(label, [str(value or "–").replace("\n", " ")]) for label, value in (left, right)]
            height = 17 + 10 * max(len(lines) for _, lines in cells)
            self.ensure(height)
            for x, (label, lines) in zip((42, 297), cells, strict=True):
                self.box(x, self.y - height, 255, height, "0.95 0.96 0.96")
                self.text(x + 10, self.y - 10, label, 8, True)
                for index, value in enumerate(lines):
                    self.text(x + 10, self.y - 21 - 10 * index, value, self.single_line_size(value, 249))
            self.y -= height
        self.y -= 7

    @staticmethod
    def text_units(value):
        """Fit dates and calculation strings to a fixed cell without wrapping."""
        narrow = " .,;:/|!ilI'"
        return sum(0.31 if char in narrow else 0.57 if char.isdigit() else
                    1.05 if char in "WMwm@%&—…ÆæŒœ" else 0.8 if char.isupper() else 0.67
                    for char in str(value))
    @classmethod
    def single_line_size(cls, value, width, max_size=9):
        return floor(100 * min(max_size, (width - 14) / max(1, cls.text_units(value)))) / 100

    @classmethod
    def fit_columns(cls, widths, headings, rows):
        """Reallocate available width before reducing font size; retain the page width."""
        minimum = [max(35, 14 + 8 * max(cls.text_units(str(row[i])) for row in [headings, *rows])) for i in range(len(widths))]
        total = sum(widths)
        if sum(minimum) >= total:
            scale = (total - 14 * len(widths)) / sum(v - 14 for v in minimum)
            fitted = [14 + (v - 14) * scale for v in minimum]
        else:
            surplus = total - sum(minimum)
            weights = [max(0, width - required) for width, required in zip(widths, minimum)]
            fitted = [required + surplus * (weight / sum(weights) if sum(weights) else 1 / len(widths)) for required, weight in zip(minimum, weights)]
        result = [round(v, 2) for v in fitted[:-1]]
        return (*result, round(total - sum(result), 2))

    def table(self, title, headings, widths, rows, nowrap=()):
        rows = [tuple(str(value).replace("\n", " ") for value in row) for row in rows]
        # Preserve the payment/result alignment (fixed 373/137 split).
        if len(widths) > 2:
            widths = self.fit_columns(widths, headings, rows)
        def row_height(values):
            return 15

        def row(values, header=False):
            height = row_height(values)
            x = 42
            for width, value in zip(widths, values, strict=True):
                self.box(x, self.y - height, width, height, "0.91 0.94 0.95" if header else "1 1 1")
                size = self.single_line_size(value, width)
                self.text(x + 7, self.y - 10, value, size, header)
                x += width
            self.y -= height

        def heading():
            self.text(42, self.y - 10, title, 10, True)
            self.y -= 15
            row(headings, True)

        self.ensure(15 + row_height(headings) + (row_height(rows[0]) if rows else 0))
        heading()
        for values in rows:
            # Keep space for the next row and repeat the table heading
            # when a row moves to a continuation page.
            needed = row_height(values)
            if self.y - needed < 53:
                self.new_page()
                heading()
            row(values)
        self.y -= 7

    def result(self, label, value, positive):
        self.ensure(30)
        self.box(42, self.y - 25, 510, 25, "0.90 0.95 0.91" if positive else "0.97 0.94 0.88")
        self.text(52, self.y - 17, label, 11, True)
        self.text(42 + 373 + 7, self.y - 17, value, self.single_line_size(value, 137, 13), True)
        self.y -= 32


def settlement_document_pdf(archive, german):
    """Render the approved tables from frozen inputs and posted results."""
    def t(de, en):
        return de if german else en

    def d(value):
        if not value:
            return "–"
        day = date.fromisoformat(str(value)[:10])
        return day.strftime("%d.%m.%Y") if german else day.isoformat()

    def number(value, digits):
        result = f"{Decimal(value):,.{digits}f}"
        return result.translate(str.maketrans(",.", ".,")) if german else result

    def money(value):
        return f"{number(value, 2)} €"

    def energy(value):
        return f"{number(value, 3)} kWh"

    def tax(gross, rate):
        net = (gross / (1 + Decimal(rate) / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return net, gross - net

    title = (t("Jahresabrechnung", "Annual settlement") if archive["settlement_type"] == "annual"
             else t("Zwischenabrechnung", "Interim settlement"))
    layout = SettlementLayout(title, t("Seite", "Page"))
    contract = archive.get("contract_snapshot", {})
    period = f'{d(archive["period_start"])} – {d(archive["period_end"])}'
    recipient = archive.get("recipient_snapshot") or {}
    layout.metadata([
        (t("Vertrag", "Contract"), archive.get("contract_name") or contract.get("name")),
        (t("Abrechnungszeitraum", "Settlement period"), period),
        (t("Abrechnungsempfänger", "Recipient"), " · ".join(
            value for key in ("name", "address") if (value := recipient.get(key))
        ) or t("Nicht hinterlegt", "Not on file")),
        (t("Abrechnungsdatum", "Settlement date"), d(archive.get("created_at"))),
        (t("Vertragsnummer", "Contract number"), contract.get("contract_number")),
        (t("Vertragspartner", "Contract partner"), contract.get("provider")),
        (t("Abrechnungsart", "Settlement type"), title),
        (t("Abrechnungsnummer", "Settlement number"), archive.get("settlement_number") or archive.get("id")),
    ])
    meters = {str(meter["id"]): meter for meter in archive.get("meters_snapshot", [])}
    result = archive["result_snapshot"]
    tariffs = sorted(archive.get("tariffs_snapshot") or [], key=lambda item: item["effective_from"])
    for direction, direction_name in (("consumption", t("Verbrauch", "Consumption")),
                                      ("feed_in", t("Einspeisung", "Feed-in"))):
        lines = [line for line in result["lines"] if line["direction"] == direction]
        if not lines:
            continue
        feed_in = direction == "feed_in"
        reading_rows, cost_rows, payment_rows = [], [], []
        totals = [Decimal(0), Decimal(0), Decimal(0)]
        total_kwh = sum(Decimal(line["energy_kwh"]) for line in lines)
        paid = sum(Decimal(line["advances"]) + Decimal(line["payments"]) + Decimal(line["corrections"]) for line in lines)
        for line in lines:
            meter = meters.get(str(line["meter_id"]), {})
            meter_number = meter.get("meter_number")
            exchanges = [part for part in archive.get("physical_meter_periods_snapshot", [])
                         if str(part.get("meter_id")) == str(line["meter_id"])
                         and part.get("direction") == direction and part.get("removed_at")]
            meter_label = (line["meter_name"] if exchanges or not meter_number else meter_number)
            # New archives contain canonical physical rows. Older immutable
            # reports retain their original rendering and financial results.
            for physical in line.get("physical_readings", []):
                reading_rows.append((physical["meter_number"] or "–", f'{d(physical["start"])} – {d(physical["end"])}',
                                     energy(physical["opening"]), energy(physical["closing"]), energy(physical["energy_kwh"])))
            for part in line["intervals"]:
                part_period = f'{d(part["start"])} – {d(part["end"])}'
                if not line.get("physical_readings"):
                    reading_rows.append((meter_label, part_period, energy(part["opening"]),
                                         energy(part["closing"]), energy(part["energy_kwh"])))
                charges = [(t("Vergütung", "Remuneration") if feed_in else t("Arbeitspreis", "Energy charge"),
                            f'{energy(part["energy_kwh"])} × {number(Decimal(part["gross_ct_kwh"]) / 100, 4)} €/kWh',
                            part["energy_amount"])]
                if not feed_in:
                    tariff = next((item for item in reversed(tariffs)
                                   if item["effective_from"] <= part["start"]), contract)
                    annual = gross_decimal_from_net(tariff.get("base_price_net"), part["vat_rate"])
                    base_text = part_period if annual is None else (
                        f'{part_period} · {money(annual / 12)}/{t("Monat", "month")}'
                    )
                    charges.append((t("Grundpreis", "Base charge"), base_text, part["base_amount"]))
                for name, calculation, amount in charges:
                    gross = Decimal(amount)
                    net, vat = tax(gross, part["vat_rate"])
                    cost_rows.append((name, calculation, money(net),
                                      f'{money(vat)} ({number(part["vat_rate"], 1)} %)', money(gross)))
                    for index, value in enumerate((net, vat, gross)):
                        totals[index] += value
            for key, de, en in (
                ("advances", "Erhaltene Abschläge" if feed_in else "Geleistete Abschläge", "Received advances" if feed_in else "Paid advances"),
                ("payments", "Sonderzahlungen", "Additional payments"),
                ("credits", "Gutschriften", "Credits"), ("charges", "Zusatzkosten", "Other charges"),
                ("corrections", "Korrekturen", "Corrections"),
            ):
                amount = Decimal(line[key])
                if amount or key == "advances":
                    label = f"{line['meter_name']} · {t(de, en)}" if len(lines) > 1 else t(de, en)
                    groups = line.get("advance_groups", []) if key == "advances" else []
                    if groups and sum(Decimal(str(group["total"])) for group in groups) == amount:
                        for group in groups:
                            period_label = settlement_month_label(group["from_month"], german)
                            if group["to_month"] != group["from_month"]:
                                period_label += " – " + settlement_month_label(group["to_month"], german)
                            detail = f' ({group["count"]} × {money(group["monthly_amount"])})' if group["count"] > 1 else ""
                            payment_rows.append((f"{label}: {period_label}{detail}", money(group["total"])))
                    else:
                        payment_rows.append((label, money(amount)))
        balance = Decimal(result["balances"][direction])
        balance_label = (t("Guthaben", "Credit") if balance > 0 else
                         t("Nachzahlung", "Amount due") if balance < 0 else t("Ausgeglichen", "Settled"))
        cost_label = t("Gesamtvergütung", "Total remuneration") if feed_in else t("Gesamtkosten", "Total costs")
        cost_rows.append((cost_label, "", *map(money, totals)))
        layout.table(f'1. {t("Zähler", "Meters")} · {direction_name}', (
            t("Zählernummer", "Meter number"), t("Zeitraum", "Period"), t("Anfangsstand", "Opening"),
            (t("Endstand", "Closing") if archive["settlement_type"] == "annual" else t("Stand zum Stichtag", "Reading at cutoff")), direction_name), (89, 140, 91, 99, 91), reading_rows, nowrap=(1, 3))
        layout.table(f'2. {t("Kostenberechnung", "Cost calculation")} · {direction_name}', (
            t("Position", "Item"), t("Berechnung", "Calculation"), t("Netto", "Net"), t("MwSt.", "VAT"),
            t("Brutto", "Gross")), (83, 190, 72, 93, 72), cost_rows, nowrap=(1,))
        layout.table(f'3. {t("Zahlungen und Abrechnungsergebnis", "Payments and settlement result")} · {direction_name}',
                     (t("Beschreibung", "Description"), t("Betrag", "Amount")), (373, 137),
                     [(f'{cost_label} {t("brutto", "gross")}', money(totals[2])), *payment_rows,
                      (t("Gesamtzahlungen", "Total payments"), money(paid))])
        layout.result(balance_label, f"+{money(balance)}" if balance > 0 else money(balance), balance >= 0)
        layout.table(f'4. {t("Zusammenfassung", "Summary")} · {direction_name}',
                     (t("Position", "Item"), t("Wert", "Value")), (360, 150), [
                         (t("Abrechnungszeitraum", "Settlement period"), period),
                         (direction_name, energy(total_kwh)),
                         (cost_label, money(totals[2])),
                         (t("Bereits erhalten inkl. Korrekturen", "Already received incl. corrections") if feed_in else
                          t("Bereits geleistet inkl. Korrekturen", "Already paid incl. corrections"), money(paid)),
                         (balance_label, money(balance)),
                     ])
    layout.finish_page()
    return write_settlement_pdf(layout.pages)

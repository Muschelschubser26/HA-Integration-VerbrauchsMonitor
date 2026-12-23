"""A4 settlement document based on the approved VerbrauchsMonitor sample."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import floor
import re

from .pricing import gross_decimal_from_net
from .settlement_report import settlement_month_label, write_settlement_pdf

# PDF Standard 14 Helvetica advance widths in WinAnsi encoding, in 1/1000 em.
# Store the metrics locally; runtime needs no PDF/font package.
_HELVETICA_WIDTHS = ((0, 0, 0, 0, 0, 0, 0, 0, 0, 260, 0, 0, 0, 260, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 0, 556, 1000, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 1000, 611, 1000, 1000, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 1000, 500, 667, 278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611, 667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278, 556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500), (0, 0, 0, 0, 0, 0, 0, 0, 0, 260, 0, 0, 0, 260, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 0, 556, 1000, 278, 556, 500, 1000, 556, 556, 333, 1000, 667, 333, 1000, 1000, 611, 1000, 1000, 278, 278, 500, 500, 350, 556, 1000, 333, 1000, 556, 333, 944, 1000, 500, 667, 278, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 611, 556, 278, 333, 333, 365, 556, 834, 834, 834, 611, 722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 556, 556, 556, 556, 556, 278, 278, 278, 278, 611, 611, 611, 611, 611, 611, 611, 584, 611, 611, 611, 611, 611, 556, 611, 556))


def _pdf_width(text, size=9, bold=False):
    return sum(_HELVETICA_WIDTHS[int(bold)][b] for b in str(text).encode("cp1252",errors="replace"))*size/1000


def _wrap_v6(value,width,size=9,bold=False,padding=7):
    """Wrap between words at their actual glyph widths; keep units and dates together."""
    text=str(value).replace("\n"," ")
    text=re.sub(r"(\d) (€/kWh|€|kWh|%)(?=\s|$|/|\*)",lambda m:m[1]+"\u00a0"+m[2],text)
    text=re.sub(r"(\d{2}\.\d{2}\.\d{4}) – (\d{2}\.\d{2}\.\d{4})",lambda m:m[1]+"\u00a0–\u00a0"+m[2],text)
    lines=[];line=""
    for word in text.split(" "):
        if not word:continue
        candidate=(line+" "+word).strip()
        if line and _pdf_width(candidate,size,bold)>width-2*padding:
            lines.append(line);line=word
        else:line=candidate
    if line:lines.append(line)
    return lines or [""]


class SettlementLayout:
    """Compact A4 layout; retain readable type and paginate long tables."""

    def __init__(self, title, page_label, *, disclaimer=False, fixed_type=False, adaptive_columns=False, grid=None, planning=None, modern=False, v6=False, v7=False):
        self.v6 = v6
        self.v7 = v7
        self.modern = modern
        self.fixed_type = fixed_type
        self.adaptive_columns = adaptive_columns
        self.grid = grid
        self.planning = planning
        self.title = title
        self.header_title = title + ("*" if disclaimer else "")
        self.page_label = page_label
        self.pages = []
        self.commands = []
        self.y = 0
        self.new_page()

    def text(self, x, y, value, size=9, bold=False, color="0.14 0.23 0.27"):
        encoded = str(value).encode("cp1252", errors="replace").hex()
        self.commands.append(f"BT {color} rg /F{2 if bold else 1} {size} Tf 1 0 0 1 {x} {y} Tm <{encoded}> Tj ET")

    def box(self, x, y, width, height, color):
        self.commands.append(f"{color} rg 0.79 0.83 0.85 RG {x} {y} {width} {height} re {'f' if self.modern else 'B'}")

    def new_page(self):
        if self.commands:
            self.finish_page()
        self.text(42, 807, "VerbrauchsMonitor", 19, True)
        self.text(42, 790, self.header_title, 10)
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
        if self.v6:
            pairs=[]
            for left,right in zip(fields[::2],fields[1::2],strict=True):
                cells=[(label,_wrap_v6(value or "–",255,padding=10)) for label,value in (left,right)]
                pairs.append((cells,19+11*max(len(lines) for _,lines in cells)))
            height=sum(h for _,h in pairs)+10
            self.ensure(height)
            top=self.y
            self.box(42,top-height,510,height,"0.92 0.94 0.95")
            self.commands.append(f"0.70 0.77 0.79 RG 0.6 w 42 {top-height} 510 {height} re S 297 {top-height} m 297 {top} l S")
            y=top-5
            for cells,h in pairs:
                for x,(label,lines) in zip((42,297),cells,strict=True):
                    if not label:continue
                    self.text(x+10,y-10,label,8,True)
                    for i,line in enumerate(lines):
                        self.text(x+10,y-21-11*i,line,min(9,235*9/max(1,_pdf_width(line,9))))
                y-=h
            self.y=top-height-10
            return
        for left, right in zip(fields[::2], fields[1::2], strict=True):
            cells = [(label, self.wrap_modern(value or "–", 255, 9) if self.modern else self.wrap(value or "–", 255, 9) if self.fixed_type else [str(value or "–").replace("\n", " ")]) for label, value in (left, right)]
            height = 17 + 10 * max(len(lines) for _, lines in cells)
            self.ensure(height)
            for x, (label, lines) in zip((42, 297), cells, strict=True):
                if not label:
                    continue
                self.box(x, self.y - height, 255, height, "0.95 0.96 0.96")
                self.text(x + 10, self.y - 10, label, self.single_line_size(label,245,8) if self.modern else 8, True)
                for index, value in enumerate(lines):
                    self.text(x + 10, self.y - 21 - 10 * index, value, self.single_line_size(value, 249) if self.modern else 9 if self.fixed_type else self.single_line_size(value, 249))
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

    @staticmethod
    def numeric_cell(value):
        """Recognize formatted energy and money cells, including VAT."""
        return bool(re.fullmatch(r'[+−-]?[\d.,]+(?:[ ](?:€|kWh|%))?(?: \([\d.,]+ %\))?', value))

    @classmethod
    def fit_wrapped_columns(cls, widths, headings, rows):
        """Reserve room for complete words and identifiers at the fixed 9 pt size.

        Preserve the table width and distribute surplus towards the original
        proportions. Only pathological tokens wider than the available page
        may require character wrapping; no text is truncated.
        """
        total = sum(widths)
        minimum = []
        for i in range(len(widths)):
            tokens = [word for row in (headings, *rows) for word in str(row[i]).split()]
            # Keep monetary and energy values together, including units and
            # the VAT percentage. Do not trade readable figures for label width.
            tokens.extend(str(row[i]) for row in rows if cls.numeric_cell(str(row[i])))
            minimum.append(max(35, 14.1 + 9 * max(map(cls.text_units, tokens), default=0)))
        if sum(minimum) > total:
            # Keep reasonable widths for the other columns even if one token
            # cannot fit. This is the exceptional fallback for oversized data.
            scale = (total - 14 * len(widths)) / sum(v - 14 for v in minimum)
            fitted = [14 + (v - 14) * scale for v in minimum]
        else:
            surplus = total - sum(minimum)
            weights = [max(0, width - required) for width, required in zip(widths, minimum)]
            fitted = [required + surplus * (weight / sum(weights) if sum(weights) else 1 / len(widths))
                      for required, weight in zip(minimum, weights)]
        result = [round(v, 2) for v in fitted[:-1]]
        return (*result, round(total - sum(result), 2))

    @classmethod
    def wrap(cls, value, width, size=9):
        """Wrap without shrinking type, even for long unbroken identifiers.

        Use a conservative Helvetica width estimate so every line fits.
        Whitespace boundaries are preferred; no character is discarded.
        """
        capacity = max(1, (width - 14) / size)
        lines = []
        for paragraph in str(value).splitlines() or ['']:
            line = ''
            for word in paragraph.split():
                candidate = (line + ' ' + word).strip()
                if cls.text_units(candidate) <= capacity:
                    line = candidate
                    continue
                if line:
                    lines.append(line)
                    line = ''
                for char in word:
                    if line and cls.text_units(line + char) > capacity:
                        lines.append(line)
                        line = ''
                    line += char
            lines.append(line)
        return lines or ['']

    @classmethod
    def wrap_modern(cls,value,width,size=9):
        """Keep words and numeric/unit pairs intact; shrink only a too-wide line."""
        tokens=str(value)
        tokens=re.sub(r"(\d) (€/kWh|€|kWh|%)(?=\s|$|/|\*)",lambda m:m[1]+"\u00a0"+m[2],tokens)
        words=tokens.replace("\n"," ").split(" ")
        lines=[];line=""
        for word in words:
            if not word:continue
            candidate=(line+" "+word).strip()
            if line and cls.text_units(candidate)*size>width-14:
                lines.append(line);line=word
            else:
                line=candidate
        if line:lines.append(line)
        return lines or [""]

    def paragraph(self,value,color="0.29 0.34 0.38"):
        lines=_wrap_v6(value,510,padding=0) if self.v6 else self.wrap_modern(value,510)
        self.ensure(12*len(lines)+5)
        for line in lines:
            self.text(42,self.y-9,line,9 if self.v6 else self.single_line_size(line,524),color=color)
            self.y-=12
        self.y-=5

    def table(self, title, headings, widths, rows, nowrap=()):
        rows = [tuple(str(value).replace("\n", " ") for value in row) for row in rows]
        # R0283 documents share a grid calculated from the complete document.
        if self.planning is not None:
            self.planning.append((tuple(headings),[r for r in rows if len(r)==len(widths)],tuple(widths)))
        if self.v7:
            # One immutable coordinate grid for every table, including totals.
            widths={1:(510,),2:(400,110),3:(235,165,110),
                    4:(85,230,85,110),5:(85,150,80,85,110)}.get(len(widths),widths)
        elif self.v6:
            widths=tuple(widths)
        elif self.grid is not None:
            a,b,c,d,e=self.grid
            widths={1:(510,),2:(a+b+c+d,e),3:(a+b,c+d,e),4:(a,b+c,d,e),5:self.grid}.get(len(widths),widths)
        elif len(widths) > 2 and self.adaptive_columns:
            widths = self.fit_wrapped_columns(widths, headings, [r for r in rows if len(r)==len(widths)])
        elif len(widths) > 2 and not self.fixed_type:
            widths = self.fit_columns(widths, headings, rows)
        def cell_lines(values):
            if self.v6:
                if len(values)==1 and len(widths)>1:
                    return [_wrap_v6(values[0],sum(widths),bold=True)]
                return [_wrap_v6(v,w) for v,w in zip(values,widths,strict=True)]
            if self.modern:
                if len(values)==1 and len(widths)>1:
                    return [self.wrap_modern(values[0],sum(widths))]
                return [[value] if self.numeric_cell(value) else self.wrap_modern(value,width) for width,value in zip(widths,values,strict=True)]
            return [self.wrap(value, width) for width, value in zip(widths, values, strict=True)]

        def row_height(values):
            return 6 + 11 * max(map(len, cell_lines(values))) if self.fixed_type else 15

        def row(values, header=False):
            height = row_height(values)
            x = 42
            wrapped = cell_lines(values) if self.fixed_type else [[v] for v in values]
            group=self.modern and len(values)==1 and len(widths)>1
            row_widths=(sum(widths),) if group else widths
            for width, value, lines in zip(row_widths, values, wrapped, strict=True):
                self.box(x, self.y - height, width, height, "0.91 0.94 0.95" if header or group else "1 1 1")
                if self.v6:
                    self.commands.append(f"0.70 0.77 0.79 RG 0.6 w {x} {self.y-height} {width} {height} re S")
                size = 9 if self.fixed_type else self.single_line_size(value, width)
                numeric = not header and self.numeric_cell(value)
                for i, line in enumerate(lines):
                    left = x + 7
                    if self.fixed_type and numeric:
                        # Font metrics are approximate, but the conservative width is bounded.
                        left = max(left, x + width - 7 - self.text_units(line) * size)
                    line_size=(min(9,9*(width-14)/max(1,_pdf_width(line,9,header or group))) if self.v6 else self.single_line_size(line,width) if self.modern else size)
                    if self.modern and numeric:
                        left=max(x+7,x+width-7-(_pdf_width(line,line_size) if self.v6 else self.text_units(line)*line_size))
                    baseline=self.y - 11 - 11 * i if self.fixed_type else self.y - 10
                    if self.modern and line.endswith("*"):
                        marker="**" if line.endswith("**") else "*"
                        content=line[:-len(marker)]
                        self.text(left,baseline,content,line_size,header or group)
                        self.text(left+(_pdf_width(content,line_size,header or group) if self.v6 else self.text_units(content)*line_size),baseline,marker,line_size,False,"0.55 0.55 0.55")
                    else:
                        self.text(left,baseline,line,line_size,header or group)
                x += width
            if self.modern and not self.v6:
                self.commands.append(f"0.79 0.83 0.85 RG 42 {self.y-height} m 552 {self.y-height} l S")
            self.y -= height

        def heading():
            self.text(42, self.y - 10, title, 10, True)
            self.y -= 15
            row(headings, True)

        first_height = row_height(rows[0]) if rows else 0
        if self.v7 and len(rows)>1 and len(rows[0])==1 and len(widths)>1:
            first_height += row_height(rows[1])
        self.ensure(15 + row_height(headings) + first_height)
        heading()
        current_group=None
        for index,values in enumerate(rows):
            # Keep space for the next row and repeat the table heading
            # when a row moves to a continuation page.
            needed = row_height(values)
            is_group=self.modern and len(values)==1 and len(widths)>1
            if is_group and index+1<len(rows):
                needed+=row_height(rows[index+1])
            if self.y - needed < 53:
                self.new_page()
                heading()
                if current_group is not None and not is_group:
                    row(current_group)
            row(values)
            if is_group:
                current_group=values
            elif not any(values[1:2]):
                current_group=None
        self.y -= 7

    def result(self, label, value, positive):
        self.ensure(30)
        self.box(42, self.y - 25, 510, 25, "0.90 0.95 0.91" if positive else "0.97 0.94 0.88")
        self.text(52, self.y - 17, label, 11, True)
        if self.v7:
            self.commands.append(f"0.70 0.77 0.79 RG 0.6 w 42 {self.y-25} 510 25 re S 442 {self.y-25} m 442 {self.y} l S")
            size=min(13,13*96/max(1,_pdf_width(value,13,True)))
            self.text(545-_pdf_width(value,size,True), self.y - 17, value, size, True)
        else:
            size=self.single_line_size(value, 137, 13)
            self.text(max(42+373+7,552-7-self.text_units(value)*size) if self.grid else 42+373+7, self.y - 17, value, size, True)
        self.y -= 32


def settlement_document_pdf(archive, german):
    """Render old immutable layouts verbatim and use a shared grid for new ones."""
    if archive.get('pdf_layout_version',1) < 4 or archive.get('pdf_layout_version',1)>=6:
        return _render_settlement_document(archive,german)
    plan=[]
    _render_settlement_document(archive,german,planning=plan)
    # The value column stays aligned with all totals. Determine the remaining
    # widths once using the union of the five-column headings and contents.
    headings,rows=[],[]
    for head,values,widths in plan:
        if len(widths)==5:
            rows.extend([tuple(head[:4]), *(tuple(row[:4]) for row in values)])
    if not rows:
        rows=[('', '', '', '')]
    left=SettlementLayout.fit_wrapped_columns((91,130,76,76),rows[0],rows[1:])
    return _render_settlement_document(archive,german,grid=(*left,137))


def _render_settlement_document(archive,german,*,planning=None,grid=None):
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

    modern=archive.get("pdf_layout_version",1)>=5
    v6=archive.get("pdf_layout_version",1)>=6
    v7=archive.get("pdf_layout_version",1)>=7
    def location_label(directions):
        if set(directions)=={"feed_in","consumption"}:
            return t("Verbrauchs-/Einspeisestelle","Consumption/feed-in location")
        return t("Einspeisestelle","Feed-in location") if directions==["feed_in"] else t("Verbrauchsstelle","Consumption location")

    if archive.get("settlement_type") == "historical":
        from .historical_statement import display_rows, status_text
        contract = archive["contract_snapshot"]
        layout = SettlementLayout(t("Historische Abrechnung", "Historical statement"), t("Seite", "Page"), fixed_type=True, modern=v6, v6=v6, v7=v7)
        metadata = [(t("Vertrag", "Contract"), archive["contract_name"]), (t("Zeitraum", "Period"), f'{d(archive["period_start"])} – {d(archive["period_end"])}')]
        if contract.get("service_location"):
            location_label = t("Einspeisestelle", "Feed-in location") if contract.get("primary_billing_type") == "feed_in" else t("Verbrauchsstelle", "Service location")
            metadata.extend([(t("Vertragsnummer", "Contract number"), contract.get("contract_number")), (location_label, contract["service_location"])])
        if v6 and len(metadata)%2:metadata.append(("",""))
        layout.metadata(metadata)
        layout.table(t("Nachträglich erfasste Angaben", "Retrospectively entered information"), (t("Angabe", "Item"), t("Wert", "Value")), (255,255), display_rows(archive, german))
        layout.table(t("Hinweis", "Notice"), (t("Vollständigkeit", "Completeness"),), (510,), [(status_text(archive,german),)])
        layout.finish_page()
        return write_settlement_pdf(layout.pages)

    title = (t("Jahresabrechnung", "Annual settlement") if archive["settlement_type"] == "annual"
             else t("Zwischenabrechnung", "Interim settlement"))
    physical_selection = archive.get('physical_selection_snapshot')
    selection = physical_selection or archive.get('meter_selection_snapshot')
    if not modern and physical_selection and physical_selection.get('version') == 3:
        title += t(' – ausgewählte Messregister', ' – selected registers')
    elif selection and not modern:
        title += t(' – ausgewählte Stromzähler', ' – selected meters')
    from .settlement_lifecycle import status_label
    state = status_label(archive, german)
    if state:
        title += ' – ' + state
    disclaimer = archive.get("settlement_type") == "interim" and archive.get("preview_disclaimer_version") in (1,2)
    layout = SettlementLayout(title, t("Seite", "Page"), disclaimer=disclaimer,
                              fixed_type=archive.get("pdf_layout_version", 1) >= 2,
                              adaptive_columns=archive.get("pdf_layout_version", 1) >= 3, grid=grid, planning=planning, modern=modern, v6=v6, v7=v7)
    contract = archive.get("contract_snapshot", {})
    period = f'{d(archive["period_start"])} – {d(archive["period_end"])}'
    if archive.get("accounting_as_of"):
        from datetime import datetime
        cutoff = datetime.fromisoformat(archive["accounting_as_of"])
        period += (f' ({t("Stand:", "As of:")} {cutoff:%H:%M}{t(" Uhr","")})' if modern
                   else f' ({t("Stand", "as of")} {cutoff:%H:%M:%S} {cutoff:%z})')
    recipient = archive.get("recipient_snapshot") or {}
    metadata = [
        (t("Vertrag", "Contract"), archive.get("contract_name") or contract.get("name")),
        (t("Abrechnungszeitraum", "Settlement period"), period),
        (t("Abrechnungsempfänger", "Recipient"), " · ".join(
            value for key in ("name", "address") if (value := recipient.get(key))
        ) or t("Nicht hinterlegt", "Not on file")),
        (t("Abrechnungsdatum", "Settlement date"), d(archive.get("created_at"))),
        (t("Vertragsnummer", "Contract number"), contract.get("contract_number")),
        (t("Vertragspartner", "Contract partner"), contract.get("provider")),
        (t("Abrechnungsart", "Settlement type"), title),
        (t("Abrechnungsnummer", "Settlement number"), archive.get("settlement_number") or (archive.get("id") if archive.get("pdf_layout_version", 1) < 4 else None)),
    ]
    if modern:
        from .settlement_directions import document_directions
        metadata[2]=(location_label(document_directions(archive)),contract.get("service_location"))
        metadata.pop(6) # document type is already in the header
        if len(metadata)%2:metadata.append(("",""))
    elif contract.get("service_location"):
        from .settlement_directions import document_directions
        is_feed_in = document_directions(archive) == ["feed_in"]
        metadata.insert(5, (t("Einspeisestelle", "Feed-in location") if is_feed_in else t("Verbrauchsstelle", "Consumption location"), contract["service_location"]))
        metadata.append(("", ""))
    if selection:
        register_selection = physical_selection and physical_selection.get('version') == 3
        selected_count = (sum(len(physical_selection['scope']['units'][key]['segments']) for key in selection['selected'])
                          if register_selection else len(physical_selection['selected']) if physical_selection else len(archive['meters_snapshot']))
        metadata.extend([(t('Auswahleinheiten (Vertrag)', 'Selection units (contract)') if register_selection else t('Ausgewählte Stromzähler (Vertrag)', 'Selected meters (contract)'),
                         t(f"{len(selection['selected'])} von {selection['total']}", f"{len(selection['selected'])} of {selection['total']}")),
                         (t('Messregister in dieser Abrechnung', 'Registers in this statement') if register_selection else t('Anzahl Zähler in dieser Abrechnung', 'Number of meters in this statement') if modern else t('Zähler in dieser Abrechnung', 'Meters in this statement'), str(selected_count))])
    if archive.get('replaces_settlement_number'):
        metadata.extend([(t('Ursprüngliche Abrechnung', 'Original settlement'), archive['replaces_settlement_number']),
                         (t('Verfahren', 'Procedure'), t('Aufteilung', 'Split') if archive.get('split_boundary_snapshot') else t('Ersatzabrechnung', 'Replacement'))])
    if modern and not selection:
        metadata.extend([(t("Anzahl Zähler in dieser Abrechnung","Number of meters in this statement"),str(len(archive.get("meters_snapshot",[])))),("","")])
    if v6:
        # Preserve evidence-specific additional fields, but not duplicate selection counts.
        left=[metadata[0],metadata[2],metadata[4],(t("Abrechnungsnummer","Settlement number"),archive.get("settlement_number"))]
        right=[metadata[1],metadata[3],metadata[5],(t("Anzahl Zähler in dieser Abrechnung","Number of meters in this statement"),str(len(archive.get("meters_snapshot",[]))) if not selection or register_selection else str(selected_count))]
        metadata=[value for pair in zip(left,right) for value in pair]
        if selection:
            metadata.extend([(t("Auswahleinheiten (Vertrag)", "Selection units (contract)"), f"{len(selection['selected'])} / {selection['total']}"),
                             (t("Messregister in dieser Abrechnung", "Registers in this statement"), str(selected_count)) if register_selection else ("","")])
        if archive.get("replaces_settlement_number"):
            metadata.extend([(t("Ursprüngliche Abrechnung","Original settlement"),archive["replaces_settlement_number"]),(t("Verfahren","Procedure"),t("Aufteilung","Split") if archive.get("split_boundary_snapshot") else t("Ersatzabrechnung","Replacement"))])
    layout.metadata(metadata)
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
        from .ledger import financial_display_totals
        financial = financial_display_totals(lines)
        paid = financial['payment_total']
        # Old frozen archives retain their original presentation. New reports
        # distinguish gross tariff totals from additional ledger charges.
        canonical_totals = archive.get('financial_display_version', 1) >= 2 and archive.get('billing_policy_version', 1) >= 2
        marks=set()
        grouped={}
        def add_cost(meter_name,meter_num,kind,position,calc,net,vat,gross,rate):
            tax_label=number(rate,1) if not modern else number(rate,6).rstrip("0").rstrip(",.")
            row=(position,calc,money(net),f'{money(vat)} ({tax_label} %)',money(gross))
            if modern:
                grouped.setdefault((meter_name,meter_num or "–"),[]).append((kind,row))
            else:
                cost_rows.append(row)

        def tariff_amount(tariff,key,vat,gross_value,divisor,formatter):
            if not modern:return formatter(gross_value/divisor)
            # Old histories lack the original entry basis; present the
            # actual gross calculation rather than guessing that provenance.
            basis=tariff.get("price_basis",{})
            is_gross=basis.get(key,True)
            value=gross_value if is_gross else Decimal(str(tariff.get(key,0)))
            mark="**" if is_gross else "*"
            marks.add(mark)
            return formatter(value/divisor)+mark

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
                tariff = next((item for item in reversed(tariffs)
                               if item["effective_from"] <= part["start"]),contract)
                energy_key="feed_in_price_net" if feed_in else "purchase_price_net"
                rate=tariff_amount(tariff,energy_key,part["vat_rate"],Decimal(part["gross_ct_kwh"]),Decimal(100),
                    lambda v:number(v,6 if modern else 4)+" €/kWh")
                charges = [(t("Vergütung", "Remuneration") if feed_in else t("Arbeitspreis", "Energy charge"),
                            f'{energy(part["energy_kwh"])} × {rate}',
                            part["energy_amount"])]
                if (not feed_in or (modern and Decimal(part["base_amount"]))) and "physical_base_charges" not in line:
                    tariff = next((item for item in reversed(tariffs)
                                   if item["effective_from"] <= part["start"]), contract)
                    base_key="feed_in_base_price_net" if feed_in else "base_price_net"
                    annual = gross_decimal_from_net(tariff.get(base_key), part["vat_rate"])
                    base_text = part_period if annual is None else (
                        f'{part_period} · {tariff_amount(tariff,base_key,part["vat_rate"],annual,Decimal(12),lambda v:money(v)+"/"+t("Monat","month"))}'
                    )
                    charges.append((t("Grundpreis", "Base charge"), base_text, part["base_amount"]))
                for index, (name, calculation, amount) in enumerate(charges):
                    rounding = part.get('split_energy_amount_rounding' if index == 0 else 'split_base_amount_rounding')
                    if rounding:
                        calculation += f' · {t("Rundung", "Rounding")} {money(Decimal(rounding))}'
                    gross = Decimal(amount)
                    net, vat = tax(gross, part["vat_rate"])
                    if archive.get("billing_policy_version", 1) >= 2 and not modern:
                        name = f'{line["meter_name"]} ({part.get("meter_number", meter_number) or "–"}) · {name}'
                    add_cost(line["meter_name"],part.get("meter_number",meter_number),1 if index==0 else 0,name,calculation,net,vat,gross,part["vat_rate"])
                    for index, value in enumerate((net, vat, gross)):
                        totals[index] += value
            for item in line.get("physical_base_charges", []):
                gross = Decimal(item["base_amount"])
                net, vat = tax(gross, item["vat_rate"])
                label = f'{line["meter_name"]} ({item["meter_number"] or "–"}) · {t("Grundpreis", "Base charge")}'
                calculation = f'{d(item["start"])} – {d(item["end"])} · {money(Decimal(item["annual_base_gross"]) / 12)}/{t("Monat", "month")}'
                if modern:
                    tariff=next((r for r in reversed(tariffs) if r["effective_from"]<=item["start"]),contract)
                    base_key="feed_in_base_price_net" if feed_in else "base_price_net"
                    calculation=f'{d(item["start"])} – {d(item["end"])} · '+tariff_amount(tariff,base_key,item["vat_rate"],Decimal(item["annual_base_gross"]),Decimal(12),lambda v:money(v)+"/"+t("Monat","month"))
                    label=t("Grundpreis","Base charge")
                add_cost(line["meter_name"],item["meter_number"],0,label,calculation,net,vat,gross,item["vat_rate"])
                for index, value in enumerate((net, vat, gross)):
                    totals[index] += value
            for key, de, en in (
                ("advances", "Erhaltene Abschläge" if feed_in else "Geleistete Abschläge", "Received advances" if feed_in else "Paid advances"),
                ("payments", "Sonderzahlungen", "Additional payments"),
                ("credits", "Gutschriften", "Credits"), ("charges", "Zusätzliche Vergütung" if feed_in and canonical_totals else "Zusatzkosten", "Additional remuneration" if feed_in and canonical_totals else "Other charges"),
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
        adjustment = result.get("contract_only_adjustments", {}).get(direction)
        unallocated = result.get("unallocated_booking_ids", {}).get(direction, [])
        if adjustment:
            for key, de, en in (("advances", "Historische Abschläge", "Historical advances"),
                    ("payments", "Historische Sonderzahlungen", "Historical additional payments"),
                    ("credits", "Historische Gutschriften", "Historical credits"),
                    ("charges", "Historische Zusatzkosten", "Historical other charges"),
                    ("corrections", "Historische Korrekturen", "Historical corrections")):
                if Decimal(adjustment[key]):
                    payment_rows.append((t(de, en) + t(" (ohne Zählerzuordnung)", " (without meter allocation)"), money(adjustment[key])))
            paid += sum(Decimal(adjustment[key]) for key in ("advances", "payments", "corrections"))
            excluded = Decimal(adjustment.get("excluded_shared_defaults", 0))
            if excluded:
                payment_rows.append((t("Mögliche Abschlagsüberschneidung (nicht zusätzlich gezählt)", "Possible overlapping advances (not counted twice)"), money(-excluded)))
                paid -= excluded
        balance = Decimal(result["balances"][direction])
        balance_label = (t("Guthaben", "Credit") if balance > 0 else
                         t("Nachzahlung", "Amount due") if balance < 0 else t("Ausgeglichen", "Settled"))
        if adjustment or unallocated:
            balance_label += t(" (vorläufig)", " (provisional)")
        cost_label = t("Gesamtvergütung", "Total remuneration") if feed_in else t("Gesamtkosten", "Total costs")
        has_charges = canonical_totals and bool(financial['charges'])
        tariff_label = (t('Tarifvergütung', 'Tariff remuneration') if feed_in else t('Tarifkosten', 'Tariff costs')) if has_charges else cost_label
        gross_total = financial['cost_total'] if canonical_totals else totals[2]
        if canonical_totals and totals[2] != financial['tariff_total']:
            raise ValueError('Frozen tariff total does not reconcile')
        if modern:
            for (name,num),items in grouped.items():
                cost_rows.append((f"{name} ({num})",))
                cost_rows.extend(row for _,row in sorted(items,key=lambda item:item[0]))
        cost_rows.append((tariff_label, "", *map(money, totals)))
        if v6 and len(reading_rows)>1:
            reading_rows.append((t("Gesamtverbrauch","Total consumption") if not feed_in else t("Gesamteinspeisung","Total feed-in"),"","","",energy(total_kwh)))
        layout.table(f'1. {t("Zähler", "Meters")} · {direction_name}', (
            t("Zählernummer", "Meter number"), t("Zeitraum", "Period"), t("Anfangsstand", "Opening"),
            (t("Endstand", "Closing") if archive["settlement_type"] == "annual" else t("Stand zum Stichtag", "Reading at cutoff")), direction_name), ((85,125,100,100,100) if v6 else (89, 140, 91, 99, 91)), reading_rows, nowrap=(1, 3))
        # Only corrected archives gain this documented evidence block; the
        # existing meter/cost/payment tables and original PDFs stay unchanged.
        proof = archive.get('register_epoch_snapshot') or {}
        events = [e for e in proof.get('events', []) if e['direction'] == direction]
        revised = proof.get('version') == 2 and any(str(s.get('id')) in proof['checked_segments'] and s.get('direction') == direction for s in archive.get('physical_meter_periods_snapshot', []))
        if events or revised:
            from .register_epochs import stamp
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(proof['timezone'])
            segments = {str(s['id']): s for s in archive.get('physical_meter_periods_snapshot', []) if s.get('id')}
            rows = [(t('Grund der Korrektur', 'Reason for correction') if i == 0 else '', part)
                    for i, part in enumerate(layout.wrap(proof['reason'], 350))]
            if revised:
                rows.append((t('Nachweiskorrektur', 'Evidence revision'), t('Frühere Nachweise bleiben im Archiv.', 'Earlier evidence remains archived.')))
                if not events:
                    rows.append((t('Widerruf', 'Retraction'), t('Keine gültigen Registerereignisse.', 'No effective register events.')))
            def exact(value):
                value = format(Decimal(value), 'f')
                return (value.replace('.', ',') if german else value) + ' kWh'
            for event in events:
                first = stamp(event['start_at']).astimezone(zone).isoformat(sep=' ', timespec='seconds')
                last = stamp(event['end_at']).astimezone(zone).isoformat(sep=' ', timespec='seconds')
                segment = segments[event['segment_id']]
                rows.append((t('Zählerreset', 'Register reset') if event['kind']=='reset' else t('Zählerüberlauf', 'Register rollover'),
                             f"{segment.get('physical_meter_number') or (event['segment_id'] if archive.get('pdf_layout_version',1)<4 else t('Zählernummer unbekannt','Meter number unknown'))} · {first}"))
                if first != last:
                    rows.append((t('Ende Nachweiszeitraum', 'Evidence interval end'), last))
                if archive.get('pdf_layout_version',1)<4:
                    rows.append((t('Register-ID', 'Register ID'), event['segment_id']))
                rows.append((t('Zählerstand vorher / danach', 'Reading before / after'), f"{exact(event['before'])} / {exact(event['after'])}"))
                if event['kind'] == 'rollover':
                    rows.append((t('Registerumfang / Überläufe', 'Modulus / rollovers'), f"{exact(event['modulus'])} / {event['wraps']}"))
                # Paginate long evidence instead of squeezing it into one cell.
                for i, part in enumerate(layout.wrap(event['reason'], 350)):
                    rows.append((t('Nachweis', 'Evidence') if i == 0 else '', part))
            layout.table(t('Belegte historische Registerereignisse', 'Documented historical register events'),
                         (t('Angabe', 'Item'), t('Nachweis / Wert', 'Evidence / value')), (160, 350), rows)
        layout.table(f'2. {t("Kostenberechnung", "Cost calculation")} · {direction_name}', (
            t("Position", "Item"), t("Berechnung", "Calculation"), t("Netto", "Net"), t("MwSt.", "VAT"),
            t("Brutto", "Gross")), ((87,169,80,94,80) if v6 else (83, 190, 72, 93, 72)), cost_rows, nowrap=(1,))
        if modern and marks:
            layout.paragraph("   ".join(label for mark,label in (("*",t("* Netto","* Net")),("**",t("** Brutto","** Gross"))) if mark in marks))
        layout.table(f'3. {t("Zahlungen und Abrechnungsergebnis", "Payments and settlement result")} · {direction_name}',
                     (t("Beschreibung", "Description"), t("Betrag", "Amount")), (373, 137),
                     [(f'{tariff_label} {t("brutto", "gross")}', money(totals[2])), *payment_rows,
                      *([(f'{cost_label} {t("brutto", "gross")}', money(gross_total))] if has_charges else []),
                      (t("Gesamtzahlungen (vorläufig)", "Total payments (provisional)") if adjustment else t("Gesamtzahlungen", "Total payments"), money(paid))])
        notices = []
        if adjustment:
            notices = [(t("Zählerhistorie unvollständig. Nur vorhandene Daten berücksichtigt.", "Meter history incomplete. Only available data included."),)]
            if adjustment["advance_scope_unverified"]:
                notices.append((t("Historische Abschlagszuordnung nicht überprüfbar.", "Historical advance allocation cannot be verified."),))
            if Decimal(adjustment.get("excluded_shared_defaults", 0)):
                notices.append((t("Möglicherweise überlappende gemeinsame Standardabschläge nicht zusätzlich angesetzt.", "Possibly overlapping shared default advances not counted again."),))
            if not layout.fixed_type:
                layout.table(t("Hinweis zur Zwischenabrechnung", "Interim statement notice"),
                             (t("Abrechnungsgrundlage", "Settlement basis"),), (510,), notices)
        if unallocated:
            unallocated_notices = [
                             (t("Historische Buchungen ohne eindeutige Zuordnung: nicht im Saldo enthalten.", "Historical bookings without verified allocation: excluded from balance."),),
                             (t("Zuordnung prüfen; keine Buchung wurde gelöscht.", "Reconcile allocation; no booking has been deleted."),)]
            if layout.fixed_type:
                notices.extend(unallocated_notices)
            else:
                layout.table(t("Hinweis zur Zwischenabrechnung", "Interim statement notice"),
                             (t("Abrechnungsgrundlage", "Settlement basis"),), (510,), unallocated_notices)
        layout.result(balance_label, f"+{money(balance)}" if balance > 0 else money(balance), balance >= 0)
        plan_rows = []
        if all("balance_with_plan" in line for line in lines):
            plan = sum(Decimal(line["advances_with_plan"]) for line in lines)
            if any(Decimal(line["advances_with_plan"]) != Decimal(line["advances"]) for line in lines):
                plan_rows = [(t("Abschläge inkl. Plan (nicht vollständig bestätigt)", "Advances including plan (not fully confirmed)"), money(plan)),
                             (t("Saldo bei planmäßiger Zahlung", "Balance assuming scheduled payments"), money(sum(Decimal(line["balance_with_plan"]) for line in lines)))]
        layout.table(f'4. {t("Zusammenfassung", "Summary")} · {direction_name}',
                     (t("Position", "Item"), t("Wert", "Value")), (360, 150), [
                         (t("Abrechnungszeitraum", "Settlement period"), period),
                         *([(f"{direction_name} – {line['meter_name']}",energy(line["energy_kwh"])) for line in lines] if v6 and len(lines)>1 else []),
                         (direction_name, energy(total_kwh)),
                         (cost_label, money(gross_total)),
                         (t("Bereits erhalten inkl. Korrekturen", "Already received incl. corrections") if feed_in else
                          t("Bereits geleistet inkl. Korrekturen", "Already paid incl. corrections"), money(paid)),
                         (balance_label, money(balance)),
                         *plan_rows,
                     ])
        if layout.fixed_type and notices:
            layout.table(t("Hinweise zur Abrechnung", "Statement notices"),
                         (t("Abrechnungsgrundlage", "Settlement basis"),), (510,), notices)
        if adjustment or unallocated:
            rows = []
            for booking in archive.get("contract_only_bookings_snapshot", []):
                if booking.get("direction") != direction:
                    continue
                kinds = {"advance": t("Abschlag", "Advance"), "payment": t("Sonderzahlung", "Additional payment"),
                         "credit": t("Gutschrift", "Credit"), "extra_charge": t("Zusatzkosten", "Other charge"),
                         "correction": t("Korrektur", "Correction")}
                rows.append((d(booking["date"]), kinds[booking["booking_type"]], (str(booking["id"]) if archive.get("pdf_layout_version", 1) < 4 else str(booking.get("comment") or booking.get("description") or "–")), money(booking["amount"])))
            layout.table(t("Historische Vertragsbuchungen ohne Zählerzuordnung", "Historical contract bookings without meter allocation"),
                (t("Datum", "Date"), t("Art", "Type"), (t("Buchungs-ID", "Booking ID") if archive.get("pdf_layout_version", 1) < 4 else t("Bemerkung", "Comment")), t("Betrag", "Amount")),
                (80, 95, 235, 100), rows)
    observations=archive.get("manual_observations_snapshot",[])
    if observations:
        # Supporting history is separate from billing boundaries and totals.
        # It must never suggest that intermediate observations were additional
        # energy charges or were necessarily used as tariff boundaries.
        for direction,direction_name in (("consumption",t("Verbrauch","Consumption")),("feed_in",t("Einspeisung","Feed-in"))):
            rows=[]
            ordered=sorted(observations,key=lambda item:(str(item.get("meter_id") or item.get("meter_name")),item["observed_at"])) if v6 else observations
            previous_meter=None
            for row in ordered:
                if row["direction"]!=direction:
                    continue
                stamp=row["observed_at"]
                mode=t("Manuell","Manual") if row["source"]=="manual" else t("Automatisch","Automatic")
                if row.get("corrected"):
                    mode+=t(" (korrigiert)"," (corrected)")
                if v6 and (identity:=str(row.get("meter_id") or row["meter_name"]))!=previous_meter:
                    rows.append((row["meter_name"],))
                    previous_meter=identity
                rows.append((row["meter_name"],f"{d(stamp)} {stamp[11:16]}",energy(row["value"]),mode))
            if rows:
                layout.table(f'{t("Dokumentierte Zählerstände", "Documented meter readings")} · {direction_name}',
                             (t("Zähler","Meter"),t("Ablesezeitpunkt","Observation time"),t("Zählerstand","Reading"),t("Erfassung","Source")),
                             (115,135,105,155),rows)
    if disclaimer:
        note = t("* Diese Abrechnung ist unverbindlich, ausschließlich für den privaten Gebrauch bestimmt und dient lediglich als Beispiel bzw. Vorschau. Sie ist nicht rechtsverbindlich und darf nicht für gewerbliche, rechtliche oder abrechnungsrelevante Zwecke verwendet werden.",
                 "* This settlement is non-binding, intended solely for private use and serves only as an example or preview. It is not legally binding and must not be used for commercial, legal or billing-related purposes.")
        if archive.get("preview_disclaimer_version")==1:
            note = t("* Diese Abrechnung ist unverbindlich und dient ausschließlich als Beispiel bzw. Vorschau. Sie ist nicht rechtsverbindlich und kann nicht für rechtliche oder abrechnungsrelevante Zwecke verwendet werden.",
                     "* This settlement is non-binding and serves solely as an example or preview. It is not legally binding and cannot be used for legal or billing-related purposes.")
        if modern:
            layout.paragraph(note)
            layout.finish_page()
            return write_settlement_pdf(layout.pages)
        lines, line = [], ""
        for word in note.split():
            candidate = (line + " " + word).strip()
            if layout.text_units(candidate) * 9 > 500:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
        layout.ensure(12 * len(lines) + 10)
        layout.y -= 10
        for line in lines:
            layout.text(42, layout.y, line, 9, color="0.29 0.34 0.38")
            layout.y -= 12
    layout.finish_page()
    return write_settlement_pdf(layout.pages)

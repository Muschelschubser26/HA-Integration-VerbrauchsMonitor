"""Standalone documentary statements; never an accounting input or payment."""
from datetime import date
from decimal import Decimal, InvalidOperation

# key, German, English, unit. Unknown fields stay absent, including zero vs missing.
FIELDS = (
    ('invoice_date','Abrechnungsdatum','Statement date','date'),
    ('invoice_number','Original-Abrechnungsnummer','Original statement number','text'),
    ('meter_number','Zählernummer','Meter number','text'),
    ('opening','Anfangszählerstand','Opening reading','kWh'),
    ('closing','Endzählerstand','Closing reading','kWh'),
    ('energy','Verbrauch / Einspeisung','Energy consumed / exported','kWh'),
    ('rate','Arbeitspreis / Einspeisevergütung','Energy rate / feed-in tariff','ct/kWh'),
    ('base','Grundpreis im Zeitraum','Base charge for period','€'),
    ('vat','Mehrwertsteuer','VAT','%'),
    ('net','Nettobetrag','Net amount','€'),
    ('gross','Bruttobetrag','Gross amount','€'),
    ('advances','Geleistete / erhaltene Abschläge','Paid / received instalments','€'),
    ('other','Weitere Zahlungen / Korrekturen','Other payments / adjustments','€'),
    ('balance','Guthaben (+) / Nachzahlung (−)','Credit (+) / amount due (−)','€'),
    ('notes','Bemerkungen','Notes','text'),
)
REQUIRED_FOR_REVIEW = {'opening','closing','energy','rate','base','vat','gross','advances','other','balance'}


def clean(fields):
    """Validate literal inputs; retain explicitly entered zero and no guessed values."""
    result = {}
    for key, _, _, unit in FIELDS:
        raw = fields.get(key)
        if raw is None or str(raw).strip() == '':
            continue
        value = str(raw).strip()
        if unit == 'date':
            value = date.fromisoformat(value).isoformat()
        elif unit != 'text':
            try:
                amount = Decimal(value)
            except InvalidOperation as err:
                raise ValueError('Invalid original amount') from err
            if not amount.is_finite() or (key not in {'other','balance'} and amount < 0) or (key == 'vat' and amount > 100):
                raise ValueError('Invalid original amount')
            value = format(amount, 'f')
        result[key] = value
    return result


def review(fields):
    """Do not infer tariffs or consumption through replacements; flag missing evidence."""
    missing = REQUIRED_FOR_REVIEW - fields.keys()
    return 'incomplete' if missing else 'documented'



def plausibility(fields):
    """Version 1: flag verifiable discrepancies without changing original data.

    We do not assume a single tariff, meter or tax segment. A reading
    difference is only a review hint, not proof of an erroneous original.
    """
    issues = []
    if {'opening', 'closing', 'energy'} <= fields.keys():
        opening, closing, energy = (Decimal(fields[k]) for k in ('opening','closing','energy'))
        if abs(closing - opening - energy) > Decimal('0.001'):
            issues.append('reading_difference')
    if {'net', 'gross', 'vat'} <= fields.keys():
        net, gross, vat = (Decimal(fields[k]) for k in ('net','gross','vat'))
        # Allow one cent of rounding; a mixed-tax original may still explain
        # a larger discrepancy, so this is not an authoritative recalculation.
        if abs(net * (1 + vat / 100) - gross) > Decimal('0.01'):
            issues.append('tax_difference')
    return {'version': 1, 'issues': issues}

def display_rows(record, german):
    fields = record['historical_values']
    result=[]
    for key,de,en,unit in FIELDS:
        if key not in fields:
            continue
        value=fields[key]
        if unit=='date' and german:
            value=date.fromisoformat(value).strftime('%d.%m.%Y')
        elif unit not in {'text','date'}:
            value=(value.replace('.',',') if german else value)+' '+unit
        result.append((de if german else en,value))
    return result


def status_text(record,german):
    if review(record['historical_values'])=='incomplete':
        text = ('Unvollständige historische Abrechnung – fehlende Angaben; keine vollständige rechnerische Prüfung möglich.' if german else 'Incomplete historical statement – missing information; full mathematical verification is not possible.')
    else:
        text = ('Nachträglich erfasste Originalangaben – keine unabhängig berechnete Abrechnung.' if german else 'Original information entered retrospectively – not an independently calculated statement.')
    # Old archived PDFs remain reproducible; only new or explicitly edited
    # documentary records receive a stored review version.
    issues = record.get('historical_review', {}).get('issues', [])
    if 'reading_difference' in issues:
        text += (' Zählerstandsdifferenz prüfen (z. B. Zählerwechsel).' if german else ' Check the reading difference (e.g. meter replacement).')
    if 'tax_difference' in issues:
        text += (' Abweichung zwischen Netto, Brutto und Steuer prüfen.' if german else ' Check the discrepancy between net, gross and tax.')
    return text

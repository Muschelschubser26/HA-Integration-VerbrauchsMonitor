# VerbrauchsMonitor 0.1.2 – Prod
Stand: R0295
Vergleichsbasis: Prod 0.1.1 (R0258)

## Änderungen
- Aktuelle Zählerstände haben Vorrang. Messwerte und Geldwerte der laufenden Abrechnung werden konsistent aus dem Backend angezeigt; normale Aktualisierungen je Messrichtung werden im Fünf-Sekunden-Takt gebündelt.
- Prognosen täglich ab 00:05 Uhr und Abschlagsempfehlungen ab 00:35 Uhr, frühestens eine Stunde nach dem Neustart. Verbrauch vor Einspeisung, zeitversetzte Bearbeitung. Gültige Prognosen bleiben über Neustarts erhalten.
- Rückwirkende Tarifkorrekturen mit belegten Tarifabschnitten, Brutto-/Netto-Eingabe und optionaler Übernahme in die Vertragsdaten. Verträge aus einer bewusst ausgewählten Vorlage duplizieren.
- Abrechnungsmenüs übersichtlicher gruppiert, historische Originale einzeln erfassen, bearbeiten und löschen. Neue PDF-Abrechnungen verwenden einheitliche Tabellenstrukturen; alte Originale behalten ihr Layout.
- Zeitraumwerte, die mit einer Home-Assistant-Entität verknüpft sind, öffnen das native Entitätsfenster.
- Finanzwerte bei ungeklärter Zahlungszuordnung nicht als gesichert darstellen; aktuelle Zählerstände bleiben verfügbar.
- Verifizierbare einzelne physische Zählerabschnitte bei der Buchungszuordnung und -aufteilung unterstützen.
- Bereinigte fiktive Beispieldaten und automatisierte Prüfungen der aktuellen Release-Archive. Keine zusätzlichen manuellen Freigabedateien.
- PDF-Vorschau mit tatsächlicher Seitenzahl und Vor-/Zurück-Navigation; getrennte Navigation der Archivabrechnungen, jeweils nur eine PDF-Seite gerendert.
- Neues PDF-Layout 7 mit durchgehend gemeinsamen Tabellen-Spaltenpositionen einschließlich Ergebnisblock. Vorhandene Archive behalten ihre Layoutversion.
- Tarifkorrekturen und Vertragsduplikate ohne vorausgewählte Verträge, Abrechnungszeiträume oder Tarifarten.
- Native Formularzeilen behalten ihre Größen beim Öffnen von Auswahllisten.
- Tagesübersichten automatischer Zählerstände laden die Historie in Abschnitten von höchstens 31 ausgewählten Tagen. Blättern benötigt keine erneute Recorder-Abfrage; Korrekturen bleiben beleggebunden.

## Update-Hinweise
- Unterstützte Altbestände werden direkt migriert; keine Installation der Zwischenrevisionen erforderlich. Unvollständig belegte historische Korrekturen werden nicht geschätzt. Gas- und Wasserzähler sind noch nicht nutzbar.
- Vor Installation vollständige HA-Sicherung erstellen. Hauptdatenbank /config/verbrauchsmonitor.db und SQLite-Seitendateien sowie privaten Unterordner custom_components/verbrauchsmonitor/data/ erhalten. HACS erhält den Unterordner automatisch. Keine Zwischeninstallation erforderlich. Home Assistant neu starten und das Dashboard neu laden.

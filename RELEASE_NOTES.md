# VerbrauchsMonitor 0.1.0 – Prod

Stand: R0256  
Vergleichsbasis: Prod 0.0.1

## Zähler und Messwerte

- Mehrere Stromzähler und getrennte Messrichtungen lassen sich flexibler konfigurieren. Die Lesekopferkennung unterstützt die Auswahl geeigneter Quellentitäten; eine manuelle Zuordnung bleibt möglich.
- Zählertausch mit Erhalt der logischen Zähleridentität und bisherigen Mess- und Abrechnungshistorie. Auch mehrere aufeinanderfolgende Wechsel werden berücksichtigt; Anfangs- und Endstände können gezielt korrigiert werden.
- Energie- und Leistungseinheiten werden zentral in kWh bzw. W umgerechnet, auch bei Wh-Quellen (GitHub-Issue [#2](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/issues/2)). Sensorattribute entsprechen den Home-Assistant-Vorgaben für Energie und Leistung.

## Verträge, Kosten und Abrechnungen

- Gemeinsame Berechnungsgrundlage für Dashboard, Kontostand und neue PDF-Abrechnungen. Historisierte Tarife, Mehrwertsteuer, anteilige Grundpreise, Abschläge und Korrekturbuchungen werden berücksichtigt.
- Jahres- und Zwischenabrechnungen mit getrennten Bereichen für Verbrauch und Einspeisung, Zählerwechseln, Abrechnungsnummern und Zahlungsübersichten. PDF direkt nach dem Speichern öffnen; gespeicherte Abrechnungen können erneut aufgerufen werden.
- Verbesserter Schutz vor doppelten Buchungen und Abrechnungen. Bereits archivierte Abrechnungen bleiben unverändert.

## Dashboard und Bedienung

- Überarbeitete, responsive Dashboard-Karten für Zählerübersicht, aktuelle Abrechnung und frei konfigurierbare Tages-, Wochen-, Monats- und Jahreswerte.
- Verbesserte Konfigurationsassistenten, Navigation, Zähler- und Vertragsauswahl sowie deutsche und englische Beschriftungen. Nicht konfigurierte Messrichtungen werden ausgeblendet.

## Prognosen und Datenverwaltung

- Verbesserte Verbrauchs- und Einspeiseprognosen mit getrennten Modellen, saisonalen und optionalen Wetterdaten, Zuverlässigkeitsanzeige und Abschlagsempfehlung.
- Erweiterte SQLite-Datenverwaltung mit Integritätsprüfung, Sicherungen, Export und abgesicherten Korrektur- und Reset-Funktionen. Verbesserungen bei Hintergrundaufgaben und Fehlerbehandlung.

## Integration und Kompatibilität

- Metadaten und Konfigurationsschema an die Home-Assistant- und HACS-Validierung angepasst.

## Update-Hinweise

- Voraussetzung: Home Assistant Core 2026.11.1 oder neuer. Vor dem Update ein vollständiges Backup erstellen; nach der Installation Home Assistant neu starten und das Dashboard neu laden.
- Für das reguläre Update ist kein Datenbankreset vorgesehen. Bestehende Entity-IDs und historische Abrechnungen bleiben erhalten. Früher mit falschen Einheiten gespeicherte historische Werte werden nicht automatisch umgerechnet.

[Changelog](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/blob/0.1.0/CHANGELOG.md) · [Dokumentation](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/blob/0.1.0/docs/Dokumentation.zip)

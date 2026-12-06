# VerbrauchsMonitor 0.1.1 – Prod

Stand: R0258
Vergleichsbasis: Prod 0.1.0 – R0256

## Datenbankverwaltung und Systemstabilität

- Die Zugriffe auf die VerbrauchsMonitor-Datenbank wurden optimiert und die Kompatibilität mit der Home-Assistant-Datensicherung verbessert.
- Datenbankaufgaben werden während der Sicherung koordiniert; die bisherige SQLite-Datensicherheit bleibt erhalten.

## Prognose und Dashboard

- Die Initialisierung und Bereitstellung der Prognosewerte nach Updates und Neustarts wurden optimiert. Letzte gültige Werte werden mit einem Hinweis auf die ausstehende Aktualisierung angezeigt, sofern die Abrechnungsgrundlage unverändert ist.
- Die Prognose berücksichtigt die getrennten Vertragsdaten und nutzt bei zugeordneten Verträgen die bereits ermittelten Abrechnungsbeträge.
- Die Darstellung der Prognose wurde an die unterschiedlichen Home-Assistant-Themes angepasst. Berechnete Prognosen werden den jeweiligen Zählern und Messrichtungen in der Dashboard-Karte eindeutig zugeordnet.

## Update-Hinweise

- Voraussetzung: Home Assistant Core 2026.11.1 oder neuer. Vor dem Update eine konsistente Datensicherung erstellen.
- Den Integrationsordner vollständig ersetzen, Home Assistant neu starten und das Dashboard neu laden. Kein Datenbankreset vorgesehen. Keine SQLite-WAL-Dateien manuell löschen. Während einer laufenden Home-Assistant-Datensicherung können schreibende Funktionen vorübergehend eingeschränkt sein.

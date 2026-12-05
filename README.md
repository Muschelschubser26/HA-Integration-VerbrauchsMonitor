<p align="center">
  <img src="assets/verbrauchsmonitor-banner.png" alt="VerbrauchsMonitor – Smarte Energieübersicht" width="100%">
</p>

<p align="center">
  <a href="#funktionen">Funktionen</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#installation">Installation</a> ·
  <a href="RELEASE_NOTES.md">Release Notes</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="docs/Dokumentation.zip">Dokumentation</a> ·
  <a href="https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/issues">Fehler melden</a>
</p>

<h1 align="center">VerbrauchsMonitor</h1>

<p align="center">
  <strong>Stromverbrauch, Einspeisung, Abrechnung und Energie-Forecast direkt in Home Assistant im Blick.</strong><br>
  Lokale Datenhaltung · Deutsche und englische Oberfläche · Keine Cloud-Telemetrie
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-0.1.0-blue">
  <img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-2026.11.1%2B-18BCF2">
  <img alt="License" src="https://img.shields.io/github/license/Muschelschubser26/HA-Integration-VerbrauchsMonitor">
</p>

<p align="center">
  <a href="https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/releases"><img alt="Beta-Downloads" src="https://raw.githubusercontent.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/download-statistics/beta.svg"></a>
  <a href="https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/releases"><img alt="Prod-Downloads" src="https://raw.githubusercontent.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/download-statistics/prod.svg"></a>
  <a href="https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/releases"><img alt="Gesamtdownloads" src="https://raw.githubusercontent.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/download-statistics/total.svg"></a>
  <a href="https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/actions/workflows/validate.yml"><img alt="Validierung" src="https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/actions/workflows/validate.yml/badge.svg"></a>
</p>

Die Downloadzahlen werden automatisch aus den GitHub-Release-Dateien ermittelt, nicht aus Home Assistant. Sie zählen Downloads, keine Installationen. Bis zur ersten erfolgreichen Aktualisierung sind noch keine Badges verfügbar.

Der **VerbrauchsMonitor** ist eine Custom Integration für Home Assistant zur lokalen Verwaltung und Auswertung von Stromzählern. Er verbindet Messwerte für Verbrauch und Einspeisung mit Vertrags- und Tarifdaten, Abrechnungszeiträumen, Zahlungen, Kontoständen und Energieprognosen.

**Repository:** [Muschelschubser26/HA-Integration-VerbrauchsMonitor](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor)  
**Domain:** `verbrauchsmonitor`  
**Revision:** `R0255`  
**Version:** `0.1.0` (Prod)  
**Release-Stand:** Revision `R0255`. Die wichtigsten Änderungen seit Prod 0.0.1 stehen in den [Release Notes](RELEASE_NOTES.md).

Die Verarbeitung und Speicherung erfolgen lokal in Home Assistant. Die Integration initiiert keine Cloud-Kommunikation und sendet keine Telemetrie. Automatisierte Tests und statische Prüfungen ersetzen keinen vollständigen Laufzeittest in einer realen Home-Assistant-Installation mit Recorder, Frontend und produktiven Daten.


## Entwicklungsstand

Release-Basis: **Prod 0.1.0 – Revision R0255** (fachlich unveränderter Beta-Stand). Eine vollständige, chronologische Änderungshistorie befindet sich ausschließlich im [Changelog](CHANGELOG.md). Die [Release Notes](RELEASE_NOTES.md) fassen die wichtigsten Änderungen seit der vorherigen Prod-Version in kurzen Stichpunkten zu neuen Funktionen und Verbesserungen zusammen; bei Bedarf ergänzt um Update-Hinweise.

## Funktionen

<div align="center">

| Zähler und Messwerte | Verträge und Abrechnung |
|:--|:--|
| Verbrauchs- und Einspeisezähler | Verträge, Tarife und Abrechnungszeiträume |
| Tages-, Wochen-, Monats- und Jahreswerte | Monatsabschläge und einzeln änderbare Monatsbeträge |
| Aktuelle Leistung und Energieverläufe | Buchungen, Zahlungen und Kontostände |
| Mehrere logische Zähler und Richtungen | Abrechnungs- und Prognoseübersichten |

| Prognose und Zuverlässigkeit | Datenverwaltung |
|:--|:--|
| Verbrauchs- und Einspeiseprognosen | Lokale SQLite-Datenbank |
| Saison-, Tageszeit- und Sonnenpositionsbezug | Datenbankinformationen und Sicherungsgrundlagen |
| Getrennte Bewertung für Verbrauch und Einspeisung | Recorder-Entitäten als YAML exportieren |
| Transparente Zuverlässigkeitsanzeige | Migrations- und Diagnoseinformationen |

</div>

## Screenshots

Die folgenden Ansichten zeigen die Karten des VerbrauchsMonitors anhand fiktiver Beispieldaten.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="assets/zaehler-verbrauch.png" alt="Verbrauchszählerkarte" width="100%">
      <br><strong>Verbrauchszählerkarte</strong>
    </td>
    <td width="50%" align="center">
      <img src="assets/zaehler-einspeisung.png" alt="Einspeisezählerkarte" width="100%">
      <br><strong>Einspeisezählerkarte</strong>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="assets/summenzaehler-verbrauch.png" alt="Summenzähler Verbrauch" width="100%">
      <br><strong>Summenzähler – Verbrauch</strong>
    </td>
    <td width="50%" align="center">
      <img src="assets/summenzaehler-einspeisung.png" alt="Summenzähler Einspeisung" width="100%">
      <br><strong>Summenzähler – Einspeisung</strong>
    </td>
  </tr>
</table>

## Installation

### Voraussetzungen

- Home Assistant Core **2026.11.1 oder neuer**
- Mindestens ein gültiger Quellzähler als Home-Assistant-Sensor
- Für historische Prognosegrundlagen: verfügbare Recorder-Historie bzw. Langzeitstatistiken

### Installation über HACS

1. HACS öffnen und zu **Integrationen** wechseln.
2. Über das Menü **Benutzerdefinierte Repositories** öffnen.
3. Repository-URL eintragen:  
   `https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor`
4. Kategorie **Integration** auswählen und hinzufügen.
5. Nach „VerbrauchsMonitor“ suchen und die Integration installieren.
6. Home Assistant vollständig neu starten.
7. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** den VerbrauchsMonitor auswählen und konfigurieren.

### Manuelle Installation

1. Vor Änderungen ein vollständiges Home-Assistant-Backup erstellen.
2. Den Ordner `custom_components/verbrauchsmonitor/` aus diesem Paket vollständig nach `/config/custom_components/verbrauchsmonitor/` kopieren. Den alten Integrationsordner vollständig ersetzen, nicht Dateien zusammenführen.
3. Home Assistant vollständig neu starten.
4. Den VerbrauchsMonitor unter **Einstellungen → Geräte & Dienste** hinzufügen bzw. konfigurieren.
5. Nach dem Neustart das Dashboard neu laden.

Details und Updatehinweise stehen in der [Installations- und Updateanleitung](docs/Dokumentation.zip) (`INSTALLATION.md`).

### Prod-Release auf GitHub

Der vorgesehene GitHub-Tag für R0255 lautet `0.1.0`. Der Release-Workflow prüft den
Stand vor der Veröffentlichung und erstellt beide ZIPs. Das vollständige
Projektarchiv `Integration-VerbrauchsMonitor-0.1.0-Prod-R0255.zip`
enthält Quellcode, Dokumentation und Regressionstests. HACS verwendet
`HA-Integration-VerbrauchsMonitor-Prod.zip`, das ausschließlich den
Integrationsordner enthält.

Der Workflow übernimmt `RELEASE_NOTES.md` als GitHub-Release-Beschreibung. HACS kann diese Versionshinweise beim Update anzeigen. Bei manueller Veröffentlichung den vollständigen Inhalt der Datei in das Feld „Release description“ übernehmen; das ZIP allein setzt die Release-Beschreibung nicht.

Die vollständige [Dokumentation herunterladen](docs/Dokumentation.zip) und lokal in einen Ordner entpacken; die in der README genannten Dateinamen und internen Links sind dort verfügbar. `docs/` enthält ausschließlich das Archiv. Im Ordner `tests/` ausschließlich `Regressionstests.zip` und `Protokolle.zip`. In einer separaten Entwicklungskopie zuerst `python scripts/unpack_tests.py` ausführen, anschließend `python -m pytest -q tests` sowie `node tests/period-card-render.cjs` und `node tests/contract-price-layout.mjs`. Nicht in der laufenden Home-Assistant-Installation entpacken.

Lokal lassen sich beide Archive mit
`python scripts/build_release.py --tag 0.1.0` erstellen.
Ergebnisse und verbleibende Prüfungen stehen im [Prüfprotokoll für R0255](docs/Dokumentation.zip) (`RELEASE_PROD_0.1.0.md`).

## Wichtige Hinweise

- Monatsabschläge können je Monat einzeln bearbeitet werden. Der laufende Vertragsabschlag wird dadurch nicht automatisch fortgeschrieben.
- Die Auswahl für zukünftige Monatsbeträge beginnt beim nächsten Monat und umfasst höchstens sieben zulässige Monate. Jahreswechsel werden berücksichtigt; die Änderung gilt innerhalb des Abrechnungszeitraums bis zu dessen Ende.
- Die Zuverlässigkeitsanzeige basiert auf tatsächlich verfügbaren historischen Daten. Bei unzureichender Recorder-Historie wird kein künstlicher Prozentwert erzeugt.
- Die Zuverlässigkeit ist eine datenbasierte Einschätzung und keine Garantie für die Höhe einer späteren Abrechnung.

## Dokumentation und Support

- [Dokumentationsindex](docs/Dokumentation.zip) (`README.md`)
- [Release-Vorbereitung und Prüfablauf](docs/Dokumentation.zip) (`RELEASE_VORBEREITUNG.md`)
- [Installations- und Updateanleitung](docs/Dokumentation.zip) (`INSTALLATION.md`)
- [Architektur](docs/Dokumentation.zip) (`ARCHITEKTUR.md`)
- [Anforderungen](docs/Dokumentation.zip) (`ANFORDERUNGEN.md`)
- [Datenbankexport und Download](docs/Dokumentation.zip) (`DATENBANK_EXPORT.md`)
- [Datenbankmigration](docs/Dokumentation.zip) (`DATENBANK_MIGRATION_R169.md`)
- [Zählertausch](docs/Dokumentation.zip) (`ZAeHLERTAUSCH.md`)
- [Periodenwerte und Energiesensoren](docs/Dokumentation.zip) (`period_energy_sensors.md`)
- [Zuverlässigkeitsmodell](docs/Dokumentation.zip) (`ZUVERLAESSIGKEIT.md`)
- [Changelog](CHANGELOG.md)
- [Offene Punkte und Laufzeitprüfungen](docs/Dokumentation.zip) (`OFFENE_PUNKTE.md`)
- [Fehler melden / Fragen stellen](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/issues)

<p align="center">
  <strong>VerbrauchsMonitor</strong><br>
  Smarte Energieübersicht – lokal in Home Assistant.
</p>

---

[Bedienung von Jahres- und Zwischenabrechnungen mit PDF](docs/Dokumentation.zip) (`ABRECHNUNGEN.md`)

### Änderungen in 0.1.0

[Release Notes – Änderungen seit Prod 0.0.1](RELEASE_NOTES.md) · [GitHub Releases](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/releases) · [Changelog](CHANGELOG.md).

## Dashboard-Karten

Der VerbrauchsMonitor stellt drei eigenständige Lovelace-Karten bereit:

1. **VerbrauchsMonitor** – Übersicht mit Stromzählerauswahl sowie getrennten Bereichen für Verbrauch und Einspeisung. Die Zählerauswahl kann im Karteneditor ausgeblendet werden.
2. **VerbrauchsMonitor – Aktuelle Abrechnung** – eigenständige Karte je Zählerstand und Abrechnungsbereich.
3. **VerbrauchsMonitor – Verbrauchsübersicht** – Tag, Woche, Monat und Jahr für Verbrauch und Einspeisung. Zeitraumwerte können je Richtung ausgewählt und sortiert werden; Datum und Uhrzeit der letzten Rücksetzung sind optional.

Alle Karten zeigen ausschließlich aktive physikalische Stromzähler. Inaktive, zum Zählertausch vorbereitete und ersetzte Zähler bleiben für historische Daten erhalten, werden aber nicht zur Live-Auswahl angeboten.

## ☕ Entwicklung unterstützen

Gefällt dir der VerbrauchsMonitor und hilft dir die Integration bei der Übersicht über deinen Energieverbrauch?

Wenn du die Weiterentwicklung unterstützen möchtest, freue ich mich über einen Kaffee. Deine Unterstützung hilft dabei, neue Funktionen zu entwickeln, Verbesserungen umzusetzen und die Integration weiter zu pflegen.

<p align="center">
  <a href="https://buymeacoffee.com/muschelschubser26">
    <img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support%20Development-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black" alt="Buy Me a Coffee">
  </a>
</p>

<p align="center">
  Vielen Dank für deine Unterstützung! ❤️
</p>

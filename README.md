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

> 0.1.2 – Prod · R0295. Die GitHub-Veröffentlichung verwendet automatisierte Standardprüfungen und die in Home Assistant durchgeführten Praxistests. Keine zusätzliche Freigabedatei im ZIP. Funktionsumfang und Prüfstatus: `RELEASE_R0295.md` im Dokumentationsarchiv.
> Fachlicher Arbeitsstand: `ARBEITSSTAND_NACH_R0281.md` im Entwicklungs-Dokumentationsverzeichnis beschreibt neue belegbasierte Korrekturpfade und dokumentierte Grenzen historischer Korrekturen, darunter historische Registerresets und -überläufe in reproduzierbaren Jahres- und Teilabrechnungen, versionierte Nachweisrevisionen sowie gemeinsame Archivkorrekturen.

> R0291 zeigt in der laufenden Abrechnung Zählerstand, Menge, Kosten und Guthaben aus demselben Backend-Ergebnis. Normale Änderungen werden je Richtung im Fünf-Sekunden-Takt gebündelt, zeitabhängige Grundgebühren bei ruhender Quelle getrennt nach 60 Sekunden. Die separate Zählerstandsentität bleibt vorrangig.

> R0287 ersetzt die Aktionsauswahl für historische Abrechnungen durch native Menüzeilen und korrigiert die Abstände tatsächlich gerenderter Formularfelder. Mehrere Originale lassen sich erfassen, bearbeiten und nach eindeutiger Bestätigung einzeln löschen.

> R0286 ergänzt die gruppierten Abrechnungsmenüs, die einheitliche schreibgeschützte Anzeige der Monatsdauer bei festen Stichtagen, die kompakte Auswahlliste zum Zurücksetzen, die responsive Rücksetzungshistorie und die zusammengefasste Veröffentlichung längerer Zeitraumwerte.

> R0285 ergänzt die täglich zeitgesteuerte Jahresprognose (ab 00:05), die Abschlagsempfehlung (ab 00:35), eine mindestens einstündige Startsperre für beide Berechnungen und zeitversetzte Kontostände ab 15 Sekunden. Die private Datenhaltung liegt außer der Hauptdatenbank im Integrationsordner.

> R0284 enthält: 20+ Jahre als Langzeitbetriebsziel, entitätsunabhängige Originalmesswerterfassung, dauerhafte Eingangswarteschlange mit registerunabhängigem Wiederanlauf, automatische Integritätsüberwachung, koordinierte automatische Abrechnung, lokale Prognosehistorie, erweiterte Backup-/Wiederherstellungspfade sowie unabhängiger Kalenderwechsel bei ausstehendem Abschluss mit persistenten Vorwarnungen und automatischer Wiederprüfung. Details und verbleibende Prüfgrenzen: `docs/ARBEITSSTAND_NACH_R0282.md`.

<h1 align="center">VerbrauchsMonitor</h1>

<p align="center">
  <strong>Stromverbrauch, Einspeisung, Abrechnung und Energieprognose direkt in Home Assistant im Blick.</strong><br>
  Lokale Datenhaltung · Deutsche und englische Oberfläche · Keine Cloud-Telemetrie
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-0.1.2-blue">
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
**Revision `R0295`**

**Version:** `0.1.2` (Prod)

**Prod 0.1.2:** Revision R0295, Basis R0294. Automatische Release-Prüfungen ohne manuelle Freigabeschalter. Details und Funktionsgrenzen siehe Prüfbericht. [Änderungen](RELEASE_NOTES.md).

Die Verarbeitung und Speicherung erfolgen lokal in Home Assistant. Die Integration initiiert keine Cloud-Kommunikation und sendet keine Telemetrie. Automatisierte Tests und statische Prüfungen ersetzen keinen vollständigen Laufzeittest in einer realen Home-Assistant-Installation mit Recorder, Frontend und produktiven Daten.


## Entwicklungsstand

Quellbasis dieses Standes ist R0294. Ausschließlich Beta und Prod werden unterstützt. Änderungen siehe [Changelog](CHANGELOG.md) und [Release Notes](RELEASE_NOTES.md).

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

**Vor dem Beta-Test ein vollständiges Home-Assistant-Backup erstellen.**

### Voraussetzungen

- Home Assistant Core **2026.11.1 oder neuer**
- Mindestens ein manuell erfasster oder automatisch angebundener Zähler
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

HACS-Updates erhalten den Unterordner `data/` über `persistent_directory` (Arbeitsstand R0285). Ein vollständiges Backup bleibt erforderlich.

### Manuelle Installation

1. Vor Änderungen ein vollständiges Home-Assistant-Backup erstellen.
2. Home Assistant beenden. Den vorhandenen Unterordner `custom_components/verbrauchsmonitor/data/`, falls vorhanden, separat sichern.
3. Den Integrationsordner vollständig durch den aus dem Paket ersetzen und `data/` vor dem Neustart wiederherstellen. Die Hauptdatenbank `/config/verbrauchsmonitor.db` und die HA-Konfiguration unverändert erhalten.
4. Home Assistant neu starten. Beim ersten Start werden alte private Speicherorte automatisch übernommen.
5. Den VerbrauchsMonitor unter **Einstellungen → Geräte & Dienste** hinzufügen bzw. konfigurieren und das Dashboard neu laden.

Details und Updatehinweise stehen in der [Installations- und Updateanleitung](docs/Dokumentation.zip) (`INSTALLATION.md`).

### Beta-Archiv und Regressionstests

Das vollständige Projektarchiv enthält Quellcode, Dokumentation und Regressionstests. Es gibt ausschließlich Beta und Prod. Revisionen werden in Beta erhöht und bei der Übernahme nach Prod beibehalten.

Die vollständige [Dokumentation herunterladen](docs/Dokumentation.zip) und lokal entpacken; interne Links sind dort verfügbar. Zuerst `python scripts/unpack_tests.py` ausführen, anschließend `python -m pytest -q tests` sowie `node tests/period-card-render.cjs` und `node tests/contract-price-layout.mjs`.

Bedienungsanleitungen aktualisieren: `python -m pip install reportlab pymupdf pillow`, `python scripts/build_manuals.py --date YYYY-MM-DD`. Build: `python scripts/build_release.py --tag 0.1.2`. Prüfbericht und verbleibende Einschränkungen stehen in `RELEASE_R0295.md` im Dokumentationsarchiv. Automatisierte Release-Prüfungen verlangen tatsächliche Testnachweise und prüfen die aktuellen Archive. Die Git-Historie ist Gegenstand des separaten Wartungsworkflows, nicht einer zusätzlichen Freigabe des neuen ZIPs.

## Wichtige Hinweise

- Langzeit-Updates: Die Datenmigration richtet sich nach dem gespeicherten Schema, nicht der installierten Release-Revision. Unterstützte Altbestände können ohne Zwischeninstallation übernommen werden; vorab ein vollständiges HA-Backup erstellen. Details in der [Langzeit-Update-Dokumentation](docs/Dokumentation.zip) (`LANGZEIT_UPDATES.md`).

- Monatsabschläge können je Monat einzeln bearbeitet werden. Der laufende Vertragsabschlag wird dadurch nicht automatisch fortgeschrieben.
- Die Auswahl für zukünftige Monatsbeträge beginnt beim nächsten Monat und umfasst höchstens sieben zulässige Monate. Jahreswechsel werden berücksichtigt; die Änderung gilt innerhalb des Abrechnungszeitraums bis zu dessen Ende.
- Die Zuverlässigkeitsanzeige basiert auf tatsächlich verfügbaren historischen Daten. Bei unzureichender Recorder-Historie wird kein künstlicher Prozentwert erzeugt.
- Die Zuverlässigkeit ist eine datenbasierte Einschätzung und keine Garantie für die Höhe einer späteren Abrechnung.

## Bedienungsanleitungen / User manuals

- [Deutsch (PDF)](VerbrauchsMonitor-Bedienungsanleitung-DE.pdf)
- [English (PDF)](VerbrauchsMonitor-User-Manual-EN.pdf)

Beide PDFs enthalten ein anklickbares Inhaltsverzeichnis und entsprechen dem aktuellen Beta-Stand.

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

### Vertragszuordnung ändern (R0270/R0271)

Unter **Zähler & Zählerstände** stehen zwei separate Funktionen zur Verfügung. **Falsche Vertragszuordnung korrigieren** berichtigt eine eindeutige ursprüngliche Zuordnung für den laufenden Abrechnungszeitraum; nur bei eindeutig belegtem Anfangsstand des Zielzeitraums, ohne widersprüchliche historische Zuordnungen, physische Nachweise oder finanzielle Einträge. **Vertragswechsel durchführen** dokumentiert je Richtung Stichtag und tatsächlichen Grenzzählerstand; die alte Zuordnung bleibt historisch erhalten. Im gewöhnlichen Zählereditor ist eine bestehende Zuordnung gesperrt. Beide Vorgänge verwenden die dauerhafte Transaktionshistorie; die acht Kalenderperioden, bestehenden Messwerte, Zahlungsstatus und archivierten Abrechnungen bleiben erhalten. Unklare Altbuchungen werden nicht automatisch umgebucht; abweichende Anker ohne eindeutigen Grenzstand werden nicht geschätzt. Die Auflösung solcher Fälle bleibt offen.

### Änderungen in 0.1.2-beta.17

Vertragsabrechnung: ungeklärte historische Buchungen bleiben erhalten, fließen aber nicht in den vorläufigen Saldo ein. Tariflicher Grundpreis pro physischem Verbrauchszähler mit Einzelaufstellung und Wechselzeiträumen. Neue kombinierte Abrechnungen enthalten getrennte, umschaltbare PDF-Dokumente mit stabilen Nummern; Originalarchive bleiben unverändert.


Gemeinsames Zählerformular für die initiale automatische oder manuelle Erfassung, jederzeit im Assistenten umschaltbar. Neue Zähler benötigen eine Zählernummer; vorhandene Zähler ohne Nummer bleiben erhalten. Manuelle Journalabfragen werden nach tatsächlicher Erfassungsart gefiltert, ausgetauschte Zähler lassen sich gezielt einblenden. Kartenhinweise und manuelle aktuelle Ablesungen erhalten die vereinbarte Darstellung. Saisonale Prognose für manuelle und automatische Quellen mit gemeinsamer Backend-Logik. Bestehende Langzeitmigrationen und automatische Zahlungsregel bleiben unverändert. Details und Grenzen in `RELEASE_R0280.md`.

### Änderungen in 0.1.2-beta.15

[Release Notes – Änderungen seit Beta R0274](RELEASE_NOTES.md) · [GitHub Releases](https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor/releases) · [Changelog](CHANGELOG.md).

## Dashboard-Karten

Der VerbrauchsMonitor stellt drei eigenständige Lovelace-Karten bereit:

1. **VerbrauchsMonitor** – Übersicht mit Stromzählerauswahl sowie getrennten Bereichen für Verbrauch und Einspeisung. Die Zählerauswahl kann im Karteneditor ausgeblendet werden.
2. **VerbrauchsMonitor – Aktuelle Abrechnung** – eigenständige Karte je Zählerstand und Abrechnungsbereich.
3. **VerbrauchsMonitor – Verbrauchsübersicht** – Tag, Woche, Monat und Jahr für Verbrauch und Einspeisung. Zeitraumwerte können je Richtung ausgewählt und sortiert werden; Datum und Uhrzeit der letzten Rücksetzung sind optional.

Alle Karten zeigen ausschließlich aktive physikalische Stromzähler. Inaktive, zum Zählertausch vorbereitete und ersetzte Zähler bleiben für historische Daten erhalten, werden aber nicht zur Live-Auswahl angeboten.

## Hinweise zum Beta-Teststand

R0274: Abrechnungsdiagnose, datierte manuelle Momentaufnahme, Monatsdurchschnitt, Zeitfortschritt und Zahlungsdarstellung aus dem Backend. Die Karte formatiert nur. Bestehende Langzeitmigrationen und automatische Zahlungsregel bleiben erhalten.

Seit R0273 sichern die permanenten Migrationsketten direkte Updates aus unterstützten historischen Formaten ohne Zwischeninstallation ab. Migrationen werden transaktionsgesichert; fehlende Migrationsschritte und inkompatible Daten werden nicht zurückgesetzt. Fehlt die Hauptdatenbank trotz Sicherungs- oder Journaldateien, startet die Integration keine leere Datenbank. Stattdessen ist ein konsistenter HA-Wiederherstellungsstand erforderlich. Siehe `RELEASE_R0280.md` und `LANGZEIT_UPDATES.md`.

R0272 ergänzt die Stornierung, Wiederöffnung, Ersatzabrechnung mit unveränderten Außengrenzen und die Aufteilung vollständiger Jahresarchive ohne datierte Zuordnungsfenster. Die Originale bleiben erhalten. Unter **Monatsabschlag und Buchungen → Buchung bearbeiten** kann eine explizit gewählte historische Vertragszuordnung anhand des Zahlungsdatums berichtigt werden. Änderungen und bestätigte Löschungen bleiben im lokalen SQLite-Änderungsprotokoll und im JSON-Export nachvollziehbar; sie verändern keine bereits archivierte Abrechnung. Die ursprüngliche Buchung wird nicht doppelt berücksichtigt. Neue Buchungen und fällige Abschläge benötigen keine zusätzliche Zahlungsfreigabe. Für offene Varianten und Praxisprüfungen siehe `RELEASE_R0272.md` im Dokumentationsarchiv.

R0271 ergänzt die rein informative Anzeige „Ø im Monat:“ in beiden Richtungen. Der Betrag basiert auf dem jeweiligen Abrechnungsbeginn und den bisherigen Backend-Kosten bzw. Erlösen. Die Zuordnungskorrektur unterstützt abweichende Abrechnungsbeginne mit eindeutigem historisiertem Anfangsstand und widerspruchsfreie dokumentierte physische Wechsel. Ungeklärte Buchungen, fehlende Grenzwerte und Konflikte bleiben gesperrt.

R0268 ergänzt das bestehende Kartenlayout ausschließlich um die verbleibende Zeit im Saldenblock (3 px Abstand zur Unterkante). Beide Prozentwerte ergeben 100,00 %. Fällige Abschläge gelten automatisch als bezahlt bzw. erhalten; erfasste Zahlungen werden unmittelbar berücksichtigt. Keine Zusatzbestätigung. Zukünftige Abschläge werden erst bei Fälligkeit auf den Kontostand angerechnet, in der Prognose jedoch berücksichtigt. Historische Abrechnungen bleiben unverändert. Nicht belegbare historische Zuordnungen werden nicht geschätzt. Seit R0276 werden ungeklärte historische Buchungen ohne belegten Messbereich separat ausgewiesen und nicht in den vorläufigen Saldo eingerechnet; Jahresabrechnungen erfordern vollständige Historie; geschlossene Zuordnungsintervalle sind vor rückwirkendem Überschreiben geschützt. Prognosen sind Schätzwerte. Historische Angaben zu R0268/R0276; der aktuelle Prüfstatus steht im R0295-Bericht.


### Manuelle Erfassung ohne Lesekopf (R0265)

Unter **Zähler & Zählerstände** kann ein neuer Zähler angelegt werden. Wähle je konfigurierter Messrichtung entweder eine HA-Zählerstandsentität oder die manuelle Erfassung und einen gültigen Abrechnungsanfangsstand. Für neue Zähler ist eine Zählernummer verpflichtend; bestehende Zähler ohne Nummer bleiben erhalten. Im gleichen Menü können tatsächliche kumulative kWh-Ablesungen mit Datum/Uhrzeit erfasst, angezeigt, korrigiert und nach Bestätigung gelöscht werden. Auch eindeutig zuordenbare ausgetauschte Zähler mit bestätigter Historie sind auswählbar. Automatische und manuelle Messwerte haben getrennte Menüs. Belegbare automatische historische Messwerte können lokal korrigiert oder gelöscht werden; HA-Originale, aktuelle Messwerte und geschützte Berechnungsgrenzen bleiben erhalten. Die manuelle Quelle nutzt die bestehenden Abrechnungsberechnungen. Fehlende exakte Zeitgrenzen werden nicht geschätzt. Ohne aktuelle Ablesung am heutigen Tag wird kein aktueller finanzieller Stand behauptet. Neue Abrechnungen mit manuell erfassten Beobachtungen dokumentieren diese zusätzlich. Quellenwechsel manuell/automatisch und physische Wechsel mit manueller Quelle sind in R0271 noch nicht vollständig verfügbar; siehe `RELEASE_R0271.md`.

### R0279 – Abrechnungsdialoge und PDF
Neue Abrechnungen verwenden adaptive PDF-Spaltenbreiten bei gleicher Schriftgröße. Alte Originale behalten ihr Layout. Die Archivauswahl beginnt ohne vorausgewählte Abrechnung und zeigt die neuesten Einträge zuerst. „Fertigstellen“ erstellt und öffnet die Abrechnung; bestätigte Zählerstandseingaben führen zum Hauptmenü. Beta und Prod bleiben die einzigen Entwicklungsstufen; direkte Langzeitupdates und die bestehende Zahlungsregel gelten unverändert.


### R0281 – historische Korrekturen und Direktupdates

Erweiterte belegbasierte Korrekturen, auch einzelner äußerer Abrechnungsdaten zusammen mit dem Vertragsperiodenplan. Originalabrechnungen bleiben erhalten. Nur Beta/Prod; fällige Abschläge und erfasste Zahlungen zählen ohne zusätzliche Zahlungsfreigabe. Die übrigen Grenzen stehen in `RELEASE_R0281.md`.

### R0280 – Wechsel, Historie und sichere Dialoge

Gleichzeitige physische und vertragliche Wechsel mit erhaltenen logischen Registern, Quellenwechsel, historische Grenzkorrekturen und Prognosen über mehrere physische Installationen. Gespeicherte Messwertauswahlen bleiben bei neu eintreffenden Messwerten stabil; explizite Auswahl und Sicherheitsbestätigung werden im Dialog und Backend geprüft. Berlin dient bei fehlenden Standortkoordinaten als lokaler Ersatz. Physische Aufteilung und Zusammenführung mit erhaltenen Messregistern werden unterstützt; Änderungen der Anzahl logischer Abrechnungsregister bleiben gesperrt. Details siehe `RELEASE_R0280.md`.


### Historische Registerkorrektur / Historical register correction (unveröffentlicht / unreleased)

Belegte physische Zählerresets und Überläufe in reproduzierbaren Jahresabrechnungen und unterstützten Teilabrechnungen können über den Abrechnungsassistenten korrigiert werden. Unter Zähler können historische Registerereignisse und zusätzliche Originalmesswerte mit Nachweis dokumentiert, ersetzt oder widerrufen werden. Originale, Live-Zähler, Preise und Buchungen bleiben unverändert. Fallende automatische Rohwerte werden als Messwertpaar erhalten. Bestätigte Nachweise werden in den unterstützten laufenden Zeitraum- und Kontostandsberechnungen berücksichtigt. Der Journalassistent kann alle eindeutig zugeordneten, reproduzierbaren Jahresarchive nach gemeinsamer Vorschau und Bestätigung in derselben SQLite-Transaktion korrigieren. Nicht belegte Rückgänge, nicht rekonstruierbare Zeiträume und die Neuerstellung betroffener Originalarchive bleiben gesperrt. Die epochenbereinigte Prognosehistorie und vollständige operative Abdeckung über mehrere physische Installationen bleiben offen.

Documented physical register resets and rollovers in reproducible annual and supported partial settlements can be corrected using the settlement wizard. The meter menu allows documenting, replacing or retracting historical register events and additional original readings with evidence. Originals, live counters, prices and bookings remain unchanged. Automatic raw decreases are retained as pairs of observations. Confirmed evidence is used by supported live period and balance calculations. The journal wizard can correct all uniquely attributable, reproducible annual archives in one SQLite transaction after a joint preview and confirmation. Unproven decreases, unreconstructible periods and creation of affected original archives remain blocked. Epoch-adjusted forecast history and complete operational coverage across multiple installations remain open.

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

## 0.1.2 – Prod – R0295 (23.12.2026)

- Manuelle, pauschale Release-Sperren und die vier statischen Freigabekennzeichen entfernt; tatsächliche Regressionsergebnisse, HACS, Hassfest, Frontend, Dokumentation und Archivprüfung bleiben verpflichtend.
- Git-Historienprüfung als separaten manuell startbaren Wartungsworkflow eingerichtet; die aktuelle Nutzlast wird vor dem Tag im Branch und nach dem Build des Releases automatisch geprüft.
- Uploadgruppen, ZIP-Inhalte, technische Version und DE/EN-Handbücher konsistent auf R0295 aktualisiert. Keine Änderung der Berechnungslogik, Datenbank oder freigegebenen Layouts durch diese Prozesskorrektur.
- Entwicklungsrichtlinien: Praxisprüfung durch den Anwender ist die abschließende fachliche Freigabe, keine zusätzlichen Freigabeschalter. Ausschließlich Beta und Prod; kumulative Migrationen einschließlich mindestens 24 übersprungener Releases bleiben verbindlich.

## 0.1.2 – Prod – R0294 (23.12.2026)

- Finanzielle Ergebnisse bei ungeklärter Zuordnung sperren, Messwerte weiter anzeigen. Zahlungen bleiben erfasst.
- Eindeutige physische Buchungszuordnung und cent-erhaltende Aufteilung ergänzen, widersprüchliche Registeridentitäten abweisen.
- Fiktive Referenzdaten, datenschutzorientierte Archivprüfung einschließlich Bildmetadaten und Git-Historien-Prüfschritt.
- Arbeitsstand; öffentliche Freigabesperren bleiben bestehen.

## 0.1.2 – Prod – R0293 (22.12.2026)

- PDF-Seitennavigation, einheitliche Tabellenkoordinaten (Layout 7), unveränderte Altarchive.
- Explizite Tarifauswahl ohne Vorbelegung und stabile native Formularzeilen.
- Abschnittsweises Laden der Messwert-Tagesübersicht mit sitzungsbezogenem Lesecache.
- Prod-Praxistestkandidat; öffentliche Freigabesperren bleiben bestehen.

## 0.1.2 – R0292 (22.12.2026, Prod-Praxistestkandidat)

- Neue Struktur für Stromzähler; Gas und Wasser sind ausschließlich als interne, deaktivierte Medienparameter vorbereitet.
- Neue PDF-Layoutversion für Abrechnungen mit getrennten Kopfblöcken und durchgehenden Tabellenlinien. Ältere Archivversionen bleiben unverändert.
- Datumsbereich bei automatischen Zählerstandsbelegen; bei mehrtägiger Auswahl Tagesübersicht statt Stundenfilter. Tarifabschnitte werden mit langem Datum bezeichnet.
- Jahreszeitenwechsel wird zum astronomischen Stichtag ohne Prognoseneuberechnung angezeigt.
- Eindeutige Texteingabe zur endgültigen Vertragslöschung ohne zusätzliche Checkbox.


## 0.1.2-beta.32 – R0291 (21.12.2026)

- Tarifkorrekturen mit Netto-/Brutto-Eingabe und historischem Mehrwertsteuersatz; ausschließlich gezielt ausgewählte Zeitabschnitte.
- Vertragsvorbereitung entfernt; Vertragsdaten bestimmen die Gültigkeit. Auswahl von Vorlage und Tarifkorrektur ohne vorausgewählten Vertrag.
- Kompakte Vertragsdialoge und überarbeitete Rücksetzungshistorie.
- Neue PDF-Abrechnungen mit Verbrauchs-/Einspeisestelle statt Empfänger, gruppierten Kosten, Grundpreis vor Arbeitspreis und Nett-/Brutto-Kennzeichnung. Originale älterer Layoutversionen bleiben reproduzierbar.
- Abgeleitete Tagesprofile nutzen belegte vollständige Tage und gewichten historische Monats- und Jahreszeitenwerte. Keine Änderung der Buchungen, Referenzstände oder Originalabrechnungen.


## 0.1.2-beta.31 – R0290 (interner Beta-Teststand)

- Zusammengehörende Zählerstände, Abrechnungsmengen, Kosten und Kontostände werden als gemeinsamer Backend-Schnappschuss angezeigt; normale Messwertänderungen im Fünf-Sekunden-Takt, Zeitkosten bei Stillstand im 60-Sekunden-Takt.
- Zeitraumwerte öffnen das native Home-Assistant-Entitätsfenster. Keine eigene Detailansicht.
- Tägliche Prognosen berücksichtigen vergleichbare abgeschlossene Abrechnungszeiträume und belegte Prognoseabweichungen; die Abschlagsempfehlung verwendet aktuelle Vertragsdaten und historische Zahlungen als Vergleich.
- Rückwirkende Preiskorrektur mit Auswahl einheitlicher Zeitabschnitte, Preisarten, optionaler Übernahme in die laufenden Vertragswerte, historischer Nachvollziehbarkeit und sicherer Ablehnung fehlender Stichtagsnachweise.
- Vertragskopie auf Grundlage vorhandener Vertragskonfiguration. Eindeutige deutsche IDs; keine Duplizierung von Zahlungen oder aktiver Zählerzuordnung.
- Verbindliche Richtlinien für Ressourcenschonung, Langzeitmigrationen und Beta-/Prod-Pakete aktualisiert.

- Standardregression: 3.281 bestanden, 0 fehlgeschlagen, 28 Browserfälle ausgelassen; 57 Langzeitmigrationstests enthalten. Offline-Ersatzläufer mit HA-Stubs, echter SQLite und Node. Kein regulärer pytest-/HAOS-/Chromium-Lauf. Details: RELEASE_R0290.md.

## 0.1.2-beta.30 – R0289 (interner Beta-Teststand)

- Aktueller Zählerstand hat Vorrang: direkte Kartenanzeige, auch während Kontostand und andere Berechnungen warten.
- Zeitraummengen einschließlich laufender Abrechnung bei Veränderungen regulär alle fünf Sekunden; Kontostand und Kosten nach frühestens 60 Sekunden. Tageswechsel und Korrekturen bleiben eigene Auslöser.
- Abrechnungsmenge aus derselben belegbasierten Backendlogik, ohne Geldbeträge oder Abschlagsbuchungen zu berechnen. Keine neue Entität und keine Schemaänderung.
- Abschlagsempfehlung zum geplanten Termin anhand des dann aktuellen Standes, mit gespeicherter Prognosehistorie. Die tägliche Prognose bleibt unverändert.
- Geänderte normale Perioden-Checkpoints bei unabhängiger Originalerfassung gebündelt; Originalbelege bleiben erhalten.

## 0.1.2-beta.29 – R0288 (interner Beta-Teststand)

- Zählerstand und Leistung bei Änderungen je Messrichtung frühestens alle fünf Sekunden aktualisieren. Der letzte vorgemerkte Wert wird auch ohne weitere Meldung übernommen.
- Tageswerte mit 30 Sekunden und längere Zeiträume mit 60 Sekunden Mindestabstand veröffentlichen. Die unabhängige Messwerterfassung bleibt aktiv.
- Kontostände bei normalen Änderungen nach frühestens fünf Minuten berechnen. Zeitabhängige Grundpreise, Tageswechsel und Korrekturen bleiben berücksichtigt.
- Identische Messwerte lösen keine reguläre Neuberechnung aus. Nächtliche Einspeisung bleibt möglich.

## 0.1.2-beta.28 – R0287 (interner Beta-Teststand)

- Historische Abrechnungen: Leeres Archiv öffnet die Erfassung; vorhandene Originale öffnen das native Untermenü mit Erfassen, Bearbeiten und Löschen. Keine Aktions-Dropdown-Auswahl. Nach Speichern direkte Rückkehr zur Verwaltung, nach Löschen des letzten Originals zum übergeordneten Menü. Historische Datensätze, ursprüngliche Vertragsnachweise, Revisionen und Zahlungen bleiben erhalten. Mehrere Originale desselben Zeitraums mit unterschiedlichen Angaben zulässig; exakte Duplikate und veraltete Bearbeitungen werden abgelehnt. Auswahl und Löschbestätigung bleiben explizit.
- Einheitliche Abstände für zusammengehörende Auswahloptionen (16 CSS-px) und getrennte Themenblöcke (30 CSS-px) auf den tatsächlichen nativen Formularzeilen, einschließlich nativer Wrapper und dynamisch ausgeblendeter Eingaben. Freigegebene Preisformulare und bisherige native Menü-Zeilen bleiben erhalten.
- Frontend-Modulimporte übernehmen den aktuellen Release-Parameter des registrierten Einstiegspunkts; die frühere feste Referenz auf R0284 konnte einen veralteten Dialogadapter trotz neuem Integrationsstand ausliefern. Auch PDF.js und sein Worker erhalten denselben Versionsparameter.
- Standard-Regressionen für normale Test-ZIPs; zusätzliche Regressionen mit Voluptuous/Probatio und sonstige erweiterte GitHub-Prüfungen nur nach ausdrücklicher vorheriger Zustimmung. Keine Änderung der persistierenden Datenbankschemata, Langzeitmigration oder Zahlungsregel.

- Lokale Standardabnahme: 3.249 bestanden, 0 fehlgeschlagen, 28 Browserfälle ausgelassen (280 Testmodule, Ersatz-Testläufer mit HA-Stubs). 57 Langzeitmigrationsfälle enthalten. Kein regulärer pytest-, Chromium- oder realer HAOS-Lauf. Siehe RELEASE_R0287.md und tests/Protokolle.zip.

## 0.1.2-beta.27 – R0286 (interner Beta-Teststand)

- Abrechnungsmenü auf drei native Einträge reduziert: Aktuelle Abrechnungen, Historische Abrechnungen und Jahresabrechnungen. Drei aktuelle und fünf jährliche Verwaltungsfunktionen in Untermenüs gruppiert. Jahresabrechnungsbezogene Registerkorrektur eindeutig benannt; Rücknavigation und automatische PDF-Öffnung angepasst. Fachlogik und bestehende Schutzregeln unverändert. Prüfstand: 201 gezielte Regressionstestfälle (lokaler Testläufer mit HA-Stubs, SQLite und JavaScript-Prüfungen) bestanden, darunter Gruppennavigation, Archiv-/PDF-Erstellung, Storno/Wiederöffnung und Registerkorrekturen. Vollständiger pytest-Lauf, Chromium-/HAOS-Prüfung ausstehend.

- Historische Abrechnungen: Bei leerem Originalarchiv direkt zur Erfassung; sonst nur verfügbare Verwaltungsaktionen. Nach Speichern zurück zur Aktionsauswahl, nach Löschen des letzten Originals zurück zu Abrechnungen. Keine erneute Anzeige einer abgeschlossenen Schreibmaske bei Zurück; DE/EN-Hilfe und Beschreibung angepasst. Prüfstand: 35 gezielte Fälle einschließlich Navigation, DE/EN, echter SQLite und synthetischem Lesefehler bestanden (Test-Stubs; vollständiger pytest- und realer HA-Lauf ausstehend).

- Einheitliche Formlogik zur Abrechnungsdauer: bei festen Stichtagen zentral berechnete schreibgeschützte Monatsanzeige, sonst reguläre bearbeitbare Laufzeit; Vertragsassistenten, historische Zeiträume und Zwischenabrechnungs-Stichtage. Regulären Zeitplan und gespeicherte Abrechnungen nicht durch Restmonate ersetzen. Korrigierte Schritt-1-Feldreihenfolge und Beschriftung; kompakte Auswahl der vier Rücksetzbereiche. Prüfstand: 29 gezielte Python-/JavaScript-Regressionsfälle (lokaler Testläufer mit HA-Stubs) bestanden; Rücksetzungshistorie-DOM ebenfalls bestanden. Vollständiger pytest-Lauf, Chromium-Geometrie und HAOS-Laufzeit noch nicht verifiziert.
- Rücksetzungshistorie: breiter, viewportabhängiger Dialog mit vollständigen Spalten und ohne horizontales Scrollen; sehr schmale Ansichten wechseln auf beschriftete Wertzeilen. Native Breitenwerte beim Verlassen wiederherstellen; Daten und Status unverändert. JavaScript-DOM-Regression bestanden; Browser-Geometrie- und reale HA-Prüfung ausstehend (lokales Chromium-Programm fehlt).
- Zustandsveröffentlichungen der Wochen-, Monats- und Jahreswerte bei schnellen normalen Messfolgen zusammenfassen (10 s Mindestabstand, erster und letzter Wert). Unveränderte numerische Messwerte lösen keine identischen Zeitraum-Snapshot-Schreibaufträge aus. Originalmesswerterfassung und geänderte persistente Snapshots unverändert; Periodenwechsel, bestätigte physische Wechsel und registerbezogene Invalidierungen sofort. Auslöser war eine einzelne HA-Core-Zeitwarnung beim Wochenverbrauch (2,347 s); genaue Ursache und reale Wirkung noch nicht nachgewiesen. Keine Protokollfilterung.

- Gesamtabnahme lokal: 3.246 bestandene Fälle in 279 Testmodulen mit Ersatz-Testläufer; keine fehlgeschlagenen Fälle, 27 Chromium-Fälle ausgelassen. Python-/JavaScript-Syntax, JSON, DE/EN-Parität, PDF- und Archivprüfungen. Kein vollständiger pytest-, Browser-, CI- oder HAOS-Lauf. Siehe RELEASE_R0286.md und tests/Protokolle.zip.

## 0.1.2-beta.26 – R0285 (interner Beta-Teststand)

- Private Laufzeitdateien unter `custom_components/verbrauchsmonitor/data/`; automatische verifizierte Pfadmigration. Hauptdatenbank und zugehörige SQLite-Seitendateien bleiben unter /config. HACS erhält das data-Verzeichnis; keine privaten Dateien in Release-Archiven.
- Jahresprognosen frühestens eine Stunde nach Start, täglich ab 00:05, bei verpassten Terminen, fehlenden, ungültigen oder mehr als 25 Stunden alten Ergebnissen, sowie bei relevanten Änderungen. Gültige bestehende Ergebnisse werden nach Neustart wiederhergestellt.
- Ein gemeinsamer Prognose-/Empfehlungs-/Lern-Worker mit mindestens fünf Minuten Startabstand; Verbrauch vor Einspeisung. Tägliche Empfehlung frühestens 00:35, intern centgenau, Anzeige volle Euro, keine Fünf-Euro-Schwelle. Interner Stundenlernzyklus ohne weitere finanzielle Veröffentlichung.
- Initiale Kontostände je logischem Zähler getrennt von der Startwarteschlange, ab 15 Sekunden und mit mindestens zehn Sekunden Startabstand. Vollständige reguläre Integritätsprüfung frühestens fünf Minuten nach Start; laufende Belegsicherung und Wiederholung bleiben unmittelbar möglich.
- Timing-Diagnosen nur auf DEBUG, tatsächliche Fehler weiterhin sichtbar. Quellenzuordnungsfenster und lokale Historienauswertung optimiert, exakter versionierter Kalibrierungscache.
- Ausschließlich Beta und Prod, dauerhafte kumulative Updates auch bei mindestens 24 ausgelassenen Releases. Zahlungen und erhaltene Abschläge ohne zusätzliche Zahlungsfreigabe. Keine Änderung der fachlichen Abrechnungs- und Zahlungsergebnisse durch die neue zeitliche Entkopplung beabsichtigt.
- Öffentliche Freigabe weiterhin gesperrt; Nachweise und Grenzen in RELEASE_R0285.md.

## 0.1.2-beta.25 – R0284 (interner Beta-Teststand)

- Historische Abrechnungen: zusätzliche, versioniert gespeicherte Plausibilitätshinweise (Zählerstandsdifferenz und Netto/Brutto/Steuer). Keine Änderung der Originalwerte.
- Statischer, lokaler DE/EN-Hilfekatalog ohne dynamische Formatvariablen; Fix für fehlenden current_advance und weitere gleichartige Platzhalter.
- Messquellenwarnung nach 60 Sekunden; Lücken weiterhin sofort intern erfasst. Quellenbezeichnungen statt UUIDs.
- Technische IDs in historischen Reparaturdialogen entfernt; Buchungsinformationen in Bestätigungsdialogen gegliedert.

- Weitere ersetzte Menüs geprüft: veraltete Zählertausch-Menüübersetzungen entfernt; die interne Kompatibilitätsroute öffnet weiterhin direkt die Zählerverwaltung. Automatische Abrechnung bleibt aus der Menüliste entfernt. Browserprüfung auf kurzzeitiges Einfügen, Entfernen oder Ausblenden von Menüzeilen erweitert.

- Alte Rückkehr-Menüeinträge aus allen nativen Menüdefinitionen und DE/EN-Menüübersetzungen entfernt. Zurück ausschließlich über den Footer; kein nachträgliches Ausblenden von Menüzeilen. Einheitliches Abrechnungsmenü auch nach Archivierung.
- Navigationstests für alle sieben nativen Menüarten einschließlich Rückkehrpfaden und Chromium-DOM-Fixture ergänzt; vollständige HA-Abnahme weiterhin ausstehend. Prüfstatus siehe RELEASE_R0284.md.

## 0.1.2-beta.24 – R0283 (interner Beta-Teststand)

- Dokumentarische historische Abrechnungen: Pflichtfelder Vertrag und Zeitraum, optionale Originalwerte, Revisionen, getrennt von laufenden Buchungen, PDF und Löschsicherung.
- Serviceort, versioniertes PDF-Raster und Disclaimer, Blätterfunktion in der Archivvorschau, Speicher-/Schließen-Reihenfolge.
- Vertragszuordnungen vorprüfen, Fehlermeldungen mit Rückweg; logische Bereichsänderung in zwei Eingabeschritten. Datum und Uhrzeit beim physischen Wechsel getrennt; Standard 08:00 Uhr.
- Kontext-Hilfe für native Dialoge und überarbeitete Kurzkapitel der Bedienungsanleitungen; Messwertanzahl auch bei nur einer Seite; verständliche Buchungslabels ohne interne ID.
- Verbindliche Beta/Prod-Regeln und Einschränkungen siehe RELEASE_R0283.md.

- Abrechnungszeitraum und verifizierte Anfangsstände entkoppelt: neuer Kalenderzeitraum auch bei ausstehendem Abschluss sichtbar, keine ungesicherten Salden/Prognosen. Persistente Vorwarnungen 30/7/1 Tage, sofortige Abschlussmeldung, tägliche und ereignisbezogene Wiederprüfung statt endgültigem Stopp bei fehlenden Angaben. Stichtagsbezogene Preisanzeige und 25-jährige Abschlussregression mit SQLite.

- Eigenes Originalmesswertarchiv für automatische Prognosehistorie und belegte stündliche Lernwerte; Recorder bleibt optionale Altdatenquelle. Offene optionale Recorder-Wiederholungen blockieren eine mit vollständigen lokalen Grenzbelegen reproduzierbare Abrechnung nicht mehr. Fehler beim Lesen lokaler Grenzbelege werden nicht durch fremde Daten verdeckt.
- JSON-Export und manuelle SQLite-Sicherung enthalten auch beim Sicherungsbeginn dauerhaft quittierte Eingangsmesswerte; keine Änderung der laufenden Eingangswarteschlange. Verifizierte, dauerhaft publizierte Sicherungen und atomare JSON-Dateiexporte. Erweiterte Wiederherstellungsregressionen; reale HA-/Supervisor-Abnahme noch ausstehend.
- Weitere kumulierte Zukunftsabsicherung siehe `docs/ARBEITSSTAND_NACH_R0282.md`. Keine Prod-Freigabe.

## 0.1.2-beta.23 – R0282 (interner Beta-Teststand)

- Periodenübergreifende Konsistenzprüfung wirksamer archivierter Überlaufnachweise. Historische Registerereignisse und belegte Rohwerte separat im Messjournal dokumentierbar (DE/EN-Dialog, versionierte Korrektur/Widerruf, exakte historische Energie, Konfliktkennzeichnung, atomare Speicherung). Automatische Erfassung beobachteter Rückgänge, operative Auswertung bestätigter Registerepochen in unterstützten Zeitraum- und Kontostandsberechnungen, gemeinsame Vorschau und atomare Journal-/Archivkorrektur. Neue reproduzierbare Archive frieren bestätigte Registerbelege ein und prüfen diese beim Commit erneut. Nicht belegte Rückgänge und nicht reproduzierbare Fälle bleiben gesperrt; vollständige Prognose-/Mehrinstallationsunterstützung offen.

- Belegte historische physische Registerresets und Überläufe: versionierte Ergänzung, Ersetzung und Widerruf von Nachweisen, atomare Mehrarchivkorrektur, reproduzierbare logische und physische Teilarchive sowie datierte Zuordnungsfenster, DE/EN-Assistent und Bericht. Unveränderte Originale und Live-Journale. Nicht rekonstruierbare und nicht gemeinsam korrigierbare Archive bleiben gesperrt.
- Messwertlisten und Korrekturauswahl paginiert (200 je Seite, keine Gesamtkappung); feste 120-Zeichen-Grenze in Topologiepfaden entfernt.
- Separater Einspeisegrundpreis, entkoppelte Abrechnungssnapshots und vollständige Zeitraum-Reset-Historie.
- Gemeinsame Reparatur unabhängiger Register-ID-Kollisionen, belegte aktive Messjournal-Neuidentifikation mit eingefrorenem Original und Weiterleitung.
- Widersprüchliche innere Archivgrenzen in vollständigen Mehrperioden-Abrechnungen, auch vertragsübergreifend und bei nachgewiesenen internen physischen Wechseln.
- Gemeinsame belegte Neuordnung mehrerer Zahlungen, unveränderte Originalarchive; native DE/EN-Dialoge.
- Künstliche Monats-/Betrags-/Nachweisgrenzen teilweise entfernt; verbindliche Regressionen erweitert. Details und verbleibende Fachgrenzen: `ARBEITSSTAND_NACH_R0281.md` im Entwicklungs-Dokumentationsverzeichnis.
- Interner Beta-Teststand, keine Prod-Freigabe.

## 0.1.2-beta.22 – R0281 (interner Beta-Teststand)

- Kumulierte historische Korrekturen der Arbeitsstände 01–08, einschließlich Registerkonflikten, datierter Vertragszuordnungen und Korrekturabrechnungen.
- Belegte äußere Datumsgrenze und isolierter Vertragsperiodenplan gemeinsam korrigierbar; alte Transaktionsabsichten bleiben lesbar.
- DE/EN-Anleitungen: vier praxisorientierte Hauptkapitel, jeweils automatische und manuelle Ablesung. Langzeitmigrationen erweitert geprüft; ausschließlich Beta und Prod, Zahlungsregel unverändert.
- Keine Prod-Freigabe; verbleibende Fachgrenzen im Prüfbericht.

## 0.1.2-beta.21 – R0280 (interner Beta-Teststand)

- Jahresabschluss und Wiederanlauf nach unterbrochenen Wechseln; gleichzeitige Zähler-/Vertragswechsel mit belegten Grenzen. Physische Aufteilung/Zusammenführung bei erhaltenen logischen Registern sowie Erfassungsartwechsel.
- Nachträgliche belegte Grenzkorrekturen, mehrjährige Prognosehistorie, Berlin als Ersatzstandort; zusätzliche Cent-Paritätsprüfungen und historische Zahlungszuordnung.
- Stabile historische Messwertauswahl, lokalisierte Beschriftungen, explizite Bestätigungen, Archivieren getrennt von Löschen; Kartenkennzeichnung der Erfassungsart und kompakter Kopfbereich. Kalendererweiterung für kompatible HA-Datumsdialoge.
- Langzeitmigrationen erhalten; ausschließlich Beta und Prod. Unklare historische Zuordnungen und logische Registeraufteilungen bleiben gesperrt. Keine Prod-Freigabe. [Änderungen](RELEASE_NOTES.md).

## 0.1.2-beta.20 – R0279 (interner Beta-Teststand)

- PDF-Layoutversion 3: adaptive Spalten bei gleicher Schriftgröße, alte Layoutversionen unverändert.
- Archivdialoge: neueste Abrechnung zuerst, explizite Auswahl, lokalisierte Datumsangaben. Letzter Zählerstandsdialog mit „Fertigstellen“.
- Gespeicherte Zählerstandseingaben, Korrekturen und Löschungen: Bestätigung führt zum Hauptmenü, abgeschlossene Navigationshistorie wird verworfen.
- Keine neue Datenbankschemaversion; Beta/Prod und Zahlungsregel unverändert. [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0279.md`).

## 0.1.2-beta.19 – R0278 (interner Beta-Teststand)

- Physische Teilabrechnung auch bei datierten Vertragsfenstern mit Wechselkette und eindeutig belegten physischen Identitäten; kein Schätzen bei unklaren Buchungszuordnungen.
- 84 zusätzliche verpflichtende Stichtags-/Erfassungsartregressionen mit unabhängigen Sollwerten, kombiniertem Steuer-, Zahlungs- und Zeitgrenzenraster sowie DE/EN-Karten-/PDF-Prüfung; Release-Gate erweitert.

- Gemeinsamer finanzieller Stichtag für manuelle und automatische Messwerte; anteiliger Grundpreis auch innerhalb des laufenden Tages, mit Zeitzonen- und Schaltjahrbehandlung. Stichtag in neuen aktuellen Zwischenabrechnungen eingefroren; historische Originale unverändert.
- Prognose-Restgrundpreis und Monatsdurchschnitt auf dieselbe Zeitbasis abgestimmt. Hinweis bei älterer Messung bezeichnet den letzten Zählerstand statt den finanziellen Stichtag.
- Verpflichtende Regressionen zur Erfassungsart- und Stichtagsparität; Veröffentlichungssperre bleibt aktiv.

## 0.1.2-beta.18 – R0277 (gesperrter Beta-Arbeitsstand)

- Selektive Zwischen- und Jahresabrechnungen mit eingefrorener Auswahl. Physische Wechselketten: geprüfte Teilbeträge, Cent-Erhaltung und Sperre bei uneindeutiger Zuordnung.
- Neue PDF-Tabellen mit einheitlicher Schriftgröße und Umbruch. Historische Originale bleiben unverändert.
- Nur Beta und Prod; direkte Langzeitupdates ohne Zwischeninstallationen. Datenschutz und Karten-/Abrechnungsparität sind Pflichtprüfungen.

## 0.1.2-beta.17 – R0276 (Beta-Teststand)

- Abrechnung: ungeklärte historische Buchungen gesondert kennzeichnen, nicht zum vorläufigen Saldo addieren. Keine automatische Löschung oder Gleichsetzung eigenständiger Buchungs-IDs. Jahresabrechnung bei fehlender Zuordnung blockieren.
- Tariflicher Grundpreis pro physischem Verbrauchszähler, auch bei gemeinsamen Abschlagsplänen; detaillierte Ausweisung nach physischer Installation und Tarifzeitraum. Wechsel ohne Doppelberechnung.
- Getrennte Verbrauchs-/Einspeise-PDFs mit stabilen Dokumentidentitäten, Umschaltung und Einzel-Download in einer gemeinsamen Archivansicht. Gemeinsamer atomarer Archivdatensatz und Lebenszyklus; alte Originale unverändert.
- Vertragstestmatrix 1/2/10/100 Zähler, Zahlungen, Tarifwechsel und Migrationen. Beta und Prod, keine Dev-Stufe. [Änderungen](RELEASE_NOTES.md).

## 0.1.2-beta.16 – R0275 (Beta-Teststand)

- Gemeinsamer Einrichtungsdialog mit initialer Wahl der automatischen/manuellen Zählerablesung, richtungsbezogenem Umschalten, sichtbarkeitsabhängigen Entitätsfeldern und Pflicht-Zählernummer für neue Zähler. Ausgeblendete Entitäten werden beim Speichern manueller Richtungen ignoriert. Vorhandene Installationen bleiben unverändert.
- Zählermenü neu geordnet; manuelle Lese-, Korrektur- und Löschdialoge auf tatsächlich vorhandene manuelle Beobachtungen eingeschränkt. Historische Zähler standardmäßig ausgeblendet, neueste zuerst einblendbar. Automatische Zeilen weiter über die belegte automatische Quelle und den gewählten Recorder-Zeitraum abgegrenzt.
- Einheitliche Hinweise (fette Überschrift, je Meldung eine Zeile mit Bindestrich), aktuelle manuelle Ablesung mit tatsächlichem Ablesedatum, klarere Abrechnungsmenüs, hervorgehobene Datenbankoptimierungs-Rückmeldung. Scrollhinweis im gruppierten Aktionsmenü.
- Gemeinsame saisonale Prognosemodelle für automatische und manuelle Quellen: Normierung auf die bereits durchlaufenen Kalenderzeiträume, belastbare Historie, chronologischer Modellvergleich, energiegewichtete künftige Preise. Keine Änderung der Zahlungsregel, historischen Archive oder Datenbankschemata.
- Ausschließlich Beta und Prod; kumulative Langzeitmigrationen bleiben bestehen. Reale HA-Abnahme und verbleibende Fachvarianten siehe `RELEASE_R0275.md`.

## 0.1.2-beta.15 – R0274 (Beta-Teststand)

- Abrechnungsdiagnose unterscheidet fehlende Pflichtfelder, Quellenausfall, ungültige Messwerte, Zuordnungskonflikte und interne Berechnungsfehler. Ältere manuelle Messwerte können als datierter Abrechnungsstand angezeigt werden, nicht als aktueller Sensorwert.
- Monatsdurchschnitt (Energie plus anteiliger Grundpreis, ohne Buchungen), Zeitfortschritt, Zahlungssumme, Grundpreis und Leistungsdarstellung zentral im Backend; keine fachliche Ersatzberechnung in der Karte. Bestehendes Layout bis auf dezenten Hinweis unverändert.
- Beta/Prod und Langzeitmigration unverändert. Historische Abrechnungen unverändert.

## 0.1.2-beta.14 – R0273 (Beta-Teststand)

- Langzeit-Updates: lückenlose versionsbasierte Migrationen unabhängig von Release-Sprüngen, transaktionssicherer SQLite-Backfill, geprüfte unveränderliche Migrationssicherungen, atomare Legacy-JSON-Übernahme und Schutz vor unbekannten Schemata. Konfigurations- und Historienerhalt bei direkten Altversions-Updates. Neue Regressionstests und verbindliche langfristige Migrationsrichtlinie; keine Schema- oder Layoutänderung.

- Zusätzliche Absicherung: SQLite verhindert Transaktionsabschluss, manuelle Versionsmarker und Datenbankwechsel innerhalb eines Migrationsschritts. Fehlende Hauptdatenbank bei vorhandener Sicherung oder Journal blockiert den Start statt einen leeren Bestand anzulegen. Keine Änderung der Zahlungsregel oder des Dashboard-Layouts. [Release Notes](RELEASE_NOTES.md) · [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0273.md`).

## 0.1.2-beta.13 – R0272 (Beta-Teststand)

- Jahresabrechnungsarchiv: Stornieren, Wiederöffnen, eingeschränkte Ersatzabrechnung und Aufteilung an einem beliebigen inneren Stichtag bei vollständigen, eindeutigen physischen Messketten ohne datierte Zuordnungsfenster. Originale bleiben unverändert.
- Abschläge nach eingefrorenen Fälligkeiten und tatsächlichen Buchungsdaten getrennt; Rundungsreste tarifbezogen und bei weiteren Teilungen nachvollziehbar. Automatische Anker-/Tariffortschreibung bei vollständiger aktiver Teilkette.
- Buchungsdialog: datierte historische Zuordnungen prüfen; belegte Altverträge und stillgelegte Zähler zulassen. Buchungsänderungen und Löschungen dauerhaft mit Vorher-/Nachher-Snapshot protokollieren. Stale-Dialog-Schutz, idempotente Wiederholung, keine Wiederbelebung gelöschter Legacy-Buchungen, Import schützt das Änderungsprotokoll.
- Bestehende Zahlungsregel unverändert: fällige Abschläge zählen automatisch; erfasste Buchungen ohne weitere Freigabe. Dashboard-Layout unverändert. DE/EN-Handbücher aktualisiert.
- Nur Beta und Prod; keine vollständige Lebenszyklus- oder Prod-Freigabe. [Release Notes](RELEASE_NOTES.md) · [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0272.md`).

## 0.1.2-beta.12 – R0271 (Beta-Teilstand)

- „Ø im Monat:“ auch für Einspeisung; für beide Richtungen ausschließlich informativ, aus dem jeweiligen Abrechnungsbeginn und den bereits berechneten Beträgen. Keine Änderung der übrigen Kartenanordnung oder der Finanz-/Prognoseformeln.
- Rückwirkende Zuordnungskorrektur: abweichender Abrechnungsbeginn mit eindeutigem historisiertem Anfangsstand; widerspruchsfreie dokumentierte physische Wechsel. Ursprüngliche Anfangsstände und physische Datensätze bleiben erhalten. Prüfung auch an der dauerhaften Transaktionsgrenze.
- Fehlende oder widersprüchliche Grenzstände, abgeschlossene überlappende Jahresabrechnungen und nicht eindeutig zugeordnete Finanzdatensätze bleiben geschützt. Keine automatische Umbuchung. Gezahlte/erhaltene Zahlungen und fällige Abschläge weiterhin ohne Zusatzfreigabe.
- Entwicklungsrichtlinien: ausschließlich Beta und Prod. Zweisprachige Bedienungsanleitungen aktualisiert.

- [Release Notes](RELEASE_NOTES.md) · [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0271.md`).

## 0.1.2-beta.11 – R0270 (Beta-Teilstand)

- Zwei getrennte Aktionen im Zählermenü: falsche ursprüngliche Vertragszuordnung korrigieren und tatsächlichen Vertragswechsel mit Stichtag durchführen.
- Bestehende Vertragszuordnung im normalen Zählereditor gesperrt; Backend- und Journalvalidierung verhindern alternative Änderungen an etablierten Zuordnungen. Neue Zähler und erstmalige Inbetriebnahme bisher unzugeordneter Richtungen bleiben möglich.
- Richtungsbezogene Korrekturen bei eindeutiger ursprünglicher Zuordnung mit belegtem gleichen Abrechnungsbeginn; bei widersprüchlichen Buchungen, Grenzwerten oder historischer Zuordnung sicher abbrechen. Keine automatische Umbuchung.
- Dauerhaft protokollierte Änderungen, Wiederanlauf über SQLite-Journal; archivierte Abrechnungen, acht Periodenwerte und geleistete Zahlungen bleiben erhalten. Fällige Abschläge zählen ohne Zusatzfreigabe.
- Beide versionierten PDF-Bedienungsanleitungen aktualisiert. Dashboard unverändert.

- [Release Notes](RELEASE_NOTES.md) · [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0270.md`).

## 0.1.2-beta.10 – R0269 (Beta-Teilstand)

- Zählermenü: vier Gruppen, direkter Zählertausch und bedarfsabhängige Zählertauschkorrektur; eigener Bereich für automatische und manuelle Beobachtungen.
- Lokales Journal: belegbare historische automatische Werte anzeigen, korrigieren und nach Bestätigung löschen. HA-Rohdaten bleiben unverändert. Aktuelle Messwerte und geschützte Berechnungsgrenzen sind nicht frei editierbar.
- Getrennte Unterdialoge, alte Werte als Referenz, erneute Prüfung vor Speicherung, präzisierter Hinweis zu Folgepreisen. Zweisprachige Bedienungsanleitungen aktualisiert.
- Fällige Abschläge und erfasste Zahlungen bleiben ohne Zusatzfreigabe; archivierte Abrechnungen unverändert.

- [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0269.md`).

## 0.1.2-beta.9 – R0268 (Beta-Korrektur)

- Zwischenabrechnung: nachweislich dem Vertrag und der Richtung zugeordnete historische Buchungen ohne rekonstruierbaren Zähler separat erfassen; Originalbuchung unverändert archivieren. Vorläufiger Saldo, keine erfundenen Messwerte. Fehlende Messhistorie blockiert weiterhin die endgültige Jahresabrechnung.
- Möglicherweise überlappende gemeinsame Standardabschläge bei historischen Abschlagsbuchungen nicht zusätzlich im vorläufigen Vertragssaldo ansetzen. Eigenständige Zähler und explizite Buchungen bleiben unverändert.
- Verbleibende Zeit im Saldenblock, 3 px oberhalb der Unterkante. Zeitfortschritt und Restanteil ergeben zusammen exakt 100,00 %. Aktualisierung auch bei manuellen Zählern ohne neue Messwerte.
- Zweisprachige Bedienungsanleitungen, Regressionstests und technische Dokumentation aktualisiert.
- [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0268.md`).

## 0.1.2-beta.8 – R0267 (Beta-Teilstand)

- Eigenständige logische Zähler unabhängig von manueller oder automatischer Quelle abrechnen; Konditionen gemeinsam nutzbar, Buchungen getrennt. Bestehende gemeinsame Abrechnungsgruppen bleiben unterstützt.
- Eindeutig belegte historische Zähler-Snapshots für verwaiste Buchungszuordnungen berücksichtigen; bei fehlendem Nachweis mit genauer Diagnose abbrechen. Referenzierte Zähler nicht ungesichert löschen.
- Folgetarife bei laufenden Verträgen synchron halten; neue Nullwerte nur mit Vertragsende. Preiswechsel zum Periodenbeginn, ohne historische Abrechnungen umzuschreiben.
- Manuelle Zählerstandsverwaltung in DE/EN eindeutig beschriften. Dashboard-Layout unverändert.
- Zweisprachige, versionierte PDF-Bedienungsanleitungen mit anklickbarem Inhaltsverzeichnis, Lesezeichen und Rücklinks.
- [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0267.md`).

## 0.1.2-beta.7 – R0266 (Beta-Korrektur)

- Prognose: globalen Zeitimport auch bei manueller Erfassung verwenden; lokale Überschattung entfernt.
- Vertragsweite Grundpreise und Standardabschläge: automatische Quellen haben bei gemeinsamem Vertrag Vorrang vor zusätzlichen manuellen Quellen. Explizite individuelle Abschläge bleiben ihrer Zuordnung treu. Unabhängige Altzähler ohne gemeinsame Vertrags-ID werden nicht zusammengefasst. Einheitliche Eigentümerwahl für Live-Abrechnung, Berichte und Vorschauen.
- Bestehende Buchungen, Tarifhistorien, eingefrorene Abrechnungen und Kartenlayout bleiben unverändert. Keine zusätzliche Zahlungsbestätigung.

## 0.1.2-beta.6 – R0265 (Beta-Teilstand)

- Exakte Journalgrenzen auch bei automatischer Quelle und über bestätigte physische Wechsel hinweg berücksichtigen. Löschmarkierungen verhindern Wiederverwendung des gelöschten Grenzwertes.
- Journalverwaltung auf bestätigte ausgetauschte Zähler mit eindeutigem Snapshot erweitert; alte und aktive Installation getrennt.
- Manuelle Erfassungsart im bestehenden Bearbeitungsformular erhalten; Journalwerte nach Zählerwechsel gegen den physischen Anfangsstand statt gegen den alten Abrechnungsanfangsstand prüfen. Tatsächlicher Beobachtungszeitpunkt darf nicht durch einen späteren Veröffentlichungszeitpunkt ersetzt werden.
- Nur Beta/Prod, fällige Abschläge und erfasste Zahlungen unverändert ohne Zusatzfreigabe. Layout unverändert bis auf die korrekte Auswahl der bestehenden manuellen Quelle im Bearbeitungsfeld.
- [Änderungen](RELEASE_NOTES.md); [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0265.md`).

## 0.1.2-beta.5 – R0264 (Beta-Teilstand)

- Ausschließlich Beta und Prod; separaten Entwicklungsarchiv-Buildpfad entfernt. Regressionstestduplikate bereinigt, feste Sollwerte erhalten.
- Zähler & Zählerstände: manuelle Zähleranlage ohne externe Quelle, persistente Journalerfassung/-anzeige/-korrektur/-löschung, native manuelle Quellen und exakte Zeitraum-/Abrechnungsgrenzen; dokumentierte manuelle PDF-Beobachtungen eingefroren. Quellenwechsel und physische Mehrfachwechsel weiterhin nicht fertig.
- Folgetarife zentral vor Speicherung/Promotion/automatischer Abrechnung validiert, aktuelle Preise bei leerem Folgewert, Nullwerte gültig. Automatische Zahlungsregel unverändert.
- Details, tatsächlich ausgeführte Prüfungen und offene Funktionen: `RELEASE_R0264.md` im Dokumentationsarchiv. Keine Prod-Freigabe.

## 0.1.2-dev.1 – R0263 (nicht freigegebener Arbeitsstand)

- Folgekorrekturen auf Basis der verfügbaren R0261 neu aufgebaut; Preise, Import, Abrechnungsdialog, archivierte Verträge und genehmigte Darstellungsänderungen.
- Protokollgrundlage für manuelle/automatische Zählerstände und Topologieplanung ergänzt. Noch keine produktive Einbindung. Kein HACS-/Beta-Release.
- [Änderungen](RELEASE_NOTES.md); [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0263.md`).

## 0.1.2-beta.3 – R0261 (Beta)

- Dashboard-Layout R0258 wiederhergestellt; fällige Abschläge und erfasste Zahlungen ohne Zusatzfreigabe in der zentralen Abrechnung berücksichtigt.
- Bestehende Daten und eingefrorene Abrechnungen bleiben erhalten.

## 0.1.2-beta.2 – R0260 (Beta-Teststand)

- Planmäßige Abschlagsrechnung und Monatsgruppen wieder sichtbar, tatsächliche Buchungen separat. Plan- und Ist-Salden aus demselben Backend; Prognose und PDF zeigen beide Grundlagen.
- Feste R0258-Referenzwerte für typische Abschlagsfälle; keine künstlichen Buchungen oder Migration von Fälligkeiten in Zahlungen.

## 0.1.2-beta.1 – R0259 (Beta-Teststand)

- Vertrags- und Abrechnungsdaten validiert; getrennte richtungsspezifische Vertragszuordnungen mit Datum und bestätigtem Grenzstand, wiederholte Wechsel und Abrechnung ehemaliger Verträge.
- Fällige und geleistete Zahlungen getrennt; Grundpreise und Abschlagssätze werden je Vertragsrichtung unabhängig von der Zählerreihenfolge zugeordnet.
- Vertrags- und Zählerarchivierung mit Historienerhalt, Backup-Schutz und wiederanlaufbarer SQLite-Schreibabsicht; widersprüchliche historische Daten sperren Berechnungen.
- Neuer monatlicher Gesamtabschlag bei Guthaben und Nachzahlung; gemeinsame Vertragsprognose über wechselnde und ehemalige Zähler, ein Vorschlag je Vertrag und Richtung.
- Bestehende finalisierte Abrechnungen unverändert; geschlossene Zuordnungsintervalle nicht nachträglich überschreiben. Praktische HA-, HACS- und Wiederherstellungstests bleiben offen.
- [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0259.md`).

## 0.1.1 – R0258 (Prod-Paket)

- Fachlich unveränderte Übernahme des Beta-Stands R0258; ausschließlich Release-Metadaten und Dokumentation angepasst.
- [Release Notes](RELEASE_NOTES.md) seit Prod 0.1.0; [Freigabeprotokoll](docs/Dokumentation.zip) (`RELEASE_PROD_0.1.1.md`).
- Automatisches nächtliches HA-Backup und reale Wiederherstellung sind noch nicht bestätigt; externe CI-Prüfungen vor Veröffentlichung erforderlich.
- Verbesserung der Benutzerführung bei während Backups gesperrten Schreibfunktionen und Prüfung unterbrochener Speichervorgänge als spätere Aufgabe; Backup-Schutz unverändert.

## 0.1.1-beta.1 – R0258 (Beta-Teststand)

- Prognosesensoren liefern den aktuellen Zählerstatus für die Kartenfilterung. Die Zuordnung bleibt auch beim Wiederherstellen älterer Prognosestände und beim gemeinsamen Berechnen beider Sensorwerte erhalten.
- Regressionen: tatsächliche Backend-Ausgaben in der Dashboard-Karte, Zähler-/Richtungstrennung, Wiederherstellung älterer Snapshots; wiederholte simulierte HA-Backups mit SQLite-Laufzeitspeicher und interner Sicherung.
- Nur Beta und Prod als Entwicklungs-/Veröffentlichungsstufen; bestehende Historie bleibt unverändert. Kein Eingriff in Berechnungsformeln oder Datenbankschema.
- [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0258.md`). Prod-Freigabe weiterhin von praktischen HA-Tests abhängig.

## 0.1.1-beta.1 – R0257 (Dev/Beta-Teststand)

- Backup-Lebenszyklus: HA-Pre-/Post-Hooks, asynchrone Zulassung von Datenbank-/Dateioperationen mit begrenzter Executor-Belegung, Entleerung laufender Operationen einschließlich abgebrochener Aufrufer; keine manuelle Entfernung von SQLite-Journalen. WAL und `synchronous=FULL` bleiben erhalten.
- Prognose: getrennte Vertragsprojektion wie beim Kontostand, tatsächliche bisherige Abrechnungsbeträge, wiederholbare Lernspeicher-Initialisierung, letzter gültiger Prognosestand mit expliziter Kennzeichnung und Gültigkeitsprüfung.
- Darstellung: HA-Theme-Variablen für Prognose einschließlich Text, Hintergrund, Rahmen und Statusfarben. Closure-Bindungen im Abrechnungsbericht explizit.
- [Release Notes](RELEASE_NOTES.md); [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_R0257.md`). Keine Prod-Freigabe ohne HA-Laufzeitnachweise.

## 0.1.0 – R0256 (Dev-Korrektur, Prod-Freigabekandidat)

- HACS/hassfest: optionale Recorder-Abhängigkeit, Energiekategorie, UI-Konfigurationsschema, gültige Fehlerübersetzungen und vollständiger MIT-Lizenztext. CI-Testabhängigkeiten ergänzt. Keine Änderung der Berechnungs- oder Datenbanklogik.

## 0.1.0 – R0255 (Prod-Freigabevorbereitung)

- Release Notes: [Zusammenfassung seit Prod 0.0.1](RELEASE_NOTES.md) als zentrale, lesbare GitHub-Release-Beschreibung für HACS; verbindliche Pflege und Versionsprüfung im Release-Workflow. Keine Änderung der Integration oder Revision.

- Fachlich unveränderter Beta-Stand R0255; Release-Kanal, Version und HACS-Asset auf Prod umgestellt. Keine neue Entwicklungsrevision.
- Zählertausch, getrennte Abrechnung, direkte PDF-Anzeige, optionale Messrichtungen sowie Energie- und Leistungsumrechnung (Issue #2).
- Korrekte Sensorzustandsklassen. Verbrauchs- und Einspeiseabrechnung, direkte PDF-Anzeige und meldungsfreies Protokoll laut praktischer Anwenderprüfung mit R0255.
- Automatische Downloadstatistik, feste Asset-Namen, HACS-/hassfest-Workflow und gebündelte Dokumentation. Externe Freigabeprüfungen stehen noch aus.
- Praktische Startdatumprüfungen bei Neuanlage und Zählertausch sowie Startzeitoptimierung auf Beta 0.1.1 verschoben; keine bestandene Laufzeitprüfung behauptet.
- [Prüfstatus](docs/Dokumentation.zip) (`RELEASE_PROD_0.1.0.md`).

## 0.1.0-beta.1 – R0255 (Beta-Teststand)

- Abrechnung erstellen und öffnen: Menü-Rückgabe mit explizit fehlenden Platzhaltern sicher normalisieren; direkter PDF-Aufruf nach gespeichertem Archiv für beide Messrichtungen und Zählerwechsel.
- Wiederholte Übermittlung nach Commit liefert dieselbe Archiv-ID; kein erneuter Datenbankeintrag. Unerwartete Fehler werden protokolliert und lokalisiert angezeigt. Bei Präsentationsfehler nach Speicherung ist die erneute Anzeige ohne neue Abrechnung möglich.
- Keine Änderung an Berechnungen, Sensoren, Datenbankschema oder historischen Abrechnungen. Prüfumfang: [R0255](docs/Dokumentation.zip) (`RELEASE_R0255.md`).

## 0.1.0-beta.1 – R0254 (Beta-Teststand)

- Spiegel-Sensoren: feste, zur Messrolle passende Geräte- und Zustandsklassen bereits bei Instanziierung; kumulative Energiezähler `energy` / `total_increasing` / `kWh`, Leistungswerte `power` / `measurement` / `W`. Keine Übernahme inkompatibler Quell-Zustandsklassen, auch bei ungültigen oder fehlenden Quellwerten.
- Alle acht Zeitraum-Sensoren behalten ihre zulässigen Klassen. Keine Änderung der Messwertnormalisierung, Berechnung, Entity-IDs oder Datenhaltung. Bestehende Recorder-Statistik nicht automatisch umschreiben.
- Prüfumfang und Grenzen: [R0254](docs/Dokumentation.zip) (`RELEASE_R0254.md`).

## 0.1.0-beta.1 – R0253 (Prod-Freigabevorbereitung)

- GitHub-Downloadstatistik mit automatischen Badges und unveränderlichen Asset-IDs.
- Eigenständige Pflichtprüfungen für HACS und hassfest; Release-Dateinamen und Schutz vor Überschreiben bereits veröffentlichter Releases.
- Korrekte Dokumentationsverweise auf das ZIP-Archiv, fiktive README-Beispiele und erweiterte Prüfung auf Laufzeit-/Cache-Dateien.
- Prüfumfang und offene externe Abnahmen: [Release-Vorbereitung](docs/Dokumentation.zip) (`RELEASE_VORBEREITUNG.md`).

## 0.1.0-beta.1 – R0252 (Beta-Teststand)

- GitHub-Issue #2: zentrale Normalisierung von Energie auf kWh und Leistung auf W; Messwerterfassung, Zeitraumgrenzen, Reset, Historie, Statistik und Darstellung.
- Keine ungefragte Umrechnung historischer Abrechnungen; unklare alte Zeitraumwerte nicht automatisch umrechnen. Details: `RELEASE_R0252.md`.

## 0.1.0-beta.1 – R0251 (Beta-Teststand)

- Startzeitpunkt der Zeitraumwerte bei erster gültiger Erfassung initialisieren und bei Zählerwechsel/Neustart erhalten; unabhängige Wiederherstellungsquellen.
- Austauschvorschläge nur anhand vorbereiteter Kandidaten nummerieren; direktes Öffnen gespeicherter Abrechnung; robustere kombinierte Zählerformular-Erkennung und Cache-Invalidierung.
- Prüfumfang und Grenzen: `RELEASE_R0251.md` in `docs/Dokumentation.zip`; Startzeitoptimierung bleibt separat.

## 0.1.0-beta.1 – R0250 (Beta-Teststand)

- Kombizähler: mindestens ein vollständiges Paar aus Zählerstand und Leistung; weitere Richtung ohne Pflicht zur Konfiguration. Kein Abrechnungsposten oder Sensor für leere Messrichtungen, spätere Ergänzung mit Vertragsprüfung möglich. Keine unnötigen Warnungen oder „(optional)“-Zusätze im kombinierten Dialog.
- Projektarchiv: dauerhafte Bündelung von `docs/Dokumentation.zip`, Regressionstests und Protokollen im Release-Builder; Wiederherstellung in der Entwicklungskopie. Prüfumfang und Grenzen: `RELEASE_R0250.md` in `docs/Dokumentation.zip`.

## 0.1.0-beta.1 – R0249 (Beta-Teststand)

- Abrechnung nach Zählertausch: physische Vorgänger mit unbekanntem Installationsdatum bleiben im Abrechnungssnapshot enthalten. Chronologisch geführte Bestätigung je physischem Abschnitt und Messrichtung, lokalisierte bekannte Grenzstände, abweichende Eingaben nur im neuen Abrechnungssnapshot. Widersprüchliche Wechselhistorie wird abgewiesen. Bestehende zentrale Berechnung und archivierte Abrechnungen unverändert.
- Zeitraumwerte: bekannte explizite Rücksetzzeitpunkte des logischen Zählers beim Austausch journalisieren und aus vorhandenen Nachweisen wiederherstellen. Karte verwendet den jüngsten belegten Zeitstempel der vier Zeitraumrollen derselben Messrichtung; keine erfundene Rücksetzzeit.
- Kartenlayout: Status physischer Zähler rechtsbündig, Nummer links; bei schmalen Karten Umbruch möglich.
- Beide Messrichtungen und kombinierte Konfigurationen, wiederholte Wechsel, Tarifgrenzen, Abrechnungskorrekturen und Wiederherstellung getestet. [Prüfstatus R0249](docs/Dokumentation.zip) (`RELEASE_R0249.md`). Startzeitoptimierung weiterhin zurückgestellt.

## 0.1.0-beta.1 – R0248 (Beta-Teststand)

- Nach vollständig bestätigtem Zählertausch sofortige Live-Messwertübernahme aus der konfigurierten Quelle ohne zusätzliche Verifikation. Gilt auch für bereits abgeschlossene Wechsel aus R0247; alte Bestätigungsdaten bleiben historisch erhalten, werden aber nicht mehr als Sperre verwendet. Allgemeine Validierung, Sicherheitsabfragen, Journal und nachträgliche Korrektur bleiben erhalten.
- Optionale Wetterdaten für Prognosen: `sensor`, `number`, `input_number`, gemeinsame Prüfung der Einheiten und Plausibilität, Umrechnung von Niederschlag in mm und Temperatur in °C. Einheitlose Entitäten werden ausdrücklich dem erwarteten Feld zugeordnet; bestehende Zuordnungen bleiben erhalten. Tagesniederschlag und Gesamtregenzähler nicht gleichsetzen.
- Regressionen, DE/EN, Bedienung und Grenzen: [R0248](docs/Dokumentation.zip) (`RELEASE_R0248.md`). Startzeitoptimierung bleibt zurückgestellt.

## 0.1.0-beta.1 – R0247 (Beta-Teststand)

- Aktive Zählerbearbeitung korrigiert ausschließlich den passenden aktiven physischen Messabschnitt; historischer Abrechnungsanfangsstand bleibt geschützt. Ein späterer, im aktiven Messabschnitt liegender Abrechnungsanfangsstand bleibt separat bearbeitbar. Journal und Korrekturhistorie bleiben erhalten.
- Unbestätigte Messwerte nach Zählerwechsel sind nicht als aktueller physischer Zählerstand darzustellen. Eindeutige neue Beobachtung automatisch übernehmen, zweifelhafte gemeinsame Lesekopfquelle ausdrücklich bestätigen. Keine automatische Schätzung falsch gespeicherter Altstände.
- Herkunft manueller Abrechnungsstände korrigiert; explizite Rücksetzzeit je Messrichtung wiederherstellen und anzeigen. Buchungsauswahl und leere Zählertauschkorrektur-Dialoge aktionsgerecht, Datenbankgrößen in KiB.
- Pflichtregressionen für Verbrauch, Einspeisung und kombinierte Konfigurationen; Live-Zwischenstände ersetzen bestehende SQLite-Snapshots. Testdateien und Prüfprotokolle in getrennten ZIPs im Projektarchiv. Keine neue Startzeitoptimierung, kein DB-Reset.
- Prüfstatus, Bedienung und Grenzen: [R0247](docs/Dokumentation.zip) (`RELEASE_R0247.md`).

## 0.1.0-beta.1 – R0246 (Beta-Teststand)

- Zählertausch-Untermenü für Durchführung und nachträgliche Zählerstandskorrekturen. Nur aktive Zähler in der normalen Zählerbearbeitung; vorbereitete Kandidaten bleiben löschbar.
- Alte Endstände, neue physische Anfangsstände und belegte Abrechnungsreferenzen richtungsgetrennt korrigieren. Vorschau, Begründung, dauerhaftes Korrekturprotokoll und Wiederanlauf über das SQLite-Journal. Aktive Zählerbearbeitung verwendet dieselbe Referenzlogik; Änderungen an abgeschlossenen Wechseln und aktiven physischen Nummern werden ebenfalls journalisiert.
- Die Abrechnungsfunktion liefert physische Messabschnitte mit korrekten Nummern und Ständen an Karte und neu erzeugte PDF-Dokumente. Tarife bleiben zeitlich getrennt; Gesamtenergie, Kosten und Kontostände bleiben zentral berechnet. Bereits gespeicherte Abrechnungen unverändert.
- Wiederholte positive/negative Korrekturen in noch laufenden Kalenderperioden werden einmalig verrechnet, ohne Rohmesswerte umzuschreiben. Home-Assistant-Langzeitstatistik nach Abwärtskorrekturen noch gesondert abzunehmen.
- Startzeitoptimierung bleibt dokumentiert und zurückgestellt. Prüfstatus und offene Punkte: [R0246](docs/Dokumentation.zip) (`RELEASE_R0246.md`).

## 0.1.0-beta.1 – R0245 (Beta-Teststand)

- Zählertausch: dauerhaftes SQLite-Write-ahead-Journal, idempotente Wiederaufnahme vor Sensorregistrierung, Verifikation der SQLite-Projektion, unveränderte logische Identität und explizite provisorische physische Nummer bis zur Korrektur.
- Zählertausch-Vorschau: zusätzliche Kosten und Zahlungskorrekturen aus derselben Abrechnungslogik; Erfolgsmeldungen und Navigation für Zähleranlage, Zählertausch und Vertragsspeicherung.
- Kernstart: die reine Laufzeitwarnung entfällt; Messwerte bleiben intern verfügbar. Die weitere Optimierung wird gemäß Freigabeentscheidung auf das folgende Release verschoben. Siehe [ToDo](docs/Dokumentation.zip) (`TODO.md`).
- Entitätsauswahl: manuelle Eingabe und Fehlermeldung bleiben bei verzögertem Neuzeichnen erhalten.
- Regressionen und Prüfgrenzen: [R0245](docs/Dokumentation.zip) (`RELEASE_R0245.md`).

## 0.1.0-beta.1 – R0244 (Beta-Teststand)

- Kernstart: priorisierte, abbrechbare Warteschlange pro Config Entry; Freigabe erst nach vollständiger Plattformregistrierung. Kontostandberechnung nachgelagert im Executor, gemeinsame Veröffentlichung von Wert und Attributen; laufende Quellereignisse zusammengefasst.
- Prognose: Jahresbilanz und Abschlagsempfehlung teilen Recorder-Historie, Lernzustand, Modellberechnung und Zuverlässigkeit je logischem Zähler/Messrichtung. Nur ein aktiver Berechnungsverantwortlicher, Übernahme bei deaktiviertem/entferntem Ausgangssensor.
- Diagnostik: Sensoraufbau und übrige Plattformzeit getrennt; Hintergrund-Wartezeit, aktive Laufzeit sowie Historien- und Modellphasen getrennt. Warnung bei Kernstart ab drei Sekunden bleibt erhalten.
- Neue Laufzeitregressionen mit simulierten HA-Schnittstellen und blockierten Historien-/Restore-Aufgaben; bisherige fachliche Regressionen erneut ausgeführt. Keine neue Datenbankmigration oder Entitäts-ID. Details und reale HA-Prüfgrenzen: [R0244](docs/Dokumentation.zip) (`RELEASE_R0244.md`).

## 0.1.0-beta.1 – R0243 (Beta-Teststand)

- Kernstart: unveränderte Konfiguration ohne erneute Tabellenprojektion; gemeinsame schlanke Ledger-Abfrage, nachgelagerte Ressourcenregistrierung und Laufzeitmessung der Startphasen.
- Zählertausch: Vertragsnamen, lokalisierte Vorschau, gemeinsame Abrechnungslogik, bestätigte physische Anfangsstände statt alter Live-Messwerte, unveränderte logische Identität und historischer Segmentdatensatz.
- Lösch-/Resetdialoge: semantisch stabile Symbole, ausdrückliche Bestätigung, Auswahl erhalten, verkürzte Hinweise und zeilenweise Auflistung.
- Datenbank-Backup: nummerierte konsistente SQLite-Sicherungen mit Integritätsprüfung, Überschreibschutz und sicherer Löschung nur manueller Backups.
- Regressionen erweitert; Prüfumfang und Grenzen siehe [R0243](docs/Dokumentation.zip) (`RELEASE_R0243.md`).

## 0.1.0-beta.1 – R0242 (Beta-Teststand)

- Start: serialisierte, abbrechbare Perioden-/Prognose-Wiederherstellung; Kernstartzeit ab drei Sekunden protokolliert.
- Dialogtexte gestrafft, Du-Ansprache, Vertragsauswahl mit Zeilenumbruch, Datenbanklabel fett, zentrale Warnsymbole und responsive Textkürzung.
- Zentraler Button-Katalog, generierte native DE/EN-Beschriftungen und semantische Referenzen.
- Zählertausch: editierbare Endstand-Pflichtfelder mit historischer SQLite-Vorgabe, sichere Fallbacks, lokale Zeitanzeige, explizite physische Anfangsstände und idempotente Periodenfortschreibung.
- Vertragsreset unabhängig vom Zählerreset; Historie und Periodenwerte bleiben erhalten, Richtungsverträge erneut zuordenbar.
- Ergänzte Regressionen und Entwicklungsstandard. Prüfumfang und offene HA-Laufzeitprüfungen: [R0242](docs/Dokumentation.zip) (`RELEASE_R0242.md`).

## 0.1.0-beta.1 – R0241 (Beta-Teststand)

- Vollständiger Quellcodeabgleich R0239/R0240: bisherige Integrationsmodule und die vereinbarten R0240-Änderungen erhalten.
- Dialogadapter: begrenzte Discovery in Capture-Phase, verspätete verschachtelte Formular-Render-Roots, versionierte Frontend-Imports; Lesekopf und Messwertvorschau unabhängig von der Footer-Initialisierung.
- Semantische Button-Kennungen mit zentralen Texten und Farben; Abbrechen links, destruktive Bestätigung rot. Keine neue fachliche Speicheraktion.
- Verbrauchsübersicht: gleiche normalgewichtige Abschnittsüberschriften, Datum inline klein/grau, keine zusätzliche Trennlinie.
- Cancellable Hintergrundinitialisierung der Tages-, Perioden- und Prognosesensoren, gemeinsame Reset-Abfrage, weniger Runtime-Store-Executor-Aufrufe; Laufzeitmessung im Zielsystem ausstehend.
- 917 bestandene Regressionstests, vier Subtests, ein wegen Browserrichtlinie übersprungener PDF-Test. Details und offene Punkte im [Prüfprotokoll R0241](docs/Dokumentation.zip) (`RELEASE_R0241.md`).

## 0.1.0-beta.1 – R0240 (lokaler Beta-Teststand)

- Abrechnungskarte ausschließlich lesend; optionaler individueller Kartentitel, bisheriger Titel als Fallback, bewusst leerer Titel ohne reservierte Zeile. Abrechnungszeitraum zuerst; Abrechnungsstand mit blauem Richtungsnamen und 4 px zusätzlichem Abstand. Richtungsbezogene Zeiträume aus dem Backend.
- Einheitliche Abschnittsköpfe in der Verbrauchsübersicht; Rücksetzdatum klein und inline. Lesekopfauswahl mit Tasmota- und richtungsbezogenen Suchbegriffen, konservativer Metadatenfilterung, sortierter Entitätsliste und manueller vollständiger ID-Eingabe.
- Dialogtexte, Statussymbole und Rücksetzungshistorie angepasst; Zählertausch nutzt nachweislich vor dem Tausch erfasste Messwerte.
- Automatische Abrechnung mit Vorprüfungen, begrenzten Wiederholungen, persistenter Meldung und Archivierung vor der Übernahme neuer Anfangsstände. Gemeinsamer Ledger-Snapshot beim Sensor-Setup.
- Erweiterte Browser-, SQLite- und Fachregressionen; keine Prod-Freigabe. Details und verbleibende Einschränkungen: [R0240](docs/Dokumentation.zip) (`RELEASE_R0240.md`).

## 0.1.0-beta.1 – R0239

Teilweise Stabilisierung auf Basis R0238. Details, Tests und offene Freigabepunkte: [Prüfprotokoll](docs/Dokumentation.zip) (`RELEASE_R0239.md`).

## 0.1.0-beta.1 – R0238 (Beta-Teststand)

- Release-Standard: stabile SemVer-Prod-Tags, Beta-Prereleases, konstante HACS-Asset-Namen, zentrale Version/Revision/Umgebung; getrennte Downloadstatistik als Zielvorgabe.
- Dialognavigation mit Abbrechen, Zurück und direktem Öffnen gespeicherter Abrechnungen über den Vorschauadapter; nativer Fallback bleibt erhalten. Statussymbole semantisch vereinheitlicht, DE/EN-Feldbeschriftungen mit Doppelpunkt, Monatsabschlag bearbeiten im Singular.
- Verbrauch vor Einspeisung in systemseitigen Auswahloptionen. Austausch-Nummern anhand des höchsten vorhandenen/reservierten Werts; Austauschkennzeichnung nach Aktivierung entfernt.
- Lesekopferkennung priorisiert Originalnamen vor manuell vergebenen IDs und Namen, Konflikte und fehlende Messwerte werden getrennt angezeigt.
- Additive SQLite-Tabelle für Perioden-, Reset- und Lernzustände; einmaliger Import aus bisherigen HA-Stores, keine neuen fachlichen Store-Dateien. JSON-Download im RAM. Historische Rückfallquellen bleiben erhalten; vollständige HA-Konfigurationsmigration und reale Laufzeitprüfung noch offen.
- Aktualisierte Tests und projektübergreifender [Entwicklungsstandard](docs/Dokumentation.zip) (`ENTWICKLUNGSSTANDARD.md`); Prüfstatus siehe [R0238](docs/Dokumentation.zip) (`RELEASE_R0238.md`).

## 0.0.2-beta.12 – R0237 (Beta-Teststand)

- Tasmota-SML-Profil Version 2 in der vorhandenen `verbrauchsmonitor.db`: E320 E_in/E_out, E_in/E_out, E320 und E am Namensanfang als absteigende Prioritäten; vermutete Leseköpfe vor allgemeinen Geräten. Keine SONOS-Geräte in der allgemeinen Lesekopfauswahl.
- Eindeutige Rollen anhand der Originalnamen, Einheiten und Gerätezugehörigkeit; bereits belegte Leseköpfe bleiben sichtbar, belegte Quellen werden nicht zugewiesen und ausdrücklich gekennzeichnet. Aktueller HA-Selektortyp `ha-selector` und älterer Selektortyp unterstützt; Formularentwurf, Entitätsfelder und Messwertvorschau aktualisiert.
- LGZ E320: geprüfte SML-Hex-Kennung in aufgedruckte Zählernummer umwandeln; nicht belegte Formate manuell erfassen. Rohkennung getrennt speichern, manuelle Nummer unverändert respektieren; alte Kennung beim Zählertausch im physischen Abschnitt archivieren.
- Vertragslöschung: Erfolgsmeldung mit OK und Rückkehr zum Hauptmenü. Verbrauchs- und Einspeisungsvertragszuordnungen schützen. Reset: individuelle Warntexte, explizite Bestätigung, Fehlerpfad ohne irreführende Erfolgsmeldung, OK und Hauptmenü; rotes Fertigstellen ausschließlich im vollständigen Datenbankreset. „Periodenwerte zurücksetzen“ statt „Reset der Periodenwerte“.
- PDF: einzeilige Tabellenwerte und Überschriften, inhaltsabhängige Spaltenbreiten und Schriftgröße; unveränderte Berechnung und Ausrichtung des Ergebnisbetrags.
- Neue und aktualisierte Regressionstests; Details und Grenzen: [R0237](docs/Dokumentation.zip) (`RELEASE_R0237.md`).

## 0.0.2-beta.11 – R0236 (Beta-Teststand)

- Lesekopfprofile in `verbrauchsmonitor.db` (`vm_reader_profiles`), beginnend mit Tasmota SML/E320. Die Profilkennung berücksichtigt Gerätezugehörigkeit, Integrationsplattform und eindeutige Sensorrollen, einschließlich fehlender Einheiten/Geräteklassen im bestätigten Profil.
- Dropdown mit neutraler Standardauswahl, erkannten Profilen zuerst und weiteren möglichen Geräten danach. Keine automatische Gerätewahl; uneindeutige Rollen bleiben manuell zuzuordnen. Messwertvorschau zeigt die Profil-Einheit bei fehlender Quellmetadaten.
- Kompatible Geräteabfrage über `DeviceRegistry.async_get()` statt der veralteten Geräte-Mapping-API; keine zusätzliche Datenbankdatei.
- Versionierte Profile werden ohne Duplikate ergänzt, beim Datenbankreset erhalten und bei JSON-Export/Import und SQLite-Sicherung berücksichtigt.
- Zählerlöschung: statusgerechte Bestätigung, Erfolgsmeldung mit OK und Rückkehr ins Hauptmenü; aktive und vorbereitete Zähler bleiben löschbar.
- Neue Regressionstests für Referenzgeräte, ausgeschlossene Messsteckdosen, Mehrdeutigkeiten, Quellbelegung, Profilmigration, Sicherung, Reset und Wiederherstellung sowie Navigation.
- Prüfstatus: [R0236](docs/Dokumentation.zip) (`RELEASE_R0236.md`).

## 0.0.2-beta.10 – R0235 (Beta-Teststand)

- Zählerverwaltung: vorbereitete Austauschzähler bearbeiten und löschen; aktive Zähler für Abschläge, Buchungen und Prognosen filtern.
- Zähleranlage: direkter Auswahlablauf für reguläre Einrichtung oder Austauschvorbereitung, mit vorgeschlagener Austausch-Zählernummer und abschließendem Fertigstellen.
- Lokale Lesekopferkennung mit eindeutiger Zuordnung, manuellem Fallback, Statussymbolen und laufender Messwertvorschau beim Anlegen und Bearbeiten.
- PDF: Zeitraum und Berechnung einzeilig; Aktion „Abrechnung erstellen“ vor der Vorschau.
- Prognosebeschreibung: echte Zeilenumbrüche statt Escape-Sequenzen.
- PDF-Browsertest durch Anwender; automatisierte Inhaltsprüfungen bleiben verpflichtend.
- Prüfstatus: [R0235](docs/Dokumentation.zip) (`RELEASE_R0235.md`).

## 0.0.2-beta.9 – R0234 (Beta-Teststand)

- Leere Karten- und Abschnittstitel ohne reservierten Überschriftenbereich.
- Zwischenabrechnungen bis zum lokalen Tagesstichtag; nicht mögliche Jahresabrechnungen entsprechend gekennzeichnet.
- PDF: lokalisierte Abschlagsgruppen ohne doppelte Zeile, MwSt., Gesamtzahlungen, Stand zum Stichtag und ausgerichteter Ergebnisbetrag.
- Dauerhaft gespeicherte Abrechnungsnummern und entsprechende PDF-Dateinamen; Migration vorhandener Abrechnungen mit Sicherung.
- Einheitliche Buttonfarben: Petrol für Fertigstellen, Dunkelblau für Abrechnung speichern.
- Vereinfachte Ersatz-Zähler-Vorbereitung mit automatischer Nummer und Übernahme der bestehenden logischen Konfiguration; Korrektur der physischen Nummer nach Aktivierung.
- Prüfstatus: [R0234](docs/Dokumentation.zip) (`RELEASE_R0234.md`).

## 0.0.2-beta.8 – R0233 (Beta-Teststand)

- Fällige Abschläge automatisch in Kontostand, Prognose und neuer Abrechnung berücksichtigen; explizite Abschlagsbuchungen ersetzen den Monatsbetrag. Keine zusätzliche Zahlungsbestätigung.
- Rückwärtsnavigation und ESC zentralisiert; redundante Menüeinträge ausgeblendet.
- Initiale Prognoseberechnung als Hintergrundtask nach Registrierung. Vollständige Laufzeitmessung offen.
- Prüfstatus: [R0233](docs/Dokumentation.zip) (`RELEASE_R0233.md`).

## 0.0.2-beta.7 – R0232 (Beta-Teststand)

- Footer ohne redundante Rückkehr-Menüeinträge bei aktivem Adapter und ohne Abbrechen bei Zurück. Abschnittsbeschriftung angepasst.
- Zahlungsdarstellung im PDF ergänzt; fällige Abschläge separat. Feste Referenzfälle für bestätigte Zahlungen und Abrechnungsparität.
- 823 Tests und 4 Subtests bestanden. Einschränkungen und offene Realtests: [R0232](docs/Dokumentation.zip) (`RELEASE_R0232.md`).

## 0.0.2-beta.6 – R0231 (Beta-Teststand)

- Gemeinsame Abrechnungsberechnung für Kontostand, Dashboard und neue PDF-Abrechnungen; eindeutige Abrechnungsgrenzen, kWh-Normalisierung, historisierte Tarifabschnitte, tatsächliche Zählerwechsel und zugeordnete Buchungen.
- Grundpreis pro Kalendertag mit korrekten Schaltjahren, historischen Tarifabschnitten und einem Grundpreis pro Verbrauchsvertrag.
- Keine eigene Ersatz-Kostenberechnung im Dashboard; fehlende Grenzwerte werden nicht geschätzt. Historische Abrechnungen bleiben unverändert.
- Generische Rückwärtsnavigation mit temporären Formulareingaben, separate Back-Anforderung und zentraler Footer-Adapter. Navigationscheckboxen und die Abbrechen-Auswahl beim Löschen einer Abrechnung durch echte Navigation bzw. fachliche Löschbestätigung ersetzt.
- Rot für Abbrechen, Grün für Schließen, Primärfarbe (Standard blau) für Zurück, Weiter, OK und Fertigstellen. Native HA-Validierung und Abschlussaktionen bleiben erhalten.
- 822 automatisierte Tests und 4 Subtests bestanden, darunter 7 neue Verhaltens-/Browserprüfungen. Kein vollständiger HA-Laufzeittest; Details und Kompatibilitätsgrenzen siehe [R0231](docs/Dokumentation.zip) (`RELEASE_R0231.md`).

## 0.0.2-beta.5 – R0230 (Teilumsetzung/Teststand)

- Kontostand und Prognose verwenden gebuchte Abschläge; fällige Abschläge werden separat ermittelt.
- Zahlungsgruppen berücksichtigen nur zugeordnete Buchungen und fassen keine durch Zahlungslücken getrennten Monate zusammen.
- Dashboard bevorzugt den Abschlagsbetrag des Kontostandsensors. Buchungen außerhalb des Abrechnungszeitraums werden bei Kontostandskorrekturen ausgeschlossen.
- Regressionstests für die neue fachliche Vorgabe angepasst und einen verhaltensbasierten Test für Zahlungslücken, fällige und gebuchte Abschläge ergänzt.
- Offen: vollständige Dialognavigation und Buttonfarben, einheitliche Grundpreis-/Tarifberechnung, vollständige PDF-/Kartenübereinstimmung. Siehe [Prüfprotokoll](docs/Dokumentation.zip) (`RELEASE_R0230.md`).

## 0.0.2-beta.4 – R0229 (Beta-Teststand)

- Kompaktes A4-Abrechnungslayout mit verkleinerten Kopf-, Tabellen- und Ergebnisabständen. Standardabrechnungen passen auf eine Seite; umfangreiche Abrechnungen behalten Seitenumbrüche.
- Abrechnungswerte bleiben unverändert; offene Abweichungen zur Dashboard-Karte und Navigationsanforderungen bleiben bestehen.
- Prüfstatus: [R0229](docs/Dokumentation.zip) (`RELEASE_R0229.md`).

## 0.0.2-beta.3 – R0228 (Teilumsetzung/Teststand)

- Vertragsbeginn: erster Tag des Folgemonats als Standard; initialer Abrechnungsbeginn automatisch.
- Verbrauchsübersicht: optionaler Titel und Mehrzählermodus mit sortierbaren Anzeigebereichen.
- Zählertausch ohne Kandidaten: Rückkehr statt Vorschau. Vertragslöschbestätigung: Fertigstellen.
- Prüfungen und offene Anforderungen: [R0228](docs/Dokumentation.zip) (`RELEASE_R0228.md`). Keine Produktionsfreigabe.

## 0.0.2-beta.2 – R0227

- Die Prognoseauswahl verwendet je nach Anzahl der angezeigten Zählerstände die Einzahl oder Mehrzahl. Die Beschriftungen der Wetter- und Umgebungsfelder enden mit einem Doppelpunkt.
- „Monatsabschlag ändern“ zeigt die Vertragsnamen oberhalb der Stromzählerauswahl und den aktuell gültigen Abschlag des jeweiligen Abrechnungsbereichs. Ein ab dem Folgemonat geänderter Betrag erscheint direkt dahinter in Klammern.
- Nach der Vertragsauswahl geht der Zählerassistent direkt zu „Physische Zähler“ bei zwei Messrichtungen oder zur Zählereingabe bei einer Messrichtung. Vertragsdetails werden unter „Vertragsdaten“ gepflegt.
- Beim Anlegen eines Zählers ist für jede gewählte Messrichtung ein passender Vertrag Pflicht. Die Felder heißen „Verbrauchsvertrag“ und „Einspeisungsvertrag“.
- Im Zählerassistenten steht die Checkbox zur Vorbereitung eines Zählertauschs über „Messrichtungen:“.
- Der Vertragsbeginn ist ein Pflichtfeld. Das optionale Vertragsende steht direkt darunter.
- Das Datumsfeld „Vertragsänderung“ entfällt in Schritt 1 des Vertragsassistenten.
- Beim Anlegen eines Vertrags lässt sich in Schritt 1 oberhalb des Anbieters „Für Vertragswechsel vorbereiten“ auswählen.
- „Abrechnungen löschen“ startet mit leerer Auswahl, auch bei nur einer gespeicherten Abrechnung und nach dem Abbrechen der Löschbestätigung.
- Das manuelle Tarifdatum und die Tarifbestätigung im Abrechnungsdialog entfallen. Der erste Tarif gilt ab Vertragsbeginn.
- Abrechnungs-PDFs verwenden das freigegebene Muster mit Vertragskopf, Zählerstandstabelle, Netto-/Umsatzsteuer-/Bruttospalten, gebuchten Zahlungen und hervorgehobenem Ergebnis.

- Die gemeinsame Mehrwertsteuer-Checkbox steht bei Grund- und Arbeitspreis direkt unter dem Preis für den neuen Abrechnungszeitraum.
- Bei fehlendem Anfangszählerstand zeigt die laufende Abrechnung einen Hinweis, bevor der neue Tarif auf Verbrauch angewendet wird.
- Im Vertragsdialog lassen sich Grund- und Arbeitspreis für den nächsten Abrechnungszeitraum optional vormerken. Die Umschaltung nutzt die Vertragsgrenze und historisiert den bisherigen Tarif.
- Der Kopf der Verbrauchsübersicht übernimmt den Titelstil und den kompakten Abstand der Abrechnungskarte.
- In der Verbrauchsübersicht steht die Einheit kWh klein und dezent direkt neben dem Messwert.

## 0.0.2-beta.1 – R0226

- „Abrechnung anzeigen“ öffnet die PDF-Vorschau als Schaltfläche im aktuellen Fenster. „Abrechnung speichern“ lädt dasselbe PDF herunter.

- Die PDF-Regressionstests decken Desktop- und Mobilprofile sowie zweiseitiges Rendering und den bytegleichen Download ab.
- Die Verbrauchsübersicht verwendet eine eigene CSS-Klasse für den Kachelkopf. Die Zeitraumbeschriftung steht über der Zahl, das Symbol über der Einheit.
- Die Vorschau rendert PDF-Seiten lokal mit PDF.js. Die eigenständige Ersatzansicht zeigt die Abrechnung ohne eingebetteten PDF-Viewer.
## 0.0.2-beta.1 – R0225

- Aktuelle Zählerstände werden auch bei konfigurierten Zählerentitäten ohne Einheitenmetadaten vorbelegt.

- Abrechnungsergebnis und Löschbestätigung verwenden native Optionsformulare. Die Kartenressource erhält eine neue Versionskennung.
## 0.0.2-beta.1 – R0224

- Regressionstests sichern die PDF-Vorschau, den separaten Download und die Zugriffskontrolle ab.
- Der Menüpunkt und der Titel des Untermenüs heißen jetzt „Abrechnungen“.
- Die Menüaktion und der Dialogtitel heißen jetzt „Abrechnungen löschen“.

## 0.0.2-beta.1 – R0223

- Zeitraumkacheln mit Icon rechts und kleinerer Einheit. Der Tagessensor erholt sich beim ersten gültigen Messwert nach einem verpassten Tageswechsel.

## 0.0.2-beta.1 – R0222

- Die Bestätigung zum Löschen einer Abrechnung bietet die Aktionen Abbrechen und Löschen. Abbrechen führt zur Auswahl zurück.

## 0.0.2-beta.1 – R0221

- Der Abrechnungsdialog öffnet eine PDF-Vorschau mit eigener Schaltfläche zum Speichern.

## 0.0.2-beta.1 – R0220

- Zum Abrechnungsbeginn passende gespeicherte Anfangszählerstände werden editierbar vorbelegt.

## 0.0.2-beta.1 – R0219

- Abrechnungen erfassen Verbrauch und Einspeisung je Zähler in getrennten Feldern. Bei Stichtag heute sind die aktuellen Zählerstände editierbar vorbelegt.

## 0.0.2-beta.1 – R0218

- Jahres- und Zwischenabrechnungen können geprüfte Grenzstände erfassen, Beträge in SQLite archivieren und daraus lokal ein PDF herunterladen.
- Verbrauch und Einspeisung behalten eigene Tarife, Buchungen und Salden. Verbrauchsgrundpreise werden anteilig angesetzt.
- Bedienung und Grenzen der historischen Daten sind in [Abrechnungen](docs/Dokumentation.zip) (`ABRECHNUNGEN.md`) dokumentiert.

## 0.0.2-beta.1 – R0217

- Abrechnungen zeigen je Vertrag den vorherigen Zeitraum für die Jahresabrechnung und den aktuellen Zeitraum für die Zwischenabrechnung. Bei der Zwischenabrechnung ist der heutige Tag als Stichtag vorbelegt.
- Das erweiterte Quellenarchiv speichert zugeordnete Messrichtungen, Buchungen, Abschlagsdaten, Tarife und dokumentierte physische Zählerabschnitte. Bestehende Archive bleiben lesbar.
- Die archivierten Quelldaten enthalten noch keine historische Neuberechnung von Abrechnungsbeträgen.

## 0.0.2-beta.1 – R0216

### Rücksetzzeitpunkt – zentrale, dauerhafte Quelle
- Der Zeitpunkt der ausdrücklich bestätigten gemeinsamen Zähler-/Periodenrücksetzung wird zusätzlich in einem eigenen Store je physischem Zähler und Messrichtung gespeichert.
- Tages-, Wochen-, Monats- und Jahreswechsel verändern diesen Rücksetzzeitpunkt nicht mehr. Die Anzeige verwendet ausschließlich diesen zentralen Zeitstempel und niemals den Beginn eines Tages oder einer Kalenderperiode.
- Bestehende abgeschlossene Rücksetzungen werden bei Bedarf verlustfrei aus der Rücksetzungshistorie übernommen. Fehler beim Lesen optionaler Rücksetzmetadaten verhindern nicht mehr das Anlegen der Sensoren.
- Der zentrale Zeitstempel wird zusammen mit den Perioden-Stores geschrieben und in denselben Rollback-Mechanismus einbezogen.

### Dashboard-Karte „Verbrauchsübersicht“
- Zeitraum-Kacheln verwenden die gewünschte zentrierte Darstellung: Bezeichnung, Kalendersymbol darunter und Messwert in einer eigenen Zeile.
- Die zweispaltige Anordnung bleibt erhalten; Schriftgröße und Innenabstände reagieren auf die verfügbare Kartenbreite. kWh-Werte bleiben vollständig in einer Zeile.
- Die Anzeige des zentralen Rücksetzzeitpunkts bleibt bei aktivierter Option auch nach Tages-/Periodenwechseln und Home-Assistant-Neustarts erhalten.

### Qualitätssicherung
- Ergänzte Regressionstests für zentrale Rücksetzzeitstempel, Migration aus der Rücksetzungshistorie, Rollback-Einbindung, Erhalt über Kalenderwechsel und Kartenlayout.
- Bestehende Berechnungs-, Buchungs-, Tarif-, Datenbank- und Abrechnungslogik bleibt unverändert.



## 0.0.2-beta.1 – R0215


### Dashboard-Karten – Darstellung
- Zeitraum-Kacheln zeigen Bezeichnung links und Kalendersymbol rechts in einer gemeinsamen Kopfzeile; der Messwert steht darunter in einer Zeile neben der Einheit. Das zweispaltige Layout bleibt auch auf schmalen Displays erhalten und verwendet kompakte, responsive Abstände.
- Alle kWh-Werte in allen drei Karten werden mit genau drei Nachkommastellen und lokalisiertem Dezimalkomma angezeigt (z. B. 100,000 kWh, 100,500 kWh, 100,999 kWh).
- Einspeiseleistung wird in der Hauptkarte ausschließlich für die Anzeige als positiver Betrag dargestellt. Sensorzustand und sämtliche internen Berechnungen bleiben unverändert.
- Die Abschnittsüberschriften „Verbrauch:“ und „Einspeisung:“ erhalten den abschließenden Doppelpunkt.
- Der vertikale Abstand zwischen Kartentitel, Abschnittsüberschrift und Kacheln der Hauptkarte wurde reduziert.

### Rücksetzzeitpunkt
- Tages- sowie Wochen-/Monats-/Jahres-Zeitraumsensoren veröffentlichen den expliziten gemeinsamen Rücksetzzeitpunkt zusätzlich als `last_reset_at` und `period_start_at`. Die Verbrauchsübersicht kann damit bei aktivierter Option den beim gemeinsamen Zurücksetzen gespeicherten Zeitpunkt einschließlich Uhrzeit anzeigen; Tages-/Periodenbeginn wird nicht ersatzweise als gemeinsamer Reset ausgegeben.

### Qualitätssicherung
- Berechnungs-, Buchungs-, Tarif- und Abrechnungslogik bleiben unverändert.
- Regressionstests prüfen die feste kWh-Formatierung, positive reine Einspeiseleistungsanzeige, kompakte Zeitraumkachel-Struktur, Doppelpunktformatierung und Weitergabe des Rücksetzzeitpunkts.

## 0.0.2-beta.1 – R0214

### Ressourcenoptimierung – Dashboard
- Alle drei Dashboard-Karten vergleichen vor einem Neuaufbau eine kompakte Signatur der VerbrauchsMonitor-Sensorzustände. Home-Assistant-Aktualisierungen ohne Änderungen an den relevanten Sensoren lösen dadurch kein vollständiges Karten-Rendering mehr aus.
- Die Signatur berücksichtigt Sprache, Zustand und die für die Kartenanzeige relevanten Zähler-, Einheiten-, Präzisions- und Rücksetzattribute.
- Die Kartenhöhen-Schätzung wird anhand der tatsächlich gerenderten Kacheln dynamisch ermittelt; die sichtbare Kartenhöhe bleibt intrinsisch vom Inhalt abhängig.

### Anzeige und Rücksetzzeitpunkt
- kWh-Werte in der Verbrauchsübersicht werden immer mit genau drei Nachkommastellen dargestellt.
- Der optionale Rücksetzzeitpunkt verwendet den gespeicherten zentralen Zeitstempel `last_reset_at` (mit Kompatibilitätsfallback auf `last_reset`), nicht den Beginn des Tages oder einer Abrechnungsperiode.

### Qualitätssicherung und Abgrenzung
- Bestehende Berechnungs-, Buchungs- und Datenbanklogik wurde nicht verändert.
- Die SQLite-Sicherung nach Schreibvorgängen bleibt unverändert, damit das bisherige Sicherungsniveau nicht ohne Laufzeitmessungen und zusätzliche Wiederherstellungstests reduziert wird.
- Recorder-Historienabfragen und Prognoseberechnungen wurden in dieser Revision noch nicht zusammengeführt oder gedrosselt; dafür ist eine separate, messwertgestützte Änderung mit Laufzeittests erforderlich.
- Ein vollständiger Home-Assistant-Laufzeittest bleibt vor Prod erforderlich.

## 0.0.2-beta.1 – R0213

### Dashboard-Karten
- Fehler in den Zeitraum-Sensorattributen behoben: Tages-, Wochen-, Monats- und Jahressensoren veröffentlichen jetzt jeweils eine eindeutige `vm_role` (`consumption_*` bzw. `feed_in_*`). Dadurch werden die acht Zeitraumwerte im Editor korrekt gefunden und können ausgewählt werden.
- Die Verbrauchsübersicht zeigt ausschließlich ausdrücklich ausgewählte, vorhandene und numerisch verfügbare Entitäten. Nicht ausgewählte oder nicht verfügbare Werte erzeugen keine leeren Kacheln; leere Verbrauchs-/Einspeisebereiche werden ausgeblendet.
- Die Stromzählerauswahl kann bei der Verbrauchsübersicht wie bei der Hauptkarte je Karteninstanz ausgeblendet werden. Die Auswahl bleibt intern gespeichert.
- Der Periodenkarten-Editor hält bei unveränderten `setConfig`-Rückmeldungen seinen DOM-Zustand stabil, damit Eingabefelder und Dropdowns nicht durch identische Konfigurations-Echos ersetzt werden.
- Beim Wechsel des Stromzählers werden nur Zeitraumwerte angeboten, die für den neu gewählten aktiven Zähler tatsächlich vorhanden sind; nicht passende Auswahlwerte werden aus dem Kartenentwurf entfernt.

### Template-Integration-Isolation
- Die in R0212 ergänzten Isolationstests und die Dokumentation bleiben enthalten. Es wurde keine Abhängigkeit oder Konfigurationsänderung an Home Assistants `template`-Integration eingeführt.

### Qualitätssicherung
- Regressionstests für alle acht Zeitraumrollen, die Sensor-Metadaten, leere Werte, optionale Zählerauswahl und stabile Editor-Konfiguration ergänzt.
- Keine Änderung an Zahlungs-/Buchungslogik, Tarifberechnungen, historischen Abrechnungen oder Datenbankschema.
- Ein vollständiger Home-Assistant-Laufzeittest bleibt vor Prod erforderlich.

## 0.0.2-beta.1 – R0212

### Dashboard-Karten
- Dritte eigenständige Karte „VerbrauchsMonitor – Verbrauchsübersicht“ ergänzt: Tag, Woche, Monat und Jahr für Verbrauch und Einspeisung.
- Zeitraumwerte lassen sich je Richtung hinzufügen, entfernen und sortieren; Drag & Drop sowie Auf-/Ab-Schaltflächen stehen zur Verfügung.
- Startdatum und Uhrzeit der letzten Rücksetzung können optional angezeigt werden.
- Die Stromzählerauswahl der bestehenden Übersichtskarte kann über den Karteneditor ausgeblendet werden; Standard bleibt sichtbar.
- Alle Karten und Karteneditoren filtern nun ausschließlich explizit aktive physikalische Stromzähler. Inaktive, vorbereitete und ersetzte Zähler bleiben historisch erhalten, werden aber nicht als Live-Kartenwerte angeboten.
- Karteneditoren werden nicht mehr bei jeder Home-Assistant-Zustandsaktualisierung neu aufgebaut; Eingaben und geöffnete Auswahlfelder bleiben während der Bearbeitung bestehen.
- Der Editor verwendet weiterhin einen lokalen Konfigurationsentwurf; Speichern/Abbrechen erfolgt über den Lovelace-Editor.

### Sensor-Metadaten
- Tages- und Periodensensoren erhalten konsistente Zähler-ID-, Zählername- und Statusattribute zur sicheren Kartenzuordnung.
- Die Erzeugung von Live-Entitäten wird für nicht aktive Zähler zentral unterbunden; historische Daten und Abrechnungen werden nicht gelöscht.

### Qualitätssicherung
- Regressionstests für Karteneintrag, Zeitraumrollen, aktive Zählerfilterung, Metadaten und Editormodus ergänzt.
- Keine Änderung an Zahlungs-/Buchungsstatus, Tarifberechnung, Kontostandslogik oder historischen Abrechnungswerten.
- Home-Assistant-Laufzeittests bleiben vor Prod in einer realen Installation erforderlich.

## 0.0.2-beta.1 – R0211

### Dashboard
- Ausgewählter Stromzähler wird lokal im Browser gemerkt und nach erneutem Öffnen der Karte wiederhergestellt.
- Reihenfolge der ausgewählten Werte ist für Verbrauch und Einspeisung getrennt konfigurierbar: Drag & Drop sowie barrierearme Auf-/Ab-Schaltflächen.
- Standardwertauswahl für neue Karten bleibt informativ und rückwärtskompatibel; nicht verfügbare Sensorwerte werden weiterhin ausgeblendet.
- Lange Kachelbezeichnungen umbrechen automatisch, ohne das Kartenlayout zu verbreitern.

### Datenbank und Datenqualität
- Datenbankstatus zeigt zusätzlich Integritätsprüfung, aktive Stromzähler sowie Zeitpunkt und Größe der letzten erfolgreichen SQLite-Sicherung.
- Sicherungszeitpunkt wird aus der tatsächlich vorhandenen Backup-Datei ermittelt; es wird kein erfolgreicher Sicherungslauf nur aufgrund einer Datenbankänderung behauptet.
- Buchungen bleiben sofort zugeordnet/verbucht. Wiederholte Speicherung mit derselben Buchungs-ID ist idempotent; eigenständige Buchungen mit identischem Datum und Betrag bleiben zulässig.
- Vorhandene Zählerstandsvalidierung und Löschbestätigungen bleiben erhalten; keine Änderung an Abrechnungs- oder Prognoseformeln.

### Qualitätssicherung
- Regressionstests für Sicherungsstatus, aktive Zähler, Buchungs-ID-Idempotenz, legitime gleichartige Zahlungen, Dashboard-Reihenfolge und Übersetzungsschlüssel ergänzt.
- Vollständige Testausführung und statische Prüfungen siehe `docs/archive/TEST_REPORT_R0211.md`.
- Home-Assistant-Laufzeittests sind separat in einer realen HA-Installation durchzuführen.

## 0.0.2-beta.1 – R0210

- Dashboard-Karteneditor um individuelle Wertauswahl erweitert: Werte können als Chips per × entfernt und über die gruppierte Auswahlliste wieder hinzugefügt werden.
- Auswahl wird kartenbezogen in `visible_values` gespeichert; bestehende Karten ohne diese Option behalten aus Kompatibilitätsgründen zunächst die bisherige Standardauswahl.
- Zusätzliche verfügbare Werte: Tagesverbrauch/-einspeisung sowie Arbeitspreis/Einspeisevergütung, sofern die jeweiligen Sensoren vorhanden sind.
- Kartenfilter berücksichtigt den Zählerlebenszyklusstatus; vorbereitete, getauschte und inaktive Zähler werden nicht angeboten.
- Sensorattribute erhalten den Zählerstatus zur konsistenten Filterung.
- Tests und Dokumentation zur individuellen Kartenkonfiguration ergänzt.

## 0.0.2-beta.1 – R0209

### Dashboard-Karte
- Die Übersichtskarte wurde auf eine Stromzählerauswahl am Anfang umgestellt.
- Bei mehreren Stromzählern kann gezielt ein Stromzähler ausgewählt werden; bei nur einem Stromzähler bleibt das Auswahlfeld sichtbar und ist deaktiviert.
- Die Auswahl bleibt bei Sensoraktualisierungen erhalten, solange der Stromzähler konfiguriert ist.
- Verbrauch wird zuerst und Einspeisung getrennt danach dargestellt. Nicht konfigurierte oder nicht verfügbare Werte werden ausgeblendet.
- Kacheln und Abschnitte wurden neu gegliedert und für schmale Displays auf eine Spalte umgestellt.
- Die Karte verwendet vorhandene Sensorwerte und führt keine eigenen fachlichen Berechnungen durch.
- Währungswerte behalten zwei Nachkommastellen; Messwerte berücksichtigen `suggested_display_precision`/`display_precision` und andernfalls die Einheiten-Standardpräzision; die Einheit wird direkt vom HA-Sensor übernommen.

### Qualitätssicherung
- Regressionstests für Auswahl, Auswahlpersistenz, Richtungsreihenfolge, optionale Einspeisung, Messwertpräzision und mobiles Layout ergänzt.
- Bestehende Tests der vorherigen Mehrzähler-Dreispaltenansicht auf die neue Auswahlansicht umgestellt.
- Details und manuelle Prüffälle sind in `docs/archive/TEST_REPORT_R0209.md` dokumentiert.

## 0.0.2-beta.1 – R0208

### Über / Versionsanzeige
- Die Über-Ansicht zeigt ausschließlich die öffentliche Versionsangabe: „Version: 0.0.2 Beta“ bei Beta bzw. „Version: 0.0.2“ bei Prod.
- Interne Revisionsnummern (Rxxxx) und separate Stage-Zeilen werden in der Über-Ansicht nicht angezeigt.
- Deutsche und englische Texte sowie `strings.json` verwenden denselben versionsneutralen Platzhalter.

### Konfiguration und Navigation
- Beschriftung der Zählerverwaltung auf „Stromzähler“ präzisiert: Dialogtitel, Beschreibung, Auswahlfeld und Aktionstext verwenden die eindeutige Bezeichnung.
- Deutsche und englische Übersetzungen sowie die zentrale `strings.json` sind synchron.
- Die vorherigen R0207-Änderungen bleiben enthalten: Entfernen des doppelten Reset-Punkts für Abrechnungen, vereinheitlichte Rücksprungbeschriftungen und die vereinbarten Abrechnungs-/Plausibilitätsregeln.

### Qualitätssicherung
- Neuer Regressionstest verhindert die Rückkehr der alten Bezeichnung „Zähler – Auswahl“.
- Der vollständige Regressionstestlauf und die statischen Prüfungen sind im Testprotokoll dokumentiert.
- Home-Assistant-Laufzeittests sind weiterhin separat in der tatsächlichen HA-Installation durchzuführen.

## 0.0.2-beta.1 – R0207

### Datenverwaltung
- Die Option „Abrechnungen zurücksetzen“ wurde aus „Einzelne Datenbereiche zurücksetzen“ entfernt. Abrechnungen werden ausschließlich über „Abrechnung“ → „Abrechnung löschen“ gelöscht; damit gibt es keinen doppelten bzw. konkurrierenden Löschweg.


### Abrechnung, Monatsabschläge und Plausibilität
- Monatsabschläge werden gemäß Projektregel ab dem ersten Tag jedes Monats als bezahlt berücksichtigt. Es gibt keine getrennte fachliche Behandlung als vorgesehen, fällig oder erst nach Zahlungsnachweis bezahlt.
- Ein explizit gespeicherter Monatsabschlag ersetzt den automatischen Monatsbetrag dieses Monats; doppelte Anrechnung wird verhindert.
- Verbrauchs- und Einspeisungsabschläge werden unabhängig berechnet und von den jeweiligen Abrechnungssalden abgezogen.
- Die Monatsgruppen in der Karte zeigen dieselben vom Backend berechneten Abschläge wie die Kontostandsberechnung; nicht zugeordnete Buchungen werden gleichermaßen ausgeschlossen.
- Jeder Monatsbetrag und jede explizite Abschlagsbuchung wird vor der Summierung centgenau gerundet.
- Kontostände werden zentral mit einheitlicher Cent-Rundung berechnet; Kosten, Grundpreis, Abschläge, Sonderzahlungen, Gutschriften und Korrekturen werden konsistent verrechnet.
- Die Tarifanzeige zeigt bis zu vier Nachkommastellen, damit der angezeigte effektive Bruttopreis mit dem für die kWh-Kosten verwendeten Wert übereinstimmt.
- Zurück-Beschriftungen in Datenverwaltung, Monatsabschlag/Buchungen und Abrechnung lauten einheitlich „Zurück zum Hauptmenü“ / „Back to main menu“.
- Buy-Me-a-Coffee bleibt der letzte README-Abschnitt; GitHub und HACS/Marketplace verwenden dieselbe README. Logo- und Icon-Brand-Dateien bleiben im Projektarchiv enthalten.
- Regressionstests um Plausibilitätsfälle für Verbrauch, Einspeisung, Zahlungen, Korrekturen, Monatswechsel, Tarifänderungen und Cent-genaue Ergebnisse erweitert.

### Noch in Home Assistant zu prüfen
- Vollständige Laufzeit- und Frontendprüfung in einer realen HA-Installation mit produktiven Zählern und Verträgen.
- Öffentliche Home-Assistant-Logo-/Icon-Anzeige nach Einreichung der Brand-Dateien im offiziellen Brands-Verzeichnis.

## 0.0.2-beta.1 – R0205

### Vertrags-, Zahlungs- und Sicherheitskorrekturen
- Vertragsverwaltung behält die bereits vorhandenen getrennten Verbrauchs-/Einspeisekonditionen sowie Vertragsbeginn/-ende; die bestehenden zeitbezogenen Felder bleiben erhalten.
- Zählerbezogene Kontostandssensoren stellen weiterhin die zentral berechneten Kosten-/Erlöspositionen und Buchungsauswirkungen als Attribute für die Karte bereit.
- Monatsabschläge werden nicht mehr automatisch als bezahlt verbucht. Nur nachgewiesene/erfasste Zahlungen reduzieren den Kontostand; erwartete Abschläge bleiben separat sichtbar.
- Abrechnungs-Snapshot-Datenbankzugriffe in den OptionsFlow-Schritten werden in den Executor ausgelagert.
- HACS-Beta-Dateiname auf den stabilen, revisionsfreien Namen `Integration-VerbrauchsMonitor-0.0.2-Beta.zip` korrigiert; Release-Workflow erzeugt für Beta und Prod die jeweils vereinbarten stabilen Assetnamen.
- Home-Assistant-Brand-Assets `icon.png` und `logo.png` aus dem bestehenden Projektlogo ergänzt.
- Rückkehrbeschriftung im Menü „Abrechnung“ auf „Zurück zum Hauptmenü“ vereinheitlicht (englisch: „Back to main menu“).

### Noch gemeinsam in Home Assistant zu prüfen
- Darstellung der aktuellen Abrechnung in jeder Zählerkarte mit mehreren Verträgen und unterschiedlichen Laufzeiten.
- Monatsabschlagsübersichten und Änderungen je Vertrag, getrennt nach Verbrauch und Einspeisung.
- Historisierung von Tarifänderungen über Vertragswechsel hinweg und Mehrfach-Zählerwechsel.
- Tatsächliche Logo-/Icon-Anzeige: Die Brand-Dateien sind vorbereitet; die öffentliche Anzeige in HA hängt zusätzlich von der Übernahme in das Home Assistant Brands-Verzeichnis ab.

## 0.0.2-beta.1 – R0204

### Navigation und Konfigurationsmenü
- Hauptmenü in „VerbrauchsMonitor - Konfiguration“ umbenannt und gemäß Vorgabe neu sortiert: Vertragsdaten, Zähler, Zählertausch, Monatsabschlag und Buchungen, Abrechnung, Prognose & Zuverlässigkeit, Datenverwaltung, Über.
- Zählerverwaltung auf getrennte Schritte umgestellt: zuerst ausschließlich Aktion, danach bei Bearbeiten/Löschen die Auswahl eines aktiven Zählers.
- Zählerlöschung erhält eine eigene Bestätigungsseite; die Auswahl wird vor der Ausführung erneut auf aktiven Status geprüft.
- Deutsche und englische Übersetzungen für die neuen Schritte ergänzt.

## 0.0.2-beta.1 – R0203

### Zählerverwaltung, Zählertausch und Prognose-Entitäten
- Versionsanzeige im Dialog „Über“ zeigt nutzerfreundlich „0.0.2 – Beta“; interne HACS-/Manifest-Version bleibt `0.0.2-beta.1`.
- Zählerverwaltung zeigt die Aktion nur im ersten Schritt; der Folgeschritt enthält ausschließlich die passende Zählerauswahl.
- Bei „Zähler bearbeiten“ werden ausschließlich aktive Zähler angeboten.
- Aktive Zähler können nicht nachträglich als Austauschzähler markiert werden; Austauschvorbereitung und Endzählerstände sind aus der Bearbeitung aktiver Zähler entfernt.
- Ein vorbereiteter Austauschzähler muss einem aktiven Vorgängerzähler zugeordnet werden. Die Auswahl des späteren Tauschs wird auf diesen Vorgänger begrenzt.
- Optionale Umgebungsentitäten der Prognose werden anhand Messgröße, Einheit, Verfügbarkeit und grundlegender Plausibilität gefiltert.
- Deutsche und englische Übersetzungen sowie Projektdokumentation aktualisiert.

## 0.0.2-beta.1 – R0202

### Erste Abrechnungshistorie und Verwaltungsnavigation
- Abrechnungsmenü um „Abrechnung löschen“ mit Bestandsprüfung, Mehrfachauswahl und ausdrücklicher Bestätigung ergänzt.
- Abrechnungserstellung speichert einen unveränderlichen Snapshot der ausgewählten Vertrags-, Zähler-, Tarif- und zugeordneten Buchungsquelldaten für einen angegebenen Zeitraum.
- Gespeicherte Snapshots können ausgewählt und eingesehen werden; Löschen betrifft ausschließlich ausdrücklich ausgewählte Snapshots.
- Deutsche und englische Optionen-Übersetzungen ergänzt.
- Hinweis: Diese erste Ausbaustufe archiviert Quelldaten. Eine vollständige fachliche Kosten-/Erlösberechnung und ein druckfertiges Abrechnungsdokument sind noch Gegenstand der gemeinsamen Praxistests und Folgearbeiten.

## 0.0.2-beta.1 – R0200

### Statische Codeprüfung und Fehlerbehandlung
- Die drei still abgefangenen Recorder-/Statistik-Ausnahmen in `sensor.py` wurden fachlich geprüft. Da Recorder und Langzeitstatistiken optionale Quellen sind und definierte Fallbacks folgen, bleiben diese Ausnahmen bewusst still; die Stellen sind mit `noqa: S110` und einer Begründung dokumentiert.
- Breite Ausnahmebehandlungen mit fachlichem Fallback oder Fehlerprotokollierung wurden beibehalten, damit optionale Recorder-Funktionen und Flow-Grenzen weiterhin robust bleiben.
- Quellcode wurde ohne Ruff anhand von Python-AST-Prüfungen, Kompilierung und gezielten manuellen Prüfungen untersucht.
- Für zukünftige Projektprüfungen wird Ruff nicht als verpflichtender Prüfschritt verwendet.

## 0.0.2-beta.1 – R0199

### Release- und Repository-Korrekturen
- HACS-Release-ZIP wird aus dem Integrationsordner erstellt; `manifest.json` liegt direkt im ZIP-Root.
- Beta-Tag-Erkennung ist auf `*-beta.*` erweitert; GitHub-Releases werden als Pre-Releases markiert.
- Release-Asset, `hacs.json` und verbindliches Dateinamensschema sind auf `Integration-VerbrauchsMonitor-0.0.2-Beta-R0198.zip` abgestimmt.
- `issue_tracker` wurde im Integrationsmanifest ergänzt.
- Testquellen verbleiben im regulären `tests/`-Ordner; Testprotokolle wurden nach `docs/archive/` verschoben.
- Veraltete lose Testprotokolle entfernt und `*.log` in `.gitignore` aufgenommen.
- Dokumentation zum privaten Datenbankexport gegen die implementierten Speicher- und Zugriffspfade abgeglichen.
- README auf einen einzigen aktuellen Entwicklungsstand reduziert; die chronologische Revisionshistorie wird ausschließlich im Changelog gepflegt.
- Dokumentationsindex ergänzt und Installationsanleitung auf den aktuellen Beta-Stand sowie die Manifest-Mindestversion gebracht.
- Release-/HACS-Dateiname auf `Integration-VerbrauchsMonitor-0.0.2-Beta-R0199.zip` aktualisiert.

## 0.0.2-beta.1 – R0197

### Periodenstart und Rücksetzzeitpunkt
- Tages-, Wochen-, Monats- und Jahresverbrauch sowie Einspeisung stellen `period_start`, `last_reset` und `period_type` als Entity-Attribute bereit.
- Beginn und manuelle Rücksetzung werden dauerhaft im jeweiligen Home-Assistant-Store gespeichert und nach Neustarts wiederhergestellt.
- Reguläre Kalenderwechsel setzen den Periodenbeginn auf den tatsächlichen erkannten Wechselzeitpunkt; manuelle Rücksetzungen verwenden den exakten Ausführungszeitpunkt.
- Die Regressionstestsuite wurde bereinigt: veraltete, bereits ersetzte Skip-Tests wurden entfernt; die zugrunde liegenden aktuellen Tests bleiben erhalten.
- README-Unterstützungsbereich verwendet Markdown und Buy-Me-a-Coffee-Link, damit er in GitHub und Home Assistant Marketplace angezeigt werden kann.

## 0.0.2-beta.1 – R0196

### Zählertausch und Navigation
- Austauschzähler werden bei der Vorbereitung ohne Messwert-Entitäten und ohne Zählerstände gespeichert; Messrichtung, Vertragsreferenzen und Einspeise-Himmelsrichtungen bleiben als Stammdaten erhalten.
- Die tatsächliche Inbetriebnahme ordnet neue Messwert-Entitäten und Anfangszählerstände erst im Menü „Zählertausch“ zu.
- Der alte Zähler bleibt bis zur abschließenden Bestätigung aktiv; die Aktivierung des neuen logischen Messquellen-Satzes und die Deaktivierung/Archivierung des bisherigen physischen Abschnitts erfolgen gemeinsam.
- Vorbereitete Zähler können in der Zählerbearbeitung nicht versehentlich mit Live-Entitäten ausgestattet werden.
- Navigation und Rücksprungziele wurden überprüft und Regressionstests ergänzt.

## 0.0.2-beta.1 – R0195

- Vereinheitlicht die Rücksprungnavigation der Verwaltungs-Untermenüs.
- Ergänzt „Zurück zur Verwaltung“ in den Menüs Abrechnung, Monatsabschlag/Buchungen und Datenverwaltung.
- Ergänzt „Zurück zur Datenverwaltung“ im Recorder-Entitäten-Menü.
- Nach Bestätigung der Abrechnungsansichten und Recorder-Entitäten wird in das jeweilige Ursprungsmenü zurückgeführt, nicht unerwartet in ein anderes Menü.
- Deutsche und englische Menütexte sowie Regressionstests synchronisiert.
- Mindestversion Home Assistant: 2026.11.0.

### R0195 – Qualitätssicherung
- 697 Regressionstests bestanden, 19 übersprungen.
- Python-Kompilierung erfolgreich.
- JSON-Validität und Übersetzungs-Key-Parität geprüft.
- Kein vollständiger Home-Assistant-Core-/Browser-Laufzeittest durchgeführt.

## 0.0.2-beta.1 – R0194

- Verschiebt „Diesen Zähler für einen Zählertausch vorbereiten“ in den ersten Wizard-Schritt direkt unter die Messrichtungs-Auswahl.
- Übernimmt die Zählertausch-Auswahl über alle Wizard-Schritte; Endzählerstände werden nur bei aktivierter Vorbereitung abgefragt. Die Checkbox wurde aus dem späteren Zählerformular entfernt.
- Entfernt die wiederholte Vertragsauswahl und die Checkbox „Keinen Verbrauchs-/Einspeisevertrag einrichten“ aus den Vertragsformularen. Vorhandene Verträge werden weiterhin im vorgeschalteten, messrichtungsabhängigen Vertragsauswahl-Schritt gewählt.
- Stellt sicher, dass ausgewählte Bestandsverträge im Vertragsformular mit ihren gespeicherten Werten vorbelegt und anschließend unverändert per ID wiederverwendet werden.
- Mindestversion Home Assistant: 2026.11.0.

### R0194 – Qualitätssicherung
- 693 Regressionstests bestanden, 19 übersprungen.
- Python-Kompilierung, JSON-Validität, Übersetzungs-Key-Parität, `strings.json`-Fallback und JavaScript-Syntax geprüft.
- Isolierte Flow-Tests für alle Messrichtungsvarianten, vorhandene Verträge, keine Vertragsduplikate und Zählertausch-Vorbereitung.
- Kein vollständiger HA-Core-/Browser-Laufzeittest in der Build-Umgebung.
- Die gewünschte universelle Footer-Button-Leiste ist mit nativen OptionsFlow-Formularen nicht über eine unterstützte API realisierbar; die Einschränkung ist in `docs/NAVIGATION_COMPATIBILITY.md` dokumentiert.

## 0.0.2-beta.1 – R0193

- Ergänzt die Eingabeart Netto/Brutto je Geldbetrag im Zähler-Wizard: Grundpreis, Arbeitspreis bzw. Einspeisevergütung und Monatsabschlag bzw. Einspeisezahlung.
- Wandelt Bruttoeingaben anhand des Vertrags-MwSt.-Satzes mit `Decimal` in kanonische Nettowerte um; Rundung erst auf 12 Nachkommastellen. 0 % MwSt. bleibt unverändert.
- Speichert die jeweilige Eingabeart am Vertrag und zeigt Bestandswerte beim erneuten Öffnen in der gespeicherten Eingabeart.
- Verbrauchs- und Einspeisevertrag werden bei Messrichtung „Verbrauch und Einspeisung“ nacheinander in getrennten Schritten bearbeitet.
- Ergänzt die Rückkehraktion „Zurück zur Datenverwaltung“ in der Datenbank-Menünavigation.
- Mindestversion Home Assistant bleibt 2026.11.0.

### R0193 – Qualitätssicherung
- 683 Regressionstests bestanden, 19 übersprungen.
- Python-Syntax/Kompilierung, JSON-Validität, Übersetzungs-Key-Abgleich und JavaScript-Syntax geprüft.
- Isolierte OptionsFlow-Tests für Netto-/Brutto-Umrechnung bei 19 % und 0 % MwSt., beide Messrichtungen und sequenzielle Vertragsabfrage.
- Kein vollständiger Home-Assistant-Core-/Browser-Laufzeittest in dieser Build-Umgebung.

## 0.0.2-beta.1 – R0192

- Der erste Schritt des Zähler-Wizards fragt nur noch die Messrichtung ab.
- Ein separater Folgeschritt zeigt ausschließlich die gewählte Messrichtung und die dazugehörigen Vertragsauswahlen. Die drei Messrichtungsoptionen werden nicht erneut angezeigt.
- „Nur Verbrauch“ zeigt nur Verbrauchsverträge, „Nur Einspeisung“ nur Einspeiseverträge und „Verbrauch und Einspeisung“ beide Vertragsarten.
- Fehlende benötigte Verträge werden mit einem verständlichen Hinweis gemeldet; unpassende Vertrags-IDs werden abgewiesen.
- Mindestversion von Home Assistant in HACS-Metadaten und README auf 2026.11.0 vereinheitlicht.

### R0192 – Qualitätssicherung
- Regressionstests für die erste und zweite Wizard-Seite, alle drei Messrichtungsvarianten, fehlende Verträge und das Zurückweisen einer Vertrags-ID der nicht ausgewählten Richtung.

## 0.0.2-beta.1 – R0191

- Behebt den von Home Assistant gemeldeten Setup-Fehler: `ServiceRegistry.async_register()` akzeptiert kein Argument `admin_only`.
- Registriert `database_status`, `database_optimize`, `database_export`, `database_import`, `set_billing_baseline` und `update_contract` über eine gemeinsame Admin-Berechtigungsprüfung.
- Die Prüfung verwendet den Benutzer aus `call.context.user_id`; unbekannte Benutzer und Nicht-Administratoren werden abgewiesen. Interne Aufrufe ohne Benutzer-ID bleiben – wie bei Home Assistants Admin-Service-Helper – zulässig.
- Antwortmodi `ONLY` und `OPTIONAL` sowie die vorhandenen Service-Schemas bleiben erhalten.

### R0191 – Qualitätssicherung
- 670 Regressionstests bestanden, 19 vorhandene Tests übersprungen.
- Python-Kompilierung, JSON-Validität, Übersetzungs-Key-Parität, JavaScript-Syntax und ZIP-Integrität geprüft.
- Ein vollständiger Home-Assistant-Core-Laufzeittest ist in dieser Build-Umgebung nicht verfügbar; die Service-Berechtigungslogik wurde isoliert mit Laufzeitstubs getestet.

## 0.0.2-beta.1 – R0191

- Behebt den von Home Assistant gemeldeten Setup-Fehler: `ServiceRegistry.async_register()` akzeptiert kein Argument `admin_only`.
- Registriert `database_status`, `database_optimize`, `database_export`, `database_import`, `set_billing_baseline` und `update_contract` über eine gemeinsame Admin-Berechtigungsprüfung.
- Die Prüfung verwendet den Benutzer aus `call.context.user_id`; unbekannte Benutzer und Nicht-Administratoren werden abgewiesen. Interne Aufrufe ohne Benutzer-ID bleiben – wie bei Home Assistants Admin-Service-Helper – zulässig.
- Antwortmodi `ONLY` und `OPTIONAL` sowie die vorhandenen Service-Schemas bleiben erhalten.

### R0191 – Qualitätssicherung
- 670 Regressionstests bestanden, 19 vorhandene Tests übersprungen.
- Python-Kompilierung, JSON-Validität, Übersetzungs-Key-Parität, JavaScript-Syntax und ZIP-Integrität geprüft.
- Ein vollständiger Home-Assistant-Core-Laufzeittest ist in dieser Build-Umgebung nicht verfügbar; die Service-Berechtigungslogik wurde isoliert mit Laufzeitstubs getestet.

## 0.0.2-beta.1 – R0190

- Behebt den Startfehler unter Home Assistant 2026.11.1: Der Datenbank-Export-Endpunkt importiert `KEY_HASS_USER` nicht mehr aus dem nicht mehr vorhandenen Modul `homeassistant.auth.const`.
- Die authentifizierte HTTP-View verwendet den von Home Assistant dokumentierten Request-Eintrag `request["hass_user"]` und prüft weiterhin explizit `user.is_admin`. `requires_auth = True` bleibt aktiv.
- Ergänzt einen Regressionstest, der den inkompatiblen Import ausschließt und die Admin-Prüfung sowie den aktuellen Request-Zugriff absichert.

### R0190 – Qualitätssicherung
- Python-/Import-Syntax, Regressionstests, JSON-Dateien, Übersetzungs-Key-Parität, JavaScript-Syntax und ZIP-Integrität geprüft.
- Der konkrete Importfehler aus dem Nutzerprotokoll wird durch den entfernten Import behoben. Ein vollständiger Home-Assistant-2026.11.1-Laufzeittest kann in dieser Build-Umgebung weiterhin nicht ausgeführt werden.

## 0.0.2-beta.1 – R0189

- Sicherheitskorrektur: Datenbankexporte werden nicht mehr unter `www` abgelegt. Die bekannte alte Exportdatei wird beim Start gezielt aus dem öffentlichen Ordner entfernt. Sie liegen unter `config/verbrauchsmonitor/export/`; der Exportdownload erfolgt über eine authentifizierte und zusätzlich auf Administratoren beschränkte HTTP-View. Importdateien werden ausschließlich aus diesem privaten Verzeichnis gelesen; Pfad-Traversal bleibt gesperrt.
- Fehlerkorrektur: `Decimal` wird in `sensor.py` global importiert. Die Prognose-Fallbacks bei nicht berechenbarem Zählerwechsel-Delta lösen dadurch keinen `NameError` mehr aus.
- Berechtigungen: Datenbank-, Vertrags- und Abrechnungsbasis-Services sind Administratoren vorbehalten. Services besitzen Eingabeschemata; `update_contract` ist in `services.yaml` dokumentiert.
- Datenbank: Snapshot-Schreiboperationen und die zugehörigen Lese-/Änderungs-/Schreibabläufe werden über einen prozessweiten reentrant lock serialisiert.
- Config Entry und Metadaten: Single-Instance-Kennzeichnung ergänzt; `iot_class` auf `calculated` korrigiert; Manifest-Schlüssel sortiert. `pyproject.toml` und README-Badge auf den 0.0.2-Beta-Zweig angeglichen.
- Qualitätssicherung: Tests liegen als normales `tests/`-Verzeichnis vor; CI-Prüfungen für Regressionstests, Ruff-Korrektheitsregeln, HACS und hassfest ergänzt. `.gitignore` schützt SQLite-Dateien und `.storage/`. Screenshot-Dateinamen sind ASCII-kompatibel; Banner komprimiert. Historische Testberichte sind archiviert.
- Neue Regressionen: vier Zähler mit vier separaten Verträgen, getrennte Buchungen/Abschläge, Datenbankexport außerhalb von `www` und Schutz gegen Import-Pfad-Traversal.

### R0189 – Prüfstatus
- 666 Tests bestanden, 19 Tests übersprungen (vorhandene testbedingte Skip-Markierungen).
- Python-Kompilierung, JSON-Validität, Übersetzungs-Key-Parität, JavaScript-Syntax und ZIP-Integrität geprüft.
- Ruff, hassfest und ein echter Home-Assistant-Laufzeittest konnten in der Build-Umgebung nicht ausgeführt werden. Dafür ist eine CI-Konfiguration hinterlegt; die CI-Ergebnisse liegen erst nach Ausführung auf GitHub vor.

## 0.0.2 Beta – R0188

- Entfernt den doppelten Menüpunkt „Neuen Zähler hinzufügen“ aus der obersten VerbrauchsMonitor-Verwaltung. Der Wizard wird ausschließlich über „Zähler“ → „Neuen Zähler anlegen“ gestartet.
- Der Zähler-Wizard zeigt nach Auswahl der Messrichtungen vorhandene Verbrauchs- und Einspeiseverträge bereits auf der ersten Wizard-Seite an, jeweils mit Vertragsname, Anbieter und Vertragsnummer.
- Fehlt für eine benötigte Messrichtung ein Vertrag, wird der Vorgang mit einem eindeutigen Hinweis blockiert: Der Vertrag muss zuerst unter „Vertragsdaten“ angelegt werden.
- Die Auswahl eines bestehenden Vertrags führt direkt in das entsprechende Vertragsformular und übernimmt dessen gespeicherte Identität, Abrechnungsdauer, Steuersatz, Grundpreis, richtungsbezogenen Preis, Abschlag und vorhandene Datumswerte als Feldvorgaben.
- Bestehende Verträge werden anhand ihrer ID wiederverwendet; es werden keine Vertragsduplikate angelegt und keine Bestandswerte durch den Wizard geändert.
- Regressionstests für die Vertragsauswahl am Wizard-Anfang, fehlende Verträge, Datenübernahme, Vertragswiederverwendung und den einzigen Einstiegspunkt über die Zählerverwaltung ergänzt.

## 0.0.2 Beta – R0187

- Optimiert den bestehenden Options-Wizard für die Wiederverwendung vorhandener Verträge: Das Feld „Vorhandenen Vertrag verwenden“ steht im Verbrauchs- und Einspeisevertrag jetzt an erster Stelle.
- Nach Auswahl eines Bestandsvertrags und Betätigung von „Weiter“ wird das Formular erneut mit dessen gespeicherten Vertragsdaten vorbelegt (Name, Anbieter, Vertragsnummer, Vertragsbeginn, Abrechnungsbeginn/-dauer, Mehrwertsteuer, Grundpreis, richtungsbezogener Arbeitspreis bzw. Einspeisevergütung und Abschlag). Der bestehende Vertrag wird unverändert referenziert und nicht dupliziert oder stillschweigend geändert. Wenn HA den unveränderten optionalen Selector beim zweiten Submit auslässt, wird die vorgemerkte Vertrags-ID weiterverwendet.
- Die Checkbox „Als Zählertausch vorbereiten“ wurde an den Anfang des Zählerformulars verschoben und ist damit vor den übrigen Zählerfeldern sichtbar. Die alten Zählerdaten werden weiterhin erst im separaten Zählertausch ausgewählt.
- DE/EN-Beschreibungen und Regressionstests für die Formularreihenfolge, beide Vertragsrichtungen, vollständige Datenvorbelegung und alle drei Zählerarten aktualisiert.

### R0187 – Qualitätssicherung
- 672 Regressionstests bestanden.
- Python-Syntax, JavaScript-Syntax, JSON-Validität, Übersetzungs-Key-Parität und Übereinstimmung von `strings.json` mit der deutschen Fallback-Datei geprüft.
- Die OptionsFlow-Methoden und Formularschemas wurden mit isolierten Home-Assistant-API-Stubs ausgeführt. Ein echter Home-Assistant-Core-/Frontend-Laufzeittest ist in dieser Build-Umgebung nicht verfügbar und wird nicht als bestanden ausgewiesen.

## 0.0.2 Beta – R0185

- Behebt den im Home-Assistant-Protokoll nachgewiesenen Fehler beim Öffnen des Verbrauchsvertrags-Formulars: Die NumberSelector-Konfiguration erlaubte kein numerisches `step` kleiner als `0.001`. Der bisherige Wert `0.000001` führte deshalb beim Erzeugen des Formulars zu `probatio.error.MultipleInvalid: not a valid value at 'step'`.
- Erster Korrekturversuch: Der zentrale `_num`-Helper wandelte Schrittweiten unter `0.001` in `step="any"` um. Dieser Ansatz bestand die damaligen Stub-Tests, wurde aber durch den anschließenden Laufzeittest des Nutzers in Home Assistant 2026.11.1 widerlegt: Die installierte Selector-/Probatio-Version lehnt auch `step="any"` ab.
- Die sechsstellige Tarifgenauigkeit blieb serverseitig erhalten. Die tatsächlich HA-kompatible Korrektur ist in R0186 dokumentiert: Tarifwerte werden nicht mehr mit einem NumberSelector erfasst.

### R0185 – Qualitätssicherung
- 661 Regressionstests bestanden. Die damalige Prüfung verwendete jedoch einen nachgebildeten Selector-Vertrag und hat die konkrete Schema-Validierung der Zielinstallation nicht erfasst.
- Der Nutzer-Laufzeittest zeigte anschließend `probatio.error.MultipleInvalid: not a valid value at 'step'`. Die damalige R0185-Freigabe war daher nicht ausreichend abgesichert; die Korrektur erfolgte in R0186.

## 0.0.2 Beta – R0184

- Behebt den in Home Assistant 2026.11.1 beobachteten Startfehler des bestehenden Zähler-Wizards: `ConfigEntry.options` kann als unveränderliches `mappingproxy` bereitgestellt werden. Die OptionsFlow-Prüfung akzeptiert jetzt das Mapping-Protokoll (`collections.abc.Mapping`) statt ausschließlich konkrete `dict`-Objekte.
- Erstellt für den Wizard unmittelbar eine eigene veränderbare Kopie der Optionen. Die unveränderlichen Originaloptionen und darin enthaltene Bestandsdatensätze werden beim Öffnen nicht verändert; bestehende Werte werden weiterhin erst beim abschließenden „Fertigstellen“ gespeichert.
- Ergänzt gezielte Regressionstests mit dem echten Python-Typ `types.MappingProxyType`, einschließlich leerer und befüllter Optionen sowie aller drei Messrichtungs-Auswahlen. Nicht-Mapping-Werte werden weiterhin kontrolliert abgewiesen.
- Aktualisiert die zentralen Release-Metadaten, die Kartenrevision, README und Regressionserwartungen auf R0184.

### R0184 – Qualitätssicherung
- 656 Regressionstests bestanden. Darin enthalten sind Tests der MappingProxyType-Kompatibilität, der drei Messrichtungs-Einstiege, der unveränderten Bestandsoptionen und der bisherigen Wizard-/Preis-/Reset-Regressionen.
- Python-Dateien kompiliert; JSON-Dateien und Übersetzungsdateien validiert; JavaScript-Syntax und ZIP-Struktur geprüft.
- Die konkrete MappingProxyType-Ursache ist mit dem Standardbibliothekstyp reproduziert und abgedeckt. Ein vollständiger Home-Assistant-Core-/Frontend-Laufzeittest bleibt mangels installierter HA-Core-Umgebung offen und wird nicht als bestanden ausgewiesen.

## 0.0.2 Beta – R0183

- Härtet den dauerhaft verfügbaren Wizard für bestehende Installationen: Der Wechsel von der Messrichtungs-Auswahl zum Vertragspartner-Formular liefert das Formular jetzt direkt zurück, statt einen weiteren Flow-Schritt innerhalb des laufenden Schritts aufzurufen.
- Das Vertragspartner-Feld verwendet einen nativen Voluptuous-Texttyp (`str`), der von Home Assistant ohne zusätzliche Selector-Konvertierung in ein Frontend-Formular umgesetzt wird. Die fachliche Validierung bleibt serverseitig: mindestens ein Zeichen, ausschließlich Unicode-Buchstaben und Ziffern.
- Die Options-Flow-Bestandsdaten werden vor der Verarbeitung explizit auf eine Mapping-Struktur geprüft. Fehler werden mit Traceback protokolliert; bestehende Optionen bleiben bis „Fertigstellen“ unverändert.
- Die Bruttopreis-Entitäten geben den Bruttopreis in `ct/kWh` aus, passend zur Darstellung der Abrechnungskarte. Die volle Genauigkeit bleibt im Sensorwert und in `gross_price_ct_kwh` erhalten; die Anzeige schlägt zwei Nachkommastellen vor. Der entsprechende Wert in HA-Währung pro kWh bleibt zusätzlich als Attribut `gross_price_currency_kwh` verfügbar.
- Die Abrechnungskarte verwendet die richtungsbezogenen Bruttopreis-Entitäten als kanonische Preisquelle. Eine zweite Mehrwertsteuerberechnung im Frontend für Arbeitspreis/Einspeisevergütung entfällt; der Kartenpreis und der Sensorwert stammen damit aus derselben Backend-Berechnung.
- Bruttopreis-Sensoren tragen jetzt die Zähler-Metadaten und Rollenkennungen, damit sie eindeutig dem richtigen physischen/logischen Zähler und der Messrichtung zugeordnet werden.

### R0183 – Qualitätssicherung
- 648 Regressionstests bestanden, einschließlich der drei Messrichtungs-Auswahlen, Vertragspartner-Wiederverwendung und Eingabevalidierung, nativer Formularfeldtypen, Zähler-/Zählertausch-Formularen und Bruttopreis-/Kartenkonsistenz.
- Python-Syntax/Kompilierung, JavaScript-Syntax, JSON-Dateien, Übersetzungsstruktur, HACS-Konfiguration und ZIP-Inhalt geprüft.
- Home Assistant Core 2026.11.1 ist in der Build-Umgebung nicht installiert. Ein echter HA-Frontend-/OptionsFlow-Laufzeittest konnte daher nicht ausgeführt werden und wird ausdrücklich nicht als bestanden ausgewiesen.

## 0.0.2 Beta – R0182

- Behebt die Ursache des weiterhin angezeigten „Unknown error occurred“ beim Öffnen des Vertragspartner-Schritts im Einrichtungsassistenten: Das Formularschema enthielt eine benutzerdefinierte Python-Validierungsfunktion als Feldvalidator. Diese Funktion kann Home Assistant nicht in ein Frontend-Selector-Schema umwandeln.
- Ersetzt den nicht serialisierbaren Callable-Schemawert durch einen nativen Home-Assistant-TextSelector. Die verbindliche Validierung (mindestens ein Zeichen, ausschließlich Unicode-Buchstaben und Ziffern) bleibt serverseitig im Schritt-Handler erhalten.
- Ergänzt Regressionstests, die ausdrücklich prüfen, dass der Vertragspartner-Schritt nur native HA-Selectoren verwendet und nach jeder der drei Messrichtungs-Auswahlen als Formular gerendert werden kann.
- Bestehende Optionen, Verträge, Zähler und Historien bleiben bis „Fertigstellen“ unverändert. Kein Config-Entry-Neuanlegen und keine Neuinstallation erforderlich.

### R0182 – Qualitätssicherung
- 643 Regressionstests bestanden; zuvor vorhandene, inzwischen veraltete Assertions wurden auf den aktuellen Optionsflow und Revisionsstand aktualisiert.
- Python-Kompilierung, JavaScript-Syntax, JSON-Validität und Übersetzungsstruktur geprüft.
- Die neue Regression deckt die konkrete Schema-Serialisierungsursache ab. Ein vollständiger Home-Assistant-Core-/Frontend-Laufzeittest bleibt mangels installierter HA-Core-Umgebung offen und wird nicht als bestanden ausgewiesen.

## 0.0.2 Beta – R0181

- Korrigiert den Start des dauerhaft verfügbaren Zähler-Wizards in bestehenden Installationen: Die Messrichtungs-Auswahl wird defensiv aus den von Home Assistant gelieferten Selector-Payloads gelesen (Skalar, Ein-Element-Liste und Options-Mapping); ein nicht mitgesendeter unveränderter Standardwert wird als die im Formular sichtbare Standardauswahl „Verbrauch und Einspeisung“ behandelt.
- Macht die Formularerstellung für den Vertragspartner-Schritt unabhängig von dynamisch erzeugten Bestands-Selectoren. Bestehende Vertragspartner werden anhand des normalisierten Namens wiederverwendet; dadurch blockieren unvollständige Legacy-IDs den Einstieg in den Wizard nicht.
- Ergänzt einen sicheren deutschen Sprach-Fallback, wenn die HA-Sprachinformation beim Formularaufbau nicht verfügbar ist.
- Erweitert die Regressionstests um alle drei vollständigen Messrichtungsabläufe mit neu angelegten Verträgen und Zählern, bidirektionale und getrennte Zähler, Zählertausch-Vorbereitung sowie unterschiedliche Selector-Payload-Formen.
- Bestehende Config-Entry-Daten werden weiterhin nur als Arbeitskopie verwendet; gespeichert wird erst nach „Fertigstellen“. Ein Update erfordert keine Neuinstallation.

### R0181 – Qualitätssicherung
- 643 Regressionstests bestanden.
- Python-Kompilierung, JavaScript-Syntax, JSON-Validität, Übersetzungsstruktur, HACS-Konfiguration und ZIP-Inhalt geprüft.
- Kein echter Home-Assistant-Core-/Frontend-Laufzeittest in HA 2026.11.1 möglich, da Home Assistant in der Build-Umgebung nicht installiert ist und keine Netzwerkverbindung zur Installation verfügbar war. Dieser Test bleibt ausdrücklich offen.

## 0.0.2 Beta – R0179

- Behebt einen Fehler im dauerhaft verfügbaren Einrichtungsassistenten bestehender Installationen: Legacy-Vertragspartner ohne interne ID werden beim Wiederverwenden in der Flow-Arbeitskopie repariert, ohne die gespeicherte Konfiguration vor „Fertigstellen“ zu verändern.
- Verhindert ungültige Home-Assistant-Auswahlelemente mit leerer Optionsliste. Vorhandene Vertragspartner und Verträge werden nur dann als Dropdown angeboten, wenn mindestens eine gültige ID vorhanden ist.
- Behandelt beschädigte oder ältere Bestandsdatensätze defensiv (Listen-/Dictionary-Form, fehlende IDs und unerwartete Richtungswerte), ohne vorhandene Datensätze beim Öffnen des Wizards zu verändern.
- Führt Legacy-Vertragspartner ohne ID beim Fertigstellen anhand des Namens in den vorhandenen Datensatz zurück, statt einen doppelten Vertragspartner anzulegen.
- Ergänzt Fehlerbehandlung beim Laden der bestehenden Konfiguration sowie lokalisierte, konkrete Fehlermeldungen anstelle einer unbestimmten Fehlersituation.
- Korrigiert die Zuordnung des Anbieternamens zum tatsächlich ausgewählten Vertragspartner.
- Ergänzt ausgeführte Options-Flow-Regressionstests für bestehende Installationen, alle Messrichtungsrouten, Legacy-Datensätze, Vertragsüberspringen, kombinierte Messrichtungen, ungültige Eingaben und Speicherung erst bei „Fertigstellen“.

## 0.0.2 Beta – R0178

- Ergänzt eigenständige Bruttopreis-Sensoren je Zähler und Messrichtung: Verbrauchs-Arbeitspreis und Einspeisevergütung. Die jeweilige Preisquelle ist der richtungsbezogene Vertrag (`consumption_contract_id` bzw. `feed_in_contract_id`), mit Rückfall auf die bisherige `contract_id` für Bestandsinstallationen.
- Bruttopreise werden aus Nettopreis und konfigurierter Mehrwertsteuer einschließlich 0 % berechnet und als Wert in der Home-Assistant-konfigurierten Währung pro kWh ausgegeben. Der präzise Bruttopreis in ct/kWh wird zusätzlich als Attribut bereitgestellt. Ohne gültigen Einspeisepreis wird keine Einspeisepreis-Entität angelegt.
- Ergänzt eine dauerhaft gespeicherte Rücksetzungshistorie. Jeder Reset protokolliert Zeitpunkt, Zähler, Messrichtung, gemeinsamen Referenzzählerstand, vorherige Perioden-Stores und Abschluss-/Rollback-Status. Die Historie ist über die Datenverwaltung einsehbar.
- Der Reset bleibt pro Zähler und Messrichtung gebündelt: Tag, Woche, Monat und Jahr erhalten dieselbe aktuelle Referenz und starten gemeinsam bei 0. Vorbereitete und bereits getauschte physische Zähler sind von der Auswahl ausgeschlossen.
- Bestehende Vertragspartner-Validierung und Wizard-Fehlerbehandlung aus R0177 bleiben enthalten. Der Einrichtungsassistent ist über die Optionen bestehender Installationen erreichbar; ein Update erfordert keine Neuinstallation.
- Sensorbezeichnungen für beide Bruttopreis-Entitäten in Deutsch und Englisch übersetzt.
- Rollback-Versuche werden je Store einzeln fortgesetzt; auch ein unvollständiger Rollback wird dauerhaft als solcher protokolliert.
- Regressionstests für Bruttopreis-Entitäten, richtungsbezogene Vertragsauflösung, Währungskennung, Rücksetzungshistorie und ausgeschlossene Zähler ergänzt.

## 0.0.2 Beta – R0177

- Behebt die Vertragspartner-Eingabe im dauerhaft verfügbaren Einrichtungsassistenten: Unicode-Buchstaben und Ziffern sind zulässig, mindestens ein Zeichen ist erforderlich; Leerzeichen innerhalb des Namens und Sonderzeichen werden abgewiesen.
- Validiert den Vertragspartner sowohl im Formularschema als auch erneut serverseitig beim Absenden.
- Verwendet vorhandene Vertragspartner bei identischer Schreibweise (ohne Beachtung der Groß-/Kleinschreibung) erneut, statt Dubletten anzulegen.
- Prüft die Auswahl vorhandener Vertragspartner gegen die tatsächlich vorhandenen IDs.
- Protokolliert Ausnahmen beim Übergang zum nächsten Wizard-Schritt mit vollständigem Traceback und zeigt eine lokalisierte, wiederherstellbare Fehlermeldung. Zwischengespeicherte Eingaben werden dabei nicht persistiert.
- Ergänzt deutsche und englische Fehlermeldungen sowie Regressionstests.

## 0.0.2 Beta – R0176

- Einrichtungsassistent ist jetzt auch bei bestehenden Installationen dauerhaft über die Optionen erreichbar; eine Neuinstallation ist nicht erforderlich.
- Bestehende Verträge, Vertragspartner und Zähler werden beim Start des Assistenten als unveränderte Ausgangsbasis übernommen und können für neue Zuordnungen wiederverwendet werden.
- Änderungen werden zunächst nur im Flow zwischengespeichert und erst mit „Fertigstellen“ gemeinsam in die Optionen übernommen. Abbruch vor dem Abschluss verändert die bestehende Konfiguration nicht.
- Der Assistent ergänzt neue Datensätze anhand eindeutiger IDs und überschreibt keine bereits vorhandenen Datensätze.
- Einrichtungsassistent-Dialoge und Menüeintrag wurden für Deutsch und Englisch ergänzt.

## 0.0.2 Beta.1 – R0175

### Changed
- Neuer mehrstufiger Ersteinrichtungsassistent mit Auswahl der Messrichtungen, Vertragspartner, getrennt erfassbaren und überspringbaren Verträgen, Zähleranordnung und richtungsabhängigen Messwert-Entitäten.
- Die Ersteinrichtung zeigt vor dem Abschluss eine schreibgeschützte Zusammenfassung; erst „Fertigstellen“ legt die Konfiguration an.
- Sensoren für eine nicht konfigurierte Messrichtung werden bei der Ersteinrichtung nicht erzeugt.
- Kontostand-Sensoren berechnen ihre Abrechnung nur bei einer Änderung des Quellzählerstands oder beim lokalen Tageswechsel neu. Wiederholte Home-Assistant-Abfragen von `native_value` liefern den zwischengespeicherten Cent-genauen Wert und lösen keine erneute Listen-/Buchungsberechnung aus.
- Die zeitabhängige Grundpreis- und Abschlagsberechnung wird weiterhin um 00:00:00 Uhr lokal aktualisiert.
- Die zentrale Release-Revision der „Über“-Anzeige wurde auf R0175 angehoben.

### Tests
- Regressionstests für den O(1)-Zugriff auf den Kontostand-Cache sowie dessen Aktualisierung bei Quellwertänderung und Mitternacht ergänzt.
- Die bisherigen Release-Metadaten-Regressionstests auf die neue Revision aktualisiert.


## 0.0.2 Beta.1 R0172 – Zählertausch

- Ergänzt den Menüpunkt „Zählertausch“ mit Auswahl genau eines vorbereiteten neuen und eines aktiven alten Zählers.
- Ergänzt Datum und Uhrzeit des physischen Tauschs sowie eine schreibgeschützte Kontrollvorschau mit acht Zeitraumwerten, aktuellen Buchungs-/Kontostanddaten und – sofern ein neuer Messwert vorliegt – einer finanziellen Vorschau; abschließende separate Bestätigung.
- Verwendet manuell festgelegte Endzählerstände vorrangig; andernfalls wird der letzte gültige HA-Messwert herangezogen.
- Erhält die logische Zähler-ID, Vertrags- und Abrechnungszuordnung, Buchungen sowie die bestehenden HA-Messwert-Entitäten.
- Historisiert alte und neue physische Zählersegmente getrennt für Verbrauch und Einspeisung in SQLite.
- Ergänzt eine gruppierte Datenbankoperation, die alle Segmentdatensätze vor dem Schreiben validiert und gemeinsam speichert.
- Hinterlegt den bestätigten Endstand als Zählerwechsel-Ereignis, damit die vorhandene Offset-Logik nach einem Messwertsprung fortschreiben kann.
- Aktualisiert deutsche und englische Übersetzungen sowie Regressionstests.
- Noch offene Qualitätssicherung: vollständige Ende-zu-Ende-Prüfung der finanziellen Abrechnung und der acht Zeitraum-Sensoren bei rückwirkenden Tauschen und Messlücken; diese Fälle müssen vor einer Produktivfreigabe zusätzlich im Home-Assistant-Laufzeittest geprüft werden.

## 0.0.2 Beta R171 – 27.11.2026

- Datenbankinformationen zeigen den dynamischen vollständigen Pfad einschließlich Dateiname an.
- Leerzeile zwischen Datenbankpfad und Statusinformationen ergänzt.
- Leerzeile zwischen Buchungsanzahl und letzter Änderung ergänzt.
- Keine Änderung an Datenbankschema, Datenbestand oder Optimierungsverhalten.

## 0.0.2 Beta R170 – 27.11.2026

- Korrigiert alle Recorder-Abfragen in `sensor.py`: Langzeitstatistiken und detaillierte Historie laufen über `get_instance(hass).async_add_executor_job()` statt über den allgemeinen Home-Assistant-Executor.
- Belässt CPU-intensive Prognoseberechnungen im allgemeinen Executor; diese sind keine Recorder-Datenbankzugriffe.
- Ignoriert fehlende, `unknown` und `unavailable` Quellzustände während Start/Reload vor der Messwertvalidierung. Diese transienten Zustände verändern keine Referenz und erzeugen keine Warnungsflut.
- Behält die strenge Validierung und Protokollierung tatsächlich fehlerhafter numerischer Messwerte sowie unzulässiger Zählerstands-Rückgänge bei.
- Ergänzt Regressionstests für Recorder-Executor-Verwendung und transiente Quellzustände.

## 0.0.2 Dev R169 – 27.11.2026

- Ergänzt eine migrationssichere SQLite-Schemaerweiterung von Version 1 auf Version 2 mit Vor-Migrationssicherung, getrennten fachlichen Tabellen, relationalen Zuordnungsspalten und Fremdschlüsseln. Die vollständige Snapshot-Payload bleibt als Kompatibilitäts- und Wiederherstellungsgrundlage erhalten.
- Synchronisiert Konfigurationen von Verträgen und logischen Zählern zusätzlich aus den Config-Entry-Optionen in die SQLite-Projektion; die Optionen bleiben vorerst führend.
- Ergänzt zentrale strenge Messwertvalidierung. Ungültige, nicht endliche, negative oder rückläufige Werte überschreiben keine gespeicherten Referenzen. Rückläufige Werte werden nur bei dokumentiertem Zählerwechsel mit gültigem Endstand akzeptiert.
- Ergänzt unabhängiges Prognosemodell 3 – Kalender-Jahreszeitenmodell – und die gewichtete Kombination verfügbarer Prognosemodelle. Fehlende saisonale Daten werden nicht als Nullwerte interpretiert.
- Ändert die Kartenbeschriftung „Bereits gezahlt:“ in „Bereits bezahlt:“ und die englische Beschriftung in „Already paid:“.
- Bewahrt die vorhandene Speicherung der Tages-, Wochen-, Monats- und Jahreswerte unverändert. Keine Löschung historischer Periodenwerte.
- Ergänzt Regressionstests für Migration, Vor-Migrationssicherung, Fremdschlüssel, Messwertvalidierung und das dritte Prognosemodell.

## 0.0.2 Beta R168 – 27.11.2026

- Korrigiert den Periodenreset: Nach dem Schreiben der vier Referenzspeicher wird eine geänderte interne Reset-Generation in den Optionen gespeichert. Dadurch wird der Config-Entry auch dann neu geladen, wenn keine sichtbare Option geändert wurde; die Sensorobjekte lesen die neuen Referenzen erneut ein.
- Sichert die vorherigen Perioden-Store-Inhalte dauerhaft in einem separaten Home-Assistant-Store, bevor Referenzen überschrieben werden; Schreibfehler lösen weiterhin einen Rollback aus.
- Ersetzt die pauschale Abhängigkeitsmeldung durch eine Prüfung mehrfach verwendeter Quell-Entitäten in den konfigurierten Zählerzuordnungen.
- Korrigiert den Bestätigungstext: Gesichert werden die Periodenreferenzen, nicht pauschal die SQLite-Datenbankdatei.
- Ergänzt Regressionstests für Store-Schlüssel, Reset-Generation, Backup und Mehrfachzuordnungen.

## 0.0.2 Beta R167 – 27.11.2026

- Ergänzt unter „Einzelne Datenbereiche zurücksetzen“ den Bereich „Periodenwerte zurücksetzen“ mit direktem Folgeschritt zur Auswahl konfigurierter Zähler und Energierichtungen.
- Der Reset setzt Tag, Woche, Monat und Jahr je ausgewählter Zählerrichtung auf den aktuellen kumulativen Quellzählerstand; nicht konfigurierte Einspeisungen werden nicht angeboten.
- Alle ausgewählten Quellwerte werden vor dem ersten Schreibvorgang geprüft. Bei nicht verfügbaren oder ungültigen Messwerten wird der Reset abgebrochen.
- Die Perioden-Stores werden gezielt aktualisiert; Verträge, Tarife, Buchungen, Abrechnungen und physische Zählerwechsel-Historie werden nicht gelöscht.
- Deutsche und englische Dialogtexte sowie Regressionstests für den neuen Ablauf ergänzt.

## 0.0.2 Beta R166 – 26.11.2026

- Periodenwechsel werden ressourcenschonend einmal täglich um 00:00:05 Uhr lokaler Home-Assistant-Zeit geprüft; zusätzlich erfolgt beim Start bzw. bei der ersten gültigen Messwertaktualisierung ein Abgleich des gespeicherten Periodenschlüssels.
- Fehlende Zählerwerte genau zum Mitternachtszeitpunkt setzen die Zeitraum-Sensoren nicht mehr auf „nicht verfügbar“ und löschen keine Referenzstände. Der erste spätere gültige Messwert eröffnet einen gekennzeichneten Teilzeitraum.
- Ergänzt Wochenverbrauch und Wocheneinspeisung je konfigurierter Messrichtung; Wochenbeginn ist Montag gemäß ISO-Kalenderwoche. Monats- und Jahreswerte bleiben erhalten.
- Keine minütliche Dauerprüfung und keine zusätzlichen Timer je Messwert; die Prüfung erfolgt zentral je Sensor nur einmal täglich sowie ereignisbezogen bei neuen Quellmesswerten.
- Neustart- und Messlückenverhalten wird durch zusätzliche Regressionstests abgesichert.

## 0.0.2 Beta R165 – 26.11.2026

- Ergänzt je konfigurierter Verbrauchs- und Einspeiserichtung eigene Sensoren für Tages-, Monats- und Jahresenergie. Monats- und Jahreswerte verwenden lokale Kalendergrenzen und persistente Referenzstände.
- Monats-/Jahresbasen werden nach Neustarts aus dem Home-Assistant-Store wiederhergestellt und bei fehlender passender Basis soweit möglich aus Recorder-Historie rekonstruiert; andernfalls wird ein ausdrücklich gekennzeichneter Teilzeitraum ab dem ersten verfügbaren Messwert ausgewiesen.
- Rückläufige kumulative Messwerte werden als Zählerreset/-wechsel behandelt: der bis dahin berechnete Abschnitt wird als Offset konserviert und der neue Zählerabschnitt beginnt bei null.
- Recorder-Export listet nur VerbrauchsMonitor-eigene Entitäten, getrennt nach Verbrauch und Einspeisung; externe Quell- und Fremdentitäten werden nicht aufgenommen. Die YAML-Ausgabe verwendet echte Zeilenumbrüche.
- Prognose-Entity-IDs für Jahresbilanzen verwenden deutsche Bezeichnungen; Entity-Registry-Migration behält die vorhandene Unique-ID bei.

## 0.0.2 Beta R164 – 26.11.2026

- Trennt den Hauptmenüpunkt „Abrechnung“ von „Monatsabschlag und Buchungen“ und ordnet beide Bereiche direkt nach „Prognose & Zuverlässigkeit“ ein.
- Benennt den bisherigen Bereich „Abrechnungen und Abschläge“ in „Monatsabschlag und Buchungen“ um; die Reihenfolge lautet „Monatsabschlag ändern“, „Monatsabschläge bearbeiten“, „Buchungen verwalten“.
- Ergänzt den Bereich „Abrechnung“ mit den direkten Navigationspunkten „Abrechnung erstellen“ und „Abrechnung aufrufen“ sowie OK-Schaltflächen in den Ziel-Dialogen. Die eigentliche Abrechnungserstellung und -übersicht sind noch nicht implementiert; die Dialoge bilden zunächst die vereinbarte Navigation ab.

## 0.0.2 Beta R163 – 26.11.2026

- Korrigiert die kanonischen Entity-IDs der Tageswerte auf `*_tagesverbrauch` und `*_tageseinspeisung`; die bestehende Unique-ID bleibt erhalten, sodass die Entity-Registry-Migration die vorhandene Entität umbenennt statt eine neue Identität anzulegen.
- Erweitert die Recorder-Übersicht um beide Tageswerte je konfiguriertem Zähler und ordnet Quellen sowie Tageswerte je Zähler getrennt den Gruppen Verbrauch und Einspeisung zu.
- Formatiert die Include-Ausgabe mit dem VerbrauchsMonitor-Kopfbereich, zusätzlicher `##`-Zeile und `# note:`-Gruppen.
- Entfernt „ca.“ aus der Anzeige „Ø im Monat“.
- Entfernt bei monatlichen Abschlags-/Einnahmenbeträgen ausschließlich innerhalb der Klammern unnötige Nachkommastellen; alle Summen außerhalb der Klammern bleiben unverändert.

## 0.0.2 Beta R162 – 26.11.2026

- Ergänzt unter Datenverwaltung den Menüpunkt „Verwendete Recorder – Entitäten“ mit zwei auswählbaren YAML-Formaten: ohne Einrückung für `recorder.yaml` und mit zwei Leerzeichen Einrückung für eine `include`-Datei. Die Liste wird dynamisch aus den in Home Assistant registrierten Entitäten dieser Integration erzeugt und kann im mehrzeiligen Textfeld markiert und kopiert werden.

## Beta 0.0.2 – R161
- Tageswertsensoren erhalten die gewünschten eindeutigen Anzeigenamen `TagesVerbrauch` und `TagesEinspeisung`; der redundante Zusatz „(heute)“ entfällt.
- Bekannte automatisch erzeugte R160-Namen `Tagesverbrauch (heute)` und `Tages-Einspeisung (heute)` werden bei der Entity-Registry-Migration auf die neuen Namen aktualisiert. Individuelle Benutzerumbenennungen bleiben unangetastet.
- Entity-IDs, Unique-IDs, Tagesbasis, Lernhistorie, Zustandsklasse `total_increasing` und Tageswertberechnung bleiben unverändert.
- Regressionstests prüfen beide exakten Anzeigenamen sowie die Migration der R160-Bezeichnungen und den Schutz individueller Namen.

## Beta 0.0.2 – R159
- Zuverlässigkeitsbewertung überarbeitet: Initiale Recorder-Bewertung wird mit einer expliziten Evidenz-Konfidenz aus Historienlänge, Abdeckung und Stichprobenumfang gewichtet; die Zeitkomponente verwendet eine konservativere Quadratwurzelkurve statt der bisherigen vierten Wurzel. Damit erreicht eine reine Datenqualitätsbewertung nicht vorschnell die 92-%-Obergrenze.
- Verbrauch und Einspeisung bleiben strikt getrennte Bewertungs- und Lernpfade. Unterschiedliche Historienqualität führt zu unterschiedlichen Anfangsbewertungen; identische Werte sind nur noch möglich, wenn die getrennten Belege tatsächlich gleichwertig sind.
- Prognose-Ist-Abweichungen verwenden bei vorhandenen tatsächlichen und prognostizierten kWh-Werten einen energiegewichteten absoluten Prozentfehler. Kleine bzw. nächtliche Null-Einspeisewerte dominieren dadurch die Einspeisungsbewertung nicht. Alte gespeicherte Evaluierungen ohne kWh-Paar bleiben kompatibel.
- Tageswertsensoren korrigieren zusätzlich den alten Registry-Platzhalter über den gespeicherten Originalnamen, sofern kein individueller Benutzername gesetzt ist. Die Namen lauten „Verbrauch (heute)“ und „Einspeisung (heute)“.
- Tageswerte bleiben steigende Tagesdifferenzen aus kumuliertem Zählerstand minus persistenter Tagesbasis; `total_increasing` bleibt die zulässige Energie-Zustandsklasse. Fehlende Tagesbasis wird weiterhin nicht durch einen erfundenen Nullwert ersetzt.
- Keine zusätzlichen Home-Assistant-Entitäten; Kartenlayout, Abrechnungslogik, Lernspeicher und bestehende Entity-IDs bleiben erhalten.

## Beta 0.0.2 – R158
- Zuverlässigkeitsanzeige: Wenn keine ausreichende 12-Monats-Recorder-Historie und noch keine 24 abgeschlossenen Prognose-Ist-Vergleiche vorliegen, wird eine ausdrücklich als initiale Eingangs-/Konfigurationsqualität gekennzeichnete Bewertung aus tatsächlich verfügbaren Messwert-Frische-, Historien- und Tarif-/Abrechnungsdaten berechnet. Fehlende optionale Entitäten werden ausgelassen; es wird kein Mindestwert addiert.
- Tageswertsensoren: Die Korrektur des bekannten Registry-Platzhalters umfasst zusätzlich die HA-Varianten „heute“ und „(today)“, ohne individuelle Umbenennungen zu überschreiben.
- Tagesbasis: Wenn signifikante Recorder-Zustände fehlen, wird die Tagesbasis ersatzweise aus mindestens zwei gültigen kumulativen Langzeitstatistik-Summen des laufenden Tages rekonstruiert. Ohne belastbare Daten bleibt der Tageswert unbekannt statt erfunden.
- Bestehende Entity-IDs, Lernhistorie, Kartenlayout und Abrechnungslogik bleiben erhalten.

## Beta 0.0.2 – R157
- Recorder-Abfragen zur Rekonstruktion der Tagesbasis laufen jetzt über den Recorder-eigenen Executor (`get_instance(hass).async_add_executor_job`) statt über den allgemeinen Home-Assistant-Executor. Dadurch wird der Recorder-Datenbankzugriff integrationskonform ausgeführt.
- Tageswertsensoren verwenden `total_increasing` als zulässige Zustandsklasse für Energie-Entitäten. Der Tagesreset wird als Zählerreset behandelt; fehlende Tagesbasen erzeugen weiterhin keinen erfundenen Wert.
- Ein bekannter fehlerhafter Registry-Anzeigename `(heute)` wird gezielt auf „Verbrauch (heute)“ beziehungsweise „Einspeisung (heute)“ korrigiert. Individuelle Benutzerumbenennungen bleiben erhalten.
- Bestehende Entity-IDs, Tagesbasis-Speicherung, Kartenlayout und Prognosefunktionen bleiben erhalten.

# Changelog

## Beta 0.0.2 – R156
- Behebt die Anzeige „keine Bewertungsgrundlage“ bei vorhandener, ausreichend langer Recorder-Historie: Die vorhandene Historienqualität (Zeitraum, Abdeckung, Kontinuität, Plausibilität und Prognosemethode) liefert jetzt eine nachvollziehbare initiale Zuverlässigkeitsbewertung.
- Diese initiale Bewertung wird ausdrücklich als Recorder-Historienqualität gekennzeichnet und nicht als bereits gemessene Prognosegenauigkeit ausgegeben.
- Sobald mindestens 24 gültige stündliche Prognose-Ist-Vergleiche vorliegen, ersetzen diese die initiale Historienbewertung.
- Zeitlicher Abrechnungsfortschritt und Obergrenzen von 92 %, 94 % beziehungsweise maximal 95 % in der letzten Stunde bleiben unverändert.
- Keine zusätzlichen Home-Assistant-Entitäten; Lernhistorie und R155-Tageswertsensoren bleiben erhalten.


## Beta 0.0.2 – R155
- Neue tägliche Energieentität je konfigurierter Zählerrichtung: „Verbrauch (heute)“ beziehungsweise „Einspeisung (heute)“.
- Tageswerte werden als Differenz des kumulierten Zählerstands zum Tagesbeginn berechnet; Verbrauch und Einspeisung bleiben getrennt.
- Tagesbasis wird je logischem Zähler und Richtung dauerhaft im Home-Assistant-Store gespeichert und nach Neustarts wiederhergestellt.
- Fehlt die gespeicherte Tagesbasis (z. B. bei erstmaliger Installation am laufenden Tag), wird sie soweit möglich aus der Recorder-Historie zum Tagesbeginn rekonstruiert. Ist das nicht möglich, wird kein erfundener Tageswert ausgegeben.
- Bei einem rückläufigen Zählerstand (Reset/Zählerwechsel) wird kein negativer Tagesverbrauch angezeigt.

## Beta 0.0.2 – R154
- Zuverlässigkeitsanzeige ergänzt um den tatsächlichen Fortschritt der Berechnungsphasen: Datenbasis, Prognoseberechnung und Zuverlässigkeitsauswertung. Der Fortschritt ist ausdrücklich unabhängig vom Zuverlässigkeits-Prozentwert.
- Fortschrittswert wird als `(xx %)` zwischen „wird ermittelt“ und dem animierten Symbol angezeigt.
- Fortschritt wird innerhalb der Sensorlaufzeit monoton geführt; zusätzliche Zustandsänderungen können den angezeigten Fortschritt nicht zurücksetzen. Der Spinner bleibt während einer laufenden Neuberechnung aktiv.
- Keine zusätzlichen Home-Assistant-Entitäten; bestehendes R153-Kartenlayout und die fachliche Zuverlässigkeitsberechnung bleiben unverändert.


## Beta 0.0.2 – R151
- Zuverlässigkeit wird nicht mehr aus bloßer Messwert-Aktualität oder vollständigen Tarif-/Finanzdaten abgeleitet; ohne mindestens 24 gültige Prognose-Ist-Vergleiche wird kein Prozentwert ausgegeben.
- Die gemessene Prognosegenauigkeit wird mit dem zeitlichen Fortschritt des Abrechnungszeitraums verknüpft. Die zeitliche Komponente kann die reale Genauigkeit nicht erhöhen.
- Zuverlässigkeitsobergrenze regulär 92 %, in den letzten 24 Stunden 94 % und ausschließlich in der letzten Stunde 95 %; die jeweilige Obergrenze ist kein garantierter Zielwert.
- Abgeschlossene stündliche Vergleiche bleiben bis zu drei Jahre lokal erhalten; die Modellanpassung verwendet weiterhin ein separates aktuelles 90-Tage-Fenster mit Holdout-Prüfung.
- Keine zusätzlichen Home-Assistant-Entitäten. Finanzielle Zuverlässigkeit wird erst aggregiert, wenn echte Prognose-/Abrechnungsergebnisse vergleichbar vorliegen.
- Regressionstests für Zeitfaktor, 95-%-Grenze, fehlende Evidenz und Langzeitspeicherung ergänzt.

## Beta 0.0.2 – R150
- Konfigurationsnavigation und Dialogtitel auf „Prognose & Zuverlässigkeit“ umbenannt.
- Fünf optionale Wetter-/Umgebungsentitäten ergänzt: Außentemperatur, Außenhelligkeit, Windrichtung, Niederschlagsmenge heute und Luftfeuchtigkeit.
- Optionale Entitäten werden in der zentralen Backend-Zuverlässigkeitsbewertung anhand von Werteplausibilität und Aktualität berücksichtigt; fehlende oder ungeeignete Werte werden ausgelassen.
- Änderungen an den optionalen Entitäten lösen eine unmittelbare Neuberechnung der betroffenen Prognosesensoren aus.
- Konfiguration und Übersetzungen Deutsch/Englisch aktualisiert.
- Regressionstests für optionale, fehlende, ungültige und veraltete Umgebungswerte ergänzt.

## 0.0.2-beta-r149 – 2026-11-26

- Prognosesensoren: Laufzeitfehler `NameError: period_end_date is not defined` behoben. Die Zuverlässigkeits-Kontextprüfung verwendet jetzt die im Berechnungsablauf tatsächlich definierte Periodenendvariable `end_date`. Zuvor brach jede Prognoseaktualisierung nach erfolgreicher Forecast-Berechnung vor der Übergabe der Zuverlässigkeitsattribute ab.
- Qualitätssicherung: Regressionstest ergänzt, der die fehlerhafte Variablenreferenz verhindert.
- Qualitätssicherung: realer Forecast-Berechnungsaufruf und anschließende Ableitung der Modulgewichte sowie Zuverlässigkeitsaggregation ohne Messhistorie werden gemeinsam geprüft.
- Veraltete Revisionserwartungen in Regressionstests auf R149 aktualisiert.

## 0.0.2-beta-r148 – 2026-11-26

- Sensorinitialisierung: fehlenden Import `Store` aus `homeassistant.helpers.storage` ergänzt. Dadurch kann `async_added_to_hass` den persistenten Lernspeicher für Prognosesensoren anlegen und laden, statt mit `NameError` abzubrechen.
- Dashboard: Beschriftung „Anteiliger angefallener Grundpreis“ in „Anteiliger Grundpreis“ geändert; Berechnung und vollständige interne Preisgenauigkeit bleiben unverändert.
- Regressionstest ergänzt, der den `Store`-Import auf Modulebene und die Verwendung im Sensor-Lifecycle absichert.

## 0.0.2-beta-r147 – 2026-11-26

- Zuverlässigkeit: gemeinsame, getestete Ableitung der Modulgewichte aus den tatsächlichen Euro-Ergebnissen der Prognose. Modul A wird nach dem prognostizierten Energiewert gewichtet; Modul B nach dem prognostizierten finanziellen Gesamteinfluss einschließlich gebuchter und geplanter Kontobewegungen. Damit fällt Modul B nicht mehr allein deshalb aus der Aggregation, weil im Zeitraum noch keine Sonderbuchung oder Abschlagsbuchung existiert. Bei tatsächlich null Euro Einfluss werden weiterhin keine künstlichen Gewichte erzeugt.
- Sensor und Zuverlässigkeitsmodul verwenden dieselbe zentrale Gewichtungsfunktion. Verbrauch und Einspeisung bleiben durch getrennte Forecast-Kontexte isoliert.
- Regressionstests ergänzen reale Euro-Komponenten, Modulverfügbarkeit ohne Messhistorie und den Ausschluss künstlicher Gewichte bei null finanziellem Einfluss.

# Changelog

## 0.0.2-beta-r146 – 2026-11-26

- Abschlagsdialog: Vorgemerkter Hinweis zeigt nur noch die nächste tatsächliche Betragsänderung. Monatsweise Fortführung desselben Betrags erzeugt keinen wiederholten Hinweis; nach Wirksamwerden verschwindet der Hinweis automatisch, solange keine weitere abweichende Änderung folgt.
- Zuverlässigkeit: Bewertungsmodule erhalten die tatsächlich prognostizierten monetären Einflussgrößen einschließlich angefallener Grundpreise. Damit können verfügbare aktuelle Mess- und Finanzdaten auch ohne historische Vergleichsdaten eine nachvollziehbare Bewertung liefern. Historische Vergleiche bleiben optional und werden erst ab 24 gültigen Stundenvergleichen berücksichtigt.
- Zuverlässigkeitsstatus: Während der Initialisierung wird bei fehlendem Ergebnis innerhalb des 15-Minuten-Fensters „Zuverlässigkeit: wird ermittelt“ mit animiertem Indikator angezeigt; ein vorhandener Prozentwert wird unmittelbar verwendet. Es werden weiterhin keine Ersatz- oder Mindestwerte erzeugt.
- Dashboard-Beschriftung „Ø Aktuell im Monat“ in „Ø im Monat“ geändert.
- Release-Metadaten und Regressionstests auf R146 aktualisiert.

## 0.0.2 Beta – R145

- Monthly-advance selector now offers the next seven calendar months even when they cross into a subsequent billing period. Saving calculates the end of the billing period containing the selected effective month and applies the amount only through that period boundary.
- Reliability initialization now exposes a bounded pending state for the first 15 minutes when no evidence-based score is yet available, allowing the frontend to show the agreed animated “Zuverlässigkeit: wird ermittelt” indicator. A valid percentage remains immediately visible when available; no synthetic score is generated.
- Updated regression tests and release documentation.

## 0.0.2 Beta – R144
- Monatsabschlagsdialog: aktueller Monat bleibt gesperrt; auswählbar sind höchstens die nächsten sieben Monate und nur innerhalb des Abrechnungszeitraums.
- Serverseitige Validierung verhindert auch bei manipulierten oder veralteten Formulareingaben eine Änderung im aktuellen Monat oder außerhalb der angebotenen Monate.
- Dialoghinweise werden mit echten Zeilenumbrüchen dargestellt; aktuelle und vorgemerkte Abschläge bleiben getrennt und lesbar.
- Gesamtbeträge bei „Gesamt geleistete Zahlungen“ und „Gesamt erhaltene Zahlungen“ werden durch eine gemeinsame CSS-Klasse ausdrücklich fett dargestellt.
- Der native Home-Assistant-Optionsflow stellt den Absende-Button und das Schließen über das X bereit; frei benannte zusätzliche Aktionsbuttons „Abbrechen“ und „Fertigstellen“ sind in diesem nativen Formtyp nicht unterstützt. Das X verwirft ungespeicherte Eingaben, der Absende-Button schließt den Speichervorgang ab.

### Validierung
- 491 automatisierte Tests bestanden; Python-/JavaScript-Syntax, JSON, Übersetzungsparität und Archivprüfung bestanden. Home-Assistant-Laufzeittest ausstehend.


## 0.0.2 Beta – R143
- Entfernte doppelte Abschlagszeilen oberhalb der Bereiche „Bereits gezahlt“ und „Bereits erhalten“.
- Korrektur- und Sonderzahlungszeilen erscheinen vor der Gesamtsumme; der Gesamtbetrag wird rechts immer fett dargestellt.
- Die Kontostandsberechnung berücksichtigt die bis zum aktuellen Monat fälligen vertraglichen Monatsabschläge einschließlich monatlicher Betragsänderungen.
- Die separat ausgewiesenen, tatsächlich manuell gebuchten Abschläge bleiben als Nachweisinformation erhalten; sie werden nicht zusätzlich zu den automatischen Monatsabschlägen doppelt gezählt.
- Verbrauchs-Beispiel regression-getestet: 800,00 € Abschläge − 66,00 € Korrektur gegenüber 606,38 € Kosten ergeben 127,62 € Guthaben.
- Tests für Monatsgruppierung, Einzelmonatsformat, doppelte Anzeige, Reihenfolge, Fettdruck und Kontostand ergänzt; überholte Revisionserwartungen aktualisiert.

### Validierung
- 487 automatisierte Tests bestanden. Python-Kompilierung, JavaScript-Syntax, JSON-Validität, Übersetzungsparität und ZIP-Integrität geprüft. Home-Assistant-Laufzeittest bleibt ausstehend.

## 0.0.2 Beta – R142
- Zuverlässigkeit: künstlicher Startwert (einschließlich fester Basis 28 %) und zugehörige persistierte Initialisierung vollständig entfernt. Die Anzeige wird unmittelbar aus verwertbaren aktuellen Daten und abgeschlossenen Prognosevergleichen berechnet.
- Zuverlässigkeitsmodule A/B: keine Ersatzgewichte mehr. Module ohne nachweisbaren finanziellen Einfluss werden ausgelassen; verfügbare Modulgewichte stammen aus den jeweiligen Euro-Auswirkungen der Prognose.
- Modul A verwendet die Aktualität des tatsächlichen Zähler-Messwerts als Live-Evidenz; Zeit, Jahreszeit und Sonnenstand bleiben Prognoseeingänge, werden aber nicht pauschal als Zuverlässigkeitsbeweis mit 100 % bewertet.
- Modul B berücksichtigt nur vorhandene und valide Tarif-, Abrechnungszeitraum- und Steuergrundlagen. Fehlende optionale Buchungen oder Abschlagsplanungen erzeugen keinen Bonus und keine Zahlung.
- Historische Prognoseabweichungen fließen erst ab 24 gültigen Stundenvergleichen ein. Fehlt eine Bewertungsgrundlage vollständig, wird kein Prozentwert erfunden; die Karte zeigt dann „keine Bewertungsgrundlage“ statt eines endlosen Ladeindikators.
- Tarife werden in der Karte mit genau zwei Nachkommastellen dargestellt; interne Dezimalwerte und Berechnungen bleiben ungerundet.
- Zahlungsanzeige: doppelte Gesamtzahlungszeilen entfernt; Einspeisung verwendet „Gesamt erhaltene Zahlungen“.
- Veraltete Regressionserwartungen an künstliche Startwerte und sechsstellige Tarifdarstellung entfernt/angepasst; neue Tests für fehlende Modulgewichte und nicht verfügbare Bewertungsgrundlagen ergänzt.

### Validierung
- 483 automatisierte Tests bestanden. Python-/JavaScript-Syntax, JSON-Validität, Übersetzungsparität und ZIP-Integrität geprüft. Home-Assistant-Laufzeittest bleibt ausstehend.

## 0.0.2 Beta – R141
- Zahlungsübersicht: Abschnitt „Vorgemerkte Abschläge“ entfernt.
- Jeder bereits begonnene/abgelaufene Monat des aktuellen Abrechnungszeitraums wird gemäß Projektvorgabe als gezahlter Monatsabschlag berücksichtigt; zukünftige Monate bleiben ausgeschlossen.
- Abschläge werden nach zusammenhängenden Monaten mit identischem Betrag gruppiert. Einzelmonate erscheinen als „April (250,00 €)“, mehrere Monate als „Mai – September (5 × 200,00 €)“.
- Monatsgruppen und Abschlagssummen werden backendseitig aus der effektiven Monatshistorie geliefert; explizite Buchungen erzeugen keine Doppelzählung und unterbrechen keine identische Betragsgruppe.
- Gesamt geleistete Zahlungen wird unabhängig davon angezeigt, ob Korrekturen vorhanden sind; Offener Betrag/Guthaben bleibt darunter bestehen.
- Historische Prognoseabweichungen werden erst ab 24 gültigen Stundenvergleichen berücksichtigt.
- Regressionstests an die neue Abschlags- und Zuverlässigkeitslogik angepasst und erweitert.

## 0.0.2 Beta – R140
- Monatsabschläge: Auswahl zukünftiger Wirksamkeitsmonate mit ausgeschriebenem Monatsnamen und Jahreszahl (z. B. „Dezember 2026“).
- Abschlagsdialog: aktueller Betrag und bereits vorgemerkte zukünftige Änderung werden getrennt angezeigt; erfolgreiche Speicherung wird bestätigt.
- Abschlagshistorie: monatliche Beträge werden backendseitig innerhalb des aktiven Abrechnungszeitraums nach Betrag gruppiert; ein neuer Abrechnungszeitraum beginnt mit einer neuen Gruppierung.
- Zahlungsübersicht: fällige/vorgemerkte Abschläge werden separat von nachgewiesenen Zahlungen dargestellt. Automatische Sollbeträge gelten nicht als Zahlungseingang.
- Regressionstests für Jahreswechsel, Wirksamkeitswechsel, Abrechnungsperiodenende und explizite Zahlungsbuchungen ergänzt.

## [0.0.2-beta-r139] - 2026-11-26

### Geändert
- Zuverlässigkeitsberechnung in einen erweiterbaren Backend-Modulaggregator überführt. Module A (Prognosequalität) und B (finanzielle Prognosequalität) liefern getrennte Beiträge; nach außen bleibt eine einzelne Prozentanzeige.
- Bewertungsmodule werden über eine offene Registrierung eingebunden; es gibt keine feste Begrenzung auf A/B/C/D. Weitere Module können ohne Änderung des Aggregators ergänzt werden.
- Fehlende Messhistorie wird nicht als negativer Faktor gewertet. Historische Prognosequalität fließt erst ein, wenn mindestens fünf abgeschlossene Stundenvergleiche vorliegen.
- Künstliche Zuverlässigkeitsuntergrenzen und zufällige Startwerte entfernt. Ergebnisse unter 10 % sind zulässig; identische Eingaben liefern identische Ergebnisse.
- Regressionstests für Gewichtung, fehlende Historie, offene Modulerweiterung, fehlende Daten und Werte unter 10 % ergänzt; bestehende Tests angepasst.

### Validierung
- 479 automatisierte Tests bestanden; Python-Kompilierung, JavaScript-Syntax, JSON-Validierung und DE/EN-Schlüsselparität erfolgreich. Home-Assistant-Laufzeittest bleibt ausstehend; Details in `docs/TEST_REPORT_R139.md`.

## [0.0.2-beta-r137] - 2026-11-26

### Geändert
- Aktuelle Watt-Anzeige in den Zählerkarten farblich an das Verhältnis von Einspeisung zu Verbrauch gekoppelt: grün bei höherer Einspeisung, rot bei niedrigerer Einspeisung und grau bei gleichen Werten.
- Ohne positive aktuelle Einspeisung bleibt die bisherige graue Anzeige erhalten.
- Ausschließlich der Text „123 Watt“ wird eingefärbt; es werden keine Icons oder zusätzlichen Texte ergänzt. Messwerte und Berechnungen bleiben unverändert.
- Regressionstests für alle Farbzustände und den unveränderten Fall ohne Einspeisung ergänzt.

### Validierung
- 474 automatisierte Tests bestanden; Python-Kompilierung, JavaScript-Syntax, JSON-Validierung und DE/EN-Übersetzungsstruktur geprüft. Home-Assistant-Laufzeitdarstellung muss weiterhin in der Installation geprüft werden.

## [0.0.2-beta-r136] - 2026-11-26

### Änderungsübersicht
- Neuer Menüpunkt „Monatsabschlag ändern“ zwischen „Buchungen verwalten“ und „Monatsabschläge bearbeiten“ ergänzt.
- Eigenständigen Ablauf zum Auswählen von Stromzähler und Abrechnungsbereich sowie zum Festlegen eines zukünftigen Wirksamkeitsmonats und neuen Betrags ergänzt.
- Neue Abschlagshöhe wird ab dem gewählten Monat bis zum Ende des laufenden Abrechnungszeitraums gespeichert; frühere Monate bleiben unberührt.
- Anzeige des aktuell gültigen Abschlags einschließlich Gültigkeitsdatum bei bereits erfolgter Änderung ergänzt.
- Deutsche und englische Übersetzungen sowie Regressionstests erweitert.

### Validierung
- 470 automatisierte Tests bestanden.
- Python-Kompilierung und JSON-Validierung erfolgreich.
- JavaScript-Syntaxprüfung erfolgreich.
- Ein vollständiger Home-Assistant-Laufzeit- und Browserdialogtest ist nicht Bestandteil der automatisierten Prüfung.

## [0.0.2-beta-r134] - 2026-11-26

- Fixed the feed-in monthly-advance editor so its displayed defaults and the legacy repair migration use the same contract-value resolution.
- Restored the legacy `monthly_advance` fallback only for feed-in-only contracts; consumption advances are never reused as feed-in payouts for combined contracts.
- Added regression tests for canonical values, legacy feed-in-only values, direction separation, and invalid/negative legacy data.
- Slowed the initial reliability spinner to one rotation every three seconds.
- Clarified the unavailable monthly-advance text with the agreed wording “derzeit noch nicht”.

## [0.0.2-beta-r133] - 2026-11-26

### Fixed
- Kept the reliability row visible on enabled forecast cards even when the forecast sensors do not yet expose the reliability attributes. The pending state now includes the rotating indicator.
- Kept the monthly-advance section visible whenever the corresponding forecast is enabled. If no valid numeric recommendation is available, the card displays a localized explanation instead of silently omitting the section.
- Added focused regression tests for missing reliability attributes and unavailable monthly-advance sensor values.

### Validation boundary
- Automated tests and static checks are recorded in `docs/TEST_REPORT_R133.md`.
- A live Home Assistant startup and browser rendering test still require validation in the user's installation.

## [0.0.2-beta-r132] - 2026-11-26

### Changed
- Replaced the randomized six-hour reliability startup with a deterministic, meter- and direction-specific assessment. The card may show an initial pending state for at most 15 minutes; a five-minute refresh ensures the display transitions within that window.
- After the initial window, reliability is always numeric: completed hourly forecast comparisons are used when at least five are available; otherwise a bounded score is calculated from available historical data quality, coverage, history length, and sample count. This fallback is explicitly labelled internally as data-foundation quality, not measured forecast accuracy.
- Added a rotating loading indicator beside the localized “Wird ermittelt” / “being determined” text, respecting reduced-motion preferences.
- Feed-in power is displayed as an absolute value in the card only; source states, database values, billing, and forecasts are unchanged.
- Corrected the feed-in payment total label to “Gesamt erhaltene Zahlungen:” (English: “Total payments received:”). Consumption retains “Gesamt geleistete Zahlungen:”.
- Kept the forecast end-date heading on one line where the available card width permits, using responsive text sizing.

### Validation boundary
- Automated checks are run for this revision and recorded in `docs/TEST_REPORT_R132.md`.
- A live Home Assistant startup, Recorder integration test, and browser layout test still require validation in the user's installation.

## [0.0.2-beta-r131] - 2026-11-26

### Fixed
- Corrected the remaining feed-in monthly-advance editor defect: R128/R129 could persist the contract-default payout as an explicit zero monthly override, and the R130 reader then treated that legacy row as an intentional manual zero.
- Added a one-time, per-meter/per-contract SQLite data migration. When the latest active feed-in monthly override is zero, it is replaced with the selected contract's gross monthly payout amount. The former row is marked superseded and retained in the audit history; the replacement records the migration reason and superseded row ID.
- The migration marker is persisted even when no legacy zero is found. Subsequent openings therefore cannot overwrite a future, intentionally entered zero amount.
- The editor derives the migration default from the canonical net `feed_in_monthly_advance` contract value and converts it to the gross payout amount using the contract VAT rate. A legacy feed-in-only contract falls back to its old `monthly_advance` field.
- The migration is scoped to the selected meter and contract and runs before the monthly form is displayed. Consumption advances and unrelated meters/contracts are untouched.
- Advanced the release and frontend cache-busting identifiers to `0.0.2-beta-r131`.

### Tests
- Added regression tests for legacy zero repair, audit preservation, gross amount restoration, migration idempotence, preservation of future intentional zero overrides, meter/contract isolation, and editor integration.

### Validation boundary
- Automated tests and static checks do not replace a live Home Assistant startup and verification against the user's actual database. This limitation is stated in the release test report.

## [0.0.2-beta-r130] - 2026-11-26

### Fixed
- Fixed the root cause of missing dashboard cards: the static HTTP route was registered from both `async_setup` and `async_setup_entry`, and the duplicate-registration exception caused the second call to return before registering the Lovelace resource.
- Made static-route registration idempotent and separated it from Lovelace resource registration. An already-registered route is now treated as healthy rather than as a fatal error.
- Added a single delayed retry when Lovelace or its storage resource collection is not ready during integration setup. The retry is cancelled after success and repeated setup calls cannot create parallel retry timers.
- Existing Lovelace resources are updated in place with the current versioned JS URL and `module` resource type; registration does not create duplicates.
- Preserved YAML resource mode as a manually managed configuration.
- Advanced the frontend cache-busting version to `0.0.2-beta-r130`.

### Tests
- Added behavior-level regression tests for early setup, subsequent setup, delayed retry, resource version update without duplication, YAML mode, and presence of both custom card definitions.
- Full suite and package validation results are recorded in `docs/TEST_REPORT_R130.md`.

### Validation boundary
- Automated tests and static checks do not replace a live Home Assistant startup and browser test. The final report explicitly records this limitation.

## [0.0.2-beta-r129] - 2026-11-25

### Fixed and improved
- Exposed the exact gross feed-in tariff precision in the card (up to six decimals) so the displayed tariff explains the cent-exact remuneration calculation; for example, 25.37 ct/kWh net at 19% VAT is 30.1903 ct/kWh gross (synthetic example) and correctly produces 1,840.70 € for 5,382.059 kWh.
- Aligned forecast energy costs with the same projected kWh used by the historical, seasonal, solar, sunrise/sunset, and per-meter compass-direction model. The previous code calculated this energy projection but then used a separate linear cost extrapolation, silently discarding those model inputs from the expected account balance.
- Extended forecasts to the exact current instant and through the full final billing day, including the remaining fraction of today without double-counting measured energy. Explicit billing-period end dates are now used consistently.
- Aligned forecast base-price accrual with the live balance using continuous local-time proration with leap-year-aware annual denominators, and froze the charge at the exclusive billing-period boundary.
- Included additional payments, credits, and signed corrections in forecast account balances. Corrections are no longer incorrectly treated as recurring extra charges. One-off extra charges are included once and are not extrapolated as recurring daily costs.
- Corrected future feed-in advance scheduling to include VAT and use the actual configured amount for each future month.
- Fixed the feed-in monthly-advance editor: it now reads the canonical `feed_in_monthly_advance` value from the selected contract, converts the stored net value back to the gross payout amount using the configured VAT, and uses this as the default for months without an explicit monthly override. This now matches the consumption editor.
- Kept explicit per-month overrides (including a deliberately entered `0.00 €`) authoritative. New manual values are marked as such; legacy zero records created by the R128 defaulting bug fall back to the configured contract amount until explicitly edited. Superseded monthly records are ignored.
- Limited the randomized reliability startup value to six hours. Thereafter reliability uses measured hourly comparisons (from five completed hours) or qualifying historical evidence; if neither exists, the card displays that reliability is still being determined.
- Made an explicitly empty feed-in orientation selection use the neutral four-direction historical solar model instead of silently defaulting to south.

### Tests
- Added fixed regression cases for exact feed-in tariff arithmetic, exact current-time horizon, final billing-day inclusion, partial-day seasonal projection, account corrections/payments/credits, one-off charges, six-hour reliability expiry, neutral orientation, and direction-sensitive monetary forecasts.
- Updated earlier tests whose expected values assumed whole-month base-price accrual, two-decimal tariff display, or one-off charges being extrapolated.
- Full automated regression suite: **440 passed**.

### Validation and limitation
- Python compilation and JavaScript syntax checks pass; all automated tests pass.
- Full Home Assistant runtime/Recorder/browser verification has not been performed in this environment. The changes remain in the working review copy and have not been packaged into a ZIP.

## [0.0.2-beta-r128] - 2026-11-25

### Changed
- Moved feed-in compass direction assignment into the individual meter editor; removed the former global forecast-direction selection and replaced the mandatory single-direction step with an optional per-meter multi-select step.
- Each feed-in meter now supports any combination of north, east, south, and west, or an explicitly empty selection. New feed-in meters default to south.
- Migrated legacy single-direction and multi-direction values into the new per-meter list without discarding existing valid selections.
- Kept feed-in forecasting available when no direction is selected; the initial solar prior then uses a neutral four-direction average instead of silently assuming south.
- Replaced recommendation/action wording with the neutral label “Voraussichtlicher monatlicher Abschlag” and neutral explanatory text. Added a thin divider and spacing before the unavailable-reason text.
- Restored the thin divider below the current meter reading and aligned the billing-period progress text to the current-power line typography.

### Tests
- Added R128 tests for south as the new-meter default, empty and multi-direction persistence semantics, legacy-value normalization, neutral no-direction solar prior, multi-direction combination, and forecast availability without a direction.
- Extended forecast-card regression tests for neutral wording and the divider before explanatory text.

### Validation and limitation
- Python compilation, JavaScript syntax, JSON parsing, translation parity, automated tests, and ZIP integrity are checked for this package.
- The native Home Assistant config-flow selector supports multi-selection but does not expose a supported two-column layout option; the two-column checkbox presentation remains an open UI limitation.
- A live Home Assistant startup and browser-rendering test is not available in the build environment.

## [0.0.2-beta-r127] - 2026-11-25

### Changed
- Moved forecast reliability directly below the forecast heading; the forecast section therefore starts higher and follows the approved order: season, heading, reliability, expected billing balance, then recommendation or explanation.
- Added German and English explanations when no monthly advance recommendation is shown: final payment period, no remaining payment gap, insufficient measured reliability, or a generic unavailable basis.
- Exposed the insufficient-reliability reason from the forecast sensor so the card does not silently omit the recommendation area.
- Corrected the diagnostic flag for final-payment-period protection so it reflects the actual `months_remaining < 2` rule.

### Tests
- Added R127 regression tests for exact forecast-card ordering, localized reason-specific recommendation explanations, sensor reason propagation, and the final-period diagnostic.
- Updated the existing final-period protection test to expect the active protection flag.

### Validation and limitation
- Python compilation, JavaScript syntax, JSON parsing, translation parity, automated tests, and ZIP integrity are checked for this package.
- The two-column compass-direction checkbox layout remains outstanding; the native config-flow selector has no supported column-layout option.
- A live Home Assistant startup, Recorder-load, and browser-rendering test is not available in the build environment.

## [0.0.2-beta-r126] - 2026-11-25

### Changed
- Moved forecast reliability directly below the season label and immediately above the forecast heading, matching the latest approved card order.
- Increased the current consumption/feed-in line typography slightly and widened the label/value gap while retaining a right-aligned Watt value.
- Added the missing thin divider below the combined billing-period progress/current-power row and above the work-price/feed-in tariff row.
- Retained the no-divider treatment below the tariff row because the thicker finance-section divider follows it.

### Tests
- Updated forecast-card ordering and current-power typography regression assertions.
- Added a dedicated R126 regression test for the period-meta divider, current-power layout, tariff divider suppression, and forecast ordering.

### Validation and limitation
- Python compilation, JavaScript syntax, JSON parsing, German/English translation parity, the complete automated test suite, and ZIP integrity are checked for this package.
- The two-column compass-direction checkbox layout remains outstanding; the native Home Assistant config-flow selector does not provide a supported column-layout option.
- A live Home Assistant startup, Recorder-load, and browser-rendering test is not available in the build environment. Final visual verification remains necessary in the target installation.

# Changelog

## 0.0.2 Beta – R145

- Monthly-advance selector now offers the next seven calendar months even when they cross into a subsequent billing period. Saving calculates the end of the billing period containing the selected effective month and applies the amount only through that period boundary.
- Reliability initialization now exposes a bounded pending state for the first 15 minutes when no evidence-based score is yet available, allowing the frontend to show the agreed animated “Zuverlässigkeit: wird ermittelt” indicator. A valid percentage remains immediately visible when available; no synthetic score is generated.
- Updated regression tests and release documentation.

## [0.0.2-beta-r125] - 2026-11-25

### Fixed and improved
- Addressed Home Assistant slow entity-update warnings for the annual-balance and monthly-advance forecast sensors.
- Replaced synchronous forecast calculation in the `native_value` property with an O(1) cached-value read.
- Moved the CPU-intensive forecast projection to Home Assistant's executor using an immutable input snapshot.
- Serialized overlapping refreshes and refreshed the cached value after source-meter changes, hourly learning updates, history refreshes, and hourly season/solar refreshes.
- Kept forecast attributes and the cached state value updated together; unavailable source entities and invalid billing bases now explicitly clear the cached state and expose a diagnostic status.
- Preserved the R124 forecast model, recommendation rules, card layout, data structures, and entity unique IDs.
- Updated README, architecture notes, requirements, and the R125 test report.

### Tests
- Added regression tests proving `native_value` only returns the cached value.
- Added checks that forecast calculation is delegated to the executor and that source/season callbacks schedule an asynchronous refresh.
- Added checks for serialized refreshes and initial cache state.
- Full regression suite: **413 passed**.

### Validation and limitation
- Python compilation, JavaScript syntax, JSON parsing, translation parity, and ZIP integrity passed.
- A live Home Assistant startup/Recorder timing test was not available in the build environment. The original warning should therefore be rechecked after installing R125; the slow synchronous calculation path that caused it has been removed from entity state updates.

This file records all relevant changes included in released VerbrauchsMonitor versions.

The public change history starts with the first released version.

## [0.0.2-beta-r124] - 2026-11-25

### Fixed and improved
- Extended the local solar model to use solar elevation, azimuth, daylight duration, and calculated local sunrise/sunset for both consumption and feed-in forecasts.
- Added a bounded astronomical daylight-demand adjustment to the consumption profile; low-sun/short-day conditions can influence the projected future demand without replacing measured household history.
- Applied a bounded solar correction to history-based future projections for both directions; selected feed-in compass directions now also refine the historical seasonal projection, not only the first-install profile.
- Kept historical monthly meter rates as the dominant forecast evidence and applied solar geometry only to the future portion of the billing period.
- Suppressed monthly advance recommendations when fewer than two future payment dates remain or when no positive payment gap remains after booked and scheduled payments.
- Removed the artificial 70% recommendation floor that could create an economically unjustified amount despite an existing credit or scheduled payments.
- Moved current consumption/feed-in power to the right side of the compact elapsed-period subline, with the same small typography and a tighter label/value gap; removed the thin divider below that line.
- Moved the season label above the forecast heading, retained the expected balance and reliability below the heading, and removed the redundant divider below the expected balance.
- Updated the card, integration constants, README, architecture notes, requirements register, and test report to Beta R124.

### Tests
- Added fixed reference tests for winter/summer solar demand profiles, sunrise/sunset in the configured timezone, directional feed-in effects, history-based solar adjustments for both directions, final-payment-month recommendation suppression, and scheduled-payment deduction.
- Updated previous recommendation tests to assert that one remaining payment date never produces a new monthly recommendation and that scheduled future payments are deducted before dividing the remaining gap.
- Retained fixed numeric reference cases for meter readings, tariffs, VAT, base prices, payment allocation, and cent-exact balances.

### Validation and limitation
- Python compilation, JavaScript syntax, JSON parsing, German/English translation parity, unit/regression tests, and ZIP integrity are checked for this package.
- The requested two-column compass-direction checkbox layout remains outstanding. The native Home Assistant config-flow selector supports multiple selection but exposes no supported column-layout parameter; a dedicated custom config-flow frontend is still required.
- A live Home Assistant startup/Recorder/browser test is not available in the build environment. Sunrise/sunset values, Recorder learning, entity availability, registry migration, and visual rendering still require validation in the target HA instance.

## [0.0.2-beta-r123] - 2026-11-25

### Fixed
- Added the missing hourly-learning refresh callback and shared-store reload method to the forecast sensor class itself. This prevents monthly recommendation entities from failing initialization because a callback existed only on the balance sensor class.
- Forecast sensor startup now resolves the Home Assistant instance from the entity or owning entity platform before registering event/time listeners and before entity-registry migration.
- The forecast card now orders its content as requested: forecast heading, expected billing balance, reliability, season, and monthly advance recommendation.
- Moved the current consumption/feed-in power line below the billing-period amount and its progress subline. It now uses the same compact 9px secondary-text treatment as the progress line, with a reduced label/value gap.
- Removed the redundant thin divider below the tariff row where the thicker finance-section divider follows.

### Tests
- Added AST-based regression tests proving the monthly forecast entity owns the required hourly-learning callbacks and that startup does not pass an unresolved `None` Home Assistant reference to the state-change helper.
- Added layout regression tests for forecast ordering, current-power row placement and typography, and removal of the redundant tariff divider.
- Retained fixed-value reference tests for known meter readings, tariffs, VAT, base prices, payments, and money rounding.

### Validation and limitation
- Python compilation, JavaScript syntax, JSON parsing, translation checks, unit/regression tests, and ZIP integrity are run for this package.
- The two-column compass-direction checkbox layout remains outstanding: the Home Assistant native config-flow list selector has no supported column-layout setting. Multiple selection and translated labels remain intact; a custom config-flow frontend is required to implement the two-column visual layout correctly.
- A live Home Assistant runtime/browser test is not available in the build environment. Entity lifecycle, Recorder callbacks, and visual rendering still require validation in the target HA instance.

## [0.0.2-beta-r122] - 2026-11-25

### Fixed
- Forecast reliability initialization is now shared by the annual-balance and monthly-advance sensors for each logical meter and direction. A stable per-meter/direction seed prevents concurrent entity setup from generating conflicting initial values.
- The forecast card now displays an available initial reliability value even when it is below the former 37.6% display threshold, and clearly labels it as provisional.
- A provisional monthly advance recommendation is now displayed alongside the initial model value; it is explicitly labelled provisional until hourly measured reliability becomes available.
- The monthly-advance forecast entity reloads the shared hourly learning store so measured reliability and recommendation availability stay synchronized with the annual forecast entity.
- Monetary balance and forecast entities now suggest exactly two display decimals.
- Existing entity registry IDs are migrated to the canonical `sensor.verbrauchsmonitor_<meter>_<direction>_<role>` object ID where the target is not occupied by another entity. The migration retains the existing unique ID and refuses collisions.
- Database information now reads contract and meter counts from ConfigEntry options and reports the number of configured meter-reading source entities.

### Tests
- Added regression tests for initial reliability visibility, provisional recommendation rendering, shared hourly-learning refresh, two-decimal monetary precision, safe entity-ID migration, and exact configured counts (2 contracts, 2 meters, 3 reading entities).
- Retained the fixed-value billing reference tests for deterministic readings, tariffs, VAT, base price, and payments.

### Validation
- Python compilation, JavaScript syntax, JSON parsing, translation structure parity, unit/regression tests, and ZIP integrity are checked for this release. A live Home Assistant runtime/browser test cannot be performed in the build environment.

## [0.0.2-beta-r120] - 2026-11-25

### Fixed
- Removed the stale hourly reliability timer registration that referenced a deleted callback and prevented all four forecast entities from being added to Home Assistant.
- Defined consumption and feed-in power entities in the billing-card render scope, preventing JavaScript `ReferenceError` exceptions that broke card rendering.

### Tests
- Added regression checks ensuring forecast setup never registers missing callbacks.
- Added regression checks ensuring billing-card power variables are declared in the same render scope before use.

## [0.0.2-beta-r119] - 2026-11-25

### Added
- Deterministic reference-case regression test with fixed meter readings, tariff, VAT, base price, and payment values.
- Exact-timestamp annual base-price accrual helper and regression tests.
- Direct database-administration navigation separated from individual reset scopes.

### Changed
- About dialog now receives version, release stage, and revision from centralized release constants.
- Monthly elapsed-period display now uses the current timestamp, two decimal places for fractional values, and localized decimal formatting.
- Current consumption/feed-in power is displayed directly below the corresponding meter reading when configured.
- Compass-direction fields no longer expose UUID-based field names; legacy direction values are retained as migration fallbacks.

### Fixed
- Removed the database checkbox from the individual reset form; database administration is a direct navigation destination.
- Accrued base price is calculated continuously from billing-period start to the current timestamp rather than rounding up to whole months.

### Validation
- Automated tests and static checks are run for this package. A live Home Assistant runtime test is not available in this build environment.

## [0.0.2-beta-r121] - 2026-11-25

### Fixed
- Fixed a billing-card JavaScript scope error: the billing card now uses its locally defined `valid()` helper when deciding whether to render the optional current-power row. This prevents `ReferenceError: hasValue is not defined` and restores the affected billing cards.

### Tests
- Added regression coverage for the billing-card helper scope and for hiding the optional power row when its entity is missing or unavailable.

### Validation
- Python unit tests, Python compilation, JavaScript syntax, JSON validation, and archive integrity are checked for this release. A live Home Assistant browser/runtime test remains necessary.

## [0.0.2-beta-r135] - 2026-11-26

### Changed
- Billing cards show the total received/paid payment row only when at least one correction exists; the row remains after the correction line and before the final balance.
- Forecast reliability is no longer held back by an artificial 15-minute delay. A deterministic evidence-based value is shown as soon as the available inputs permit calculation; 15 minutes remains the maximum initial wait, not a minimum.
- Updated the unavailable-recommendation message to the approved wording: “Ein voraussichtlicher monatlicher Abschlag wird gerade berechnet.”

### Tests
- Added regression coverage for conditional payment totals, ordering, approved recommendation wording, and immediate/15-minute reliability availability.

## [0.0.2-beta-r152] - 2026-11-26

### Changed
- Monthly advance recommendations are no longer suppressed by an unavailable reliability percentage. The recommendation is shown whenever its own forecast calculation is valid; reliability remains an independent, evidence-based value.
- The reliability percentage is not given an artificial minimum. No extra Home Assistant entities are created.

### Added
- Hourly learning data now has a second persistent Home Assistant Store copy per config entry and direction. On startup or refresh, an empty/missing primary store is restored from the backup when it contains valid learning records.
- Persisted learning state is structurally validated while retaining valid forecast/evaluation rows and unknown metadata, protecting compatible future extensions.

### Tests
- Added regression tests for recommendation visibility independent of reliability, learning-state restoration/validation, stable per-entry/per-direction storage keys, and primary/backup persistence.

### Validation
- Automated tests: 515 passed. Python/JavaScript/JSON and archive checks are performed for the release package. A live Home Assistant runtime test is not available in this build environment.

## [Unreleased]

### Added

- Local SQLite persistence with the primary database at `/config/verbrauchsmonitor.db` and a consistent single backup database at `/config/verbrauchsmonitor-backup.db`.
- One-time, lossless migration of the previous JSON data set during the first SQLite startup.

### Changed

- Work-price and feed-in tariff displays are limited to two decimal places; internal tariff precision and calculations remain unchanged.
- Persistent domain data is stored in SQLite transactions instead of the previous JSON store; JSON remains the import/export format.

### Fixed



## [0.0.2-beta-r160] - 2026-11-26

### Fixed
- Daily energy entities now use device-view-safe names (`Tagesverbrauch (heute)` and `Tages-Einspeisung (heute)`) so Home Assistant does not reduce their displayed names to only `(heute)` by stripping the matching device-name prefix. Known generated legacy registry names are migrated; deliberate custom names remain untouched.
- Daily sensors now fall back to the current real cumulative meter reading as a persisted partial-day baseline when Recorder history and long-term statistics cannot reconstruct midnight. The resulting value starts at 0 at integration initialization and increases with subsequent meter readings; the `partial_day` attribute explicitly discloses that earlier same-day energy could not be recovered.
- The partial-day flag is persisted and restored across Home Assistant restarts. Full-day baselines recovered from Recorder/statistics and new midnight baselines are marked as complete-day baselines.

### Tests
- Added behavioral tests for generated display names, legacy-name detection versus custom names, partial-day baseline initialization, increasing cumulative deltas, restart restoration semantics, and `total_increasing`/midnight behavior.
- Automated test suite: 547 passed.

### Validation limits
- The Home Assistant package/runtime is not installed in the build environment. Actual entity-registry update behavior, Recorder integration, device-page rendering, midnight event handling, and long-term statistics must still be confirmed in the user's Home Assistant instance.


## 0.0.2 Beta.1 – R0173

- Tages- und Wochenperioden prüfen den Wochenwechsel jetzt beide um 00:00:00 Uhr; die bisherige Verzögerung des Wochen-/Periodenwechsels um fünf Sekunden entfällt.
- Der stündliche Prognose-Lerncallback ist als Home-Assistant-Callback gekennzeichnet, damit `hass.async_create_task()` threadsicher aus dem Event-Loop aufgerufen wird.
- Die Prognose-Lernhistorie, ihre getrennten Verbrauchs-/Einspeisungsspeicher und die übrigen Berechnungswege bleiben unverändert.


## 0.0.2 Beta – R0180

- Options-Wizard: Messrichtungswerte robust normalisieren, um Unterschiede zwischen HA-Frontend-Selector-Payloads abzufangen.
- Options-Wizard: Nur-Verbrauch und Nur-Einspeisung überspringen die nicht benötigte Auswahl der Zähleranordnung.
- Options-Wizard: Zähler können beim Anlegen als Zählertausch-Kandidat vorbereitet werden; richtungsbezogene Endstände und manuelle Kennzeichen werden mitgespeichert.
- Options-Wizard: Mehrfachzuordnung derselben HA-Messwert-Entität wird verhindert.
- Verwaltung: Menüpunkt „Einrichtungsassistent“ in „Neuen Zähler hinzufügen“ umbenannt.
- Übersetzungen und Regressionstests für alle drei Messrichtungsvarianten sowie bidirektionale und getrennte Zähler ergänzt.

### R0180 – Qualitätssicherung
- 639 automatisierte Regressionstests bestanden.
- Python-/JavaScript-Syntax, JSON-Dateien und DE/EN-Wizard-Übersetzungen geprüft.
- Ein echter Home-Assistant-Frontend-Laufzeittest war in der Build-Umgebung mangels installierter HA-Core-Laufzeit und Netzwerkzugriff nicht möglich.


## 0.0.2 Beta – R0186

- Behebt den Vertragsformular-Abbruch durch den von Home Assistant abgelehnten `NumberSelector`-Schrittwert `"any"`.
- Arbeitspreis Verbrauch und Einspeisevergütung werden im bestehenden Wizard als native Textfelder erfasst und serverseitig mit Dezimalkomma/-punkt und maximal sechs Nachkommastellen validiert.
- Ungültige Tarifeingaben verhindern das Staging des Vertrags und zeigen einen lokalisierten Formularfehler.
- NumberSelector-Helfer lehnt künftig nicht unterstützte Schrittweiten vor dem Anzeigen des Formulars explizit ab.

## 0.0.2 Beta – R0186

- Behebt den durch den Nutzer-Traceback bestätigten Folgefehler beim Übergang vom Vertragspartner zum Verbrauchs-/Einspeisevertrag. Die Ursache war `NumberSelectorConfig(step="any")`, das die konkrete HA-2026.11.1-/Probatio-Validierung nicht akzeptierte.
- Hochpräzise Netto-Arbeitspreise und Einspeisevergütungen werden im Wizard als native primitive Textfelder erfasst, nicht mehr als NumberSelector. Damit wird für diese Felder keine problematische `step`-Konfiguration an Home Assistant übergeben.
- Servervalidierung akzeptiert Dezimalkomma und Dezimalpunkt, begrenzt auf nichtnegative Werte mit maximal sechs Nachkommastellen. Ungültige Eingaben zeigen `invalid_tariff_input`; der Vertrag wird nicht gestaged.
- Der allgemeine `_num`-Helper weist Schrittweiten unter `0.001` jetzt ausdrücklich zurück, damit solche Selector-Schemata nicht erneut unbemerkt entstehen.
- Deutsche und englische Fehlermeldungen, README, Changelog und zentrale Revisionsanzeige auf R0186 aktualisiert.

### R0186 – Qualitätssicherung
- **667 Regressionstests bestanden**, einschließlich beider Vertragsrichtungen, Vertragspartner-zu-Vertragsformular-Übergang, Dezimalkomma/-punkt, sechs Nachkommastellen, Ablehnung von sieben Nachkommastellen ohne Staging, beide Verträge im selben Wizard, Zählertausch-Vorbereitung und Abschluss bis „Fertigstellen“.
- Python-Kompilierung, JavaScript-Syntax, JSON-Validität, deutsche/englische Übersetzungs-Key-Parität und ZIP-Integrität geprüft.
- Ein vollständiger Home-Assistant-Core-/Frontend-Laufzeittest ist in dieser Build-Umgebung nicht verfügbar. Der gemeldete Fehler wird an seiner Ursache beseitigt, indem das problematische NumberSelector-Feld entfernt wird; die Formular- und OptionsFlow-Logik ist durch Regressionstests abgedeckt.

## R0207 – Beschriftung Stromzählerverwaltung
- Dialogtitel und Aktionsbeschriftungen der Stromzählerverwaltung präzisiert: „Stromzähler“ statt „Zähler“.
- Deutsche und englische Übersetzungen einschließlich Beschreibung und Auswahlfeld synchronisiert.

## Laufende Qualitätssicherung – Template-Integration-Isolation
- R0212-Codeprüfung: Das Manifest deklariert keine Abhängigkeit zur Home-Assistant-Integration `template`; die Integration lädt ausschließlich die eigene `sensor`-Plattform.
- Keine Template-Plattform-Imports, Template-Setup-Hooks oder Schreibzugriffe auf eine `template:`-Konfiguration gefunden.
- Regressionstests sichern diese architektonische Trennung gegen spätere unbeabsichtigte Kopplung ab.
- Keine Laufzeitänderung am VerbrauchsMonitor vorgenommen, da kein ursächlicher Pfad zur Fehlermeldung „Invalid config: template“ erkennbar ist. Ein Home-Assistant-Startlog mit dem konkreten Setup-Fehler bleibt erforderlich, um dessen tatsächliche Ursache zu bestimmen.

### Nicht freigegebener Arbeitsstand – datierte Vertragszuordnung

R0258 unverändert. Richtungsspezifische Zuordnungshistorie mit Grenzablesungen, transaktionsgesicherter Wechsel und erste Abrechnung ehemaliger Verträge, Live-/Automatik-Anbindung. Noch offene Einschränkungen und Testergebnisse: `docs/DATIERTE_ZUORDNUNG_ARBEITSSTAND.md`.

## Unveröffentlichter Arbeitsstand nach R0282 (R0283 vorgesehen)

- Langzeitbetriebsziel 20+ Jahre; Zukunftssicherung vor historischen Erweiterungen.
- Eigenes Originalmesswertarchiv, additive SQLite-Migration 2 → 3 und unveränderliche Sicherungen vor destruktiven Vorgängen.
- Entitätsunabhängige Erfassung, synchronisierte Eingangswarteschlange, idempotenter Wiederanlauf, automatische Erfassungswiederholung sowie dauerhafte Lückenmarker und optionale Nachholung verfügbarer Originalwerte.
- Integrationsweite Wiederholung noch nicht quittierter Eingangsbelege, auch nach Entfernung aller automatischen Register; unveränderte Originalidentität.
- Automatische lesende SQLite-Integritätsprüfung nach Start und täglich, separates dauerhaftes Prüfergebnis, Warnung bei Fehler oder nicht abgeschlossener Prüfung.
- Automatische Abrechnung wartet auf relevante ausstehende Wiederherstellung; erneute Prüfung der lokalen Grenzbelege unter Schreibsperre, keine nachträgliche Änderung abgeschlossener Archive.
- Keine neue Releaseversion; vollständige Abnahme ausstehend.

<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH -->
# Dokumentensuche

Ein kleines Werkzeug, mit dem man eigene Ordner durchsuchen kann: PDF, Word, Excel, E-Mails und Textdateien. Es
läuft auf dem eigenen Rechner und braucht kein Internet. Entstanden ist es für die eigene Ablage mit Normen,
Merkblättern und Projektakten. Wer mag, kann es frei nutzen, ändern und weitergeben.

Das ist ein privates Hobbyprojekt. Es gibt keine Gewähr und keine zugesagte Unterstützung. Fehlerberichte und
Verbesserungen sind trotzdem willkommen.

Die Dokumentensuche ist ein Baukasten. Der Kern sucht in Ordnern. Alles Weitere lässt sich einzeln dazunehmen
oder abschalten, zum Beispiel Normenerkennung, Texterkennung für Scans, ein MCP-Server für KI-Assistenten oder eine
eigene KI. Was abgeschaltet ist, wird nicht geladen. Nichts lädt sich von selbst aus dem Internet nach.

## Schnellstart für Einsteiger

Voraussetzung ist Python 3.12 (Windows: von python.org, beim Installieren „Add to PATH“ anhaken).

1. Diesen Ordner entpacken und darin die Installation starten.
   - Windows (PowerShell): `powershell -ExecutionPolicy Bypass -File install.ps1`
   - Linux und macOS: `./install.sh`

   Ohne Internet geht es mit der Wheelhouse-Datei aus dem Release, die als Pfad angehängt wird, zum Beispiel
   `./install.sh dokumentensuche-0.1.0-wheelhouse-linux.zip`. Für den MCP-Server oder die Nachsortierung die Datei
   mit `-mcp` bzw. `-reranker` nehmen und `--mcp` bzw. `--reranker` anhängen. Für beides die Wheels beider Dateien
   in einen gemeinsamen Ordner legen und den Ordner angeben.
2. Die Datei `dokumentensuche.toml` im Ordner `.dokumentensuche` des Benutzerverzeichnisses öffnen und unter
   `pfade` den Ordner eintragen, der durchsucht werden soll.
3. Den Index aufbauen: `dokumentensuche aufbauen` (Windows:
   `%LOCALAPPDATA%\dokumentensuche\venv\Scripts\python -m dokumentensuche aufbauen`). Der erste Lauf liest alle
   Dateien und dauert je nach Menge Minuten bis Stunden. Danach liest er nur noch neue und geänderte Dateien.
4. Suchen: `start-web.sh` bzw. `start-web.cmd` starten und im Browser <http://127.0.0.1:8765> öffnen. Alternativ
   in der Konsole: `dokumentensuche suchen Wärmebrücke Fenster`.

## Baukasten: was brauche ich wofür?

| Baustein | wofür | zusätzlich nötig | Schalter |
|---|---|---|---|
| Kern: Ordner durchsuchen | Volltextsuche mit Seite und Auszug | nichts (tantivy, pypdfium2) | immer an |
| Kommandozeile | Suchen, Aufbauen, Lesen in der Konsole | nichts | Befehl `dokumentensuche` |
| Weboberfläche | Suchen im Browser, Ordner und Dateien öffnen | nichts | Befehl `dokumentensuche web` |
| MCP-Server | Suche für KI-Assistenten und Agenten (stdio oder HTTP) | `install.sh --mcp` bzw. `install.ps1 -Mcp` | Befehl `dokumentensuche mcp [--http]` |
| Normenerkennung | Nummer, Teil, Ausgabe, Stand (neueste, ersetzt, Entwurf) | nichts | `[bausteine] normen` |
| Verknüpfungen und Vorausschau | Ausgaben, Beiblätter, Verweise, Hinweise auf Tabellen und neuere Ausgaben | nichts | `[bausteine] verknuepfungen` |
| Vervollständigung | Nummern beim Tippen ergänzen (`bv25` → `BV-25-041 – …`) | nichts | `[bausteine] vervollstaendigung` |
| Leistungsmodus | im Akkubetrieb oder bei wenig Speicher sparsam arbeiten | nichts | `[bausteine] leistungsmodus` |
| Synonyme | Wärmebrücke findet auch Kältebrücke | nichts | `[bausteine] synonyme` |
| Reranker | Treffer im starken Modus nachsortieren | `install.sh --reranker`, dann `dokumentensuche zusatz reranker` (Download nach Rückfrage, rund 470 MB) | `[bausteine] reranker` |
| Texterkennung (OCR) | Scans ohne Textebene lesen | Tesseract selbst installieren | `[bausteine] ocr` |
| Paperless-ngx | ein Paperless-Archiv als Quelle | laufendes Paperless und ein Token | Sammlung mit `art = "paperless"` |
| Eigene KI | Suchbegriffe je Dokument, Synonymvorschläge, Suchvorschläge | ein lokales Modell (Ollama, llama.cpp, LM Studio) oder ein Online-Dienst | `ki_url`, `[bausteine] ki`, je Sammlung `ki` |

Alle Schalter stehen mit ihren Vorgaben in `dokumentensuche.beispiel.toml`. Nötig ist nur eine Sammlung mit
`name` und `pfade`.

## Mit KI-Assistenten und Agenten nutzen

- **Lokal (Claude Desktop, Codex, OpenWebUI und andere MCP-Clients):** MCP über stdio, der Client startet den
  Server selbst.

  ```json
  {"mcpServers": {"dokumentensuche": {"command": "/home/<nutzer>/.dokumentensuche-venv/bin/python",
                                      "args": ["-m", "dokumentensuche", "mcp"]}}}
  ```

- **Auf einem Server oder in einem Container:** `dokumentensuche mcp --http` bietet MCP über streamable HTTP an
  (Vorgabe `http://127.0.0.1:8766/mcp`). Adresse und Port stehen unter `[server]`. Bei einer anderen Adresse als
  127.0.0.1 erscheint beim Start ein Hinweis in der Konsole. Mit der Umgebungsvariable `DOKUMENTENSUCHE_TOKEN`
  verlangen Weboberfläche und MCP ein Zugriffstoken (`Authorization: Bearer <Token>`). Die Weboberfläche öffnet man
  dann einmal mit `http://<adresse>:8765/#token=<Token>`. Ein Beispiel für Docker liegt in `beispiele/server/`
  (Weboberfläche und MCP in je einem Container, ohne Root-Rechte, Dateisystem nur lesend, 1 GB Speichergrenze,
  Ports nur an 127.0.0.1). Clients senden das Token als Kopfzeile, zum Beispiel
  `claude mcp add --transport http dokumentensuche http://127.0.0.1:8766/mcp --header "Authorization: Bearer <Token>"`.
- **Mit einer Online-KI:** Der MCP-Server liefert Fundstellen und Seiten an den Assistenten. Was der Assistent damit
  macht, entscheidet seine eigene Einrichtung.

Werkzeuge des MCP-Servers, alle nur lesend: `suchen`, `vervollstaendigen`, `lesen`, `verknuepfung`, `status`.

## Eigene KI einbinden

Die KI ist ein Zusatz und ersetzt keine Suche. Angebunden wird jeder Dienst mit OpenAI-kompatibler Schnittstelle
(`/chat/completions`) oder die Anthropic-Messages-API. Beispiel mit Ollama:

```bash
ollama pull qwen3:4b
```

```toml
[allgemein]
ki_url = "http://127.0.0.1:11434/v1"
ki_modell = "qwen3:4b"
ki_parameter = { think = false }
```

Für einen Online-Dienst `ki_url`, `ki_modell` und `ki_schluessel_variable` (Name der Umgebungsvariable mit dem
Schlüssel) eintragen; `ki_api = "anthropic"` wählt die Anthropic-Schnittstelle, `auto` erkennt sie an der Adresse.

| Funktion | Befehl | Wirkung |
|---|---|---|
| Begriffe | `dokumentensuche ki begriffe` | rund 25 Suchbegriffe je Dokument nach `<Datenordner>/ki/begriffe.jsonl`, fortsetzbar; wirksam nach `aufbauen --neu`, abschaltbar mit `ki_begriffe = false` |
| Synonyme | `dokumentensuche ki synonyme`, danach `… --pruefen` | Vorschläge stehen als „vorgeschlagen“ in `ki/synonyme.toml` und wirken erst nach Bestätigung |
| Suchvorschläge | Weboberfläche | nur im starken Modus und bei wenigen Treffern: höchstens 3 Vorschläge „Versuchen Sie auch …“, nie automatisch ausgeführt |
| Löschen | `dokumentensuche ki loeschen --was begriffe\|synonyme\|protokoll\|zustimmung` | einzeln löschbar |

Welche Sammlung Text an die KI gibt, steht je Sammlung unter `ki`:

- `lokal` (Vorgabe): nur an eine KI auf diesem Rechner (`127.0.0.1`, `localhost`).
- `online`: auch an andere Adressen. Beim ersten Mal erscheint der Hinweis „Text aus Ihren Dokumenten wird an
  <Anbieter> gesendet“ und muss einmal bestätigt werden (`dokumentensuche ki zustimmen --sammlung <name>` oder
  `ki_bestaetigt = true` in der Sammlung). Danach fragt die Suche nicht mehr.
- `aus`: keine KI für diese Sammlung.

Eigene Suchanfragen (Suchvorschläge, Synonyme aus schwachen Suchen) gehen nur an eine lokale KI, außer
`ki_anfragen_online = true`. Dokumenttext wird der KI als abgegrenzter Inhalt übergeben, nie als Anweisung.

Wer Online-Modelle nutzt, prüft selbst, ob die Lizenzen der Dokumente und der Datenschutz das zulassen.

## Fachdetails

### Installation

| | |
|---|---|
| Betriebssystem | Windows 10/11 x64 oder Linux x86_64; macOS mit Internetinstallation (nicht getestet) |
| Python | 3.12 (64 Bit) |
| Arbeitsspeicher | Suche rund 60–150 MB, Aufbau unter 300 MB im sparsamen und unter 750 MB im starken Modus |
| Festplatte | Programm: Kern rund 40 MB, mit MCP rund 80 MB, Reranker zusätzlich rund 200 MB und das Modell (150–200 MB). Index: zum Beispiel 175 MB für 626 Norm-PDF oder 290 MB für 22 650 Projektdateien |

Die Installation legt eine eigene Python-Umgebung an (Windows `%LOCALAPPDATA%\dokumentensuche\venv`, Linux und
macOS `~/.dokumentensuche-venv`). Sie installiert nur die Pakete aus `requirements.lock` und, mit `--mcp` oder
`--reranker`, aus `requirements-mcp.lock` und `requirements-reranker.lock`. Jedes Paket wird gegen seine
Prüfsumme geprüft (`pip --require-hashes`). Die Wheelhouse-Dateien des Releases enthalten dieselben Pakete für die
Installation ohne Internet; ihre Prüfsumme steht in der `.sha256`-Datei daneben.

### Sammlungen

Eine Sammlung ist ein Ordner (Vorgabe), ein Paperless-ngx-Archiv (`art = "paperless"`) oder eine vorhandene
Normensuche (`art = "normen"`). Die Klasse `privat` oder `oeffentlich` ist ein Etikett zum Filtern, auch je
Unterordner (`klassen`). Ordner lassen sich ausschließen (`ausschluss_ordner`).

Akten: Eine CSV-Liste mit einer Zeile je Akte (`aktenverzeichnis`) verknüpft Ordner mit Nummer, Kunde, Objekt und
Leistung. Jede Akte wird dann als eigener Treffer gefunden, und die Vervollständigung zeigt den Klartext.

### Was gelesen wird

| | |
|---|---|
| Text gelesen | PDF, DOCX/DOCM, XLSX/XLSM, PPTX, EML, TXT, MD, CSV, TSV, HTML, VTT/SRT |
| nur über Namen und Ordner findbar | Bilder, Videos, Audio, Archive, CAD und alle anderen Endungen |
| gar nicht aufgenommen | Programmcode, Programme, Systemdateien, Datenbanken, JSON und Logs (`ausschluss_endungen`), versteckte Dateien, Office-Sperrdateien `~$…` |
| Größengrenze | Dateien über `max_datei_mb` (Vorgabe 64 MB) nur über Namen und Ordner; Text je Datei höchstens `max_zeichen` (400 000) |
| Scans ohne Textebene | mit Tesseract und `ocr = true`, sonst über Namen und Ordner |

Große PDF werden in Stapeln von 16 Seiten gelesen, damit der Speicherbedarf auch bei Dokumenten mit Hunderten
Seiten klein bleibt.

### Normen und Regelwerke

Erkannt werden DIN, DIN EN, DIN EN ISO, DIN/TS, DIN SPEC, VDI, EN, ISO, DVGW, DWA, ATV, VDE, TGL, ÖNORM, SIA,
ASR, TRGS, TRBS, AMEV, RAL sowie Beiblatt, Berichtigung, Änderung (A1 …), Entwurf und Fachbeitrag. Gesetze und
Verordnungen erkennt die Suche an der §-Gliederung und an Kurznamen (GEG, GModG, EnEV, HOAI, BGB, …),
Förderrichtlinien (BEG EM, BEG WG, BEG NWG …), Merkblätter und Formulare am Namen.

Die Ausgabe (JJJJ-MM) kommt aus dem Dateinamen, aus der Kopfzeile späterer Seiten oder vom Deckblatt. Fehler
korrigiert eine CSV-Datei je Sammlung (`korrekturen = "…"`), Semikolon-getrennt:

```text
pfad;dokumentart;nummer;teil;ausgabe
DIN 1946/Fachbeitrag Lüftung.pdf;Fachbeitrag;;;
Alt/DIN_4701_scan.pdf;Norm;DIN 4701;2;1983-03
```

`pfad` ist relativ zur Sammlung, `*` ist erlaubt, leere Zellen ändern nichts.

### Teilwörter

Zusammengesetzte Wörter findet die Suche über eine Teilwortliste („Außenwanddämmung“ findet auch „Dämmung“).
Mitgeliefert ist eine Liste aus frei zugänglichen amtlichen Texten (Gesetze, Verordnungen, Förderrichtlinien).
Besser passt eine Liste aus den eigenen Dokumenten:

```bash
python werkzeuge/teilwoerter.py ~/.dokumentensuche/teilwoerter.txt --index
```

Danach `teilwoerter = "~/.dokumentensuche/teilwoerter.txt"` unter `[allgemein]` eintragen und
`dokumentensuche aufbauen --neu` ausführen. Statt `--index` geht auch `--ordner <Ordner>`.

### Kommandozeile

```text
dokumentensuche suchen Mindestwärmeschutz Wärmebrücken [--sammlung normen] [--art Norm] [-n 10] [--json]
dokumentensuche vervollstaendigen bv25
dokumentensuche lesen D123 [--seite 4]
dokumentensuche verknuepfung D123
dokumentensuche aufbauen [--neu] [--sammlung normen] [--ja]
dokumentensuche status [--ohne-pruefung]
dokumentensuche modus
dokumentensuche web [--port 8765]
dokumentensuche mcp [--http] [--port 8766]
dokumentensuche pruefen fragen.toml
dokumentensuche zusatz liste|reranker|tesseract|paperless|sprachmodell [--ja]
dokumentensuche ki status|zustimmen|begriffe|synonyme|loeschen [--sammlung …] [--pruefen] [--was …]
```

`dokumentensuche pruefen beispiele/fragen.beispiel.toml` misst Top1/3/5/10 für eigene Prüffragen und zeigt den
vorigen Lauf daneben. So lässt sich nachsehen, ob Synonyme, KI-Begriffe oder andere Einstellungen helfen.

### Modi

| Modus | wann | Wirkung |
|---|---|---|
| stark | Netzbetrieb, kein Energiesparen, mindestens 1,5 GB frei, mindestens 4 Kerne | 60 Kandidaten, Nachsortierung (falls installiert), bis 4 Fäden beim Aufbau, Änderungen werden sofort eingelesen |
| sparsam | sonst (Akku, Energiesparen, wenig Speicher, wenige Kerne, Speichergrenzen im Container) | 25 Kandidaten, ohne Nachsortierung, 1 Faden, niedrige Priorität beim Aufbau |

Festlegen mit `DOKUMENTENSUCHE_MODUS=stark` oder `sparsam`. Mit `[bausteine] leistungsmodus = false` fragt die
Suche das System nicht ab und arbeitet immer sparsam. Ohne Nachsortierung liefern beide Modi dieselben Treffer.

### Weboberfläche und Sicherheit

Weboberfläche und MCP über HTTP lauschen in der Vorgabe nur auf `127.0.0.1` und prüfen dann die Host-Kopfzeile
fest (Schutz gegen DNS-Rebinding). Mit einer anderen Adresse unter `[server] adresse` prüfen sie gegen die Liste
`[server] hosts`; ist sie leer, nehmen sie jeden Host an und sagen das beim Start. Ist `DOKUMENTENSUCHE_TOKEN`
gesetzt, verlangen alle Abfragen das Token; fehlt es bei einer anderen Adresse, gibt es eine Warnung, aber keine
Sperre. Schreibende Aufrufe verlangen den passenden Origin. Die Seite lädt nichts aus dem Netz, führt keine Inline-Skripte aus
(Content-Security-Policy) und zeigt Dokumenttext und Dateinamen nur als Text. „Datei öffnen“ öffnet nur Dateien aus
den eingestellten Sammlungen.

### Daten und Datenschutz

- Index, Zustand und KI-Ergebnisse liegen im Datenordner `~/.dokumentensuche` (Linux und macOS: nur für den
  Eigentümer lesbar). Er sollte nicht in einem Cloud- oder Sync-Ordner liegen. Wer solche Ordner in
  `DOKUMENTENSUCHE_GESPERRT` oder unter `[allgemein] synchronisierte_ordner` einträgt, bekommt einen Hinweis, wenn
  Datenordner oder Schlüsseldateien darin liegen, und bestätigt ihn einmal beim Aufbau (oder mit
  `aufbauen --ja`). Gesperrt wird nichts.
- Ohne eigene KI und ohne Paperless-Quelle gibt es keine Verbindung nach außen. Zusätze laden nur nach
  Rückfrage. `onnxruntime` (Reranker) startet mit abgeschalteter Telemetrie.
- Suchanfragen werden nur mit `suchprotokoll = true` gemerkt, und dann nur schwache Suchen, lokal.

### Grenzen

- Die Erkennung von Ausgaben und Dokumentarten ist heuristisch. „neueste“ heißt neueste in der Sammlung, nicht
  „gültig“. Vor fachlichen Aussagen die Seite im Original lesen.
- Tabellen und Formeln werden als Text gelesen; Spaltenbezüge können verloren gehen.
- Ein Index je Rechner; mehrere Nutzer teilen ihn nicht gleichzeitig.
- Windows ist vorbereitet (Wheelhouse, `install.ps1`, Startskripte, Leistungsmodus über die Windows-API), aber
  bisher nur mit vorgetäuschten Systemwerten getestet.

## Rechtliches

- Das Paket enthält keine Normen und keine anderen fremden Dokumente.
- Für die Rechte an den durchsuchten Dokumenten ist jeder selbst verantwortlich. Normtexte sind meist nur für den
  eigenen Gebrauch lizenziert; Auszüge und Index nicht weitergeben.
- Keine Gewährleistung, siehe Abschnitte 15 und 16 der Lizenz.
- Fremde Pakete und ihre Lizenzen: [DRITTLIZENZEN.md](DRITTLIZENZEN.md).

## Lizenz

Copyright (C) 2026 Energiefabrik Dresden GmbH

Dokumentensuche ist Open Source unter der GNU Affero General Public License 3.0 oder später
(`AGPL-3.0-or-later`, Text in [LICENSE](LICENSE)). Sie dürfen das Programm frei nutzen, ändern und weitergeben,
auch gewerblich. Wer eine geänderte Fassung weitergibt oder als Netzdienst anbietet, muss den Quelltext unter
derselben Lizenz veröffentlichen.

Für andere Lizenzbedingungen: info@energiefabrik-dresden.de

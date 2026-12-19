<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH -->
# Release-Prüfung

Abarbeiten vor jeder Veröffentlichung (GitHub, Release-Artefakte). Ergebnisse mit Datum im eigenen Prüfprotokoll
festhalten (nicht im Repository).
Ein offener Punkt hält die Veröffentlichung auf.

## 1. Inhalt des Pakets

- [ ] Nur Auslieferbares im Ordner: kein `pilot/`, keine Indizes, keine Messfragen, keine `*.jsonl`
      (`profile_ki.jsonl` nie), keine Zugangsdaten, keine Kundendaten, keine Normtexte.
- [ ] `python werkzeuge/dateien_pruefen.py`: `git ls-files` enthält nur Dateien aus
      `werkzeuge/erlaubte_dateien.txt` (keine internen Notizen wie `KONZEPT.md`, `STATUS.md`, `AENDERUNGEN.md`,
      kein `pilot/`). Neue Dateien erst nach Durchsicht in die Liste aufnehmen.
- [ ] `git status --ignored` gegenlesen; Testdaten sind synthetisch (`tests/hilfe.py`,
      `tests/daten/zerlegung_gold.json`).
- [ ] Jede Quelldatei trägt `SPDX-License-Identifier: AGPL-3.0-or-later` und
      `SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH`.
- [ ] `LICENSE` ist der unveränderte Text von gnu.org; `pyproject.toml` nennt `AGPL-3.0-or-later`.
- [ ] `DRITTLIZENZEN.md` mit `werkzeuge/drittlizenzen.py` neu erzeugt und Verträglichkeit mit der AGPL geprüft;
      `dokumentensuche/daten/teilwoerter.txt` nur aus frei zugänglichen Texten erzeugt (Kopfzeilen der Datei).

## 2. Abhängigkeiten

- [ ] `requirements.lock`, `requirements-mcp.lock`, `requirements-reranker.lock` und `requirements-semantik.lock`
      mit `werkzeuge/sperren.py`
      erzeugt; jede Zeile mit `--hash`; Installer nutzen `--require-hashes --only-binary=:all:`.
- [ ] `pip-audit --strict -r` für alle Locks: keine bekannten Lücken.
- [ ] OSV-Scanner (`osv-scanner scan --lockfile requirements.lock`) als zweite Quelle.
- [ ] Wheelhouses neu gebaut (`werkzeuge/wheelhouse.py linux|windows [--mcp] [--reranker]`), `.sha256` beigelegt,
      Installation ohne Netz geprüft (Linux: `unshare -rn ./install.sh <zip>`, je Wheelhouse einzeln; Windows:
      Sandbox ohne Netz). Tests danach ebenfalls ohne Netz, aber mit Loopback:
      `unshare -rn sh -c 'ip link set lo up && <venv>/bin/python -m unittest discover -s tests'`.

## 3. Code

- [ ] Tests grün: `python -m unittest discover -s tests` (Linux und Windows).
- [ ] SonarQube: Quality Gate bestanden, **alle** Befunde 0, einschließlich Security Hotspots (geprüft, nicht nur
      „zu prüfen“), Abdeckung mindestens 80 %.
- [ ] bandit (`bandit -r dokumentensuche werkzeuge`): 0 Befunde; jedes `# nosec` mit Begründung.
- [ ] gitleaks über den gesamten Verlauf (`gitleaks git .`), nicht nur über den Arbeitsstand.
- [ ] Kein `trust_remote_code`, kein `eval`/`exec`, kein `shell=True`, kein Pickle aus fremden Quellen.

## 4. Weboberfläche

- [ ] Vorgabe `127.0.0.1` mit fester Host-Prüfung (Schutz gegen DNS-Rebinding); andere Adresse nur mit Hinweis
      in der Konsole und Prüfung gegen `[server] hosts`; POST nur mit passendem Origin (CSRF).
- [ ] Mit `DOKUMENTENSUCHE_TOKEN` verlangen `/api` und MCP über HTTP das Token (Vergleich in konstanter Zeit);
      ohne Token auf einer anderen Adresse nur Warnung.
- [ ] CSP ohne `unsafe-inline`, ohne fremde Quellen; keine Schriften, Skripte oder Bilder aus dem Netz.
- [ ] Ausgabe nur über `textContent`; Dateinamen und Dokumenttext erscheinen nie als HTML.
- [ ] „Datei öffnen“ nur innerhalb der Sammlungen, auch nicht über Symlinks hinaus.
- [ ] Web-Quality-Audit (Barrierefreiheit, Best Practices, Leistung) auf `http://127.0.0.1:<port>` mit
      synthetischen Daten.

## 5. KI-Anbindung

- [ ] Ohne `ki_url` keine KI; je Sammlung `ki = "lokal"` als Vorgabe; `online` erst nach einmaligem Hinweis mit
      Anbietername und Bestätigung; `aus` gilt auch für lokale KI.
- [ ] Eigene Suchanfragen nur an lokale KI, außer `ki_anfragen_online = true`; Schlüssel nur aus der
      Umgebungsvariable (`ki_schluessel_variable`), nie in Logs.
- [ ] Dokumenttext im Prompt abgegrenzt (`<<<` … `>>>`), Antworten nur als kurze Textzeilen übernommen.
- [ ] Tests nur gegen einen vorgetäuschten Endpunkt; nie echte Dokumente an einen Dienst.

## 6. Angriffstest (optional)

Wer die Oberfläche zusätzlich mit einem automatischen Angriffswerkzeug (z. B. ARTEX,
<https://github.com/BaaRai/ARTEX>) prüfen will, tut das isoliert und nur gegen die eigene Testinstanz:

- [ ] Feste Release-Fassung des Werkzeugs; Herkunft mit `gh attestation verify` prüfen, wenn Attestierungen vorliegen,
      sonst Prüfsumme und Quelltext lesen.
- [ ] Das Werkzeug in einem eigenen Container oder einer VM ohne Zugriff auf andere Dienste, Ordner oder Zugangsdaten.
- [ ] Testinstanz der Dokumentensuche auf `127.0.0.1` oder in einem eigenen Docker-Netz ohne Internet, nur mit
      2–3 öffentlichen Testdokumenten (z. B. Gesetzestexte), keine eigenen oder Kundendokumente.
- [ ] Scope-Sperre auf genau diese Adresse, manuelle Freigabe jedes Schritts, Speichergrenze, Abbau nach dem Lauf.
- [ ] Angriffsziele: Pfad-Traversal (`/api/oeffnen`, `/api/lesen`), XSS über Dokumenttext und Dateinamen, CSP,
      CSRF und DNS-Rebinding über die Host-Kopfzeile, Prompt-Injection in die KI-Anreicherung (Dokument mit
      Anweisungen im Text), Überlast durch lange oder viele Anfragen.
- [ ] Befunde beheben, Test wiederholen, Ergebnis im Prüfprotokoll.

## 7. GitHub-Einstellungen

- [ ] Branch-Schutz für `main`: Pull Request mit mindestens einer Freigabe, Statusprüfungen (Tests, CodeQL)
      Pflicht, kein Force-Push, keine Löschung.
- [ ] Signierte Commits verlangen.
- [ ] Dependabot-Warnungen und -Sicherheitsupdates an (`.github/dependabot.yml`).
- [ ] CodeQL aktiv (`.github/workflows/codeql.yml`); Aktionen in den Workflows auf Commit-Hash festlegen.
- [ ] Secret Scanning mit Push-Schutz an.
- [ ] Release-Artefakte: Wheelhouses mit `.sha256`, möglichst mit Build-Attestierung.

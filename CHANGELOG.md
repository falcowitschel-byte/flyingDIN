<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH -->
# Änderungen

## 0.1.0 – 14.12.2026

Erste veröffentlichte Fassung.

- Sammlungen: Ordner, Paperless-ngx-Archiv oder eine vorhandene Normensuche; Etikett `privat`/`oeffentlich` je
  Sammlung und Unterordner; ausgeschlossene Ordner; Aktenverzeichnis als CSV.
- Lesen von PDF (in Stapeln von 16 Seiten), DOCX, XLSX, PPTX, EML, Text- und Untertiteldateien; Texterkennung
  optional mit Tesseract.
- Index mit Tantivy und deutscher Zerlegung (Umlaute, Stammformen, Teilwörter). Die mitgelieferte Teilwortliste
  stammt aus frei zugänglichen amtlichen Texten; eine eigene Liste erzeugt `werkzeuge/teilwoerter.py`.
- Erkennung von Normen und Regelwerken (Nummer, Teil, Ausgabe, Beiblatt, Entwurf), Verknüpfungen und
  Vorausschau; Vervollständigung von Nummern beim Tippen.
- Nur geänderte Dateien werden neu gelesen; ein Neuaufbau schaltet erst am Ende um.
- Leistungsmodus `stark`/`sparsam` nach Netzteil, Speicher und Kernen.
- Baukasten: Kern nur mit tantivy und pypdfium2; MCP-Server, Reranker, Texterkennung und eigene KI als
  einzeln schaltbare Bausteine unter `[bausteine]`.
- Kommandozeile, Weboberfläche und MCP-Server (stdio oder HTTP). Adresse, erlaubte Hosts und Zugriffstoken
  einstellbar; Hinweise statt Sperren.
- Eigene KI über eine OpenAI-kompatible Schnittstelle oder die Anthropic-Messages-API, je Sammlung `aus`,
  `lokal` oder `online` (online nach einmaliger Bestätigung).
- Hinweis mit Bestätigung, wenn Datenordner oder Schlüsseldateien in einem synchronisierten Ordner liegen
  (`DOKUMENTENSUCHE_GESPERRT` oder `synchronisierte_ordner`).
- Installation mit Prüfsummen, auch ohne Internet (Wheelhouse je Plattform für Kern, MCP und Reranker).
- Beispiel für Docker (`beispiele/server/`): ohne Root-Rechte, Basis-Image über Digest, Dateisystem nur lesend,
  Speichergrenze, Ports nur an 127.0.0.1.

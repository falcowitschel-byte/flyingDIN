# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Fragenbrücke: optionales eigenes Wortfeld je Abschnitt mit Begriffen und Beispielfragen.

Die Texte entstehen außerhalb dieses Pakets (z. B. einmal je Abschnitt durch ein Sprachmodell) und werden je Sammlung
als JSONL-Datei eingelesen, eine Zeile je Abschnitt::

    {"datei": "Unterordner/Datei.pdf", "abschnitt": 3, "text": "Begriff ; Begriff\\nFrage? Frage?", "pruef": "…"}

- datei: Pfad relativ zum Sammlungsordner mit / (wie `dokumentensuche abschnitte` ihn ausgibt)
- abschnitt: laufende Nummer des Abschnitts im Dokument, ab 0
- text: Begriffe, Synonyme und Fragen in Alltagssprache; höchstens MAX_ZEICHEN Zeichen werden verwendet
- pruef (optional): Prüfwert des Abschnittstexts aus der Ausgabe; passt er nicht mehr, ist der Eintrag veraltet und
  wird nicht verwendet

Fehlt ein Abschnitt in der Datei, bleibt sein Feld leer. Der Text wird nie angezeigt; er hilft nur beim Finden.
"""
import hashlib
import json
from pathlib import Path

FELD = "fragenbruecke"
MAX_ZEICHEN = 4000
MAX_ZEILE = 64 * 1024  # längere Zeilen gelten als fehlerhaft


class BrueckeFehler(ValueError):
    """Datei der Fragenbrücke fehlt oder ist unlesbar."""


def pruefwert(text):
    """Kurzer Prüfwert eines Abschnittstexts (16 Hexzeichen von sha256)."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


class Bruecke:
    """Einträge einer JSONL-Datei: {(datei, abschnitt): (text, pruef)}."""

    def __init__(self, eintraege=None, summe="", fehlerhaft=0):
        self.eintraege = eintraege or {}
        self.summe = summe
        self.fehlerhaft = fehlerhaft
        self.veraltet = 0
        self.verwendet = 0

    def text(self, datei, abschnitt, abschnitt_text):
        """Text für einen Abschnitt oder ""; zählt verwendete und veraltete Einträge."""
        eintrag = self.eintraege.get((datei, int(abschnitt)))
        if eintrag is None:
            return ""
        text, pruef = eintrag
        if pruef and pruef != pruefwert(abschnitt_text):
            self.veraltet += 1
            return ""
        self.verwendet += 1
        return text


def _eintrag(zeile):
    """Eine JSONL-Zeile -> ((datei, abschnitt), (text, pruef)) oder None, wenn sie nicht passt."""
    if len(zeile) > MAX_ZEILE:
        return None
    try:
        roh = json.loads(zeile)
        datei = str(roh["datei"]).replace("\\", "/").strip("/")
        abschnitt = int(roh["abschnitt"])
        text = str(roh.get("text") or "").strip()[:MAX_ZEICHEN]
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if not datei or abschnitt < 0:
        return None
    return (datei, abschnitt), (text, str(roh.get("pruef") or ""))


def laden(pfad):
    """Datei lesen -> Bruecke. Fehlerhafte Zeilen werden gezählt und übersprungen."""
    try:
        roh = Path(pfad).read_bytes()
    except OSError as fehler:
        raise BrueckeFehler(f"Fragenbrücke {pfad} nicht lesbar: {fehler.strerror or fehler}") from fehler
    eintraege, fehlerhaft = {}, 0
    for zeile in roh.decode("utf-8", errors="replace").splitlines():
        if not zeile.strip():
            continue
        eintrag = _eintrag(zeile)
        if eintrag is None:
            fehlerhaft += 1
            continue
        schluessel, wert = eintrag
        if wert[0]:
            eintraege[schluessel] = wert
    return Bruecke(eintraege, hashlib.sha256(roh).hexdigest(), fehlerhaft)


def signatur(konfig, sammlung):
    """Was beim Aufbau für eine Sammlung galt: Prüfsumme der Datei und Einbettung ja/nein, ohne Brücke None.
    Ändert sich die Signatur, liest der Aufbau die Dokumente der Sammlung neu."""
    if not konfig.an("fragenbruecke") or not sammlung.fragenbruecke:
        return None
    try:
        summe = hashlib.sha256(Path(sammlung.fragenbruecke).read_bytes()).hexdigest()
    except OSError:
        summe = ""
    return {"summe": summe, "bedeutung": sammlung.fragenbruecke_bedeutung}


def ausgeben(dienst, sammlung, ziel):
    """Abschnitte einer Sammlung als JSONL (datei, abschnitt, seite, pruef, text) in die offene Datei ziel schreiben,
    als Vorlage für die Erzeugung der Fragenbrücke. -> Anzahl Abschnitte."""
    if not dienst.laden():
        raise ValueError("Noch kein Index: zuerst `dokumentensuche aufbauen`")
    if sammlung not in {s.name for s in dienst.konfig.sammlungen}:
        raise ValueError(f"Sammlung {sammlung} gibt es nicht")
    zahl = 0
    for nr, meta in sorted(dienst.netz.dok.items()):
        if meta.get("sammlung") != sammlung or meta.get("endung") == "akte":
            continue
        for a in dienst.index.abschnitte(str(nr)):
            text = a.get("text") or ""
            if not text:
                continue
            ziel.write(json.dumps({"datei": meta.get("rel") or "", "abschnitt": a["abschnitt"], "seite": a["seite"],
                                   "pruef": pruefwert(text), "text": text}, ensure_ascii=False) + "\n")
            zahl += 1
    return zahl

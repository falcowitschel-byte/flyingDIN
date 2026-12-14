# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Dokumentprofil ohne KI und Aktenverzeichnis (CSV mit einer Zeile je Akte).

Das Profil hängt als eigenes Feld an jedem Abschnitt und grenzt ab, wofür ein Dokument zuständig ist.
Normprofil wie in der Normensuche (P/lokal/profil.py): Titel, Überschriften des Inhaltsverzeichnisses,
Anwendungsbereich. Akten: Nummer, Objekt, Leistung, Kunde aus dem Aktenverzeichnis und die Ordnerkette.
"""
import csv
import json
import re
from pathlib import Path, PurePosixPath

PUNKTE = re.compile(r"(?:\.\s?){4,}")
SEITENZAHL = re.compile(r"^\d{1,4}\s+")  # Seitenzahl des vorigen Eintrags im Inhaltsverzeichnis
NUMMER = re.compile(r"^(?:Anhang\s+[A-Z]|[A-Z]?\.?\d{1,2}(?:\.\d{1,2}){0,3})\s+")
ANWENDUNG = re.compile(r"\b1\s+Anwendungsbereich\b")
VORDERE = 15  # Inhaltsverzeichnis und Anwendungsbereich stehen vorn
PROFIL_MAX = 6000


def verzeichnis(text):
    """Überschriften aus einem Inhaltsverzeichnis: Text vor jeder Punktlinie, ohne Seiten- und Abschnittsnummer."""
    aus = []
    for teil in PUNKTE.split(text)[:-1]:
        kopf = NUMMER.sub("", SEITENZAHL.sub("", teil.strip().splitlines()[-1].strip() if teil.strip() else ""))
        if 3 <= len(kopf) <= 140:
            aus.append(kopf)
    return aus


def ist_verzeichnis(text):
    return len(PUNKTE.findall(text)) >= 3


def anwendungsbereich(text):
    """Text des Abschnitts 1 Anwendungsbereich (bis 1 500 Zeichen), nicht die Zeile im Inhaltsverzeichnis."""
    for m in ANWENDUNG.finditer(text):
        rest = text[m.end():]
        if not PUNKTE.match(rest.lstrip()):
            ende = rest.find("2 Normative")
            return rest[:ende if 0 <= ende < 1500 else 1500].strip()
    return ""


def normprofil(titel, abschnitte):
    """Wie P/lokal/profil.profil: Titel, Überschriften aus dem Inhaltsverzeichnis, Anwendungsbereich."""
    ueberschriften, bereich = [], ""
    for text in abschnitte[:VORDERE]:
        if ist_verzeichnis(text):
            ueberschriften += verzeichnis(text)
        elif not bereich:
            bereich = anwendungsbereich(text)
    teile = [titel, " ; ".join(dict.fromkeys(ueberschriften))[:4000], bereich]
    return re.sub(r"\s+", " ", " \n ".join(t for t in teile if t))


def ordnerkette(rel):
    """Ordnernamen lesbar (Unterstriche als Leerzeichen), ohne Dateiname."""
    return " / ".join(o.replace("_", " ") for o in PurePosixPath(rel).parts[:-1])


def erstellen(meta, rel, abschnitte, ueberschriften=(), akte=None, ki=""):
    """Profiltext eines Dokuments. meta aus metadaten.erkennen, abschnitte = Abschnittstexte."""
    name = PurePosixPath(rel).stem.replace("_", " ")
    kopf = [meta.get("bezeichnung") or "", meta.get("titel") or "", name, ordnerkette(rel)]
    if meta.get("kurzname"):
        kopf.append(meta["kurzname"])
    if akte:
        kopf.append(" ".join(v for v in akte.values() if v))
    if meta.get("dokumentart") in ("Norm", "Entwurf", "Beiblatt", "Berichtigung", "Änderung", "Fachbeitrag"):
        deckblatt = abschnitte[0][:600] if abschnitte else ""
        rumpf = normprofil(" ".join(k for k in kopf if k) + " " + deckblatt, abschnitte)
    else:
        rumpf = " ; ".join(dict.fromkeys(u for u in ueberschriften if u))[:2000]
        rumpf = " \n ".join(t for t in (" ".join(k for k in kopf if k), rumpf) if t)
    if ki:
        rumpf += " \n " + ki
    return re.sub(r"\s+", " ", rumpf)[:PROFIL_MAX]


# ---------------------------------------------------------------- Aktenverzeichnis

class Aktenverzeichnis:
    """CSV mit einer Zeile je Akte (z. B. Projektindex). Ordner-Spalte relativ zu einem Grundordner; die
    Zuordnung erfolgt über die Ordnernamen unterhalb des Sammlungsordners."""

    def __init__(self, datei, sammlungsordner, ordner_spalte="Ordnerpfad", nummer_spalte="", felder=(),
                 trennzeichen=";"):
        self.zeilen, self.nach_ordner = [], {}
        self.nummer_spalte = nummer_spalte
        wurzel = Path(sammlungsordner).name
        with open(datei, encoding="utf-8-sig", newline="") as f:
            leser = csv.DictReader(f, delimiter=trennzeichen)
            self.nummer_spalte = nummer_spalte or (leser.fieldnames or [""])[0]
            for zeile in leser:
                teile = [t for t in re.split(r"[\\/]", zeile.get(ordner_spalte) or "") if t]
                if wurzel in teile:
                    teile = teile[teile.index(wurzel) + 1:]
                if not teile:
                    continue
                werte = {k: (zeile.get(k) or "").strip() for k in (felder or zeile.keys()) if k != ordner_spalte}
                werte = {self.nummer_spalte: (zeile.get(self.nummer_spalte) or "").strip()} | werte
                eintrag = {"ordner": "/".join(teile), "werte": werte}
                self.zeilen.append(eintrag)
                self.nach_ordner[tuple(teile)] = eintrag

    def fuer(self, rel):
        """Zeile der Akte, in deren Ordner die Datei liegt (längster passender Ordner), sonst None."""
        teile = PurePosixPath(rel).parts[:-1]
        for n in range(len(teile), 0, -1):
            eintrag = self.nach_ordner.get(tuple(teile[:n]))
            if eintrag:
                return eintrag
        return None

    def klartext(self, eintrag):
        return " – ".join(v for v in eintrag["werte"].values() if v)


def ki_begriffe(pfad):
    """Optionale KI-Begriffe je Dokument (JSONL: {"dok": …, "begriffe": [...]}) eines lokalen Sprachmodells."""
    pfad = Path(pfad)
    if not pfad.exists():
        return {}
    aus = {}
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        if zeile.strip():
            eintrag = json.loads(zeile)
            aus[eintrag["dok"]] = " ; ".join(eintrag.get("begriffe", []))
    return aus

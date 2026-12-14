# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Nummern erkennen (BV, G, P, Angebot/Rechnung, Norm, Aktenzeichen …) und tolerant vervollständigen.

Muster lassen sich in der Konfiguration ergänzen ([nummern.muster] Name = 'regex'). Die Vervollständigung liest
die Eingabe ohne Trennzeichen und Groß-/Kleinschreibung: „bv25“, „BV 25 04“, „g10“ und „4108“ werden ergänzt.
"""
import bisect
import re
from dataclasses import dataclass, field

from .zerlegung import normalisieren

# Reihenfolge = Vorrang in der Vervollständigung
ARTEN = ("BV", "Gebäude", "Kunde", "Angebot/Rechnung", "Norm", "Normquelle", "Aktenzeichen")


def _bv(m):
    return f"BV-{m.group(1)}-{m.group(2)}"


def _norm(m):
    reihe = re.sub(r"\s+", " ", m.group(1)).replace("DIN TS", "DIN/TS").replace("DIN SPEC", "DIN SPEC")
    return f"{reihe} {m.group(2)}" + (f"-{m.group(3)}" if m.group(3) else "")


MUSTER = {
    "BV": (re.compile(r"(?<![a-z0-9])BV[-_ ]?(\d{2})[-_ ](\d{3})(?!\d)", re.I), _bv),
    "Gebäude": (re.compile(r"(?<![A-Za-z0-9])G-(\d{3,4})(?![\d-])"), lambda m: f"G-{m.group(1)}"),
    "Kunde": (re.compile(r"(?<![A-Za-z0-9])P-(\d{3,4})(?![\d-])"), lambda m: f"P-{m.group(1)}"),
    "Angebot/Rechnung": (re.compile(r"(?<![\d-])(20\d{2})-(\d{2})-(\d{3})(?![\d-])"),
                         lambda m: f"{m.group(1)}-{m.group(2)}-{m.group(3)}"),
    "Norm": (re.compile(r"\b(DIN(?:[ /](?:TS|SPEC))?(?: EN)?(?: ISO)?(?: IEC)?(?: V)?|EN(?: ISO)?|ISO|VDI|"
                        r"DVGW [GW]|VDE|AGI|DWA-[AM])\s+(\d{3,5})(?:-(\d{1,3}))?(?![\d])"), _norm),
    "Aktenzeichen": (re.compile(r"(?<![\w/])(\d{1,3}) ?([A-Z][A-Za-z]{0,3}) ?(\d{1,5})/(\d{2})(?![\d/])"),
                     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}/{m.group(4)}"),
}


def muster_mit(zusatz):
    """Vorgabemuster plus eigene Muster aus der Konfiguration (Treffer = ganze Fundstelle)."""
    alle = dict(MUSTER)
    for name, regex in (zusatz or {}).items():
        alle[name] = (re.compile(regex), lambda m: m.group(0))
    return alle


def finden(text, muster=None):
    """{(nummer, art)} im Text."""
    gefunden = {}
    for art, (regex, form) in (muster or MUSTER).items():
        for m in regex.finditer(text):
            gefunden.setdefault(form(m), art)
    return {(n, a) for n, a in gefunden.items()}


def schluessel(text):
    """Eingabe tolerant: klein, Umlaute wie im Index, ohne Trenn- und Leerzeichen."""
    return re.sub(r"[^0-9a-z]", "", normalisieren(text.lower()))


def _teile(nummer):
    return [t for t in re.split(r"[^0-9a-z]+", normalisieren(nummer.lower())) if t]


@dataclass
class Eintrag:
    nummer: str
    art: str
    klartext: str
    pfad: str = ""
    anzahl: int = 0
    sammlung: str = ""
    woerter: tuple = field(default_factory=tuple)

    def ausgabe(self):
        return {"nummer": self.nummer, "art": self.art, "klartext": self.klartext, "pfad": self.pfad,
                "dokumente": self.anzahl, "sammlung": self.sammlung}


class Register:
    """Nummernregister im Speicher: Präfixsuche über sortierte Schlüssel (bisect), unter 1 ms je Eingabe."""

    def __init__(self, eintraege):
        self.eintraege = list(eintraege)
        schluessel_liste, woerter = [], []
        for i, e in enumerate(self.eintraege):
            teile = _teile(e.nummer)
            for j in range(len(teile)):
                schluessel_liste.append(("".join(teile[j:]), 0 if j == 0 else 1, i))
            e.woerter = tuple(dict.fromkeys(w for w in re.split(r"[^0-9a-z]+", normalisieren(e.klartext.lower()))
                                            if len(w) >= 2))
            woerter.extend((w, i) for w in e.woerter)
        schluessel_liste.sort()
        woerter.sort()
        self._schluessel, self._woerter = schluessel_liste, woerter
        self._s_keys = [s for s, _, _ in schluessel_liste]
        self._w_keys = [w for w, _ in woerter]

    def __len__(self):
        return len(self.eintraege)

    @staticmethod
    def _praefix(keys, werte, praefix, grenze=5000):
        aus = []
        for i in range(bisect.bisect_left(keys, praefix), len(keys)):
            if not keys[i].startswith(praefix) or len(aus) >= grenze:
                break
            aus.append(werte[i])
        return aus

    def _ueber_woerter(self, worte):
        treffer = None
        for wort in worte:
            menge = {i for _, i in self._praefix(self._w_keys, self._woerter, wort)}
            treffer = menge if treffer is None else treffer & menge
            if not treffer:
                return set()
        return treffer or set()

    def vorschlaege(self, eingabe, anzahl=8, arten=None):
        rang = {}
        roh = schluessel(eingabe)
        if roh:
            for _, stufe, i in self._praefix(self._s_keys, self._schluessel, roh):
                rang[i] = min(rang.get(i, 9), stufe)
        worte = [schluessel(w) for w in eingabe.split()]
        worte = [w for w in worte if w]
        if worte and (len(roh) >= 3 or len(worte) > 1):
            for i in self._ueber_woerter(worte):
                rang.setdefault(i, 2)
        def ordnung(i):
            e = self.eintraege[i]
            vorrang = ARTEN.index(e.art) if e.art in ARTEN else len(ARTEN)
            # BV, Gebäude, Kunde: neueste zuerst; sonst häufigste zuerst
            neu = tuple(-ord(c) for c in e.nummer) if vorrang < 3 else ()
            return rang[i], vorrang, -e.anzahl if vorrang >= 3 else 0, neu, e.nummer
        auswahl = [i for i in rang if not arten or self.eintraege[i].art in arten]
        return [self.eintraege[i] for i in sorted(auswahl, key=ordnung)[:anzahl]]

    def genau(self, text):
        """Eintrag, dessen Nummer genau der Eingabe entspricht (tolerant geschrieben), sonst None."""
        roh = schluessel(text)
        for s, stufe, i in self._praefix(self._s_keys, self._schluessel, roh, 50):
            if s == roh and stufe == 0:
                return self.eintraege[i]
        return None

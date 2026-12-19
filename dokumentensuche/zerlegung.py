# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Deutsche Textzerlegung wie in einer Elasticsearch-Normensuche (Stand 14.12.2026).

Normalisierung wie Lucene GermanNormalizationFilter, leichte deutsche Stammform (GermanLightStemmer) und
Teilwortzerlegung nach einer Wortliste: Vorgabe daten/teilwoerter.txt, eigene Liste über [allgemein] teilwoerter
(erzeugen mit werkzeuge/teilwoerter.py). Ein Gleichheitstest (tests/test_zerlegung.py) hält das Verfahren gleich.
"""
import re
from functools import lru_cache
from pathlib import Path

VORGABE = Path(__file__).resolve().parent / "daten" / "teilwoerter.txt"


def liste_lesen(pfad):
    """Teilwortliste: Wörter durch Leerraum getrennt, Zeilen mit # am Anfang sind Kommentare."""
    zeilen = Path(pfad).read_text(encoding="utf-8").splitlines()
    return frozenset(w for z in zeilen if not z.lstrip().startswith("#") for w in z.split())


_LISTE = {"pfad": VORGABE, "woerter": liste_lesen(VORGABE)}
# Buchstaben-/Ziffernfolgen und einzelne Trennzeichen; Zahlen mit Trennzeichen (1,30 / 5.1.1) fügt _zahl zusammen
STUECK = re.compile(r"[^\W_]+|[.,]")
ST_ENDE = frozenset("bdfghklmnt")
AKZENT = str.maketrans("àáâäòóôöìíîïùúûü", "aaaaooooiiiiuuuu")


def _ziffern(wort):
    n = 0
    while n < len(wort) and wort[n].isdecimal():
        n += 1
    return n


def _zahl(stuecke, i, wort, ende):
    """Zahl ab Stück i fortsetzen, solange Trennzeichen und Ziffern lückenlos folgen. Rückgabe (wort, ende, i)."""
    while i + 1 < len(stuecke) and stuecke[i][0] in ".," and stuecke[i][1] == ende \
            and stuecke[i + 1][1] == ende + 1 and stuecke[i + 1][0][0].isdecimal():
        folge, anfang, folge_ende = stuecke[i + 1]
        n = _ziffern(folge)
        wort += stuecke[i][0] + folge[:n]
        if n < len(folge):  # Rest wie „abc“ in „1,30abc“ ist ein eigenes Wort
            stuecke[i + 1] = (folge[n:], anfang + n, folge_ende)
            return wort, ende + 1 + n, i + 1
        ende, i = folge_ende, i + 2
    return wort, ende, i


def woerter_mit_lage(text):
    """Wörter mit Anfang und Ende im Text, wie ES-Standardzerlegung genähert."""
    stuecke = [(m.group(), m.start(), m.end()) for m in STUECK.finditer(text)]
    aus, i = [], 0
    while i < len(stuecke):
        wort, anfang, ende = stuecke[i]
        i += 1
        if wort in ".,":
            continue
        if wort.isdecimal():
            wort, ende, i = _zahl(stuecke, i, wort, ende)
        aus.append((wort, anfang, ende))
    return aus


def woerter(text):
    return [w for w, _, _ in woerter_mit_lage(text.lower())]


def normalisieren(wort):
    """Wie Lucene GermanNormalizationFilter: ä/ö/ü -> a/o/u, ß -> ss, ae/oe/ue -> a/o/u (nicht nach Vokal/q)."""
    aus, zustand = [], 0  # Zustand wie bei Lucene: normal, nach Vokal, nach u
    for c in wort:
        if c in "ao":
            zustand = 2
        elif c == "u":
            zustand = 2 if zustand == 0 else 1
        elif c == "e":
            if zustand == 2:
                zustand = 1
                continue
            zustand = 1
        elif c in "iqy":
            zustand = 1
        elif c in "äöü":
            c, zustand = {"ä": "a", "ö": "o", "ü": "u"}[c], 1
        elif c == "ß":
            aus.append("ss")
            zustand = 0
            continue
        else:
            zustand = 0
        aus.append(c)
    return "".join(aus)


def _schritt1(s):
    n = len(s)
    if n > 5 and s.endswith("ern"):
        return s[:-3]
    if n > 4 and s[-2] == "e" and s[-1] in "mnrs":
        return s[:-2]
    if n > 3 and s[-1] == "e":
        return s[:-1]
    if n > 3 and s[-1] == "s" and s[-2] in ST_ENDE:
        return s[:-1]
    return s


def _schritt2(s):
    n = len(s)
    if n > 5 and s.endswith("est"):
        return s[:-3]
    if n > 4 and s[-2] == "e" and s[-1] in "rn":
        return s[:-2]
    if n > 4 and s.endswith("st") and s[-3] in ST_ENDE:
        return s[:-2]
    return s


@lru_cache(maxsize=200_000)
def stamm(wort):
    """Leichte deutsche Stammform (Lucene GermanLightStemmer) nach der Normalisierung."""
    return _schritt2(_schritt1(normalisieren(wort).translate(AKZENT)))


def teilwoerter():
    return _LISTE["woerter"]


def einstellen(pfad=""):
    """Eigene Teilwortliste setzen (leer = Vorgabe). Aufbau und Suche müssen dieselbe Liste nutzen."""
    neu = Path(pfad).expanduser() if pfad else VORGABE
    if neu != _LISTE["pfad"]:
        _LISTE.update(pfad=neu, woerter=liste_lesen(neu))
        teile.cache_clear()
        teile_frage.cache_clear()


@lru_cache(maxsize=200_000)
def teile(wort):
    """Teilwörter wie dictionary_decompounder (min. 4, max. 15 Zeichen, nicht nur längster Treffer)."""
    if len(wort) < 5:
        return ()
    gefunden, liste = [], _LISTE["woerter"]
    for i in range(len(wort) - 3):
        for j in range(4, min(15, len(wort) - i) + 1):
            stueck = wort[i:i + j]
            if stueck in liste:
                gefunden.append(stueck)
    return tuple(gefunden)


FUGEN = ("", "s", "es", "n", "en", "e", "er", "ens")
VORSILBE = 3  # kurze Vorsilben wie ab-, be-, bau-, erd- stehen nicht in der Teilwortliste
LUECKE = 4  # so lang darf ein unbekanntes Stück davor sein (wie „flach“ in „Flachdächern“)


@lru_cache(maxsize=50_000)
def teile_frage(wort):
    """Teilwörter für die Suchfrage: nur Stücke, die als Wortteil plausibel sind.

    Im Index stehen alle Stücke (wie dictionary_decompounder). In der Frage zählt ein Stück als eigener Begriff
    nur, wenn es direkt (mit Fugenlaut) hinter einem anderen Stück beginnt, am Wortende endet, nach einer kurzen
    Vorsilbe oder nach einem längeren unbekannten Stück steht. Ein Stück wenige Buchstaben hinter einem anderen
    ist meist kein Wortteil: „rück“ in „Wärmebrücke“ passte sonst zu „Berücksichtigung“.
    """
    if len(wort) < 5:
        return ()
    liste, lagen = _LISTE["woerter"], []
    for i in range(len(wort) - 3):
        lagen += [(i, i + j) for j in range(4, min(15, len(wort) - i) + 1) if wort[i:i + j] in liste]
    enden = sorted({e for _, e in lagen})
    fugen = {e + len(f) for e in enden for f in FUGEN if wort.startswith(f, e)}

    def passt(a, e):
        if a in fugen or e == len(wort):
            return True
        vorher = max((x for x in enden if x <= a), default=0)
        luecke = a - vorher  # Buchstaben seit dem letzten erkannten Stück
        return luecke >= LUECKE or (vorher == 0 and luecke <= VORSILBE)

    return tuple(wort[a:e] for a, e in lagen if passt(a, e))


def zerlegen(text, art, frage=False):
    """Token je Feldart: 'stamm', 'exakt' oder 'zerlegt' (Teilwörter auf gleicher Position).

    frage=True: Teilwörter nur an Wortfugen (teile_frage), für die Suchfrage.
    """
    aus = []
    stuecke = teile_frage if frage else teile
    for pos, w in enumerate(woerter(text)):
        if art == "exakt":
            aus.append((w, pos))
        elif art == "stamm":
            aus.append((stamm(w), pos))
        else:
            aus.append((stamm(w), pos))
            aus.extend((stamm(t), pos) for t in stuecke(w))
    return aus

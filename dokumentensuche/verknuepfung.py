# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Verknüpfungen zwischen Dokumenten ohne KI: Ausgabenkette (neuere/ältere Ausgabe), zugehörige Beiblätter und
Berichtigungen, Verweise im Text (Norm -> Norm, Gesetz/Richtlinie -> Norm, Richtlinie -> Gesetz) und die
Vorausschau je Treffer (wie P/normen/flex.py: _teilziele, _normziele, _neuere).
"""
import re
from collections import Counter, defaultdict

from . import metadaten
from .nummern import finden

NORMVERWEIS = re.compile(r"\b(DIN(?: EN)?(?: ISO)?(?: V)?|DIN/TS|EN(?: ISO)?|ISO|VDI)\s+(\d{3,5})(?:-(\d{1,3}))?")
TABELLE_BILD = re.compile(r"\b(Tabelle|Bild)\s+([A-Z]?\.?\d{1,3}(?:\.\d{1,2})?)\b")
ABSCHNITT = re.compile(r"(?<![\d.,])((?:[1-9]|1\d)(?:\.\d{1,2}){1,4})(?![\d.,])")
PUNKTLINIE = re.compile(r"[^\n]{0,120}?(?:\.\s?){4,}")
VORAUS_JE_TREFFER = 4


def verweise_finden(text, eigen=None):
    """[(art, ziel, anzahl)]: Normen als 'kern|teil', Gesetze/Richtlinien als Kurzname. eigen = (kern, teil)."""
    normen = Counter()
    for m in NORMVERWEIS.finditer(text):
        ziel = (str(int(m.group(2))), m.group(3) or "")
        if eigen and ziel[0] == eigen[0] and ziel[1] in ("", eigen[1]):
            continue  # eigene Norm (Kopfzeile)
        normen["|".join(ziel)] += 1
    aus = [("norm", z, c) for z, c in normen.items()]
    aus += [("gesetz", k, 1) for k in sorted(metadaten.gesetzesverweise(text))]
    return aus


def _vorrang(d):
    """Bestes Ziel einer Nummer: Norm vor Entwurf/Beiblatt, neueste Ausgabe, kleinste Nummer."""
    return (d.get("dokumentart") == "Norm", d.get("stand") == "neueste", d.get("ausgabe") or "", -d["nr"])


class Netz:
    """Verknüpfungen im Speicher (aus dem Zustand geladen)."""

    def __init__(self, dokumente, verweise=()):
        self.dok = {d["nr"]: d for d in dokumente}
        self.nach_kern = defaultdict(list)
        self.nach_kurz = defaultdict(list)
        self.kette = defaultdict(list)
        for d in dokumente:
            if d.get("kern") and d.get("dokumentart") in metadaten.NORM_ARTEN:
                self.nach_kern[d["kern"]].append(d)
            if d.get("kurzname"):
                self.nach_kurz[d["kurzname"]].append(d)
            schluessel = metadaten.kettenschluessel(d)
            if schluessel:
                self.kette[schluessel].append(d)
        self.von = defaultdict(list)
        self.nach = defaultdict(list)
        for von, nach, art, anzahl in verweise:
            self.von[von].append((nach, art, anzahl))
            self.nach[nach].append((von, art, anzahl))

    def ziel(self, art, ziel, eigene_nr=None):
        """Dokument der Sammlung zu einem Verweis oder None."""
        if art == "gesetz":
            kandidaten = [d for d in self.nach_kurz.get(ziel, []) if d["nr"] != eigene_nr]
        else:
            kern, _, teil = ziel.partition("|")
            kandidaten = [d for d in self.nach_kern.get(kern, []) if d["nr"] != eigene_nr
                          and (d.get("teil") or "") == teil and d.get("dokumentart") not in metadaten.ZUGEHOERIG]
        return max(kandidaten, key=_vorrang, default=None)

    def aufloesen(self, roh):
        """roh: [(nr, art, ziel, anzahl)] -> [(von, nach, art, anzahl)]"""
        aus = []
        for nr, art, ziel, anzahl in roh:
            d = self.ziel(art, ziel, nr)
            if d is not None:
                aus.append((nr, d["nr"], art, anzahl))
        return aus

    # -- Anzeige
    @staticmethod
    def kurz(d):
        return {"quelle": f"D{d['nr']}", "bezeichnung": d.get("bezeichnung") or d.get("titel") or "",
                "ausgabe": d.get("ausgabe") or "", "dokumentart": d.get("dokumentart") or "",
                "stand": d.get("stand") or ""}

    def neuere(self, d):
        if d.get("stand") != "ersetzt":
            return []
        glieder = self.kette.get(metadaten.kettenschluessel(d), [])
        neu = max((x for x in glieder if x["dokumentart"] not in metadaten.ZUGEHOERIG + ("Entwurf",)),
                  key=lambda x: x.get("ausgabe") or "", default=None)
        if neu and (neu.get("ausgabe") or "") > (d.get("ausgabe") or ""):
            return [{"was": "neuere Ausgabe"} | self.kurz(neu)]
        return []

    def verknuepfung(self, nr, anzahl=15):
        d = self.dok[nr]
        glieder = self.kette.get(metadaten.kettenschluessel(d), [d])
        haupt = [x for x in glieder if x["dokumentart"] not in metadaten.ZUGEHOERIG]
        zugehoerig = [x for x in glieder if x["dokumentart"] in metadaten.ZUGEHOERIG and x["nr"] != nr]
        if d.get("kern"):  # Beiblätter ohne Teil gehören zur ganzen Reihe
            zugehoerig += [x for x in self.nach_kern.get(d["kern"], []) if x["dokumentart"] in metadaten.ZUGEHOERIG
                           and not x.get("teil") and x["nr"] != nr and x not in zugehoerig]
        return self.kurz(d) | {
            "ausgaben": [self.kurz(x) for x in sorted(haupt, key=lambda x: x.get("ausgabe") or "")],
            "zugehoerig": [self.kurz(x) for x in zugehoerig][:anzahl],
            "verweist_auf": [self.kurz(self.dok[n]) | {"art": a, "nennungen": c}
                             for n, a, c in sorted(self.von.get(nr, []), key=lambda v: -v[2])][:anzahl],
            "zitiert_von": [self.kurz(self.dok[n]) | {"art": a, "nennungen": c}
                            for n, a, c in sorted(self.nach.get(nr, []), key=lambda v: -v[2])][:anzahl]}

    def vorausschau(self, d, treffer_text, seite, index):
        teile = self._teilziele(d, treffer_text, seite, index, VORAUS_JE_TREFFER - 2)
        andere = []
        for art, ziel, _ in verweise_finden(treffer_text, (d.get("kern"), d.get("teil") or "")):
            z = self.ziel(art, ziel, d["nr"])
            if z is not None and all(a["quelle"] != f"D{z['nr']}" for a in andere):
                andere.append({"was": "Verweis"} | self.kurz(z))
            if len(teile) + len(andere) >= VORAUS_JE_TREFFER:
                break
        return teile + andere + self.neuere(d)

    @staticmethod
    def _ueberschrift(art, nummer):
        if art:
            return re.compile(rf"\b{art}\s+{re.escape(nummer)}\s*[—–-]\s*\S")
        return re.compile(rf"(?<![\d.,]){re.escape(nummer)}\s+[A-ZÄÖÜ][a-zäöüß]")

    def _seite_von(self, d, art, nummer, eigene, index):
        muster = self._ueberschrift(art, nummer)
        for a in index.phrase_in(str(d["nr"]), f"{art} {nummer}".strip()):
            if a.get("verzeichnis"):
                continue
            if any(not PUNKTLINIE.match(a["text"], m.end()) for m in muster.finditer(a["text"])):
                return None if a["seite"] == eigene else a["seite"]
        return None

    def _teilziele(self, d, text, seite, index, grenze):
        funde = [(m.start(), m.group(1), m.group(2)) for m in TABELLE_BILD.finditer(text)]
        funde += [(m.start(), "", m.group(1)) for m in ABSCHNITT.finditer(text)]
        aus, gesehen = [], set()
        for _, art, nummer in sorted(funde):
            if (art, nummer) in gesehen or not seite:
                continue
            gesehen.add((art, nummer))
            ziel = self._seite_von(d, art, nummer, seite, index)
            if ziel:
                aus.append({"was": f"{art} {nummer}".strip(), "quelle": f"D{d['nr']}", "seite": ziel})
            if len(aus) >= grenze:
                break
        return aus


def verknuepfen(zustand, verweise=True, register=True):
    """Nach jedem Aufbau: Stand je Dokument, aufgelöste Verweise (Baustein verknuepfungen) und Nummernregister
    (Baustein vervollstaendigung) neu berechnen."""
    dokumente = zustand.dokumente()
    staende = metadaten.staende([d | {"dok": d["nr"]} for d in dokumente])
    zustand.staende_setzen(staende)
    for d in dokumente:
        d["stand"] = staende.get(d["nr"])
    zustand.db.execute("DELETE FROM verweise")
    if verweise:
        roh = zustand.db.execute("SELECT nr, art, ziel, anzahl FROM verweise_roh").fetchall()
        zustand.db.executemany("INSERT INTO verweise VALUES (?, ?, ?, ?)", Netz(dokumente).aufloesen(roh))
    if register:
        register_bauen(zustand, dokumente)
    else:
        zustand.db.execute("DELETE FROM register")
    zustand.festschreiben()


def _titel_kurz(d):
    return (d.get("titel") or d.get("rel") or "")[:90]


def _zaehler(zustand, dokumente):
    """{(nummer, art): [Dokumente]} aus Nummern in Namen/Text sowie Normen und Gesetzen der Sammlung selbst."""
    nach_nr = {d["nr"]: d for d in dokumente}
    zaehler = defaultdict(list)
    for nr, nummer, art in zustand.db.execute("SELECT nr, nummer, art FROM nummern"):
        if nr in nach_nr:
            zaehler[(nummer, art)].append(nach_nr[nr])
    for d in dokumente:
        if d.get("dokumentart") in metadaten.NORM_ARTEN and d.get("kern"):
            zaehler[(d["bezeichnung"], "Norm")].append(d)
        if d.get("kurzname"):
            zaehler[(d["kurzname"], "Gesetz/Richtlinie")].append(d)
    return zaehler


def _klartext(nummer, art, liste, anzahl):
    """-> (Klartext, Pfad) aus dem passendsten Dokument: gleiche Bezeichnung, Norm vor Beiblatt, neueste Ausgabe."""
    def vorrang(d):
        return d.get("bezeichnung") == nummer, d.get("dokumentart") == "Norm", d.get("ausgabe") or "", -d["nr"]
    bestes = max(liste, key=vorrang)
    zusatz = f" – Ausgabe {bestes['ausgabe']}" if bestes.get("ausgabe") and art == "Norm" else ""
    weitere = f" (+{anzahl - 1} weitere)" if anzahl > 1 else ""
    return f"{nummer}{zusatz} – {_titel_kurz(bestes)}{weitere}", bestes.get("pfad") or ""


def register_bauen(zustand, dokumente):
    """Register für die Vervollständigung: Nummern aus Namen/Text, Aktenverzeichnis, Normen, Gesetze."""
    eintraege = {}
    for nummer, art, sammlung, klartext, pfad in zustand.db.execute(
            "SELECT nummer, art, sammlung, klartext, pfad FROM register_extra"):
        eintraege[(nummer, art)] = [nummer, art, klartext, pfad, 0, sammlung]
    for (nummer, art), liste in _zaehler(zustand, dokumente).items():
        eintrag = eintraege.setdefault((nummer, art), [nummer, art, "", "", 0, liste[0]["sammlung"]])
        eintrag[4] = len({d["nr"] for d in liste})
        if not eintrag[2]:
            eintrag[2], eintrag[3] = _klartext(nummer, art, liste, eintrag[4])
    zustand.db.execute("DELETE FROM register")
    zustand.db.executemany("INSERT INTO register VALUES (?, ?, ?, ?, ?, ?)", list(eintraege.values()))


def nummern_in(text, muster):
    return sorted(finden(text, muster))

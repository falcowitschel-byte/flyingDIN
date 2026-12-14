# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Tantivy-Index: ein Eintrag je Abschnitt (etwa 1 500 Zeichen, bei PDF mit Seite), vorzerlegt mit der deutschen
Zerlegung. Abfragen wie die Normensuche (P/normen/flex.py): je Suchbegriff ein Platz mit Synonymen über alle Felder,
60-%-Regel, Phrasen- und Titelbonus, danach Gewichte für Stand, Dokumentart und Inhaltsverzeichnis.
"""
import json
import math
import re
from pathlib import Path

import tantivy

from . import zerlegung
from .zerlegung import stamm, woerter, woerter_mit_lage, zerlegen

SCHEMA_VERSION = "3"
# Feld -> (Zerlegungsart, Gewicht in der Suche); Gewichte wie FELDGEWICHTE in P/normen/flex.py, dazu pfad
TEXTFELDER = {"text": ("stamm", 3.0), "exakt": ("exakt", 2.0), "zerlegt": ("zerlegt", 0.8),
              "bezeichnung": ("stamm", 1.5), "titel": ("stamm", 2.0), "titel_zerlegt": ("zerlegt", 0.6),
              "pfad": ("zerlegt", 1.0), "profil": ("stamm", 2.0)}  # Gewichte am Normen-Prüfsatz abgestimmt
STICHWORT = ("dok", "sammlung", "dokumentart", "klasse", "endung", "nummern", "kern", "teil")
ZAHLEN = ("datum", "seite", "abschnitt")
STOPP = frozenset("""der die das den dem des ein eine einer eines einem einen und oder zu zum zur im in am an auf aus
bei mit nach von vom für über unter um wie was wer wo wann welche welcher welches welchen wird werden wurde ist sind
sein hat haben habe muss müssen kann können soll sollen darf man ich wir es sich ob nicht auch als bzw sowie""".split())
VERWEIS = re.compile(r"Tabelle\s+[A-Z]?\.?\d{1,4}|Gleichung\s+\(?\d{1,4}\)?|Bild\s+\d{1,4}"
                     r"|\b\d{1,4}(?:\.\d{1,4}){1,6}\b", re.I)
TITEL_BOOST = 1.0
NUMMER_BOOST = 8.0
STAND_GEWICHT = {"ersetzt": 0.8}
ART_GEWICHT = {"Beiblatt": 0.85, "Fachbeitrag": 0.85}
VERZEICHNIS_GEWICHT = 0.2


def synonyme_laden(*dateien, gruppen=()):
    """{wort: [gleichbedeutende]} aus Synonymdateien (eine Gruppe je Zeile, mit ; getrennt) und Gruppenlisten."""
    alle = [list(g) for g in gruppen]
    for datei in dateien:
        if not datei or not Path(datei).exists():
            continue
        for zeile in Path(datei).read_text(encoding="utf-8").splitlines():
            if not zeile.strip().startswith("#") and ";" in zeile:
                alle.append(zeile.split(";"))
    aus = {}
    for gruppe in alle:
        gruppe = [w.strip().lower() for w in gruppe if w.strip()]
        for wort in gruppe:
            liste = aus.setdefault(wort, [])
            liste.extend(x for x in gruppe if x != wort and x not in liste)
    return aus


VORGABE_SYNONYME = Path(zerlegung.__file__).resolve().parent / "daten" / "synonyme.txt"


def schema():
    b = tantivy.SchemaBuilder()
    for f in TEXTFELDER:
        b.add_text_field(f, tokenizer_name="raw", index_option="position")
    for f in STICHWORT:
        b.add_text_field(f, tokenizer_name="raw", index_option="basic")
    for f in ZAHLEN:
        b.add_integer_field(f, indexed=True, fast=True)
    b.add_bytes_field("daten", stored=True)
    return b.build()


def _vortokenisiert(text, art):
    tokens = [tantivy.Token(t, pos, 0, 0) for t, pos in zerlegen(text or "", art)]
    return tantivy.PreTokenizedString("", tokens)


def dokument(werte):
    """werte: text, bezeichnung, titel, pfad, profil, Stichwortfelder, Zahlen und daten (gespeichert)."""
    d = tantivy.Document()
    quelle = {"text": "text", "exakt": "text", "zerlegt": "text", "bezeichnung": "bezeichnung", "titel": "titel",
              "titel_zerlegt": "titel", "pfad": "pfad", "profil": "profil"}
    for feld, (art, _) in TEXTFELDER.items():
        d.add_pre_tokenized_text(feld, _vortokenisiert(werte.get(quelle[feld]), art))
    for feld in STICHWORT:
        inhalt = werte.get(feld)
        for w in inhalt if isinstance(inhalt, (list, tuple, set)) else [inhalt]:
            if w not in (None, ""):
                d.add_text(feld, str(w).lower())
    for feld in ZAHLEN:
        d.add_integer(feld, int(werte.get(feld) or 0))
    d.add_bytes("daten", json.dumps(werte["daten"], ensure_ascii=False).encode())
    return d


# ---------------------------------------------------------------- Abfragen

def mindestens(angabe, anzahl):
    """ES minimum_should_match ('60%', '-34%') -> Anzahl."""
    prozent = int(angabe.strip("%"))
    if prozent < 0:
        return anzahl - math.floor(anzahl * -prozent / 100)
    return max(1, math.floor(anzahl * prozent / 100))


def begriffe(text):
    """Suchbegriffe ohne Füll- und Fragewörter (zählen sonst bei der 60-%-Regel mit)."""
    roh = [w.strip(".,;:!?()\"'„“") for w in text.split()]
    inhalt = [w for w in roh if w and w.lower() not in STOPP]
    return inhalt or [w for w in roh if w]


class Abfrage:
    """Baut Tantivy-Abfragen für ein Schema."""

    def __init__(self, index, synonyme=None, gewichte=None):
        self.schema = index.schema
        self.synonyme = synonyme or {}
        self.gewichte = {f: g for f, (_, g) in TEXTFELDER.items()} | (gewichte or {})

    def term(self, feld, wert):
        return tantivy.Query.term_query(self.schema, feld, wert)

    def soll(self, qs, mindest=None):
        return tantivy.Query.boolean_query([(tantivy.Occur.Should, q) for q in qs], mindest)

    def feld(self, feld, text, msm=None):
        terme = list(dict.fromkeys(t for t, _ in zerlegen(text, TEXTFELDER[feld][0])))
        if not terme:
            return None
        if len(terme) == 1:
            return self.term(feld, terme[0])
        return self.soll([self.term(feld, t) for t in terme], mindestens(msm, len(terme)) if msm else None)

    def phrase(self, feld, text, slop=0, boost=1.0):
        terme = [t for t, _ in zerlegen(text, TEXTFELDER[feld][0])]
        if not terme:
            return None
        q = self.term(feld, terme[0]) if len(terme) == 1 else \
            tantivy.Query.phrase_query(self.schema, feld, terme, slop)
        return q if math.isclose(boost, 1.0) else tantivy.Query.boost_query(q, boost)

    def _alle_felder(self, text):
        teile = []
        for f, gewicht in self.gewichte.items():
            if gewicht <= 0:
                continue
            q = self.feld(f, text, "-34%")
            if q is not None:
                teile.append(tantivy.Query.boost_query(q, gewicht))
        return self.soll(teile) if teile else None

    def _platz(self, wort):
        alternativen = [wort] + self.synonyme.get(wort.lower(), [])
        qs = [q for q in (self._alle_felder(a) for a in alternativen) if q is not None]
        if not qs:
            return None
        return qs[0] if len(qs) == 1 else tantivy.Query.disjunction_max_query(qs)

    def filter(self, filter_):
        """{feld: wert oder [werte]} -> Must-Teile ohne Punkte."""
        teile = []
        for feld, wert in (filter_ or {}).items():
            werte = wert if isinstance(wert, (list, tuple, set)) else [wert]
            werte = [str(w).lower() for w in werte if w not in (None, "")]
            if werte:
                q = self.soll([self.term(feld, w) for w in werte], 1)
                teile.append((tantivy.Occur.Must, tantivy.Query.const_score_query(q, 0.0)))
        return teile

    def suche(self, text, filter_=None, nummern=()):
        worte = begriffe(text)
        plaetze = [q for q in (self._platz(w) for w in worte) if q is not None]
        teile = self.filter(filter_)
        if plaetze:
            teile.append((tantivy.Occur.Must, self.soll(plaetze, mindestens("60%", len(plaetze)))))
            kern = " ".join(worte)
            extra = [self.phrase("text", ref, 0, 6.0) for ref in VERWEIS.findall(text)]
            extra.append(self.phrase("text", kern, 3, 3.0))
            titel = self.feld("titel", kern, "60%")
            if titel is not None:
                extra.append(tantivy.Query.boost_query(titel, TITEL_BOOST))
            extra += [tantivy.Query.boost_query(self.term("nummern", n.lower()), NUMMER_BOOST) for n in nummern]
            teile += [(tantivy.Occur.Should, q) for q in extra if q is not None]
        elif nummern:
            teile.append((tantivy.Occur.Must, self.soll([self.term("nummern", n.lower()) for n in nummern], 1)))
        if not teile:
            return tantivy.Query.all_query()
        return tantivy.Query.boolean_query(teile)


def faktor(meta, daten):
    """Gewichte nach Stand/Art (wie function_score mit score_mode first) und Inhaltsverzeichnis (boosting)."""
    wert = 1.0
    if meta.get("stand") in STAND_GEWICHT:
        wert = STAND_GEWICHT[meta["stand"]]
    elif meta.get("dokumentart") in ART_GEWICHT:
        wert = ART_GEWICHT[meta["dokumentart"]]
    if daten.get("verzeichnis"):
        wert *= VERZEICHNIS_GEWICHT
    return wert


def markieren(text, terme, laenge=220):
    """Ausschnitt mit den meisten Suchbegriffen, Treffer in <em>."""
    fund = [a for w, a, _ in woerter_mit_lage(text) if stamm(w.lower()) in terme]
    if not fund:
        return text[:laenge]
    start = max(fund, key=lambda a: sum(1 for x in fund if a <= x < a + laenge))
    start = max(0, text.rfind(" ", 0, max(0, start - 20)) + 1)
    stueck, aus, bis = text[start:start + laenge], [], 0
    for w, a, e in woerter_mit_lage(stueck):
        if stamm(w.lower()) in terme:
            aus += [stueck[bis:a], f"<em>{w}</em>"]
            bis = e
    return "".join(aus) + stueck[bis:]


def suchterme(text):
    """Stämme der Suchwörter ohne Füllwörter (für die Markierung im Auszug)."""
    roh = " ".join(w for w in woerter(text) if w.lower() not in STOPP)
    return {t for t, _ in zerlegen(roh, "stamm")}


class Index:
    """Lesender Zugriff auf einen Index-Ordner."""

    def __init__(self, ordner, synonyme=None, gewichte=None):
        self.ordner = Path(ordner)
        self.tantivy = tantivy.Index(schema(), path=str(self.ordner), reuse=True)
        self.abfrage = Abfrage(self.tantivy, synonyme, gewichte)

    def neu_laden(self):
        self.tantivy.reload()

    def anzahl(self):
        return self.tantivy.searcher().num_docs

    def roh(self, query, grenze):
        s = self.tantivy.searcher()
        ergebnis = s.search(query, limit=grenze, count=True)
        return [(wert, json.loads(s.doc(adr)["daten"][0])) for wert, adr in ergebnis.hits], ergebnis.count

    def suchen(self, text, filter_=None, nummern=(), grenze=200):
        return self.roh(self.abfrage.suche(text, filter_, nummern), grenze)

    def abschnitte(self, dok, seite=None):
        """Alle Abschnitte eines Dokuments (optional nur einer Seite) in Textreihenfolge."""
        teile = [(tantivy.Occur.Must, self.abfrage.term("dok", dok.lower()))]
        if seite is not None:
            teile.append((tantivy.Occur.Must, tantivy.Query.range_query(
                self.schema(), "seite", tantivy.FieldType.Integer, int(seite), int(seite))))
        treffer, _ = self.roh(tantivy.Query.boolean_query(teile), 5000)
        return sorted((d for _, d in treffer), key=lambda d: d["abschnitt"])

    def schema(self):
        return self.tantivy.schema

    def phrase_in(self, dok, text, grenze=40):
        q = self.abfrage.phrase("text", text)
        if q is None:
            return []
        teile = [(tantivy.Occur.Must, self.abfrage.term("dok", dok.lower())), (tantivy.Occur.Must, q)]
        treffer, _ = self.roh(tantivy.Query.boolean_query(teile), grenze)
        return sorted((d for _, d in treffer), key=lambda d: (d["seite"], d["abschnitt"]))


class Schreiber:
    """Schreibzugriff; löscht und ergänzt je Dokument (Feld dok)."""

    def __init__(self, ordner, faeden=1, heap_mb=40):
        Path(ordner).mkdir(parents=True, exist_ok=True)
        self.index = tantivy.Index(schema(), path=str(ordner), reuse=True)
        faeden = max(1, faeden)
        heap = max(heap_mb * 2**20, faeden * 16 * 2**20)
        self.writer = self.index.writer(heap_size=heap, num_threads=faeden)

    def loeschen(self, dok):
        self.writer.delete_documents_by_term("dok", dok.lower())

    def hinzufuegen(self, werte):
        self.writer.add_document(dokument(werte))

    def festschreiben(self):
        self.writer.commit()

    def schliessen(self):
        self.writer.commit()
        self.writer.wait_merging_threads()

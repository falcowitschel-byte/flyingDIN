# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Aufbau und Nachführung des Index. Nur Geändertes wird neu gelesen (Größe, Änderungszeit, Prüfsumme).

Ablage im Datenordner: aktuell (Name des gültigen Stands), stand-N/index (Tantivy), stand-N/zustand.sqlite.
Ein Neubau entsteht in einem neuen stand-N und wird erst am Ende umgeschaltet; Suchen laufen bis dahin auf dem
alten Stand weiter. Die Nachführung schreibt in den gültigen Stand (Tantivy-Commit ist atomar).
"""
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path, PurePosixPath

from . import index as idx
from . import leistung, metadaten, profil, text, zerlegung
from .nummern import finden, muster_mit
from .profil import Aktenverzeichnis
from .quellen import NormenAdapter, quelle_fuer
from .verknuepfung import verknuepfen, verweise_finden
from .zustand import DATEINAME as ZUSTAND_DATEI, Zustand

FESTSCHREIBEN_ALLE = 400  # Dokumente
FESTSCHREIBEN_SEKUNDEN = 120


class Belegt(RuntimeError):
    """Ein anderer Aufbau läuft."""


def _lebt(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - fremder Prozess
        return True
    except OSError:  # pragma: no cover - Windows: kein Signal 0
        return True
    return True


class Sperre:
    def __init__(self, ordner):
        self.datei = Path(ordner) / "aufbau.sperre"

    def __enter__(self):
        if self.datei.exists():
            inhalt = self.datei.read_text().strip()
            if inhalt.isdigit() and _lebt(int(inhalt)) and int(inhalt) != os.getpid():
                raise Belegt(f"Aufbau läuft bereits (Prozess {inhalt})")
        self.datei.write_text(str(os.getpid()))
        return self

    def __exit__(self, *_):
        self.datei.unlink(missing_ok=True)


# ---------------------------------------------------------------- Stände

def aktueller_stand(datenordner):
    zeiger = Path(datenordner) / "aktuell"
    if not zeiger.exists():
        return None
    ordner = Path(datenordner) / zeiger.read_text().strip()
    return ordner if (ordner / "index" / "meta.json").exists() and (ordner / ZUSTAND_DATEI).exists() else None


def _neuer_stand(datenordner):
    nummern = [int(m.group(1)) for p in Path(datenordner).glob("stand-*") if (m := re.match(r"stand-(\d+)$", p.name))]
    ordner = Path(datenordner) / f"stand-{max(nummern, default=0) + 1}"
    ordner.mkdir(mode=0o700, parents=True)  # Inhalte nur für den Eigentümer
    return ordner


def _umschalten(datenordner, ordner):
    zeiger = Path(datenordner) / "aktuell"
    neu = zeiger.with_suffix(".neu")
    neu.write_text(ordner.name)
    os.replace(neu, zeiger)
    aufraeumen(datenordner)


def aufraeumen(datenordner):
    """Alte Stände löschen (unter Windows evtl. noch geöffnet: dann beim nächsten Mal)."""
    gueltig = aktueller_stand(datenordner)
    for alt in Path(datenordner).glob("stand-*"):
        if gueltig is None or alt.resolve() != gueltig.resolve():
            shutil.rmtree(alt, ignore_errors=True)


# ---------------------------------------------------------------- Verarbeitung eines Dokuments

class Verarbeiter:
    def __init__(self, konfig, sammlung):
        self.konfig, self.sammlung = konfig, sammlung
        self.muster = muster_mit(konfig.nummernmuster)
        self.korrekturen = metadaten.korrekturen_laden(sammlung.korrekturen)
        self.akten = None
        if sammlung.aktenverzeichnis and Path(sammlung.aktenverzeichnis["datei"]).exists():
            a = sammlung.aktenverzeichnis
            self.akten = Aktenverzeichnis(a["datei"], sammlung.pfade[0] if sammlung.pfade else "",
                                          a["ordner_spalte"], a["nummer_spalte"], a["felder"], a["trennzeichen"])
        self.ki = profil.ki_begriffe(Path(konfig.datenordner) / "ki" / "begriffe.jsonl") if konfig.ki_begriffe else {}
        self.ocr = None
        if konfig.ocr:
            from . import ocr
            self.ocr = ocr
        self.ocr_faeden = 1

    def inhalt(self, eintrag, quelle):
        if self.sammlung.art == "paperless":
            return quelle.lesen(eintrag)
        if eintrag.endung not in self.konfig.text_endungen or eintrag.groesse > self.konfig.max_datei_mb * 2**20:
            inhalt = text.Inhalt()
        else:
            inhalt = text.lesen(eintrag.pfad, eintrag.endung, self.konfig.max_zeichen)
        if self.ocr and eintrag.groesse <= self.konfig.max_datei_mb * 2**20:
            inhalt = self.ocr.lesen(eintrag.pfad, eintrag.endung, self.konfig.max_zeichen, inhalt,
                                         self.ocr_faeden) or inhalt
        return inhalt

    def dokument(self, nr, eintrag, inhalt):
        """-> (meta, abschnitte für den Index, nummern, verweise)"""
        rel = eintrag.rel
        akte = self.akten.fuer(rel) if self.akten else None
        werte = akte["werte"] if akte else None
        teile = text.abschnitte(inhalt.seiten, self.sammlung.abschnitt_zeichen or self.konfig.abschnitt_zeichen) \
            or [(0, "")]  # ohne Text: über Name, Ordner und Profil findbar
        erste = next((t for _, t in inhalt.seiten if t), "")
        volltext = "\n".join(t for _, t in inhalt.seiten)
        kopfzeilen = "\n".join(t[:120] for _, t in inhalt.seiten[1:5])
        meta = metadaten.erkennen(rel, erste[:3000], volltext[:20000], akte is not None, kopfzeilen,
                                  normen=self.konfig.an("normen"))
        meta = metadaten.korrigieren(rel, meta, self.korrekturen)
        titel = self._titel(meta, inhalt, rel)
        datum = inhalt.datum or text.datum_aus_name(PurePosixPath(rel).name) or text.datum_aus_zeit(eintrag.mtime)
        nummern = self._nummern(rel, volltext, werte, meta)
        verweise = []
        if self.konfig.an("verknuepfungen"):
            eigene = (meta["kern"], meta["teil"]) if meta.get("kern") else None
            verweise = verweise_finden(volltext, eigene)
        profiltext = profil.erstellen(meta | {"titel": titel}, rel, [t for _, t in teile], inhalt.ueberschriften,
                                      werte, self.ki.get(eintrag.schluessel, ""))
        meta.update(sammlung=self.sammlung.name, pfad=eintrag.pfad, rel=rel, groesse=eintrag.groesse,
                    mtime=eintrag.mtime, endung=eintrag.endung, klasse=self.sammlung.klasse_fuer(rel), titel=titel,
                    datum=datum, seiten=max((s for s, _ in inhalt.seiten), default=0), abschnitte=len(teile),
                    akte=werte, fehler=inhalt.fehler)
        bezeichnung, titeltext, pfadtext = self._indexfelder(meta, rel, titel, erste, werte)
        gemeinsam = {"bezeichnung": bezeichnung, "titel": titeltext, "pfad": pfadtext, "profil": profiltext,
                     "dok": str(nr), "sammlung": self.sammlung.name, "dokumentart": meta["dokumentart"],
                     "klasse": meta["klasse"], "endung": eintrag.endung, "nummern": [n for n, _ in nummern],
                     "kern": meta.get("kern"), "teil": meta.get("teil"), "datum": datum}
        abschnitte = [gemeinsam | {"text": inhalt_text, "seite": seite, "abschnitt": i,
                                   "daten": {"dok": nr, "seite": seite, "abschnitt": i, "text": inhalt_text,
                                             "verzeichnis": profil.ist_verzeichnis(inhalt_text)}}
                      for i, (seite, inhalt_text) in enumerate(teile)]
        return meta, abschnitte, sorted(nummern), verweise

    @staticmethod
    def _titel(meta, inhalt, rel):
        if meta.get("kern") and not meta.get("titel"):
            return meta["bezeichnung"]
        return (meta.get("titel") or (inhalt.titel if text.titel_brauchbar(inhalt.titel) else "")
                or PurePosixPath(rel).stem.replace("_", " "))

    def _nummern(self, rel, volltext, werte, meta):
        nummern = finden(" ".join([rel.replace("_", " "), volltext]), self.muster)
        if werte:
            nummern |= finden(" ".join(werte.values()), self.muster)
        if meta.get("kern"):
            nummern.add((meta["bezeichnung"], "Norm"))
        return nummern

    def _indexfelder(self, meta, rel, titel, erste, werte):
        """-> (bezeichnung, titeltext, pfadtext) für die Felder des Index"""
        pfad = PurePosixPath(rel)
        name = pfad.stem.replace("_", " ")
        if werte:
            bezeichnung = werte.get(self.akten.nummer_spalte, "")
        else:
            bezeichnung = meta.get("bezeichnung") if meta.get("kern") or meta.get("kurzname") else ""
        pfadtext = (str(pfad.parent).replace("_", " ") + " " + name).strip(". ")
        if meta["dokumentart"] in metadaten.NORM_ARTEN:  # wie Normensuche: Ordner, Dateiname, Deckblatt
            titeltext = f"{pfad.parent.name} {name} {erste[:500]}".replace("_", " ")
        else:
            titeltext = f"{titel} {name}" if titel != name else name
        return bezeichnung, titeltext, pfadtext

    def akten_eintraege(self):
        """Ein Eintrag je Akte (Ordner) aus dem Aktenverzeichnis: findbar über Nummer, Objekt, Kunde, Leistung."""
        if not self.akten:
            return []
        wurzel = Path(self.sammlung.pfade[0])
        aus = []
        for z in self.akten.zeilen:
            nummer = z["werte"].get(self.akten.nummer_spalte) or z["ordner"]
            aus.append((f"{self.sammlung.name}:akte:{nummer}", z, str(wurzel / z["ordner"])))
        return aus

    def akte_dokument(self, nr, zeile, pfad):
        klartext = self.akten.klartext(zeile)
        rel = zeile["ordner"] + "/"
        nummer = zeile["werte"].get(self.akten.nummer_spalte, "")
        nummern = finden(klartext + " " + rel.replace("_", " "), self.muster)
        name = PurePosixPath(zeile["ordner"]).name.replace("_", " ")
        meta = {"dokumentart": "Akte", "bezeichnung": nummer, "nummer": nummer, "kern": "", "teil": "", "zusatz": "",
                "ausgabe": "", "ausgabe_quelle": "", "kurzname": "", "sammlung": self.sammlung.name, "pfad": pfad,
                "rel": rel, "groesse": len(klartext), "mtime": 0, "endung": "akte",
                "klasse": self.sammlung.klasse_fuer(rel), "titel": klartext[:200], "datum": 0, "seiten": 0,
                "abschnitte": 1, "akte": zeile["werte"], "fehler": ""}
        profiltext = profil.erstellen(meta, rel + "akte", [], (), zeile["werte"])
        abschnitt = {"text": klartext, "bezeichnung": nummer, "titel": klartext, "pfad": rel.replace("/", " / ")
                     .replace("_", " ") + " " + name, "profil": profiltext, "dok": str(nr),
                     "sammlung": self.sammlung.name, "dokumentart": "Akte", "klasse": meta["klasse"], "endung": "akte",
                     "nummern": [n for n, _ in nummern], "datum": 0, "seite": 0, "abschnitt": 0,
                     "daten": {"dok": nr, "seite": 0, "abschnitt": 0, "text": klartext, "verzeichnis": False}}
        register = [{"nummer": n, "art": a, "klartext": klartext if a == "BV" or n == nummer else "", "pfad": pfad}
                    for n, a in nummern]
        return meta, [abschnitt], sorted(nummern), register


# ---------------------------------------------------------------- Aufbau

class Aufbau:
    def __init__(self, konfig, melden=None, modus=None):
        self.konfig = konfig
        self.melden = melden or (lambda _text: None)
        leistung.einstellen(konfig)
        zerlegung.einstellen(konfig.teilwoerter)
        self.modus = modus or leistung.modus()
        self.zahlen = {"neu": 0, "geaendert": 0, "unveraendert": 0, "entfernt": 0, "fehler": 0, "abschnitte": 0}

    def ausfuehren(self, neu=False, nur=None):
        ordner = Path(self.konfig.datenordner)
        t0 = time.monotonic()
        with Sperre(ordner):
            stand = aktueller_stand(ordner)
            umschalten = neu or stand is None
            if not umschalten:
                z = Zustand(stand / ZUSTAND_DATEI)
                if z.meta("schema") != idx.SCHEMA_VERSION:
                    umschalten = True
                z.schliessen()
            if umschalten:
                stand = _neuer_stand(ordner)
            self._drosseln()
            zustand = Zustand(stand / ZUSTAND_DATEI)
            aufbau = self.modus["aufbau"]
            schreiber = idx.Schreiber(stand / "index", aufbau["faeden"], aufbau["heap_mb"])
            try:
                for sammlung in self.konfig.sammlungen:
                    if nur and sammlung.name not in nur:
                        continue
                    self._sammlung(sammlung, zustand, schreiber)
                schreiber.schliessen()
                zustand.meta_setzen("schema", idx.SCHEMA_VERSION)
                zustand.festschreiben()
                self.melden("Verknüpfungen und Register …")
                verknuepfen(zustand, verweise=self.konfig.an("verknuepfungen"),
                            register=self.konfig.an("vervollstaendigung"))
                zustand.meta_setzen("letzter_aufbau", time.time())
                zustand.meta_setzen("pruefung", {"zeit": time.time(), "ausstehend": 0, "neu": 0, "geaendert": 0,
                                                 "entfernt": 0})
                zustand.festschreiben()
            finally:
                zustand.schliessen()
            if umschalten:
                _umschalten(ordner, stand)
        self.zahlen["sekunden"] = round(time.monotonic() - t0, 1)
        return self.zahlen

    def _drosseln(self):
        if self.modus["modus"] != leistung.SPARSAM:
            return
        if hasattr(os, "nice"):
            try:
                os.nice(10)
            except OSError:  # pragma: no cover
                pass

    def _sammlung(self, sammlung, zustand, schreiber):
        quelle = quelle_fuer(sammlung, self.konfig)
        if isinstance(quelle, NormenAdapter):
            zustand.register_extra_setzen(sammlung.name, quelle.register())
            return
        verarbeiter = Verarbeiter(self.konfig, sammlung)
        verarbeiter.ocr_faeden = self.modus["aufbau"]["faeden"]
        bekannt = zustand.bekannt(sammlung.name)
        gesehen = set()
        letzter, seit = time.monotonic(), 0
        pause = self.modus["aufbau"]["pause_ms"] / 1000
        for eintrag in quelle.eintraege():
            gesehen.add(eintrag.schluessel)
            if self._einlesen(eintrag, bekannt.get(eintrag.schluessel), quelle, verarbeiter, zustand, schreiber):
                seit += 1
                if pause:
                    time.sleep(pause)
            if seit >= FESTSCHREIBEN_ALLE or time.monotonic() - letzter > FESTSCHREIBEN_SEKUNDEN:
                schreiber.festschreiben()
                zustand.festschreiben()
                self.melden(f"{sammlung.name}: {self.zahlen['neu'] + self.zahlen['geaendert']} gelesen")
                letzter, seit = time.monotonic(), 0
        self._akten(verarbeiter, bekannt, gesehen, zustand, schreiber)
        for schluessel in set(bekannt) - gesehen:
            schreiber.loeschen(str(bekannt[schluessel][0]))
            zustand.entfernen(bekannt[schluessel][0])
            self.zahlen["entfernt"] += 1
        schreiber.festschreiben()
        zustand.festschreiben()

    def _akten(self, verarbeiter, bekannt, gesehen, zustand, schreiber):
        """Ein Dokument je Akte; neu geschrieben nur, wenn sich die Zeile im Aktenverzeichnis geändert hat."""
        name, register = verarbeiter.sammlung.name, []
        for schluessel, zeile, pfad in verarbeiter.akten_eintraege():
            gesehen.add(schluessel)
            alt = bekannt.get(schluessel)
            summe = hashlib.sha256(json.dumps(zeile, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            nr = alt[0] if alt else zustand.nummer_fuer(schluessel, name)
            meta, abschnitte, nummern, reg = verarbeiter.akte_dokument(nr, zeile, pfad)
            register += [r for r in reg if r["klartext"]]
            if not alt or alt[3] != summe:
                meta["pruefsumme"] = summe
                self._schreiben(nr, meta, abschnitte, nummern, [], zustand, schreiber, alt is None)
        zustand.register_extra_setzen(name, register)

    def _einlesen(self, eintrag, alt, quelle, verarbeiter, zustand, schreiber):
        if alt and alt[1] == eintrag.groesse and alt[2] == eintrag.mtime:
            self.zahlen["unveraendert"] += 1
            return False
        try:
            summe = quelle.pruefsumme(eintrag)
        except OSError:
            self.zahlen["fehler"] += 1
            return False
        if alt and alt[3] == summe:
            zustand.zeit_setzen(alt[0], eintrag.groesse, eintrag.mtime)
            self.zahlen["unveraendert"] += 1
            return False
        nr = alt[0] if alt else zustand.nummer_fuer(eintrag.schluessel, verarbeiter.sammlung.name)
        inhalt = verarbeiter.inhalt(eintrag, quelle)
        if inhalt.fehler and not inhalt.zeichen():
            self.zahlen["fehler"] += 1
        meta, abschnitte, nummern, verweise = verarbeiter.dokument(nr, eintrag, inhalt)
        meta["pruefsumme"] = summe
        self._schreiben(nr, meta, abschnitte, nummern, verweise, zustand, schreiber, alt is None)
        text.speicher_freigeben()
        return True

    def _schreiben(self, nr, meta, abschnitte, nummern, verweise, zustand, schreiber, neu):
        schreiber.loeschen(str(nr))
        for a in abschnitte:
            schreiber.hinzufuegen(a)
        zustand.speichern(nr, meta, nummern, verweise)
        self.zahlen["neu" if neu else "geaendert"] += 1
        self.zahlen["abschnitte"] += len(abschnitte)


# ---------------------------------------------------------------- Prüfung ohne Lesen

def pruefen(konfig):
    """Zählt neue, geänderte und entfernte Dateien (nur Größe/Änderungszeit, ohne Lesen) und merkt sich das."""
    stand = aktueller_stand(konfig.datenordner)
    if stand is None:
        return None
    zustand = Zustand(stand / ZUSTAND_DATEI)
    try:
        neu = geaendert = entfernt = 0
        for sammlung in konfig.sammlungen:
            if sammlung.art != "ordner":
                continue
            bekannt = zustand.bekannt(sammlung.name)
            gesehen = set()
            for e in quelle_fuer(sammlung, konfig).eintraege():
                gesehen.add(e.schluessel)
                alt = bekannt.get(e.schluessel)
                if alt is None:
                    neu += 1
                elif alt[1] != e.groesse or alt[2] != e.mtime:
                    geaendert += 1
            entfernt += sum(1 for s in bekannt if s not in gesehen and ":akte:" not in s)
        ergebnis = {"zeit": time.time(), "neu": neu, "geaendert": geaendert, "entfernt": entfernt,
                    "ausstehend": neu + geaendert + entfernt}
        zustand.meta_setzen("pruefung", ergebnis)
        zustand.festschreiben()
        return ergebnis
    finally:
        zustand.schliessen()

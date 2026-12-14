# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Suchdienst für CLI, MCP und Oberfläche: suchen, vervollständigen, lesen, verknüpfung, status.

Jede Antwort trägt modus und hinweis (Leistungsmodus) sowie stand (fehlender oder veralteter Index:
„Datenbank vorbereiten …“).
"""
import json
import threading
import time
from pathlib import Path

from . import aufbau, index as idx, ki, leistung, rerank, zerlegung
from .nummern import Eintrag, Register, finden, muster_mit
from .quellen import NormenAdapter
from .verknuepfung import Netz
from .zustand import DATEINAME as ZUSTAND_DATEI, Zustand

JE_DOKUMENT = 3
VORAB = 40  # so viele Abschnitte werden nach den Gewichten zu Dokumenten gebündelt
VERALTET_STUNDEN = 24
BEFEHL_AUFBAU = "dokumentensuche aufbauen"


def _gleiche_ausgabe(treffer, dok):
    if treffer is not None and f"D{dok}" not in treffer.setdefault("gleiche_ausgabe_auch", []):
        treffer["gleiche_ausgabe_auch"].append(f"D{dok}")


def _abschnitt_dazu(treffer, daten):
    if len(treffer["abschnitte"]) < JE_DOKUMENT:
        treffer["abschnitte"].append(daten["abschnitt"])
        if daten["seite"] and daten["seite"] not in treffer["seiten"]:
            treffer["seiten"].append(daten["seite"])


class Dienst:
    def __init__(self, konfig):
        self.konfig = konfig
        leistung.einstellen(konfig)
        zerlegung.einstellen(konfig.teilwoerter)
        self._sperre = threading.RLock()
        self._kennung = None
        self.index = self.zustand = self.netz = self.register = None
        self.synonyme = self._synonyme()
        self.gewichte = {"profil": konfig.profil_gewicht}
        self.adapter = {s.name: NormenAdapter(s) for s in konfig.sammlungen if s.art == "normen"}
        self.muster = muster_mit(konfig.nummernmuster)

    def _synonyme(self):
        """Mitgelieferte Grundliste, eigene Datei und von Hand bestätigte KI-Vorschläge (Baustein synonyme)."""
        if not self.konfig.an("synonyme"):
            return {}
        return idx.synonyme_laden(idx.VORGABE_SYNONYME, self.konfig.synonyme,
                                  gruppen=ki.bestaetigte_gruppen(self._synonymdatei()))

    def _synonymdatei(self):
        return Path(self.konfig.datenordner) / "ki" / "synonyme.toml"

    def synonymvorschlaege(self):
        return ki.synonyme_laden(self._synonymdatei())

    def synonym_entscheiden(self, nr, entscheidung):
        gruppen = ki.entscheiden(self._synonymdatei(), nr, entscheidung)
        self.synonyme = self._synonyme()
        with self._sperre:
            if self.index is not None:
                self.index.abfrage.synonyme = self.synonyme
        return gruppen

    def suchvorschlaege(self, antwort):
        return ki.suchvorschlaege(self.konfig, antwort["frage"], antwort["treffer"])

    # -- Laden
    def _kennung_lesen(self):
        stand = aufbau.aktueller_stand(self.konfig.datenordner)
        if stand is None:
            return None, None
        meta = stand / "index" / "meta.json"
        return stand, (str(stand), meta.stat().st_mtime_ns)

    def laden(self):
        """Index, Zustand, Netz und Register laden bzw. nach einem Aufbau neu laden."""
        with self._sperre:
            stand, kennung = self._kennung_lesen()
            if kennung == self._kennung:
                return self.index is not None
            if self.zustand:
                self.zustand.schliessen()
            self.index = self.zustand = self.netz = self.register = None
            self._kennung = kennung
            if stand is None:
                return False
            self.index = idx.Index(stand / "index", self.synonyme, self.gewichte)
            self.zustand = Zustand(stand / ZUSTAND_DATEI)
            dokumente = self.zustand.dokumente()
            verweise = self.zustand.db.execute("SELECT von, nach, art, anzahl FROM verweise").fetchall()
            self.netz = Netz(dokumente, verweise)
            self.register = self._register()
            return True

    def _register(self):
        if not self.konfig.an("vervollstaendigung"):
            return Register(())
        return Register(Eintrag(z["nummer"], z["art"], z["klartext"], z["pfad"] or "", z["anzahl"] or 0,
                                z["sammlung"] or "") for z in self.zustand.db.execute("SELECT * FROM register"))

    # -- Stand
    def stand(self):
        bereit = self.laden()
        if not bereit:
            return {"bereit": False, "hinweis": f"Datenbank vorbereiten: noch kein Index, `{BEFEHL_AUFBAU}`"}
        pruefung = self.zustand.meta("pruefung") or {}
        letzter = self.zustand.meta("letzter_aufbau") or 0
        aus = {"bereit": True, "letzter_aufbau": _zeit(letzter), "letzte_pruefung": _zeit(pruefung.get("zeit"))}
        if pruefung.get("ausstehend"):
            aus["hinweis"] = (f"Datenbank vorbereiten: {pruefung['ausstehend']} neue oder geänderte Dateien, "
                              f"`{BEFEHL_AUFBAU}`")
        elif self._ki_neuer(letzter):
            aus["hinweis"] = f"Datenbank vorbereiten: neue KI-Begriffe, `{BEFEHL_AUFBAU} --neu`"
        elif time.time() - max(letzter, pruefung.get("zeit") or 0) > VERALTET_STUNDEN * 3600:
            aus["hinweis"] = f"Stand ungeprüft seit über {VERALTET_STUNDEN} h: `dokumentensuche status` prüft"
        return aus

    def _ki_neuer(self, letzter):
        datei = Path(self.konfig.datenordner) / "ki" / "begriffe.jsonl"
        return self.konfig.ki_begriffe and datei.exists() and datei.stat().st_mtime > letzter

    def _rahmen(self, inhalt, t0, modus=None):
        modus = modus or leistung.modus()
        stand = self.stand()
        return inhalt | {"modus": modus["modus"], "hinweis": modus["hinweis"], "stand": stand,
                         "dauer_ms": round((time.perf_counter() - t0) * 1000, 1)}

    # -- Suchen
    def suchen(self, text, sammlung=None, dokumentart=None, klasse=None, anzahl=10, vorausschau=True,
               genau=None):
        t0 = time.perf_counter()
        text = (text or "").strip()
        if not text or len(text) > 400 or not 1 <= anzahl <= 50:
            raise ValueError("Suchtext mit 1–400 Zeichen und 1–50 Treffer angeben")
        modus = leistung.modus()
        genau = modus["reranker_erlaubt"] if genau is None else genau
        genau = genau and self.konfig.an("reranker")
        vorausschau = vorausschau and self.konfig.an("verknuepfungen")
        treffer, gesamt, nachsortiert = [], 0, False
        if self.laden():
            treffer, gesamt, nachsortiert = self._lokal(text, sammlung, dokumentart, klasse, anzahl, vorausschau,
                                                        genau, modus)
        treffer = _mischen(treffer, self._adapter(text, sammlung, anzahl))
        ki.protokollieren(self.konfig, text, treffer)
        hinweis = modus["hinweis"] if not genau or nachsortiert else modus["hinweis"].replace(
            "Nachsortierung erlaubt", "ohne Nachsortierung (kein Modell installiert)")
        return self._rahmen({"treffer": treffer[:anzahl], "gesamt": gesamt, "nachsortiert": nachsortiert,
                             "frage": text}, t0, modus | {"hinweis": hinweis})

    def _filter(self, sammlung, dokumentart, klasse):
        filter_ = {}
        if sammlung:
            filter_["sammlung"] = [s.strip() for s in sammlung.split(",")] if isinstance(sammlung, str) else sammlung
        if dokumentart:
            filter_["dokumentart"] = [d.strip() for d in dokumentart.split(",")]
        if klasse:
            filter_["klasse"] = klasse
        return filter_

    def _lokal(self, text, sammlung, dokumentart, klasse, anzahl, vorausschau, genau, modus):
        nummern = sorted({n for n, _ in finden(text, self.muster)})
        exakt = self.register.genau(text) if self.register else None
        if exakt and exakt.nummer not in nummern:
            nummern.append(exakt.nummer)
        roh, gesamt = self.index.suchen(text, self._filter(sammlung, dokumentart, klasse), nummern,
                                        max(200, VORAB * 5))
        abschnitte = []
        for wert, daten in roh:
            meta = self.netz.dok.get(daten["dok"])
            if meta is None:
                continue
            abschnitte.append({"wert": wert * idx.faktor(meta, daten), "dok": daten["dok"], "daten": daten,
                               "text": daten["text"], "titel": meta.get("bezeichnung") or meta.get("titel") or ""})
        abschnitte.sort(key=lambda a: (-a["wert"], a["dok"], a["daten"]["abschnitt"]))
        abschnitte = abschnitte[:max(VORAB, modus["kandidaten"])]
        nachsortiert = False
        if genau and self.reranker_ordner():
            abschnitte, nachsortiert = rerank.umordnen(text, abschnitte, self.reranker_ordner(),
                                                       modus["faeden"])
        return self._buendeln(text, abschnitte, anzahl, vorausschau), gesamt, nachsortiert

    def reranker_ordner(self):
        """Eingestellter Modellordner, sonst der von `zusatz reranker` (<Datenordner>/modelle/reranker)."""
        if self.konfig.reranker_ordner:
            return self.konfig.reranker_ordner
        ordner = Path(self.konfig.datenordner) / "modelle" / "reranker"
        return str(ordner) if (ordner / rerank.MODELL).exists() else ""

    def _gleich(self, nr):
        """Schlüssel für Dubletten: gleiche Datei (Prüfsumme) oder gleiche Ausgabe derselben Norm."""
        m = self.netz.dok[nr]
        if m.get("kern") and m.get("ausgabe"):
            return ("ausgabe", m["bezeichnung"], m["ausgabe"], m["dokumentart"], 0)
        if m.get("kern") and m.get("seiten"):  # Ausgabe unbekannt: gleiche Norm mit gleicher Seitenzahl = Kopie
            return ("ohne_ausgabe", m["bezeichnung"], "", m["dokumentart"], m["seiten"])
        return ("datei", m.get("pruefsumme") or nr, "", "", 0)

    def _buendeln(self, text, abschnitte, anzahl, vorausschau):
        terme = idx.suchterme(text)
        dokumente, erste = {}, {}
        for a in abschnitte:
            nr = erste.setdefault(self._gleich(a["dok"]), a["dok"])
            if nr != a["dok"]:
                _gleiche_ausgabe(dokumente.get(nr), a["dok"])
                continue
            if nr not in dokumente:
                if len(dokumente) >= anzahl:
                    continue
                dokumente[nr] = self._treffer(nr, a, terme, vorausschau)
            _abschnitt_dazu(dokumente[nr], a["daten"])
        return list(dokumente.values())

    def _treffer(self, nr, a, terme, vorausschau):
        m = self.netz.dok[nr]
        daten = a["daten"]
        t = {"quelle": f"D{nr}", "titel": m.get("titel") or "", "bezeichnung": m.get("bezeichnung") or "",
             "kern": m.get("kern") or "",
             "dokumentart": m.get("dokumentart"), "ausgabe": m.get("ausgabe") or "", "stand": m.get("stand") or "",
             "sammlung": m["sammlung"], "klasse": m.get("klasse"), "pfad": m.get("pfad") or "",
             "ordner": str(Path(m["pfad"]).parent) if m.get("pfad") and m.get("endung") != "akte" else m.get("pfad"),
             "seite": daten["seite"] or None, "seiten": [], "abschnitte": [],
             "auszug": idx.markieren(daten["text"], terme), "bewertung": round(a["wert"], 3),
             "hinweise": self._hinweise(m, daten)}
        if m.get("akte"):
            t["akte"] = m["akte"]
        if vorausschau:
            voraus = self.netz.vorausschau(m, daten["text"], daten["seite"], self.index)
            if voraus:
                t["vorausschau"] = voraus
        return t

    @staticmethod
    def _hinweise(m, daten):
        h = []
        if daten.get("verzeichnis"):
            h.append("Inhaltsverzeichnis, Fundstelle auf der genannten Seite öffnen")
        if m.get("stand") == "ersetzt":
            h.append("Neuere Ausgabe liegt in der Sammlung (siehe vorausschau)")
        if m.get("stand") == "Entwurf":
            h.append("Entwurf, nicht die gültige Fassung")
        if m.get("dokumentart") in ("Beiblatt", "Berichtigung", "Änderung", "Fachbeitrag"):
            h.append(f"{m['dokumentart']}, nicht die Norm selbst")
        if m.get("ausgabe_quelle") == "Deckblatt":
            h.append("Ausgabe automatisch vom Deckblatt gelesen, prüfen")
        if not daten.get("text"):
            h.append("Ohne Textebene (Scan oder Bild): nur über Namen und Ordner gefunden")
        if m.get("fehler"):
            h.append("Lesefehler: " + m["fehler"][:120])
        return h

    def _adapter(self, text, sammlung, anzahl):
        aus = []
        for name, adapter in self.adapter.items():
            if sammlung and name not in str(sammlung).split(","):
                continue
            try:
                aus += adapter.suchen(text, anzahl)
            except (OSError, ValueError, RuntimeError, ImportError) as fehler:
                aus.append({"quelle": "-", "sammlung": name, "titel": "Normensuche nicht erreichbar",
                            "hinweise": [str(fehler)[:200]]})
        return aus

    # -- Vervollständigen, lesen, verknüpfen
    def vervollstaendigen(self, text, anzahl=8):
        t0 = time.perf_counter()
        vorschlaege = []
        if self.laden() and text and text.strip():
            vorschlaege = [e.ausgabe() for e in self.register.vorschlaege(text[:80], anzahl)]
        return self._rahmen({"vorschlaege": vorschlaege}, t0)

    def _nr(self, quelle):
        roh = str(quelle).strip().upper().lstrip("D")
        if not roh.isdigit():
            raise ValueError("quelle als D123 angeben")
        if not self.laden() or int(roh) not in self.netz.dok:
            raise ValueError("Dokument nicht im Index")
        return int(roh)

    def lesen(self, quelle, seite=None):
        t0 = time.perf_counter()
        if str(quelle).upper().startswith("N") and self.adapter:
            adapter = next(iter(self.adapter.values()))
            return self._rahmen({"normen": adapter.seite(quelle.upper(), int(seite or 1))}, t0)
        nr = self._nr(quelle)
        m = self.netz.dok[nr]
        teile = self.index.abschnitte(str(nr), seite)
        if seite is not None and not teile:
            raise ValueError("Seite nicht im Index")
        kopf = {k: m.get(k) for k in ("titel", "bezeichnung", "dokumentart", "ausgabe", "stand", "sammlung",
                                      "klasse", "pfad", "seiten", "akte")}
        return self._rahmen(kopf | {"quelle": f"D{nr}", "seite": seite,
                                    "text": "\n\n".join(t["text"] for t in teile),
                                    "abschnitte": [{"abschnitt": t["abschnitt"], "seite": t["seite"]} for t in teile]},
                            t0)

    def verknuepfung(self, quelle, anzahl=15):
        t0 = time.perf_counter()
        if not self.konfig.an("verknuepfungen"):
            raise ValueError("Baustein verknuepfungen ist abgeschaltet")
        nr = self._nr(quelle)
        return self._rahmen(self.netz.verknuepfung(nr, anzahl), t0)

    def status(self, pruefen=False):
        t0 = time.perf_counter()
        if pruefen:
            aufbau.pruefen(self.konfig)
            self._kennung = None
        bereit = self.laden()
        inhalt = {"datenordner": str(self.konfig.datenordner),
                  "sammlungen": [{"name": s.name, "art": s.art, "klasse": s.klasse} for s in self.konfig.sammlungen]}
        if bereit:
            inhalt |= self.zustand.zahlen() | {"abschnitte_im_index": self.index.anzahl(),
                                               "register": len(self.register),
                                               "pruefung": self.zustand.meta("pruefung")}
        return self._rahmen(inhalt, t0)


def _mischen(eigene, fremde):
    """Treffer zweier Quellen abwechselnd nach Rang, damit beide sichtbar bleiben."""
    if not fremde:
        return eigene
    aus = []
    for i in range(max(len(eigene), len(fremde))):
        aus += eigene[i:i + 1] + fremde[i:i + 1]
    return aus


def _zeit(sekunden):
    if not sekunden:
        return None
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(sekunden))


def als_json(daten):
    return json.dumps(daten, ensure_ascii=False, indent=2)

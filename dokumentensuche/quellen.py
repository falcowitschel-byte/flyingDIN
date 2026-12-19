# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Quellen der Sammlungen: Ordner (Dateien), Paperless-ngx (nur lesend über die API) und der Pilot-Adapter
auf eine vorhandene Normensuche (flex.fundstellen). Quellen verändern nie etwas.
"""
import hashlib
import importlib.util
import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .text import Inhalt

SCHNELL_AB = 16 * 2**20  # größere Dateien: Prüfsumme aus Größe, Anfang und Ende (je 1 MB)


@dataclass
class Eintrag:
    schluessel: str  # eindeutig je Sammlung, z. B. ordner:0:Unterordner/datei.pdf
    rel: str  # Pfad relativ zur Sammlung (mit /)
    pfad: str  # absoluter Pfad oder URL zur Anzeige
    groesse: int
    mtime: float
    endung: str


def pruefsumme(pfad, groesse):
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        if groesse <= SCHNELL_AB:
            for block in iter(lambda: f.read(2**20), b""):
                h.update(block)
            return h.hexdigest()
        h.update(str(groesse).encode())
        h.update(f.read(2**20))
        f.seek(-2**20, os.SEEK_END)
        h.update(f.read(2**20))
    return "schnell:" + h.hexdigest()


class OrdnerQuelle:
    def __init__(self, sammlung, konfig):
        self.sammlung, self.konfig = sammlung, konfig

    def eintraege(self):
        for nr, wurzel in enumerate(self.sammlung.pfade):
            wurzel = Path(wurzel)
            if wurzel.is_dir():
                yield from self._ordner(nr, wurzel, wurzel)

    def _ordner(self, nr, wurzel, ordner):
        try:
            liste = sorted(os.scandir(ordner), key=lambda e: e.name)
        except OSError:
            return
        for e in liste:
            rel = Path(e.path).relative_to(wurzel).as_posix()
            if e.name.startswith((".", "~$")) or self.sammlung.ausgeschlossen(rel):
                continue  # versteckte Dateien/Ordner, Office-Sperrdateien, ausgeschlossene Ordner
            try:
                if e.is_dir(follow_symlinks=False):
                    yield from self._ordner(nr, wurzel, e.path)
                elif (eintrag := self._datei(nr, rel, e)) is not None:
                    yield eintrag
            except OSError:
                continue

    def _datei(self, nr, rel, e):
        if not e.is_file(follow_symlinks=False):
            return None
        endung = e.name.rsplit(".", 1)[-1].lower() if "." in e.name else ""
        if endung in self.konfig.ausschluss_endungen or e.name.lower() in ("desktop.ini", "thumbs.db"):
            return None
        stat = e.stat(follow_symlinks=False)
        return Eintrag(f"{self.sammlung.name}:{nr}:{rel}", rel, e.path, stat.st_size, stat.st_mtime, endung)

    def pruefsumme(self, eintrag):
        return pruefsumme(eintrag.pfad, eintrag.groesse)

    def lesen(self, eintrag):  # pragma: no cover - Ordner werden in aufbau über text.lesen gelesen
        raise NotImplementedError


def _wie_basis(url, basis):
    """Folgeseiten mit dem Schema der eingestellten Adresse (Paperless hinter einem Proxy meldet oft http)."""
    if not url:
        return url
    teile, basis_teile = urlsplit(url), urlsplit(basis)
    if (teile.scheme, basis_teile.scheme) == ("http", "https"):
        return urlunsplit(("https", *teile[1:]))
    return url


class PaperlessQuelle:
    """Paperless-ngx: nimmt den OCR-Text (content). Token nur aus einer Datei (token_datei)."""

    def __init__(self, sammlung, konfig, oeffnen=None):
        self.sammlung, self.konfig = sammlung, konfig
        self._oeffnen = oeffnen or urllib.request.urlopen
        self._token = None
        self._inhalt = {}

    def _kopf(self):
        if self._token is None:
            self._token = Path(self.sammlung.token_datei).read_text(encoding="utf-8").strip()
        return {"Authorization": f"Token {self._token}", "Accept": "application/json; version=5"}

    def _holen(self, url):
        if not url.startswith(self.sammlung.url + "/"):
            raise ValueError("Paperless-Antwort verweist auf fremde Adresse")
        anfrage = urllib.request.Request(url, headers=self._kopf())  # noqa: S310 - Adresse aus Konfiguration
        with self._oeffnen(anfrage, timeout=60) as antwort:  # nosec B310 # nur unter der Sammlungsadresse
            return json.loads(antwort.read().decode("utf-8"))

    def eintraege(self):
        felder = "id,title,content,created,modified,original_file_name"
        url = f"{self.sammlung.url}/api/documents/?page_size=100&ordering=id&fields={felder}"
        while url:
            seite = self._holen(url)
            for d in seite.get("results", []):
                zeit = datetime.fromisoformat(d["modified"].replace("Z", "+00:00")).timestamp()
                name = d.get("original_file_name") or f"{d['id']}.pdf"
                rel = f"{d['id']}/{name}"
                inhalt = d.get("content") or ""
                self._inhalt[str(d["id"])] = (d.get("title") or "", inhalt, d.get("created") or "")
                yield Eintrag(f"{self.sammlung.name}:{d['id']}", rel, f"{self.sammlung.url}/documents/{d['id']}/details",
                              len(inhalt.encode()), zeit, name.rsplit(".", 1)[-1].lower() if "." in name else "")
            url = seite.get("next")
            url = _wie_basis(url, self.sammlung.url)

    def pruefsumme(self, eintrag):
        titel, inhalt, _ = self._inhalt.get(eintrag.rel.split("/")[0], ("", "", ""))
        return hashlib.sha256((titel + "\n" + inhalt).encode()).hexdigest()

    def lesen(self, eintrag):
        titel, inhalt, erstellt = self._inhalt.get(eintrag.rel.split("/")[0], ("", "", ""))
        datum = int(erstellt[:10].replace("-", "")) if len(erstellt) >= 10 and erstellt[:4].isdigit() else 0
        # Paperless trennt Seiten mit Seitenvorschub (\f), wenn vorhanden
        seiten = [(i + 1, t) for i, t in enumerate(inhalt.split("\f"))] if "\f" in inhalt else [(0, inhalt)]
        return Inhalt(seiten=seiten, titel=titel, datum=datum)


class NormenAdapter:
    """Pilot: vorhandene Normensuche (Ordner mit normen/flex.py) direkt befragen. Das Paket braucht ihn nicht."""

    def __init__(self, sammlung):
        self.sammlung = sammlung
        self._flex = None

    def flex(self):
        if self._flex is None:
            pfad = Path(self.sammlung.ordner) / "normen" / "flex.py"
            sys.path.insert(0, str(pfad.parent))
            spec = importlib.util.spec_from_file_location("flex", pfad)
            modul = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modul)
            self._flex = modul
        return self._flex

    def suchen(self, frage, anzahl=5, genau=False):
        t0 = time.perf_counter()
        roh = self.flex().fundstellen(frage, anzahl=min(8, anzahl), genau=genau)
        return [{"quelle": f["quelle"], "titel": f["norm"], "bezeichnung": f["norm"], "ausgabe": f["ausgabe"],
                 "dokumentart": f["art"], "stand": f["stand"], "seite": f["seiten"][0] if f["seiten"] else None,
                 "auszug": f["auszug"], "hinweise": f["hinweise"], "vorausschau": f.get("vorausschau", []),
                 "sammlung": self.sammlung.name, "klasse": self.sammlung.klasse, "pfad": "",
                 "dauer_ms": round((time.perf_counter() - t0) * 1000)}
                for f in roh["fundstellen"]]

    def register(self):
        aus = []
        for d in self._katalog():
            klartext = f"{d['quelle']} – {d['bezeichnung']} ({d.get('ausgabe') or 'Ausgabe unbekannt'})"
            aus.append({"nummer": d["quelle"], "art": "Normquelle", "klartext": klartext, "pfad": d.get("pfad", "")})
        return aus

    def _katalog(self):
        datei = Path(self.sammlung.ordner) / "lokal" / "katalog.json"
        return json.loads(datei.read_text(encoding="utf-8")) if datei.exists() else []

    def seite(self, quelle, seite):
        return self.flex().seite(quelle, seite)


def quelle_fuer(sammlung, konfig):
    if sammlung.art == "paperless":
        return PaperlessQuelle(sammlung, konfig)
    if sammlung.art == "normen":
        return NormenAdapter(sammlung)
    return OrdnerQuelle(sammlung, konfig)


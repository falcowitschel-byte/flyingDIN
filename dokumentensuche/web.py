# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Kleine Weboberfläche: Suchfeld mit Vervollständigung beim Tippen, Treffer mit Pfad, Auszug und „Ordner
öffnen“, Filter nach Sammlung. Standardbibliothek, kein Framework.

Schutz: Vorgabe 127.0.0.1 mit fester Host-Prüfung (gegen DNS-Rebinding); andere Adresse und erlaubte Hosts
einstellbar (zugang.py), optional Zugriffstoken. Schreibende Aufrufe nur per POST mit passendem Origin,
Inhalts-Sicherheitsrichtlinie ohne fremde Quellen und ohne Inline-Skripte, Ausgabe nur als Text.
"""
import json
import os
import platform
import socket
import subprocess  # nosec B404 # nur Dateimanager des Systems mit festem Befehl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import aufbau, leistung, zugang
from .suche import Dienst

STATISCH = Path(__file__).resolve().parent / "web"
DATEIEN = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
           "/app.css": ("app.css", "text/css; charset=utf-8"), "/favicon.svg": ("favicon.svg", "image/svg+xml")}
KOPF = {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


def oeffnen(pfad, system=None, ausfuehren=None):
    """Ordner oder Datei im Dateimanager des Systems öffnen."""
    system = system or platform.system()
    if system == "Windows":  # pragma: no cover - nur unter Windows
        os.startfile(pfad)  # noqa: S606  # nosec B606 # nur geprüfte Pfade innerhalb der Sammlungen
        return
    befehl = ["open", pfad] if system == "Darwin" else ["xdg-open", pfad]
    try:
        (ausfuehren or subprocess.Popen)(befehl, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        raise ValueError("Kein Dateimanager auf diesem Rechner (z. B. Server oder Container); "
                         f"Pfad: {pfad}") from None


def innerhalb(pfad, konfig):
    """Liegt der Pfad (nach Auflösen von Verknüpfungen) in einem Sammlungsordner?"""
    echt = Path(pfad).resolve()
    for sammlung in konfig.sammlungen:
        for wurzel in [*sammlung.pfade, sammlung.ordner]:
            if wurzel and (echt == Path(wurzel).resolve() or Path(wurzel).resolve() in echt.parents):
                return True
    return False


class Anfrage(BaseHTTPRequestHandler):
    dienst = None
    port = 0
    erlaubt = None  # erlaubte Host-Kopfzeilen, None = jeder
    token = ""  # nosec B105 # leer = kein Token verlangt, Wert kommt aus der Umgebung
    server_version = "Dokumentensuche"
    sys_version = ""

    def log_message(self, *_):  # keine Suchanfragen ins Protokoll (Datenschutz)
        return

    def _host_ok(self):
        return zugang.host_ok(self.headers.get("Host", ""), self.erlaubt)

    def _token_ok(self):
        return zugang.token_ok(self.headers.get("Authorization", ""), self.token)

    def _senden(self, status, inhalt, art="application/json; charset=utf-8"):
        daten = inhalt if isinstance(inhalt, bytes) else json.dumps(inhalt, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", art)
        self.send_header("Content-Length", str(len(daten)))
        for k, v in KOPF.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(daten)

    def do_GET(self):  # noqa: N802 - Name von BaseHTTPRequestHandler vorgegeben
        if not self._host_ok():
            self._senden(403, {"fehler": "Host nicht erlaubt"})
            return
        url = urlparse(self.path)
        if url.path in DATEIEN:
            name, art = DATEIEN[url.path]
            self._senden(200, (STATISCH / name).read_bytes(), art)
            return
        if not self._token_ok():
            self._senden(401, {"fehler": "Zugriffstoken fehlt oder falsch"})
            return
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            self._senden(200, self._api_lesend(url.path, q))
        except KeyError:
            self._senden(404, {"fehler": "unbekannt"})
        except ValueError as fehler:
            self._senden(400, {"fehler": str(fehler)})

    def _api_lesend(self, pfad, q):
        d = self.dienst
        if pfad == "/api/suchen":
            antwort = d.suchen(q.get("q", ""), q.get("sammlung") or None, q.get("art") or None,
                               anzahl=int(q.get("n", 10)))
            if q.get("vorschlag") == "1":
                antwort["vorschlaege"] = d.suchvorschlaege(antwort)
            return antwort
        if pfad == "/api/vervollstaendigen":
            return d.vervollstaendigen(q.get("q", ""), int(q.get("n", 8)))
        if pfad == "/api/lesen":
            return d.lesen(q.get("quelle", ""), int(q["seite"]) if q.get("seite") else None,
                           ganz=q.get("ganz", "1") == "1")
        if pfad == "/api/verknuepfung":
            return d.verknuepfung(q.get("quelle", ""))
        if pfad == "/api/status":
            return d.status(pruefen=False)
        if pfad == "/api/synonyme":
            return {"vorschlaege": d.synonymvorschlaege()}
        raise KeyError(pfad)

    def do_POST(self):  # noqa: N802
        herkunft, host = self.headers.get("Origin", ""), self.headers.get("Host", "")
        if not self._host_ok() or not zugang.herkunft_ok(herkunft, host, self.erlaubt):
            self._senden(403, {"fehler": "nur aus der eigenen Oberfläche"})
            return
        if not self._token_ok():
            self._senden(401, {"fehler": "Zugriffstoken fehlt oder falsch"})
            return
        laenge = min(int(self.headers.get("Content-Length") or 0), 10_000)
        try:
            daten = json.loads(self.rfile.read(laenge) or b"{}")
            if self.path == "/api/oeffnen":
                antwort = self._oeffnen(daten)
            elif self.path == "/api/synonyme":
                antwort = {"vorschlaege": self.dienst.synonym_entscheiden(int(daten["nr"]), daten["entscheidung"])}
            else:
                raise KeyError(self.path)
            self._senden(200, antwort)
        except KeyError:
            self._senden(404, {"fehler": "unbekannt"})
        except (ValueError, TypeError, OSError) as fehler:
            self._senden(400, {"fehler": str(fehler)})

    def _oeffnen(self, daten):
        """Nur Dokumente aus dem Index, nie beliebige Pfade."""
        kopf = self.dienst.lesen(str(daten.get("quelle", "")), None)
        pfad = Path(kopf.get("pfad") or "")
        ziel = pfad if daten.get("was") == "datei" or pfad.is_dir() else pfad.parent
        if not ziel.exists():
            raise ValueError("Pfad auf diesem Rechner nicht vorhanden")
        if not innerhalb(ziel, self.dienst.konfig):
            raise ValueError("Pfad liegt außerhalb der eingestellten Sammlungen")
        oeffnen(str(ziel))
        return {"geoeffnet": str(ziel)}


def nachfuehren(konfig, dienst, stop, warten=None):
    """Hintergrund: in Abständen prüfen; im starken Modus Geändertes gleich einlesen, sonst nur melden."""
    warten = warten or stop.wait
    while not warten(max(1, konfig.pruefen_minuten) * 60):
        try:
            ergebnis = aufbau.pruefen(konfig)
            if ergebnis and ergebnis["ausstehend"] and leistung.modus()["modus"] == leistung.STARK:
                aufbau.Aufbau(konfig).ausfuehren()
            dienst.laden()
        except (aufbau.Belegt, OSError, ValueError):
            continue


def server(konfig, port=None, umgebung=None):
    dienst = Dienst(konfig)
    dienst.laden()
    port = konfig.web_port if port is None else port
    handler = type("Handler", (Anfrage,), {"dienst": dienst, "port": port, "token": zugang.token(umgebung)})
    klasse = ThreadingHTTPServer
    if ":" in konfig.adresse:  # IPv6
        klasse = type("Server6", (ThreadingHTTPServer,), {"address_family": socket.AF_INET6})
    httpd = klasse((konfig.adresse, port), handler)
    handler.port = httpd.server_address[1]  # bei Port 0 der zugeteilte
    handler.erlaubt = zugang.erlaubte_hosts(konfig.adresse, handler.port, konfig.hosts)
    return httpd


def starten(konfig, port=None):  # pragma: no cover - im Test mit server() geprüft
    httpd = server(konfig, port)
    port = httpd.RequestHandlerClass.port
    for zeile in zugang.hinweise(konfig.adresse, bool(httpd.RequestHandlerClass.token)):
        print(zeile, flush=True)
    stop = threading.Event()
    if konfig.nachfuehren:
        threading.Thread(target=nachfuehren, args=(konfig, httpd.RequestHandlerClass.dienst, stop),
                         daemon=True).start()
    adresse = f"[{konfig.adresse}]" if ":" in konfig.adresse else konfig.adresse
    print(f"Dokumentensuche: http://{adresse}:{port}  (Ende mit Strg+C)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
        time.sleep(0.1)

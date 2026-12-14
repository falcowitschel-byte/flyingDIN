# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Kommandozeile: dokumentensuche suchen|vervollstaendigen|lesen|verknuepfung|aufbauen|status|modus|web|mcp|
pruefen|zusatz|ki."""
import argparse
import json
import sys

from . import konfig as konfig_modul
from . import leistung


def _ausgeben(daten, als_json):
    if als_json:
        print(json.dumps(daten, ensure_ascii=False, indent=2))
        return
    for zeile in _lesbar(daten):
        print(zeile)


def _treffer_zeilen(treffer):
    zeilen = []
    for i, t in enumerate(treffer, 1):
        kopf = " · ".join(x for x in (t.get("bezeichnung") or t.get("titel"), t.get("dokumentart"),
                                      t.get("ausgabe"), t.get("stand")) if x)
        seiten = ", ".join(str(s) for s in t.get("seiten") or []) or "-"
        zeilen.append(f"{i:>2}. [{t.get('quelle')}] {kopf}")
        zeilen.append(f"    {t.get('pfad', '')}  (Seite {seiten})")
        auszug = (t.get("auszug") or "").replace("<em>", "»").replace("</em>", "«").replace("\n", " ")
        zeilen.append(f"    {auszug[:200]}")
        for v in t.get("vorausschau", []):
            seite = f"S. {v['seite']}" if v.get("seite") else ""
            zeilen.append(f"    → {v.get('was')}: {v.get('bezeichnung', '')} {v.get('quelle', '')} {seite}".rstrip())
    return zeilen


def _lesbar(d):
    zeilen = []
    if "treffer" in d:
        zeilen += _treffer_zeilen(d["treffer"])
    elif "vorschlaege" in d:
        zeilen += [f"{v['nummer']:<20} {v['klartext']}" for v in d["vorschlaege"]]
    elif "text" in d and "quelle" in d:
        zeilen += [f"[{d['quelle']}] {d.get('bezeichnung') or d.get('titel')}", d.get("pfad") or "", "", d["text"]]
    else:
        zeilen.append(json.dumps({k: v for k, v in d.items() if k not in ("modus", "hinweis", "stand", "dauer_ms")},
                                 ensure_ascii=False, indent=2))
    if "modus" in d:
        zeilen.append(f"Modus {d['modus']}: {d['hinweis']}")
    stand = d.get("stand") or {}
    if stand.get("hinweis"):
        zeilen.append(stand["hinweis"])
    return zeilen


def _parser():
    p = argparse.ArgumentParser(prog="dokumentensuche", description="Lokale Dokumentensuche ohne Internet")
    p.add_argument("--konfig", help="Pfad der dokumentensuche.toml")
    p.add_argument("--json", action="store_true", help="Ausgabe als JSON")
    gemeinsam = argparse.ArgumentParser(add_help=False)
    gemeinsam.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Ausgabe als JSON")
    u = p.add_subparsers(dest="befehl", required=True)

    def neu(name, **k):
        return u.add_parser(name, parents=[gemeinsam], **k)

    s = neu("suchen", help="Volltextsuche")
    s.add_argument("text", nargs="+")
    s.add_argument("--sammlung")
    s.add_argument("--art", help="Dokumentart, z. B. Norm oder Akte")
    s.add_argument("--klasse", choices=konfig_modul.KLASSEN)
    s.add_argument("-n", "--anzahl", type=int, default=10)
    v = neu("vervollstaendigen", help="Nummern ergänzen (BV-…, G-…, DIN …)")
    v.add_argument("text", nargs="+")
    v.add_argument("-n", "--anzahl", type=int, default=8)
    lesen = neu("lesen", help="Dokument oder Seite lesen")
    lesen.add_argument("quelle")
    lesen.add_argument("--seite", type=int)
    k = neu("verknuepfung", help="Ausgaben, Beiblätter und Verweise eines Dokuments")
    k.add_argument("quelle")
    a = neu("aufbauen", help="Index aufbauen oder nachführen")
    a.add_argument("--neu", action="store_true", help="komplett neu bauen")
    a.add_argument("--sammlung", action="append")
    a.add_argument("--ja", action="store_true", help="Hinweise zu synchronisierten Ordnern bestätigen")
    st = neu("status", help="Stand des Index, prüft auf neue oder geänderte Dateien")
    st.add_argument("--ohne-pruefung", action="store_true")
    neu("modus", help="Leistungsmodus anzeigen")
    w = neu("web", help="Weboberfläche starten (Adresse aus [server], Vorgabe 127.0.0.1)")
    w.add_argument("--port", type=int, help="Vorgabe aus [server] web_port (8765)")
    m = neu("mcp", help="MCP-Server starten (stdio, mit --http über HTTP)")
    m.add_argument("--http", action="store_true", help="streamable HTTP statt stdio (Adresse aus [server])")
    m.add_argument("--port", type=int, help="Vorgabe aus [server] mcp_port (8766)")
    pr = neu("pruefen", help="Eigene Prüffragen messen (Top1/3/5)")
    pr.add_argument("fragen")
    z = neu("zusatz", help="Optionale Bausteine (mit Zustimmung)")
    z.add_argument("baustein", choices=["liste", "reranker", "tesseract", "paperless", "sprachmodell"])
    z.add_argument("--ja", action="store_true", help="Lizenz gelesen und Download zugestimmt")
    ki = neu("ki", help="Eigene KI: Begriffe, Synonyme")
    ki.add_argument("aufgabe", choices=["status", "zustimmen", "begriffe", "synonyme", "loeschen"])
    ki.add_argument("--was", help="bei loeschen: begriffe, synonyme, protokoll oder zustimmung")
    ki.add_argument("--pruefen", action="store_true", help="Synonymvorschläge annehmen/ablehnen")
    ki.add_argument("--sammlung")
    ki.add_argument("--ja", action="store_true", help="Zustimmung zur Weitergabe an einen nicht lokalen Anbieter")
    return p


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        return _ausfuehren(args)
    except (konfig_modul.KonfigFehler, ValueError) as fehler:
        print(f"Fehler: {fehler}", file=sys.stderr)
        return 2


def _mcp(k, http=False, port=None):
    try:
        from . import mcp_server
    except ImportError:
        print("Baustein MCP ist nicht installiert: install.sh --mcp bzw. install.ps1 -Mcp", file=sys.stderr)
        return 3
    mcp_server.starten(k, http, port)
    return 0


def _synchron(k, args, eingabe=input, interaktiv=None):
    """Hinweis zu synchronisierten Ordnern; beim Aufbau einmal bestätigen. Ohne Konsole nur Hinweis, keine Sperre."""
    hinweise = k.synchron_hinweise()
    if not hinweise or k.synchron_ok():
        return True
    for h in hinweise:
        print(f"Hinweis: {h}", file=sys.stderr)
    if args.befehl != "aufbauen":
        return True
    interaktiv = sys.stdin.isatty() if interaktiv is None else interaktiv
    if not args.ja and interaktiv and eingabe("Trotzdem so verwenden? ja/nein: ").strip().lower() != "ja":
        print("Abgebrochen, nichts geändert.", file=sys.stderr)
        return False
    if args.ja or interaktiv:
        k.synchron_merken()
    return True


def _ausfuehren(args):
    if args.befehl == "modus":
        _ausgeben(leistung.modus(neu=True), True)
        return 0
    k = konfig_modul.laden(args.konfig)
    if not _synchron(k, args):
        return 1
    if args.befehl == "aufbauen":
        from .aufbau import Aufbau
        zahlen = Aufbau(k, melden=lambda t: print(t, flush=True)).ausfuehren(neu=args.neu, nur=args.sammlung)
        _ausgeben(zahlen, True)
        return 0
    if args.befehl == "web":
        from . import web
        web.starten(k, args.port)
        return 0
    if args.befehl == "mcp":
        return _mcp(k, args.http, args.port)
    if args.befehl == "zusatz":
        from . import zusatz
        return zusatz.ausfuehren(k, args.baustein, args.ja)
    if args.befehl == "ki":
        from . import ki
        return ki.befehl(k, args)
    from .suche import Dienst
    dienst = Dienst(k)
    if args.befehl == "pruefen":
        from . import pruefung
        _ausgeben(pruefung.messen(dienst, args.fragen), args.json)
        return 0
    if args.befehl == "suchen":
        daten = dienst.suchen(" ".join(args.text), args.sammlung, args.art, args.klasse, args.anzahl)
    elif args.befehl == "vervollstaendigen":
        daten = dienst.vervollstaendigen(" ".join(args.text), args.anzahl)
    elif args.befehl == "lesen":
        daten = dienst.lesen(args.quelle, args.seite)
    elif args.befehl == "verknuepfung":
        daten = dienst.verknuepfung(args.quelle)
    else:
        daten = dienst.status(pruefen=not args.ohne_pruefung)
    _ausgeben(daten, args.json)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

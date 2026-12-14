# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Eigene Prüffragen messen: Top1/3/5/10 je Fragendatei, mit Vergleich zum letzten Lauf.

Fragendatei (TOML), siehe beispiele/fragen.beispiel.toml:
    [[frage]]
    text = "Mindestluftwechsel Wohnung"
    erwartet = ["DIN 1946-6"]   # Bezeichnung, Kernnummer, Quelle (D123) oder Teil des Dateipfads
"""
import json
import time
import tomllib
from pathlib import Path

STUFEN = (1, 3, 5, 10)


def passt(treffer, erwartet):
    e = erwartet.strip().lower()
    kandidaten = {str(treffer.get("quelle", "")).lower(), str(treffer.get("bezeichnung", "")).lower(),
                  str(treffer.get("kern", "")).lower()}
    return e in kandidaten or (len(e) >= 4 and e in str(treffer.get("pfad", "")).lower())


def rang(treffer, erwartet):
    for i, t in enumerate(treffer, 1):
        if any(passt(t, e) for e in erwartet):
            return i
    return None


def fragen_laden(datei):
    roh = tomllib.loads(Path(datei).read_text(encoding="utf-8"))
    fragen = [(f["text"], [str(e) for e in f["erwartet"]], f.get("sammlung")) for f in roh.get("frage", [])]
    if not fragen:
        raise ValueError("Fragendatei ohne [[frage]]-Einträge")
    return fragen


def auswerten(raenge):
    return {f"top{k}": sum(1 for r in raenge if r and r <= k) for k in STUFEN} | {"fragen": len(raenge)}


def messen(dienst, datei, merken=True):
    t0 = time.perf_counter()
    fragen = fragen_laden(datei)
    raenge = []
    for text, erwartet, sammlung in fragen:
        treffer = dienst.suchen(text, sammlung=sammlung, anzahl=10, vorausschau=False)["treffer"]
        raenge.append(rang(treffer, erwartet))
    ergebnis = auswerten(raenge) | {
        "verfehlt": [{"frage": f[0], "rang": r} for f, r in zip(fragen, raenge) if not r or r > 3],
        "sekunden": round(time.perf_counter() - t0, 1)}
    ablage = Path(dienst.konfig.datenordner) / "pruefung" / (Path(datei).stem + ".json")
    if ablage.exists():
        ergebnis["vorher"] = {k: v for k, v in json.loads(ablage.read_text(encoding="utf-8")).items()
                              if k.startswith("top")}
    if merken:
        ablage.parent.mkdir(parents=True, exist_ok=True)
        ablage.write_text(json.dumps({k: v for k, v in ergebnis.items() if k != "vorher"}, ensure_ascii=False),
                          encoding="utf-8")
    return ergebnis

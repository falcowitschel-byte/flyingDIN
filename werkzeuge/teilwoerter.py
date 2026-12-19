# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Teilwortliste aus eigenen Dokumenten erzeugen (für die Zerlegung zusammengesetzter Wörter).

Zählt, in wie vielen Dokumenten ein Wort vorkommt, und nimmt die häufigsten Wörter mit 4 bis 15 Buchstaben,
ohne Stoppwörter und ohne Zahlen. Die Liste bleibt auf dem eigenen Rechner; sie enthält nur Einzelwörter.

    python werkzeuge/teilwoerter.py liste.txt --ordner <Ordner> [<Ordner> …]   # Dateien lesen
    python werkzeuge/teilwoerter.py liste.txt --index [--konfig <toml>]        # nach `dokumentensuche aufbauen`

Danach in der Konfiguration `[allgemein] teilwoerter = "<Pfad zu liste.txt>"` eintragen und
`dokumentensuche aufbauen --neu` ausführen (Index und Suche müssen dieselbe Liste nutzen).
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dokumentensuche import konfig as konfig_modul, text  # noqa: E402
from dokumentensuche.index import STOPP  # noqa: E402
from dokumentensuche.zerlegung import woerter  # noqa: E402

KURZ, LANG = 4, 15
# häufige Funktionswörter mit mindestens 4 Buchstaben, die als Teilwort nur stören
FUELLWOERTER = frozenset("""aber alle allen aller alles also andere anderen anderer anderes auch dabei damit dann
darf daher davon dass dazu denen denn deren derer dessen diese diesem diesen dieser dieses doch dort durch eben
eines einem einen einer einige ebenfalls etwa etwas euch falls ferner hier hierbei hinaus ihre ihrem ihren ihrer
immer indem jede jedem jeden jeder jedes jedoch jene kein keine keinem keinen keiner mehr muss nach neben noch nicht
nichts nunmehr oben ohne also schon sehr seine seinem seinen seiner selbst sich sind sobald sodass soll sollen
sondern sonst soweit sowie sowohl über unter viel vom vor während wann warum weil welche welchem welchen welcher
welches wenn werden wieder wird wobei wurde wurden zudem zwar zwischen this that with from have which their there
these those were been into than then they will would should could also only other such when where what""".split())
UNERWUENSCHT = STOPP | FUELLWOERTER


def kandidaten(inhalt):
    """Wörter eines Textes, die als Teilwort taugen (einmal je Text)."""
    return {w for w in woerter(inhalt)
            if KURZ <= len(w) <= LANG and w.isalpha() and w not in UNERWUENSCHT}


def aus_ordnern(ordner, endungen=konfig_modul.TEXT_ENDUNGEN, grenze=400_000, melden=print):
    """Je Datei die Menge ihrer Wörter (Dateien mit Punkt am Anfang werden übersprungen)."""
    for wurzel in ordner:
        for pfad in sorted(Path(wurzel).expanduser().rglob("*")):
            endung = pfad.suffix.lower().lstrip(".")
            if not pfad.is_file() or pfad.name.startswith((".", "~$")) or endung not in endungen:
                continue
            inhalt = text.lesen(pfad, endung, grenze)
            text.speicher_freigeben()
            if inhalt.fehler:
                melden(f"übersprungen: {pfad.name} ({inhalt.fehler[:60]})")
                continue
            yield kandidaten(" ".join(t for _, t in inhalt.seiten))


def aus_index(konfig, stapel=2000):
    """Je Dokument des aktuellen Index die Menge seiner Wörter."""
    import tantivy

    from dokumentensuche import aufbau
    from dokumentensuche.index import Index
    stand = aufbau.aktueller_stand(konfig.datenordner)
    if stand is None:
        raise SystemExit("Kein Index gefunden: erst `dokumentensuche aufbauen`")
    index = Index(stand / "index")
    sucher, alle, je_dok, start = index.tantivy.searcher(), tantivy.Query.all_query(), {}, 0
    while True:
        treffer = sucher.search(alle, limit=stapel, offset=start).hits
        for _, adresse in treffer:
            daten = json.loads(sucher.doc(adresse)["daten"][0])
            je_dok.setdefault(daten["dok"], set()).update(kandidaten(daten.get("text", "")))
        if len(treffer) < stapel:
            return je_dok.values()
        start += stapel


def auswaehlen(mengen, anzahl=12_000, min_dokumente=3):
    """Häufigste Wörter nach Zahl der Dokumente; bei Gleichstand alphabetisch."""
    zaehler = Counter()
    dokumente = 0
    for menge in mengen:
        zaehler.update(menge)
        dokumente += 1
    gewaehlt = [w for w, n in sorted(zaehler.items(), key=lambda x: (-x[1], x[0])) if n >= min_dokumente][:anzahl]
    return sorted(gewaehlt), dokumente


def schreiben(ziel, woerter_liste, kopf):
    zeilen = [f"# {z}" for z in kopf] + woerter_liste
    Path(ziel).write_text("\n".join(zeilen) + "\n", encoding="utf-8")


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("ziel", help="Ausgabedatei, ein Wort je Zeile")
    quelle = a.add_mutually_exclusive_group(required=True)
    quelle.add_argument("--ordner", nargs="+", help="Ordner mit eigenen Dokumenten")
    quelle.add_argument("--index", action="store_true", help="Text aus dem aktuellen Index lesen")
    a.add_argument("--konfig", help="Pfad der dokumentensuche.toml (bei --index)")
    a.add_argument("--anzahl", type=int, default=12_000, help="höchstens so viele Wörter (Vorgabe 12 000)")
    a.add_argument("--min-dokumente", type=int, default=3, help="Wort muss in so vielen Dokumenten stehen")
    a.add_argument("--herkunft", default="", help="Kommentarzeile zur Herkunft der Dokumente")
    args = a.parse_args(argv)
    if args.index:
        mengen = aus_index(konfig_modul.laden(args.konfig))
    else:
        mengen = aus_ordnern(args.ordner)
    liste, dokumente = auswaehlen(mengen, args.anzahl, args.min_dokumente)
    kopf = ["SPDX-License-Identifier: AGPL-3.0-or-later", "SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH",
            "Teilwortliste der Dokumentensuche, erzeugt mit werkzeuge/teilwoerter.py",
            f"{len(liste)} Wörter aus {dokumente} Dokumenten, mindestens {args.min_dokumente} Dokumente je Wort"]
    if args.herkunft:
        kopf.append(f"Herkunft: {args.herkunft}")
    schreiben(args.ziel, liste, kopf)
    print(f"{len(liste)} Wörter aus {dokumente} Dokumenten nach {args.ziel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

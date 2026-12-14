# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Zerlegung bleibt gleich: goldene Datei; optional Live-Vergleich mit einer Tantivy-Normensuche (lokal.py)."""
import contextlib
import importlib.util
import io
import json
import os
import unittest
from pathlib import Path

import hilfe
from hilfe import PAKET
from dokumentensuche import konfig, zerlegung
from dokumentensuche.aufbau import Aufbau

GOLD = json.loads((Path(__file__).parent / "daten" / "zerlegung_gold.json").read_text(encoding="utf-8"))


def _paare(liste):
    return [list(x) if isinstance(x, (list, tuple)) else x for x in liste]


class TestGold(unittest.TestCase):
    def test_alle_funktionen_gleich(self):
        for fall in GOLD:
            s = fall["text"]
            with self.subTest(s):
                self.assertEqual(_paare(zerlegung.woerter_mit_lage(s)), fall["woerter_mit_lage"])
                self.assertEqual(zerlegung.woerter(s), fall["woerter"])
                self.assertEqual([zerlegung.normalisieren(w) for w in zerlegung.woerter(s)], fall["normalisieren"])
                self.assertEqual([zerlegung.stamm(w.lower()) for w in zerlegung.woerter(s)], fall["stamm"])
                self.assertEqual([_paare(zerlegung.teile(w.lower())) for w in zerlegung.woerter(s)], fall["teile"])
                for art in ("stamm", "exakt", "zerlegt"):
                    self.assertEqual(_paare(zerlegung.zerlegen(s, art)), fall[f"zerlegen_{art}"])

    def test_teilwoerter_geladen(self):
        self.assertGreater(len(zerlegung.teilwoerter()), 4000)
        self.assertFalse(any(w.startswith("#") for w in zerlegung.teilwoerter()), "Kopfzeilen sind Kommentare")


class TestEigeneListe(unittest.TestCase):
    def test_eigene_liste_und_zurueck(self):
        o = hilfe.Ordner()
        self.addCleanup(o.aufraeumen)
        self.addCleanup(zerlegung.einstellen, "")
        liste = o.datei("liste.txt", "# eigene Liste\nwand\ndaemmung\n")
        zerlegung.einstellen(str(liste))
        self.assertEqual(zerlegung.teilwoerter(), {"wand", "daemmung"})
        self.assertEqual(zerlegung.teile("wanddaemmung"), ("wand", "daemmung"))
        zerlegung.einstellen("")
        self.assertGreater(len(zerlegung.teilwoerter()), 4000)


class TestWerkzeug(unittest.TestCase):
    """werkzeuge/teilwoerter.py: Liste aus eigenen Dokumenten (Ordner oder Index)."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("teilwoerter_werkzeug", PAKET / "werkzeuge" / "teilwoerter.py")
        self.w = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.w)
        self.o = hilfe.Ordner()
        self.addCleanup(self.o.aufraeumen)
        for i in range(3):
            self.o.datei(f"doku/d{i}.txt", f"Die Außenwand und die Dämmung {i} sind 2024 geprüft worden. Nr{i}")
        self.o.datei("doku/.versteckt.txt", "Geheimwort Geheimwort")
        self.o.datei("doku/einmal.txt", "Einzelwort")

    def test_aus_ordnern(self):
        ziel = self.o.wurzel / "liste.txt"
        with contextlib.redirect_stdout(io.StringIO()):
            self.w.main([str(ziel), "--ordner", str(self.o.wurzel / "doku"), "--herkunft", "Test"])
        zeilen = ziel.read_text(encoding="utf-8").splitlines()
        woerter = [z for z in zeilen if not z.startswith("#")]
        self.assertEqual(woerter, ["außenwand", "dämmung", "geprüft", "worden"])
        self.assertIn("# Herkunft: Test", zeilen)
        self.assertEqual(zerlegung.liste_lesen(ziel), set(woerter))

    def test_anzahl_und_index(self):
        liste, dokumente = self.w.auswaehlen([{"a1aa", "bbbb"}, {"bbbb"}, {"bbbb", "a1aa"}], anzahl=1)
        self.assertEqual((liste, dokumente), (["bbbb"], 3))
        k = self.o.konfig('[[sammlung]]\nname = "d"\npfade = ["@/doku"]\n')
        Aufbau(k, melden=lambda t: None).ausfuehren(neu=True)
        mengen = list(self.w.aus_index(k, stapel=2))
        self.assertTrue(any("außenwand" in m for m in mengen))
        ohne_index = konfig.aus_text('[[sammlung]]\nname = "x"\npfade = ["y"]', self.o.wurzel / "leer")
        with self.assertRaises(SystemExit):
            self.w.aus_index(ohne_index)


@unittest.skipUnless(os.environ.get("DOKUMENTENSUCHE_P_LOKAL"), "Live-Vergleich nur mit Pfad zu lokal.py")
class TestLive(unittest.TestCase):
    def test_gleiche_zerlegung_wie_lokal(self):  # pragma: no cover - nur mit Zugriff auf die Normensuche
        """Gleiches Verfahren wie die Normensuche, mit deren Teilwortliste (DOKUMENTENSUCHE_P_TEILWOERTER)."""
        zerlegung.einstellen(os.environ.get("DOKUMENTENSUCHE_P_TEILWOERTER", ""))
        self.addCleanup(zerlegung.einstellen, "")
        pfad = Path(os.environ["DOKUMENTENSUCHE_P_LOKAL"])
        spec = importlib.util.spec_from_file_location("p_lokal", pfad)
        lokal = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lokal)
        texte = [f["text"] for f in GOLD] + ["Größe 1,30 m und 5.1.1 Abschnitt", "Ärger über Öl-Übergabe"]
        for s in texte:
            for art in ("stamm", "exakt", "zerlegt"):
                self.assertEqual(zerlegung.zerlegen(s, art), lokal.zerlegen(s, art))


if __name__ == "__main__":
    unittest.main()

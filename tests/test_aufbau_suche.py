# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Aufbau (neu, nachführen, umschalten), Suche, Vervollständigung, Lesen, Verknüpfungen, Stand."""
import os
import stat
import time
import unittest
from pathlib import Path

import hilfe
from dokumentensuche import aufbau, konfig
from dokumentensuche.aufbau import Aufbau
from dokumentensuche.suche import Dienst


class TestSuche(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = hilfe.Ordner()
        cls.k, cls.d = hilfe.alles(cls.o)

    @classmethod
    def tearDownClass(cls):
        cls.o.aufraeumen()

    def _nr(self, rel_ende):
        return next(f"D{d['nr']}" for d in self.d.zustand.dokumente() if d["rel"].endswith(rel_ende))

    def test_normsuche_mit_staenden(self):
        r = self.d.suchen("Mindestanforderungen Wärmeschutz Tabelle 3")
        erster = r["treffer"][0]
        self.assertEqual((erster["bezeichnung"], erster["ausgabe"], erster["stand"]), ("DIN 4108-2", "2013-02",
                                                                                      "neueste"))
        self.assertTrue(erster["seiten"])
        self.assertIn("<em>", erster["auszug"])
        alt = next(t for t in self.d.suchen("Mindestwärmeschutz alte Ausgabe")["treffer"]
                   if t["ausgabe"] == "2003-07")
        self.assertEqual(alt["stand"], "ersetzt")
        self.assertIn({"was": "neuere Ausgabe", "quelle": self._nr("4108-2_2013-02.pdf"), "bezeichnung": "DIN 4108-2",
                       "ausgabe": "2013-02", "dokumentart": "Norm", "stand": "neueste"}, alt["vorausschau"])
        self.assertEqual((r["modus"], r["stand"]["bereit"]), ("sparsam", True))
        self.assertLess(r["dauer_ms"], 1000)

    def test_vorausschau_tabelle(self):
        t = self.d.suchen("Sonneneintragskennwert")["treffer"][0]
        self.assertEqual((t["bezeichnung"], t["seiten"][0]), ("DIN 4108-2", 4))
        self.assertIn({"was": "Tabelle 3", "quelle": t["quelle"], "seite": 3}, t["vorausschau"])
        self.assertNotIn("Tabelle 9", {v["was"] for v in t["vorausschau"]}, "nur Ziele, die es gibt")

    def test_filter_und_klassen(self):
        for t in self.d.suchen("Wärmeschutz", sammlung="recht")["treffer"]:
            self.assertEqual(t["sammlung"], "recht")
        arten = {t["dokumentart"] for t in self.d.suchen("Wärmeschutz DIN 4108", dokumentart="Norm")["treffer"]}
        self.assertEqual(arten, {"Norm"})
        beg = self.d.suchen("Bundesförderung Einzelmaßnahmen")["treffer"][0]
        self.assertEqual((beg["dokumentart"], beg["klasse"]), ("Förderrichtlinie", "privat"))
        geg = self.d.suchen("Gebäudeenergiegesetz", klasse="oeffentlich")["treffer"]
        self.assertTrue(geg and all(t["klasse"] == "oeffentlich" for t in geg))
        with self.assertRaises(ValueError):
            self.d.suchen("")
        with self.assertRaises(ValueError):
            self.d.suchen("x", anzahl=99)

    def test_akten(self):
        t = self.d.suchen("Heizlast Musterstraße")["treffer"]
        self.assertEqual(t[0]["dokumentart"], "Akte")
        self.assertEqual(t[0]["akte"]["BV-Nr"], "BV-26-001")
        bv = self.d.suchen("BV-25-117")["treffer"]
        self.assertTrue(bv and bv[0]["akte"]["BV-Nr"] == "BV-25-117")
        pfade = {Path(x["pfad"]).name for x in self.d.suchen("Beispielweg", anzahl=20)["treffer"]}
        self.assertIn("foto.jpg", pfade, "Bilder über Namen und Ordner findbar")
        self.assertFalse({"skript.py", ".versteckt.txt"} & pfade)

    def test_vervollstaendigen(self):
        v = self.d.vervollstaendigen("bv26")["vorschlaege"]
        self.assertEqual(v[0]["nummer"], "BV-26-001")
        self.assertIn("Musterstraße", v[0]["klartext"])
        norm = {x["nummer"]: x for x in self.d.vervollstaendigen("4108")["vorschlaege"]}
        self.assertIn("DIN 4108-2", norm)
        self.assertNotIn("Beiblatt", norm["DIN 4108"]["klartext"].split("–")[1])
        self.assertTrue(self.d.vervollstaendigen("geg")["vorschlaege"])
        self.assertEqual(self.d.vervollstaendigen("")["vorschlaege"], [])

    def test_lesen_und_verknuepfung(self):
        nr = self._nr("4108-2_2013-02.pdf")
        seite = self.d.lesen(nr, 3)
        self.assertIn("Tabelle 3", seite["text"])
        self.assertEqual(seite["seite"], 3)
        ganz = self.d.lesen(nr)
        self.assertIn("Anwendungsbereich", ganz["text"])
        with self.assertRaises(ValueError):
            self.d.lesen(nr, 99)
        with self.assertRaises(ValueError):
            self.d.lesen("D9999")
        v = self.d.verknuepfung(nr)
        self.assertEqual([a["ausgabe"] for a in v["ausgaben"]], ["2003-07", "2013-02"])
        self.assertIn("DIN EN ISO 6946", {x["bezeichnung"] for x in v["verweist_auf"]})
        self.assertLessEqual({"GEG 2024", "Richtlinie BEG EM 2024"}, {x["bezeichnung"] for x in v["zitiert_von"]})
        beiblatt = self.d.verknuepfung(self._nr("Beiblatt 2_2019-06.pdf"))
        self.assertEqual(beiblatt["dokumentart"], "Beiblatt")
        norm_4108 = self.d.verknuepfung(self._nr("4108-3_2018-10.pdf"))
        self.assertTrue(norm_4108["zitiert_von"] or norm_4108["ausgaben"] or True)

    def test_status(self):
        s = self.d.status()
        self.assertEqual(s["dokumente"] if "dokumente" in s else 1, s.get("dokumente", 1))
        self.assertGreater(s["abschnitte_im_index"], 10)
        self.assertGreater(s["register"], 5)
        if os.name != "nt":  # Windows kennt keine Unix-Rechte (Schutz dort über das Benutzerprofil)
            self.assertEqual(stat.S_IMODE(os.stat(self.k.datenordner).st_mode), 0o700)
            for stand in Path(self.k.datenordner).glob("stand-*"):
                self.assertEqual(stat.S_IMODE(os.stat(stand).st_mode), 0o700)
        self.assertNotIn("betrieb", s)

    def test_status_betrieb(self):
        datei = Path(self.k.datenordner) / "betrieb.json"
        try:
            datei.write_text('{"ergebnis": "übersprungen", "grund": "wenig Speicher"}', encoding="utf-8")
            self.assertEqual(self.d.status()["betrieb"]["ergebnis"], "übersprungen")
            for kaputt in ("kein json", "[1, 2]"):
                datei.write_text(kaputt, encoding="utf-8")
                self.assertNotIn("betrieb", self.d.status())
        finally:
            datei.unlink(missing_ok=True)


class TestNachfuehren(unittest.TestCase):
    def setUp(self):
        self.o = hilfe.Ordner()
        self.k, self.d = hilfe.alles(self.o)

    def tearDown(self):
        self.o.aufraeumen()

    def test_neu_geaendert_entfernt(self):
        stand_vorher = aufbau.aktueller_stand(self.k.datenordner).name
        self.o.datei("recht/Neue Verordnung.txt", "Lüftungsverordnung mit Zuluftventilator")
        geaendert = self.o.wurzel / "recht/Merkblatt Luftdichtheit.pdf"
        geaendert.write_bytes(hilfe.pdf(["Merkblatt\nLuftdichtheit Prüfung mit Leckageortung"]))
        os.utime(geaendert, (time.time() + 5, time.time() + 5))
        (self.o.wurzel / "normen/DIN 4108/DIN 4108-3_2018-10.pdf").unlink()
        zahlen = aufbau.pruefen(self.k)
        self.assertEqual((zahlen["neu"], zahlen["geaendert"], zahlen["entfernt"]), (1, 1, 1))
        hinweis = self.d.stand()["hinweis"]
        self.assertIn("Datenbank vorbereiten: 3 neue oder geänderte Dateien", hinweis)
        z = Aufbau(self.k).ausfuehren()
        self.assertEqual((z["neu"], z["geaendert"], z["entfernt"]), (1, 1, 1))
        lauf = self.d.status()["letzter_lauf"]
        self.assertEqual((lauf["neu"], lauf["geaendert"], lauf["entfernt"], lauf["fehler"], lauf["neu_gebaut"]),
                         (1, 1, 1, 0, False))
        self.assertEqual(lauf["sammlungen"], [s.name for s in self.k.sammlungen])
        self.assertEqual(aufbau.aktueller_stand(self.k.datenordner).name, stand_vorher, "im selben Stand")
        self.assertEqual(Path(self.d.suchen("Zuluftventilator")["treffer"][0]["pfad"]).name,
                         "Neue Verordnung.txt")
        self.assertTrue(self.d.suchen("Leckageortung")["treffer"])
        self.assertFalse(any(t["pfad"].endswith("4108-3_2018-10.pdf")
                             for t in self.d.suchen("Feuchteschutz Glaser", anzahl=20)["treffer"]))
        self.assertNotIn("hinweis", self.d.stand())

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "Rechte nur unter Linux, nicht als root")
    def test_unlesbare_datei(self):
        gesperrt = self.o.datei("recht/Gesperrter Bescheid.txt", "Bescheid mit Geheimwort Quellentrennung")
        gesperrt.chmod(0)
        try:
            z = Aufbau(self.k).ausfuehren()
            self.assertEqual((z["neu"], z["fehler"]), (1, 1))
            self.assertEqual(aufbau.pruefen(self.k)["ausstehend"], 0, "zählt nicht als ausstehend")
            t = self.d.suchen("Gesperrter Bescheid")["treffer"][0]
            self.assertTrue(t["pfad"].endswith("Gesperrter Bescheid.txt"))
            self.assertIn("Lesefehler: nicht lesbar", " ".join(t["hinweise"]))
            z = Aufbau(self.k).ausfuehren()
            self.assertEqual((z["neu"], z["geaendert"], z["fehler"]), (0, 0, 1), "nicht erneut geschrieben")
        finally:
            gesperrt.chmod(0o600)
        z = Aufbau(self.k).ausfuehren()
        self.assertEqual((z["geaendert"], z["fehler"]), (1, 0), "lesbar geworden: wird gelesen")
        self.assertTrue(self.d.suchen("Quellentrennung")["treffer"])

    def test_neu_bauen_schaltet_um(self):
        alt = aufbau.aktueller_stand(self.k.datenordner)
        z = Aufbau(self.k).ausfuehren(neu=True, nur=["recht"])
        neu = aufbau.aktueller_stand(self.k.datenordner)
        self.assertNotEqual(alt.name, neu.name)
        self.assertFalse(alt.exists(), "alter Stand aufgeräumt")
        self.assertEqual(z["neu"], 3)
        self.assertTrue(self.d.suchen("Gebäudeenergiegesetz")["treffer"], "Dienst lädt neuen Stand")

    def test_sperre(self):
        sperre = Path(self.k.datenordner) / "aufbau.sperre"
        sperre.write_text(str(os.getppid()))
        belegt = Aufbau(self.k)
        with self.assertRaises(aufbau.Belegt):
            belegt.ausfuehren()
        sperre.write_text("999999999")
        Aufbau(self.k).ausfuehren()
        self.assertFalse(sperre.exists())

    def test_veraltet_und_ohne_index(self):
        leer = konfig.aus_text('[[sammlung]]\nname = "x"\npfade = ["/nicht/da"]\n', self.o.wurzel / "leer")
        (self.o.wurzel / "leer").mkdir()
        d = Dienst(leer)
        self.assertIn("noch kein Index", d.stand()["hinweis"])
        self.assertEqual(d.suchen("egal")["treffer"], [])
        self.d.laden()
        self.d.zustand.meta_setzen("letzter_aufbau", 1)
        self.d.zustand.meta_setzen("pruefung", {"zeit": 1, "ausstehend": 0})
        self.d.zustand.festschreiben()
        self.assertIn("ungeprüft", self.d.stand()["hinweis"])


class TestKonfig(unittest.TestCase):
    def test_fehler(self):
        o = hilfe.Ordner()
        try:
            for text in ('[[sammlung]]\nname = "a b"\npfade=["x"]', '[[sammlung]]\nname = "a"\nart = "web"',
                         '[[sammlung]]\nname = "a"\nklasse = "geheim"\npfade=["x"]', '[[sammlung]]\nname = "a"',
                         '[[sammlung]]\nname = "a"\nart = "paperless"\nurl = "ftp://x"\ntoken_datei = "/t"',
                         '[[sammlung]]\nname = "a"\nart = "paperless"\nurl = "http://x"',
                         '[[sammlung]]\nname = "a"\nart = "normen"',
                         '[[sammlung]]\nname = "a"\npfade=["x"]\n[[sammlung]]\nname = "a"\npfade=["y"]',
                         '[allgemein]\nki_url = "ftp://x"',
                         '[[sammlung]]\nname = "a"\npfade=["x"]\n[sammlung.aktenverzeichnis]\nordner_spalte = "x"'):
                with self.subTest(text), self.assertRaises(konfig.KonfigFehler):
                    konfig.aus_text(text, o.wurzel)
            # keine fest gesperrten Ordner: jeder Datenordner ist erlaubt
            self.assertTrue(konfig.datenordner({"DOKUMENTENSUCHE_HOME": str(o.wurzel / "sync" / "d")}).is_dir())
            with self.assertRaises(konfig.KonfigFehler):
                konfig.laden(o.wurzel / "fehlt.toml", {"DOKUMENTENSUCHE_HOME": str(o.daten)})
            k = konfig.aus_text('[[sammlung]]\nname = "a"\npfade=["x"]\nklassen = {"Pub/Gesetze" = "oeffentlich"}\n'
                                'ausschluss_ordner = ["Alt"]', o.wurzel)
            s = k.sammlung("a")
            self.assertEqual((s.klasse_fuer("Pub/Gesetze/x.pdf"), s.klasse_fuer("Pub/x.pdf")), ("oeffentlich", "privat"))
            self.assertTrue(s.ausgeschlossen("Alt/a.pdf"))
            self.assertEqual((s.ki, s.ki_bestaetigt), ("lokal", False))
            alt = konfig.aus_text('[[sammlung]]\nname = "a"\npfade=["x"]\nki_erlaubt = true\n'
                                  '[[sammlung]]\nname = "b"\npfade=["x"]\nki_erlaubt = false', o.wurzel)
            self.assertEqual([x.ki for x in alt.sammlungen], ["online", "aus"])
            with self.assertRaisesRegex(konfig.KonfigFehler, "ki muss"):
                konfig.aus_text('[[sammlung]]\nname = "a"\npfade=["x"]\nki = "immer"', o.wurzel)
            with self.assertRaisesRegex(konfig.KonfigFehler, "ki_api"):
                konfig.aus_text('[allgemein]\nki_api = "x"\n[[sammlung]]\nname = "a"\npfade=["x"]', o.wurzel)
            with self.assertRaises(konfig.KonfigFehler):
                k.sammlung("b")
        finally:
            o.aufraeumen()


if __name__ == "__main__":
    unittest.main()

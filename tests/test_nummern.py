# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Nummern finden und tolerant vervollständigen (erfundene Nummern)."""
import time
import unittest

from hilfe import PAKET  # noqa: F401
from dokumentensuche import nummern as n


class TestFinden(unittest.TestCase):
    def test_muster(self):
        text = "BV 25_041 und bv-26-002, G-0123, P-456, Angebot 2026-12-001, DIN EN ISO 6946-1, 12 O 345/24"
        self.assertEqual(n.finden(text), {("BV-25-041", "BV"), ("BV-26-002", "BV"), ("G-0123", "Gebäude"),
                                          ("P-456", "Kunde"), ("2026-12-001", "Angebot/Rechnung"),
                                          ("DIN EN ISO 6946-1", "Norm"), ("12 O 345/24", "Aktenzeichen")})

    def test_eigene_muster(self):
        muster = n.muster_mit({"Vertrag": r"V-\d{4}"})
        self.assertIn(("V-1234", "Vertrag"), n.finden("Vertrag V-1234", muster))


class TestRegister(unittest.TestCase):
    def setUp(self):
        self.r = n.Register([
            n.Eintrag("BV-25-041", "BV", "Musterstraße 1 Heizlast", anzahl=3),
            n.Eintrag("BV-26-002", "BV", "Beispielweg 7 Energieausweis", anzahl=1),
            n.Eintrag("G-0123", "Gebäude", "Musterstraße 1"),
            n.Eintrag("DIN 4108-2", "Norm", "DIN 4108-2 – Mindestwärmeschutz", anzahl=4),
            n.Eintrag("DIN 4108-3", "Norm", "DIN 4108-3 – Feuchteschutz", anzahl=9),
        ])

    def test_tolerante_eingabe(self):
        self.assertEqual([e.nummer for e in self.r.vorschlaege("bv25")], ["BV-25-041"])
        self.assertEqual([e.nummer for e in self.r.vorschlaege("BV 26 0")], ["BV-26-002"])
        self.assertEqual([e.nummer for e in self.r.vorschlaege("bv")], ["BV-26-002", "BV-25-041"], "neueste zuerst")
        self.assertEqual([e.nummer for e in self.r.vorschlaege("4108")], ["DIN 4108-3", "DIN 4108-2"])
        self.assertEqual([e.nummer for e in self.r.vorschlaege("041")], ["BV-25-041"], "Teilnummer")

    def test_klartext_und_arten(self):
        self.assertEqual({e.nummer for e in self.r.vorschlaege("musterstr")}, {"BV-25-041", "G-0123"})
        self.assertEqual([e.nummer for e in self.r.vorschlaege("muster heiz")], ["BV-25-041"])
        self.assertEqual([e.nummer for e in self.r.vorschlaege("musterstr", arten=("Gebäude",))], ["G-0123"])
        self.assertEqual(self.r.vorschlaege("zzz"), [])
        self.assertEqual(self.r.vorschlaege("muster zzz"), [])
        self.assertEqual(len(self.r), 5)
        self.assertEqual(self.r.vorschlaege("g0123")[0].ausgabe()["art"], "Gebäude")

    def test_genau(self):
        self.assertEqual(self.r.genau("din 4108 2").nummer, "DIN 4108-2")
        self.assertIsNone(self.r.genau("4108-2"))

    def test_schnell(self):
        gross = n.Register([n.Eintrag(f"BV-{j % 30:02d}-{j:03d}", "BV", f"Straße {j}") for j in range(1000)])
        t0 = time.perf_counter()
        for eingabe in ("bv1", "bv 12 0", "straße 99", "5"):
            gross.vorschlaege(eingabe)
        self.assertLess((time.perf_counter() - t0) / 4, 0.01)


if __name__ == "__main__":
    unittest.main()

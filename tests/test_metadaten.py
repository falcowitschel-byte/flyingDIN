# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Dokumentart und Metadaten ohne KI, Stände, Korrekturdatei."""
import unittest

import hilfe
from dokumentensuche import metadaten as m


def felder(rel, erste="", kopf=""):
    r = m.erkennen(rel, erste, erste, False, kopf)
    return {k: r[k] for k in ("dokumentart", "bezeichnung", "kern", "teil", "zusatz", "ausgabe", "kurzname")}


class TestErkennen(unittest.TestCase):
    def test_normen(self):
        self.assertEqual(felder("DIN 4108/DIN 4108-2_2013-02.pdf"),
                         {"dokumentart": "Norm", "bezeichnung": "DIN 4108-2", "kern": "4108", "teil": "2",
                          "zusatz": "", "ausgabe": "2013-02", "kurzname": ""})
        self.assertEqual(felder("x/DIN 4108 Beiblatt 2_2019-06.pdf")["dokumentart"], "Beiblatt")
        self.assertEqual(felder("x/VDI 2067 Blatt 1_2012-09.pdf")["bezeichnung"], "VDI 2067-1")
        b = felder("x/DIN EN 12831-1 Berichtigung 1_2020-04.pdf")
        self.assertEqual((b["dokumentart"], b["zusatz"], b["teil"]), ("Berichtigung", "Berichtigung 1", "1"))
        self.assertEqual(felder("x/DIN 1946-6_A1_2021.pdf")["dokumentart"], "Änderung")
        self.assertEqual(felder("x/DIN18195_1.pdf")["bezeichnung"], "DIN 18195-1")
        self.assertEqual(felder("x/DIN 4108 Berechnung 5.pdf")["dokumentart"], "Norm")

    def test_entwurf_und_fachbeitrag(self):
        self.assertEqual(felder("Entwürfe/E DIN 4108-3_2024-05.pdf")["dokumentart"], "Entwurf")
        self.assertEqual(felder("x/DIN 4108-3.pdf", "Einsprüche bis 2024-07-01")["dokumentart"], "Entwurf")
        f = felder("DIN 1946/Fachbeitrag Lüftung.pdf")
        self.assertEqual((f["dokumentart"], f["kern"]), ("Fachbeitrag", "1946"))

    def test_ausgabe_aus_text(self):
        self.assertEqual(felder("x/DIN 4108-2.pdf", "DIN 4108-2\nFebruar 2013\nErsatz für DIN 4108-2:2003-07")
                         ["ausgabe"], "2013-02")
        self.assertEqual(felder("x/DIN 4108-2.pdf", "", "DIN 4108-2:2013-02 Seite 2")["ausgabe"], "2013-02")
        self.assertEqual(felder("x/DIN 4108-2 2001.pdf")["ausgabe"], "2001")

    def test_sonstige_arten(self):
        geg = felder("Gesetze/GEG_2024.pdf", "Gebäudeenergiegesetz\n" + "\n".join(f"§ {i} x" for i in range(1, 8)))
        self.assertEqual((geg["dokumentart"], geg["kurzname"]), ("Gesetz/Verordnung", "GEG"))
        beg = felder("Förderung/Richtlinie BEG EM 2024.pdf", "Förderrichtlinie")
        self.assertEqual((beg["dokumentart"], beg["kurzname"]), ("Förderrichtlinie", "BEG EM"))
        self.assertEqual(felder("x/Merkblatt Luftdichtheit.pdf")["dokumentart"], "Merkblatt")
        self.assertEqual(felder("x/Formular Antrag.pdf")["dokumentart"], "Formular")
        self.assertEqual(felder("x/Notiz.pdf", "bla")["dokumentart"], "Dokument")
        self.assertEqual(m.erkennen("BV-26-001/Plan.pdf", "", "", True)["dokumentart"], "Akte")

    def test_verweise(self):
        self.assertEqual(m.gesetzesverweise("nach § 10 GEG und der BEG EM sowie HOAI"), {"GEG", "BEG EM", "HOAI"})
        self.assertEqual(m.norm_aus_text("siehe DIN EN ISO 6946:2018-03"), ("DIN EN ISO", "6946", ""))


class TestStaende(unittest.TestCase):
    def test_kette(self):
        docs = [dict(dok=1, dokumentart="Norm", kern="4108", teil="2", ausgabe="2013-02"),
                dict(dok=2, dokumentart="Norm", kern="4108", teil="2", ausgabe="2003-07"),
                dict(dok=3, dokumentart="Entwurf", kern="4108", teil="2", ausgabe="2024-05"),
                dict(dok=4, dokumentart="Entwurf", kern="4108", teil="2", ausgabe="2010-01"),
                dict(dok=5, dokumentart="Beiblatt", kern="4108", teil="2", ausgabe="2019-06"),
                dict(dok=6, dokumentart="Gesetz/Verordnung", kurzname="GEG", ausgabe="2024"),
                dict(dok=7, dokumentart="Gesetz/Verordnung", kurzname="GEG", ausgabe="2020"),
                dict(dok=8, dokumentart="Dokument")]
        self.assertEqual(m.staende(docs), {1: "neueste", 2: "ersetzt", 3: "Entwurf", 4: "ersetzt",
                                           5: "zugehörig", 6: "neueste", 7: "ersetzt"})


class TestKorrekturen(unittest.TestCase):
    def test_csv(self):
        o = hilfe.Ordner()
        try:
            pfad = o.datei("korrektur.csv", "pfad;dokumentart;nummer;ausgabe\n"
                                            "DIN 4108/*.pdf;Fachbeitrag;;\nx/alt.pdf;;DIN 4701;1983-03\n;Norm;;\n")
            k = m.korrekturen_laden(str(pfad))
            self.assertEqual(len(k), 2)
            self.assertEqual(m.korrigieren("DIN 4108/a.pdf", {"dokumentart": "Norm"}, k)["dokumentart"],
                             "Fachbeitrag")
            neu = m.korrigieren("x/alt.pdf", {"kern": ""}, k)
            self.assertEqual((neu["kern"], neu["ausgabe"]), ("4701", "1983-03"))
            self.assertEqual(m.korrekturen_laden(""), [])
        finally:
            o.aufraeumen()


if __name__ == "__main__":
    unittest.main()

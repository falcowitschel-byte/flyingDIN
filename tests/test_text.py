# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Textgewinnung für alle Formate, Abschnitte, Titel und Datum."""
import io
import unittest
import zipfile

import hilfe
from dokumentensuche import text


class TestFormate(unittest.TestCase):
    def setUp(self):
        self.o = hilfe.Ordner()

    def tearDown(self):
        self.o.aufraeumen()

    def test_pdf_mit_titel_und_seiten(self):
        p = self.o.datei("a.pdf", hilfe.pdf(["Wärme (Seite) eins", "", "drei"], titel="Ein guter Titel"))
        i = text.lesen(p, "pdf", 10000)
        self.assertEqual(i.seiten, [(1, "Wärme (Seite) eins"), (2, ""), (3, "drei")])
        self.assertEqual(i.titel, "Ein guter Titel")

    def test_pdf_grenze_und_kaputt(self):
        p = self.o.datei("a.pdf", hilfe.pdf(["x" * 50, "y" * 50, "z" * 50]))
        i = text.lesen(p, "pdf", 60)
        self.assertEqual(len(i.seiten), 2)
        self.assertEqual(i.gekuerzt, "nach Seite 2 von 3")
        self.assertFalse(i.fehler)
        kaputt = self.o.datei("b.pdf", b"%PDF-1.4 kaputt")
        self.assertIn("PDF nicht lesbar", text.lesen(kaputt, "pdf", 100).fehler)

    def test_docx(self):
        p = self.o.datei("a.docx", hilfe.docx([("Heading1", "Überschrift"), (None, "Absatz eins")], "Titel des Dokuments"))
        i = text.lesen(p, "docx", 1000)
        self.assertEqual(i.seiten, [(0, "Überschrift\nAbsatz eins")])
        self.assertEqual(i.ueberschriften, ["Überschrift"])
        self.assertEqual(i.titel, "Titel des Dokuments")

    def test_xlsx_und_pptx(self):
        p = self.o.datei("a.xlsx", hilfe.xlsx({"Blatt A": [["Name", "Wert"], ["U-Wert", 1.5]], "Zwei": [["x"]]}))
        i = text.lesen(p, "xlsx", 1000)
        self.assertEqual(i.seiten[0], (1, "Blatt Blatt A\nName Wert\nU-Wert 1.5"))
        self.assertEqual(i.ueberschriften, ["Blatt A", "Zwei"])
        p = self.o.datei("a.pptx", hilfe.pptx([["Folie eins", "Text"], ["Folie zwei"]]))
        self.assertEqual(text.lesen(p, "pptx", 1000).seiten, [(1, "Folie eins\nText"), (2, "Folie zwei")])
        self.assertEqual(text.lesen(p, "pptx", 5).gekuerzt, "nach Folie 1 von 2")

    def test_eml_html_mit_anhang(self):
        p = self.o.datei("a.eml", hilfe.eml("Betreff Test", "<p>Hallo <b>Welt</b></p><script>x()</script>",
                                             html=True, anhang="plan.pdf"))
        i = text.lesen(p, "eml", 1000)
        self.assertEqual(i.titel, "Betreff Test")
        self.assertEqual(i.datum, 20261207)
        self.assertIn("Anhänge: plan.pdf", i.seiten[0][1])
        self.assertTrue(i.seiten[0][1].endswith("Hallo Welt"))
        p = self.o.datei("b.eml", hilfe.eml("Ohne Datum", "Klartext", datum="kein datum"))
        self.assertEqual(text.lesen(p, "eml", 1000).datum, 0)

    def test_klartext_und_html(self):
        p = self.o.datei("a.txt", "Zeile ä\r\n\r\n\r\n\r\nZweite".encode("cp1252"))
        self.assertEqual(text.lesen(p, "txt", 1000).seiten, [(0, "Zeile ä\n\nZweite")])
        p = self.o.datei("a.html", "<html><title>Seitentitel</title><h1>Kopf</h1><style>x{}</style><p>Inhalt</p>")
        i = text.lesen(p, "html", 1000)
        self.assertEqual((i.titel, i.ueberschriften), ("Seitentitel", ["Kopf"]))
        self.assertEqual(i.seiten[0][1], "Kopf\nInhalt")

    def test_unbekannt_und_fehler(self):
        self.assertEqual(text.lesen(self.o.wurzel / "x.bin", "bin", 10).seiten, [])
        p = self.o.datei("kaputt.docx", b"kein zip")
        self.assertIn("BadZipFile", text.lesen(p, "docx", 10).fehler)

    def test_zip_bombe_wird_nicht_entpackt(self):
        p = self.o.wurzel / "gross.docx"
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", b"0" * (text.ZIP_GLIED_MAX + 1))
        self.assertTrue(text.lesen(p, "docx", 10).fehler)

    def test_xml_mit_dtd_wird_abgelehnt(self):
        bombe = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;&a;</x>'
        p = self.o.wurzel / "dtd.docx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", bombe)
        self.assertIn("DTD", text.lesen(p, "docx", 1000).fehler)
        p = self.o.wurzel / "dtd.pptx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("ppt/slides/slide1.xml", bombe)
        self.assertIn("DTD", text.lesen(p, "pptx", 1000).fehler)
        # DOCTYPE über die Grenze zweier Lesestücke hinweg
        strom = text._StromOhneDtd(io.BytesIO(b"<?xml?><!DOC" + b"TYPE x><x/>"))
        strom.read(12)
        with self.assertRaises(text.ElementTree.ParseError):
            strom.read(12)


class TestHilfen(unittest.TestCase):
    def test_titel_brauchbar(self):
        self.assertTrue(text.titel_brauchbar("Wärmeschutz im Hochbau"))
        for schlecht in ("Datum:2008 Oktober", "Microsoft Word - x.doc", "kurz", "plan.docx", "Ein"):
            self.assertFalse(text.titel_brauchbar(schlecht), schlecht)

    def test_datum_aus_name(self):
        self.assertEqual(text.datum_aus_name("261207_Notiz.pdf"), 20261207)
        self.assertEqual(text.datum_aus_name("20261207 Notiz.pdf"), 20261207)
        self.assertEqual(text.datum_aus_name("261399_x.pdf"), 0)
        self.assertEqual(text.datum_aus_name("Notiz.pdf"), 0)
        self.assertGreater(text.datum_aus_zeit(0), 19691231)

    def test_abschnitte(self):
        seite = ("Erster Satz hier. " * 40 + "\n\n") * 3
        teile = text.abschnitte([(1, seite), (2, "kurz"), (3, "x" * 1000)], 300)
        self.assertTrue(all(len(t) <= 390 for _, t in teile))
        self.assertTrue(all(t.endswith("hier.") for s, t in teile if s == 1), "Schnitt am Satzende")
        self.assertIn((2, "kurz"), teile)
        self.assertEqual([len(t) for s, t in teile if s == 3], [300, 300, 300, 100])
        self.assertEqual(text.abschnitte([(1, "")], 300), [(1, "")])


if __name__ == "__main__":
    unittest.main()

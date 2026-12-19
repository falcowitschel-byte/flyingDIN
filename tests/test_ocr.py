# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Texterkennung und Ersatzleser mit vorgetäuschten Programmen (Tesseract nur, wenn installiert)."""
import shutil
import subprocess
import types
import unittest
from unittest import mock

import hilfe
from dokumentensuche import ocr, text


class TestOcr(unittest.TestCase):
    def setUp(self):
        self.o = hilfe.Ordner()

    def tearDown(self):
        self.o.aufraeumen()

    def test_pgm(self):
        bitmap = types.SimpleNamespace(width=2, height=2, stride=4, buffer=b"\x01\x02xx\x03\x04yy")
        self.assertEqual(ocr.pgm(bitmap), b"P5\n2 2\n255\n\x01\x02\x03\x04")

    def test_scan_wird_erkannt(self):
        p = self.o.datei("scan.pdf", hilfe.pdf(["", ""]))
        vorher = text.lesen(p, "pdf", 1000)
        with mock.patch.object(ocr, "verfuegbar", return_value=True), \
                mock.patch.object(ocr, "tesseract", side_effect=lambda bild: f"Seite erkannt {len(bild) > 100}"):
            neu = ocr.lesen(p, "pdf", 1000, vorher, faeden=2)
        self.assertEqual(neu.seiten, [(1, "Seite erkannt True"), (2, "Seite erkannt True")])
        self.assertEqual(neu.fehler, "Text per Texterkennung")
        with mock.patch.object(ocr, "tesseract", side_effect=lambda bild: "x" * 30):
            gekuerzt = ocr.pdf_erkennen(p, 40)
        self.assertEqual(gekuerzt.gekuerzt, "nach Seite 2 von 2")

    def test_textpdf_bleibt(self):
        p = self.o.datei("text.pdf", hilfe.pdf(["Genug Text " * 20]))
        with mock.patch.object(ocr, "verfuegbar", return_value=True):
            self.assertIsNone(ocr.lesen(p, "pdf", 1000, text.lesen(p, "pdf", 1000)))
        with mock.patch.object(ocr, "verfuegbar", return_value=False):
            self.assertIsNone(ocr.lesen(p, "pdf", 1000, text.Inhalt()))
            self.assertIsNone(ocr.lesen(p, "jpg", 1000))

    def test_beschaedigte_pdf_ueber_pdftotext(self):
        vorher = text.Inhalt(unlesbar=3)
        lauf = types.SimpleNamespace(returncode=0, stdout="Seite eins\fSeite zwei\f".encode())
        with mock.patch.object(ocr, "_programm", return_value="/usr/bin/pdftotext"):
            ersatz = ocr.pdftotext("x.pdf", 1000, ausfuehren=lambda *a, **k: lauf)
        self.assertEqual(ersatz.seiten, [(1, "Seite eins"), (2, "Seite zwei")])
        with mock.patch.object(ocr, "pdftotext", return_value=ersatz):
            self.assertIs(ocr.lesen("x.pdf", "pdf", 1000, vorher), ersatz)
        fehl = types.SimpleNamespace(returncode=1, stdout=b"")
        self.assertIsNone(ocr.pdftotext("x.pdf", 10, programm="/bin/x", ausfuehren=lambda *a, **k: fehl))
        self.assertIsNone(ocr.pdftotext("x.pdf", 10, programm=None) if not shutil.which("pdftotext") else None)

        def zu_lang(*a, **k):
            raise subprocess.TimeoutExpired("pdftotext", 1)
        self.assertIsNone(ocr.pdftotext("x.pdf", 10, programm="/bin/x", ausfuehren=zu_lang))

    def test_tesseract_aufruf(self):
        aufrufe = []

        def lauf(befehl, **k):
            aufrufe.append((befehl, k.get("input"), k["env"]["OMP_THREAD_LIMIT"]))
            return types.SimpleNamespace(returncode=0, stdout="erkannt".encode())
        self.assertEqual(ocr.tesseract(b"P5", programm="/bin/tesseract", ausfuehren=lauf), "erkannt")
        self.assertEqual(ocr.tesseract("/x/bild.png", programm="/bin/tesseract", ausfuehren=lauf), "erkannt")
        self.assertEqual(aufrufe[0][0][:3], ["/bin/tesseract", "stdin", "stdout"])
        self.assertEqual((aufrufe[0][1], aufrufe[1][1], aufrufe[0][2]), (b"P5", None, "1"))
        with mock.patch.object(ocr, "_programm", return_value=None):
            self.assertEqual(ocr.tesseract(b"x"), "")

    def test_bild(self):
        p = self.o.datei("foto.png", b"\x89PNG")
        with mock.patch.object(ocr, "verfuegbar", return_value=True), \
                mock.patch.object(ocr, "tesseract", return_value="Typenschild Kessel"):
            self.assertEqual(ocr.lesen(p, "png", 100).seiten, [(1, "Typenschild Kessel")])
        with mock.patch.object(ocr, "verfuegbar", return_value=True), mock.patch.object(ocr, "tesseract",
                                                                                         return_value=""):
            self.assertIsNone(ocr.lesen(p, "png", 100))

    @unittest.skipUnless(shutil.which("tesseract"), "Tesseract nicht installiert")
    def test_echte_texterkennung(self):  # pragma: no cover - nur mit Tesseract
        import pypdfium2 as pdfium
        quelle = self.o.datei("q.pdf", hilfe.pdf(["Waermeschutz Norm Probe"]))
        dok = pdfium.PdfDocument(str(quelle))
        bild = ocr.pgm(dok[0].render(scale=300 / 72, grayscale=True))
        dok.close()
        self.assertIn("Probe", ocr.tesseract(bild))


if __name__ == "__main__":
    unittest.main()

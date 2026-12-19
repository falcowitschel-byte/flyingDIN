# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Quellen: Paperless nur gegen eine Attrappe, Normen-Adapter mit Attrappe, Ordner-Quelle."""
import json
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import hilfe
from dokumentensuche import quellen
from dokumentensuche.aufbau import Aufbau
from dokumentensuche.suche import Dienst

TOKEN = "test-token-123"


class PaperlessAttrappe(BaseHTTPRequestHandler):
    dokumente = [
        {"id": 1, "title": "Rechnung Dachdecker", "content": "Seite eins Dachrinne\fSeite zwei Fallrohr",
         "created": "2026-11-02", "modified": "2026-11-03T10:00:00Z", "original_file_name": "rechnung.pdf"},
        {"id": 2, "title": "Gutachten Feuchte", "content": "Schimmel an der Außenecke",
         "created": "2026-10-01", "modified": "2026-10-02T10:00:00+00:00", "original_file_name": "gutachten.pdf"},
        {"id": 3, "title": "Ohne Text", "content": "", "created": "", "modified": "2026-10-02T10:00:00Z",
         "original_file_name": "scan"},
    ]
    fremd = False

    def log_message(self, *_):
        return

    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != f"Token {TOKEN}":
            self.send_response(401)
            self.end_headers()
            return
        url = urlparse(self.path)
        seite = int(parse_qs(url.query).get("page", ["1"])[0])
        basis = f"http://127.0.0.1:{self.server.server_address[1]}"
        nachste = None
        if seite == 1:
            nachste = "http://evil.example/api/documents/?page=2" if self.fremd else \
                f"{basis}/api/documents/?page=2&page_size=100"
        daten = json.dumps({"results": self.dokumente[:2] if seite == 1 else self.dokumente[2:],
                            "next": nachste}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(daten)


class TestPaperless(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), PaperlessAttrappe)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.o = hilfe.Ordner()
        token = self.o.datei("geheim/paperless.token", TOKEN + "\n")
        self.k = self.o.konfig(f'''[[sammlung]]
name = "archiv"
art = "paperless"
url = "http://127.0.0.1:{self.httpd.server_address[1]}"
token_datei = "{hilfe.toml(token)}"
''')

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.o.aufraeumen()

    def test_einlesen_und_suchen(self):
        z = Aufbau(self.k).ausfuehren(neu=True)
        self.assertEqual(z["neu"], 3)
        d = Dienst(self.k)
        t = d.suchen("Fallrohr")["treffer"][0]
        self.assertEqual((t["titel"], t["seiten"]), ("Rechnung Dachdecker", [2]))
        self.assertTrue(t["pfad"].endswith("/documents/1/details"))
        self.assertEqual(Aufbau(self.k).ausfuehren()["unveraendert"], 3)

    def test_fremde_adresse_abgelehnt(self):
        q = quellen.PaperlessQuelle(self.k.sammlungen[0], self.k)
        with mock.patch.object(PaperlessAttrappe, "fremd", True), self.assertRaises(ValueError):
            list(q.eintraege())


class TestNormenAdapter(unittest.TestCase):
    FLEX = '''
def fundstellen(frage, norm=None, teil=None, ausgabe=None, jahr=None, dokumentart=None, thema=None, anzahl=5,
                genau=None):
    if frage == "kaputt":
        raise OSError("Index fehlt")
    return {"fundstellen": [{"quelle": "N001", "norm": "DIN 1", "ausgabe": "2020-01", "art": "Norm",
                             "stand": "neueste", "seiten": [3], "auszug": "Adapter-Auszug", "hinweise": []}]}


def seite(quelle, seite):
    return {"quelle": quelle, "seite": seite, "text": "Seitentext"}
'''

    def test_adapter(self):
        o = hilfe.Ordner()
        try:
            o.datei("p/normen/flex.py", self.FLEX)
            o.datei("p/lokal/katalog.json", json.dumps([{"quelle": "N001", "bezeichnung": "DIN 1",
                                                         "ausgabe": "2020-01", "pfad": "/x/DIN 1.pdf"}]))
            o.datei("eigen/notiz.txt", "Adapterprobe eigener Text")
            k = o.konfig('''[[sammlung]]
name = "eigen"
pfade = ["@/eigen"]
[[sammlung]]
name = "normenpilot"
art = "normen"
ordner = "@/p"
''')
            Aufbau(k).ausfuehren(neu=True)
            d = Dienst(k)
            treffer = d.suchen("Adapterprobe")["treffer"]
            self.assertEqual({t["quelle"] for t in treffer}, {"D1", "N001"})
            self.assertEqual(d.suchen("Adapterprobe", sammlung="normenpilot")["treffer"][0]["quelle"], "N001")
            self.assertEqual(d.lesen("n001", 3)["normen"]["text"], "Seitentext")
            self.assertEqual(d.vervollstaendigen("N00")["vorschlaege"][0]["nummer"], "N001")
            fehler = d.suchen("kaputt")["treffer"]
            self.assertEqual(fehler[0]["titel"], "Normensuche nicht erreichbar")
        finally:
            o.aufraeumen()


class TestOrdnerQuelle(unittest.TestCase):
    def test_ausschluesse_und_pruefsumme(self):
        o = hilfe.Ordner()
        try:
            o.datei("s/a.pdf", b"x" * 10)
            o.datei("s/~$sperre.docx", b"x")
            o.datei("s/Thumbs.db", b"x")
            o.datei("s/Alt/b.pdf", b"x")
            o.datei("s/code.py", b"x")
            o.datei("s/.git/c.txt", b"x")
            k = o.konfig('[[sammlung]]\nname = "s"\npfade = ["@/s"]\nausschluss_ordner = ["Alt"]\n')
            q = quellen.quelle_fuer(k.sammlungen[0], k)
            self.assertEqual([e.rel for e in q.eintraege()], ["a.pdf"])
            gross = o.datei("gross.bin", b"a" * (17 * 2**20))
            self.assertTrue(quellen.pruefsumme(gross, gross.stat().st_size).startswith("schnell:"))
            self.assertEqual(len(quellen.pruefsumme(o.wurzel / "s/a.pdf", 10)), 64)
        finally:
            o.aufraeumen()


if __name__ == "__main__":
    unittest.main()

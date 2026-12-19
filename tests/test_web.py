# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Weboberfläche: nur 127.0.0.1, Host- und Origin-Prüfung, CSP, kein Pfadausbruch, API."""
import http.client
import json
import os
import re
import threading
import unittest
from unittest import mock

import hilfe
from dokumentensuche import web


class TestWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = hilfe.Ordner()
        cls.k, _ = hilfe.alles(cls.o)
        cls.httpd = web.server(cls.k, 0)
        cls.port = cls.httpd.server_address[1]
        cls.faden = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.faden.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.o.aufraeumen()

    def anfrage(self, methode, pfad, koerper=None, host=None, origin=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        kopf = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin is not None:
            kopf["Origin"] = origin
        daten = json.dumps(koerper).encode() if koerper is not None else None
        if daten is not None:
            kopf["Content-Type"] = "application/json"
        c.request(methode, pfad, body=daten, headers=kopf)
        r = c.getresponse()
        inhalt = r.read()
        c.close()
        try:
            return r.status, json.loads(inhalt), dict(r.getheaders())
        except ValueError:
            return r.status, inhalt.decode(), dict(r.getheaders())

    def post(self, pfad, koerper, origin="eigen"):
        return self.anfrage("POST", pfad, koerper, origin=f"http://127.0.0.1:{self.port}" if origin == "eigen"
                            else origin)

    def test_nur_loopback(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_statische_dateien_und_kopfzeilen(self):
        status, html, kopf = self.anfrage("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotRegex(html, r"<script>[^<]", "keine Inline-Skripte")
        self.assertNotRegex(html, r"(?i)(src|href)=\"https?://", "keine fremden Quellen")
        self.assertIn("default-src 'self'", kopf["Content-Security-Policy"])
        self.assertEqual(kopf["X-Content-Type-Options"], "nosniff")
        for datei in ("/app.js", "/app.css", "/favicon.svg"):
            status, text, _ = self.anfrage("GET", datei)
            self.assertEqual(status, 200)
            self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1|www\.w3\.org/2000/svg)", datei)
        _, js, _ = self.anfrage("GET", "/app.js")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("eval(", js)

    def test_fremder_host_abgelehnt(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1:1"):
            self.assertEqual(self.anfrage("GET", "/api/status", host=host)[0], 403, host)
        self.assertEqual(self.anfrage("GET", "/api/status", host=f"localhost:{self.port}")[0], 200)

    def test_suchen_und_vervollstaendigen(self):
        status, r, _ = self.anfrage("GET", "/api/suchen?q=Sonneneintragskennwert&n=5&vorschlag=1")
        self.assertEqual(status, 200)
        self.assertEqual(r["treffer"][0]["bezeichnung"], "DIN 4108-2")
        self.assertEqual(r["vorschlaege"], [], "ohne KI keine Vorschläge")
        status, v, _ = self.anfrage("GET", "/api/vervollstaendigen?q=bv25")
        self.assertEqual(v["vorschlaege"][0]["nummer"], "BV-25-117")
        quelle = r["treffer"][0]["quelle"]
        self.assertEqual(self.anfrage("GET", f"/api/lesen?quelle={quelle}&seite=3")[0], 200)
        self.assertEqual(self.anfrage("GET", f"/api/verknuepfung?quelle={quelle}")[0], 200)
        self.assertEqual(self.anfrage("GET", "/api/synonyme")[1], {"vorschlaege": []})
        self.assertEqual(self.anfrage("GET", "/api/suchen?q=")[0], 400)
        self.assertEqual(self.anfrage("GET", "/api/gibtsnicht")[0], 404)
        self.assertEqual(self.anfrage("GET", "/api/lesen?quelle=D9999")[0], 400)

    def test_xss_bleibt_text(self):
        # < und > sind in Windows-Dateinamen verboten; dort ein Name mit ' und &
        name = "x' onmouseover='alert(1)&amp;.txt" if os.name == "nt" else "<img src=x onerror=alert(1)>.txt"
        self.o.datei(f"recht/{name}", "<script>alert(1)</script> Spezialbegriff")
        from dokumentensuche.aufbau import Aufbau
        Aufbau(self.k).ausfuehren()
        _, r, kopf = self.anfrage("GET", "/api/suchen?q=Spezialbegriff")
        self.assertTrue(kopf["Content-Type"].startswith("application/json"))
        self.assertIn("<script>", r["treffer"][0]["auszug"], "Rohtext, die Oberfläche setzt nur textContent")

    def test_post_nur_mit_eigenem_origin(self):
        _, r, _ = self.anfrage("GET", "/api/suchen?q=Sonneneintragskennwert")
        quelle = r["treffer"][0]["quelle"]
        for origin in (None, "http://evil.example", f"http://127.0.0.1:{self.port}.evil.example"):
            self.assertEqual(self.post("/api/oeffnen", {"quelle": quelle}, origin)[0], 403, origin)
        with mock.patch.object(web, "oeffnen") as geoeffnet:
            status, antwort, _ = self.post("/api/oeffnen", {"quelle": quelle})
            self.assertEqual(status, 200)
            self.assertTrue(antwort["geoeffnet"].endswith("DIN 4108"))
            status, antwort, _ = self.post("/api/oeffnen", {"quelle": quelle, "was": "datei"})
            self.assertTrue(antwort["geoeffnet"].endswith(".pdf"))
            self.assertEqual(geoeffnet.call_count, 2)

    def test_kein_pfadausbruch(self):
        with mock.patch.object(web, "oeffnen") as geoeffnet:
            for koerper in ({"quelle": "/etc/passwd"}, {"quelle": "../../etc"}, {"pfad": "/etc"}, {"quelle": None},
                            {"quelle": "D9999"}):
                self.assertEqual(self.post("/api/oeffnen", koerper)[0], 400, koerper)
            self.assertEqual(self.post("/api/unbekannt", {})[0], 404)
            self.assertEqual(self.post("/api/synonyme", {"nr": None})[0], 400)
            geoeffnet.assert_not_called()
        draussen = self.o.wurzel / "draussen"
        draussen.mkdir()
        self.assertFalse(web.innerhalb(draussen, self.k))
        self.assertTrue(web.innerhalb(self.o.wurzel / "normen" / "DIN 4108", self.k))
        verweis = self.o.wurzel / "normen" / "verweis"
        os.symlink(draussen, verweis)
        try:
            self.assertFalse(web.innerhalb(verweis, self.k), "Verknüpfung nach draußen zählt nicht")
        finally:
            verweis.unlink()

    def test_oeffnen_befehl(self):
        aufrufe = []
        web.oeffnen("/x", "Linux", lambda befehl, **_: aufrufe.append(befehl))
        web.oeffnen("/x", "Darwin", lambda befehl, **_: aufrufe.append(befehl))
        self.assertEqual(aufrufe, [["xdg-open", "/x"], ["open", "/x"]])

        def fehlt(befehl, **_):
            raise FileNotFoundError(befehl[0])
        with self.assertRaisesRegex(ValueError, "Kein Dateimanager"):
            web.oeffnen("/x", "Linux", fehlt)

    def test_nachfuehren(self):
        schritte = iter([False, False, True])
        stark = web.leistung.ermitteln({"frei_mb": 4096, "kerne": 4}, {"DOKUMENTENSUCHE_MODUS": "stark"})
        with mock.patch.object(web.leistung, "modus", return_value=stark):
            self.o.datei("recht/nachgefuehrt.txt", "Nachführbegriff")
            dienst = self.httpd.RequestHandlerClass.dienst
            web.nachfuehren(self.k, dienst, threading.Event(), warten=lambda s: next(schritte))
        self.assertTrue(dienst.suchen("Nachführbegriff")["treffer"])


if __name__ == "__main__":
    unittest.main()

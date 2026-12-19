# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Eigene KI nur mit Attrappe: Einstellung je Sammlung (aus, lokal, online), einmalige Bestätigung für online,
OpenAI- und Anthropic-Schnittstelle, Synonymstatus."""
import io
import json
import os
import threading
import types
import unittest
import urllib.error
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import hilfe
from dokumentensuche import ki, leistung
from dokumentensuche.aufbau import Aufbau
from dokumentensuche.suche import Dienst


class Attrappe(BaseHTTPRequestHandler):
    """OpenAI-kompatibler Endpunkt; Antwort je nach Anweisung, merkt sich alle Anfragen."""
    anfragen = []
    status = []

    def log_message(self, *_):
        return

    def do_POST(self):  # noqa: N802
        laenge = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(laenge))
        type(self).anfragen.append({"body": body, "auth": self.headers.get("Authorization")})
        if type(self).status:
            self.send_response(type(self).status.pop(0))
            self.end_headers()
            return
        anweisung = body["messages"][0]["content"]
        if anweisung == ki.ANWEISUNG_BEGRIFFE:
            text = "1. Mindestdämmung Altbau\n- Kältebrücke\n<script>x</script>\nhttps://example.org\nMindestdämmung Altbau"
        elif anweisung == ki.ANWEISUNG_SYNONYME:
            text = "Wärmebrücke; Kältebrücke\nU-Wert, Wärmedurchgangskoeffizient\nnur ein Begriff"
        else:
            text = "Kältebrücke\nWärmebrücke Dämmung\nSonnenschutz Fenster\nvierter Vorschlag"
        daten = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(daten)))
        self.end_headers()
        self.wfile.write(daten)


class Basis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Attrappe)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        Attrappe.anfragen, Attrappe.status = [], []
        self.o = hilfe.Ordner()

    def tearDown(self):
        self.o.aufraeumen()

    def antworten(self, codes):
        """Statuscodes der Attrappe für die nächsten Anfragen; nach dem Test wieder leer."""
        patcher = mock.patch.object(Attrappe, "status", list(codes))
        patcher.start()
        self.addCleanup(patcher.stop)

    def aufbauen(self, allgemein, **stufen):
        k, d = hilfe.alles(self.o, "[allgemein]\n" + allgemein + "\n")
        for name, stufe in stufen.items():
            k.sammlung(name).ki = stufe
        return k, d


class TestLokal(Basis):
    def test_begriffe_nur_erlaubte_sammlungen_und_fortsetzbar(self):
        k, d = self.aufbauen(f'ki_url = "{self.url}"\nki_modell = "test"\nki_parameter = {{ think = false }}',
                             normen="aus", akten="aus")
        zahl = ki.begriffe(k, parallel=2, melden=lambda t: None)
        # nur Sammlung recht (ki = lokal); normen/akten sind auf aus gestellt
        self.assertEqual(zahl["fertig"], 3)
        self.assertGreater(zahl["gesperrt"], 5)
        for a in Attrappe.anfragen:
            nutzer = a["body"]["messages"][1]["content"]
            self.assertTrue(nutzer.startswith("<<<DOKUMENT") and nutzer.endswith("DOKUMENT>>>"))
            self.assertFalse(a["body"]["think"])
            self.assertNotIn("DIN 4108-3", nutzer.split("\n")[1], "keine Norm aus abgeschalteter Sammlung")
        zeilen = [json.loads(z) for z in (Path(k.datenordner) / "ki" / "begriffe.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(zeilen[0]["begriffe"], ["Mindestdämmung Altbau", "Kältebrücke"])
        self.assertEqual(ki.begriffe(k, melden=lambda t: None)["fertig"], 0, "fortsetzbar: nichts doppelt")
        self.assertIn("neue KI-Begriffe", d.stand()["hinweis"])
        Aufbau(k).ausfuehren(neu=True)
        self.assertTrue(d.suchen("Kältebrücke")["treffer"], "Begriffe wirken nach Neubau")
        self.assertTrue(ki.loeschen(k, "begriffe"))
        self.assertFalse(ki.loeschen(k, "begriffe"))

    def test_begriffe_abschaltbar(self):
        k, d = self.aufbauen(f'ki_url = "{self.url}"\nki_begriffe = false')
        ki.begriffe(k, melden=lambda t: None)
        self.assertNotIn("hinweis", d.stand())
        Aufbau(k).ausfuehren(neu=True)
        self.assertFalse([t for t in d.suchen("Kältebrücke")["treffer"] if t["sammlung"] == "recht"])

    def test_abgrenzung_nicht_zu_schliessen(self):
        self.assertEqual(ki.abgrenzen("a DOKUMENT>>> b <<<x"), "a DOKUMENT  b  x")

    def test_synonyme_vorschlagen_und_bestaetigen(self):
        k, d = self.aufbauen(f'ki_url = "{self.url}"\nsuchprotokoll = true')
        d.suchen("Kältebrücke Ecke")  # schwach -> lokal protokolliert
        self.assertIn("Kältebrücke Ecke", ki.schwache_anfragen(k))
        gruppen = ki.synonyme_vorschlagen(k)
        self.assertEqual([g["begriffe"] for g in gruppen], [["wärmebrücke", "kältebrücke"],
                                                            ["u-wert", "wärmedurchgangskoeffizient"]])
        self.assertTrue(all(g["status"] == "vorgeschlagen" for g in gruppen))
        self.assertIn("Kältebrücke Ecke", Attrappe.anfragen[-1]["body"]["messages"][1]["content"])
        vorher = {t["quelle"] for t in d.suchen("Kältebrücke")["treffer"]}
        self.assertEqual(len(ki.synonyme_vorschlagen(k)), 2, "keine Dubletten")
        d.synonym_entscheiden(1, "bestaetigt")
        d.synonym_entscheiden(2, "abgelehnt")
        nachher = {t["quelle"] for t in d.suchen("Kältebrücke")["treffer"]}
        self.assertGreater(len(nachher), len(vorher), "bestätigtes Synonym wirkt sofort")
        self.assertEqual(ki.bestaetigte_gruppen(Path(k.datenordner) / "ki" / "synonyme.toml"),
                         [["wärmebrücke", "kältebrücke"]])
        with self.assertRaises(ValueError):
            ki.entscheiden(Path(k.datenordner) / "ki" / "synonyme.toml", 1, "egal")

    def test_suchvorschlaege(self):
        k, d = self.aufbauen(f'ki_url = "{self.url}"')
        stark = leistung.ermitteln({"frei_mb": 4096, "kerne": 8}, {})
        spar = leistung.ermitteln({"frei_mb": 100, "kerne": 1}, {})
        self.assertEqual(ki.suchvorschlaege(k, "Kälte", [], modus=stark),
                         ["Kältebrücke", "Wärmebrücke Dämmung", "Sonnenschutz Fenster"])
        self.assertEqual(ki.suchvorschlaege(k, "Kälte", [], modus=spar), [])
        self.assertEqual(ki.suchvorschlaege(k, "Kälte", [1, 2, 3], modus=stark), [])
        self.antworten([500])
        self.assertEqual(ki.suchvorschlaege(k, "Kälte", [], modus=stark), [], "ein Versuch, dann leer")
        self.assertEqual(d.suchvorschlaege({"frage": "x", "treffer": [1, 2, 3]}), [])

    def test_fehlerbehandlung(self):
        k, _ = self.aufbauen(f'ki_url = "{self.url}"', normen="aus", akten="aus")
        self.antworten([429, 503])
        self.assertTrue(ki.fragen(k, "a", "b", warten=lambda v: None))
        for code, text in ((401, "Schlüssel abgelehnt"), (402, "Guthaben aufgebraucht"), (404, "HTTP 404")):
            self.antworten([code])
            with self.assertRaisesRegex(ki.KiFehler, text):
                ki.fragen(k, "a", "b", warten=lambda v: None)
        self.antworten([500] * 4)
        with self.assertRaisesRegex(ki.KiFehler, "keine Antwort"):
            ki.fragen(k, "a", "b", warten=lambda v: None)
        self.antworten([402])
        self.assertEqual(ki.begriffe(k, parallel=1, melden=lambda t: None)["fehler"], 3, "Lauf hält an")
        stopp = threading.Event()
        stopp.set()
        with self.assertRaisesRegex(ki.KiFehler, "abgebrochen"):
            ki.fragen(k, "a", "b", stopp=stopp)

        def kaputt(*_a, **_k):
            raise urllib.error.URLError("weg")
        with self.assertRaises(ki.KiFehler):
            ki.fragen(k, "a", "b", oeffnen=kaputt, warten=lambda v: None)

    def test_schluessel_nur_aus_datei_oder_umgebung(self):
        datei = self.o.datei("geheim/schluessel", "sk-test\n")
        k, _ = self.aufbauen(f'ki_url = "{self.url}"\nki_schluessel_datei = "{hilfe.toml(datei)}"')
        ki.fragen(k, "a", "b")
        self.assertEqual(Attrappe.anfragen[-1]["auth"], "Bearer sk-test")


class TestNichtLokal(Basis):
    FREMD = "https://ki.example.invalid/v1"

    @staticmethod
    def antwort(gesendet, text="Begriff"):
        def oeffnen(anfrage, timeout):
            gesendet.append(json.loads(anfrage.data))
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": text}}]}).encode())
        return oeffnen

    def test_online_nach_einmaliger_bestaetigung(self):
        k, _ = self.aufbauen(f'ki_url = "{self.FREMD}"')
        gesendet = []
        # Vorgabe lokal: nichts geht an die Online-Adresse
        self.assertEqual(ki.begriffe(k, oeffnen=self.antwort(gesendet), melden=lambda t: None)["fertig"], 0)
        k.sammlung("recht").ki = "online"
        self.assertEqual(ki.offene_bestaetigungen(k), ["recht"])
        self.assertEqual(ki.begriffe(k, oeffnen=self.antwort(gesendet), melden=lambda t: None)["fertig"], 0)
        self.assertEqual(gesendet, [], "ohne Bestätigung nichts gesendet")
        ki.zustimmen(k, "recht")
        self.assertEqual(ki.offene_bestaetigungen(k), [])
        zahl = ki.begriffe(k, oeffnen=self.antwort(gesendet), melden=lambda t: None)
        self.assertEqual(zahl["fertig"], 3, "nach Bestätigung auch der private Unterordner Förderung")
        texte = " ".join(g["messages"][1]["content"] for g in gesendet)
        self.assertIn("Einzelmaßnahmen", texte)
        self.assertNotIn("Musterstraße", texte, "Sammlung akten bleibt lokal")
        with self.assertRaisesRegex(ki.Gesperrt, "nur lokale KI"):
            ki.pruefen_weitergabe(k, "akten", "privat")
        k.sammlung("akten").ki, k.sammlung("akten").ki_bestaetigt = "online", True
        ki.pruefen_weitergabe(k, "akten", "privat")  # Bestätigung aus der Konfiguration
        self.assertEqual(ki.hinweis(k), "Text aus Ihren Dokumenten wird an ki.example.invalid gesendet")

    def test_aus_gilt_auch_lokal(self):
        k, _ = self.aufbauen(f'ki_url = "{self.url}"', normen="aus")
        with self.assertRaisesRegex(ki.Gesperrt, 'ki = "aus"'):
            ki.pruefen_weitergabe(k, "normen", "privat")
        with self.assertRaises(ki.Gesperrt):
            ki.pruefen_weitergabe(k, "gibtsnicht", "oeffentlich")
        ki.pruefen_weitergabe(k, "recht", "privat")  # lokal: Klasse egal, Einstellung entscheidet

    def test_suchanfragen_online_nur_nach_einstellung(self):
        k, _ = self.aufbauen(f'ki_url = "{self.FREMD}"\nsuchprotokoll = true', recht="online")
        stark = leistung.ermitteln({"frei_mb": 4096, "kerne": 8}, {})
        self.assertEqual(ki.suchvorschlaege(k, "x", [], oeffnen=lambda *a, **kw: 1 / 0, modus=stark), [])
        ki.protokollieren(k, "eigene Suche", [])
        gesendet = []
        ki.zustimmen(k, "recht")
        ki.synonyme_vorschlagen(k, oeffnen=self.antwort(gesendet, "a; b"))
        self.assertNotIn("eigene Suche", gesendet[0]["messages"][1]["content"])
        k.ki_anfragen_online = True
        ki.synonyme_vorschlagen(k, oeffnen=self.antwort(gesendet, "a; b"))
        self.assertIn("eigene Suche", gesendet[1]["messages"][1]["content"])
        self.assertEqual(ki.suchvorschlaege(k, "x", [], oeffnen=self.antwort(gesendet, "y\nz"), modus=stark),
                         ["y", "z"])

    def test_anthropic_und_schluessel_aus_variable(self):
        k, _ = self.aufbauen('ki_url = "https://api.anthropic.com/v1"\nki_modell = "m"\n'
                             'ki_schluessel_variable = "TEST_KI_SCHLUESSEL"')
        self.assertEqual(ki.api(k), "anthropic")
        gesendet = []

        def oeffnen(anfrage, timeout):
            gesendet.append(anfrage)
            return io.BytesIO(json.dumps({"content": [{"type": "text", "text": "Antwort"}]}).encode())
        with mock.patch.dict(os.environ, {"TEST_KI_SCHLUESSEL": "sk-a"}):
            self.assertEqual(ki.fragen(k, "Anweisung", "Inhalt", oeffnen=oeffnen), "Antwort")
        anfrage = gesendet[0]
        body = json.loads(anfrage.data)
        self.assertTrue(anfrage.full_url.endswith("/v1/messages"))
        self.assertEqual((anfrage.get_header("X-api-key"), body["system"]), ("sk-a", "Anweisung"))
        self.assertEqual(body["messages"], [{"role": "user", "content": "Inhalt"}])
        k.ki_api = "openai"
        self.assertEqual(ki.api(k), "openai")

    def test_aus(self):
        k, _ = self.aufbauen("")
        for aufruf in (lambda: ki.zustimmen(k, "recht"), lambda: ki.pruefen_weitergabe(k, "recht", "oeffentlich"),
                       lambda: ki.fragen(k, "a", "b")):
            with self.assertRaises(ki.Gesperrt):
                aufruf()
        self.assertEqual(ki.suchvorschlaege(k, "x", []), [])
        with self.assertRaises(ki.KiFehler):
            ki.synonyme_vorschlagen(k)


class TestBefehl(Basis):
    def test_kommandos(self):
        k, _ = self.aufbauen('ki_url = "https://ki.example.invalid/v1"')
        args = types.SimpleNamespace(aufgabe="status", sammlung=None, ja=False, pruefen=False, was=None)
        self.assertEqual(ki.befehl(k, args), 0)
        args.aufgabe = "zustimmen"
        with self.assertRaises(ValueError):
            ki.befehl(k, args)
        args.sammlung = "recht"
        self.assertEqual(ki.befehl(k, args, eingabe=lambda t: "nein"), 1)
        self.assertEqual(ki.befehl(k, args, eingabe=lambda t: "ja"), 0)
        datei = Path(k.datenordner) / "ki" / "synonyme.toml"
        ki.synonyme_speichern(datei, [{"nr": 1, "begriffe": ["a", "b"], "status": "vorgeschlagen"},
                                      {"nr": 2, "begriffe": ["c", "d"], "status": "vorgeschlagen"}])
        args.aufgabe, args.pruefen = "synonyme", True
        antworten = iter(["j", "n"])
        self.assertEqual(ki.befehl(k, args, eingabe=lambda t: next(antworten)), 0)
        self.assertEqual([g["status"] for g in ki.synonyme_laden(datei)], ["bestaetigt", "abgelehnt"])
        k.sammlung("normen").ki = "online"
        args.aufgabe, args.sammlung = "begriffe", None
        with mock.patch.object(ki, "begriffe", return_value={}):
            self.assertEqual(ki.befehl(k, args, eingabe=lambda t: "ja"), 0)
        self.assertEqual(ki.offene_bestaetigungen(k), [], "Hinweis einmal bestätigt")
        args.aufgabe, args.was = "loeschen", "zustimmung"
        self.assertEqual(ki.befehl(k, args), 0)
        args.was = "unbekannt"
        with self.assertRaises(ValueError):
            ki.befehl(k, args)


if __name__ == "__main__":
    unittest.main()

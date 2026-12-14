# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Kommandozeile, Prüffragen und MCP-Server über stdio."""
import asyncio
import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest
from unittest import mock

import hilfe
from dokumentensuche import cli


def lauf(*argumente):
    aus, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(aus), contextlib.redirect_stderr(err):
        code = cli.main(list(argumente))
    return code, aus.getvalue(), err.getvalue()


class TestCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = hilfe.Ordner()
        hilfe.normsammlung(cls.o)
        hilfe.projekte(cls.o)
        cls.pfad = cls.o.datei("k.toml", hilfe.KONFIG.replace("@", str(cls.o.wurzel)))
        cls.umgebung = mock.patch.dict(os.environ, {"DOKUMENTENSUCHE_HOME": str(cls.o.daten)})
        cls.umgebung.start()

    @classmethod
    def tearDownClass(cls):
        cls.umgebung.stop()
        cls.o.aufraeumen()

    def k(self, *argumente):
        return lauf("--konfig", str(self.pfad), *argumente)

    def test_ablauf(self):
        code, aus, _ = self.k("status", "--ohne-pruefung")
        self.assertEqual(code, 0)
        self.assertIn("Datenbank vorbereiten: noch kein Index", aus)
        code, aus, _ = self.k("aufbauen", "--neu")
        self.assertEqual(json.loads(aus[aus.index("{"):])["neu"], 15)
        code, aus, _ = self.k("suchen", "Sonneneintragskennwert", "-n", "3")
        self.assertIn("DIN 4108-2 · Norm · 2013-02 · neueste", aus)
        self.assertIn("»Sonneneintragskennwert«", aus)
        self.assertIn("→ Tabelle 3", aus)
        code, aus, _ = self.k("suchen", "Sonneneintragskennwert", "--json")
        quelle = json.loads(aus)["treffer"][0]["quelle"]
        self.assertIn("BV-26-001", self.k("vervollstaendigen", "bv26")[1])
        self.assertIn("Tabelle 3", self.k("lesen", quelle, "--seite", "3")[1])
        self.assertIn("verweist_auf", self.k("verknuepfung", quelle)[1])
        self.assertIn("dokumente", self.k("status")[1])
        self.assertEqual(json.loads(lauf("modus")[1])["modus"], "sparsam")
        fragen = self.o.datei("fragen.toml", '[[frage]]\ntext = "Sonneneintragskennwert"\nerwartet = ["4108"]\n'
                                             '[[frage]]\ntext = "Glaser"\nerwartet = ["DIN 4108-3"]\n'
                                             '[[frage]]\ntext = "nichts passt"\nerwartet = ["DIN 9999"]\n')
        code, aus, _ = self.k("pruefen", str(fragen), "--json")
        erg = json.loads(aus)
        self.assertEqual((erg["top1"], erg["top5"], erg["fragen"]), (2, 2, 3))
        code, aus, _ = self.k("pruefen", str(fragen), "--json")
        self.assertEqual(json.loads(aus)["vorher"]["top1"], 2)
        self.assertEqual(self.k("zusatz", "liste")[0], 0)
        self.assertEqual(self.k("ki", "status")[0], 0)

    def test_fehler(self):
        code, _, err = self.k("suchen", "x", "-n", "99")
        self.assertEqual(code, 2)
        self.assertIn("Fehler", err)
        code, _, err = lauf("--konfig", str(self.o.wurzel / "fehlt.toml"), "status")
        self.assertEqual(code, 2)
        leer = self.o.datei("leer.toml", "")
        with self.assertRaises(ValueError):
            from dokumentensuche import pruefung
            pruefung.fragen_laden(leer)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "Baustein MCP nicht installiert")
class TestMcp(unittest.TestCase):
    def test_im_prozess(self):
        from dokumentensuche import mcp_server
        o = hilfe.Ordner()
        try:
            k, _ = hilfe.alles(o)
            app = mcp_server.bauen(k)

            async def ablauf():
                ergebnisse = []
                for name, argumente in (("suchen", {"frage": "Glaser"}), ("vervollstaendigen", {"eingabe": "4108"}),
                                        ("status", {})):
                    ergebnisse.append(await app.call_tool(name, argumente))
                quelle = json.loads(ergebnisse[0][0][0].text)["treffer"][0]["quelle"]
                ergebnisse.append(await app.call_tool("lesen", {"quelle": quelle}))
                ergebnisse.append(await app.call_tool("verknuepfung", {"quelle": quelle}))
                return ergebnisse
            ergebnisse = asyncio.run(ablauf())
            self.assertEqual(len(ergebnisse), 5)
            self.assertIn("DIN 4108-3", ergebnisse[0][0][0].text)
        finally:
            o.aufraeumen()

    def test_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        o = hilfe.Ordner()
        try:
            k, _ = hilfe.alles(o)

            async def ablauf():
                umgebung = {"DOKUMENTENSUCHE_HOME": str(o.daten), "DOKUMENTENSUCHE_MODUS": "sparsam",
                            "PYTHONPATH": str(hilfe.PAKET), "PATH": os.environ.get("PATH", "")}
                server = StdioServerParameters(command=sys.executable, args=["-m", "dokumentensuche", "--konfig",
                                                                             k.quelle, "mcp"], env=umgebung)
                async with stdio_client(server) as (lesen, schreiben):
                    async with ClientSession(lesen, schreiben) as sitzung:
                        await sitzung.initialize()
                        werkzeuge = {w.name: w for w in (await sitzung.list_tools()).tools}
                        self.assertEqual(set(werkzeuge), {"suchen", "vervollstaendigen", "lesen", "verknuepfung",
                                                          "status"})
                        self.assertTrue(all(w.annotations.readOnlyHint for w in werkzeuge.values()))
                        r = (await sitzung.call_tool("suchen", {"frage": "Sonneneintragskennwert"})).structuredContent
                        self.assertEqual(r["treffer"][0]["bezeichnung"], "DIN 4108-2")
                        self.assertEqual(r["modus"], "sparsam")
                        v = (await sitzung.call_tool("vervollstaendigen", {"eingabe": "bv25"})).structuredContent
                        self.assertEqual(v["vorschlaege"][0]["nummer"], "BV-25-117")
                        q = r["treffer"][0]["quelle"]
                        s = (await sitzung.call_tool("lesen", {"quelle": q, "seite": 3})).structuredContent
                        self.assertIn("Tabelle 3", s["text"])
                        self.assertTrue((await sitzung.call_tool("verknuepfung", {"quelle": q})).structuredContent)
                        self.assertTrue((await sitzung.call_tool("status", {})).structuredContent["dokumente"])
            asyncio.run(ablauf())
        finally:
            o.aufraeumen()


if __name__ == "__main__":
    unittest.main()

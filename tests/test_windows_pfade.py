# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Windows: Pfade in der Konfiguration (/ statt \\, Fehler bei \\ in "…", Unterordner mit \\), Prüfung der Aufbausperre."""
import unittest
from pathlib import Path

import hilfe
from dokumentensuche import aufbau, konfig
from dokumentensuche.aufbau import Aufbau
from dokumentensuche.suche import Dienst


class TestWindowsPfade(unittest.TestCase):
    def setUp(self):
        self.o = hilfe.Ordner()
        self.addCleanup(self.o.aufraeumen)

    def test_backslash_in_doppelten_anfuehrungszeichen_mit_hinweis(self):
        text = '[[sammlung]]\nname = "a"\npfade = ["C:\\Users\\test\\Dokumente"]\n'
        with self.assertRaises(konfig.KonfigFehler) as fehler:
            konfig.aus_text(text, self.o.daten, "test.toml")
        meldung = str(fehler.exception)
        self.assertIn("test.toml", meldung)
        self.assertIn("C:/Ordner", meldung)
        self.assertIsInstance(fehler.exception, ValueError)

    def test_einfache_anfuehrungszeichen_und_doppelter_backslash(self):
        for wert in ("'C:\\Users\\test\\Dokumente'", '"C:\\\\Users\\\\test\\\\Dokumente"', '"C:/Users/test/Dokumente"'):
            k = konfig.aus_text(f'[[sammlung]]\nname = "a"\npfade = [{wert}]\n', self.o.daten)
            self.assertEqual(k.sammlungen[0].pfade[0].replace("\\", "/"), "C:/Users/test/Dokumente")

    def test_unterordner_mit_backslash(self):
        k = konfig.aus_text('[[sammlung]]\nname = "a"\npfade = ["/x"]\n'
                            "klassen = { 'Recht\\Gesetze' = \"oeffentlich\" }\n"
                            "ausschluss_ordner = ['Alt\\2019\\']\n", self.o.daten)
        s = k.sammlungen[0]
        self.assertEqual(s.klasse_fuer("Recht/Gesetze/GEG.pdf"), "oeffentlich")
        self.assertEqual(s.klasse_fuer("Recht/Merkblatt.pdf"), "privat")
        self.assertTrue(s.ausgeschlossen("Alt/2019/a.pdf"))
        self.assertFalse(s.ausgeschlossen("Alt/2020/a.pdf"))

    def test_aufbau_und_suche_mit_schraegstrich_pfaden(self):
        self.o.datei("a/Unter/notiz.txt", "Wärmebrücke am Fenstersturz")
        self.o.datei("a/Alt/alt.txt", "Wärmebrücke alt")
        k = self.o.konfig("[[sammlung]]\nname = \"a\"\npfade = [\"@/a\"]\nausschluss_ordner = ['Alt']\n"
                          "klassen = { 'Unter' = \"oeffentlich\" }\n")
        Aufbau(k, melden=lambda t: None).ausfuehren(neu=True)
        dienst = Dienst(k)
        self.addCleanup(dienst.schliessen)
        treffer = dienst.suchen("Wärmebrücke")["treffer"]
        self.assertEqual([Path(t["pfad"]).name for t in treffer], ["notiz.txt"])
        self.assertEqual(treffer[0]["klasse"], "oeffentlich")


class Kernel32:
    """Vorgetäuschtes kernel32: offen = Griff oder 0, code = Rückgabewert des Prozesses."""

    def __init__(self, offen=7, code=aufbau.NOCH_AKTIV, abfrage=True):
        self.offen, self.code, self.abfrage, self.geschlossen = offen, code, abfrage, []

    def OpenProcess(self, rechte, erben, pid):  # noqa: N802 - Name der Windows-API
        return self.offen

    def GetExitCodeProcess(self, griff, zeiger):  # noqa: N802
        zeiger._obj.value = self.code
        return self.abfrage

    def CloseHandle(self, griff):  # noqa: N802
        self.geschlossen.append(griff)


class TestWindowsProzess(unittest.TestCase):
    def test_laeuft_beendet_fremd_unbekannt(self):
        k = Kernel32()
        self.assertTrue(aufbau._lebt_windows(1234, k, lambda: 0))
        self.assertEqual(k.geschlossen, [7], "Griff geschlossen")
        self.assertFalse(aufbau._lebt_windows(1234, Kernel32(code=0), lambda: 0))
        self.assertTrue(aufbau._lebt_windows(1234, Kernel32(abfrage=False), lambda: 0))
        self.assertTrue(aufbau._lebt_windows(4, Kernel32(offen=0), lambda: aufbau.ZUGRIFF_VERWEIGERT))
        self.assertFalse(aufbau._lebt_windows(999999999, Kernel32(offen=0), lambda: 87))
        self.assertFalse(aufbau._lebt_windows(0, Kernel32(), lambda: 0))
        self.assertFalse(aufbau._lebt_windows(2 ** 40, Kernel32(), lambda: 0))


if __name__ == "__main__":
    unittest.main()

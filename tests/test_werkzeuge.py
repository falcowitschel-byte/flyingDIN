# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""werkzeuge/dateien_pruefen.py: nur erlaubte Dateien im Repository; werkzeuge/wheelhouse.py ohne Netz."""
import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from hilfe import PAKET

spec = importlib.util.spec_from_file_location("dateien_pruefen", PAKET / "werkzeuge" / "dateien_pruefen.py")
dateien = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dateien)
spec = importlib.util.spec_from_file_location("wheelhouse", PAKET / "werkzeuge" / "wheelhouse.py")
wheelhouse = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wheelhouse)


class TestDateiliste(unittest.TestCase):
    def test_interne_dateien_nicht_erlaubt(self):
        muster = dateien.muster_lesen()
        self.assertEqual(dateien.nicht_erlaubt(
            ["README.md", "dokumentensuche/web.py", "tests/daten/zerlegung_gold.json", "KONZEPT.md", "STATUS.md",
             "AENDERUNGEN.md", "pilot/normen.toml", "tests/x/a.py", "profile_ki.jsonl"], muster),
            ["AENDERUNGEN.md", "KONZEPT.md", "STATUS.md", "pilot/normen.toml", "profile_ki.jsonl", "tests/x/a.py"])

    def test_alle_auszuliefernden_dateien_erlaubt(self):
        """Jede Datei im Paketordner, die .gitignore nicht ausschließt, steht in der Liste."""
        ignoriert = ("KONZEPT.md", "STATUS.md", "AENDERUNGEN.md", "REGELN-AGENTEN.md")
        alle = []
        for wurzel, ordner, namen in os.walk(PAKET):
            ordner[:] = [o for o in ordner if o not in ("pilot", "betrieb", "__pycache__", ".git", "dist", "wheelhouse")]
            alle += [os.path.relpath(os.path.join(wurzel, n), PAKET).replace(os.sep, "/") for n in namen
                     if n not in ignoriert and not n.endswith((".pyc", ".coverage")) and n != "coverage.xml"]
        self.assertEqual(dateien.nicht_erlaubt(alle, dateien.muster_lesen()), [])

    def test_hauptprogramm(self):
        for liste, code in ((["README.md"], 0), (["README.md", "STATUS.md"], 1)):
            ausgabe = io.StringIO()
            with mock.patch.object(dateien, "git_dateien", return_value=liste), contextlib.redirect_stdout(ausgabe):
                self.assertEqual(dateien.main(), code)
        self.assertIn("nicht erlaubt: STATUS.md", ausgabe.getvalue())

    def test_git_aufruf(self):
        lauf = mock.Mock(stdout="README.md\nLICENSE\n")
        with mock.patch.object(dateien.subprocess, "run", return_value=lauf) as run:
            self.assertEqual(dateien.git_dateien(), ["README.md", "LICENSE"])
        self.assertEqual(run.call_args.args[0], ["git", "ls-files"])


class TestWheelhouse(unittest.TestCase):
    def test_marker(self):
        windows = wheelhouse.PLATTFORMEN["windows"]["umgebung"]
        self.assertTrue(wheelhouse.gilt("", windows))
        self.assertTrue(wheelhouse.gilt(' sys_platform == "win32"', windows))
        self.assertFalse(wheelhouse.gilt(' platform_system != "Windows"', windows))
        with self.assertRaises(ValueError):
            wheelhouse.gilt(' python_version < "3.13"', windows)

    def test_auswahl_nur_zielplattform(self):
        with tempfile.TemporaryDirectory() as tmp:
            sperre = Path(tmp) / "x.lock"
            sperre.write_text('# Kopf\na==1 \\\n    --hash=sha256:aa\nb==2 ; sys_platform == "win32" \\\n'
                              '    --hash=sha256:bb\n', encoding="utf-8")
            linux = wheelhouse.auswahl(sperre, wheelhouse.PLATTFORMEN["linux"]["umgebung"])
            windows = wheelhouse.auswahl(sperre, wheelhouse.PLATTFORMEN["windows"]["umgebung"])
        self.assertEqual(linux, "a==1 \\\n    --hash=sha256:aa\n")
        self.assertIn("b==2 \\\n    --hash=sha256:bb", windows)
        self.assertNotIn("win32", windows)

    def test_bauen_mit_probeinstallation(self):
        befehle = []

        def pip(befehl, check):
            self.assertTrue(check)
            befehle.append(befehl)
            if "download" in befehl:
                ordner = Path(befehl[befehl.index("-d") + 1])
                ordner.mkdir(parents=True, exist_ok=True)
                (ordner / f"paket{len(befehle)}-1.0-py3-none-any.whl").write_bytes(b"x")
        with tempfile.TemporaryDirectory() as tmp:
            archiv = wheelhouse.bauen(tmp, "windows", ["reranker", "mcp"], pip)
            with zipfile.ZipFile(archiv) as z:
                namen = sorted(Path(n).name for n in z.namelist())
            summe = (Path(tmp) / f"{archiv.name}.sha256").read_text(encoding="utf-8")
        self.assertTrue(archiv.name.endswith("-windows-cp314-mcp-reranker.zip"))
        self.assertEqual(len(befehle), 4, "drei Sperrdateien laden, dann eine Probeinstallation")
        self.assertIn("requirements-mcp.lock", namen)
        self.assertTrue(summe.endswith(f"  {archiv.name}\n"))
        probe = befehle[-1]
        for schalter in ("--dry-run", "--no-index", "--require-hashes", "win_amd64"):
            self.assertIn(schalter, probe)
        self.assertEqual(probe[probe.index("--python-version") + 1], "3.14")
        self.assertEqual(probe.count("-r"), 3)

    def test_bauen_python_fassung(self):
        befehle = []

        def pip(befehl, check):
            befehle.append(befehl)
            if "download" in befehl:
                Path(befehl[befehl.index("-d") + 1]).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            archiv = wheelhouse.bauen(tmp, "linux", (), pip, python="3.12")
            self.assertTrue(archiv.name.endswith("-linux-cp312.zip"))
            with self.assertRaises(ValueError):
                wheelhouse.bauen(tmp, "linux", (), pip, python="3.11")
        self.assertTrue(all(b[b.index("--python-version") + 1] == "3.12" for b in befehle))


if __name__ == "__main__":
    unittest.main()

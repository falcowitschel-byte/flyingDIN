# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Wheelhouse für die Installation ohne Internet erzeugen (Release-Artefakt, nicht im Repository).

Aufruf auf einem Rechner mit Internet:
    python3 werkzeuge/wheelhouse.py dist linux                  # manylinux x86_64, Python 3.14
    python3 werkzeuge/wheelhouse.py dist windows --python 3.12  # win_amd64, Python 3.12
    python3 werkzeuge/wheelhouse.py dist linux [--mcp] [--reranker] [--semantik]
Ergebnis: dist/dokumentensuche-<version>-wheelhouse-<plattform>-cp3xx[-mcp][-reranker][-semantik].zip und .sha256.
Jede Datei wird gegen requirements*.lock geprüft (pip --require-hashes). Danach löst eine Probeinstallation ohne
Netz (pip --dry-run --no-index) alle Abhängigkeiten aus dem Wheelhouse auf; fehlt eine in den Sperrdateien, bricht
der Bau ab.
"""
import argparse
import hashlib
import re
import shutil
import subprocess  # nosec B404 # fester pip-Aufruf ohne Shell
import sys
import tempfile
import zipfile
from pathlib import Path

PAKET = Path(__file__).resolve().parents[1]
PLATTFORMEN = {
    "linux": {"tags": ["manylinux2014_x86_64", "manylinux_2_17_x86_64", "manylinux_2_28_x86_64"],
              "umgebung": {"sys_platform": "linux", "platform_system": "Linux"}},
    "windows": {"tags": ["win_amd64"], "umgebung": {"sys_platform": "win32", "platform_system": "Windows"}},
}
MARKER = re.compile(r'^\s*(sys_platform|platform_system)\s*(==|!=)\s*"([^"]+)"\s*$')


def gilt(marker, umgebung):
    """Nur die in den Sperrdateien benutzten Marker: sys_platform/platform_system ==/!= "…"."""
    if not marker.strip():
        return True
    m = MARKER.match(marker)
    if not m:
        raise ValueError(f"Marker nicht unterstützt: {marker}")
    gleich = umgebung[m.group(1)] == m.group(3)
    return gleich if m.group(2) == "==" else not gleich


EXTRAS = ("mcp", "reranker", "semantik")  # optionale Bausteine mit eigener Sperrdatei
GLEICH = {"semantik": "reranker"}  # gleiche Pakete: Sperrdatei nur einmal auflösen
PYTHON = ("3.12", "3.13", "3.14")  # unterstützte Fassungen (pyproject.toml requires-python)


def auswahl(sperrdatei, umgebung):
    """Sperrdatei ohne Marker, nur mit den Paketen der Zielplattform (pip wertet Marker sonst lokal aus)."""
    bloecke = re.split(r"\n(?=\S)", sperrdatei.read_text(encoding="utf-8"))
    aus = []
    for block in bloecke:
        if block.startswith("#") or not block.strip():
            continue
        kopf, _, rest = block.partition(" \\\n")
        anforderung, _, marker = kopf.partition(";")
        if gilt(marker, umgebung):
            aus.append(anforderung.strip() + " \\\n" + rest)
    return "\n".join(aus) + "\n"


def version():
    text = (PAKET / "dokumentensuche" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def bauen(ziel, plattform, extras=(), ausfuehren=subprocess.run, python=PYTHON[-1]):
    if python not in PYTHON:
        raise ValueError(f"Python {python} nicht unterstützt ({', '.join(PYTHON)})")
    p = PLATTFORMEN[plattform]
    extras = [e for e in EXTRAS if e in extras]
    cp = "cp" + python.replace(".", "")
    name = f"dokumentensuche-{version()}-wheelhouse-{plattform}-{cp}" + "".join(f"-{e}" for e in extras)
    ziel = Path(ziel)
    ziel.mkdir(parents=True, exist_ok=True)
    ziel_python = ["--only-binary=:all:", "--python-version", python, "--implementation", "cp",
                   *[a for t in p["tags"] for a in ("--platform", t)]]
    with tempfile.TemporaryDirectory() as tmp:
        ordner = Path(tmp) / name
        sperren = ["requirements.lock"] + [f"requirements-{e}.lock" for e in extras]
        aufloesen = [d for d in sperren if not any(d == f"requirements-{e}.lock" and GLEICH[e] in extras
                                                   for e in GLEICH)]
        anforderungen = []
        for datei in aufloesen:
            anf = Path(tmp) / datei
            anf.write_text(auswahl(PAKET / datei, p["umgebung"]), encoding="utf-8")
            anforderungen += ["-r", str(anf)]
            befehl = [sys.executable, "-m", "pip", "download", "--quiet", "--require-hashes", "--no-deps",
                      *ziel_python, "-r", str(anf), "-d", str(ordner)]
            ausfuehren(befehl, check=True)
        probe = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--dry-run",
                 "--ignore-installed", "--no-index", "--find-links", str(ordner), "--require-hashes", *ziel_python,
                 "--target", str(Path(tmp) / "probe"), *anforderungen]
        ausfuehren(probe, check=True)
        for datei in sperren:
            shutil.copy(PAKET / datei, ordner / datei)
        archiv = ziel / f"{name}.zip"
        with zipfile.ZipFile(archiv, "w", zipfile.ZIP_STORED) as z:
            for f in sorted(ordner.iterdir()):
                z.write(f, f"{name}/{f.name}")
    summe = hashlib.sha256(archiv.read_bytes()).hexdigest()
    (ziel / f"{name}.zip.sha256").write_text(f"{summe}  {archiv.name}\n", encoding="utf-8")
    return archiv


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("ziel")
    a.add_argument("plattform", choices=sorted(PLATTFORMEN))
    a.add_argument("--python", choices=PYTHON, default=PYTHON[-1], help="Python-Fassung der Wheels")
    for e in EXTRAS:
        a.add_argument(f"--{e}", action="store_true", help=f"Baustein {e} beilegen")
    args = a.parse_args(argv)
    print(bauen(args.ziel, args.plattform, [e for e in EXTRAS if getattr(args, e)], python=args.python))


if __name__ == "__main__":
    main()

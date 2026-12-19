# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Sperrdateien mit sha256 aller passenden Wheels (Python 3.12 bis 3.14: Windows x64, Linux manylinux, macOS) erzeugen.

Aufruf (braucht Internet, liest nur öffentliche Paketdaten von pypi.org):
    python3 werkzeuge/sperren.py anforderungen.txt requirements.lock
    python3 werkzeuge/sperren.py anforderungen-mcp.txt requirements-mcp.lock
    python3 werkzeuge/sperren.py anforderungen-reranker.txt requirements-reranker.lock
    python3 werkzeuge/sperren.py anforderungen-semantik.txt requirements-semantik.lock
"""
import json
import sys
import urllib.request
from pathlib import Path

PYTHON = ("cp312", "cp313", "cp314", "py3", "py2.py3", "cp38", "cp39", "cp310", "cp311")
ABI = ("none", "abi3", "cp312", "cp313", "cp314")


def zeilen(datei):
    for z in Path(datei).read_text(encoding="utf-8").splitlines():
        z = z.split("#")[0].strip()
        if z:
            yield z


def passt(name):
    if not name.endswith(".whl"):
        return False
    py, abi, plattform = name[:-4].split("-")[-3:]
    if not any(t in py.split(".") for t in PYTHON) or abi not in ABI:
        return False
    return plattform == "any" or any(p in plattform for p in ("win_amd64", "manylinux", "macosx"))


def sperren(quelle, ziel):
    aus = [f"# Erzeugt mit werkzeuge/sperren.py aus {Path(quelle).name}. "
           "Installation: pip install --require-hashes --only-binary=:all: -r " + Path(ziel).name]
    for z in zeilen(quelle):
        anforderung, _, marker = z.partition(";")
        name, version = (t.strip() for t in anforderung.split("==", 1))
        url = f"https://pypi.org/pypi/{name}/{version}/json"
        # Begründung nosec B310/nosemgrep: feste https-Adresse von PyPI, nur Name und Version aus der Anforderung
        with urllib.request.urlopen(url, timeout=30) as antwort:  # nosec B310 # nosemgrep
            daten = json.load(antwort)
        summen = sorted({f["digests"]["sha256"] for f in daten["urls"] if passt(f["filename"])})
        if not summen:
            sys.exit(f"Keine passenden Wheels: {name} {version}")
        kopf = f"{name}=={version}" + (f" ; {marker.strip()}" if marker else "")
        aus.append(kopf + " \\\n" + " \\\n".join(f"    --hash=sha256:{s}" for s in summen))
    Path(ziel).write_text("\n".join(aus) + "\n", encoding="utf-8")
    return len(aus) - 1


if __name__ == "__main__":
    print(sperren(sys.argv[1], sys.argv[2]), "Pakete gesperrt")

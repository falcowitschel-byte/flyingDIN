# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Vor einer Veröffentlichung: Stehen nur erlaubte Dateien im Repository?

    python werkzeuge/dateien_pruefen.py        # vergleicht `git ls-files` mit werkzeuge/erlaubte_dateien.txt

Exit 0: alles erlaubt; 1: nicht erlaubte Dateien (werden aufgelistet).
"""
import subprocess  # nosec B404 # fester git-Aufruf ohne Shell
import sys
from fnmatch import fnmatchcase
from pathlib import Path

PAKET = Path(__file__).resolve().parents[1]
LISTE = PAKET / "werkzeuge" / "erlaubte_dateien.txt"


def muster_lesen(pfad=LISTE):
    zeilen = Path(pfad).read_text(encoding="utf-8").splitlines()
    return [z.strip() for z in zeilen if z.strip() and not z.lstrip().startswith("#")]


def erlaubt(datei, muster):
    """Muster gelten je Pfadteil: `tests/*.py` passt auf tests/a.py, nicht auf tests/x/a.py."""
    teile = datei.split("/")
    for m in muster:
        mteile = m.split("/")
        if len(mteile) == len(teile) and all(fnmatchcase(t, mt) for t, mt in zip(teile, mteile)):
            return True
    return False


def nicht_erlaubt(dateien, muster):
    return sorted(d for d in dateien if not erlaubt(d, muster))


def git_dateien(ordner=PAKET):
    aus = subprocess.run(["git", "ls-files"], cwd=ordner, capture_output=True, text=True,  # nosec B603 B607
                         check=True).stdout
    return [z for z in aus.splitlines() if z]


def main():
    fremd = nicht_erlaubt(git_dateien(), muster_lesen())
    for d in fremd:
        print(f"nicht erlaubt: {d}")
    print("OK: nur erlaubte Dateien" if not fremd else f"{len(fremd)} Datei(en) nicht erlaubt")
    return 1 if fremd else 0


if __name__ == "__main__":
    sys.exit(main())

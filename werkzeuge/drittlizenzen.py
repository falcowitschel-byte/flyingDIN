# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Tabelle der Lizenzen aller installierten Fremdpakete aus den Paket-Metadaten (für DRITTLIZENZEN.md).

Aufruf mit dem Python der Installation: <venv>/bin/python werkzeuge/drittlizenzen.py
"""
import importlib.metadata as md
import re

KLASSIFIKATOR = re.compile(r"License :: (?:OSI Approved :: )?(.+)")


def lizenz(m):
    ausdruck = m.get("License-Expression")
    if ausdruck:
        return ausdruck.strip()
    klassen = [KLASSIFIKATOR.match(k).group(1) for k in m.get_all("Classifier") or [] if KLASSIFIKATOR.match(k)]
    if klassen:
        return " / ".join(klassen)
    text = (m.get("License") or "").strip().splitlines()
    return text[0][:60] if text else "unbekannt"


def tabelle():
    zeilen = []
    for d in sorted(md.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = d.metadata["Name"]
        if name.lower() in ("pip", "setuptools", "dokumentensuche"):
            continue
        zeilen.append(f"| {name} | {d.version} | {lizenz(d.metadata)} |")
    return "| Paket | Version | Lizenz (Metadaten) |\n|---|---|---|\n" + "\n".join(zeilen)


if __name__ == "__main__":
    print(tabelle())

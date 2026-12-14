# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Ohne Internet: Aufbau, Suche, Vervollständigung und Reranker öffnen keine Verbindung nach außen.

Zusätzlich auf Linux prüfbar: `sudo unshare -n …python -m unittest discover -s tests` (ohne Netzwerk).
"""
import importlib.util
import os
import socket
import unittest
from unittest import mock

import hilfe


def _lokal(adresse):
    if isinstance(adresse, (str, bytes)):  # Unix-Socket
        return True
    return str(adresse[0]) in ("127.0.0.1", "::1", "localhost")


class TestOffline(unittest.TestCase):
    def test_keine_verbindung_nach_aussen(self):
        versuche = []
        original = socket.socket.connect

        def verbinden(sock, adresse):
            if not _lokal(adresse):
                versuche.append(adresse)
                raise OSError("Netz gesperrt (Test)")
            return original(sock, adresse)

        def aufloesen(host, *a, **k):
            if host not in ("127.0.0.1", "::1", "localhost", None):
                versuche.append(host)
                raise socket.gaierror("Netz gesperrt (Test)")
            return orig_gai(host, *a, **k)

        orig_gai = socket.getaddrinfo
        o = hilfe.Ordner()
        try:
            with mock.patch.object(socket.socket, "connect", verbinden), \
                    mock.patch.object(socket, "getaddrinfo", aufloesen):
                k, d = hilfe.alles(o)
                self.assertTrue(d.suchen("Sonneneintragskennwert", genau=True)["treffer"])
                self.assertTrue(d.vervollstaendigen("bv")["vorschlaege"])
                if importlib.util.find_spec("onnxruntime"):  # Baustein Reranker installiert
                    import onnxruntime  # noqa: F401  # Telemetrie aus: Import darf nichts senden
                self.assertEqual(os.environ.get("ORT_DISABLE_TELEMETRY"), "1")
            self.assertEqual(versuche, [])
        finally:
            o.aufraeumen()


if __name__ == "__main__":
    unittest.main()

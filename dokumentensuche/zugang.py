# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Zugang über das Netz für Weboberfläche und MCP über HTTP: Bind-Adresse, erlaubte Hosts, Zugriffstoken.

Vorgabe ist 127.0.0.1: dann prüft die Suche die Host-Kopfzeile fest gegen 127.0.0.1/localhost (Schutz gegen
DNS-Rebinding). Wer eine andere Adresse einstellt, bekommt einen Hinweis in der Konsole; die Host-Prüfung läuft
dann gegen die Liste `hosts` (leer = jeder Host). Ein Token aus DOKUMENTENSUCHE_TOKEN schützt die Abfragen;
fehlt es bei einer anderen Adresse als localhost, warnt die Suche, verweigert aber nicht.
"""
import hmac
import os

LOKAL = ("127.0.0.1", "localhost", "::1")
TOKEN_VARIABLE = "DOKUMENTENSUCHE_TOKEN"  # nosec B105 # Name der Umgebungsvariable, kein Geheimnis
SCHEMATA = ("http", "https")


def lokal(adresse):
    return adresse in LOKAL


def erlaubte_hosts(adresse, port, hosts=()):
    """Erlaubte Werte der Host-Kopfzeile; None = jeder (andere Adresse ohne Liste)."""
    if lokal(adresse):
        return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    if not hosts:
        return None
    aus = set()
    for h in [*hosts, adresse]:
        aus |= {h, f"{h}:{port}"}
    return aus


def host_ok(host, erlaubt):
    return erlaubt is None or host in erlaubt


def herkunft_ok(herkunft, host, erlaubt):
    """Origin einer schreibenden Anfrage: http(s)://<erlaubter Host>, ohne Liste gleich der Host-Kopfzeile."""
    schema, trenner, ziel = herkunft.partition("://")
    if not trenner or schema not in SCHEMATA:
        return False
    return ziel in erlaubt if erlaubt is not None else ziel == host


def token(umgebung=None):
    return (os.environ if umgebung is None else umgebung).get(TOKEN_VARIABLE, "").strip()


def token_ok(kopf, erwartet):
    """Authorization: Bearer <Token>; ohne eingestelltes Token immer frei."""
    if not erwartet:
        return True
    return hmac.compare_digest((kopf or "").encode(), f"Bearer {erwartet}".encode())


def hinweise(adresse, mit_token):
    """Hinweise für die Konsole beim Start."""
    if lokal(adresse):
        return []
    aus = [f"Achtung: Die Suche ist unter {adresse} auch von anderen Rechnern im Netz erreichbar."]
    if not mit_token:
        aus.append(f"Ohne Zugriffstoken kann jeder im Netz suchen und Dokumente lesen. Token setzen: {TOKEN_VARIABLE}.")
    return aus

# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""MCP-Server mit den Werkzeugen suchen, vervollstaendigen, lesen, verknuepfung und status, nur lesend.
Paket mcp 1.30.0 (FastMCP). Über stdio (Vorgabe) oder streamable HTTP (`dokumentensuche mcp --http`) für Agenten
auf einem Server oder in einem Container: Adresse, erlaubte Hosts und Token wie bei der Weboberfläche (zugang.py)."""
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from . import zugang
from .suche import Dienst

ANWEISUNG = (
    "Lokale Volltextsuche über die eigenen Ablagen (Normen, Gesetze, Richtlinien, Merkblätter, Akten). "
    "Ablauf: 1. suchen mit Fachbegriffen oder einer Nummer (BV-…, DIN …), 2. lesen mit quelle und seite der "
    "Fundstelle, 3. bei Normen verknuepfung für Ausgaben, Beiblätter und Verweise. Nummernteile mit "
    "vervollstaendigen ergänzen. Aussagen nur aus gelesenen Seiten belegen. Jede Antwort nennt modus und hinweis "
    "(Leistungsmodus) und stand (z. B. „Datenbank vorbereiten“).")
LESEND = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


def sicherheit(konfig, port):
    """Host-Prüfung gegen DNS-Rebinding: fest bei localhost, sonst gegen [server] hosts (leer = jeder)."""
    erlaubt = zugang.erlaubte_hosts(konfig.adresse, port, konfig.hosts)
    if erlaubt is None:
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)
    herkunft = sorted(f"{schema}://{h}" for h in erlaubt for schema in zugang.SCHEMATA)
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=sorted(erlaubt),
                                     allowed_origins=herkunft)


def bauen(konfig, port=None):
    dienst = Dienst(konfig)
    port = konfig.mcp_port if port is None else port
    app = FastMCP("Dokumentensuche", log_level="WARNING", instructions=ANWEISUNG, host=konfig.adresse, port=port,
                  transport_security=sicherheit(konfig, port))

    @app.tool(annotations=LESEND)
    def suchen(frage: str, sammlung: str | None = None, dokumentart: str | None = None, anzahl: int = 5,
               klasse: str | None = None) -> dict[str, Any]:
        """Volltextsuche. Je Dokument: quelle (D123), Bezeichnung, Ausgabe, Stand, beste Seiten, Auszug,
        Hinweise und vorausschau (Tabellen, Verweise, neuere Ausgabe). dokumentart z. B. 'Norm', 'Akte',
        'Gesetz/Verordnung', 'Förderrichtlinie'. klasse 'privat' oder 'oeffentlich'."""
        return dienst.suchen(frage, sammlung, dokumentart, klasse, anzahl)

    @app.tool(annotations=LESEND)
    def vervollstaendigen(eingabe: str, anzahl: int = 8) -> dict[str, Any]:
        """Nummer oder Nummernteil ergänzen, tolerant geschrieben: 'bv25', 'BV 25 04', 'g10', '4108'.
        Jeder Vorschlag mit Klartext (Objekt, Leistung, Kunde bzw. Norm und Ausgabe)."""
        return dienst.vervollstaendigen(eingabe, anzahl)

    @app.tool(annotations=LESEND)
    def lesen(quelle: str, seite: int | None = None) -> dict[str, Any]:
        """Text eines Dokuments (quelle D123), optional nur einer Seite."""
        return dienst.lesen(quelle, seite)

    @app.tool(annotations=LESEND)
    def verknuepfung(quelle: str, anzahl: int = 15) -> dict[str, Any]:
        """Ausgabenkette, zugehörige Beiblätter/Berichtigungen, Verweise auf und von anderen Dokumenten."""
        return dienst.verknuepfung(quelle, anzahl)

    @app.tool(annotations=LESEND)
    def status() -> dict[str, Any]:
        """Stand des Index (Dokumente, letzter Aufbau, ausstehende Dateien) und Leistungsmodus."""
        return dienst.status(pruefen=False)

    return app


def mit_token(app, token):
    """ASGI-Hülle: jede HTTP-Anfrage braucht Authorization: Bearer <Token> (ohne Token unverändert)."""
    if not token:
        return app

    async def pruefen(scope, receive, send):
        if scope["type"] == "http":
            kopf = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            if not zugang.token_ok(kopf, token):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"),
                                        (b"www-authenticate", b'Bearer realm="dokumentensuche"')]})
                await send({"type": "http.response.body", "body": b'{"fehler": "Zugriffstoken fehlt oder falsch"}'})
                return
        await app(scope, receive, send)
    return pruefen


def starten(konfig, http=False, port=None):  # pragma: no cover - stdio im Test als Unterprozess, HTTP mit mit_token()
    app = bauen(konfig, port)
    if not http:
        app.run(transport="stdio")
        return
    import uvicorn
    token = zugang.token()
    for zeile in zugang.hinweise(konfig.adresse, bool(token)):
        print(zeile, flush=True)
    print(f"MCP über HTTP: http://{konfig.adresse}:{app.settings.port}{app.settings.streamable_http_path}", flush=True)
    uvicorn.run(mit_token(app.streamable_http_app(), token), host=konfig.adresse, port=app.settings.port,
                log_level="warning")

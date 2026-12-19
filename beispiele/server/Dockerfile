# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
#
# Beispiel für den Betrieb auf einem Server oder in einem Container. Kein Teil des Kerns, ohne Daten.
# Bauen im Programmordner: docker build -f beispiele/server/Dockerfile -t dokumentensuche .
# Basis-Image fest über den Digest: python:3.14-slim, Stand 19.12.2026 (Python 3.14.11). Zum Aktualisieren:
#   docker pull python:3.14-slim && docker inspect --format '{{index .RepoDigests 0}}' python:3.14-slim
FROM python@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
RUN useradd --create-home --uid 10001 suche && mkdir /daten && chown suche /daten && chmod 700 /daten
WORKDIR /app
COPY requirements.lock requirements-mcp.lock ./
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore --require-hashes \
        --only-binary=:all: -r requirements.lock -r requirements-mcp.lock
COPY dokumentensuche ./dokumentensuche
COPY beispiele/server/dokumentensuche.toml /konfig/dokumentensuche.toml
# Rechte nicht vom Bau-Rechner übernehmen: Programm und Konfiguration gehören root, lesbar, nicht schreibbar
RUN chmod -R u=rwX,go=rX /app /konfig
ENV DOKUMENTENSUCHE_HOME=/daten \
    DOKUMENTENSUCHE_KONFIG=/konfig/dokumentensuche.toml \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER suche
EXPOSE 8765 8766
CMD ["python", "-m", "dokumentensuche", "web"]

# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
#
# Beispiel für den Betrieb auf einem Server oder in einem Container. Kein Teil des Kerns, ohne Daten.
# Bauen im Programmordner: docker build -f beispiele/server/Dockerfile -t dokumentensuche .
# Basis-Image fest über den Digest: python:3.12-slim, Stand 14.12.2026 (Python 3.12.16). Zum Aktualisieren:
#   docker pull python:3.12-slim && docker inspect --format '{{index .RepoDigests 0}}' python:3.12-slim
FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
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

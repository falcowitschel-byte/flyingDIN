#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
# Weboberfläche auf http://127.0.0.1:8765 (nur dieser Rechner). Weitere Argumente z. B. --port 8800
exec "${DOKUMENTENSUCHE_VENV:-$HOME/.dokumentensuche-venv}/bin/python" -m dokumentensuche web "$@"

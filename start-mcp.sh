#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
# MCP-Server über stdio (für MCP-Clients wie Claude Desktop, Codex oder OpenWebUI)
exec "${DOKUMENTENSUCHE_VENV:-$HOME/.dokumentensuche-venv}/bin/python" -m dokumentensuche mcp "$@"

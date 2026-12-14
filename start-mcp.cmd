@echo off
rem SPDX-License-Identifier: AGPL-3.0-or-later
rem SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
rem MCP-Server ueber stdio
if "%DOKUMENTENSUCHE_VENV%"=="" set "DOKUMENTENSUCHE_VENV=%LOCALAPPDATA%\dokumentensuche\venv"
"%DOKUMENTENSUCHE_VENV%\Scripts\python.exe" -m dokumentensuche mcp %*

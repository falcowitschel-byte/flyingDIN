# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
#
# Installation unter Windows (Python 3.12 x64, z. B. von python.org).
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Wheelhouse dokumentensuche-…-wheelhouse-windows.zip
#   powershell -ExecutionPolicy Bypass -File install.ps1            (mit Internet von PyPI, mit Prüfsummen)
#   … -Mcp                                                            (zusätzlich MCP-Server)
#   … -Reranker                                                       (zusätzlich Nachsortierung)
#   … -Semantik                                                       (zusätzlich Bedeutungssuche)
# Ohne Schalter nur der Kern (tantivy, pypdfium2): Kommandozeile und Weboberfläche.
param([string]$Wheelhouse = "", [switch]$Mcp, [switch]$Reranker, [switch]$Semantik)
$ErrorActionPreference = "Stop"
$Paket = $PSScriptRoot
$Venv = if ($env:DOKUMENTENSUCHE_VENV) { $env:DOKUMENTENSUCHE_VENV } else { Join-Path $env:LOCALAPPDATA "dokumentensuche\venv" }

& py -3.12 -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)"
if ($LASTEXITCODE -ne 0) { throw "Python 3.12 nötig (py -3.12)" }
& py -3.12 -m venv $Venv
$Python = Join-Path $Venv "Scripts\python.exe"
$Sperren = @("-r", (Join-Path $Paket "requirements.lock"))
if ($Mcp) { $Sperren += @("-r", (Join-Path $Paket "requirements-mcp.lock")) }
if ($Reranker) { $Sperren += @("-r", (Join-Path $Paket "requirements-reranker.lock")) }
# gleiche Pakete wie der Reranker: Sperrdatei nur einmal angeben
if ($Semantik -and -not $Reranker) { $Sperren += @("-r", (Join-Path $Paket "requirements-semantik.lock")) }
$Pip = @("-m", "pip", "install", "--disable-pip-version-check", "--require-hashes", "--only-binary=:all:")

if ($Wheelhouse) {
    $Ordner = $Wheelhouse
    if (Test-Path $Wheelhouse -PathType Leaf) {
        $Ordner = Join-Path ([System.IO.Path]::GetTempPath()) ("dokumentensuche-" + [guid]::NewGuid())
        Expand-Archive -Path $Wheelhouse -DestinationPath $Ordner
        $Ordner = (Get-ChildItem $Ordner -Directory | Select-Object -First 1).FullName
    }
    & $Python @Pip --no-index --find-links $Ordner @Sperren
} else {
    & $Python @Pip @Sperren
}
if ($LASTEXITCODE -ne 0) { throw "Installation fehlgeschlagen" }

$Site = & $Python -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
Set-Content -Path (Join-Path $Site "dokumentensuche.pth") -Value $Paket -Encoding ASCII
$Daten = if ($env:DOKUMENTENSUCHE_HOME) { $env:DOKUMENTENSUCHE_HOME } else { Join-Path $env:USERPROFILE ".dokumentensuche" }
New-Item -ItemType Directory -Force -Path $Daten | Out-Null
$Konfig = Join-Path $Daten "dokumentensuche.toml"
if (-not (Test-Path $Konfig)) {
    Copy-Item (Join-Path $Paket "dokumentensuche.beispiel.toml") $Konfig
    Write-Host "Konfiguration angelegt: $Konfig (Sammlungen eintragen)"
}
& $Python -m dokumentensuche modus | Out-Null
Write-Host "Fertig. Index aufbauen: $Python -m dokumentensuche aufbauen, danach start-web.cmd"

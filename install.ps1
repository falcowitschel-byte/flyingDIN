# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
#
# Installation unter Windows (Python 3.14 x64 empfohlen, 3.12 und 3.13 gehen auch; z. B. von python.org).
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Wheelhouse dokumentensuche-…-wheelhouse-windows-cp314.zip
#   powershell -ExecutionPolicy Bypass -File install.ps1            (mit Internet von PyPI, mit Prüfsummen)
#   … -Mcp                                                            (zusätzlich MCP-Server)
#   … -Reranker                                                       (zusätzlich Nachsortierung)
#   … -Semantik                                                       (zusätzlich Bedeutungssuche)
# Ohne Schalter nur der Kern (tantivy, pypdfium2): Kommandozeile und Weboberfläche.
param([string]$Wheelhouse = "", [switch]$Mcp, [switch]$Reranker, [switch]$Semantik)
$ErrorActionPreference = "Stop"
$Paket = $PSScriptRoot
$Venv = if ($env:DOKUMENTENSUCHE_VENV) { $env:DOKUMENTENSUCHE_VENV } else { Join-Path $env:LOCALAPPDATA "dokumentensuche\venv" }

# Python: $env:PYTHON (Pfad zu python.exe) oder die neueste passende Fassung über den Python-Launcher (py).
# Beim Suchen keine Nachinstallation durch den Python Install Manager, Launcher-Meldungen nicht als Abbruch werten.
$Py = @()
$Vorher = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$env:PYTHON_MANAGER_AUTOMATIC_INSTALL = "false"
$Kandidaten = if ($env:PYTHON) { ,@($env:PYTHON) } else { @(@("py", "-3.14"), @("py", "-3.13"), @("py", "-3.12")) }
foreach ($Kandidat in $Kandidaten) {
    $Teile = @($Kandidat)
    $Befehl = $Teile[0]
    $Schalter = @($Teile | Select-Object -Skip 1)
    & $Befehl @Schalter -c "import sys; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 14) else 1)" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $Py = $Teile; break }
}
$ErrorActionPreference = $Vorher
if (-not $Py) { throw "Python 3.12 bis 3.14 nötig, empfohlen 3.14 (py -3.14 oder PYTHON=<Pfad zu python.exe>)" }
$Befehl = $Py[0]
$Schalter = @($Py | Select-Object -Skip 1)
$Cp = & $Befehl @Schalter -c "import sys; print(f'cp{sys.version_info[0]}{sys.version_info[1]}')"
$Name = if ($Wheelhouse) { Split-Path $Wheelhouse -Leaf } else { "" }
if ($Name -match "-cp3" -and $Name -notmatch "-$Cp(-|\.|$)") {
    throw "Wheelhouse $Name passt nicht zu Python $Cp`: Datei mit -$Cp nehmen"
}
& $Befehl @Schalter -m venv $Venv
if ($LASTEXITCODE -ne 0) { throw "venv konnte nicht angelegt werden" }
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

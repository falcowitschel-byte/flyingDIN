#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
#
# Installation unter Linux und macOS (Python 3.14 empfohlen, 3.12 und 3.13 gehen auch).
#   ./install.sh <wheelhouse.zip oder Ordner>   ohne Internet (Release-Artefakt, passend zur Python-Fassung: -cp314 …)
#   ./install.sh                                  mit Internet von PyPI, Prüfsummen aus requirements.lock
#   ./install.sh <…> --mcp                        zusätzlich den MCP-Server (für KI-Assistenten)
#   ./install.sh <…> --reranker                   zusätzlich onnxruntime/tokenizers für die Nachsortierung
#   ./install.sh <…> --semantik                   zusätzlich dieselben Pakete für die Bedeutungssuche
# Ohne Schalter nur der Kern (tantivy, pypdfium2): Kommandozeile und Weboberfläche.
# Umgebung: DOKUMENTENSUCHE_VENV (Vorgabe ~/.dokumentensuche-venv), PYTHON (Vorgabe: python3.14, sonst 3.13, 3.12, python3)
set -euo pipefail
PAKET="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${DOKUMENTENSUCHE_VENV:-$HOME/.dokumentensuche-venv}"
PY="${PYTHON:-}"
QUELLE=""
RERANKER=0
SEMANTIK=0
MCP=0
for a in "$@"; do
  case "$a" in
    --reranker) RERANKER=1 ;;
    --semantik) SEMANTIK=1 ;;
    --mcp) MCP=1 ;;
    *) QUELLE="$a" ;;
  esac
done

passt() { "$1" -c 'import sys; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 14) else 1)' 2>/dev/null; }
if [ -z "$PY" ]; then
  for kandidat in python3.14 python3.13 python3.12 python3; do
    if command -v "$kandidat" >/dev/null && passt "$kandidat"; then PY="$kandidat"; break; fi
  done
fi
[ -n "$PY" ] && passt "$PY" \
  || { echo "Python 3.12 bis 3.14 nötig, empfohlen 3.14 (PYTHON=… setzen)" >&2; exit 1; }
CP="$("$PY" -c 'import sys; print(f"cp{sys.version_info[0]}{sys.version_info[1]}")')"
VER="$("$PY" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
NAME="$(basename "${QUELLE:-x}")"
if [[ "$NAME" == *-cp3* && "$NAME" != *-"$CP"* ]]; then
  echo "Wheelhouse $NAME passt nicht zu Python $VER ($PY): Datei mit -$CP nehmen oder PYTHON=… setzen" >&2
  exit 1
fi
"$PY" -m venv "$VENV"
PIP=("$VENV/bin/python" -m pip install --disable-pip-version-check --require-hashes --only-binary=:all:)
SPERREN=(-r "$PAKET/requirements.lock")
[ "$MCP" = 1 ] && SPERREN+=(-r "$PAKET/requirements-mcp.lock")
[ "$RERANKER" = 1 ] && SPERREN+=(-r "$PAKET/requirements-reranker.lock")
# gleiche Pakete wie der Reranker: Sperrdatei nur einmal angeben
[ "$SEMANTIK" = 1 ] && [ "$RERANKER" = 0 ] && SPERREN+=(-r "$PAKET/requirements-semantik.lock")

if [ -n "$QUELLE" ]; then
  ORDNER="$QUELLE"
  if [ -f "$QUELLE" ]; then
    ORDNER="$(mktemp -d)"
    trap 'rm -rf "$ORDNER"' EXIT
    "$VENV/bin/python" -m zipfile -e "$QUELLE" "$ORDNER"
    ORDNER="$(find "$ORDNER" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  fi
  "${PIP[@]}" --no-index --find-links "$ORDNER" "${SPERREN[@]}"
else
  "${PIP[@]}" "${SPERREN[@]}"
fi

# Paket aus diesem Ordner einbinden (ohne Build-Werkzeuge): .pth-Datei im venv
SITE="$("$VENV/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
printf '%s\n' "$PAKET" > "$SITE/dokumentensuche.pth"
mkdir -p "$VENV/bin"
cat > "$VENV/bin/dokumentensuche" <<SKRIPT
#!/usr/bin/env bash
exec "$VENV/bin/python" -m dokumentensuche "\$@"
SKRIPT
chmod +x "$VENV/bin/dokumentensuche"

DATEN="${DOKUMENTENSUCHE_HOME:-$HOME/.dokumentensuche}"
mkdir -p "$DATEN" && chmod 700 "$DATEN"
if [ ! -f "$DATEN/dokumentensuche.toml" ]; then
  cp "$PAKET/dokumentensuche.beispiel.toml" "$DATEN/dokumentensuche.toml"
  echo "Konfiguration angelegt: $DATEN/dokumentensuche.toml (Sammlungen eintragen)"
fi
"$VENV/bin/python" -m dokumentensuche modus >/dev/null
echo "Fertig. Start: $VENV/bin/dokumentensuche aufbauen, danach $PAKET/start-web.sh"

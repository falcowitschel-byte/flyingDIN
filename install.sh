#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
#
# Installation unter Linux und macOS (Python 3.12).
#   ./install.sh <wheelhouse.zip oder Ordner>   ohne Internet (Release-Artefakt)
#   ./install.sh                                  mit Internet von PyPI, Prüfsummen aus requirements.lock
#   ./install.sh <…> --mcp                        zusätzlich den MCP-Server (für KI-Assistenten)
#   ./install.sh <…> --reranker                   zusätzlich onnxruntime/tokenizers für die Nachsortierung
#   ./install.sh <…> --semantik                   zusätzlich dieselben Pakete für die Bedeutungssuche
# Ohne Schalter nur der Kern (tantivy, pypdfium2): Kommandozeile und Weboberfläche.
# Umgebung: DOKUMENTENSUCHE_VENV (Vorgabe ~/.dokumentensuche-venv), PYTHON (Vorgabe python3.12)
set -euo pipefail
PAKET="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${DOKUMENTENSUCHE_VENV:-$HOME/.dokumentensuche-venv}"
PY="${PYTHON:-python3.12}"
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

"$PY" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)' \
  || { echo "Python 3.12 nötig (PYTHON=… setzen)" >&2; exit 1; }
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

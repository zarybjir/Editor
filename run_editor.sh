#!/bin/sh
# Starts Mapa kodu (macOS, Linux). Usage: ./run_editor.sh [project folder]
APP="$(cd "$(dirname "$0")" && pwd)"
PYTHONPATH="$APP${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m codemap "$@"

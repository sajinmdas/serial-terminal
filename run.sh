#!/bin/bash
# Starts the serial terminal. The first run creates a Python venv with pyserial in
# ~/.venvs/serial-terminal, later runs reuse it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="$HOME/.venvs/serial-terminal"

# Pick a Python whose Tk is 8.6 or newer. Apple's /usr/bin/python3 ships Tk 8.5,
# which is deprecated and draws blank or broken windows on current macOS.
pick_python() {
  for py in /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3 \
            /usr/local/bin/python3 \
            /Library/Frameworks/Python.framework/Versions/Current/bin/python3 python3; do
    command -v "$py" >/dev/null 2>&1 || continue
    if "$py" -c 'import sys, tkinter; sys.exit(0 if tkinter.TkVersion >= 8.6 else 1)' >/dev/null 2>&1; then
      echo "$py"
      return 0
    fi
  done
  return 1
}

if [ ! -x "$VENV/bin/python" ]; then
  PY="$(pick_python)" || { echo "No Python with Tk 8.6+ found. Install one with: brew install python-tk@3.12"; exit 1; }
  echo "Creating $VENV with $PY"
  "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --quiet "pyserial==3.5"
fi
# make_app.sh and the Serial Terminal.app launcher call this to create the venv without starting the GUI.
[ "${1:-}" = "--setup-only" ] && exit 0
exec "$VENV/bin/python" "$HERE/serial_terminal.py" "$@"

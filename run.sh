#!/usr/bin/env bash
# Set up the virtual environment on first run, then start the OBD reader GUI.
cd "$(dirname "$0")" || exit 1

if [ ! -x .venv/bin/python ]; then
    if ! command -v python3 >/dev/null; then
        echo "python3 not found. Install Python 3.12 or newer." >&2
        exit 1
    fi
    echo "Creating virtual environment in .venv ..."
    if ! python3 -m venv .venv; then
        echo "Failed to create venv. On Debian/Ubuntu run: sudo apt install python3-venv" >&2
        exit 1
    fi
fi

if ! .venv/bin/python -m pip install --quiet -r requirements.txt; then
    echo "Installing requirements failed. Check your internet connection and try again." >&2
    exit 1
fi

if ! .venv/bin/python -c "import tkinter" 2>/dev/null; then
    echo "Tkinter is missing. On Debian/Ubuntu run: sudo apt install python3-tk" >&2
    exit 1
fi

.venv/bin/python -m obd_reader.launcher

exec .venv/bin/python main.py "$@"

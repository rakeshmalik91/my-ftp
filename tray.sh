#!/bin/sh
# Start the my-ftp tray (menu-bar) app detached, like tray.bat on Windows.
# Usage: ./tray.sh [extra tray.pyw args...]
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install it with your package manager, e.g.:"
    echo "  Debian/Ubuntu: sudo apt install python3"
    echo "  macOS:         brew install python3   (or python.org)"
    exit 1
fi

if ! python3 -c "import importlib.util as u, sys; sys.exit(0 if (u.find_spec('PySide6') or u.find_spec('PyQt6') or u.find_spec('PyQt5')) else 1)"; then
    echo "No Qt binding found. Install the tray dependencies with:"
    echo "  python3 -m pip install -r requirements.txt"
    exit 1
fi

mkdir -p logs
nohup python3 tray.pyw "$@" >>logs/tray-launch.log 2>&1 &
echo "my-ftp tray started (pid $!); log: logs/tray-debug.log (stop with ./stop.sh)"

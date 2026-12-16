#!/bin/sh
# Serve ~/Downloads over the local network with in-browser media previews.
# Usage: ./run.sh [extra serve.py args...]   (MYFTP_SHARE overrides the folder)
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install it with your package manager, e.g.:"
    echo "  Debian/Ubuntu: sudo apt install python3"
    echo "  macOS:         brew install python3   (or python.org)"
    exit 1
fi

exec python3 scripts/serve.py "${MYFTP_SHARE:-$HOME/Downloads}" "$@"

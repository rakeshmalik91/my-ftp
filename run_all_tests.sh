#!/bin/sh
# Run every test in this repository: the Python tests for serve.py and a
# local server, and the client tests for the static JavaScript.
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install: sudo apt install python3 (Linux) or brew install python3 (macOS)"
    exit 1
fi

exec python3 test/run_tests.py "$@"

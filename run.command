#!/bin/sh
# macOS Finder entry point: double-clicking this opens a Terminal and runs
# run.sh (serve ~/Downloads on port 8999).
cd "$(dirname "$0")" || exit 1
exec ./run.sh "$@"

#!/bin/sh
# macOS Finder entry point: double-clicking this opens a Terminal and runs
# tray.sh (starts the menu-bar tray app detached, like tray.bat).
cd "$(dirname "$0")" || exit 1
exec ./tray.sh "$@"

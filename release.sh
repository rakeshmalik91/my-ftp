#!/bin/sh
# my-ftp release build for Linux/macOS: compile, test, PyInstaller, stage,
# smoke-test, and write dist/my-ftp-YYYY.MM.DD-<os>-<arch>.tar.gz + checksums.
# Usage: ./release.sh [--date YYYY.MM.DD] [--skip-tests] [--server-only-smoke]
# (The Windows .msi build remains release.bat; tagged GitHub releases are
# built by .github/workflows/release.yml on all three platforms.)
cd "$(dirname "$0")" || exit 1
exec python3 packaging/build_release.py "$@"

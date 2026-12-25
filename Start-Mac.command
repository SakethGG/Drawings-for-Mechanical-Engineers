#!/bin/bash
# Double-click this file to start Mechdraw. The first start installs everything into this folder.
# It looks for a Python that Mechdraw can use and hands over to start.py.
cd "$(dirname "$0")" || exit 1

good() {                  # /usr/bin/python3 is too old, and calling it can start the installation of Apple's developer tools
  [ -x "$1" ] && [ "$1" != /usr/bin/python3 ] && "$1" -c '
import platform, sys
sys.exit(not (3, 11) <= sys.version_info[:2] <= ((3, 13) if platform.machine() == "x86_64" else (3, 14)))' 2>/dev/null
}

for v in 3.13 3.12 3.14 3.11; do
  for p in "/Library/Frameworks/Python.framework/Versions/$v/bin/python3" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v" "$(command -v "python$v")"; do
    good "$p" && exec "$p" start.py
  done
done
p="$(command -v python3)"
good "$p" && exec "$p" start.py

echo
echo "  Mechdraw needs Python 3.11, 3.12 or 3.13 and did not find it."
echo "  Install Python 3.13, then open Start-Mac again:"
echo "    https://www.python.org/ftp/python/3.13.17/python-3.13.17-macos11.pkg"
echo "  Do not take Python 3.15 or newer: the geometry library is not available for it yet."
echo

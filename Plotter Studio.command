#!/bin/sh
# Starts Plotter Studio and opens it in the browser. Double-click in the Finder, or from a
# terminal with the options of idraw_server.py: "./Plotter Studio.command" --lan drawing.svg

SERVER="$(cd "$(dirname "$0")" && pwd)/extensions/idraw_server.py"
for py in python3 /usr/local/bin/python3 /opt/homebrew/bin/python3 /usr/bin/python3; do
  if "$py" -c 'import lxml' 2>/dev/null; then
    exec "$py" "$SERVER" "$@"
  fi
done
echo "Plotter Studio needs Python 3.8 or newer with lxml."
if [ "$(uname)" = Darwin ]; then
  echo "Install Python from python.org, then run: python3 -m pip install lxml"
else
  echo "Install the package python3-lxml, on Debian and Ubuntu with: sudo apt install python3-lxml"
fi
exit 1

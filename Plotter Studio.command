#!/bin/sh
# Starts Plotter Studio and opens it in the browser. Double-click in the Finder, or from a
# terminal with the options of idraw_server.py: "./Plotter Studio.command" --lan drawing.svg

# already running: only open the page again
if [ $# -eq 0 ]; then
  for port in 8765 8766 8767 8768 8769; do
    if curl -fs -m 2 "http://127.0.0.1:$port/" | grep -q '<div class="brand">Plotter'; then
      echo "Plotter Studio is already running."
      exec open "http://127.0.0.1:$port/"
    fi
  done
fi

SERVER="$(cd "$(dirname "$0")" && pwd)/extensions/idraw_server.py"
for py in python3 /usr/local/bin/python3 /opt/homebrew/bin/python3 /usr/bin/python3; do
  if "$py" -c 'import lxml' 2>/dev/null; then
    echo "Closing this window ends Plotter Studio and stops a running plot."
    exec "$py" "$SERVER" "$@"
  fi
done
echo "Plotter Studio needs Python 3.8 or newer with lxml. Install Python from python.org, then run:"
echo "  python3 -m pip install lxml"
exit 1

#!/bin/sh
# Starts Plotter Studio on Linux and opens it in the browser. In GNOME right-click, Run as a Program, or from
# a terminal with the options of idraw_server.py: "./Plotter Studio.sh" --lan drawing.svg

sh "$(dirname "$(readlink -f "$0")")/Plotter Studio.command" "$@" && exit
printf 'Press Enter to close this window. '
read -r enter
exit 1

```
  ██████╗ ██╗      ██████╗ ████████╗████████╗███████╗██████╗   ██████████████▓▒░
  ██╔══██╗██║     ██╔═══██╗╚══██╔══╝╚══██╔══╝██╔════╝██╔══██╗  ███████████▓▒░
  ██████╔╝██║     ██║   ██║   ██║      ██║   █████╗  ██████╔╝  ████████▓▒░
  ██╔═══╝ ██║     ██║   ██║   ██║      ██║   ██╔══╝  ██╔══██╗  █████▓▒░
  ██║     ███████╗╚██████╔╝   ██║      ██║   ███████╗██║  ██║  ██▓▒░
  ╚═╝     ╚══════╝ ╚═════╝    ╚═╝      ╚═╝   ╚══════╝╚═╝  ╚═╝  ▓▒░
          ░▒▓  ███████╗████████╗██╗   ██╗██████╗ ██╗ ██████╗
        ░▒▓██  ██╔════╝╚══██╔══╝██║   ██║██╔══██╗██║██╔═══██╗
      ░▒▓████  ███████╗   ██║   ██║   ██║██║  ██║██║██║   ██║
    ░▒▓██████  ╚════██║   ██║   ██║   ██║██║  ██║██║██║   ██║
  ░▒▓████████  ███████║   ██║   ╚██████╔╝██████╔╝██║╚██████╔╝
░▒▓██████████  ╚══════╝   ╚═╝    ╚═════╝ ╚═════╝ ╚═╝ ╚═════╝

  ╞════ pen plotter control ════╡
```

# Plotter Studio

Pen plotter control with a local web UI, for SVG drawings from any program. Built for the UUNA TEK iDraw; AxiDraw and plain GRBL plotters are supported but untested. Four steps: Connect, Paper, Pen, Plot. Runs without a device in a simulator, and on an iPad in the same network. The page is made for computers and tablets, not for phones.

**Alpha.** Everything runs in the simulator, nothing has run on a real plotter yet. Have a plotter? Try it and tell us how it went in [issue #1](https://github.com/TLausZ/plotter-studio/issues/1); a note like "homing went to the wrong corner" already helps. Feedback from Windows and Linux is welcome there too, even without a plotter: so far Plotter Studio has only run on a Mac. Bug reports, pull requests and other plotters are welcome.

How to use it: [MANUAL.md](MANUAL.md), online at [tlausz.github.io/plotter-studio/MANUAL.html](https://tlausz.github.io/plotter-studio/MANUAL.html).

![Plotter Studio in the simulator: the stress test drawing is plotted, zoomed in, stopped, then a path is picked and plotted again](docs/plotter-studio.webp)

## Running

Needs Python 3.8 or newer with lxml (`python3 -m pip install lxml`, on Windows `py -m pip install lxml`, on Debian and Ubuntu `sudo apt install python3-lxml`).

Double-click the start file: `Plotter Studio.command` on a Mac, `Plotter Studio.bat` on Windows. On Linux right-click `Plotter Studio.sh` and choose Run as a Program (GNOME), or run it in a terminal. The files for Windows and Linux have not been tried on such a computer yet; a note in [issue #1](https://github.com/TLausZ/plotter-studio/issues/1) helps here, too. The browser opens; load a drawing with Open SVG in the app bar. For a try without a device, connect to the port "Simulation".

From a terminal, on any system:

```
cd extensions
python3 idraw_server.py idraw_demo.svg --sim
```

The page is at `http://127.0.0.1:8765/`, or on the next free port up to 8769. The drawing is optional. Other options are `--port N`, `--no-browser` and `--lan` for the iPad. With `--lan` anyone on the network can move the plotter, there is no login.

Tests: `python3 test_idraw_core.py`, `test_idraw_gcode.py`, `test_idraw_server.py` and `test_idraw_e2e.py` in `extensions/`, each prints `ok`. More in [TESTING.md](TESTING.md).

## Files

```
Plotter Studio.command       start file for the Mac
Plotter Studio.bat           start file for Windows
Plotter Studio.sh            start file for Linux
MANUAL.md, DESIGN.md, TESTING.md, TODO.md
iDraw Extension Analysis 2026-09-02.md   the original plugin and the firmware commands
docs/                        pictures for the manual; make_screenshots.py makes them again, make_animation.py the animation
extensions/
  idraw_core.py              plotter logic: transport, state, plot run, SVG loading
  idraw_server.py            local HTTP server
  idraw_web.html             the web UI in one file
  idraw_demo.svg             example with three layers
  fonts/                     the fonts of the page, nothing is loaded from the internet
  tests/                     test drawings, in the list at Open SVG
  test_idraw_*.py            tests
  idraw_deps/                from the original iDraw 2.0 plugin by UUNA TEK, unchanged: its SVG reader and pyserial
```

## Architecture

```
browser (idraw_web.html)  <-- HTTP/SSE -->  idraw_server.Session  -->  idraw_core.Plotter  -->  Transport (Serial, Sim)
```

`Plotter` holds the machine state and writes all G-code in two methods: `_move_abs` (XY; `_turn` holds the axis mapping) and `_z` (pen). `Session` adds the drawing, paper, placement and profiles. Its `keep()` writes the drawing and how far the plot is beside the settings (`idraw_interactive_settings.json.svg` and `.plot`), `restore()` brings them back at the next start. Besides the page and its fonts the server has four routes: `GET /api/snapshot`, `GET /api/ports`, `GET /api/events` and `POST /api/cmd`; the commands are listed at the top of `idraw_server.py`. Another UI only has to speak these four routes.

## Other plotters

`MODELS` in `idraw_core.py` lists the models, `dialect()` picks the command set: `drawcore` for the iDraw, `grbl` for GRBL 1.1 with Z as the pen, `ebb` for the AxiDraw. The AxiDraw and GRBL code is written from the vendors' code and has never run on a device, so start with small moves.

A plotter that is not in the list is added on the page, with + in step 1: name, travel and board, kept in the settings. Connect asks the board for its version; if it is of another kind than the model, nothing is connected and the page offers the models it can be.

## Adding features

- Test drawings: drop an SVG into `extensions/tests/`, it shows up in the list at Open SVG.
- Placement: `preset()` builds the transform for the buttons in step 4, `place()` applies it, `align()` moves the drawing's box.

## Status

As of 29 December 2026. Working in the simulator:

- all four steps, jog, pen, profiles, mm and inch
- plotters of your own
- test drawings, including a stress test with 31'550 paths
- plot with pause, layer pause, stop and progress
- resume from path N, or plot a single path picked on the board
- after a new start or a pulled cable, Home and Resume go on with the plot in the same place
- free placement: position, scale, rotation, align, drag on the board
- plot time estimate that learns from the last real plot
- preview with rulers and title block
- hidden-line removal
- path sorting for less pen-up travel
- transport timeouts
- a reload keeps the view
- LAN access

Not verified on a device yet, the iDraw H A1 comes first:

- homing and the direction of the axes
- the rest of a plot after a pulled cable or a power cut
- realtime commands; until then stop waits for the current G-code line
- behaviour after `$SLP`
- `G92` after releasing the motors

Not tried yet: the start files on Windows and Linux; the sounds and a dropped file in Safari.

Not built: copies, laser, multiple devices, webhook, a layout for phones.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). The bundled original code in `extensions/idraw_deps/` keeps its own licenses: `idraw2_0internal` and `ink_extensions` are GPL-2.0-or-later, `drawcore_plotink` and `serial` are MIT/BSD. The fonts of the page are under the SIL Open Font License, see `extensions/fonts/LICENSE.txt`. The Hershey font has its own license in `extensions/HersheySans1-LICENSE.txt`.

## Changes

What you notice when you use it. The full list is under Done in [TODO.md](TODO.md).

### 29 December 2026

- After a restart or a pulled cable the drawing and its progress are back; Home and Resume go on in the same place.
- SVG files: style sheets count, files without a size open, and step 4 says which text and images are left out.
- Plotters of your own, added with + in step 1.
- The window of a pause sets the next pen.
- The browser tab shows the progress; a pause, an error and the end make a sound.
- The pen goes up when Plotter Studio ends in the middle of a plot.
- Start files for Windows and Linux.

### 28 December 2026

- Open SVG and a start file replace the Inkscape extension.
- Sort paths saves travel, Join paths saves pen lifts.
- Pause while plotting, and Follow the pen when zoomed in.
- Errors stay in a window until it is closed.
- Big drawings react faster, and so does Hide lines.

### 1 October 2026

- Free placement: position, scale, rotation, align, drag on the board.
- Pick a path on the board and plot from there.
- Plot time estimate.

### September 2026

- First version: the page in the browser, the simulator, title block, test drawings, console and hidden lines.

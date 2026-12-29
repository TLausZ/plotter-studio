# TODO

Tasks and ideas for Plotter Studio. Move a line to Done when it is finished.

## Next

- Hardware test on the plotter (iDraw A1): work through the checklist in TESTING.md.
- Try the start files on Windows and Linux; they were written on a Mac.
- Test realtime commands (`!`, `~`, `?` during a move, `$J=`); if they work, make Stop immediate.

## Ideas

- AxiDraw and plain GRBL dialects exist but were never run on a board: needs an owner to test axis signs, EBB step scale, servo range and the GRBL handshake.

- Tablet: test on the iPad (also the sounds) and optimise touch handling (splitter hit area ~24 px, `touch-action: none` on splitter, board and zoom slider, maybe pinch zoom).
- Watercolor and brush setup wizard: guides through placing paint wells and brushes, dipping and rinsing positions.

## Done

- 29 Dec 2026: after a new start the drawing, its place on the sheet and the progress of its plot are back, also when the program was killed. Home brings back the origin of the plot and Resume goes on in the same place; the same after a pulled cable.
- 29 Dec 2026: fixed: after connecting without Home, the first move of a plotter that had stayed on went to a place counted from its last origin instead of the distance asked for.
- 29 Dec 2026: fixed: a test stroke or Plot this path moved the progress of a stopped plot, and Resume went on in the wrong place.
- 29 Dec 2026: the title block is off for new users, and Start plot without a drawing says so instead of plotting the title block alone.
- 29 Dec 2026: on a touch screen everything that is tapped is 44 px, across as well as upright.
- 29 Dec 2026: Tab reaches the four steps, the mouse wheel zooms, and an SVG file can be dropped on the page.
- 29 Dec 2026: a window says when Plotter Studio does not answer; before, a click on Stop did nothing and said nothing.
- 29 Dec 2026: the tab shows how the plot goes, and a pause, the end and an error sound.
- 29 Dec 2026: SVG files: style sheets count, shapes that cannot be seen hide nothing, a file without a size is read as in a browser, and step 4 says which text and images are left out.
- 29 Dec 2026: the time left counts travel and pen moves.
- 29 Dec 2026: the fonts of the page are in the project folder; it asks no other server.
- 29 Dec 2026: start files for Windows and Linux. A second start opens the page of the Plotter Studio that runs, on every system; `--lan` prints the address the iPad needs (before, on some computers, 127.0.0.1).
- 29 Dec 2026: plotters of your own: + beside the models adds one with its name, travel and board, the bin deletes it.
- 29 Dec 2026: Connect compares the board with the chosen model and offers the models it can be; after a failed connection nothing counts as connected.
- 29 Dec 2026: the list of ports follows what is plugged in; without a plotter the simulator is chosen, no other device.
- 29 Dec 2026: AxiDraw: pen heights in percent with profiles of their own, and Cycle works; before, the pen stood upside down and hardly moved.
- 29 Dec 2026: the board follows typed commands on GRBL plotters and AxiDraws, too; G91 and G20 typed by hand no longer change the next move of the pen.
- 29 Dec 2026: fixed: after an answer of several lines (`$$`, `$I`) every later answer was one line off.
- 29 Dec 2026: the window of a pause sets the next pen: profile, heights, Up and Down. A pen that is up or down goes to a new height at once, also after another profile is chosen.
- 29 Dec 2026: the pen goes up when Plotter Studio ends in the middle of a plot (Ctrl+C, a closed terminal window, a shutdown), and Disconnect waits for lines of more than 5 s.
- 29 Dec 2026: a Mac on battery stays awake while a plot runs or waits.
- 29 Dec 2026: keys do nothing behind an open dialog except Esc; Space presses the button that Tab has reached.
- 29 Dec 2026: 0,5 is read as 0.5, and numbers that make no sense are refused with a message.
- 29 Dec 2026: a settings file that cannot be read is kept and the page says so; saving never leaves half a file.
- 29 Dec 2026: requests from other websites are refused, and names in a drawing can no longer run code in the page.
- 28 Dec 2026: Hide lines draws the outlines of a drawing that has no strokes at all, as many logos; before, the board was empty.
- 28 Dec 2026: fixed: with Hide lines, an outline below the same shape filled without a stroke lost about half of its length (a circle of 377 mm kept 196 mm in 20 pieces). It stays whole now. If the shape above has a stroke, the edge is drawn once; before, parts of it were drawn twice.
- 28 Dec 2026: a small drawing stays round when it is enlarged: below 200 mm the curves are read as finely as in a drawing of 200 mm (an icon of 6 mm filling an A4 sheet: 0.01 instead of 0.66 mm beside the curve).
- 28 Dec 2026: points that make no difference (at most 0.01 mm beside the line drawn) are left out: about half the commands for drawings with many points.
- 28 Dec 2026: fixed: Fit to paper on a sheet no wider or higher than its margins (20 mm) gave a scale of 0 or below.
- 28 Dec 2026: the parts of the original plugin that Plotter Studio does not use are gone: 77 files in idraw_deps instead of 586, 1 MB instead of 24 MB.
- 28 Dec 2026: big drawings react faster: the drawing is placed, sent and drawn again only when it changed (unit, pause, title block: 0.05 instead of 0.65 s with 31'550 paths); Hide lines is up to ten times faster with long outlines.
- 28 Dec 2026: Hide lines is much faster (looks only at fills that can cover the line), and the busy dialog shows how far it is.
- 28 Dec 2026: the title block on the board follows pen width and feed rates at once.
- 28 Dec 2026: Join paths: paths that meet within the pen width are drawn without lifting the pen.
- 28 Dec 2026: errors open a window that stays until it is closed, and stay in the log after a reload.
- 28 Dec 2026: "step 2" in a message is a link to the step.
- 28 Dec 2026: Stop is red only while the machine moves, plots or waits.
- 28 Dec 2026: the zoom number is a button that shows everything again.
- 28 Dec 2026: Follow the pen: zoomed in, the board moves along with the carriage.
- 28 Dec 2026: a key or button refused because the plotter still moves lights up the status chip.
- 28 Dec 2026: moving without a connection says "Not connected" under step 1; the keys did nothing before.
- 28 Dec 2026: pen profiles can be deleted (bin beside Save).
- 28 Dec 2026: title block: rows are links to their settings, its width follows the text, long texts are no longer cut.
- 28 Dec 2026: Machine view is disabled until the travel range is known, before it did nothing.
- 28 Dec 2026: fixed: the board stayed empty when the page started in the Paper step.
- 28 Dec 2026: animation in README and MANUAL.md recorded again with the four steps, by docs/make_animation.py.
- 28 Dec 2026: polish after an unslop review: line icons instead of characters, section labels in sentence case, more space between groups, one kind of secondary button, notices in ink, slider in ink.
- 28 Dec 2026: feed rates and line width moved into the Pen step, the Speed step is gone; four steps.
- 28 Dec 2026: test drawings moved to the arrow at Open SVG; width and height only for Custom paper; one Stop; upright tablet: steps before the log, app bar stays; no model is called tested before the checklist is done.
- 28 Dec 2026: test_idraw_gcode.py (replay of the G-code, faults, random stops) and what it found: Resume left out the rest of an interrupted path; a long slow line could end the plot with "No reply"; replies were one line off after connecting; an error left the pen on the paper; Disconnect during a plot ended in an error; AxiDraw rounding added up.
- 28 Dec 2026: what changes the drawing is locked while a plot runs or is paused.
- 28 Dec 2026: Pause button while plotting, takes effect after the current path; a Stop right before a pause no longer gets lost; the time left no longer counts pauses.
- 28 Dec 2026: Sort paths in the Plot step, off by default; Open SVG in the app bar and a start file, the Inkscape extension is gone.
- 2 Oct 2026: MANUAL.md shows a crop of every small control and dialog it describes (docs/ui/, made by docs/make_screenshots.py); command reference escapes all columns.
- 1 Oct 2026: MANUAL.md section Test drawings: every file in tests/ with a picture (docs/tests/, made by docs/make_screenshots.py) and what it is for.
- 1 Oct 2026: e2e check title_block_switches uses corner button and Plot box in turn; e2e suite at 28 checks.
- 1 Oct 2026: corner button and the title block's Plot box no longer disagree on the corner: the server keeps the cycle, turning it on goes where the button would go next.
- 1 Oct 2026: the Title block row stays in the layer table when the title block is off; its Plot box and the corner button are the same switch.
- 1 Oct 2026: a reload keeps the view (step, zoom and pan, Sheet/Machine, placement details open), also during a plot; Reset starts at step 1 again; e2e suite at 27 checks.
- 1 Oct 2026: plot time estimate in the Plot step (drawn length, travel, pen moves) with a time factor per model from the last real plot of a minute or more; e2e suite at 26 checks.
- 1 Oct 2026: stress test drawing A4-portrait-migrant-mother-engraved.svg (31'550 paths) in tests/ with the e2e check large_drawing; e2e suite at 25 checks.
- 1 Oct 2026: path picker layout: slider over the full width, below it ‹ number › with Resume from path N and Plot only; the arrows step one path and run on while held; e2e suite at 24 checks.
- 1 Oct 2026: path picker in the Plot step: click a path on the board (crosshair over a path) or use the slider, Resume from path N or Plot only path N, available without a stop first; Trace drawing frame fixed; server and e2e tests use their own settings file; e2e suite at 23 checks.

- 1 Oct 2026: free placement in the Plot step (X/Y, scale in percent, align to sheet or margin, rotation in 15° or 90° steps and by angle, drag on the board); e2e suite at 22 checks.

- 14 Sep 2026: transport reply timeouts (expected move time plus 15 s, homing 120 s), link loss drops the connection; Resume from path N with slider after a stop; hidden-line removal in pure Python (checkbox in the Plot step, test drawing); AxiDraw (EBB) and plain GRBL dialects, marked untested; e2e suite at 20 checks.

- 4 Sep 2026: e2e suite at 18 checks, all passing (stop button, test drawing dropdown, outside-sheet warning, travel trace).
- 3 Sep 2026: test drawings folder with dropdown in the Speed step (replaces the test pattern buttons); Piter Pasma line test and DrawingBotV3 calibration sheet added.
- 3 Sep 2026: title block is plotted (Hershey single-stroke text, virtual last layer, corner button with off state as server setting).
- 3 Sep 2026: Playwright e2e suite (13 checks, reset before each, run by name), Reset button with dialog, TESTING.md.
- 3 Sep 2026: console input under the log sends hand-typed G-code and $ commands; the state tracks every line (G0/G1, G90/G91, G92, $H, $1, $SLP, $RST); manual moves leave a dashed trace on the board. A ? button opens the command reference; a click fills the input line.
- 3 Sep 2026: step tabs and Back/Next/Stop in the side column, board tools strip (title block corner, zoom, pan).

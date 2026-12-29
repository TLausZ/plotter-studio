# Plotter Studio manual

How to use Plotter Studio, from the SVG file to a finished plot. For the code, see [README.md](README.md).

Plotter Studio is an alpha. Only the simulator has been run so far. On a real plotter, start with small moves and keep a hand near the Stop button.

## Install

Plotter Studio needs Python 3.8 or newer and the package lxml:

```
python3 -m pip install lxml
```

On Windows the command is `py -m pip install lxml`. On Linux take the package `python3-lxml` of your system, on Debian and Ubuntu with `sudo apt install python3-lxml`. On Debian and Ubuntu your user also has to be allowed to use the serial ports: `sudo usermod -a -G dialout $USER`, then log out and in again; on another system the group can have another name.

Keep the project folder together: the start file and the server find everything else next to them. No internet connection is needed, the fonts of the page are in the folder, too.

## Start

Double-click the start file in the project folder: `Plotter Studio.command` on a Mac, `Plotter Studio.bat` on Windows. On Linux it is `Plotter Studio.sh`; in GNOME right-click it and choose Run as a Program, with another desktop start it from a terminal. The files for Windows and Linux were written on a Mac and have not been tried on such a computer yet.

A window opens with the server, and the page opens in the browser. If Plotter Studio is already running, a second double-click only opens the page again. Leave the window open until the plot is done: closing it, or Ctrl+C in it, ends Plotter Studio. A running plot then stops after the current line and the pen goes up; a second Ctrl+C does not wait for that. On Windows, end a plot with Ctrl+C: after its window is closed, a program has only five seconds there, and a long line takes more. The next start brings the drawing back and goes on with its plot, see [After an interruption](#after-an-interruption).

While a plot runs or waits at a pause, the Mac does not go to sleep by itself, also on battery. The screen may go dark. Closing the lid of a MacBook still puts it to sleep, and on Linux and Windows the sleep has to be switched off in the system settings.

If macOS refuses to open the file because it was downloaded, allow it once in System Settings under Privacy & Security.

From a terminal, on any system:

```
cd extensions
python3 idraw_server.py
```

A file name behind it opens that drawing at once. Further options:

- `--sim`: start with the simulator selected. It answers like a plotter and runs four times faster than real time.
- `--lan`: the page can also be opened from an iPad or another computer in the same network; the server prints the address. Anyone on the network can then move the plotter, there is no password. The page fits computers and tablets; it is not made for phones.
- `--port N`: a fixed port. Without it the server takes 8765, or the next free one up to 8769.
- `--no-browser`: do not open the page.

The start files take the same options when they are run from a terminal.

## Open a drawing

<img src="docs/ui/open-svg.png" alt="Open SVG button in the app bar with the arrow for the test drawings" width="137">

Open SVG in the app bar loads an SVG file from any drawing program, also from the iPad. You can also drag the file from its folder onto the page; a dashed line around the board shows that it can be dropped. The board then shows the whole sheet. After a change to the drawing, save it and open the same file again; the zoom stays where it was.

<img src="docs/ui/drop.png" alt="Corner of the board with a dashed white line along its edge while a file is held over the page" width="360">

Only lines can be plotted, so convert text to paths before saving. Text and images are left out, and step 4 says how many. The file should have a page size in mm or inches. Without one, 96 units are taken as 1 inch, as in a browser, and step 4 says how large that makes the page.

<img src="docs/ui/left-out.png" alt="Two notices in step 4: The file does not say how large the drawing is, 96 units are taken as 1 inch, which makes the page 210.1 × 297.1 mm; 2 texts and 1 image are left out, only lines can be plotted" width="487">

The arrow at Open SVG opens a list of test drawings. A test drawing replaces your document with a calibration sheet from the `tests/` folder; [Test drawings](#test-drawings) below shows each one and what it is for. The first entry, under Document, brings your document back. Your own SVGs dropped into `tests/` appear in the list too. While a drawing loads, or hidden lines are removed, a dialog with a spinner shows what is going on and how many seconds it has taken so far.

A file that cannot be read leaves the current drawing in place, and the log says why. While the plotter moves, no file can be opened.

## The page

The board on the left shows the sheet, the drawing and the carriage. Below it is the log with the console. On the right are the four steps, 1 Connect to 4 Plot. The tabs can be used in any order; a tick marks the steps that are done.

The app bar at the top shows the status (ready, moving, plotting, paused), the position with the unit (click it to choose mm, cm or in), the pen state, Open SVG, Reset and Stop. Stop turns red while the machine moves, plots or is paused; it can be clicked at any time, like Esc.

<img src="docs/ui/stop.png" alt="App bar while plotting: status Plotting and the red Stop button" width="612">

<img src="docs/ui/app-bar.png" alt="App bar: status Ready, position X 0.0 Y 0.0 with the unit list at mm, pen up, Open SVG, Reset, Stop" width="612">

The tab of the browser shows how the plot goes, so you can do something else in the meantime: "43% · Plotter Studio" while it runs, then "Paused", "Done" or "Error". With these three comes a short sound: two equal notes for a pause, three rising ones at the end, three falling ones for an error. After Stop there is none. Browsers let a page sound only once you have clicked in it, and every browser can mute a tab.

## The four steps

<img src="docs/manual-steps.png" alt="The four step tabs: 1 Connect, 2 Paper, 3 Pen, 4 Plot" width="500">

### Connect

Choose the port and click Connect. The list follows what is plugged in, also while the page is open. It starts with the port you used last, or with a board that Plotter Studio knows by its USB chip; any other device has to be chosen by hand. "Simulation" is always in the list and works without a plotter.

<img src="docs/ui/no-plotter.png" alt="Port Simulation and the Connect button, below them: No plotter found. It appears in the list when you plug it in. Simulation works without a device." width="495">

Choose your plotter in Model; the choice is remembered. No model has plotted on a real machine yet, the page says so below the list; start with small moves.

<img src="docs/manual-connect.png" alt="Connect step: port Simulation, model iDraw A4 with + and the bin beside it, Home button" width="420">

Connect asks the board what it is. If it belongs to another kind of plotter than the model you chose, nothing is connected and a window offers the models it can be:

<img src="docs/ui/which-plotter.png" alt="Dialog Which plotter is it? The board belongs to an AxiDraw, the chosen model is iDraw A4. Below it the model AxiDraw V3/A4 and the buttons Cancel and Connect" width="480">

If your plotter is not in the list, + adds it: a name, the travel of the carriage and the board, DrawCore as in an iDraw, GRBL, or EiBotBoard as in an AxiDraw.

<img src="docs/ui/own-plotter.png" alt="Dialog Your own plotter: the name Wall plotter, width 900 mm, height 600 mm, the board GRBL, Cancel and Save" width="480">

It then stands at the top of the list and stays there after a restart. To change it, choose it and click + again; under another name it becomes a further one. The bin deletes it, after a question. The models that come with Plotter Studio cannot be deleted.

<img src="docs/ui/own-row.png" alt="Model with Wall plotter chosen, the + and the bin beside it" width="479">

Home moves the carriage to the reference corner and sets the origin there. While a plot is unfinished, also after Stop, it brings back the origin of that plot; for a new sheet, set the origin in step 2 afterwards. Lift the pen before if it stands on the paper. An AxiDraw has no end switches: push its carriage to the home corner first, Home takes the place where it stands. Until Home, the place where the carriage was when you connected counts as 0/0.

### Paper

Tape the sheet to the table. Choose the format and orientation, or "Custom", which adds fields for width and height; type them, then Apply. Same as drawing takes size and orientation from the page of the open drawing. Opening another drawing does not change the sheet by itself.

<img src="docs/ui/paper-same.png" alt="Same as drawing button" width="151">

Then tell the software where the top-left corner of the sheet is. There are three ways:

- Against the stop corner: the sheet lies in the home corner, the origin is home.
- Jog the pen to the paper corner: move the carriage with the arrows until the pen is over the corner, then Set origin here.
- Push the carriage by hand: Release motors, push the pen tip onto the corner, Set origin here. The travel range is unknown afterwards and the machine frame is hidden.

Trace frame moves around the sheet with the pen up, so you can check the position.

<img src="docs/manual-paper.png" alt="Paper step: A4 landscape, Same as drawing, jog to the paper corner with Set origin here and Trace frame" width="420">

### Pen

Insert the pen. Down lowers it, Up raises it; the heights are in mm and can be changed in 0.5 mm steps with − and +, or typed, or with Shift+Up and Shift+Down on the keyboard. Lower the pen until it sits cleanly on the paper, raise it and check that it clears the sheet. When a height changes, also by choosing another profile, a pen that stands at it goes along at once.

On an AxiDraw the heights are percent of the way the servo can go, from 0 to 100, and the higher number is up; one step is 1 %. An AxiDraw has a list of profiles of its own, which starts with 60 for up and 30 for down.

<img src="docs/ui/pen-percent.png" alt="Heights of an AxiDraw: Up 60 %, Down 30 %, each with − and +, below them Up, Down, Cycle and Test stroke" width="479">

Cycle lowers the pen, waits half a second and raises it. Test stroke draws a 30 mm line to the right of the current position and returns.

Drawing and Travel are the feed rates with the pen down and up, in mm/min. Pen width is the width of the line you measured on paper, in mm. The title block prints it behind the name of the profile, and the board draws the lines that wide; the plot itself does not change.

In all number fields 0,5 is the same as 0.5. A value that makes no sense, like a feed rate of 0, is refused with a message, and the old one is back in the field.

Heights, feed rates and pen width form a profile. Type a name under "Save as" and click Save to keep it; choose it later in Profile. A changed name makes another profile, it does not rename the old one. The bin deletes the profile that is chosen, after a question; Default stays.

<img src="docs/ui/profile.png" alt="Profile group: Profile list and Save as with Fineliner 0.5, the Save button and the bin" width="479">

<img src="docs/manual-pen.png" alt="Pen step: profile, pen heights with − and +, Up, Down, Cycle, Test stroke, feed rates and pen width, jog cross with step sizes" width="420">

### Plot

Placement puts the drawing on the sheet:

- 1:1: the page's top-left corner on the origin, no scaling.
- Centered: 1:1, page centered on the sheet.
- Fit to paper: scaled to the sheet with a 10 mm margin.

Position, scale, rotation (click to unfold) places the drawing freely. X and Y are the top-left corner of the drawing on the sheet, Scale is in percent and keeps the drawing's centre. The six align buttons put the drawing against the left, centre or right and the top, middle or bottom of the sheet; with Margin selected, they keep the distance set under Margin from the edges. ↺ and ↻ turn the drawing about its centre by the step chosen next to them, 90° (for example a portrait drawing onto a sheet taped in landscape) or 15°. The Angle field takes a number directly and rounds it to 15°. The presets fit the whole turned page, so Fit to paper makes a drawing at 45° smaller. The size of the drawing is shown next to the angle. While this part is unfolded, you can also drag the drawing on the board with the mouse; folded, a drag on the board moves the view as before. The three buttons above start again from 1:1, Centered or Fit to paper and keep the rotation.

<img src="docs/ui/placement.png" alt="Position, scale, rotation unfolded: X, Y and Scale fields, six align buttons, Sheet or Margin, Margin field with the drawing size, Angle field, rotate left and right, 15 or 90 degree steps" width="479">

Layers lists the layers of the document with their number of paths. Untick a layer to skip it. Tick "Pause before" to stop before a layer, for example to change the pen. Layer names in Inkscape set the defaults: a name starting with `!` pauses before the layer, a name starting with `%` is a note layer and is never plotted. The last row, Title block, is the title block from the board; it is off at first. Its Plot box and the corner button on the board show the same thing: turned off with the corner button, the box is empty, and unticking the box turns the title block off. Turning it on again, with the box or the corner button, brings it back where it was when the box turned it off; after the corner button turned it off, it goes on with bottom right, as the button's cycle does.

<img src="docs/ui/layers.png" alt="Layers group: Hide lines behind filled shapes, Sort paths and Join paths, both with no gain here, and the table with Plot and Pause before boxes for 1 Frame, !2 Detail red and Title block, which is off" width="479">

Before a paused layer the pen lifts and this window opens:

<img src="docs/ui/pause-dialog.png" alt="Dialog Pause before layer !2 Detail red: the Profile list, the heights Up and Down with minus and plus, the buttons Up and Down, below them Stop and Continue" width="480">

Change the pen, then choose its profile, or set its heights as in step 3: Down lowers it, − and + or a typed number move it. Space and Shift+Up, Shift+Down work here, too. The pen stands where the last path ended and leaves a dot there when it is lowered; put a scrap of paper under it if that matters. Continue raises the pen to its height before the carriage moves.

Hide lines behind filled shapes drops the parts of lines that lie behind a filled shape drawn later in the document, as if the shape covered them. A line along the edge of such a shape stays if the shape has no stroke; if it has one, the edge is drawn once. A shape without a stroke only covers and is not drawn itself; if nothing in the drawing has a stroke, as in many logos, the outlines of all shapes are drawn. The drawing is loaded again when the box is toggled. If that takes longer, as with thousands of large fills on top of each other, a bar shows how far it is.

<img src="docs/ui/hiding-progress.png" alt="Busy dialog Removing hidden lines, 4 s, 62 %, with a bar" width="592">

Sort paths shortens the way with the pen up: from the end of each path the pen goes on to the nearest free path end, and draws a path backwards if that is closer. Layers stay in their order, only the paths within a layer change places and numbers. It saves most on drawings whose paths lie scattered in the file. Beside the box stands what it can save, for example "can save 21.0 m", and once it is ticked what it saves, "−21.0 m"; "no gain" means the drawing is in a good order already. Point at the number, or tap it on a tablet, to see the travel in both orders and the plot time saved. It is off at first, because the order can be on purpose, for example in a test drawing; the choice is remembered. It cannot be changed while the plotter moves.

<img src="docs/ui/sort-result.png" alt="Sort paths off, beside it can save 21.0 m; the popover below it: Travel with the pen up, as in the file 21.5 m, sorted 0.5 m, would save about 3 min" width="224">

Join paths saves pen lifts: a path that starts where the one before it in the same layer ends is drawn on without lifting the pen. The gap may be as wide as the pen width in step 3, measured on the paper, so the bridge is no wider than the line itself. The order and the direction of the paths stay; with Sort paths on, the sorted order counts. Beside the box stands how many lifts it can save, "can save 3 lifts", or saves, "−3 lifts"; point at it for the numbers and the time. It is off at first and the choice is remembered. A plot that was stopped keeps its paths and their numbers, also when you load another pen for the rest.

<img src="docs/ui/join-result.png" alt="Join paths off, beside it can save 3 lifts; the popover below it: Pen lifts, gaps up to 0.3 mm joined, separate 218, joined 215, would save about 1 s" width="244">

Start plot starts. If paths leave the sheet or the machine travel, they are amber on the board, the step says how many, and Start plot asks before plotting anyway. Stop (or Esc) stops after the current line and raises the pen. The house button moves the head to the origin. Trace drawing frame moves around the drawing with the pen up.

<img src="docs/ui/run.png" alt="Run row: Start plot, the house button for the origin, Trace drawing frame and the estimate of about 1 minute" width="479">

Points of the drawing that make no difference are left out: on the paper each of them lies at most 0.01 mm from the line that is drawn. The plotter gets fewer commands that way, for the stress test drawing about half as many.

While the plot runs, a Pause button stands below the progress. The pen finishes the current path, lifts and waits, for example to clean the pen or to straighten the sheet. The same window as before a paused layer then offers Continue and Stop. A long path takes its time, and the button reads "Pausing after this path" until it is done. Stop is the faster way to halt: it takes effect after the current line. Resume from N then goes on with the interrupted path, from its start.

<img src="docs/ui/pause.png" alt="Pause button" width="82">

Until the plot has ended, everything that changes the drawing is locked: placement, layers, paper, test drawing, model, Open SVG, Reset and the title block's corner button. Pen heights, feed rates, the pen profile and the unit stay free, so you can load another profile when you change the pen; the title block keeps the values it had at the start.

The notice in the step and the question of Start plot when paths leave the sheet:

<img src="docs/ui/outside-notice.png" alt="Amber notice: 6 of 8 paths leave the sheet (amber on the board). Change the sheet in step 2 or the placement, move the origin, or plot anyway." width="479">

<img src="docs/ui/outside-dialog.png" alt="Dialog Plot outside the sheet? with the buttons Cancel and Plot anyway" width="480">

Next to the buttons, ≈ shows how long the plot will take: the drawn length at the drawing feed, the travel between the paths at the travel feed, and a pen down and up per path. Hover over it for the three parts. Acceleration and the time the plotter takes to answer each line are not in the formula, so on a real plotter the first estimate is probably too short; by how much is not measured yet and depends on the drawing. After the first finished plot of at least a minute, Plotter Studio knows the ratio of the measured to the estimated time for this model and multiplies every later estimate by it; the hover text shows the factor. Time spent in layer pauses does not count, plots in the simulator do not change the factor, and Reset keeps it.

<img src="docs/ui/estimate-tooltip.png" alt="Hover text of the estimate: draw, travel and pen time, not yet measured on iDraw A1, acceleration not included" width="480">

Once a plot has run, a bar under the buttons shows the path number, the share of the drawn length that is done, and the estimated time left. The time counts the way with the pen up and the pen moves, too; the share does not, so it runs a little ahead on drawings with many long jumps.

Below them you pick a path: drag the slider across the full width, click a path on the board (the pointer turns into a crosshair over a path; with a finger, within about 20 px of the line), type its number in the field and press Enter, or step with the arrows beside it. One click on an arrow moves one path; hold it and it runs on, about 20 paths a second. The picked path is drawn thick, the paths before it count as done. "Resume from N" next to the field plots from there to the end, for example after a stop or when the pen ran dry. "Plot this path" plots just that one path and leaves out the layer pauses, for example to redraw a line the pen skipped; the head stays at the end of the path instead of going back to the origin. How far the plot is does not change by it: after a stop, Resume still goes on where the plot stopped. The house button next to Start plot sends it to the origin. After a stop the picker stands on the path where the plot stopped.

<img src="docs/ui/path-number-tooltip.png" alt="Path picker after a stop: slider, arrows around the path number 56, Resume from path 56, Plot only, and the hover text Path 1 to 185; Enter picks it" width="489">

![After a stop: a click on the curve picked path 5, drawn thick, path number 5 next to the arrows, Resume from 5 and Plot this path in the Run group](docs/manual-resume.png)

In the animation the stress test drawing runs in the simulator: plot, zoom in, stop, pick a path with the slider and the arrows, then Resume from N and Plot this path.

![Plotter Studio in the simulator: the stress test drawing is plotted, zoomed in, stopped, then a path is picked and plotted again](docs/plotter-studio.webp)

## Test drawings

The files in `extensions/tests/`, offered in the list at the arrow of Open SVG. A test drawing replaces your document until you pick your document again; placement, layers, the path picker and the plot work as with your own drawing. The four A4 landscape patterns come from code, `tests/make_test_svgs.py` writes them.

### A4-landscape-line-width.svg

<img src="docs/tests/A4-landscape-line-width.png" alt="Two fans of eleven lines each, starting in one point" width="210" align="right">

Measures how wide the pen really draws, after Piter Pasma. Eleven lines start in one point and fan out, so that the gap between neighbours grows by 1 mm for every 10 mm along the fan. The right fan draws every line twice, to compare a single with a double pass. Find where the lines stop touching, measure how far that is from the starting point in millimetres and divide by 10: that is the line width. Enter it as Pen width in step 3; the board then draws the lines as wide as they come out, and the title block prints the value.

<br clear="all">

### A4-landscape-speed-rows.svg

<img src="docs/tests/A4-landscape-speed-rows.png" alt="Six rows of zigzag lines with a small circle next to each" width="210" align="right">

Six rows of zigzag with a circle next to each, meant to run at 1'000, 2'000, 3'000, 4'000, 6'000 and 8'000 mm/min, one speed per row, to see up to which speed corners and circles stay clean. An SVG cannot carry a feed rate per path, so from the list every row plots at the drawing feed of the profile. To compare speeds, plot it once per speed and change Drawing in step 3 in between.

<br clear="all">

### A4-landscape-accuracy.svg

<img src="docs/tests/A4-landscape-accuracy.png" alt="A square with diagonals and an inscribed circle, a star of eight lines, and a millimetre ruler under and beside the square" width="210" align="right">

A 100 mm square with its diagonals and a circle, a star of eight lines and a millimetre ruler along each axis. Square and circle are drawn twice, once in each direction: if the two contours do not lie on top of each other, a belt has play. Star lines that miss the centre point to backlash when an axis changes direction. Measure the rulers with a steel rule: if 100 mm on the paper are not 100 mm, the scale of that axis is off.

Leave Sort paths and Join paths off for this one: sorting may turn paths around, and the test compares lines drawn in opposite directions.

<br clear="all">

### A4-landscape-pen-height.svg

<img src="docs/tests/A4-landscape-pen-height.png" alt="Eight short horizontal lines, one under the other" width="210" align="right">

Eight short lines, one under the other, meant to be drawn at pen heights from 3 to 6.5 mm in 0.5 mm steps, to find the height at which the pen draws a clean line without pressing too hard. An SVG cannot carry a pen height per path, so from the list every line plots at the Down height of the profile. To compare heights, use the ±0.5 buttons and Test stroke in step 3.

<br clear="all">

### A4-landscape-hidden-lines.svg

<img src="docs/tests/A4-landscape-hidden-lines.png" alt="Two long lines; the upper one passes a grey filled square and an empty square, the lower one a grey ring" width="210" align="right">

Two lines behind three shapes: a grey filled square, an empty square and a grey ring. With "Hide lines behind filled shapes" ticked in step 4, the upper line breaks off at the filled square and runs through the empty one, and the lower line breaks off in the grey band of the ring but shows in its hole. Untick the box and both lines run through everything. The fills themselves are not plotted, only the outlines.

<br clear="all">

### A3-landscape-line-width.svg

<img src="docs/tests/A3-landscape-line-width.png" alt="An A3 sheet, almost empty, with two small fans of lines in the top left corner" width="210" align="right">

Piter Pasma's line test in its original form: two small fans of lines that meet in a point, in the top left corner of an A3 sheet. Where the lines run together shows how wide the pen draws. The A4 line width file above is built after it, larger and with a known spacing, so it is easier to measure.

<br clear="all">

### A3-portrait-iDraw-test-sheet.svg

<img src="docs/tests/A3-portrait-iDraw-test-sheet.png" alt="An A3 portrait sheet with long diagonal lines crossing in an X pattern, short horizontal lines and a faint grid of dots" width="150" align="right">

The A3 test sheet UUNA TEK ships with the iDraw, in three layers: a grid of dots, short lines and long diagonals across the whole sheet. A good first plot on a new machine, and the drawing in the README screenshot. The file has more layers that are hidden in Inkscape; Plotter Studio leaves them out, as it does with every hidden layer.

<br clear="all">

### A3-portrait-pen-calibration.svg

<img src="docs/tests/A3-portrait-pen-calibration.png" alt="An A3 portrait sheet with ten fields of straight lines and ten fields of concentric circles, labelled 0.5 to 5.0" width="150" align="right">

The pen calibration sheet from DrawingBotV3: ten fields of straight lines and ten of concentric circles, with 0.5 to 5.0 mm between the lines. Plot it with the pen you want to use and look for the field where the lines just stop running together. That spacing is the narrowest hatching the pen draws cleanly, a useful value for the hatch settings in DrawingBotV3 or another generator.

<br clear="all">

### A4-portrait-mother.svg

<img src="docs/tests/A4-portrait-mother.png" alt="An engraving of Dorothea Lange's Migrant Mother, made of thousands of short curved strokes" width="150" align="right">

An engraving after Dorothea Lange's photograph Migrant Mother (1936), made by the author of Plotter Studio: 31'550 short paths on an A4 portrait sheet. It is the stress test: loading, the board and the path picker have to stay quick with it, which the e2e check large_drawing watches. With the default profile the estimate in step 4 is about 3 h 50 min. Set the paper to A4 portrait before plotting it.

<br clear="all">

## The board

Sheet fits the sheet into the view, Machine shows the whole travel range. That range is known only after Connect and Home, until then Machine is greyed out, also after Release motors; a click on it says what is missing. The zoom slider on the left goes from 0.5× to 8×. The mouse wheel, or two fingers on a trackpad, zooms around the pointer. Drag on the board to pan, double-click to go back to the fitted view. The rulers follow the unit.

<img src="docs/ui/board-tools.png" alt="Board tools: the corner button for the title block above the vertical zoom slider at 1x" width="48"> &nbsp; <img src="docs/ui/sheet-machine.png" alt="Sheet and Machine toggle with Sheet selected" width="172"> &nbsp; <img src="docs/ui/machine-unknown.png" alt="Machine greyed out, below it the popover: Travel range unknown, Click Home in step 1 first." width="216">

The number under the slider is a button when it is not 1×: a click shows the whole sheet again, centred, or the whole travel range with Machine selected.

Zoomed in, the button with the pen cross appears below the slider: Follow the pen. While it is on (white), the board moves along with the carriage, during a plot and when you move it by hand. The view stays still as long as the pen is near its middle, so short strokes do not shake it. Drag the board to look elsewhere; that turns it off.

<img src="docs/ui/follow.png" alt="Board tools at 3x: corner button, zoom slider, the number 3x as a button and the white Follow button with the pen cross" width="48">

Plotted paths turn dark, travel moves are dotted. Moves made by hand (jog, console) leave a dashed trace; a plot clears it.

The title block (sheet, scale, pen, feed, file) is plotted in single-stroke text as the last layer, "Title block". It is off until you turn it on with the corner button or in the layer list, and it is not plotted without a drawing. It fills itself from the settings and is as wide as its longest text; a text too long for the sheet goes on in another line. Click a row on the board to change it: SHEET opens the paper format, SCALE the scale, PEN the pen width and the profile, FEED the feed rates, FILE the file dialog. The corner button on the board moves it through the four corners and off.

<img src="docs/ui/title-block.png" alt="Title block: sheet A4 297.0 x 210.0 mm, scale 1:1, pen Default - 0.3 mm, feed 2000 / 8000 mm/min, file A4-landscape-pen-height.svg" width="509">

The line between board and log can be dragged to change their size; double-click resets it.

<img src="docs/ui/splitter.png" alt="The grip, a short grey bar on the edge between the green board and the log" width="280">

## Keyboard

Keys work when no input field has focus. Behind an open dialog only Esc does; the window of a pause also takes the keys for the pen. While a plot waits there, Esc closes an open dialog or the error window first, and the next Esc stops the plot. Tab goes from button to button, also through the four steps; a ring shows where it is, and Space or Enter presses that button. While the plotter still moves, a key or button is refused and the status at the top lights up amber for a moment. Without a connection they move nothing, and neither do the buttons; a small window under step 1 then says so.

<img src="docs/ui/step-focus.png" alt="The four steps, 3 Pen with a dark ring" width="519">

<img src="docs/ui/status-busy.png" alt="Status chip Moving, lit up amber" width="88"> &nbsp; <img src="docs/ui/not-connected.png" alt="Steps, below 1 Connect the window: Not connected, Choose the port and click Connect in step 1 first." width="527">

| Key | Action |
|---|---|
| Arrow keys | move the carriage by the current step |
| 1, 2, 3 | step size: 1, 10, 50 mm (0.1, 1, 5 cm; 0.05, 0.5, 2 in) |
| Space | pen up or down |
| Shift+Up, Shift+Down | current pen height 0.5 mm up or down (AxiDraw: 1 %), stored in the profile |
| Esc | stop |

## Console

The line under the log sends a G-code or `$` command as typed, for example `G1 X-20 Y-10 F3000` or `$H`. The reply appears in the log. Up and Down in the line go through the history. The ? button opens a command reference; a click on a command puts it into the line.

<img src="docs/ui/console-log.png" alt="Console after a stopped plot: the log with the sent G-code lines and Plot stopped, below it the input line and the ? button" width="600">

<img src="docs/ui/command-reference.png" alt="Command reference dialog DrawCore / GRBL commands, a table of command, purpose and reply" width="420">

The software follows the typed commands, so position and pen stay right: G0 to G3, G90/G91, G20/G21, G92, `$J=`, `$H`, `$1`, `$SLP` and `$RST`. After a command that moves the carriage without saying where to, like G28, and after a `$H` typed before the first Home, the log says that the position is not known; click Home before the next plot. Typed coordinates are machine coordinates. On the iDraw, G-code X is minus document Y and G-code Y is minus document X: `G1 X-20 Y-10` moves to document X 10, Y 20. On a GRBL plotter X and Y are the same as on the page.

An AxiDraw knows no G-code. It takes the commands in the [documentation of its board](https://evil-mad.github.io/EggBot/ebb.html), for example `SM,1000,800,800` for 10 mm to the right in one second. The software follows SM, XM and EM.

## Errors

An error opens a small window over the board, for example when a file cannot be read or the connection breaks. It stays until you close it, so you also see it when you come back later. If the connection failed, step 1 in it is a link. The errors are in the log too.

<img src="docs/ui/error.png" alt="Window Error: Connection failed: No reply to G1 X-15.000 Y-282.000 F2000 within 10 s. Connect again in step 1." width="436">

If Plotter Studio itself does not answer, because its window was closed or its computer sleeps, a window says so: after five seconds, or at once when you press a button. No button works then, not even Stop. The window closes by itself when Plotter Studio answers again.

<img src="docs/ui/server-gone.png" alt="Window Error: Plotter Studio does not answer. Until it does, no button works, not even Stop: if the plotter moves, its power switch stops it. Look whether the window of Plotter Studio is still open." width="436">

## After an interruption

Plotter Studio keeps the open drawing, its place on the sheet, the layers and how far the plot is. After the next start all of it is back, whatever ended the program: a closed window, a crash or a power cut. A file named at the start goes first. Two Plotter Studios side by side share the files for this, so at most one of the two drawings comes back.

If the plot was cut off, also by a pulled cable, step 1 says how to go on:

<img src="docs/ui/rest.png" alt="Reference in step 1: Home brings back the origin of the unfinished plot; below it the notice: idraw_demo.svg is plotted up to path 4 of 8. The pen may still be on the paper: lift it or take it out before Home. Then Resume in step 4 goes on." width="479">

1. Leave the sheet where it is. Lift the pen off the paper or take it out: Home moves the carriage, and nobody knows whether the pen is still down.
2. Connect, then Home. It puts the origin back to where it was for the first part of the plot.
3. Resume in step 4 draws the path that was cut off again, from its start, and goes on from there.

If the plotter itself was without power, compare the paper with the board on the page before Resume. The last few short paths can be missing on the paper although they count as done, because the plotter takes some moves before it draws them. Go back to the first missing path with the arrows.

On an AxiDraw, push the carriage to the home corner before Home. If the origin was set by hand after Release motors, or if another model is chosen now, its distance from the home corner is not known; step 1 then sends you to step 2 to set it again.

If the sheet lies elsewhere now, or you start over on a new one, set the origin in step 2 after Home, with Origin = home or Set origin here.

You can try the rest in the simulator before; how far the plot on the paper is does not change by that. Another drawing, Reset, and Hide lines, Sort paths or Join paths switched on or off make Plotter Studio forget the plot that was cut off.

## Reset

A reload of the page, also in the middle of a plot, comes back to the same view: the step, zoom and pan of the board, Sheet or Machine, and whether Position, scale, rotation is open. The browser keeps this, so another browser or the iPad starts with its own view.

Reset in the app bar puts view, placement, layers and origin back to the defaults after a confirmation, forgets a plot that was stopped, and the page starts again at step 1. Paper format and orientation, saved pen profiles, your own plotters, the time factor and the connection stay.

<img src="docs/ui/reset-dialog.png" alt="Dialog Reset everything? with the buttons Cancel and Reset" width="480">

## Troubleshooting

The board does not answer. The software waits for the expected move time plus 15 s (homing: 120 s), then drops the connection. Check the cable and power and go on as described in [After an interruption](#after-an-interruption).

The settings file could not be read. This can happen after a crash or a power cut. Pen profiles and settings start from the defaults, so check the pen heights before you plot. The damaged file is kept in the folder `extensions` as `idraw_interactive_settings.json.damaged`. It is plain text: the profiles can be read in it and entered again.

The page only says "Refused". It was opened under a name that Plotter Studio does not know. Use `localhost` or the address that the server prints; other names are refused so that no website can send commands to the plotter.

The page shows an old drawing. Started with a file name or an option, Plotter Studio runs beside one that is open already, on the next free port. Close the old browser tab and the window of the old one.

Stop takes a moment. Stop waits until the plotter has finished the current line. Long straight lines in the drawing therefore stop later than short ones.

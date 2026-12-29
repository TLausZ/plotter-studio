# Testing

Five scripts for the computer, all plain that print `ok` (no test framework). Run them from `extensions/`. The first four have to pass, the fifth lists what is still wrong; at the moment that is nothing.

Logic, `python3 test_idraw_core.py`: axis mapping and G-code of a plot run, origin after jog and `G92`, stop ends after the current line, resume from path N, plot only one path, plot time estimate and the timing of a run (pauses left out, none after a stop), placement modes, rotation and alignment, hidden lines (a filled shape looked up by its edges beside the line gives the same pieces as with every edge; a line along the edge of a shape stays whole if the shape has no stroke and is drawn once if it has one; a drawing without any stroke keeps its outlines), points left out (each at most 0.01 mm from the line drawn, no line longer than 5 mm by it), the curves of a small drawing enlarged (a circle of 5 mm is as round at 190 mm as one drawn that large), test patterns, lines typed in the console on every kind of plotter (G0 to G3 with comments and in inches, G90/G91, `$J=`, G92, `$H`, `$1`; SM, XM and EM on an AxiDraw; after G28 and the like the position is unknown), SVG files (style sheets, what cannot be seen, the size of the page in every unit and without one, text and images left out), the time left.

G-code and faults, `python3 test_idraw_gcode.py`: a small machine model follows the lines sent to the plotter and must have drawn exactly the paths on the board, past every point of the file, for the demo and every test drawing, in several placements and turns, sorted and unsorted, for iDraw, GRBL and AxiDraw; pen up on every travel, right feed rates, back at the origin at the end. A fake board with GRBL's move buffer then answers late, with an error or an alarm, not at all, or loses its cable; disconnect during a plot; another pen set in a pause, with Continue or Stop right behind the last command: the pen is at its new height before anything moves; 150 stops at random moments, each followed by Resume, after which every path must be complete. The cable or the program goes in the middle of a plot: after Home and Resume both parts together are the plot that nothing has interrupted. After connecting without Home, the first move goes as far as asked, also on a plotter that has stayed on. The fake board follows the GRBL documentation and the [analysis of the original plugin](iDraw%20Extension%20Analysis%202026-09-02.md); the real one can differ. Single tests by name: `python3 test_idraw_gcode.py replay random_stops`.

Server, `python3 test_idraw_server.py`: starts the server with the simulator on a free port and talks HTTP: snapshot with layers and strokes, connect, home, unit, placement (presets, rotate about the centre, align with margin, move, X field, bad values), layer flags (the title block row's Plot box turns the title block on in the last corner and off), jog, plot to the end, frame around the drawing, plot only one path (no layer pause, stays at the path's end, bad ranges refused), time factor (not from the simulator or plots under a minute), error on an unknown command; the drawing goes to a page again only when it changed, and a command that comes in while a snapshot is made never leaves an old drawing behind. Requests from other websites are refused. Numbers that make no sense are refused with a message, and every command gets an answer. A damaged settings file is kept, and saving on a full disk leaves the old one whole. The Mac is kept awake during a plot and a pause only. Ctrl+C, a closed terminal and a shutdown in the middle of a line of more than 5 s each end with the pen up; the closed window of Windows is imitated. Boards of all three kinds, made up, are connected with the right and the wrong model; a port without a plotter leaves nothing connected. The heights of an AxiDraw, its profiles and Cycle. Plotters of one's own are saved, changed, deleted and refused when they make no sense. A second start opens the page that runs or takes the next free port. The start files for Mac and Linux run with a stand-in for the server, in every shell the computer has; the one for Windows is only checked for its line ends and labels. The drawing and its plot are back after a new start, also when the program was killed; damaged files, another drawing, another model, a full disk, the simulator in between and a start that is broken off do no harm.

Browser, `python3 test_idraw_e2e.py`: starts the server with the simulator (40× faster) and drives the page in headless Chromium with Playwright (once: `pip install playwright`, `playwright install chromium`; `--headed` shows the browser). `reset(page)` runs before every check: fresh page without browser storage, mm, A4 landscape, 1:1, connected to the simulator, homed, pen up, no plot that waits for its rest. Checks are therefore independent of their order, and one or more can be run by name: `python3 test_idraw_e2e.py splitter zoom_and_pan`. One function per check:

| Check | What it verifies |
|---|---|
| stop_is_red_only_while_moving | Stop is quiet at rest and red while the machine moves, plots or waits, same size, never disabled, and stops a plot |
| steps_in_messages_are_links | "step N" in the four messages that name a step opens it, by mouse and keyboard; the small window closes |
| errors_stay_in_a_window | an error opens a window over the board that stays until closed; a connection lost during a plot shows the reason and a link to step 1; Stop, steps and board tools stay free |
| damaged_settings | started with a settings file that could not be read, the page says so in the error window, also after a reload |
| busy_lights_up_the_status | a command refused while the carriage moves lights up the status chip; a held key adds one line to the log |
| title_block_follows_the_pen_fields | a new pen width or feed shows in the title block at once, the fields in use stay as typed |
| hidden_lines_progress | long hidden-line removal shows a bar and a percentage that only grow, a quick one none |
| join_paths | the pen lifts saved beside the box, gaps up to the pen width joined, following a new pen width without disturbing the Pen step, separate again when off |
| nothing_is_silent_without_connection | without a connection every key, the console and every button that moves the machine show "Not connected"; the buttons are collected from the page, new ones are covered |
| connect_and_home | disconnect, status chip, the "Not connected" window leaves step 1 free to click and closes on connecting, a held key logs once, connect to Simulation, home, position 0/0, pen unknown |
| steps_fit_without_scrolling | each of the four steps fits the panel at 1280 × 690 |
| keyboard_jog_and_pen | keys 2 and arrows move 10 mm, Space toggles the pen, home symbol returns to origin |
| keys_behind_a_dialog | an open dialog takes the keys, nothing moves behind it; Esc still stops, Space on Cancel is a click on it |
| space_on_a_button | Space presses the button that Tab has reached, as Enter does; after a click with the mouse it moves the pen |
| console | hand-typed line updates position and trace, history with arrow up, reference dialog fills the input |
| paper_and_title_block | format and orientation appear in the title block |
| paper_fields_and_orientation | the size and the sheet rectangle follow format and orientation; only Custom has fields for width and height, starting from the size before |
| paper_same_as_drawing | Same as drawing takes format and orientation from the drawing's page, also turned by 90°; an unknown size becomes Custom; opening a drawing alone leaves the paper |
| pen_height_steps | − and + change a pen height by 0.5 mm, a typed value is taken, both heights stand in one row |
| decimal_comma | 0,5 is 0.5 in the fields of the steps Paper, Pen and Plot; what makes no sense opens the error window, the old value is back, and Save saves nothing |
| units | cm in readout and title block, back to mm, without drawing the paths again |
| splitter | drag resizes the board, minimums for console and board, double-click resets and forgets |
| zoom_and_pan | 4× quarters the viewBox around the centre, drag pans, 0.5× doubles it, double-click resets |
| title_block_corner | button cycles the four corners and off with the matching icon, the title block is a virtual last layer; off keeps the row with its Plot box empty and no strokes; box and corner button turn it on where the button would go next and off again, in step; the choice is a server setting and survives a reload |
| speed_in_the_pen_step | feed rates and pen width stand in the Pen step; Save keeps them in the profile |
| buttons_level_with_fields | buttons beside a field stand on its middle line |
| delete_profile | the bin deletes the chosen profile after a question and goes back to Default; Default stays, and nothing is deleted while a plot runs |
| zoom_number_shows_everything | the number under the zoom slider brings back the whole sheet or travel range, centred, from 4× with pan and from 0.5× |
| follow_the_pen | zoomed in, Follow keeps the pen in the middle half of the board, also while plotting and after a reload, without drawing the paths again; dragging turns it off, a click does not |
| title_block_links | a click on SHEET, PEN, FEED or SCALE opens its step with the field focused, FILE the file dialog; the block grows with a long profile name |
| title_block_switches | Corner button and the title block's Plot box used in turn, ten steps: after the box turned it off the button brings it back to the same corner, after the button turned it off both go on with bottom right; icon, box and the corner of the strokes agree after every step. |
| reset_button | Reset in the app bar opens a dialog; Cancel changes nothing; Reset restores mm, 1:1, view, layers and keeps the paper, clears browser storage (the reloaded page starts at step 1 and stores only its new view), keeps the connection |
| plot_with_pause | plot runs, pause dialog before the `!` layer, continue, finished with all strokes done (drawing plus title block) |
| pause_button | Pause while plotting waits after the current path with the pen up; the dialog survives a reload; Continue draws the rest; the button is there only while plotting |
| pen_in_a_pause | the window of a pause sets the next pen: profile, heights by step, typed and by key, Up and Down; the page follows, also after a reload, and Continue raises the pen to its height before the carriage moves; Space presses no button behind the window, Esc closes an error or a dialog without ending the plot |
| locked_while_plotting | Placement, layers, paper, test drawing, model, Open SVG, Reset and the corner button are disabled while a plot runs or waits, and free afterwards |
| narrow_layout | at 820 px: board, steps, log in this order, the app bar with Stop stays on top while scrolling |
| stop_with_escape | Esc stops a running plot, pen up, status ready |
| stop_button | the red Stop in the app bar stops a running plot like Esc |
| test_drawing_dropdown | The list at the arrow of Open SVG has the groups Document (the document) and Test drawings; a file from tests/ replaces the document and clears trace, done marks and progress; the first entry brings the document back |
| open_svg | Open SVG in the app bar: a picked file replaces the document, the same file picked again brings its changes, a broken file leaves the drawing and writes the error to the log; another drawing is shown whole, the same file again keeps the zoom; the app bar fits at 1280 px |
| outside_sheet_warning | A4 drawing at 1:1 on a 148 × 105 sheet: amber paths, notice in the Plot step, Start plot opens the confirm dialog, Cancel starts nothing, Plot anyway starts |
| travel_trace_during_plot | a plot clears the manual trace, leaves dotted travel segments only, the next plot starts with an empty trace |
| model_dropdown | Untested models carry the label and the hint; after a reconnect an AxiDraw model sends EBB commands, no G-code; its heights are percent, higher is up, 100 at most |
| ports | step 1 starts with a known board or the port used last, never with another device; a plotter plugged in later appears by itself, a choice made by hand stays; without one the hint says so |
| own_plotter | + adds a plotter with name, travel and board, in the unit in use, refuses empty, taken and senseless values, and changes it later; its travel is the Machine view; the bin deletes it after a question |
| board_of_another_kind | Connect with the wrong model opens the window with the models that fit and connects with the one chosen; Cancel connects nothing; while connected no model of another kind can be chosen; a plotter of one's own gets the board that answered |
| rest_after_a_new_start | Plotter Studio ends in the middle of a plot and starts again: drawing, placement and progress are back, step 1 says what to do before Home (another text for an AxiDraw and for a plot in the simulator), Resume is refused before the origin is there, Home brings it back, Origin = home in step 2 sets the home corner instead, the plot finishes; Plot this path does not change how far it is |
| cable_pulled | a connection lost during a plot: step 4 sends to step 1, and step 1 says how to go on |
| resume_from_path | After a stop the Run group shows a slider and Resume from N; the plot continues from there and finishes. |
| path_picker | Without a stop first the Run group offers the picker at path 1; over a path the board shows the crosshair, a click picks it (thick, the paths before done), a click on the empty mat keeps the pick and drops the crosshair, Plot this path draws just that path, the head stays at its end and the picker moves on to the next; ⌂ next to Start plot goes to the origin. |
| path_stepping | The number field picks a path (Enter; beyond the last means the last), ‹ and › step one path per click and stop at the first, held down they run on and stop when released; Resume from N follows. |
| large_drawing | Stress test: the engraving with 31'550 paths from tests/ loads and is drawn within 10 s with the busy dialog open meanwhile and closed afterwards, a click on the board picks a path; no plot (the 40× simulator outruns the page). |
| plot_estimate | The time estimate next to Trace drawing frame equals `idraw_core.estimate` on the same paths and shows it with its parts in the hover text; a measured time factor for the model scales it. |
| focus_ring | a clicked button gets no focus ring when an arrow key follows, moving with Tab still shows it |
| machine_view | Machine zooms out to the travel range; without a known range the button is greyed out and a click opens a popover that says to click Home |
| reload_in_every_step | the page reloaded in each of the four steps draws panel, position and board |
| view_survives_reload | A reload keeps step 4, zoom 4× with the same viewBox, Machine and the open placement details; a reload during a plot comes back to step 4 with the plot running. |
| hidden_lines | The checkbox in the Plot step reloads the drawing with lines behind fills split; the setting survives a reload. |
| sort_paths | The checkbox in the Plot step orders the paths for less travel and lowers the estimate; beside it stands "can save 21.0 m" while it is off, "−21.0 m" while it is on, or "no gain"; pointing at it or tapping it opens the travel in both orders and the time saved; the setting survives a reload; unticking brings the document's order back. |
| placement_adjust | Position, scale, rotation: rotate by 90°, a preset keeps the rotation, 15° steps and the angle field (rounded to 15°), align right to a 10 mm margin, X field, scale 50 % halves the width, back to 1:1. |
| drag_drawing | With Position, scale, rotation open, dragging the drawing on the board moves it by the dragged distance; 1:1 brings it back. |
| page_without_internet | the page asks no other server, and its fonts come from the project folder |
| title_and_sound | the title of the tab shows the percentage, pause, end, error and test strokes; pause, end and error sound, Stop and refused input do not |
| server_gone | without the server a window opens after some seconds, at once on Stop, and the tab says so; it closes when the server is back; Reset without a server leaves the page as it is |
| sizes_for_fingers | on a touch screen, 1180 × 820, 1080 × 810 and 820 × 1180, all that can be tapped is at least 44 px, in the four steps and the dialogs; with a mouse the sizes stay |
| what_the_file_lacks | step 4 says which text and images are left out, and which size a file without one gets |
| steps_by_keyboard | Tab reaches the four steps in their order, Enter opens one and the focus stays on it; a click with the mouse leaves none |
| mouse_wheel | the wheel zooms step by step around the pointer, with small turns and large ones, back to the whole sheet; over the panel it scrolls |
| drop_a_file | an SVG file dropped anywhere on the page opens, with a dashed line around the board before; another file is refused with a message, behind a dialog nothing opens |
| names_are_text | names of layers, files and profiles with quotes and HTML in them are shown as they are; such a profile can be chosen again and deleted |

The server and e2e runs write their settings to an empty file in a temporary folder, so they start from the defaults and never touch `idraw_interactive_settings.json`. Add a check by writing `check_<name>(page)`, listing it in `CHECKS`, and adding its line to the table above. A click or a select that sends a command goes through `click_cmd` or `select_cmd`, which wait for the server's reply: the server is threaded, so two commands sent back to back can finish in the wrong order.

Known problems, `python3 test_idraw_known.py`: none at the moment, the 8 from the review on 29 December 2026 are fixed. A new one goes in there as a check. It says how it should be and fails today; the output has a line for each with what happens now. `ok` means that all of them still fail. A check that passes is reported as `FIXED` and the script ends with an error, until the check has moved to the normal tests, where it has to pass from then on: `test_` to one of the first three scripts, `check_` to `CHECKS` in the browser tests. `BROKEN` means that the check itself no longer works.

Not covered: screenshot comparisons, touch and tablet, the real plotter (checklist below). Phones are not supported and not tested.

## Checklist for the plotter

For the first runs on an iDraw H A1, from harmless to serious. Go on only when a line is right. Keep a hand near the power switch: Stop waits for the current line, and the board may already hold more moves in its buffer. After each session copy the log from the page into a text file; differences from the simulator go into the fake board in `test_idraw_gcode.py`.

### Without a pen

- [ ] With the power off, push the carriage to the middle by hand. Then switch on and connect: the log shows the version, the status is ready. Write down the version.
- [ ] Disconnect, choose a GRBL model and connect: the page says that the board belongs to an iDraw and offers the iDraw models.
- [ ] Up and Down in step 3, before Home: small Z is up, large Z is down.
- [ ] Disconnect in the middle of the table, connect again and jog 10 mm without Home: the carriage moves 10 mm, no more.
- [ ] Jog 1 mm, then 10 mm in each direction: right on the page is right on the sheet, down is down. Measure 100 mm in X and Y.
- [ ] Home: the carriage goes to the home corner and then to the origin corner, without hitting a stop. If it moves the wrong way, switch off and correct `home()` in `idraw_core.py`.
- [ ] Trace frame with A4 in step 2: the carriage follows the edges of a sheet in the origin corner.
- [ ] Release motors, push the carriage, Set origin here: position 0/0, Trace frame starts from there.
- [ ] In the console: `$SLP`, then a jog. Does the board wake up, and is the position still right?

### With a pen, on scrap paper

- [ ] Set the heights in step 3, then Cycle and Test stroke.
- [ ] A4-landscape-accuracy, with Sort paths off (sorting may turn paths around and hide belt play): measure the lengths, look at whether lines meet at the corners.
- [ ] A4-landscape-pen-height and A4-landscape-speed-rows: choose height and feed rates, save the profile.
- [ ] The demo drawing with the pause before layer 2: change the pen, set its heights in the window with Down, − and +, Continue. The pen lifts to its new height before the carriage moves.
- [ ] Is the pen up and at rest when the pause dialog appears? If it still moves, the board works through its buffer. Write down for how long.
- [ ] A drawing with and without Join paths: no visible bridges, fewer pen lifts.
- [ ] The same drawing with and without Sort paths: same picture, compare the time with the estimate.
- [ ] A4-portrait-mother, Resume from path 31000: once as it is, once with `THIN = 0` in `idraw_core.py` (every point, about twice the commands; restart Plotter Studio). Same picture? Compare time, noise and vibration.

### Faults

- [ ] Stop in the middle of a long line, then in a drawing of many short lines: how long does it take, does the pen lift?
- [ ] Resume from N after the stop: the interrupted path is drawn again and lies on the first one.
- [ ] One line at 200 mm/min over the whole sheet, followed by short ones: no "No reply" in the log.
- [ ] Pull the USB cable while the pen draws: the page shows disconnected. Does the carriage stop? Lift the pen, plug in, Connect, Home, Resume from N: does the rest meet the first part?
- [ ] The same with the power of the plotter instead of the cable: how many paths are missing on the paper that count as done?
- [ ] End Plotter Studio in the middle of a plot (Force Quit in the Activity Monitor) and start it again: the drawing is there, step 1 says how to go on, and the rest meets the first part.
- [ ] Disconnect during a plot, also in a line of more than 5 s: the pen lifts first.
- [ ] Ctrl+C in the Terminal window during a long line, then the same by closing the window: the pen lifts after the line.
- [ ] A plot on battery that takes longer than the time until the Mac would sleep, without touching the computer.
- [ ] Only without a pen and with a hand on the switch: type `!` during a long move, then `~`. If the board stops and goes on, Stop and Pause can become immediate.

### Around it

- [ ] Double-click on `Plotter Studio.command` in the Finder, also on a Mac without lxml.
- [ ] `Plotter Studio.bat` on Windows and `Plotter Studio.sh` on Linux: the page opens, a second start only opens it again, Connect finds the plotter; with the pen lowered by hand, Ctrl+C and a closed window raise it. The same without lxml: the window says what to install.
- [ ] In Safari on the Mac and on the iPad: the sounds at a pause and at the end, and a file dragged onto the page.
- [ ] A whole plot from the iPad with `--lan`.

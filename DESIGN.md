---
version: alpha
name: Plotter Studio
description: Material Design 3 components on the drafting palette (light panel, ink black, white controls) around a drafting board that stays a drafting board.
omitted:
  - elevation-levels-4-5
colors:
  primary: "#1B1B1B"
  on-primary: "#FFFFFF"
  primary-container: "#E2E4DD"
  secondary-container: "#E2E4DD"
  on-secondary-container: "#1B1B1B"
  tertiary: "#1F5FBF"
  error: "#C8102E"
  on-error: "#FFFFFF"
  error-container: "#F7D6DA"
  amber: "#C98A00"
  surface: "#ECEDE8"
  on-surface: "#1B1B1B"
  on-surface-variant: "#5C5F58"
  surface-container-lowest: "#FFFFFF"
  surface-container-low: "#ECEDE8"
  surface-container: "#E2E4DD"
  surface-container-high: "#FFFFFF"
  surface-container-highest: "#D6D9D0"
  outline: "#C9CCC3"
  outline-variant: "#D8DBD3"
  mat: "#2E5C4C"
  paper: "#FFFFFF"
  ink: "#1B1B1B"
  ink-faint: "#B8BDB5"
  pen-down: "#C8102E"
  pen-up: "#1F5FBF"
  origin: "#C98A00"
typography:
  headline-medium:
    fontFamily: Roboto, system-ui, sans-serif
    fontSize: 28px
    lineHeight: 36px
    fontWeight: 400
  title-large:
    fontFamily: Roboto, system-ui, sans-serif
    fontSize: 22px
    lineHeight: 28px
    fontWeight: 400
  title-small:
    fontFamily: Roboto, system-ui, sans-serif
    fontSize: 14px
    lineHeight: 20px
    fontWeight: 500
    letterSpacing: 0.1px
  body-medium:
    fontFamily: Roboto, system-ui, sans-serif
    fontSize: 14px
    lineHeight: 20px
    letterSpacing: 0.25px
  body-small:
    fontFamily: Roboto, system-ui, sans-serif
    fontSize: 12px
    lineHeight: 16px
    letterSpacing: 0.4px
  label-large:
    fontFamily: Roboto, system-ui, sans-serif
    fontSize: 14px
    lineHeight: 20px
    fontWeight: 500
    letterSpacing: 0.1px
  data:
    fontFamily: Roboto Mono, Menlo, monospace
    fontSize: 14px
  log:
    fontFamily: Roboto Mono, Menlo, monospace
    fontSize: 12px
    lineHeight: 18px
  drafting:
    fontFamily: Barlow, system-ui, sans-serif
    fontSize: 2.6mm
  drafting-mono:
    fontFamily: IBM Plex Mono, Menlo, monospace
    fontSize: 2.6mm
rounded:
  none: 0px
  extra-small: 4px
  small: 8px
  medium: 12px
  large: 16px
  extra-large: 28px
  full: 9999px
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
components:
  top-app-bar:
    height: 56px
    backgroundColor: "{colors.surface}"
    typography: "{typography.title-large}"
  side-sheet:
    width: 440-520px
    backgroundColor: "{colors.surface-container-low}"
    padding: "{spacing.xl} {spacing.lg}"
  primary-tabs:
    height: 44px, top of the side column
    indicator: 3px "{colors.primary}", rounded top
  button-filled:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    height: 40px
    rounded: "{rounded.full}"
    padding: "0 {spacing.xl}"
  button-outlined:
    borderColor: "{colors.outline}"
    textColor: "{colors.primary}"
  button-error:
    backgroundColor: "{colors.error}"
  icon-button:
    size: 48px
    rounded: "{rounded.full}"
  segmented-button:
    height: 40px
    selectedBackground: "{colors.secondary-container}"
    borderColor: "{colors.outline}"
  text-field-outlined:
    height: 56px
    rounded: "{rounded.extra-small}"
    borderColor: "{colors.outline}"
    focusBorder: 2px "{colors.primary}"
  status-chip:
    height: 32px
    rounded: "{rounded.small}"
  dialog:
    backgroundColor: "{colors.surface-container-high}"
    rounded: "{rounded.extra-large}"
    padding: "{spacing.xl}"
  linear-progress:
    height: 4px
    color: "{colors.primary}"
  board:
    backgroundColor: "{colors.mat}"
    grid: 10mm minor, 50mm major
  title-block:
    width: longest value + 16mm, at most the sheet less 6mm on each side
    height: 4.2mm per line
    font: Hershey Sans 1-stroke, labels 1.6mm, values 2.2mm cap height
  log:
    typography: "{typography.log}"
    height: remaining column below the board (board takes 70 %)
    backgroundColor: "{colors.surface-container-low}"
---

## Overview

Two worlds meet on one screen and are kept deliberately distinct. The tool chrome (app bar, step tabs, forms, dialog, log) follows Material Design 3 so it behaves like every other app the operator uses on a Mac or an iPad: familiar buttons, text fields with floating labels, a pause dialog with the expected corner radius. The work surface (the board) stays a drafting table: a green cutting mat with a millimetre grid, a white sheet, rulers, and a title block drawn where a draughtsman writes it. The chrome uses the drafting palette (light neutral panel, ink black, white controls), so both halves read as one workbench.

The page has one job: get a drawing onto paper correctly, then watch it plot. The four steps are a real sequence, so they are numbered primary tabs.

## Colors

The palette is the drafting palette, mapped onto M3 colour roles rather than generated from a seed: primary is ink black, so the one filled button per step, the active tab indicator, selected segments and the progress bar are black on the light neutral panel. Controls are white with a light outline. Surface containers are neutral greys (`#ECEDE8`, `#E2E4DD`), the dialog is white.

Three signal colours with one meaning each: error red for pen down, Stop and errors, blue (tertiary) for pen up, amber for paused, notices and the origin. Amber is an edge or a fill, never text: on white it only reaches about 3:1, so the words stand in ink. Sliders are ink like the other controls, not the browser's blue. Green is never a status; the mat is green. Single light scheme by choice; the sheet is physical and does not change with the system theme.

Board colours stay outside the roles: pending strokes in `ink-faint`, strokes that leave the sheet or the machine travel in amber, plotted strokes in `ink`, the path picked for Resume or Plot this path in `ink` at twice the line width (at least 4 screen px; over a pickable path the pointer is a crosshair), pen cross red when down and blue when up. Manual moves (jog, console) leave a dashed trace in the same two colours; during a plot the pen-up travel between paths leaves a dotted blue trace, the strokes themselves show the pen-down part. The trace clears on home and at the start of a plot.

## Typography

Roboto in the M3 type scale for the chrome: headline-medium for the step title, title-large for the app name, title-small in sentence case for section labels, never uppercase, body-medium for guidance, label-large in every button. Roboto Mono for every number the machine will receive: coordinates in the app bar, tab numbers, jog step sizes, numeric text fields, the log. On the board the drafting faces remain (Barlow and IBM Plex Mono in millimetre sizes) because the board is a drawing, not a UI. The font files are in `extensions/fonts`; the page loads nothing from the internet.

## Layout

### Names of the parts

Used in code, comments and conversation.

- App bar: the top bar with the name, status chip, position readout with the unit as a small list, pen state, Open SVG with an arrow for the list of test drawings, the Reset text button (opens the reset dialog: everything but the connection, the saved pen profiles and the user's own plotters back to the defaults) and the Stop button (same as Esc): outlined at rest, red while the machine moves, plots or is paused, never disabled and always in the same place.
- Board: the green area on the left with the sheet, rulers, trace and title block. On it: the board tools (dark strip top-left: title block corner button, zoom slider) and the Sheet/Machine toggle top-right on the same kind of dark strip (inverted there: the selected segment is white with the check mark, the other one transparent with white text).
- Splitter: the console's top edge, styled as an M3 bottom sheet drag handle (32 × 4 px pill, on-surface-variant at 40 %, full on hover, in a 20 px zone laid over the console's top edge, no extra band); drag resizes, double-click resets to the default (board 70 %), the height is remembered in the browser. Console minimum: two log lines plus the input line.
- Console: below the board, a bottom sheet made of the log and, under a divider, the input line with the ? button that opens the command reference dialog.
- Side column: the right column, made of the step tabs (1 Connect to 4 Plot), and the step panel with the current step's groups. Steps are switched with the tabs only. They are buttons, so Tab reaches them; the focus ring stands inside the tab.
- Own plotter dialog: behind + beside the model. Name over the full width, below it width, height and board in one row; it starts with the values of the chosen model, and with the name too if that is one of the user's own.
- Kind dialog ("Which plotter is it?"): shown by Connect when the board belongs to another kind of plotter than the model. It offers only the models that fit; its filled button connects.
- Pause dialog: shown before a `!` layer and after Pause in the Run group, on every open page. It holds the controls of the Pen step that the next pen needs: profile, heights, Up and Down. It takes the focus when it opens, so Space moves the pen and presses no button behind it.
- Join number: like the sort number, in pen lifts ("−335 lifts", "can save 335 lifts").
- Sort number: the pen-up travel Sort paths saves ("−21.0 m") or, while it is off, could save ("can save 21.0 m"), small and muted beside its box, dotted underline; pointing at it (mouse) or tapping it opens a popover with the travel in both orders and the time saved. Results of a setting stand beside the setting like this, not in a dialog or an extra line.
- Busy dialog: shown when a command takes longer than 300 ms (loading a drawing, hidden-line removal) and when a large snapshot is drawn; it closes once the board shows the result. Spinner on the left, the action as headline, the seconds elapsed below in monospace. No buttons, Esc does not close it.

### Arrangement

Spacing is on a 4 px grid (2 px inside small controls). Between groups 16 px, between a section label and its controls 4 px, between rows 8 px; every step still fits the panel at 1280 × 690 without scrolling.


Top app bar 56 px with the name on the left and, on the right, the status chip, the position readout, the unit list behind it (mm, cm, in) and the pen state. Below it the height is split: the board on the left takes all remaining width (70 % of the column, the log below it takes the rest), the side column on the right is 440 to 520 px wide. The side column is one unit: the four step tabs at its top and the step panel with the step's groups stacked. The Sheet/Machine view toggle floats in the board's top-right corner; a translucent dark strip in the top-left holds the board tools: a corner button (a sheet with the corner marked, empty when off) cycles the title block through the four sheet corners and off; the choice is a server setting. The title block is plotted: it is a virtual last layer "Title block" in the Plot step, drawn in the single-stroke Hershey Sans font as wide as its longest value (a value too long for the sheet goes on in another line, nothing is cut), so board and paper show the same thing. A click on one of its rows opens the control the text comes from; the row under the pointer is shaded. Its row stays in the layer table when it is off; the Plot checkbox is the same switch as the corner button (empty when off). It is off for a new user, a title block is something one asks for. The button cycles bottom right, bottom left, top left, top right, off; turning it on again with either control goes where the button would go next, i.e. back to the corner the box turned it off in. Below it a vertical zoom slider snaps to 0.5× to 8× of the fitted view; above 1× the board can be dragged to pan, a double-click resets zoom and pan, and so does the number under the slider, which is an outlined button except at 1×. Above 1× a Follow button (pen cross icon, white when on, outlined when off, like Sheet/Machine) appears below the slider: the view moves along as soon as the pen leaves its middle half, so short strokes do not shake it; dragging the board turns it off. With a 1280 px window the board is about 760 px wide, close to the aspect of a landscape sheet, so the sheet fills it. Every step fits the panel without scrolling at 1280 × 690 CSS px.

The board's view fits the sheet by default (rulers and a thin mat margin around it); the Machine toggle zooms out to the whole travel range and is greyed out while the range is unknown; it stays clickable and opens a popover with what to do, because a tooltip does not exist on a tablet. All board labels (rulers, title block, machine label, pen cross) are sized in screen pixels and converted to millimetres at render time, so they stay legible at every zoom.

Under 900 px the layout stacks: the app bar stays on top while scrolling, board first at 60 vw height, then the step panel, then the log. This is for a tablet held upright. There, and on every touch screen however it is held, everything that is tapped is at least 44 px high and wide; in the layer table the whole cell ticks its box. Phones are left out: nothing is laid out or tested for them.

## Elevation & Depth

M3 level 1 on cards and on hovered filled buttons, level 3 on the dialog. The side sheet and bars are flat, separated by outline-variant hairlines and container tones. The board has no elevation; it is the table.

## Shapes

M3 shape scale: buttons and chips full, text fields extra-small (4 px), status chip and hints small (8 px), cards and the notice medium (12 px), dialog extra-large (28 px). Segmented controls are full on their outer ends only. The board keeps right angles: the sheet, the machine frame, the title block.

## Components

App bar: name, status chip whose container follows the state (ink outline when ready, ink fill when moving or plotting, amber when paused, error container on error), position in Roboto Mono, the unit as a borderless select behind it, pen state coloured.

Primary tabs: four, numbered, active one in primary with a 3 px indicator; a tick after the number when the step's physical result is verified.

Text fields: outlined, 56 px, label floating in the outline, unit as a suffix; selects share the same outline. Buttons: filled (ink) for the one main action of a step, white with a light outline for everything else, text for dialog actions, error for Stop while the machine runs; it exists once, in the app bar. Errors open a window over the board with a red left edge, at most the last three, which stays until it is closed; the log keeps them too. The same window says that Plotter Studio itself does not answer, after five seconds or at the next click, and closes by itself when it is back. What a step has to say about the drawing or the plot (paths beyond the sheet, text left out, a file without a size, a plot that was cut off) stands in it as a notice with an amber left edge, for as long as it is true. A step named in a message is a link to it: underlined, in the text's own colour, since blue means pen up. A command refused because the plotter is busy lights up the status chip, amber with a 4 px amber ring for 0.3 s and fading in another 0.3 s; no window, since it happens with quick key presses. A command that needs the connection shows "Not connected" in a small window under the step "1 Connect", which stays free to click. What cannot be undone asks first (delete a profile or a plotter, Reset). Beside a list the user can add to stand its icon buttons, outlined: + for the models, the bin for models and profiles; the bin is disabled for what comes with Plotter Studio, its tooltip says why. Icon buttons for jogging and stepping. Icons are line drawings from one set in the page (`ICONS`, 24 grid, drawn at 18 px with 1.5 px strokes, in the text colour), never characters or emoji.

Segmented buttons: placement with the M3 check mark; the jog step without it, short numbers in one flat row with the unit once behind. Steppers (− value +) for the pen heights, one control per value, in mm or, for an AxiDraw, in percent. A setting that is rarely changed gets a list, one that changes often stays one click. Checkboxes and radios use the platform control tinted with primary.

Dialog: pause (before a layer, or "Plot paused"), headline, body, the profile list over the full width, one row with the two height steppers and Up and Down, then text Stop and filled Continue. Labels of fields in a dialog stand on its white. While plotting, an outlined Pause button takes the place of the path picker in the Run group; it reads "Pausing after this path" and is disabled until the pen is up. Controls that change the drawing are disabled while a plot runs or waits (tooltip "Locked while plotting"). The busy dialog is narrower and has no actions; its spinner is "spinner-multiple-2" from magecdn.com/tools/svg-loaders (MIT), five rings in primary, 64 px.

Linear progress: 4 px track in surface-container-highest, primary indicator, with a monospace readout below.

Board: unchanged from the drafting design: mat, machine frame, sheet, rulers in the current unit, strokes at the measured line width, pen cross, origin, title block (as strokes, since it is plotted).

A file held over the page: a dashed white line 10 px inside the edge of the board. It can be dropped anywhere on the page.

Outside the page: the title of the browser tab starts with the share plotted or with Paused, Done, Error or No server; Done and Error stay until the next click or key. Three signals of sine tones of 0.2 s at a fifth of the volume, one for each event that waits for the user: pause (two equal), end (three rising), error (three falling). Nothing sounds for what the user has just done.

## Do's and Don'ts

Follow M3 for anything a person touches; keep the board as a drawing. One filled button per step. Error colour only for Stop, pen-down and errors. No custom shapes inside the chrome, no drop shadows on the board. Labels name what happens ("Set origin here", "Trace paper frame, pen up"). Units live in the field suffix or the label, never in the value. Motion is limited to state-layer opacity, the progress indicator, the busy spinner, and strokes appearing on the sheet.

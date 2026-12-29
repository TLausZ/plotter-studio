"""
idraw_server.py

Local web UI for idraw_core: a small HTTP server (standard library only) that holds
one Plotter session and serves idraw_web.html. Any browser on this machine, or on
the LAN with --lan (e.g. an iPad), can operate the plotter.

    python3 idraw_server.py [drawing.svg] [--sim] [--port 8765] [--lan] [--no-browser]

The start files for Mac, Linux and Windows (Plotter Studio.command, .sh, .bat) only find Python and call this. Without
options, a second start opens the page of the Plotter Studio that is running.

HTTP interface (all JSON, used by idraw_web.html; usable by other clients too):
    GET  /               the page
    GET  /fonts/<name>   its fonts
    GET  /api/snapshot   full state: plotter state, settings, layers, strokes, log
    GET  /api/ports      the serial ports now, and the one to start with
    GET  /api/events     server-sent events; kinds: snapshot, state, log, progress,
                         pause, done, error (see Plotter docstring in idraw_core).
                         A snapshot here leaves out strokes this connection has already got: keep
                         is how many of the first strokes stay as they are, strokes are those after them
    POST /api/cmd        {"cmd": name, ...args}; reply {"ok": true} or {"error": text}. connect adds the
                         "kind" (dialect in idraw_core) of the board if the chosen model is of another one
    Requests from other websites are refused (403), see Handler._refused.

Commands: connect(port), disconnect, home, jog(dx,dy in mm), goto(x,y), raw(line), pen_up,
pen_down, pen_toggle, nudge_z(delta; in mm, on an AxiDraw in percent, like the heights of a profile), set_origin,
release_motors, lock_motors, motors_off, frame(kind=paper|drawing), test(name), test_stroke, cycle, plot, stop,
pause (after the current path), resume, set_profile(fields), load_profile(name), save_profile(name),
delete_profile(name; not Default), set_paper(w,h,
name,orient), set_pos_mode(mode), set_placement(mode: 1:1|center|fit), set_layer(index,enabled,pause),
set_model(name), save_plotter(name, w, h: travel in mm, kind: drawcore|grbl|ebb; one of the user's own, chosen at once),
delete_plotter(name), set_unit(unit), set_title_block(corner: tl|tr|br|bl|off|next; next = the corner button), load_test(name from tests/, "" = the document), reset,
open_svg(name, data: the file in base64; replaces the document, a file that cannot be read changes nothing).
    plot takes an optional "start" (stroke index) to resume or replot from that path, and an
    optional "end" (stroke index to stop before; start + 1 plots only that path, without layer pauses).
    home gives the rest of a plot the origin of its first part, with origin="home" the home corner is the origin in any case;
    after a new connection start and end need one of them or set_origin first.
    set_joining(on): paths of a layer that follow each other with a gap up to the pen width become one.
    set_sorting(on): paths within each layer in the order with less pen-up travel, or as in the document.
    Commands that change the drawing are refused while a plot runs or is paused (PLOT_LOCKED), and all that move the machine;
    while it is paused pen_up, pen_down, pen_toggle and nudge_z work, to set the heights of the next pen.
    set_hiding(on): hidden-line removal, lines behind filled shapes are dropped on load.
    Free placement (switches the placement to "custom"): set_transform(x, y: top-left of the drawing
    in mm; scale: factor, kept about the drawing's centre; rot: angle in degrees, rounded to 15),
    move_by(dx, dy), rotate(step: a multiple of 15, about the centre), align(h: left|center|right, v: top|middle|bottom, margin mm from the edges).

Session keeps what the UI needs beyond the Plotter: the loaded SVG (page, layers),
paper, placement, unit, profiles. Everything moving the machine goes through
Session.run(), i.e. the plotter's worker thread. Settings persist in
idraw_interactive_settings.json (see idraw_core). Beside it, with .svg and .plot
behind the same name, are the drawing and how far its plot is, for the next start
(see keep() and restore()).
"""

import base64
import collections
import contextlib
import errno
import hashlib
import http.client
import io
import json
import math
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import idraw_core as core

HERE = os.path.dirname(os.path.abspath(__file__))
TB_CYCLE = ("br", "bl", "tl", "tr")   # title block corners in the order of the corner button
HTML_FILE = os.path.join(HERE, "idraw_web.html")
FONTS = os.path.join(HERE, "fonts")
# commands that change the paths or their order: refused while a plot runs or waits, because board,
# progress and resume count the paths as they were at the start. LOCKED in idraw_web.html matches.
PLOT_LOCKED = {"set_paper", "set_placement", "set_transform", "move_by", "rotate", "align", "set_layer", "set_hiding",
               "set_sorting", "set_joining", "load_test", "open_svg", "set_title_block", "set_model", "save_plotter", "delete_plotter",
               "reset", "delete_profile"}

# the numbers of a pen profile, with the names used in messages. Heights can be negative on a GRBL plotter
PROFILE_FIELDS = {"pen_up": "Height up", "pen_down": "Height down", "feed_draw": "Drawing speed",
                  "feed_travel": "Travel speed", "line_width": "Pen width"}


def number(v):
    """A number as it is typed, 0,5 as well as 0.5; ValueError if it is none."""
    v = float(str(v).replace(",", "."))
    if not math.isfinite(v):
        raise ValueError("not a number: %s" % v)
    return v


def digest(content):
    return hashlib.sha256(content).hexdigest()


class Session:
    def __init__(self, svg_path=None, sim=False):
        self.plotter = core.Plotter()
        self.settings = core.load_settings()
        self.own = self.settings.setdefault("plotters", {})
        self.plotter.models.update((name, tuple(m)) for name, m in self.own.items())
        if self.settings.get("model") in self.plotter.models:
            self.plotter.model = self.settings["model"]
        self.use_profiles()
        self.sim = sim
        self.unit = self.settings.get("unit", "mm")
        self.paper = tuple(self.settings.get("paper", core.PAPER_FORMATS["A4"]))
        self.paper_name = self.settings.get("paper_name", "A4")
        self.orient = self.settings.get("orient", "landscape")
        self.pos_mode = self.settings.get("pos_mode", "jog")
        self.tb_corner = self.settings.get("tb_corner", "off")  # title block: tl, tr, br, bl or off
        self.tb_last = self.settings.get("tb_last", "br")       # where turning it on puts it: the box, or the corner button from off
        self.hiding = bool(self.settings.get("hiding", False))  # hidden-line removal on load
        self.sorting = bool(self.settings.get("sorting", False))  # paths sorted for less travel
        self.joining = bool(self.settings.get("joining", False))  # paths with a gap up to the pen width drawn as one
        self.join_gap = self.join_scale = None                    # pen width and scale the paths were joined with
        self.join_gain = [0, 0]                                   # paths of the enabled layers without and with joining
        self.drawn = None                                         # the drawing part of the last snapshot, see drawing()
        self.tb_boxes = []                                    # [label, x, y, w, h] of its rows, for the clicks on the board
        self.tb_layer = core.Layer("Title block", [])          # virtual last layer, shown and plotted unless tb_corner is off
        self.placement = "1:1"     # a preset (core.PLACEMENTS) or "custom", which uses self.tf
        self.tf = core.preset("1:1", (297.0, 210.0), core.PAPER_FORMATS["A4"])
        self.page = (297.0, 210.0)
        self.layers = []
        self.svg_name = "(no SVG)"
        self.svg_error = None
        self.notes = {}                     # left_out and unsized, see core.load_svg
        self.connecting = threading.Lock()
        self.clients = []
        self.log = collections.deque(maxlen=300)
        self.settings_error = None
        if self.settings.pop("damaged", None):
            self.settings_error = ("The settings file could not be read. Pen profiles and settings are back to the defaults, check the "
                                   "pen heights before you plot. The file is kept as %s.damaged." % os.path.basename(core.SETTINGS_FILE))
            self.log.append("! " + self.settings_error)
        self.progress = None
        self.pause_layer = None
        self.awake = None                   # the process that keeps the Mac awake, see stay_awake()
        self.doc = None                     # the document, from the command line or open_svg: (name, content)
        self.test_file = ""                 # name of the test drawing from tests/ shown instead, or ""
        self.origin = self.size = None      # of the plot that runs or was stopped, see note_origin() and measure()
        self.link = None                    # the connection it was drawn with, see cut
        self.keeping, self.kept, self.kept_at, self.kept_doc, self.doc_id = threading.Lock(), None, 0, None, None       # see keep()
        self.restore(svg_path)
        threading.Thread(target=self._pump, daemon=True).start()

    def use_profiles(self):
        """The pen profiles for this kind of plotter: an AxiDraw has its own, its heights are percent and not mm."""
        ebb = self.plotter.dialect == "ebb"
        self.of_kind, default = "_ebb" if ebb else "", core.EBB_PROFILE if ebb else core.DEFAULT_PROFILE
        self.profiles = self.settings.setdefault("profiles" + self.of_kind, {})
        self.profiles.setdefault("Default", dict(default))
        self.profile_name = self.settings.get("last_profile" + self.of_kind, "Default")
        self.plotter.profile = dict(self.profiles.get(self.profile_name, default))

    def choose_model(self, name, new=None):
        """new: width, height and dialect of a plotter of the user's own, saved under this name."""
        p = self.plotter
        old, model = p.models[p.model], new or p.models[name]
        if p.connected and p.transport.name != "Simulation" and model[2] != old[2]:
            return {"error": "The board that is connected belongs to %s. Disconnect first to choose %s." % (core.KINDS[old[2]], name)}
        self.save()                                     # keeps the profile chosen for this kind of plotter
        if new:
            self.own[name] = p.models[name] = new
        if (name, model) != (p.model, old) and old[2] == "drawcore":    # Home has gone by the travel of the other model
            p.homed = p.origin_set = p.bounds_known = False
        p.model = name
        if model[2] != old[2]:
            self.use_profiles()
        self.save()
        p.emit("state", None)
        return {"ok": True}

    # --- events: plotter queue -> every connected browser
    def _pump(self):
        while True:
            kind, data = self.plotter.events.get()
            if kind == "state":
                data = self.state_dict()
                self.stay_awake()
            elif kind == "log":
                self.log.append(data)
            elif kind == "error":
                self.log.append("! " + data)      # the page writes its own line; this one is for the next snapshot
            elif kind == "progress":
                self.progress = data
            elif kind == "pause":
                self.pause_layer = data
            elif kind == "done":
                self.pause_layer = None
            elif kind == "timing":
                self.calibrate(data)
            elif kind == "end":                 # the program ends, see main(); what came before is written
                return data.set()
            self.broadcast(kind, data)
            if kind in ("pause", "done", "error") or kind == "progress" and time.monotonic() - self.kept_at > 1:
                self.keep()

    def stay_awake(self):
        """A Mac does not go to sleep out of idleness while a plot runs or waits for the next pen; a closed lid or an empty
        battery still end it. caffeinate goes when this program does, however that ends."""
        if sys.platform != "darwin" or self.plotting == bool(self.awake):
            return
        if self.awake:
            self.awake.terminate()
            self.awake.wait()
            self.awake = None
        else:
            try:
                self.awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
            except OSError:
                pass            # the plot goes on without

    def calibrate(self, t):
        """Keep the ratio of measured to estimated plot time per model (time factor); the Plot step
        multiplies its estimate by it. Only real plots of a minute or more; the simulator sleeps exactly
        the estimate."""
        if t["sim"] or t["estimate"] < 60:
            return
        model = self.plotter.model
        f = self.settings.setdefault("time_factor", {})[model] = round(t["seconds"] / t["estimate"], 3)
        core.save_settings(self.settings)
        self.plotter.log("Plot took %.0f min, estimated %.0f min: time factor for %s is now %.2f."
                         % (t["seconds"] / 60, t["estimate"] / 60, model, f))
        self.broadcast("snapshot", self.snapshot())

    def broadcast(self, kind, data):
        for q in list(self.clients):
            q.put((kind, data))

    def say(self, text):
        self.log.append(text)
        self.broadcast("log", text)

    # --- state
    def load_svg(self, path, content=None):
        """content: what is in the file, if it is known already."""
        self.notes = {}
        try:
            w, h, layers = core.load_svg(path if content is None else io.BytesIO(content), hiding=self.hiding, progress=self.hiding_progress(), notes=self.notes)
            core.sort_layers(layers, self.sorting)
            self.page, self.layers = (w, h), layers
            self.svg_name = os.path.basename(path)
            self.svg_error = None
        except Exception as err:
            self.layers = []
            self.svg_name = os.path.basename(path)
            self.svg_error = str(err)

    # --- for the next start: the drawing in one file, how it lies and how far its plot is in another, beside the settings
    KEPT = ("paper", "paper_name", "orient", "placement", "tf", "hiding", "sorting", "joining", "join_gap", "join_scale",
            "test_file", "progress", "origin", "size")

    def keep(self):
        """Written when something has changed: after every command and once a second during a plot. If the power fails, the paths
        of the last moment may be drawn twice, or be missing: a path counts when the board has taken it, a few moves before
        it is drawn."""
        p = self.plotter
        with self.keeping:
            if self.svg_error or not (self.doc or self.test_file):
                return
            try:
                if self.doc is not self.kept_doc:
                    core.write_whole(core.SETTINGS_FILE + ".svg", self.doc[1])
                    self.kept_doc, self.doc_id = self.doc, [self.doc[0], digest(self.doc[1])]
                state = json.dumps(dict({k: getattr(self, k) for k in self.KEPT}, layers=[[l.enabled, l.pause] for l in self.layers + [self.tb_layer]],
                                        kind=p.dialect, profile_name=self.profile_name, profile=p.profile, doc=self.doc_id))
                if state != self.kept:
                    core.write_whole(core.SETTINGS_FILE + ".plot", state.encode())
                    self.kept = state
            except OSError as err:
                if self.kept is not False:
                    self.kept = False
                    self.say("! The drawing and its progress cannot be kept for the next start: %s" % err)
            self.kept_at = time.monotonic()

    def restore(self, svg_path):
        """The drawing as it was when the program ended, and how far its plot is. A file from the command line goes first, unless
        it is the same drawing."""
        if svg_path:
            try:
                with open(svg_path, "rb") as f:
                    self.doc = os.path.basename(svg_path), f.read()
            except OSError:
                return self.load_svg(svg_path)                  # tells what is wrong
        fresh, profile = dict(vars(self)), self.plotter.profile
        try:
            if self.take_up(svg_path):
                self.snapshot()                                 # what is wrong with the files shows here, not in the browser
                self.keep()
                return self.kept and self.forget(".plot.open")
        except Exception:                                       # damaged, or from another version
            traceback.print_exc()
            vars(self).update(fresh)
            self.plotter.profile = profile
            self.forget(".plot", ".plot.open")                  # said once, not at every start
            self.log.append("! The last drawing could not be opened again.")
        self.reload()

    def forget(self, *files):
        for name in files:
            with contextlib.suppress(OSError):
                os.remove(core.SETTINGS_FILE + name)

    def take_up(self, svg_path):
        """Reads what keep() wrote. False if there is nothing, or something else than what is asked for."""
        p, file, opened = self.plotter, core.SETTINGS_FILE + ".plot", core.SETTINGS_FILE + ".plot.open"
        second = not os.path.exists(file)       # the last start was ended before the drawing was there
        try:
            with open(opened if second else file) as f:
                state = json.load(f)
            if state["doc"] and not svg_path:
                with open(core.SETTINGS_FILE + ".svg", "rb") as f:
                    self.doc = state["doc"][0], f.read()
        except OSError:
            return False
        if (state["doc"] and state["doc"][1]) != (self.doc and digest(self.doc[1])) or svg_path and state["test_file"]:
            if not svg_path:
                self.doc = None
            return False
        if second:                  # a drawing that brings the program down does so twice and not at every start
            os.remove(opened)
        else:
            os.replace(file, opened)
        vars(self).update({k: state[k] for k in self.KEPT}, paper=tuple(state["paper"]))
        if state["kind"] == p.dialect and state["profile_name"] in self.profiles:
            [number(state["profile"][k]) for k in PROFILE_FIELDS]       # an error if something is wrong with it
            self.profile_name, p.profile = state["profile_name"], state["profile"]
        self.reload()
        while self.svg_error:                                   # the test drawing is gone, or the file is not read any more
            self.log.append("! %s could not be opened again: %s" % (self.svg_name, self.svg_error))
            self.doc, self.test_file, self.progress = self.doc if self.test_file else None, "", None
            self.reload()
        for lyr, (lyr.enabled, lyr.pause) in zip(self.layers + [self.tb_layer], state["layers"]):
            pass
        if self.progress and self.size != self.measure(p.strokes_from_layers(self.placed())[0]):
            self.progress = None
            self.log.append("%s is not drawn the way it was before, so it is not known any more how far its plot was." % self.svg_name)
        if self.unfinished:
            self.log.append("%s is plotted up to path %d of %d. Step 1 says how to go on." % (
                self.svg_name, self.progress["i"], self.progress["n"]))
        return True

    @property
    def unfinished(self):
        return bool(self.progress and 0 < self.progress["i"] < self.progress["n"])

    @property
    def cut(self):
        """The plot has a rest, but the connection it was drawn with is gone: Home has to bring back its origin first.
        "paper" or "sim", where the first part was drawn, or None."""
        if self.unfinished and not (self.plotter.connected and self.plotter.transport is self.link):
            return "sim" if self.origin and self.origin["sim"] else "paper"

    @property
    def trying(self):
        """The simulator is connected while a plot on paper waits for its rest: nothing there may change how far that is."""
        t = self.plotter.transport
        return bool(self.unfinished and self.origin and not self.origin["sim"] and t and t.name == "Simulation")

    def measure(self, strokes):
        """Number and length of the strokes of the drawing, to see later whether these are still the ones that the progress counts."""
        lengths = [core.path_length(s[0]) for s in strokes if s[3] < len(self.layers)]
        return [len(lengths), round(sum(lengths), 2)]

    def note_origin(self):
        """Where the plot has the home corner on its sheet, None if that is not known, as after aligning by hand."""
        p = self.plotter
        if self.trying:
            return
        self.origin = {"corner": p.machine_origin if p.bounds_known else None, "model": p.model, "sim": p.transport.name == "Simulation"}

    def corner(self):
        """Where Home puts the home corner on the sheet: at the origin, and for the rest of a plot where its first part had it.
        None if that is not known."""
        o = self.origin
        if not self.unfinished:
            return 0.0, 0.0
        return tuple(o["corner"]) if o and o["corner"] and o["model"] == self.plotter.model else None

    def home(self, origin=False):
        """origin: the home corner is the origin now, whatever it was for a plot that waits for its rest."""
        p, corner = self.plotter, self.corner()
        p.home((0.0, 0.0) if origin else corner or (0.0, 0.0))
        if origin:
            self.note_origin()
        elif corner is None:
            p.origin_set = False
            p.emit("state", None)
            p.log("Where the origin was for the first part of this plot is not known: set it again before Resume.")
        elif any(corner):
            p.log("The origin is where it was for the first part of this plot, X %.1f Y %.1f mm from the home corner." % (-corner[0], -corner[1]))

    def hiding_progress(self):
        """Tells the pages how far the hidden lines are, five times a second at most; a short run says nothing."""
        last = time.monotonic()

        def tell(part):
            nonlocal last, told
            now = time.monotonic()
            if now - last > 0.2 or part == 1 and told:
                last, told = now, True
                self.broadcast("hiding", round(part, 3))
        told = False
        return tell

    def reload(self):
        """Load the current drawing again: the test drawing, the document, or nothing."""
        if self.test_file:
            self.load_svg(os.path.join(self.TESTS_DIR, self.test_file))
        elif self.doc:
            self.load_svg(*self.doc)
        else:
            self.layers, self.svg_name, self.svg_error, self.notes = [], "(no SVG)", None, {}

    def open_svg(self, name, data):
        """A file picked in the browser becomes the document. If it cannot be read, the drawing stays."""
        # the name comes from the browser and is shown in the page: no path, no markup
        name = unicodedata.normalize("NFC", str(name)).replace("\\", "/").rsplit("/", 1)[-1]
        name = re.sub(r"[^\w .()+-]", "_", name)[-80:]
        if not name.lower().endswith(".svg"):
            return {"error": "Not an SVG file: %s" % name}
        try:
            raw = base64.b64decode(data, validate=True)
        except (TypeError, ValueError):
            return {"error": "Bad file data."}
        before = self.page, self.layers, self.svg_name, self.svg_error, self.notes
        self.load_svg(name, raw)
        if self.svg_error:
            err = self.svg_error
            self.page, self.layers, self.svg_name, self.svg_error, self.notes = before
            return {"error": "Cannot read %s: %s" % (name, err)}
        self.doc, self.test_file, self.progress = (name, raw), "", None
        return {"ok": True}

    TESTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")

    def test_files(self):
        try:
            return sorted(f for f in os.listdir(self.TESTS_DIR) if f.lower().endswith(".svg"))
        except OSError:
            return []

    def cur_tf(self):
        """Current transform: a preset follows paper and page changes, custom stays where it was put."""
        if self.placement in core.PLACEMENTS:
            return core.preset(self.placement, self.page, self.paper, self.tf["rot"])
        return self.tf

    def content(self, tf=None):
        """Box of the placed drawing (title block not included), or None."""
        return core.bbox(core.place(self.layers, self.page, tf or self.cur_tf()))

    def set_tf(self, tf, keep_center=None):
        """Store a custom transform; with keep_center, shift it so the drawing's centre stays there."""
        if keep_center:
            box = self.content(tf)
            if box:
                tf = dict(tf, x=tf["x"] + keep_center[0] - (box[0] + box[2]) / 2,
                          y=tf["y"] + keep_center[1] - (box[1] + box[3]) / 2)
        self.tf, self.placement = tf, "custom"

    @property
    def plotting(self):
        return self.plotter.status in ("plotting", "paused")

    def placed(self):
        """Placed SVG layers plus the title block as a virtual last layer (when shown)."""
        layers = core.place(self.layers, self.page, self.cur_tf())
        self.join(layers)
        if self.tb_corner == "off":
            return layers
        if not self.plotting:   # unit and pen profile may change during a plot; the block shows what is being drawn
            self.tb_layer.paths, self.tb_boxes = core.title_block(self.paper, self.tb_corner, self.tb_rows())
        return layers + [self.tb_layer]

    def set_join_gap(self):
        """The gap join() closes, in mm on the paper. A plot and its resume count the paths, so the
        pen width of the plot stays in use until it is finished, also when another pen is loaded."""
        scale = self.cur_tf()["scale"]
        if not self.plotting:
            if self.joining and scale != self.join_scale:
                self.progress = None        # other gaps, other path numbers
            self.join_scale = scale
            if self.join_gap is None or not self.unfinished:
                self.join_gap = self.plotter.profile["line_width"]

    def join(self, layers):
        """Join the placed paths."""
        self.set_join_gap()
        self.join_gain = [0, 0]
        for lyr in layers:
            joined = core.join_paths(lyr.paths, self.join_gap)
            if lyr.enabled:
                self.join_gain[0] += len(lyr.paths)
                self.join_gain[1] += len(joined)
            if self.joining:
                lyr.paths = joined

    def tb_rows(self):
        """Label/value rows of the title block, ASCII only (single-stroke font)."""
        k, d = {"mm": 1, "cm": 10, "in": 25.4}[self.unit], {"mm": 1, "cm": 2, "in": 2}[self.unit]
        f = lambda mm: "%.*f" % (d, mm / k)
        pr = self.plotter.profile
        tf = self.cur_tf()
        sc = tf["scale"]
        scale = "1:1" if abs(sc - 1) < 1e-9 else "1:%.2f (%.2fx)" % (1 / sc, sc)
        if tf["rot"]:
            scale += " rot %d deg" % tf["rot"]
        return [("SHEET", "%s %s x %s %s" % (self.paper_name, f(self.paper[0]), f(self.paper[1]), self.unit)),
                ("SCALE", scale), ("PEN", "%s - %s mm" % (self.profile_name, pr["line_width"])),
                ("FEED", "%s / %s mm/min" % (pr["feed_draw"], pr["feed_travel"])), ("FILE", self.svg_name)]

    def state_dict(self):
        p = self.plotter
        return {"status": p.status, "x": p.x, "y": p.y, "z_up": p.z_up, "homed": p.homed,
                "origin_set": p.origin_set, "bounds_known": p.bounds_known,
                "machine_origin": p.machine_origin, "motors_free": p.motors_free,
                "model": p.model, "profile": p.profile, "busy": p.busy, "pausing": p.pausing, "testing": p.testing,
                "connected": p.connected, "cut": self.cut,
                "home_sets": {None: "nothing", (0.0, 0.0): "corner"}.get(self.corner(), "plot"),     # as the origin, see home()
                "transport": p.transport.name if p.transport else None}

    def outside(self, pts, rect):
        x0, y0, x1, y1 = rect[0] - 0.01, rect[1] - 0.01, rect[2] + 0.01, rect[3] + 0.01
        for x, y in pts:
            if x < x0 or x > x1 or y < y0 or y > y1:
                return True
        return False

    def strokes(self, layers, first, rects):
        """The strokes of the layers as the page gets them, and how many of them leave each rect."""
        strokes = self.plotter.strokes_from_layers(layers, first)[0]
        off = [[self.outside(s[0], r) for s in strokes] for r in rects]
        return [{"pts": s[0], "layer": s[3], "out": any(o)} for s, *o in zip(strokes, *off)], [sum(o) for o in off]

    def shape(self):
        """Everything the strokes of the drawing depend on, but the sheet and the machine travel."""
        return self.page, self.cur_tf(), self.joining and self.join_gap, [(l, l.paths, l.enabled) for l in self.layers]

    def drawing(self, layers, rects, shape):
        """strokes() of the placed drawing, its box and its travel. Kept until something they depend on changes:
        a click on the unit or the pause box then costs next to nothing, see also Handler._snapshot.
        shape: from before the layers were placed. Requests run in threads: what another one changed
        in between must not be kept as if it belonged to the new state."""
        key, drawn = (rects, shape), self.drawn
        if not drawn or drawn[0] != key:
            drawn = (key, *self.strokes(layers, 0, rects), core.bbox(layers), core.sort_gain(self.layers))
            if shape == self.shape():
                self.drawn = drawn
        return drawn[1:]

    def ports(self):
        """The ports to choose from and the one to start with: the last one used if it is there, else a known board. Never
        any other device, every Mac has some of its own."""
        found = core.SerialTransport.list_ports()
        names, last = [name for name, _ in found], self.settings.get("last_port")
        port = last if last in names else next((name for name, known in found if known), "Simulation")
        return {"ports": ["Simulation"] + names, "port": "Simulation" if self.sim else port}

    def snapshot(self):
        p = self.plotter
        self.set_join_gap()
        shape, placed = self.shape(), self.placed()
        rects = [(0, 0, self.paper[0], self.paper[1])]      # the sheet, and the machine travel when known
        if p.bounds_known:
            mw, mh, _ = p.models[p.model]
            rects.append((p.machine_origin[0], p.machine_origin[1], p.machine_origin[0] + mw, p.machine_origin[1] + mh))
        n = len(self.layers)
        strokes, off, box, travel = self.drawing(placed[:n], rects, shape)
        block, block_off = self.strokes(placed[n:], n, rects)
        off = [a + b for a, b in zip(off, block_off)] + [0]
        return {
            "outside": off[0], "beyond": off[1],    # strokes leaving the sheet / the machine travel
            "state": self.state_dict(),
            "profiles": self.profiles, "profile_name": self.profile_name, "kind": p.dialect,
            "unit": self.unit, "paper": self.paper, "paper_name": self.paper_name,
            "orient": self.orient, "pos_mode": self.pos_mode, "placement": self.placement,
            "tf": self.cur_tf(), "content": box,
            "tb_index": len(self.layers) if self.tb_corner != "off" else None,   # stroke layer index of the title block
            "page": self.page, "svg_name": self.svg_name, "svg_error": self.svg_error, "settings_error": self.settings_error,
            "left_out": self.notes.get("left_out", {}), "unsized": self.notes.get("unsized", False),
            "layers": [{"name": l.name, "enabled": l.enabled, "pause": l.pause, "n": len(l.paths)} for l in placed[:len(self.layers)]]
                      + [{"name": self.tb_layer.name, "enabled": self.tb_corner != "off", "pause": self.tb_layer.pause,
                          "n": len(self.tb_layer.paths) if self.tb_corner != "off" else None}],   # Plot box = title block on/off
            "tb_boxes": self.tb_boxes if self.tb_corner != "off" else [],
            "tb_corner": self.tb_corner, "hiding": self.hiding, "sorting": self.sorting,
            "joining": self.joining, "join_gain": self.join_gain, "join_gap": self.join_gap,
            "sort_gain": [d * self.cur_tf()["scale"] for d in travel],   # travel as in the file, sorted
            "pen_s": p.pen_seconds, "time_factor": self.settings.get("time_factor", {}).get(p.model),   # plot time estimate
            "test_files": self.test_files(), "test_file": self.test_file,
            "doc_name": self.doc[0] if self.doc else "",
            "strokes": strokes + block, "keep": 0,      # the page keeps its first n strokes, see Handler._snapshot
            **self.ports(),
            "models": [[m, m if m in self.own else core.model_label(m)] for m in p.models], "model_sizes": p.models,
            "own": list(self.own), "tested": sorted(core.TESTED),
            "formats": core.PAPER_FORMATS,
            "tests": list(core.TESTS), "log": list(self.log),
            "progress": self.progress, "pause_layer": self.pause_layer, "sim": self.sim,
        }

    def save(self):
        self.settings.update(unit=self.unit, paper=self.paper, paper_name=self.paper_name,
                             orient=self.orient, pos_mode=self.pos_mode, model=self.plotter.model,
                             tb_corner=self.tb_corner, tb_last=self.tb_last, hiding=self.hiding, sorting=self.sorting,
                             joining=self.joining)
        self.settings["last_profile" + self.of_kind] = self.profile_name
        core.save_settings(self.settings)

    # --- commands
    def run(self, fn, *args):
        p = self.plotter
        if not p.connected:
            return {"error": "Not connected."}
        if p.status == "paused" and fn in (p.pen_up, p.pen_down, p.pen_toggle, p.nudge_z):      # the next pen is set
            p.aside(fn, *args)
            return {"ok": True}
        if p.busy:
            return {"error": "Busy: wait for the current operation or press Stop."}
        p.start(fn, *args)
        return {"ok": True}

    def pen_follows(self, old):
        """After a change of the profile: a pen that stands at a height which is another one now goes there at once. While
        a plot runs it is refused, the plot takes the new heights with the next move of the pen."""
        p = self.plotter
        key = "pen_up" if p.z_up else "pen_down"
        if p.z_up is not None and p.profile[key] != old[key]:
            self.run(getattr(p, key))
        p.emit("state", None)

    def command(self, a):
        cmd = a.get("cmd")
        p = self.plotter
        f = lambda k, d=0.0: number(a.get(k, d))

        if cmd in PLOT_LOCKED and self.plotting:
            return {"error": "Not while plotting: wait for the end or press Stop."}
        if cmd == "connect":
            port = a.get("port", "Simulation")
            with self.connecting:               # a second click or another page waits here, and finds the plotter connected
                if p.connected:
                    return {"ok": True} if p.transport.name == port else {"error": "%s is connected already, disconnect it first." % p.transport.name}
                try:
                    p.connect(core.SimTransport() if port == "Simulation" else core.SerialTransport(port))
                except core.OtherBoard as err:
                    return {"error": str(err), "kind": err.dialect}
                except Exception as err:
                    return {"error": str(err)}
            if port != "Simulation" and self.origin and self.origin["sim"]:
                self.progress = None                # of a plot in the simulator, nothing of it is on the paper
            self.settings["last_port"] = port
            self.save()
            return {"ok": True}
        if cmd == "disconnect":
            p.disconnect()
            return {"ok": True}
        if cmd == "stop":
            p.stop()
            return {"ok": True}
        if cmd == "pause":
            if p.status != "plotting":
                return {"error": "Nothing to pause."}
            p.pause()
            return {"ok": True}
        if cmd == "resume":
            self.pause_layer = None
            p.resume()
            return {"ok": True}

        if cmd == "home":
            return self.run(self.home, a.get("origin") == "home")
        simple = {"pen_up": p.pen_up, "pen_down": p.pen_down,
                  "pen_toggle": p.pen_toggle, "release_motors": p.release_motors, "lock_motors": p.lock_motors,
                  "motors_off": p.motors_off}
        if cmd in simple:
            return self.run(simple[cmd])
        if cmd in ("set_origin", "origin_by_hand"):
            def go():
                if cmd == "origin_by_hand":
                    p.lock_motors()
                p.set_origin()
                self.note_origin()
            return self.run(go)
        if cmd == "jog":
            return self.run(p.jog, f("dx"), f("dy"))
        if cmd == "goto":
            return self.run(p.goto, f("x"), f("y"))
        if cmd == "raw":
            return self.run(p.raw, str(a.get("line", ""))[:200])
        if cmd == "nudge_z":
            return self.run(p.nudge_z, f("delta"))
        if cmd == "frame":
            if a.get("kind") == "drawing":
                box = core.bbox([l for l in self.placed() if l.enabled])
                if box is None:
                    return {"error": "No paths selected."}
                return self.run(p.frame, *box)
            return self.run(p.frame, 0, 0, self.paper[0], self.paper[1])
        if cmd == "test":
            name = a.get("name")
            if name not in core.TESTS:
                return {"error": "Unknown test."}
            return self.run(p.run_test, name)
        if cmd == "test_stroke":
            def go():
                x, y = p.x, p.y
                p.plot_strokes([([(x, y), (x + 30, y)], None, None, 0)], finish_home=False, test=True)
                p.goto(x, y)
            return self.run(go)
        if cmd == "cycle":
            def go():
                p.pen_down()
                p.transport.send("SM,500,0,0" if p.dialect == "ebb" else "G4 P0.5", seconds=0.5)    # half a second down
                p.pen_up()
            return self.run(go)
        if cmd == "plot":
            if not any(lyr.paths for lyr in self.layers):       # the title block alone is no plot
                return {"error": "The drawing has no lines to plot." if self.svg_name != "(no SVG)" else
                        "No drawing is open. Open SVG at the top opens one, or drop the file on the page."}
            strokes, pauses = p.strokes_from_layers(self.placed())
            if not strokes:
                return {"error": "No paths selected."}
            start = int(a.get("start", 0))          # resume/replot from this stroke index
            end = a.get("end")
            if end is not None:
                end = int(end)
                if not 0 <= start < end <= len(strokes):
                    return {"error": "Paths %d to %d do not exist." % (start + 1, end)}
                pauses = {}     # ponytail: no layer pauses in a part plot, add when a range UI needs them
            if self.cut and not p.origin_set and (start or end):
                return {"error": "The plotter was connected again, the origin of this plot is not set. Home in step 1 first, or set it in step 2."}
            trying = self.trying
            if trying:
                p.log("Only tried in the simulator: the plot on the paper stays at path %d of %d." % (self.progress["i"], self.progress["n"]))
            if end == start + 1:
                p.log("Plotting only path %d of %d." % (start + 1, len(strokes)))
            elif start:
                p.log("Resuming from path %d of %d." % (start + 1, len(strokes)))
            # one path (a line the pen skipped): stay at its end, the next one is usually close by
            result = self.run(p.plot_strokes, strokes, pauses, end != start + 1, start, end, False, not trying)
            if "ok" in result and not trying:
                self.note_origin()
                if end is None:
                    self.link, self.size = p.transport, self.measure(strokes)
            return result

        # settings; these do not move the machine except a live pen height change
        if cmd == "set_profile":
            new = {}
            for k, label in PROFILE_FIELDS.items():
                if k in a:
                    height, percent = k.startswith("pen_"), p.dialect == "ebb"
                    try:
                        new[k] = number(a[k])
                        if not (0 <= new[k] <= 100 or not percent if height else new[k] > 0):
                            raise ValueError
                    except ValueError:      # all or nothing: the old values stay
                        return {"error": "%s has to be a number%s, not \"%s\"." % (
                            label, " above 0" if not height else " from 0 to 100" if percent else "", a[k])}
                    if k.startswith("feed_"):
                        new[k] = max(1, int(new[k]))
            old = dict(p.profile)
            new = {k: v for k, v in new.items() if v != old[k]}
            p.profile.update(new)
            self.pen_follows(old)
            if not self.plotting and (self.joining and "line_width" in new or
                                      self.tb_corner != "off" and new.keys() & {"line_width", "feed_draw", "feed_travel"}):
                self.broadcast("snapshot", self.snapshot())     # other paths are joined, other text in the title block
            return {"ok": True}
        if cmd == "load_profile":
            name = a.get("name")
            if name not in self.profiles:
                return {"error": "Unknown profile."}
            self.profile_name = name
            old, p.profile = p.profile, dict(self.profiles[name])
            self.pen_follows(old)
            return {"ok": True}
        if cmd == "delete_profile":
            name = a.get("name")
            if name == "Default" or name not in self.profiles:
                return {"error": "This profile cannot be deleted."}
            del self.profiles[name]
            if name == self.profile_name:
                self.profile_name = "Default"
                old, p.profile = p.profile, dict(self.profiles["Default"])
                self.pen_follows(old)
            self.save()
            self.say("Profile \"%s\" deleted." % name)
            return {"ok": True}
        if cmd == "save_profile":
            name = (a.get("name") or self.profile_name).strip()
            if not name:
                return {"error": "Profile needs a name."}
            self.profile_name = name
            self.profiles[name] = dict(p.profile)
            self.save()
            self.say("Profile \"%s\" saved." % name)
            return {"ok": True}
        if cmd == "set_paper":
            try:
                paper = f("w", self.paper[0]), f("h", self.paper[1])
            except ValueError:
                paper = 0, 0
            if min(paper) <= 0:
                return {"error": "Width and height have to be numbers above 0."}
            self.paper = paper
            self.paper_name = a.get("name", "Custom")
            self.orient = a.get("orient", self.orient)
            self.save()
            return {"ok": True}
        if cmd == "set_pos_mode":
            self.pos_mode = a.get("mode", "jog")
            self.save()
            return {"ok": True}
        if cmd == "set_placement":
            if a.get("mode") not in core.PLACEMENTS:
                return {"error": "Unknown placement."}
            self.tf = dict(self.cur_tf())
            self.placement = a["mode"]
            return {"ok": True}
        if cmd in ("set_transform", "move_by", "rotate", "align"):
            tf, box = dict(self.cur_tf()), self.content()
            if box is None:
                return {"error": "No drawing to place."}
            center = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            try:
                if cmd == "set_transform":
                    if "rot" in a:
                        rot = int(round(number(a["rot"]) / 15)) * 15 % 360
                        self.set_tf(dict(tf, rot=rot), keep_center=center)
                        tf, box = self.tf, self.content()
                    if "scale" in a:
                        sc = number(a["scale"])
                        if not 0.01 <= sc <= 100:
                            return {"error": "Scale out of range."}
                        self.set_tf(dict(tf, scale=sc), keep_center=center)
                        tf, box = self.tf, self.content()
                    if "x" in a or "y" in a:
                        tf = dict(tf, x=tf["x"] + f("x", box[0]) - box[0],
                                  y=tf["y"] + f("y", box[1]) - box[1])
                    self.set_tf(tf)
                elif cmd == "move_by":
                    self.set_tf(dict(tf, x=tf["x"] + f("dx"), y=tf["y"] + f("dy")))
                elif cmd == "rotate":
                    step = int(a.get("step", 90))
                    if step % 15:
                        return {"error": "Rotation in 15 degree steps only."}
                    self.set_tf(dict(tf, rot=(tf["rot"] + step) % 360), keep_center=center)
                else:
                    if a.get("h") not in (None, "left", "center", "right") or a.get("v") not in (None, "top", "middle", "bottom"):
                        return {"error": "Unknown alignment."}
                    self.set_tf(core.align(tf, box, self.paper, a.get("h"), a.get("v"), f("margin")))
            except (TypeError, ValueError):
                return {"error": "Bad number."}
            return {"ok": True}
        if cmd == "set_layer":
            i, layers = int(a.get("index", -1)), self.layers
            if i == len(layers):   # the title block row: its Plot box turns the title block on (last corner) and off
                if "enabled" in a:
                    self.tb_corner = self.tb_last if a["enabled"] else "off"
                    self.save()
                if "pause" in a:
                    self.tb_layer.pause = bool(a["pause"])
                return {"ok": True}
            if not 0 <= i < len(layers):
                return {"error": "Unknown layer."}
            if "enabled" in a:
                layers[i].enabled = bool(a["enabled"])
            if "pause" in a:
                layers[i].pause = bool(a["pause"])
            return {"ok": True}
        if cmd == "set_hiding":
            # the drawing is loaded again: clipping needs the fills, which the layers no longer have
            self.hiding = bool(a.get("on"))
            self.progress = None
            self.reload()
            self.save()
            return {"ok": True}
        if cmd == "set_sorting":
            if p.busy:      # the running plot counts in the old order
                return {"error": "Busy: wait for the current operation or press Stop."}
            self.sorting = bool(a.get("on"))
            self.progress = None
            core.sort_layers(self.layers, self.sorting)
            self.save()
            return {"ok": True}
        if cmd == "set_joining":
            if p.busy:      # the running plot counts the paths as they were
                return {"error": "Busy: wait for the current operation or press Stop."}
            self.joining = bool(a.get("on"))
            self.progress = None
            self.save()
            return {"ok": True}
        if cmd == "load_test":
            # a test drawing from tests/ replaces the document; "" brings the document back
            name = str(a.get("name", ""))
            if name and name not in self.test_files():
                return {"error": "Unknown test drawing."}
            self.test_file = name
            self.progress = None                 # the old plot's progress belongs to the old drawing
            self.reload()
            return {"ok": True}
        if cmd == "open_svg":
            if p.busy:
                return {"error": "Busy: wait for the current operation or press Stop."}
            return self.open_svg(a.get("name", ""), a.get("data"))
        if cmd == "set_title_block":
            corner = a.get("corner")
            if corner == "next":    # the corner button: br, bl, tl, tr, off; from off back to tb_last
                if self.tb_corner == "off":
                    corner = self.tb_last
                elif self.tb_corner == TB_CYCLE[-1]:
                    corner, self.tb_last = "off", TB_CYCLE[0]   # on again continues the cycle
                else:
                    corner = TB_CYCLE[TB_CYCLE.index(self.tb_corner) + 1]
            if corner not in TB_CYCLE + ("off",):
                return {"error": "Unknown corner."}
            self.tb_corner = corner
            if corner != "off":
                self.tb_last = corner
            self.save()
            return {"ok": True}
        if cmd == "set_model":
            if a.get("name") not in p.models:
                return {"error": "Unknown model."}
            return self.choose_model(a["name"])
        if cmd == "save_plotter":
            name = str(a.get("name") or "").strip()
            if not name or name in core.MODELS:
                return {"error": "The plotter needs a name of its own."}
            try:
                size = f("w"), f("h")
            except ValueError:
                size = 0, 0
            if min(size) <= 0:
                return {"error": "Width and height have to be numbers above 0."}
            if a.get("kind") not in core.KINDS:
                return {"error": "Unknown board."}
            return self.choose_model(name, size + (a["kind"],))
        if cmd == "delete_plotter":
            name = a.get("name")
            if name not in self.own:
                return {"error": "Only plotters of your own can be deleted."}
            if name == p.model:
                self.choose_model(next(m for m in core.MODELS if p.models[m][2] == p.dialect))
            del self.own[name], p.models[name]
            self.settings.get("time_factor", {}).pop(name, None)
            self.save()
            self.say("Plotter \"%s\" deleted." % name)
            return {"ok": True}
        if cmd == "reset":
            # everything but the connection, paper, saved pen profiles, own plotters and time factor goes back to the defaults
            self.unit = "mm"
            self.pos_mode, self.placement = "jog", "1:1"
            self.tf = core.preset("1:1", self.page, self.paper)
            for lyr in self.layers:
                lyr.enabled, lyr.pause = not lyr.skip, lyr.name.startswith("!")
            self.tb_corner, self.tb_last, self.tb_layer.enabled = "off", "br", True
            self.progress = self.origin = None
            p.origin_set = False
            self.save()
            p.emit("state", None)
            return {"ok": True}
        if cmd == "set_unit":
            if a.get("unit") not in ("mm", "cm", "in"):
                return {"error": "Unknown unit."}
            self.unit = a["unit"]
            self.save()
            return {"ok": True}
        return {"error": "Unknown command: %s" % cmd}


class Handler(BaseHTTPRequestHandler):
    session = None  # set in serve()

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser closed the connection (reload, closed tab); nobody left to answer

    def _file(self, path, kind, *headers):
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        for header in (("Content-Type", kind), ("Content-Length", str(len(body)))) + headers:
            self.send_header(*header)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _refused(self):
        """Any website that is open in the same browser can send requests to 127.0.0.1, too: it shows in Origin, or in
        Host if it lets a name of its own point here. Taken are requests of the own page only, opened as localhost,
        by address (the iPad) or by a name in the local network. True: refused, the answer is on its way."""
        host, origin = self.headers.get("Host", ""), self.headers.get("Origin")
        if re.fullmatch(r"(\[[\da-f:]+\]|[\d.]+|[\w-]+(\.local)?)(:\d+)?", host, re.I) and origin in (None, "http://" + host):
            return False
        self._json({"error": "Refused: open Plotter Studio as localhost or by the address of the computer."}, 403)
        return True

    def do_GET(self):
        if self._refused():
            return
        s = self.session
        if self.path in ("/", "/index.html"):
            self._file(HTML_FILE, "text/html; charset=utf-8")
        elif self.path.startswith("/fonts/") and self.path[7:] in os.listdir(FONTS):    # by its name in there, no other path
            self._file(os.path.join(FONTS, self.path[7:]), "font/woff2", ("Cache-Control", "max-age=86400"))
        elif self.path == "/api/snapshot":
            self._json(s.snapshot())
        elif self.path == "/api/ports":
            self._json(s.ports())
        elif self.path == "/api/events":
            q = queue.Queue()
            s.clients.append(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                sent = self._snapshot(s.snapshot(), None)
                while True:
                    try:
                        kind, data = q.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    if kind == "snapshot":
                        sent = self._snapshot(data, sent)
                    else:
                        self._event(kind, data)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                if q in s.clients:
                    s.clients.remove(q)
        else:
            self._json({"error": "not found"}, 404)

    def _snapshot(self, data, sent):
        """Send a snapshot, without the strokes of the drawing if they are the ones sent last on this connection.
        Returns its first stroke, which drawing() makes new whenever anything about them changes."""
        n = sum(s["layer"] != data["tb_index"] for s in data["strokes"])
        first = data["strokes"][0] if n else None
        if n and first is sent:
            data = dict(data, strokes=data["strokes"][n:], keep=n)
        self._event("snapshot", data)
        return first

    def _event(self, kind, data):
        self.wfile.write(("event: %s\ndata: %s\n\n" % (kind, json.dumps(data))).encode("utf-8"))
        self.wfile.flush()

    def do_POST(self):
        if self._refused():
            return
        if self.path != "/api/cmd":
            return self._json({"error": "not found"}, 404)
        try:
            args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return self._json({"error": "bad json"}, 400)
        try:
            result = self.session.command(args)
            self.session.keep()
        except Exception as err:    # never without an answer: the page could not say that something is wrong
            traceback.print_exc()
            result = {"error": "%s failed: %s" % (args.get("cmd"), err)}
        # settings commands change what the preview shows; push a fresh snapshot
        if args.get("cmd") in ("set_paper", "set_placement", "set_layer", "load_profile",
                               "set_unit", "set_pos_mode", "connect", "disconnect", "set_model",
                               "save_plotter", "delete_plotter", "set_title_block", "save_profile", "delete_profile", "reset", "load_test", "open_svg", "set_hiding", "set_sorting", "set_joining",
                               "set_transform", "move_by", "rotate", "align"):
            self.session.broadcast("snapshot", self.session.snapshot())
        err = result.get("error", "")   # after the snapshot: the page adds the line itself
        if err and not err.startswith(("Not connected", "Busy")):
            self.session.log.append("! " + err)
        self._json(result)


def serve(svg_path=None, sim=False, port=8765, lan=False, open_browser=True):
    httpd = ThreadingHTTPServer(("0.0.0.0" if lan else "127.0.0.1", port), Handler)   # first: fails if the port is taken
    Handler.session = Session(svg_path, sim)
    url = "http://127.0.0.1:%d/" % httpd.server_address[1]
    print("Plotter Studio at %s" % url)
    if lan:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect(("192.0.2.1", 9))         # an address nobody has. Nothing is sent, but the way out is chosen
                print("On the LAN (iPad): http://%s:%d/" % (s.getsockname()[0], httpd.server_address[1]))
            except OSError:
                pass                                # no network
    if open_browser:
        webbrowser.open(url)
    return httpd


PORTS = range(8765, 8770)                           # without --port: the first free one


def page_at(port):
    """What a browser gets at this port, b"" if it is no web server, None if nothing answers. Opening the port does not tell:
    Windows lets two servers share one, a Mac does if only one of them is open to the LAN."""
    web = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        web.connect()
    except OSError:
        return None
    try:
        web.sock.settimeout(2)                      # may be busy with a large drawing
        web.request("GET", "/")
        return web.getresponse().read(100000)
    except (OSError, http.client.HTTPException):
        return b""
    finally:
        web.close()


def main(argv):
    svgs = [a for a in argv[1:] if a.lower().endswith(".svg")]
    ports = [int(argv[argv.index("--port") + 1])] if "--port" in argv else PORTS
    with ThreadPoolExecutor() as pool:              # all at once: on Windows a free port may take its time to refuse
        pages = dict(zip(ports, pool.map(page_at, ports)))
    running = [port for port in ports if b'<div class="brand">Plotter' in (pages[port] or b"")]
    if running and len(argv) == 1:
        print("Plotter Studio is already running.")
        webbrowser.open("http://127.0.0.1:%d/" % running[0])
        return
    for port in (p for p in ports if pages[p] is None):
        try:
            httpd = serve(svgs[0] if svgs else None, sim="--sim" in argv, port=port,
                          lan="--lan" in argv, open_browser="--no-browser" not in argv)
            break
        except OSError as err:
            if err.errno not in (errno.EADDRINUSE, errno.EACCES):       # Windows keeps some ports for itself
                raise
    else:
        sys.exit("Port %s is not free. Choose another one with --port N." % ", ".join(map(str, ports)))
    print("Closing this window ends Plotter Studio and stops a running plot.")
    ended = []              # not an Event: end() would wait for its lock for ever if it comes while the loop below holds that

    def end(sig, _frame):
        if sig == signal.SIGINT and ended:
            sys.exit("Ended at once, the pen may still be down.")
        ended.append(sig)
    for name in ("SIGINT", "SIGHUP", "SIGTERM"):    # Ctrl+C, the terminal window closed (comes more than once), the computer shuts down
        sig = getattr(signal, name, None)           # Windows has no SIGHUP
        if sig and signal.getsignal(sig) != signal.SIG_IGN:     # ignored: started with nohup, or in the background
            signal.signal(sig, end)
    if sys.platform == "win32":                     # the window closed. Windows ends the program when this returns, or after 5 s
        import ctypes

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
        def closed(event):
            if event > 1:                           # 0 and 1 are Ctrl+C and Ctrl+Break
                ended.append(event)
                time.sleep(10)                      # the end of main() ends the program
            return 0
        ctypes.windll.kernel32.SetConsoleCtrlHandler(closed, 1)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    while not ended:
        time.sleep(.2)
    p = Handler.session.plotter                     # the pen must not stay on the paper
    if p.busy:
        p.stop()
        try:
            print("Stopping after the current line, then the pen goes up. Ctrl+C again ends at once.")
        except OSError:
            pass                                    # the window is closed
    elif p.connected and p.z_up is False:
        p.start(p.pen_up)                           # lowered by hand
    p.disconnect()
    kept = threading.Event()
    p.emit("end", kept)                             # after the last progress
    kept.wait(3)


if __name__ == "__main__":
    main(sys.argv)

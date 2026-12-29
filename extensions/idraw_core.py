"""
idraw_core.py

Control logic for the iDraw H (DrawCore board, GRBL dialect). No GUI dependency.

Architecture (three layers, see README.md in the project folder):

    UI (Tk wizard, later a web UI)  -->  Plotter (this module)  -->  Transport (Serial / Sim)

- Transport: a class with open() / close() / send(line, seconds). It only knows text
  lines and replies. For a different plotter (AxiDraw/EBB, another GRBL firmware) write
  a new transport or adapt the G-code generation in Plotter._move_abs / _z. For a
  different platform (web, CLI) write only a new UI against the Plotter API.
- Plotter: holds the state (position, pen, status, profile), offers blocking commands
  (home, jog, pen_up ...) and a plot run in a background thread. Reports everything to
  the UI through a queue.Queue (event protocol: see the Plotter docstring).
- Helpers: load SVG (through the digest from idraw_deps), placement on paper, test
  patterns, settings as JSON.

Coordinates and units:
- Document mm, origin at the top-left corner of the paper, x to the right, y down.
  The UI and all paths use this system exclusively.
- G-code sent to the firmware: X = -y, Y = -x (mapping taken from the original plugin,
  see the analysis document in the project folder). Only _turn knows this mapping.
- Z absolute in mm: small = pen up (0.5), large = pen down (5.0).
- Feed rates in mm/min, as GRBL expects.

Threading: every command that talks to the transport runs in a worker thread
(Plotter.start). The UI must not call Plotter methods on the GUI thread, because
send() blocks. Exceptions: stop(), pause(), resume(), aside(), connect(), disconnect().

Open points on the hardware (not tested yet, see README "Status"):
- Homing sequence and the sign of the axis mapping.
- Whether the firmware supports realtime commands (! feed hold, ~ resume, ? status).
  Stop therefore takes effect after the current G-code line.
"""

import collections
import json
import math
import re
import os
import queue
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "idraw_interactive_settings.json")

PAPER_FORMATS = {  # mm, landscape (width, height)
    "A1": (841, 594), "A2": (594, 420), "A3": (420, 297),
    "A4": (297, 210), "A5": (210, 148), "Letter": (279.4, 215.9),
}
MODELS = {  # travel in mm (x, y); dialect() tells the commands from the name
    # iDraw (DrawCore board, GRBL dialect with Z as the pen); values from idraw2_0_conf.py
    "iDraw A4": (300, 210), "iDraw A3": (430, 297), "iDraw A2": (594, 432),
    "iDraw A1": (864, 594), "iDraw A0": (1189, 841),
    # older models, in the original conf but not in its dropdown
    "iDraw V3 XLX": (595, 218), "iDraw V3/B6": (190, 140), "iDraw MiniKit": (160, 101.6),
    # AxiDraw (EiBotBoard, EBB commands, no G-code); values from axidraw_conf.py
    "AxiDraw V3/A4": (300, 218), "AxiDraw V3/A3": (430, 297), "AxiDraw SE/A2": (594, 432),
    "AxiDraw SE/A1": (864, 594), "AxiDraw V3 XLX": (595, 218), "AxiDraw V3/B6": (190, 140),
    "AxiDraw MiniKit": (160, 101.6), "AxiDraw ArtStation 1824": (609.6, 457.2),
    "AxiDraw ArtStation 2436": (914.4, 609.6),
    # any other GRBL 1.1 pen plotter with Z as the pen and home switches
    "GRBL plotter A4": (300, 210), "GRBL plotter A3": (430, 297),
    "GRBL plotter A2": (594, 432), "GRBL plotter A1": (864, 594),
}
TESTED = set()          # models that have plotted on a real machine; add one after the checklist in TESTING.md


def dialect(model):
    """drawcore: iDraw (GRBL with the original's axis mapping and homing dance).
    grbl: plain GRBL 1.1, document axes sent as they are. ebb: AxiDraw EiBotBoard."""
    return "ebb" if model.startswith("AxiDraw") else "grbl" if model.startswith("GRBL") else "drawcore"


KINDS = {"drawcore": "an iDraw", "grbl": "a GRBL plotter", "ebb": "an AxiDraw"}     # the dialects as messages name them


def board_dialect(version):
    """What a board understands, by its answer at connect. None: the simulator takes everything."""
    if version.endswith("(sim)"):
        return None
    return "drawcore" if version.startswith("DrawCore") else "ebb" if version.startswith("EBB") else "grbl"


def model_label(model):
    """Marks the untested ones, as soon as there is a tested one to tell them from."""
    return model if model in TESTED or not TESTED else model + " (untested)"


# EBB (AxiDraw): 2032 steps per inch in high resolution (16x microstepping), servo pulse range
# from axidraw_conf.py; the profile's pen_up/pen_down are servo percent (0-100) on this dialect.
EBB_STEPS_PER_MM = 2032 / 25.4
EBB_SERVO_MIN, EBB_SERVO_MAX = 9855, 27831
Z_RATE = 5000  # feed rate for Z moves (mm/min), as in the original
PEN_SECONDS = {"ebb": 0.3}   # time of one pen move by dialect (servo); GRBL dialects: Z_SECONDS
Z_SECONDS = 0.15
# pen heights: 0 is the top of an iDraw, below the zero point of a GRBL plotter they are negative, a servo has percent
HEIGHTS = {"drawcore": (0, math.inf), "grbl": (-math.inf, math.inf), "ebb": (0, 100)}
REPLY_SLACK = 15.0  # s: a reply may arrive this much later than the expected move time


class LinkLost(IOError):
    """No reply from the board, or the serial port failed: the connection is dropped."""


class OtherBoard(IOError):
    """The board at the port understands other commands than the chosen model."""
    def __init__(self, text, dialect):
        super().__init__(text)
        self.dialect = dialect


def _import_serial():
    """pyserial: the installed one if present, else the pure-Python copy in idraw_deps."""
    try:
        import serial
    except ImportError:
        import sys
        sys.path.append(os.path.join(HERE, "idraw_deps"))
        import serial
    return serial


# ---------------------------------------------------------------- Transport
#
# Interface expected by Plotter:
#   name            display name (port or "Simulation")
#   open() -> str   open the connection, return the version string; raise on failure
#   close()
#   send(line, seconds=0.0) -> str
#                   send one line without line ending, return the reply line.
#                   `seconds` is the move duration estimated by the Plotter; a real
#                   transport ignores it (the firmware replies once it accepted the
#                   command), the simulation sleeps for it.
#                   Raise IOError on error:/ALARM: replies.

class SimTransport:
    """Simulated DrawCore: answers ok, sleeps proportionally to the move time."""
    name = "Simulation"

    def __init__(self, speed_factor=4.0):
        self.speed_factor = speed_factor  # 4 = demo runs four times faster than real
        self.version = "DrawCore V2.31 (sim)"

    def open(self):
        return self.version

    def close(self):
        pass

    def send(self, line, seconds=0.0, timeout=None):
        if seconds:
            time.sleep(seconds / self.speed_factor)
        if line.startswith("$B"):
            return "0"          # pause button not pressed
        if line.startswith("?"):
            return "<Idle>"
        return "ok"


class SerialTransport:
    """DrawCore, EBB or plain GRBL over pyserial. Handshake as in the original drawcore_serial.testPort."""
    # ponytail: not tested on the device yet; ? status and realtime commands (! ~) unverified
    # ponytail: EBB and plain GRBL handshakes written from the archived AxiDraw code and the
    # GRBL docs, never run on a board

    def __init__(self, port):
        self.name = port
        self.port = port
        self.ser = None
        self.version = ""
        self._recent = collections.deque(maxlen=32)     # move times of the last lines, see send()

    @staticmethod
    def list_ports():
        """[(port, known)]: the boards known by their USB chip first, DrawCore (CH340) and EBB, then other USB devices."""
        try:
            _import_serial()
            from serial.tools.list_ports import comports
        except ImportError:
            return []

        def rank(p):
            return 0 if re.search("1A86:7523|1A86:8040|04D8:FD92", p.hwid) else 1 if "USB" in p.hwid else 2
        return [(p.device, rank(p) == 0) for p in sorted(comports(), key=rank)]

    def open(self):
        serial = _import_serial()
        s = serial.Serial()
        s.port = self.port
        s.baudrate = 115200
        s.timeout = 1
        s.rts = False   # do not reset the board on open
        s.dtr = False
        s.open()
        self.ser = s        # from here on close() closes the port, also if there is no plotter
        s.write(b"$B\r")  # flush, as the original does
        s.readline()
        s.readline()
        for question in (b"v\r", b"v\r", b"$I\r"):     # v twice, as the original does; plain GRBL knows only $I
            s.reset_input_buffer()
            s.write(question)
            v = s.readline().decode("ascii", "replace").strip()
            if v.startswith(("DrawCore", "EBB", "[VER:")):
                break
        else:
            raise IOError("No DrawCore, EBB or GRBL on %s (reply: %r)" % (self.port, v))
        while v.startswith("[") and s.readline().strip() not in (b"ok", b""):
            pass                                        # [OPT:...], then ok
        self.version = v
        if not v.startswith("EBB"):
            status = self.send("?")
            if "Alarm" in status:
                self.send("$X")   # clear alarm (e.g. after an emergency stop)
        return v

    def close(self):
        if self.ser:
            self.ser.close()
            self.ser = None

    def send(self, line, seconds=0.0, timeout=None):
        """Send one line, return the reply, all lines of it: what is left would be taken for the reply to the next
        line. seconds is the expected move time. The board answers when a line fits into its buffer (15 or 16 moves
        in GRBL), so the reply may have to wait for an earlier, longer move: the limit is the time of the last 32
        lines plus REPLY_SLACK (or timeout, if given), then LinkLost is raised."""
        self._recent.append(seconds)
        limit = timeout if timeout is not None else sum(self._recent) + REPLY_SLACK
        deadline = time.time() + limit
        reply, part = [], ""
        try:
            self.ser.write((line + "\r").encode("ascii"))
            while time.time() < deadline and part.lower() != "ok" and not part.startswith(("error", "ALARM", "!")):
                part = self.ser.readline().decode("ascii", "replace").strip()
                if part:
                    reply.append(part)
                elif reply:
                    break       # nothing more for a second: a few queries, like v, end without an ok
        except (OSError, ValueError) as err:   # cable pulled, port closed
            raise LinkLost("Serial port failed after %s: %s" % (line, err))
        if not reply:
            raise LinkLost("No reply to %s within %d s." % (line, limit))
        if reply[-1].startswith(("error", "ALARM", "!")):    # "!" is the EBB error prefix
            raise IOError("%s -> %s" % (line, reply[-1]))
        return "\n".join(reply[:-1] if len(reply) > 1 and reply[-1].lower() == "ok" else reply)


# ---------------------------------------------------------------- Settings
# One JSON file next to this module. Structure (everything optional):
#   {"model": "iDraw A4", "paper": [297, 210], "paper_name": "A4", "orient": "landscape",
#    "pos_mode": "jog", "last_port": "...", "last_profile": "Default",
#    "profiles": {"Default": {pen_up, pen_down, feed_draw, feed_travel, line_width}}}
#    and the last two once more with _ebb behind the name, for AxiDraw models
#    "plotters": {"Wall plotter": [900, 600, "grbl"]}, the user's own: width, height, dialect

def load_settings():
    """The saved settings, {} without a file. A damaged file is kept with .damaged behind its name, else the
    next save would write over it and all its pen profiles; the result is {"damaged": True} then."""
    try:
        with open(SETTINGS_FILE) as f:
            return json.load(f)
    except OSError:
        return {}
    except ValueError:
        os.replace(SETTINGS_FILE, SETTINGS_FILE + ".damaged")
        return {"damaged": True}


def save_settings(data):
    """Written whole or not at all, whatever ends the program or the power in between."""
    write_whole(SETTINGS_FILE, json.dumps(data, indent=2).encode())


def write_whole(path, data):
    tmp = "%s.%d-%d.tmp" % (path, os.getpid(), threading.get_ident())       # requests run in threads
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


DEFAULT_PROFILE = {"pen_up": 0.5, "pen_down": 5.0, "feed_draw": 2000,
                   "feed_travel": 8000, "line_width": 0.3}
# AxiDraw: percent of the servo's travel, higher is up; both from axidraw_conf.py. Moves have no ramps here, and
# without them the original stays below 0.4 of its top speed, 5300 mm/min
EBB_PROFILE = dict(DEFAULT_PROFILE, pen_up=60.0, pen_down=30.0, feed_travel=5000)


# ---------------------------------------------------------------- SVG loading

class Layer:
    """One SVG layer: name, polylines in document mm, control flags.

    pause: the plot stops before this layer (prefix "!" in the layer name; the UI can
           override). skip: documentation layer (prefix "%"), never plotted.
    enabled: set by the UI; skip layers start disabled.
    """

    def __init__(self, name, paths, pause=False, skip=False, number=None):
        self.name = name
        self.paths = paths      # list of polylines [(x_mm, y_mm), ...]
        self.source = paths     # the same in document order; paths may be sorted (sort_layers)
        self.sorted = None      # the order with less travel, filled by sort_layers
        self.placed = None      # what place() made last: (page, transform, paths), placed paths, thinned paths
        self.pause = pause
        self.skip = skip
        self.number = number    # leading number in the layer name, e.g. 2 for "2 red"
        self.enabled = not skip


# --- hidden-line removal (pure Python; Inkscape's Python has no pyclipper)

class _Fill:
    """A filled shape made of closed polygons, by SVG fill rule. Its edges are sorted into bands along x and
    along y, about one edge per band, so a short line is compared with the few edges beside it.
    drawn: its outline is drawn too, on every edge. beside: how far beside a line to look, see _clip_polyline."""

    def __init__(self, polys, rule, drawn=True, beside=1e-9):
        x0, y0, x1, y1 = _box(polys)
        self.rule, self.drawn, self.beside = rule, drawn, beside
        self.box = x0 - beside, y0 - beside, x1 + beside, y1 + beside
        self.edges = [(*a, *b) for p in polys for a, b in zip(p, p[1:] + p[:1])]
        self.bands = [None, None]

    def near(self, axis, lo, hi):
        """The edges that may meet the strip lo to hi of the axis (0 = x, 1 = y)."""
        n = len(self.edges)
        start = self.box[axis] - 1e-9
        size = (self.box[axis + 2] - start) / n + 1e-9
        a, b = int((lo - 1e-9 - start) // size), int((hi + 1e-9 - start) // size)
        if n < 16 or b - a > n // 4:
            return self.edges
        if self.bands[axis] is None:
            bands = [[] for _ in range(n + 1)]
            for e in self.edges:
                c, d = sorted((e[axis], e[axis + 2]))
                for band in bands[int((c - start) // size):int((d - start) // size) + 1]:
                    band.append(e)
            self.bands[axis] = bands
        if a == b:
            return self.bands[axis][a] if 0 <= a <= n else ()
        # each edge once, but two equal ones (a shape drawn twice) stay two: covers() counts them
        return {id(e): e for band in self.bands[axis][max(a, 0):b + 1] for e in band}.values()

    def covers(self, x, y):
        wn = cr = 0
        for x0, y0, x1, y1 in self.near(1, y, y):
            if (y0 <= y) != (y1 <= y):              # edge crosses the horizontal ray's height
                xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                if xi > x:
                    cr += 1
                    wn += 1 if y1 > y0 else -1
        return (cr % 2 == 1) if self.rule == "evenodd" else (wn != 0)


def _clip_polyline(pts, fill):
    """Parts of the open polyline pts that show beside the filled shape. A point is (x, y, free): free tells which
    sides of the line to that point no shape has covered yet (1 + 2). The line shows as long as one side is free.
    Both sides are looked at fill.beside away from the line: exactly on it, rounding would decide for a line
    along an edge of the shape. Of such a line one side stays free. If the shape draws its edges itself, the
    line is left out there: the edge is drawn anyway."""
    out, cur, cut, w, covers = [], [], False, fill.beside, fill.covers
    for (ax, ay, _free), (bx, by, free) in zip(pts, pts[1:]):
        x0, x1 = (ax, bx) if ax < bx else (bx, ax)
        y0, y1 = (ay, by) if ay < by else (by, ay)
        if _apart((x0, y0, x1, y1), fill.box):
            cur = cur or [(ax, ay, 0)]
            cur.append((bx, by, free))
            continue
        ex, ey = bx - ax, by - ay
        d = math.hypot(ex, ey) or 1.0
        lim, ts = w * d, [0.0, 1.0]
        for cx, cy, dx, dy in min(fill.near(0, x0 - w, x1 + w), fill.near(1, y0 - w, y1 + w), key=len):
            # how far the ends of the edge are from the line, times d
            c, e = (cx - ax) * ey - (cy - ay) * ex, (dx - ax) * ey - (dy - ay) * ex
            if c > lim and e > lim or c < -lim and e < -lim:
                continue
            for s in (lim, -lim):
                if (c > s) != (e > s):      # the edge crosses this side
                    u = (s - c) / (e - c)
                    t = ((cx + (dx - cx) * u - ax) * ex + (cy + (dy - cy) * u - ay) * ey) / (d * d)
                    if 0 < t < 1:
                        ts.append(t)
        ts.sort()
        nx, ny = ey * w / d, -ex * w / d
        least = min(1e-5 / d, 0.01)         # a corner that only touches the line does not break it
        for t0, t1 in zip(ts, ts[1:]):
            if t1 - t0 < least:
                continue
            x, y = ax + ex * (t0 + t1) / 2, ay + ey * (t0 + t1) / 2
            covered = covers(x + nx, y + ny) + 2 * covers(x - nx, y - ny)
            if covered and fill.drawn:
                covered = 3
            if free & ~covered:
                if not cur:
                    cur = [(ax + ex * t0, ay + ey * t0, free & ~covered)]
                    # in a sharp inner corner both sides are covered for a moment: no pen lift there
                    if out and math.dist(out[-1][-1][:2], cur[0][:2]) < 2 * w:
                        cur = out.pop() + cur
                cur.append((ax + ex * t1, ay + ey * t1, free & ~covered))
            else:
                if len(cur) > 1:
                    out.append(cur)
                cur, cut = [], True
    if len(cur) > 1:
        out.append(cur)
    # what is left of a cut line, but shorter than a pen is wide (0.2 mm in a drawing of 200 mm), would be a dot
    return [p for p in out if any(math.dist(q[:2], p[0][:2]) > 4 * w for q in p)] if cut else out


def _box(polys):
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for p in polys:
        for x, y in p:      # plain comparisons: twice as fast as min() and max() over lists of all values
            if x < x0: x0 = x
            if x > x1: x1 = x
            if y < y0: y0 = y
            if y > y1: y1 = y
    return x0, y0, x1, y1


def _apart(a, b):
    return a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]


def hide_lines(items, progress=None, beside=0.002):
    """items: [(subpaths, filled, fill_rule, stroked)] in z-order, bottom first; every subpath
    is a point list. Returns [[polyline, ...]] per item: the stroked parts not covered by a
    filled item above. A filled item hides everything below it, its own outline included.
    A line along the edge of a filled item is left out if that item has a stroke, which draws the edge, and
    stays if it has none. Then the edge is beside wide: the same curve in another element is off by as much.
    progress: called with the part done, 0 to 1."""
    # Only fills whose box meets the line's box are looked at; they are found through a grid of
    # about one fill per cell, so thousands of fills far from each other cost little.
    fills = {}
    for i, (subs, filled, rule, stroked) in enumerate(items):
        polys = [sp for sp in subs if len(sp) > 2] if filled else []
        if polys:
            # an open path has no stroke on the side that closes the shape
            drawn = stroked and all(math.dist(p[0], p[-1]) <= beside for p in polys)
            fills[i] = _Fill(polys, rule, drawn, 1e-9 if stroked else beside)       # lines end exactly at a stroke
    grid, cells = {}, None
    if fills:
        x0, y0, x1, y1 = _box([[b[:2], b[2:]] for b in (f.box for f in fills.values())])
        size = max(x1 - x0, y1 - y0) / math.sqrt(len(fills)) or 1.0

        def cells(b):
            for cx in range(int((max(b[0], x0) - x0) // size), int((min(b[2], x1) - x0) // size) + 1):
                for cy in range(int((max(b[1], y0) - y0) // size), int((min(b[3], y1) - y0) // size) + 1):
                    yield cx, cy
        for i, fill in fills.items():
            for c in cells(fill.box):
                grid.setdefault(c, []).append(i)
    result = []
    for i, (subs, _f, _r, stroked) in enumerate(items):
        if progress and i % 50 == 0:
            progress(i / len(items))
        lines = [list(sp) for sp in subs if len(sp) > 1] if stroked else []
        if lines and fills:
            box = _box(lines)
            lines = [[(x, y, 3) for x, y in ln] for ln in lines]
            for k in sorted({k for c in cells(box) for k in grid.get(c, ()) if k > i}):
                if not _apart(box, fills[k].box):
                    lines = [piece for ln in lines for piece in _clip_polyline(ln, fills[k])]
                    if not lines:
                        break
            lines = [[(x, y) for x, y, _free in ln] for ln in lines]
        result.append(lines)
    if progress:
        progress(1)
    return result


# --- what the SVG reader of the original does not know, put into the document in the way it does

SVG, XLINK = "{http://www.w3.org/2000/svg}", "{http://www.w3.org/1999/xlink}"
_ZERO = r"(?:0+\.?0*|\.0+)(?:%|[a-z]+)?"
_CLEAR = r"transparent|#[\da-f]{3}0|#[\da-f]{6}00|(?:rgb|hsl)a?\((?:[^\s,/]+[\s,/]+){3}" + _ZERO + r"\s*\)"     # colours with alpha 0


def _declarations(text):
    """{"fill": "none", ...} from a style attribute or the body of a CSS rule."""
    pairs = (d.partition(":") for d in (text or "").split(";"))
    return {k.strip().lower(): v.replace("!important", "").strip() for k, _, v in pairs if v.strip()}


def _style_sheets(svg):
    """{element: its declarations from the <style> elements}, the more specific rule over the others, then the later one.
    ponytail: names, classes, ids and what lies in what, as drawing programs write them; a rule with another selector
    ([attr], :hover, +) or in @media is left out. The package cssselect would know them all."""
    css = re.sub(r"/\*.*?\*/", "", " ".join(s.text or "" for s in svg.iter(SVG + "style")), flags=re.S)
    css = re.sub(r"""@(?:[^{};"'(]|"[^"]*"|'[^']*'|\([^)]*\))*(?:;|\{(?:[^{}]|\{[^{}]*\})*\})""", "", css)
    rules, found = [], {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for selector in selectors.split(","):
            path, gap, weight = "", "//", [0, 0, 0]             # weight: ids, classes, names
            for part in selector.replace(">", " > ").split():
                known = re.fullmatch(r"([\w-]+|\*)?((?:[.#][\w-]+)*)", part)
                if part == ">":
                    gap = "/"
                    continue
                if not known:
                    path = ""
                    break
                name, marks = known[1] or "*", re.findall(r"([.#])([\w-]+)", known[2])
                path += gap + ("*" if name == "*" else "svg:" + name) + "".join(
                    "[@id='%s']" % v if k == "#" else "[contains(concat(' ', normalize-space(@class), ' '), ' %s ')]" % v for k, v in marks)
                weight = [a + b for a, b in zip(weight, (known[2].count("#"), known[2].count("."), name != "*"))]
                gap = "//"
            if path:
                rules.append((weight, len(rules), path, _declarations(body)))
    for _weight, _n, path, declared in sorted(rules):
        for el in svg.xpath(path, namespaces={"svg": SVG[1:-1]}):
            found.setdefault(el, {}).update(declared)
    return found


def _restyle(el, style):
    el.set("style", ";".join("%s:%s" % (k, v) for k, v in style.items() if ":" not in v))     # the reader fails on url(http:...)


def _unseen(el, above):
    """What cannot be seen hides nothing and is no line: fill or stroke none for a shape without colour, opacity or width,
    display none at opacity 0, which goes for all that lies inside. above: what the element inherits.
    ponytail: a <use> with such values is not looked at, only the shape it shows"""
    style = _declarations(el.get("style"))
    own = {**el.attrib, **style}
    paint = {k: own[k] for k in ("fill", "stroke", "fill-opacity", "stroke-opacity", "stroke-width") if own.get(k, "inherit") != "inherit"}
    paint = {**above, **paint} if paint else above
    zero = lambda v: v and re.fullmatch(_ZERO, v, re.I)
    if zero(own.get("opacity")):
        gone = {"display": "none"}
    elif len(el):
        gone = {}
    else:
        gone = {k: "none" for k in ("fill", "stroke") if zero(paint.get(k + "-opacity")) or re.fullmatch(_CLEAR, paint.get(k, ""), re.I)
                or k == "stroke" and zero(paint.get("stroke-width"))}
    if gone:
        _restyle(el, {**style, **gone})
    for child in el.iterchildren("*"):
        _unseen(child, paint)


def _prepare(svg, hiding):
    for el in svg.iter(SVG + "use"):                            # SVG 2 writes it without xlink:
        if el.get("href"):
            el.set(XLINK + "href", el.get("href"))
    for el in list(svg.iter(SVG + "text", SVG + "flowRoot", SVG + "foreignObject")):
        if not "".join(el.itertext()).strip():                  # nothing is missing without it
            el.getparent().remove(el)
        elif el.tag == SVG + "foreignObject" and el.getparent().tag != SVG + "switch":     # there <text> stands beside it
            el.tag = SVG + "text"                               # text in HTML, as in Mermaid diagrams: passed over in silence
    sheet = _style_sheets(svg)
    for el in svg.iter("*"):
        if el in sheet or re.search(":[^;]*:", el.get("style", "")):
            _restyle(el, {**sheet.get(el, {}), **_declarations(el.get("style"))})
    for k, v in {**svg.attrib, **_declarations(svg.get("style"))}.items():      # the reader begins below the root
        if k in ("fill", "stroke", "fill-rule", "visibility"):
            for child in svg.iterchildren("*"):
                if child.get(k) is None:
                    child.set(k, v)
    if hiding:
        _unseen(svg, {})


def load_svg(path, hiding=False, progress=None, notes=None):
    """SVG -> (page_w_mm, page_h_mm, [Layer]). hiding: drop the parts of lines that lie
    behind filled shapes drawn later in the document (hidden-line removal); progress: see hide_lines.
    notes: a dict that gets what the user should know: left_out, {"text": 2, "image": 1}, cannot be plotted;
    unsized, the document does not say how large it is.

    Uses the digest from idraw_deps/idraw2_0internal (resolve transforms, flatten
    curves, parse layer names), which needs lxml. For a platform without idraw_deps:
    replace this function with your own SVG-to-polyline parser returning the same tuple.
    """
    import sys
    from lxml import etree
    deps = os.path.join(HERE, "idraw_deps")
    for p in (deps, os.path.join(deps, "ink_extensions")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from idraw2_0internal import digest_svg
    from idraw2_0internal.plot_utils_import import from_dependency_import
    plot_utils = from_dependency_import("drawcore_plotink.plot_utils")
    simpletransform = from_dependency_import("ink_extensions.simpletransform")

    doc = etree.parse(path)
    svg = doc.getroot()

    class Ref:  # plot_utils expects an Effect-like object with .document and .svg
        pass
    ref = Ref()
    ref.document = doc
    ref.svg = svg
    w_in = plot_utils.getLengthInches(ref, "width")
    h_in = plot_utils.getLengthInches(ref, "height")
    _prepare(svg, hiding)
    box = [float(v) for v in svg.get("viewBox", "").replace(",", " ").split()]
    if len(box) != 4 or min(box[2:]) <= 0:
        box = None
        svg.attrib.pop("viewBox", None)
    unsized = not (w_in or h_in) or not (w_in and h_in or box)      # None: not given or 100%
    if unsized and box:                 # taken as px, 96 to an inch, as browsers do with a size without a unit
        w_in, h_in = box[2] / 96, box[3] / 96
    elif unsized:
        w_in = h_in = 1                 # the page reaches as far as the drawing, see below
    elif box:                           # one of the two is enough
        w_in, h_in = w_in or h_in * box[2] / box[3], h_in or w_in * box[3] / box[2]
    if not box:
        # no viewBox: user units are px (1/96 in) per the SVG spec, whatever unit the size has
        # (DrawingBot writes such files); the digest alone would take them as inches
        svg.set("viewBox", "0 0 %.6f %.6f" % (w_in * 96, h_in * 96))
    sx, sy, ox, oy = plot_utils.vb_scale(svg.get("viewBox"), svg.get("preserveAspectRatio"), w_in, h_in)
    mat = simpletransform.parseTransform("scale(%.6E,%.6E) translate(%.6E,%.6E)" % (sx, sy, ox, oy))

    left = {}

    class Left:         # in place of the reader's PlotWarnings, which keeps the first one of each kind only
        def add_new(self, name, _layer):
            left[name] = left.get(name, 0) + 1

    def read(tol):
        left.clear()
        # digest_params: [width, height (inch), scale x, y, layer selection (-2 = all), curve tolerance inch]
        return digest_svg.DigestSVG(default_logging=False).process_svg(svg, Left(), [w_in, h_in, sx, sy, -2, tol], mat)
    digest = read(0.002)
    # Enlarged, the lines a curve became would show their corners: a drawing smaller than 200 mm is read
    # again, as finely as one of 200 mm, if it has curves. Not below 1/100: the page scales by 100 at most,
    # and with a tolerance of 0 (all of the drawing in one point) reading would never end.
    x0, y0, x1, y1 = _box(s for lyr in digest.layers for p in lyr.paths for s in p.subpaths)
    part = max(x1 - x0, y1 - y0) * 25.4 / 200
    tol = 0.002 * min(max(part, 0.01), 1)
    if part < 1 and svg.xpath("boolean(//@r | //@rx | //@ry | //@d[translate(., 'CcSsQqTtAa', '') != .])"):
        digest = read(tol)
    if hiding:
        paths = [p for lyr in digest.layers for p in lyr.paths]
        filled, drawn = [str(p.fill).lower() != "none" for p in paths], [p.has_stroke() for p in paths]
        if not any(drawn):
            # No stroke anywhere, as in many logos: the outlines of the shapes are drawn, those that can be seen if there
            # are any. A shape without a fill given is black.
            filled = [f or p.fill is None for f, p in zip(filled, paths)]
            drawn = filled if any(filled) else [True] * len(paths)
        items = [(p.subpaths, f, p.fill_rule, d) for p, f, d in zip(paths, filled, drawn)]
        kept = iter(hide_lines(items, progress, tol))
        for lyr in digest.layers:
            for p in lyr.paths:
                p.subpaths = next(kept)     # empty for hidden or unstroked paths; flatten drops them
    digest.flatten()

    layers = []
    for lyr in digest.layers:
        if not lyr.paths:
            continue
        paths = [[(x * 25.4, y * 25.4) for x, y in p.subpaths[0]] for p in lyr.paths]  # inch -> mm
        name = lyr.name if lyr.name != "__digest-root__" else "(root)"
        layers.append(Layer(name, paths, pause=lyr.props.pause,
                            skip=lyr.props.skip, number=lyr.props.number))
    if unsized and not box:
        w_in, h_in = x1, y1
        if not (0 < w_in < math.inf and 0 < h_in < math.inf):
            raise ValueError("SVG has no page size.")
    if notes is not None:
        notes.update(unsized=unsized, left_out={k: left[k] for k in ("text", "image", "svg") if k in left})
    return w_in * 25.4, h_in * 25.4, layers


# ---------------------------------------------------------------- Geometry

# --- single-stroke text (Hershey Sans 1-stroke, SVG font in this folder; see HersheySans1-LICENSE.txt)
_FONT = None
FONT_CAP = 662.0    # cap height in font units (top of "A")


def _font():
    """{char: (advance, [[(x, y), ...], ...])} in font units, y up. Parsed once."""
    global _FONT
    if _FONT is None:
        import html
        text = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "HersheySans1.svg"), encoding="utf-8").read()
        _FONT = {}
        for m in re.finditer(r'<glyph unicode="([^"]+)"[^>]*horiz-adv-x="([\d.]+)"(?:[^>]*d="([^"]*)")?', text):
            paths, cur = [], None
            for c, x, y in re.findall(r"([ML])\s*([-\d.]+)\s+([-\d.]+)", m.group(3) or ""):
                if c == "M":
                    cur = [(float(x), float(y))]
                    paths.append(cur)
                else:
                    cur.append((float(x), float(y)))
            _FONT[html.unescape(m.group(1))] = (float(m.group(2)), paths)
    return _FONT


def text_width(text, height):
    f = _font()
    return sum(f.get(ch, f["?"])[0] for ch in text) * height / FONT_CAP


def text_strokes(text, x, y, height):
    """Text as polylines in mm. (x, y) is the left end of the baseline, height the cap height."""
    f, k, out = _font(), height / FONT_CAP, []
    for ch in text:
        adv, paths = f.get(ch, f["?"])
        for p in paths:
            out.append([(x + px * k, y - py * k) for px, py in p])
        x += adv * k
    return out


TB_LABEL, TB_LINE, TB_MARGIN = 13.0, 4.2, 6.0   # label column, line height, distance to the sheet's edge


def _wrap(text, width, height):
    """Lines of text no wider than width mm, broken after a space, - or _ where there is one."""
    lines = []
    while text_width(text, height) > width and len(text) > 1:
        n = 1
        while n < len(text) and text_width(text[:n + 1], height) <= width:
            n += 1
        cut = max(text.rfind(ch, 0, n) for ch in " -_") + 1
        n = cut if cut > n // 2 else n
        lines.append(text[:n].rstrip())
        text = text[n:].lstrip()
    return lines + [text]


def title_block(paper, corner, rows):
    """The drawing's title block: (strokes, boxes). Strokes are polylines in document mm: frame, divider, one
    (label, value) row per entry; boxes are [label, x, y, width, height] of the rows. corner: tl, tr, br, bl.
    As wide as the longest value; a value that does not fit on the sheet goes on in another line."""
    pw, ph = paper
    room = max(pw - 2 * TB_MARGIN - TB_LABEL - 3, 10)
    rows = [(label, _wrap(value, room, 2.2)) for label, value in rows]
    w = TB_LABEL + 3 + max(text_width(ln, 2.2) for _, lines in rows for ln in lines)
    h = TB_LINE * sum(len(lines) for _, lines in rows)
    x = pw - w - TB_MARGIN if corner[1] == "r" else TB_MARGIN
    y = ph - h - TB_MARGIN if corner[0] == "b" else TB_MARGIN
    out = [[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], [(x + TB_LABEL, y), (x + TB_LABEL, y + h)]]
    boxes = []
    for label, lines in rows:
        boxes.append([label, x, y, w, TB_LINE * len(lines)])
        out += text_strokes(label, x + 1.5, y + 0.78 * TB_LINE, 1.6)
        for ln in lines:
            out += text_strokes(ln, x + TB_LABEL + 1.5, y + 0.78 * TB_LINE, 2.2)
            y += TB_LINE
    return out, boxes


PLACEMENTS = ("1:1", "center", "fit")


def _cos_sin(rot):
    """cos and sin of a clockwise turn by rot degrees; exact for multiples of 90."""
    r = rot % 360
    if r % 90 == 0:
        return {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[r]
    a = math.radians(r)
    return math.cos(a), math.sin(a)


def rotated_size(page, rot):
    """Width and height of the box around the page turned by rot degrees."""
    c, s = _cos_sin(rot)
    pw, ph = page
    return pw * abs(c) + ph * abs(s), pw * abs(s) + ph * abs(c)


def preset(mode, page, paper, rot=0, margin=10.0):
    """Transform for a placement mode, with the page turned by `rot` degrees (multiples of 15 in the UI).

    '1:1': page corner on the paper origin, no scaling. 'center': 1:1, page centered.
    'fit': scaled proportionally so the page fits the paper with `margin`.
    A transform is {x, y, scale, rot}: turn the page clockwise about its centre, put the box around
    the turned page at 0/0, scale, shift by x, y. Presets use that box, so a turned page fits whole.
    """
    pw, ph = rotated_size(page, rot)
    tw, th = paper
    scale, dx, dy = 1.0, 0.0, 0.0
    if mode == "center":
        dx, dy = (tw - pw) / 2, (th - ph) / 2
    elif mode == "fit":
        scale = max(min((tw - 2 * margin) / pw, (th - 2 * margin) / ph), 0.01)    # a sheet of margins only: 1 %, not 0
        dx, dy = (tw - pw * scale) / 2, (th - ph * scale) / 2
    return {"x": dx, "y": dy, "scale": scale, "rot": rot % 360}


THIN, THIN_LINE = 0.01, 5.0     # mm on the paper, see thin(); THIN = 0 keeps every point


def thin(p, tol, longest):
    """The path p without the points it can do without: each one left out lies at most tol from the straight
    line drawn instead, and no such line is longer than longest: Stop waits for the lines already sent.
    One pass: seen from the last point kept, lo and hi are the directions between which a line passes all
    points since then within tol. A point beyond them, or nearer than one before it, starts the next line."""
    if len(p) < 3:
        return p
    out, last, far = [p[0]], p[0], 0.0      # far: square of the distance from ax, ay so far
    ax, ay = last
    for q in p[1:]:
        x, y = q[0] - ax, q[1] - ay
        d = x * x + y * y
        if far and (d < far or d > longest * longest or lx * y <= ly * x or x * hy <= y * hx):
            out.append(last)
            ax, ay = last
            x, y, far = q[0] - ax, q[1] - ay, 0.0
            d = x * x + y * y
        if d > tol * tol:
            m = math.sqrt(d - tol * tol)    # the two tangents to the circle of radius tol around q
            a, b, e, f = x * m + y * tol, y * m - x * tol, x * m - y * tol, y * m + x * tol
            if not far or lx * b > ly * a:
                lx, ly = a, b
            if not far or e * hy > f * hx:
                hx, hy = e, f
            far = d
        last = q
    out.append(last)
    return out


def place(layers, page, tf):
    """Put the drawing (page size `page`) onto the paper with transform `tf` (see preset). Returns new
    layers with moved and thinned paths; a layer placed the same way again keeps its path list."""
    pw, ph = page
    s, dx, dy, rot = tf["scale"], tf["x"], tf["y"], tf["rot"]
    c, sn = _cos_sin(rot)
    bw, bh = rotated_size(page, rot)
    # about the page centre, then the turned page's box to 0/0, scale, shift: one sum per axis
    ox, oy = (bw - pw * c + ph * sn) / 2 * s + dx, (bh - pw * sn - ph * c) / 2 * s + dy
    c, sn = c * s, sn * s
    out = []
    for lyr in layers:
        paths, last = lyr.paths, lyr.placed     # one read each: requests run in threads
        key = page, (s, dx, dy, rot), paths
        if not last or last[0] != key:
            # thinned before they move: turned or shifted, the drawing keeps the same points
            few = last[2] if last and last[0][1][0] == s and last[0][2] is paths else \
                [thin(p, THIN / s, THIN_LINE / s) for p in paths]
            lyr.placed = last = key, [[(x * c - y * sn + ox, x * sn + y * c + oy) for x, y in p] for p in few], few
        new = Layer(lyr.name, last[1], lyr.pause, lyr.skip, lyr.number)
        new.enabled = lyr.enabled
        out.append(new)
    return out


def bbox(layers):
    """(x0, y0, x1, y1) of all paths in layers that can be plotted (not % layers), or None."""
    paths = [p for lyr in layers if not lyr.skip for p in lyr.paths if p]
    return _box(paths) if paths else None


def align(tf, box, paper, h=None, v=None, margin=0.0):
    """Shift tf so the drawing's box sits left/center/right (h) and top/middle/bottom (v)
    on the paper, `margin` mm inside its edges. None leaves that axis alone."""
    x0, y0, x1, y1 = box
    tw, th = paper
    tf = dict(tf)
    if h:
        tf["x"] += {"left": margin - x0, "center": (tw - x1 - x0) / 2, "right": tw - margin - x1}[h]
    if v:
        tf["y"] += {"top": margin - y0, "middle": (th - y1 - y0) / 2, "bottom": th - margin - y1}[v]
    return tf


def path_length(p):
    return sum(math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]) for i in range(1, len(p)))


def _travel(paths, start):
    """Pen-up distance from start through the paths in order."""
    d = 0.0
    for p in paths:
        d += math.dist(start, p[0])
        start = p[-1]
    return d


def sort_paths(paths, start=(0.0, 0.0)):
    """Order for less pen-up travel: always on to the nearest free path end, drawing a path
    backwards when its end is nearer. The given order comes back if that is not longer."""
    todo = [p for p in paths if p]
    if len(todo) < 2:
        return paths
    ends = [(p[0], p[-1]) for p in todo]
    xs, ys = [e[0] for pair in ends for e in pair], [e[1] for pair in ends for e in pair]
    # ponytail: nearest neighbour on a grid of about one path per cell; slow only if thousands of paths
    # start at the same point. 2-opt on top if the travel left over ever matters.
    cell = max(max(xs) - min(xs), max(ys) - min(ys)) / math.sqrt(len(todo)) or 1.0
    key = lambda pt: (int(pt[0] // cell), int(pt[1] // cell))
    grid = {}
    for i, pair in enumerate(ends):
        for e in (0, 1):
            grid.setdefault(key(pair[e]), set()).add((i, e))
    best = min((math.dist(start, pair[e]), i, e) for i, pair in enumerate(ends) for e in (0, 1))
    out = []
    while True:
        _d, i, e = best
        for k in (0, 1):
            grid[key(ends[i][k])].discard((i, k))
        out.append(todo[i][::-1] if e else todo[i])
        if len(out) == len(todo):
            break
        pos, best, r = out[-1][-1], None, 0
        cx, cy = key(pos)
        while best is None or best[0] > (r - 1) * cell:     # cells r steps away are at least r - 1 cells off
            for x in range(cx - r, cx + r + 1):
                for y in range(cy - r, cy + r + 1) if abs(x - cx) == r else (cy - r, cy + r):
                    for i, e in grid.get((x, y), ()):
                        c = (math.dist(pos, ends[i][e]), i, e)
                        if best is None or c < best:
                            best = c
            r += 1
    return out if _travel(out, start) < _travel(todo, start) else paths


def sort_layers(layers, on):
    """Sort the paths within each layer, or put them back in document order. The layers keep their
    order; each one starts where the one before it ends. Sorted once per layer, see sort_gain()."""
    pos = (0.0, 0.0)
    for lyr in layers:
        if lyr.sorted is None:
            lyr.sorted = sort_paths(lyr.source, pos)
        if lyr.sorted and lyr.sorted[-1] and not lyr.skip:
            pos = lyr.sorted[-1][-1]
        lyr.paths = lyr.sorted if on else lyr.source


def join_paths(paths, gap):
    """Paths whose start is at most gap mm from the end of the one before become one path with it, so the
    pen stays down. The order and the direction stay; the bridge is a straight line."""
    out = []
    for p in paths:
        if p and out and out[-1] and math.dist(out[-1][-1], p[0]) <= gap + 1e-9:
            out[-1].extend(p[1:] if p[0] == out[-1][-1] else p)
        else:
            out.append(list(p))     # a copy: the paths given stay as they are
    return out


def sort_gain(layers):
    """Pen-up travel through the enabled layers in document order and sorted, in mm of the drawing."""
    on = [lyr for lyr in layers if lyr.enabled]
    return [_travel([p for lyr in on for p in getattr(lyr, k) or [] if p], (0.0, 0.0)) for k in ("source", "sorted")]


def estimate(strokes, profile, pen_s, start=(0.0, 0.0)):
    """Plot time in seconds as the moves are sent, without acceleration or serial overhead:
    {"draw", "travel", "pen", "total"}. strokes as for Plotter.plot_strokes; travel runs from start
    through the strokes in order and back to the origin, every stroke has a pen down and a pen up.
    idraw_web.html computes the same in estimate(); test_idraw_e2e compares the two."""
    draw = travel = 0.0
    x, y = start
    for pts, feed, _z, _layer in strokes:
        travel += math.hypot(pts[0][0] - x, pts[0][1] - y)
        draw += path_length(pts) / (feed or profile["feed_draw"])
        x, y = pts[-1]
    travel += math.hypot(x, y)
    t = {"draw": draw * 60, "travel": travel / profile["feed_travel"] * 60, "pen": 2 * pen_s * len(strokes)}
    t["total"] = t["draw"] + t["travel"] + t["pen"]
    return t


def circle(cx, cy, r, n=72):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
            for i in range(n + 1)]


# ---------------------------------------------------------------- Test patterns
#
# Each function takes the origin (ox, oy) in document mm and returns strokes as
# (points, feed_or_None, z_down_or_None). None = value from the profile. New tests:
# write a function and register it in TESTS; the UI builds the buttons from it.

SPEED_TEST_FEEDS = (1000, 2000, 3000, 4000, 6000, 8000)


def test_line_width(ox, oy):
    """After Piter Pasma: spacing grows from 0 to 5 mm over 50 mm, single and double pass.

    Reading: measure where the double lines stop touching, divide by 10 = real line width.
    """
    strokes = []
    for block, passes in ((0, 1), (60, 2)):
        for i in range(11):
            x0 = ox + block
            p = [(x0, oy + i * 0.0), (x0 + 50, oy + i * 5.0)]
            for _ in range(passes):
                strokes.append((p, None, None))
    return strokes


def test_speed(ox, oy):
    """Six rows of zigzag plus a circle at 1000 to 8000 mm/min (see the run_test log)."""
    strokes = []
    for row, feed in enumerate(SPEED_TEST_FEEDS):
        y = oy + row * 14
        zig = [(ox + i * 5, y + (6 if i % 2 else 0)) for i in range(13)]
        strokes.append((zig, feed, None))
        strokes.append((circle(ox + 75, y + 3, 4), feed, None))
    return strokes


def test_accuracy(ox, oy):
    """Square with diagonals and circle, each drawn twice in opposite directions; star; mm rulers.

    Offset between the two contours shows belt play. Star lines missing the center show
    backlash per direction. Rulers check the scaling (steps/mm) per axis.
    """
    s = 100
    sq = [(ox, oy), (ox + s, oy), (ox + s, oy + s), (ox, oy + s), (ox, oy)]
    strokes = [(sq, None, None), (list(reversed(sq)), None, None),
               ([(ox, oy), (ox + s, oy + s)], None, None), ([(ox + s, oy), (ox, oy + s)], None, None),
               (circle(ox + s / 2, oy + s / 2, s / 2), None, None),
               (list(reversed(circle(ox + s / 2, oy + s / 2, s / 2))), None, None)]
    cx, cy = ox + s + 60, oy + 50
    for k in range(8):
        a = math.pi * k / 4
        strokes.append(([(cx + 40 * math.cos(a), cy + 40 * math.sin(a)), (cx, cy)], None, None))
    ry = oy + s + 15
    strokes.append(([(ox, ry), (ox + s, ry)], None, None))
    strokes.append(([(ox - 15, oy), (ox - 15, oy + s)], None, None))
    for i in range(0, s + 1, 1):
        t = 4 if i % 10 == 0 else (2.5 if i % 5 == 0 else 1.5)
        strokes.append(([(ox + i, ry), (ox + i, ry + t)], None, None))
        strokes.append(([(ox - 15, oy + i), (ox - 15 - t, oy + i)], None, None))
    return strokes


def test_pen_height(ox, oy, z_from=3.0, z_to=6.5):
    """Short lines with Z from z_from to z_to in 0.5 mm steps, one row per height."""
    strokes = []
    z = z_from
    row = 0
    while z <= z_to + 1e-9:
        strokes.append(([(ox, oy + row * 6), (ox + 40, oy + row * 6)], None, round(z, 2)))
        z += 0.5
        row += 1
    return strokes


TESTS = {
    "Line width": test_line_width, "Speed": test_speed,
    "Accuracy": test_accuracy, "Pen height": test_pen_height,
}


# ---------------------------------------------------------------- Plotter

class Plotter:
    """State and commands for one plotter. Events go to self.events.

    Event protocol (queue.Queue of tuples (kind, data)):
      ("log", text)            line for the log (sent commands, hints)
      ("state", None)          state changed: status, x, y, z_up, profile, ...
      ("progress", dict)       i (finished strokes), n, done/total (mm), eta (s left in this run, None at its start and end)
      ("pause", layer_name)    plot is waiting before this layer, or after pause() (None); UI calls resume() or stop()
      ("timing", dict)         after a finished plot: seconds (without pauses), estimate (s), sim
      ("done", "finished"|"stopped")
      ("error", text)          exception in the worker; status is then "error"

    State (read only; write through methods):
      x, y (document mm), z_up (True/False/None unknown), status, homed, origin_set,
      bounds_known, machine_origin (home corner in current document mm, for the travel
      preview), motors_free, profile (dict like DEFAULT_PROFILE).
    """

    def __init__(self):
        self.events = queue.Queue()
        self.transport = None
        self.models = {m: size + (dialect(m),) for m, size in MODELS.items()}      # the server adds the user's own
        self.model = "iDraw A4"     # default for new users; most owners have the small model
        self.x = 0.0
        self.y = 0.0
        self.z_up = None            # None = unknown (after connecting)
        self.z = None               # the height sent last, None = unknown
        self.homed = False
        self.origin_set = False
        self.bounds_known = False   # False after aligning by hand
        self.machine_origin = (0.0, 0.0)  # home corner in current document mm
        self.motors_free = False
        self._undo = set()          # G90 and G21, to send before the next move after a G91 or G20 typed by hand
        self.status = "disconnected"  # disconnected, ready, moving, plotting, paused, error
        self.testing = False        # what is or was plotted last, a test or a single path, does not count as progress
        self.profile = dict(DEFAULT_PROFILE)
        self._stop = threading.Event()
        self._waiting = queue.SimpleQueue()     # what a waiting plot does: pen commands, see aside(); None = goes on
        self._pause = threading.Event()     # pause asked for, taken after the current path
        self._worker = None

    # --- events
    def emit(self, kind, data=None):
        self.events.put((kind, data))

    def log(self, text):
        self.emit("log", text)

    def _set_status(self, status):
        self.status = status
        self.emit("state", None)

    # --- connection
    @property
    def connected(self):
        return self.transport is not None

    @property
    def dialect(self):
        return self.models[self.model][2]

    @property
    def pen_seconds(self):
        return PEN_SECONDS.get(self.dialect, Z_SECONDS)

    def connect(self, transport):
        """Raises an exception if the port cannot be opened, nothing answers there or the wrong board (OtherBoard);
        then nothing is connected and the port is closed."""
        try:
            version = transport.open()
            board = board_dialect(version)
            if board not in (None, self.dialect):
                raise OtherBoard("The board at %s belongs to %s, the chosen model is %s." % (transport.name, KINDS[board], self.model), board)
            self.transport = transport
            self.log("Connected to %s: %s" % (transport.name, version))
            if self.model not in TESTED:
                self.log("%s has not been run on a real plotter yet: verify axis directions and the pen with small moves first." % self.model)
            if self.dialect == "ebb":
                self._send("EM,1,1")  # motors on, 16x microstepping
            else:
                self._send("G90")  # absolute coordinates, permanently
                self._send("G92 X0 Y0")     # a board that stayed on still counts from the last origin
        except Exception:
            self.transport = None
            transport.close()
            raise
        self.x, self.y = self.machine_origin = 0.0, 0.0     # where the carriage stands counts as 0/0 until Home
        self.bounds_known = False
        self._set_status("ready")
        return version

    def disconnect(self):
        w = self._worker
        if w and w.is_alive() and w is not threading.current_thread():
            self.stop()         # a running plot ends as with Stop, pen up
            w.join()            # as long as the current line takes; send() gives up on a board that is silent
        transport, self.transport = self.transport, None
        if transport:
            transport.close()
        self.homed = self.origin_set = False
        self.z_up = self.z = None
        self._set_status("disconnected")

    # --- low level: the only places that produce G-code
    def _send(self, line, seconds=0.0, timeout=None):
        resp = self.transport.send(line, seconds, timeout=timeout)
        self.log("> %s   %s" % (line, resp if resp != "ok" else ""))
        return resp

    def _feed(self):
        return self.profile["feed_travel"] if self.z_up else self.profile["feed_draw"]

    def _turn(self, a, b):
        """Document to machine axes and back. The axis mapping lives here: X = -y, Y = -x on an iDraw, as in the original."""
        return (-b, -a) if self.dialect == "drawcore" else (a, b)

    def _absolute(self):
        for line in sorted(self._undo):
            self._send(line)
        self._undo = set()

    def _move_abs(self, x, y, feed=None):
        """Move to document (x, y) mm."""
        feed = feed or self._feed()
        dist = math.hypot(x - self.x, y - self.y)
        if dist < 0.005:
            return
        seconds = dist / feed * 60
        if self.dialect == "ebb":
            # ponytail: mixed axes as in the AxiDraw code (a = x + y, b = x - y); signs unverified
            # difference of absolute steps: rounding each move alone would add up over a plot
            steps = lambda mm: round(mm * EBB_STEPS_PER_MM)
            a = steps(x + y) - steps(self.x + self.y)
            b = steps(x - y) - steps(self.x - self.y)
            self._send("SM,%d,%d,%d" % (max(1, round(seconds * 1000)), a, b), seconds=seconds)
        else:
            self._absolute()
            self._send("G1 X%.3f Y%.3f F%d" % (*self._turn(x, y), feed), seconds=seconds)
        self.x, self.y = x, y
        self.emit("state", None)

    def _z(self, z_mm):
        self.z = None               # until the board has taken it
        if self.dialect == "ebb":
            pct = min(100.0, max(0.0, z_mm))
            val = round(EBB_SERVO_MIN + (EBB_SERVO_MAX - EBB_SERVO_MIN) * pct / 100)
            self._send("SC,5,%d" % val)         # the "pen down" servo position is reused for every height
            # with the time: without it the next move starts while the servo is still on its way
            self._send("SP,0,%d" % (PEN_SECONDS["ebb"] * 1000), seconds=PEN_SECONDS["ebb"])
        else:
            self._absolute()
            self._send("G1 Z%.2f F%d" % (z_mm, Z_RATE), seconds=Z_SECONDS)
        self.z = z_mm

    # --- commands (blocking; call from the UI through start() on the worker thread)
    def home(self, corner=(0.0, 0.0)):
        """Homing, then move to the home corner and declare it to be this spot of the document, else the origin."""
        self._set_status("moving")
        if self.dialect == "ebb":
            # no home switches: wherever the carriage stands now is the home corner
            self.pen_up()
            self._send("EM,1,1")
            self.log("AxiDraw has no home switches: the current position is taken as the home corner.")
        else:
            self._send("$H", seconds=3.0, timeout=120)   # homing an A1 takes a while
            if self.dialect == "drawcore":
                # ponytail: homing sequence taken from the original (manual_cmd machine_origin):
                # $H, then a relative move of y_bounds along machine X. Verify orientation and
                # sign on the device and correct here.
                self._absolute()
                my = self.models[self.model][1]
                if self.model == "iDraw A4":
                    my -= 5     # the original moves 5 mm less on this model
                self._send("G91")
                self._send("G1 X%.1f Y0 F5000" % my, seconds=my / 5000 * 60)
                self._send("G90")
            self._send("G92 X%.7g Y%.7g" % tuple(round(v, 3) + 0 for v in self._turn(*corner)))     # + 0: no -0
        self.x, self.y = self.machine_origin = corner
        self.homed = True
        self.origin_set = True
        self.bounds_known = True
        self.motors_free = False
        self._set_status("ready")

    def pen_up(self):
        if self.z_up and self.z == self.profile["pen_up"]:      # up, and not at the height of another pen
            return
        self._z(self.profile["pen_up"])
        self.z_up = True
        self.emit("state", None)

    def pen_down(self, z=None):
        """Pen to the profile height, or to z (mm), e.g. for the pen height test."""
        self._z(z if z is not None else self.profile["pen_down"])
        self.z_up = False
        self.emit("state", None)

    def pen_toggle(self):
        if self.z_up:
            self.pen_down()
        else:
            self.pen_up()

    def nudge_z(self, delta):
        """Shift the current pen height by delta (mm, on an AxiDraw percent) and store it in the profile (calibration)."""
        key = "pen_up" if self.z_up else "pen_down"
        low, high = HEIGHTS[self.dialect]
        self.profile[key] = round(min(high, max(low, self.profile[key] + delta)), 2)
        self._z(self.profile[key])
        self.emit("state", None)

    def jog(self, dx, dy):
        """Relative move with the pen up, at travel speed."""
        self._set_status("moving")
        self.pen_up()
        self._move_abs(self.x + dx, self.y + dy, self.profile["feed_travel"])
        self._set_status("ready")

    def raw(self, line):
        """Send one line typed by hand (console) and mirror its effect on the tracked state,
        so position, pen and flags stay right after hand-typed commands."""
        line = line.strip()
        if not line:
            return
        self._set_status("moving")
        self._send(line)
        self._track(line)
        self._set_status("ready")

    def _track(self, line):
        """Follow a line typed by hand, so that position, pen, origin and motors stay right: G0 to G3, G90/G91, G20/G21, G92,
        $J=, $H, $1=254/255, $SLP, $RST, on an AxiDraw SM, XM and EM. What moves the carriage and does not say where to
        makes the position unknown."""
        u = re.sub(r"\(.*?\)|;.*", "", line.upper()).replace(" ", "")
        if self.dialect == "ebb":
            self._track_ebb(*u.split(","))
        elif u == "$H" and self.homed:      # at the home corner; the origin itself is unchanged
            mx, my = self.machine_origin
            self.x, self.y = mx, my + (self.models[self.model][1] if self.dialect == "drawcore" else 0)     # see home()
            self.homed = self.bounds_known = True
            self.motors_free = False
        elif u in ("$1=254", "$SLP"):
            self.motors_free = True
            self.bounds_known = False
            if u == "$SLP":
                self.homed = False
        elif u == "$1=255":
            self.motors_free = False
        elif u == "$H" or u.startswith("$RST"):
            self._lost(line)
        elif u.startswith("$J=") or u[:1] != "$":
            self._track_gcode(line, u.replace("$J=", ""), jog=u.startswith("$J="))
        self.emit("state", None)

    def _track_gcode(self, line, u, jog):
        words = [(k, float(v)) for k, v in re.findall(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))", u)]
        g, to = {v for k, v in words if k == "G"}, {k: v for k, v in words if k in "XYZ"}
        modes = set(self._undo)
        for typed, back in ((91, "G90"), (20, "G21")):
            if typed in g:
                modes.add(back)
            elif int(back[1:]) in g:
                modes.discard(back)
        if not jog:                         # there G91 and G20 are for this line only
            self._undo = modes
        to = {k: v * (25.4 if "G21" in modes else 1) for k, v in to.items()}
        at = dict(zip("XY", self._turn(self.x, self.y)))
        if g & {10, 28, 30, 38.2, 38.3, 38.4, 38.5, 53, 55, 56, 57, 58, 59, 92.1, 92.2, 92.3}:
            self._lost(line)
        elif 92 in g:                       # the new values are declared at the current spot
            x, y = self._turn(to.get("X", at["X"]), to.get("Y", at["Y"]))
            mx, my = self.machine_origin
            self.machine_origin = (mx + x - self.x, my + y - self.y)
            self.x, self.y = x, y
            if "X" in to or "Y" in to:
                self.origin_set = True
            if "Z" in to:
                self.z = None
        elif to:
            rel = "G90" in modes
            self.x, self.y = self._turn(*(to.get(k, 0) + at[k] if rel else to.get(k, at[k]) for k in "XY"))
            if "Z" in to:
                self.z = to["Z"] if not rel else None if self.z is None else self.z + to["Z"]
                self.z_up = None if self.z is None else abs(self.z - self.profile["pen_up"]) < abs(self.z - self.profile["pen_down"])

    def _track_ebb(self, name, *args):
        n = [int(a) for a in args if re.fullmatch(r"-?\d+", a)]
        if name in ("SM", "XM") and len(n) > 1:
            a, b = n[1], n[2] if len(n) > 2 else 0
            if name == "XM":                # its two distances are along x and y
                a, b = a + b, a - b
            self.x += (a + b) / 2 / EBB_STEPS_PER_MM
            self.y += (a - b) / 2 / EBB_STEPS_PER_MM
        elif name == "EM" and n:            # ponytail: the coarser steps of EM,2 to EM,5 are not followed
            self.motors_free = n[0] == 0
            if self.motors_free:
                self.bounds_known = False
        elif name in ("SP", "TP", "SC", "S2"):
            self.z = self.z_up = None       # depends on what was set before
        elif name in ("HM", "LM", "LT", "L3", "T3", "TD", "TR", "ES", "R", "RB"):
            self._lost(",".join((name,) + args))

    def _lost(self, line):
        self.homed = self.origin_set = self.bounds_known = False
        self.log("Where the carriage is after %s is not known: Home before the next plot." % line)

    def goto(self, x, y):
        self._set_status("moving")
        self.pen_up()
        self._move_abs(x, y, self.profile["feed_travel"])
        self._set_status("ready")

    def set_origin(self):
        """The current position becomes document (0,0) (G92). machine_origin moves along."""
        if self.dialect != "ebb":   # EBB moves are relative anyway
            self._send("G92 X0 Y0")
        mx, my = self.machine_origin
        self.machine_origin = (mx - self.x, my - self.y)
        self.x = self.y = 0.0
        self.origin_set = True
        self.emit("state", None)

    def motors_off(self):
        """$SLP: sleep mode. A reset is needed afterwards, hence homed = False."""
        self.pen_up()
        if self.dialect == "ebb":
            self._send("EM,0,0")
            self.log("Motors off. Home before the next move.")
        else:
            self._send("$SLP")
            self.log("Motors off. Reconnect and home before the next move.")
        self.homed = False

    def release_motors(self):
        """Release the motors ($1=254, GRBL step idle delay) so the carriage can be pushed by hand.

        Afterwards the firmware position no longer matches reality. After lock_motors()
        and set_origin() the origin is defined again, but the travel bounds are unknown
        (bounds_known False).
        """
        self.pen_up()
        self._send("EM,0,0" if self.dialect == "ebb" else "$1=254")
        self.motors_free = True
        self.bounds_known = False
        self.emit("state", None)

    def lock_motors(self):
        self._send("EM,1,1" if self.dialect == "ebb" else "$1=255")
        self.motors_free = False
        self.emit("state", None)

    def frame(self, x0, y0, x1, y1):
        """Trace a rectangle with the pen up (check paper or drawing frame)."""
        self._set_status("moving")
        self.pen_up()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)):
            if self._stop.is_set():
                break
            self._move_abs(x, y)
        self._set_status("ready")

    # --- background run
    def start(self, target, *args):
        """Run target(*args) on the worker thread; exceptions are reported as events."""
        if self._worker and self._worker.is_alive():
            self.log("An operation is already running.")
            return
        self._stop.clear()
        self._pause.clear()

        def run():
            try:
                target(*args)
            except Exception as err:    # report to the UI, do not crash
                if not self.transport:
                    return              # disconnect() during the command
                self.emit("error", str(err))
                if not isinstance(err, LinkLost) and self.status in ("plotting", "paused") and not self.z_up:
                    try:
                        self.pen_up()   # do not leave the pen on the paper
                    except Exception as err2:
                        self.z_up = None
                        err = err2
                if isinstance(err, LinkLost):   # board gone: drop the connection, the UI shows it
                    self.disconnect()
                else:
                    self._set_status("error")
        self._worker = threading.Thread(target=run, daemon=True)
        self._worker.start()

    def stop(self):
        """Takes effect after the current G-code line (no feed hold, see module docstring)."""
        self._stop.set()
        self._waiting.put(None)

    def pause(self):
        """The plot waits after the current path with the pen up, until resume() or stop()."""
        self._pause.set()
        self.emit("state", None)

    @property
    def pausing(self):
        """Pause asked for, but the current path is still being drawn."""
        return self._pause.is_set() and self.status == "plotting"

    def resume(self):
        self._waiting.put(None)

    def aside(self, target, *args):
        """Run a pen command while the plot waits, on its thread and in turn with resume(): the plot goes on after it, and
        lifts the pen first."""
        self._waiting.put(lambda: target(*args))

    @property
    def busy(self):
        w = self._worker
        if w and w.is_alive() and self.status in ("ready", "error", "disconnected"):
            w.join(0.5)     # the worker reported its final status; let it exit before answering
        return bool(w and w.is_alive())

    def plot_strokes(self, strokes, layer_pauses=None, finish_home=True, start=0, end=None, test=False, counts=True):
        """Plot strokes in order.

        strokes: [(points, feed|None, z_down|None, layer_index)]
        layer_pauses: {layer_index: layer_name}; before the first stroke of such a layer
                      ("pause", name) is emitted and the run waits for resume().
        finish_home: move to the origin at the end (not for tests).
        test: a test stroke or pattern. No progress, timing and done events: they tell about the drawing, and where
              its plot was stopped has to stay known.
        start: first stroke index; strokes before it count as done (resume after a stop,
               or replot from an earlier path when the pen ran dry).
        end: stop before this stroke index (start + 1 plots one path); None = to the last. Such a part, a line drawn
             once more, does not change how far the plot is: no progress events either.
        counts: False for a run that does not change it for another reason.
        """
        self.testing = test or end is not None or not counts
        silent = lambda kind, data: None
        tell, count = silent if test else self.emit, silent if self.testing else self.emit
        layer_pauses = layer_pauses or {}
        start = max(0, min(start, len(strokes)))
        end = len(strokes) if end is None else max(start, min(end, len(strokes)))
        lengths = [path_length(s[0]) for s in strokes]
        total, done = sum(lengths), sum(lengths[:start])
        # the time left: what this run still has to draw and to travel, in mm, and its pen moves, all counted down path by path.
        # ponytail: a feed rate of its own, as in the test patterns, is not looked at
        run = strokes[start:end]
        spots = [(self.x, self.y)] + [s[0][-1] for s in run]
        ways = [math.dist(a, s[0][0]) for a, s in zip(spots, run)]
        left = [sum(lengths[start:end]), sum(ways) + finish_home * math.hypot(*spots[-1]), 2 * len(run)]

        def seconds(draw, travel, lifts):           # with the profile of now, a pause may have brought another
            return (draw / self.profile["feed_draw"] + travel / self.profile["feed_travel"]) * 60 + lifts * self.pen_seconds
        computed = 0.0                              # the part done; how much longer it really took, the rest will take, too
        t0 = time.time()
        paused = 0.0                    # seconds waiting in layer pauses, left out of the timing
        x0, y0 = self.x, self.y
        self._set_status("plotting")
        count("progress", {"i": start, "n": len(strokes), "done": done, "total": total, "eta": None})
        seen_layers = set(s[3] for s in strokes[:start])   # no pause for a layer already begun
        for i, (pts, feed, z_down, layer_idx) in enumerate(strokes):
            if i < start:
                continue
            if i >= end:
                break
            if self._stop.is_set():
                break
            layer_pause = layer_idx in layer_pauses and layer_idx not in seen_layers
            if layer_pause or self._pause.is_set():
                self.pen_up()
                self._waiting = queue.SimpleQueue()     # without what came too early
                self._pause.clear()     # asked for right before a layer pause: one pause is enough
                self.emit("pause", layer_pauses[layer_idx] if layer_pause else None)
                self._set_status("paused")
                tp = time.time()
                while not self._stop.is_set():  # also a stop that came before the queue was new
                    todo = self._waiting.get()
                    if todo is None:
                        break
                    todo()
                paused += time.time() - tp
                if self._stop.is_set():
                    break
                self._set_status("plotting")
            seen_layers.add(layer_idx)
            self.pen_up()
            self._move_abs(pts[0][0], pts[0][1], self.profile["feed_travel"])
            if self._stop.is_set():
                break
            self.pen_down(z_down)
            f = feed or self.profile["feed_draw"]
            cut = True
            for x, y in pts[1:]:
                if self._stop.is_set():
                    break
                self._move_abs(x, y, f)
            else:
                cut = False
            self.pen_up()
            if cut:
                break       # not counted: resume draws the interrupted path again from its start
            done += lengths[i]
            one = lengths[i], ways[i - start], 2
            left = [a - b for a, b in zip(left, one)]
            computed += seconds(*one)
            eta = (time.time() - t0 - paused) / computed * seconds(*left) if i + 1 < end else None
            count("progress", {"i": i + 1, "n": len(strokes), "done": done, "total": total, "eta": eta})
        stopped = self._stop.is_set()
        self.pen_up()
        if finish_home and not stopped:
            self._move_abs(0, 0, self.profile["feed_travel"])
        self._set_status("ready")
        if not stopped:   # measured against the estimate; the server keeps the ratio per model (time factor)
            est = estimate(strokes[start:end], self.profile, self.pen_seconds, (x0, y0))["total"]
            tell("timing", {"seconds": time.time() - t0 - paused, "estimate": est,
                            "sim": isinstance(self.transport, SimTransport)})
        tell("done", "stopped" if stopped else "finished")

    def strokes_from_layers(self, layers, first=0):
        """Layer list -> (strokes, layer_pauses) for plot_strokes. Enabled layers only; first: index of the first one."""
        strokes, pauses = [], {}
        for idx, lyr in enumerate(layers, first):
            if not lyr.enabled:
                continue
            if lyr.pause:
                pauses[idx] = lyr.name
            for p in lyr.paths:
                if len(p) >= 2:
                    strokes.append((p, None, None, idx))
        return strokes, pauses

    def run_test(self, name):
        """Draw a test pattern from TESTS at the current position."""
        strokes = [(p, f, z, 0) for p, f, z in TESTS[name](self.x, self.y)]
        self.log("Test \"%s\" at (%.1f, %.1f)" % (name, self.x, self.y))
        if name == "Speed":
            for row, feed in enumerate(SPEED_TEST_FEEDS):
                self.log("  row %d: %d mm/min" % (row + 1, feed))
        if name == "Pen height":
            self.log("  rows from the top: Z 3.0, 3.5, 4.0 ... 6.5 mm")
        self.plot_strokes(strokes, finish_home=False, test=True)

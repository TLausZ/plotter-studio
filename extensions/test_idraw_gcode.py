"""G-code and fault tests: python3 test_idraw_gcode.py (no device, no browser).

Replay: a small machine model reads the lines the Plotter sends, knows nothing of the Plotter's
own state, and must have drawn exactly the paths on the board, past every point of the file: every
test drawing, placements, turns, sorting, all three command sets.
Faults: a board behind a fake serial port with GRBL's planner buffer that answers late, with an
error, not at all, or loses its cable; and Stop at random moments followed by Resume.
"""
import base64
import collections
import glob
import itertools
import math
import os
import random
import re
import tempfile
import threading
import time
import types

import idraw_core as core
import idraw_server
from test_idraw_core import distance

HERE = os.path.dirname(os.path.abspath(__file__))
SLACK = core.REPLY_SLACK
NEAR = 0.02      # mm


# ---------------------------------------------------------------- replay

class Machine(core.SimTransport):
    """Follows the sent lines like the firmware. pos: document mm from the origin set by G92."""

    def __init__(self, dialect, pen_mid):
        super().__init__()
        self.dialect, self.pen_mid = dialect, pen_mid
        self.a = self.b = 0             # EBB motor steps
        self.servo = None
        self.at = {"X": 0.0, "Y": 0.0}  # work coordinates
        self.zero = {"X": 0.0, "Y": 0.0}    # where their zero is, seen from the end switches
        self.rel, self.down = False, None
        self.drawn, self.moves = [], []  # polylines with the pen down; (down, x, y, feed)

    def pos(self):
        if self.dialect == "ebb":
            return (self.a + self.b) / 2 / 80, (self.a - self.b) / 2 / 80
        return self.turned(self.at)

    def turned(self, at):
        return (-at["Y"], -at["X"]) if self.dialect == "drawcore" else (at["X"], at["Y"])

    def on_table(self):
        """What was drawn, seen from the end switches; on an AxiDraw from where the carriage stood at first."""
        x0, y0 = self.turned(self.zero)
        return [[(x + x0, y + y0) for x, y in line] for line in self.drawn]

    def pen(self, down):
        if down and not self.down:
            self.drawn.append([self.pos()])
        self.down = down

    def moved(self, feed):
        assert self.down is not None, "moves before the pen height is known"
        self.moves.append((self.down,) + self.pos() + (feed,))
        if self.down:
            self.drawn[-1].append(self.pos())

    def send(self, line, seconds=0.0, timeout=None):
        if self.dialect == "ebb":
            w = line.split(",")
            if w[0] == "SM":
                before = self.pos()
                self.a, self.b = self.a + int(w[2]), self.b + int(w[3])
                self.moved(math.dist(before, self.pos()) / int(w[1]) * 60000)
            elif w[0] == "SC":
                self.servo = (int(w[2]) - core.EBB_SERVO_MIN) / (core.EBB_SERVO_MAX - core.EBB_SERVO_MIN) * 100
            elif w[0] == "SP":
                self.pen(self.servo < self.pen_mid)     # servo percent: higher is up
            else:
                assert w[0] == "EM", line
            return "OK"
        if line == "$H":
            self.at = {k: -self.zero[k] for k in "XY"}
            return "ok"
        if line in ("$1=254", "$1=255"):    # motors free and held
            return "ok"
        words = re.findall(r"([A-Z])(-?\d+(?:\.\d+)?)", line)
        assert "".join(a + b for a, b in words) == line.replace(" ", ""), "not G-code: " + line
        w = {k: float(v) for k, v in words}
        assert w["G"] in (1, 90, 91, 92), line
        if w["G"] in (90, 91):
            self.rel = w["G"] == 91
        elif w["G"] == 92:
            for k in "XY":
                self.zero[k] += self.at[k] - w[k]
                self.at[k] = w[k]
        elif "Z" in w:
            self.pen(w["Z"] > self.pen_mid)
        else:
            assert w["F"] > 0, line
            for k in "XY":
                self.at[k] = w[k] + (self.at[k] if self.rel else 0)
            if self.down is not None or not self.rel:   # the homing dance comes before the first pen move
                self.moved(w["F"])
        return "ok"


def on_paper(session):
    """The paths with every point of the file, put on the paper without the help of place()."""
    tf, (pw, ph) = session.cur_tf(), session.page
    c, s = math.cos(math.radians(tf["rot"])), math.sin(math.radians(tf["rot"]))
    bw, bh = abs(pw * c) + abs(ph * s), abs(pw * s) + abs(ph * c)

    def put(x, y):                                      # turned about the centre, its box to 0/0, scaled, shifted
        x, y = x - pw / 2, y - ph / 2
        return (bw / 2 + x * c - y * s) * tf["scale"] + tf["x"], (bh / 2 + x * s + y * c) * tf["scale"] + tf["y"]
    return [[put(x, y) for x, y in p] for l in session.layers if l.enabled for p in l.paths if len(p) > 1]


def over(session):
    """The program ends, as at the end of main()."""
    written = threading.Event()
    session.plotter.emit("end", written)
    assert written.wait(10)


def replay(session, model):
    """Plot what the session shows; compare the machine's drawing with the board's paths."""
    p = session.plotter = core.Plotter()
    p.model = model
    if p.dialect == "ebb":
        p.profile = dict(core.EBB_PROFILE)
    m = Machine(p.dialect, (p.profile["pen_up"] + p.profile["pen_down"]) / 2)
    p.connect(m)
    p.home()
    strokes, _ = p.strokes_from_layers(session.placed())
    p.plot_strokes(strokes)
    name = "%s, %s" % (session.svg_name, model)
    want = [s[0] for s in strokes]
    assert len(m.drawn) == len(want), (name, len(m.drawn), len(want))
    for i, (got, pts) in enumerate(zip(m.drawn, want)):
        corners = [pts[0]]                              # the only thing left out: steps under 0.005 mm
        for pt in pts[1:]:
            if math.dist(pt, corners[-1]) >= 0.005:
                corners.append(pt)
        assert len(got) == len(corners), "%s: path %d has %d points, not %d" % (name, i + 1, len(got), len(corners))
        off = max(map(math.dist, got, corners))
        assert off <= NEAR, "%s: path %d is off by %.3f mm" % (name, i + 1, off)
    if p.dialect != "ebb":                              # its steps of 1/80 mm come on top
        for i, (got, pts) in enumerate(zip(m.drawn, on_paper(session))):
            assert math.dist(got[0], pts[0]) <= NEAR and math.dist(got[-1], pts[-1]) <= NEAR, (name, i + 1)
            lines = iter(zip(got, got[1:] or got))
            line = next(lines)
            for pt in pts:                              # along the path: past one point after the other
                while line and distance(pt, *line) > NEAR:
                    line = next(lines, None)
                assert line, "%s: path %d misses the point %s of the file" % (name, i + 1, pt)
    assert m.down is False and math.hypot(*m.pos()) < 0.02, (name, m.pos())
    if p.dialect != "ebb":                              # EBB rounds short moves to whole ms and steps
        for down, _x, _y, feed in m.moves:
            assert feed == p.profile["feed_draw" if down else "feed_travel"], (name, down, feed)
    return m


def test_replay():
    s = idraw_server.Session(sim=True)
    drawings = [os.path.join(HERE, "idraw_demo.svg")] + sorted(glob.glob(os.path.join(HERE, "tests", "*.svg")))
    models = ("iDraw A1", "GRBL plotter A1", "AxiDraw SE/A1")
    for path in drawings:
        s.load_svg(path)
        assert s.layers and not s.svg_error, (path, s.svg_error)
        big = sum(len(l.paths) for l in s.layers) > 5000
        s.paper = max(core.PAPER_FORMATS["A3"], s.page, key=lambda wh: wh[0] * wh[1])
        for mode, rot, sort in (("1:1", 0, False), ("fit", 90, True)) if big else \
                (("1:1", 0, False), ("center", 180, True), ("fit", 90, False), ("fit", 45, True)):
            core.sort_layers(s.layers, sort)
            s.placement, s.tf = mode, core.preset(mode, s.page, s.paper, rot)
            for model in models:
                m = replay(s, model)
                if mode == "fit":                       # inside the sheet, so inside the machine
                    assert all(-0.02 <= x <= s.paper[0] + 0.02 and -0.02 <= y <= s.paper[1] + 0.02
                               for _d, x, y, _f in m.moves), (s.svg_name, model)


# ---------------------------------------------------------------- faults

class Board:
    """pyserial stand-in: GRBL with a planner buffer. A line is answered once it fits into the
    buffer, not once it is done. fault: {number of the G1 line: "error"|"ALARM"|"silent"|"cable"}.
    grbl: a plain GRBL 1.1 instead of a DrawCore; what it says is from its interface.md."""
    PLANNER = 15
    timeout = property(lambda self: 0.02, lambda self, _seconds: None)      # open() asks for a whole second

    def __init__(self, fault=None, grbl=False):
        self.fault, self.grbl = fault or {}, grbl
        self.queue = collections.deque()    # end times of the buffered moves
        self.out, self.lines, self.n = collections.deque(), [], 0
        self.x = self.y = self.z = 0.0
        self.closed = self.alarm = False

    def write(self, data):
        if self.closed:
            raise OSError("port closed")
        line = data.decode().strip()
        self.lines.append(line)
        now, t = time.time(), 0.0
        reply = b"ok\r\n"
        w = {k: float(v) for k, v in re.findall(r"([XYZF])(-?[\d.]+)", line)}
        if line == "?":
            self.out.append((now, b"<Alarm>\r\n" if self.alarm else b"<Idle>\r\n"))
        elif line == "v":
            reply = b"DrawCore V2.31\r\n" if not self.grbl else b"error:9\r\n" if self.alarm else b"error:2\r\n"
        elif line in ("$I", "$$"):
            for text in ("[VER:1.1h.20190830:]", "[OPT:V,15,128]") if line == "$I" else ("$0=10", "$1=25", "$132=200.000"):
                self.out.append((now, text.encode() + b"\r\n"))
        elif self.alarm and line != "$X":
            reply = b"error:9\r\n"
        elif line == "$X":
            self.alarm = False
            self.out.append((now, b"[MSG:Caution: Unlocked]\r\n"))
        elif line.startswith("G1"):
            self.n += 1
            f = self.fault.get(self.n)
            if f == "cable":
                self.closed = True
                raise OSError("device disconnected")
            if f == "silent":
                return
            if f == "error":
                reply = b"error:33\r\n"
            elif f == "ALARM":
                reply, self.alarm = b"ALARM:1\r\n", True
            else:
                x, y, z = w.get("X", self.x), w.get("Y", self.y), w.get("Z", self.z)
                dur = math.dist((x, y, z), (self.x, self.y, self.z)) / w["F"] * 60
                self.x, self.y, self.z = x, y, z
                while self.queue and self.queue[0] <= now:
                    self.queue.popleft()
                if len(self.queue) >= self.PLANNER:
                    t = self.queue.popleft() - now      # waits for the oldest move to end
                self.queue.append(max(now + t, self.queue[-1] if self.queue else 0) + dur)
        self.out.append((now + t, reply))

    def readline(self):
        if self.closed:
            raise OSError("port closed")
        end = time.time() + self.timeout
        while time.time() < end:
            if self.out and self.out[0][0] <= time.time():
                return self.out.popleft()[1]
            time.sleep(0.0005)
        return b""

    def reset_input_buffer(self):
        self.out.clear()

    def close(self):
        self.closed = True


def serial_plotter(board):
    t = core.SerialTransport("fake")
    t.ser = board
    t.open = lambda: "DrawCore V2.31"       # the port is open already
    p = core.Plotter()
    p.model = "iDraw A1"
    p.connect(t)
    p.origin_set = True
    return p


def finish(p, limit=10):
    p._worker.join(limit)
    assert not p._worker.is_alive(), "hangs"
    ev = []
    while not p.events.empty():
        ev.append(p.events.get())
    return ev


def paths(n, points=3):
    return [([(10 + j, 10 + i) for j in range(points)], None, None, 0) for i in range(n)]


def test_open_stays_in_step():
    """Some questions are answered with several lines; none of them must be taken for the answer to the next
    command, or every error is blamed on the wrong line."""
    for grbl, alarm in ((False, False), (False, True), (True, False), (True, True)):
        board = Board(grbl=grbl)
        board.alarm = alarm
        class Serial:
            Serial = staticmethod(lambda: board)
        board.open = lambda: None
        keep, core._import_serial = core._import_serial, lambda: Serial
        try:
            t = core.SerialTransport("fake")
            assert core.board_dialect(t.open()) == ("grbl" if grbl else "drawcore")
        finally:
            core._import_serial = keep
        assert not board.alarm
        assert t.send("$$") == "$0=10\n$1=25\n$132=200.000" and t.send("G90") == "ok"
        assert t.send("v").startswith("DrawCore") if not grbl else t.send("?") == "<Idle>"
        board.fault = {1: "error"}
        try:
            t.send("G1 X1 Y1 F1000")
            raise AssertionError("the error went unnoticed")
        except IOError as err:
            assert "error:33" in str(err), err


def test_long_move_in_the_buffer():
    """A long slow line followed by many short ones: the reply that waits for the long one is
    late, but the link is fine."""
    core.REPLY_SLACK = 0.1
    p = serial_plotter(Board())
    p.profile.update(feed_draw=60000, feed_travel=60000)
    long = ([(0, 0), (500, 0)], 30000, None, 0)                 # 1 s
    p.start(p.plot_strokes, [long] + paths(1, 40))
    ev = finish(p)
    assert ("done", "finished") in ev and p.connected, [e for e in ev if e[0] in ("error", "done")]


def test_bad_replies():
    """error or ALARM on a line: the plot ends, says so, lifts the pen if the board lets it, and
    the interrupted path is the one to resume from."""
    core.REPLY_SLACK = 0.1
    for kind in ("error", "ALARM"):
        board = Board({8: kind})            # pen up, travel, down, 2 draws, up, travel, down (8), ...
        board.fault = {9: kind}             # second path, first drawn line
        p = serial_plotter(board)
        p.start(p.plot_strokes, paths(4))
        ev = finish(p)
        assert p.status == "error" and p.connected and any(k == "error" and kind in d for k, d in ev), (kind, ev[-3:])
        assert [d["i"] for k, d in ev if k == "progress"][-1] == 1, kind
        assert board.lines[-1].startswith("G1 Z0.50"), (kind, board.lines[-3:])
        assert p.z_up is (True if kind == "error" else None), (kind, p.z_up)
        if kind == "error":                 # goes on after the message
            p.start(p.plot_strokes, paths(4), None, True, 1)
            assert ("done", "finished") in finish(p) and p.status == "ready"


def test_link_faults():
    """Cable pulled or board silent at any line: an error, disconnected, nothing hangs."""
    core.REPLY_SLACK = 0.05
    for kind in ("cable", "silent"):
        for n in range(1, 12):
            p = serial_plotter(Board({n: kind}))
            p.start(p.plot_strokes, paths(4))
            ev = finish(p)
            assert p.status == "disconnected" and not p.connected and not p.busy, (kind, n, p.status)
            assert len([1 for k, _ in ev if k == "error"]) == 1, (kind, n, ev)


def test_disconnect_during_plot():
    """Disconnect while plotting, drawing or paused: ends as disconnected, with the pen up if possible."""
    core.REPLY_SLACK = 1
    for paused in (False, True):
        board = Board()
        p = serial_plotter(board)
        p.start(p.plot_strokes, paths(300, 20), {0: "layer"} if paused else None)
        t0 = time.time()
        while p.status != ("paused" if paused else "plotting") or (not paused and len(board.lines) < 60):
            assert time.time() - t0 < 5
            time.sleep(0.001)
        p.disconnect()
        ev = finish(p)
        assert p.status == "disconnected" and not p.connected and board.closed, (paused, p.status)
        assert not [d for k, d in ev if k == "error"], (paused, ev[-3:])
        assert board.z == p.profile["pen_up"], (paused, board.lines[-3:])


def test_pen_in_a_pause():
    """While the plot waits for the next pen, its heights can be set. However quickly Continue follows, the pen is at the
    upper height of the new pen before anything moves, and every path is drawn. Stop does not wait for the rest of it."""
    up, down, profile = ("pen_up", {}), ("pen_down", {}), ("load_profile", {"name": "Brush"})
    for name, acts, height in (
            ("nothing", [], 0.5), ("lowered", [down], 0.5), ("another profile", [profile], 2), ("lowered, then the profile", [down, profile], 2),
            ("profile, down, up", [profile, down, up], 2), ("typed", [("set_profile", {"pen_up": "1,5"})], 1.5),
            ("nudged", [down, ("nudge_z", {"delta": 0.5}), ("pen_toggle", {}), ("nudge_z", {"delta": -0.25})], 0.25)):
        for end in ("resume", "stop"):
            if os.path.exists(core.SETTINGS_FILE + ".plot"):
                os.remove(core.SETTINGS_FILE + ".plot")     # else the profile goes on with the values of the last round
            s = idraw_server.Session(os.path.join(HERE, "idraw_demo.svg"), sim=True)
            s.profiles["Brush"] = dict(core.DEFAULT_PROFILE, pen_up=2, pen_down=6)
            s.command({"cmd": "set_title_block", "corner": "off"})
            p, m, lines, threads, t0 = s.plotter, Machine("drawcore", 2.75), [], set(), time.time()
            send = m.send

            def slowly(line, seconds=0.0, timeout=None):
                lines.append(line)
                threads.add(threading.current_thread())
                time.sleep(0.005 if " Z" in line else 0)    # Continue is there before the pen is
                return send(line)
            m.send = slowly
            p.model = "iDraw A1"
            p.connect(m)
            p.home()
            threads.clear()
            assert s.command({"cmd": "plot"}) == {"ok": True}
            while p.status != "paused":
                assert time.time() - t0 < 10, name
                time.sleep(0.001)
            before = len(lines)
            for cmd, args in acts:
                assert s.command(dict(args, cmd=cmd)) == {"ok": True}, (name, cmd)
            assert "Busy" in s.command({"cmd": "jog", "dx": 1})["error"]
            s.command({"cmd": end})
            p._worker.join(10)                          # not finish(): the events are for the session
            assert not p._worker.is_alive(), (name, end)
            assert threads == {p._worker}, (name, "two threads talk to the board at the same time")
            after = lines[before:]
            pen = [l for l in after[:next((i for i, l in enumerate(after) if " X" in l), None)] if " Z" in l]
            assert (pen[-1:] or ["G1 Z0.50 F5000"])[0].startswith("G1 Z%.2f " % p.profile["pen_up"]), (name, end, pen)
            assert p.z_up and m.down is False and p.status == "ready", (name, end)
            if end == "resume":
                assert p.profile["pen_up"] == height, (name, p.profile)
                n = len(p.strokes_from_layers(s.placed())[0])
                while s.progress["i"] < n:
                    assert time.time() - t0 < 20, (name, s.progress)
                    time.sleep(0.001)
                assert len([d for d in m.drawn if len(d) > 1]) == n, name
                assert p.profile["pen_down"] == (5.5 if name == "nudged" else 6 if profile in acts else 5), (name, p.profile)
            over(s)


def test_connect_without_home():
    """The plotter may have stayed on since the last connection, or started again: the first move goes as far as was asked in both
    cases, and nobody claims to know where the home corner is."""
    for model in ("iDraw A1", "GRBL plotter A1", "AxiDraw SE/A1"):
        s = idraw_server.Session(sim=True)
        p = s.plotter
        p.model = model
        s.use_profiles()
        for at in ({"X": 0.0, "Y": 0.0}, {"X": -100.0, "Y": -50.0}):
            m = Machine(p.dialect, (p.profile["pen_up"] + p.profile["pen_down"]) / 2)
            m.at = at
            p.connect(m)
            assert not (p.homed or p.origin_set or p.bounds_known) and (p.x, p.y) == (0, 0), model
            table = lambda: tuple(a + b for a, b in zip(m.pos(), m.turned(m.zero)))
            before = table()
            p.jog(10, 5)
            assert math.dist(table(), (before[0] + 10, before[1] + 5)) < NEAR, (model, at, before, table())
            s.command({"cmd": "set_origin"})
            p._worker.join(5)
            assert p.origin_set and s.origin["corner"] is None, (model, s.origin)
            if p.dialect != "ebb":
                p.raw("$H")                                     # typed: the end switches are found, the paper is not
                assert not (p.homed or p.origin_set), model
            p.home()                                            # known now, until the next connection
            p.goto(30, 20)
            assert p.bounds_known
            p.disconnect()


def test_rest_after_a_new_start():
    """The cable or the program goes in the middle of a plot. After Connect and Home, Resume draws the rest in its place: both
    parts together are the plot that nothing has interrupted. What was changed since the last Save counts as well."""
    with open(os.path.join(HERE, "idraw_demo.svg"), "rb") as f:
        demo = base64.b64encode(f.read()).decode()

    def do(s, cmd, **args):
        assert s.command(dict(args, cmd=cmd)) == {"ok": True}, cmd
        s.keep()                                            # as Handler does
        if s.plotter._worker:
            s.plotter._worker.join(20)
        mark = "mark %d" % next(marks)
        s.plotter.log(mark)
        while list(s.log)[-1:] != [mark]:                   # the session has seen all of it
            assert time.time() - t0 < 60, cmd
            time.sleep(0.0005)
        assert s.plotter.status in ("ready", "disconnected"), (cmd, s.log)

    def machine(s, stop_at=None):
        """Switched on with the carriage anywhere. stop_at: this path is interrupted in the middle."""
        m = Machine(s.plotter.dialect, (s.plotter.profile["pen_up"] + s.plotter.profile["pen_down"]) / 2)
        m.zero = {"X": 123.4, "Y": -56.7}
        moved = m.moved

        def counted(feed):
            moved(feed)
            if m.down and len(m.drawn) == stop_at and len(m.drawn[-1]) == 3:
                s.plotter.stop()
        m.moved = counted
        s.plotter.connect(m)
        do(s, "home")
        return m
    same = lambda a, b: len(a) == len(b) and all(len(p) == len(q) and max(map(math.dist, p, q)) <= NEAR for p, q in zip(a, b))
    t0, marks = time.time(), itertools.count()
    for model in ("iDraw A1", "GRBL plotter A1", "AxiDraw SE/A1"):
        for new_start in (True, False):
            s = idraw_server.Session(sim=True)
            for cmd, args in (("set_model", {"name": model}), ("open_svg", {"name": "my.svg", "data": demo}), ("set_sorting", {"on": True}),
                              ("set_paper", {"w": 210, "h": 297, "name": "A4", "orient": "portrait"}), ("set_placement", {"mode": "fit"}),
                              ("rotate", {"step": 90}), ("set_pos_mode", {"mode": "corner"}), ("move_by", {"dx": 1 / 3, "dy": 5}), ("set_joining", {"on": True}),
                              ("set_title_block", {"corner": "tl"}), ("set_layer", {"index": 1, "pause": False}),
                              ("set_profile", {"line_width": 0.55, "feed_draw": 1234})):
                do(s, cmd, **args)
            m = machine(s, stop_at=5)
            do(s, "jog", dx=41.7, dy=25.3)
            do(s, "set_origin")
            do(s, "plot")
            strokes = [q["pts"] for q in s.snapshot()["strokes"]]
            if new_start:
                over(s)
                s = idraw_server.Session(sim=True)
                assert "my.svg is plotted up to path 4 of %d." % len(strokes) in s.log[-1], s.log
                assert s.plotter.profile["feed_draw"] == 1234 and s.placement == "custom" and s.layers[1].pause is False
            else:
                s.plotter.disconnect()
            assert s.progress["i"] == 4 and [q["pts"] for q in s.snapshot()["strokes"]] == strokes, (model, new_start, s.progress)
            m2 = machine(s)
            p = s.plotter
            assert p.origin_set and math.dist((p.x, p.y), (-41.7, -25.3)) < 1e-9 and p.machine_origin == (p.x, p.y), (model, p.x, p.y)
            do(s, "plot", start=4)
            rest, m2.drawn = m2.on_table(), []
            do(s, "plot")                                   # all of it once more: what the parts are compared with
            whole = m2.on_table()
            assert same(m.on_table()[:4], whole[:4]) and len(m.drawn) == 5 and len(m.drawn[4]) == 3, (model, new_start)
            assert same(rest, whole[4:]) and len(whole) == len(strokes), (model, new_start)
            do(s, "home")                                   # finished: Home is the origin again
            assert (p.x, p.y) == p.machine_origin == (0, 0) and p.origin_set, model
            p.disconnect()
            machine(s, stop_at=3)
            do(s, "release_motors")                         # as step 2 does it: released, pushed, held, origin set
            do(s, "origin_by_hand")
            do(s, "plot")
            assert s.origin["corner"] is None and s.plotter.origin_set
            over(s)
            s = idraw_server.Session(sim=True)
            assert s.unfinished
            machine(s)                                      # nobody knows where that origin was
            assert s.plotter.homed and not s.plotter.origin_set and "set it again before Resume" in s.log[-2], s.log
            do(s, "set_origin")
            assert s.plotter.origin_set and s.origin["corner"] == (0, 0)
            over(s)
            os.remove(core.SETTINGS_FILE + ".plot")


def test_time_left():
    """The time left counts travel and pen moves, too: the title block is short, but has 158 paths. Also for a plotter
    that takes longer than computed, after a resume, and when the next pen has other feed rates. Never more than a
    hundredth of the plot off."""
    s = idraw_server.Session(os.path.join(HERE, "idraw_demo.svg"), sim=True)
    s.command({"cmd": "set_title_block", "corner": "br"})
    strokes, pauses = s.plotter.strokes_from_layers(s.placed())
    assert len(strokes) > 100 and pauses
    for slow, start, pen in ((1, 0, {}), (1.7, 0, {}), (1, 100, {}), (1, 0, {"feed_draw": 500, "feed_travel": 3000})):
        p, now, said = core.Plotter(), [0.0], []
        p.connect(core.SimTransport(1 / slow))
        p.pen_up()

        def spy(kind, data=None):
            if kind == "progress":
                said.append((now[0], data["i"], data["eta"]))
            elif kind == "pause":
                p.profile.update(pen)
                p.resume()

        def sleep(seconds):                             # time passes with the moves only
            now[0] += seconds
        p.emit, clock, real = spy, lambda: now[0], core.time
        core.time = types.SimpleNamespace(time=clock, monotonic=clock, sleep=sleep)
        try:
            p.plot_strokes(strokes, pauses, start=start)
        finally:
            core.time = real
        assert [i for _t, i, eta in said if eta is None] == [start, len(strokes)], said     # nothing is known, nothing is left
        after = [x for x in said if x[2] is not None and (x[1] >= 5 or not pen)]            # layer 2 begins with path 5
        t, i, eta = max(after, key=lambda x: abs(now[0] - x[0] - x[2]))
        assert abs(now[0] - t - eta) < now[0] / 100, "after path %d of %d: %.0f s left, really %.0f s" % (i, len(strokes), eta, now[0] - t)


def test_random_stops():
    """Stop at random moments, then resume from the reported path: every path gets drawn whole."""
    rnd = random.Random(7)
    strokes = [([(rnd.uniform(0, 200), rnd.uniform(0, 200)) for _ in range(rnd.randint(2, 6))], None, None, 0) for _ in range(12)]
    for run in range(150):
        m = Machine("drawcore", 2.75)
        p = core.Plotter()
        p.model = "iDraw A1"
        p.connect(m)
        p.home()
        count, stop_at, send = [0], rnd.randint(1, 90), m.send
        def spy(line, seconds=0.0, timeout=None):
            count[0] += 1
            if count[0] == stop_at:
                p.stop()
            return send(line, seconds, timeout)
        m.send = spy
        p.start(p.plot_strokes, strokes)
        ev = finish(p)
        assert p.status == "ready" and p.z_up and m.down is False, run
        i = [d["i"] for k, d in ev if k == "progress"][-1]
        first = m.drawn[:]
        m.drawn = []
        stopped = ("done", "stopped") in ev
        assert stopped or i == len(strokes), run
        whole = first[:i]
        if stopped:
            p.start(p.plot_strokes, strokes, None, True, i)
            assert ("done", "finished") in finish(p)
            whole += m.drawn
        assert len(whole) == len(strokes), (run, i, len(whole))
        for got, (pts, *_r) in zip(whole, strokes):
            assert len(got) == len(pts) and all(math.dist(a, b) < 0.01 for a, b in zip(got, pts)), (run, i)


if __name__ == "__main__":
    import sys
    import traceback
    with tempfile.TemporaryDirectory() as tmp:          # the user's settings are never touched
        core.SETTINGS_FILE = os.path.join(tmp, "settings.json")
        failed = 0
        for name, fn in list(globals().items()):
            if name.startswith("test_") and (len(sys.argv) < 2 or name[5:] in sys.argv[1:]):
                t0 = time.time()
                try:
                    fn()
                    print("  %s (%.1f s)" % (name, time.time() - t0))
                except Exception:
                    failed += 1
                    print("  %s FAILED\n%s" % (name, traceback.format_exc(limit=-1)))
                core.REPLY_SLACK = SLACK
    print("%d failed" % failed if failed else "ok")
    sys.exit(bool(failed))

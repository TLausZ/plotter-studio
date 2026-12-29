"""Self-test for idraw_core: python3 test_idraw_core.py"""
import io
import math
import threading
import time

import idraw_core as core


class Capture(core.SimTransport):
    def __init__(self):
        super().__init__(speed_factor=1e9)
        self.lines = []

    def send(self, line, seconds=0.0, timeout=None):
        self.lines.append(line)
        return super().send(line, 0)


class DeadSerial:
    """A pyserial stand-in that never answers."""
    def write(self, data):
        pass

    def readline(self):
        return b""

    def close(self):
        pass


def distance(q, a, b):
    """Distance of the point q from the line between a and b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.dist(q, (a[0] + t * dx, a[1] + t * dy))


def test_link_lost():
    core.REPLY_SLACK = 0.05
    t = core.SerialTransport("dead")
    t.ser = DeadSerial()
    p = core.Plotter()
    p.transport = t          # skip open(): the handshake needs a live board
    p.status = "ready"
    p.start(p.goto, 10, 0)
    p._worker.join(5)
    assert not p._worker.is_alive()
    kinds = [k for k, _ in list(p.events.queue)]
    assert "error" in kinds and p.status == "disconnected" and p.transport is None, (kinds, p.status)
    core.REPLY_SLACK = 15.0


def test_mapping_and_plot():
    t = Capture()
    p = core.Plotter()
    p.connect(t)
    p.home()
    assert "$H" in t.lines and "G92 X0 Y0" in t.lines
    t.lines.clear()
    p.plot_strokes([([(10, 20), (30, 20)], None, None, 0)], finish_home=False)
    moves = [l for l in t.lines if l.startswith("G1 X")]
    # document (10,20) -> G-code X=-20 Y=-10
    assert moves[0].startswith("G1 X-20.000 Y-10.000 F8000"), moves[0]
    assert moves[1].startswith("G1 X-20.000 Y-30.000 F2000"), moves[1]
    zs = [l for l in t.lines if l.startswith("G1 Z")]
    assert zs == ["G1 Z0.50 F5000", "G1 Z5.00 F5000", "G1 Z0.50 F5000"], zs
    assert p.z_up is True and (p.x, p.y) == (30, 20)


def test_dialects():
    t = Capture()
    p = core.Plotter()
    p.model = "AxiDraw V3/A4"
    p.connect(t)
    p.home()
    assert "EM,1,1" in t.lines and not any(l.startswith("$") for l in t.lines)
    t.lines.clear()
    p.profile.update(pen_up=60, pen_down=30)
    p.plot_strokes([([(10, 20), (30, 20)], None, None, 0)], finish_home=False)
    # (0,0) -> (10,20): a = 30 mm, b = -10 mm at 80 steps/mm; then +20 mm in x
    sm = [l for l in t.lines if l.startswith("SM,")]
    assert sm[0].endswith(",2400,-800") and sm[1].endswith(",1600,1600"), sm
    assert "SC,5,15248" in t.lines and "SC,5,20641" in t.lines, t.lines   # 30 % and 60 %
    assert (p.x, p.y) == (30, 20)
    p.model = "GRBL plotter A3"
    t.lines.clear()
    p.home()
    p.goto(10, 20)
    assert t.lines[:2] == ["$H", "G92 X0 Y0"] and t.lines[-1].startswith("G1 X10.000 Y20.000"), t.lines
    keep, core.TESTED = core.TESTED, set()
    assert core.model_label("iDraw A4") == "iDraw A4"        # nothing tested yet: the hint says it, no label on every line
    core.TESTED = {"iDraw A1"}
    assert core.model_label("iDraw A1") == "iDraw A1" and core.model_label("iDraw A4").endswith("(untested)")
    core.TESTED = keep


def test_resume_from():
    t = Capture()
    p = core.Plotter()
    p.connect(t)
    p.home()
    t.lines.clear()
    strokes = [([(0, 0), (10, 0)], None, None, 0), ([(20, 0), (30, 0)], None, None, 1), ([(40, 0), (50, 0)], None, None, 1)]
    p.plot_strokes(strokes, {1: "pause layer"}, finish_home=False, start=2)   # layer 1 already begun: no pause
    moves = [l for l in t.lines if l.startswith("G1 X")]
    assert moves[0].startswith("G1 X0.000 Y-40.000") and len(moves) == 2, moves
    kinds = [k for k, _ in list(p.events.queue)]
    assert "pause" not in kinds
    prog = [d for k, d in list(p.events.queue) if k == "progress"]
    assert prog[0]["i"] == 2 and prog[0]["done"] == 20 and prog[-1]["i"] == 3 and prog[-1]["done"] == 30, prog


def test_only_one_path():
    t = Capture()
    p = core.Plotter()
    p.connect(t)
    p.home()
    t.lines.clear()
    strokes = [([(0, 0), (10, 0)], None, None, 0), ([(20, 0), (30, 0)], None, None, 0), ([(40, 0), (50, 0)], None, None, 0)]
    p.plot_strokes(strokes, finish_home=False, start=1, end=2)
    moves = [l for l in t.lines if l.startswith("G1 X")]
    assert len(moves) == 2 and moves[0].startswith("G1 X0.000 Y-20.000") and moves[1].startswith("G1 X0.000 Y-30.000"), moves
    told = [k for k, d in list(p.events.queue)]
    assert "progress" not in told and "done" in told, told      # the plot stands where it stood


def test_estimate_and_timing():
    pr = dict(core.DEFAULT_PROFILE, feed_draw=600, feed_travel=1200)    # 10 and 20 mm/s
    strokes = [([(10, 0), (30, 0)], None, None, 0), ([(30, 0), (30, 10)], 300, None, 1)]   # second at 5 mm/s
    t = core.estimate(strokes, pr, 0.15)
    # draw 20 mm at 10 mm/s + 10 mm at 5 mm/s; travel 10 out, 0 between, hypot(30, 10) back; four pen moves
    assert abs(t["draw"] - 4) < 1e-9 and abs(t["travel"] - (10 + 10 * 10 ** 0.5) / 20) < 1e-9 and abs(t["pen"] - 0.6) < 1e-9, t
    assert abs(t["total"] - (t["draw"] + t["travel"] + t["pen"])) < 1e-9
    p = core.Plotter()
    p.connect(Capture())
    p.home()
    p.profile = pr
    threading.Timer(0.5, p.resume).start()        # the pause before layer 1 lasts half a second
    p.plot_strokes(strokes, {1: "pause layer"}, finish_home=True)
    ev = dict(list(p.events.queue))
    assert ev["timing"]["sim"] and abs(ev["timing"]["estimate"] - t["total"]) < 1e-9, ev["timing"]
    assert ev["timing"]["seconds"] < 0.3, ev["timing"]  # the pause is left out
    p.events.queue.clear()
    p._stop.set()
    p.plot_strokes(strokes, finish_home=False)   # stopped: no timing
    assert "timing" not in dict(list(p.events.queue))
    p._stop.clear()


def test_hide_lines():
    line = [[(0, 5), (20, 5)]]
    square = [[(5, 0), (15, 0), (15, 10), (5, 10)]]
    ring = [[(0, 0), (30, 0), (30, 30), (0, 30)], [(10, 10), (20, 10), (20, 20), (10, 20)]]
    # a filled square hides the middle of the line below it; its own outline stays
    r = core.hide_lines([(line, False, None, True), (square, True, "nonzero", True)])
    assert r[0] == [[(0, 5), (5, 5)], [(15, 5), (20, 5)]] and len(r[1]) == 1, r
    # unfilled square hides nothing; an unstroked fill plots nothing
    r = core.hide_lines([(line, False, None, True), (square, False, None, True), (square, True, None, False)])
    assert r[0] == [[(0, 5), (5, 5)], [(15, 5), (20, 5)]] and r[1] and r[2] == [], r
    # evenodd ring: the hole is see-through
    r = core.hide_lines([([[(-5, 15), (35, 15)]], False, None, True), (ring, True, "evenodd", False)])
    assert r[0] == [[(-5, 15), (0, 15)], [(10, 15), (20, 15)], [(30, 15), (35, 15)]], r
    # only fills that can meet the line are looked at: same result as with all others far away, and quick
    far = [([[(x, 100), (x + 1, 100), (x + 1, 101)]], True, None, True) for x in range(3000)]
    t, parts = time.time(), []
    r = core.hide_lines([(line, False, None, True)] + far + [(square, True, "nonzero", True)] + far, parts.append)
    assert r[0] == [[(0, 5), (5, 5)], [(15, 5), (20, 5)]] and time.time() - t < 5, time.time() - t      # 0.1 s here
    assert parts[0] == 0 and parts[-1] == 1 and parts == sorted(parts)
    # through the loader: the test drawing has two lines, a filled square, an open square and a ring
    import os
    _w, _h, layers = core.load_svg(os.path.join(core.HERE, "tests", "A4-landscape-hidden-lines.svg"), hiding=True)
    n_plain = len(core.load_svg(os.path.join(core.HERE, "tests", "A4-landscape-hidden-lines.svg"))[2][0].paths)
    assert len(layers[0].paths) == n_plain + 3, (len(layers[0].paths), n_plain)   # 2 lines each split once, ring line split twice


def test_fill_edges():
    """A filled shape compares a line only with the edges beside it: the same pieces as with every edge."""
    import random

    class EveryEdge(core._Fill):
        def near(self, axis, lo, hi):
            return self.edges
    rnd = random.Random(3)
    for run in range(400):
        n = rnd.choice((16, 20, 32))                        # n edges, n mm wide and high: bands of 1 mm
        num = rnd.randint if run % 2 else rnd.uniform       # whole numbers: along the axes, on edges, corners and bands
        pts = lambda k: [(num(0, n), num(0, n)) for _ in range(k)]
        twice = run % 4 > 1                                 # the shape drawn twice: with evenodd it covers nothing
        polys = [[(0, 0), (n, n)] + pts(n // (1 + twice) - 2)] * (1 + twice)
        lines = [[(-1, 1), (n + 1, 1)], [(1, -1), (1, n + 1)]] + [pts(6) for _ in range(5)]
        for how in (("nonzero",), ("evenodd",), ("nonzero", False, 0.3), ("evenodd", False, 0.3)):  # 0.3 mm beside the line
            near, every = core._Fill(polys, *how), EveryEdge(polys, *how)
            for line in lines:
                line = [(x, y, 3) for x, y in line]
                assert core._clip_polyline(line, near) == core._clip_polyline(line, every), (run, how, line, polys)


def test_lines_on_an_edge():
    """Hide lines, a line along the edge of a filled shape: it stays, whole, if the shape is only filled, and
    goes if the shape draws the edge again. The same in a small drawing."""
    import io

    def cut(pts, *polys, stroked=False):    # an edge without a stroke is 1 wide here: the places can be worked out
        r = core.hide_lines([([pts], False, None, True)] + [([p], True, "nonzero", stroked) for p in polys], None, 1)[0]
        return [[(round(x, 3), round(y, 3)) for x, y in p] for p in r]
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]       # hides a line at 45 degrees where both sides are in it
    assert cut([(-5, 0), (10, 15)], square) == [[(-5, 0), (-0.707, 4.293), (0.707, 5.707)],
                                                [(4.293, 9.293), (5.707, 10.707), (10, 15)]]
    for shape in (square, square + square[:1]):         # with a stroke, open or closed: exactly at the edge
        assert cut([(-5, 0), (10, 15)], shape, stroked=True) == [[(-5, 0), (0, 5)], [(5, 10), (10, 15)]]
    flat, below, spike = [(0, 0), (20, 0)], [(-5, -9), (25, -9), (25, 0), (-5, 0)], [(10, 0.5), (0, 1.5), (20, 1.5)]
    assert len(cut(flat, below)) == len(cut(flat, spike)) == 1                              # each covers one side
    assert cut(flat, below, spike) == cut(flat, spike, below) == [[(0, 0), (5, 0)], [(15, 0), (20, 0)]]
    line, fill, both = ("fill='%s' stroke='%s'" % c for c in (("none", "black"), ("white", "none"), ("white", "black")))

    def load(size, *shapes):
        svg = "<svg xmlns='http://www.w3.org/2000/svg' width='%gmm' height='%gmm' viewBox='0 0 200 200'>%s</svg>" % (
            size, size, "".join("<path d='%s' %s/>" % s if len(s) == 2 else "<circle cx='100' cy='100' r='60' %s/>" % s for s in shapes))
        paths = [p for layer in core.load_svg(io.StringIO(svg), hiding=True)[2] for p in layer.paths]
        return len(paths), sum(map(core.path_length, paths)) * 200 / size

    def same(a, b):
        return a[0] == b[0] and abs(a[1] - b[1]) < 0.5
    curves = "M160 100C160 133.137 133.137 160 100 160S40 133.137 40 100 66.863 40 100 40 160 66.863 160 100Z",
    star = "M%sZ" % "L".join("%.3f %.3f" % (100 + r * math.cos(k * math.pi / 9), 100 + r * math.sin(k * math.pi / 9))
                             for k in range(18) for r in ((60, 18)[k % 2],)),
    left, right, edge = "M20 20H100L110 180H20Z", "M100 20H180V180H110Z", "M100 20L110 180"
    for size in (200, 6):
        for shape in ((), curves, star):       # a circle, the same as curves (its Z has no length), a star
            alone = load(size, (*shape, line))
            assert alone[0] == 1 and alone[1] > 370, alone
            assert same(load(size, (*shape, line), (*shape, fill)), alone), (size, shape)
            assert same(load(size, (*shape, line), (*shape, both)), alone), (size, shape)
        circle = load(size, (line,))
        assert same(load(size, (line,), (*curves, fill)), circle) and same(load(size, (*curves, line), (fill,)), circle)
        long = math.hypot(10, 160)
        assert same(load(size, (edge, line), (left, fill)), (1, long)) and same(load(size, (edge, line), (right, fill)), (1, long))
        assert load(size, (edge, line), (left, fill), (right, fill))[0] == 0        # a shape on both sides
        assert load(size, (edge, line), (right, fill), (left, fill))[0] == 0
        assert load(size, ("M99 20L109 180", line), (left, fill))[0] == 0           # beside the edge, not on it
        opened = right.replace("Z", "")                                             # no outline on the side that closes it
        assert same(load(size, (edge, line), (opened, both)), (2, long + 80 + 160 + 70)), load(size, (edge, line), (opened, both))
        assert load(size, ("M50 50h0z", line), (left, fill))[0] == 0 and load(size, ("M102 170h0z", line), (right, fill))[0] == 1


def test_hide_lines_without_strokes():
    """Nothing in the drawing has a stroke: the outlines are drawn, less what a later shape covers."""
    import io

    def load(low, high, head=""):       # two squares of 60 mm, the upper one covers a corner of 20 mm of the lower one
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='200mm' height='200mm' viewBox='0 0 200 200'>%s"
               "<path d='M20 20h60v60h-60z' %s/><path d='M60 60h60v60h-60z' %s/></svg>") % (head, low, high)
        layers = core.load_svg(io.StringIO(svg), hiding=True)[2]
        return [round(core.path_length(p)) for layer in layers for p in layer.paths]
    assert load("fill='red'", "fill='white'") == load("", "") == load("", "fill='white'") == [100, 100, 240], load("", "")
    assert load("fill='red'", "fill='none'") == [240]                                   # the upper one cannot be seen, as the box around many icons
    assert load("fill='none'", "fill='none'") == [240, 240]                             # nothing can be seen: better all than none
    assert load("fill='red'", "fill='white' stroke='black'") == [240]                   # one stroke: a fill only covers
    assert load("stroke='red'", "stroke='black'") == [240, 240]                         # line drawings often give no fill


def read(body, hiding=False, head='width="100mm" height="100mm" viewBox="0 0 100 100"'):
    """Page and lines of a drawing in 1/100 mm, and what load_svg notes about it."""
    svg = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" %s>%s</svg>' % (head, body)
    notes = {}
    w, h, layers = core.load_svg(io.StringIO(svg), hiding, notes=notes)
    return (round(w, 2), round(h, 2)), [[(round(x, 2), round(y, 2)) for x, y in p] for layer in layers for p in layer.paths], notes


LINE, BOX = '<path %s d="M0 50H100"/>', '<rect %s x="40" y="40" width="20" height="20"/>'


def test_style_sheets():
    """Fill, stroke and display from <style> elements count like attributes; Hide lines shows whether they arrived."""
    page, want, _ = read(LINE % 'fill="none" stroke="#000"' + BOX % 'fill="#fff" stroke="#000"', True)
    assert len(want) == 3, want                         # the line in two pieces and the box
    a, b = "{fill:none;stroke:#000}", "{fill:#fff;stroke:#000}"
    for sheet, line, box, *around in (
            ("<style>.a%s.b%s</style>" % (a, b), 'class="a"', 'class="b"'),
            ("<style><![CDATA[ /* .b{fill:none} */ .x, .a %s #b %s ]]></style>" % (a, b), 'class="z a"', 'id="b"'),
            ("<style>@import url(x.css); @font-face{font-family:a} @media print{.b{fill:none}} path%s rect%s</style>" % (a, b), "", ""),
            ("""<style>@import url(https://a.b/c?wght@4;7&amp;d=e); @import 'd;e'; @media (width){.b{fill:none}} .a%s.b%s</style>""" % (a, b), 'class="a"', 'class="b"'),
            ("<style>.s path%s.s > g > rect%s g rect{stroke:none}</style>" % (a, b), "", "", '<g class="s"><g>', "</g></g>"),
            ("<style>rect.b%s.b{fill:none} #c{fill:none} .b{stroke:#111}</style><style>path%s</style>" % (b, a), "", 'class="b"'),
            ("<style>.a%s.b{fill:none}</style>" % a, 'class="a" stroke="none" fill="red"', 'class="b" style="fill:#fff;stroke:red"'),
            ("<style>.a%s.b{fill:#fff !important;stroke:red}</style>" % a, 'class="a"', 'class="b" style="mask:url(http://a.b/#c)"'),
            ("<style>svg%s.b%s[x]{fill:none}</style>" % (a, b), "", 'class="b"')):
        body = LINE % line + BOX % box
        assert read(sheet + (around[0] + body + around[1] if around else body), True)[1] == want, (sheet, read(sheet + body, True)[1])
    assert not read("<style>.c{display:none}</style>" + LINE % 'class="c" stroke="#000"')[1]        # in both modes
    head = 'width="100mm" height="100mm" viewBox="0 0 100 100" fill="none" stroke="#000"'           # of the root, as icon sets do
    assert read(LINE % "" + BOX % 'fill="#fff"', True, head)[1] == want
    assert len(read(LINE % "" + BOX % "", True, head)[1]) == 2


def test_what_cannot_be_seen():
    """It hides nothing and is no line."""
    line = LINE % 'fill="none" stroke="#000"'
    empty, only_fill = (read(line + BOX % paint, True)[1] for paint in ('fill="none" stroke="#000"', 'fill="#fff" stroke="none"'))
    assert len(empty) == 2 and len(only_fill) == 2 and empty != only_fill
    for clear in ('fill="transparent"', 'fill="#fff" fill-opacity="0"', 'style="fill:#fff;fill-opacity:0%"', 'fill="rgba(1,2,3,0)"',
                  'fill="rgb(1 2 3 / 0.0)"', 'fill="#fff0"', 'fill="#FFFFFF00"'):
        assert read(line + BOX % (clear + ' stroke="#000"'), True)[1] == empty, clear
    for thin in ('stroke="transparent"', 'stroke="#000" stroke-width="0"', 'stroke="#000" stroke-opacity=".0"', 'stroke="#000" style="stroke-width:0px"'):
        assert read(line + BOX % ('fill="#fff" ' + thin), True)[1] == only_fill, thin
    for seen in ('fill="rgb(9,9,0)"', 'fill="#ff0"', 'fill="#ffff00"', 'fill="#fff" fill-opacity="0.01"', 'fill="rgba(0,0,0,0.5)"', 'fill="#fff" opacity="0.1"'):
        assert len(read(line + BOX % (seen + ' stroke="#000"'), True)[1]) == 3, seen
    box = BOX % 'fill="#fff" stroke="#000"'
    assert read(line + '<g opacity="0"><g>%s</g></g>' % box, True)[1] == empty[:1]                  # all inside is gone, too
    assert read(line + '<g stroke-width="0" fill-opacity="0">%s</g>' % box, True)[1] == empty[:1]   # inherited
    assert len(read(line + '<g stroke-width="0" fill-opacity="0">%s</g>' % box)[1]) == 2            # without Hide lines all is drawn


def test_page_size():
    """Without a size in the file a unit is 1/96 inch, as in a browser, and a note says so."""
    line, view = '<path stroke="#000" d="M0 48H96"/>', 'viewBox="0 0 192 96"'
    for head, page, end, unsized in (
            (view, (50.8, 25.4), 25.4, True), (view + ' width="100%" height="100%"', (50.8, 25.4), 25.4, True),
            (view + ' width="0" height="auto"', (50.8, 25.4), 25.4, True), ("", (25.4, 12.7), 25.4, True), ('width="50mm"', (25.4, 12.7), 25.4, True),
            (view + ' width="100mm"', (100, 50), 50, False), (view + ' height="100mm" width="100%"', (200, 100), 100, False),
            (view + ' width="192" height="96px"', (50.8, 25.4), 25.4, False), ('width="96" height="96"', (25.4, 25.4), 25.4, False)):
        got, lines, notes = read(line, head=head)
        assert got == page and lines[0][-1][0] == end and notes["unsized"] is unsized, (head, got, lines, notes)
    try:
        read("<g/>", head="")
        assert False, "a page without a size"
    except ValueError as err:
        assert "page size" in str(err)


def test_left_out():
    """What cannot be plotted is counted; <use> with the href of SVG 2 is plotted."""
    text, image = '<text x="10" y="20">Hello</text>', '<image width="50" height="20" xlink:href="data:image/png;base64,iVBORw0KGgo="/>'
    curve = '<path stroke="#000" d="M10 10C20 20 30 20 40 10"/>'                                    # a small one is read twice
    for body, want in (("", {}), (text, {"text": 1}), (text + "<g>%s%s</g>" % (text, image), {"text": 2, "image": 1}),
                       ("<text> <tspan/></text><g display='none'>%s</g><defs>%s</defs><title>a</title>" % (text, image), {}),
                       ("<foreignObject><p>Hello</p></foreignObject><foreignObject/>", {"text": 1}),
                       ("<switch><foreignObject><p>Hello</p></foreignObject>%s</switch>" % text, {"text": 1}),
                       ("<svg>%s</svg><mask/><marker/>" % curve, {"svg": 1})):
        assert read(curve + body)[2]["left_out"] == want, (body, read(curve + body)[2])
    copies = [read('<defs><path id="p" d="M10 10H50" stroke="#000"/></defs><use %s="#p" x="5"/>' % href)[1] for href in ("xlink:href", "href")]
    assert copies[0] == copies[1] and len(copies[0]) == 1, copies


def test_origin_and_stop():
    t = Capture()
    p = core.Plotter()
    p.connect(t)
    p.home()
    p.jog(50, 40)
    p.set_origin()
    assert (p.x, p.y) == (0, 0) and p.machine_origin == (-50, -40)
    p.stop()
    p.plot_strokes([([(0, 0), (100, 0)], None, None, 0)])
    assert not any(l.startswith("G1 X-0.000 Y-100") for l in t.lines)


def test_raw_tracking():
    t = Capture()
    p = core.Plotter()
    p.connect(t)
    p.home()
    p.raw("G1 X-20 Y-10 F3000")          # machine (-20,-10) -> document (10, 20)
    assert (p.x, p.y) == (10, 20)
    p.raw("G91"); p.raw("G1 X-5")       # relative: document y += 5
    assert (p.x, p.y) == (10, 25)
    p.jog(1, 0)                         # software move restores G90 first
    assert t.lines[-3:] == ["G90", "G1 Z0.50 F5000", "G1 X-25.000 Y-11.000 F8000"], t.lines[-3:]       # the pen, too
    p.raw("G1 Z5"); assert p.z_up is False
    p.raw("Z0.5"); assert p.z_up is True
    p.pen_up(); assert t.lines[-1] == "Z0.5"                # is there already
    p.raw("Z1"); p.pen_up(); assert t.lines[-1] == "G1 Z0.50 F5000"      # up, but not where it belongs
    p.raw("G92 X0 Y0")
    assert (p.x, p.y) == (0, 0) and p.machine_origin == (-11, -25)
    p.raw("$1=254"); assert p.motors_free and not p.bounds_known
    p.raw("$H"); assert p.homed and p.motors_free is False


def test_typed_lines():
    """The pen on the board follows what is typed in the console, on every kind of plotter. On a GRBL plotter the axes are
    those of the board, on an iDraw they are turned; an AxiDraw gets steps."""
    gcode = [("G1 X20 Y10 F3000", (20, 10)), ("G91 X5", (25, 10)), ("Y-2.5", (25, 7.5)), ("G90 G0 X1", (1, 7.5)),
             ("$J=G91 X10 F3000", (11, 7.5)), ("X3", (3, 7.5)), ("$J=G20X1F100", (25.4, 7.5)), ("$J=X4 Y4 F100", (4, 4)),
             ("G2 X10 Y0 I3 J-3", (10, 0)), ("g1 x+.5 y2. f100 ; X99", (0.5, 2)), ("(X7) G1 Y3 (Y8)", (0.5, 3)),
             ("G20 G91 X1", (25.9, 3)), ("M3 S500", (25.9, 3)), ("G4 P0.5", (25.9, 3)), ("G21 G90 X20 Y10", (20, 10)), ("$G", (20, 10)),
             ("G92 Y5", (20, 5)), ("G92 X0 Y0", (0, 0))]
    steps = [("SM,1000,2400,-800", (10, 20)), ("sm,100,800", (15, 25)), ("XM,1000,800,-400,3", (25, 20)), ("QP", (25, 20)), ("SC,4,20000", (25, 20))]
    for model, lines in (("GRBL plotter A3", gcode), ("iDraw A3", gcode), ("AxiDraw V3/A3", steps)):
        t, p = Capture(), core.Plotter()
        p.model = model
        turned = p.dialect == "drawcore"
        p.connect(t)
        p.home()
        for line, at in lines:
            p.raw(line)
            at = (-at[1], -at[0]) if turned else at
            assert math.dist((p.x, p.y), at) < 1e-9, "%s: after %s the pen is at %s, the board shows %s" % (model, line, at, (p.x, p.y))
        assert p.homed and p.origin_set and p.bounds_known
        p.goto(5, 5)
        if p.dialect == "ebb":
            assert t.lines[-1].endswith(",%d,%d" % ((5 + 5 - 25 - 20) * 80, (5 - 5 - 25 + 20) * 80)), t.lines[-1]
            p.raw("EM,0,0")
            assert p.motors_free and not p.bounds_known
            p.raw("EM,1,1")
            assert not p.motors_free
            p.raw("SP,1")
            assert p.z_up is None                               # up or down depends on SC,4: the page shows "pen ?"
        else:
            corner = p.machine_origin
            assert math.dist(corner, (10, 20) if turned else (-20, -10)) < 1e-9, corner         # seen from the new origin
            p.raw("$H")
            assert math.dist((p.x, p.y), (corner[0], corner[1] + 297 if turned else corner[1])) < 1e-9, (model, p.x, p.y)
            for own in (lambda: p.goto(1, 1), p.pen_down, p.home):      # G91 and G20 last until told otherwise: own moves do
                p.raw("G91 G20")
                n = len(t.lines)
                own()
                sent = t.lines[n:]
                before = sent[:next((i for i, l in enumerate(sent) if l.startswith("G1 ")), 0)]
                assert not before or {"G21", "G90"} <= set(before), sent
                assert before or own == p.home and not turned, sent     # Home of a GRBL plotter moves with $H only
        for line in ("HM,1000", "LM,1,2,3,4,5,6", "ES") if p.dialect == "ebb" else ("G28", "G53 G0 X0 Y0", "G55", "G10 L20 P1 X0", "G92.1", "$RST=*"):
            p.homed = p.origin_set = p.bounds_known = True
            at = p.x, p.y
            p.raw(line)
            assert not (p.homed or p.origin_set or p.bounds_known) and (p.x, p.y) == at, line    # nobody knows: Home again
    p = core.Plotter()
    p.model = "GRBL plotter A3"
    p.connect(Capture())
    p.raw("G91 Z1")
    assert p.z_up is None                                       # from where?
    p.profile.update(pen_up=5, pen_down=0)                      # up can be the larger number
    for line, up, z in (("G90 G1 Z5", True, 5), ("G91 Z-4", False, 1), ("Z3", True, 4), ("G92 Z0", True, None), ("G90 Z0", False, 0)):
        p.raw(line)
        assert (p.z_up, p.z) == (up, z), (line, p.z_up, p.z)


def test_text_and_title_block():
    assert core.text_width("AB", 2.0) > core.text_width("A", 2.0) > 0
    a = core.text_strokes("A", 10, 20, 2.0)
    ys = [y for p in a for _, y in p]
    assert abs(max(ys) - 20) < 1e-6 and abs(min(ys) - 18) < 1e-6      # baseline at y, cap height 2 mm
    assert core.text_strokes("\u2603", 0, 0, 1) == core.text_strokes("?", 0, 0, 1)   # unknown glyph -> ?
    rows = [("SHEET", "A4 297.0 x 210.0 mm"), ("FILE", "x" * 80)]
    tb, boxes = core.title_block((297, 210), "br", rows)
    xs = [x for p in tb for x, _ in p]; ys = [y for p in tb for _, y in p]
    assert 6 - 1e-6 <= min(xs) and abs(max(xs) - 291) < 1e-6 and abs(max(ys) - 204) < 1e-6    # in the right corner
    assert [b[0] for b in boxes] == ["SHEET", "FILE"] and abs(boxes[1][2] + boxes[1][4] - 204) < 1e-6
    glyphs = lambda s: len(core.text_strokes(s, 0, 0, 1))
    name = "Fineliner red white blue - 0.35 mm"
    for paper in ((297, 210), (105, 74), (40, 200)):                    # nothing of a long value is cut, on narrow sheets it wraps
        tb, boxes = core.title_block(paper, "br", [("PEN", name)])
        assert len(tb) == 2 + glyphs("PEN") + glyphs(name), paper
        xs = [x for p in tb for x, _ in p]
        assert min(xs) >= 6 - 1e-6 and max(xs) <= paper[0] - 6 + 1e-6, (paper, min(xs), max(xs))
    assert boxes[0][4] > 4.3 and core.title_block((297, 210), "br", [("PEN", "a - 1 mm")])[1][0][3] < 40   # wrapped; narrow for a short text
    tl = core.title_block((297, 210), "tl", rows)[0]
    assert min(x for p in tl for x, _ in p) >= 6 - 1e-6 and min(y for p in tl for _, y in p) >= 6 - 1e-6


def test_load_svg_without_viewbox(tmp=None):
    import os, tempfile
    path = os.path.join(tempfile.gettempdir(), "idraw_noviewbox.svg")
    open(path, "w").write('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm">'
                          '<path d="M0 0 L50 25"/></svg>')
    w, h, layers = core.load_svg(path)
    pts = layers[0].paths[0]
    mm = 25.4 / 96                                     # user units are px
    assert (w, h) == (100, 50) and abs(pts[-1][0] - 50 * mm) < 1e-3 and abs(pts[-1][1] - 25 * mm) < 1e-3, pts


def test_small_drawing_enlarged():
    """The curves of a small drawing stay round when it is enlarged, also as a small part of a big page."""
    import io

    def load(page, shape):
        return core.load_svg(io.StringIO('<svg xmlns="http://www.w3.org/2000/svg" width="%gmm" height="%gmm" '
                                         'viewBox="0 0 %g %g">%s</svg>' % (page, page, page, page, shape)))[2]

    def corners(page, r, scale):
        """How many lines a circle on the page becomes on the paper; all of them lie within 0.02 mm of it."""
        c, n = page / 2, set()
        for shape in ('<circle cx="%g" cy="%g" r="%g"/>' % (c, c, r), '<ellipse cx="%g" cy="%g" rx="%g" ry="%g"/>' % (c, c, r, r),
                      '<path d="M%g %ga%g %g 0 0 1 %g 0a%g %g 0 0 1 %g 0"/>' % (c - r, c, r, r, 2 * r, r, r, -2 * r)):
            p = core.place(load(page, shape), (page, page), {"x": 0, "y": 0, "scale": scale, "rot": 0})[0].paths[0]
            off = max(r * scale - math.dist(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (c * scale, c * scale)) for a, b in zip(p, p[1:]))
            assert off < 0.02, (page, r, scale, shape, off)
            n.add(len(p) - 1)
        return n
    # 190 mm on the paper, drawn 5 mm small on a small and on a big page, and as large as on the paper
    assert corners(6.35, 2.5, 38) == corners(297, 2.5, 38) == corners(200, 95, 1) == {192}
    assert corners(900, 400, 1) == {384}        # a large drawing does not get coarser
    # without any size: read as finely as the smallest drawing, not for ever
    assert [len(p) for p in load(100, '<path d="M5 5C5 5 5 5 5 5"/>')[0].paths] == [2] and load(100, "") == []


def test_place_and_tests():
    lyr = core.Layer("a", [[(0, 0), (297, 210)]])
    fit = core.place([lyr], (297, 210), core.preset("fit", (297, 210), (420, 297)))[0].paths[0]
    assert abs(fit[0][1] - 10) < 1e-6 and abs(fit[1][1] - 287) < 1e-6  # height fills, 10 mm margin
    cen = core.place([lyr], (297, 210), core.preset("center", (297, 210), (420, 297)))[0].paths[0]
    assert abs(cen[0][0] - 61.5) < 1e-6
    assert core.preset("fit", (297, 210), (15, 100))["scale"] == core.preset("fit", (297, 210), (20, 100))["scale"] == 0.01
    for name, fn in core.TESTS.items():
        strokes = fn(0, 0)
        assert strokes and all(len(s[0]) >= 2 for s in strokes), name
    assert abs(core.path_length([(0, 0), (3, 4)]) - 5) < 1e-9


def test_thin():
    """Points are left out only where the line drawn instead passes them within the tolerance."""
    import random
    rnd = random.Random(5)

    def check(p, longest=5.0):
        p = [(x, y) for x, y in p]                          # points of their own: found again with "is"
        got, i = core.thin(p, 0.01, longest), 0
        assert got[0] is p[0] and got[-1] is p[-1] and len(got) >= 2, p
        for a, b in zip(got, got[1:]):
            j = next(j for j in range(i + 1, len(p)) if p[j] is b)
            assert all(distance(q, a, b) <= 0.01 + 1e-9 for q in p[i + 1:j]), (p, i, j)
            # longer only if the drawing itself has a longer line there: nothing but points on top of a went
            assert math.dist(a, b) <= longest or all(math.dist(q, a) <= 0.01 for q in p[i + 1:j]), (p, i, j)
            i = j
        assert i == len(p) - 1, p
        return len(got)
    for run in range(300):
        step, flat = 10 ** rnd.uniform(-3.5, 0.5), rnd.random() < 0.3       # flat: back and forth on one line
        walk = [(0.0, 0.0)]
        for _ in range(rnd.randint(1, 80)):
            x, y = walk[-1]
            walk.append((x + rnd.gauss(0.3, 1) * step, y if flat else y + rnd.gauss(0, 1) * step))
        for p in (walk, walk + walk[::-1], walk + walk[:1]):               # open, traced back, closed
            check(p, rnd.choice((0.5, 5.0)))
        assert core.thin(walk, 0, 5) == walk                # no tolerance: every point stays
    assert check(core.circle(0, 0, 10, 2000)) < 80 and check(core.circle(0, 0, 0.004)) == 2 and check([(1, 1)] * 5) == 2
    assert check([(i / 10, i / 10) for i in range(1001)]) == 30              # 141 mm in lines of up to 5 mm
    spike = [(0, 0), (1, 0), (-2, 0)]
    assert core.thin(spike, 0.01, 5) == spike and core.thin([(1, 1)], 0.01, 5) == [(1, 1)] and core.thin([], 0.01, 5) == []
    # on the paper: enlarged ten times the circle needs more points; turned or shifted it keeps the same ones
    lyr = core.Layer("a", [core.circle(50, 50, 10, 2000)])
    put = lambda **tf: core.place([lyr], (100, 100), dict({"x": 0, "y": 0, "scale": 1, "rot": 0}, **tf))[0].paths[0]
    few = put()
    assert len(put(scale=0.1)) < len(few) < len(put(scale=10)) and len(put(rot=30, x=7)) == len(few) == len(put())
    assert all(abs(math.dist(q, (500, 500)) - 100) < 1e-6 for q in put(scale=10)) and len(lyr.paths[0]) == 2001
    big = put(scale=10)
    assert max(100 - math.dist(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (500, 500)) for a, b in zip(big, big[1:])) < 0.0101


def test_rotate_and_align():
    page = (297, 210)
    lyr = core.Layer("a", [[(10, 20), (110, 70)]])          # 100 x 50 mm box, 10/20 from the page corner
    tf = core.preset("1:1", page, (210, 297), rot=90)       # portrait page box on a portrait sheet
    (x0, y0), (x1, y1) = core.place([lyr], page, tf)[0].paths[0]
    assert (round(x0, 6), round(y0, 6), round(x1, 6), round(y1, 6)) == (190, 10, 140, 110), (x0, y0, x1, y1)
    assert core.rotated_size(page, 90) == (210, 297) and core.rotated_size(page, 180) == page
    p180 = core.place([lyr], page, core.preset("1:1", page, page, rot=180))[0].paths[0]
    assert p180[0] == (287, 190)
    fit = core.preset("fit", page, (210, 297), rot=90)       # turned page fits the portrait sheet exactly
    assert abs(fit["scale"] - (210 - 20) / 210) < 1e-9
    box = core.bbox(core.place([lyr], page, tf))
    assert box == (140, 10, 190, 110)
    right = core.align(tf, box, (210, 297), h="right", v="bottom", margin=10)
    box2 = core.bbox(core.place([lyr], page, right))
    assert abs(box2[2] - 200) < 1e-9 and abs(box2[3] - 287) < 1e-9
    mid = core.align(tf, box, (210, 297), h="center", v="middle")
    b3 = core.bbox(core.place([lyr], page, mid))
    assert abs((b3[0] + b3[2]) / 2 - 105) < 1e-9 and abs((b3[1] + b3[3]) / 2 - 148.5) < 1e-9
    sq = core.place([core.Layer("a", [[(0, 0), (100, 0)]])], (100, 100), core.preset("1:1", (100, 100), (200, 200), rot=45))
    (ax, ay), (bx, by) = sq[0].paths[0]                     # 45°: the corner goes to the top of the box around the turned page
    assert abs(ax - 50 * 2 ** 0.5) < 1e-9 and abs(ay) < 1e-9 and abs(bx - 100 * 2 ** 0.5) < 1e-9 and abs(by - 50 * 2 ** 0.5) < 1e-9
    w45 = core.rotated_size((100, 100), 45)[0]
    assert abs(w45 - 100 * 2 ** 0.5) < 1e-9 and abs(core.preset("fit", (100, 100), (200, 200), rot=45)["scale"] - 180 / w45) < 1e-9
    assert core.bbox([core.Layer("%note", [[(0, 0), (1, 1)]], skip=True)]) is None


def test_pause():
    """pause() waits after the current path with the pen up; a layer pause at the same place is one pause."""
    def run(at, layers=(0, 0, 0, 0), pauses=None, then="resume"):
        """Ask for a pause while path `at` is drawn; returns (plotter, drawn y values, pause events)."""
        p, t, drawn = core.Plotter(), Capture(), []
        p.connect(t)
        strokes = [([(0, i), (5, i)], None, None, layers[i]) for i in range(4)]
        move = p._move_abs
        def spy(x, y, feed=None):
            if x == 5:
                drawn.append(y)
                if y == at:
                    p.pause()
                    assert p.pausing
            move(x, y, feed)
        p._move_abs = spy
        lift, lifts = p.pen_up, []
        def pen_up():
            lift()
            if p._pause.is_set():
                lifts.append(1)                  # 1: end of the path, 2: on the way into the pause
                if then == "stop in between" and len(lifts) == 2:
                    p.stop()                     # after the loop's stop check, before the wait
        p.pen_up = pen_up
        p.start(p.plot_strokes, strokes, pauses)
        waits = 0
        t0 = time.time()
        while p._worker.is_alive():
            assert time.time() - t0 < 10, "hangs"
            if p.status == "paused" and then != "stop in between":
                waits += 1
                assert p.z_up and not p.pausing
                p.stop() if then == "stop" else p.resume()
                while p.status == "paused" and p._worker.is_alive():
                    time.sleep(0.001)
            time.sleep(0.001)
        ev = []
        while not p.events.empty():
            ev.append(p.events.get())
        assert p.status == "ready", p.status
        return drawn, [d for k, d in ev if k == "pause"], [d for k, d in ev if k == "done"], waits, p
    assert run(1)[:4] == ([0, 1, 2, 3], [None], ["finished"], 1)
    assert run(1, then="stop")[:4] == ([0, 1], [None], ["stopped"], 1)
    assert run(1, then="stop in between")[:3] == ([0, 1], [None], ["stopped"])
    assert run(1, (0, 0, 1, 1), {1: "red"})[:4] == ([0, 1, 2, 3], ["red"], ["finished"], 1)
    drawn, pauses, _done, _waits, p = run(3)     # on the last path: nothing left to pause, not kept for the next plot
    assert drawn == [0, 1, 2, 3] and pauses == []
    p.start(lambda: None)
    assert not p._pause.is_set()


def test_join_paths():
    a, b, c, d = [(0, 0), (1, 0)], [(1, 0), (2, 0)], [(2.3, 0), (3, 0)], [(3.31, 0), (4, 0)]
    given = [list(p) for p in (a, b, c, d)]
    got = core.join_paths([a, b, c, d], 0.3)
    assert got == [[(0, 0), (1, 0), (2, 0), (2.3, 0), (3, 0)], d], got     # 0 and 0.3 joined, 0.31 not
    assert [a, b, c, d] == given                                          # the originals stay
    assert core.join_paths([b, a], 0.3) == [b, a]                         # neither turned nor reordered
    assert core.join_paths([], 1) == [] and core.join_paths([[], a, []], 1) == [[], a, []]


def test_sort_paths():
    import random
    rnd = random.Random(1)
    pt = lambda: (rnd.uniform(-50, 300), rnd.uniform(0, 200))
    norm = lambda ps: sorted(min(tuple(p), tuple(p[::-1])) for p in ps)
    for n in (2, 3, 40, 400):
        paths = [[pt() for _ in range(rnd.randint(1, 4))] for _ in range(n)]
        out = core.sort_paths(paths, (5000.0, 9000.0))       # a start far outside
        assert norm(out) == norm(paths), n                   # same paths, some backwards
        assert core._travel(out, (5000.0, 9000.0)) <= core._travel(paths, (5000.0, 9000.0)), n
    # each step really takes the nearest end: compare with the plain search
    got, pos, left = core.sort_paths(paths), (0.0, 0.0), list(paths)
    for p in got:
        near = min(math.dist(pos, q[e]) for q in left for e in (0, -1))
        assert abs(math.dist(pos, p[0]) - near) < 1e-9
        left.remove(p if p in left else p[::-1])
        pos = p[-1]
    line = [[(0, 0), (1, 0)], [(2, 0), (3, 0)]]
    assert core.sort_paths(line) == line and core.sort_paths([]) == [] and core.sort_paths([[]]) == [[]]
    same = [[(1, 1), (1, 1)]] * 3                            # no extent: no division by zero
    assert core.sort_paths(same) == same
    a = core.Layer("a", [[(0, 0), (1, 0)], [(9, 0), (10, 0)], [(2, 0), (3, 0)]])
    b = core.Layer("b", [[(0, 5), (1, 5)], [(10, 5), (9, 5)]])
    core.sort_layers([a, b], True)
    assert [p[0][0] for p in a.paths] == [0, 2, 9] and [p[0][0] for p in b.paths] == [10, 1], (a.paths, b.paths)
    before, after = core.sort_gain([a, b])                   # 8 + 8 + 5.83 + 9 (0/0 to 0/5 via 3/0); 1 + 6 + 5 + 8
    assert abs(before - (8 + 8 + math.hypot(3, 5) + 9)) < 1e-9 and abs(after - 20) < 1e-9, (before, after)
    core.sort_layers([a, b], False)
    assert core.sort_gain([a, b]) == [before, after]         # known without switching it on
    assert a.paths is a.source and [p[0][0] for p in b.paths] == [0, 10]


if __name__ == "__main__":
    test_mapping_and_plot()
    test_dialects()
    test_link_lost()
    test_resume_from()
    test_only_one_path()
    test_estimate_and_timing()
    test_hide_lines()
    test_fill_edges()
    test_lines_on_an_edge()
    test_hide_lines_without_strokes()
    test_style_sheets()
    test_what_cannot_be_seen()
    test_page_size()
    test_left_out()
    test_origin_and_stop()
    test_raw_tracking()
    test_typed_lines()
    test_text_and_title_block()
    test_load_svg_without_viewbox()
    test_small_drawing_enlarged()
    test_place_and_tests()
    test_thin()
    test_rotate_and_align()
    test_sort_paths()
    test_join_paths()
    test_pause()
    print("ok")

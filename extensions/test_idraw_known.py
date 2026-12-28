"""Known problems, one check each: python3 test_idraw_known.py [--headed] [name ...]

Each check says how it should be and fails today, "ok" means that all of them still do. One that passes has
been fixed: move it to the normal tests, where it has to pass from then on (test_ to test_idraw_core, _gcode
or _server, check_ to CHECKS in test_idraw_e2e). Only a failed assert counts as the known problem; what a check
needs to get that far goes through given(), so a check that no longer works is reported as broken.
No device is touched. Needs Playwright, like test_idraw_e2e.
"""
import base64
import contextlib
import html
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from playwright.sync_api import sync_playwright

import idraw_core as core
import idraw_server
import test_idraw_server
from test_idraw_e2e import click_cmd, reset, tab, wait_idle       # sets the simulator to 40 times the speed

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "idraw_demo.svg")
TMP = tempfile.TemporaryDirectory()
DRAWCORE, EBB, GRBL = "DrawCore V2.31", "EBBv13_and_above EB Firmware Version 2.7.0", "[VER:1.1h.20190830:]"
LINE, BOX = '<path %s d="M0 50H100"/>', '<rect %s x="40" y="40" width="20" height="20"/>'


def given(ok, what):
    """What the check itself needs; not the known problem."""
    if not ok:
        raise RuntimeError("this check no longer works: %s" % (what,))


def soon(holds, seconds=3):
    """Waits until holds() is true, at most that long, and tells whether it is."""
    end = time.time() + seconds
    while not holds():
        if time.time() > end:
            return False
        time.sleep(0.05)
    return True


def svg(body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" height="100mm" '
            'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 100 100">%s</svg>' % body)


def svg_file(body):
    path = os.path.join(TMP.name, "x.svg")
    with open(path, "w") as f:
        f.write(svg(body))
    return path


def lines(body, hiding=False):
    """The lines of a drawing as they are plotted, in 1/100 mm."""
    return [[(round(x, 2), round(y, 2)) for x, y in p] for lyr in core.load_svg(svg_file(body), hiding)[2] for p in lyr.paths]


class Board(core.SimTransport):
    """Answers with this version at connect and keeps the lines it gets. An EBB knows no G-code."""

    name = "/dev/cu.test"

    def __init__(self, version):
        super().__init__(1e9)
        self.version, self.lines, self.closed = version, [], False

    def send(self, line, seconds=0.0, timeout=None):
        if self.version == EBB and not re.match(r"[A-Z]{2},", line):
            raise IOError("%s -> !8 Err: Unknown command" % line)
        self.lines.append(line)
        return "ok"

    def close(self):
        self.closed = True


def connect(session, board):
    """The answer to the connect command with this board at the port."""
    class Port(core.SerialTransport):
        def __new__(cls, _port):
            return board
    real, core.SerialTransport = core.SerialTransport, Port
    try:
        return session.command({"cmd": "connect", "port": "/dev/cu.test"})
    finally:
        core.SerialTransport = real


@contextlib.contextmanager
def server(path=None):
    httpd = idraw_server.serve(path, sim=True, port=0, open_browser=False)
    httpd.handle_error = lambda *a: None            # a request that crashes the handler is one of the known problems
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------------------------------------------------------------- to test_idraw_core

def test_use_without_xlink():
    """SVG 2 writes <use href>, without the xlink: of SVG 1.1."""
    body = '<defs><path id="p" d="M10 10H50" stroke="#000"/></defs><use %s="#p"/>'
    want = lines(body % "xlink:href")
    given(len(want) == 1, want)
    assert lines(body % "href") == want, "the path is missing"


def test_style_sheet():
    """Fill, stroke and display from a <style> element count like attributes, also for Hide lines."""
    want = lines(LINE % 'fill="none" stroke="#000"' + BOX % 'fill="#fff" stroke="#000"', hiding=True)
    given(len(want) == 3, want)                     # the line in two pieces and the box
    got = lines("<style>.a{fill:none;stroke:#000}.b{fill:#fff;stroke:#000}</style>" + LINE % 'class="a"' + BOX % 'class="b"', hiding=True)
    assert got == want, "the box hides nothing: %d paths, not %d" % (len(got), len(want))
    assert not lines("<style>.c{display:none}</style>" + LINE % 'class="c" stroke="#000"'), "an element with display:none is plotted"


def test_see_through_shapes():
    """What cannot be seen hides nothing and is no line."""
    line = LINE % 'fill="none" stroke="#000"'
    for see_through in ('fill="transparent"', 'fill="#fff" fill-opacity="0"'):
        want = lines(line + BOX % 'fill="none" stroke="#000"', hiding=True)
        assert lines(line + BOX % (see_through + ' stroke="#000"'), hiding=True) == want, "a box with %s hides the line" % see_through
    for no_line in ('stroke="transparent"', 'stroke="#000" stroke-width="0"', 'stroke="#000" stroke-opacity="0"'):
        want = lines(line + BOX % 'fill="#fff" stroke="none"', hiding=True)
        assert lines(line + BOX % ('fill="#fff" ' + no_line), hiding=True) == want, "%s is plotted" % no_line


def test_console_on_grbl():
    """The pen on the board follows a line typed in the console, also on a GRBL plotter: its axes are not turned,
    and up can be the larger Z."""
    p = core.Plotter()
    p.model = "GRBL plotter A4"
    p.connect(Board(GRBL))
    p.raw("G1 X20 Y10 F3000")
    assert (p.x, p.y) == (20, 10), "the pen is at (20, 10), the board shows (%g, %g)" % (p.x, p.y)
    p.raw("G91")
    p.raw("X5")
    assert (p.x, p.y) == (25, 10), "after a relative move the board shows (%g, %g)" % (p.x, p.y)
    p.raw("G92 X0 Y0")
    assert (p.x, p.y) == (0, 0), "after G92 the board shows (%g, %g)" % (p.x, p.y)
    p.profile.update(pen_up=5, pen_down=0)
    p.raw("G1 Z5")
    assert p.z_up is True, "the pen is up, the page says down"


def test_console_on_axidraw():
    """The same for the steps of an AxiDraw."""
    p = core.Plotter()
    p.model = "AxiDraw V3/A4"
    p.connect(Board(EBB))
    p.raw("SM,1000,2400,-800")
    assert (p.x, p.y) == (10, 20), "the pen is at (10, 20), the board shows (%g, %g)" % (p.x, p.y)


# ---------------------------------------------------------------- to test_idraw_gcode

def test_axidraw_of_a_new_user():
    """An AxiDraw reads the pen heights as servo percent, higher is up. With the settings of a new user the pen
    has to be higher on the way to a line than on the line."""
    s, board = idraw_server.Session(sim=True), Board(EBB)
    s.command({"cmd": "set_model", "name": "AxiDraw V3/A4"})
    given(connect(s, board) == {"ok": True}, "connect")
    s.plotter.plot_strokes([([(10, 10), (50, 10)], None, None, 0)])
    way, line = [int(l.split(",")[2]) for l in board.lines if l.startswith("SC,5,")][:2]
    assert way > line, "upside down, servo at %d on the way and %d on the line" % (way, line)


def test_time_left():
    """The time left counts pen lifts and travel: the title block is short, but has 158 paths. At no path more
    than a fifth of the whole plot off."""
    s = idraw_server.Session(DEMO, sim=True)
    p, now, said = s.plotter, [0.0], []
    p.connect(core.SimTransport(1))
    strokes, emit = p.strokes_from_layers(s.placed())[0], p.emit
    given(len(strokes) > 100, "the title block is off")

    def spy(kind, data=None):
        if kind == "progress" and data["eta"] is not None:
            said.append((now[0], data["i"], data["eta"]))
        emit(kind, data)

    def sleep(seconds):                             # time passes with the moves only
        now[0] += seconds
    p.emit, clock = spy, lambda: now[0]
    real, core.time = core.time, types.SimpleNamespace(time=clock, monotonic=clock, sleep=sleep)
    try:
        p.plot_strokes(strokes)
    finally:
        core.time = real
    at, i, left = max(said, key=lambda t: abs(now[0] - t[0] - t[2]))
    assert abs(now[0] - at - left) <= now[0] / 5, "after path %d of %d: %.0f s left, really %.0f s" % (i, len(strokes), left, now[0] - at)


# ---------------------------------------------------------------- to test_idraw_server

def test_other_websites():
    """A page from elsewhere in the same browser can send requests to 127.0.0.1, too. Commands are taken from the
    own page only, by name localhost or by address, as from the iPad."""
    with server() as base:
        def taken(**headers):
            req = urllib.request.Request(base + "/api/cmd", b'{"cmd": "set_unit", "unit": "cm"}', headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return "error" not in json.loads(r.read())
            except urllib.error.HTTPError:
                return False
        given(taken() and taken(Origin=base), "a command of the own page is refused")
        for host in ("192.168.1.20:8765", "localhost:8765"):
            given(taken(Host=host, Origin="http://" + host), "a command of the own page at %s is refused" % host)
        wrong = [h for h in ({"Origin": "http://example.com"}, {"Origin": "null"}, {"Host": "example.com"}) if taken(**h)]
        assert not wrong, "taken with %s" % wrong


def test_bad_numbers():
    """A value that makes no sense is refused with a message, and the old one stays."""
    s, wrong = idraw_server.Session(sim=True), []
    before = dict(s.plotter.profile)
    for key, value in (("feed_draw", "0"), ("feed_draw", "-500"), ("feed_draw", "fast"), ("line_width", "-1"),
                       ("line_width", "nan"), ("pen_down", "inf")):
        try:
            answer = s.command({"cmd": "set_profile", key: value})
        except (ValueError, OverflowError):
            answer = {"crash": True}                # the page gets no answer at all
        if "error" not in answer or s.plotter.profile != before:
            wrong.append("%s %s%s" % (key, value, " (crash)" if "crash" in answer else ""))
        s.plotter.profile = dict(before)
    assert not wrong, "taken: " + ", ".join(wrong)


def test_failed_connect():
    """"Connection failed" means that there is none, here with an AxiDraw at the port and an iDraw chosen."""
    s = idraw_server.Session(sim=True)
    answer = connect(s, Board(EBB))
    assert "error" not in answer or not s.plotter.connected, "connected after the error " + answer["error"]


def test_connect_twice():
    """Connect from a second page closes the first port, or is refused."""
    s, first = idraw_server.Session(sim=True), Board(DRAWCORE)
    given(connect(s, first) == {"ok": True}, "connect")
    assert "error" in connect(s, Board(DRAWCORE)) or first.closed, "the first port stays open, nobody can close it"


def test_board_of_another_kind():
    """A GRBL board with an iDraw chosen would move along the wrong axes: refused, or a line in the log names both."""
    s = idraw_server.Session(sim=True)
    given(s.plotter.model.startswith("iDraw"), s.plotter.model)
    answer = connect(s, Board(GRBL))
    assert "error" in answer or soon(lambda: any("GRBL" in l and "iDraw" in l for l in list(s.log)), 0.5), "connected without a word"


def test_model_changed_while_connected():
    """A board gets commands of its own kind only, also after another model is chosen."""
    s, board = idraw_server.Session(sim=True), Board(DRAWCORE)
    given(connect(s, board) == {"ok": True}, "connect")
    s.command({"cmd": "set_model", "name": "AxiDraw V3/A4"})
    s.command({"cmd": "jog", "dx": 10, "dy": 0})
    given(soon(lambda: not s.plotter.busy), "the jog does not end")
    foreign = [l for l in board.lines if re.match(r"[A-Z]{2},", l)]
    assert not foreign, "a DrawCore board gets " + " ".join(foreign)


def test_pen_heights_in_a_pause():
    """The next pen is longer or shorter: while the plot waits for it, the pen can be lowered, set and raised.
    Then the plot goes on to its end."""
    s = idraw_server.Session(DEMO, sim=True)
    p, ok = s.plotter, {"ok": True}
    s.command({"cmd": "set_title_block", "corner": "off"})
    given(s.command({"cmd": "connect", "port": "Simulation"}) == ok and s.command({"cmd": "home"}) == ok, "connect and home")
    given(soon(lambda: not p.busy) and s.command({"cmd": "plot"}) == ok, "plot")
    given(soon(lambda: p.status == "paused", 20), "no pause before layer !2")
    try:
        for cmd, up in (("pen_down", False), ("nudge_z", False), ("pen_up", True)):
            answer = s.command({"cmd": cmd, "delta": 0.5})
            assert answer == ok and soon(lambda: p.z_up is up), "%s: %s" % (cmd, answer.get("error"))
        assert p.profile["pen_down"] == 5.5 and p.status == "paused", (p.profile, p.status)
        s.command({"cmd": "resume"})
        assert soon(lambda: not p.busy, 20) and s.progress["i"] == 8, "the plot does not go on: %s" % s.progress
    finally:
        p.stop()


def test_damaged_settings():
    """A settings file that cannot be read is kept, and the log says so. Now the next change overwrites it and
    all pen profiles are gone."""
    idraw_server.Session(sim=True).command({"cmd": "save_profile", "name": "Fineliner"})
    with open(core.SETTINGS_FILE) as f:
        half = f.read()[:200]                       # as after a power cut
    with open(core.SETTINGS_FILE, "w") as f:
        f.write(half)
    s, folder, kept = idraw_server.Session(sim=True), os.path.dirname(core.SETTINGS_FILE), []
    s.command({"cmd": "set_unit", "unit": "cm"})
    for name in os.listdir(folder):
        with open(os.path.join(folder, name)) as f:
            kept += [name] if f.read() == half else []
    assert kept, "overwritten"
    assert any("settings" in l.lower() for l in s.log), "not a word about it"


def test_what_is_left_out():
    """Text and images cannot be plotted. The page can tell: a snapshot of a drawing with them differs from
    one without."""
    def seen(extra):
        s = idraw_server.Session(sim=True)
        s.load_svg(svg_file(LINE % 'stroke="#000"' + extra))
        return {k: v for k, v in s.snapshot().items() if k != "strokes"}
    given(seen("") == seen(""), "two snapshots of one drawing differ")
    for extra in ('<text x="10" y="20">Hello</text>', '<image width="50" height="20" xlink:href="data:image/png;base64,iVBORw0KGgo="/>'):
        assert seen(extra) != seen(""), "nothing is said about " + extra.split()[0] + ">"


def test_pen_up_when_the_server_ends():
    """Ctrl+C, the window of the terminal closed, the Mac shut down, each in the middle of a line: the pen must not
    stay on the paper."""
    code = """if 1:
        import signal, sys, idraw_core as core, idraw_server
        signal.signal(signal.SIGINT, signal.default_int_handler)    # a shell that runs the tests in the background ignores it
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        core.SETTINGS_FILE, core.SimTransport.__init__.__defaults__ = sys.argv[2], (10.0,)
        send = core.SimTransport.send
        def spy(self, line, *args, **kw):
            print(line)
            return send(self, line, *args, **kw)
        core.SimTransport.send = spy
        idraw_server.main(["", sys.argv[1], "--sim", "--no-browser", "--port", "0"])"""

    def last(sig):
        """The last pen move after this signal."""
        proc = subprocess.Popen([sys.executable, "-u", "-c", code, DEMO, core.SETTINGS_FILE], cwd=HERE, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        limit = threading.Timer(20, proc.kill)
        limit.start()
        try:
            base = next(l for l in proc.stdout if "http://" in l).split()[-1].rstrip("/")
            for cmd in ({"cmd": "connect", "port": "Simulation"}, {"cmd": "home"}, {"cmd": "plot"}):
                test_idraw_server.wait_idle(base)
                given(test_idraw_server.call(base + "/api/cmd", cmd) == {"ok": True}, cmd)
            down = next(l for l in proc.stdout if " Z" in l and not l.startswith("G1 Z0.50"))
            next(proc.stdout)                       # the first line is on its way
            proc.send_signal(sig)
            return ([down] + [l for l in proc.stdout if " Z" in l])[-1].strip()
        finally:
            limit.cancel()
            proc.kill()
            proc.wait()
    signals = signal.SIGINT, signal.SIGHUP, signal.SIGTERM
    with ThreadPoolExecutor() as pool:
        on_paper = [s.name for s, z in zip(signals, pool.map(last, signals)) if not z.startswith("G1 Z0.50")]
    assert not on_paper, "the pen stays down after " + ", ".join(on_paper)


# ---------------------------------------------------------------- to test_idraw_e2e

def sent(page, act):
    """The commands the page sends during act()."""
    cmds = []

    def note(r):
        if "/api/cmd" in r.url:
            cmds.append(r.post_data_json["cmd"])
    page.on("request", note)
    act()
    page.wait_for_timeout(150)
    page.remove_listener("request", note)
    wait_idle(page)
    return cmds


def check_keys_behind_a_dialog(page):
    """An open dialog takes the keys: nothing moves behind it. Space on Cancel is a click on Cancel."""
    wrong = []
    for button, dialog in (("#resetBtn", "#resetDlg"), ("#refBtn", "#ref")):
        for key in ("ArrowRight", "Space", "Shift+ArrowUp"):
            page.click(button)
            given(page.locator(dialog).is_visible(), dialog)
            wrong += ["%s: %s" % (key, c) for c in sent(page, lambda: page.keyboard.press(key))]
            page.evaluate("d => document.querySelector(d).close()", dialog)
    assert not wrong, ", ".join(sorted(set(wrong)))


def check_space_on_a_button(page):
    """Space presses the button Tab has reached, as Enter does."""
    tab(page, 3)
    for key in ("Enter", "Space"):
        page.focus("#panel [data-cmd=frame]")
        cmds = sent(page, lambda: page.keyboard.press(key))
        given(key == "Space" or cmds == ["frame"], cmds)
    assert cmds == ["frame"], "Space on Trace drawing frame sends " + ", ".join(cmds)


def check_steps_by_keyboard(page):
    """Tab reaches the steps, Enter opens one."""
    for _ in range(80):
        page.keyboard.press("Tab")
        if page.evaluate("() => !!document.activeElement.closest('#steps') && document.activeElement.textContent.includes('Plot')"):
            break
    else:
        raise AssertionError("80 times Tab, and never on step 4")
    page.keyboard.press("Enter")
    assert soon(lambda: page.evaluate("() => step") == 3), "Enter does not open step 4"


def check_decimal_comma(page):
    """0,5 is 0.5."""
    try:
        for step, field, typed, value in ((2, "#line_width", "0,5", "S.state.profile.line_width"), (3, "#plX", "12,5", "S.content[0]")):
            tab(page, step)
            if step == 3:
                page.click("#adj summary")
            page.fill(field, typed)
            page.press(field, "Enter")
            read = lambda: round(page.evaluate("() => " + value), 2)
            assert soon(lambda: read() == float(typed.replace(",", ".")), 2), "%s typed into %s gives %s" % (typed, field, read())
    finally:
        page.evaluate("() => cmd('set_profile', {line_width: 0.3})")


def check_names_are_text(page):
    """A layer name comes from the file, a profile name can hold anything: both are shown as they are, never read as
    HTML. A profile with a quote in its name can be chosen again."""
    def show(name, text):
        page.evaluate("([name, data]) => cmd('open_svg', {name, data})", [name, base64.b64encode(text.encode()).decode()])
    layer, profile = '6" <i id=fromLayer>red</i>', '0.5" <i id=fromProfile>red</i>'
    with open(DEMO) as f:
        demo = f.read()
    try:
        show("names.svg", svg('<g inkscape:groupmode="layer" inkscape:label="%s">%s</g>' % (html.escape(layer), LINE % 'stroke="#000"')))
        tab(page, 3)
        given(page.evaluate("() => S.layers[0].name") == layer, "the layer is not read")
        assert page.locator("#fromLayer").count() == 0, "the name of a layer is read as HTML"
        assert layer in page.locator(".layers").text_content()
        tab(page, 2)
        page.fill("#profName", profile)
        click_cmd(page, "#profSave")
        given(soon(lambda: page.evaluate("() => S.profile_name") == profile), "the profile is not saved")
        for i in (0, page.evaluate("p => Object.keys(S.profiles).indexOf(p)", profile)):
            with page.expect_response(lambda r: "/api/cmd" in r.url):
                page.select_option("#prof", index=i)
        assert soon(lambda: page.evaluate("() => S.profile_name") == profile, 1), "a profile with a quote in its name cannot be chosen"
        assert page.locator("#fromProfile").count() == 0, "the name of a profile is read as HTML"
    finally:
        page.evaluate("p => cmd('delete_profile', {name: p})", profile)
        show("idraw_demo.svg", demo)


def check_stop_on_a_phone(page):
    """Stop is in the window of a phone, too, without scrolling sideways."""
    phone = page.context.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    try:
        p = phone.new_page()
        p.goto(page.url)
        p.wait_for_function("() => S")
        box = p.locator("#stop").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390, "Stop ends at %d px, the window at 390" % (box["x"] + box["width"])
    finally:
        phone.close()


def check_page_without_internet(page):
    """The page works in a workshop without internet, also if the server of the fonts never answers."""
    held, ctx = [], page.context.browser.new_context()
    try:
        ctx.route(lambda url: not url.startswith(page.url), lambda r: held.append(r))
        p = ctx.new_page()
        p.goto(page.url, wait_until="commit")
        assert soon(lambda: p.evaluate("() => typeof S !== 'undefined' && !!S"), 5), "nothing for 5 s, waiting for " + held[0].request.url[:28]
    finally:
        for r in held:
            r.abort()
        ctx.close()


def check_server_gone(page):
    """A click on Stop that does not get through is said, not only written to the console of the browser."""
    page.route("**/api/cmd", lambda r: r.abort("connectionrefused"))
    try:
        page.click("#stop")
        assert soon(lambda: page.evaluate("() => !!document.querySelector('.pop:popover-open, dialog[open]')"), 2), "no message"
    finally:
        page.unroute("**/api/cmd")


@contextlib.contextmanager
def plugged_in(*ports):
    """These serial ports, (name, hardware id), whatever the computer has."""
    core._import_serial()
    from serial.tools import list_ports
    real, list_ports.comports = list_ports.comports, lambda *a, **k: [types.SimpleNamespace(device=d, hwid=h, description=d) for d, h in ports]
    try:
        yield
    finally:
        list_ports.comports = real


BOARD = "/dev/cu.usbserial-10", "USB VID:PID=1A86:7523"
OTHERS = ("/dev/cu.debug-console", "n/a"), ("/dev/cu.Bluetooth-Incoming-Port", "n/a")


def check_port_plugged_in(page):
    """A plotter plugged in while the page is open appears in the list without reloading the page."""
    names = lambda: page.evaluate("() => [...$('port').options].map(o => o.value)")
    with plugged_in():
        page.evaluate("() => cmd('disconnect')")
        tab(page, 0)
        given(names() == ["Simulation"], names())
    with plugged_in(BOARD):
        page.focus("#port")
        assert soon(lambda: BOARD[0] in names(), 5), "after 5 s the list is still %s" % names()


def check_first_port(page):
    """Before the first connection a known board is chosen in the list, if there is one, never any other device."""
    session = idraw_server.Handler.session
    session.sim = False                             # started without --sim
    page.evaluate("() => cmd('disconnect')")
    chosen = []
    try:
        for ports in ((OTHERS[0], BOARD), OTHERS):
            with plugged_in(*ports):
                page.reload()
                page.wait_for_function("() => S")
                tab(page, 0)
                chosen.append(page.input_value("#port"))
        given(chosen[0] == BOARD[0], chosen)
        assert chosen[1] not in [name for name, _ in OTHERS], "chosen: " + chosen[1]
    finally:
        session.sim = True


def run(name, check, *args):
    """Runs one check; True as long as its problem is open."""
    try:
        check(*args)
        print("  FIXED %s: move it to the normal tests" % name)
    except AssertionError as err:
        print("  open  %s: %s" % (name, str(err).split("\n")[0]))
        return True
    except Exception:
        print("  BROKEN %s\n%s" % (name, traceback.format_exc(limit=-2)))
    return False


def main():
    names = [a for a in sys.argv[1:] if not a.startswith("--")]
    checks = [(n.split("_", 1)[1], fn) for n, fn in globals().items() if n.startswith(("test_", "check_")) and callable(fn)]
    checks = [(n, fn) for n, fn in checks if not names or n in names]
    given(len(checks) >= max(1, len(names)), "unknown name in %s" % names)
    still_open = 0

    def settings():                                 # each check starts with empty ones; the user's file is never touched
        core.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(dir=TMP.name), "settings.json")
    for name, fn in checks:
        if fn.__name__.startswith("test_"):
            settings()
            still_open += run(name, fn)
    in_page = [c for c in checks if c[1].__name__.startswith("check_")]
    if in_page:
        settings()
        with server(DEMO) as base, sync_playwright() as pw:
            page = pw.chromium.launch(headless="--headed" not in sys.argv).new_page(viewport={"width": 1280, "height": 690})
            page.goto(base)
            for name, fn in in_page:
                reset(page)
                still_open += run(name, fn, page)
            page.context.browser.close()
    if still_open < len(checks):
        sys.exit("%d of %d are fixed or broken" % (len(checks) - still_open, len(checks)))
    print("ok, %d known problems" % still_open)


if __name__ == "__main__":
    main()

"""Self-test for idraw_server: python3 test_idraw_server.py (uses the simulator, no browser)."""
import base64
import contextlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import idraw_core as core
import idraw_server

HERE = os.path.dirname(os.path.abspath(__file__))
DRAWCORE, EBB, GRBL = "DrawCore V2.31", "EBBv13_and_above EB Firmware Version 2.7.0", "[VER:1.1h.20190830:]"    # answers at connect


def call(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def wait_idle(base, limit=60):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = call(base + "/api/snapshot")["state"]
        if not st["busy"]:
            return st
        time.sleep(0.05)
    raise AssertionError("server stayed busy")


def open_svg():
    """Start without a drawing (double-click start), then open files from the browser."""
    httpd = idraw_server.serve(None, sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_address[1]
    cmd = lambda c, **a: call(base + "/api/cmd", dict(a, cmd=c))
    snap = lambda: call(base + "/api/snapshot")
    layers = lambda: [l["name"] for l in snap()["layers"]]
    send = lambda name, raw: cmd("open_svg", name=name, data=base64.b64encode(raw).decode())
    with open(os.path.join(HERE, "idraw_demo.svg"), "rb") as f:
        demo = f.read()
    assert snap()["tb_corner"] == "off" and not snap()["strokes"]        # a new user plots only the own drawing
    cmd("set_title_block", corner="br")
    assert snap()["strokes"] and cmd("plot")["error"].startswith("No drawing is open.")     # not the title block alone
    cmd("set_title_block", corner="off")
    for on in (True, False):
        assert cmd("set_hiding", on=on) == {"ok": True}      # nothing loaded: no crash
    assert snap()["svg_name"] == "(no SVG)" and snap()["doc_name"] == ""
    assert send("../a/Zu\u0308rich<b>.svg", demo) == {"ok": True}
    assert snap()["svg_name"] == snap()["doc_name"] == "Z\u00fcrich_b_.svg", snap()["svg_name"]
    cmd("set_title_block", corner="br")
    for i in (0, 1):
        cmd("set_layer", index=i, enabled=False)
    assert cmd("plot") == {"error": "Not connected."}         # all layers switched off by hand: the title block alone is meant
    cmd("set_title_block", corner="off")
    assert cmd("plot") == {"error": "No paths selected."}
    empty = b'<svg xmlns="http://www.w3.org/2000/svg" width="9mm" height="9mm">%s</svg>'
    for body in (b"", b"<text>Hello</text>"):
        assert send("empty.svg", empty % body) == {"ok": True}
        assert cmd("plot") == {"error": "The drawing has no lines to plot."}, body
    assert send("Z\u00fcrich_b_.svg", demo) == {"ok": True}
    assert layers()[:2] == ["1 Frame", "!2 Detail red"]
    assert "error" in send("broken.svg", b"<svg") and "error" in send("x.txt", demo)
    assert "error" in cmd("open_svg", name="x.svg", data="***") and "error" in cmd("open_svg", name="x.svg")
    assert layers()[0] == "1 Frame" and snap()["svg_error"] is None      # the drawing stays
    test = snap()["test_files"][0]
    assert cmd("load_test", name=test) == {"ok": True} and snap()["svg_name"] == test
    assert cmd("load_test", name="") == {"ok": True} and layers()[0] == "1 Frame"
    assert cmd("load_test", name=test) == {"ok": True}
    assert send("Z\u00fcrich_b_.svg", demo.replace(b"1 Frame", b"1 Changed")) == {"ok": True}   # same name, new content
    assert snap()["test_file"] == "" and layers()[0] == "1 Changed"
    assert cmd("set_hiding", on=True) == {"ok": True} and layers()[0] == "1 Changed"
    assert cmd("set_hiding", on=False) == {"ok": True}
    cmd("load_test", name="A4-landscape-accuracy.svg")       # sorting
    travel = lambda: idraw_server.core._travel([s["pts"] for s in snap()["strokes"]], (0, 0))
    before, order = travel(), snap()["strokes"]
    cmd("set_layer", index=0, pause=True)
    assert cmd("set_sorting", on=True) == {"ok": True}
    assert travel() < before / 5 and snap()["sorting"] and snap()["layers"][0]["pause"], (travel(), before)
    assert idraw_server.core.load_settings()["sorting"] is True
    assert cmd("set_sorting", on=False) == {"ok": True} and snap()["strokes"] == order
    gaps = b"""<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100"><path d="M10 10H20"/>
        <path d="M20.2 10H30"/><path d="M30.5 10H40"/><path d="M60 10H70"/></svg>"""
    assert send("gaps.svg", gaps) == {"ok": True}             # joining: gaps 0.2, 0.5 and 20 mm
    cmd("set_title_block", corner="off")
    count = lambda: len(snap()["strokes"])
    assert count() == 4 and snap()["join_gain"] == [4, 3]     # known while it is off
    assert cmd("set_joining", on=True) == {"ok": True} and count() == 3 and snap()["layers"][0]["n"] == 3
    assert idraw_server.core.load_settings()["joining"] is True
    cmd("set_profile", line_width=0.6)
    assert count() == 2
    cmd("set_transform", scale=2)                             # the gaps on the paper count: 0.4 and 1 mm
    assert count() == 3
    cmd("set_placement", mode="1:1")
    ses = idraw_server.Handler.session
    ses.progress = {"i": 1, "n": 2, "done": 1, "total": 2, "eta": None}      # stopped after path 1 of 2
    cmd("set_profile", line_width=0.3)
    assert count() == 2 and ses.progress                      # another pen for the rest: the numbers stay
    cmd("set_transform", scale=2)
    assert count() == 4 and ses.progress is None, count()
    cmd("set_placement", mode="1:1")
    assert cmd("set_joining", on=False) == {"ok": True} and count() == 4
    cmd("set_title_block", corner="br")
    send("Z\u00fcrich_b_.svg", demo)
    cmd("load_test", name="")
    assert cmd("connect", port="Simulation") == {"ok": True} and cmd("home") == {"ok": True}
    assert "error" in cmd("set_sorting", on=True) and not snap()["sorting"]
    assert "error" in cmd("set_joining", on=True) and not snap()["joining"]
    assert "error" in send("busy.svg", demo)                 # not while the machine moves
    wait_idle(base)
    assert "error" in cmd("pause")                           # nothing runs
    cmd("set_layer", index=1, pause=False)
    assert cmd("plot") == {"ok": True}
    t0 = time.time()
    while snap()["state"]["status"] != "plotting":
        assert time.time() - t0 < 5
    assert cmd("pause") == {"ok": True}
    while snap()["state"]["status"] != "paused":
        assert time.time() - t0 < 60
        time.sleep(0.05)
    s = snap()
    assert s["pause_layer"] is None and s["state"]["z_up"] and not s["state"]["pausing"]
    i = s["progress"]["i"]
    time.sleep(0.5)
    assert snap()["progress"]["i"] == i                      # it really waits
    assert cmd("set_title_block", corner="br") != {"ok": True}
    for c in idraw_server.PLOT_LOCKED:                       # the drawing is locked, paused or not
        assert "Not while plotting" in cmd(c).get("error", ""), c
    assert cmd("set_unit", unit="cm") == {"ok": True} and cmd("load_profile", name="Default") == {"ok": True}
    assert snap()["strokes"] == s["strokes"]
    assert cmd("stop") == {"ok": True}
    assert wait_idle(base)["status"] == "ready" and snap()["progress"]["i"] == i
    assert cmd("set_unit", unit="mm") == {"ok": True} and cmd("rotate", step=90) == {"ok": True}   # free again
    cmd("set_title_block", corner="br")                      # the title block keeps its strokes during a plot
    assert cmd("plot") == {"ok": True}
    while snap()["state"]["status"] != "plotting":
        time.sleep(0.01)
    before = snap()["strokes"]
    assert cmd("set_unit", unit="in") == {"ok": True} and snap()["strokes"] == before
    cmd("stop")
    wait_idle(base)
    assert snap()["strokes"] != before
    httpd.shutdown()


def other_websites():
    """A page from elsewhere in the same browser can send requests to 127.0.0.1, too. Only the own page is answered,
    as localhost, by address or by a name in the local network, as from the iPad."""
    httpd = idraw_server.serve(None, sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_address[1]

    def answer(path, data=None, **headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, data, headers), timeout=5) as r:
                return r.read()
        except urllib.error.HTTPError as err:
            assert err.code == 403, err.code
            return None
    session, cm, mm = idraw_server.Handler.session, b'{"cmd": "set_unit", "unit": "cm"}', b'{"cmd": "set_unit", "unit": "mm"}'
    own = [{}, {"Origin": base}] + [{"Host": h, "Origin": "http://" + h} for h in
                                    ("192.168.1.20:8765", "localhost:8765", "Toms-Mac.local:8765", "studio:8765", "[fe80::1]:8765")]
    for h in own:
        assert answer("/api/cmd", cm, **h) == b'{"ok": true}' and session.unit == "cm", h
        assert answer("/api/cmd", mm, **h) == b'{"ok": true}' and session.unit == "mm", h
        assert answer("/", **h) and answer("/api/snapshot", **h), h
    rebound = {"Host": "example.com:8765", "Origin": "http://example.com:8765"}         # its own name points to 127.0.0.1
    for h in ({"Origin": "http://example.com"}, {"Origin": "null"}, {"Origin": "http://localhost:1"}, rebound,
              {"Host": "example.com"}, {"Host": "127.0.0.1.example.com"}, {"Host": "x.local.example.com"}, {"Host": ""}):
        assert answer("/api/cmd", cm, **h) is None and session.unit == "mm", h
        assert answer("/api/snapshot", **h) is None and answer("/", **h) is None, h      # the drawing stays here, too
    httpd.shutdown()


def bad_numbers():
    """A value that makes no sense is refused with a message and the old one stays; 0,5 is 0.5. Every command gets an answer."""
    s = idraw_server.Session(sim=True)
    p, before = s.plotter, dict(s.plotter.profile)
    for key, value in (("feed_draw", "0"), ("feed_draw", "-500"), ("feed_travel", "fast"), ("line_width", "-1"), ("line_width", 0),
                       ("line_width", "nan"), ("pen_down", "inf"), ("pen_up", ""), ("pen_up", None), ("feed_draw", "1e999")):
        answer = s.command({"cmd": "set_profile", key: value, "pen_down" if key == "pen_up" else "pen_up": 1})
        assert "has to be a number" in answer.get("error", ""), (key, value, answer)
        assert p.profile == before, (key, value)            # nor is the good value beside it taken
    for key, value, want in (("line_width", "0,5", 0.5), ("pen_up", "1,25", 1.25), ("pen_down", "-3", -3.0),
                             ("feed_draw", "1500,9", 1500), ("feed_travel", 0.4, 1)):
        assert s.command({"cmd": "set_profile", key: value}) == {"ok": True} and p.profile[key] == want, (key, value)
    paper = s.paper
    for w, h in ((0, 100), (100, -1), ("x", 100), (None, None), ("nan", 100)):
        assert "error" in s.command({"cmd": "set_paper", "w": w, "h": h}) and s.paper == paper, (w, h)
    assert s.command({"cmd": "set_paper", "w": "100,5", "h": 80}) == {"ok": True} and s.paper == (100.5, 80)
    s.load_svg(os.path.join(HERE, "idraw_demo.svg"))
    tf = s.cur_tf()
    for a in ({"x": "nan"}, {"y": "inf"}, {"scale": "nan"}, {"rot": "inf"}, {"x": None}):
        assert "error" in s.command(dict(a, cmd="set_transform")) and s.cur_tf() == tf, a
    httpd = idraw_server.serve(os.path.join(HERE, "idraw_demo.svg"), sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base, print_exc = "http://127.0.0.1:%d" % httpd.server_address[1], idraw_server.traceback.print_exc
    idraw_server.traceback.print_exc = lambda: None          # expected here, no need to see them
    try:
        assert call(base + "/api/cmd", {"cmd": "connect", "port": "Simulation"}) == {"ok": True}
        for a in ({"cmd": "jog", "dx": "far"}, {"cmd": "goto", "x": []}, {"cmd": "set_layer", "index": "a"},
                  {"cmd": "plot", "start": "a"}, {"cmd": "nudge_z", "delta": "nan"}):
            assert call(base + "/api/cmd", a)["error"].startswith(a["cmd"] + " failed"), a
        for body in (b"[1]", b"{", b"\xff"):
            try:
                urllib.request.urlopen(base + "/api/cmd", body, timeout=5)
                raise AssertionError(body)
            except urllib.error.HTTPError as err:
                assert err.code == 400, body
    finally:
        idraw_server.traceback.print_exc = print_exc
    httpd.shutdown()


def damaged_settings():
    """A settings file that cannot be read is kept, with the pen profiles in it, and the page says so. A save that does not
    get to its end leaves the old file as it was."""
    core, keep = idraw_server.core, idraw_server.core.SETTINGS_FILE

    def read(name):
        with open(name) as f:
            return f.read()
    with tempfile.TemporaryDirectory() as folder:
        core.SETTINGS_FILE = os.path.join(folder, "settings.json")
        assert core.load_settings() == {}                    # a new user: nothing to say
        s = idraw_server.Session(sim=True)
        assert s.settings_error is None and s.snapshot()["settings_error"] is None and not s.log
        s.command({"cmd": "save_profile", "name": "Fineliner"})
        whole, fsync = read(core.SETTINGS_FILE), os.fsync
        assert os.listdir(folder) == ["settings.json"] and "Fineliner" in idraw_server.Session(sim=True).profiles

        def disk_full(_fd):
            raise OSError("no space")
        os.fsync = disk_full
        try:
            s.command({"cmd": "save_profile", "name": "Brush"})
            raise AssertionError("saved on a full disk")
        except OSError:
            assert read(core.SETTINGS_FILE) == whole
        finally:
            os.fsync = fsync
        for half in (whole[:200], "", "\0" * 300):           # as after a power cut
            with open(core.SETTINGS_FILE, "w") as f:
                f.write(half)
            s = idraw_server.Session(sim=True)
            assert s.profiles == {"Default": core.DEFAULT_PROFILE} and "damaged" not in s.settings
            assert "settings.json.damaged" in s.snapshot()["settings_error"] and s.log[0] == "! " + s.settings_error
            s.command({"cmd": "set_unit", "unit": "cm"})     # writes the new file
            assert read(core.SETTINGS_FILE + ".damaged") == half and '"cm"' in read(core.SETTINGS_FILE)
            assert idraw_server.Session(sim=True).settings_error is None        # said once
    core.SETTINGS_FILE = keep


def awake_while_plotting():
    """A Mac on battery must not fall asleep while a plot runs or waits for a pen, and may do so at any other time."""
    def soon(holds, what):
        t0 = time.time()
        while not holds():
            assert time.time() - t0 < 10, what
            time.sleep(0.01)
    s = idraw_server.Session(sim=True)
    short = "".join('<path d="M10 %dH15"/>' % y for y in range(10, 90))      # a pause comes soon
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">%s</svg>' % short
    assert s.open_svg("short.svg", base64.b64encode(svg.encode()).decode()) == {"ok": True}
    p, mac = s.plotter, sys.platform == "darwin"
    run = lambda *cmds: [s.command({"cmd": c, "port": "Simulation", "dx": 5}) for c in cmds]
    for last in ("resume", "stop", "disconnect"):
        run("connect", "jog")
        soon(lambda: not p.busy, "jog")
        time.sleep(0.1)
        assert s.awake is None
        run("plot")
        soon(lambda: p.status == "plotting", "plot")
        if mac:
            soon(lambda: s.awake, "nothing keeps the Mac awake")
            pid = s.awake.pid
            soon(lambda: "pid %d(caffeinate)" % pid in subprocess.run(["pmset", "-g", "assertions"], capture_output=True, text=True).stdout, "pmset")
        p.pause()
        soon(lambda: p.status == "paused", "paused")
        assert not mac or s.awake and s.awake.pid == pid and s.awake.poll() is None
        run(last)
        if last == "resume":
            soon(lambda: p.status == "plotting", "resumed")
            assert not mac or s.awake.pid == pid
            run("stop")
        soon(lambda: not p.busy and s.awake is None, "still kept awake after " + last)
        if mac:
            assert subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode, "caffeinate still runs"


def one_at_a_time():
    """A second start without options opens the page of the Plotter Studio that runs, whichever port it has. With options,
    or if another program is at the port, the next free one is taken, also where the system lets two servers share a port."""
    class Taken(Exception):
        pass

    def serve(*_, port, **__):
        raise Taken(port)

    def start(ports, *options):
        """The port a start with these options takes, or the page it opens instead."""
        idraw_server.PORTS = ports
        opened.clear()
        try:
            idraw_server.main([""] + list(options))
        except Taken as t:
            return t.args[0]
        return opened[0]

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    real, opened = (idraw_server.serve, idraw_server.PORTS, idraw_server.webbrowser.open, idraw_server.ThreadingHTTPServer), []
    studio, other = idraw_server.serve(None, sim=True, port=0, open_browser=False), ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    for httpd in (studio, other):
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with socket.create_server(("127.0.0.1", 0)) as s:
        free = s.getsockname()[1]
    p, web = studio.server_address[1], other.server_address[1]
    try:
        idraw_server.serve, idraw_server.webbrowser.open = serve, opened.append
        with socket.create_server(("127.0.0.1", 0)) as mute:          # takes a connection and never says a word
            assert start([web, free, mute.getsockname()[1], p]) == "http://127.0.0.1:%d/" % p      # not the first, nor the free one
            assert start([mute.getsockname()[1], web, free]) == free
        for options in (["--sim"], ["--lan"], ["x.svg"]):
            assert start([web, p, free], *options) == free, options
        assert start([], "--port", str(free)) == free and start([], "--port", "0") == 0
        try:
            start([], "--port", str(web))
            raise AssertionError("took a port that is in use")
        except SystemExit as e:
            assert e.code.startswith("Port %d is not free." % web), e.code
        # with --lan the address for the iPad is one of this computer and not the one that only works on it
        idraw_server.serve, idraw_server.ThreadingHTTPServer = real[0], lambda at, handler: real[3](("127.0.0.1", at[1]), handler)
        with contextlib.redirect_stdout(io.StringIO()) as said:
            idraw_server.serve(None, sim=True, port=0, lan=True, open_browser=False).server_close()
        for ip in re.findall(r"LAN.*//([\d.]+):", said.getvalue()):    # nothing without a network
            assert not ip.startswith("127."), said.getvalue()
            with socket.create_server((ip, 0)):
                pass
    finally:
        idraw_server.serve, idraw_server.PORTS, idraw_server.webbrowser.open, idraw_server.ThreadingHTTPServer = real
        studio.shutdown()
        other.shutdown()


def start_files():
    """The start files find a Python with lxml, hand the options on, and tell what is missing. The one for Linux keeps its
    window open after an error; the one for Windows can only be looked at here."""
    root = os.path.dirname(HERE)
    mac, linux, windows = ("Plotter Studio." + end for end in ("command", "sh", "bat"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = os.path.join(tmp, "Plotter & Stüdio")
        os.makedirs(os.path.join(folder, "extensions"))
        with open(os.path.join(folder, "extensions", "idraw_server.py"), "w") as f:
            f.write("import sys\nprint(sys.argv[1:])\nsys.exit('--fail' in sys.argv)\n")
        for name in (mac, linux):
            assert os.access(os.path.join(root, name), os.X_OK), name
            shutil.copy(os.path.join(root, name), folder)
        os.symlink(os.path.join(folder, linux), os.path.join(tmp, "link"))

        def run(shell, path, *options, **env):
            done = subprocess.run([shell, os.path.join(tmp, path)] + list(options), input="", capture_output=True, text=True, env=dict(os.environ, **env))
            return done.returncode, done.stdout
        wait = "Press Enter to close this window. "
        for shell in ("/bin/sh", "/bin/dash", "/bin/bash"):
            if not os.path.exists(shell):
                continue
            for path in (os.path.join(folder, mac), os.path.join(folder, linux), "link"):
                assert run(shell, path, "a b.svg", "--lan") == (0, "['a b.svg', '--lan']\n"), (shell, path)
                assert run(shell, path, "--fail") == (1, "['--fail']\n" + (wait if path != os.path.join(folder, mac) else "")), (shell, path)
        with open(os.path.join(folder, mac)) as f:              # no Python with lxml anywhere
            text = re.sub(r"for py in python3.*; do", "for py in python3 nowhere; do", f.read())
        with open(os.path.join(folder, mac), "w") as f:
            f.write(text)
        for system, hint in (("Darwin", "python3 -m pip install lxml"), ("Linux", "sudo apt install python3-lxml")):
            for name, body in (("python3", "exit 1"), ("uname", "echo " + system)):
                with open(os.path.join(tmp, name), "w") as f:
                    f.write("#!/bin/sh\n%s\n" % body)
                os.chmod(os.path.join(tmp, name), 0o755)
            code, said = run("/bin/sh", os.path.join(folder, linux), PATH=tmp + os.pathsep + os.environ["PATH"])
            assert code == 1 and "with lxml" in said and hint in said and said.endswith(wait), said
    with open(os.path.join(root, windows), "rb") as f:
        bat = f.read()
    assert bat.isascii() and bat.count(b"\n") == bat.count(b"\r\n") > 10      # cmd can miss a label in a file without the CR
    assert re.findall(rb"goto (\w+)", bat) == re.findall(rb"(?m)^:(\w+)", bat) and rb'"%~dp0extensions\idraw_server.py" %*' in bat


def pen_up_when_the_server_ends():
    """Ctrl+C, the window of the terminal closed, the computer shut down, each in the middle of a line that takes more
    than 5 s: the plot stops and the pen goes up before the server ends. Only a second Ctrl+C does not wait."""
    code = """if 1:
        import signal, sys, idraw_core as core, idraw_server
        signal.signal(signal.SIGINT, signal.default_int_handler)    # a shell that runs the tests in the background ignores it
        signal.signal(signal.SIGHUP, signal.SIG_IGN if sys.argv[3] == "nohup" else signal.SIG_DFL)
        core.SETTINGS_FILE, core.SimTransport.__init__.__defaults__ = sys.argv[2], (1.5,)
        send, close = core.SimTransport.send, core.SimTransport.close
        def spy(self, line, *args, **kw):
            print(line, file=sys.stderr)
            return send(self, line, *args, **kw)
        def closed(self):
            print("closed", file=sys.stderr)
        core.SimTransport.send, core.SimTransport.close = spy, closed
        if sys.argv[3] == "windows":            # calls a function of the program in a thread of its own, and ends the program when that returns
            import ctypes, os, threading, types
            sys.platform, ctypes.WINFUNCTYPE = "win32", ctypes.CFUNCTYPE
            ctypes.windll = types.SimpleNamespace(kernel32=types.SimpleNamespace(SetConsoleCtrlHandler=lambda f, add: handlers.append(f)))
            handlers, close_window = [], lambda: (handlers[0](0), handlers[0](2), os._exit(9))
            signal.signal(signal.SIGUSR1, lambda *_: threading.Thread(target=close_window, daemon=True).start())
        idraw_server.main(["", sys.argv[1], "--sim", "--no-browser", "--port", "0"])"""

    def last(case):
        """What the plotter gets after these signals, and the seconds until the server has ended (None: it goes on)."""
        name, start, signals = case
        proc = subprocess.Popen([sys.executable, "-u", "-c", code, os.path.join(HERE, "idraw_demo.svg"),
                                 os.path.join(tmp, name + ".json"), name], cwd=HERE, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        limit = threading.Timer(30, proc.kill)
        limit.start()
        try:
            base = next(l for l in proc.stdout if "http://" in l).split()[-1].rstrip("/")
            for cmd in [{"cmd": "connect", "port": "Simulation"}] + [{"cmd": c} for c in start]:
                assert call(base + "/api/cmd", cmd) == {"ok": True}, cmd
            down = next(l for l in proc.stderr if l.startswith("G1 Z5.00"))
            if "plot" in start:
                assert next(proc.stderr).startswith("G1 X"), "the first line of the drawing"
            if name == "window":
                proc.stdout.close()                 # nobody reads any more what is printed
            t0 = time.time()
            for sig in signals:
                proc.send_signal(sig)
                time.sleep(0.2)
            if name == "nohup":                     # goes on with the second line of the drawing
                assert next(proc.stderr).startswith("G1 X") and proc.poll() is None
                return [down], None
            rest = [l.strip() for l in proc.stderr if l.startswith(("G1 Z", "closed", "Traceback"))]
            proc.wait()
            return rest, time.time() - t0
        finally:
            limit.cancel()
            proc.kill()
            proc.wait()
            proc.stdout.close()
            proc.stderr.close()

    INT, HUP, TERM = signal.SIGINT, signal.SIGHUP, signal.SIGTERM
    cases = [("ctrl_c", ["plot"], [INT]), ("window", ["plot"], [HUP, HUP, HUP]), ("shut_down", ["plot"], [TERM, TERM]),
             ("ctrl_c_then_window", ["plot"], [INT, HUP]), ("lowered_by_hand", ["pen_down"], [INT]),
             ("windows", ["pen_down"], [signal.SIGUSR1]), ("ctrl_c_twice", ["plot"], [INT, INT]), ("nohup", ["plot"], [HUP])]
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(len(cases)) as pool:
        for (name, _, _), (rest, seconds) in zip(cases, pool.map(last, cases)):
            if name == "ctrl_c_twice":
                assert rest == [] and seconds < 3, (name, rest, seconds)
            elif name != "nohup":
                assert rest == ["G1 Z0.50 F5000", "closed"], (name, rest)
                assert seconds < 3 if name in ("lowered_by_hand", "windows") else seconds > 5, (name, seconds)


def events(base):
    """The events of a new connection to the server, as (kind, data)."""
    with urllib.request.urlopen(base + "/api/events", timeout=5) as r:
        while True:
            kind, data, _ = [r.readline().decode() for _ in range(3)]
            yield kind.split(": ")[1].strip(), json.loads(data[6:])


def drawing_sent_when_changed():
    """The strokes of the drawing go to a page again only when something about them changed."""
    httpd = idraw_server.serve(os.path.join(HERE, "idraw_demo.svg"), sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_address[1]
    cmd = lambda c, **a: call(base + "/api/cmd", dict(a, cmd=c))
    whole = lambda: call(base + "/api/snapshot")["strokes"]
    snapshot = lambda page: next(data for kind, data in page if kind == "snapshot")
    cmd("set_title_block", corner="br")
    page = events(base)
    first = snapshot(page)
    n = sum(s["layer"] != first["tb_index"] for s in first["strokes"])
    assert first["keep"] == 0 and first["strokes"] == whole() and n == 8, (first["keep"], n)
    cmd("set_unit", unit="cm")
    s = snapshot(page)                                       # only the title block, it shows the unit
    assert s["keep"] == n and s["strokes"] and first["strokes"][:n] + s["strokes"] == whole(), s["keep"]
    second = events(base)
    s = snapshot(second)                                     # a page opened later has nothing to keep
    assert s["keep"] == 0 and s["strokes"] == whole()
    cmd("rotate", step=90)
    for p in (page, second):
        s = snapshot(p)
        assert s["keep"] == 0 and s["strokes"] == whole()
    cmd("set_title_block", corner="off")
    s = snapshot(page)
    assert s["keep"] == n and s["strokes"] == [] and len(whole()) == n
    httpd.shutdown()


def drawing_reused():
    """A snapshot takes over the drawing of the last one until something about it changes. Requests run in
    threads: a command that comes in while a snapshot is made must not leave an old drawing behind."""
    s = idraw_server.Session(os.path.join(HERE, "tests", "A4-landscape-accuracy.svg"), sim=True)
    placed = s.placed

    def run(c, **args):
        assert s.command(dict(args, cmd=c)) == {"ok": True}, (c, args)

    def fresh():
        s.drawn = None
        for lyr in s.layers:
            lyr.placed = None
        return s.snapshot()
    run("reset")
    run("set_paper", w=420, h=297)
    first = s.snapshot()["strokes"][0]
    run("set_unit", unit="cm")
    assert s.snapshot()["strokes"][0] is first
    for name, do, undo in (("set_layer", {"index": 0, "enabled": False}, {"index": 0, "enabled": True}),
                           ("set_placement", {"mode": "center"}, {"mode": "1:1"}),
                           ("set_paper", {"w": 100, "h": 80}, {"w": 420, "h": 297}),
                           ("load_test", {"name": "A4-landscape-line-width.svg"}, {"name": ""}),
                           ("set_sorting", {"on": True}, {"on": False}),
                           ("set_sorting", {"on": False}, {"on": True}),                # stays on: neighbours follow each other
                           ("set_joining", {"on": True}, {"on": False}),
                           ("set_joining", {"on": False}, {"on": True}),
                           ("set_profile", {"line_width": 2}, {"line_width": 0.3}),     # more paths meet
                           ("set_transform", {"scale": 0.5}, {"scale": 1}),
                           ("rotate", {"step": 90}, {"step": -90})):
        for early, quick in ((True, True), (True, False), (False, True), (False, False)):
            def between():
                s.placed = placed
                if early:                                    # the command comes before the layers are placed, or after
                    run(name, **do)
                    return placed()
                layers = placed()
                run(name, **do)
                return layers
            s.drawn, s.placed = None, between
            s.snapshot()
            if not quick:                                    # undone after the next snapshot, or before
                assert s.snapshot() == fresh(), (name, early)
            run(name, **undo)
            assert s.snapshot() == fresh(), (name, early, quick, "undone")
    for d in ("M1 1V20M50 1V20M2 1V20", "M1 1V20M2 1V20M50 1V20"):      # the same when sorted, as in the file not
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="80mm" viewBox="0 0 100 80"><path d="%s"/></svg>' % d
        assert s.open_svg("a.svg", base64.b64encode(svg.encode()).decode()) == {"ok": True}
        assert s.snapshot() == fresh(), d


class Board(core.SimTransport):
    """A board at a serial port: answers with this version at connect and keeps the lines it gets. An EBB knows no G-code."""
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


def connect(session, board, port="/dev/cu.test"):
    """The answer to the connect command with this board at the port."""
    class Port(core.SerialTransport):
        def __new__(cls, _port):
            return board
    real, core.SerialTransport = core.SerialTransport, Port
    try:
        return session.command({"cmd": "connect", "port": port})
    finally:
        core.SerialTransport = real


def heights_of_an_axidraw():
    """Its pen heights are percent of the servo's travel, higher is up. So it has profiles of its own: right for a new user,
    and those of an iDraw, in mm, stay what they are when the model changes and comes back."""
    with tempfile.TemporaryDirectory() as folder:
        keep, core.SETTINGS_FILE = core.SETTINGS_FILE, os.path.join(folder, "settings.json")
        s, board = idraw_server.Session(sim=True), Board(EBB)
        p, do = s.plotter, lambda cmd, **a: s.command(dict(a, cmd=cmd))
        do("set_profile", pen_up=1)
        do("save_profile", name="Brush")
        assert do("set_model", name="AxiDraw V3/A4") == {"ok": True} and p.profile == core.EBB_PROFILE
        assert connect(s, board) == {"ok": True}
        p.plot_strokes([([(10, 10), (50, 10)], None, None, 0)])
        way, line = [int(l.split(",")[2]) for l in board.lines if l.startswith("SC,5,")][:2]
        assert way > line, "upside down, servo at %d on the way and %d on the line" % (way, line)
        assert "SP,0,300" in board.lines                    # the carriage waits for the servo
        for wrong in (101, "-1", "up"):
            assert "from 0 to 100" in do("set_profile", pen_down=wrong)["error"] and p.profile == core.EBB_PROFILE
        p.nudge_z(39)
        assert p.profile["pen_up"] == 99
        p.nudge_z(5)
        assert p.profile["pen_up"] == 100
        for cmd in ("home", "cycle", "test_stroke", "frame", "jog", "goto", "pen_toggle", "set_origin", "release_motors", "origin_by_hand",
                    "motors_off"):                          # the board refuses G-code
            assert do(cmd, x=5, dx=5) == {"ok": True}, cmd
            p._worker.join(5)
            assert p.status != "error", (cmd, board.lines[-1:], list(s.log)[-2:])
        do("disconnect")
        do("save_profile", name="Fineliner")
        assert list(s.profiles) == ["Default", "Fineliner"] and s.snapshot()["kind"] == "ebb"
        assert do("set_model", name="iDraw A3") == {"ok": True}
        assert list(s.profiles) == ["Default", "Brush"] and s.profile_name == "Brush" and p.profile["pen_up"] == 1
        do("load_profile", name="Default")
        do("set_model", name="AxiDraw V3/A3")
        s = idraw_server.Session(sim=True)                  # the next start
        assert s.profile_name == "Fineliner" and s.plotter.profile["pen_up"] == 100
        s.command({"cmd": "set_model", "name": "iDraw A4"})
        assert s.profile_name == "Default" and s.plotter.profile == core.DEFAULT_PROFILE
        core.SETTINGS_FILE = keep


def connecting():
    """Nothing is connected after an error, and its port is closed. The answer of the board has to fit the chosen model, else
    it would move along the wrong axes. One connection at a time, and the model stays of its kind while it lasts."""
    A4 = {"drawcore": "iDraw A4", "grbl": "GRBL plotter A4", "ebb": "AxiDraw V3/A4"}
    for kind, model in A4.items():
        for version in (DRAWCORE, EBB, GRBL):
            s, board, real = idraw_server.Session(sim=True), Board(version), core.board_dialect(version)
            p, do = s.plotter, lambda cmd, **a: s.command(dict(a, cmd=cmd))
            do("set_model", name=model)
            answer = connect(s, board)
            if real != kind:
                assert answer["kind"] == real and model in answer["error"] and core.KINDS[real] in answer["error"], answer
                assert not p.connected and p.status == "disconnected" and board.closed and not board.lines, (model, version)
                assert do("set_model", name=A4[real]) == {"ok": True} and connect(s, board) == {"ok": True}    # what the page does
                continue
            assert answer == {"ok": True} and p.connected and not board.closed
            for other in A4.values():
                assert ("error" in do("set_model", name=other)) == (other != model) and p.model == model, (model, other)
            second = Board(version)
            assert connect(s, second) == {"ok": True} and "already" in connect(s, second, "/dev/cu.other")["error"]
            assert not second.lines and not board.closed and p.transport is board
            p.home()
            for m in p.models:                              # the same kind in another size, the travel for Home changes
                if m != model and p.models[m][2] == kind:
                    assert p.homed and do("set_model", name=m) == {"ok": True} and p.homed == (kind != "drawcore"), m
                    break
    assert core.load_settings()["last_port"] == "/dev/cu.test"

    class Dies(Board):
        def send(self, *_a, **_k):
            raise IOError("cable")
    s, board = idraw_server.Session(sim=True), Dies(DRAWCORE)
    s.command({"cmd": "set_model", "name": "iDraw A4"})
    assert "cable" in connect(s, board)["error"] and not s.plotter.connected and board.closed

    class Slow(Board):
        def open(self):
            opened.append(self)
            time.sleep(0.1)
            return super().open()
    opened, board = [], Slow(DRAWCORE)                      # clicked twice before the board has answered
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(lambda _: connect(s, board), range(4))) == [{"ok": True}] * 4 and opened == [board]
    s.command({"cmd": "disconnect"})
    assert board.closed and connect(s, None, "Simulation") == {"ok": True}
    for model in A4.values():                               # the simulator takes every kind
        assert s.command({"cmd": "set_model", "name": model}) == {"ok": True}, model


def own_plotters():
    """A plotter that is not in the list: name, travel and board, kept in the settings, chosen like a model, and deleted
    again. The built-in ones stay as they are."""
    with tempfile.TemporaryDirectory() as folder:
        keep, core.SETTINGS_FILE = core.SETTINGS_FILE, os.path.join(folder, "settings.json")
        s = idraw_server.Session(sim=True)
        p, do = s.plotter, lambda cmd, **a: s.command(dict(a, cmd=cmd))
        wall = dict(name=" Wall plotter ", w="900,5", h=600, kind="grbl")
        for wrong in ({"name": " "}, {"name": None}, {"name": "iDraw A4"}, {"w": 0}, {"h": -1}, {"w": "wide"}, {"w": "inf"}, {"kind": "x"}, {"kind": None}):
            assert "error" in do("save_plotter", **dict(wall, **wrong)) and not s.own and p.model == "iDraw A4", wrong
        assert do("save_plotter", **wall) == {"ok": True}
        assert (p.model, p.dialect, p.models[p.model]) == ("Wall plotter", "grbl", (900.5, 600, "grbl"))
        tested, core.TESTED = core.TESTED, {"iDraw A1"}
        snap = s.snapshot()
        core.TESTED = tested
        assert snap["own"] == ["Wall plotter"] and ["Wall plotter", "Wall plotter"] in snap["models"] and ["iDraw A4", "iDraw A4 (untested)"] in snap["models"]
        s = idraw_server.Session(sim=True)                  # the next start
        p = s.plotter
        assert (p.model, p.models[p.model]) == ("Wall plotter", (900.5, 600, "grbl")) and "Wall plotter" not in core.MODELS
        assert connect(s, Board(GRBL)) == {"ok": True}
        p.home()
        assert s.snapshot()["model_sizes"][p.model][:2] == (900.5, 600) and p.bounds_known
        assert "error" in do("save_plotter", **dict(wall, kind="ebb")) and s.own["Wall plotter"][2] == p.dialect == "grbl"
        assert do("save_plotter", **dict(wall, w=800)) == {"ok": True} and p.models[p.model][0] == 800 and len(s.own) == 1      # changed
        assert "error" in do("delete_plotter", name="iDraw A4") and "error" in do("delete_plotter")
        s.settings["time_factor"] = {"Wall plotter": 1.2}
        assert do("delete_plotter", name="Wall plotter") == {"ok": True}
        assert p.model == "GRBL plotter A4" and "Wall plotter" not in p.models and p.connected
        do("disconnect")
        do("save_plotter", **dict(wall, kind="drawcore"))
        assert p.profile == core.DEFAULT_PROFILE and connect(s, Board(DRAWCORE)) == {"ok": True}
        p.home()
        assert "G1 X600.0 Y0 F5000" in p.transport.lines    # Home goes by its own travel
        do("save_plotter", **dict(wall, kind="drawcore", h=500))
        assert not p.homed and not p.bounds_known           # it went by the old one
        do("disconnect")
        do("set_model", name="AxiDraw V3/A4")
        assert do("delete_plotter", name="Wall plotter") == {"ok": True} and p.model == "AxiDraw V3/A4"      # another one is chosen
        s = idraw_server.Session(sim=True)
        assert not s.own and s.plotter.model == "AxiDraw V3/A4" and not s.settings["time_factor"]
        s.settings["model"] = "gone"
        core.save_settings(s.settings)
        assert idraw_server.Session(sim=True).plotter.model == "iDraw A4"
        core.SETTINGS_FILE = keep


def kept_for_the_next_start():
    """The drawing, how it lies and how far its plot is come back after a new start, also when the program was killed. What
    does not fit is left alone and never keeps the program from starting."""
    core, demo, load = idraw_server.core, os.path.join(HERE, "idraw_demo.svg"), idraw_server.core.load_svg
    kept, copy = core.SETTINGS_FILE + ".plot", core.SETTINGS_FILE + ".svg"
    code = """if 1:
        import sys, idraw_core as core, idraw_server
        core.SETTINGS_FILE, core.SimTransport.__init__.__defaults__ = sys.argv[2], (6.0,)
        idraw_server.main(["", sys.argv[1], "--sim", "--no-browser", "--port", "0"])"""

    def read(name):
        with open(name) as f:
            return f.read()

    def write(name, text):
        with open(name, "w") as f:
            f.write(text)

    def start(path=None):
        s = idraw_server.Session(path, sim=True)
        return s, s.svg_name, s.progress and s.progress["i"]

    def do(s, cmd, **args):
        assert s.command(dict(args, cmd=cmd)) == {"ok": True}, cmd
        s.keep()

    def cut_off(sig):
        """Plots in a program of its own and ends that; the last path it has told about."""
        proc = subprocess.Popen([sys.executable, "-u", "-c", code, demo, core.SETTINGS_FILE], cwd=HERE, text=True, stdout=subprocess.PIPE)
        limit = threading.Timer(60, proc.kill)
        limit.start()
        try:
            base, t0 = next(l for l in proc.stdout if "http://" in l).split()[-1].rstrip("/"), time.time()
            for cmd, args in (("connect", {"port": "Simulation"}), ("set_layer", {"index": 1, "pause": False}), ("set_transform", {"x": 20}), ("plot", {})):
                assert call(base + "/api/cmd", dict(args, cmd=cmd)) == {"ok": True}, cmd
            while time.time() - t0 < 2 or i < 1:            # longer than a second, so that it is written twice
                i = (call(base + "/api/snapshot")["progress"] or {"i": 0})["i"]
                time.sleep(0.02)
            proc.send_signal(sig)
            proc.wait()
            return i
        finally:
            limit.cancel()
            proc.kill()
            proc.wait()
            proc.stdout.close()
    with tempfile.TemporaryDirectory() as folder:
        other, line = os.path.join(folder, "other.svg"), '<path stroke="#000" d="M0 0H9"/>'
        write(other, '<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="50mm" viewBox="0 0 50 50">%s</svg>' % line)
        assert start()[1:] == ("(no SVG)", None) and not os.path.exists(kept)
        for sig in (signal.SIGKILL, signal.SIGTERM):
            last = cut_off(sig)
            s, name, i = start()
            assert name == "idraw_demo.svg" and round(s.cur_tf()["x"], 3) == 5 and s.layers[1].pause is False, (sig, name, s.cur_tf())
            assert 0 < i <= last + 1 if sig == signal.SIGKILL else i >= last, (sig, i, last)
            assert "is plotted up to path %d of 8" % i in s.log[-1], s.log
        whole = read(kept), read(copy)
        assert start(demo)[2] == i and start()[2] == i          # the same drawing from the command line, and once more
        s, name, i = start(other)
        assert (name, i) == ("other.svg", None) and s.doc[0] == "other.svg" and start()[1] == "idraw_demo.svg"      # only looked at
        assert start(os.path.join(folder, "gone.svg"))[0].svg_error

        damage = [(whole[0][:200], whole[1]), ("[]", whole[1]), (whole[0].replace('"tf"', '"was"'), whole[1]),
                  (re.sub(r'"scale": [\d.]+', '"scale": "x"', whole[0]), whole[1])]
        idraw_server.traceback.print_exc, print_exc = lambda: None, idraw_server.traceback.print_exc     # expected here
        for plot, svg in damage + [(whole[0], whole[1] + " "), (whole[0], None), (None, whole[1])]:
            for file, text in ((kept, plot), (copy, svg)):
                write(file, text) if text is not None else os.remove(file)
            s, name, i = start()
            assert (name, i, s.layers) == ("(no SVG)", None, []) and s.cur_tf()["x"] == 0, (plot and plot[:20], name)
            assert ("could not be opened again" in "".join(s.log)) == ((plot, svg) in damage), (plot and plot[:20], s.log)
            assert (plot, svg) not in damage or not start()[0].log                       # said once, not at every start
            s.snapshot()
        idraw_server.traceback.print_exc = print_exc

        def broken(*_args, **_kw):
            raise KeyboardInterrupt
        write(kept, whole[0])
        write(copy, whole[1])
        for times, then in ((1, "idraw_demo.svg"), (2, "(no SVG)")):
            core.load_svg = broken                              # it takes long and the window is closed, or it brings the program down
            for _ in range(times):
                with contextlib.suppress(KeyboardInterrupt):
                    start()
                    raise AssertionError("goes on")
            core.load_svg = load
            s, name, i = start()
            assert name == then and s.unfinished == (times == 1), (times, name, i)      # one more try, but not at every start
            assert os.path.exists(kept) == (times == 1) and not os.path.exists(kept + ".open")

        def again(**changes):
            """A new start with the files from before and these changes to one of them."""
            state = json.loads(whole[0])
            state.update(changes)
            write(kept, json.dumps(state))
            write(copy, whole[1])
            return start()[0]
        s = again(layers=[[False, False], [True, False], [False, False]])       # not what the progress counts any more
        assert s.progress is None and "not known any more" in s.log[-1] and s.layers[0].enabled is False, s.log
        s = again(test_file="gone.svg")                         # a test drawing that is not there any more: back to the document
        assert s.svg_name == "idraw_demo.svg" and s.progress is None and not s.svg_error and "gone.svg" in s.log[0], s.log
        s = again()
        do(s, "load_test", name=s.test_files()[0])
        assert start()[1] == s.test_files()[0] and start()[0].doc[0] == "idraw_demo.svg"

        class Real(core.SimTransport):
            def __init__(self, port="/dev/plotter"):
                super().__init__(1e9)
                self.name = port

            @staticmethod
            def list_ports():
                return [("/dev/plotter", True)]
        serial, core.SerialTransport, speed = core.SerialTransport, Real, core.SimTransport.__init__.__defaults__
        try:
            s = again()
            assert s.unfinished
            do(s, "connect", port="/dev/plotter")               # a plot in the simulator has drawn nothing
            assert s.progress is None
            on_paper = {"corner": [-7, -8], "model": "iDraw A4", "sim": False}
            s = again(origin=on_paper)                          # but it does not count over one on paper either
            before = s.progress
            core.SimTransport.__init__.__defaults__ = (1e9,)
            do(s, "connect", port="Simulation")
            assert "Home in step 1 first" in s.command({"cmd": "plot", "start": 1})["error"]        # the rest would lie anywhere
            for cmd, args in (("home", {}), ("set_origin", {}), ("plot", {}), ("plot", {"start": 6}), ("plot", {"start": 1, "end": 2}), ("disconnect", {})):
                do(s, cmd, **args)
                s.plotter._worker.join(20)
            s = start()[0]
            assert s.progress == before and s.origin == on_paper and s.size == json.loads(whole[0])["size"], (s.progress, s.origin)
            s = again(origin=on_paper)
            do(s, "connect", port="/dev/plotter")
            do(s, "home")
            s.plotter._worker.join(10)
            assert s.unfinished and s.plotter.x == -7 and s.plotter.origin_set
            do(s, "disconnect")
            do(s, "set_model", name="iDraw A3")
            do(s, "connect", port="/dev/plotter")
            do(s, "home")                                       # its home corner may be elsewhere
            s.plotter._worker.join(10)
            assert s.plotter.x == 0 and not s.plotter.origin_set
            do(s, "home", origin="home")                        # Origin = home in step 2: the paper lies there now
            s.plotter._worker.join(10)
            assert s.plotter.origin_set and s.plotter.x == 0 and s.origin["corner"] == (0, 0) and s.unfinished
        finally:
            core.SerialTransport, core.SimTransport.__init__.__defaults__ = serial, speed
        do(s, "reset")
        assert not s.unfinished and start()[2] is None and start()[1] == "idraw_demo.svg"

        t, s = os.stat(kept).st_mtime_ns, start()[0]
        t = os.stat(kept).st_mtime_ns
        do(s, "set_unit", unit="cm")                            # nothing of it has changed
        assert os.stat(kept).st_mtime_ns == t

        def full(*_args):
            raise OSError("No space left on device")
        write_whole, core.write_whole = core.write_whole, full
        try:
            s.log.clear()
            for x in (1, 2):
                assert s.command({"cmd": "move_by", "dx": x, "dy": 0}) == {"ok": True}
                s.keep()
        finally:
            core.write_whole = write_whole
        assert [l for l in s.log if "cannot be kept" in l] == ["! The drawing and its progress cannot be kept for the next start: No space left on device"], s.log


TESTS = (open_svg, other_websites, bad_numbers, damaged_settings, awake_while_plotting, one_at_a_time, start_files, pen_up_when_the_server_ends,
         drawing_sent_when_changed, drawing_reused, heights_of_an_axidraw, connecting, own_plotters, kept_for_the_next_start)


def main():
    tmp = tempfile.TemporaryDirectory()   # empty settings: the user's file is never touched
    idraw_server.core.SETTINGS_FILE = os.path.join(tmp.name, "settings.json")
    httpd = idraw_server.serve(os.path.join(HERE, "idraw_demo.svg"), sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_address[1]

    snap = call(base + "/api/snapshot")
    assert [l["name"] for l in snap["layers"]] == ["1 Frame", "!2 Detail red", "Title block"], snap["layers"]
    assert len([s for s in snap["strokes"] if s["layer"] < 2]) == 8
    assert call(base + "/api/cmd", {"cmd": "set_title_block", "corner": "off"}) == {"ok": True}
    snap = call(base + "/api/snapshot")
    assert len(snap["strokes"]) == 8 and snap["layers"][-1]["enabled"] is False, snap["layers"]   # row stays, box off
    assert call(base + "/api/cmd", {"cmd": "set_layer", "index": 2, "enabled": True}) == {"ok": True}   # box on: back in br
    snap = call(base + "/api/snapshot")
    assert snap["tb_corner"] == "br" and len(snap["strokes"]) > 8 and snap["layers"][-1]["enabled"] is True
    assert call(base + "/api/cmd", {"cmd": "set_layer", "index": 2, "enabled": False}) == {"ok": True}  # box off: corner off
    assert call(base + "/api/snapshot")["tb_corner"] == "off"
    assert "error" in call(base + "/api/cmd", {"cmd": "set_layer", "index": 3, "enabled": True})
    assert call(base + "/api/cmd", {"cmd": "connect", "port": "Simulation"}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "home"}) == {"ok": True}
    st = wait_idle(base)
    assert st["homed"] and st["origin_set"]
    assert call(base + "/api/cmd", {"cmd": "set_unit", "unit": "cm"}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "set_paper", "w": 148, "h": 105, "name": "A6", "orient": "landscape"}) == {"ok": True}
    snap = call(base + "/api/snapshot")           # A4 drawing 1:1 on A6: paths leave the sheet
    assert snap["outside"] > 0 and any(s["out"] for s in snap["strokes"]) and snap["beyond"] == 0, (snap["outside"], snap["beyond"])
    assert call(base + "/api/cmd", {"cmd": "set_paper", "w": 297, "h": 210, "name": "A4", "orient": "landscape"}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "set_placement", "mode": "fit"}) == {"ok": True}
    assert call(base + "/api/snapshot")["outside"] == 0
    c0 = call(base + "/api/snapshot")["content"]
    assert call(base + "/api/cmd", {"cmd": "rotate", "step": 90}) == {"ok": True}
    snap = call(base + "/api/snapshot")              # turned about its centre
    c1 = snap["content"]
    assert snap["placement"] == "custom" and snap["tf"]["rot"] == 90
    assert abs((c0[0] + c0[2]) - (c1[0] + c1[2])) < 1e-6 and abs((c1[2] - c1[0]) - (c0[3] - c0[1])) < 1e-6
    assert call(base + "/api/cmd", {"cmd": "align", "h": "left", "v": "top", "margin": 5}) == {"ok": True}
    assert [round(v, 6) for v in call(base + "/api/snapshot")["content"][:2]] == [5, 5]
    assert call(base + "/api/cmd", {"cmd": "move_by", "dx": 3, "dy": -1}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "set_transform", "x": 12}) == {"ok": True}
    c2 = call(base + "/api/snapshot")["content"]
    assert abs(c2[0] - 12) < 1e-6 and abs(c2[1] - 4) < 1e-6, c2
    assert "error" in call(base + "/api/cmd", {"cmd": "rotate", "step": 10})
    assert "error" in call(base + "/api/cmd", {"cmd": "set_transform", "scale": 0})
    assert call(base + "/api/cmd", {"cmd": "set_placement", "mode": "fit"}) == {"ok": True}   # preset, still turned
    snap = call(base + "/api/snapshot")
    assert snap["tf"]["rot"] == 90 and snap["outside"] == 0
    assert call(base + "/api/cmd", {"cmd": "rotate", "step": -90}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "set_placement", "mode": "fit"}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "set_layer", "index": 1, "pause": False}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "jog", "dx": 10, "dy": 0}) == {"ok": True}
    assert abs(wait_idle(base)["x"] - 10) < 1e-6
    assert call(base + "/api/cmd", {"cmd": "plot"}) == {"ok": True}
    st = wait_idle(base, 120)
    snap = call(base + "/api/snapshot")
    assert snap["progress"]["i"] == 8 and snap["unit"] == "cm", snap["progress"]   # title block off
    assert st["status"] == "ready" and abs(st["x"]) < 1e-6
    assert call(base + "/api/cmd", {"cmd": "frame", "kind": "drawing"}) == {"ok": True}
    assert wait_idle(base)["status"] == "ready"
    assert call(base + "/api/cmd", {"cmd": "set_layer", "index": 1, "pause": True}) == {"ok": True}
    assert call(base + "/api/cmd", {"cmd": "plot", "start": 4, "end": 5}) == {"ok": True}   # first path of the ! layer
    st = wait_idle(base, 10)
    assert st["status"] == "ready" and abs(st["x"]) + abs(st["y"]) > 1, st                # no pause, stays at the path's end
    snap = call(base + "/api/snapshot")
    assert snap["progress"]["i"] == 8 and "Plotting only path 5 of 8." in snap["log"], snap["progress"]     # a line drawn again
    assert call(base + "/api/cmd", {"cmd": "test_stroke"}) == {"ok": True}
    assert wait_idle(base)["status"] == "ready"
    assert call(base + "/api/snapshot")["progress"] == snap["progress"]       # nor is a test stroke part of the plot
    assert "error" in call(base + "/api/cmd", {"cmd": "plot", "start": 8, "end": 9})
    assert "error" in call(base + "/api/cmd", {"cmd": "plot", "start": 3, "end": 3})
    session = idraw_server.Handler.session                  # time factor from a measured plot
    assert call(base + "/api/snapshot")["pen_s"] == 0.15
    session.calibrate({"seconds": 120, "estimate": 100, "sim": True})     # simulator: ignored
    session.calibrate({"seconds": 50, "estimate": 40, "sim": False})      # under a minute: ignored
    assert call(base + "/api/snapshot")["time_factor"] is None
    session.calibrate({"seconds": 120, "estimate": 100, "sim": False})
    assert call(base + "/api/snapshot")["time_factor"] == 1.2
    assert "error" in call(base + "/api/cmd", {"cmd": "nonsense"})
    httpd.shutdown()
    for test in TESTS:                      # each one starts as a new user
        idraw_server.core.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(dir=tmp.name), "settings.json")
        test()
    print("ok")


if __name__ == "__main__":
    main()

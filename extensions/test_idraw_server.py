"""Self-test for idraw_server: python3 test_idraw_server.py (uses the simulator, no browser)."""
import base64
import json
import os
import tempfile
import threading
import time
import urllib.request

import idraw_server

HERE = os.path.dirname(os.path.abspath(__file__))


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
    cmd("set_title_block", corner="off")
    for on in (True, False):
        assert cmd("set_hiding", on=on) == {"ok": True}      # nothing loaded: no crash
    assert snap()["svg_name"] == "(no SVG)" and snap()["doc_name"] == ""
    assert send("../a/Zu\u0308rich<b>.svg", demo) == {"ok": True}
    assert snap()["svg_name"] == snap()["doc_name"] == "Z\u00fcrich_b_.svg", snap()["svg_name"]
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
    assert snap["progress"]["i"] == 5 and "Plotting only path 5 of 8." in snap["log"], snap["progress"]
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
    open_svg()
    print("ok")


if __name__ == "__main__":
    main()

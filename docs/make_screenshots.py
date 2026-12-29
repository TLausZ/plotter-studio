"""Make the screenshots in docs/ again after a change to the web UI: python3 docs/make_screenshots.py

Needs Playwright (see TESTING.md). Runs the server with the simulator and an empty settings file,
so the user's settings are not touched. Window 1440 x 900 at device scale 2, i.e. 2880 x 1800 px.

docs/manual-resume.png (MANUAL.md, end of "Plot"):
    The path picker after a stop. Demo drawing idraw_demo.svg with the title block, paper A4 landscape, placement 1:1,
    pause before "!2 Detail red" switched off. The plot is stopped at about path 60, then the
    curve (path 5) is clicked on the board: drawn thick, paths 1 to 4 done, the field shows 5,
    the buttons read "Resume from 5" and "Plot this path".

docs/tests/<name>.png (MANUAL.md, "Test drawings"):
    Each SVG in extensions/tests/ on a white sheet with a thin grey edge, 500 px on its long side at
    device scale 2, layers hidden in Inkscape stay hidden. A drawing added to tests/ gets its picture
    on the next run; its paragraph in MANUAL.md is written by hand.

docs/ui/<name>.png (MANUAL.md, next to the paragraph that describes the element):
    Crops of single elements at device scale 2, on the demo drawing, A4 landscape, 1:1, iDraw A4,
    connected and homed: app-bar (status to Stop), profile, open-svg, paper-same, placement (Position, scale, rotation unfolded),
    layers, sort-result and join-result (Sort paths, Join paths on the accuracy test), run (Start plot to the estimate), outside-notice and outside-dialog (sheet A5),
    stop (the app bar while plotting), pause (the button while plotting), pause-dialog (before "!2 Detail red"), follow (on, at 3x), board-tools (corner button and
    zoom), title-block, sheet-machine, machine-unknown (after Release motors), status-busy, error, not-connected, splitter, command-reference,
    hiding-progress, reset-dialog, server-gone, drop (an SVG file held over the board), step-focus (Tab on a step), left-out (a file
    without a size, with text and an image); for step 1 rest (a plot that was cut off), no-plotter (the hint), own-plotter (the window behind +), own-row (Model with a
    plotter of one's own) and which-plotter (the board is of another kind); pen-percent (the heights of an AxiDraw).
    The MANUAL.md width of each is half its pixel width.
    Made by hand, not by this script (native dropdowns and tooltips are drawn outside the page):
    estimate-tooltip, path-number-tooltip, console-log (log and
    input line after a stopped plot). Take them again
    with Shift-Cmd-4 on a Retina screen when these controls change.

docs/manual-steps.png, manual-connect.png, manual-paper.png and manual-pen.png are made here too.
"""
import base64
import glob
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, "..", "extensions")
sys.path.insert(0, EXT)
os.chdir(EXT)   # the server finds tests/ and the demo drawing next to itself

import idraw_core
import idraw_server
from playwright.sync_api import expect, sync_playwright

idraw_core.SimTransport.__init__.__defaults__ = (10.0,)   # fast, but slow enough to catch a running plot
tmp = tempfile.TemporaryDirectory()
idraw_core.SETTINGS_FILE = os.path.join(tmp.name, "settings.json")


def select(page, selector, value):
    """Select and wait for the server's reply, so two selects cannot finish in the wrong order."""
    with page.expect_response(lambda r: "/api/cmd" in r.url):
        page.select_option(selector, value)


def start(page, model):
    page.wait_for_selector("#steps li")
    if page.locator("#connBtn").text_content() == "Disconnect":   # the model is locked while connected
        page.click("#connBtn")
        expect(page.locator("#connBtn")).to_have_text("Connect")
    select(page, "#model", model)
    page.select_option("#port", "Simulation")
    page.click("#connBtn")
    expect(page.locator("#status")).to_have_text("ready")
    page.click("button[data-cmd=home]")
    page.wait_for_function("() => S.state.homed && !S.state.busy")


def tab(page, i):
    page.locator("#steps li").nth(i).click()


def manual_resume(page):
    start(page, "iDraw A4")
    tab(page, 1)
    select(page, "#fmt", "A4")
    select(page, "#orient", "landscape")
    tab(page, 2)
    select(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")
    page.evaluate("() => cmd('set_title_block', {corner: 'br'})")
    tab(page, 3)
    page.click("button[data-pl='1:1']")
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").uncheck()
    page.wait_for_function("() => !S.layers[1].pause")
    page.click("button[data-cmd=plot]")
    page.wait_for_function("() => S.progress && S.progress.i >= 60", timeout=60000)
    page.click("#stop")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    page.wait_for_function("() => S.state.status === 'ready' && !S.state.busy")
    x, y = page.evaluate("""() => { const el = document.querySelectorAll('#strokes path')[4];
        const p = el.getPointAtLength(el.getTotalLength() * 0.3).matrixTransform(el.getScreenCTM()); return [p.x, p.y]; }""")
    page.mouse.click(x, y)
    expect(page.locator("#pickN")).to_have_value("5")
    page.mouse.move(1000, 880)
    page.wait_for_timeout(300)
    page.screenshot(path=os.path.join(HERE, "manual-resume.png"))
    page.evaluate("() => cmd('reset')")                           # the title block is off again


def test_drawings(browser):
    out = os.path.join(HERE, "tests")
    os.makedirs(out, exist_ok=True)
    page = browser.new_page(device_scale_factor=2)
    for path in sorted(glob.glob(os.path.join(EXT, "tests", "*.svg"))):
        page.goto("file://" + os.path.abspath(path))
        w, h = page.evaluate("""() => {
            const s = document.documentElement, w = s.width.baseVal.value, h = s.height.baseVal.value;
            if (!s.getAttribute('viewBox')) s.setAttribute('viewBox', `0 0 ${w} ${h}`);   // DrawingBot exports: px user units
            const vb = s.viewBox.baseVal, sheet = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            for (const [k, v] of Object.entries({x: vb.x, y: vb.y, width: vb.width, height: vb.height, fill: '#fff',
                stroke: '#bbb', 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke'})) sheet.setAttribute(k, v);
            s.insertBefore(sheet, s.firstChild);
            const k = 500 / Math.max(w, h);
            s.setAttribute('width', Math.round(w * k)); s.setAttribute('height', Math.round(h * k));
            return [Math.round(w * k), Math.round(h * k)]; }""")
        page.set_viewport_size({"width": w, "height": h})
        name = os.path.splitext(os.path.basename(path))[0] + ".png"
        page.screenshot(path=os.path.join(out, name))
        print("  tests/" + name)
    page.close()


def ui_crops(page):
    out = os.path.join(HERE, "ui")
    os.makedirs(out, exist_ok=True)
    def shot(name, locator=None, clip=None):
        page.mouse.move(1, 899)                                   # no hover effect on the element
        page.wait_for_timeout(200)
        path = os.path.join(out, name + ".png")
        if locator is not None:
            locator.screenshot(path=path)
        else:
            page.screenshot(path=path, clip=clip)
        print("  ui/" + name + ".png")
    def around(boxes, pad=8):                                     # clip around the union of bounding boxes
        x0, y0 = min(b["x"] for b in boxes) - pad, min(b["y"] for b in boxes) - pad
        x1, y1 = max(b["x"] + b["width"] for b in boxes) + pad, max(b["y"] + b["height"] for b in boxes) + pad
        return {"x": max(0, x0), "y": max(0, y0), "width": x1 - max(0, x0), "height": y1 - max(0, y0)}
    start(page, "iDraw A4")
    tab(page, 1)
    select(page, "#fmt", "A4")
    select(page, "#orient", "landscape")
    tab(page, 2)
    select(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")
    tab(page, 3)
    page.click("button[data-pl='1:1']")
    page.wait_for_function("() => S.placement === '1:1'")
    group = lambda title: page.locator("#panel .grp", has=page.locator("h2", has_text=title))
    dialog = lambda sel: around([page.locator(sel).bounding_box()], pad=16)   # with a margin of the scrim
    page.evaluate("() => cmd('pen_up')")
    expect(page.locator("#penlbl")).to_have_text("pen up")

    shot("app-bar", clip=around([page.locator("#status").bounding_box(), page.locator("#stop").bounding_box()]))
    shot("open-svg", page.locator("#openGroup"))
    shot("board-tools", page.locator(".board .tools"))
    page.evaluate("() => { zoomIdx = 5; $('zoom').value = 5; $('zoomlbl').textContent = '3×'; renderPreview(); setFollow(true); }")
    shot("follow", page.locator(".board .tools"))
    page.evaluate("() => { setFollow(false); fitView(); renderPreview(); }")
    shot("sheet-machine", page.locator("#fitseg"))
    sp = page.locator("#splitter").bounding_box()
    shot("splitter", clip={"x": sp["x"] + sp["width"] / 2 - 140, "y": sp["y"] - 24, "width": 280, "height": 64})
    page.evaluate("() => document.querySelector('.board').classList.add('drop')")
    b = page.locator(".board").bounding_box()
    shot("drop", clip={"x": b["x"], "y": b["y"] + b["height"] - 200, "width": 360, "height": 200})
    page.evaluate("() => document.querySelector('.board').classList.remove('drop')")
    select(page, "#testFile", "A4-landscape-pen-height.svg")       # nothing in the corner of the title block
    page.evaluate("() => cmd('set_title_block', {corner: 'br'})")
    page.wait_for_function("() => S.svg_name === 'A4-landscape-pen-height.svg' && S.tb_corner === 'br'")
    page.evaluate("""() => { trace.length = 0; zoomIdx = 5; renderPreview(); const v = $('preview').viewBox.baseVal, [a, z] = [S.tb_boxes[0], S.tb_boxes.at(-1)];
        panX += (a[1] + a[3] / 2) - (v.x + v.width / 2); panY += (a[2] + z[2] + z[4]) / 2 - (v.y + v.height / 2); renderPreview(); }""")
    shot("title-block", clip=around([page.locator(".tbrow").first.bounding_box(), page.locator(".tbrow").last.bounding_box()]))
    page.evaluate("() => { fitView(); renderPreview(); cmd('set_title_block', {corner: 'off'}); }")
    select(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")
    page.click("#refBtn")
    shot("command-reference", clip=dialog("#ref"))
    page.click("#refClose")
    page.evaluate("() => { busyOn('Loading', true); $('busySec').textContent = 4; hidingProgress(.62); }")
    page.wait_for_timeout(300)                                   # the bar slides
    shot("hiding-progress", clip=dialog("#busyDlg"))
    page.evaluate("() => busyOff()")
    page.evaluate("() => serverGone()")
    shot("server-gone", clip=around([page.locator("#errPop").bounding_box()]))
    page.evaluate("() => serverBack()")
    page.click("#resetBtn")
    shot("reset-dialog", clip=dialog("#resetDlg"))
    page.click("#resetCancel")

    page.click("#adj summary")
    shot("placement", page.locator("#adj"))
    page.click("#adj summary")
    shot("layers", group("Layers"))
    tab(page, 2)
    select(page, "#testFile", "A4-landscape-accuracy.svg")
    tab(page, 3)
    page.wait_for_function("() => S.svg_name === 'A4-landscape-accuracy.svg'")
    page.evaluate("() => $('sortGain').click()")                # as a tap: shot() moves the mouse away
    shot("sort-result", clip=around([page.locator(s).bounding_box() for s in ("#sorting", "#sortGain", "#sortPop")]))
    page.mouse.click(5, 5)
    page.evaluate("() => $('joinGain').click()")
    shot("join-result", clip=around([page.locator(s).bounding_box() for s in ("#joining", "#joinGain", "#joinPop")]))
    page.mouse.click(5, 5)
    tab(page, 2)
    select(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")
    tab(page, 3)
    shot("run", group("Run").locator(".row").first)

    tab(page, 1)
    tab(page, 0)
    shot("../manual-steps", page.locator("#steps"))
    page.locator("#steps button").nth(1).focus()
    page.keyboard.press("Tab")                                    # the ring shows only after a key
    shot("step-focus", page.locator("#steps"))
    page.evaluate("() => document.activeElement.blur()")
    shot("../manual-connect", clip=around([page.locator(s).bounding_box() for s in ("#panel h1", "#connBtn", "#model", "#panel .grp:last-child")], pad=6))
    tab(page, 2)
    shot("../manual-pen", clip=around([page.locator(s).bounding_box() for s in ("#panel h1", "#profSave", "#panel .hint")], pad=6))
    page.evaluate("() => cmd('save_profile', {name: 'Fineliner 0.5'})")
    page.wait_for_function("() => S.profile_name === 'Fineliner 0.5'")
    shot("profile", page.locator("#profSave").locator("xpath=.."))
    page.click("#profDel")
    page.click("#delGo")
    page.wait_for_function("() => S.profile_name === 'Default'")
    tab(page, 1)
    shot("paper-same", page.locator("#paperSame"))
    shot("../manual-paper", clip=around([page.locator(s).bounding_box() for s in ("#panel h1", "#fmt", "#orient", "#panel .hint")], pad=16))
    select(page, "#fmt", "A5")                                    # the A4 drawing at 1:1 leaves an A5 sheet
    tab(page, 3)
    page.wait_for_function("() => S.outside > 0")
    shot("outside-notice", page.locator("#panel .msg", has_text="leave the sheet"))
    page.click("button[data-cmd=plot]")
    shot("outside-dialog", clip=dialog("#outDlg"))
    page.click("#outCancel")
    tab(page, 1)
    select(page, "#fmt", "A4")
    tab(page, 3)
    page.wait_for_function("() => S.outside === 0")

    pause = page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]")
    if not pause.is_checked():
        pause.check()
    page.wait_for_function("() => S.layers[1].pause")
    page.click("button[data-cmd=plot]")
    page.wait_for_selector("#pauseBtn")
    box = page.locator("#status").bounding_box()
    box["x"] -= 40; box["width"] += 40                          # the chip shifts while the position changes
    shot("stop", clip=around([box, page.locator("#stop").bounding_box()]))
    shot("pause", page.locator("#pauseBtn"))
    page.wait_for_selector("#overlay.show", timeout=60000)
    shot("pause-dialog", clip=dialog("#overlay .dialog"))
    page.click("#pauseStop")
    page.wait_for_function("() => S.state.status === 'ready' && !S.state.busy", timeout=30000)
    page.evaluate("() => cmd('release_motors')")                  # last: the origin is gone after it
    page.wait_for_function("() => !S.state.bounds_known")
    page.locator("button[data-fit=machine]").click(force=True)
    shot("machine-unknown", clip=around([page.locator(s).bounding_box() for s in ("#fitseg", "#rangePop")]))
    page.evaluate("() => { $('rangePop').hidePopover(); $('status').textContent = 'moving'; flashStatus(); $('status').getAnimations().forEach(a => a.id === 'busy' && a.pause()); }")
    shot("status-busy", clip=around([page.locator("#status").bounding_box()]))
    page.evaluate("() => { $('status').getAnimations().forEach(a => a.cancel()); renderReadout(); cmd('disconnect'); }")
    page.wait_for_function("() => !S.state.connected")
    page.evaluate("() => showError('No reply to G1 X-15.000 Y-282.000 F2000 within 10 s.', true)")
    shot("error", clip=around([page.locator("#errPop").bounding_box()]))
    page.click("#errClose")
    page.evaluate("() => cmd('jog', {dx: 1, dy: 0})")
    shot("not-connected", clip=around([page.locator(s).bounding_box() for s in ("#steps", "#connPop")]))
    page.evaluate("() => $('connPop').hidePopover()")
    tab(page, 0)
    page.evaluate("() => { S.state.cut = 'paper'; S.state.home_sets = 'plot'; renderPanel(); }")
    shot("rest", group("Reference"))                              # stopped at the pause above, disconnected since
    page.evaluate("() => { S.sim = false; renderPanel(); }")      # as without --sim and with nothing plugged in
    shot("no-plotter", clip=around([page.locator(s).bounding_box() for s in ("#port", "#connBtn", "#panel p:has-text('No plotter found')")]))
    page.click("#ownAdd")
    for field, value in (("#ownName", "Wall plotter"), ("#ownW", "900"), ("#ownH", "600")):
        page.fill(field, value)
    page.select_option("#ownKind", "grbl")
    shot("own-plotter", clip=dialog("#ownDlg"))
    page.locator("#ownDlg").get_by_text("Save", exact=True).click()
    page.wait_for_function("() => S.state.model === 'Wall plotter'")
    shot("own-row", page.locator("#ownDel").locator("xpath=.."))
    select(page, "#model", "iDraw A4")
    page.evaluate("() => askModel({error: 'The board at /dev/cu.usbmodem101 belongs to an AxiDraw, the chosen model is iDraw A4.', kind: 'ebb'}, '')")
    shot("which-plotter", clip=dialog("#kindDlg"))
    page.click("#kindCancel")
    select(page, "#model", "AxiDraw V3/A4")
    tab(page, 2)
    shot("pen-percent", group("Heights"))
    poster = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 794 1123"><path stroke="#000" d="M99 99h600"/>
        <text x="99" y="300">Plotter</text><text x="99" y="400">Studio</text><image href="photo.jpg" width="99" height="99"/></svg>'''
    page.evaluate("data => cmd('open_svg', {name: 'poster.svg', data})", base64.b64encode(poster).decode())
    page.wait_for_function("() => S.svg_name === 'poster.svg'")
    tab(page, 3)
    boxes = page.locator("#panel .msg")
    shot("left-out", clip=around([boxes.nth(i).bounding_box() for i in (0, 1)], pad=4))


def main():
    httpd = idraw_server.serve(os.path.join(EXT, "idraw_demo.svg"), sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            test_drawings(browser)
            for shot in (manual_resume, ui_crops):
                page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page.goto("http://127.0.0.1:%d/" % httpd.server_address[1])
                shot(page)
                page.close()
                print("  " + shot.__name__)
            browser.close()
    finally:
        httpd.shutdown()
    print("ok")


if __name__ == "__main__":
    main()

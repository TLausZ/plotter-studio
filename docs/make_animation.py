"""Record docs/plotter-studio.webp (README.md, MANUAL.md) again: python3 docs/make_animation.py [output.webp]

Needs Playwright and Pillow. Simulator and an empty settings file, as in make_screenshots.py. The scene: the stress
test drawing is plotted, zoomed in, stopped with the button in the app bar, a path is picked with the slider and the
arrows, then Resume from N and Plot this path. The pointer is drawn into the page, a headless browser has none.
"""
import base64
import io
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, "..", "extensions")
OUT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "plotter-studio.webp")
sys.path.insert(0, EXT)
os.chdir(EXT)

import idraw_core
import idraw_server
from PIL import Image
from playwright.sync_api import sync_playwright

SIZE, FPS = (1280, 720), 8
tmp = tempfile.TemporaryDirectory()
idraw_core.SETTINGS_FILE = os.path.join(tmp.name, "settings.json")

POINTER = """() => { const d = document.createElement('div');
  d.style.cssText = 'position:fixed;left:0;top:0;z-index:99;pointer-events:none';
  d.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24" style="position:absolute;left:-4px;top:-2px"><path d="M4 2v17l4.5-4 3 6.5 3-1.4-3-6.3H18z" fill="#000" stroke="#fff" stroke-width="1.5"/></svg>'
    + '<i style="position:absolute;left:-18px;top:-18px;width:36px;height:36px;border:2px solid #1B1B1B;border-radius:50%;opacity:0"></i>';
  document.body.append(d); const ring = d.querySelector('i');
  addEventListener('pointermove', e => d.style.transform = `translate(${e.clientX}px,${e.clientY}px)`, true);
  addEventListener('pointerdown', () => ring.style.opacity = 1, true);
  addEventListener('pointerup', () => setTimeout(() => ring.style.opacity = 0, 150), true); }"""


class Hand:
    """Moves the mouse the way a person does: a glide to the target, a short rest, then the click."""
    def __init__(self, page):
        self.page, self.at = page, (900, 640)

    def glide(self, x, y, ms=600):
        x0, y0 = self.at
        n = max(2, ms // 40)
        for i in range(1, n + 1):
            k = i / n
            k = k * k * (3 - 2 * k)
            self.page.mouse.move(x0 + (x - x0) * k, y0 + (y - y0) * k)
            self.page.wait_for_timeout(25)
        self.at = (x, y)

    def middle(self, selector):
        b = self.page.locator(selector).bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def click(self, selector, times=1):
        self.glide(*self.middle(selector))
        self.page.wait_for_timeout(200)
        for _ in range(times):
            self.page.mouse.down()
            self.page.wait_for_timeout(70)
            self.page.mouse.up()
            self.page.wait_for_timeout(300)

    def drag(self, a, b, ms=900):
        self.glide(*a)
        self.page.mouse.down()
        self.glide(*b, ms=ms)
        self.page.mouse.up()


def prepare(page):
    cmd = lambda c, a: page.evaluate("([c, a]) => cmd(c, a)", [c, a])
    page.wait_for_selector("#steps li")
    cmd("set_model", {"name": "iDraw A1"})                   # the sheet has to fit the machine travel
    cmd("connect", {"port": "Simulation"})
    cmd("home", {})
    page.wait_for_function("() => S.state.homed && !S.state.busy")
    cmd("set_paper", {"w": 210, "h": 297, "name": "A4", "orient": "portrait"})
    cmd("set_title_block", {"corner": "off"})
    cmd("load_test", {"name": "A4-portrait-mother.svg"})
    page.wait_for_function("() => S.strokes.length > 30000 && !$('busyDlg').open", timeout=60000)
    page.locator("#steps li").nth(3).click()
    page.wait_for_timeout(1000)


def scene(page):
    hand, wait = Hand(page), page.wait_for_timeout
    plotting = lambda: page.wait_for_function("() => S.state.status === 'plotting'", timeout=5000)
    ready = lambda: page.wait_for_function("() => S.state.status === 'ready' && !S.state.busy", timeout=60000)
    wait(1000)
    hand.click("button[data-cmd=plot]")
    plotting()
    wait(2000)
    z = page.locator("#zoom").bounding_box()                 # slider from 0 to 8, low end at the bottom; 1x is 2
    level = lambda v: (z["x"] + z["width"] / 2, z["y"] + z["height"] - 8 - (z["height"] - 16) * v / 8)
    hand.drag(level(2), level(6.4))
    b = page.locator("#preview").bounding_box()
    for _ in range(4):                                       # pull the top left corner of the drawing into the view
        x, y = page.evaluate("() => { const r = document.querySelector('#strokes path').getBoundingClientRect(); return [r.x, r.y]; }")
        dx, dy = b["x"] + 110 - x, b["y"] + 110 - y
        if abs(dx) + abs(dy) < 30:
            break
        dx, dy = max(-560, min(560, dx)), max(-380, min(380, dy))
        a = (b["x"] + (120 if dx > 0 else 700), b["y"] + (50 if dy > 0 else 430))
        hand.drag(a, (a[0] + dx, a[1] + dy), ms=700)
    hand.glide(700, 330)
    wait(3500)
    hand.click("#stop")
    ready()
    wait(900)
    s = page.locator("#resumeAt").bounding_box()
    y = s["y"] + s["height"] / 2
    hand.drag((s["x"] + 9, y), (s["x"] + 29, y), ms=1600)
    wait(500)
    hand.click("button[data-step='1']", times=4)
    wait(500)
    hand.click("#panel button:has-text('Resume from')")
    plotting()
    wait(3500)
    hand.click("#stop")
    ready()
    wait(700)
    hand.click("#panel button:has-text('Plot this path')")
    wait(800)
    ready()
    wait(2000)


def main():
    httpd = idraw_server.serve(os.path.join(EXT, "idraw_demo.svg"), sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    shots = []                                               # (time, JPEG)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": SIZE[0], "height": SIZE[1]})
            errors = []
            page.on("pageerror", lambda e: errors.append(e))
            page.goto("http://127.0.0.1:%d/" % httpd.server_address[1])
            prepare(page)
            page.evaluate(POINTER)
            page.mouse.move(900, 640)
            cdp = page.context.new_cdp_session(page)

            def frame(e):
                shots.append((e["metadata"]["timestamp"], e["data"]))
                cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
            cdp.on("Page.screencastFrame", frame)
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "maxWidth": SIZE[0], "maxHeight": SIZE[1]})
            scene(page)
            cdp.send("Page.stopScreencast")
            browser.close()
            assert not errors, errors
    finally:
        httpd.shutdown()
    keep = []                                                # the last picture of every 1/FPS s
    for t, data in shots:
        slot = int((t - shots[0][0]) * FPS)
        if keep and keep[-1][0] == slot:
            keep[-1] = (slot, data)
        else:
            keep.append((slot, data))
    images = [Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB") for _, d in keep]
    ms = [round((b[0] - a[0]) * 1000 / FPS) for a, b in zip(keep, keep[1:])] + [1500]
    images[0].save(OUT, save_all=True, append_images=images[1:], duration=ms, loop=0, quality=40, method=4)
    print("%s: %d pictures, %.0f s, %.1f MB" % (os.path.basename(OUT), len(images), sum(ms) / 1000, os.path.getsize(OUT) / 1e6))
    print("ok")


if __name__ == "__main__":
    main()

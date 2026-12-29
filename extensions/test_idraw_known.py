"""Known problems, one check each: python3 test_idraw_known.py [--headed] [name ...]

Each check says how it should be and fails today, "ok" means that all of them still do. One that passes has
been fixed: move it to the normal tests, where it has to pass from then on (test_ to test_idraw_core, _gcode
or _server, check_ to CHECKS in test_idraw_e2e). Only a failed assert counts as the known problem; what a check
needs to get that far goes through given(), so a check that no longer works is reported as broken.
No device is touched. Needs Playwright, like test_idraw_e2e.
"""
import contextlib
import os
import sys
import tempfile
import threading
import time
import traceback

from playwright.sync_api import sync_playwright

import idraw_core as core
import idraw_server
from test_idraw_e2e import reset             # sets the simulator to 40 times the speed

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "idraw_demo.svg")
TMP = tempfile.TemporaryDirectory()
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


@contextlib.contextmanager
def server(path=None):
    httpd = idraw_server.serve(path, sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------------------------------------------------------------- to test_idraw_e2e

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


def check_server_gone(page):
    """A click on Stop that does not get through is said, not only written to the console of the browser."""
    page.route("**/api/cmd", lambda r: r.abort("connectionrefused"))
    try:
        page.click("#stop")
        assert soon(lambda: page.evaluate("() => !!document.querySelector('.pop:popover-open, dialog[open]')"), 2), "no message"
    finally:
        page.unroute("**/api/cmd")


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

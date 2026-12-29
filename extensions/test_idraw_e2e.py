"""End-to-end test of the web UI: python3 test_idraw_e2e.py [--headed] [name ...]

Starts idraw_server with the simulator on a free port, drives the page with Playwright
(Chromium, headless) and prints "ok". Needs: pip install playwright; playwright install chromium.
Each check is one function; add a new check by writing check_<name>(page) and listing it in CHECKS.
reset(page) runs before every check, so checks are independent of their order and a single one
can be run by name: python3 test_idraw_e2e.py splitter zoom_and_pan
"""
import base64
import contextlib
import html
import math
import os
import re
import sys
import tempfile
import threading
import time
import types

from playwright.sync_api import expect, sync_playwright

import idraw_core
import idraw_server

HERE = os.path.dirname(os.path.abspath(__file__))
# ponytail: simulator 40x faster than real so home and plot finish in seconds
idraw_core.SimTransport.__init__.__defaults__ = (40.0,)


def tab(page, i):
    page.locator("#steps li").nth(i).click()


def click_cmd(page, selector):
    """Click a command button and wait for the server's reply, so a following wait_idle sees the work."""
    with page.expect_response(lambda r: "/api/cmd" in r.url):
        page.click(selector)


def select_cmd(page, selector, value):
    """Pick an option whose change handler sends a command and wait for the server's reply. Two selects
    in a row otherwise race: the threaded server may finish the second request first (format, then
    orientation left the sheet in the old orientation)."""
    with page.expect_response(lambda r: "/api/cmd" in r.url):
        page.select_option(selector, value)


def wait_paper(page, name, w, h):
    """Wait until the page's snapshot shows this paper (name and size in mm)."""
    page.wait_for_function("([n, w, h]) => S && S.paper_name === n && Math.abs(S.paper[0] - w) < 1e-6 && Math.abs(S.paper[1] - h) < 1e-6",
                           arg=[name, w, h])


def wait_idle(page, timeout=15.0):
    """Wait until the plotter's worker has finished (the status chip alone can lag or still say ready)."""
    t0 = time.time()
    while page.evaluate("async () => (await (await fetch('/api/snapshot')).json()).state.busy"):
        assert time.time() - t0 < timeout, "plotter stayed busy"
        time.sleep(0.05)


def reset(page):
    """Ground state before every check: fresh page, no browser storage, no plot that waits for its rest, mm, A4 landscape,
    1:1, connected to the simulator, homed, pen up, standing at the origin."""
    page.evaluate("() => localStorage.clear()")
    page.reload()
    expect(page.locator("#steps li")).to_have_count(4)
    page.evaluate("() => cmd('reset')")
    select_cmd(page, "#unit", "mm")
    tab(page, 0)
    if page.locator("#connBtn").text_content() != "Disconnect":
        page.select_option("#port", "Simulation")
        page.click("#connBtn")
    expect(page.locator("#status")).to_have_text("ready")
    click_cmd(page, "button[data-cmd=home]")
    wait_idle(page)
    tab(page, 2)
    page.click("button[data-cmd=pen_up]")
    expect(page.locator("#penlbl")).to_have_text("pen up", timeout=10000)
    tab(page, 1)
    select_cmd(page, "#fmt", "A4")
    select_cmd(page, "#orient", "landscape")
    wait_paper(page, "A4", 297, 210)
    page.evaluate("() => cmd('set_title_block', {corner: 'br'})")       # off for a new user
    tab(page, 3)
    page.click("button[data-pl='1:1']")
    tab(page, 0)


def check_connect_and_home(page):
    expect(page).to_have_title("Plotter Studio")
    page.click("#connBtn")                        # Disconnect
    expect(page.locator("#status")).to_have_text("disconnected")
    expect(page.locator("#penlbl")).to_have_text("pen ?")
    pop = page.locator("#connPop")
    tab(page, 1)
    page.keyboard.press("ArrowRight")
    expect(pop).to_be_visible()
    lines = page.evaluate("() => $('log').textContent.length")
    page.evaluate("async () => { for (let i = 0; i < 5; i++) await cmd('jog', {dx: 1, dy: 0}); }")   # a held key
    assert page.evaluate("() => $('log').textContent.length") == lines
    tab(page, 0)                                                # the message must not cover the step it points to
    expect(pop).to_be_hidden()
    page.select_option("#port", "Simulation")
    page.evaluate("() => notConnected()")
    page.evaluate("() => cmd('connect', {port: 'Simulation'})")
    expect(pop).to_be_hidden()                                  # answered
    page.click("#connBtn")
    expect(page.locator("#status")).to_have_text("disconnected")
    page.click("#connBtn")
    expect(page.locator("#status")).to_have_text("ready")
    click_cmd(page, "button[data-cmd=home]")
    wait_idle(page)
    expect(page.locator("#status")).to_have_text("ready")
    expect(page.locator("#pos")).to_have_text("X 0.0  Y 0.0")
    expect(page.locator("#penlbl")).to_have_text("pen ?")   # home does not move the pen


def check_page_without_internet(page):
    """Nothing comes from outside, so the page also opens in a workshop without internet; its four fonts load."""
    ctx, outside = page.context.browser.new_context(), []
    try:
        ctx.route(lambda url: not url.startswith(page.url), lambda r: (outside.append(r.request.url), r.abort()))
        p = ctx.new_page()
        p.goto(page.url)
        for i in range(4):
            tab(p, i)
            other = p.evaluate("""() => [...document.querySelectorAll('.mono')].filter(e => !getComputedStyle(e).fontFamily.startsWith('"Roboto Mono"'))
                .map(e => e.outerHTML)""")
            assert not other, other
        fonts = p.evaluate("""() => Promise.all(['500 14px Roboto', '14px "Roboto Mono"', '14px Barlow', '14px "IBM Plex Mono"']
            .map(async f => (await document.fonts.load(f)).map(face => face.status).join()))""")
        assert fonts == ["loaded"] * 4, fonts
        assert not outside, outside
    finally:
        ctx.close()


def check_nothing_is_silent_without_connection(page):
    """Not connected: every key and every button that would move the machine says why nothing happens.
    The buttons are collected from the page, so a new one is covered without touching this test."""
    old = page.evaluate("() => S.pos_mode")
    page.evaluate("() => cmd('disconnect')")
    expect(page.locator("#status")).to_have_text("disconnected")
    pop, tried = page.locator("#connPop"), set()

    def says_so(what, act):
        act()
        try:
            expect(pop).to_be_visible(timeout=3000)
        except AssertionError:
            raise AssertionError("no message without a connection: %s" % what)
        page.evaluate("() => $('connPop').hidePopover()")
        tried.add(what)

    tab(page, 1)
    for key in ("ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space", "Shift+ArrowUp", "Shift+ArrowDown"):
        says_so(key, lambda: page.keyboard.press(key))
    modes = page.evaluate("() => [...document.querySelectorAll('input[name=pm]')].map(b => b.value)")
    assert len(modes) == 3, modes
    for step, mode in [(1, m) for m in modes] + [(2, None), (3, None)]:
        if mode:
            page.evaluate("m => cmd('set_pos_mode', {mode: m})", mode)
            page.wait_for_function("m => S.pos_mode === m", arg=mode)
        tab(page, step)
        buttons = page.locator("#panel [data-cmd]:enabled, #panel [data-move]:enabled")
        for i in range(buttons.count()):
            b = buttons.nth(i)
            if b.is_visible():
                says_so("step %d %s: %s" % (step + 1, mode or "", b.get_attribute("data-cmd") or "move " + b.get_attribute("data-move")), b.click)
    page.fill("#cli", "$H")
    says_so("console", lambda: page.press("#cli", "Enter"))
    assert len(tried) > 20, tried
    page.locator("#cli").blur()
    page.evaluate("m => cmd('set_pos_mode', {mode: m})", old)
    page.evaluate("() => cmd('connect', {port: 'Simulation'})")
    expect(page.locator("#status")).to_have_text("ready")
    page.evaluate("() => cmd('home')")
    wait_idle(page)


def check_stop_is_red_only_while_moving(page):
    """Stop is a quiet button at rest and red while the machine moves, plots or waits; same place and size, never disabled."""
    stop = page.locator("#stop")
    red, quiet = re.compile(r"\bdanger\b"), re.compile(r"\boutlined\b")
    wait_idle(page)
    expect(stop).to_have_class(quiet)
    rest = stop.bounding_box()
    page.evaluate("() => cmd('goto', {x: 250, y: 180})")
    expect(stop).to_have_class(red)
    assert stop.bounding_box() == rest
    wait_idle(page)
    expect(stop).to_have_class(quiet)
    for status, look in (("plotting", red), ("paused", red), ("disconnected", quiet), ("error", quiet), ("ready", quiet)):
        page.evaluate("s => { S.state.status = s; renderReadout(); }", status)
        expect(stop).to_have_class(look)
        expect(stop).to_be_enabled()
    page.evaluate("() => cmd('plot')")
    expect(stop).to_have_class(red)
    stop.click()
    wait_idle(page)
    expect(stop).to_have_class(quiet)
    page.evaluate("() => cmd('goto', {x: 0, y: 0})")
    wait_idle(page)


def check_steps_in_messages_are_links(page):
    """"step 2" in a message opens the step: origin not set, outside the sheet (with the format focused), not connected, range unknown."""
    active = lambda i: expect(page.locator("#steps li").nth(i)).to_have_class(re.compile("active"))
    wait_idle(page)
    page.evaluate("() => cmd('disconnect')")
    expect(page.locator("#status")).to_have_text("disconnected")
    tab(page, 1)
    page.keyboard.press("ArrowRight")
    page.click("#connPop .link")
    active(0)
    expect(page.locator("#connPop")).to_be_hidden()
    page.evaluate("() => cmd('connect', {port: 'Simulation'})")
    expect(page.locator("#status")).to_have_text("ready")
    page.evaluate("() => cmd('release_motors')")
    page.wait_for_function("() => !S.state.bounds_known && !S.state.origin_set")
    wait_idle(page)
    tab(page, 3)
    page.locator(".msg", has_text="Origin not set").locator(".link").click()
    active(1)
    page.locator("button[data-fit=machine]").click(force=True)
    page.click("#rangePop .link")
    active(0)
    expect(page.locator("#rangePop")).to_be_hidden()
    tab(page, 3)
    page.evaluate("() => cmd('move_by', {dx: 2000, dy: 0})")
    msg = page.locator(".msg", has_text="leave the sheet")
    msg.locator(".link").focus()
    page.keyboard.press("Enter")                                # by keyboard too
    active(1)
    expect(page.locator("#fmt")).to_be_focused()
    assert "<" not in page.evaluate("() => outsideMsg().replace(/<[^>]+>/g, '')")   # the dialog keeps plain text
    page.evaluate("() => cmd('set_placement', {mode: '1:1'})")
    page.evaluate("() => { document.activeElement.blur(); return cmd('home'); }")
    wait_idle(page)


def check_errors_stay_in_a_window(page):
    """An error opens a window that stays until it is closed; a lost connection during a plot names the reason and links to step 1.
    Stop, the steps and the board tools stay free."""
    pop, text = page.locator("#errPop"), page.locator("#errText")
    wait_idle(page)
    page.evaluate("() => cmd('set_transform', {scale: 9999})")
    expect(text).to_have_text("Scale out of range.")
    expect(page.locator("#errStep")).to_be_hidden()
    page.evaluate("() => cmd('set_transform', {scale: 9999})")
    expect(text.locator("div")).to_have_count(1)                # the same one again
    page.evaluate("() => cmd('open_svg', {name: '<b>x</b>.txt', data: ''})")
    expect(text.locator("div")).to_have_count(2)
    tab(page, 3)                                                # still there after a click elsewhere
    expect(pop).to_be_visible()
    assert "Scale out of range." in page.locator("#log").text_content()
    page.click("#errClose")
    expect(pop).to_be_hidden()
    page.evaluate("() => cmd('goto', {x: 100, y: 100})")        # busy only lights up the status
    page.evaluate("() => cmd('jog', {dx: 1, dy: 0})")
    expect(pop).to_be_hidden()
    wait_idle(page)
    plotter = idraw_server.Handler.session.plotter
    page.evaluate("() => cmd('plot')")
    expect(page.locator("#status")).to_have_text("plotting")
    def dead(line, seconds=0.0, timeout=None):
        raise idraw_server.core.LinkLost("No reply to %s within 10 s." % line)
    plotter.transport.send = dead                               # the cable is pulled
    expect(text).to_contain_text("Connection failed: No reply to", timeout=15000)
    expect(page.locator("#status")).to_have_text("disconnected")
    page.set_viewport_size({"width": 920, "height": 690})       # narrow: still over the board only
    page.evaluate("() => showError('x', false)")
    box = pop.bounding_box()
    for free in ("#stop", "#steps", ".tools", "#fitseg"):
        b = page.locator(free).bounding_box()
        assert b["x"] >= box["x"] + box["width"] or b["x"] + b["width"] <= box["x"] or b["y"] + b["height"] <= box["y"], (free, b, box)
    page.set_viewport_size({"width": 1280, "height": 690})
    page.click("#errPop .link")
    expect(page.locator("#steps li").nth(0)).to_have_class(re.compile("active"))
    expect(pop).to_be_hidden()
    page.evaluate("() => cmd('connect', {port: '/dev/not-there'})")
    expect(text).to_contain_text("Connection failed: ", timeout=10000)
    page.click("#errClose")
    page.reload()                                               # the reasons are still in the log, each once
    page.wait_for_function("() => S && $('log').textContent.includes('! No reply to')")
    assert page.evaluate("() => S.log.filter(l => l === '! Scale out of range.').length") == 2, "asked for twice"
    page.evaluate("() => cmd('connect', {port: 'Simulation'})")
    expect(page.locator("#status")).to_have_text("ready")


def check_server_gone(page):
    """A command that does not get through is said in a window, Stop first of all; so is a lost connection after some
    seconds, and the tab names it. The window goes when the server is back."""
    text, gone = page.locator("#errText"), "Plotter Studio does not answer."
    page.evaluate("() => cmd('set_transform', {scale: 9999})")  # an error from before stays
    page.route("**/api/cmd", lambda r: r.abort("connectionrefused"))
    page.click("#stop")
    expect(text.locator("div")).to_have_text(["Scale out of range.", re.compile(gone + ".* not even Stop: .* power switch")])
    expect(page).to_have_title("No server · Plotter Studio")
    page.click("#resetBtn")                                     # nothing was reset: the view stays, and the page
    page.evaluate("() => { window.same = true; saveView(); }")
    page.click("#resetGo")
    expect(page.locator("#busyDlg")).to_be_hidden()
    assert page.evaluate("() => window.same && localStorage.length === 1")
    page.unroute("**/api/cmd")
    page.evaluate("() => cmd('set_transform', {scale: 1})")
    expect(text).to_have_text("Scale out of range.")
    expect(page).to_have_title("Plotter Studio")
    page.click("#errClose")
    def cut(*_args, **_kw):
        raise ConnectionResetError
    page.route("**/api/events", lambda r: r.abort("connectionrefused"))
    for q in idraw_server.Handler.session.clients:              # the network of the iPad is gone
        q.get = cut
        q.put(("log", "the last line"))
    expect(page.locator("#status")).to_have_text("no server")
    expect(page.locator("#errPop")).to_be_hidden()              # not for a short break
    expect(text).to_contain_text(gone, timeout=10000)
    page.unroute("**/api/events")
    expect(page.locator("#errPop")).to_be_hidden(timeout=15000)
    expect(page.locator("#status")).to_have_text("ready")
    page.click("button[data-cmd=home]")
    expect(page.locator("#status")).to_have_text("moving")      # events come again


def check_title_and_sound(page):
    """The tab tells how the plot goes; a pause, the end and an error of the machine sound, a refused entry and Stop do not."""
    title, heard = lambda t: expect(page).to_have_title(re.compile("^" + t), timeout=20000), lambda: page.evaluate("() => heard")
    page.evaluate("() => { window.heard = []; const c = chime; chime = n => { heard.push(Object.keys(NOTES).find(k => NOTES[k] === n)); c(n); }; }")
    plotter = idraw_server.Handler.session.plotter
    title("Plotter Studio$")
    page.evaluate("() => cmd('test_stroke')")
    title("Plotting · ")                                        # no share of the plot before
    wait_idle(page)
    page.evaluate("async () => { for (const index of [0, 2]) await cmd('set_layer', {index, enabled: false}); await cmd('plot'); }")
    title("Paused · ")                                          # before the red layer
    page.evaluate("() => cmd('set_transform', {scale: 9999})")
    assert heard() == ["pause"], heard()
    page.evaluate("() => cmd('resume')")
    title(r"\d+% · Plotter Studio$")
    title("Done · ")
    assert heard() == ["pause", "done"] and page.evaluate("() => audio.currentTime > 0.3"), heard()
    page.wait_for_function("() => audio.state === 'suspended'")
    page.click("#log")                                          # somebody is there
    title("Plotter Studio$")
    page.evaluate("async () => { await cmd('set_layer', {index: 2, enabled: true}); await cmd('set_layer', {index: 1, enabled: false}); await cmd('plot'); }")
    title(r"\d+% · ")
    page.evaluate("() => cmd('stop')")
    title("Plotter Studio$")
    send = plotter.transport.send
    def full(line, seconds=0.0, timeout=None):
        raise RuntimeError("error:9")
    plotter.transport.send = full
    page.evaluate("() => cmd('goto', {x: 100, y: 100})")
    title("Error · ")
    plotter.transport.send = send
    assert heard() == ["pause", "done", "error"], heard()
    page.keyboard.press("Shift")
    title("Plotter Studio$")
    page.click("#errClose")
    page.evaluate("async () => { for (const index of [0, 1, 2]) await cmd('set_layer', {index, enabled: true}); await cmd('goto', {x: 0, y: 0}); }")    # fine again
    expect(page.locator("#status")).to_have_text("ready")


def check_damaged_settings(page):
    """Started with a settings file that could not be read: the page says so in the error window, also after a reload."""
    session, text = idraw_server.Handler.session, "The settings file could not be read."
    session.settings_error = text
    try:
        for _ in range(2):
            page.reload()
            expect(page.locator("#errPop")).to_contain_text(text)
            page.click("#errClose")
            select_cmd(page, "#unit", "cm")                   # closed for good: another snapshot does not open it again
            select_cmd(page, "#unit", "mm")
            expect(page.locator("#errPop")).to_be_hidden()
    finally:
        session.settings_error = None


def check_busy_lights_up_the_status(page):
    """A key pressed while the carriage still moves: the status chip lights up, a held key adds one line to the log."""
    lit = "() => $('status').getAnimations().some(a => a.id === 'busy')"
    busy = "() => $('log').textContent.split('! Busy').length - 1"
    before = page.evaluate(busy)
    assert not page.evaluate(lit)
    replies = page.evaluate("""async () => { const r = [await cmd('goto', {x: 200, y: 150})];
        for (let i = 0; i < 4; i++) r.push(await cmd('jog', {dx: 1, dy: 0}));
        return [r, $('status').getAnimations().some(a => a.id === 'busy')]; }""")
    assert replies[0][0] == {"ok": True} and all(r["error"].startswith("Busy") for r in replies[0][1:]), replies
    assert replies[1] and page.evaluate(busy) == before + 1, (replies, before)
    looks = page.evaluate("""() => { const s = $('status'), look = () => { const c = getComputedStyle(s); return [c.backgroundColor, c.boxShadow]; };
        return ['moving', 'plotting', 'paused'].map(k => { s.getAnimations().forEach(a => a.cancel()); s.className = 'chip ' + k;
            const rest = look(); flashStatus(); const a = s.getAnimations().find(a => a.id === 'busy'); a.pause(); a.currentTime = 100;
            const lit = look(); a.cancel(); return [k, rest, lit]; }); }""")
    assert all(rest[1] == "none" and lit[1] != "none" for _, rest, lit in looks) and looks[0][1][0] != looks[0][2][0], looks   # visible in every busy state
    page.wait_for_function("() => !$('status').getAnimations().some(a => a.id === 'busy')")
    wait_idle(page)
    page.evaluate("() => cmd('goto', {x: 0, y: 0})")
    wait_idle(page)


def check_steps_fit_without_scrolling(page):
    for i in range(4):
        tab(page, i)
        over = page.evaluate("() => { const p = document.getElementById('panel'); return p.scrollHeight - p.clientHeight; }")
        assert over <= 1, "step %d overflows by %d px" % (i + 1, over)
        expect(page.locator("#steps li").nth(i)).to_have_class(re.compile("active"))


def check_keyboard_jog_and_pen(page):
    tab(page, 2)                      # Pen step shows the jog controls
    page.keyboard.press("2")          # 10 mm step
    page.keyboard.press("ArrowRight")
    expect(page.locator("#pos")).to_have_text("X 10.0  Y 0.0", timeout=10000)
    expect(page.locator("#penlbl")).to_have_text("pen up")   # jog raises the pen first
    page.keyboard.press("ArrowDown")
    expect(page.locator("#pos")).to_have_text("X 10.0  Y 10.0", timeout=10000)
    page.keyboard.press("Space")
    expect(page.locator("#penlbl")).to_have_text("pen down", timeout=10000)
    page.keyboard.press("Space")
    expect(page.locator("#penlbl")).to_have_text("pen up", timeout=10000)
    page.click("button[data-cmd=goto]")   # home symbol: back to the origin
    expect(page.locator("#pos")).to_have_text("X 0.0  Y 0.0", timeout=10000)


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
    """An open dialog takes the keys: nothing moves behind it. Only Esc still stops. Space on Cancel is a click on Cancel."""
    for button, dialog in (("#resetBtn", "#resetDlg"), ("#refBtn", "#ref")):
        for key in ("ArrowRight", "Space", "Shift+ArrowUp", "2"):
            page.click(button)
            expect(page.locator(dialog)).to_be_visible()
            assert sent(page, lambda: page.keyboard.press(key)) == [], (dialog, key)
            if key == "Space":                              # the first button has the focus
                expect(page.locator(dialog)).to_be_hidden()
            page.evaluate("d => document.querySelector(d).close()", dialog)
        page.click(button)
        assert sent(page, lambda: page.keyboard.press("Escape")) == ["stop"], dialog
        expect(page.locator(dialog)).to_be_hidden()
        assert sent(page, lambda: page.keyboard.press("Space")) == ["pen_toggle"]       # closed: as before
        assert sent(page, lambda: page.keyboard.press("Space")) == ["pen_toggle"]


def check_space_on_a_button(page):
    """Space presses the button Tab has reached, as Enter does. After a click with the mouse it moves the pen."""
    tab(page, 3)
    for key in ("Enter", "Space"):
        page.focus("#panel [data-cmd=frame]")
        assert sent(page, lambda: page.keyboard.press(key)) == ["frame"], key
    page.focus("#adj summary")
    assert sent(page, lambda: page.keyboard.press("Space")) == []
    assert page.evaluate("() => $('adj').open")
    page.evaluate("() => document.activeElement.blur()")
    page.click("#adj summary")
    assert not page.evaluate("() => $('adj').open")
    for pen in ("pen down", "pen up"):
        assert sent(page, lambda: page.keyboard.press("Space")) == ["pen_toggle"]
        expect(page.locator("#penlbl")).to_have_text(pen)
        assert not page.evaluate("() => $('adj').open")
    page.evaluate("() => cmd('goto', {x: 0, y: 0})")        # back from the corner of the frame
    wait_idle(page)


def check_console(page):
    cli = page.locator("#cli")
    cli.fill("G1 X-20 Y-10 F3000")
    cli.press("Enter")
    expect(page.locator("#pos")).to_have_text("X 10.0  Y 20.0", timeout=10000)
    expect(page.locator("#log")).to_contain_text("> G1 X-20 Y-10 F3000")
    expect(page.locator("#trace line")).to_have_count(1)
    cli.press("ArrowUp")
    expect(cli).to_have_value("G1 X-20 Y-10 F3000")
    cli.fill("")
    page.click("#refBtn")
    expect(page.locator("#ref")).to_be_visible()
    expect(page.locator("#ref tr[data-c='?']")).to_contain_text("<Idle|MPos:...> or Alarm")   # escaped, not swallowed as a tag
    page.click("#ref tr[data-c='$QP'] td")
    expect(page.locator("#ref")).to_be_hidden()
    expect(cli).to_have_value("$QP")
    cli.press("Enter")
    expect(page.locator("#log")).to_contain_text("> $QP")


def check_paper_and_title_block(page):
    tab(page, 1)
    select_cmd(page, "#fmt", "A3")
    wait_paper(page, "A3", 420, 297)
    select_cmd(page, "#orient", "portrait")
    wait_paper(page, "A3", 297, 420)
    select_cmd(page, "#fmt", "A4")
    select_cmd(page, "#orient", "landscape")
    wait_paper(page, "A4", 297, 210)


def drag_splitter(page, dy):
    box = page.locator("#splitter").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + dy, steps=5)
    page.mouse.up()


def check_splitter(page):
    board, console = page.locator(".board"), page.locator(".console")
    height = lambda loc: loc.evaluate("e => e.offsetHeight")
    h0 = height(board)
    drag_splitter(page, -150)
    assert abs(height(board) - (h0 - 150)) <= 2
    assert page.evaluate("() => +localStorage.boardH") == height(board)
    drag_splitter(page, 2000)                     # console keeps two log lines plus the input line
    assert height(console) >= 74
    drag_splitter(page, -2000)                    # board keeps 120 px
    assert height(board) >= 120
    page.locator("#splitter").dblclick()          # reset to the default and forget the stored height
    assert height(board) == h0
    assert page.evaluate("() => localStorage.boardH") is None


def check_zoom_and_pan(page):
    svg = page.locator("#preview")
    vb0 = [float(v) for v in svg.get_attribute("viewBox").split()]
    zoom = page.locator("#zoom")
    zoom.fill("6")                     # index 6 = 4x
    expect(page.locator("#zoomlbl")).to_have_text("4×")
    vb = [float(v) for v in svg.get_attribute("viewBox").split()]
    assert abs(vb[2] - vb0[2] / 4) < 1e-6 and abs(vb[3] - vb0[3] / 4) < 1e-6
    assert abs((vb[0] + vb[2] / 2) - (vb0[0] + vb0[2] / 2)) < 1e-6   # zoom keeps the centre
    assert svg.evaluate("s => s.classList.contains('pan')")
    box = svg.bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 100, cy + 50, steps=5)
    page.mouse.up()
    vb2 = [float(v) for v in svg.get_attribute("viewBox").split()]
    assert vb2[0] < vb[0] and vb2[1] < vb[1]   # dragging right and down shows what was left and above
    zoom.fill("0")                     # 0.5x
    expect(page.locator("#zoomlbl")).to_have_text("0.5×")
    vb3 = [float(v) for v in svg.get_attribute("viewBox").split()]
    assert abs(vb3[2] - vb0[2] * 2) < 1e-6
    assert not svg.evaluate("s => s.classList.contains('pan')")
    svg.dblclick()
    expect(page.locator("#zoomlbl")).to_have_text("1×")
    assert [float(v) for v in svg.get_attribute("viewBox").split()] == vb0


def tb_corner(page):
    """Corner of the sheet the title block strokes are in: tl, tr, bl or br."""
    pw, ph = page.evaluate("() => S.paper")
    pts = page.evaluate("() => S.strokes.filter(s => s.layer === S.layers.length - 1).flatMap(s => s.pts)")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    assert min(xs) >= 0 and max(xs) <= pw and min(ys) >= 0 and max(ys) <= ph
    return ("t" if max(ys) < ph / 2 else "b") + ("l" if max(xs) < pw / 2 else "r")


def check_zoom_number_shows_everything(page):
    """The number under the zoom slider is a button away from 1x: it shows the whole sheet or travel range again, centred."""
    lbl, zoom = page.locator("#zoomlbl"), page.locator("#zoom")
    vb = lambda: page.evaluate("() => $('preview').getAttribute('viewBox')")
    page.evaluate("() => { fitView(); renderPreview(); }")
    expect(lbl).to_be_disabled()
    for fit in ("machine", "sheet"):
        page.click("button[data-fit=%s]" % fit)
        whole = vb()
        for index in ("6", "0"):                                # 4x and 0.5x
            zoom.fill(index)
            page.evaluate("() => { if (ZOOM[zoomIdx] > 1) { panX = 40; panY = 25; renderPreview(); } }")
            assert vb() != whole
            lbl.click()
            assert vb() == whole, (fit, index)
            expect(lbl).to_have_text("1×")
            expect(lbl).to_be_disabled()
            assert zoom.input_value() == "2"


def check_follow_the_pen(page):
    """Zoomed in, Follow keeps the pen in the middle half of the board, also while plotting and after a reload,
    without drawing the paths again; dragging the board turns it off, a click does not."""
    btn = page.locator("#follow")
    where = """() => { const v = $('preview').viewBox.baseVal, s = S.state; return [(s.x - v.x) / v.width, (s.y - v.y) / v.height]; }"""
    centred = lambda: all(0.25 - 1e-3 <= f <= 0.75 + 1e-3 for f in page.evaluate(where))
    def goto(x, y):
        page.evaluate("([x, y]) => cmd('goto', {x, y})", [x, y])
        page.wait_for_function("([x, y]) => Math.abs(S.state.x - x) + Math.abs(S.state.y - y) < 0.01", arg=[x, y])
        wait_idle(page)
    tab(page, 1)
    goto(0, 0)
    expect(btn).to_be_hidden()                                  # 1x: everything is in view
    page.locator("#zoom").fill("6")
    expect(btn).to_have_attribute("aria-pressed", "false")
    goto(200, 150)
    goto(0, 0)
    assert not centred()                                        # off: the view stays
    btn.click()
    assert centred()
    page.evaluate("() => { document.querySelector('#strokes path').kept = true; }")
    goto(200, 150)
    assert centred() and page.evaluate("() => document.querySelector('#strokes path').kept === true")
    mat, vb = page.evaluate("() => { const r = document.querySelector('.mat'), v = $('preview').viewBox.baseVal; return [[+r.getAttribute('x'), +r.getAttribute('y')], [v.x, v.y]]; }")
    assert abs(mat[0] - vb[0]) + abs(mat[1] - vb[1]) < 1e-3, (mat, vb)     # the grid moves along
    page.reload()
    page.wait_for_function("() => S && document.querySelector('#strokes path')")
    expect(btn).to_have_attribute("aria-pressed", "true")
    assert centred()
    page.evaluate("() => { window.off = []; const old = renderPen; renderPen = () => { old(); const v = $('preview').viewBox.baseVal, s = S.state, x = (s.x - v.x) / v.width, y = (s.y - v.y) / v.height; off.push(x < .249 || x > .751 || y < .249 || y > .751); }; }")
    page.evaluate("() => cmd('plot')")
    page.wait_for_function("() => off.length > 30", timeout=30000)
    assert not page.evaluate("() => off.includes(true)")
    page.evaluate("() => cmd('stop')")
    wait_idle(page)
    box = page.locator("#preview").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.click(x, y)
    expect(btn).to_have_attribute("aria-pressed", "true")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y + 30, steps=4)
    page.mouse.up()
    expect(btn).to_have_attribute("aria-pressed", "false")
    goto(0, 0)
    page.evaluate("() => { fitView(); renderPreview(); }")
    expect(btn).to_be_hidden()


def check_title_block_corner(page):
    """The title block is a server setting and a virtual last layer whose Plot box turns it on and off; the board shows it as strokes."""
    btn = page.locator("#tbpos")
    tb_layer = page.locator("#panel tr", has_text="Title block")
    corner = lambda: tb_corner(page)
    expect(btn).to_have_attribute("data-corner", "br")
    assert corner() == "br"
    tab(page, 3)
    expect(tb_layer).to_have_count(1)
    for want in ("bl", "tl", "tr"):
        btn.click()
        expect(btn).to_have_attribute("data-corner", want)
        assert corner() == want, (want, corner())
    box = tb_layer.locator("input[data-k=enabled]")
    btn.click()                                            # off: the row stays, its Plot box empty, no strokes
    expect(btn).to_have_attribute("data-corner", "off")
    expect(tb_layer).to_have_count(1)
    expect(box).not_to_be_checked()
    expect(box).to_be_enabled()
    expect(page.locator("#strokes path.tb")).to_have_count(0)
    assert page.evaluate("() => S.tb_corner") == "off"
    page.reload()
    expect(btn).to_have_attribute("data-corner", "off")                          # remembered on the server
    box.check()                                            # off came from the button after tr: on again continues the cycle
    expect(btn).to_have_attribute("data-corner", "br")
    assert corner() == "br"
    box.uncheck()                                          # and off again, like the corner button
    expect(btn).to_have_attribute("data-corner", "off")
    page.wait_for_function("() => !S.strokes.some(s => s.layer === S.layers.length - 1)")   # neither plotted nor drawn
    btn.click()
    expect(btn).to_have_attribute("data-corner", "br")
    expect(box).to_be_checked()


def check_title_block_links(page):
    """A click on a row of the title block opens the control its text comes from; the block grows with a long name."""
    page.evaluate("() => { cmd('set_title_block', {corner: 'br'}); fitView(); renderPreview(); }")
    page.wait_for_function("() => S.tb_boxes.length === 5")
    for row, step, field in (("SHEET", 1, "fmt"), ("PEN", 2, "line_width"), ("FEED", 2, "feed_draw"), ("SCALE", 3, "plS")):
        page.click(".tbrow[data-row=%s]" % row)
        expect(page.locator("#steps li").nth(step)).to_have_class(re.compile("active"))
        expect(page.locator("#" + field)).to_be_focused()
    with page.expect_file_chooser():
        page.click(".tbrow[data-row=FILE]")
    old, width = page.evaluate("() => S.profile_name"), page.evaluate("() => S.tb_boxes[0][3]")
    name = "Fineliner with a very long name for the title block"
    page.evaluate("n => cmd('save_profile', {name: n})", name)
    page.wait_for_function("w => S.tb_boxes[0][3] > w + 10", arg=width)
    page.evaluate("n => cmd('load_profile', {name: n})", old)
    page.wait_for_function("n => S.profile_name === n", arg=old)
    page.click("#adj summary")
    wait_idle(page)


def check_title_block_switches(page):
    """Corner button and the title block's Plot box used in turn: on again goes where the button would go next,
    so the title block never jumps (it went to bottom right after the box had turned it off in another corner)."""
    page.evaluate("() => cmd('set_title_block', {corner: 'br'})")
    btn, box = page.locator("#tbpos"), page.locator("#panel tr", has_text="Title block").locator("input[data-k=enabled]")
    expect(btn).to_have_attribute("data-corner", "br")
    tab(page, 3)
    steps = [("button", "bl"), ("button", "tl"), ("untick", "off"), ("button", "tl"),   # back where the box left it
             ("untick", "off"), ("tick", "tl"), ("button", "tr"), ("button", "off"),
             ("tick", "br"), ("button", "bl")]                                            # off by the button: the cycle goes on
    for i, (action, want) in enumerate(steps):
        if action == "button":
            with page.expect_response(lambda r: "/api/cmd" in r.url):
                btn.click()
        elif action == "tick":
            box.check()
        else:
            box.uncheck()
        expect(btn).to_have_attribute("data-corner", want)
        if want == "off":
            expect(box).not_to_be_checked()
            expect(page.locator("#strokes path.tb")).to_have_count(0)
        else:
            expect(box).to_be_checked()
            assert tb_corner(page) == want, (i, action, want, tb_corner(page))


def check_paper_fields_and_orientation(page):
    tab(page, 1)
    select_cmd(page, "#fmt", "A5")
    expect(page.locator("#paperSize")).to_have_text("210 × 148 mm")
    expect(page.locator("#pw, #ph, #paperApply")).to_have_count(0)   # only Custom has fields
    expect(page.locator("#preview rect[fill='var(--paper)']").first).to_have_attribute("width", "210")
    select_cmd(page, "#orient", "portrait")
    expect(page.locator("#paperSize")).to_have_text("148 × 210 mm")
    expect(page.locator("#preview rect[fill='var(--paper)']").first).to_have_attribute("height", "210")
    select_cmd(page, "#fmt", "Custom")
    wait_paper(page, "Custom", 148, 210)   # panel re-rendered, starts from the size before
    assert page.evaluate("() => $('panel').scrollHeight <= $('panel').clientHeight")   # still no scrolling with the extra row
    expect(page.locator("#pw")).to_have_value("148.0")
    page.fill("#pw", "300")
    page.fill("#ph", "200")
    page.click("#paperApply")
    wait_paper(page, "Custom", 300, 200)
    select_cmd(page, "#orient", "portrait")     # Custom: the fields rule, orientation does not swap them
    wait_paper(page, "Custom", 300, 200)


def check_paper_same_as_drawing(page):
    """Paper step: the button takes the sheet from the drawing's page, also when it is turned; a page
    without a known format becomes Custom."""
    def drawing(name):
        tab(page, 2)
        select_cmd(page, "#testFile", name)
        page.wait_for_function("n => S.test_file === n", arg=name)
        tab(page, 1)
    drawing("A3-portrait-pen-calibration.svg")
    wait_paper(page, "A4", 297, 210)                       # nothing changes by itself
    click_cmd(page, "#paperSame")
    wait_paper(page, "A3", 297, 420)
    expect(page.locator("#fmt")).to_have_value("A3")
    expect(page.locator("#orient")).to_have_value("portrait")
    page.evaluate("() => cmd('rotate', {step: 90})")
    page.wait_for_function("() => S.tf.rot === 90")
    click_cmd(page, "#paperSame")
    wait_paper(page, "A3", 420, 297)
    page.evaluate("() => cmd('rotate', {step: -90})")
    page.wait_for_function("() => S.tf.rot === 0")
    page.evaluate("() => { S.page = [123, 45]; }")
    click_cmd(page, "#paperSame")
    wait_paper(page, "Custom", 123, 45)
    drawing("")
    click_cmd(page, "#paperSame")
    wait_paper(page, "A4", 297, 210)
    page.evaluate("() => cmd('set_placement', {mode: '1:1'})")
    page.wait_for_function("() => S.placement === '1:1'")


def check_units(page):
    page.evaluate("() => { window.path = $('drawing').firstChild; }")
    select_cmd(page, "#unit", "cm")
    expect(page.locator("#unit")).to_have_value("cm")
    page.wait_for_function("() => S.unit === 'cm'")
    assert page.evaluate("() => !!path && path === $('drawing').firstChild"), "the board drew the same drawing again"
    tab(page, 2)
    expect(page.locator(".jog .seg .btn")).to_have_text(["0.1", "1", "5"])
    page.keyboard.press("2")
    page.keyboard.press("ArrowRight")                      # moves the carriage, not the unit list
    expect(page.locator("#pos")).to_have_text("X 1.00  Y 0.00", timeout=10000)
    expect(page.locator("#unit")).to_have_value("cm")
    wait_idle(page)


def check_pen_height_steps(page):
    """Pen step: − and + change the height by 0.5 mm, a typed value is taken; both in one row."""
    tab(page, 2)
    old = page.evaluate("() => S.state.profile")
    for key in ("pen_up", "pen_down"):
        click_cmd(page, "button[data-nz='%s,0.5']" % key)
        expect(page.locator("#" + key)).to_have_value(re.compile("^%g$" % (old[key] + 0.5)))
        click_cmd(page, "button[data-nz='%s,-0.5']" % key)
        expect(page.locator("#" + key)).to_have_value("%g" % old[key])
    page.fill("#pen_down", "4.2")
    with page.expect_response(lambda r: "/api/cmd" in r.url):
        page.press("#pen_down", "Enter")
    page.wait_for_function("() => S.state.profile.pen_down === 4.2")
    page.evaluate("v => cmd('set_profile', {pen_down: v})", old["pen_down"])
    tops = [page.locator(s).bounding_box()["y"] for s in ("#pen_up", "#pen_down")]
    assert tops[0] == tops[1], tops
    wait_idle(page)


def check_decimal_comma(page):
    """0,5 is 0.5 in every number field. What is no number, or makes no sense, opens the error window and the old value is back."""
    error, value = page.locator("#errPop"), lambda js: page.evaluate("() => " + js)

    def typed(field, text):
        page.fill(field, text)
        page.press(field, "Enter")

    old = value("S.state.profile")
    tab(page, 2)
    for key, text in (("line_width", "0,45"), ("pen_up", "0,75"), ("feed_draw", "1800,0")):
        typed("#" + key, text)
        page.wait_for_function("([k, v]) => S.state.profile[k] === v", arg=[key, float(text.replace(",", "."))])
        expect(page.locator("#" + key)).to_have_value(text.replace(",", "."))
    for key, text in (("line_width", "0"), ("feed_draw", "-500"), ("feed_travel", "fast"), ("pen_down", "")):
        now = value("S.state.profile.%s" % key)
        typed("#" + key, text)
        expect(error).to_contain_text('not "%s"' % text)
        expect(page.locator("#" + key)).to_have_value("%g" % now)
        assert value("S.state.profile.%s" % key) == now
        page.click("#errClose")
    page.route("**/api/cmd", lambda r: (page.wait_for_timeout(200), r.continue_()))        # Save is clicked before the answer
    page.fill("#line_width", "wide")
    page.fill("#profName", "Never saved")
    page.click("#profSave")
    expect(error).to_contain_text('not "wide"')
    page.wait_for_timeout(500)
    page.unroute("**/api/cmd")
    assert not value("'Never saved' in S.profiles")
    page.click("#errClose")
    page.evaluate("p => cmd('set_profile', p)", old)
    tab(page, 3)
    page.click("#adj summary")
    for field, text, js, want in (("#plX", "12,5", "S.content[0]", 12.5), ("#plS", "50,5", "S.tf.scale", 0.505), ("#plM", "7,5", "alignMargin", 7.5)):
        typed(field, text)
        page.wait_for_function("v => Math.abs((%s) - v) < 0.001" % js, arg=want)
    typed("#plM", "-1")
    expect(error).to_contain_text('not "-1"')
    expect(page.locator("#plM")).to_have_value("7.5")
    page.click("#errClose")
    click_cmd(page, "button[data-pl='1:1']")
    tab(page, 1)
    select_cmd(page, "#fmt", "Custom")
    page.wait_for_function("() => S.paper_name === 'Custom'")
    for w, h in (("100,5", "80"), ("0", "80"), ("wide", "80")):
        page.fill("#pw", w)
        page.fill("#ph", h)
        click_cmd(page, "#paperApply")
        if w != "100,5":
            expect(error).to_contain_text("Width and height")
            page.click("#errClose")
        page.wait_for_function("() => S.paper[0] === 100.5 && S.paper[1] === 80")
        expect(page.locator("#pw")).to_have_value("100.5")


def check_plot_with_pause(page):
    tab(page, 3)
    expect(page.locator("#layers tr, .layers tr, #panel input[type=checkbox]").first).to_be_visible()
    page.click("button[data-cmd=plot]")
    expect(page.locator("#status")).to_have_text("plotting", timeout=10000)
    expect(page.locator("#overlay")).to_have_class(re.compile("show"), timeout=60000)
    expect(page.locator("#pauseName")).to_have_text("Pause before layer !2 Detail red")
    expect(page.locator("#ptxt")).to_have_text(re.compile(r"^path \d+ / \d+ · \d+% done · ~\d+:\d\d min left$"))
    page.click("#pauseGo")
    expect(page.locator("#overlay")).not_to_have_class(re.compile("show"))
    expect(page.locator("#log")).to_contain_text("Plot finished.", timeout=120000)
    expect(page.locator("#status")).to_have_text("ready", timeout=15000)
    n = page.evaluate("() => S.strokes.length")
    expect(page.locator("#strokes path.done")).to_have_count(n)   # drawing plus title block
    expect(page.locator("#ptxt")).to_have_text("path %d / %d · 100%% done" % (n, n))


def check_pause_button(page):
    """Pause in the Plot step: waits after the current path, the dialog survives a reload, Continue
    finishes the plot; the button is there only while plotting."""
    tab(page, 3)
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").uncheck()
    page.wait_for_function("() => !S.layers[1].pause")
    expect(page.locator("#pauseBtn")).to_have_count(0)
    page.click("button[data-cmd=plot]")
    page.click("#pauseBtn")
    expect(page.locator("#overlay")).to_have_class(re.compile("show"), timeout=30000)
    expect(page.locator("#pauseName")).to_have_text("Plot paused")
    expect(page.locator("#status")).to_have_text("paused")
    expect(page.locator("#penlbl")).to_have_text("pen up")
    i, n = page.evaluate("() => [S.progress.i, S.strokes.length]")
    assert 0 < i < n, (i, n)
    page.reload()                                            # Continue must not get lost
    expect(page.locator("#overlay")).to_have_class(re.compile("show"))
    assert page.evaluate("() => S.progress.i") == i
    page.click("#pauseGo")
    expect(page.locator("#overlay")).not_to_have_class(re.compile("show"))
    expect(page.locator("#log")).to_contain_text("Plot finished.", timeout=120000)
    expect(page.locator("#status")).to_have_text("ready", timeout=15000)
    expect(page.locator("#strokes path.done")).to_have_count(n)
    expect(page.locator("#pauseBtn")).to_have_count(0)
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").check()
    page.wait_for_function("() => S.layers[1].pause")


def check_pen_in_a_pause(page):
    """The window of a pause sets the next pen: profile, heights (steps, typed, by key), Up and Down. The page follows, also
    after a reload, a wrong number is refused as in step 3, and Continue raises the pen to its height before the carriage moves.
    No key ends the plot by accident: Space presses no button behind the window, Esc closes an error or a dialog first."""
    window, pen, old = page.locator("#overlay"), page.locator("#penlbl"), page.evaluate("() => S.profile_name")
    plotter, lines = idraw_server.Handler.session.plotter, []
    send = plotter.transport.send
    plotter.transport.send = lambda line, *a, **k: (lines.append(line), send(line, *a, **k))[1]

    def sent_last(line):
        t0 = time.time()
        while lines[-1:] != [line]:
            assert time.time() - t0 < 5, (line, lines[-3:])
            time.sleep(0.01)
    page.evaluate("""async old => { await cmd('set_profile', {pen_up: 2, pen_down: 6}); await cmd('save_profile', {name: 'Brush'});
        await cmd('load_profile', {name: old}); }""", old)
    wait_idle(page)
    tab(page, 3)
    click_cmd(page, "button[data-cmd=plot]")
    page.locator("#stop").focus()                               # reached with Tab while the plot runs
    expect(window).to_have_class(re.compile("show"), timeout=60000)
    for label in ("pen down", "pen up"):
        page.keyboard.press("Space")
        expect(pen).to_have_text(label)
    page.keyboard.press("Tab")
    assert page.evaluate("() => document.activeElement.id") == "pauseProf"
    tops = page.evaluate("() => ['#pauseUp', '#pauseDown', '#pausePen [data-cmd=pen_up]', '#pausePen [data-cmd=pen_down]'].map(q => { const r = document.querySelector(q).getBoundingClientRect(); return r.top + r.height / 2; })")
    assert max(tops) - min(tops) < 1, tops
    select_cmd(page, "#pauseProf", "Brush")                     # the pen is up and goes to the height of the new one
    expect(page.locator("#pauseUp")).to_have_value("2")
    expect(page.locator("#pauseDown")).to_have_value("6")
    sent_last("G1 Z2.00 F5000")
    page.click("#pausePen [data-cmd=pen_down]")
    expect(pen).to_have_text("pen down")
    page.click("#pausePen [data-nz='pen_down,-0.5']")           # it follows every change
    expect(page.locator("#pauseDown")).to_have_value("5.5")
    page.fill("#pauseDown", "5,2")
    page.press("#pauseDown", "Enter")
    page.wait_for_function("() => S.state.profile.pen_down === 5.2")
    expect(page.locator("#pauseDown")).to_have_value("5.2")
    page.fill("#pauseDown", "deep")
    page.press("#pauseDown", "Enter")
    expect(page.locator("#errPop")).to_contain_text('not "deep"')
    expect(page.locator("#pauseDown")).to_have_value("5.2")
    page.locator("#pauseDown").blur()
    page.keyboard.press("Escape")
    expect(page.locator("#errPop")).to_be_hidden()
    page.evaluate("() => $('resetDlg').showModal()")            # open since before the pause
    page.keyboard.press("Escape")
    expect(page.locator("#resetDlg")).to_be_hidden()
    page.keyboard.press("Shift+ArrowDown")
    expect(page.locator("#pauseDown")).to_have_value("5.7")
    sent_last("G1 Z5.70 F5000")
    assert plotter.status == "paused"
    page.keyboard.press("Space")
    expect(pen).to_have_text("pen up")
    page.keyboard.press("Space")
    expect(pen).to_have_text("pen down")
    page.reload()
    expect(window).to_have_class(re.compile("show"))
    assert [page.input_value(f) for f in ("#pauseProf", "#pauseUp", "#pauseDown")] == ["Brush", "2", "5.7"]
    del lines[:]
    page.click("#pauseGo")
    expect(window).not_to_have_class(re.compile("show"))
    expect(page.locator("#pausePen *")).to_have_count(0)
    page.wait_for_function("() => S.state.status === 'plotting'")
    page.keyboard.press("Escape")
    expect(page.locator("#status")).to_have_text("ready", timeout=15000)
    wait_idle(page)
    assert lines[0] == "G1 Z2.00 F5000" and lines[1].startswith("G1 X"), lines[:3]
    del plotter.transport.send
    page.evaluate("n => cmd('load_profile', {name: n}).then(() => cmd('delete_profile', {name: 'Brush'}))", old)
    page.wait_for_function("() => !('Brush' in S.profiles)")


def check_locked_while_plotting(page):
    """What changes the drawing is disabled while a plot runs or waits, in every step, and free afterwards."""
    tab(page, 3)
    ids = {3: ["#hiding", "#sorting", "#joining", "button[data-pl=fit]", "#panel input[data-k=enabled] >> nth=0"],
           1: ["#fmt", "#orient", "#paperSame"], 0: ["#model", "#ownAdd"]}
    header = ["#openBtn", "#testFile", "#resetBtn", "#tbpos"]
    click_cmd(page, "button[data-cmd=plot]")
    expect(page.locator("#overlay")).to_have_class(re.compile("show"), timeout=60000)   # waits before layer 2
    for i, sels in ids.items():
        page.evaluate("i => showStep(i)", i)                  # the dialog covers the tabs
        for s in sels + header:
            expect(page.locator(s)).to_be_disabled()
    expect(page.locator("#openBtn")).to_have_attribute("title", "Locked while plotting")
    page.click("#pauseStop")                                  # ends while step 1 is open: unlocks there too
    for s in ids[0] + header:
        expect(page.locator(s)).to_be_enabled(timeout=30000)
    expect(page.locator("#ownDel")).to_be_disabled()          # but not the bin of a model that cannot be deleted
    expect(page.locator("#ownDel")).to_have_attribute("title", "Only plotters of your own can be deleted")
    expect(page.locator("#openBtn")).to_have_attribute("title", re.compile("^Open a drawing"))
    wait_idle(page)
    for i, sels in ids.items():
        tab(page, i)
        for s in sels:
            expect(page.locator(s)).to_be_enabled()


def check_narrow_layout(page):
    """iPad upright: board, steps, log from top to bottom, and the app bar with Stop stays on top."""
    size = page.viewport_size
    page.set_viewport_size({"width": 820, "height": 1180})
    tab(page, 3)
    y = lambda s: page.locator(s).bounding_box()["y"]
    assert y("#preview") < y("#steps") < y("#panel") < y("#log"), [y(s) for s in ("#preview", "#steps", "#panel", "#log")]
    page.evaluate("() => $('cli').scrollIntoView()")
    assert page.evaluate("() => scrollY + document.body.scrollTop") > 100 and abs(y("header")) < 1, y("header")
    box = page.locator("header").bounding_box()
    assert box["width"] <= 820 and page.evaluate("() => { const h = document.querySelector('header'); return h.scrollWidth <= h.clientWidth; }")
    expect(page.locator("#stop")).to_be_in_viewport()
    page.evaluate("() => scrollTo(0, 0)")
    page.set_viewport_size(size)


def check_sizes_for_fingers(page):
    """On a touch screen everything that is tapped is at least 44 px, across as well as upright; with a mouse the sizes stay."""
    small = """() => [...document.querySelectorAll('button:not(.link),select,input:not([type=file]),summary,#splitter')].filter(e => e.offsetParent)
        .map(e => [e, (e.matches('[type=checkbox],[type=radio]') && e.closest('label') || e).getBoundingClientRect()])
        .filter(([, r]) => Math.min(r.width, r.height) < 43.9).map(([e, r]) => `${e.id || e.getAttribute('aria-label') || e.textContent}: ${r.width} x ${r.height}`)"""
    for size in ((1180, 820), (1080, 810), (820, 1180)):
        context = page.context.browser.new_context(viewport=dict(zip(("width", "height"), size)), has_touch=True, is_mobile=True)
        tablet = context.new_page()
        tablet.goto(page.url)
        tablet.wait_for_function("() => S")
        assert tablet.evaluate("() => matchMedia('(pointer: coarse)').matches")
        for i in range(4):
            tablet.locator("#steps button").nth(i).tap()
            if i == 3:
                tablet.locator("#adj summary").tap()
            assert tablet.evaluate(small) == [], (size, i + 1, tablet.evaluate(small))
            assert tablet.evaluate("() => { const p = $('panel'), h = document.querySelector('header'); return p.scrollWidth <= p.clientWidth && h.scrollWidth <= h.clientWidth; }"), (size, i + 1)
        for show in ("$('resetDlg').showModal()", "$('resetDlg').close(); ownPlotter()", "$('ownDlg').close(); $('ref').showModal()", "$('ref').close(); showError('x')"):
            tablet.evaluate("() => { %s }" % show)
            assert tablet.evaluate(small) == [], (size, show, tablet.evaluate(small))
        context.close()
    assert page.evaluate("() => $('stop').offsetHeight") == 40


def check_speed_in_the_pen_step(page):
    """Feed rates and pen width stand in the Pen step; Save keeps them in the profile with the heights."""
    tab(page, 2)
    expect(page.locator("label[for=line_width]")).to_have_text("Pen width (mm)")
    old = page.evaluate("() => [S.profile_name, S.state.profile]")
    for key, value in (("feed_draw", "1500"), ("feed_travel", "7000"), ("line_width", "0.5")):
        page.fill("#" + key, value)
        with page.expect_response(lambda r: "/api/cmd" in r.url):
            page.press("#" + key, "Enter")
    page.wait_for_function("() => S.state.profile.line_width === 0.5")
    page.fill("#profName", "speed-check")
    page.click("#profSave")
    page.wait_for_function("() => S.profiles['speed-check']")
    p = page.evaluate("() => S.profiles['speed-check']")
    assert (p["feed_draw"], p["feed_travel"], p["line_width"]) == (1500, 7000, 0.5), p
    page.evaluate("([n, p]) => cmd('load_profile', {name: n}).then(() => cmd('set_profile', p))", old)
    page.wait_for_function("v => S.state.profile.feed_draw === v", arg=old[1]["feed_draw"])
    wait_idle(page)


def check_buttons_level_with_fields(page):
    """A button beside a text field or list stands on the same middle line as the field's box."""
    mid = lambda s: (lambda b: b["y"] + b["height"] / 2)(page.locator(s).bounding_box())
    for step, field, buttons in ((0, "#port", ["#connBtn"]), (0, "#model", ["#ownAdd", "#ownDel"]), (2, "#prof", ["#profSave", "#profDel"]), (3, "#plR", ["button[data-rot='1']"])):
        tab(page, step)
        if step == 3:
            page.click("#adj summary")
        for b in buttons:
            assert abs(mid(field) - mid(b)) < 0.6, (b, mid(field), mid(b))
    page.click("#adj summary")


def check_delete_profile(page):
    """Pen step: the bin deletes the chosen profile after a question and goes back to Default, which stays;
    it is disabled while a plot runs."""
    tab(page, 2)
    bin_, old = page.locator("#profDel"), page.evaluate("() => S.profile_name")
    page.fill("#profName", "to <b>delete</b>")
    page.click("#profSave")
    page.wait_for_function("() => S.profile_name === 'to <b>delete</b>'")
    page.evaluate("() => cmd('set_profile', {line_width: 0.9})")
    page.evaluate("() => { S.state.status = 'plotting'; renderReadout(); }")
    expect(bin_).to_be_disabled()
    page.evaluate("() => { S.state.status = 'ready'; renderReadout(); }")
    bin_.click()
    expect(page.locator("#delText")).to_have_text("to <b>delete</b>")
    page.click("#delCancel")
    assert page.evaluate("() => 'to <b>delete</b>' in S.profiles")
    bin_.click()
    page.click("#delGo")
    page.wait_for_function("() => S.profile_name === 'Default' && !('to <b>delete</b>' in S.profiles)")
    assert page.evaluate("() => S.state.profile.line_width === S.profiles.Default.line_width")
    expect(bin_).to_be_disabled()
    assert "error" in page.evaluate("() => fetch('/api/cmd', {method: 'POST', body: JSON.stringify({cmd: 'delete_profile', name: 'Default'})}).then(r => r.json())")
    page.reload()                                               # gone from the settings too
    page.wait_for_function("() => S && !('to <b>delete</b>' in S.profiles)")
    page.evaluate("n => cmd('load_profile', {name: n})", old)
    page.wait_for_function("n => S.profile_name === n", arg=old)


def check_reset_button(page):
    select_cmd(page, "#unit", "cm")
    page.locator("#zoom").fill("6")
    page.locator("#tbpos").click()
    tab(page, 1)
    select_cmd(page, "#fmt", "A3")
    tab(page, 3)
    page.click("button[data-pl=fit]")
    page.locator("#panel input[data-k=enabled]").first.uncheck()
    page.click("#resetBtn")
    expect(page.locator("#resetDlg")).to_be_visible()
    page.click("#resetCancel")                     # cancel changes nothing
    expect(page.locator("#resetDlg")).to_be_hidden()
    expect(page.locator("#unit")).to_have_value("cm")
    assert page.evaluate("() => S.paper_name") == "A3"
    page.click("#resetBtn")
    page.click("#resetGo")
    expect(page.locator("#steps li")).to_have_count(4)   # page reloaded
    expect(page.locator("#steps li").nth(0)).to_have_class(re.compile("active"))   # the saved view is gone
    expect(page.locator("#unit")).to_have_value("mm")
    wait_paper(page, "A3", 420, 297)                     # paper stays
    assert page.evaluate("() => S.placement") == "1:1"
    expect(page.locator("#zoomlbl")).to_have_text("1×")
    expect(page.locator("#tbpos")).to_have_attribute("data-corner", "off")
    expect(page.locator("#status")).to_have_text("ready")   # connection stays
    tab(page, 3)
    for i, box in enumerate(page.locator("#panel input[data-k=enabled]").all()):
        expect(box).to_be_checked(checked=i < 2)            # not the title block
    expect(page.locator("#panel input[data-k=pause]").nth(0)).not_to_be_checked()   # "1 Frame"
    expect(page.locator("#panel input[data-k=pause]").nth(1)).to_be_checked()       # "!2 Detail red"
    assert page.evaluate("() => Object.keys(localStorage)") == ["view"]   # only the new page's own view


def check_test_drawing_dropdown(page):
    """List at Open SVG: a file from tests/ replaces the document, the first entry brings it back;
    switching clears trace, done marks and progress."""
    tab(page, 2)
    before = page.locator("#trace line").count()           # the stop before may have left one, depending on its moment
    page.keyboard.press("2")
    page.keyboard.press("ArrowRight")                      # leaves one trace segment
    expect(page.locator("#trace line")).to_have_count(before + 1)
    tab(page, 2)
    files = page.locator("#testFile option").all_text_contents()
    assert files[0] == "idraw_demo.svg" and "A4-landscape-accuracy.svg" in files, files
    groups = page.evaluate("() => [...document.querySelectorAll('#testFile optgroup')].map(g => [g.label, g.children.length])")
    assert groups == [["Document", 1], ["Test drawings", len(files) - 1]], groups
    select_cmd(page, "#testFile", "A4-landscape-accuracy.svg")
    page.wait_for_function("() => S.svg_name === 'A4-landscape-accuracy.svg' && S.test_file === 'A4-landscape-accuracy.svg'")
    expect(page.locator("#trace line")).to_have_count(0)
    expect(page.locator("#strokes path.done")).to_have_count(0)
    assert page.evaluate("() => S.progress") is None
    tab(page, 3)
    expect(page.locator("#panel tr", has_text="Accuracy")).to_have_count(1)
    tab(page, 2)
    select_cmd(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg' && S.test_file === ''")
    tab(page, 3)
    expect(page.locator("#panel tr", has_text="1 Frame")).to_have_count(1)


def check_open_svg(page):
    """Open SVG in the app bar: a picked file replaces the document, the same file again brings its
    changes, a broken file leaves the drawing alone and says so in the log. Another drawing is shown
    whole, also when the page came back zoomed in; the same file again keeps the zoom."""
    page.locator("#zoom").fill("5")
    page.reload()
    expect(page.locator("#zoomlbl")).to_have_text("3×")
    with open(os.path.join(HERE, "idraw_demo.svg"), encoding="utf-8") as f:
        demo = f.read()
    def pick(path):
        with page.expect_file_chooser() as fc:
            page.click("#openBtn")
        with page.expect_response(lambda r: "/api/cmd" in r.url):
            fc.value.set_files(path)
    header = page.evaluate("() => { const h = document.querySelector('header'); return [h.scrollWidth, h.clientWidth]; }")
    assert header[0] <= header[1], header
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "mine.svg")
        for layer in ("First", "Second"):                  # same file, changed in between
            with open(path, "w", encoding="utf-8") as f:
                f.write(demo.replace("1 Frame", layer))
            pick(path)
            page.wait_for_function("n => S.svg_name === 'mine.svg' && S.layers[0].name === n", arg=layer)
            expect(page.locator("#zoomlbl")).to_have_text("1×" if layer == "First" else "3×")
            page.locator("#zoom").fill("5")
        with open(path, "w") as f:
            f.write("<svg")
        pick(path)
        expect(page.locator("#log")).to_contain_text("! Cannot read mine.svg")
        assert page.evaluate("() => S.layers[0].name") == "Second"
    pick(os.path.join(HERE, "idraw_demo.svg"))             # the other checks expect the demo
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg' && S.layers[0].name === '1 Frame'")


def check_what_the_file_lacks(page):
    """Step 4 says how many texts and images are left out, and that a file does not say how large it is."""
    def load(name, body, head='viewBox="0 0 192 96"'):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" %s><path d="M0 0H96" stroke="#000"/>%s</svg>' % (head, body)
        return page.evaluate("([name, data]) => cmd('open_svg', {name, data})", [name, base64.b64encode(svg.encode()).decode()])
    tab(page, 3)
    msg = page.locator("#panel .msg")
    load("a.svg", "<text>Hello</text><text>you</text><image/>")
    expect(msg).to_have_text([re.compile(r"96 units are taken as 1 inch, .* the page 50\.8 × 25\.4 mm\."),
                              re.compile(r"^2 texts and 1 image are left out, .* Convert text to paths")])
    assert "error" in load("b.svg", "<g>")                  # cannot be read: the drawing stays, and what is known about it
    expect(msg).to_have_count(2)
    load("c.svg", "<image/>", 'width="50mm" height="25mm"')
    expect(msg).to_have_text(["1 image is left out, only lines can be plotted."])
    page.evaluate("() => cmd('load_test', {name: S.test_files[0]})")
    expect(msg).to_have_count(0)
    with open(os.path.join(HERE, "idraw_demo.svg"), "rb") as f:     # the other checks expect the demo
        page.evaluate("data => cmd('open_svg', {name: 'idraw_demo.svg', data})", base64.b64encode(f.read()).decode())
    expect(msg).to_have_count(0)


def check_outside_sheet_warning(page):
    """A4 drawing at 1:1 on A6: amber paths, a notice in the Plot step, Start plot asks first."""
    tab(page, 1)
    select_cmd(page, "#fmt", "Custom")
    wait_paper(page, "Custom", 297, 210)
    page.fill("#pw", "148")
    page.fill("#ph", "105")
    page.click("#paperApply")
    wait_paper(page, "Custom", 148, 105)
    assert page.evaluate("() => S.outside") > 0 and page.evaluate("() => S.beyond") == 0
    expect(page.locator("#strokes path.out").first).to_be_visible()
    tab(page, 3)
    expect(page.locator("#panel .msg", has_text="leave the sheet")).to_have_count(1)
    page.click("button[data-cmd=plot]")
    expect(page.locator("#outDlg")).to_be_visible()
    expect(page.locator("#outText")).to_contain_text("leave the sheet")
    page.click("#outCancel")
    expect(page.locator("#outDlg")).to_be_hidden()
    expect(page.locator("#status")).to_have_text("ready")           # nothing started
    page.click("button[data-cmd=plot]")
    page.click("#outGo")
    expect(page.locator("#status")).to_have_text("plotting", timeout=10000)
    page.keyboard.press("Escape")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    wait_idle(page)
    tab(page, 1)
    select_cmd(page, "#fmt", "A4")
    wait_paper(page, "A4", 297, 210)
    page.wait_for_function("() => S.outside === 0")
    expect(page.locator("#strokes path.out")).to_have_count(0)
    tab(page, 3)
    expect(page.locator("#panel .msg", has_text="leave the sheet")).to_have_count(0)


def check_travel_trace_during_plot(page):
    """A plot leaves a dotted trace for pen-up travel only; it starts empty and clears at the next plot."""
    tab(page, 2)
    page.keyboard.press("2")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#pos")).to_have_text("X 10.0  Y 0.0", timeout=10000)
    expect(page.locator("#trace line.up[x2='10']")).to_have_count(1)   # the jog's segment (reset may leave others)
    tab(page, 3)
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").uncheck()
    click_cmd(page, "button[data-cmd=plot]")
    expect(page.locator("#log")).to_contain_text("Plot finished.", timeout=120000)
    wait_idle(page)
    # cleared at plot start: the jog segment is gone; the return to the origin after the plot may remain
    expect(page.locator("#trace line.up[x2='10']")).to_have_count(0)
    assert page.locator("#trace line.travel").count() > 0
    assert page.locator("#trace line.down").count() == 0            # pen-down parts are the strokes
    n_travel = page.locator("#trace line.travel").count()
    dash = page.locator("#trace line.travel").first.get_attribute("stroke-dasharray")
    assert dash and float(dash.split()[0]) < float(dash.split()[1])  # dotted, not dashed
    click_cmd(page, "button[data-cmd=plot]")
    page.wait_for_function("(n) => document.querySelectorAll('#trace line.travel').length < n", arg=n_travel)
    page.keyboard.press("Escape")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    wait_idle(page)


def check_stop_button(page):
    """The red Stop in the app bar ends a plot like Esc."""
    tab(page, 3)
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").uncheck()
    click_cmd(page, "button[data-cmd=plot]")
    expect(page.locator("#status")).to_have_text("plotting", timeout=10000)
    page.click("#stop")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    wait_idle(page)
    expect(page.locator("#status")).to_have_text("ready")
    expect(page.locator("#penlbl")).to_have_text("pen up")


def check_stop_with_escape(page):
    tab(page, 3)
    page.click("button[data-cmd=plot]")
    expect(page.locator("#status")).to_have_text("plotting", timeout=10000)
    page.keyboard.press("Escape")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    expect(page.locator("#status")).to_have_text("ready", timeout=15000)
    expect(page.locator("#penlbl")).to_have_text("pen up")


def check_model_dropdown(page):
    """Untested models carry the label, show the hint and switch the command dialect, the pen heights and their profiles."""
    tab(page, 0)
    before = page.locator("#model").input_value()
    expect(page.locator("#model option[value='iDraw A1']")).to_have_text("iDraw A1")
    expect(page.locator("#model option[value='AxiDraw V3/A4']")).to_have_text(idraw_core.model_label("AxiDraw V3/A4"))
    select_cmd(page, "#model", "AxiDraw V3/A4")
    expect(page.locator("#panel")).to_contain_text("This model has not been run on a real plotter yet")
    page.click("#connBtn")                    # reconnect: the dialect is set up on connect
    expect(page.locator("#connBtn")).to_have_text("Connect")
    page.click("#connBtn")
    expect(page.locator("#log")).to_contain_text("> EM,1,1", timeout=10000)
    click_cmd(page, "button[data-cmd=home]")  # no $H on an AxiDraw
    wait_idle(page)
    tab(page, 2)
    page.keyboard.press("2")
    page.keyboard.press("ArrowRight")         # 10 mm in x: a = b = 800 steps
    expect(page.locator("#log")).to_contain_text(",800,800", timeout=10000)
    wait_idle(page)
    expect(page.locator("label[for=pen_up]")).to_have_text("Up (%)")       # the heights in percent, higher is up
    click_cmd(page, "button[data-nz='pen_up,1']")
    expect(page.locator("#pen_up")).to_have_value("61")
    wait_idle(page)
    page.keyboard.press("Shift+ArrowUp")
    expect(page.locator("#pen_up")).to_have_value("62")
    page.evaluate("() => cmd('set_profile', {pen_up: 100})")
    click_cmd(page, "button[data-nz='pen_up,1']")
    wait_idle(page)
    expect(page.locator("#pen_up")).to_have_value("100")                       # the highest there is, and no error for it
    expect(page.locator("#errPop")).to_be_hidden()
    after = page.locator("#log").text_content().split("> EM,1,1", 1)[1]
    assert "$H" not in after and "G1 " not in after, after
    tab(page, 0)
    select_cmd(page, "#model", "iDraw A1")
    page.wait_for_function("() => S.kind === 'drawcore' && S.state.profile.pen_up < 1")
    hint = expect(page.locator("#panel"))                     # gone once the model is in TESTED
    (hint.not_to_contain_text if "iDraw A1" in idraw_core.TESTED else hint.to_contain_text)("has not been run on a real plotter")
    select_cmd(page, "#model", before)


@contextlib.contextmanager
def plugged_in(*ports):
    """These serial ports, (name, hardware id), whatever the computer has."""
    idraw_core._import_serial()
    from serial.tools import list_ports
    real, list_ports.comports = list_ports.comports, lambda *a, **k: [types.SimpleNamespace(device=d, hwid=h) for d, h in ports]
    try:
        yield
    finally:
        list_ports.comports = real


def check_ports(page):
    """Step 1 starts with a known board, or the port used last, never with any other device. A plotter plugged in while the
    page is open appears by itself, and what was chosen by hand stays."""
    board, second = ("/dev/cu.usbserial-10", "USB VID:PID=1A86:7523"), ("/dev/cu.usbmodem1", "USB VID:PID=04D8:FD92")
    usb, others = ("/dev/cu.usbmodem9", "USB VID:PID=2341:0043"), [("/dev/cu.debug-console", "n/a"), ("/dev/cu.Bluetooth-Incoming-Port", "n/a")]
    session, port, hint = idraw_server.Handler.session, page.locator("#port"), page.get_by_text("No plotter found")
    names = lambda *ports: ["Simulation"] + [p[0] for p in ports]

    def shows(chosen, *ports):
        page.wait_for_function("([list, chosen]) => String([...$('port').options].map(o => o.value)) === String(list) && $('port').value === chosen",
                               arg=[names(*ports), chosen], timeout=6000)
        assert hint.count() == (chosen == "Simulation" and board not in ports), (chosen, ports)
    page.evaluate("() => cmd('disconnect')")
    last, session.sim = session.settings.pop("last_port"), False        # started without --sim
    try:
        with plugged_in(*others):
            page.reload()
            shows("Simulation", *others)
        with plugged_in(others[0], usb, board, others[1]):              # plugged in: a known board is chosen, no other device
            shows(board[0], board, usb, *others)
        port.select_option(usb[0])
        with plugged_in(*others, usb, board, second):
            port.focus()
            shows(usb[0], board, second, usb, *others)                  # chosen by hand
            assert page.evaluate("() => document.activeElement.id") == "port"
            session.settings["last_port"] = second[0]
            page.reload()
            shows(second[0], board, second, usb, *others)               # used last
        with plugged_in(board):
            shows(board[0], board)
        session.sim = True
        with plugged_in(board):
            page.reload()
            shows("Simulation", board)
    finally:
        session.sim, session.settings["last_port"] = True, last


def check_own_plotter(page):
    """+ beside the models adds a plotter with its name, travel and board, and changes it later; the bin deletes it after a
    question. The built-in models have no bin, and their names are taken."""
    tab(page, 0)
    before, window, models = page.evaluate("() => S.state.model"), page.locator("#ownDlg"), lambda: page.evaluate("() => S.own")
    name = 'Wall <b id=injected>6"</b> & more'
    expect(page.locator("#ownDel")).to_be_disabled()
    assert page.locator("#model optgroup").count() == 0
    page.click("#ownAdd")
    assert page.evaluate("() => document.activeElement.id") == "ownName"
    assert [page.input_value(f) for f in ("#ownName", "#ownW", "#ownH", "#ownKind")] == ["", *page.evaluate("m => S.model_sizes[m].slice(0, 2).map(toU)", before), "drawcore"]
    save = window.get_by_text("Save", exact=True)
    for field, wrong in (("#ownName", ""), ("#ownName", "  "), ("#ownName", " iDraw A1 "), ("#ownW", "0"), ("#ownW", "0,0"), ("#ownH", "wide"), ("#ownH", "-5")):
        page.fill("#ownName", name)
        page.fill("#ownW", "900,5")
        page.fill("#ownH", "600")
        page.fill(field, wrong)
        save.click()
        assert window.is_visible() and page.evaluate("f => !document.querySelector(f).checkValidity()", field) and not models(), (field, wrong)
    page.fill("#ownH", "600")
    page.select_option("#ownKind", "grbl")
    page.press("#ownW", "Enter")
    expect(window).to_be_hidden()
    page.wait_for_function("n => S.state.model === n && S.kind === 'grbl'", arg=name)
    assert page.evaluate("() => S.model_sizes[S.state.model]") == [900.5, 600, "grbl"]
    assert page.evaluate("() => [...document.querySelectorAll('#model optgroup')].map(g => [g.label, g.children.length])") == [["Your own", 1], ["Models", len(idraw_core.MODELS)]]
    assert page.evaluate("() => $('model').selectedOptions[0].textContent") == name
    click_cmd(page, "button[data-cmd=home]")
    wait_idle(page)
    page.wait_for_function("() => S.state.bounds_known")
    page.click("button[data-fit=machine]")
    expect(page.locator("#under")).to_contain_text(name + " · 900.5 mm × 600.0 mm")
    tab(page, 3)
    expect(page.locator("#est")).to_have_attribute("title", re.compile("not yet measured on " + re.escape(name) + ";"))
    assert page.locator("#injected").count() == 0
    tab(page, 0)
    select_cmd(page, "#unit", "in")
    page.click("#ownAdd")                                       # one of the user's own: changed under the same name
    assert [page.input_value(f) for f in ("#ownName", "#ownW", "#ownH", "#ownKind")] == [name, "35.45", "23.62", "grbl"]
    expect(page.locator("label[for=ownW]")).to_have_text("Width (in)")
    page.fill("#ownW", "10")
    save.click()
    page.wait_for_function("() => S.model_sizes[S.state.model][0] === 254")
    select_cmd(page, "#unit", "mm")
    assert models() == [name]
    page.reload()
    page.wait_for_function("n => S && S.state.model === n", arg=name)
    page.click("#ownAdd")
    page.click("#ownCancel")
    expect(window).to_be_hidden()
    bin_, title = page.locator("#ownDel"), "Locked while plotting"
    page.evaluate("() => { S.state.status = 'plotting'; renderPanel(); }")
    expect(bin_).to_be_disabled()
    expect(bin_).to_have_attribute("title", title)
    page.evaluate("() => { S.state.status = 'ready'; renderPanel(); }")
    expect(bin_).to_be_enabled()
    page.click("#ownDel")
    expect(page.locator("#delDlg")).to_contain_text(name + " is removed from the list for good. The model GRBL plotter A4 is used afterwards.")
    page.click("#delCancel")
    assert models() == [name]
    page.click("#ownDel")
    click_cmd(page, "#delGo")
    page.wait_for_function("() => !S.own.length && S.state.model === 'GRBL plotter A4'")
    expect(page.locator("#ownDel")).to_be_disabled()
    select_cmd(page, "#model", before)


def check_board_of_another_kind(page):
    """The board at the port answers as an AxiDraw while an iDraw is chosen: a window says so and offers the models it can be.
    Cancel leaves everything as it was, Connect takes the model and connects."""
    class Port(idraw_core.SimTransport):
        name = "/dev/cu.usbserial-1"
        list_ports = staticmethod(lambda: [(Port.name, True)])

        def __init__(self, _port):
            super().__init__()
            self.version = "EBBv13_and_above EB Firmware Version 2.7.0"
    window, before, real = page.locator("#kindDlg"), page.evaluate("() => S.state.model"), idraw_core.SerialTransport
    page.click("#connBtn")
    expect(page.locator("#connBtn")).to_have_text("Connect")
    idraw_core.SerialTransport = Port
    try:
        page.reload()
        page.select_option("#port", Port.name)
        for button in ("#kindCancel", "#kindGo"):
            page.click("#connBtn")
            expect(window).to_be_visible()
            expect(page.locator("#kindText")).to_contain_text("%s belongs to an AxiDraw, the chosen model is %s." % (Port.name, before))
            expect(page.locator("#errPop")).to_be_hidden()
            models = page.evaluate("() => [...$('kindModel').options].map(o => o.value)")
            assert models == [m for m in idraw_core.MODELS if m.startswith("AxiDraw")], models
            page.select_option("#kindModel", "AxiDraw V3/A3")
            page.click(button)
            expect(window).to_be_hidden()
            expect(page.locator("#status")).to_have_text("disconnected" if button == "#kindCancel" else "ready")
            assert page.evaluate("() => S.state.model") == (before if button == "#kindCancel" else "AxiDraw V3/A3")
        expect(page.locator("#log")).to_contain_text("> EM,1,1")
        page.evaluate("m => cmd('set_model', {name: m})", before)      # not while this board is connected
        expect(page.locator("#errPop")).to_contain_text("belongs to an AxiDraw. Disconnect first")
        expect(page.locator("#model")).to_have_value("AxiDraw V3/A3")
        page.click("#ownAdd")                                       # nor does one of the user's own get another board
        assert page.evaluate("() => [...$('ownKind').options].map(o => o.value)") == ["ebb"]
        page.click("#ownCancel")
        page.click("#connBtn")
        expect(page.locator("#status")).to_have_text("disconnected")
        page.evaluate("() => cmd('save_plotter', {name: 'Mine', w: 500, h: 400, kind: 'drawcore'})")       # its board was a guess
        page.wait_for_function("() => S.state.model === 'Mine'")
        page.click("#connBtn")
        expect(page.locator("#kindModel")).to_have_value("Mine")
        page.click("#kindGo")
        expect(page.locator("#status")).to_have_text("ready")
        assert page.evaluate("() => [S.state.model, ...S.model_sizes.Mine]") == ["Mine", 500, 400, "ebb"]
    finally:
        idraw_core.SerialTransport = real
        page.evaluate("async m => { await cmd('disconnect'); await cmd('delete_plotter', {name: 'Mine'}); await cmd('set_model', {name: m}); }", before)


def check_resume_from_path(page):
    """After a stop the Run group offers a slider and Resume; the plot continues from the picked path."""
    tab(page, 3)
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").uncheck()
    click_cmd(page, "button[data-cmd=plot]")
    expect(page.locator("#status")).to_have_text("plotting", timeout=10000)
    page.click("#stop")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    wait_idle(page)
    expect(page.locator("#resumeAt")).to_be_visible()
    n = page.evaluate("() => S.strokes.length")
    page.locator("#resumeAt").fill("1")                       # replot from the second path
    expect(page.locator("#pickN")).to_have_value("2")
    expect(page.locator("#strokes path.done")).to_have_count(1)
    click_cmd(page, "#resumeBtn")
    expect(page.locator("#log")).to_contain_text("Resuming from path 2 of %d." % n, timeout=10000)
    expect(page.locator("#log")).to_contain_text("Plot finished.", timeout=120000)
    expect(page.locator("#status")).to_have_text("ready", timeout=15000)
    expect(page.locator("#strokes path.done")).to_have_count(n)


def check_rest_after_a_new_start(page):
    """Plotter Studio ends in the middle of a plot and is started again: step 1 says what to do, Home brings the origin back,
    Resume goes on."""
    page.evaluate("async () => { await cmd('jog', {dx: 30, dy: 20}); }")
    wait_idle(page)
    page.evaluate("async () => { await cmd('set_origin'); await cmd('set_layer', {index: 1, pause: false}); await cmd('set_placement', {mode: 'fit'}); await cmd('plot'); }")
    page.wait_for_function("() => S.progress && S.progress.i >= 2")
    page.evaluate("() => cmd('stop')")
    wait_idle(page)
    done, strokes = page.evaluate("() => [S.progress.i, S.strokes.length]")
    tab(page, 0)
    about = page.locator("#panel p", has_text="Home moves the carriage to the reference corner")
    expect(about).to_contain_text("corner and brings back the origin of the unfinished plot. For a new sheet, set the origin in step 2 afterwards.")
    click_cmd(page, "button[data-cmd=home]")                                             # so it does after a plain Stop, too
    wait_idle(page)
    expect(page.locator("#pos")).to_have_text("X -30.0  Y -20.0")
    tab(page, 3)
    page.locator("#resumeAt").fill("0")                                                  # a line the pen has skipped
    click_cmd(page, "#onlyBtn")
    wait_idle(page)
    expect(page.locator("#resumeBtn")).to_have_text("Resume from %d" % (done + 1))      # the plot still stands where it was
    expect(page.locator("#strokes path.done")).to_have_count(done)
    old = idraw_server.Handler.session
    ended = threading.Event()
    old.plotter.disconnect()
    old.plotter.emit("end", ended)
    assert ended.wait(5)
    idraw_server.Handler.session = idraw_server.Session(None, sim=True)
    page.reload()
    expect(page.locator("#status")).to_have_text("disconnected")
    assert page.evaluate("() => [S.svg_name, S.placement, S.strokes.length, done]") == ["idraw_demo.svg", "fit", strokes, done]
    tab(page, 0)
    hint = page.locator("#panel .msg")
    first = "idraw_demo.svg is plotted up to path %d of %d" % (done, strokes)
    expect(hint).to_have_text(first + " in the simulator. After Home, Resume in step 4 goes on.")
    session = idraw_server.Handler.session
    session.origin["sim"] = False                                                        # as if it was drawn on paper
    session.plotter.emit("state")
    expect(hint).to_have_text(first + ". The pen may still be on the paper: lift it or take it out before Home. Then Resume in step 4 goes on.")
    page.evaluate("() => cmd('set_model', {name: 'AxiDraw V3/A4'})")                     # has no end switches
    expect(hint).to_have_text(first + ". Home takes the place where the carriage stands: push it to the home corner first. "
                              "Then set the origin again in step 2, and Resume in step 4 goes on.")
    expect(about).to_contain_text("corner. The origin of the unfinished plot is not known from there: set it again in step 2 afterwards.")
    page.evaluate("() => cmd('set_model', {name: 'iDraw A4'})")
    session.origin["sim"] = True
    page.click("#connBtn")
    expect(page.locator("#status")).to_have_text("ready")
    expect(hint).to_be_visible()
    tab(page, 3)
    expect(page.locator("#panel .msg")).to_have_text("Origin not set. Go to step 1 before Resume.")
    click_cmd(page, "#resumeBtn")                                                        # the rest would lie anywhere
    expect(page.locator("#errText")).to_contain_text("the origin of this plot is not set. Home in step 1 first")
    page.click("#errClose")
    page.click("#panel .msg button")
    click_cmd(page, "button[data-cmd=home]")
    wait_idle(page)
    expect(hint).to_be_hidden()
    expect(page.locator("#pos")).to_have_text("X -30.0  Y -20.0")
    expect(page.locator("#steps li").nth(1)).to_have_class(re.compile("done"))       # the paper is where it was
    tab(page, 1)
    page.locator("input[value=corner]").check()
    page.get_by_text("Origin = home", exact=True).click()                            # unless somebody says it lies elsewhere now
    expect(page.locator("#pos")).to_have_text("X 0.0  Y 0.0")
    page.locator("input[value=jog]").check()
    wait_idle(page)
    tab(page, 3)
    expect(page.locator("#panel .msg")).to_have_count(0)
    expect(page.locator("#resumeBtn")).to_have_text("Resume from %d" % (done + 1))
    page.click("#resumeBtn")
    expect(page).to_have_title(re.compile("^Done"), timeout=30000)
    assert page.evaluate("() => [done, S.state.cut]") == [strokes, None]
    tab(page, 0)
    expect(about).to_contain_text("corner and sets the origin there.")


def check_cable_pulled(page):
    """In the middle of a plot: step 4 sends to step 1, which says what to do before the rest."""
    tab(page, 3)
    page.evaluate("async () => { await cmd('home'); await cmd('set_layer', {index: 1, pause: false}); }")
    wait_idle(page)
    click_cmd(page, "button[data-cmd=plot]")
    page.wait_for_function("() => S.progress && S.progress.i >= 2")

    def gone(line, *_args, **_kw):
        raise idraw_server.core.LinkLost("Serial port failed after %s: device disconnected" % line)
    idraw_server.Handler.session.plotter.transport.send = gone
    expect(page.locator("#errText")).to_contain_text("Serial port failed")
    page.click("#errClose")
    expect(page.locator("#panel .msg")).to_have_text("Origin not set. Go to step 1 before Resume.")
    page.click("#panel .msg button")
    expect(page.locator("#panel .msg")).to_contain_text("is plotted up to path %d of" % page.evaluate("() => done"))
    page.click("#connBtn")
    expect(page.locator("#status")).to_have_text("ready")
    expect(page.locator("#panel .msg")).to_be_visible()
    page.evaluate("async () => { await cmd('home'); await cmd('set_layer', {index: 1, pause: true}); }")
    wait_idle(page)
    expect(page.locator("#panel .msg")).to_have_count(0)


def check_path_picker(page):
    """Plot step without a stop first: a click on a path on the board picks it, Plot this path draws just that path."""
    tab(page, 3)
    expect(page.locator("#pickN")).to_have_value("1")
    n = page.evaluate("() => S.strokes.length")
    x, y = page.evaluate("""() => { const el = document.querySelectorAll('#strokes path')[5];
        const p = el.getPointAtLength(el.getTotalLength() / 2).matrixTransform(el.getScreenCTM()); return [p.x, p.y]; }""")
    page.mouse.move(x, y)
    expect(page.locator("#preview")).to_have_class(re.compile(r"\bpick\b"))   # crosshair over a path
    page.mouse.click(x, y)
    expect(page.locator("#pickN")).to_have_value("6")
    expect(page.locator("#resumeBtn")).to_have_text("Resume from 6")
    expect(page.locator("#resumeAt")).to_have_value("5")
    expect(page.locator("#strokes path.sel")).to_have_count(1)
    assert page.evaluate("() => [...document.querySelectorAll('#strokes path')].findIndex(p => p.classList.contains('sel'))") == 5
    expect(page.locator("#strokes path.done")).to_have_count(5)
    box = page.locator("#preview").bounding_box()
    page.mouse.click(box["x"] + 5, box["y"] + 5)              # empty mat, far from any path: the pick stays
    expect(page.locator("#preview")).not_to_have_class(re.compile(r"\bpick\b"))
    expect(page.locator("#pickN")).to_have_value("6")
    click_cmd(page, "#onlyBtn")
    expect(page.locator("#log")).to_contain_text("Plotting only path 6 of %d." % n, timeout=10000)
    expect(page.locator("#log")).to_contain_text("Plot finished.", timeout=60000)
    expect(page.locator("#status")).to_have_text("ready", timeout=15000)
    assert page.evaluate("() => done") == 6                   # stopped after path 6, not at the end
    expect(page.locator("#strokes path.sel")).to_have_count(0)
    expect(page.locator("#pickN")).to_have_value("7")
    assert page.evaluate("() => Math.hypot(S.state.x, S.state.y)") > 1   # stays at the end of the path
    click_cmd(page, "#panel button[aria-label='Go to origin']")  # the house after Start plot goes to the origin
    wait_idle(page)
    assert page.evaluate("() => Math.hypot(S.state.x, S.state.y)") < 1e-6


def check_path_stepping(page):
    """The arrows next to the path number step one path per click and run on while held; the number field picks a path."""
    tab(page, 3)
    n = page.evaluate("() => S.strokes.length")
    page.fill("#pickN", "1")                                  # an earlier plot may have moved the pick on
    page.press("#pickN", "Enter")
    expect(page.locator("#resumeBtn")).to_have_text("Resume from 1")
    page.click("button[data-step='1']")
    expect(page.locator("#pickN")).to_have_value("2")
    expect(page.locator("#resumeBtn")).to_have_text("Resume from 2")
    expect(page.locator("#strokes path.sel")).to_have_count(1)
    page.click("button[data-step='-1']")
    expect(page.locator("#pickN")).to_have_value("1")
    page.click("button[data-step='-1']")                     # stops at the first path
    expect(page.locator("#pickN")).to_have_value("1")
    page.hover("button[data-step='1']")
    page.mouse.down()
    page.wait_for_timeout(1000)                               # 400 ms delay, then one path per 50 ms
    page.mouse.up()
    held = int(page.locator("#pickN").input_value())
    assert 5 < held < 25, held
    page.wait_for_timeout(300)
    expect(page.locator("#pickN")).to_have_value(str(held))  # released: no more steps
    page.fill("#pickN", "100")
    page.press("#pickN", "Enter")
    expect(page.locator("#resumeAt")).to_have_value("99")
    expect(page.locator("#strokes path.done")).to_have_count(99)
    page.fill("#pickN", "99999")                              # beyond the last path: the last one
    page.press("#pickN", "Enter")
    expect(page.locator("#pickN")).to_have_value(str(n))
    expect(page.locator("#resumeAt")).to_have_value(str(n - 1))


def check_large_drawing(page):
    """Stress test: the engraving with 31'550 paths loads, is drawn on the board and a click picks a path, in a few seconds.
    No plot: at 40x the simulator sends progress faster than the page draws it."""
    tab(page, 2)
    t0 = time.time()
    page.select_option("#testFile", "A4-portrait-mother.svg")
    expect(page.locator("#busyDlg")).to_be_visible()          # busy dialog while the server loads
    expect(page.locator("#busyTitle")).to_have_text("Loading A4-portrait-mother.svg")
    page.wait_for_function("() => S.svg_name === 'A4-portrait-mother.svg'", timeout=20000)
    assert page.evaluate("() => S.layers[0].n") == 31550
    expect(page.locator("#strokes path:not(.tb)")).to_have_count(31550, timeout=20000)
    expect(page.locator("#busyDlg")).to_be_hidden()           # closed once the board is drawn
    loaded = time.time() - t0
    assert loaded < 10, "loading took %.1f s" % loaded
    tab(page, 3)
    x, y = page.evaluate("""() => { const el = document.querySelectorAll('#strokes path')[15000];
        const p = el.getPointAtLength(el.getTotalLength() / 2).matrixTransform(el.getScreenCTM()); return [p.x, p.y]; }""")
    page.mouse.click(x, y)                                    # dense lines: the nearest path may be a neighbour
    expect(page.locator("#strokes path.sel")).to_have_count(1)
    i = page.evaluate("() => [...document.querySelectorAll('#strokes path')].findIndex(p => p.classList.contains('sel'))")
    expect(page.locator("#pickN")).to_have_value(str(i + 1))
    tab(page, 2)
    select_cmd(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'", timeout=20000)


def check_plot_estimate(page):
    """Plot step: the time estimate next to Trace drawing frame matches idraw_core.estimate; a measured
    time factor for the model scales it."""
    tab(page, 3)
    strokes, profile, pen_s = page.evaluate("() => [S.strokes.map(s => s.pts), S.state.profile, S.pen_s]")
    want = idraw_core.estimate([(pts, None, None, 0) for pts in strokes], profile, pen_s)["total"]
    assert abs(page.evaluate("() => estimate().total") - want) < 1e-6, (page.evaluate("() => estimate()"), want)
    def dur(sec):                                             # as dur() in the page
        m = math.floor(sec / 60 + 0.5)
        return "%d s" % math.floor(sec + 0.5) if sec < 59.5 else "%d min" % m if m < 60 else "%d h %d min" % (m // 60, m % 60)
    expect(page.locator("#est")).to_have_text("≈ " + dur(want))
    expect(page.locator("#est")).to_have_attribute("title", re.compile("not yet measured on iDraw A4"))
    t = page.evaluate("() => estimate()")                     # parts under a minute show in seconds (the demo's travel and pen)
    assert dur(t["travel"]).endswith(" s") and dur(t["pen"]).endswith(" s"), t
    expect(page.locator("#est")).to_have_attribute("title", re.compile(r"^draw %s · travel %s · pen %s;" % (dur(t["draw"]), dur(t["travel"]), dur(t["pen"]))))
    session = idraw_server.Handler.session
    session.calibrate({"seconds": 2 * max(want, 60), "estimate": max(want, 60), "sim": False})
    expect(page.locator("#est")).to_have_text("≈ " + dur(2 * want))
    expect(page.locator("#est")).to_have_attribute("title", re.compile(r"× 2\.00 from the last plot on iDraw A4"))
    del session.settings["time_factor"]                       # later checks see an unmeasured model
    session.broadcast("snapshot", session.snapshot())
    expect(page.locator("#est")).to_have_text("≈ " + dur(want))


def check_focus_ring(page):
    """No focus ring on a clicked button when a key follows; Tab still shows it."""
    ring = "() => document.activeElement.matches('button:focus-visible')"
    tab(page, 2)
    click_cmd(page, "button[data-cmd=cycle]")
    wait_idle(page)
    page.keyboard.press("ArrowRight")
    wait_idle(page)
    assert not page.evaluate(ring)
    page.locator("#openBtn").focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    assert page.evaluate(ring) and page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle") == "solid"
    page.evaluate("() => document.activeElement.blur()")


def check_steps_by_keyboard(page):
    """Tab reaches the steps in the order they stand, Enter opens one, and the focus stays there."""
    page.locator("#steps button").first.focus()
    page.evaluate("() => cmd('set_unit', {unit: 'cm'})")        # a new snapshot draws the page again
    for _ in range(3):
        page.keyboard.press("Tab")
    assert page.evaluate("() => document.activeElement.textContent") == "4Plot"
    page.keyboard.press("Enter")
    assert page.evaluate("() => step") == 3 and page.evaluate("() => document.activeElement.textContent") == "4Plot"
    assert page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle") == "solid"
    assert page.evaluate("() => [...document.querySelectorAll('#steps button')].map(b => b.getAttribute('aria-current'))") == ["false"] * 3 + ["step"]
    page.keyboard.press("Tab")                                  # on into the step
    assert page.evaluate("() => !!document.activeElement.closest('#panel')")
    page.locator("#steps li").nth(0).click()                    # with the mouse no focus stays behind
    assert page.evaluate("() => document.activeElement === document.body")


def check_mouse_wheel(page):
    """The wheel zooms by one step per notch, small or large, and what lies under the pointer stays there."""
    box, label = page.locator("#preview").bounding_box(), page.locator("#zoomlbl")
    at = [round(box["x"] + box["width"] * .7), round(box["y"] + box["height"] * .3)]      # events count in whole pixels
    under = lambda: page.evaluate("""([x, y]) => { const s = $('preview'), p = s.createSVGPoint(); p.x = x; p.y = y;
        const q = p.matrixTransform(s.getScreenCTM().inverse()); return [q.x, q.y]; }""", at)
    near = lambda a, b: all(abs(p - q) < 0.05 for p, q in zip(a, b))        # mm
    page.mouse.move(*at)
    spot = under()
    for notch, zoom in ((-4, "1.5×"), (-100, "2×"), (-120, "3×")):
        page.wait_for_timeout(250)                              # turned slowly
        page.mouse.wheel(0, notch)
        expect(label).to_have_text(zoom)
        assert near(under(), spot), (zoom, spot, under())
    assert page.locator("#zoom").input_value() == "5"
    page.wait_for_timeout(250)
    for _ in range(10):                                         # as a trackpad does: 10 times 30 px are a few steps, not ten
        page.mouse.wheel(0, -30)
    expect(label).to_have_text("8×")
    for notch in range(12):                                     # and back again, further than it goes
        page.mouse.wheel(0, 120)
    expect(label).to_have_text("0.5×")
    page.wait_for_timeout(250)
    page.mouse.wheel(0, -100)
    page.wait_for_timeout(250)
    page.mouse.wheel(0, -100)
    expect(label).to_have_text("1×")
    assert near(under(), spot)                                  # the whole sheet, without a pan
    page.mouse.move(box["x"] + box["width"] + 200, box["y"] + 200)
    page.mouse.wheel(0, 100)                                    # over the panel it scrolls
    page.wait_for_timeout(100)
    expect(label).to_have_text("1×")


def check_drop_a_file(page):
    """An SVG file dropped on the page opens; the browser never gets it, else the page would be gone. Nothing opens behind a dialog."""
    drag = lambda kind, name="dropped.svg", target="#preview": page.evaluate("""([kind, name, target]) => {
        const t = new DataTransfer();
        for (const n of name.split('|')) t.items.add(new File(['<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="50mm" viewBox="0 0 50 50"><path stroke="#000" d="M0 0L9 9"/></svg>'], n));
        return !document.querySelector(target).dispatchEvent(new DragEvent(kind, {dataTransfer: t, bubbles: true, cancelable: true})); }""", [kind, name, target])
    board = page.locator(".board")
    for target in ("#preview", "#cli"):
        assert drag("dragover", target=target)
        expect(board).to_have_class(re.compile("drop"))
        assert drag("dragleave", target=target)
        expect(board).not_to_have_class(re.compile("drop"))
    page.click("#resetBtn")
    sent = []
    page.on("request", lambda q: sent.append(q.post_data or ""))
    assert drag("dragover") and drag("drop", "behind.svg")
    expect(board).not_to_have_class(re.compile("drop"))
    page.click("#resetCancel")
    assert drag("dragover") and drag("drop", "notes.txt|dropped.SVG")
    page.wait_for_function("() => S.svg_name === 'dropped.SVG' && S.page[0] === 50")
    expect(board).not_to_have_class(re.compile("drop"))
    assert "dropped.SVG" in "".join(sent) and "behind.svg" not in "".join(sent)      # they are read in this order
    assert drag("drop", "notes.txt")
    expect(page.locator("#errText")).to_have_text("Not an SVG file: notes.txt")
    page.click("#errClose")
    with open(os.path.join(HERE, "idraw_demo.svg"), "rb") as f:     # the other checks expect the demo
        page.evaluate("data => cmd('open_svg', {name: 'idraw_demo.svg', data})", base64.b64encode(f.read()).decode())


def check_machine_view(page):
    """Machine shows the travel range; without a known range (motors released) it is greyed out,
    Sheet is marked and a click says what to do."""
    machine, sheet = page.locator("button[data-fit=machine]"), page.locator("button[data-fit=sheet]")
    width = lambda: float(page.locator("#preview").get_attribute("viewBox").split()[2])
    paper = page.evaluate("() => ({w: S.paper[0], h: S.paper[1], name: S.paper_name, orient: S.orient})")
    page.evaluate("() => cmd('set_paper', {w: 210, h: 148, name: 'A5', orient: 'landscape'})")   # clearly smaller than the travel
    page.wait_for_function("() => S.paper_name === 'A5'")
    sheet.click()
    small = width()
    machine.click()
    expect(machine).to_have_class(re.compile(r"\bon\b"))
    assert width() > small * 1.2, (small, width())
    page.evaluate("() => cmd('release_motors')")                # by hand: nobody knows where the carriage is
    expect(machine).to_have_attribute("aria-disabled", "true")
    machine.click(force=True)                                   # Playwright waits for aria-disabled, a person does not
    expect(page.locator("#rangePop")).to_be_visible()
    expect(page.locator("#rangePop")).to_contain_text("Click Home in step 1 first.")
    assert page.evaluate("() => !S.state.bounds_known && $('rangePop').getBoundingClientRect().right <= innerWidth")
    expect(sheet).to_have_class(re.compile(r"\bon\b"))
    page.evaluate("() => cmd('home')")
    expect(machine).to_have_attribute("aria-disabled", "false", timeout=15000)
    expect(page.locator("#rangePop")).to_be_hidden()            # answered
    wait_idle(page)
    sheet.click()
    page.evaluate("p => cmd('set_paper', p)", paper)
    page.wait_for_function("n => S.paper_name === n", arg=paper["name"])


def check_reload_in_every_step(page):
    """The page may start in any step: panel, readout and board are drawn each time."""
    for i in range(4):
        tab(page, i)
        page.reload()
        expect(page.locator("#steps li").nth(i)).to_have_class(re.compile("active"))
        expect(page.locator("#pos")).to_have_text(re.compile(r"X -?\d"))
        expect(page.locator("#preview #grid")).to_have_count(1)


def check_view_survives_reload(page):
    """A reload keeps the step, zoom and pan, Sheet/Machine and the open placement details, also while plotting."""
    tab(page, 3)
    page.locator("#zoom").fill("6")                           # 4x
    page.click("button[data-fit=machine]")
    page.click("#adj summary")
    vb = page.locator("#preview").get_attribute("viewBox")
    page.reload()
    expect(page.locator("#steps li").nth(3)).to_have_class(re.compile("active"))
    expect(page.locator("#zoomlbl")).to_have_text("4×")
    expect(page.locator("button[data-fit=machine]")).to_have_class(re.compile(r"\bon\b"))
    expect(page.locator("#adj")).to_have_attribute("open", "")
    expect(page.locator("#preview")).to_have_attribute("viewBox", vb)
    page.click("#adj summary")                                # closed stays closed
    page.locator("#panel tr", has_text="!2 Detail red").locator("input[data-k=pause]").uncheck()
    click_cmd(page, "button[data-cmd=plot]")
    expect(page.locator("#status")).to_have_text("plotting", timeout=10000)
    page.reload()                                             # in the middle of a plot
    expect(page.locator("#steps li").nth(3)).to_have_class(re.compile("active"))
    expect(page.locator("#status")).to_have_text("plotting")
    expect(page.locator("#adj")).not_to_have_attribute("open", "")
    page.keyboard.press("Escape")
    expect(page.locator("#log")).to_contain_text("Plot stopped.", timeout=30000)
    wait_idle(page)


def check_hidden_lines(page):
    """Plot step: the checkbox reloads the drawing with lines behind fills removed."""
    tab(page, 2)
    select_cmd(page, "#testFile", "A4-landscape-hidden-lines.svg")
    page.wait_for_function("() => S.svg_name === 'A4-landscape-hidden-lines.svg'")
    n = page.evaluate("() => S.strokes.length")
    tab(page, 3)
    expect(page.locator("#hiding")).not_to_be_checked()
    page.check("#hiding")
    page.wait_for_function("(n) => S.hiding && S.strokes.length === n + 3", arg=n)
    page.reload()                                            # the setting is remembered
    expect(page.locator("#steps li")).to_have_count(4)
    tab(page, 3)
    expect(page.locator("#hiding")).to_be_checked()
    page.uncheck("#hiding")
    page.wait_for_function("(n) => !S.hiding && S.strokes.length === n", arg=n)
    tab(page, 2)
    select_cmd(page, "#testFile", "")



def check_title_block_follows_the_pen_fields(page):
    """A new pen width or feed shows in the title block at once, while the next field and an unsaved name stay as typed; pen heights send no drawing."""
    tb = "() => JSON.stringify(S.strokes.filter(s => s.layer === S.tb_index))"
    tab(page, 2)
    old = page.evaluate("() => S.state.profile")
    page.fill("#profName", "not saved yet")
    for field, value, following in (("feed_draw", "1234", "feed_travel"), ("feed_travel", "5678", "line_width"), ("line_width", "0.77", None)):
        was = page.evaluate(tb)
        page.fill("#" + field, value)
        page.press("#" + field, "Tab")
        page.wait_for_function("w => (%s)() !== w" % tb, arg=was, timeout=5000)
        if following:
            expect(page.locator("#" + following)).to_be_focused()
    assert page.input_value("#profName") == "not saved yet"
    seen = page.evaluate("() => snaps")
    page.evaluate("() => cmd('set_profile', {pen_up: 0.7})")
    page.evaluate("() => cmd('set_profile', {line_width: 0.77})")     # nothing new
    page.wait_for_function("() => S.state.profile.pen_up === 0.7")
    assert page.evaluate("() => snaps") == seen
    page.evaluate("p => cmd('set_profile', p)", old)
    page.wait_for_function("w => S.state.profile.line_width === w", arg=old["line_width"])
    wait_idle(page)


def check_hidden_lines_progress(page):
    """While hidden lines take long the busy dialog shows a bar and the percentage, which only grow; a quick drawing shows none."""
    core, real = idraw_server.core, idraw_server.core.hide_lines
    def slow(items, progress=None, *rest):
        for i in range(10):
            progress(i / 10)
            time.sleep(0.25)
        progress(1)
        return real(items, None, *rest)
    tab(page, 3)
    page.evaluate("""() => { window.seen = []; const bar = $('busyBar');
        new MutationObserver(() => { if (!bar.hidden) seen.push([+bar.getAttribute('aria-valuenow'), $('busyTitle').textContent, $('busyPct').textContent]); })
            .observe(bar, {attributes: true}); }""")
    core.hide_lines = slow
    try:
        page.check("#hiding")
        page.wait_for_function("() => S.hiding && !$('busyDlg').open", timeout=15000)
    finally:
        core.hide_lines = real
    seen = page.evaluate("() => seen")
    pct = [s[0] for s in seen]
    assert len(set(pct)) >= 5 and pct == sorted(pct) and pct[-1] <= 90, pct
    assert seen[-1][1] == "Removing hidden lines" and seen[-1][2] == " · %d %%" % pct[-1], seen[-1]
    expect(page.locator("#busyBar")).to_be_hidden()
    page.evaluate("() => { seen.length = 0; }")
    page.uncheck("#hiding")
    page.wait_for_function("() => !S.hiding")
    page.check("#hiding")
    page.wait_for_function("() => S.hiding")
    assert page.evaluate("() => seen") == []
    page.uncheck("#hiding")
    page.wait_for_function("() => !S.hiding")


def check_join_paths(page):
    """Plot step: Join paths tells the pen lifts it saves, joins gaps up to the pen width and follows it; typing in the
    Pen step is not disturbed by the new drawing; unticking brings the separate paths back."""
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100"><path d="M10 10H20"/><path d="M20.2 10H30"/><path d="M30.5 10H40"/><path d="M60 10H70"/></svg>"""
    page.evaluate("() => cmd('set_profile', {line_width: 0.3})")
    page.evaluate("s => cmd('open_svg', {name: 'gaps.svg', data: btoa(s)})", svg)
    page.wait_for_function("() => S.svg_name === 'gaps.svg'")
    mine = "() => S.strokes.filter(s => s.layer !== S.tb_index).length"
    tab(page, 3)
    gain, pop = page.locator("#joinGain"), page.locator("#joinPop")
    expect(gain).to_have_text("can save 1 lift")
    page.hover("#joinGain")
    expect(pop).to_contain_text("gaps up to 0.3 mm joinedseparate4joined3would save")
    page.mouse.move(5, 5)
    expect(pop).to_be_hidden()
    pen = page.evaluate("() => estimate().pen")
    page.check("#joining")
    page.wait_for_function("() => S.joining")
    expect(gain).to_have_text("−1 lift")
    assert page.evaluate(mine) == 3 and page.evaluate("() => estimate().pen") < pen
    page.reload()
    page.wait_for_function("() => S && S.joining")
    tab(page, 2)
    page.fill("#profName", "not saved yet")
    page.fill("#line_width", "0.6")
    page.press("#line_width", "Tab")
    page.wait_for_function("() => S.strokes.filter(s => s.layer !== S.tb_index).length === 2")
    assert page.input_value("#profName") == "not saved yet"     # the step was not drawn again
    page.evaluate("() => cmd('set_profile', {line_width: 0.3})")
    tab(page, 3)
    page.wait_for_function("() => S.join_gain[1] === 3")
    page.uncheck("#joining")
    page.wait_for_function("() => !S.joining")
    assert page.evaluate(mine) == 4
    page.evaluate("s => cmd('open_svg', {name: 'idraw_demo.svg', data: btoa(unescape(encodeURIComponent(s)))})", open(os.path.join(HERE, "idraw_demo.svg"), encoding="utf-8").read())
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")


def check_sort_paths(page):
    """Plot step: the checkbox orders the paths for less travel, the estimate drops, the setting
    survives a reload, unticking brings the document's order back; the number beside it tells the travel it
    saves, pointing at it or tapping shows the details with the time."""
    tab(page, 2)
    select_cmd(page, "#testFile", "A4-landscape-accuracy.svg")
    page.wait_for_function("() => S.svg_name === 'A4-landscape-accuracy.svg'")
    tab(page, 3)
    first = page.evaluate("() => JSON.stringify(S.strokes)")
    before = page.evaluate("() => estimate().travel")
    expect(page.locator("#sorting")).not_to_be_checked()
    expect(page.locator("#sortGain")).to_have_text("can save 21.0 m")   # an offer while it is off
    one_line = "() => Math.abs($('sortGain').getBoundingClientRect().top - $('sorting').getBoundingClientRect().top) < 12"
    assert page.evaluate(one_line), "the number wraps to a second line"
    pop = page.locator("#sortPop")
    page.hover("#sortGain")
    expect(pop).to_be_visible()
    page.mouse.move(5, 5)
    expect(pop).to_be_hidden()
    page.evaluate("() => $('sortGain').click()")             # as a tap: no mouse over it
    expect(pop).to_be_visible()
    expect(pop).to_contain_text("as in the file21.5 msorted0.5 mwould save≈ 3 min")
    b, size = pop.bounding_box(), page.viewport_size
    assert b["x"] >= 0 and b["x"] + b["width"] <= size["width"] and b["y"] + b["height"] <= size["height"], b
    expect(page.locator("#sorting")).not_to_be_checked()     # the number does not switch
    page.mouse.click(5, 5)                                   # a click beside it closes
    expect(pop).to_be_hidden()
    page.check("#sorting")
    page.wait_for_function("t => S.sorting && estimate().travel < t / 3", arg=before)
    expect(page.locator("#sortGain")).to_have_text("−21.0 m")
    over = page.evaluate("() => { const p = document.getElementById('panel'); return p.scrollHeight - p.clientHeight; }")
    assert over <= 1, "the number makes the step overflow by %d px" % over
    page.reload()
    expect(page.locator("#steps li")).to_have_count(4)
    tab(page, 3)
    expect(page.locator("#sorting")).to_be_checked()
    tab(page, 2)
    select_cmd(page, "#testFile", "A4-landscape-pen-height.svg")
    page.wait_for_function("() => S.svg_name === 'A4-landscape-pen-height.svg'")
    tab(page, 3)
    page.evaluate("() => { S.sort_gain = [1000, 995]; renderPanel(); }")
    expect(page.locator("#sortGain")).to_have_text("no gain")
    tab(page, 2)
    select_cmd(page, "#testFile", "A4-landscape-accuracy.svg")
    page.wait_for_function("() => S.svg_name === 'A4-landscape-accuracy.svg'")
    tab(page, 3)
    page.uncheck("#sorting")
    page.wait_for_function("s => !S.sorting && JSON.stringify(S.strokes) === s", arg=first)
    tab(page, 2)
    select_cmd(page, "#testFile", "")
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")


def check_placement_adjust(page):
    """Plot step: rotate in 90° and 15° steps and by the angle field, align to the margin, X field and scale; presets keep the rotation."""
    tab(page, 3)
    page.click("#adj summary")
    click_cmd(page, "button[data-rot='1']")                   # default step 90°
    page.wait_for_function("() => S.tf.rot === 90 && S.placement === 'custom'")
    click_cmd(page, "button[data-pl='1:1']")                  # a preset keeps the rotation
    page.wait_for_function("() => S.tf.rot === 90 && S.placement === '1:1'")
    expect(page.locator("#adj")).to_have_attribute("open", "")    # stays open across re-renders
    page.click("button[data-ref=margin]")
    page.fill("#plM", "10")
    page.press("#plM", "Enter")
    click_cmd(page, "button[data-al='right,']")
    page.wait_for_function("() => S.placement === 'custom' && Math.abs(S.content[2] - (S.paper[0] - 10)) < 0.01")
    page.fill("#plX", "20")
    page.press("#plX", "Enter")
    page.wait_for_function("() => Math.abs(S.content[0] - 20) < 0.01")
    w = page.evaluate("() => S.content[2] - S.content[0]")
    page.fill("#plS", "50")
    page.press("#plS", "Enter")
    page.wait_for_function("(w) => Math.abs((S.content[2] - S.content[0]) - w / 2) < 0.01", arg=w)
    expect(page.locator("#strokes path.tb").first).to_be_attached()    # title block strokes stay apart
    page.click("button[data-rstep='15']")
    click_cmd(page, "button[data-rot='-1']")
    page.wait_for_function("() => S.tf.rot === 75")
    page.fill("#plR", "8")                                    # the angle field rounds to 15°
    page.press("#plR", "Enter")
    page.wait_for_function("() => S.tf.rot === 15")
    click_cmd(page, "button[data-rot='-1']")
    page.wait_for_function("() => S.tf.rot === 0")
    click_cmd(page, "button[data-pl='1:1']")
    page.wait_for_function("() => S.placement === '1:1' && S.tf.scale === 1 && S.tf.x === 0")


def check_drag_drawing(page):
    """With Position, scale, rotation open, dragging the drawing moves it by the dragged distance."""
    tab(page, 3)
    page.click("#adj summary")
    c0 = page.evaluate("() => S.content")
    # screen point of the drawing's centre, and screen pixels per mm
    cx, cy, ppm = page.evaluate("""() => { const svg = document.getElementById('preview'), m = svg.getScreenCTM(), c = S.content;
        const p = svg.createSVGPoint(); p.x = (c[0] + c[2]) / 2; p.y = (c[1] + c[3]) / 2; const q = p.matrixTransform(m);
        return [q.x, q.y, m.a]; }""")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 40, cy + 20, steps=5)
    page.mouse.move(cx + 80, cy + 40, steps=5)
    with page.expect_response(lambda r: "/api/cmd" in r.url):
        page.mouse.up()
    page.wait_for_function("([x, y, dx, dy]) => S.placement === 'custom' && Math.abs(S.content[0] - x - dx) < 0.5 && Math.abs(S.content[1] - y - dy) < 0.5",
                           arg=[c0[0], c0[1], 80 / ppm, 40 / ppm])
    click_cmd(page, "button[data-pl='1:1']")
    page.wait_for_function("(x) => S.placement === '1:1' && Math.abs(S.content[0] - x) < 0.01", arg=c0[0])


def check_names_are_text(page):
    """A layer name comes from the file, a profile name can hold anything, a file on the command line has any name:
    all are shown as they are, never read as HTML. A profile with a quote in its name can be chosen again."""
    tag = lambda i: '6" & <i id=injected%d>red</i>' % i
    layer, profile, name = tag(1), tag(2), tag(3)
    svg = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="100mm" height="100mm"
        viewBox="0 0 100 100"><g inkscape:groupmode="layer" inkscape:label="%s"><path d="M10 10H20"/></g></svg>""" % html.escape(layer)
    session, injected = idraw_server.Handler.session, page.locator("[id^=injected]")
    page.evaluate("data => cmd('open_svg', {name: 'names.svg', data})", base64.b64encode(svg.encode()).decode())
    page.wait_for_function("n => S.layers[0].name === n", arg=layer)
    session.svg_name, session.svg_error = name, "bad " + name         # as after a start with a broken file of this name
    page.reload()
    page.wait_for_function("() => S")
    tab(page, 0)
    expect(page.locator(".hdr p")).to_have_text("Drawing: %s (bad %s)" % (name, name))
    assert injected.count() == 0
    session.svg_error = None
    tab(page, 3)
    expect(page.locator(".hdr p")).to_contain_text(name)
    expect(page.locator(".layers")).to_contain_text(layer)
    labels = [page.locator(".layers input").nth(i).get_attribute("aria-label") for i in (0, 1)]
    assert labels == ["Plot layer " + layer, "Pause before " + layer] and injected.count() == 0, labels
    tab(page, 2)
    page.fill("#profName", profile)
    page.click("#profSave")
    page.wait_for_function("n => S.profile_name === n", arg=profile)
    select_cmd(page, "#prof", "Default")
    page.wait_for_function("() => S.profile_name === 'Default'")
    select_cmd(page, "#prof", profile)
    page.wait_for_function("n => S.profile_name === n", arg=profile)
    expect(page.locator("#profName")).to_have_value(profile)
    assert page.evaluate("() => $('prof').selectedOptions[0].textContent") == profile and injected.count() == 0
    page.click("#profDel")
    expect(page.locator("#delText")).to_have_text(profile)
    click_cmd(page, "#delGo")
    page.wait_for_function("n => S.profile_name === 'Default' && !(n in S.profiles)", arg=profile)
    with open(os.path.join(HERE, "idraw_demo.svg"), "rb") as f:
        page.evaluate("data => cmd('open_svg', {name: 'idraw_demo.svg', data})", base64.b64encode(f.read()).decode())
    page.wait_for_function("() => S.svg_name === 'idraw_demo.svg'")


CHECKS = [check_connect_and_home, check_page_without_internet, check_nothing_is_silent_without_connection, check_steps_in_messages_are_links, check_errors_stay_in_a_window, check_server_gone, check_title_and_sound, check_damaged_settings, check_busy_lights_up_the_status, check_stop_is_red_only_while_moving, check_steps_fit_without_scrolling, check_keyboard_jog_and_pen, check_keys_behind_a_dialog, check_space_on_a_button,
          check_console, check_paper_and_title_block, check_paper_fields_and_orientation, check_paper_same_as_drawing, check_units, check_pen_height_steps, check_decimal_comma, check_speed_in_the_pen_step, check_buttons_level_with_fields, check_delete_profile,
          check_splitter, check_zoom_and_pan, check_zoom_number_shows_everything, check_follow_the_pen, check_title_block_corner, check_title_block_links, check_title_block_switches, check_reset_button,
          check_plot_with_pause, check_pause_button, check_pen_in_a_pause, check_locked_while_plotting, check_narrow_layout, check_sizes_for_fingers, check_stop_with_escape, check_stop_button, check_test_drawing_dropdown, check_open_svg, check_what_the_file_lacks,
          check_outside_sheet_warning, check_travel_trace_during_plot, check_model_dropdown, check_ports, check_own_plotter, check_board_of_another_kind,
          check_resume_from_path, check_rest_after_a_new_start, check_cable_pulled, check_path_picker, check_path_stepping, check_large_drawing, check_plot_estimate, check_focus_ring, check_steps_by_keyboard, check_mouse_wheel, check_drop_a_file, check_machine_view, check_reload_in_every_step, check_view_survives_reload, check_hidden_lines, check_title_block_follows_the_pen_fields, check_hidden_lines_progress, check_join_paths, check_sort_paths, check_placement_adjust, check_drag_drawing, check_names_are_text]


def main():
    headed = "--headed" in sys.argv
    names = [a for a in sys.argv[1:] if not a.startswith("--")]
    checks = [c for c in CHECKS if not names or c.__name__[6:] in names]
    assert len(checks) == (len(names) or len(CHECKS)), "unknown check name in %s" % names
    tmp = tempfile.TemporaryDirectory()   # empty settings: the user's file is never touched
    idraw_server.core.SETTINGS_FILE = os.path.join(tmp.name, "settings.json")
    httpd = idraw_server.serve(os.path.join(HERE, "idraw_demo.svg"), sim=True, port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/" % httpd.server_address[1]
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not headed)
            page = browser.new_page(viewport={"width": 1280, "height": 690})
            page.goto(base)
            for check in checks:
                reset(page)
                check(page)
                print("  " + check.__name__)
            browser.close()
    finally:
        httpd.shutdown()
    print("ok")


if __name__ == "__main__":
    main()

"""Drives the app and its floating window with real clicks and keys.

    tests/shell_rig.sh python3 tests/rig_check.py session|floating|switches|late|ending|details|texts|states|own|pages

A scripted session runs in a private headless GNOME Shell. OUT gets the screenshots.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

ROOT, OUT = Path(os.environ["ROOT"]), Path(os.environ["OUT"])
LOG = Path(os.environ["XDG_STATE_HOME"]) / "engine.log"
os.environ["BUDDY_DEMO_LOG"] = str(LOG)
BUS = Gio.bus_get_sync(Gio.BusType.SESSION)
APP = "at.jonastuechler.Buddy"
OBJECT = "/" + APP.replace(".", "/")


def call(name, path, interface, method, args=None):
    return BUS.call_sync(name, path, interface, method, args, None, 0, 5000, None).unpack()


def rig(method, args=None):
    return call("at.buddy.Rig", "/at/buddy/Rig", "at.buddy.Rig", method, args)


def app(method, args=None):
    return call(APP, OBJECT + "/Overlay", "at.jonastuechler.Buddy1", method, args)


heard = {}
BUS.signal_subscribe(None, "at.jonastuechler.Buddy1", "Status", OBJECT + "/Overlay", None, 0,
                     lambda *event: heard.update(json.loads(event[5].unpack()[0])))


def status():
    """What the app last told the Shell. Asking for it would answer for the Shell."""
    while GLib.MainContext.default().iteration(False):
        pass
    return heard


def overlay():
    return json.loads(rig("Overlay")[0])


def sent(kind):
    """The commands of one kind that reached the scripted engine."""
    lines = LOG.read_text().splitlines() if LOG.exists() else []
    return [c for c in map(json.loads, lines) if c["do"] == kind]


def hidden():
    """The engine must know at any time where the window is."""
    window = overlay().get("buddy-window")
    if window and (covers := sent("cover")) and status().get("state") == "live":
        x, y, w, h = covers[-1]["box"]
        left, top, width, height = window[:4]
        if not (x <= left and y <= top and x + w >= left + width and y + h >= top + height):
            for name, part in overlay().items():
                print(name, part)
            shot("fail")
            raise SystemExit(f"FAIL the window at {window[:4]} is only covered at {covers[-1]['box']}")


def focus():
    return json.loads(rig("Focus")[0])


def composed():
    """Whether every window goes through the compositor, which the capture needs."""
    count = rig("Composed")[0]
    assert count in (0, 1), count
    return bool(count)


def write(text):
    rig("Type", GLib.Variant("(s)", (text,)))


def key(name):
    rig("Key", GLib.Variant("(s)", (name,)))


def drag(*way, letter=""):
    """Move with the button pressed, and type a letter on the way."""
    rig("Drag", GLib.Variant("(ads)", (way, letter)))


def shot(name):
    rig("Shot", GLib.Variant("(s)", (str(OUT / f"{name}.png"),)))


def tap(box):
    rig("Tap", GLib.Variant("(dd)", (box[0] + box[2] / 2, box[1] + box[3] / 2)))


def until(what, test, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            hidden()
            if value := test():
                print("ok  ", what, flush=True)
                return value
        except GLib.Error:
            pass
        time.sleep(0.1)
    raise SystemExit(f"FAIL {what}: {status()} {overlay()}")


def ready():
    return call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                GLib.Variant("(s)", (APP,)))[0]


def start(*args):
    return subprocess.Popen(["/usr/bin/python3", "-m", "buddy.ui", *args], cwd=ROOT)


def extension(on):
    call("org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell.Extensions",
         "EnableExtension" if on else "DisableExtension", GLib.Variant("(s)", ("buddy@jonastuechler.at",)))


def settings(**values):
    path = Path(os.environ["XDG_CONFIG_HOME"]) / "buddy/app.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(values))


def session():
    settings(welcomed=True, language="en")
    window = start("--demo")
    until("app answers", ready)
    until("overlay stays hidden while idle", lambda: "buddy-window" not in overlay())
    start("--toggle").wait()
    until("shortcut starts a session", lambda: status()["state"] == "live")
    until("overlay appears", lambda: "buddy-window" in overlay())
    until("no window goes past the compositor", composed)
    until("overlay shows the spoken words", lambda: "Belvedere" in overlay()["buddy-words"][4])
    shot("overlay")
    until("a question waits", lambda: "buddy-yes" in overlay())
    time.sleep(1)
    assert status()["question"]["lock"] == "deletes"
    shot("question")
    tap(overlay()["buddy-yes"])
    until("a click on Yes answers it", lambda: not status()["question"])
    assert sent("say") == [{"do": "say", "text": "Yes"}]
    until("the session ends by itself", lambda: status()["state"] == "idle")
    until("overlay disappears", lambda: "buddy-window" not in overlay())
    until("windows may go past the compositor again", lambda: not composed())
    app("Toggle")
    until("a second session starts", lambda: status()["state"] == "live")
    app("Mute", GLib.Variant("(b)", (True,)))
    until("mute arrives", lambda: status()["mood"] == "muted")
    time.sleep(0.5)
    tap(overlay()["buddy-stop"])
    until("a click on Stop ends it", lambda: status()["state"] == "idle", 5)
    app("Toggle")
    until("a third session starts", lambda: status()["state"] == "live")
    window.kill()
    window.wait()
    until("overlay goes when the app dies", lambda: "buddy-window" not in overlay(), 5)
    until("and the compositor is as before", lambda: not composed())
    time.sleep(1.5)
    left = subprocess.run(["pgrep", "-fc", "buddy.service.*" + "demo"], capture_output=True, text=True)
    print("engines left:", left.stdout.strip())


NOTE = """
import json, sys
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
def say(**what):
    with open(sys.argv[1], "a") as file: file.write(json.dumps(what) + "\\n")
def show(app):
    window = Gtk.ApplicationWindow(application=app, title="Note", decorated=False)
    view = Gtk.TextView(left_margin=40, top_margin=40)
    buffer = view.get_buffer()
    buffer.connect("changed", lambda b: say(text=b.get_text(*b.get_bounds(), False)))
    click = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    click.connect("pressed", lambda _g, _n, x, y: say(click=[x, y]))
    view.add_controller(click)
    window.set_child(view)
    window.maximize()
    window.present()
app = Gtk.Application(application_id="at.buddy.Note")
app.connect("activate", show)
app.run()
"""


def floating():
    """Focus, dragging, refusals, restarts: everything the window does besides showing text."""
    paper = LOG.with_name("note.log")

    def note(kind):
        lines = map(json.loads, paper.read_text().splitlines()) if paper.exists() else []
        return [line[kind] for line in lines if kind in line]

    def typed():
        return (note("text") or [""])[-1]

    def in_field():
        return "buddy-entry" in focus()["shell"]

    def size():
        return overlay()["buddy-window"][3]

    settings(welcomed=True, language="en")
    other = subprocess.Popen(["/usr/bin/python3", "-c", NOTE, str(paper)])
    until("another app has the keyboard", lambda: focus()["window"] == "Note")
    window = start("--toggle", "--demo")
    until("session runs", lambda: status().get("state") == "live")
    write("one ")
    until("the window does not take the keyboard", lambda: typed() == "one ")
    small = until("it is small while all is well", lambda: size() < 64 and size())

    # A click into the field takes the keyboard, sending gives it back.
    tap(overlay()["buddy-keys"])
    until("a click opens the field and puts the cursor there", in_field)
    until("the engine waits while the user types", lambda: sent("typing")[-1]["on"])
    write("the lower on")
    # A second click into the open field only moves the cursor.
    left, top, width, height = overlay()["buddy-entry"][:4]
    tap([left + width - 40, top + height / 2, 0, 0])
    write("e")
    time.sleep(0.4)
    shot("floating-1-typing")
    key("Return")
    until("Enter sends the text", lambda: sent("say")[-1:] == [{"do": "say", "text": "the lower one"}])
    until("the other app has the keyboard again", lambda: focus() == {"window": "Note", "shell": ""})
    until("the engine goes on", lambda: not sent("typing")[-1]["on"])
    write("two ")
    until("keys go to the other app", lambda: typed() == "one two ")
    tap(overlay()["buddy-keys"])
    until("the field opens again", in_field)
    write("draft")
    until("the draft is there", lambda: overlay()["buddy-entry"][4] == "draft")
    key("Escape")
    until("Escape gives the keyboard back", lambda: focus()["window"] == "Note")
    assert overlay()["buddy-entry"][4] == "draft", overlay()["buddy-entry"]
    tap(overlay()["buddy-mute"])
    time.sleep(0.3)
    tap(overlay()["buddy-mute"])
    until("buttons leave the keyboard alone", lambda: len(sent("mute")) == 2 and focus()["window"] == "Note")

    # Without a mouse the window is reached like the top bar.
    def reached():
        # Buddy may begin to act at any moment, and then it rightly refuses the keyboard.
        if status()["hands"]:
            return False
        key("Control_L+Alt_L+Tab+Tab")
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            if "buddy-window" in focus()["shell"]:
                return True
            time.sleep(0.05)
        return False

    until("Ctrl+Alt+Tab reaches the window", reached)
    key("Escape")
    until("and Escape leaves it", lambda: focus() == {"window": "Note", "shell": ""})

    # The empty corner of the round window belongs to what lies under it.
    left, top, width, height = overlay()["buddy-window"][:4]
    tap([left - 5, top + 2, 0, 0])
    until("a click beside the window goes through", lambda: note("click"))
    clicks = len(note("click"))
    tap([left + 2, top + 2, 0, 0])
    until("a click next to the round corner goes through", lambda: len(note("click")) == clicks + 1)
    tap([left + 30, top + 6, 0, 0])
    time.sleep(0.3)
    assert len(note("click")) == clicks + 1, "a click on the window went through"

    until("it grows for something to read", lambda: "buddy-notice" in overlay() and size() > small + 30)

    # The keyboard never changes hands while Buddy uses it.
    until("Buddy acts", lambda: status()["hands"])
    tap(overlay()["buddy-entry"])
    assert not in_field(), "the field took the keyboard from Buddy"
    until("the field gets the keyboard afterwards", in_field)
    key("End")
    write(" kept")
    key("Return")
    until("a refused text comes back", lambda: overlay().get("buddy-entry", [""] * 5)[4] == "draft kept")
    until("the refusal is explained", lambda: "just clicking" in overlay().get("buddy-notice-text", [""] * 5)[4])
    time.sleep(0.4)
    shot("floating-2-refused")
    time.sleep(1)
    tap(overlay()["buddy-send"])
    until("the second try gets through", lambda: sent("say")[-1]["text"] == "draft kept")

    # Dragged to the lower left corner it stays inside, grows upwards and stays there.
    left, top, width, height = overlay()["buddy-window"][:4]
    clicks = len(note("click"))
    drag(left + 25, top + 25, 5, 995, letter="!")
    time.sleep(0.6)
    assert typed() == "one two !", "the drag took the keyboard from the other app"
    left, top, width, height = overlay()["buddy-window"][:4]
    screen = [int(n) for n in os.environ["RIG_SIZE"].split("x")]
    assert left >= 0 and left < 30 and screen[1] - 30 < top + height <= screen[1], [left, top, width, height]
    assert len(note("click")) == clicks, "the drag reached the other app"
    until("a dragged window reports its place", lambda: sent("cover")[-1]["box"][1] > 500)
    stored = json.loads((Path(os.environ["XDG_CONFIG_HOME"]) / "buddy/app.json").read_text())
    assert list(stored["places"].values())[0][3] == 1, stored
    until("a question waits", lambda: status()["question"])
    # Buddy typed a moment ago, so this may be its own click. The button does the same.
    app("Answer", GLib.Variant("(b)", (True,)))
    until("an answer right after Buddy's own input is refused",
          lambda: "just clicking" in overlay().get("buddy-notice-text", [""] * 5)[4])
    assert status()["question"], "the refused answer closed the question"
    time.sleep(1)
    window_now = overlay()["buddy-window"]
    assert abs(window_now[1] + window_now[3] - top - height) <= 1, "it did not grow upwards"
    shot("floating-3-below")

    # The app dies while the user types.
    tap(overlay()["buddy-entry"])
    until("the field has the keyboard", in_field)
    window.kill()
    window.wait()
    until("the window goes and the keyboard is free", lambda: "buddy-window" not in overlay() and focus()["window"] == "Note", 5)
    time.sleep(1.5)
    window = start("--toggle", "--demo")
    until("a new app finds the window", lambda: "buddy-window" in overlay() and status()["state"] == "live")
    time.sleep(0.5)
    again = overlay()["buddy-window"]
    assert abs(again[0] - left) <= 1 and again[1] > 800, again
    print("ok   it comes back where it was")

    # Without the extension the app goes on alone, and nothing of it stays in the Shell.
    tap(overlay()["buddy-keys"])
    until("the field has the keyboard", in_field)
    extension(False)
    until("nothing is left after disabling", lambda: not any(name.startswith("buddy-") for name in overlay()))
    until("and the compositor is as before", lambda: not composed())
    until("the keyboard is free", lambda: focus() == {"window": "Note", "shell": ""})
    until("the engine covers nothing", lambda: not sent("cover")[-1]["box"] and not sent("typing")[-1]["on"])
    assert status()["state"] == "live"
    extension(True)
    until("the window comes back into the running session", lambda: "buddy-window" in overlay())
    until("no window goes past the compositor", composed)
    app("Stop")
    until("the session ends", lambda: status()["state"] == "idle")
    until("the window goes", lambda: "buddy-window" not in overlay())
    window.kill()
    other.kill()


def states():
    """One screenshot of each state, for the documentation and for judging the looks."""
    if scale := os.environ.get("RIG_SCALE"):
        subprocess.run(["gdctl", "set", "--logical-monitor", "--primary", "--scale", scale, "--monitor", "Meta-0"], check=True)
        time.sleep(1)
    settings(welcomed=True, language=os.environ["LANGUAGE"])
    window = start("--demo", "--toggle")
    until("session runs", lambda: status().get("state") == "live")
    done = set()

    def seen():
        now, parts = status(), overlay()
        kind = (now["notice"] or {}).get("kind")
        name = kind if "buddy-notice" in parts and kind else "question" if "buddy-yes" in parts \
            else "answer" if "buddy-message" in parts else "acting" if now["mood"] == "acting" \
            else "listening" if now["words"] else ""
        if name and name not in done:
            done.add(name)
            time.sleep(0.5)
            shot(f"state-{name}")
            if name == "answer":
                tap(overlay()["buddy-more"])
                time.sleep(0.5)
                shot("state-steps")
                tap(overlay()["buddy-more"])
                time.sleep(0.3)
                tap([20, 400, 0, 0])
        return "question" in done

    until("all states were shown", seen, 60)
    print("ok  ", *sorted(done))
    window.kill()


def switches():
    """What the settings switch off is gone."""
    settings(welcomed=True, language="en", overlay=False, step_aside=False)
    window = start("--demo", "--toggle")
    until("session runs", lambda: status().get("state") == "live")
    until("without the floating window the app window shows the session", lambda: focus()["window"] == "Buddy")
    assert "buddy-window" not in overlay()
    assert not sent("cover") or not sent("cover")[-1]["box"], sent("cover")
    app("Stop")
    until("session ends", lambda: status()["state"] == "idle")
    window.kill()
    window.wait()
    settings(welcomed=True, language="en", messages=False)
    window = start("--demo", "--toggle")
    until("session runs", lambda: status().get("state") == "live")
    small = until("the window is there", lambda: "buddy-window" in overlay() and overlay()["buddy-window"][3])

    def question():
        assert status()["question"] or overlay()["buddy-window"][3] == small, "it grew for a message"
        return "buddy-yes" in overlay()

    until("it only grows for the question", question, 40)
    window.kill()


def ending():
    """More time shortly before the end, in the floating window and in the app."""
    settings(welcomed=True, language="en", seconds=90)
    window = start("--demo", "--toggle")
    until("session runs", lambda: status().get("state") == "live")
    until("the window offers more time", lambda: "buddy-longer" in overlay())
    time.sleep(0.6)
    shot("ending")
    tap(overlay()["buddy-longer"])
    until("a click gives half an hour or more", lambda: status()["limit"] > 1700 and not status()["soon"])
    until("the offer goes", lambda: "buddy-longer" not in overlay())
    window.kill()
    window.wait()
    heard.clear()
    settings(welcomed=True, language="en", seconds=0)
    window = start("--demo", "--toggle")
    until("a session without an end runs", lambda: status().get("state") == "live" and status()["steps"])
    assert not status()["soon"] and not status()["limit"], status()
    window.kill()


def details():
    """The window with every question to the planner, and the page with all values."""
    settings(welcomed=True, language="en", step_aside=False, tuning={"gap": 200})
    window = start("--demo", "--toggle")
    until("session runs", lambda: status().get("state") == "live")

    def action(name):
        call(APP, OBJECT, "org.gtk.Actions", "Activate", GLib.Variant("(sava{sv})", (name, [], {})))

    action("details")
    until("the window opens", lambda: focus()["window"] == "What Buddy sees and decides")
    time.sleep(9)
    assert status()["state"] == "live"
    shot("details-planner")
    app("Stop")
    until("session ends", lambda: status()["state"] == "idle")
    window.kill()


TEXTS = """
import os, sys
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk
sys.argv = ["texts", "--demo"]
from buddy.ui.app import Application
def inside(widget, kind):
    if isinstance(widget, kind): yield widget
    child = widget.get_first_child()
    while child:
        yield from inside(child, kind)
        child = child.get_next_sibling()
def hidden(label):
    # Also words on a line that has no room: a label that is larger than something around it that cuts.
    layout, around = label.get_layout(), label.get_parent()
    if layout.is_ellipsized() or layout.get_pixel_size()[1] > label.get_height() + 1: return True
    while around and not isinstance(around, (Gtk.Viewport, Gtk.ScrolledWindow, Adw.PreferencesRow)):
        ok, at = label.compute_bounds(around)
        if around.get_overflow() == Gtk.Overflow.HIDDEN and (at.get_x() < -1 or at.get_y() < -1
            or at.get_x() + at.get_width() > around.get_width() + 1 or at.get_y() + at.get_height() > around.get_height() + 1): return True
        around = around.get_parent()
    return False
def cut(widget):
    return [l.get_text() for l in inside(widget, Gtk.Label) if l.get_mapped() and hidden(l)]
def walk():
    yield 2000
    if width := os.environ.get("WIDTH"):
        app.window.set_default_size(int(width), 700)
        yield 500
    app.show_preferences()
    dialog = app.window.get_visible_dialog()
    for name in ("general", "account", "privacy", "values"):
        dialog.set_visible_page_name(name)
        yield 700
        page = dialog.get_visible_page()
        bad, count = set(cut(page)), 0
        if page.get_width() > app.window.get_width(): bad.add(f"{page.get_width()} wide in {app.window.get_width()}")
        for at in range(len(list(inside(page, Adw.ComboRow)))):
            row = list(inside(page, Adw.ComboRow))[at]
            before, title = row.get_selected(), row.get_title()
            popover = next(inside(row, Gtk.Popover))
            popover.popup()
            yield 400
            shown = [l for l in inside(popover, Gtk.Label) if l.get_mapped()]
            marks = [i.get_parent().get_first_child().get_text() for i in inside(popover, Gtk.Image) if i.get_mapped() and i.get_opacity()]
            if not shown or marks != [row.get_selected_item().get_string()]: bad.add(f"{title}: marked {marks}")
            bad |= set(cut(popover))
            popover.popdown()
            for option in range(row.get_model().get_n_items() if at or name != "general" else 0):
                row.set_selected(option)
                yield 120
                bad |= set(cut(page))
                if (need := page.measure(Gtk.Orientation.HORIZONTAL, -1)[0]) > app.window.get_width(): bad.add(f"{title} {option} needs {need}")
                count += 1
            row.set_selected(before)
            yield 300
        print("PAGE", name, count, sorted(bad), flush=True)
    dialog.set_visible_page_name("account")
    yield 500
    rows = [r for r in inside(dialog.get_visible_page(), Adw.ComboRow)]
    rows[-1].set_selected(2)
    rows[-2].grab_focus()
    yield 700
    next(inside(rows[-2], Gtk.Popover)).popup()
    yield 700
    print("OPEN", flush=True)
def step(way):
    wait = next(way, None)
    if wait: GLib.timeout_add(wait, step, way)
    return False
app = Application()
GLib.idle_add(step, walk())
app.run(["texts"])
"""


def texts():
    """No text in the preferences is cut off, whatever is chosen, also in the open lists."""
    settings(welcomed=True, language=os.environ["LANGUAGE"])
    paper = LOG.with_name("texts.log")
    with paper.open("w") as file:
        window = subprocess.Popen(["/usr/bin/python3", "-c", TEXTS], cwd=ROOT, stdout=file, stderr=file)
    until("every page was read", lambda: "OPEN" in paper.read_text() or window.poll() is not None, 90)
    shot(f"texts-{os.environ['LANGUAGE']}")
    window.kill()
    print(paper.read_text())
    pages = [line for line in paper.read_text().splitlines() if line.startswith("PAGE")]
    assert len(pages) == 4 and all(line.endswith(" []") for line in pages), "texts are cut off"


def late():
    """An answer to a connection that has ended changes nothing."""
    settings(welcomed=True, language="en")
    window = start("--demo", "--toggle")
    until("session runs", lambda: status().get("state") == "live")
    live = dict(status())
    until("no window goes past the compositor", composed)
    window.kill()
    window.wait()
    until("the compositor is as before", lambda: not composed())

    # From here on this script is the app. It keeps the first and the fourth question of the Shell.
    asked = []

    def tell(question, **what):
        question.return_value(GLib.Variant("(s)", (json.dumps({**live, **what}),)))

    def on_call(*event):
        asked.append(event[6])
        if len(asked) in (2, 3):
            tell(asked[-1], state="idle")

    def appear():
        return Gio.bus_own_name_on_connection(BUS, APP, Gio.BusNameOwnerFlags.NONE, None, None)

    node = Gio.DBusNodeInfo.new_for_xml(
        '<node><interface name="at.jonastuechler.Buddy1"><method name="Hello">'
        '<arg type="ai" direction="in"/><arg type="s" direction="out"/></method></interface></node>'
    )
    BUS.register_object(OBJECT + "/Overlay", node.interfaces[0], on_call, None, None)
    name = appear()

    def questions(count):
        while GLib.MainContext.default().iteration(False):
            pass
        return len(asked) >= count

    def nothing(what):
        end = time.monotonic() + 2
        while time.monotonic() < end:
            if composed() or "buddy-window" in overlay():
                raise SystemExit(f"FAIL {what} still counts: {overlay()}")
            time.sleep(0.1)
        print(f"ok   {what} changes nothing")

    until("the Shell asks", lambda: questions(1))
    extension(False)
    extension(True)
    until("it asks again after a restart of the extension", lambda: questions(3))
    tell(asked[0])
    nothing("the late answer to the first question")

    # The app answers and is gone at once. The Shell gets both at the same moment.
    Gio.bus_unown_name(name)
    name = appear()
    until("the Shell asks the app that came back", lambda: questions(4))
    busy = ("at.buddy.Rig", "/at/buddy/Rig", "at.buddy.Rig", "Busy", GLib.Variant("(i)", (600,)))
    BUS.call(*busy, None, Gio.DBusCallFlags.NONE, -1, None, None)
    BUS.flush_sync()
    time.sleep(0.2)
    tell(asked[3])
    Gio.bus_unown_name(name)
    nothing("an answer that comes together with the end of the app")


def own():
    """The window minimises, comes back when it is launched again and stays on the clicked tab."""
    settings(welcomed=True)
    window = start("--demo")
    until("app answers", ready)
    app("Toggle")
    until("session runs", lambda: status()["state"] == "live")
    time.sleep(1)
    shot("own-1-aside")
    tap(overlay()["buddy-panel"])
    time.sleep(1.5)
    shot("own-2-back")
    tap([861, 179, 0, 0])
    time.sleep(4)
    assert status()["state"] == "live"
    shot("own-3-history")
    window.kill()
    window.wait()
    time.sleep(2)
    # The same with a window that is first opened while a session already runs.
    settings(welcomed=True, step_aside=False)
    window = start("--demo", "--toggle")
    until("session without a window runs", lambda: "buddy-panel" in overlay())
    tap(overlay()["buddy-panel"])
    time.sleep(2)
    tap([861, 179, 0, 0])
    time.sleep(4)
    shot("own-4-late-window")
    window.kill()


def pages():
    """The introduction page by page, then the narrow window."""
    settings()
    window = start("--demo")
    until("app answers", ready)
    time.sleep(5)
    for number in range(1, 6):
        shot(f"welcome-{number}")
        if number < 5:
            tap([1024, 835, 0, 0])
            time.sleep(1.2)
    tap([1024, 835, 0, 0])
    time.sleep(1.2)
    shot("start")
    stored = json.loads((Path(os.environ["XDG_CONFIG_HOME"]) / "buddy/app.json").read_text())
    assert stored["welcomed"], stored
    print("ok   introduction finishes")
    window.kill()


{"session": session, "floating": floating, "switches": switches, "late": late, "states": states, "own": own, "ending": ending,
 "details": details, "texts": texts, "pages": pages}[sys.argv[1]]()

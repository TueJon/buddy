"""Press real keys in the private Shell of tests/shell_rig.sh and look at what GNOME does.

tests/shell_rig.sh python3 tests/key_check.py
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gi

from gi.repository import Gio, GLib

from buddy.compact import expand
from buddy.keymap import keys
from buddy.visual import perform

bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def shot(name):
    path = f"{os.environ['OUT']}/{name}.png"
    bus.call_sync("at.buddy.Rig", "/at/buddy/Rig", "at.buddy.Rig", "Shot", GLib.Variant("(s)", (path,)), None, 0, 5000, None)


def pictures():
    return [p for p in Path.home().rglob("*.png") if "creenshot" in str(p)]


RD = "org.gnome.Mutter.RemoteDesktop"


def remote(path, interface, method, args=None):
    return bus.call_sync(RD, path, interface, method, args, None, 0, 5000, None).unpack()


# Only the input half of a session. The private Shell has no PipeWire for the screens.
(session,) = remote("/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession")
remote(session, RD + ".Session", "Start")
table = keys("us")


def send(method, pattern, values):
    remote(session, RD + ".Session", method, GLib.Variant(pattern, values))


def press(*steps):
    perform(expand({"steps": list(steps)}, native=True), send, threading.Event(), keymap=table)
    time.sleep(1.2)


try:
    before = len(pictures())
    press("key print")
    shot("keys-1-print")
    press("key enter")
    time.sleep(1)
    shot("keys-2-taken")
    print("ok   print takes a screenshot" if len(pictures()) == before + 1 else "FAIL no screenshot was saved", flush=True)
    editor = subprocess.Popen(["/usr/bin/python3", "-c", """
import gi, sys
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk, GLib
app = Gtk.Application()
def start(app):
    view = Gtk.TextView(); window = Gtk.ApplicationWindow(application=app, child=view, default_width=500, default_height=300)
    keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    keys.connect('key-pressed', lambda _c, value, code, state: print('KEY', Gtk.accelerator_name(value, state & Gtk.accelerator_get_default_mod_mask()), flush=True))
    view.add_controller(keys); window.present(); GLib.timeout_add_seconds(12, app.quit)
app.connect('activate', start); app.run()
"""], stdout=subprocess.PIPE, text=True)
    time.sleep(2.5)
    press("type one", "key ctrl+a", "key ctrl+c", "key end", "key ctrl+v", "key f5", "key ctrl+shift+t", "key delete")
    shot("keys-3-typed")
    press("key alt+f4")
    out = editor.communicate(timeout=14)[0].replace("KEY ", "").split()
    print("keys", out)
    wanted = ["<Control>a", "<Control>c", "<Control>v", "F5", "<Shift><Control>t", "Delete"]
    print("ok   combinations arrive" if all(w in out for w in wanted) else "FAIL combinations", flush=True)
finally:
    remote(session, RD + ".Session", "Stop")

"""Application, command line and the D-Bus interface for the overlay."""

import json
import os
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, VERSION, WEBSITE, shortcut
from .i18n import _
from .details import Details
from .buddy import MORE, Buddy, longer, unseen
# All pages load at the start, so an update under a running app never mixes old and new code.
from .preferences import Preferences, model_dialog
from .settings import ROOT, Settings
from .wake import Wake, autostart
from .welcome import Welcome
from .widgets import outcome
from .window import STAGES, Window

EXTENSION = "buddy@jonastuechler.at"
STEPS = 12
# A session that the wake word started ends when nobody says anything, in seconds.
ALONE = 20


def shorten(text, limit=400):
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


PATH = "/" + APP_ID.replace(".", "/")
INTERFACE = """<node><interface name="at.jonastuechler.Buddy1">
  <method name="Hello"><arg name="overlay" type="ai" direction="in"/><arg name="status" type="s" direction="out"/></method>
  <method name="Toggle"/><method name="Stop"/><method name="ShowWindow"/>
  <method name="Mute"><arg name="on" type="b" direction="in"/></method>
  <method name="Answer"><arg name="yes" type="b" direction="in"/></method>
  <method name="Say"><arg name="text" type="s" direction="in"/></method>
  <method name="Extend"><arg name="seconds" type="i" direction="in"/></method>
  <method name="Typing"><arg name="on" type="b" direction="in"/></method>
  <method name="Cover"><arg name="box" type="ai" direction="in"/></method>
  <method name="Pointer"><arg name="at" type="ai" direction="in"/></method>
  <method name="Remember"><arg name="monitors" type="s" direction="in"/><arg name="place" type="ai" direction="in"/></method>
  <signal name="Status"><arg type="s"/></signal>
  <signal name="Level"><arg type="d"/></signal>
  <signal name="Click"/>
  <signal name="Look"><arg type="aai"/></signal>
</interface></node>"""


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        GLib.set_application_name("Buddy")
        GLib.set_prgname(APP_ID)
        for name, text in (
            ("toggle", _("Start or stop a session")),
            ("stop", _("Stop the session")),
            ("background", _("Wait for “Hey Buddy” without a window")),
            ("demo", _("Show a scripted session that controls nothing")),
            ("version", _("Show the version")),
        ):
            self.add_main_option(name, 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, text, None)
        self.window = self.buddy = self.details = self.wake = None
        self.alone = 0
        self.held = self.waiting = self.called = False
        self.greeted = 0

    def do_handle_local_options(self, options):
        if options.contains("version"):
            print("Buddy", VERSION)
            return 0
        return -1

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.settings = Settings()
        self.buddy = Buddy(self.settings, demo="--demo" in sys.argv)
        display = Gdk.Display.get_default()
        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).with_name("style.css")))
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.IconTheme.get_for_display(display).add_search_path(str(ROOT / "data/icons"))
        Gtk.Window.set_default_icon_name(APP_ID)
        for name, action, keys in (
            ("preferences", self.show_preferences, ["<Control>comma"]),
            ("welcome", self.show_welcome, []),
            ("models", self.show_models, []),
            ("details", self.show_details, ["<Control>d"]),
            ("shortcuts", self.show_shortcuts, ["<Control>question"]),
            ("about", self.show_about, []),
            ("toggle", self.buddy.toggle, ["<Control>Return"]),
            ("quit", self.leave, ["<Control>q"]),
        ):
            entry = Gio.SimpleAction.new(name, None)
            entry.connect("activate", lambda _a, _p, run=action: run())
            self.add_action(entry)
            self.set_accels_for_action("app." + name, keys)
        self.buddy.connect("changed", lambda *_: self.on_changed())
        self.buddy.connect("level", lambda _p, value: self.signal("Level", GLib.Variant("(d)", (value,))))
        self.buddy.connect("click", lambda *_: self.signal("Click", None))
        self.buddy.connect("look", self.on_look)
        self.buddy.connect("ended", self.on_ended)
        self.wake = Wake(self.settings)
        self.wake.connect("woken", lambda *_: self.on_woken())
        if not self.buddy.demo and self.settings["welcomed"]:
            self.bind_shortcut()
            self.wake.watch_lock(self.get_dbus_connection())
            self.wait_for_word()

    def do_dbus_register(self, connection, path):
        if not Adw.Application.do_dbus_register(self, connection, path):
            return False
        node = Gio.DBusNodeInfo.new_for_xml(INTERFACE)
        connection.register_object(PATH + "/Overlay", node.interfaces[0], self.on_call, None, None)
        return True

    def do_command_line(self, line):
        options = line.get_options_dict()
        if options.contains("background"):
            # Without the wake word there is nothing to wait for, and the app ends again.
            self.wait_for_word()
        elif options.contains("stop"):
            self.buddy.stop()
        elif options.contains("toggle") and self.settings["welcomed"]:
            self.buddy.toggle()
            # Without the floating window this one is the only place to see what happens. A
            # fresh app gives the Shell a moment to answer, or it would take the keyboard.
            GLib.timeout_add(600, lambda: self.buddy.busy and not self.has_overlay() and self.activate() or False)
        else:
            self.activate()
        return 0

    def do_activate(self):
        if not self.window:
            self.window = Window(self, self.buddy, self.settings)
            self.window.connect("close-request", self.on_close)
            if not self.settings["welcomed"]:
                self.show_welcome()
        self.wait_for_word()
        self.window.present()

    def on_close(self, window):
        self.window = None
        return False

    def leave(self):
        self.wait_for_word(False)
        self.buddy.stop()
        if self.window:
            self.window.close()

    # Wake word ---------------------------------------------------------------
    def wait_for_word(self, on=True):
        """Listen for “Hey Buddy” if the user wants it. The app then stays without a window."""
        on = on and not self.buddy.demo and self.settings["welcomed"] and self.settings["wake"]
        if on != self.waiting:
            self.waiting = on
            self.hold() if on else self.release()
        self.wake.update(wanted=on, busy=self.buddy.busy)

    def set_wake(self):
        """The switch in the preferences was used."""
        autostart(self.settings["wake"], os.environ.get("BUDDY_LAUNCHER") or "buddy")
        self.wait_for_word()

    def on_woken(self):
        if not self.buddy.busy:
            self.called = True
            self.buddy.start()
            if not self.has_overlay() and self.buddy.busy:
                self.activate()

    def nobody(self):
        """It may have been the television. Nothing said means nothing wanted."""
        if self.called and self.buddy.state == "live" and not any(i["kind"] == "user" for i in self.buddy.items):
            self.buddy.stop()
        self.called, self.alone = False, 0
        return False

    # Session ----------------------------------------------------------------
    def on_changed(self):
        self.wake.update(busy=self.buddy.busy)
        if self.called and self.buddy.state == "live" and not self.alone:
            self.alone = GLib.timeout_add_seconds(ALONE, self.nobody)
        if self.buddy.busy and not self.held:
            self.held = True
            self.hold()
        if self.window and self.buddy.state == "live" and not getattr(self, "aside", False):
            self.aside = True
            if self.settings["step_aside"] and self.has_overlay():
                self.window.minimize()
        self.publish()

    def on_look(self, _buddy, boxes):
        """The planner gets a picture of these monitors now."""
        if self.settings["glow"]:
            self.signal("Look", GLib.Variant("(aai)", ([[round(v) for v in box] for box in boxes],)))

    def on_ended(self, buddy, reason, detail):
        self.aside = self.called = False
        if self.alone:
            GLib.source_remove(self.alone)
            self.alone = 0
        self.wake.update(busy=False)
        if reason:
            if reason != "timeout":
                if self.window:
                    self.window.unminimize()
                fresh = not self.window
                self.activate()
                if fresh:
                    self.window.explain(reason, detail)
            self.publish()
        if self.held:
            self.held = False
            self.release()

    def enable_overlay(self):
        """Switch the installed Shell extension on. GNOME loads a new one at the next login."""
        source = Gio.SettingsSchemaSource.get_default()
        if self.buddy.demo or not self.overlay_installed() or not source.lookup("org.gnome.shell", True):
            return
        shell = Gio.Settings.new("org.gnome.shell")
        enabled = shell.get_strv("enabled-extensions")
        if EXTENSION not in enabled:
            shell.set_strv("enabled-extensions", [*enabled, EXTENSION])

    def has_overlay(self):
        return bool(self.buddy.overlay) and self.settings["overlay"]

    def bind_shortcut(self):
        launcher = os.environ.get("BUDDY_LAUNCHER") or "buddy"
        shortcut.install(self.settings["shortcut"], launcher + " --toggle")

    # Overlay ----------------------------------------------------------------
    def status(self):
        buddy = self.buddy
        last = next((i for i in reversed(buddy.items) if i["kind"] == "act"), None)
        steps = [
            {"kind": i["kind"], "text": shorten(i["text"].strip()), "icon": i.get("icon", ""), "outcome": outcome(i.get("state"))}
            for i in buddy.items[-STEPS:]
        ]
        return json.dumps({
            "state": buddy.state,
            "mood": "asking" if buddy.question else "muted" if buddy.muted else buddy.mood,
            "words": buddy.caption.strip()[-160:],
            "action": last["text"] if last else "",
            "answer": buddy.message,
            "question": buddy.question,
            "notice": self.notice(),
            "steps": steps,
            "hands": buddy.hands,
            "stage": STAGES.get(buddy.stage, "") if buddy.state == "starting" else "",
            "muted": buddy.muted,
            "began": int(buddy.live_at or 0),
            "now": int(time.time()),
            "limit": int(buddy.limit or 0),
            "soon": buddy.soon,
            "more": [[seconds, longer(seconds)] for seconds in MORE],
            "overlay": self.settings["overlay"],
            "messages": self.settings["messages"],
            "places": self.settings["places"],
            "glow": self.settings["glow"],
            "text": {
                "ready": _("I'm listening"), "starting": _("Getting ready"), "ending": _("Stopping"),
                "muted": _("Microphone muted"), "yes": _("Yes"), "no": _("No"),
                "stop": _("Stop"), "mute": _("Mute the microphone"), "show": _("Open window"),
                "unmute": _("Switch the microphone on"), "type": _("Type to Buddy"), "send": _("Send"),
                "steps": _("Last steps"), "close": _("Close"), "hint": _("Type a correction or an answer"),
                "answer": _("Type your answer"), "waits": _("Buddy waits while you type"),
                "soon": _("One moment, Buddy is clicking or typing"), "left": _("{time} left"),
                "ends": _("The session ends in {time}."),
                "first": _("Say what you need. “Stop” ends the session."), "you": _("You"), "buddy": _("Buddy"),
            },
        }, ensure_ascii=False)

    def notice(self):
        """What did not fit, in words."""
        notice = self.buddy.notice
        if not notice:
            return None
        kind, step = notice["kind"], notice.get("step")
        if kind == "refused":
            back = notice["back"]
            pressed = back in (self.word(False), self.word(True))
            text = _("Buddy was just clicking or typing. Please do that again.")
            return {"kind": kind, "id": notice["id"], "title": "", "text": text, "back": "" if pressed else back}
        if kind == "silent":
            return {"kind": kind, "id": 0, "title": "", "text": _("I can't hear you. Is the microphone on?")}
        if kind == "missing":
            # Another set of screens is another notice, also after the last one was closed.
            number = sum(1 << s["number"] for s in notice["screens"])
            return {"kind": kind, "id": number, "title": "", "text": unseen(notice["screens"])}
        why = {
            "unseen": _("One screen has no picture yet. Buddy only acts where it can see."),
            "covered": _("The place lies under this window. Move the window if Buddy needs it."),
            "changed": _("The screen changed in the meantime. Buddy looks again."),
        }.get(notice["why"], _("This input was not allowed."))
        title = _("Held back: {step}").format(step=step) if step else _("Input held back")
        return {"kind": kind, "id": notice["id"], "title": title, "text": why}

    def word(self, yes):
        return {"de": ("Nein", "Ja"), "en": ("No", "Yes")}[self.settings["language"]][yes]

    def publish(self):
        self.signal("Status", GLib.Variant("(s)", (self.status(),)))

    def signal(self, name, value):
        if connection := self.get_dbus_connection():
            connection.emit_signal(None, PATH + "/Overlay", "at.jonastuechler.Buddy1", name, value)

    def on_call(self, _connection, _sender, _path, _interface, method, params, invocation):
        reply = None
        if method == "Hello":
            box = params.unpack()[0]
            self.buddy.overlay = box if len(box) == 4 else None
            self.buddy.covering(self.buddy.overlay if self.settings["overlay"] else None)
            self.buddy.typing(False)
            reply = GLib.Variant("(s)", (self.status(),))
        elif method == "Toggle":
            self.buddy.toggle()
        elif method == "Stop":
            self.buddy.stop()
        elif method == "Mute":
            self.buddy.mute(params.unpack()[0])
        elif method == "Answer":
            self.buddy.say(self.word(params.unpack()[0]), "overlay")
        elif method == "Say":
            self.buddy.say(params.unpack()[0], "overlay")
        elif method == "Extend":
            self.buddy.extend(params.unpack()[0])
        elif method == "Typing":
            self.buddy.typing(params.unpack()[0])
        elif method == "Cover":
            box = params.unpack()[0]
            self.buddy.covering(box if len(box) == 4 else None)
        elif method == "Pointer":
            self.buddy.pointing(params.unpack()[0])
        elif method == "Remember":
            monitors, place = params.unpack()
            places = {k: v for k, v in self.settings["places"].items() if k != monitors}
            # The newest twenty setups are enough. An empty place is the default one.
            places = dict([*places.items(), *([(monitors, place)] if place else [])][-20:])
            self.settings.put("places", places)
        elif method == "ShowWindow":
            self.activate()
            self.window.unminimize()
        invocation.return_value(reply)

    @staticmethod
    def overlay_installed():
        folder = f"gnome-shell/extensions/{EXTENSION}"
        places = [GLib.get_user_data_dir(), *GLib.get_system_data_dirs()]
        return any(os.path.isdir(os.path.join(p, folder)) for p in places)

    def overlay_hint(self):
        if self.buddy.overlay:
            return _("Stays on top during a session, shows what Buddy hears and does, and takes typed answers. Drag it where you like.")
        if self.overlay_installed():
            return _("Log out and in once, then the floating window appears during a session.")
        return _("The floating window is not installed. This window shows the session instead.")

    # Dialogs ----------------------------------------------------------------
    def show_welcome(self):
        self.activate_window()
        root = self.window.root
        if old := root.get_child_by_name("welcome"):
            root.remove(old)

        def done():
            root.set_visible_child_name("main")
            self.bind_shortcut()
            self.enable_overlay()
            self.window.refresh()

        root.add_named(Welcome(self.window, done), "welcome")
        root.set_visible_child_name("welcome")

    def activate_window(self):
        if not self.window:
            self.activate()

    def show_preferences(self):
        self.activate_window()
        Preferences(self, self.window).present(self.window)

    def show_models(self):
        self.activate_window()
        model_dialog(self.settings).present(self.window)

    def show_details(self):
        """A window of its own, so that it can stay open beside the work."""
        if not self.details:
            self.details = Details(self)
            self.details.set_application(self)
            self.details.connect("close-request", lambda *_: setattr(self, "details", None))
        self.details.present()

    def show_shortcuts(self):
        dialog = Adw.ShortcutsDialog()
        section = Adw.ShortcutsSection(title="Buddy")
        for title, keys in (
            (_("Start or stop, anywhere"), self.settings["shortcut"]),
            (_("Start or stop in the window"), "<Control>Return"),
            (_("What Buddy sees and decides"), "<Control>d"),
            (_("Preferences"), "<Control>comma"),
            (_("Quit"), "<Control>q"),
        ):
            if keys:
                section.add(Adw.ShortcutsItem(title=title, accelerator=keys))
        dialog.add(section)
        dialog.present(self.window)

    def show_about(self):
        Adw.AboutDialog(
            application_name="Buddy", application_icon=APP_ID, version=VERSION,
            developer_name="Jonas Tüchler", copyright="© 2026 Jonas Tüchler", license_type=Gtk.License.MIT_X11,
            website=WEBSITE, issue_url=WEBSITE + "/issues",
            comments=_("Speak, and your desktop does it."),
        ).present(self.window)


def main():
    return Application().run(sys.argv)

"""The main window: start, live session and history."""

import time
from datetime import datetime
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from .. import report
from . import history
from .buddy import MORE, longer, unseen
from .i18n import _
from .orb import Orb
from .settings import problems
from .widgets import Timeline, box, button, icon_button, keycaps, label

EXAMPLES = {
    "en": [
        ("web-browser-symbolic", "Open the browser and find a table for two tonight"),
        ("utilities-terminal-symbolic", "Go to the terminal and dictate a prompt for the agent"),
        ("view-dual-symbolic", "Put the browser on the left and the notes on the right"),
        ("mail-unread-symbolic", "Write Anna that I am ten minutes late"),
    ],
    "de": [
        ("web-browser-symbolic", "Öffne den Browser und such einen Tisch für zwei heute Abend"),
        ("utilities-terminal-symbolic", "Geh ins Terminal und diktier dem Agenten einen Prompt"),
        ("view-dual-symbolic", "Leg den Browser nach links und die Notizen nach rechts"),
        ("mail-unread-symbolic", "Schreib Anna, dass ich zehn Minuten später komme"),
    ],
}
STAGES = {
    "microphone": _("Checking your microphone. Say something."),
    "screens": _("Connecting your screens"),
    "connect": _("Almost there"),
}
ERRORS = {
    "key": (_("OpenAI does not accept the key"), _("Check the key in Preferences → Account.")),
    "quota": (_("The limit of your OpenAI account is reached"), _("Raise it at platform.openai.com or wait a moment.")),
    "microphone": (_("No sound from the microphone"), _("Check that it is switched on or choose another one in Preferences.")),
    "screens": (_("The screens could not be shared"), _("Try again, or let GNOME ask for the screens in Preferences.")),
    "refused": (_("Access was not granted"), _("Buddy needs the screen, the pointer and the keyboard to help you.")),
    "browser": (_("A browser component is missing"), _("Install Google Chrome. Buddy uses it invisibly for sound and picture.")),
    "codex": (_("The ChatGPT plan does not answer"), _("Sign in with “codex login”, or choose the OpenAI API in Preferences.")),
    "crowded": (_("ChatGPT takes no more requests right now"), _("Wait a minute and start again. Other programs that use your plan count too.")),
    "network": (_("No connection to OpenAI"), _("Check your internet connection and try again.")),
    "busy": (_("A session is already running"), _("Stop it first, perhaps in a terminal.")),
    "keyboard": (_("More than one keyboard layout is set"), _("Keep a single layout in the GNOME settings, so that typed text comes out right.")),
    "desktop": (_("This is not a GNOME desktop"), _("Buddy controls GNOME on Wayland.")),
    "unknown": (_("The session ended unexpectedly"), _("Please try again.")),
}


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


class Window(Adw.ApplicationWindow):
    def __init__(self, app, buddy, settings):
        super().__init__(application=app, title="Buddy", default_width=860, default_height=720)
        self.set_size_request(360, 480)
        self.buddy, self.settings = buddy, settings
        self.toasts = Adw.ToastOverlay()
        self.pages = Adw.ViewStack(vexpand=True)
        self.pages.add_titled_with_icon(self.build_buddy(), "buddy", _("Buddy"), "audio-input-microphone-symbolic")
        self.pages.add_titled_with_icon(self.build_history(), "history", _("History"), "document-open-recent-symbolic")
        self.pages.connect("notify::visible-child-name", lambda *_: self.refill_history())

        menu = Gio.Menu()
        menu.append(_("Preferences"), "app.preferences")
        menu.append(_("Models and Providers"), "app.models")
        menu.append(_("What Buddy sees and decides"), "app.details")
        menu.append(_("Show introduction"), "app.welcome")
        menu.append(_("Keyboard Shortcuts"), "app.shortcuts")
        menu.append(_("About Buddy"), "app.about")
        more = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True, tooltip_text=_("Main Menu"))
        header = Adw.HeaderBar(title_widget=Adw.ViewSwitcher(stack=self.pages, policy=Adw.ViewSwitcherPolicy.WIDE))
        header.pack_end(more)
        switcher = Adw.ViewSwitcherBar(stack=self.pages)
        view = Adw.ToolbarView(content=self.pages)
        view.add_top_bar(header)
        view.add_bottom_bar(switcher)
        self.root = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=300)
        self.root.add_named(view, "main")
        self.toasts.set_child(self.root)
        self.set_content(self.toasts)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 520sp"))
        narrow.add_setter(header, "title-widget", Adw.WindowTitle(title="Buddy"))
        narrow.add_setter(switcher, "reveal", True)
        narrow.add_setter(self.examples, "min-children-per-line", 1)
        narrow.add_setter(self.examples, "max-children-per-line", 1)
        self.add_breakpoint(narrow)

        buddy.connect("changed", lambda *_: self.refresh())
        buddy.connect("level", lambda _p, level: self.orb.set_level(level))
        buddy.connect("click", lambda *_: self.orb.ripple())
        buddy.connect("item", self.on_item)
        buddy.connect("refused", self.on_refused)
        buddy.connect("ended", self.on_ended)
        self.ticking = 0
        self.problem = None
        self.drawn = False
        self.refresh()

    # Buddy page -------------------------------------------------------------
    def build_buddy(self):
        self.orb = Orb(230)
        self.orb_button = Gtk.Button(child=self.orb, halign=Gtk.Align.CENTER, tooltip_text=_("Start or stop"))
        self.orb_button.add_css_class("buddy-orb")
        self.orb_button.update_property([Gtk.AccessibleProperty.LABEL], [_("Start or stop")])
        self.orb_button.connect("clicked", lambda *_: self.buddy.toggle())
        self.title = label("", "buddy-title", justify=Gtk.Justification.CENTER)
        self.subtitle = label("", "dim-label", justify=Gtk.Justification.CENTER, max_width_chars=52)

        self.banner = Adw.Banner(button_label=_("Fix"))
        self.banner.connect("button-clicked", lambda *_: self.fix())

        # Before a session
        self.start = button(_("Start"), self.buddy.toggle, "pill", "suggested-action", "buddy-start", halign=Gtk.Align.CENTER)
        self.keys = Adw.Bin(halign=Gtk.Align.CENTER)
        self.chips = Adw.WrapBox(align=0.5, child_spacing=8, line_spacing=8, halign=Gtk.Align.CENTER)
        self.examples = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=2,
            min_children_per_line=2, column_spacing=12, row_spacing=12, margin_top=10,
        )
        self.shared = label("", "caption", "dim-label", justify=Gtk.Justification.CENTER, max_width_chars=70)
        self.idle = box(
            self.start, self.keys, self.chips,
            label(_("Just say it, for example"), "heading", "dim-label", margin_top=16),
            self.examples, self.shared,
            vertical=True, spacing=16,
        )

        # During a session
        self.state = label("", "buddy-state", wrap=False)
        self.clock = label("", "buddy-clock", "numeric", "dim-label", wrap=False)
        self.timeline = Timeline()
        self.question_text = label("", "heading", xalign=0, hexpand=True)
        self.yes = button(_("Yes"), lambda: self.buddy.say(self.word(True)), "suggested-action", "pill")
        self.no = button(_("No"), lambda: self.buddy.say(self.word(False)), "pill")
        self.answers = box(self.yes, self.no, spacing=10)
        card = box(self.question_text, self.answers, spacing=12, margin_start=14, margin_end=14)
        card.add_css_class("buddy-question")
        self.question = Gtk.Revealer(
            child=Adw.Clamp(child=card, maximum_size=640), transition_type=Gtk.RevealerTransitionType.SLIDE_UP
        )
        self.ends = label("", "heading", "numeric", xalign=0, hexpand=True)
        more = [button(longer(s), lambda s=s: self.buddy.extend(s), "pill") for s in MORE]
        time_card = box(self.ends, *more, spacing=10, margin_start=14, margin_end=14)
        time_card.add_css_class("buddy-question")
        self.ending = Gtk.Revealer(
            child=Adw.Clamp(child=time_card, maximum_size=640), transition_type=Gtk.RevealerTransitionType.SLIDE_UP
        )
        self.status = box(self.state, self.clock, spacing=8, halign=Gtk.Align.CENTER, margin_bottom=8)
        self.unseen = label(
            "", "caption", "dim-label", justify=Gtk.Justification.CENTER, max_width_chars=70, margin_bottom=8
        )

        self.middle = Gtk.Stack(vhomogeneous=False, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.middle.add_named(self.idle, "idle")
        self.middle.add_named(self.timeline, "live")
        self.slot = Adw.Bin(child=self.orb_button)
        self.top = Adw.Bin()
        column = box(
            self.slot, self.title, self.subtitle, self.middle,
            vertical=True, spacing=10, margin_top=6, margin_bottom=28, margin_start=18, margin_end=18,
        )
        self.scroll = Gtk.ScrolledWindow(
            child=Adw.Clamp(child=column, maximum_size=640), hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True
        )
        edge = self.scroll.get_vadjustment()
        self.follow = True
        edge.connect("value-changed", self.on_scrolled)
        edge.connect("changed", lambda a: self.follow and self.buddy.busy and a.set_value(a.get_upper()))

        self.entry = Gtk.Entry(placeholder_text=_("Type instead of speaking"), hexpand=True)
        self.entry.connect("activate", self.on_entry)
        self.mic = Gtk.ToggleButton(icon_name="audio-input-microphone-symbolic", tooltip_text=_("Mute the microphone"))
        self.mic.add_css_class("circular")
        self.mic.connect("toggled", self.on_mic)
        stop = button(_("Stop"), self.buddy.stop, "destructive-action", "pill")
        self.mic.set_valign(Gtk.Align.CENTER)
        self.entry.set_valign(Gtk.Align.CENTER)
        stop.set_valign(Gtk.Align.CENTER)
        bar = box(self.mic, self.entry, stop, spacing=10)
        bar.add_css_class("buddy-bar")
        self.controls = Gtk.Revealer(child=Adw.Clamp(child=bar, maximum_size=640), transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        return box(self.banner, self.top, self.status, self.unseen, self.scroll, self.ending, self.question, self.controls, vertical=True)

    def on_scrolled(self, edge):
        self.follow = edge.get_value() >= edge.get_upper() - edge.get_page_size() - 60

    def word(self, yes):
        return {"de": ("Nein", "Ja"), "en": ("No", "Yes")}[self.settings["language"]][yes]

    def on_entry(self, entry):
        self.buddy.say(entry.get_text())
        entry.set_text("")

    def on_mic(self, toggle):
        if toggle.get_active() != self.buddy.muted:
            self.buddy.mute(toggle.get_active())

    def chip(self, icon, text):
        content = box(Gtk.Image(icon_name=icon, pixel_size=14), label(text, wrap=False), spacing=6)
        chip = Gtk.Button(child=content, action_name="app.preferences")
        chip.add_css_class("pill")
        chip.add_css_class("buddy-chip")
        return chip

    def refill_idle(self):
        s = self.settings
        self.keys.set_child(keycaps(s["shortcut"]) if s["shortcut"] else None)
        self.chips.remove_all()
        minutes = _("{n} minutes").format(n=s["seconds"] // 60) if s["seconds"] else _("Until stopped")
        for icon, text in (
            ("user-available-symbolic", _("Answers as text") if s["provider"] == "silent" else _("Answers with a voice")),
            ("system-run-symbolic", _("ChatGPT plan") if s["planner"] == "codex" else _("OpenAI API")),
            ("video-display-symbolic", _("Asks for screens") if s["pick"] else _("All screens")),
            ("alarm-symbolic", minutes),
        ):
            self.chips.append(self.chip(icon, text))
        if s["debug"]:
            self.chips.append(self.chip("media-record-symbolic", _("Debug mode saves everything")))
        self.examples.remove_all()
        for icon, text in EXAMPLES[s["language"]]:
            quoted = f"„{text}“" if s["language"] == "de" else f"“{text}”"
            card = box(Gtk.Image(icon_name=icon), label(quoted, xalign=0, hexpand=True), spacing=12)
            card.add_css_class("card")
            card.add_css_class("buddy-example")
            self.examples.append(Gtk.FlowBoxChild(child=card, focusable=False))
        what = _("the screens you choose") if s["pick"] else _("all your screens")
        self.shared.set_text(
            _("During a session your microphone and {screens} go to OpenAI, and Buddy uses your pointer and keyboard. Close anything private first.").format(screens=what)
        )
        found = [] if self.buddy.demo else problems()
        if found:
            self.banner.set_title(ERRORS[found[0]][0])
        self.problem = found[0] if found else None
        self.banner.set_revealed(bool(found))

    def fix(self):
        if self.problem == "browser":
            Gtk.UriLauncher(uri="https://www.google.com/chrome/").launch(self, None, None)
        elif self.problem == "keyboard":
            Gio.Subprocess.new(["gnome-control-center", "keyboard"], Gio.SubprocessFlags.NONE)
        else:
            self.explain(self.problem)

    def refresh(self):
        buddy = self.buddy
        busy = buddy.busy
        page = "live" if busy else "idle"
        if self.middle.get_visible_child_name() != page or not self.drawn:
            self.drawn = True
            self.follow = True
            self.middle.set_visible_child_name(page)
            if busy:
                self.timeline.fill(buddy.items)
                self.pages.set_visible_child_name("buddy")
        if not busy:
            self.refill_idle()
        self.controls.set_reveal_child(buddy.state == "live")
        size = 130 if busy else 230
        if self.orb.size != size:
            self.orb.size = size
            # During a session the orb stays in sight while the timeline scrolls.
            old, new = (self.slot, self.top) if busy else (self.top, self.slot)
            old.set_child(None)
            new.set_child(self.orb_button)
            self.orb.queue_resize()
        mood = (
            "idle" if not busy
            else "starting" if buddy.state != "live"
            else "asking" if buddy.question
            else "muted" if buddy.muted
            else buddy.mood
        )
        self.orb.set_mood(mood)
        self.status.set_visible(buddy.state == "live")
        self.unseen.set_text(unseen(buddy.missing))
        self.unseen.set_visible(buddy.state == "live" and bool(buddy.missing))
        if not busy:
            self.orb.set_level(0)
        self.title.set_visible(not busy or buddy.state != "live" or not buddy.items)
        self.subtitle.set_visible(self.title.get_visible())
        self.title.set_text(
            _("What can I do for you?") if not busy
            else _("Stopping") if buddy.state == "ending"
            else _("Getting ready") if buddy.state == "starting"
            else _("I'm listening")
        )
        self.subtitle.set_text(
            _("Speak naturally. Buddy clicks and types while you are still talking.") if not busy
            else STAGES.get(buddy.stage, "") if buddy.state == "starting"
            else _("Say what you need. “Stop” ends the session.") if buddy.state == "live"
            else ""
        )
        words = {
            "asking": _("Waiting for your answer"), "muted": _("Microphone muted"),
            "acting": _("Working"), "listening": _("Listening"), "starting": "",
        }
        self.state.set_text(
            _("I can't hear you. Is the microphone on?") if buddy.silent and mood == "listening" else words.get(mood, "")
        )
        if self.mic.get_active() != buddy.muted:
            self.mic.set_active(buddy.muted)
        self.mic.set_icon_name("microphone-disabled-symbolic" if buddy.muted else "audio-input-microphone-symbolic")
        lock = buddy.question and buddy.question.get("lock")
        if lock:
            self.question_text.set_text({
                "deletes": _("May I delete this?"),
                "approves": _("May I confirm this?"), "buys": _("May I buy this?"),
            }.get(lock, _("May I do this?")))
        self.question.set_reveal_child(bool(lock))
        self.ending.set_reveal_child(buddy.soon)
        if busy and not self.ticking:
            self.ticking = GLib.timeout_add(500, self.tick)
            self.tick()

    def tick(self):
        buddy = self.buddy
        if not buddy.busy:
            self.ticking = 0
            self.clock.set_text("")
            return False
        if buddy.live_at:
            text = clock(buddy.elapsed)
            if buddy.soon:
                self.ends.set_text(_("The session ends in {time}.").format(time=clock(buddy.left)))
                text = _("{time} left").format(time=clock(buddy.left))
            self.clock.set_text(f"{text} · ≈ ${buddy.cost:.2f}")
        return True

    def on_item(self, buddy, index):
        self.timeline.update(index, buddy.items[index])

    def on_refused(self, _buddy, text):
        """Given back because Buddy was using the pointer and keyboard at that moment."""
        if self.buddy.origin != "window":
            return
        if text not in (self.word(True), self.word(False)) and not self.entry.get_text():
            self.entry.set_text(text)
        self.toast(_("Buddy was just clicking or typing. Please do that again."))

    def on_ended(self, buddy, reason, detail):
        if reason and reason != "timeout":
            return self.explain(reason, detail)
        text = (
            _("Time is up. The session has ended.") if reason == "timeout"
            else _("Stopped. Microphone and screens are no longer shared.")
        )
        if not buddy.record or not buddy.items:
            return self.toast(text)
        folder = buddy.record
        self.toast(text, _("Go through it"), lambda: self.open_report(folder))

    def toast(self, text, more="", action=None):
        toast = Adw.Toast(title=text, timeout=12 if action else 4, button_label=more or None)
        if action:
            toast.connect("button-clicked", lambda *_: action())
        self.toasts.add_toast(toast)

    def explain(self, code, detail=""):
        title, body = ERRORS.get(code, ERRORS["unknown"])
        if detail and code == "unknown":
            body += "\n\n" + detail
        dialog = Adw.AlertDialog(heading=title, body=body)
        dialog.add_response("close", _("Close"))
        if code in ("key", "microphone", "screens", "codex"):
            dialog.add_response("preferences", _("Preferences"))
            dialog.set_response_appearance("preferences", Adw.ResponseAppearance.SUGGESTED)
            dialog.connect("response::preferences", lambda *_: self.activate_action("app.preferences", None))
        dialog.present(self)

    # History page -----------------------------------------------------------
    def build_history(self):
        self.sessions = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        self.sessions.add_css_class("boxed-list")
        page = Gtk.ScrolledWindow(
            child=Adw.Clamp(child=self.sessions, maximum_size=640, margin_top=24, margin_bottom=24, margin_start=16, margin_end=16),
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        empty = Adw.StatusPage(
            icon_name="document-open-recent-symbolic", title=_("Nothing here yet"),
            description=_("Your sessions appear here. They stay on this computer."),
        )
        self.past = Gtk.Stack()
        self.past.add_named(empty, "empty")
        self.past.add_named(page, "list")
        return self.past

    def refill_history(self):
        if self.pages.get_visible_child_name() != "history":
            return
        records = history.load()
        self.sessions.remove_all()
        for record in records:
            said = next((i["text"] for i in record["items"] if i["kind"] == "user"), _("No words"))
            when = datetime.fromtimestamp(record["began"])
            day = _("Today") if when.date() == datetime.now().date() else when.strftime("%x")
            acts = sum(i["kind"] == "act" for i in record["items"])
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(said.strip()), title_lines=1, activatable=True,
                subtitle=f"{day}, {when:%H:%M} · {clock(record['seconds'])} · " + _("{n} actions").format(n=acts),
            )
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", lambda _row, r=record: self.open_session(r))
            self.sessions.append(row)
        self.past.set_visible_child_name("list" if records else "empty")

    def open_report(self, folder):
        try:
            path = report.build(folder)
        except (OSError, ValueError):
            return self.toast(_("The log of this session is no longer there."))
        Gtk.FileLauncher(file=Gio.File.new_for_path(str(path))).launch(self, None, None)

    def open_session(self, record):
        timeline = Timeline()
        timeline.set_valign(Gtk.Align.START)
        timeline.fill(record["items"])
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            child=Adw.Clamp(child=timeline, margin_top=12, margin_bottom=24, margin_start=16, margin_end=16),
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        ))
        when = time.strftime("%x %H:%M", time.localtime(record["began"]))
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title=when, subtitle=f"{clock(record['seconds'])} · ≈ ${record.get('cost', 0):.2f}"))
        view.add_top_bar(header)
        if record.get("record"):
            folder = Path(record["record"])
            header.pack_start(button(_("Go through it"), lambda: self.open_report(folder)))
        Adw.Dialog(child=view, title=when, content_width=560, content_height=640).present(self)

"""The introduction: what it is, what it shares, the key, the microphone, the shortcut."""

from gi.repository import Adw, Gtk

from . import secrets
from .i18n import _
from .orb import Orb
from .settings import codex_ready, microphones
from .widgets import LevelMeter, background, box, button, choice_row, icon_button, keycaps, label


class Welcome(Gtk.Box):
    def __init__(self, window, done):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window, self.settings, self.done = window, window.settings, done
        self.carousel = Adw.Carousel(interactive=False, vexpand=True, hexpand=True, spacing=40)
        self.steps = [self.hello(), self.sharing(), self.account(), self.sound(), self.ready()]
        for step in self.steps:
            self.carousel.append(step)
        self.at = 0
        self.back = icon_button("go-previous-symbolic", _("Back"), lambda: self.go(-1), "flat", "circular")
        self.next = button(_("Continue"), lambda: self.go(1), "pill", "suggested-action")
        self.dots = box(spacing=7, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, hexpand=True)
        for _step in self.steps:
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("step-dot")
            self.dots.append(dot)
        header = Adw.HeaderBar(show_title=False)
        header.add_css_class("flat")
        bar = box(self.back, self.dots, self.next, margin_start=18, margin_end=18, margin_top=10, margin_bottom=18)
        self.append(header)
        self.append(self.carousel)
        self.append(Adw.Clamp(child=bar, maximum_size=620))
        self.show_step()

    def page(self, title, text, *children, top=None):
        column = box(vertical=True, spacing=14, valign=Gtk.Align.CENTER, margin_start=20, margin_end=20, margin_bottom=12)
        if top:
            column.append(top)
        column.append(label(title, "buddy-title", justify=Gtk.Justification.CENTER))
        column.append(label(text, "dim-label", justify=Gtk.Justification.CENTER, max_width_chars=56))
        for child in children:
            column.append(child)
        scroll = Gtk.ScrolledWindow(
            child=Adw.Clamp(child=column, maximum_size=540), hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True
        )
        return scroll

    @staticmethod
    def rows(*rows):
        group = Adw.PreferencesGroup(margin_top=10)
        for icon, title, text in rows:
            row = Adw.ActionRow(title=title, subtitle=text)
            row.add_prefix(Gtk.Image(icon_name=icon, pixel_size=20, margin_start=4, margin_end=6))
            group.add(row)
        return group

    def hello(self):
        orb = Orb(240)
        orb.set_mood("listening")
        return self.page(
            _("Your desktop, hands-free"),
            _("Say what you need. Buddy sees your screen, clicks and types for you, and starts while you are still talking."),
            top=orb,
        )

    def sharing(self):
        return self.page(
            _("You stay in control"),
            _("Good to know before the first session."),
            self.rows(
                ("video-display-symbolic", _("Only during a session"),
                 _("Your microphone and the shared screens go to OpenAI while a session runs, and at no other time.")),
                ("dialog-question-symbolic", _("Asks before it matters"),
                 _("It asks before a step that it recognizes as sending to other people or deleting. It can miss one.")),
                ("process-stop-symbolic", _("Stops at once"),
                 _("Say “stop”, press the shortcut again or use the button. It is told never to type passwords or buy anything.")),
                ("dialog-warning-symbolic", _("It can be wrong"),
                 _("Buddy can misunderstand you or the screen. Watch it, and close private windows first.")),
            ),
        )

    def account(self):
        self.key = Adw.PasswordEntryRow(title=_("OpenAI API key"))
        self.key.set_show_apply_button(True)
        self.key.connect("apply", lambda *_: self.check_key())
        self.key_state = Adw.ActionRow(title=_("Speech recognition"), subtitle=_("Needs a key. About $0.02 per minute."))
        self.key_icon = Gtk.Image(icon_name="dialog-password-symbolic")
        self.key_state.add_prefix(self.key_icon)
        self.key_state.add_suffix(Gtk.LinkButton(uri="https://platform.openai.com/api-keys", label=_("Get a key"), valign=Gtk.Align.CENTER))
        self.plan = Adw.ActionRow(title=_("Planning"), subtitle=_("Looking for your ChatGPT plan …"))
        self.plan.add_prefix(Gtk.Image(icon_name="system-run-symbolic"))
        group = Adw.PreferencesGroup(margin_top=10)
        for row in (self.key_state, self.key, self.plan):
            group.add(row)
        value, source = secrets.key()
        if value:
            self.known(source)
        if not self.window.buddy.demo:
            background(codex_ready, self.found_plan)
        return self.page(
            _("Connect OpenAI"),
            _("Your key goes into the GNOME keyring. You pay OpenAI directly, there is no account with us."),
            group,
        )

    def known(self, source):
        self.key_icon.set_from_icon_name("emblem-ok-symbolic")
        self.key_state.set_subtitle(
            _("The key of the terminal version is used.") if source == "file"
            else _("A key from the environment is used.") if source == "environment"
            else _("Your key is stored. About $0.02 per minute.")
        )

    def check_key(self):
        value = self.key.get_text().strip()
        if not value:
            return
        self.key_state.set_subtitle(_("Checking …"))

        def checked(result):
            if result == "ok" and secrets.save(value):
                self.key.set_text("")
                self.known("keyring")
            else:
                self.key_icon.set_from_icon_name("dialog-warning-symbolic")
                self.key_state.set_subtitle({
                    "refused": _("OpenAI does not accept this key."),
                    "network": _("OpenAI could not be reached. Try again."),
                }.get(result, _("The keyring is locked or missing, so the key was not stored.")))

        background(lambda: secrets.verify(value), checked)

    def found_plan(self, found):
        if self.settings["welcomed"]:
            chosen = self.settings["planner"] == "codex"
        else:
            chosen = found
            self.settings.put("planner", "codex" if found else "api")
        self.plan.set_subtitle(
            _("Your ChatGPT plan does the thinking, at no extra cost.") if found and chosen
            else _("Uses your key, about $0.30 per minute. With a ChatGPT plan, install Codex and run “codex login” to save this.")
        )

    def sound(self):
        meter = LevelMeter(self.settings["microphone"] and next(
            (n for n, d in microphones() if d == self.settings["microphone"]), ""))
        row = Adw.ActionRow(title=_("Say something"), subtitle=_("The bar should move."))
        row.add_prefix(Gtk.Image(icon_name="audio-input-microphone-symbolic"))
        row.add_suffix(meter)
        meter.set_size_request(180, -1)
        meter.heard = lambda: row.set_subtitle(_("I can hear you."))
        group = Adw.PreferencesGroup(margin_top=10)
        group.add(microphone_row(self.settings, meter))
        group.add(row)
        group.add(language_row(self.settings))
        return self.page(_("Can I hear you?"), _("This test stays on your computer."), group)

    def ready(self):
        self.orb = Orb(170)
        self.overlay = self.rows()
        self.keys = Adw.Bin(margin_top=8)
        self.keys.set_child(keycaps(self.settings["shortcut"]))
        self.hint = label("", "caption", "dim-label", justify=Gtk.Justification.CENTER, max_width_chars=60)
        return self.page(
            _("Ready for take-off"),
            _("Press these keys anywhere to start, and again to stop."),
            self.keys, self.hint, top=self.orb,
        )

    def go(self, way):
        self.at += way
        if self.at >= len(self.steps):
            self.settings.put("welcomed", True)
            return self.done()
        self.carousel.scroll_to(self.steps[self.at], True)
        self.show_step()

    def show_step(self):
        self.back.set_sensitive(self.at > 0)
        self.next.set_label(_("Let's go") if self.at == len(self.steps) - 1 else _("Continue"))
        for index, dot in enumerate(self.dots):
            (dot.add_css_class if index == self.at else dot.remove_css_class)("on")
        self.keys.set_child(keycaps(self.settings["shortcut"]))
        self.hint.set_text(self.window.get_application().overlay_hint())


def combo(settings, name, title, choices, subtitle="", changed=None):
    """A choice between values, stored under name."""
    row = choice_row(title, [text for _value, text in choices], subtitle)
    values = [value for value, _text in choices]
    if settings[name] in values:
        row.set_selected(values.index(settings[name]))

    def store(*_args):
        settings.put(name, values[row.get_selected()])
        if changed:
            changed(values[row.get_selected()])

    row.connect("notify::selected", store)
    return row


def microphone_row(settings, meter=None):
    found = microphones()
    names = {description: name for name, description in found}
    choices = [("", _("System default")), *((d, d) for _n, d in found)]
    row = combo(
        settings, "microphone", _("Microphone"), choices,
        changed=lambda value: meter and meter.use(names.get(value, "")),
    )
    row.set_use_subtitle(True)  # Names of devices can be longer than the row.
    return row


def language_row(settings):
    return combo(
        settings, "language", _("I speak"), [("en", "English"), ("de", "Deutsch")],
        subtitle=_("Technical terms in English are fine"),
    )

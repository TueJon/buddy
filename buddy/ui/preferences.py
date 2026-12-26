"""The preferences dialog."""

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from ..providers import PLANNERS, PLANNING, brain
from ..service import models, rate
from . import history, secrets, shortcut, wake
from .details import values_page
from .i18n import _
from .settings import codex_ready
from .welcome import combo, language_row, microphone_row
from .widgets import background, choice_row, icon_button, keycaps


def switch(settings, name, title, subtitle="", changed=None):
    row = Adw.SwitchRow(title=title, subtitle=subtitle, active=settings[name])

    def store(*_args):
        settings.put(name, row.get_active())
        if changed:
            changed()

    row.connect("notify::active", store)
    return row


class PlannerGroup(Adw.PreferencesGroup):
    """Who decides the next click: the way to it, its model and how much it thinks."""

    WAYS = {"codex": _("ChatGPT plan, through Codex"), "api": _("OpenAI API")}
    THINKS = {
        "none": _("None, fastest"), "low": _("Low"), "medium": _("Medium"), "high": _("High, slow"),
    }

    def __init__(self, settings, changed):
        super().__init__(title=_("Planner"), description=_("Decides clicks and text. Another model or more thinking counts from the next session on."))
        self.settings, self.changed, self.rows = settings, changed, []
        self.ready = ""
        self.way = combo(settings, "planner", _("Runs through"), list(self.WAYS.items()), changed=lambda _v: self.refill())
        self.add(self.way)
        self.refill()

    def refill(self):
        for row in self.rows:
            self.remove(row)
        way, model, effort = brain(self.settings)
        access = PLANNERS[way]
        self.rows = [
            self.choice("models", way, _("Model"), [(m, m) for m in access.models], model),
            self.choice("efforts", way, _("Thinking"), [(e, self.THINKS[e]) for e in access.efforts], effort),
        ]
        for row in self.rows:
            self.add(row)
        self.way.set_subtitle(
            self.ready if way == "codex" else _("About ${cost} per minute with {model}").format(cost="0.30", model=PLANNING))
        self.changed()

    def choice(self, name, way, title, choices, now):
        values = [value for value, _text in choices]
        row = choice_row(title, [text for _value, text in choices])
        row.set_selected(values.index(now))

        def store(*_args):
            self.settings.put(name, {**self.settings[name], way: values[row.get_selected()]})
            self.changed()

        row.connect("notify::selected", store)
        return row

    def signed_in(self, ok):
        self.ready = _("Codex is signed in") if ok else _("Codex is not signed in. Run “codex login” in a terminal.")
        if brain(self.settings)[0] == "codex":
            self.way.set_subtitle(self.ready)


class ModelGroup(Adw.PreferencesGroup):
    """Which model does what with the current choices, straight from the engine."""

    ROLES = {
        "recognition": ("audio-input-microphone-symbolic", _("Hears you")),
        "voice": ("audio-speakers-symbolic", _("Hears you and speaks")),
        "planner": ("input-mouse-symbolic", _("Sees the screen, decides clicks and text")),
        "check": ("object-select-symbolic", _("Checks every sentence again")),
    }

    def __init__(self, settings):
        super().__init__(title=_("Models in use"))
        self.settings, self.rows = settings, []
        self.refresh()

    def refresh(self, *_args):
        for row in self.rows:
            self.remove(row)
        self.rows = []
        for role, model, access in models(self.settings):
            icon, title = self.ROLES[role]
            way = _("OpenAI, through your ChatGPT plan") if access == "codex" else _("OpenAI, through your API key")
            row = Adw.ActionRow(title=title, subtitle=way)
            row.add_prefix(Gtk.Image(icon_name=icon))
            name = Gtk.Label(label=model, selectable=True, valign=Gtk.Align.CENTER)
            name.add_css_class("monospace")
            name.add_css_class("caption")
            row.add_suffix(name)
            self.add(row)
            self.rows.append(row)
        self.set_description(
            _("All of them run at OpenAI, none on this computer. About ${cost} per minute from your API key.").format(
                cost=f"{rate(self.settings):.2f}")
        )


def model_dialog(settings):
    page = Adw.PreferencesPage()
    page.add(ModelGroup(settings))
    view = Adw.ToolbarView(content=page)
    view.add_top_bar(Adw.HeaderBar())
    return Adw.Dialog(child=view, title=_("Models and Providers"), content_width=560, content_height=400)


class Preferences(Adw.PreferencesDialog):
    def __init__(self, app, window):
        super().__init__(title=_("Preferences"), search_enabled=True, content_width=640, content_height=720)
        self.app, self.window, self.settings = app, window, app.settings
        self.models = ModelGroup(self.settings)
        self.add(self.general())
        self.add(self.thinking())
        self.add(self.privacy())
        self.add(values_page(self.settings))
        # Another microphone counts for the wake word too.
        self.connect("closed", lambda *_: (window.refresh(), app.wait_for_word()))

    @staticmethod
    def group(title, *rows, description=""):
        group = Adw.PreferencesGroup(title=title, description=description)
        for row in rows:
            group.add(row)
        return group

    def general(self):
        s = self.settings
        page = Adw.PreferencesPage(title=_("General"), icon_name="preferences-system-symbolic", name="general")
        page.add(self.group(
            _("Conversation"), language_row(s), microphone_row(s),
            combo(s, "provider", _("Answers"), [("silent", _("As text")), ("eager", _("With a voice"))],
                  _("Text never talks over you. The voice costs about $0.05 more per minute."),
                  self.models.refresh),
        ))
        page.add(self.group(
            _("Session"),
            combo(s, "pick", _("Screens"), [(False, _("Share all")), (True, _("Let GNOME ask"))],
                  _("With fewer screens Buddy reads small text better")),
            combo(s, "seconds", _("End after"), [
                (300, _("5 minutes")), (600, _("10 minutes")), (1800, _("30 minutes")), (3600, _("1 hour")),
                (7200, _("2 hours")), (14400, _("4 hours")), (0, _("Until stopped"))],
                  _("Three minutes before the end Buddy offers more time")),
            switch(s, "keys", _("Use the whole keyboard"), _("All keys and combinations, such as Print or Ctrl+C. Off: only a short list")),
            switch(s, "step_aside", _("Step aside"), _("Minimise this window during a session when the floating window is shown")),
        ))
        self.keys = Adw.ActionRow(title=_("Shortcut"), subtitle=_("Works everywhere on the desktop"), activatable=True)
        self.keys.connect("activated", lambda *_: self.capture())
        self.keys_box = Adw.Bin(valign=Gtk.Align.CENTER, child=keycaps(s["shortcut"]))
        self.keys.add_suffix(self.keys_box)
        self.keys.add_suffix(icon_button("edit-clear-symbolic", _("Remove the shortcut"), lambda: self.bind(""), "flat"))
        page.add(self.group(_("Start and stop"), self.keys, *self.word()))
        overlay = switch(s, "overlay", _("Floating window"), self.app.overlay_hint(), self.app.publish)
        messages = switch(s, "messages", _("Grow for messages"), _("Shows answers and warnings in full. Questions always appear."), self.app.publish)
        overlay.bind_property("active", messages, "sensitive", GObject.BindingFlags.SYNC_CREATE)
        glow = switch(s, "glow", _("Glow when Buddy looks"), _("The edge of every screen Buddy gets a picture of lights up for a moment"), self.app.publish)
        page.add(self.group(_("On the desktop"), overlay, messages, glow))
        return page

    def word(self):
        """The wake word: the switch and how easily it answers."""
        s = self.settings
        text = _("Starts a session by voice. The microphone stays on, and until Buddy hears its name the sound never leaves this computer.")
        row = switch(s, "wake", _("Listen for “Hey Buddy”"), text, self.app.set_wake)
        level = combo(s, "wake_level", _("Reacts"), [
            ("careful", _("Only when it is sure")), ("normal", _("Normally")), ("eager", _("Easily"))],
            _("Easily also means that it starts by mistake more often"), lambda _v: self.app.wait_for_word())
        row.bind_property("active", level, "sensitive", GObject.BindingFlags.SYNC_CREATE)

        def checked(ready):
            row.set_sensitive(ready or s["wake"])
            if not ready:
                row.set_subtitle(_("Needs the package python3-onnxruntime"))

        background(wake.ready, checked)
        return row, level

    def thinking(self):
        s = self.settings
        page = Adw.PreferencesPage(title=_("Account"), icon_name="avatar-default-symbolic", name="account")
        self.key = Adw.PasswordEntryRow(title=_("New OpenAI API key"), show_apply_button=True)
        self.key.connect("apply", lambda *_: self.check_key())
        self.key_state = Adw.ActionRow(title="OpenAI")
        self.remove = icon_button("user-trash-symbolic", _("Remove the key from the keyring"), self.forget, "flat")
        self.key_state.add_suffix(self.remove)
        self.show_key()
        page.add(self.group(_("Access"), self.key_state, self.key))

        self.plan = PlannerGroup(s, self.models.refresh)
        background(codex_ready, self.plan.signed_in)
        page.add(self.plan)
        page.add(self.group(
            _("Seeing and hearing"),
            combo(s, "picture", _("Picture of the screens"), [
                ("sharp", _("One sharp picture per screen")), ("overview", _("One small picture of all screens"))],
                _("Sharp pictures need the ChatGPT plan")),
            combo(s, "listener", _("Second listen"), [
                ("check", _("Fast check (recommended)")), ("api", _("Precise, $0.15 per minute")),
                ("codex", _("Precise, ChatGPT plan, slow")), ("off", _("Off"))],
                _("Checks every sentence again for misheard words"), self.models.refresh),
        ))
        page.add(self.models)
        words = Adw.EntryRow(title=_("Terms, separated by commas"), text=", ".join(s["keywords"]), show_apply_button=True)
        words.connect("apply", lambda row: s.put("keywords", [w.strip() for w in row.get_text().split(",") if w.strip()][:100]))
        page.add(self.group(_("Vocabulary"), words, description=_("Helps with names of people, projects and products.")))
        return page

    def privacy(self):
        s = self.settings
        page = Adw.PreferencesPage(title=_("Privacy"), icon_name="security-high-symbolic", name="privacy")
        clear = Adw.ButtonRow(title=_("Clear history"), start_icon_name="user-trash-symbolic")
        clear.add_css_class("destructive-action")
        clear.connect("activated", lambda *_: self.clear())
        page.add(self.group(_("History"), switch(s, "history", _("Keep a history"), _("Words, actions and a technical log, only on this computer")), clear))
        folder = Adw.ActionRow(title=_("Show saved sessions"), activatable=True)
        folder.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
        folder.connect("activated", lambda *_: self.open_recordings())
        page.add(self.group(
            _("Debug mode"),
            switch(s, "debug", _("Save everything"), _("Sound, video, every picture and text sent to the models, every answer and action")),
            folder,
            description=_("Shows exactly why something went wrong. The files are large, stay unencrypted on this computer until you delete them and can contain passwords and other people."),
        ))
        return page

    # Key --------------------------------------------------------------------
    def show_key(self):
        value, source = secrets.key()
        self.remove.set_visible(source == "keyring")
        self.key_state.set_subtitle(
            _("No key yet. Speech recognition needs one.") if not value
            else {"keyring": _("Stored in the GNOME keyring"), "file": _("The key of the terminal version is used."),
                  "environment": _("A key from the environment is used.")}[source]
        )

    def check_key(self):
        value = self.key.get_text().strip()
        self.key_state.set_subtitle(_("Checking …"))

        def checked(result):
            if result == "ok" and secrets.save(value):
                self.key.set_text("")
                return self.show_key()
            self.key_state.set_subtitle({
                "refused": _("OpenAI does not accept this key."), "network": _("OpenAI could not be reached. Try again."),
            }.get(result, _("The keyring is locked or missing, so the key was not stored.")))

        background(lambda: secrets.verify(value), checked)

    def forget(self):
        secrets.forget()
        self.show_key()

    def clear(self):
        ask = Adw.AlertDialog(heading=_("Clear the history?"), body=_("Words, actions and logs of all past sessions are deleted. Sessions with sound or video stay in their folder."))
        ask.add_response("cancel", _("Cancel"))
        ask.add_response("clear", _("Clear"))
        ask.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        ask.connect("response::clear", lambda *_: (history.clear(), self.add_toast(Adw.Toast(title=_("History cleared")))))
        ask.present(self)

    def open_recordings(self):
        path = history.LOGS
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        Gtk.FileLauncher(file=Gio.File.new_for_path(str(path))).launch(self.window, None, None)

    # Shortcut ---------------------------------------------------------------
    def bind(self, accelerator):
        if accelerator and (other := shortcut.taken(accelerator)):
            self.add_toast(Adw.Toast(title=_("“{name}” already uses these keys").format(name=GLib.markup_escape_text(other))))
            return False
        self.settings.put("shortcut", accelerator)
        self.app.bind_shortcut()
        self.keys_box.set_child(keycaps(accelerator))
        return True

    def capture(self):
        page = Adw.StatusPage(
            icon_name="preferences-desktop-keyboard-shortcuts-symbolic", title=_("Press the new keys"),
            description=_("Use Ctrl, Alt or Super with another key. Escape cancels."),
        )
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        dialog = Adw.Dialog(child=view, content_width=420, content_height=320)

        def pressed(_keys, value, _code, state):
            mods = state & Gtk.accelerator_get_default_mod_mask()
            if value == Gdk.KEY_Escape and not mods:
                dialog.close()
            elif mods & ~Gdk.ModifierType.SHIFT_MASK and Gtk.accelerator_valid(value, mods):
                if self.bind(Gtk.accelerator_name(Gdk.keyval_to_lower(value), mods)):
                    dialog.close()
            return True

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", pressed)
        dialog.add_controller(keys)

        def inhibit(on):
            surface = self.window.get_surface()
            surface.inhibit_system_shortcuts(None) if on else surface.restore_system_shortcuts()

        dialog.connect("closed", lambda *_: inhibit(False))
        dialog.present(self)
        inhibit(True)

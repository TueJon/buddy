"""Small pieces that several pages share."""

import subprocess
import threading
from array import array

from gi.repository import Adw, GLib, Gtk, Pango

from .i18n import _


def label(text="", *classes, **props):
    props = {"wrap": True, "wrap_mode": Pango.WrapMode.WORD_CHAR, **props}
    widget = Gtk.Label(label=text, **props)
    for name in classes:
        widget.add_css_class(name)
    return widget


def box(*children, spacing=0, vertical=False, **props):
    way = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
    widget = Gtk.Box(orientation=way, spacing=spacing, **props)
    for child in children:
        widget.append(child)
    return widget


def button(text, action, *classes, **props):
    widget = Gtk.Button(label=text, **props)
    widget.connect("clicked", lambda *_: action())
    for name in classes:
        widget.add_css_class(name)
    return widget


def icon_button(icon, tip, action, *classes):
    widget = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
    widget.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    widget.connect("clicked", lambda *_: action())
    for name in classes:
        widget.add_css_class(name)
    return widget


def keycaps(accelerator):
    """The shortcut as little keys."""
    row = box(spacing=5, halign=Gtk.Align.CENTER)
    ok, key, mods = Gtk.accelerator_parse(accelerator)
    text = Gtk.accelerator_get_label(key, mods) if ok and key else _("No shortcut")
    for part in text.split("+") if ok and key else [text]:
        row.append(label(part, "keycap", wrap=False))
    return row


def choice_row(title, texts, subtitle=""):
    """A row to choose one of the texts. The one of libadwaita cuts every text after 20 characters.

    The title makes room for the chosen text: the row has only one line for it, so wrapping it would hide words.
    """
    row = Adw.ComboRow(title=title, subtitle=subtitle, model=Gtk.StringList.new(texts))

    def chosen(_factory, item):
        item.set_child(label(xalign=1, wrap=False))

    def listed(_factory, item):
        mark = Gtk.Image(icon_name="object-select-symbolic")
        item.set_child(box(label(xalign=0, hexpand=True, max_width_chars=60), mark, spacing=12))
        row.connect("notify::selected", lambda *_: tick(item))

    def tick(item):
        if item.get_child():
            item.get_child().get_last_child().set_opacity(item.get_position() == row.get_selected())

    def fill(_factory, item):
        item.get_child().get_first_child().set_text(item.get_item().get_string())
        tick(item)

    now, options = Gtk.SignalListItemFactory(), Gtk.SignalListItemFactory()
    now.connect("setup", chosen)
    now.connect("bind", lambda _factory, item: item.get_child().set_text(item.get_item().get_string()))
    options.connect("setup", listed)
    options.connect("bind", fill)
    row.set_factory(now)
    row.set_list_factory(options)
    return row


def background(work, done):
    """Run work in a thread and hand its result to done on the main loop."""

    def run():
        result = work()
        GLib.idle_add(lambda: done(result) and False)

    threading.Thread(target=run, daemon=True).start()


def outcome(state):
    """How an input ended when it did not simply run."""
    return {"blocked": _("held back"), "cancelled": _("stopped"), "corrected": _("corrected")}.get(state, state or "")


def plain(text):
    """Only the words, to compare what two recognizers heard."""
    return " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


class LevelMeter(Gtk.LevelBar):
    """The microphone, only opened while the meter is on the screen. Nothing is stored."""

    def __init__(self, source=""):
        super().__init__(min_value=0, max_value=1, hexpand=True, valign=Gtk.Align.CENTER)
        self.source, self.recorder = source, None
        self.heard = lambda: None
        self.connect("map", lambda *_: self.start())
        self.connect("unmap", lambda *_: self.stop())

    def use(self, source):
        self.source = source
        if self.get_mapped():
            self.start()

    def start(self):
        self.stop()
        command = ["parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50",
                   "--property=application.name=Buddy"]
        if self.source:
            command.append("--device=" + self.source)
        try:
            self.recorder = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return
        threading.Thread(target=self.read, args=(self.recorder,), daemon=True).start()

    def read(self, recorder):
        while chunk := recorder.stdout.read(1600):
            samples = array("h", chunk[: len(chunk) & ~1])
            peak = max(map(abs, samples), default=0) / 32768
            GLib.idle_add(self.show_level, recorder, min(1.0, peak**0.5))
        recorder.wait()

    def show_level(self, recorder, value):
        if recorder is self.recorder:
            self.set_value(value)
            if value > 0.3:
                self.heard()
        return False

    def stop(self):
        if self.recorder:
            self.recorder.terminate()
            self.recorder = None
        self.set_value(0)


class Timeline(Gtk.ListBox):
    """What was said and done, in order."""

    def __init__(self):
        super().__init__(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.END)
        self.add_css_class("timeline")

    def fill(self, items):
        self.remove_all()
        for item in items:
            self.append(self.row(item))

    def update(self, index, item):
        row = self.get_row_at_index(index)
        if row:
            row.set_child(self.content(item))
        else:
            self.append(self.row(item))

    def row(self, item):
        return Gtk.ListBoxRow(child=self.content(item), activatable=False, focusable=False)

    @staticmethod
    def content(item):
        kind = item["kind"]
        if kind == "act":
            state = item.get("state")
            image = Gtk.Image(icon_name=item.get("icon") or "input-mouse-symbolic", valign=Gtk.Align.CENTER)
            image.add_css_class("act-icon")
            title = label(item["text"], "body", xalign=0)
            words = box(title, vertical=True, valign=Gtk.Align.CENTER, hexpand=True)
            detail = item.get("detail") or ""
            if state:
                detail = f"{detail} · {outcome(state)}" if detail else outcome(state)
            if detail and detail != item["text"]:
                words.append(label(detail, "caption", "dim-label", xalign=0, lines=2, ellipsize=Pango.EllipsizeMode.END))
            row = box(image, words, spacing=11, margin_start=4)
            row.add_css_class("act")
            if state:
                row.add_css_class("off")
            return row
        mine = kind == "user"
        bubble = label(item["text"].strip(), "bubble", kind, xalign=0, selectable=True, max_width_chars=46)
        side = Gtk.Align.END if mine else Gtk.Align.START
        column = box(bubble, vertical=True, spacing=3, halign=side)
        heard = item.get("understood")
        if heard and plain(heard) not in plain(item["text"]):
            column.append(label(_("Understood: {words}").format(words=heard.strip()), "caption", "dim-label", xalign=1))
        return column

"""What Buddy sees and decides, live: every question to the planner and all values it works with."""

import statistics
import time
from pathlib import Path

from gi.repository import Adw, GLib, Gtk

from ..tuning import FREE, KNOBS, TABLE, chosen, lowest
from .i18n import _
from .widgets import box, label

GROUPS = {
    "plan": _("When the planner is asked"),
    "hear": _("Listening"),
    "input": _("After an input"),
    "aim": _("Aiming at the right spot"),
    "model": _("Models and pictures"),
}
SHOWN = 40


def values_page(settings):
    """All values, those of the page with a field to change them for this computer."""
    page = Adw.PreferencesPage(title=_("Values"), icon_name="preferences-other-symbolic", name="values")
    rows = {}

    def show(knob, row):
        normal = _("normally {value}").format(value=f"{knob.value:g} {knob.unit}".strip())
        changed = chosen(settings["tuning"])[knob.name] != knob.value
        row.set_subtitle(" · ".join([knob.name, *([normal] if changed else [])]))

    def store(knob, row):
        changes = {k: v for k, v in settings["tuning"].items() if k != knob.name}
        if row.get_value() != knob.value:
            changes[knob.name] = int(row.get_value())
        settings.put("tuning", changes)
        show(knob, row)

    def reset():
        settings.put("tuning", {})
        for name, row in rows.items():
            row.set_value(KNOBS[name].value)

    now = chosen(settings["tuning"])
    for key, title in GROUPS.items():
        group = Adw.PreferencesGroup(title=title)
        for knob in (k for k in TABLE if k.group == key):
            text = GLib.markup_escape_text(_(knob.what))
            if knob.where in FREE:
                step = 50 if knob.value >= 100 else 1
                row = Adw.SpinRow.new_with_range(lowest(knob), max(1000, knob.value * 10), step)
                row.set_title(text)
                row.set_value(now[knob.name])
                row.connect("notify::value", lambda row, _p, knob=knob: store(knob, row))
                rows[knob.name] = row
                show(knob, row)
            else:
                row = Adw.ActionRow(title=text, subtitle=knob.name)
                row.add_suffix(label(f"{knob.value:g}", "numeric", wrap=False))
            row.add_suffix(label(knob.unit, "dim-label", wrap=False, width_chars=3, xalign=0))
            group.add(row)
        page.add(group)
    again = Adw.PreferencesGroup(description=_("Changes count from the next session on. Values without a field are fixed in the program."))
    row = Adw.ButtonRow(title=_("Back to the normal values"), start_icon_name="edit-undo-symbolic")
    row.connect("activated", lambda *_: reset())
    again.add(row)
    page.add(again)
    return page


class Details(Adw.Window):
    def __init__(self, app):
        super().__init__(title=_("What Buddy sees and decides"), default_width=620, default_height=760)
        self.set_size_request(360, 360)
        self.app, self.buddy = app, app.buddy
        self.numbers = label("", "dim-label", "numeric", justify=Gtk.Justification.CENTER)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        self.list.add_css_class("boxed-list")
        empty = Adw.StatusPage(
            icon_name="system-search-symbolic", title=_("Nothing asked yet"),
            description=_("During a session every question to the planner appears here, with its answer and how long it took."),
        )
        self.calls = Gtk.Stack()
        self.calls.add_named(empty, "empty")
        column = box(self.numbers, self.list, vertical=True, spacing=14, margin_top=14, margin_bottom=24, margin_start=14, margin_end=14)
        self.calls.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(child=column, maximum_size=680), hscrollbar_policy=Gtk.PolicyType.NEVER), "list")
        stack = Adw.ViewStack()
        stack.add_titled_with_icon(self.calls, "planner", _("Planner"), "system-search-symbolic")
        stack.add_titled_with_icon(values_page(app.settings), "values", _("Values"), "preferences-other-symbolic")
        view = Adw.ToolbarView(content=stack)
        view.add_top_bar(Adw.HeaderBar(title_widget=Adw.ViewSwitcher(stack=stack, policy=Adw.ViewSwitcherPolicy.WIDE)))
        self.set_content(view)
        ids = [self.buddy.connect("plan", lambda *_: self.newest()), self.buddy.connect("changed", lambda *_: self.count())]
        self.connect("close-request", lambda *_: [self.buddy.disconnect(i) for i in ids] and False)
        for event in list(self.buddy.plans)[-SHOWN:]:
            self.list.prepend(self.row(event))
        self.count()

    def newest(self):
        self.list.prepend(self.row(self.buddy.plans[-1]))
        if old := self.list.get_row_at_index(SHOWN):
            self.list.remove(old)
        self.count()

    def count(self):
        plans = [p for p in self.buddy.plans if p["e"] == "plan"]
        if not self.buddy.plans:
            self.list.remove_all()
        self.calls.set_visible_child_name("list" if self.buddy.plans else "empty")
        parts = [_("{n} answers").format(n=len(plans))]
        if plans:
            parts.append(_("typically {time} s").format(time=f"{statistics.median(p['ms'] for p in plans) / 1000:.1f}"))
        parts.append(_("{n} faults").format(n=len(self.buddy.plans) - len(plans)))
        if self.buddy.live_at:
            parts.append(f"≈ ${self.buddy.cost:.2f}")
        self.numbers.set_text(" · ".join(parts))

    def row(self, event):
        when = time.strftime("%H:%M:%S", time.localtime(event["at"]))
        if event["e"] == "trouble":
            row = Adw.ActionRow(title=GLib.markup_escape_text(event["text"]), subtitle=when, title_selectable=True)
            row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
            return row
        steps = " → ".join(event["steps"] or [])
        title = event["aim"] or event["say"] or _("Nothing to do yet")
        late = " · " + _("came too late, not used") if event["stale"] else ""
        model = f" · {event['model']}" if event.get("model") else ""
        row = Adw.ExpanderRow(
            title=GLib.markup_escape_text(title), title_lines=2,
            subtitle=GLib.markup_escape_text(f"{when} · {event['ms'] / 1000:.1f} s{model}{late}" + (f"\n{steps}" if steps else "")),
        )
        for name, text in (
            (_("Heard until then"), event["heard"]), (_("Saw"), event["seen"]),
            (_("Steps"), steps), (_("Said"), event["say"]),
        ):
            if text:
                row.add_row(Adw.ActionRow(title=name, subtitle=GLib.markup_escape_text(str(text).strip()), subtitle_selectable=True, css_classes=["property"]))
        if self.buddy.record and self.buddy.options.get("debug"):
            place = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            row.add_row(place)
            row.connect("notify::expanded", lambda row, _p: row.get_expanded() and self.show_pictures(place, event["response"]))
        return row

    def show_pictures(self, place, name):
        """The pictures of this question. They are only kept in the debug mode."""
        if place.get_first_child():
            return
        for path in sorted((Path(self.buddy.record) / "models").glob(f"{name}[.-]*jpg")):
            picture = Gtk.Picture.new_for_filename(str(path))
            picture.set_property("content-fit", Gtk.ContentFit.CONTAIN)
            picture.set_size_request(-1, 220)
            place.append(picture)

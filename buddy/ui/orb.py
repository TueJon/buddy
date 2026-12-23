"""The living centre of the window: it breathes, hears and works."""

import math

import gi

gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk

MOODS = {
    "idle": ("#101f5c", "#3f7bff", "#6a5cff", "#38d0ff"),
    "starting": ("#101f5c", "#5b8cff", "#8f7bff", "#7fd4ff"),
    "listening": ("#0b2a66", "#2f9bff", "#25e0d0", "#6f7bff"),
    "acting": ("#2a1466", "#8b5cff", "#ff5fb0", "#4f8bff"),
    "asking": ("#5a2a08", "#ffb020", "#ff7a45", "#ffd76a"),
    "muted": ("#2b2f38", "#6b7280", "#8a93a3", "#565d6b"),
}


def color(value):
    rgba = Gdk.RGBA()
    rgba.parse(value)
    return [rgba.red, rgba.green, rgba.blue]


PALETTE = {mood: [color(c) for c in colors] for mood, colors in MOODS.items()}


def paint(rgb, alpha=1.0):
    rgba = Gdk.RGBA()
    rgba.red, rgba.green, rgba.blue, rgba.alpha = *rgb, alpha
    return rgba


def circle(x, y, radius):
    rect = Graphene.Rect().init(x - radius, y - radius, 2 * radius, 2 * radius)
    shape = Gsk.RoundedRect()
    shape.init_from_rect(rect, radius)
    return shape, rect


class Orb(Gtk.Widget):
    __gtype_name__ = "BuddyOrb"

    def __init__(self, size=220):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, can_target=False)
        self.size = size
        self.mood = "idle"
        self.level = self.target = 0.0
        self.colors = [list(c) for c in PALETTE["idle"]]
        self.phase = 0.0
        self.last = None
        self.still = False
        self.ripples = []
        self.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
        self.add_tick_callback(self.tick)

    def do_measure(self, orientation, for_size):
        return self.size, self.size, -1, -1

    def set_mood(self, mood):
        self.mood = mood if mood in PALETTE else "idle"
        self.queue_draw()

    def set_level(self, level):
        self.target = level

    def ripple(self):
        self.ripples.append(0.0)

    def tick(self, _widget, clock):
        now = clock.get_frame_time() / 1e6
        step = min(0.05, now - self.last) if self.last else 0.016
        # Half the frames are plenty while nothing happens.
        if self.mood == "idle" and self.last and now - self.last < 0.03:
            return True
        self.last = now
        moving = Gtk.Settings.get_default().get_property("gtk-enable-animations")
        speed = {"idle": 0.35, "starting": 1.6, "acting": 1.5, "muted": 0.1}.get(self.mood, 0.7)
        if moving:
            self.phase += step * (speed + 1.4 * self.level)
        self.level += (self.target - self.level) * min(1, step * (18 if self.target > self.level else 7))
        mix = min(1, step * 5) if moving else 1
        for now_, wanted in zip(self.colors, PALETTE[self.mood], strict=True):
            for i in range(3):
                now_[i] += (wanted[i] - now_[i]) * mix
        self.ripples = [r + step / 0.9 for r in self.ripples if r < 1]
        if moving or self.level > 0.01:
            self.queue_draw()
        return True

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        x, y = width / 2, height / 2
        breath = 1 + 0.018 * math.sin(self.phase * 1.7)
        radius = min(width, height) * 0.33 * breath * (1 + 0.13 * self.level)
        base, one, two, three = self.colors

        # Halo behind the ball, it grows with the voice.
        snapshot.push_blur(radius * 0.42)
        shape, rect = circle(x, y, radius * (1.02 + 0.22 * self.level))
        snapshot.push_rounded_clip(shape)
        snapshot.append_color(paint(one, 0.38 + 0.35 * self.level), rect)
        snapshot.pop()
        snapshot.pop()

        for ripple in self.ripples:
            shape, _rect = circle(x, y, radius * (1 + 0.45 * ripple))
            tint = paint(two, 0.6 * (1 - ripple))
            snapshot.append_border(shape, [2.0] * 4, [tint] * 4)

        ball, rect = circle(x, y, radius)
        snapshot.push_rounded_clip(ball)
        snapshot.append_color(paint(base), rect)
        snapshot.push_blur(radius * 0.36)
        for i, (tint, share) in enumerate(((one, 0.78), (two, 0.62), (three, 0.52))):
            angle = self.phase * (0.9 + 0.35 * i) + i * 2.1
            reach = radius * (0.5 + 0.1 * math.sin(self.phase * 1.3 + i))
            shape, spot = circle(
                x + math.cos(angle) * reach,
                y + math.sin(angle * 1.15) * reach,
                radius * share * (1 + 0.25 * self.level),
            )
            snapshot.push_rounded_clip(shape)
            snapshot.append_color(paint(tint, 0.92), spot)
            snapshot.pop()
        snapshot.pop()
        # Light from above.
        snapshot.push_blur(radius * 0.2)
        shape, spot = circle(x - radius * 0.28, y - radius * 0.5, radius * 0.3)
        snapshot.push_rounded_clip(shape)
        snapshot.append_color(paint([1, 1, 1], 0.42), spot)
        snapshot.pop()
        snapshot.pop()
        snapshot.pop()
        snapshot.append_border(ball, [1.0] * 4, [paint([1, 1, 1], 0.2)] * 4)

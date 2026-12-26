"""Pack selected portal streams into one bounded video and invert pointer positions."""

import math
from dataclasses import dataclass

from .unseen import POINTER, Unseen


@dataclass(frozen=True)
class Tile:
    node: int
    width: int
    height: int
    x: int
    y: int
    w: int
    h: int
    left: int = 0
    top: int = 0

    def rect(self):
        return [self.x, self.y, self.w, self.h]

    def place(self):
        """Where the monitor lies on the desktop, in logical pixels."""
        return [self.left, self.top, self.width, self.height]


def arrange(streams):
    if not 1 <= len(streams) <= 4:
        raise ValueError("Select one to four monitors")
    if all("position" in p for _, p in streams):
        streams = sorted(streams, key=lambda item: item[1]["position"])
    cols = min(2, len(streams))
    rows = (len(streams) + cols - 1) // cols
    cw, ch = 1440 // cols, 900 // rows
    tiles = []
    for i, (node, props) in enumerate(streams):
        width, height = props.get("size", (0, 0))
        if min(width, height) <= 0:
            raise ValueError("Missing monitor dimensions")
        scale = min(cw / width, ch / height)
        w, h = 2 * round(width * scale / 2), 2 * round(height * scale / 2)
        if min(w, h) < 2:
            raise ValueError("Invalid aspect ratio")
        x = i % cols * cw + (cw - w) // 2
        y = max(t.h for t in tiles[:cols]) if i >= cols else 0
        left, top = props.get("position", (0, 0))
        tiles.append(Tile(node, width, height, x, y, w, h, left, top))
    return tiles


def places(state):
    """The area of each monitor on the desktop, from Mutter's ``GetCurrentState``.

    Mutter gives the position but not the size. It follows from the mode, how the monitor is
    turned and, unless the desktop is laid out in physical pixels, the scale. It is None for a
    monitor in one of the small modes that Mutter leaves out of its list.
    """
    _, monitors, logical, about = state
    modes = {
        spec[0]: mode[1:3]
        for spec, options, _ in monitors
        for mode in options
        if mode[6].get("is-current")
    }
    found = []
    for x, y, scale, transform, _, outputs, _ in logical:
        if outputs[0][0] not in modes:
            found.append(None)
            continue
        width, height = modes[outputs[0][0]]
        if transform % 2:  # Turned by 90 or 270 degrees.
            width, height = height, width
        if about.get("layout-mode", 1) == 1:
            width, height = int(width / scale + 0.5), int(height / scale + 0.5)
        found.append((x, y, width, height))
    return found


def locate(tiles, x, y, real=None):
    """The monitor at a position of the video, and the position on it.

    ``real`` has the size of the captured picture of each node. With a scale above 100 % it is larger
    than the monitor in logical pixels, and the compositor counts in pixels of that picture.
    """
    for t in tiles:
        if t.x <= x < t.x + t.w and t.y <= y < t.y + t.h:
            width, height = (real or {}).get(t.node, (t.width, t.height))
            return t.node, (x - t.x) * width / t.w, (y - t.y) * height / t.h
    raise ValueError("Outside shared monitors")


def project(tiles, places, box):
    """The part of a desktop area in the video of each monitor, None where it shows nothing."""
    left, top, width, height = box
    parts = []
    for (x, y, w, h), (px, py, pw, ph) in zip(tiles, places, strict=True):
        x1, y1 = max(left - px, 0), max(top - py, 0)
        x2, y2 = min(left + width - px, pw), min(top + height - py, ph)
        if x1 >= x2 or y1 >= y2:
            parts.append(None)
            continue
        # Outwards to whole pixels, so that no edge stays visible.
        x1, y1 = math.floor(x1 * w / pw), math.floor(y1 * h / ph)
        x2, y2 = math.ceil(x2 * w / pw), math.ceil(y2 * h / ph)
        parts.append([x + x1, y + y1, x2 - x1, y2 - y1])
    return parts


def route(tiles, step):
    """The thirteen points of a drag, in positions of the video.

    Between two monitors it goes the straight way over the desktop. The straight way over the
    video would cross its black margins, or a monitor that has nothing to do with it.
    """
    x, y, x2, y2 = (step[k] for k in ("x", "y", "x2", "y2"))
    straight = [(x + (x2 - x) * i / 12, y + (y2 - y) * i / 12) for i in range(13)]

    def find(a, b):
        return next((t for t in tiles if t.x <= a < t.x + t.w and t.y <= b < t.y + t.h), None)

    def lies(t, a, b):
        return t.left + (a - t.x) * t.width / t.w, t.top + (b - t.y) * t.height / t.h

    start, end = find(x, y), find(x2, y2)
    if not start or not end or start is end:
        return straight
    if (
        max(start.left, end.left) < min(start.left + start.width, end.left + end.width)
        and max(start.top, end.top) < min(start.top + start.height, end.top + end.height)
    ):
        return straight  # Their places are not known, so there is no way over the desktop.
    (ax, ay), (bx, by) = lies(start, x, y), lies(end, x2, y2)
    points = [straight[0]]
    for i in range(1, 12):
        px, py = ax + (bx - ax) * i / 12, ay + (by - ay) * i / 12
        # A point between the monitors moves to the nearest one.
        _, t, px, py = min(
            (
                (math.hypot(a - px, b - py), t, a, b)
                for t in tiles
                for a in [min(max(px, t.left), t.left + t.width - 1)]
                for b in [min(max(py, t.top), t.top + t.height - 1)]
            ),
            key=lambda found: found[0],
        )
        points.append(
            (t.x + (px - t.left) * t.w / t.width, t.y + (py - t.top) * t.h / t.height)
        )
    return [*points, straight[12]]


def check_targets(tiles, steps, missing=()):
    """Refuse positions outside the monitors, and those on a monitor without a picture."""
    for s in steps:
        if "x" not in s:
            continue
        points = [(s["x"], s["y"])]
        if s["kind"] == "drag":
            points = route([*tiles, *missing], s)
        for x, y in points:
            try:
                locate(tiles, x, y)
            except ValueError:
                locate(missing, x, y)
                raise Unseen(POINTER) from None

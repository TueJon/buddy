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


def locate(tiles, x, y):
    for t in tiles:
        if t.x <= x < t.x + t.w and t.y <= y < t.y + t.h:
            return t.node, (x - t.x) * t.width / t.w, (y - t.y) * t.height / t.h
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


def check_targets(tiles, steps, missing=()):
    """Refuse positions outside the monitors, and those on a monitor without a picture."""
    for s in steps:
        if "x" not in s:
            continue
        points = [(s["x"], s["y"])]
        if s["kind"] == "drag":
            dx, dy = s["x2"] - s["x"], s["y2"] - s["y"]
            points += [
                (s["x"] + dx * i / 12, s["y"] + dy * i / 12) for i in range(1, 13)
            ]
        for x, y in points:
            try:
                locate(tiles, x, y)
            except ValueError:
                locate(missing, x, y)
                raise Unseen(POINTER) from None

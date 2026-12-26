"""One picture per monitor: how large it is, whether it is new and what a position in it means."""

import math

FOCUS = 1.0
SIDE = 2 / 3
# A text cursor in logical pixels: at most this wide and at least this high.
CARET = 3, 14
GREY = 0x60


def fit(width, height, logical, focus):
    """The size of the picture of a monitor with ``width`` by ``height`` real pixels.

    The scale of the desktop decides how large text is. So the size follows logical pixels:
    one picture pixel for each on the monitor in focus and two thirds on the others.
    """
    part = min(1, (FOCUS if focus else SIDE) * logical / width)
    return max(2, 2 * round(width * part / 2)), max(2, 2 * round(height * part / 2))


def covering(tile, box, width, height):
    """The part of a desktop area on this monitor, in its real pixels, or None."""
    if not box:
        return None
    x, y, w, h = box
    across, down = width / tile.width, height / tile.height
    x1, y1 = max(0, math.floor((x - tile.left) * across)), max(0, math.floor((y - tile.top) * down))
    x2 = min(width, math.ceil((x + w - tile.left) * across))
    y2 = min(height, math.ceil((y + h - tile.top) * down))
    return (x1, y1, x2, y2) if x1 < x2 and y1 < y2 else None


def paint(pixels, shape, cover):
    """Grey out an area of a raw picture."""
    if not cover:
        return
    width, _, stride = shape
    size = stride // width
    x1, y1, x2, y2 = cover
    row = bytes([GREY]) * ((x2 - x1) * size)
    for start in range(y1 * stride + x1 * size, y2 * stride, stride):
        pixels[start : start + len(row)] = row


def edges(width, height, scale=1):
    """The outermost pixels, where the glow lies. It is no news and no model needs to see it."""
    wide = math.ceil(4 * max(1, scale))
    return (
        (0, 0, width, wide),
        (0, height - wide, width, height),
        (0, wide, wide, height - wide),
        (width - wide, wide, width, height - wide),
    )


def contains(outer, inner):
    return not inner or bool(
        outer
        and outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and outer[2] >= inner[2]
        and outer[3] >= inner[3]
    )


def same(old, new, shape, scale=1):
    """Whether a raw picture still shows what the last one did.

    A blinking text cursor does not count: a planner loses nothing by its other half. It is one
    solid upright line. Anything lower or of another shape, like a new full stop, is a change.
    """
    if old == new:
        return True
    widest, lowest = (part * max(1, scale) for part in CARET)
    width, height, stride = shape
    size = stride // width
    rows = [y for y in range(height) if old[y * stride : (y + 1) * stride] != new[y * stride : (y + 1) * stride]]
    if not lowest <= len(rows) == rows[-1] - rows[0] + 1 <= height // 8:
        return False
    span = None
    for y in rows:
        a, b = (int.from_bytes(p[y * stride : (y + 1) * stride], "big") for p in (old, new))
        apart = a ^ b
        # The first byte of the row is the highest one of the number.
        left = (stride - (apart.bit_length() + 7) // 8) // size
        right = (stride - 1 - ((apart & -apart).bit_length() - 1) // 8) // size
        if right - left >= widest or (left, right) != (span or (left, right)):
            return False
        span = left, right
        cells = (slice(y * stride + x * size, y * stride + (x + 1) * size) for x in range(left, right + 1))
        if any(old[cell] == new[cell] for cell in cells):
            return False
    return True

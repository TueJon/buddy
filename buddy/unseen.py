"""Rules and words for monitors that have no picture yet.

The models get an instruction as well, but the rules here hold whatever a model answers.
What they can not see is the window that a click brings up: a click on a visible icon may
still raise a window on a hidden monitor.
"""

from itertools import pairwise

from .visual import OTHER_NAMES

POINTER = "no picture of this monitor yet, act only on monitors that show one"
KEYBOARD = (
    "one monitor has no picture yet, so the keyboard may reach a hidden window. "
    "Click a visible target first"
)
# These keys work the same whatever window has the keyboard.
MEDIA = {"mute", "volumedown", "volumeup", "playpause", "nexttrack", "previoustrack"}


class Unseen(ValueError):
    """An input would land where Buddy sees nothing."""


def check_keyboard(steps, aimed):
    """Refuse typing until a click has aimed the keyboard at a visible window.

    ``aimed`` says whether an earlier batch did that. Returns whether it holds afterwards.
    """
    for step in steps:
        kind = step["kind"]
        if kind in ("click", "double", "rightclick", "drag"):
            aimed = True
        if kind not in ("type", "erase", "key"):
            continue
        keys = set()
        if kind == "key":
            parts = step["text"].lower().split("+")
            keys = {OTHER_NAMES.get(part, part) for part in parts}
        if len(keys) == 1 and keys <= MEDIA:
            continue
        if not aimed and keys != {"super"}:
            raise Unseen(KEYBOARD)
        # These open the overview or hand the keyboard to another window.
        if keys & {"super", "alt"} or ("ctrl" in keys and keys & {"w", "q"}):
            aimed = False
    return aimed


def whereabouts(places):
    """Where each monitor stands, such as left or top-right. Empty where that is unclear."""
    count = len(places)
    spans = [[(p[axis], p[axis] + p[axis + 2]) for p in places] for axis in (0, 1)]

    def apart(axis):
        ordered = sorted(spans[axis])
        return all(a[1] <= b[0] for a, b in pairwise(ordered))

    def overlap(a, b):
        return all(s[a][0] < s[b][1] and s[b][0] < s[a][1] for s in spans)

    pairs = [(a, b) for a in range(count) for b in range(a)]
    if count < 2 or any(overlap(a, b) for a, b in pairs):
        return [""] * count
    for axis, words in enumerate((("left", "right"), ("top", "bottom"))):
        if count < 4 and apart(axis):
            names = [words[0], "middle", words[1]] if count == 3 else words
            order = sorted(range(count), key=lambda i: spans[axis][i])
            return [names[order.index(i)] for i in range(count)]
    names = []
    for i in range(count):
        parts = []
        for axis, words in ((1, ("top", "bottom")), (0, ("left", "right"))):
            low = min(a for a, _ in spans[axis])
            high = max(b for _, b in spans[axis])
            offset = (sum(spans[axis][i]) - low - high) / 2 / (high - low)
            if abs(offset) > 0.1:
                parts.append(words[offset > 0])
        names.append("-".join(parts))
    return [name if names.count(name) == 1 else "" for name in names]


def instruction(missing):
    """What the models have to know when a session starts without some pictures."""
    if not missing:
        return ""
    numbers = " and ".join(str(index + 1) for index in missing)
    return (
        f"\nMonitor {numbers} (numbered from 1 in the list above) has no picture yet, its "
        "rectangle is dark and labelled. Never aim there and never guess what it shows. If a "
        "request needs it, say that you can not see it yet. As long as that lasts, use the "
        "keyboard only after a click on a visible target. To open an app, press key super "
        "alone, click the search field, then type. Once a rectangle shows a picture, that "
        "monitor is a normal one."
    )

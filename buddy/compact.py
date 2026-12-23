"""Alternate wire format for the same bounded input vocabulary."""

from copy import deepcopy

from buddy.visual import KEYS, MORE, SESSION, SHORTCUTS, validate

session = deepcopy(SESSION)
tool = session["delegation"]["responses"]["tools"][0]
tool["description"] = (
    "Up to 12 ordered gestures. Avoid wait-only calls. One per string: click X Y, double X Y, drag X Y X2 Y2 "
    "(integer pixels from top left of 1440x900), type TEXT, wait, or key NAME. "
    "Allowed key names: " + ", ".join(KEYS)
)
tool["parameters"]["properties"]["steps"]["items"] = {"type": "string"}


def expand(request, *, native=False, every=True):
    """``every`` allows all keys of a keyboard on the real desktop, else only the short list."""
    steps = request["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError
    batch = {"steps": []}
    for line in steps:
        # Models also name a key without the word key.
        if native and (line.lower() in {*KEYS, *MORE, *SHORTCUTS} or "+" in line and " " not in line):
            line = "key " + line
        kind, _, value = line.partition(" ")
        if kind == "key" and value.lower() not in KEYS:
            if not native or not (every or value.lower() in SHORTCUTS):
                raise ValueError
        if native and kind == "scroll":
            x, y, n = map(int, value.split())
            step = {"kind": kind, "x": x, "y": y, "steps": n}
        elif native and kind == "erase":
            step = {"kind": kind, "steps": int(value)}
        elif native and every and kind == "hold":
            keys, seconds = value.split()
            step = {"kind": kind, "text": keys, "seconds": float(seconds)}
        elif native and every and kind == "move":
            dx, dy = map(int, value.split())
            step = {"kind": kind, "dx": dx, "dy": dy}
        elif kind in ("click", "double") or (native and kind == "rightclick"):
            x, y = value.split()
            step = {"kind": kind, "x": int(x), "y": int(y)}
        elif kind == "drag":
            x, y, x2, y2 = map(int, value.split())
            step = {"kind": kind, "x": x, "y": y, "x2": x2, "y2": y2}
        elif kind in ("type", "key"):
            step = {"kind": kind, "text": value}
        elif line == "wait":
            step = {"kind": kind}
        else:
            raise ValueError
        batch["steps"].append(step)
    validate(batch)
    return batch

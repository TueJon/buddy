"""Every number that shapes how Buddy waits, decides and gives up, in one place.

The app shows this list, and a session log keeps the values that were used. Numbers of the
page can be changed for one computer (``tuning`` in the settings of the app). The others
belong to Python or to the model connection and are only shown. ``tests/test_tuning.py``
compares every value with the code, so that this list cannot drift away from it.
"""

from typing import NamedTuple


class Knob(NamedTuple):
    name: str
    group: str
    value: float
    unit: str
    what: str
    where: str  # adapter and engine numbers can be changed, the rest names its constant.


TABLE = [
    # When the planner is asked
    Knob("gap", "plan", 300, "ms", "Shortest time between two planner calls while new words arrive", "adapter"),
    Knob("pause", "plan", 700, "ms", "Silence after which the user counts as finished", "adapter"),
    Knob("chain", "plan", 12, "", "Steps in a row without new words before Buddy waits for the user", "adapter"),
    Knob("memory", "plan", 60, "", "Entries of the conversation the planner gets", "adapter"),
    Knob("glance", "plan", 5000, "ms", "Longest wait for the second look before a dangerous click", "adapter"),
    Knob("outage", "plan", 20000, "ms", "Planner failures in a row for this long end the session", "adapter"),
    # Hearing
    Knob("hush", "hear", 350, "ms", "Silence after which a sentence goes to the second listen", "adapter"),
    # Input and its effect
    Knob("lanes", "plan", 2, "", "Planner calls that may run at the same time", "adapter"),
    Knob("steady", "input", 120, "ms", "The screen must rest this long after an input before the next look", "engine"),
    Knob("settle", "input", 600, "ms", "Wait after a correction until the new request counts as complete", "engine"),
    Knob("quiet", "input", 250, "ms", "Pause for late answers to a corrected request", "engine"),
    Knob("doubt", "input", 1500, "ms", "Answers this soon after a correction may still mean the old request", "engine"),
    # Aiming
    Knob("lead", "aim", 150, "ms", "How far ahead a moving target is pressed", "engine"),
    Knob("radius", "aim", 8, "px", "Size of the spot that must look the same when it is clicked", "engine"),
    Knob("effect", "aim", 400, "ms", "Time an input needs until its effect counts as visible", "engine"),
    Knob("react", "aim", 1200, "ms", "Pictures this old may still be what the planner aimed at", "engine"),
    Knob("transit", "aim", 250, "ms", "Assumed way of a picture to the model", "engine"),
    Knob("views", "aim", 40, "", "Pictures kept to follow a moving target", "engine"),
    # Connections and pictures
    Knob("turns", "model", 10, "", "Questions per conversation of the ChatGPT plan before a new one starts", "codex.TURNS"),
    Knob("threads", "model", 8, "", "Conversations per Codex process", "codex.THREADS"),
    Knob("rest", "model", 30, "s", "Time another model answers after the ChatGPT plan refused the chosen one", "codex.REST"),
    Knob("wait", "model", 12, "s", "Longest wait for one answer of the ChatGPT plan", "codex.WAIT"),
    Knob("still", "model", 4, "s", "Longest wait for a sharp picture", "sharp.PATIENCE"),
    Knob("looks", "model", 2, "", "Extra sharp pictures the planner may ask for per question", "sharp.LOOKS"),
    Knob("quality", "model", 75, "%", "JPEG quality of the sharp pictures", "stills.QUALITY"),
    Knob("typing", "input", 60, "s", "Longest time Buddy holds still while you type to it", "service.PATIENCE"),
]
KNOBS = {knob.name: knob for knob in TABLE}
FREE = ("adapter", "engine")


def lowest(knob):
    """No wait is fine, but no call at all or no memory would stop Buddy."""
    return 0 if knob.unit == "ms" else 1


def chosen(changes=None):
    """All values with the changes of this computer. Unknown or broken ones do not count."""
    values = {knob.name: knob.value for knob in TABLE}
    for name, value in (changes or {}).items():
        knob = KNOBS.get(name)
        if knob and knob.where in FREE and type(value) in (int, float) and value >= lowest(knob):
            values[name] = value
    return values


def params(changes=None):
    """The changed values as the page takes them: those of the engine and those of the adapter."""
    values = chosen(changes)
    changed = [k for k in TABLE if k.where in FREE and values[k.name] != k.value]
    return tuple({k.name: values[k.name] for k in changed if k.where == part} for part in ("engine", "adapter"))

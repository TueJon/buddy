"""One sharp picture per monitor for the planner, and only the ones it does not have yet.

The live video shows all monitors in one small picture. It is good for motion, but small text
is lost in it. Here the planner gets a still picture of each monitor, straight from the capture.
Each of its conversations remembers which pictures it already has, and an unchanged monitor is
not sent again. That pays for the larger pictures.

The planner names a monitor and a pixel in its picture. The rest of Buddy keeps working with
positions in the video, so the steps are translated here, with two decimals to stay exact.
"""

import re
import threading

from .unseen import POINTER, whereabouts

# The capture answers within a few hundredths of a second. This is for one that hangs.
PATIENCE = 4
# More pictures than this for the same question would only delay the answer.
LOOKS = 2
FORMS = "click X Y, double X Y, rightclick X Y, drag X Y X2 Y2, scroll X Y N"
NUMBERED = (
    "click M X Y, double M X Y, rightclick M X Y, drag M X Y M2 X2 Y2, scroll M X Y N, look M"
)
SINGLE = """
Your messages bring a picture of the screen only when it has changed. An unchanged screen still looks like the newest picture above. X and Y are pixels in the newest picture, counted from its top left corner."""
SEVERAL = """
The desktop has {count} monitors, numbered from 1. They lie at these [left,top,width,height] on the desktop: {places}. Each monitor has pictures of its own. A message brings only the new ones, in the order of the monitors, and names the size of the newest picture of every monitor. An unchanged monitor still looks like its newest picture above.
- Every pointer step names the monitor M first, then X and Y, the pixels in the newest picture of that monitor, counted from its top left corner. click 1 640 200 clicks on monitor 1. drag 1 640 200 2 300 90 drags from monitor 1 to monitor 2.
- One monitor is sharp, the others are smaller. If the target is on a smaller one and you cannot read its label for certain, return the single step look M. You then get monitor M sharp."""
HIDDEN = """
- No picture has come from monitor {numbers} yet. Never aim there and never guess what it shows. If a request needs it, say that you can not see it yet. As long as that lasts, use the keyboard only after a click on a visible target. To open an app, press key super alone, click the search field, then type. Once a picture of it comes, that monitor is a normal one."""

AIMED = re.compile(r"(click|double|rightclick|scroll|drag)((?: -?\d+(?:\.\d+)?)+)$")
# Only translated positions have two decimals, so a history can be told in monitors again.
SENT = re.compile(r"\b(click|double|rightclick|scroll|drag)((?: \d+\.\d\d \d+\.\d\d){1,2})(?![\d.])")

NOUN = r"(?:monitor|(?:bild)?schirm|screen|display)(?:e?s|e|en)?"
NUMBERS = (
    r"1|eins|erste\w?|one|first",
    r"2|zwei|zweite\w?|two|second",
    r"3|drei|dritte\w?|three|third",
    r"4|vier|vierte\w?|four|fourth",
)
SIDES = {
    "left": r"links|linke\w?|left",
    "right": r"rechts|rechte\w?|right",
    "top": r"oben|obere\w?|top|upper",
    "bottom": r"unten|untere\w?|bottom|lower",
    "middle": r"mitte|mittlere\w?|mittig|middle|center|centre",
    "other": r"andere\w?|other",
}
WORDS = "|".join([*NUMBERS, *SIDES.values()])
NAMED = re.compile(
    rf"\b(?P<before>{WORDS})\s+{NOUN}\b"
    rf"|\b{NOUN}\s+(?:(?:nummer|number|ganz|on|the|in|der|auf|zur)\s+)*(?P<after>{WORDS})\b",
    re.IGNORECASE,
)


class Camera:
    """Asks the capture for still pictures and hands the answer to the thread that waits."""

    def __init__(self, send):
        self.send = send
        self.lock = threading.Lock()
        self.serial, self.waiting, self.ended = 0, {}, False

    def tell(self, **line):
        """Something the capture has to know from now on. There is no answer."""
        if not self.ended:
            self.send(line)

    def __call__(self, **request):
        box = {"ready": threading.Event(), "pictures": {}}
        with self.lock:
            self.serial += 1
            number = self.serial
            self.waiting[number] = box
        try:
            if not self.ended:
                self.send({"stills": number, **request})
                box["ready"].wait(PATIENCE)
            if "screens" not in box:
                raise RuntimeError(box.get("error") or "The capture gave no picture")
            return box["screens"], box["pictures"]
        finally:
            del self.waiting[number]

    def take(self, data):
        """A line of the capture: one picture or the end of an answer."""
        box = self.waiting.get(data["still"])
        if not box:
            return
        if data.get("done"):
            box.update({k: data[k] for k in ("screens", "error") if k in data})
            box["ready"].set()
        else:
            box["pictures"][data["index"]] = data

    def close(self):
        self.ended = True
        for box in list(self.waiting.values()):
            box["ready"].set()


def side(places, word):
    """The monitor at one side of the desktop, None where that is not clear."""
    centres = [[(p[a] + p[a + 2] / 2, i) for i, p in enumerate(places)] for a in (0, 1)]
    if word == "middle":
        for ordered in map(sorted, centres):
            if len(places) == 3 and ordered[0][0] < ordered[1][0] < ordered[2][0]:
                return ordered[1][1]
        return None
    ordered = sorted(centres[word in ("top", "bottom")], reverse=word in ("right", "bottom"))
    return ordered[0][1] if len(ordered) > 1 and ordered[0][0] != ordered[1][0] else None


def named(text, places, pointer=None):
    """The monitor that was named last in these words, or None."""
    for found in reversed(list(NAMED.finditer(text))):
        word = found["before"] or found["after"]
        for index, forms in enumerate(NUMBERS):
            if re.fullmatch(forms, word, re.IGNORECASE) and index < len(places):
                return index
        for name, forms in SIDES.items():
            if not re.fullmatch(forms, word, re.IGNORECASE):
                continue
            if name == "other":
                index = 1 - pointer if len(places) == 2 and pointer in (0, 1) else None
            else:
                index = side(places, name)
            if index is not None:
                return index
    return None


def spots(kind, numbers, count):
    """The positions of a step as (monitor, x, y) and what follows them, or None."""
    rest = [numbers.pop()] if kind == "scroll" and numbers else []
    ends = 2 if kind == "drag" else 1
    if count == 1 and len(numbers) == 2 * ends:
        found = [("1", *numbers[i : i + 2]) for i in range(0, 2 * ends, 2)]
    elif len(numbers) == 3 * ends:
        found = [tuple(numbers[i : i + 3]) for i in range(0, 3 * ends, 3)]
    elif kind == "drag" and len(numbers) == 5:
        found = [tuple(numbers[:3]), (numbers[0], *numbers[3:])]
    else:
        return None
    return found, rest


class Sharp:
    def __init__(self):
        self.camera = None
        self.tiles = self.places = ()
        # The own window of Buddy in desktop pixels and the monitor under the mouse pointer.
        self.cover = self.pointer = None
        self.lock = threading.Lock()
        # The monitors that had a picture last time. No other one can be the sharp one.
        self.seen = set()
        # The monitor that was asked for or used, with the words that had been said until then.
        self.wish = self.last = None

    def start(self, ready, camera):
        """Try the pictures once, so that a session without them can use the video instead."""
        self.tiles, self.places = ready["tiles"], ready["places"]
        with self.lock:
            self.camera = camera
            camera.tell(cover=self.cover)
        try:
            return bool(self.shoot(0, {})[0])
        except RuntimeError:
            return False

    def hide(self, box):
        """The own window of Buddy is here now. Pictures under way must know it as well."""
        with self.lock:
            self.cover = box
            if self.camera:
                self.camera.tell(cover=box)

    def point(self, at):
        """Where the pointer of the user is on the desktop, None if that is not known."""
        inside = (
            i
            for i, (left, top, width, height) in enumerate(self.places)
            if at and left <= at[0] < left + width and top <= at[1] < top + height
        )
        self.pointer = next(inside, None)

    def shoot(self, focus, memory):
        have = {str(i): [version, width] for i, (version, width, _) in memory.items()}
        screens, pictures = self.camera(focus=focus, have=have)
        self.seen = {screen["index"] for screen in screens}
        return screens, pictures

    def forms(self):
        return FORMS if len(self.tiles) == 1 else NUMBERED

    def instruction(self, missing=()):
        count = len(self.places)
        if count == 1:
            return SINGLE
        names = [f" ({name})" if name else "" for name in whereabouts(self.places)]
        places = ", ".join(
            f"{i + 1}{names[i]} [{','.join(str(round(v)) for v in place)}]"
            for i, place in enumerate(self.places)
        )
        text = SEVERAL.format(count=count, places=places)
        if missing:
            text += HIDDEN.format(numbers=" and ".join(str(i + 1) for i in missing))
        return text

    def words(self, story):
        """What the user said since the last input, how often they began and how much it was."""
        said = [text for kind, text in story if kind == "user"]
        since = []
        for kind, text in reversed(story):
            if kind == "input":
                break
            if kind in ("user", "ear"):
                since.append(text)
        return " ".join(reversed(since)), len(said), said[-1] if said else ""

    def focus(self, story):
        """Which monitor deserves every pixel. A wrong guess only costs sharpness."""
        since, turn, now = self.words(story)
        guesses = [named(since, self.places, self.pointer), self.pointer, self.last]
        if self.wish and self.wish[1] == turn:
            fresh = named(now[self.wish[2] :], self.places, self.pointer)
            guesses = [fresh, self.wish[0], *guesses]
        return next((index for index in guesses if index in self.seen), min(self.seen, default=0))

    def want(self, index, story):
        _, turn, now = self.words(story)
        self.wish = (index, turn, len(now))

    def state(self, new, memory, focus):
        """Which pictures are in this message and how large the newest ones are."""
        if len(self.places) == 1:
            _, width, height = memory[0]
            state = "The picture is new" if new else "The screen is unchanged, its picture has"
            return f"{state}{',' if new else ''} {width}x{height} pixels."
        parts = [] if new else ["The screen is unchanged."]
        for i in range(len(self.places)):
            if i not in memory:
                parts.append(f"Monitor {i + 1}: no picture yet.")
                continue
            _, width, height = memory[i]
            sharp = ", sharp" if i == focus else ""
            state = "new picture" if i in new else "unchanged"
            parts.append(f"Monitor {i + 1}: {state}, {width}x{height}{sharp}.")
        if self.pointer is not None:
            parts.append(f"The mouse pointer of the user is on monitor {self.pointer + 1}.")
        return " ".join(parts)

    def content(self, story, write, keep=None, sizes=None, stamps=None, look=None):
        """The message for one conversation, which depends on the pictures it already has.

        ``look`` is the monitor the planner asked for. ``sizes`` and ``stamps`` get the sizes of
        the pictures the answer is about and when the capture took them.
        """

        def build(memory):
            focus = self.focus(story) if look is None else look
            screens, pictures = self.shoot(focus, memory)
            for screen in screens:
                if screen["new"]:
                    p = pictures[screen["index"]]
                    memory[screen["index"]] = (p["version"], p["width"], p["height"])
            if not memory:
                raise RuntimeError("The capture gave no picture")
            if sizes is not None:
                sizes.update({i: size for i, (_, *size) in memory.items()})
            if stamps is not None:
                stamps.update({screen["index"]: screen.get("ts") for screen in screens})
            told = [
                [kind, self.recount(text, memory) if kind == "input" else text]
                for kind, text in story
            ]
            text = self.state(pictures, memory, focus) + " " + write(told)
            shown = [pictures[i] for i in sorted(pictures)]
            if keep:
                keep(text, shown)
            return [
                {"type": "text", "text": text},
                *(
                    {"type": "image", "url": "data:image/jpeg;base64," + p["jpeg"]}
                    for p in shown
                ),
            ]

        return build

    def plan(self, story, write, ask, keep=None):
        """One answer in positions of the video. Fetches a sharp picture where it is needed."""
        spent = dict.fromkeys(("input_tokens", "cached_tokens", "output_tokens"), 0)
        looked, index = [], None
        while True:
            sizes, stamps = {}, {}
            # Another call may be under way with a wish of its own, so this one is handed on.
            answer = ask(self.content(story, write, keep, sizes, stamps, index))
            for name in spent:
                spent[name] += answer.get(name, 0)
            index = self.look(answer["steps"])
            if index is None:
                break
            if index not in sizes:
                answer.update(spent)
                return {**answer, "refused": POINTER}
            if index in looked or len(looked) == LOOKS:
                # It has seen all there is. Without a step the next words start a new call.
                answer["steps"] = []
                break
            looked.append(index)
            self.want(index, story)
        # The target check compares with the video of these moments, not with a later one.
        answer.update(spent, looks=[i + 1 for i in looked])
        answer["stamps"] = [stamps.get(i) for i in range(len(self.places))]
        try:
            steps = [self.translate(step, sizes) for step in answer["steps"]]
        except ValueError as error:
            return {**answer, "refused": str(error)}
        for step in answer["steps"]:
            if found := AIMED.match(step):
                # A drag ends where the next step will look.
                spot = spots(found[1], found[2].split(), len(self.places))[0][-1]
                self.last = int(spot[0]) - 1
                self.want(self.last, story)
        return {**answer, "steps": steps}

    def look(self, steps):
        """The monitor the planner wants to see sharp, or None."""
        for step in steps:
            if (found := re.fullmatch(r"look (\d+)", step.strip())) and len(self.places) > 1:
                index = int(found[1]) - 1
                if 0 <= index < len(self.places):
                    return index
        return None

    def translate(self, step, sizes):
        """A step on the picture of a monitor as one on the video."""
        count = len(self.places)
        found = AIMED.match(step)
        if not found:
            if re.match(r"look\b", step):
                raise ValueError(
                    f"There is nothing to look at with {step[:20]!r}, "
                    f"there are only monitors 1 to {count}"
                )
            return step
        kind = found[1]
        placed = spots(kind, found[2].split(), count)
        if not placed:
            example = "click 640 200" if count == 1 else "click 1 640 200"
            before = "" if count == 1 else "Name the monitor first and then X and Y, "
            raise ValueError(f"{before}{'use' if count == 1 else 'as in'} {example}")
        text = kind
        for monitor, x, y in placed[0]:
            if "." in monitor or not 1 <= int(monitor) <= count:
                raise ValueError(f"There is no monitor {monitor}, name one from 1 to {count}")
            index = int(monitor) - 1
            if index not in sizes:
                raise ValueError(POINTER)
            width, height = sizes[index]
            x, y = float(x), float(y)
            if not (0 <= x <= width and 0 <= y <= height):
                raise ValueError(
                    f"The picture of monitor {monitor} has only {width}x{height} pixels"
                )
            left, top, w, h = self.tiles[index]
            # The middle of the pixel. The last one stays inside the picture.
            x = left + (min(x, width - 1) + 0.5) * w / width
            y = top + (min(y, height - 1) + 0.5) * h / height
            text += f" {x:.2f} {y:.2f}"
        return " ".join([text, *placed[1]])

    def recount(self, text, memory):
        """Past steps in the numbers of the newest pictures, as the planner has to give them."""

        def convert(found):
            numbers = [float(n) for n in found[2].split()]
            parts = [found[1]]
            for x, y in zip(numbers[::2], numbers[1::2], strict=True):
                for i, (left, top, w, h) in enumerate(self.tiles):
                    if left <= x < left + w and top <= y < top + h:
                        width, height = memory[i][1:] if i in memory else self.places[i][2:]
                        if len(self.tiles) > 1:
                            parts.append(str(i + 1))
                        parts.append(str(int((x - left) * width / w)))
                        parts.append(str(int((y - top) * height / h)))
                        break
                else:
                    return found[0]
            return " ".join(parts)

        return SENT.sub(convert, text)

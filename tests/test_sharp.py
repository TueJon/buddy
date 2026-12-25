import re
import threading
import unittest
from unittest.mock import patch

from buddy import pictures, sharp
from buddy.compact import expand
from buddy.monitors import Tile, arrange, locate
from buddy.providers import Eager
from buddy.sharp import Camera, Sharp, named
from buddy.unseen import POINTER
from buddy.visual import validate


def desktop(*screens):
    """The tiles of monitors given as (left, top, width, height) in logical pixels."""
    return arrange(
        [(i, {"size": s[2:], "position": s[:2]}) for i, s in enumerate(screens)]
    )


ROW = desktop(*((1920 * n, 0, 1920, 1080) for n in range(3)))
STACK = desktop((0, 0, 1920, 1080), (0, 1080, 1920, 1080))


class Screens:
    """A capture whose monitors change when a test says so."""

    def __init__(self, tiles, real=None):
        self.tiles = tiles
        self.real = real or [(t.width, t.height) for t in tiles]
        self.version = {i: 1 for i in range(len(tiles))}
        self.asked, self.told = [], []
        self.clock = 0

    def tell(self, **line):
        self.told.append(line)

    def __call__(self, *, focus, have):
        self.asked.append({"focus": focus, "have": have})
        self.clock += 1
        screens, new = [], {}
        for i, version in self.version.items():
            width, height = pictures.fit(*self.real[i], self.tiles[i].width, i == focus)
            known, seen = have.get(str(i), (0, 0))
            fresh = known != version or seen < width
            taken = 1000 * self.clock + i
            screens.append({"index": i, "version": version, "ts": taken, "new": fresh})
            if fresh:
                new[i] = {"index": i, "version": version, "width": width, "height": height, "jpeg": "QUJD"}
        return screens, new


def begin(tiles, camera=None):
    eyes = Sharp()
    ready = {"tiles": [t.rect() for t in tiles], "places": [t.place() for t in tiles]}
    camera = camera or Screens(tiles)
    assert eyes.start(ready, camera)
    camera.asked.clear()
    return eyes, camera


class Planner:
    """Conversations that answer with what a test wrote down, and remember their pictures."""

    def __init__(self, *answers):
        self.answers, self.seen, self.got = list(answers), {}, []

    def __call__(self, content):
        self.got.append(content(self.seen))
        steps = self.answers.pop(0)
        return {"steps": steps, "say": "", "input_tokens": 100, "cached_tokens": 40, "output_tokens": 5}

    def pictures(self, call=-1):
        return sum(part["type"] == "image" for part in self.got[call])

    def text(self, call=-1):
        return self.got[call][0]["text"]


def write(story):
    return "|".join(f"{kind}: {text}" for kind, text in story)


class Sizes(unittest.TestCase):
    def test_the_size_follows_logical_pixels_and_never_grows(self):
        for real, logical, focus, expected in (
            ((1920, 1080), 1920, True, (1920, 1080)),
            ((1920, 1080), 1920, False, (1280, 720)),
            # Scaled to 200 % the text is twice as large, so half the pixels are enough.
            ((3840, 2160), 1920, True, (1920, 1080)),
            ((3840, 2160), 1920, False, (1280, 720)),
            ((3840, 2160), 3840, True, (3840, 2160)),
            ((2560, 1440), 2560, False, (1706, 960)),
            ((1080, 1920), 1080, False, (720, 1280)),
            # A desktop larger than the monitor is no reason to invent pixels.
            ((1920, 1080), 2880, True, (1920, 1080)),
            ((1920, 1080), 2880, False, (1920, 1080)),
        ):
            with self.subTest(real=real, logical=logical, focus=focus):
                self.assertEqual(pictures.fit(*real, logical, focus), expected)


class Differences(unittest.TestCase):
    SHAPE = (64, 256, 256)

    def blank(self):
        return bytearray(256 * 256)

    def dot(self, pixels, x, y, w=1, h=1):
        for row in range(y, y + h):
            pixels[row * 256 + x * 4 : row * 256 + (x + w) * 4] = b"\xff" * 4 * w
        return pixels

    def test_a_text_cursor_is_no_news_but_a_letter_is(self):
        old = self.blank()
        self.assertTrue(pictures.same(old, self.blank(), self.SHAPE))
        for news, what, marks in (
            (False, "cursor", [(20, 10, 2, 16)]),
            (True, "letter", [(20, 10, 6, 16)]),
            (True, "full stop", [(20, 24, 2, 2)]),
            (True, "small l", [(20, 12, 2, 12)]),
            (True, "slanted line", [(20 + i, 10 + 5 * i, 1, 5) for i in range(3)]),
            (True, "zigzag", [(20 + i % 2, 10 + i, 1, 1) for i in range(16)]),
            (True, "bracket", [(20, 10, 1, 16), (21, 10, 2, 1), (21, 25, 2, 1)]),
            (True, "two lines close together", [(20, 10, 1, 16), (22, 10, 1, 16)]),
            (True, "colon", [(20, 14, 2, 2), (20, 24, 2, 2)]),
            (True, "large i", [(20, 10, 2, 3), (20, 15, 2, 14)]),
            (True, "two lines side by side", [(5, 10, 1, 16), (50, 10, 1, 16)]),
            (True, "edge of a window", [(20, 4, 1, 200)]),
        ):
            with self.subTest(what=what):
                new = self.blank()
                for mark in marks:
                    self.dot(new, *mark)
                self.assertEqual(pictures.same(old, new, self.SHAPE), not news)
                self.assertEqual(pictures.same(new, old, self.SHAPE), not news)

    def test_a_text_cursor_grows_with_the_scale_of_the_desktop(self):
        old = self.blank()
        cursor, stem = self.dot(self.blank(), 20, 10, 5, 30), self.dot(self.blank(), 20, 10, 2, 16)
        self.assertEqual([pictures.same(old, cursor, self.SHAPE, n) for n in (1, 2)], [False, True])
        self.assertEqual([pictures.same(old, stem, self.SHAPE, n) for n in (1, 2)], [True, False])
        # A monitor with fewer pixels than the desktop has points is no reason to look less closely.
        self.assertFalse(pictures.same(old, self.dot(self.blank(), 20, 10, 2, 8), self.SHAPE, 0.5))

    def test_the_own_window_is_covered_in_real_pixels(self):
        tile = Tile(0, 1920, 1080, 0, 0, 1440, 810, left=1920)
        self.assertEqual(pictures.covering(tile, [1900, 10, 40, 20], 3840, 2160), (0, 20, 40, 60))
        self.assertIsNone(pictures.covering(tile, [0, 0, 1920, 1080], 3840, 2160))
        self.assertIsNone(pictures.covering(tile, None, 3840, 2160))
        pixels = self.dot(self.blank(), 0, 0, 64, 256)
        pictures.paint(pixels, self.SHAPE, (10, 20, 12, 21))
        self.assertEqual(pixels.count(pictures.GREY), 8)
        self.assertEqual(pixels[20 * 256 + 40 : 20 * 256 + 48], bytes([pictures.GREY]) * 8)


class Naming(unittest.TestCase):
    def find(self, text, tiles=ROW, pointer=None):
        return named(text, [t.place() for t in tiles], pointer)

    def test_monitors_are_found_in_both_languages(self):
        for text, index in {
            "klick auf monitor 2 bitte": 1,
            "auf dem dritten Bildschirm": 2,
            "am linken Monitor": 0,
            "auf dem Monitor rechts": 2,
            "on the middle screen": 1,
            "the screen on the right": 2,
            "Bildschirm Nummer zwei": 1,
            "erst Monitor 1 und dann Monitor 3": 2,
            "auf dem Hauptschirm": None,
            "zwei neue Tabs": None,
            "Monitor 4": None,
            "das rechte Fenster": None,
            "Screenshot": None,
        }.items():
            with self.subTest(text=text):
                self.assertEqual(self.find(text), index)

    def test_sides_depend_on_the_desktop(self):
        self.assertEqual(self.find("der obere Monitor", STACK), 0)
        self.assertEqual(self.find("the bottom screen", STACK), 1)
        self.assertIsNone(self.find("der linke Monitor", STACK))
        self.assertIsNone(self.find("der obere Monitor", ROW))
        self.assertEqual(self.find("der andere Monitor", STACK, 0), 1)
        self.assertIsNone(self.find("der andere Monitor", STACK))
        self.assertIsNone(self.find("der andere Monitor", ROW, 0))


class Focus(unittest.TestCase):
    def test_words_come_before_the_pointer(self):
        eyes, _ = begin(ROW)
        self.assertEqual(eyes.focus([]), 0)
        eyes.point([2000, 500])
        self.assertEqual(eyes.focus([["user", "mach das auf"]]), 1)
        self.assertEqual(eyes.focus([["user", "klick auf Monitor 3"]]), 2)
        self.assertEqual(eyes.focus([["user", "klick da"], ["ear", "am linken Monitor"]]), 0)
        # After an input the words before it are done with.
        self.assertEqual(eyes.focus([["user", "klick auf Monitor 3"], ["input", "wait sent"]]), 1)
        eyes.point([99999, 0])
        self.assertIsNone(eyes.pointer)
        eyes.point(None)
        self.assertEqual(eyes.focus([["user", "mach das auf"]]), 0)

    def test_a_task_stays_on_its_monitor_until_somebody_speaks(self):
        eyes, _ = begin(ROW)
        eyes.point([10, 10])
        story = [["user", "öffne die Datei"]]
        planner = Planner(["click 3 640 360"], [], [])
        eyes.plan(story, write, planner)
        story += [["input", "click 1080.00 607.50 sent"]]
        self.assertEqual(eyes.focus(story), 2)
        # The same sentence goes on and names another one.
        self.assertEqual(eyes.focus([["user", "öffne die Datei auf Monitor 2"], *story[1:]]), 1)
        self.assertEqual(eyes.focus([*story, ["user", "und jetzt hier"]]), 0)
        eyes.point(None)
        self.assertEqual(eyes.focus([*story, ["user", "und jetzt hier"]]), 2)


class Pictures(unittest.TestCase):
    def test_only_changed_monitors_are_sent_again(self):
        eyes, camera = begin(ROW)
        planner = Planner([], [], [], [])
        story = [["user", "hallo"]]
        eyes.plan(story, write, planner)
        self.assertEqual(planner.pictures(), 3)
        self.assertIn("Monitor 1: new picture, 1920x1080, sharp.", planner.text())
        self.assertIn("Monitor 2: new picture, 1280x720.", planner.text())
        eyes.plan(story, write, planner)
        self.assertEqual(planner.pictures(), 0)
        self.assertTrue(planner.text().startswith("The screen is unchanged. Monitor 1: unchanged, 1920x1080"))
        camera.version[2] += 1
        eyes.plan(story, write, planner)
        self.assertEqual(planner.pictures(), 1)
        self.assertIn("Monitor 3: new picture", planner.text())
        for index in camera.version:
            camera.version[index] += 1
        eyes.plan(story, write, planner)
        self.assertEqual(planner.pictures(), 3)
        self.assertEqual(camera.asked[-1]["have"], {"0": [1, 1920], "1": [1, 1280], "2": [2, 1280]})

    def test_every_conversation_has_a_memory_of_its_own(self):
        eyes, _ = begin(ROW)
        first, second = Planner([], []), Planner([])
        eyes.plan([], write, first)
        eyes.plan([], write, second)
        eyes.plan([], write, first)
        self.assertEqual((second.pictures(), first.pictures()), (3, 0))

    def test_a_new_focus_sends_only_the_sharper_picture(self):
        eyes, _ = begin(ROW)
        planner = Planner([], [], [])
        eyes.plan([["user", "hier"]], write, planner)
        eyes.plan([["user", "auf Monitor 2"]], write, planner)
        self.assertEqual(planner.pictures(), 1)
        self.assertIn("Monitor 1: unchanged, 1920x1080. Monitor 2: new picture, 1920x1080, sharp.", planner.text())
        # It goes back, and both are still known at full size.
        eyes.plan([["user", "auf Monitor 1"]], write, planner)
        self.assertEqual(planner.pictures(), 0)

    def test_a_monitor_without_a_picture_is_named_and_refused(self):
        camera = Screens(ROW)
        del camera.version[1]
        eyes, _ = begin(ROW, camera)
        planner = Planner(["click 2 10 10"], ["click 2 10 10"])
        answer = eyes.plan([], write, planner)
        self.assertIn("Monitor 2: no picture yet.", planner.text())
        self.assertEqual((answer["refused"], answer["steps"]), (POINTER, ["click 2 10 10"]))
        camera.version[1] = 1
        self.assertEqual(eyes.plan([], write, planner)["steps"], ["click 725.91 5.89"])

    def test_no_picture_at_all_is_an_error(self):
        camera = Screens(ROW)
        eyes, _ = begin(ROW, camera)
        camera.version.clear()
        with self.assertRaisesRegex(RuntimeError, "no picture"):
            eyes.plan([], write, Planner([]))

    def test_the_capture_knows_at_once_where_the_own_window_is(self):
        eyes, camera = Sharp(), Screens(ROW)
        eyes.hide([10, 20, 300, 80])
        ready = {"tiles": [t.rect() for t in ROW], "places": [t.place() for t in ROW]}
        eyes.start(ready, camera)
        # Without waiting for the next call, also while one is under way.
        eyes.plan([], lambda _story: eyes.hide([50, 20, 300, 80]) or "", Planner([]))
        eyes.hide(None)
        self.assertEqual([line["cover"] for line in camera.told], [[10, 20, 300, 80], [50, 20, 300, 80], None])

    def test_the_answer_names_when_its_pictures_were_taken(self):
        camera = Screens(ROW)
        eyes, _ = begin(ROW, camera)
        del camera.version[1]
        planner = Planner([], ["look 3"], [])
        self.assertEqual(eyes.plan([], write, planner)["stamps"], [2000, None, 2002])
        # An unchanged monitor was looked at again, so the newest time counts for all of them.
        self.assertEqual(eyes.plan([], write, planner)["stamps"], [4000, None, 4002])

    def test_what_was_sent_is_kept_for_the_recording(self):
        eyes, _ = begin(ROW)
        kept = []
        eyes.plan([], write, Planner([]), lambda *found: kept.append(found))
        text, shown = kept[0]
        self.assertIn("Monitor 1", text)
        self.assertEqual([p["index"] for p in shown], [0, 1, 2])


class Looking(unittest.TestCase):
    def test_it_gets_the_monitor_sharp_and_answers_again(self):
        eyes, camera = begin(ROW)
        planner = Planner(["look 3"], ["click 3 960 540"])
        answer = eyes.plan([["user", "lies das"]], write, planner)
        self.assertEqual([a["focus"] for a in camera.asked], [0, 2])
        self.assertEqual((planner.pictures(0), planner.pictures(1)), (3, 1))
        self.assertEqual((answer["looks"], answer["input_tokens"]), ([3], 200))
        x, y = map(float, answer["steps"][0].split()[1:])
        node, left, top = locate(ROW, x, y)
        self.assertEqual((node, int(left), int(top)), (2, 960, 540))

    def test_it_ends(self):
        for answers, looks in (
            ([["look 2"], ["look 2"]], [2]),
            ([["look 2"], ["look 3"], ["look 1"]], [2, 3]),
        ):
            eyes, _ = begin(ROW)
            answer = eyes.plan([], write, Planner(*answers))
            self.assertEqual((answer["steps"], answer["looks"]), ([], looks))

    def test_two_calls_at_once_keep_their_own_wish(self):
        eyes, camera = begin(ROW)
        story = [["user", "lies das"]]
        other = Planner(["look 2"], [])

        def between(content):
            answer = first(content)
            if len(first.got) == 1:
                eyes.plan(story, write, other)
            return answer

        first = Planner(["look 3"], ["click 3 960 540"])
        answer = eyes.plan(story, write, between)
        self.assertEqual([a["focus"] for a in camera.asked], [0, 0, 1, 2])
        self.assertEqual(answer["looks"], [3])
        self.assertIn("Monitor 3: new picture, 1920x1080, sharp.", first.text())

    def test_a_monitor_without_a_picture_is_never_the_sharp_one(self):
        camera = Screens(ROW)
        eyes, _ = begin(ROW, camera)
        eyes.point([2000, 500])
        self.assertEqual(eyes.focus([]), 1)
        del camera.version[1]
        eyes.plan([], write, Planner([]))
        self.assertEqual(eyes.focus([]), 0)
        self.assertEqual(eyes.focus([["user", "auf Monitor 2"]]), 0)
        # Looking there would show nothing, so the planner hears why instead of being asked again.
        planner = Planner(["look 2"], [])
        answer = eyes.plan([["user", "lies das"]], write, planner)
        self.assertEqual((answer["refused"], len(planner.got)), (POINTER, 1))
        self.assertIn("Monitor 1: new picture, 1920x1080, sharp.", planner.text())
        camera.version[1] = 1
        eyes.plan([], write, planner)
        self.assertEqual(eyes.focus([]), 1)

    def test_a_monitor_that_does_not_exist_is_refused(self):
        eyes, _ = begin(ROW)
        for step in ("look 7", "look 0"):
            with self.subTest(step=step):
                self.assertIn("refused", eyes.plan([], write, Planner([step])))


class Positions(unittest.TestCase):
    def ends(self, tiles, step):
        numbers = list(map(float, step.split()[1:]))
        return [locate(tiles, *numbers[i : i + 2]) for i in range(0, len(numbers) // 2 * 2, 2)]

    def test_every_monitor_is_hit_to_the_pixel(self):
        for tiles, real in (
            (ROW, None),
            (STACK, None),
            (desktop((0, 0, 1920, 1080)), None),
            (desktop((0, 0, 2560, 1440), (2560, 0, 1080, 1920)), [(3840, 2160), (1080, 1920)]),
            (desktop(*((x, y, 3840, 2160) for x in (0, 3840) for y in (0, 2160))), None),
        ):
            eyes, camera = begin(tiles, Screens(tiles, real))
            for i, tile in enumerate(tiles):
                width, height = pictures.fit(*camera.real[i], tile.width, i == 0)
                for x, y in ((0, 0), (7, 11), (width // 2, height // 3), (width - 1, height - 1), (width, height)):
                    name = f"{i + 1} " if len(tiles) > 1 else ""
                    eyes.wish = None
                    answer = eyes.plan([["user", "Monitor 1"]], write, Planner([f"click {name}{x} {y}"]))
                    step = answer["steps"][0]
                    self.assertRegex(step, r"^click \d+\.\d\d \d+\.\d\d$")
                    validate(expand({"steps": [step]}, native=True))
                    [(node, left, top)] = self.ends(tiles, step)
                    self.assertEqual(node, i)
                    # Half a picture pixel plus the rounding to two decimals.
                    across, down = tile.width / width, tile.height / height
                    slack = 0.006 * tile.width / tile.w
                    self.assertLessEqual(abs(left - (min(x, width - 1) + 0.5) * across), slack)
                    self.assertLessEqual(abs(top - (min(y, height - 1) + 0.5) * down), slack)

    def test_drags_scrolls_and_other_steps(self):
        eyes, _ = begin(ROW)
        planner = Planner(["drag 1 960 540 3 640 360", "scroll 2 640 360 -3", "type click 1 2 3", "key enter"])
        steps = eyes.plan([], write, planner)["steps"]
        self.assertEqual([node for node, *_ in self.ends(ROW, steps[0])], [0, 2])
        self.assertRegex(steps[1], r"^scroll 1080\.\d\d 202\.\d\d -3$")
        self.assertEqual(steps[2:], ["type click 1 2 3", "key enter"])
        # A drag ends on monitor 3, but the last pointer step was on monitor 2.
        self.assertEqual(eyes.last, 1)
        # Within one monitor its number may be named once.
        short = eyes.plan([], write, Planner(["drag 2 10 10 600 300"]))["steps"][0]
        self.assertEqual([node for node, *_ in self.ends(ROW, short)], [1, 1])

    def test_wrong_steps_are_refused_with_a_reason(self):
        eyes, _ = begin(ROW)
        for step, reason in {
            "click 640 200": "Name the monitor first",
            "click 4 10 10": "no monitor 4",
            "click 0 10 10": "no monitor 0",
            "click 1.5 10 10": "no monitor 1.5",
            "click 2 1300 10": "only 1280x720",
            "click 1 -5 10": "only 1920x1080",
            "drag 1 2 3": "Name the monitor first",
        }.items():
            with self.subTest(step=step):
                answer = eyes.plan([["user", "Monitor 1"]], write, Planner(["key a", step]))
                self.assertIn(reason, answer["refused"])
                self.assertEqual(answer["steps"], ["key a", step])

    def test_the_history_is_told_in_the_numbers_of_the_pictures(self):
        eyes, _ = begin(ROW)
        steps = eyes.plan([["user", "Monitor 2"]], write, Planner(["click 2 300 200", "drag 2 5 6 3 7 8"]))["steps"]
        story = [
            ["user", "click 100.00 200.00"],
            ["input", "; ".join(steps) + " sent"],
            ["input", "click 640 200 blocked: no monitor"],
        ]
        planner = Planner([])
        eyes.want(1, story)
        eyes.plan(story, write, planner)
        self.assertIn("input: click 2 300 200; drag 2 5 6 3 7 8 sent", planner.text())
        self.assertIn("user: click 100.00 200.00", planner.text())
        self.assertIn("input: click 640 200 blocked", planner.text())

    def test_a_single_monitor_needs_no_number(self):
        tiles = desktop((0, 0, 1920, 1080))
        eyes, _ = begin(tiles)
        planner = Planner(["click 960 540", "drag 1 1 2 2"], [])
        steps = eyes.plan([], write, planner)["steps"]
        self.assertEqual(steps, ["click 720.38 405.38", "drag 1.12 1.12 1.88 1.88"])
        self.assertTrue(planner.text().startswith("The picture is new, 1920x1080 pixels. "))
        eyes.plan([["input", steps[0] + " sent"]], write, planner)
        self.assertEqual(
            planner.text(),
            "The screen is unchanged, its picture has 1920x1080 pixels. input: click 960 540 sent",
        )
        self.assertNotIn("look M", eyes.forms() + eyes.instruction())


class Words(unittest.TestCase):
    def test_the_planner_learns_the_monitors_and_their_places(self):
        eyes, _ = begin(ROW)
        text = eyes.instruction([1])
        for part in ("has 3 monitors", "1 (left) [0,0,1920,1080]", "3 (right) [3840,0,1920,1080]"):
            self.assertIn(part, text)
        self.assertIn("No picture has come from monitor 2 yet", text)
        self.assertNotIn("No picture has come", eyes.instruction())

    def test_the_picture_of_today_stays_selectable(self):
        tiles = [t.rect() for t in ROW]
        old = Eager(planner="codex", picture="overview")
        self.assertIsNone(old.sharp)
        old.configuration(810, tiles, [])
        self.assertIn("1440x810 pixels", old.instructions)
        self.assertIn("Ignore black margins", old.instructions)
        self.assertNotIn("look M", old.instructions)
        self.assertFalse(old.params["provider"]["sharp"])
        new = Eager(planner="codex", picture="sharp")
        new.sharp, _ = begin(ROW)
        new.configuration(810, tiles, [])
        self.assertTrue(new.params["provider"]["sharp"])
        self.assertIn("click M X Y", new.instructions)
        self.assertNotRegex(new.instructions, r"1440|black margins|\{\w+\}")
        # The API has no conversations that remember pictures.
        self.assertIsNone(Eager(planner="api", picture="sharp").sharp)


class Asking(unittest.TestCase):
    def test_pictures_and_the_end_of_an_answer_come_together(self):
        def send(request):
            number = request["stills"]
            for data in (
                {"still": number + 7, "index": 1, "version": 9},
                {"still": number, "index": 0, "version": 3},
                {"still": number, "done": True, "screens": [{"index": 0, "version": 3, "new": True}]},
            ):
                threading.Thread(target=camera.take, args=(data,)).run()

        camera = Camera(send)
        screens, found = camera(focus=0, have={})
        self.assertEqual((screens[0]["version"], list(found)), (3, [0]))
        self.assertFalse(camera.waiting)

    def test_it_never_waits_for_ever(self):
        silent = Camera(lambda _request: None)
        with patch.object(sharp, "PATIENCE", 0.05), self.assertRaisesRegex(RuntimeError, "no picture"):
            silent(focus=0)
        waiting = threading.Timer(0.05, silent.close)
        waiting.start()
        with self.assertRaises(RuntimeError):
            silent(focus=0)
        with self.assertRaises(RuntimeError):
            silent(focus=0)
        broken = Camera(lambda r: broken.take({"still": r["stills"], "done": True, "error": "no coder"}))
        with self.assertRaisesRegex(RuntimeError, "no coder"):
            broken(focus=0)

    def test_nothing_is_told_to_a_capture_that_ended(self):
        lines = []
        camera = Camera(lines.append)
        camera.tell(cover=[1, 2, 3, 4])
        camera.close()
        camera.tell(cover=None)
        self.assertEqual(lines, [{"cover": [1, 2, 3, 4]}])

    def test_a_session_without_stills_is_noticed(self):
        ready = {"tiles": [t.rect() for t in ROW], "places": [t.place() for t in ROW]}
        broken = Camera(lambda r: "stills" in r and broken.take({"still": r["stills"], "done": True, "error": "no coder"}))
        self.assertFalse(Sharp().start(ready, broken))
        empty = Camera(lambda r: "stills" in r and empty.take({"still": r["stills"], "done": True, "screens": []}))
        self.assertFalse(Sharp().start(ready, empty))


if __name__ == "__main__":
    unittest.main()

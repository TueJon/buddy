import unittest

from buddy.monitors import arrange, check_targets
from buddy.unseen import Unseen, check_keyboard, instruction, whereabouts

CLICK = {"kind": "click", "x": 1, "y": 1}
TYPE = {"kind": "type", "text": "hello"}


def key(name):
    return {"kind": "key", "text": name}


class Pointer(unittest.TestCase):
    def setUp(self):
        self.tiles = arrange(
            [(n, {"size": (1920, 1080), "position": (1920 * n, 0)}) for n in range(3)]
        )

    def test_nothing_reaches_a_monitor_without_a_picture(self):
        for hidden in self.tiles:
            seen = [t for t in self.tiles if t is not hidden]
            for tile in self.tiles:
                steps = [{"kind": "click", "x": tile.x + 5, "y": tile.y + 5}]
                if tile is hidden:
                    with self.assertRaises(Unseen):
                        check_targets(seen, steps, [hidden])
                else:
                    check_targets(seen, steps, [hidden])

    def test_a_drag_may_not_cross_it(self):
        left, right, below = self.tiles
        drag = {"kind": "drag", "x": 10, "y": 10, "x2": 1430, "y2": 10}
        check_targets(self.tiles, [drag])
        with self.assertRaises(Unseen):
            check_targets([left, below], [drag], [right])

    def test_outside_every_monitor_stays_another_error(self):
        with self.assertRaises(ValueError) as caught:
            check_targets(
                self.tiles[1:], [{"kind": "click", "x": 0, "y": 899}], self.tiles[:1]
            )
        self.assertNotIsInstance(caught.exception, Unseen)


class Keyboard(unittest.TestCase):
    def test_typing_needs_a_click_first(self):
        for step in (
            TYPE,
            {"kind": "erase"},
            key("enter"),
            key("ctrl+l"),
            key("super+left"),
        ):
            with self.assertRaises(Unseen):
                check_keyboard([step], False)
            check_keyboard([CLICK, step], False)
            check_keyboard([step], True)
        with self.assertRaises(Unseen):
            check_keyboard([{"kind": "scroll", "x": 1, "y": 1}, TYPE], False)

    def test_the_click_counts_until_the_window_may_change(self):
        self.assertTrue(check_keyboard([CLICK, TYPE, key("enter")], False))
        for name in (
            "super",
            "win",
            "alt+tab",
            "super+left",
            "ctrl+w",
            "strg+q",
            "alt+f4",
        ):
            self.assertFalse(check_keyboard([CLICK, key(name)], False), name)
            with self.assertRaises(Unseen):
                check_keyboard([CLICK, key(name), TYPE], False)

    def test_media_keys_and_the_overview_always_work(self):
        steps = [key("volumeup"), key("mute"), key("playpause"), key("super")]
        self.assertFalse(check_keyboard(steps, False))
        self.assertTrue(check_keyboard([key("volumedown")], True))


class Words(unittest.TestCase):
    def test_positions(self):
        full, half = (1920, 1080), (1280, 720)
        for places, expected in (
            ([(0, 0, *full)], [""]),
            ([(0, 0, *full), (1920, 0, *full)], ["left", "right"]),
            ([(1920, 0, *full), (0, 300, *half)], ["right", "left"]),
            ([(0, 0, *full), (320, 1080, *half)], ["top", "bottom"]),
            ([(1920 * n, 0, *full) for n in range(3)], ["left", "middle", "right"]),
            (
                [(0, 0, *full), (1920, 0, *full), (1280, 1080, *half)],
                ["top-left", "top-right", "bottom"],
            ),
            (
                [(x, y, *full) for x in (0, 1920) for y in (0, 1080)],
                ["top-left", "bottom-left", "top-right", "bottom-right"],
            ),
            # Without positions every monitor seems to stand at the same place.
            ([(0, 0, *full), (0, 0, *full)], ["", ""]),
        ):
            self.assertEqual(whereabouts(places), expected, places)

    def test_instruction_only_when_needed(self):
        self.assertEqual(instruction([]), "")
        self.assertIn("Monitor 1 and 3 ", instruction([0, 2]))

    def test_every_model_gets_it(self):
        from buddy.providers import Eager, Gemini, Hosted

        tiles = [
            t.rect() for t in arrange([(n, {"size": (1920, 1080)}) for n in range(2)])
        ]
        for route in (Eager(), Hosted(), Gemini()):
            for missing in ((), (1,)):
                config = route.configuration(405, tiles, missing)
                text = str(config) + str(getattr(route, "instructions", ""))
                self.assertEqual("no picture yet" in text, bool(missing), route)


if __name__ == "__main__":
    unittest.main()

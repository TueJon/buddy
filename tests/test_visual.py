import time
import unittest
from threading import Event, Timer

from buddy.visual import perform


class InputTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.cancel = Event()

    def send(self, name, pattern, values):
        self.events.append((name, values))

    def test_validate_entire_batch_before_typing(self):
        for bad in [
            {"kind": "click", "x": 1440, "y": 1},
            {"kind": "launch"},
            {"kind": "key", "text": "unknown"},
        ]:
            with self.assertRaises(ValueError):
                perform(
                    {"steps": [{"kind": "type", "text": "a"}, bad]},
                    self.send,
                    self.cancel,
                )
            self.assertFalse(self.events)

    def test_cancel_releases_shift(self):
        def stop(*args):
            self.send(*args)
            self.cancel.set()

        with self.assertRaises(PermissionError):
            perform({"steps": [{"kind": "type", "text": "A"}]}, stop, self.cancel)
        self.assertEqual([v for _, v in self.events], [(42, True), (42, False)])

    def test_click_at_model_coordinates(self):
        perform(
            {"steps": [{"kind": "click", "x": 913, "y": 33}]}, self.send, self.cancel
        )
        self.assertEqual(self.events[0], ("NotifyPointerMotionAbsolute", (913.0, 33.0)))
        self.assertEqual(
            [v for n, v in self.events if n == "NotifyPointerButton"],
            [(272, True), (272, False)],
        )

    def test_compare_input_without_timing_or_placeholder_fields(self):
        from buddy.compact import expand
        from buddy.visual import repeated

        old = expand({"steps": ["wait", "click 125 60"]})
        self.assertTrue(
            repeated(old, {"steps": [{"kind": "click", "x": 127, "y": 61, "text": ""}]})
        )
        for line in ["wait", "click 145 60", "double 125 60"]:
            self.assertFalse(repeated(old, expand({"steps": [line]})))

    def test_compact_is_still_validated(self):
        from buddy.compact import expand

        for line in ["open", "click -1 5", "wait 10", "type a\nb", "key run"]:
            with self.assertRaises(ValueError):
                expand({"steps": ["key enter", line]})
        self.assertEqual(expand({"steps": ["type  a b"]})["steps"][0]["text"], " a b")
        self.assertEqual(
            expand({"steps": ["volumeup"]}, native=True),
            expand({"steps": ["key volumeup"]}, native=True),
        )
        with self.assertRaises(ValueError):
            expand({"steps": ["volumeup"]})

    def test_drag_release_on_cancel(self):
        from buddy.compact import expand

        def stop(name, pattern, args):
            self.send(name, pattern, args)
            if args == (272, True):
                self.cancel.set()

        with self.assertRaises(PermissionError):
            perform(expand({"steps": ["drag 200 300 560 450"]}), stop, self.cancel)
        self.assertEqual(self.events[-1], ("NotifyPointerButton", (272, False)))
        with self.assertRaises(ValueError):
            expand({"steps": ["drag 200 300 560 900"]})

    def test_drag_path_and_repeat(self):
        from buddy.compact import expand
        from buddy.visual import repeated

        original = expand({"steps": ["drag 80 130 450 370"]})
        changed = expand({"steps": ["drag 80 130 120 600"]})
        self.assertTrue(repeated(original, original))
        self.assertFalse(repeated(original, changed))
        perform(original, self.send, self.cancel)
        path = [
            args for name, args in self.events if name == "NotifyPointerMotionAbsolute"
        ]
        self.assertEqual(path[0], (80, 130))
        self.assertEqual(path[-1], (450, 370))
        self.assertEqual(self.events[-1], ("NotifyPointerButton", (272, False)))

    def test_drag_replayed_with_changed_prefix(self):
        from buddy.compact import expand
        from buddy.visual import repeated

        old = expand(
            {"steps": ["double 600 700", "type Label", "drag 390 435 450 435"]}
        )
        changed = expand(
            {"steps": ["key enter", "type Label", "drag 395 435 447 435", "wait"]}
        )
        self.assertTrue(repeated(old, changed))
        self.assertFalse(repeated(old, expand({"steps": ["drag 450 435 390 435"]})))

    def play(self, *steps):
        from buddy.compact import expand

        perform(expand({"steps": list(steps)}, native=True), self.send, self.cancel)
        return [values for _, values in self.events]

    def test_held_keys_stay_down_together_and_go_up_in_reverse(self):
        start = time.monotonic()
        events = self.play("hold shift+w+space 0.3")
        self.assertGreater(time.monotonic() - start, 0.3)
        down = [(42, True), (17, True), (57, True)]
        self.assertEqual(events, down + [(57, False), (17, False), (42, False)])

    def test_a_stop_ends_a_hold_at_once(self):
        Timer(0.1, self.cancel.set).start()
        start = time.monotonic()
        with self.assertRaises(PermissionError):
            self.play("hold w+a 5")
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual([v for _, v in self.events[-2:]], [(30, False), (17, False)])

    def test_a_move_is_relative_in_small_whole_parts(self):
        parts = self.play("move 330 -125")
        self.assertEqual({name for name, _ in self.events}, {"NotifyPointerMotionRelative"})
        self.assertEqual([sum(v) for v in zip(*parts, strict=True)], [330, -125])
        self.assertTrue(all(abs(v) <= 20 and v == int(v) for part in parts for v in part))

    def test_what_may_not_be_held_or_moved(self):
        from buddy.compact import expand

        for line in (
            "hold w", "hold w 0", "hold w 5.1", "hold w nan", "hold w -1", "hold w 2s", "hold  2",
            "hold enter 1", "hold delete 1", "hold backspace 1", "hold escape 1", "hold f4 1",
            "hold super 1", "hold ctrl+w 1", "hold alt+tab 1", "hold ctrl+alt 1", "hold w+w 1",
            "hold a+s+d+f+g 1", "move 0 0", "move 1001 0", "move 5", "move 1.5 2",
        ):
            with self.assertRaises(ValueError, msg=line):
                expand({"steps": [line]}, native=True)
        with self.assertRaises(ValueError):
            expand({"steps": ["hold w 3", "hold a 3"]}, native=True)
        for line in ("hold w 2", "move 5 5"):
            for options in ({"native": True, "every": False}, {}):
                with self.assertRaises(ValueError):
                    expand({"steps": [line]}, **options)

    def test_going_on_is_not_a_repetition(self):
        from buddy.compact import expand
        from buddy.visual import repeated

        for line, same in (("hold w 2", False), ("move 90 0", False), ("key e", True)):
            batch = expand({"steps": [line]}, native=True)
            self.assertIs(repeated(batch, batch), same, line)

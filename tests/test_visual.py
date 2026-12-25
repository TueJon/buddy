import unittest
from threading import Event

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

    def test_a_drag_can_follow_another_way(self):
        from buddy.compact import expand

        way = [(i, 2 * i) for i in range(13)]
        batch = expand({"steps": ["drag 0.50 0.25 1200.75 24"]})
        self.assertEqual((batch["steps"][0]["x"], batch["steps"][0]["y2"]), (0.5, 24))
        perform(batch, self.send, self.cancel, route=lambda _step: way)
        path = [args for name, args in self.events if name == "NotifyPointerMotionAbsolute"]
        self.assertEqual(path, [(0.5, 0.25), *way[1:]])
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

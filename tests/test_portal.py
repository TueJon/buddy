"""The capture of one monitor. Needs the system Python with GStreamer."""

import base64
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from buddy.monitors import Tile

try:
    from buddy import portal, stills
    from buddy.mutter import Gst
except (ImportError, ValueError):  # The engine's own environment has neither of them.
    portal = None
else:
    Gst.init(None)


class Desktop:
    def __init__(self, source):
        self.source, self.real = lambda tile: source, {}


@unittest.skipUnless(portal, "needs PyGObject and GStreamer")
class Capture(unittest.TestCase):
    def view(self, source, attempt=1):
        def pipeline(source, *_):
            return Gst.parse_launch(f"{source} ! identity name=raw ! appsink name=frames sync=false")

        with patch.object(portal, "pipeline", pipeline):
            view = portal.View(
                Desktop(source), Tile(0, 640, 480, 0, 0, 640, 480), attempt
            )
        self.addCleanup(view.close)
        return view

    def test_the_first_picture_arrives_on_every_kind_of_attempt(self):
        for attempt in (1, 2, 3):
            picture, outcome = self.view("videotestsrc", attempt).first(
                5, threading.Event()
            )
            self.assertTrue(picture, attempt)
            self.assertEqual(outcome, "ok")

    def test_the_portal_descriptor_is_closed_with_the_capture(self):
        # fdsrc takes a descriptor the way pipewiresrc does and never closes it either.
        read, write = os.pipe()
        self.addCleanup(os.close, write)
        view = self.view(f"fdsrc name=screen fd={read}")
        os.fstat(read)
        view.close()
        with self.assertRaises(OSError):
            os.fstat(read)
        with patch.object(os, "close") as again:
            view.close()
        again.assert_not_called()

    def test_the_pointer_counts_in_pixels_of_the_captured_picture(self):
        source = "videotestsrc ! video/x-raw,width=3840,height=2160"
        desktop = portal.Portal.__new__(portal.Portal)
        desktop.session, desktop.source, desktop.real = "/session", lambda tile: source, {}
        # A monitor at 200 %: 1920 logical pixels, 3840 real ones.
        tile = Tile(7, 1920, 1080, 0, 0, 1440, 810)
        view = portal.View(desktop, tile, 1)
        self.addCleanup(view.close)
        self.assertEqual(view.first(5, threading.Event())[1], "ok")
        desktop.tiles, desktop.trace = [tile], False
        sent = []
        desktop.call = lambda interface, method, values: sent.append(values.unpack()[2:])
        desktop.send("NotifyPointerMotionAbsolute", "(sdd)", (720, 405))
        self.assertEqual(sent, [(7, 1920, 1080)])

    def test_a_retry_is_not_switched_on_after_the_end(self):
        closed = threading.Event()
        closed.set()
        view = self.view("videotestsrc", attempt=2)
        self.assertEqual(view.first(5, closed), (None, "closed"))
        self.assertNotEqual(view.pipe.get_state(Gst.SECOND)[1], Gst.State.PLAYING)


@unittest.skipUnless(portal, "needs PyGObject and GStreamer")
class Pictures(unittest.TestCase):
    """Still pictures of three drawn monitors, the last one with twice the pixels per point."""

    def setUp(self):
        self.lines, self.answered = [], threading.Event()
        tiles = [Tile(n, 640, 480, 480 * n, 0, 480, 360, 640 * n) for n in range(3)]
        self.shown = [self.draw(*size) for size in ((640, 480), (640, 480), (1280, 960))]
        self.stills = stills.Stills(tiles, self.emit)
        self.addCleanup(self.stills.close)
        for index in range(3):
            read = lambda _name, i=index: self.shown[i]
            self.stills.show(index, SimpleNamespace(get_property=read))
        self.have = {}

    def emit(self, **line):
        self.lines.append(line)
        if line.get("done"):
            self.answered.set()

    clock = 0

    def draw(self, width, height, *marks):
        """A black picture with light areas, as the capture delivers it."""
        pixels = bytearray(b"\0\0\0\xff" * (width * height))
        for x, y, w, h in marks:
            for row in range(y, y + h):
                start = (row * width + x) * 4
                pixels[start : start + w * 4] = b"\xff" * (w * 4)
        buffer = Gst.Buffer.new_wrapped(bytes(pixels))
        Pictures.clock += 1
        buffer.pts = Pictures.clock
        caps = f"video/x-raw,format=BGRx,width={width},height={height},framerate=30/1"
        return Gst.Sample.new(buffer, Gst.Caps.from_string(caps), None, None)

    def ask(self, focus=0, **more):
        """The sizes of the pictures that came back, by monitor."""
        self.lines.clear()
        self.answered.clear()
        self.stills.ask({"stills": 1, "focus": focus, "have": self.have, **more})
        self.assertTrue(self.answered.wait(10))
        self.assertNotIn("error", self.lines[-1])
        pictures = [line for line in self.lines if "jpeg" in line]
        for line in pictures:
            self.assertEqual(base64.b64decode(line["jpeg"])[:2], b"\xff\xd8")
            self.have[str(line["index"])] = [line["version"], line["width"]]
        return {p["index"]: (p["width"], p["height"]) for p in pictures}

    def test_only_what_changed_comes_again(self):
        first = {0: (640, 480), 1: (426, 320), 2: (426, 320)}
        self.assertEqual(self.ask(), first)
        self.assertEqual(self.ask(), {})
        # A new frame that shows the same is no news either.
        self.shown[1] = self.draw(640, 480)
        self.assertEqual(self.ask(), {})
        self.shown[1] = self.draw(640, 480, (100, 100, 30, 10))
        self.assertEqual(self.ask(), {1: (426, 320)})
        self.shown = [self.draw(w, h, (9, 9, 50, 50)) for w, h in ((640, 480), (640, 480), (1280, 960))]
        self.assertEqual(self.ask(), first)

    def test_a_new_focus_brings_that_monitor_sharp_and_nothing_else(self):
        self.ask()
        self.assertEqual(self.ask(focus=2), {2: (640, 480)})
        # The first one is known in full size, so the smaller one adds nothing.
        self.assertEqual(self.ask(focus=1), {1: (640, 480)})
        self.assertEqual(self.ask(focus=0), {})

    def test_the_own_window_is_neither_news_nor_visible(self):
        window = [600, 0, 100, 50]
        self.ask(cover=window)
        self.shown[0] = self.draw(640, 480, (610, 5, 20, 20))
        self.assertEqual(self.ask(cover=window), {})
        self.assertEqual(self.ask(cover=[600, 0, 100, 90]), {})
        self.assertEqual(self.ask(), {0: (640, 480), 1: (426, 320)})

    def test_a_monitor_can_change_its_size(self):
        self.ask()
        self.shown[0] = self.draw(320, 240)
        self.assertEqual(self.ask(), {0: (320, 240)})

    def test_a_monitor_without_a_picture_is_left_out(self):
        there, self.shown[1] = self.shown[1], None
        self.assertEqual(set(self.ask()), {0, 2})
        self.assertEqual([s["index"] for s in self.lines[-1]["screens"]], [0, 2])
        self.shown[1] = there
        self.assertEqual(set(self.ask()), {1})

    def test_there_is_one_encoder_per_monitor(self):
        with patch.object(stills, "Coder", wraps=stills.Coder) as made:
            self.ask()
            self.assertEqual(made.call_count, 3)
            self.shown[0] = self.draw(640, 480, (9, 9, 50, 50))
            self.ask()
            self.assertEqual(made.call_count, 3)


if __name__ == "__main__":
    unittest.main()

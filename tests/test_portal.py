"""The capture of one monitor. Needs the system Python with GStreamer."""

import os
import threading
import unittest
from unittest.mock import patch

from buddy.monitors import Tile

try:
    from buddy import portal
    from buddy.mutter import Gst
except (ImportError, ValueError):  # The engine's own environment has neither of them.
    portal = None
else:
    Gst.init(None)


class Desktop:
    def __init__(self, source):
        self.source = lambda tile: source


@unittest.skipUnless(portal, "needs PyGObject and GStreamer")
class Capture(unittest.TestCase):
    def view(self, source, attempt=1):
        def pipeline(source, *_):
            return Gst.parse_launch(f"{source} ! appsink name=frames sync=false")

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

    def test_a_retry_is_not_switched_on_after_the_end(self):
        closed = threading.Event()
        closed.set()
        view = self.view("videotestsrc", attempt=2)
        self.assertEqual(view.first(5, closed), (None, "closed"))
        self.assertNotEqual(view.pipe.get_state(Gst.SECOND)[1], Gst.State.PLAYING)


if __name__ == "__main__":
    unittest.main()

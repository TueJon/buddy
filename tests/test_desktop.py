"""How all monitors are captured and pointed at. Needs the system Python with GStreamer."""

import threading
import unittest

try:
    from buddy import gnome
    from buddy.mutter import RD, SC, GLib
except (ImportError, ValueError):  # The engine's own environment has neither of them.
    gnome = None


def mode(width, height, current):
    return ("", width, height, 60.0, 1.0, [1.0], {"is-current": True} if current else {})


# On the left a turned monitor, on the right one with a scale of 200 %.
STATE = (
    1,
    [
        (("A-1", "", "", ""), [mode(3840, 2160, False), mode(1920, 1080, True)], {}),
        (("B-1", "", "", ""), [mode(3840, 2160, True)], {}),
    ],
    [
        (0, 0, 1.0, 1, True, [("A-1", "", "", "")], {}),
        (1080, 200, 2.0, 0, False, [("B-1", "", "", "")], {}),
    ],
    {"layout-mode": 1},
)


class Bus:
    """Mutter's answers, and what was asked."""

    def __init__(self, state=STATE, changes=False):
        self.asked, self.streams, self.heard = [], {}, {}
        self.state, self.changes = state, changes

    def signal_subscribe(self, service, interface, signal, path, *rest):
        self.heard[signal] = rest[-1]
        if signal == "PipeWireStreamAdded":
            self.streams[path] = rest[-1]

    def call(self, service, path, interface, method, args=None):
        args = args.unpack() if args else ()
        self.asked.append((method, args))
        if method.startswith("Record"):
            return (f"/stream/{sum(m.startswith('Record') for m, _ in self.asked)}",)
        if method == "Start":
            for number, (stream, added) in enumerate(self.streams.items()):
                added(None, None, stream, None, None, GLib.Variant("(u)", (40 + number,)))
        if method == "GetCurrentState" and self.changes and "MonitorsChanged" in self.heard:
            self.heard["MonitorsChanged"]()
        if method == "Get":
            return ({"size": (640, 400)},) if args[1] == "Parameters" else ("id",)
        return {
            "GetCurrentState": self.state,
            "CreateSession": ("/session",),
        }.get(method, ())


@unittest.skipUnless(gnome, "needs PyGObject and GStreamer")
class AllMonitors(unittest.TestCase):
    def setUp(self):
        self.start(Bus())

    def start(self, bus):
        self.bus = bus
        self.desktop = desktop = gnome.Desktop.__new__(gnome.Desktop)
        desktop.bus, desktop.call = bus, bus.call
        desktop.closed, desktop.paths, desktop.real = threading.Event(), {}, {}
        desktop.pointer_ready, desktop.trace = True, False
        desktop.start()

    def recorded(self):
        return [entry for entry in self.bus.asked if entry[0].startswith("Record")]

    def test_every_monitor_is_captured_as_an_area(self):
        # RecordMonitor gives no picture while a window that fills the monitor is shown past
        # the compositor.
        self.assertEqual(
            self.recorded(),
            [
                ("RecordArea", (0, 0, 1080, 1920, {"cursor-mode": 1})),
                ("RecordArea", (1080, 200, 1920, 1080, {"cursor-mode": 1})),
            ],
        )
        self.assertEqual(
            [t.place() for t in self.desktop.tiles],
            [[0, 0, 1080, 1920], [1080, 200, 1920, 1080]],
        )

    def test_a_monitor_whose_mode_is_not_listed_is_captured_as_a_monitor(self):
        serial, (first, second), logical, about = STATE
        small = first[0], first[1][:1], first[2]
        self.start(Bus((serial, [small, second], logical, about)))
        self.assertEqual(
            self.recorded(),
            [
                ("RecordMonitor", ("A-1", {"cursor-mode": 1})),
                ("RecordArea", (1080, 200, 1920, 1080, {"cursor-mode": 1})),
            ],
        )
        self.assertEqual(self.desktop.tiles[0].place(), [0, 0, 640, 400])

    def test_a_change_while_the_monitors_are_read_ends_the_session(self):
        self.assertFalse(self.desktop.closed.is_set())
        self.start(Bus(changes=True))
        self.assertTrue(self.desktop.closed.is_set())

    def point(self, x, y):
        self.desktop.send("NotifyPointerMotionAbsolute", "(sdd)", (x, y))
        return self.bus.asked[-1][1]

    def test_the_last_pixel_stays_on_its_monitor(self):
        turned, large = self.desktop.tiles
        self.desktop.real = {large.node: (3840, 2160)}
        edge = 1e-6
        stream, x, y = self.point(turned.x + turned.w - edge, turned.y + turned.h - edge)
        self.assertEqual((stream, x, y), ("/stream/1", 1079, 1919))
        # Two pixels of the picture are one of the desktop.
        stream, x, y = self.point(large.x + large.w - edge, large.y + large.h - edge)
        self.assertEqual((stream, x, y), ("/stream/2", 3838, 2158))
        self.assertEqual(
            self.point(large.x + large.w / 2, large.y + large.h / 2), ("/stream/2", 1920, 1080)
        )


if __name__ == "__main__":
    unittest.main()

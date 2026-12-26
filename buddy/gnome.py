"""One interactive GNOME session with all active logical monitors."""

import os
import threading
import time
from contextlib import suppress

from .monitors import arrange, locate, places
from .mutter import RD, SC, Gio, GLib
from .seat import emit

V = GLib.Variant
DISPLAY = "org.gnome.Mutter.DisplayConfig"
PROPS = "org.freedesktop.DBus.Properties"


class Desktop:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.closed = threading.Event()
        self.session = None
        self.paths = {}
        self.real = {}
        self.pointer_ready = self.keyboard_ready = False
        self.trace = os.getenv("BUDDY_TRACE_INPUT") == "1"

    def call(self, service, path, interface, method, args=None):
        return self.bus.call_sync(
            service, path, interface, method, args, None, 0, 5000, None
        ).unpack()

    def control(self, method, args=None):
        return self.call(RD, self.session, RD + ".Session", method, args)

    def end_on(self, service, interface, signal, path):
        self.bus.signal_subscribe(
            service, interface, signal, path, None, 0, lambda *_: self.closed.set()
        )

    def start(self):
        # First, so that no change is missed after the monitors were read.
        self.end_on(DISPLAY, DISPLAY, "MonitorsChanged", None)
        state = self.call(
            DISPLAY, "/org/gnome/Mutter/DisplayConfig", DISPLAY, "GetCurrentState"
        )
        if not 1 <= len(state[2]) <= 4:
            raise RuntimeError("One to four logical monitors required. Try --pick.")
        (self.session,) = self.call(
            RD, "/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession"
        )
        self.end_on(RD, RD + ".Session", "Closed", self.session)
        (sid,) = self.call(
            RD, self.session, PROPS, "Get", V("(ss)", (RD + ".Session", "SessionId"))
        )
        (sc,) = self.call(
            SC,
            "/org/gnome/Mutter/ScreenCast",
            SC,
            "CreateSession",
            V("(a{sv})", ({"remote-desktop-session-id": V("s", sid)},)),
        )
        streams = {}

        def added(*event):
            self.paths[event[5].unpack()[0]] = event[2]

        # Each monitor as an area of the desktop, not with RecordMonitor. A window that fills a
        # monitor can go to it past the compositor, and RecordMonitor then gives no picture in
        # ordinary memory: none at the start, or the old one for as long as the window is there.
        # RecordMonitor is left for a monitor whose size is not known.
        cursor = {"cursor-mode": V("u", 1)}
        for (x, y, _, _, _, outputs, _), place in zip(state[2], places(state), strict=True):
            if place:
                method, args = "RecordArea", V("(iiiia{sv})", (*place, cursor))
            else:
                method, args = "RecordMonitor", V("(sa{sv})", (outputs[0][0], cursor))
            (path,) = self.call(SC, sc, SC + ".Session", method, args)
            if place:
                size = place[2:]
            else:
                (about,) = self.call(
                    SC, path, PROPS, "Get", V("(ss)", (SC + ".Stream", "Parameters"))
                )
                size = about["size"]
            streams[path] = {"position": (x, y), "size": size}
            self.bus.signal_subscribe(
                SC, SC + ".Stream", "PipeWireStreamAdded", path, None, 0, added
            )
        self.control("Start")
        deadline = time.monotonic() + 6
        while len(self.paths) < len(streams):
            if time.monotonic() > deadline or self.closed.is_set():
                raise RuntimeError("Missing monitor stream. Try --pick.")
            GLib.MainContext.default().iteration(False)
            time.sleep(0.005)
        self.tiles = arrange(
            [(node, streams[path]) for node, path in self.paths.items()]
        )
        self.video_height = max(t.y + t.h for t in self.tiles)

    def source(self, tile):
        return f"pipewiresrc name=screen path={tile.node} always-copy=true"

    def inside(self, node, x, y):
        """The position, at most on the last pixel of the monitor.

        Mutter rounds a position on an area, and half a pixel more is the next monitor.
        """
        tile = next(t for t in self.tiles if t.node == node)
        width, height = self.real.get(node, (tile.width, tile.height))
        return min(x, width - width / tile.width), min(y, height - height / tile.height)

    def send(self, method, pattern, args, *, interrupted=None):
        if method == "NotifyPointerMotionRelative":
            return
        if method == "NotifyPointerMotionAbsolute":
            node, x, y = locate(self.tiles, *args, self.real)
            args = (self.paths[node], *self.inside(node, x, y))
            if not self.pointer_ready:
                self.control(method, V(pattern, args))
                if self.closed.wait(0.12):
                    raise PermissionError
                self.pointer_ready = True
        elif method == "NotifyKeyboardKeycode" and not self.keyboard_ready and args[1]:
            # Mutter may consume the first event while creating a virtual seat.
            try:
                self.control(method, V(pattern, (42, True)))
            finally:
                self.control(method, V(pattern, (42, False)))
            if self.closed.wait(0.10):
                raise PermissionError
            self.keyboard_ready = True
        if (
            interrupted
            and interrupted.is_set()
            and not (
                method in ("NotifyKeyboardKeycode", "NotifyPointerButton")
                and not args[-1]
            )
        ):
            raise PermissionError
        self.control(method, V(pattern, args))
        if self.trace:
            emit(
                input_event={"method": method, "args": args},
                at=time.time_ns() // 1000000,
            )

    def close(self):
        self.closed.set()
        if self.session:
            with suppress(GLib.Error):
                self.control("Stop")

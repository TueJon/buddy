"""One interactive GNOME session with all active logical monitors."""

import os
import threading
import time
from contextlib import suppress

from .monitors import arrange, locate
from .mutter import RD, SC, Gio, GLib
from .seat import emit
from .visual import NUDGE

V = GLib.Variant
DISPLAY = "org.gnome.Mutter.DisplayConfig"
PROPS = "org.freedesktop.DBus.Properties"


class Desktop:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.closed = threading.Event()
        self.session = None
        self.paths = {}
        self.pointer_ready = self.keyboard_ready = False
        self.trace = os.getenv("BUDDY_TRACE_INPUT") == "1"

    def call(self, service, path, interface, method, args=None):
        return self.bus.call_sync(
            service, path, interface, method, args, None, 0, 5000, None
        ).unpack()

    def control(self, method, args=None):
        return self.call(RD, self.session, RD + ".Session", method, args)

    def start(self):
        _, _, logical, _ = self.call(
            DISPLAY, "/org/gnome/Mutter/DisplayConfig", DISPLAY, "GetCurrentState"
        )
        if not 1 <= len(logical) <= 4:
            raise RuntimeError("One to four logical monitors required. Try --pick.")
        (self.session,) = self.call(
            RD, "/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession"
        )
        for service, interface, signal, path in [
            (RD, RD + ".Session", "Closed", self.session),
            (DISPLAY, DISPLAY, "MonitorsChanged", None),
        ]:
            self.bus.signal_subscribe(
                service, interface, signal, path, None, 0, lambda *_: self.closed.set()
            )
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

        for x, y, _, _, _, outputs, _ in logical:
            (path,) = self.call(
                SC,
                sc,
                SC + ".Session",
                "RecordMonitor",
                V("(sa{sv})", (outputs[0][0], {"cursor-mode": V("u", 1)})),
            )
            (params,) = self.call(
                SC, path, PROPS, "Get", V("(ss)", (SC + ".Stream", "Parameters"))
            )
            streams[path] = {"position": (x, y), "size": params["size"]}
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
        return f"pipewiresrc path={tile.node} always-copy=true"

    def send(self, method, pattern, args, *, interrupted=None):
        if method == "NotifyPointerMotionRelative" and args == NUDGE:
            return  # Never nudge the pointer beyond the monitor.
        if method == "NotifyPointerMotionAbsolute":
            node, x, y = locate(self.tiles, *args)
            args = (self.paths[node], x, y)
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

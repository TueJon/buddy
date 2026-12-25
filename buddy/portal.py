"""Operator-selected Wayland monitor and pointer/keyboard via XDG Desktop Portal."""

import ctypes
import os
import secrets
import sys
import threading
import time
from contextlib import suppress
from functools import partial

from .intake import operate
from .keymap import keys
from .monitors import arrange, locate
from .mutter import Gio, GLib, Gst
from .seat import capture, emit
from .startup import SILENT, Opening, share
from .stills import Stills

BUS = "org.freedesktop.portal.Desktop"
ROOT = "/org/freedesktop/portal/desktop"
REMOTE = "org.freedesktop.portal.RemoteDesktop"
SCREEN = "org.freedesktop.portal.ScreenCast"
V = GLib.Variant
MMAP_THRESHOLD = -3  # M_MMAP_THRESHOLD in malloc.h


def layout():
    sources = (
        Gio.Settings.new("org.gnome.desktop.input-sources")
        .get_value("sources")
        .unpack()
    )
    if len(sources) != 1 or sources[0][0] != "xkb":
        raise RuntimeError("Select one XKB keyboard layout before using local control")
    return sources[0][1]


def pipeline(source, height, width=1440):
    # Pointer mapping uses the entire even-sized tile, including its last column.
    return Gst.parse_launch(
        # The second branch only keeps the newest raw picture, see stills.py.
        f"{source} ! tee name=raw ! queue max-size-buffers=2 leaky=downstream ! videoconvert ! videoscale add-borders=false ! "
        f"video/x-raw,format=I420,width={width},height={height},pixel-aspect-ratio=1/1 ! "
        "vp8enc deadline=1 cpu-used=8 threads=3 keyframe-max-dist=25 target-bitrate=2200000 ! "
        "appsink name=frames sync=false max-buffers=1 drop=false "
        "raw. ! capsfilter caps=video/x-raw ! fakesink name=still sync=false async=false enable-last-sample=true"
    )


class Portal:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.trace = os.getenv("BUDDY_TRACE_INPUT") == "1"
        self.session = None
        self.real = {}
        self.closed = threading.Event()

    def call(self, interface, method, params, path=ROOT):
        return self.bus.call_sync(
            BUS, path, interface, method, params, None, 0, 5000, None
        ).unpack()

    def request(self, interface, method, signature, *args, **options):
        token = "buddy" + secrets.token_hex(10)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{ROOT}/request/{sender}/{token}"
        responses = []
        sub = self.bus.signal_subscribe(
            BUS,
            "org.freedesktop.portal.Request",
            "Response",
            path,
            None,
            0,
            lambda *event: responses.append(event[5].unpack()),
        )
        try:
            options["handle_token"] = V("s", token)
            (handle,) = self.call(
                interface, method, V("(" + signature + "a{sv})", (*args, options))
            )
            if handle != path:
                raise RuntimeError("Unexpected portal request handle")
            deadline = time.monotonic() + 80
            while not responses:
                if (
                    self.closed.is_set()
                    or time.monotonic() > deadline
                    or os.getppid() == 1
                ):
                    raise TimeoutError("Portal closed or timed out")
                GLib.MainContext.default().iteration(False)
                time.sleep(0.01)
            status, data = responses[0]
            if status:
                raise PermissionError("Desktop sharing was cancelled or refused")
            return data
        finally:
            self.bus.signal_unsubscribe(sub)

    def start(self):
        self.session = self.request(
            REMOTE,
            "CreateSession",
            "",
            session_handle_token=V("s", "buddy" + secrets.token_hex(10)),
        )["session_handle"]
        self.bus.signal_subscribe(
            BUS,
            "org.freedesktop.portal.Session",
            "Closed",
            self.session,
            None,
            0,
            lambda *_: self.closed.set(),
        )
        self.request(REMOTE, "SelectDevices", "o", self.session, types=V("u", 3))
        self.request(
            SCREEN,
            "SelectSources",
            "o",
            self.session,
            types=V("u", 1),
            multiple=V("b", True),
            cursor_mode=V("u", 2),
        )
        info = self.request(REMOTE, "Start", "os", self.session, "")
        if info.get("devices", 0) & 3 != 3 or not info.get("streams"):
            raise PermissionError("Grant monitor, keyboard and pointer access")
        self.tiles = arrange(info["streams"])
        self.video_height = max(t.y + t.h for t in self.tiles)

    def source(self, tile):
        return (
            f"pipewiresrc name=screen fd={self.remote_fd()} "
            f"path={tile.node} always-copy=true"
        )

    def remote_fd(self):
        response, fds = self.bus.call_with_unix_fd_list_sync(
            BUS,
            ROOT,
            SCREEN,
            "OpenPipeWireRemote",
            V("(oa{sv})", (self.session, {})),
            None,
            0,
            5000,
            None,
            None,
        )
        return fds.get(response.unpack()[0])

    def send(self, method, pattern, args, *, interrupted=None):
        if method == "NotifyPointerMotionAbsolute":
            values = V("(oa{sv}udd)", (self.session, {}, *locate(self.tiles, *args, self.real)))
        elif method == "NotifyPointerMotionRelative":
            # Never nudge the pointer beyond the selected monitor.
            return
        elif method == "NotifyPointerAxisDiscrete":
            values = V("(oa{sv}ui)", (self.session, {}, *args))
        elif method in ("NotifyPointerButton", "NotifyKeyboardKeycode"):
            values = V("(oa{sv}iu)", (self.session, {}, args[0], int(args[1])))
        else:
            raise ValueError(method)
        self.call(REMOTE, method, values)
        if getattr(self, "trace", False):
            emit(
                input_event={"method": method, "args": values.unpack()[2:]},
                at=time.time_ns() // 1000000,
            )

    def close(self):
        self.closed.set()
        if self.session:
            with suppress(GLib.Error):
                self.call("org.freedesktop.portal.Session", "Close", None, self.session)


class View:
    """The capture of one monitor. Each attempt opens the same authorized node anew."""

    def __init__(self, portal, tile, attempt):
        source = portal.source(tile)
        if attempt % 2 == 0:
            # Request system memory explicitly on every other attempt.
            source += " ! video/x-raw"
        self.attempt = attempt
        self.sizes, self.node = portal.real, tile.node
        self.pipe = pipeline(source, tile.h, tile.w)
        self.sink = self.pipe.get_by_name("frames")
        self.still = self.pipe.get_by_name("still")
        # The element works on a copy of the portal's descriptor and leaves this one open.
        source = self.pipe.get_by_name("screen")
        self.fd = source.get_property("fd") if source else -1

    def size(self):
        """Width and height of the captured picture, in real pixels."""
        caps = self.pipe.get_by_name("raw").get_static_pad("sink").get_current_caps()
        return tuple(caps.get_structure(0).get_value(k) for k in ("width", "height"))

    def trouble(self):
        """Why the pipeline ended, or an empty text."""
        kinds = Gst.MessageType.ERROR | Gst.MessageType.EOS
        if not (msg := self.pipe.get_bus().pop_filtered(kinds)):
            return ""
        if msg.type == Gst.MessageType.EOS:
            return "EOS"
        return msg.parse_error()[0].message[:200]

    def first(self, seconds, closed):
        began = time.monotonic()
        if self.attempt > 1:
            # Let the stream settle before it is switched on. The compositor draws the whole
            # screen once at that moment, and a still screen gives no second chance.
            self.pipe.set_state(Gst.State.PAUSED)
            if closed.wait(0.3):
                return None, "closed"
        if self.pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            return None, self.trouble() or "startup failed"
        while not closed.is_set():
            if sample := self.sink.emit("try-pull-sample", Gst.SECOND // 10):
                self.sizes[self.node] = self.size()
                return sample, "ok"
            if trouble := self.trouble():
                return None, trouble
            if seconds is not None and time.monotonic() - began > seconds:
                break
            closed.wait(0.01)
        return None, SILENT

    def close(self):
        self.pipe.set_state(Gst.State.NULL)
        fd, self.fd = self.fd, -1
        if fd >= 0:
            os.close(fd)


def main():
    # Raw pictures are megabytes each. Their memory goes back to the system instead of into a reserve
    # per thread, that is a third less for three Full HD monitors. Only glibc has the call.
    getattr(ctypes.CDLL(None), "mallopt", lambda *_: 0)(MMAP_THRESHOLD, 1 << 20)
    Gst.init(None)
    name = layout()
    table = keys(name)
    if sys.argv[1:2] == ["--all"]:
        from .gnome import Desktop

        portal = Desktop()
    else:
        portal = Portal()
    if sys.argv[1:] == ["--check"]:
        for interface, prop in (
            (REMOTE, "AvailableDeviceTypes"),
            (SCREEN, "AvailableSourceTypes"),
        ):
            print(
                prop,
                portal.call(
                    "org.freedesktop.DBus.Properties",
                    "Get",
                    V("(ss)", (interface, prop)),
                )[0],
            )
        print("XKB", name, "·", len(table), "characters")
        pipeline("videotestsrc num-buffers=1", 810)
        return
    if len(sys.argv) != 3 or sys.argv[1] not in ("--share", "--all"):
        raise SystemExit("Use buddy-terminal --local")
    limit = int(sys.argv[2])
    opening = stills = None
    loop = GLib.MainLoop()

    def monitor(bus):
        while not portal.closed.is_set():
            if bus.timed_pop_filtered(
                200000000, Gst.MessageType.ERROR | Gst.MessageType.EOS
            ):
                portal.closed.set()

    def show(index, view, first):
        for target, args in (
            (capture, (view.sink, portal.closed, first, index)),
            (monitor, (view.pipe.get_bus(),)),
        ):
            threading.Thread(target=target, args=args, daemon=True).start()
        stills.show(index, view.still)

    try:
        portal.start()
        stills = Stills(portal.tiles, emit)
        # From here on a desktop that is closed ends the wait for pictures too.
        threading.Thread(target=loop.run, daemon=True).start()
        opening = Opening(portal.tiles, partial(View, portal), portal.closed)
        if not share(
            portal,
            opening,
            emit,
            show,
            height=portal.video_height,
            layout=name,
            stills=True,
            tiles=[t.rect() for t in portal.tiles],
            places=[t.place() for t in portal.tiles],
        ):
            return
        operate(
            portal,
            table,
            limit,
            stream=sys.stdin.buffer.raw,
            emit=emit,
            closed_errors=GLib.Error,
            stills=stills.ask,
        )
    finally:
        portal.close()
        loop.quit()
        if stills:
            stills.close()
        if opening:
            opening.close()


if __name__ == "__main__":
    try:
        main()
    except (
        GLib.Error,
        PermissionError,
        RuntimeError,
        TimeoutError,
        ValueError,
    ) as error:
        raise SystemExit(str(error)) from None

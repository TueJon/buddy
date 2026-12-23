"""Operator-selected Wayland monitor and pointer/keyboard via XDG Desktop Portal."""

import os
import secrets
import sys
import threading
import time
from contextlib import suppress

from .intake import operate
from .keymap import keys
from .monitors import arrange, locate
from .mutter import Gio, GLib, Gst
from .seat import capture, emit
from .visual import NUDGE

BUS = "org.freedesktop.portal.Desktop"
ROOT = "/org/freedesktop/portal/desktop"
REMOTE = "org.freedesktop.portal.RemoteDesktop"
SCREEN = "org.freedesktop.portal.ScreenCast"
V = GLib.Variant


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
        f"{source} ! queue max-size-buffers=2 leaky=downstream ! videoconvert ! videoscale add-borders=false ! "
        f"video/x-raw,format=I420,width={width},height={height},pixel-aspect-ratio=1/1 ! "
        "vp8enc deadline=1 cpu-used=8 threads=3 keyframe-max-dist=25 target-bitrate=2200000 ! "
        "appsink name=frames sync=false max-buffers=1 drop=false"
    )


class Portal:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.trace = os.getenv("BUDDY_TRACE_INPUT") == "1"
        self.session = None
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
        return f"pipewiresrc fd={self.remote_fd()} path={tile.node} always-copy=true"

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
            values = V("(oa{sv}udd)", (self.session, {}, *locate(self.tiles, *args)))
        elif method == "NotifyPointerMotionRelative":
            if args == NUDGE:
                return  # Never nudge the pointer beyond the selected monitor.
            method = "NotifyPointerMotion"
            values = V("(oa{sv}dd)", (self.session, {}, *args))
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


def start_video(portal, pipes):
    """Retry only missing first frames, on the same authorized nodes."""
    sources = []
    diagnostics = []
    for index, tile in enumerate(portal.tiles, 1):
        for attempt in (1, 2):
            if portal.closed.is_set():
                raise RuntimeError("Desktop closed during capture startup")
            source = portal.source(tile)
            if attempt == 2:
                # Request system memory explicitly on the fallback path.
                source += " ! video/x-raw"
            pipe = pipeline(source, tile.h, tile.w)
            pipes.append(pipe)
            sink = pipe.get_by_name("frames")
            started = time.monotonic()
            failed = pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE
            first = None if failed else sink.emit("try-pull-sample", 5 * Gst.SECOND)
            elapsed = round(1000 * (time.monotonic() - started))
            detail = "ok"
            if not first:
                detail = "startup failed" if failed else "first frame timeout"
                msg = pipe.get_bus().pop_filtered(
                    Gst.MessageType.ERROR | Gst.MessageType.EOS
                )
                if msg:
                    detail = (
                        msg.parse_error()[0].message[:200]
                        if msg.type == Gst.MessageType.ERROR
                        else "EOS"
                    )
            diagnostics.append(
                {
                    "monitor": index,
                    "size": [tile.width, tile.height],
                    "attempt": attempt,
                    "ms": elapsed,
                    "result": detail,
                }
            )
            if first:
                sources.append((sink, first))
                break
            pipe.set_state(Gst.State.NULL)
            pipes.pop()
            if attempt == 1:
                print(
                    f"PipeWire · Monitor {index} · {detail} · neuer Versuch",
                    file=sys.stderr,
                    flush=True,
                )
                portal.closed.wait(0.25)
        else:
            emit(ready=False, capture=diagnostics)
            return None
    portal.capture_info = diagnostics
    return sources


def main():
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
    pipes = []
    loop = GLib.MainLoop()
    try:
        portal.start()
        sources = start_video(portal, pipes)
        if not sources:
            return
        emit(
            ready=True,
            capture=portal.capture_info,
            height=portal.video_height,
            layout=name,
            tiles=[t.rect() for t in portal.tiles],
            places=[t.place() for t in portal.tiles],
        )
        threading.Thread(target=loop.run, daemon=True).start()

        def monitor(bus):
            while not portal.closed.is_set():
                if bus.timed_pop_filtered(
                    200000000, Gst.MessageType.ERROR | Gst.MessageType.EOS
                ):
                    portal.closed.set()

        for index, (sink, first) in enumerate(sources):
            threading.Thread(
                target=capture, args=(sink, portal.closed, first, index), daemon=True
            ).start()
            threading.Thread(
                target=monitor, args=(pipes[index].get_bus(),), daemon=True
            ).start()
        operate(
            portal,
            table,
            limit,
            stream=sys.stdin.buffer.raw,
            emit=emit,
            closed_errors=GLib.Error,
        )
    finally:
        portal.close()
        loop.quit()
        for pipe in pipes:
            pipe.set_state(Gst.State.NULL)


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

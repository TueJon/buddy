"""Mutter capture and input for a disposable GNOME test session."""

import time
from contextlib import contextmanager

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst

RD = "org.gnome.Mutter.RemoteDesktop"
SC = "org.gnome.Mutter.ScreenCast"


@contextmanager
def stream(encode=False):
    Gst.init(None)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def call(service, path, interface, method, args=None):
        return bus.call_sync(
            service, path, interface, method, args, None, 0, 2000, None
        ).unpack()

    (rd,) = call(RD, "/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession")

    def send(method, args=None):
        call(RD, rd, RD + ".Session", method, args)

    pipe = None
    try:
        (session,) = call(
            RD,
            rd,
            "org.freedesktop.DBus.Properties",
            "Get",
            GLib.Variant("(ss)", (RD + ".Session", "SessionId")),
        )
        (sc,) = call(
            SC,
            "/org/gnome/Mutter/ScreenCast",
            SC,
            "CreateSession",
            GLib.Variant(
                "(a{sv})", ({"remote-desktop-session-id": GLib.Variant("s", session)},)
            ),
        )
        (path,) = call(
            SC, sc, SC + ".Session", "RecordMonitor", GLib.Variant("(sa{sv})", ("", {}))
        )
        nodes = []
        bus.signal_subscribe(
            SC,
            SC + ".Stream",
            "PipeWireStreamAdded",
            path,
            None,
            0,
            lambda *a: nodes.append(a[5].unpack()[0]),
        )
        send("Start")
        until = time.monotonic() + 3
        while not nodes and time.monotonic() < until:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)
        if not nodes:
            raise TimeoutError("no PipeWire stream")
        encoding = (
            "videoconvert ! video/x-raw,format=I420 ! vp8enc deadline=1 cpu-used=8 threads=3 keyframe-max-dist=25 target-bitrate=1800000 ! "
            if encode
            else ""
        )
        pipe = Gst.parse_launch(
            f"pipewiresrc path={nodes[0]} ! videoconvert ! video/x-raw,format=RGB,width=1440,height=900 ! {encoding}appsink name=frames sync=false max-buffers=1 drop={str(not encode).lower()}"
        )
        pipe.set_state(Gst.State.PLAYING)
        yield pipe.get_by_name("frames"), send, path
    finally:
        if pipe:
            pipe.set_state(Gst.State.NULL)
        send("Stop")

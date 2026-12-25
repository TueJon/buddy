"""Single disposable KVM display, video out and bounded physical events in."""

import base64
import json
import os
import subprocess
import sys
import threading
import time

from .mutter import GLib, Gst, stream
from .visual import perform, repeated

lock = threading.Lock()


def emit(**event):
    with lock:
        print(json.dumps(event), flush=True)


def taken(buffer):
    """When the capture took this picture, in microseconds of its own clock, or None.

    The encoder keeps the time, so a frame of the video and a still picture can be compared.
    """
    return None if buffer.pts == Gst.CLOCK_TIME_NONE else buffer.pts // 1000


def capture(sink, done, first=None, index=0):
    while not done.is_set():
        sample = first or sink.emit("try-pull-sample", 100000000)
        first = None
        if not sample:
            continue
        buf = sample.get_buffer()
        stamp = taken(buf)
        emit(
            index=index,
            v=base64.b64encode(buf.extract_dup(0, buf.get_size())).decode(),
            key=not buf.has_flags(Gst.BufferFlags.DELTA_UNIT),
            ts=int(time.monotonic() * 1e6) if stamp is None else stamp,
        )


def main():
    if (
        os.getenv("BUDDY_DISPOSABLE_VM") != "1"
        or subprocess.check_output(["systemd-detect-virt"]).strip() != b"kvm"
    ):
        raise PermissionError("Requires a disposable KVM guest")
    cancel = threading.Event()
    with stream(True) as (sink, send, path):
        keyboard_ready = False

        def dispatch(method, pattern, args):
            nonlocal keyboard_ready
            # This Mutter seat can swallow the first key on device creation.
            # Initialize only for an authorized keyboard action.
            if method == "NotifyKeyboardKeycode" and not keyboard_ready and args[1]:
                try:
                    send(method, GLib.Variant(pattern, (42, True)))
                finally:
                    send(method, GLib.Variant(pattern, (42, False)))
                keyboard_ready = True
                if cancel.wait(0.10):
                    raise PermissionError
            if method == "NotifyPointerMotionAbsolute":
                args = (path, *args)
            send(method, GLib.Variant(pattern, args))

        previous = None

        def act(batch):
            nonlocal previous
            start = time.monotonic()
            try:
                if previous and repeated(previous, batch):
                    emit(state="blocked", reason="repeated input")
                    return
                n = perform(batch, dispatch, cancel)
                if any(step["kind"] != "wait" for step in batch["steps"]):
                    previous = batch
                emit(
                    state="dispatched",
                    steps=n,
                    ms=round(1000 * (time.monotonic() - start)),
                )
            except (
                TypeError,
                KeyError,
                ValueError,
                AttributeError,
                PermissionError,
                GLib.Error,
            ):
                emit(state="blocked")

        emit(ready=True)
        video = threading.Thread(target=capture, args=(sink, cancel), daemon=True)
        video.start()
        task = None
        try:
            for index, line in enumerate(sys.stdin):
                batch = json.loads(line)
                if batch == "stop" or index >= 6 or (task and task.is_alive()):
                    break
                task = threading.Thread(target=act, args=(batch,))
                task.start()
        finally:
            cancel.set()
            if task:
                task.join(2)
            video.join(1)


if __name__ == "__main__":
    main()

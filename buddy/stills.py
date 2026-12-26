"""Sharp still pictures of the monitors, taken straight from the capture.

The small video shows motion. For reading and aiming the planner gets every monitor as a
picture of its own, and only those that changed since the pictures it already has.
"""

import base64
import queue
import threading
from concurrent.futures import ThreadPoolExecutor, wait

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gst, GstVideo  # noqa: E402

from .pictures import contains, covering, edges, fit, paint, same  # noqa: E402
from .seat import taken  # noqa: E402

QUALITY = 75
PATIENCE = 2 * Gst.SECOND
# How often a picture is taken again because Buddy's own window moved meanwhile.
TRIES = 3


class Coder:
    """Turns raw pictures of one kind into JPEGs of one size."""

    def __init__(self, caps, width, height):
        self.size = (width, height)
        self.pipe = Gst.parse_launch(
            "appsrc name=in format=time ! videoscale method=lanczos add-borders=false ! videoconvert ! "
            f"video/x-raw,format=I420,width={width},height={height},pixel-aspect-ratio=1/1,colorimetry=1:4:0:0 ! "
            f"jpegenc quality={QUALITY} ! appsink name=out sync=false"
        )
        self.input, self.output = map(self.pipe.get_by_name, ("in", "out"))
        self.input.set_property("caps", caps)
        self.pipe.set_state(Gst.State.PLAYING)

    def code(self, pixels, meta):
        buffer = Gst.Buffer.new_wrapped(bytes(pixels))
        buffer.pts = 0
        if meta:
            GstVideo.buffer_add_video_meta_full(buffer, 0, *meta)
        self.input.emit("push-buffer", buffer)
        sample = self.output.emit("try-pull-sample", PATIENCE)
        if not sample:
            raise RuntimeError("No still picture")
        done = sample.get_buffer()
        return done.extract_dup(0, done.get_size())

    def close(self):
        self.pipe.set_state(Gst.State.NULL)


class Screen:
    """The newest raw picture of one monitor and the last one that was told apart."""

    def __init__(self, sink, tile):
        self.sink, self.tile = sink, tile
        self.version = 0
        self.pixels = self.cover = self.stamp = self.shape = self.taken = None
        self.coder, self.coded = None, {}

    def look(self, cover):
        """Take in the current picture. The version only counts up when it looks different."""
        sample = self.sink.get_property("last-sample")
        if not sample:
            return False
        buffer, caps = sample.get_buffer(), sample.get_caps()
        info = GstVideo.VideoInfo.new_from_caps(caps)
        meta = GstVideo.buffer_get_video_meta(buffer)
        stride = (meta or info).stride[0]
        shape = (info.width, info.height, stride)
        cover = covering(self.tile, cover, info.width, info.height)
        stamp = (buffer.pts, buffer.offset)
        if (stamp, shape, cover) == (self.stamp, self.shape, self.cover) and buffer.pts != Gst.CLOCK_TIME_NONE:
            return True
        pixels = bytearray(buffer.extract_dup(0, stride * info.height))
        paint(pixels, shape, cover)
        for strip in edges(*shape[:2], info.width / self.tile.width):
            paint(pixels, shape, strip)
        old = shape == self.shape and contains(cover, self.cover)
        if old and cover != self.cover:
            # What newly lies under Buddy's own window is no news, what came out from under it is.
            # A picture that still shows that place must not go out any more.
            paint(self.pixels, shape, cover)
            self.coded = {}
        if not old or not same(self.pixels, pixels, shape, info.width / self.tile.width):
            self.version += 1
            self.pixels, self.coded = pixels, {}
        if shape != self.shape:
            self.drop()
            self.meta = None
            if stride != info.stride[0]:
                self.meta = (info.finfo.format, info.width, info.height, 1, [0, 0, 0, 0], [stride, 0, 0, 0])
        self.caps, self.stamp, self.shape, self.cover = caps, stamp, shape, cover
        self.taken = taken(buffer)
        return True

    def picture(self, focus):
        """The size this monitor deserves now and a function for the picture itself."""
        size = fit(*self.shape[:2], self.tile.width, focus)

        def code():
            if size not in self.coded:
                if not self.coder or self.coder.size != size:
                    # One per monitor. A second one for the other size would keep its memory.
                    self.drop()
                    self.coder = Coder(self.caps, *size)
                try:
                    self.coded[size] = self.coder.code(self.pixels, self.meta)
                except RuntimeError:
                    # What comes out of it later would be taken for the next picture.
                    self.drop()
                    raise
            return self.coded[size]

        return size, code

    def drop(self):
        if self.coder:
            self.coder.close()
        self.coder = None


class Stills:
    """Answers requests for pictures, without holding up the input.

    ``{"stills": 5, "focus": 1, "have": {"0": [7, 1280]}}`` asks for every monitor whose picture
    is newer than version 7 or needs more than 1280 pixels in width. ``focus`` is the monitor
    that gets every pixel. Each picture is a line of its own, and the last line names the version
    of every monitor and when the capture took it, in the time of the video frames.

    ``{"cover": [x, y, width, height]}`` says where Buddy's own window is from now on, also for a
    picture that is just being made.
    """

    def __init__(self, tiles, emit):
        self.tiles, self.emit = tiles, emit
        self.screens = {}
        self.cover = None
        self.requests = queue.Queue()
        self.pool = ThreadPoolExecutor(max(1, len(tiles)))
        threading.Thread(target=self.serve, daemon=True).start()

    def show(self, index, sink):
        self.screens[index] = Screen(sink, self.tiles[index])

    def ask(self, request):
        if "cover" in request:
            self.cover = request["cover"]
        else:
            self.requests.put(request)

    def serve(self):
        while request := self.requests.get():
            number = request.get("stills")
            try:
                focus, have = request.get("focus"), request.get("have") or {}
                work = [
                    self.pool.submit(self.one, number, i, screen, i == focus, have.get(str(i)))
                    for i, screen in sorted(self.screens.items())
                ]
                # Also after a fault in one of them. Two requests never share a monitor.
                wait(work)
                found = [job.result() for job in work]
                self.emit(still=number, done=True, screens=[f for f in found if f])
            except Exception as error:  # The session goes on, the planner gets the small picture.
                self.emit(still=number, done=True, error=str(error)[:200] or type(error).__name__)

    def one(self, number, index, screen, focus, have):
        version, seen = have or (0, 0)
        for _ in range(TRIES):
            cover = self.cover
            if not screen.look(cover):
                return None
            (width, height), code = screen.picture(focus)
            about = {"index": index, "version": screen.version, "ts": screen.taken}
            if version == screen.version and seen >= width:
                return {**about, "new": False}
            jpeg = code()
            if cover == self.cover:
                break
        self.emit(
            still=number,
            **about,
            width=width,
            height=height,
            jpeg=base64.b64encode(jpeg).decode(),
        )
        return {**about, "new": True}

    def close(self):
        self.requests.put(None)
        self.pool.shutdown(wait=False, cancel_futures=True)
        for screen in self.screens.values():
            screen.drop()

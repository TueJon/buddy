"""One paid WebRTC call with fake microphone, drawn monitor and inert input."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def worker():
    import gi

    from buddy.monitors import arrange
    from buddy.portal import Portal, main, pipeline

    gi.require_foreign("cairo")

    def draw(_, ctx, *args):
        ctx.set_source_rgb(0.1, 0.3, 1)
        ctx.arc(1200, 600, 140, 0, 6.284)
        ctx.fill()

    def source(_, height, width):
        pipe = pipeline(
            "videotestsrc pattern=white is-live=true ! video/x-raw,width=1920,height=1080,framerate=6/1 ! cairooverlay name=paint",
            height,
            width,
        )
        pipe.get_by_name("paint").connect("draw", draw)
        return pipe

    class Inert(Portal):
        def __init__(self):
            import threading

            self.session = "/synthetic"
            import os

            self.trace = os.getenv("BUDDY_TRACE_INPUT") == "1"
            self.tiles, self.real = arrange([(1, {"size": (1920, 1080)})]), {}
            self.closed = threading.Event()
            self.video_height = 810

        def start(self):
            pass

        def remote_fd(self):
            return 0

        def call(self, interface, method, params, path=None):
            if method == "NotifyPointerMotionAbsolute":
                _, _, _, self.x, self.y = params.unpack()
            elif method == "NotifyPointerButton" and params.unpack()[-1]:
                print(
                    "HIT"
                    if (self.x - 1200) ** 2 + (self.y - 600) ** 2 < 140**2
                    else "MISS",
                    self.x,
                    self.y,
                    file=sys.stderr,
                    flush=True,
                )

    with (
        patch("buddy.portal.Portal", Inert),
        patch("buddy.portal.pipeline", source),
    ):
        main()


async def test():
    from playwright.async_api import BrowserType

    from buddy.rtc import run
    from buddy.session import Controller

    client = Controller(["mock"])
    audio = Path(sys.argv[1]).resolve(strict=True)
    launch = BrowserType.launch

    async def fake(browser, **kwargs):
        kwargs["args"].extend(
            [
                "--mute-audio",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={audio}%noloop",
            ]
        )
        return await launch(browser, **kwargs)

    with patch.object(BrowserType, "launch", fake):
        stats = await run(
            ["/usr/bin/python3", "-m", "tests.local_synthetic", "--share", "3"],
            None,
            compact=True,
            observe=client.observe,
            local=SimpleNamespace(seconds=21, batches=3),
        )
        client.observe(stats)
        print(client.status)
        assert client.status["actions"] and not stats.get("error")


if __name__ == "__main__":
    if sys.argv[1] == "--share":
        worker()
    else:
        asyncio.run(test())

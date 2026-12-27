"""One paid call of the eager route with a synthetic voice, a drawn terminal and inert input.

python -m tests.eager_trial speech.wav [provider]

The recording is played into the call. The microphone is never opened.
"""

import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

TABS = ((0, 40, 960, 50), (960, 40, 960, 50))


def worker():
    import gi

    from buddy.keymap import keys
    from buddy.monitors import arrange
    from buddy.portal import Portal, main, pipeline

    gi.require_foreign("cairo")
    screen = {"tab": 1, "text": "", "focus": True}
    chars = {codes: c for c, codes in keys("at").items()}
    held = []

    def log(kind, value):
        print(
            "TRIAL", json.dumps([time.time(), kind, value]), file=sys.stderr, flush=True
        )

    def draw(_, ctx, *args):
        def write(x, y, text, size=24, color=(0.9, 0.9, 0.9)):
            ctx.set_source_rgb(*color)
            ctx.select_font_face("monospace")
            ctx.set_font_size(size)
            ctx.move_to(x, y)
            ctx.show_text(text)

        ctx.set_source_rgb(0.05, 0.05, 0.07)
        ctx.paint()
        for i, (x, y, w, h) in enumerate(TABS):
            shade = 0.3 if i == screen["tab"] else 0.13
            ctx.set_source_rgb(shade, shade, shade)
            ctx.rectangle(x + 2, y, w - 4, h)
            ctx.fill()
            write(x + 300, y + 34, ("Coding agent", "user@host: ~")[i])
        write(850, 28, "Terminal", 20)
        if screen["tab"]:
            write(20, 140, "user@host:~$ buddy-terminal --debug")
            write(20, 180, "Live - 1 Bildschirm")
        else:
            write(20, 140, "Coding agent. Type a message to start.")
            ctx.set_source_rgb(0.5, 0.5, 0.5)
            ctx.rectangle(10, 860, 1900, 150)
            ctx.stroke()
            text = screen["text"] + "_"
            for n in range(0, len(text), 120):
                write(
                    30,
                    900 + n // 120 * 34,
                    ("> " if not n else "  ") + text[n : n + 120],
                )

    def source(_, height, width):
        pipe = pipeline(
            "videotestsrc pattern=black is-live=true ! video/x-raw,width=1920,height=1080,framerate=10/1 ! cairooverlay name=paint",
            height,
            width,
        )
        pipe.get_by_name("paint").connect("draw", draw)
        return pipe

    class Inert(Portal):
        def __init__(self):
            self.session = "/synthetic"
            self.trace = False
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
                for i, (x, y, w, h) in enumerate(TABS):
                    if x <= self.x < x + w and y <= self.y < y + h:
                        screen["tab"] = i
                log("click", [round(self.x), round(self.y), screen["tab"]])
            elif method == "NotifyKeyboardKeycode":
                _, _, code, down = params.unpack()
                if not down:
                    held.remove(code)
                    return
                held.append(code)
                char = chars.get(tuple(held))
                if code == 14 or held == [29, 22]:
                    screen["text"] = screen["text"][:-1] if code == 14 else ""
                    log("text", screen["text"])
                    return
                if char and not screen["tab"]:
                    screen["text"] += char
                    log("text", screen["text"])
                elif code == 28:
                    log("enter", screen["text"])

    with (
        patch("buddy.portal.Portal", Inert),
        patch("buddy.portal.pipeline", source),
    ):
        main()


def script(text, seconds):
    """Replace the recognizer by timed words. The planner and the listener stay real."""
    from playwright.async_api import Browser

    from buddy.providers import Eager

    code = """([words, seconds]) => {
      window.WebSocket = class {
        constructor() {
          this.readyState = 1;
          setTimeout(() => this.onmessage({data:JSON.stringify({type:"session.created"})}), 50);
          const wait = setInterval(() => {
            if (!window.stats?.start) return;
            clearInterval(wait);
            words.forEach((delta, i) => setTimeout(() => this.onmessage({data:JSON.stringify({
              type:"conversation.item.input_audio_transcription.delta", item_id:"a", delta})}),
              (i + 1) / words.length * seconds * 1000 + 400));
          }, 20);
        }
        send() {}
        close() { this.readyState = 3; this.onclose({}); }
      };
    }"""
    words = [" " + word for word in text.split()]
    create = Browser.new_page

    async def new_page(browser, **options):
        page = await create(browser, **options)
        await page.add_init_script(f"({code})({json.dumps([words, seconds])})")
        return page

    Browser.new_page = new_page
    Eager.offer = lambda *_: "scripted"


async def test():
    from buddy.local import SERVICES
    from buddy.providers import Eager
    from buddy.rtc import run

    audio = Path(sys.argv[1]).resolve(strict=True)
    name = sys.argv[2] if len(sys.argv) > 2 else "eager"
    from buddy.debug import Trace

    trace = Trace(Path(os.environ["TRACE"])) if os.getenv("TRACE") else None
    # Nothing of a trial may reach the desktop or the speakers of the host.
    os.environ["PULSE_SERVER"] = "unix:/nonexistent"
    os.environ["ALSA_CONFIG_PATH"] = "/dev/null"
    Eager.tell = lambda _, text, lock=None: print("TELL", text, lock or "", flush=True)
    if text := os.getenv("SCRIPT"):
        script(text, float(os.environ["SPEECH"]))
    stats = await run(
        ["/usr/bin/python3", "-m", "tests.eager_trial", "--share", "40"],
        audio,
        compact=True,
        local=SimpleNamespace(
            seconds=int(os.getenv("SECONDS_LIVE", "34")), batches=40, trace=trace
        ),
        provider=SERVICES[name][2](**json.loads(os.getenv("OPTIONS", "{}"))),
    )
    origin = stats["timeOrigin"] / 1000
    keep = (
        "start",
        "end",
        "heard",
        "spoken",
        "error",
        "stopped",
        "meter",
        "ready",
        "late",
        "corrections",
    )
    print(
        "STATS",
        json.dumps(
            {"origin": origin, **{k: stats.get(k) for k in keep}}, ensure_ascii=False
        ),
    )
    for h in stats["history"]:
        print("STEP", json.dumps(h, ensure_ascii=False)[:400])


if __name__ == "__main__":
    worker() if sys.argv[1] == "--share" else asyncio.run(test())

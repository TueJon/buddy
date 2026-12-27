"""One supervised session for a graphical client.

The client starts this process, reads one JSON event per line from standard output and
writes one JSON command per line. Closing standard input ends the session. The provider
key comes from the environment and is never part of an event.

Events   early, stage, live, level, heard, understood, act, delivered, result, click, say, refused,
         quota, warn, screens, end
         screens lists the monitors without a picture, {"missing": [{"number": 1, "where":
         "left"}]}, whenever that changes. An unclear position is an empty text.
         early says that the user can speak already, although the session is not live yet
Commands {"do": "stop"}, {"do": "mute", "on": true}, {"do": "say", "text": "..."},
         {"do": "cover", "box": [x, y, width, height]} where the client's own window is,
         {"do": "pointer", "at": [x, y]} when the pointer of the user comes to another monitor,
         {"do": "typing", "on": true} while the user types to Buddy
"""

import asyncio
import fcntl
import json
import os
import signal
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

from .early import Early
from .monitors import project
from .unseen import whereabouts

OVERLAY = (
    "A plain grey rectangle in the picture hides your own floating status window. Ignore it "
    "and never aim at it. If something the user needs must lie beneath it, ask them to move "
    "that window. You belong to an app that is itself called Buddy. Its window has exactly the "
    "title Buddy and two tabs, Buddy and History (Verlauf). When the user asks for the app, use "
    "it like any other window, for example to open its History tab or its menu. If it is not "
    "visible, launch the app Buddy, it then comes to the front. In it never press Yes, No, Stop, "
    "the microphone or the round button and never type into its text field. Those are for the "
    "user alone. This holds for that one window only. Buddy is also an ordinary word and a "
    "nickname: treat every other window, tab, file, chat or person of that name like anything "
    "else. A user who says Buddy may simply be talking to you."
)
# A forgotten text field must not hold Buddy back for ever.
PATIENCE = 60
# Estimated dollars per minute of a session. See docs/local.md for the measurements.
RECOGNITION, VOICE, PLANNER = 0.017, 0.07, 0.30
# What the details window shows of each answer of the planner.
PLAN = ("response", "ms", "speaking", "stale", "behind", "heard", "seen", "aim", "steps", "effect", "say", "model")
CHECKS = {"check": 0.0045, "api": 0.15, "codex": 0.0, "off": 0.0}


def models(options):
    """What each part of a session with these options uses: role, model and access."""
    from .providers import CHECKING, LISTENING, RECOGNIZING, SPEAKING, brain

    voice = options.get("provider") == "eager"
    used = [("voice", SPEAKING, "api") if voice else ("recognition", RECOGNIZING, "api")]
    way, model, _effort = brain(options)
    used.append(("planner", model, way))
    listener = options.get("listener")
    if listener != "off":
        model = CHECKING if listener == "check" else LISTENING
        used.append(("check", model, "codex" if listener == "codex" else "api"))
    return used


def rate(options):
    """Estimated API cost per minute with these options."""
    cost = VOICE if options.get("provider") == "eager" else RECOGNITION
    cost += PLANNER if options.get("planner") == "api" else 0
    return cost + CHECKS.get(options.get("listener"), 0)


class Feed:
    """Stands where a debug trace goes and turns the engine's own events into a stream.

    With a recorder it also writes them down. ``channels`` names the media that are kept:
    microphone, reply and screen.
    """

    LIVE = """() => {
      let heard = 0, spoken = 0;
      setInterval(() => {
        const s = window.stats || {};
        const words = (s.heard || "").slice(heard), voice = (s.spoken || "").slice(spoken);
        heard += words.length; spoken += voice.length;
        window.feedLive({db:window.micLevel ? window.micLevel() : -100, heard:words, spoken:voice});
      }, 80);
    }"""

    def __init__(self, write, recorder=None, channels=()):
        self.write, self.recorder, self.channels = write, recorder, tuple(channels)
        self.page = None
        self.hands_until = 0.0
        self.aims = {}
        # Where the monitors lie that a model gets to see now.
        self.seen = lambda: []

    def media(self, name, chunk):
        if self.recorder and name in self.channels:
            self.recorder.media(name, chunk)

    async def attach(self, page):
        self.page = page
        await page.expose_function("feedLive", self.live)
        await page.expose_function("traceEvent", self.event)
        await page.expose_function("traceChunk", self.media)
        await page.evaluate(Path(__file__).with_name("debug.js").read_text())
        await page.evaluate(
            """channels => {
              const record = window.debugTrace.record;
              window.debugTrace.record = (name, track) => { if (channels.includes(name)) record(name, track); };
            }""",
            list(self.channels) if self.recorder else [],
        )
        await page.evaluate(self.LIVE)

    def live(self, data):
        self.write("level", v=max(0.0, min(1.0, (data["db"] + 55) / 45)))
        if data["heard"]:
            self.write("heard", text=data["heard"])
        if data["spoken"]:
            self.write("say", text=data["spoken"], ask=False, part=True)

    def event(self, kind, data=None, at=None):
        if self.recorder:
            try:
                self.recorder.event(kind, data, at)
            except OSError:
                # A full disk must not end a session that only keeps a log.
                if self.channels:
                    raise
                self.recorder = None
        if kind == "microphone":
            self.write("stage", stage="screens", microphone=data.get("label"))
        elif kind == "desktop":
            self.write("stage", stage="connect", screens=len(data.get("tiles") or [1]))
        elif kind == "ask":
            self.write("look", boxes=self.seen())
        elif kind == "plan":
            self.write("plan", **{k: data.get(k) for k in PLAN})
        elif kind == "provider.error":
            self.write("trouble", text=str(data.get("message"))[:300])
        elif kind == "request":
            self.aims = {data.get("call"): (data.get("args") or {}).get("aim") or ""}
        elif kind == "dispatch":
            steps = [s for s in data["steps"] if s["kind"] != "wait"]
            if steps:
                self.hands_until = float("inf")
                self.write("act", aim=data.get("aim") or "", steps=steps)
        elif kind == "delivered":
            self.hands_until = time.monotonic() + 1
            self.write("delivered")
        elif kind == "result":
            payload = data["payload"]
            if payload.get("state") != "sent":
                aim, why = self.aims.get(data.get("call"), ""), reason(payload.get("reason"))
                self.write("result", state=payload.get("state"), aim=aim, why=why)
        elif kind == "ear":
            if not data.get("same") and data.get("heard"):
                self.write("understood", text=data["heard"])
        elif kind == "correction":
            self.write("result", state="corrected")
        elif kind == "input":
            args = data["args"]
            if data["method"] == "NotifyPointerButton" and args[-1]:
                self.write("click")

    def own_input(self):
        """Whether Buddy itself is using the pointer and keyboard, or did a moment ago.

        It can reach its own window. An answer that arrives now may be its own click, and it
        must never confirm its own question.
        """
        return time.monotonic() < self.hands_until

    def tell(self, text, lock=None):
        """An answer or a question of the silent route. A lock names what waits for a yes."""
        self.write("say", text=text, ask=bool(lock) or text.strip().endswith("?"), lock=lock)


def reason(text):
    """A stable code for a refused input, empty when the user's own words caused it."""
    text = (text or "").lower()
    if "status window covers" in text:
        return "covered"
    if "target changed" in text or "took the place" in text:
        return "changed"
    if "no picture" in text:
        return "unseen"
    return "" if not text or "the user" in text or "superseded" in text else "refused"


def explain(error, name=""):
    """A stable code for the client, which owns the wording."""
    text = str(error).splitlines()[0][:300] if str(error) else ""
    low = text.lower()
    if name in ("MicError",):
        code = "microphone"
    elif name == "CaptureError" or "monitor" in low or "desktop stream" in low:
        code = "screens"
    elif "desktop authorization" in low:
        code = "refused"
    elif "401" in low or "invalid_api_key" in low or "incorrect api key" in low:
        code = "key"
    elif "codex" in low and "429" in low:
        code = "crowded"
    elif "codex" in low and ("unreachable" in low or "disconnected" in low):
        code = "network"
    elif "429" in low or "quota" in low or "billing" in low:
        code = "quota"
    elif "codex" in low:
        code = "codex"
    elif "executable" in low or "launch" in low or "browser" in low:
        code = "browser"
    elif name in ("TimeoutError", "ConnectionError", "URLError") or "network" in low:
        code = "network"
    else:
        code = "unknown"
    return {"code": code, "detail": text or name}


async def session(options, write, commands, early=None):
    from .debug import Trace, watch
    from .local import configuration, worker_command
    from .providers import PICTURE, Eager, brain
    from .report import build
    from .rtc import run

    channels = ("microphone", "reply", "screen") if options.get("debug") else ()
    recorder = None
    if channels or options.get("history"):
        try:
            recorder = Trace(folder="sessions")
        except OSError:
            if channels:
                raise
    feed = Feed(write, recorder, channels)
    way, model, effort = brain(options)
    provider = Eager(
        backend=model,
        effort=effort,
        voice=options.get("provider") == "eager",
        planner=way,
        listener=options.get("listener", "check"),
        language=options.get("language", "en"),
        hint=OVERLAY,
        every_key=options.get("keys", True),
        picture=options.get("picture", PICTURE),
        tuning=options.get("tuning"),
    )
    if recorder:
        recorder.event("tuning", provider.tuning)
        recorder.event("planner", {"through": way, "model": model, "effort": effort})
    if sharp := getattr(provider, "sharp", None):
        sharp.hide(options.get("overlay"))
    provider.tell = feed.tell
    if channels:
        watch(provider, recorder)
    warming = asyncio.create_task(asyncio.to_thread(provider.connect))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(sig, stop.set)

    desktop, box = {}, options.get("overlay")
    free = asyncio.Event()
    free.set()

    def mask(ready=None):
        desktop.update(ready or {})
        if not box or not desktop.get("places"):
            return None
        return project(desktop["tiles"], desktop["places"], box)

    async def yielded():
        """Whether an input had to wait because the user was typing to Buddy.

        The keyboard belongs to that text field then, and Buddy's keys would land in it.
        """
        if free.is_set():
            return False
        with suppress(TimeoutError):
            await asyncio.wait_for(free.wait(), PATIENCE)
        return True

    live = False
    quiet = False
    missing = []
    stats = {}
    feed.seen = lambda: [
        list(p) for i, p in enumerate(desktop.get("places") or []) if i not in missing
    ]

    def observe(state):
        nonlocal live, quiet, missing, stats
        stats = state
        if state.get("missing", missing) != missing:
            missing = state["missing"]
            where = whereabouts(desktop["places"])
            write("screens", missing=[{"number": i + 1, "where": where[i]} for i in missing])
        if not live and state.get("ready") and state.get("frames"):
            live = True
            left = state.get("deadline")
            seconds = (left - state["now"]) / 1000 if left else None
            write("live", seconds=seconds, record=str(recorder.path) if recorder else None)
            write("look", boxes=feed.seen())
        if bool(state.get("silent")) != quiet:
            quiet = not quiet
            write("warn", code="silent" if quiet else "heard")

    async def obey():
        nonlocal box
        while command := await commands.get():
            page, do = feed.page, command.get("do")
            if do == "stop":
                break
            if do == "typing":
                free.clear() if command.get("on") else free.set()
                continue
            if do == "mute" and command.get("on") and early:
                early.drop()
            sharp = getattr(provider, "sharp", None)
            if do == "pointer":
                if sharp:
                    sharp.point(command.get("at"))
                continue
            if do == "cover":
                box = command.get("box")
                if sharp:
                    sharp.hide(box)
            if not page:
                continue
            if do == "mute":
                await page.evaluate(
                    "on => { if (on) window.unheard?.(); window.mic?.getAudioTracks().forEach(t => { t.enabled = !on; }); }",
                    bool(command.get("on")),
                )
            elif do == "cover":
                await page.evaluate("r => { window.covered = r; window.cover?.(r); }", mask())
            elif do == "extend" and type(command.get("seconds")) in (int, float):
                # At most a day more at once.
                more = max(0, min(86400, command["seconds"]))
                left = await page.evaluate("s => window.extend?.(s) ?? null", more)
                if left is not None:
                    write("limit", left=left)
            elif do == "say" and isinstance(command.get("text"), str):
                if feed.own_input():
                    write("refused", text=command["text"][:2000])
                    continue
                await page.evaluate("t => window.say?.(t)", command["text"][:2000])
        free.set()
        stop.set()

    local = SimpleNamespace(
        seconds=options.get("seconds", 1800),
        batches=0,
        mic=options.get("microphone") or None,
        mic_check=False,
        trace=feed,
        mask=mask,
        yielded=yielded,
        early=early,
        every_key=options.get("keys", True),
    )
    write("stage", stage="microphone")
    listening = asyncio.create_task(obey())
    try:
        result = await run(
            worker_command(0, options.get("pick", False)),
            None,
            compact=True,
            session=configuration(810),
            observe=observe,
            stop=stop,
            local=local,
            provider=provider,
        )
    finally:
        listening.cancel()
        warming.cancel()
        used = getattr(provider, "used", None)
        if used:
            write("quota", before=used[0], after=used[1])
        if channels:
            with suppress(OSError, ValueError):
                build(recorder.path)
    if result.get("error"):
        return {"reason": "error", "error": explain(result["error"])}
    return {"reason": result.get("stopped", "finished"), "actions": result.get("actions", 0)}


def main():
    # Only events may reach the client's pipe. Everything the engine prints goes to stderr.
    out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    lock = threading.Lock()
    began = time.monotonic()

    def write(event, **fields):
        with lock:
            fields = {"e": event, "t": round(time.monotonic() - began, 2), **fields}
            try:
                out.write(json.dumps(fields, ensure_ascii=False) + "\n")
            except (BrokenPipeError, ValueError):
                pass

    options = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    # The user speaks as soon as they can. Everything else takes seconds.
    early = None
    if not options.get("demo"):
        early = Early(options.get("sound"), options.get("microphone"), lambda: write("early"))
    if words := options.get("keywords"):
        os.environ["BUDDY_KEYWORDS"] = ",".join(words)

    async def serve():
        commands = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def read():
            for line in sys.stdin:
                try:
                    loop.call_soon_threadsafe(commands.put_nowait, json.loads(line))
                except (ValueError, RuntimeError):
                    continue
            try:
                loop.call_soon_threadsafe(commands.put_nowait, None)
            except RuntimeError:
                pass

        threading.Thread(target=read, daemon=True).start()
        if options.get("demo"):
            from .demo import play

            return await play(write, commands, options)
        return await session(options, write, commands, early)

    root = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
    name = "buddy-demo.lock" if options.get("demo") else "buddy.lock"
    with (root / name).open("a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if early:
                early.close()
            write("end", reason="error", error={"code": "busy", "detail": ""})
            return
        try:
            result = asyncio.run(serve())
        except BaseException as error:  # The client must always learn how it ended.
            result = {"reason": "error", "error": explain(error, type(error).__name__)}
            print(type(error).__name__, error, file=sys.stderr)
        if early:
            early.close()
        write("end", **result)
    try:
        out.close()
    except (BrokenPipeError, OSError):
        pass


if __name__ == "__main__":
    main()

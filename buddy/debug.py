"""Private per-run evidence. Never persist signaling, credentials or environment."""

import base64
import itertools
import json
import os
import tempfile
import time
from contextlib import suppress
from pathlib import Path


class Trace:
    def __init__(self, root=None, folder="debug"):
        root = (
            root
            or Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
            / "buddy"
            / folder
        )
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = Path(
            tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=root)
        )
        self.start = time.time_ns() // 1000000
        self.event("start", {"unix_ms": self.start})

    def append(self, name, data):
        with os.fdopen(
            os.open(
                self.path / name,
                os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW,
                0o600,
            ),
            "ab",
        ) as f:
            f.write(data)

    def event(self, kind, data=None, at=None):
        record = {
            "ms": round((at or time.time_ns() / 1e6) - self.start),
            "kind": kind,
            "data": data,
        }
        self.append(
            "events.jsonl", (json.dumps(record, ensure_ascii=False) + "\n").encode()
        )

        if kind == "summary":
            data = {
                field: data.get(field)
                for field in (
                    "heard",
                    "spoken",
                    "error",
                    "stopped",
                    "frames",
                    "actions",
                    "usage",
                    "tokens",
                )
            }
        elif kind == "configuration":
            backend = data.get("delegation", {}).get("responses", {})
            data = [data.get("model", data.get("type")), backend.get("model")]
        elif kind == "model":
            if data.get("error"):
                data = data["error"]
            elif data.get("text") or data.get("transcript"):
                data = data.get("text") or data["transcript"]
            else:
                return
        elif kind in {"chunk", "input", "transport"}:
            return
        text = json.dumps(data, ensure_ascii=False)
        self.append(
            "timeline.txt", f"{record['ms'] / 1000:9.3f}s  {kind}  {text}\n".encode()
        )

    def media(self, name, chunk):
        if name not in ("microphone", "screen", "reply"):
            raise ValueError("Invalid media channel")
        self.append(name + ".webm", base64.b64decode(chunk, validate=True))

    async def attach(self, page):
        await page.expose_function("traceEvent", self.event)
        await page.expose_function("traceChunk", self.media)
        page.on("pageerror", lambda e: self.event("browser.error", str(e)[:500]))
        await page.evaluate(Path(__file__).with_name("debug.js").read_text())


def watch(provider, trace):
    """Keep exactly what the planner and the check get and answer, one numbered file each.

    The files are written after the answer, so that debugging does not slow the session down.
    """
    from .providers import ALONE

    plan, hear, clips = provider.plan, provider.hear, itertools.count(1)
    look, looks = provider.look, itertools.count(1)
    (trace.path / "models").mkdir(mode=0o700)

    def call(name, run, request, sent, media, data, kept=()):
        began = time.time_ns() / 1e6
        note = {"name": name, "ms": round(began - trace.start), **sent}
        try:
            note["answer"] = run(request)
            return note["answer"]
        except Exception as error:
            note["error"] = f"{type(error).__name__}: {error}"[:500]
            raise
        finally:
            note["took"] = round(time.time_ns() / 1e6 - began)
            with suppress(OSError, ValueError):
                if data:
                    note["file"] = name + media
                    trace.append("models/" + note["file"], base64.b64decode(data))
                if kept:
                    note["sent"] = "\n\n".join(text for text, _ in kept)
                    note["pictures"] = []
                for picture in (p for _, pictures in kept for p in pictures):
                    file = f"{name}-{len(note['pictures']) + 1}{media}"
                    trace.append("models/" + file, base64.b64decode(picture["jpeg"]))
                    note["pictures"].append(
                        {"file": file, "monitor": picture["index"] + 1}
                        | {k: picture[k] for k in ("width", "height")}
                    )
                text = json.dumps(note, ensure_ascii=False, indent=1)
                trace.append(f"models/{name}.json", text.encode())

    def planned(request):
        body = provider.request(request)
        if not (trace.path / "instructions.txt").exists():
            with suppress(OSError):
                trace.append("instructions.txt", body["instructions"].encode())
        sent = {
            "model": body["model"],
            "through": provider.planner,
            "sent": (ALONE if provider.planner == "codex" else "")
            + body["input"][0]["content"][0]["text"],
        }
        picture = (request.get("image") or "").partition(",")[2]
        kept = []
        if getattr(provider, "sharp", None):
            # Every message of this call with the pictures that were new in it.
            request["keep"] = lambda *message: kept.append(message)
        try:
            return call(request["id"], plan, request, sent, ".jpg", picture, kept)
        finally:
            request.pop("keep", None)

    def heard(clip):
        sent = {"through": provider.listener, "sent": clip["before"]}
        if provider.listener == "check":
            sent["sent"] = provider.spelling()
        return call(f"check{next(clips)}", hear, clip, sent, ".wav", clip["audio"])

    def looked(request):
        sent = {"through": provider.planner, "sent": provider.glance(request)}
        picture = (request.get("image") or "").partition(",")[2]
        return call(f"look{next(looks)}", look, request, sent, ".jpg", picture)

    provider.plan, provider.hear, provider.look = planned, heard, looked

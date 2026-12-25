"""Lets the Buddy app on a phone start and steer the work on an Android device.

    python -m buddy.android_server [CONFIG]

The config (mode 600) names the private address to listen on, a token and the devices:
{"bind": "100.x.y.z", "port": 8791, "token": "...", "devices": {"pixel8": {"name": "Pixel 8",
"serial": "100.x.y.z:5555", "apps": {"settings": "com.android.settings"}}}}
"""

import hmac
import json
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .android import Device, Stop, ears, listen, run, warm, yes
from .codex import Codex
from .ui.secrets import from_file

CONFIG = Path.home() / ".config/buddy/android.json"
LIMIT = 4_000_000  # Two minutes of 16 kHz speech.
PATIENCE = 60  # Seconds to answer a question. Silence is a no.


class Busy(Exception):
    pass


class Work:
    """One request at a time, and what the app shows about it."""

    def __init__(self, devices, codex, device=Device, hear=listen, work=run, ready=warm, service=None):
        self.devices, self.codex, self.service = devices, codex, service
        self.device, self.hear, self.work, self.ready = device, hear, work, ready
        self.lock = threading.Lock()
        self.hands = threading.Lock()  # Android allows one screen reader at a time.
        self.cancel, self.answered = threading.Event(), threading.Event()
        self.yes, self.number = False, 0
        self.state = {"id": 0, "phase": "idle", "heard": "", "note": "", "question": "", "number": 0, "say": "", "ok": None}

    def start(self, name, text=None, wav=None):
        entry = self.devices[name]
        with self.lock:
            if self.state["phase"] not in ("idle", "done"):
                raise Busy
            self.number += 1
            self.cancel = threading.Event()
            self.state = {"id": self.number, "phase": "hearing", "heard": text or "", "note": "",
                          "question": "", "number": 0, "say": "", "ok": None}
        threading.Thread(target=self.turn, args=(entry, text, wav), daemon=True).start()
        return self.number

    def words(self, wav):
        with tempfile.NamedTemporaryFile(suffix=".wav") as file:
            file.write(wav)
            file.flush()
            return self.hear(self.service, file.name)

    def turn(self, *request):
        with self.hands:  # The one before may still be letting go of the phone.
            self.go(*request)

    def go(self, entry, text, wav):
        phone = None
        # The connection takes most of a second. It is made while the recording is understood.
        link = ThreadPoolExecutor(1)
        joined = link.submit(self.device, entry["serial"], entry["apps"])
        try:
            text = text or self.words(wav)
            self.state["heard"] = text
            if not text:
                return self.end(False, "Ich habe nichts verstanden.")
            self.state["phase"] = "working"
            phone = joined.result()
            phone.wake()
            result = self.work(phone, self.codex, text, log=self.log, confirm=self.ask, cancel=self.cancel)
            self.end(result["ok"], "Gestoppt." if self.cancel.is_set() else result["say"])
        except Exception as error:  # The app must hear about every failure.
            self.end(False, f"Stopped: {error}"[:300])
        finally:
            link.shutdown()
            if not joined.exception():
                phone = joined.result()
                phone.close()
                self.ready(self.codex, phone)

    def prepare(self):
        """Before the first request: learn the phones and have the conversations ready."""
        for entry in self.devices.values():
            try:
                phone = self.device(entry["serial"], entry["apps"])
                phone.close()
                self.ready(self.codex, phone)
            except (Stop, OSError, subprocess.TimeoutExpired):
                pass  # A phone that is away now is connected when it is asked for.

    def end(self, ok, say):
        self.state.update(phase="done", ok=ok, say=say, question="")

    def log(self, line):
        self.state["note"] = json.loads(line)["seen"]

    def ask(self, question):
        self.yes = False
        self.answered.clear()
        # Each question has its own number, so that a second tap cannot answer the next one.
        self.state.update(question=question, number=self.state["number"] + 1, phase="asking")
        waited = 0
        while not self.answered.wait(0.2) and not self.cancel.is_set() and waited < PATIENCE:
            waited += 0.2
        good = self.answered.is_set() and self.yes and not self.cancel.is_set()
        self.state.update(question="", phase="working")
        return good

    def answer(self, request, number, good):
        """Only counts for the question the app was showing."""
        if self.state["phase"] == "asking" and (request, number) == (self.state["id"], self.state["number"]):
            self.yes = good
            self.answered.set()

    def stop(self):
        self.cancel.set()


def handler(work, token):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, value):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            given = self.headers.get("Authorization", "").encode()
            if hmac.compare_digest(given, f"Bearer {token}".encode()):
                return True
            self.reply(401, {"error": "token"})
            return False

        def do_GET(self):
            if not self.allowed():
                return
            if self.path == "/devices":
                self.reply(200, [{"id": k, "name": v["name"]} for k, v in work.devices.items()])
            elif self.path == "/state":
                self.reply(200, work.state)
            else:
                self.reply(404, {})

        def do_POST(self):
            if not self.allowed():
                return
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= LIMIT:
                return self.reply(413, {})
            body, url = self.rfile.read(size), urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            sound = self.headers.get("Content-Type") == "audio/wav"
            try:
                if url.path == "/say":
                    given = {"wav": body} if sound else {"text": json.loads(body)["text"].strip()[:2000]}
                    if not next(iter(given.values())):
                        return self.reply(400, {"error": "empty"})
                    self.reply(200, {"id": work.start(query["device"], **given)})
                elif url.path == "/answer":
                    shown = int(query["id"]), int(query["number"])
                    work.answer(*shown, yes(work.words(body)) if sound else json.loads(body)["yes"] is True)
                    self.reply(200, {})
                elif url.path == "/stop":
                    work.stop()
                    self.reply(200, {})
                else:
                    self.reply(404, {})
            except Busy:
                self.reply(409, {"error": "busy"})
            except (KeyError, ValueError, TypeError, AttributeError):
                self.reply(400, {"error": "request"})

        def log_message(self, *_):
            pass  # Requests are private.

    return Handler


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else CONFIG
    if path.stat().st_mode & 0o077:
        sys.exit(f"{path} must have mode 600")
    config = json.loads(path.read_text())
    if len(config["token"]) < 32 or config["bind"] in ("", "0.0.0.0", "::"):
        sys.exit("Needs a long token and one private address")
    os.umask(0o077)
    if value := from_file():  # The same key as the desktop app.
        os.environ["OPENAI_API_KEY"] = value
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("Needs the OpenAI key of the desktop app to recognize speech")
    codex = Codex()
    codex.open()
    work = Work(config["devices"], codex, service=ears())
    server = ThreadingHTTPServer((config["bind"], config["port"]), handler(work, config["token"]))
    work.prepare()
    print("ready", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        work.stop()
        codex.close()


if __name__ == "__main__":
    main()

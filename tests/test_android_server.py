import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

try:
    from buddy.android_server import Work, handler
except ImportError:  # The engine's own environment has no PyGObject.
    Work = None

TOKEN = "t" * 40


@unittest.skipUnless(Work, "needs PyGObject")
class Server(unittest.TestCase):
    def setUp(self):
        self.taps = []

        def job(phone, codex, text, log, confirm, cancel):
            log(json.dumps({"seen": "I look"}))
            if text == "send" and confirm("Send?"):
                self.taps.append("send")
            while text == "long" and not cancel.is_set():
                time.sleep(0.01)
            return {"ok": True, "say": text}

        phone = lambda serial, apps: SimpleNamespace(wake=lambda: None, close=lambda: None)
        devices = {"a": {"name": "A", "serial": "s", "apps": {}}}
        work = Work(devices, None, phone, lambda codex, wav: Path(wav).read_text(), job, lambda *_: None)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(work, TOKEN))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, path, body=None, token=TOKEN, kind="application/json"):
        body = json.dumps(body).encode() if isinstance(body, dict) else body
        head = {"Authorization": f"Bearer {token}", "Content-Type": kind}
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, head)) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as error:
            with error:
                return error.code

    def until(self, phase):
        for _ in range(300):
            state = self.call("/state")
            if state["phase"] == phase:
                return state
            time.sleep(0.01)
        self.fail(f"never {phase}: {state}")

    def test_token(self):
        self.assertEqual(self.call("/state", token="wrong"), 401)
        self.assertEqual(self.call("/say?device=a", {"text": "x"}, token=""), 401)

    def test_spoken_request_and_answer(self):
        for words, sent in ((b"Ja, bitte", ["send"]), (b"Nein", [])):
            self.taps.clear()
            number = self.call("/say?device=a", b"send", kind="audio/wav")["id"]
            self.assertEqual(self.until("asking")["heard"], "send")
            self.call(f"/answer?id={number}&number=1", words, kind="audio/wav")
            self.until("done")
            self.assertEqual(self.taps, sent)

    def test_an_old_answer_does_not_count(self):
        number = self.call("/say?device=a", {"text": "send"})["id"]
        self.until("asking")
        self.call(f"/answer?id={number - 1}&number=1", {"yes": True})
        self.call(f"/answer?id={number}&number=0", {"yes": True})
        time.sleep(0.3)
        self.assertEqual(self.call("/state")["phase"], "asking")
        self.call("/stop", {})
        self.until("done")
        self.assertEqual(self.taps, [])

    def test_one_at_a_time_and_stop(self):
        self.call("/say?device=a", {"text": "long"})
        self.until("working")
        self.assertEqual(self.call("/say?device=a", {"text": "x"}), 409)
        self.call("/stop", {})
        self.until("done")

    def test_bad_requests(self):
        for path, body in (("/say?device=b", {"text": "x"}), ("/say?device=a", {"text": ""}), ("/say?device=a", b"[]"), ("/answer?id=x", {"yes": True})):
            self.assertEqual(self.call(path, body), 400, path)


if __name__ == "__main__":
    unittest.main()

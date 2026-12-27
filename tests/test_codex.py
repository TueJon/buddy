import os
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from buddy import codex
from buddy.providers import PLANNING, SPARE

SERVER = """#!/usr/bin/env python3
import json, sys
threads = 0
models = {}
def out(value): print(json.dumps(value), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    p = m.get("params") or {}
    result = {}
    if m["method"] == "thread/start":
        threads += 1
        result = {"thread": {"id": str(threads)}}
        models[str(threads)] = p["model"]
    if m["method"] == "turn/start":
        result = {"turn": {"id": "t"}}
    out({"id": m["id"], "result": result})
    if m["method"] == "turn/start":
        t = p["threadId"]
        if p["input"][0]["text"] == "hang" or models[t] in ("gpt-6.1-terra", p["input"][0]["text"]):
            error = {"message": "Reconnecting... 1/5", "additionalDetails": "last status: 429 Too Many Requests"}
            out({"method": "error", "params": {"threadId": t, "willRetry": True, "error": error}})
            continue
        if p["input"][0]["text"] == "fail":
            out({"method": "error", "params": {"threadId": t, "willRetry": False, "error": {"message": "limit"}}})
        else:
            answer = {"type": "agentMessage", "text": json.dumps({"thread": t})}
            out({"method": "item/completed", "params": {"threadId": t, "item": answer}})
        out({"method": "turn/completed", "params": {"threadId": t}})
"""


class CodexPlan(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        program = Path(folder.name) / "codex"
        program.write_text(SERVER)
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        path = folder.name + os.pathsep + os.environ["PATH"]
        change = patch.dict(os.environ, {"PATH": path})
        change.start()
        self.addCleanup(change.stop)
        self.plan = codex.Codex()
        self.addCleanup(self.plan.close)
        self.plan.open()
        self.role = ("model", "priority", "instructions", "low")

    def ask(self, text="hello"):
        return self.plan.ask(self.role, [{"type": "text", "text": text}], {})

    def test_a_warm_thread_is_used_and_replaced_after_its_turns(self):
        for worker in self.plan.warm(self.role, {}):
            worker.join(5)
        used = [self.ask()["thread"] for _ in range(codex.TURNS - 1)]
        self.assertEqual(set(used), {"1"})
        self.assertNotEqual(self.ask()["thread"], "1")

    def test_a_failure_is_reported_and_the_next_call_works(self):
        with self.assertRaisesRegex(RuntimeError, "limit"):
            self.ask("fail")
        self.assertIn("thread", self.ask())

    def test_old_servers_end_with_their_last_thread(self):
        first = self.plan.servers[0]
        for _ in range(codex.TURNS * codex.THREADS * 2):
            self.ask()
            for _ in range(200):
                if self.plan.idle[self.role]:
                    break
                time.sleep(0.01)
        self.assertLessEqual(len(self.plan.servers), 2)
        self.assertNotIn(first, self.plan.servers)
        first.process.wait(3)
        last = self.plan.servers[-1]
        self.plan.close()
        self.assertIsNotNone(last.process.poll())
        self.plan.idle.clear()
        with self.assertRaisesRegex(RuntimeError, "ended"):
            self.ask()

    def test_a_thread_remembers_what_it_was_shown(self):
        def content(seen):
            seen["turns"] = seen.get("turns", 0) + 1
            shown.append(seen["turns"])
            return [{"type": "text", "text": "hello"}]

        def broken(_seen):
            raise RuntimeError("no picture")

        shown = []
        for worker in self.plan.warm(self.role, {}, 1, content):
            worker.join(5)
        for _ in range(codex.TURNS - 1):
            self.plan.ask(self.role, content, {}, content)
        for _ in range(200):
            if self.plan.idle[self.role]:
                break
            time.sleep(0.01)
        # The next thread starts with an empty memory and gets the opening.
        self.assertEqual(shown, [*range(1, codex.TURNS + 1), 1])
        # Nobody knows what the server kept of a message that failed on the way.
        with self.assertRaisesRegex(RuntimeError, "no picture"):
            self.plan.ask(self.role, broken, {})
        self.plan.ask(self.role, content, {})
        self.assertEqual(shown[-1], 1)

    def test_a_refused_model_rests_and_its_spare_answers_at_once(self):
        self.role = (PLANNING, *self.role[1:])
        begun = time.monotonic()
        self.assertEqual(self.ask()["model"], SPARE[PLANNING])
        # The refused one is not asked again before it has rested.
        with patch.object(self.plan, "question", wraps=self.plan.question) as question:
            self.ask()
            self.assertEqual([call.args[0][0] for call in question.call_args_list], [SPARE[PLANNING]])
            self.plan.resting[PLANNING] = 0
            self.ask()
            self.assertEqual([call.args[0][0] for call in question.call_args_list[1:]], [PLANNING, SPARE[PLANNING]])
        self.assertLess(time.monotonic() - begun, 5)
        with self.assertRaisesRegex(RuntimeError, "429"):
            self.ask(SPARE[PLANNING])

    def test_a_refusal_is_reported_at_once_and_with_its_reason(self):
        begun = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "429"):
            self.ask("hang")
        self.assertLess(time.monotonic() - begun, 3)
        self.assertIn("thread", self.ask())

    def test_sound_files_are_private_and_end_with_the_session(self):
        file = self.plan.sound("QUJD")
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.plan.close()
        self.assertFalse(file.exists())


if __name__ == "__main__":
    unittest.main()

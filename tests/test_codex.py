import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from buddy import codex

SERVER = """#!/usr/bin/env python3
import json, sys
threads = 0
def out(value): print(json.dumps(value), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    p = m.get("params") or {}
    result = {}
    if m["method"] == "thread/start":
        threads += 1
        result = {"thread": {"id": str(threads)}}
    out({"id": m["id"], "result": result})
    if m["method"] == "turn/start":
        t = p["threadId"]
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
        self.role = ("model", "priority", "instructions")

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

    def test_sound_files_are_private_and_end_with_the_session(self):
        file = self.plan.sound("QUJD")
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.plan.close()
        self.assertFalse(file.exists())


if __name__ == "__main__":
    unittest.main()

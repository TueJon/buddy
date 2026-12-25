"""Planner and listener calls through the Codex plan of the signed-in user.

One ``codex app-server`` stays open for the session. A thread answers its first turn
slowly and later ones from its cache, so warm threads are kept and replaced in time.
"""

import base64
import json
import os
import subprocess
import tempfile
import threading
from collections import defaultdict
from pathlib import Path

from .providers import KEYS
from .ui import VERSION

# Nothing but the answer is wanted. Every tool would also add tokens to each turn.
OFF = (
    "shell_tool unified_exec unified_exec_tty apps plugins remote_plugin multi_agent hooks "
    "image_generation view_image goals sleep_tool computer_use browser_use "
    "browser_use_external in_app_browser tool_suggest workspace_dependencies worktrees "
    "collaboration_modes code_mode_host model_catalog_in_context "
    "skill_mcp_dependency_install concurrent_reasoning_summaries personality "
    "shell_snapshot command_sessions_world_state deferred_tool_world_state "
    "realtime_conversation"
).split()
# Each turn stays in its thread. After this many a fresh one is cheaper and clearer.
TURNS = 10


class Codex:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.serial = 0
        self.waiting = {}
        self.turns = {}
        self.idle = defaultdict(list)
        self.folder = tempfile.TemporaryDirectory(prefix="buddy-")

    def open(self):
        command = ["codex", "app-server"]
        for setting in (
            "mcp_servers={}",
            "project_doc_max_bytes=0",
            'web_search="disabled"',
            *(f"features.{name}=false" for name in OFF),
        ):
            command += ["-c", setting]
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=self.folder.name,
            start_new_session=True,
            env={k: v for k, v in os.environ.items() if k not in KEYS},
        )
        threading.Thread(target=self.listen, daemon=True).start()
        info = {"name": "buddy", "title": "Buddy", "version": VERSION}
        self.call("initialize", {"clientInfo": info})
        self.write({"method": "initialized"})

    def write(self, message):
        with self.lock:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()

    def listen(self):
        for line in self.process.stdout:
            message = json.loads(line)
            if "method" not in message:
                box = self.waiting.pop(message.get("id"), None)
                if box:
                    box["reply"] = message
                    box["ready"].set()
                continue
            data = message.get("params") or {}
            turn = self.turns.get(data.get("threadId"))
            if not turn:
                continue
            kind = message["method"]
            if kind == "item/completed" and data["item"].get("type") == "agentMessage":
                turn["text"] = data["item"]["text"]
            elif kind == "thread/tokenUsage/updated":
                turn["usage"] = data["tokenUsage"]["last"]
            elif kind == "error" and not data.get("willRetry"):
                turn["error"] = str(data.get("error", {}).get("message"))[:200]
            elif kind == "turn/completed":
                turn["ready"].set()
        for box in [*self.waiting.values(), *self.turns.values()]:
            box["error"] = "Codex ended"
            box["ready"].set()

    def call(self, method, params=None):
        with self.lock:
            self.serial += 1
            number = self.serial
        box = self.waiting[number] = {"ready": threading.Event()}
        self.write({"id": number, "method": method, "params": params})
        if not box["ready"].wait(12) or "reply" not in box:
            raise TimeoutError("Codex does not answer")
        if "error" in box["reply"]:
            raise RuntimeError(str(box["reply"]["error"].get("message"))[:200])
        return box["reply"]["result"]

    def thread(self, role):
        model, tier, instructions = role
        result = self.call(
            "thread/start",
            {
                "model": model,
                "serviceTier": tier,
                "ephemeral": True,
                "cwd": self.folder.name,
                "sandbox": "read-only",
                "approvalPolicy": "never",
                "baseInstructions": instructions,
                "developerInstructions": "",
            },
        )
        return {"id": result["thread"]["id"], "used": 0}

    def turn(self, thread, content, schema):
        box = self.turns[thread["id"]] = {
            "ready": threading.Event(),
            "text": "",
            "usage": {},
        }
        try:
            self.call(
                "turn/start",
                {
                    "threadId": thread["id"],
                    "effort": "low",
                    "outputSchema": schema,
                    "input": content,
                },
            )
            if not box["ready"].wait(12):
                raise TimeoutError("Codex does not answer")
        finally:
            del self.turns[thread["id"]]
        if box.get("error") or not box["text"]:
            raise RuntimeError(box.get("error") or "Codex gave no answer")
        thread["used"] += 1
        return box["text"], box["usage"]

    def warm(self, role, schema, count=1):
        """Prepare threads whose first, slow turn is already behind them."""

        def prepare():
            try:
                thread = self.thread(role)
                text = [{"type": "text", "text": "Nothing was said yet."}]
                self.turn(thread, text, schema)
                thread["clean"] = True  # It has not heard a request yet.
                self.idle[role].append(thread)
            except (OSError, RuntimeError, TimeoutError, ValueError):
                pass  # The next real call starts its own thread and reports a failure.

        workers = [threading.Thread(target=prepare, daemon=True) for _ in range(count)]
        for worker in workers:
            worker.start()
        return workers

    def ask(self, role, content, schema):
        try:
            thread = self.idle[role].pop()
        except IndexError:
            thread = self.thread(role)
        thread["clean"] = False
        text, usage = self.turn(thread, content, schema)
        if thread["used"] < TURNS:
            self.idle[role].append(thread)
        else:
            self.warm(role, schema)
        return {
            **json.loads(text),
            # Which conversation answered and how many turns it still remembered.
            "thread": thread["id"],
            "turn": thread["used"],
            "input_tokens": usage.get("inputTokens", 0),
            "cached_tokens": usage.get("cachedInputTokens", 0),
            "output_tokens": usage.get("outputTokens", 0),
        }

    def sound(self, wav):
        """A private file for one utterance. The caller removes it."""
        handle, name = tempfile.mkstemp(suffix=".wav", dir=self.folder.name)
        with os.fdopen(handle, "wb") as file:
            file.write(base64.b64decode(wav))
        return Path(name)

    def used(self):
        """Percent of the plan window that is used up, or None."""
        limits = self.call("account/rateLimits/read").get("rateLimits") or {}
        return (limits.get("primary") or {}).get("usedPercent")

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(3)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.folder.cleanup()

"""Planner and listener calls through the Codex plan of the signed-in user.

A thread answers its first turn slowly and later ones from its cache, so warm threads are
kept and replaced in time. ``codex app-server`` holds about four connections per thread until
it ends. A new server therefore takes over now and then, and the old one ends with its last thread.
"""

import base64
import json
import os
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from pathlib import Path

from .providers import KEYS, SPARE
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
# Seconds to wait for one answer.
WAIT = 12
# Seconds a model rests after the plan refused it. Its spare answers meanwhile.
REST = 30
# So many threads start on one server.
THREADS = 8


class Crowded(RuntimeError):
    """The plan takes no more questions for this model right now."""


def silence(reason):
    return TimeoutError("Codex does not answer" + (f": {reason}" if reason else ""))


class Server:
    """One ``codex app-server`` process."""

    def __init__(self, folder):
        self.lock = threading.Lock()
        self.serial = self.begun = self.alive = 0
        self.waiting = {}
        self.turns = {}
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
            cwd=folder,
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
            elif kind == "error":
                error = data.get("error") or {}
                if data.get("willRetry"):
                    # Codex tries again by itself. If that takes too long, this is the reason.
                    turn["reason"] = str(error.get("additionalDetails") or error.get("message"))[:90]
                    # Its own tries take longer than anybody waits, and none of them got through.
                    if "429" in turn["reason"]:
                        turn["crowded"] = True
                        turn["ready"].set()
                else:
                    turn["error"] = str(error.get("message"))[:200]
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
        if not box["ready"].wait(WAIT) or "reply" not in box:
            raise silence(box.get("error"))
        if "error" in box["reply"]:
            raise RuntimeError(str(box["reply"]["error"].get("message"))[:200])
        return box["reply"]["result"]

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(3)
            except subprocess.TimeoutExpired:
                self.process.kill()


class Codex:
    def __init__(self):
        self.lock = threading.Lock()
        self.starting = threading.Lock()
        self.servers = []
        self.idle = defaultdict(list)
        self.resting = {}
        self.folder = tempfile.TemporaryDirectory(prefix="buddy-")

    def open(self):
        self.servers.append(Server(self.folder.name))

    def place(self):
        """The server for one more thread."""
        with self.starting:
            if self.servers and self.servers[-1].begun >= THREADS:
                self.open()
            with self.lock:
                if not self.servers:
                    raise RuntimeError("Codex ended")
                server = self.servers[-1]
                server.begun += 1
                server.alive += 1
        self.sweep()
        return server

    def retire(self, thread):
        with self.lock:
            thread["server"].alive -= 1
        self.sweep()

    def sweep(self):
        """End the old servers without a thread."""
        with self.lock:
            done = [s for s in self.servers[:-1] if not s.alive]
            self.servers = [s for s in self.servers if s not in done]
        for server in done:
            # The answer that just came in must not wait for this.
            threading.Thread(target=server.close, daemon=True).start()

    def thread(self, role):
        model, tier, instructions, effort = role
        # What it was shown so far, for callers that send only news.
        thread = {"server": self.place(), "used": 0, "seen": {}, "effort": effort}
        try:
            thread["id"] = self.begin(thread["server"], model, tier, instructions)
        except BaseException:
            self.retire(thread)
            raise
        return thread

    def begin(self, server, model, tier, instructions):
        result = server.call(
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
        return result["thread"]["id"]

    def turn(self, thread, content, schema):
        server = thread["server"]
        box = server.turns[thread["id"]] = {
            "ready": threading.Event(),
            "text": "",
            "usage": {},
        }
        try:
            begun = server.call(
                "turn/start",
                {
                    "threadId": thread["id"],
                    "effort": thread["effort"],
                    "outputSchema": schema,
                    "input": content,
                },
            )
            if not box["ready"].wait(WAIT):
                raise silence(box.get("reason"))
            if box.get("crowded"):
                self.interrupt(server, thread["id"], begun)
                raise Crowded(f"Codex does not answer: {box['reason']}")
        finally:
            del server.turns[thread["id"]]
        if box.get("error") or not box["text"]:
            raise RuntimeError(box.get("error") or "Codex gave no answer")
        thread["used"] += 1
        return box["text"], box["usage"]

    @staticmethod
    def interrupt(server, thread, begun):
        """Codex would go on asking, and that counts against the plan too."""
        if number := (begun.get("turn") or {}).get("id"):
            end = {"threadId": thread, "turnId": number}
            with server.lock:
                server.serial += 1
                line = {"id": server.serial, "method": "turn/interrupt", "params": end}
            server.write(line)

    @staticmethod
    def spare(role):
        """The same role with the model that answers when the plan refuses this one."""
        model = SPARE.get(role[0])
        return model and (model, *role[1:])

    def answer(self, thread, content, schema):
        """One turn. A thread that failed is not used again.

        ``content`` is a list, or a function that makes it from what the thread was shown.
        """
        try:
            if callable(content):
                content = content(thread["seen"])
            return self.turn(thread, content, schema)
        except BaseException:
            self.retire(thread)
            raise

    def warm(self, role, schema, count=1, content=None):
        """Prepare threads whose first, slow turn is already behind them."""
        content = content or [{"type": "text", "text": "Nothing was said yet."}]

        def prepare():
            try:
                thread = self.thread(role)
                self.answer(thread, content, schema)
                thread["clean"] = True  # It has not heard a request yet.
                self.idle[role].append(thread)
            except (OSError, RuntimeError, TimeoutError, ValueError):
                pass  # The next real call starts its own thread and reports a failure.

        workers = [threading.Thread(target=prepare, daemon=True) for _ in range(count)]
        for worker in workers:
            worker.start()
        return workers

    def take(self, role):
        """An idle thread. Those of an old server go first, so that it can end."""
        with self.lock:
            idle = self.idle[role]
            old = [t for t in idle if t["server"] is not self.servers[-1]] if self.servers else idle
            thread = old[0] if old else idle[-1] if idle else None
            if thread:
                idle.remove(thread)
            return thread

    def forget(self, role, number=None):
        """Drop the idle threads that know a request, or only the one with this number."""
        with self.lock:
            idle = self.idle[role]
            gone = [t for t in idle if (t["id"] == number if number else not t.get("clean"))]
            self.idle[role] = [t for t in idle if t not in gone]
        for thread in gone:
            self.retire(thread)

    def ask(self, role, content, schema, opening=None):
        """The answer of a warm thread. ``opening`` is the first turn of the one that follows.

        A model the plan refuses rests for a while, and its spare gets the question at once.
        """
        spare = self.spare(role)
        if spare and self.resting.get(role[0], 0) > time.monotonic():
            role, spare = spare, None
        try:
            return self.question(role, content, schema, opening)
        except Crowded:
            if not spare:
                raise
            self.resting[role[0]] = time.monotonic() + REST
            return self.question(spare, content, schema, opening)

    def question(self, role, content, schema, opening):
        thread = self.take(role) or self.thread(role)
        thread["clean"] = False
        text, usage = self.answer(thread, content, schema)
        if thread["used"] < TURNS:
            self.idle[role].append(thread)
        else:
            self.retire(thread)
            self.warm(role, schema, content=opening)
        return {
            **json.loads(text),
            # Which conversation answered and how many turns it still remembered.
            "thread": thread["id"],
            "turn": thread["used"],
            "model": role[0],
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
        limits = self.servers[-1].call("account/rateLimits/read").get("rateLimits") or {}
        return (limits.get("primary") or {}).get("usedPercent")

    def close(self):
        with self.starting, self.lock:
            servers, self.servers = self.servers, []
        for server in servers:
            server.close()
        self.folder.cleanup()

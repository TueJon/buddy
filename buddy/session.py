"""One disposable, consent-gated live session for CLI or MCP stdio."""

import argparse
import asyncio
import json
import math
import sys
from contextlib import asynccontextmanager
from copy import deepcopy
from typing import Literal

from .compact import session
from .rtc import run


class Controller:
    def __init__(self, worker, recording=None, *, text_mode=False):
        self.text_mode = text_mode
        self.worker = worker
        self.recording = recording
        self.stop = asyncio.Event()
        self.task = None
        self.status = {"state": "idle"}

    def observe(self, stats):
        if self.stop.is_set():
            return
        self.status = {
            "state": "streaming" if stats.get("bytes") else "connecting",
            "frames": stats.get("frames", 0),
            "sent_bytes": stats.get("bytes", 0),
            "audio_bytes": stats.get("audio", 0),
            "requests": stats.get("requests", 0),
            "actions": stats.get("actions", 0),
            "seconds": stats.get("usage", {}).get("seconds"),
            "tokens": stats.get("tokens"),
            "dispatch_ms": [
                round(h["at"])
                for h in stats.get("history", [])
                if isinstance(h.get("at"), (float, int))
                and math.isfinite(h["at"])
                and h["result"]["state"] == "dispatched"
            ],
            "follow_up_end_ms": round(stats["secondEnd"] - stats["end"])
            if stats.get("secondEnd")
            else None,
            "wait_only": stats.get("waits", 0),
            "last_input": stats.get("result", {}).get("state"),
        }

    async def drive(self, task, follow_up):
        config = deepcopy(session)
        config["delegation"]["responses"]["reasoning"] = {"effort": "none"}
        try:
            result = await run(
                self.worker,
                self.recording,
                session=config,
                compact=True,
                observe=self.observe,
                task=task,
                follow_up=follow_up,
                stop=self.stop,
            )
            self.observe(result)
            state = (
                "failed" if result.get("error") or not result.get("usage") else "ended"
            )
            if self.stop.is_set():
                state = "stopped"
            if state == "ended" and not result.get("actions"):
                state = "no_input"
            reason = (
                result.get("stopped") if state != "failed" else "media or API error"
            )
            self.status.update(state=state, reason=reason)
        except asyncio.CancelledError:
            self.status.update(state="stopped")
            raise
        except Exception as e:  # noqa: BLE001 - never forward provider text to MCP
            self.status.update(state="failed", reason=type(e).__name__)

    async def handle(self, operation, task=None, follow_up=None):
        if operation == "start" and self.task is None and not self.stop.is_set():
            if follow_up is not None and (
                not self.text_mode
                or not isinstance(follow_up, str)
                or not follow_up.strip()
                or len(follow_up) > 500
            ):
                return {"state": "blocked", "reason": "invalid follow-up"}
            if self.text_mode:
                if not isinstance(task, str) or not task.strip() or len(task) > 500:
                    return {"state": "blocked", "reason": "expected a short task"}
            elif task is not None:
                return {"state": "blocked", "reason": "task input disabled"}
            self.status = {
                "state": "connecting"
                if self.recording or self.text_mode
                else "awaiting consent"
            }
            self.task = asyncio.create_task(self.drive(task, follow_up))
        elif operation == "stop":
            self.stop.set()
            if self.task and not self.task.done():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            self.status.update(state="stopped")
        return dict(self.status)


def serve(controller):
    from mcp.server.fastmcp import FastMCP

    @asynccontextmanager
    async def lifetime(_):
        try:
            yield {}
        finally:
            await controller.handle("stop")

    server = FastMCP("buddy", lifespan=lifetime)

    @server.tool()
    async def desktop_session(
        operation: Literal["status", "start", "stop"], task: str | None = None
    ) -> dict:
        """One paid live session on the configured disposable VM. Start only at user request. Status contains counters, never proof of task completion. Stop is final."""
        return await controller.handle(operation, task)

    server.run()


async def foreground(controller, task=None, follow_up=None):
    try:
        print(json.dumps(await controller.handle("start", task, follow_up)), flush=True)
        await controller.task
        print(json.dumps(controller.status), flush=True)
        if controller.status["state"] in ("failed", "no_input"):
            raise SystemExit(1)
    finally:
        await controller.handle("stop")


def main():
    if len(sys.argv) == 1 or sys.argv[1] in (
        "--local",
        "--debug",
        "--all",
        "--mic",
        "--mic-check",
        "--pick",
        "--provider",
        "--seconds",
        "--batches",
        "--check",
        "start",
        "stop",
    ):
        from .local import main as local_main

        return local_main(
            sys.argv[2:] if sys.argv[1:2] == ["--local"] else sys.argv[1:]
        )
    parser = argparse.ArgumentParser()
    parser.add_argument("--mcp", action="store_true")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--microphone", action="store_true")
    source.add_argument("--replay", metavar="SYNTHETIC_WAV")
    source.add_argument(
        "--task",
        action="store_true",
        help="One explicit instruction from stdin or MCP start",
    )
    parser.add_argument(
        "--two-turn",
        action="store_true",
        help="CLI only: second line plays 20 seconds after first recording ends",
    )
    parser.add_argument("worker", nargs="+")
    args = parser.parse_args()
    if args.two_turn and (not args.task or args.mcp):
        parser.error("--two-turn requires --task in foreground mode")
    controller = Controller(args.worker, args.replay, text_mode=args.task)
    if args.mcp:
        serve(controller)
    else:
        task = sys.stdin.readline(502).strip() if args.task else None
        if args.task and (not task or len(task) > 500):
            parser.error("Provide one task up to 500 characters on stdin")
        second = sys.stdin.readline(502).strip() if args.two_turn else None
        if args.two_turn and (not second or len(second) > 500):
            parser.error("Provide a second task up to 500 characters")
        asyncio.run(foreground(controller, task, second))


if __name__ == "__main__":
    main()

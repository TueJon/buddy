"""Offline benchmark of the live host. The model is scripted, media and input are real.

uv run --with numpy python -m tests.synthetic OUTPUT.jsonl scenario=swap,track speed=0,120 ...
"""

import asyncio
import itertools
import json
import math
import os
import struct
import sys
import tempfile
import time
import wave
import zlib
from pathlib import Path
from types import SimpleNamespace

from buddy.local import configuration
from buddy.rtc import run

PEER = Path(__file__).with_name("synthetic_peer.js").read_text()
DEFAULTS = {
    "scenario": "track", "route": "gemini", "targeting": "follow", "lead": 150, "speed": 0,
    "monitors": 1, "radius": 8, "react": 1200, "think": 600, "seed": 1, "trials": 20, "limit": 6,
}  # fmt: skip
# fps is what the scripted provider accepts, pace what the host transmits.
ROUTES = {
    "gemini": {"wire": "gemini", "fps": 1, "sampled": False, "provider": {}},
    "fast": {"wire": "gemini", "fps": 0, "sampled": False, "provider": {"pace": 66}},
    "sampled": {"wire": "openai", "fps": 0, "sampled": True, "provider": {}},
    # The established call.js with its own guards. Targeting options do not apply.
    "delegated": {"wire": "openai", "fps": 0, "sampled": True, "provider": {}},
}


def voice(path):
    """Speech-shaped sound. The scripted peer reacts to its energy, not its words."""
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", ""))
        f.writeframes(b"".join(
            struct.pack("<h", round(9000 * math.sin(i / 24) * abs(math.sin(i / 3800)))) for i in range(192000)
        ))  # fmt: skip


class Mock:
    def __init__(self, page, loop, cell):
        route = ROUTES[cell["route"]]
        self.adapter = None if cell["route"] == "delegated" else route["wire"]
        self.page, self.loop, self.cell, self.route = page, loop, cell, route
        self.params = {k: cell[k] for k in ("targeting", "lead", "radius", "react")} | {
            "provider": route["provider"]
        }

    def configuration(self, height, tiles=None, missing=()):
        self.height, self.origin = height, tiles[0][:2]
        return configuration(height, tiles, missing)

    def offer(self, sdp, _):
        params = {
            "sdp": sdp,
            "height": self.height,
            "origin": self.origin,
            **self.route,
            **self.cell,
        }
        return asyncio.run_coroutine_threadsafe(
            self.page.evaluate(PEER, params), self.loop
        ).result(20)


def percentile(values, q):
    values = sorted(values)
    return (
        round(values[min(len(values) - 1, math.ceil(q * len(values)) - 1)])
        if values
        else None
    )


def score(cell, state, world, peer):
    """Judge only by the observer's log. Timeouts and failed cases stay in the count."""
    ok = [e["ms"] for e in world if e["event"] == "success"]
    trials = sum(e["event"] == "begin" for e in world)
    presses = [e for e in world if e["event"] == "press"]
    calls = {e["id"]: e for e in peer if e["event"] == "call"}
    late, releases, recover = 0, [], []
    for n, c in enumerate(e for e in peer if e["event"] == "correction"):
        after = [e for e in world if e["at"] > c["at"] / 1000]
        end = next((e["at"] for e in after if e["event"] == "begin"), math.inf)
        # A stale press on the old target or any press at all after a stop.
        late += sum(
            e["event"] == "press" and e["at"] < end and e["at"] > c["at"] / 1000 + 0.15
            and (cell["scenario"] == "stop" or e["on"] == "target") for e in after
        )  # fmt: skip
        held = [
            e
            for e in world
            if e["event"] in ("press", "release") and e["at"] <= c["at"] / 1000
        ]
        if held and held[-1]["event"] == "press":
            releases += [
                1000 * e["at"] - c["at"] for e in after if e["event"] == "release"
            ][:1] or [9999]
        recover += [
            1000 * e["at"] - c["at"]
            for e in after
            if e["event"] == "success" and e["at"] < end
        ][:1]
    claims = [e["at"] / 1000 for e in peer if e["event"] == "claim"]
    good = [e["at"] for e in world if e["event"] == "success"]
    false = sum(not any(c - 2 < g <= c for g in good) for c in claims)
    first = next((e["at"] for e in world if e["event"] == "success"), None)
    begin = next((e["at"] for e in world if e["event"] == "begin"), None)
    end = state.get("end") and state["timeOrigin"] + state["end"]
    reasons = {}
    for e in peer:
        if e["event"] == "result" and e["state"] != "sent":
            key = (e.get("reason") or e["state"])[:42]
            reasons[key] = reasons.get(key, 0) + 1
    return {
        **cell, "trials": trials, "success": len(ok), "p50": percentile(ok, 0.5), "p95": percentile(ok, 0.95),
        "ms": [round(v) for v in ok], "presses": len(presses), "wrong": sum(e["on"] == "decoy" for e in presses),
        "miss": sum(e["on"] == "miss" for e in presses), "calls": len(calls), "refused": reasons,
        "retargeted": state.get("retargeted"), "aiming_ms": round(state.get("aiming", 0)), "late_calls": state.get("late"), "post_correction_presses": late,
        "release_ms": [round(v) for v in releases], "recover_ms": [round(v) for v in recover],
        "volume_keys": sum(e["event"] == "key" and e.get("code") in (113, 114, 115) and e["down"] for e in world),
        "claims": len(claims), "false_claims": false, "host_claims": len(state.get("claims", [])),
        "first_during_speech": bool(first and end and 1000 * first < end), "first_ms": first and round(1000 * (first - begin)),
        "voice_bytes": state.get("audio"), "sent": state.get("sent"), "stopped": state.get("stopped"),
        "error": state.get("error"),
        "peer_errors": [e["message"] for e in peer if e["event"] == "error"],
    }  # fmt: skip


def record(out, result):
    with open(out, "a") as f:
        f.write(json.dumps(result) + "\n")


async def session(cell, out, raw=None, attempt=1):
    from playwright.async_api import async_playwright

    loop = asyncio.get_running_loop()
    with tempfile.TemporaryDirectory() as folder:
        path, sound = Path(folder, "world.jsonl"), Path(folder, "voice.wav")
        voice(sound)
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=os.getenv("BUDDY_CHROME"),
                args=["--autoplay-policy=no-user-gesture-required"],
            )
            page = await browser.new_page()
            peer = {}

            state = {}
            began = time.time()
            try:
                worker = [sys.executable, "-m", "tests.synthetic_world", str(path)]
                worker += [
                    str(cell[k])
                    for k in (
                        "scenario",
                        "seed",
                        "speed",
                        "monitors",
                        "trials",
                        "limit",
                    )
                ]
                state = await asyncio.wait_for(
                    run(
                        worker,
                        sound,
                        compact=True,
                        local=SimpleNamespace(seconds=0, batches=0),
                        provider=Mock(page, loop, cell),
                    ),
                    60 + cell["trials"] * (cell["limit"] + 1),
                )
            except Exception as error:  # noqa: BLE001 - a crashed cell is a result
                state = {"error": f"{type(error).__name__}: {error}"[:300]}
            peer = await page.evaluate("[window.peerLog || [], window.peerStats || {}]")
            await browser.close()
        world = (
            [json.loads(line) for line in path.read_text().splitlines()]
            if path.exists()
            else []
        )
    state.setdefault("timeOrigin", 0)
    result = score(cell, state, world, peer[0]) | {
        "received": peer[1].get("received"), "dropped": peer[1].get("dropped"),
        "age_p50": percentile(peer[1].get("ages", []), 0.5), "age_p95": percentile(peer[1].get("ages", []), 0.95),
        "encode_ms": next((e.get("encode_ms") for e in world if e["event"] == "end"), None),
        "fps_in": round(state.get("frames", 0) / max(1, (state.get("stopTime") or 0) - (state.get("ready") or 0)) * 1000, 1),
        "seconds": round(time.time() - began, 1), "load": round(os.getloadavg()[0])
    }  # fmt: skip
    # Host health only, never the outcome, decides whether the timing counts.
    encode = result["encode_ms"]
    result["healthy"] = bool(encode and encode[1] <= 400 and result["fps_in"] >= 28)
    result["attempt"] = attempt
    record(out, result)
    if raw:
        Path(raw).write_text(
            json.dumps({"state": state, "world": world, "peer": peer[0]})
        )
    keep = ("scenario", "route", "targeting", "lead", "speed", "monitors", "seed", "trials", "success", "p50", "p95",
            "wrong", "miss", "post_correction_presses", "false_claims", "error", "healthy")  # fmt: skip
    print(json.dumps({k: result[k] for k in keep}), flush=True)
    return result["healthy"]


async def main(out, *options):
    grid = {k: [v] for k, v in DEFAULTS.items()}
    jobs, raw, attempts = 1, None, 1
    for option in options:
        name, _, value = option.partition("=")
        if name == "jobs":
            jobs = int(value)
        elif name == "attempts":
            attempts = int(value)
        elif name == "raw":
            raw = value
        else:
            grid[name] = [type(DEFAULTS[name])(v) for v in value.split(",")]
    cells = [dict(zip(grid, v, strict=True)) for v in itertools.product(*grid.values())]
    # Interleave the arms so that a change of host load reaches all of them.
    cells.sort(key=lambda c: (c["seed"], zlib.crc32(json.dumps(c).encode())))
    gate = asyncio.Semaphore(jobs)

    async def one(cell):
        async with gate:
            for attempt in range(1, attempts + 1):
                if await session(cell, out, raw, attempt):
                    break

    await asyncio.gather(*(one(c) for c in cells))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))

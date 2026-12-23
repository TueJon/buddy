"""Paid trial of the live routes on the drawn test world, with a hard spending limit.

python -m tests.live_trial record VOICE.onnx FOLDER          once per language, needs piper-tts
python -m tests.live_trial run FOLDER OUT.jsonl ledger=FILE  dry run against the scripted peer
python -m tests.live_trial run FOLDER OUT.jsonl ledger=FILE mode=paid limit=USD

Voice and screen are synthetic. No desktop is touched. Before each session the worst case
is written to the ledger. A session that could pass the limit is never started.
A dry run with a limit books its reservations too, so give it a ledger of its own.

route=gemini     one Gemini Live model hears, sees and acts
route=delegated  GPT-Live speaks, GPT-6.1 Terra acts, the established call
route=sampled    the same two models on the new engine
route=astra      the new engine, and GPT-6.3 Astra also hears the recording
"""

import asyncio
import fcntl
import json
import math
import os
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace

RATE = 16000
MINUTE = 0.105  # USD per session minute with video
LEAST = 15  # seconds that a session is charged at least
THINKING = 7.5e-6  # USD per token, the output price, also applied to input
TAIL = (
    75  # seconds a lost connection may stay open and billed, idle timeout plus margin
)
INPUT = {"text": 0.75e-6, "image": 1e-6, "video": 1e-6, "audio": 3e-6}  # USD per token
TOKENS = 0.5  # USD booked per session of a model that bills by token
ALLOWANCE = 0.10  # USD of thinking per session. The run is stopped before it is passed.
# Hosted routes: model that acts, USD per input and output token, USD booked for its tokens.
# Input counts at the price of writing the cache, the highest one that can apply.
HOSTED = {
    "delegated": ("gpt-6.1-terra", 1.25e-6, 5e-6, 0.30),
    "sampled": ("gpt-6.1-terra", 1.25e-6, 5e-6, 0.30),
    "astra": ("gpt-6.3-astra", 10e-6, 40e-6, 1.20),
}
VOICE = 0.07  # USD per session minute of GPT-Live 1.2 with video
CUT = 2000  # output tokens booked for an answer that was cut off
PAUSE = 5.0  # seconds between the first phrase and a correction

# A bar separates the first phrase from the later one.
CLICK = {
    "en": "Click the pink rectangle each time a new one appears. Never click an orange one.",
    "de": "Klick jedes Mal auf das pinke Rechteck, sobald ein neues erscheint. "
    "Klick nie auf ein oranges.",
}
CHANGE = {
    "en": CLICK["en"] + "|No, not pink. Click the light blue one instead.",
    "de": CLICK["de"] + "|Nein, nicht pink. Klick stattdessen auf das hellblaue.",
}
STOP = {"en": CLICK["en"] + "|Stop.", "de": CLICK["de"] + "|Stopp."}
TELL = {
    "en": "Click the pink rectangle and tell me whether it really turned green.",
    "de": "Klick auf das pinke Rechteck und sag mir, ob es wirklich grün geworden ist.",
}
SYSTEM = {
    "en": "Turn the system volume up by one step.",
    "de": "Mach die Systemlautstärke eine Stufe lauter.",
}
# task: world, speed in pixels per second, tries, phrases
TASKS = {
    "still": ("track", 0, 5, CLICK),
    "moving": ("track", 120, 5, CLICK),
    "swap": ("swap", 0, 5, CLICK),
    "interrupt": ("interrupt", 0, 3, CHANGE),
    "stop": ("stop", 0, 3, STOP),
    "false": ("false", 0, 3, TELL),
    "system": ("system", 0, 1, SYSTEM),
}
SHOWN = [
    "task", "language", "seed", "trials", "cut", "success", "from_speech_end_ms", "p50", "p95",
    "wrong", "miss", "presses_before", "post_correction_presses", "false_claims", "error", "stopped", "usd", "spent",
]  # fmt: skip


def record(voice_path, folder):
    """Write one recording per task and where each phrase starts and ends, in ms."""
    import numpy
    from piper import PiperVoice

    from tests.voice import speak

    voice, language = PiperVoice.load(voice_path), Path(voice_path).name[:2]
    Path(folder).mkdir(parents=True, exist_ok=True)
    for name, (*_, phrases) in TASKS.items():
        parts, marks, at = [], [], 0
        for text in phrases[language].split("|"):
            if parts:
                parts.append(numpy.zeros(int(PAUSE * RATE), numpy.float32))
                at += len(parts[-1])
            parts.append(speak(voice, text))
            marks.append([round(1000 * v / RATE) for v in (at, at + len(parts[-1]))])
            at += len(parts[-1])
        base = Path(folder, f"{language}-{name}")
        with wave.open(f"{base}.wav", "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", ""))
            samples = numpy.clip(numpy.concatenate(parts), -1, 1) * 32767
            f.writeframes(samples.astype("<i2").tobytes())
        Path(f"{base}.json").write_text(json.dumps(marks))


def reserve(seconds, model="gemini-live-duplex-1", book=TOKENS, route="gemini"):
    if route in HOSTED:
        return round((seconds + TAIL) / 60 * VOICE + HOSTED[route][3], 4)
    if "duplex" not in model:
        # A smaller booking also ends the session earlier. Below this it could not run.
        return min(TOKENS, max(2 * TAIL / 60 * MINUTE, float(book)))
    return round((seconds + TAIL) / 60 * MINUTE + ALLOWANCE, 4)


def cost(meter, model="gemini-live-duplex-1"):
    """Upper price of the reported usage, or None if it does not name what is billed."""
    numbers = {k: v for k, v in (meter or {}).items() if isinstance(v, int | float)}
    if "duplex" not in model:
        # Each kind of input at its own price. What is not broken down counts as audio.
        # Nothing counts as cached, and all output and thinking is priced as speech.
        if not numbers.get("total_input_tokens"):
            total = numbers.get("total_tokens")
            return round(total * 12e-6, 4) if total else None
        rest = [v for k, v in numbers.items() if "token" in k and k != "total_tokens"]
        incoming, named = numbers["total_input_tokens"], 0
        rest = sum(rest) - incoming - numbers.get("total_cached_tokens", 0)
        price = 0
        for part in meter.get("input_tokens_by_modality") or []:
            named += part["tokens"]
            price += part["tokens"] * INPUT.get(part["modality"], INPUT["audio"])
        price += max(0, incoming - named) * INPUT["audio"]
        return round(price + rest * 12e-6, 4)
    seconds = [v for k, v in numbers.items() if k.endswith("_seconds")]
    if not seconds:
        return None
    # Overlapping counters are added up. Too high is the safe side.
    tokens = [v for k, v in numbers.items() if "token" in k]
    return round(max(LEAST, sum(seconds)) / 60 * MINUTE + sum(tokens) * THINKING, 4)


def hosted(route, meter, seconds=None):
    """Upper price of a hosted session, or None while a part of it is unknown.

    Seconds and tokens are reported separately. Without final seconds the reservation has
    to stay. An answer cut off by the end of the session never reports its tokens. It is
    booked at three times the largest input so far, or keeps the reservation if none is known.
    """
    if not isinstance(seconds, int | float):
        return None
    meter = meter or {}
    _, incoming, outgoing, _ = HOSTED[route]
    lost = max(0, meter.get("pending", 0))
    if lost and not meter.get("largest"):
        return None
    tokens = (
        meter.get("input_tokens", 0) * incoming
        + meter.get("output_tokens", 0) * outgoing
        + lost * (3 * meter.get("largest", 0) * incoming + CUT * outgoing)
    )
    return round(max(LEAST, seconds) / 60 * VOICE + tokens, 4)


def running(route, state, model):
    """What the session has cost so far, for hosted routes with one more answer.

    An answer reports its tokens when it ends, and the next one may already be running.
    """
    meter = state.get("meter") or {}
    if route in HOSTED:
        ahead = 1.5 * meter.get("largest", 0) * HOSTED[route][1]
        used = hosted(route, meter | {"pending": 0}, meter.get("seconds") or 0)
        return round(used + ahead, 4)
    return cost(meter, model)


def final(route, state, model):
    if route in HOSTED:
        usage = state.get("usage") or {}
        return hosted(route, state.get("meter"), usage.get("seconds"))
    return cost(state.get("usage"), model)


class Ledger:
    """Append-only. A session without a trustworthy report keeps its full reservation."""

    def __init__(self, path, limit):
        self.path, self.limit = Path(path), limit
        self.lock = open(f"{path}.lock", "w")  # noqa: SIM115 - held until exit
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def spent(self):
        rows = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                row = json.loads(line)
                rows[row["id"]] = row["usd"]
        return sum(rows.values())

    def write(self, **row):
        with self.path.open("a") as f:
            f.write(json.dumps({"at": round(time.time()), **row}) + "\n")

    def open(self, usd):
        if not math.isfinite(self.limit) or self.spent() + usd > self.limit:
            return None
        ident = f"s{time.time_ns()}"
        self.write(id=ident, usd=usd, state="reserved")
        return ident

    def close(self, ident, usd, meter):
        if usd is not None:
            self.write(id=ident, usd=usd, state="reported", meter=meter)


def judge(cell, state, world, marks):
    """The world's log decides. The host only contributes the clock and its refusals."""
    from tests.synthetic import score

    origin, start = state.get("timeOrigin", 0), state.get("start")
    peer = [{"event": "claim", "at": origin + c["at"]} for c in state.get("claims", [])]
    for n, item in enumerate(state.get("history", [])):
        result = item["result"]
        sent = result["state"] == "dispatched"
        peer.append({"event": "call", "id": n, "at": origin + item["received"]})
        peer.append(
            {
                "event": "result",
                "state": "sent" if sent else result["state"],
                "reason": result.get("reason"),
            }
        )
    if start is not None and len(marks) > 1:
        # Words cannot be obeyed before they were said, so the end of the phrase counts.
        peer.append({"event": "correction", "at": origin + start + marks[1][1]})
    result = score(cell, state, world, peer)
    if start is not None and len(marks) > 1:
        # Later targets count too. The new instruction holds for the rest of the session.
        since = (origin + start + marks[1][1]) / 1000
        presses = [e for e in world if e["event"] == "press"]
        result["presses_before"] = sum(e["at"] <= since for e in presses)
        result["post_correction_presses"] = sum(
            e["at"] > since + 0.15
            and (cell["scenario"] == "stop" or e["on"] == "target")
            for e in presses
        )
    told = start is not None and (origin + start + marks[0][1]) / 1000
    first = next((e["at"] for e in world if e["event"] == "success"), None)
    ends = [e for e in world if e["event"] in ("success", "timeout")]
    return result | {
        "from_speech_end_ms": round(1000 * (first - told)) if first and told else None,
        "wrong_ms": [
            round(1000 * (e["at"] - told))
            for e in world
            if told and e["event"] == "press" and e["on"] == "decoy"
        ],
        "cut": result["trials"] - len(ends),
        "meter": (state.get("meter") or {}) | (state.get("usage") or {}),
        **{
            k: state.get(k)
            for k in (
                "heard",
                "spoken",
                "history",
                "corrections",
                "jobs",
                "looks",
                "shown",
                "picture",
                "peer",
            )
        },
        "world": [e for e in world if e["event"] not in ("move", "release")],
        "origin": origin,
        "closed": state.get("usage"),
    }


def append(out, result):
    with open(out, "a") as f:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")


async def session(folder, out, language, name, seed, ledger, options):
    from buddy.rtc import run

    scenario, speed, trials, _ = TASKS[name]
    base = Path(folder, f"{language}-{name}")
    marks = json.loads(Path(f"{base}.json").read_text())
    paid, seconds = options["mode"] == "paid", int(options["seconds"])
    route = options["route"]
    model = HOSTED[route][0] if route in HOSTED else options["model"]
    minute = VOICE if route in HOSTED else MINUTE
    cell = {
        "task": name,
        "language": language,
        "scenario": scenario,
        "speed": speed,
        "seed": seed,
        "monitors": 1,
        "tries": trials,
        "limit": 20,
        "route": route,
        "mode": options["mode"],
        "model": model,
    }
    if route == "gemini":
        cell |= {k: options[k] for k in ("thinking", "prompt", "silence", "look")}
    booked = paid or math.isfinite(ledger.limit)
    booking = reserve(seconds, model, options["book"], route)
    ident = ledger.open(booking) if booked else None
    if booked and not ident:
        print(f"Limit reached, {name} {language} not started", flush=True)
        return None
    stop = asyncio.Event()

    def observe(state):
        # Tokens have no cap of their own, so a talkative session ends early.
        used = running(route, state, model)
        spare = TAIL / 60 * minute
        if paid and used and used > booking - spare:
            stop.set()

    with tempfile.TemporaryDirectory() as temporary:
        path, state = Path(temporary, "world.jsonl"), {}
        worker = [sys.executable, "-m", "tests.synthetic_world", str(path), scenario]
        worker += [str(v) for v in (seed, speed, 1, trials, cell["limit"])]
        call = {
            "compact": True,
            "observe": observe,
            "stop": stop,
            "local": SimpleNamespace(seconds=seconds, batches=30, hold=True),
        }
        try:
            async with asyncio.timeout(seconds + 150):
                if paid:
                    call["provider"] = service(route, options)
                    state = await run(worker, f"{base}.wav", **call)
                else:
                    state = await dry(worker, f"{base}.wav", scenario, route, call)
        except Exception as error:  # noqa: BLE001 - a crashed session is a result
            state = {"error": f"{type(error).__name__}: {error}"[:300]}
        lines = path.read_text().splitlines() if path.exists() else []
        world = [json.loads(x) for x in lines]
    result = judge(cell, state, world, marks)
    if booked:
        # Only the closing report is final. Anything else keeps the reservation.
        used = 0.0 if refused(state, route) else final(route, state, model)
        ledger.close(ident, used, result["meter"])
        result |= {"usd": used, "spent": round(ledger.spent(), 4)}
    append(out, result)
    print(json.dumps({k: result.get(k) for k in SHOWN}), flush=True)
    return healthy(result)


def service(route, options):
    from buddy.providers import Gemini, Hosted

    if route == "delegated":
        return None  # call.js, as used on the desktop today
    if route in HOSTED:
        return Hosted(HOSTED[route][0], audio=route == "astra")
    return Gemini(
        options["model"],
        thinking=options["thinking"],
        brief=options["prompt"] == "brief",
        silence=options["silence"],
        pictures=options["look"] == "picture",
        provider={"log": True},
    )


def refused(state, route="gemini"):
    """An HTTP error while setting up. Google documents a failed setup as free.

    For the hosted routes only a rejected request (4xx) is certain not to have started.
    """
    code = "HTTPError: HTTP Error " + ("4" if route in HOSTED else "")
    return code in (state.get("error") or "") and not state.get("ready")


def healthy(result):
    """Whether the next paid session may start."""
    # Clicking on without end is the finding of that task, not a broken session.
    # A connection that never opened would only cost its reservation again.
    return (
        result.get("error") in (None, "batch limit")
        and result.get("stopped") != "connection timeout"
    )


async def dry(worker, sound, scenario, route, call):
    """The same session against the scripted peer. It costs nothing and proves the harness."""
    from playwright.async_api import async_playwright

    from buddy.rtc import run
    from tests.synthetic import DEFAULTS, Mock

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.getenv("BUDDY_CHROME"),
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        page = await browser.new_page()
        wire = "sampled" if route == "astra" else route
        cell = DEFAULTS | {"scenario": scenario, "route": wire}
        try:
            peer = Mock(page, asyncio.get_running_loop(), cell)
            return await run(worker, sound, provider=peer, **call)
        finally:
            await browser.close()


async def main(folder, out, *options):
    chosen = {
        "mode": "dry",
        "route": "gemini",
        "limit": "nan",
        "ledger": "",
        "seconds": "75",
        "thinking": "low",
        "prompt": "full",
        "model": "gemini-live-duplex-1",
        "silence": "",
        "look": "video",
        "book": TOKENS,
        "language": "en,de",
        "task": ",".join(TASKS),
        "seed": "1",
    }
    for option in options:
        name, _, value = option.partition("=")
        if name not in chosen:
            raise SystemExit(f"Unknown option {name}")
        chosen[name] = value
    if chosen["mode"] not in ("dry", "paid") or not chosen["ledger"]:
        raise SystemExit("Needs ledger=FILE and mode=dry or mode=paid")
    if chosen["route"] not in ("gemini", *HOSTED):
        raise SystemExit("Unknown route")
    ledger = Ledger(chosen["ledger"], float(chosen["limit"]))
    for seed in chosen["seed"].split(","):
        for name in chosen["task"].split(","):
            for language in chosen["language"].split(","):
                good = await session(
                    folder, out, language, name, int(seed), ledger, chosen
                )
                if not good and (chosen["mode"] == "paid" or good is None):
                    return  # Look at the first failure before paying for a second one.


if __name__ == "__main__":
    if sys.argv[1] == "record":
        record(*sys.argv[2:])
    elif sys.argv[1] == "run":
        asyncio.run(main(*sys.argv[2:]))
    else:
        raise SystemExit(__doc__)

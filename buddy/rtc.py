"""Run a paid live voice session against an isolated native desktop over stdio."""

import asyncio
import base64
import json
import os
import time
import urllib.error
import urllib.request
from contextlib import AsyncExitStack, suppress
from itertools import count
from pathlib import Path

from .compact import expand
from .providers import KEYS, script
from .sharp import Camera
from .visual import SESSION


class CaptureError(RuntimeError):
    pass


def offer(sdp, session):
    req = urllib.request.Request(
        "https://api.openai.com/v1/live/sessions",
        json.dumps(
            {"session": session, "transport": {"type": "webrtc", "sdp": sdp}}
        ).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
        },
    )
    try:
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=12) as result:
                    return json.load(result)["transport"]["sdp"]
            except urllib.error.HTTPError:
                raise
            except urllib.error.URLError:
                if attempt == 3:
                    raise
                time.sleep(0.3 * (attempt + 1))
    except urllib.error.HTTPError as problem:
        # Name the refused field. The message itself may quote credentials.
        with suppress(Exception):
            detail = json.load(problem)["error"]
            problem.msg = f"{detail.get('code')} {detail.get('param')}"
        raise


def synthesize(task):
    """Generate an ephemeral spoken test command without writing a file."""
    if not isinstance(task, str) or not task.strip() or len(task) > 500:
        raise ValueError("invalid task")
    request = urllib.request.Request(
        "https://api.openai.com/v1/audio/speech",
        json.dumps(
            {
                "model": "gpt-4o-mini-tts",
                "voice": "coral",
                "input": task,
                "response_format": "wav",
            }
        ).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
        },
    )
    with urllib.request.urlopen(request, timeout=12) as result:
        return base64.b64encode(result.read()).decode()


def audio(path):
    return base64.b64encode(Path(path).read_bytes()).decode()


async def command(writer, reply, request, timeout=9):
    try:
        async with asyncio.timeout(timeout):
            writer.write((json.dumps(request) + "\n").encode())
            await writer.drain()
            return await reply
    except TimeoutError:
        # EOF also revokes the worker if the explicit stop cannot be delivered.
        with suppress(ConnectionError):
            writer.write(b'"stop"\n')
        writer.close()
        return {"state": "blocked", "reason": "timeout"}
    except ConnectionError:
        writer.close()
        return {"state": "blocked", "reason": "disconnected"}


async def run(
    worker,
    recording,
    *,
    session=SESSION,
    compact=False,
    baseline=False,
    observe=None,
    stop=None,
    interrupt=None,
    task=None,
    follow_up=None,
    local=None,
    provider=None,
):
    """Run one bounded session. No recording means an explicit local microphone prompt."""
    trace = getattr(local, "trace", None)
    microphone = recording is None and task is None
    stop = stop or asyncio.Event()
    speech = await asyncio.to_thread(synthesize, task) if task else None
    if follow_up and not task:
        raise ValueError("A follow-up requires a synthetic task")
    second = await asyncio.to_thread(synthesize, follow_up) if follow_up else None
    from playwright.async_api import Error as BrowserError
    from playwright.async_api import async_playwright

    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    if trace:
        env["BUDDY_TRACE_INPUT"] = "1"
    if local:
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])

    warming = feeding = None

    async def finish():
        provider.over = True
        await asyncio.gather(warming, return_exceptions=True)
        used = provider.used = await asyncio.to_thread(provider.close)
        if used and None not in used:
            print(
                f"Codex-Kontingent · vorher {used[0]} % · jetzt {used[1]} %", flush=True
            )

    # The desktop needs a moment too, and it does not depend on the microphone.
    proc = None
    early = getattr(local, "early", None)

    async def work():
        return await asyncio.create_subprocess_exec(
            *worker,
            start_new_session=bool(local),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=16_000_000,
            env=env,
        )

    async def abandon():
        """The session ended before it began."""
        if proc and proc.returncode is None:
            proc.stdin.close()
            with suppress(ProcessLookupError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except TimeoutError:
                proc.kill()
                await proc.wait()

    async with async_playwright() as pw, AsyncExitStack() as stack:
        stack.push_async_callback(abandon)
        if local and microphone and not getattr(local, "mic_check", False):
            proc = await work()
        browser = await pw.chromium.launch(
            executable_path=os.getenv("BUDDY_CHROME"),
            chromium_sandbox=True,
            handle_sigint=not bool(local),
            headless=bool(local) or not microphone,
            ignore_default_args=["--mute-audio"] if local and microphone else None,
            args=[
                *([] if microphone else ["--mute-audio"]),
                "--autoplay-policy=no-user-gesture-required",
            ],
            env=env,
        )
        page = await browser.new_page()
        await page.route(
            "http://127.0.0.1:48999/",
            lambda r: r.fulfill(content_type="text/html", body="<body></body>"),
        )
        await page.goto("http://127.0.0.1:48999/")
        if microphone and local:
            from .microphone import prepare

            if not await prepare(page, local, stop, trace, stack):
                return {"stopped": "cancelled"}
            if getattr(local, "mic_check", False):
                return {"stopped": "mic-check"}
        if microphone and not local:
            await page.expose_function("cancelSetup", stop.set)
            await page.set_content("""<html lang="de"><meta charset="utf-8"><title>Buddy</title>
            <style>body{background:#10232b;color:white;font:18px system-ui;margin:1rem}
            button{padding:10px 24px;font:inherit;border:0;border-radius:8px;background:#88ead0}
            canvas{display:block;max-width:100%;max-height:80vh;margin:12px auto}</style>
            <p>Test-VM · Mikrofon und VM-Bildschirm an OpenAI · maximal 60 Sekunden</p>
            <button id="start">Freigeben und starten</button> <span id="info"></span></html>""")
            await page.evaluate(
                """() => {
                  window.halt = reason => {
                    window.cancelled = true;
                    window.approved = true;
                    window.mic?.getTracks().forEach(t => t.stop());
                    info.textContent = 'Gestoppt';
                    start.disabled = true;
                    window.cancelSetup();
                  };
                  addEventListener("keydown", e => {
                    if (e.key === "Escape") window.halt("escape");
                  });
                  start.onclick=()=>{
                    window.approved=true;
                    start.textContent='Stopp · Esc';
                    start.onclick=()=>window.halt("button");
                    info.textContent='Mikrofon wird angefragt…';
                    setTimeout(()=>window.halt("timeout"),60000);
                  };
                }"""
            )
            await page.wait_for_function("window.approved === true", timeout=60000)
            if await page.evaluate("Boolean(window.cancelled)"):
                return {"stopped": "cancelled"}
            await page.context.grant_permissions(
                ["microphone"], origin="http://127.0.0.1:48999"
            )
            await page.evaluate("""async () => {window.mic=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true}});
                if(window.cancelled) window.mic.getTracks().forEach(t => t.stop());
                else info.textContent='Verbindung wird aufgebaut…'}""")
        if stop.is_set() or (
            microphone and await page.evaluate("Boolean(window.cancelled)")
        ):
            return {"stopped": "cancelled"}
        proc = proc or await work()
        reply = expected = None
        floor = 0
        serial = count(1)

        def revoke():
            stop.set()
            if not proc.stdin.is_closing():
                with suppress(ConnectionError):
                    proc.stdin.write(b'"stop"\n')
                proc.stdin.close()

        def interrupt_input(epoch=None):
            nonlocal floor
            if epoch is not None:
                floor = max(floor, int(epoch))
            if local and not proc.stdin.is_closing():
                with suppress(ConnectionError):
                    message = "interrupt" if epoch is None else {"interrupt": floor}
                    proc.stdin.write((json.dumps(message) + "\n").encode())

        async def execute(request):
            nonlocal reply, expected
            epoch = turn = aim = None
            if isinstance(request, dict):
                epoch, turn = request.pop("epoch", None), request.pop("turn", None)
                aim = request.pop("aim", None)
            if epoch is not None and epoch < floor:
                return {"state": "blocked", "reason": "superseded"}
            if stop.is_set() or proc.stdin.is_closing():
                return {"state": "blocked"}
            if hasattr(local, "yielded") and await local.yielded():
                reason = "The user was typing to you. Go on with the newest words and screen."
                return {"state": "blocked", "reason": reason}
            if compact:
                try:
                    request = expand(
                        request,
                        native=bool(local),
                        every=getattr(local, "every_key", True),
                    )
                    steps = request["steps"]
                    if any(s["kind"] != "wait" for s in steps):
                        while steps[-1]["kind"] == "wait":
                            steps.pop()
                except (KeyError, ValueError, TypeError, AttributeError):
                    return {
                        "state": "blocked",
                        "reason": "invalid gesture",
                        "next": "Use one of the step forms from the description of input, "
                        "for example click 500 300 or key enter.",
                    }
            if reply and not reply.done():
                return {"state": "blocked"}
            reply = asyncio.get_running_loop().create_future()
            if local:
                expected = next(serial)
                request = {**request, "id": expected}
                if epoch is not None:
                    request["epoch"] = epoch
                if turn is not None:
                    request["turn"] = turn
            if trace:
                trace.event("dispatch", {**request, "aim": aim} if aim else request)
            result = await command(proc.stdin, reply, request)
            if trace:
                trace.event("delivered", {"state": result.get("state")})
            return result

        def order(request):
            """Ask the capture for still pictures. Comes from the thread of the planner."""
            line = (json.dumps(request) + "\n").encode()

            def write():
                if not proc.stdin.is_closing():
                    with suppress(ConnectionError):
                        proc.stdin.write(line)

            loop.call_soon_threadsafe(write)

        loop = asyncio.get_running_loop()
        camera = Camera(order)
        # What the worker said before the page could show it.
        first = []

        async def handle(data):
            if "v" in data:
                await page.evaluate("d=>window.push(d)", data)
            elif "missing" in data:
                if trace:
                    trace.event("screens", data)
            elif "input_event" in data and trace:
                trace.event("input", data["input_event"], data["at"])
            elif (
                "state" in data
                and reply
                and not reply.done()
                and data.pop("id", expected) == expected
            ):
                reply.set_result(data)

        async def read():
            try:
                while line := await proc.stdout.readline():
                    data = json.loads(line)
                    if "still" in data:
                        camera.take(data)
                    elif first is None:
                        await handle(data)
                    else:
                        first.append(data)
            finally:
                camera.close()

        await page.expose_function("revoke", revoke)
        await page.expose_function("interruptInput", interrupt_input)
        await page.expose_function("execute", execute)
        await page.expose_function(
            "offer",
            lambda s: asyncio.to_thread(
                provider.offer if provider else offer, s, session
            ),
        )
        if hasattr(provider, "plan"):
            await page.expose_function(
                "plan", lambda request: asyncio.to_thread(provider.plan, request)
            )
            await page.expose_function(
                "hear", lambda clip: asyncio.to_thread(provider.hear, clip)
            )
            await page.expose_function(
                "look", lambda request: asyncio.to_thread(provider.look, request)
            )
            await page.expose_function(
                "tell",
                lambda text, lock=None: asyncio.to_thread(provider.tell, text, lock),
            )
        reader = failed = None
        shown = False
        try:
            raw = await asyncio.wait_for(proc.stdout.readline(), 100 if local else 8)
            if not raw:
                raise RuntimeError("No desktop authorization")
            ready = json.loads(raw)
            if local and ready.get("capture") and not ready.get("ready"):
                if trace:
                    trace.event("capture.failed", ready["capture"])
                results = {c["monitor"]: c["result"] for c in ready["capture"]}
                details = ", ".join(
                    f"Monitor {n}: {result}" for n, result in sorted(results.items())
                )
                raise CaptureError(
                    f"PipeWire · von keinem Bildschirm ein Bild ({details}). Kein Live-Anruf gestartet."
                )
            if not ready.get("ready"):
                raise RuntimeError("No desktop stream")
            if trace:
                trace.event("desktop", ready)
                await trace.attach(page)
            reader = asyncio.create_task(read())
            if sharp := getattr(provider, "sharp", None):
                # Without still pictures the planner sees the video, as it always did.
                if not (
                    ready.get("stills")
                    and await asyncio.to_thread(sharp.start, ready, camera)
                ):
                    provider.sharp = None
                if trace:
                    trace.event("stills", bool(provider.sharp))
            if local:
                from .local import configuration

                configure = provider.configuration if provider else configuration
                session = configure(
                    ready["height"], ready.get("tiles"), ready.get("missing", ())
                )
                if hasattr(provider, "prepare"):
                    # The first words come later than the call, so both can start now.
                    provider.warmed.clear()
                    warming = asyncio.create_task(asyncio.to_thread(provider.prepare))
                    stack.push_async_callback(finish)
                if trace:
                    trace.event("configuration", session)
            if stop.is_set():
                return {"stopped": "cancelled"}
            await page.evaluate(
                script(provider),
                {
                    **(provider.params if provider else {}),
                    "audio": audio(recording) if recording else speech,
                    "second": second,
                    "interrupt": audio(interrupt) if interrupt else None,
                    "baseline": baseline,
                    "local": bool(local),
                    "tiles": ready.get("tiles"),
                    "places": ready.get("places"),
                    "missing": ready.get("missing", []),
                    "early": bool(early and early.useful),
                    "height": ready.get("height", 900),
                    "mask": local.mask(ready) if hasattr(local, "mask") else None,
                    "seconds": local.seconds if local else 60,
                    "batches": local.batches if local else 6,
                },
            )
            shown = True
            if early:
                feeding = asyncio.create_task(early.feed(page))
            while first:
                await handle(first.pop(0))
            first = None
            cycles = count() if local else range(240 if microphone or task else 140)
            reason = "finished"
            started = asyncio.get_running_loop().time()
            for _ in cycles:
                try:
                    await asyncio.wait_for(stop.wait(), 0.25)
                    reason = "stop"
                    revoke()
                    break
                except TimeoutError:
                    pass
                if warming and warming.done() and (failed := warming.exception()):
                    reason = "error"
                    break
                state = await page.evaluate("({...stats,now:performance.now()})")
                if observe:
                    observe(state)
                if (
                    local
                    and local.seconds
                    and not state.get("deadline")
                    and asyncio.get_running_loop().time() - started > 45
                ):
                    reason = "connection timeout"
                    break
                if state.get("error") or state.get("usage") or reader.done():
                    reason = "error" if state.get("error") else "provider"
                    if reader.done():
                        reason = "desktop"
                        reader.result()
                    break
                if microphone or getattr(local, "hold", False):
                    continue  # Watching without acting is work too, the deadline ends it.
                if second and not state.get("secondEnd"):
                    continue
                if second and state["now"] - state["secondEnd"] < 10000:
                    continue
                if (
                    not state["requests"]
                    and not state.get("delegated")
                    and state["spoken"]
                    and state["now"] - state.get("end", state["now"]) > 5500
                ):
                    break
                if state["now"] - state.get("done", state["now"]) > (
                    3500 if baseline else 11000
                ):
                    break
            proc.stdin.close()
            await page.evaluate(
                "reason=>finish(reason)", reason if local else "finished"
            )
            # Wait for the close acknowledgement instead of sampling at 800 ms.
            for _ in range(40):
                if await page.evaluate("Boolean(stats.usage)"):
                    break
                await asyncio.sleep(0.1)
            result = await page.evaluate("stats")
            if trace:
                trace.event("summary", result)
            if failed:
                raise failed
            return result
        finally:
            proc.stdin.close()
            if feeding:
                feeding.cancel()
                await asyncio.gather(feeding, return_exceptions=True)
            if trace:
                try:
                    await asyncio.wait_for(
                        page.evaluate("window.debugTrace?.flush()"), 5
                    )
                except (TimeoutError, BrowserError) as error:
                    with suppress(OSError):
                        trace.event("flush.error", type(error).__name__)
                    print("Debug-Aufnahme eventuell unvollständig.", flush=True)
            if local and proc.returncode is None and not shown:
                with suppress(ProcessLookupError):
                    proc.terminate()
            try:
                # A replay observer can keep measuring playback after the call closes.
                timeout = 2 if local else 12
                if local and recording:
                    timeout = 70
                await asyncio.wait_for(proc.wait(), timeout)
            except TimeoutError:
                proc.kill()
                await proc.wait()
            if trace:
                with suppress(OSError):
                    trace.event("worker.exit", proc.returncode)
            if reader:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
            await browser.close()

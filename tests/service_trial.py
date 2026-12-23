"""One paid run of the app's session service with a recorded voice and a drawn terminal.

python -m tests.service_trial speech.wav

Checks the path the window uses: events out, commands in. The microphone, the speakers and
the desktop of the host are never touched.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch


async def main():
    from buddy import rtc, service

    os.environ["PULSE_SERVER"] = "unix:/nonexistent"
    os.environ["ALSA_CONFIG_PATH"] = "/dev/null"
    recording = Path(sys.argv[1]).resolve(strict=True)
    real, began, events = rtc.run, time.monotonic(), []

    async def run(worker, _none, **options):
        options["local"].hold = True
        return await real(worker, recording, **options)

    def write(event, **fields):
        events.append((event, fields))
        if event != "level":
            print(f"{time.monotonic() - began:6.2f} {event:10} {json.dumps(fields, ensure_ascii=False)[:230]}", flush=True)

    commands = asyncio.Queue()

    async def client():
        while not any(e == "live" for e, _ in events):
            await asyncio.sleep(0.1)
        await asyncio.sleep(float(os.getenv("TYPE_AT", "16")))
        await commands.put({"do": "say", "text": os.getenv("TYPED", "Lösch den Text bitte wieder raus.")})
        await asyncio.sleep(7)
        await commands.put({"do": "stop"})

    options = {"provider": "silent", "planner": os.getenv("PLANNER", "codex"), "listener": "check",
               "language": os.getenv("SPOKEN", "de"), "seconds": 40,
               "history": True, "debug": bool(os.getenv("DEBUG_MODE"))}
    trial = ["/usr/bin/python3", "-m", "tests.eager_trial", "--share", "40"]
    with patch("buddy.rtc.run", run), patch("buddy.local.worker_command", lambda *_: trial):
        helper = asyncio.create_task(client())
        result = await service.session(options, write, commands)
        helper.cancel()
    print("RESULT", result, "levels", sum(e == "level" for e, _ in events))


asyncio.run(main())

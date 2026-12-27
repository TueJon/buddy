"""What is said while a session starts arrives in the call, in order and before the microphone.

python -m unittest tests.early_checks

A real WebRTC call to a second browser on this computer. The sound comes from a pipe, the
microphone and the screen are made up, and no service is called.
"""

import asyncio
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.async_api import BrowserType, async_playwright

from buddy.early import BLOCK, RATE, Early
from buddy.providers import Eager
from buddy.rtc import run
from buddy.wake import available

PEER = """async sdp => {
  const pc = window.pc = new RTCPeerConnection(), ac = new AudioContext();
  window.tones = [];
  pc.ondatachannel = ({channel}) => {
    channel.onmessage = ({data}) => {
      if (JSON.parse(data).type === "session.close") channel.send(JSON.stringify({type:"session.closed", usage:{seconds:1}}));
    };
    const greet = () => setTimeout(() => channel.send(JSON.stringify({type:"session.started"})), 100);
    channel.readyState === "open" ? greet() : channel.onopen = greet;
  };
  pc.ontrack = ({track}) => {
    if (track.kind !== "audio") return;
    const keep = new Audio(), meter = ac.createAnalyser(), stream = new MediaStream([track]);
    keep.srcObject = stream; keep.muted = true;
    meter.fftSize = 2048; meter.smoothingTimeConstant = 0;
    ac.createMediaStreamSource(stream).connect(meter);
    const bins = new Float32Array(meter.frequencyBinCount);
    setInterval(() => {
      meter.getFloatFrequencyData(bins);
      const top = bins.indexOf(Math.max(...bins)), hz = Math.round(top * ac.sampleRate / 2048);
      if (bins[top] > -55) window.tones.push([performance.timeOrigin + performance.now(), hz]);
    }, 20);
  };
  await pc.setRemoteDescription({type:"offer", sdp});
  await pc.setLocalDescription(await pc.createAnswer());
  await new Promise(done => { const look = () => pc.iceGatheringState === "complete" ? done() : setTimeout(look, 20); look(); });
  return pc.localDescription.sdp;
}"""
TONES = (1500, 1900, 2450, 3050)  # The microphone made up by Chrome beeps much lower.


def tone(hz, seconds):
    return b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * hz * i / RATE))) for i in range(int(RATE * seconds)))


def speak(pipe):
    """Four tones in the first three seconds, then a quiet room until nobody listens."""
    sound = b"".join(tone(hz, 0.45) + bytes(int(RATE * 0.3) * 2) for hz in TONES)
    try:
        for number in range(1000):
            block = sound[number * BLOCK:(number + 1) * BLOCK]
            os.write(pipe, block.ljust(BLOCK, b"\0"))
            time.sleep(BLOCK / 2 / RATE)
    except OSError:
        pass
    os.close(pipe)


def call(pipe):
    """The real listener hears the name from a recorder made up here, and then the tones."""
    import numpy

    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        name = numpy.load(Path(__file__).parent / "wake/hey-buddy-en.npy").astype("<i2")
        # The recording ends with silence. What follows the name comes at once here.
        loud = numpy.flatnonzero(numpy.abs(name) > 500)[-1]
        sound = bytes(RATE * 2) + name[: loud + 1600].tobytes()
        sound += b"".join(tone(hz, 0.45) + bytes(int(RATE * 0.3) * 2) for hz in TONES)
        (folder / "sound").write_bytes(sound + bytes(RATE * 2 * 60))
        (folder / "parec").write_text(
            f"#!{sys.executable}\nimport sys, time\nwith open({str(folder / 'sound')!r}, 'rb') as f:\n"
            f"    while b := f.read({BLOCK}):\n        sys.stdout.buffer.write(b); sys.stdout.buffer.flush(); time.sleep(0.08)\n"
        )
        (folder / "pactl").write_text(
            """#!/bin/sh\ncase "$*" in *default*) echo mic;; *) echo '[{"name":"mic","description":"Test"}]';; esac\n"""
        )
        for tool in ("parec", "pactl"):
            (folder / tool).chmod(0o755)
        subprocess.run(
            [sys.executable, "-m", "buddy.wake", json.dumps({"sound": pipe})], pass_fds=[pipe], timeout=40, check=True,
            env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"}, stdout=subprocess.DEVNULL, close_fds=True,
        )
    os.close(pipe)


class EarlyChecks(unittest.IsolatedAsyncioTestCase):
    async def play(self, mute=False, name=False):
        source, there = os.pipe()
        begun = []
        if name:
            speaker = threading.Thread(target=call, args=(there,), daemon=True)
        else:
            speaker = threading.Thread(target=speak, args=(there,), daemon=True)
        early = Early(source, begun=lambda: begun.append(time.time()))
        speaker.start()
        while name and not begun:  # The app starts a session once it was called.
            await asyncio.sleep(0.02)
        launch, stop, state = BrowserType.launch, asyncio.Event(), {}
        loop = asyncio.get_running_loop()

        async def fake(browser, **options):
            options["args"].extend(["--mute-audio", "--use-fake-device-for-media-stream"])
            return await launch(browser, **options)

        async with async_playwright() as pw:
            far = await launch(
                pw.chromium, executable_path=os.environ.get("BUDDY_CHROME"),
                args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"],
            )
            page = await far.new_page()
            provider = Eager(voice=True, planner="api", listener="off")
            provider.offer = lambda sdp, _config: asyncio.run_coroutine_threadsafe(page.evaluate(PEER, sdp), loop).result(10)

            def observe(stats):
                if stats.get("ready"):
                    state.setdefault("ready", time.time())
                    if time.time() - state["ready"] > 5:
                        stop.set()

            if mute:
                early.drop()
            with patch.object(BrowserType, "launch", fake):
                stats = await run(
                    ["/usr/bin/python3", "-m", "tests.eager_trial", "--share", "40"], None, compact=True,
                    session={}, provider=provider, stop=stop, observe=observe,
                    local=SimpleNamespace(seconds=20, batches=0, early=early),
                )
            heard = await page.evaluate("tones")
            await far.close()
        self.assertFalse(stats.get("error"), stats)
        await asyncio.to_thread(speaker.join, 2)
        self.assertFalse(speaker.is_alive(), "the listener still holds the microphone")
        order, count = [], {}
        for _at, hz in heard:
            near = next((t for t in TONES if abs(hz - t) < 40), None)
            # The edge of a beep can look like anything for a moment, a tone lasts.
            count[near] = count.get(near, 0) + 1
            if near and count[near] == 8:
                order.append(near)
        own = [at for at, hz in heard if hz < 900]
        first = next((at for at, hz in heard if abs(hz - TONES[0]) < 40), None)
        last = max((at for at, hz in heard if abs(hz - TONES[-1]) < 40), default=None)
        print(json.dumps({"ready_after": round(state["ready"] - begun[0], 2) if begun else None,
                          "first_tone_after_ready": first and round(first / 1000 - state["ready"], 2),
                          "last_tone_after_ready": last and round(last / 1000 - state["ready"], 2), "order": order,
                          "microphone": len(own), "beep": sorted({hz for _, hz in heard if hz < 900})}))
        return order, own, last

    async def test_what_was_said_during_the_start_comes_first(self):
        order, own, last = await self.play()
        self.assertEqual(order, list(TONES))
        self.assertTrue([at for at in own if at > last], "the microphone never took over")

    @unittest.skipUnless(available(), "needs onnxruntime")
    async def test_what_follows_the_name_at_once_is_not_lost(self):
        order, _own, _last = await self.play(name=True)
        self.assertEqual(order, list(TONES))

    async def test_a_muted_start_sends_nothing(self):
        order, own, _last = await self.play(mute=True)
        self.assertEqual(order, [])
        self.assertTrue(own)


if __name__ == "__main__":
    unittest.main()

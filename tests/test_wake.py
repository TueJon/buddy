"""The wake word: the listener itself and when the app lets it listen. No microphone is opened."""

import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from buddy import wake as listener
from buddy.early import BLOCK, Early

try:
    from gi.repository import GLib

    from buddy.ui import wake
except ImportError:
    wake = None


class GateTest(unittest.TestCase):
    def test_a_voice_opens_it_and_a_steady_noise_does_not(self):
        gate = listener.Gate()
        for _ in range(100):
            gate(-55)
        self.assertFalse(gate(-55))
        self.assertTrue(gate(-35))
        self.assertTrue(all(gate(-55) for _ in range(listener.QUIET - 2)))
        self.assertFalse([gate(-55) for _ in range(5)][-1])

    def test_a_new_steady_noise_becomes_the_room(self):
        gate = listener.Gate()
        for _ in range(3000):
            gate(-40)
        self.assertFalse(gate(-40))
        self.assertTrue(gate(-25))


@unittest.skipUnless(listener.available(), "needs onnxruntime")
class EarTest(unittest.TestCase):
    def test_silence_and_noise_are_not_the_name(self):
        import numpy

        ear, noise = listener.Ear(), numpy.random.default_rng(1)
        self.assertTrue(all(ear.hear(numpy.zeros(listener.CHUNK)) is None for _ in range(100)))
        scores = [ear.hear(noise.normal(0, 3000, listener.CHUNK)) for _ in range(150)]
        self.assertLess(max(s for s in scores if s is not None), 0.3)

    def test_the_spoken_name_wakes_it(self):
        import numpy

        for name in ("hey-buddy-de", "hey-buddy-en"):
            sound = numpy.load(Path(__file__).parent / "wake" / f"{name}.npy")
            ear = listener.Ear()
            blocks = [sound[i:i + listener.CHUNK] for i in range(0, len(sound) - listener.CHUNK, listener.CHUNK)]
            self.assertGreater(max(ear.hear(b) or 0 for b in blocks), 0.5, name)


class EarlyTest(unittest.TestCase):
    """The sound between the name and the session."""

    def wait(self, check):
        end = time.monotonic() + 3
        while not check() and time.monotonic() < end:
            time.sleep(0.005)
        return check()

    def test_everything_reaches_the_page_in_order_until_it_has_enough(self):
        source, there = os.pipe()
        begun = []
        early = Early(source, begun=lambda: begun.append(1))
        blocks = [bytes([n]) * BLOCK for n in range(5)]
        for block in blocks:
            os.write(there, block)
        self.assertTrue(self.wait(lambda: len(early.blocks) == 5))
        self.assertEqual(begun, [1])
        got = []

        class Page:
            async def evaluate(self, _script, sound):
                got.append(base64.b64decode(sound))
                if len(got) == 1:
                    os.write(there, bytes([9]) * BLOCK)
                return len(got) < 2

        asyncio.run(early.feed(Page()))
        self.assertEqual(b"".join(got), b"".join(blocks) + bytes([9]) * BLOCK)
        # Who recorded it learns that nobody listens any more.
        os.write(there, bytes(BLOCK))
        self.assertTrue(self.wait(lambda: not early.useful or not early.blocks))
        with self.assertRaises(BrokenPipeError):
            for _ in range(100):
                os.write(there, bytes(BLOCK))
                time.sleep(0.01)
        os.close(there)

    def test_what_was_said_is_forgotten_when_the_user_mutes(self):
        source, there = os.pipe()
        early = Early(source)
        os.write(there, bytes(BLOCK) * 3)
        self.assertTrue(self.wait(lambda: len(early.blocks) == 3))
        early.drop()
        self.assertFalse(early.useful)
        os.close(there)

    def test_without_a_microphone_the_session_starts_as_before(self):
        with patch("buddy.early.selected_source", return_value=None):
            early = Early()
            self.assertTrue(self.wait(lambda: not early.useful))

    def test_the_service_keeps_the_sound_from_its_first_moment(self):
        source, there = os.pipe()
        code = (
            "import json, sys, asyncio; from buddy import service\n"
            "async def session(options, write, commands, early):\n"
            "    while len(early.blocks) < 2: await asyncio.sleep(0.01)\n"
            "    return {'reason': 'finished', 'actions': len(early.blocks)}\n"
            "service.session = session\nservice.main()"
        )
        with tempfile.TemporaryDirectory() as folder:
            os.write(there, bytes(BLOCK) * 2)
            done = subprocess.run(
                [sys.executable, "-c", code, json.dumps({"sound": source})], pass_fds=[source], stdin=subprocess.PIPE,
                env={**os.environ, "XDG_RUNTIME_DIR": folder}, capture_output=True, text=True, timeout=20, check=False,
            )
        os.close(source)
        os.close(there)
        events = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([e["e"] for e in events], ["early", "end"], done.stderr)
        self.assertEqual(events[-1]["actions"], 2)

    def test_the_listener_hands_over_what_follows_the_name(self):
        source, there = os.pipe()
        sound = [bytes([n]) * listener.CHUNK * 2 for n in range(4)]
        recorder = SimpleNamespace(stdout=io.BytesIO(b"".join(sound[1:])))
        listener.hand(recorder, sound[0], there)
        with os.fdopen(source, "rb") as pipe:
            self.assertEqual(pipe.read(), b"".join(sound))


# Stands in for the listener: says what it was asked for and then what the test wants.
FAKE = """import json, sys, time
print(json.dumps({"e": "listening"}), flush=True)
time.sleep(float(sys.argv[1]))
print(json.dumps({"e": sys.argv[2]}), flush=True)
if sys.argv[2] == "woken":
    import os
    os.write(json.loads(sys.argv[3])["sound"], b"after the name")
    sys.exit()
time.sleep(30)"""


@unittest.skipUnless(wake, "needs PyGObject")
class WakeTest(unittest.TestCase):
    def setUp(self):
        self.settings = {"microphone": "", "wake_level": "normal"}

    def run_until(self, check, seconds=5):
        loop, end = GLib.MainContext.default(), time.monotonic() + seconds
        while not check() and time.monotonic() < end:
            loop.iteration(False)
            time.sleep(0.005)
        return check()

    def make(self, delay, event):
        ears = wake.Wake(self.settings, [sys.executable, "-c", FAKE, str(delay), event])
        self.addCleanup(ears.end)
        self.woken = []
        return ears

    def test_it_listens_only_when_wanted_free_and_unlocked(self):
        ears = self.make(30, "none")
        ears.update()
        self.assertFalse(ears.listening)
        ears.update(wanted=True)
        self.assertTrue(ears.listening)
        for reason in ("busy", "locked"):
            process = ears.process
            ears.update(**{reason: True})
            self.assertFalse(ears.listening)
            self.assertTrue(self.run_until(lambda p=process: p.get_if_exited() or p.get_if_signaled()), reason)
            ears.update(**{reason: False})
            self.assertTrue(ears.listening)

    def test_the_name_starts_a_session_and_frees_the_microphone(self):
        ears = self.make(0.05, "woken")

        def woken(_ears):
            self.woken.append(ears.listening)
            ears.update(busy=True)

        ears.connect("woken", woken)
        ears.update(wanted=True)
        self.assertTrue(self.run_until(lambda: self.woken))
        self.assertEqual(self.woken, [False])
        self.assertFalse(ears.listening)

    def test_the_sound_after_the_name_goes_to_the_session(self):
        ears, sound = self.make(0.05, "woken"), []

        def woken(_ears):
            sound.append(ears.take())
            ears.update(busy=True)

        ears.connect("woken", woken)
        ears.update(wanted=True)
        self.assertTrue(self.run_until(lambda: sound))
        with os.fdopen(sound[0], "rb") as pipe:
            self.assertEqual(pipe.read(), b"after the name")
        self.assertIsNone(ears.sound)

    def test_another_choice_counts_at_once(self):
        ears = self.make(30, "none")
        ears.update(wanted=True)
        first = ears.process
        self.settings["wake_level"] = "careful"
        ears.update()
        self.assertIsNot(ears.process, first)
        self.assertEqual(ears.asked["threshold"], wake.THRESHOLDS["careful"])

    def test_a_lost_microphone_is_tried_again(self):
        ears = self.make(0.01, "error")
        ears.update(wanted=True)
        self.assertTrue(self.run_until(lambda: ears.problem))
        self.assertTrue(ears.again)
        self.assertFalse(ears.listening)
        self.assertTrue(self.run_until(lambda: ears.listening))

    def test_it_starts_at_login_only_while_it_is_on(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(wake, "AUTOSTART", Path(folder) / "a/buddy.desktop"):
            wake.autostart(True, "/opt/buddy")
            self.assertIn("Exec=/opt/buddy --background\n", wake.AUTOSTART.read_text())
            wake.autostart(False, "/opt/buddy")
            self.assertFalse(wake.AUTOSTART.exists())
            wake.autostart(False, "/opt/buddy")


if __name__ == "__main__":
    unittest.main()

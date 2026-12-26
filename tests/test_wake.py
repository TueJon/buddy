"""The wake word: the listener itself and when the app lets it listen. No microphone is opened."""

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from buddy import wake as listener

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


# Stands in for the listener: says what it was asked for and then what the test wants.
FAKE = """import json, sys, time
print(json.dumps({"e": "listening"}), flush=True)
time.sleep(float(sys.argv[1]))
print(json.dumps({"e": sys.argv[2]}), flush=True)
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

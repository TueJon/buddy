import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from buddy.intake import operate
from buddy.monitors import Tile, locate
from buddy.providers import KEYS, Eager, Gemini, Hosted, script
from tests.voice import classify


class Desktop:
    def __init__(self):
        self.closed = threading.Event()
        self.tiles = [Tile(0, 1440, 900, 0, 0, 1440, 900)]
        self.log = []

    def send(self, method, pattern, args, interrupted=None):
        self.log.append((method, *args))


class Intake(unittest.TestCase):
    def setUp(self):
        self.desktop, self.replies, self.changed = Desktop(), [], threading.Event()
        read, self.write = os.pipe()
        self.stream = os.fdopen(read, "rb", 0)
        self.thread = threading.Thread(
            target=operate,
            args=(self.desktop, None, 0),
            kwargs={"stream": self.stream, "emit": self.emit},
        )
        self.thread.start()
        self.addCleanup(self.finish)

    def finish(self):
        if self.write is not None:
            os.close(self.write)
        self.write = None
        self.thread.join(3)
        self.stream.close()

    def emit(self, **reply):
        self.replies.append(reply)
        self.changed.set()

    def tell(self, *values):
        os.write(self.write, b"".join(json.dumps(v).encode() + b"\n" for v in values))

    def wait(self, count):
        end = time.monotonic() + 5
        while len(self.replies) < count and time.monotonic() < end:
            self.changed.wait(0.05)
            self.changed.clear()
        self.assertEqual(len(self.replies), count, self.replies)
        return self.replies

    def pressed(self):
        return [e for e in self.desktop.log if e[0] == "NotifyPointerButton"]

    def click(self, x, **extra):
        return {"steps": [{"kind": "click", "x": x, "y": 40}], **extra}

    def test_late_generation_is_refused(self):
        self.tell({"interrupt": 3}, self.click(20, epoch=2, id=1))
        self.assertEqual(
            self.wait(1), [{"state": "blocked", "reason": "superseded", "id": 1}]
        )
        self.assertEqual(self.desktop.log, [])
        self.tell(self.click(20, epoch=3, id=2))
        self.assertEqual(self.wait(2)[1]["state"], "dispatched")

    def test_late_interrupt_keeps_newer_work(self):
        self.tell({"interrupt": 5}, {"interrupt": 4}, self.click(20, epoch=5, id=1))
        self.assertEqual(self.wait(1)[0]["state"], "dispatched")

    def test_unstamped_work_is_refused_after_stamped(self):
        self.tell(self.click(20, epoch=0, id=1), self.click(90, id=2))
        self.assertEqual(self.wait(2)[1]["reason"], "superseded")

    def test_interrupt_releases_the_button(self):
        drag = {"kind": "drag", "x": 10, "y": 10, "x2": 900, "y2": 700}
        self.tell({"steps": [drag], "epoch": 0, "id": 1})
        end = time.monotonic() + 3
        while not self.pressed() and time.monotonic() < end:
            time.sleep(0.002)
        self.assertTrue(self.pressed()[-1][-1])
        self.tell({"interrupt": 1})
        self.assertEqual(self.wait(1)[0]["reason"], "interrupted by user")
        self.assertFalse(self.pressed()[-1][-1])

    def test_a_drag_to_another_monitor_goes_over_the_desktop(self):
        self.desktop.tiles = [
            Tile(n, 1920, 1080, 720 * (n % 2), 404 * (n // 2), 720, 404, 1920 * n) for n in range(3)
        ]
        drag = {"kind": "drag", "x": 1400.5, "y": 200.25, "x2": 30, "y2": 600}
        self.tell({"steps": [drag], "epoch": 0, "id": 1})
        self.assertEqual(self.wait(1)[0]["state"], "dispatched")
        moves = [e for e in self.desktop.log if e[0] == "NotifyPointerMotionAbsolute"]
        # In the video the third monitor lies below the first. The straight way would cross both.
        found = [locate(self.desktop.tiles, *e[1:])[0] for e in moves]
        self.assertEqual(found, [1] * 7 + [2] * 6)
        self.assertEqual((moves[0][1:], moves[-1][1:]), ((1400.5, 200.25), (30, 600)))

    def test_pictures_are_asked_for_beside_the_input(self):
        asked = []
        desktop = Desktop()
        lines = b"".join(json.dumps(v).encode() + b"\n" for v in ({"stills": 1, "have": {}}, "stop"))
        operate(desktop, None, 0, stream=io.BytesIO(lines), emit=self.emit, stills=asked.append)
        self.assertEqual((asked, self.replies), ([{"stills": 1, "have": {}}], []))

    def test_queue_behind_a_correction_never_runs(self):
        self.tell(
            {"steps": [{"kind": "wait"}], "epoch": 0, "id": 1},
            self.click(20, epoch=0, id=2),
            {"interrupt": 1},
        )
        self.assertEqual({r["state"] for r in self.wait(2)}, {"blocked"})
        self.assertEqual(self.pressed(), [])

    def test_repeat_is_allowed_only_after_a_correction(self):
        self.tell(self.click(20, epoch=0, id=1), self.click(20, epoch=0, id=2))
        self.assertEqual(self.wait(2)[1]["reason"], "repeated input")
        self.tell({"interrupt": 1}, self.click(20, epoch=1, id=3))
        self.assertEqual(self.wait(3)[2]["state"], "dispatched")

    def test_a_new_phrase_allows_the_same_gesture_once(self):
        self.tell(
            *(self.click(20, epoch=0, id=i, turn=t) for i, t in enumerate((1, 1, 2, 2)))
        )
        states = [r["state"] for r in self.wait(4)]
        self.assertEqual(states, ["dispatched", "blocked", "dispatched", "blocked"])

    def hide_the_left_half(self):
        left, right = (
            Tile(0, 720, 900, 0, 0, 720, 900),
            Tile(1, 720, 900, 720, 0, 720, 900),
        )
        self.desktop.tiles, self.desktop.missing = [right], [left]

    def test_no_input_reaches_a_monitor_without_a_picture(self):
        self.hide_the_left_half()
        typing = {"steps": [{"kind": "type", "text": "a"}]}
        self.tell(self.click(20, id=1), {**typing, "id": 2})
        replies = self.wait(2)
        self.assertEqual([r["state"] for r in replies], ["blocked"] * 2)
        self.assertIn("no picture of this monitor", replies[0]["reason"])
        self.assertIn("Click a visible target first", replies[1]["reason"])
        self.assertEqual(self.desktop.log, [])
        # Buddy's own click on a visible monitor aims the keyboard, until the next phrase.
        self.tell(
            self.click(900, id=3), {**typing, "id": 4}, {**typing, "id": 5, "turn": 2}
        )
        states = [r["state"] for r in self.wait(5)[2:]]
        self.assertEqual(states, ["dispatched", "dispatched", "blocked"])

    def test_a_click_aims_the_keyboard_only_for_a_while(self):
        self.hide_the_left_half()
        typing = {"steps": [{"kind": "type", "text": "a"}]}
        pause = {"steps": [{"kind": "wait"}]}
        with patch("buddy.intake.AIMED", 0.4):
            self.tell(self.click(900, id=1), {**typing, "id": 2})
            self.wait(2)
            # Every input extends the time, a mere wait does not.
            for count in (3, 4):
                time.sleep(0.25)
                self.tell({**typing, "steps": typing["steps"] * count, "id": count})
                self.wait(count)
            time.sleep(0.25)
            self.tell({**pause, "id": 5})
            self.wait(5)
            time.sleep(0.25)
            self.tell({**typing, "id": 6})
            states = [r["state"] for r in self.wait(6)]
        self.assertEqual(states, ["dispatched"] * 5 + ["blocked"])

    def test_waits_before_typing_count_as_time_too(self):
        self.hide_the_left_half()

        def typing(text, waits):
            return [{"kind": "wait"}] * waits + [{"kind": "type", "text": text}]

        with patch("buddy.intake.AIMED", 1):
            self.tell(
                self.click(900, id=1),
                {"steps": typing("a", 1), "id": 2},
                {"steps": typing("b", 4), "id": 3},
            )
            replies = self.wait(3)
        self.assertEqual([r["state"] for r in replies[:2]], ["dispatched"] * 2)
        self.assertIn("Click a visible target first", replies[2].get("reason", ""))

    def test_a_monitor_that_joins_is_a_normal_one(self):
        self.hide_the_left_half()
        self.tell(self.click(20, id=1))
        self.wait(1)
        self.desktop.tiles, self.desktop.missing = Desktop().tiles, []
        self.tell(
            self.click(20, id=2), {"steps": [{"kind": "type", "text": "a"}], "id": 3}
        )
        self.assertEqual({r["state"] for r in self.wait(3)[1:]}, {"dispatched"})

    def test_stop_ends_input(self):
        self.tell("stop", self.click(20, epoch=0, id=1))
        self.thread.join(3)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.desktop.log, [])


class Providers(unittest.TestCase):
    def test_scripts_hold_no_credential_name(self):
        for provider in (None, Hosted(), Gemini()):
            for key in KEYS:
                self.assertNotIn(key, script(provider))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scripts_parse(self):
        for provider in (None, Hosted(), Gemini()):
            code = f"new Function({json.dumps('return (' + script(provider) + ')')})"
            subprocess.run(["node", "-e", code], check=True, capture_output=True)

    def test_gemini_stays_stateless_and_normalized(self):
        turns = Gemini(silence="300")
        spoken = turns.configuration(405)
        self.assertIn("[screen]", spoken["system_instruction"])
        self.assertEqual(
            spoken["generation_config"]["audio_config"], {"silence_duration_ms": 300}
        )
        self.assertTrue(turns.params["provider"]["turns"])
        self.assertTrue(turns.params["pictures"])
        self.assertIn("0 to 1000", spoken["tools"][0]["description"])
        duplex = Gemini("gemini-live-duplex-1", thinking="low", brief=False)
        config = duplex.configuration(405, [[0, 0, 720, 405], [720, 0, 720, 405]])
        self.assertNotIn("[screen]", config["system_instruction"])
        self.assertIs(config["store"], False)
        self.assertIn("0 to 1000", config["tools"][0]["description"])
        self.assertNotIn("1440x", config["tools"][0]["description"])
        self.assertIn("[500, 0, 500, 1000]", config["system_instruction"])

    def test_audio_needs_a_backend_that_hears(self):
        with self.assertRaises(ValueError):
            Hosted(audio=True)
        with self.assertRaises(ValueError):
            Hosted("gpt-6.3-astra", effort="none")
        config = Hosted("gpt-6.3-astra", audio=True).configuration(810)
        model = config["delegation"]["responses"]
        self.assertIs(model["include_input_audio"], True)
        self.assertEqual(model["reasoning"], {"effort": "low"})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Speech(unittest.TestCase):
    def test_only_a_lone_stop_ends_the_session(self):
        expected = {
            "Stopp.": "stop",
            "Hör bitte sofort auf damit": "stop",
            "Lass das": "stop",
            "Stop it right now": "stop",
            "Hold on, don't do anything": "stop",
            "Lass das Fenster offen": "fix",
            "Stopp, nimm das andere Fenster": "fix",
            "No, the other window": "fix",
            "That is the wrong one": "fix",
            "Klick auf den Knopf Abbrechen": "none",
            "If there is no message, go on": "none",
            "Mach die Musik leiser": "none",
        }
        self.assertEqual(
            {
                text: r["result"]
                for text, r in zip(expected, classify(list(expected)), strict=True)
            },
            expected,
        )

    def test_a_contrast_releases_the_corrected_step(self):
        expected = {
            "No, not pink —click the light-blue one instead": True,
            "Nein, nicht pink, klick auf das hellblaue": True,
            "No, not click the pink one": False,
            "Nein, nicht pink": False,
            "No, not that. Do not click the blue one": False,
            "No, click nothing": False,
            "Nein, klick das nicht an": False,
        }
        rows = classify(list(expected))
        self.assertEqual(
            {text: r["redirects"] for text, r in zip(expected, rows, strict=True)},
            expected,
        )

    def test_input_pauses_before_the_sentence_is_complete(self):
        self.assertTrue(classify(["Lass das Fenster offen"])[0]["paused"])


class EagerRoute(unittest.TestCase):
    def test_each_plan_carries_the_newest_words_and_inputs_in_order(self):
        route = Eager()
        config = route.configuration(810)
        self.assertEqual(config["delegation"], {"type": "client"})
        body = route.request(
            {
                "story": [
                    ["user", " Open the other tab"],
                    ["input", "click 1 2 -> sent"],
                    ["user", " and write"],
                ],
                "speaking": True,
                "image": "data:image/jpeg;base64,QUJD",
            }
        )
        text, image = body["input"][0]["content"]
        self.assertEqual(
            text["text"],
            "User: Open the other tab\nInput: click 1 2 -> sent\nUser: and write"
            "\n\nThe user is still speaking.",
        )
        self.assertEqual(image["type"], "input_image")
        self.assertEqual(body["service_tier"], "priority")
        self.assertIn("1440x810", body["instructions"])

    def test_the_second_look_gets_the_spot_but_not_the_reason(self):
        answer = {"text": "Senden", "readable": True, "kind": "button"}
        answer |= {"effect": "reaches_people", "dialog": False}
        request = {"presses": False, "typed": "", "ring": True, "image": "data:,x"}
        asked = []
        route = Eager(planner="codex")
        route.configuration(810)
        route.codex = SimpleNamespace(ask=lambda *a: asked.append(a) or answer)
        self.assertEqual(route.look(request), answer)
        role, content, schema = asked[0]
        self.assertNotEqual(role, route.hands())
        self.assertEqual([c["type"] for c in content], ["text", "image"])
        self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]))
        route = Eager(planner="api")
        reply = {"output": [{"content": [{"type": "output_text", "text": json.dumps(answer)}]}]}
        with patch.object(route, "ask", side_effect=lambda body: asked.append(body) or reply):
            seen = route.look({**request, "presses": True, "typed": "see you", "ring": False})
        self.assertEqual(seen["text"], "Senden")
        self.assertIn("see you", asked[1]["input"][0]["content"][0]["text"])
        self.assertIn("no ring", asked[1]["input"][0]["content"][0]["text"])

    def test_the_planner_names_the_control_before_the_steps(self):
        route = Eager()
        route.configuration(810)
        body = route.request({"story": [], "speaking": False, "image": None})
        schema = body["text"]["format"]["schema"]
        order = list(schema["properties"])
        self.assertLess(order.index("on"), order.index("steps"))
        self.assertIn("on", schema["required"])
        locks = set(schema["properties"]["effect"]["enum"]) - {"local", "reaches_people"}
        rules = (Path(sys.modules[Eager.__module__].__file__).parent / "eager.js").read_text()
        for lock in locks:
            self.assertIn(f"    {lock}:", rules)

    def test_debug_accepts_the_configuration_of_every_service(self):
        from tempfile import TemporaryDirectory

        from buddy.debug import Trace

        with TemporaryDirectory() as root:
            trace = Trace(Path(root))
            for route in (Eager(), Eager(voice=False), Gemini(), Hosted()):
                trace.event("configuration", route.configuration(810))
            self.assertIn("gpt-live-1.2", (trace.path / "timeline.txt").read_text())

    def test_erase_removes_exactly_the_given_number_of_characters(self):
        from buddy.compact import expand
        from buddy.visual import perform

        events = []
        perform(
            expand({"steps": ["erase 3"]}, native=True),
            lambda method, signature, value: events.append(value),
            threading.Event(),
        )
        self.assertEqual(events, [(14, True), (14, False)] * 3)
        with self.assertRaises(ValueError):
            expand({"steps": ["erase 3"]})

    def test_a_leading_provider_option_starts_the_local_mode(self):
        from buddy import session

        with (
            patch.object(sys, "argv", ["buddy-terminal", "--provider", "eager"]),
            patch("buddy.local.main") as local,
        ):
            session.main()
        local.assert_called_once_with(["--provider", "eager"])


if __name__ == "__main__":
    unittest.main()

import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from buddy import android
from buddy.android import Hidden, clock_of, elements, insist, listing, parse, run, yes
from buddy.codex import Codex
from buddy.providers import Eager

XML = """<hierarchy><node class="a.List" clickable="false" text="" bounds="[0,0][100,300]">
<node class="a.Row" clickable="true" enabled="true" text="" bounds="[0,0][100,100]">
<node class="a.Text" clickable="false" text="Dark theme" bounds="[0,0][50,50]"/>
<node class="a.Switch" clickable="false" checkable="true" checked="true" text="" bounds="[50,0][100,50]"/></node>
<node class="a.Row" clickable="true" enabled="true" text="Erase all data" bounds="[0,100][100,200]"/>
<node class="a.Text" clickable="false" enabled="true" text="Hint" bounds="[0,200][100,300]"/>
</node></hierarchy>"""


class Android(unittest.TestCase):
    def setUp(self):
        self.found = elements(XML)

    def test_row_carries_its_text_and_state(self):
        self.assertIn("1. [Row] Dark theme (on", listing(self.found))
        self.assertIn("text: Hint", listing(self.found))

    def test_tap_hits_the_middle(self):
        name, item = parse("tap 1", self.found)
        self.assertEqual((name, item["x"], item["y"]), ("tap", 50, 50))

    def session(self, answer):
        """The planner taps the risky row once, then ends. Returns taps and result."""
        sent, plans = [], [["tap 3"], []]
        found = self.found

        class Phone:
            apps = {}
            read = lambda self, rest=True: found
            shell = lambda self, command: ""
            send = lambda self, name, value: sent.append(value["label"])

        class Planner:
            forget = lambda *_: None

            def ask(self, *_):
                steps = plans.pop(0)
                return {"seen": "", "steps": steps, "done": not steps, "say": ""}

        return sent, run(Phone(), Planner(), "x", log=str, guide="", confirm=lambda q: answer)

    def test_risky_label_needs_a_yes(self):
        self.assertIn("Erase", self.found[2]["label"])
        self.assertEqual(self.session(True)[0], ["Erase all data"])
        sent, result = self.session(False)
        self.assertEqual((sent, len(result["asked"])), ([], 1))

    def test_a_tap_follows_an_element_that_moved(self):
        there = {"label": "Go", "kind": "Button", "tap": True, "enabled": True, "states": [], "editable": False, "x": 5, "y": 5}
        for later, taps in ((there | {"y": 90}, [90]), (there | {"label": "Buy"}, [])):
            screens, sent, plans = [[there]], [], [["tap 1"], []]

            class Phone:
                apps = {}
                read = lambda self, rest=True: screens.pop(0) if screens else [later]
                shell = lambda self, command: ""
                send = lambda self, name, value: sent.append(value["y"])

            class Planner:
                forget = lambda *_: None

                def ask(self, *_):
                    steps = plans.pop(0)
                    return {"seen": "", "steps": steps, "done": not steps, "say": ""}

            run(Phone(), Planner(), "x", log=str, guide="")
            self.assertEqual(sent, taps)

    def switch(self, before, after, ends="on", twice=False):
        """The planner taps a switch and says how it must look then. Returns how often it was asked."""
        item = {"label": "Dark theme", "kind": "Switch", "tap": True, "enabled": True, "editable": False, "x": 5, "y": 5}
        state, asked = [before], []

        class Phone:
            apps = {}
            read = lambda self, rest=True: [item | {"states": list(state)}] * (2 if twice else 1)
            shell = lambda self, command: ""

            def send(self, name, value):
                state[:] = [after]

        class Planner:
            forget = lambda *_: None

            def ask(self, *_):
                asked.append(1)
                first = len(asked) == 1
                return {"seen": "", "steps": ["tap 1"] if first else [], "ends": ends if first else "", "done": not first, "say": ""}

        self.assertTrue(run(Phone(), Planner(), "x", log=str, guide="")["ok"])
        return len(asked)

    def test_a_switch_that_shows_the_wanted_state_ends_the_work(self):
        self.assertEqual(self.switch("off", "on"), 1)
        self.assertEqual(self.switch("off", "selected"), 1)

    def test_without_proof_the_planner_looks_again(self):
        self.assertEqual(self.switch("off", "off"), 2)
        self.assertEqual(self.switch("on", "on"), 2)
        self.assertEqual(self.switch("off", "on", ends=""), 2)
        self.assertEqual(self.switch("off", "on", twice=True), 2)

    def test_only_known_pages_of_a_released_settings_app_open(self):
        apps, pages = {"settings": "s"}, {"display": "d"}
        self.assertEqual(parse("open settings display", [], apps, pages), ("open", "settings display"))
        for step, able in (("open settings secret", apps), ("open settings display; rm x", apps), ("open settings display", {"x": "x"})):
            with self.assertRaises(ValueError, msg=step):
                parse(step, [], able, pages)

    def test_an_earlier_request_is_forgotten(self):
        codex, server = Codex(), SimpleNamespace(alive=3)
        codex.servers = [server]
        new, old, late = ({"id": i, "server": server, "clean": i == 1} for i in (1, 2, 3))
        codex.idle["r"] = [new, old, late]
        codex.forget("r", 3)
        self.assertEqual(codex.idle["r"], [new, old])
        codex.forget("r")
        self.assertEqual((codex.idle["r"], server.alive), ([new], 1))

    def test_the_phone_has_no_models_of_its_own(self):
        """The desktop app decides about models. Naming one here would let the two drift apart."""
        root = Path(android.__file__).parent.parent
        files = [*root.glob("buddy/android*"), *root.glob("tests/android_*.py"), root / "tests/hear.py", *root.glob("android/app/src/**/*.java")]
        self.assertGreater(len(files), 8)
        for file in files:
            self.assertNotRegex(file.read_text(), r"(?i)gpt-|gemini-|whisper|astra|terra", file.name)
        service, desktop = android.ears(), Eager(voice=False, planner="codex")
        self.assertEqual(android.role(SimpleNamespace(apps={}))[:2], (desktop.backend, desktop.tier))
        self.assertEqual((service.listener, service.backend), (desktop.listener, desktop.backend))

    def test_a_late_or_failed_answer_is_asked_for_again(self):
        for first in ("late", "fails"):
            calls = []

            class Planner:
                gone = []
                forget = lambda self, role, number: self.gone.append(number)

                def ask(self, *_):
                    calls.append(1)
                    if len(calls) == 2:
                        return {"thread": "new"}
                    if first == "fails":
                        raise RuntimeError("no")
                    time.sleep(0.2)
                    return {"thread": "old"}

            planner = Planner()
            self.assertEqual(insist(planner, "r", [], {}, 0.05), {"thread": "new"})
            time.sleep(0.3)
            self.assertEqual(len(calls), 2)
            self.assertEqual(planner.gone, ["old"] if first == "late" else [])

    def test_two_failures_are_reported(self):
        planner = SimpleNamespace(ask=lambda *_: (_ for _ in ()).throw(RuntimeError("quota")))
        with self.assertRaisesRegex(RuntimeError, "quota"):
            insist(planner, "r", [], {}, 0.05)

    def test_the_time_on_the_phone_goes_on(self):
        self.assertEqual(clock_of("0+0100", 60), "Thu 01 Jan 1970 01:01:00 +0100")

    def test_a_private_app_is_neither_read_nor_used(self):
        sent, seen, plans = [], [], [["tap 1", "open x"], ["key enter"], ["open x"], []]

        class Phone:
            apps = {"x": "x"}
            shell = lambda self, command: ""
            send = lambda self, name, value: sent.append((name, value))

            def read(self, rest=True):
                raise Hidden("com.bank")

        class Planner:
            forget = lambda *_: None

            def ask(self, role, content, schema):
                seen.append(content)
                steps = plans.pop(0)
                return {"seen": "", "steps": steps, "done": not steps, "say": ""}

        run(Phone(), Planner(), "x", picture=True, log=str, guide="")
        self.assertEqual(sent, [("open", "x")])
        self.assertNotIn("com.bank", str(seen))
        self.assertTrue(all(len(content) == 1 for content in seen))

    def test_only_a_clear_yes_counts(self):
        for words in ("Ja", "Ja, schick's ab.", "Passt, senden"):
            self.assertTrue(yes(words), words)
        for words in ("", "Nein", "Ja, nein, lass das", "Ja warte", "Vielleicht", "Schick", "Okay.", "Ok", "Bitte", "Gerne", "Mit senden."):
            self.assertFalse(yes(words), words)

    def test_nonsense_is_refused(self):
        for step in ("tap 0", "tap 99", "tap 4", "open whatsapp", "key power", "type", "rm x"):
            with self.assertRaises(ValueError, msg=step):
                parse(step, self.found)


if __name__ == "__main__":
    unittest.main()

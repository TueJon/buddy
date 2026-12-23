import unittest

from buddy.android import Hidden, elements, listing, parse, run, yes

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
            read = lambda self: found
            shell = lambda self, command: ""
            send = lambda self, name, value: sent.append(value["label"])

        class Planner:
            idle = {}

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
                read = lambda self: screens.pop(0) if screens else [later]
                shell = lambda self, command: ""
                send = lambda self, name, value: sent.append(value["y"])

            class Planner:
                idle = {}

                def ask(self, *_):
                    steps = plans.pop(0)
                    return {"seen": "", "steps": steps, "done": not steps, "say": ""}

            run(Phone(), Planner(), "x", log=str, guide="")
            self.assertEqual(sent, taps)

    def test_a_private_app_is_neither_read_nor_used(self):
        sent, seen, plans = [], [], [["tap 1", "open x"], ["key enter"], ["open x"], []]

        class Phone:
            apps = {"x": "x"}
            shell = lambda self, command: ""
            send = lambda self, name, value: sent.append((name, value))

            def read(self):
                raise Hidden("com.bank")

        class Planner:
            idle = {}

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
        for words in ("", "Nein", "Ja, nein, lass das", "Ja warte", "Vielleicht", "Schick"):
            self.assertFalse(yes(words), words)

    def test_nonsense_is_refused(self):
        for step in ("tap 0", "tap 99", "tap 4", "open whatsapp", "key power", "type", "rm x"):
            with self.assertRaises(ValueError, msg=step):
                parse(step, self.found)


if __name__ == "__main__":
    unittest.main()

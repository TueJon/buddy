import unittest

from buddy.android import Stop, elements, listing, parse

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

    def test_risky_label_ends_the_session(self):
        number = [i["label"] for i in self.found].index("Erase all data") + 1
        with self.assertRaises(Stop):
            parse(f"tap {number}", self.found)

    def test_nonsense_is_refused(self):
        for step in ("tap 0", "tap 99", "tap 4", "open whatsapp", "key power", "type ä", "rm x"):
            with self.assertRaises(ValueError, msg=step):
                parse(step, self.found)


if __name__ == "__main__":
    unittest.main()

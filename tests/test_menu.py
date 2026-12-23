import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from buddy import menu


class Menu(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "buddy/last.json"
        for target in (
            patch.object(menu, "store", lambda: self.path),
            patch("builtins.print"),
        ):
            target.start()
            self.addCleanup(target.stop)

    def answers(self, *lines):
        with patch("builtins.input", side_effect=lines):
            return menu.choose()

    def test_changes_are_the_next_suggestion(self):
        first = self.answers("2", "2", "2", "4", "2", "2", "x", "3")
        expected = {
            "provider": "eager",
            "planner": "api",
            "listener": "off",
            "pick": True,
            "debug": False,
            "seconds": 0,
        }
        self.assertEqual(first, expected)
        self.assertEqual(self.answers(""), expected)

    def test_routes_without_a_planner_do_not_ask_for_one(self):
        self.assertEqual(self.answers("2", "3", "", "", "")["provider"], "gemini")

    def test_the_recommendation_is_one_step_away_after_other_settings(self):
        self.answers("2", "2", "2", "4", "2", "2", "3")
        self.assertEqual(self.answers("2"), menu.recommended())
        # Now both are the same, so the menu offers only one of them.
        self.assertIsNone(self.answers("3"))

    def test_leaving_starts_and_stores_nothing(self):
        self.assertIsNone(self.answers("3"))
        self.assertFalse(self.path.exists())

    def test_an_unknown_stored_value_falls_back(self):
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({"provider": "gone", "seconds": 3600}))
        choice = self.answers("")
        self.assertEqual((choice["provider"], choice["seconds"]), ("silent", 3600))


if __name__ == "__main__":
    unittest.main()

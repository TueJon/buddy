"""The choice of the planner's model and effort."""

import unittest

from buddy import service
from buddy.providers import PLANNERS, PLANNING, Eager, brain


class Brain(unittest.TestCase):
    def test_without_a_wish_it_is_the_usual_model(self):
        self.assertEqual(brain({}), ("codex", PLANNING, "low"))
        self.assertEqual(brain({"planner": "api"}), ("api", PLANNING, "none"))

    def test_a_wish_counts_only_for_its_own_way(self):
        wish = {"planner": "codex", "models": {"codex": "gpt-6.2-sol", "api": "gpt-6-luna"}, "efforts": {"codex": "medium"}}
        self.assertEqual(brain(wish), ("codex", "gpt-6.2-sol", "medium"))
        self.assertEqual(brain({**wish, "planner": "api"}), ("api", "gpt-6-luna", "none"))
        self.assertIn(("planner", "gpt-6.2-sol", "codex"), service.models(wish))

    def test_what_is_not_offered_falls_back(self):
        self.assertEqual(brain({"planner": "x", "models": {"codex": "old"}, "efforts": {"codex": "ultra"}}), ("codex", PLANNING, "low"))
        astra = next(m for m in PLANNERS["api"].models if "astra" in m)
        self.assertEqual(brain({"planner": "api", "models": {"api": astra}})[2], "low")

    def test_the_effort_reaches_both_ways(self):
        route = Eager("gpt-6.2-sol", planner="codex", effort="medium")
        route.configuration(810)
        self.assertEqual(route.hands()[0::3], ("gpt-6.2-sol", "medium"))
        body = Eager("gpt-6.2-sol", planner="api", effort="low")
        body.configuration(810)
        self.assertEqual(body.request({"story": [], "speaking": False})["reasoning"], {"effort": "low"})


if __name__ == "__main__":
    unittest.main()

"""The list of values that the app shows is the one the code uses."""

import re
import unittest
from pathlib import Path

from buddy import codex, service, sharp, tuning
from buddy.providers import Eager

BUDDY = Path(tuning.__file__).parent


class Tuning(unittest.TestCase):
    def test_the_page_uses_the_listed_values(self):
        for where, file, source in (("adapter", "providers/eager.js", "config"), ("engine", "engine.js", "params")):
            code = (BUDDY / file).read_text()
            used = {n: {float(v) for v in re.findall(rf"\b{source}\.{n} \?\? ([\d.]+)", code)} for n in tuning.KNOBS}
            for knob in tuning.TABLE:
                if knob.where == where:
                    self.assertEqual(used[knob.name], {float(knob.value)}, knob.name)
            listed = {k.name for k in tuning.TABLE if k.where == where}
            if where == "adapter":
                self.assertEqual(set(re.findall(r"config\.(\w+) \?\? \d", code)), listed)

    def test_the_program_uses_the_listed_values(self):
        stills = int(re.search(r"^QUALITY = (\d+)", (BUDDY / "stills.py").read_text(), re.M)[1])
        found = {
            "codex.TURNS": codex.TURNS, "codex.THREADS": codex.THREADS, "codex.WAIT": codex.WAIT, "codex.REST": codex.REST,
            "sharp.PATIENCE": sharp.PATIENCE, "sharp.LOOKS": sharp.LOOKS, "stills.QUALITY": stills,
            "service.PATIENCE": service.PATIENCE,
        }
        listed = {k.where: k.value for k in tuning.TABLE if k.where not in tuning.FREE}
        self.assertEqual(listed, found)

    def test_changes_reach_the_page_and_nonsense_does_not(self):
        route = Eager(tuning={"gap": 200, "steady": 90, "turns": 99, "pause": -1, "lanes": 0, "hush": True, "what": 5})
        self.assertEqual(route.params["provider"]["gap"], 200)
        self.assertEqual(route.params["steady"], 90)
        self.assertNotIn("turns", {**route.params, **route.params["provider"]})
        self.assertEqual((route.tuning["gap"], route.tuning["pause"], route.tuning["hush"], route.tuning["lanes"]), (200, 700, 350, 2))
        self.assertNotIn("gap", Eager().params["provider"])


if __name__ == "__main__":
    unittest.main()

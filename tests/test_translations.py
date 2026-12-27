"""Every text of the app has a translation with the same placeholders."""

import ast
import re
import unittest
from pathlib import Path

from buddy.tuning import TABLE
from buddy.ui import i18n

UI = Path(i18n.__file__).parent


def texts():
    yield from (knob.what for knob in TABLE)
    for path in [*UI.glob("*.py"), UI.parent / "report.py"]:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_" and node.args:
                if isinstance(node.args[0], ast.Constant):
                    yield node.args[0].value


class Translations(unittest.TestCase):
    def test_every_catalog_is_complete(self):
        wanted = set(texts())
        self.assertGreater(len(wanted), 100)
        for file in (UI.parents[1] / "po").glob("*.po"):
            table = i18n.catalog(file.stem)
            self.assertEqual(sorted(wanted - table.keys()), [], file.name)
            self.assertEqual(sorted(table.keys() - wanted), [], file.name)
            for source, target in table.items():
                holes = [sorted(re.findall(r"{\w+}", t)) for t in (source, target)]
                self.assertEqual(*holes, source)


if __name__ == "__main__":
    unittest.main()

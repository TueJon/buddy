"""Translations straight from the .po files, so that nothing has to be compiled."""

import ast
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def language():
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        if value := os.environ.get(name):
            return value.split(":")[0].split("_")[0].split(".")[0].lower()
    return "en"


def catalog(code):
    try:
        text = (ROOT / "po" / f"{code}.po").read_text(encoding="utf-8")
    except OSError:
        return {}
    table, field, parts = {}, None, {}
    for line in [*text.splitlines(), ""]:
        if match := re.match(r"(msgid|msgstr)\s+(\".*\")$", line):
            field = match[1]
            parts[field] = ast.literal_eval(match[2])
        elif line.startswith('"') and field:
            parts[field] += ast.literal_eval(line)
        elif not line.strip():
            if parts.get("msgid") and parts.get("msgstr"):
                table[parts["msgid"]] = parts["msgstr"]
            field, parts = None, {}
    return table


_table = catalog(language())


def _(text):
    return _table.get(text, text)

"""Start menu of the local mode. The last choice is one Enter away."""

import json
import os
from pathlib import Path

# (option, question, choices as value and label). The first choice is recommended.
QUESTIONS = (
    (
        "provider",
        "Wie soll er antworten?",
        (
            ("silent", "Stumm · Antworten als Text"),
            ("eager", "Gespräch · GPT-Live spricht mit dir"),
            ("gemini", "Gemini Live · wartet, bis du fertig bist"),
            ("openai", "Alter Weg · wartet, bis du fertig bist"),
        ),
    ),
    (
        "planner",
        "Wer plant Klicks und Text?",
        (
            ("codex", "Codex-Abo · Terra 6.1, verbraucht dein Kontingent"),
            ("api", "OpenAI-API · Terra 6.1, etwas schneller, kostet pro Schritt"),
        ),
    ),
    (
        "listener",
        "Jeden Satz nochmal prüfen?",
        (
            ("check", "Ja, mit gpt-transcribe · schnell und billig"),
            ("api", "Mit Astra über die API · am genauesten, teuer"),
            ("codex", "Mit Astra über das Codex-Abo · langsam"),
            ("off", "Nein"),
        ),
    ),
    (
        "pick",
        "Welche Bildschirme?",
        ((False, "Alle"), (True, "In GNOME auswählen")),
    ),
    ("debug", "Lauf aufzeichnen?", ((True, "Ja"), (False, "Nein"))),
    (
        "seconds",
        "Wie lange höchstens?",
        ((600, "10 Minuten"), (3600, "1 Stunde"), (0, "Bis zum Stopp")),
    ),
)
# Only these routes plan in the host and can choose who does it.
PLANNED = ("silent", "eager")


def store():
    root = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(root) / "buddy/last.json"


def asked(choice, name):
    return name not in ("planner", "listener") or choice["provider"] in PLANNED


def load():
    """The last choice, or the suggestions where it is missing or no longer valid."""
    try:
        last = json.loads(store().read_text())
    except (OSError, ValueError):
        last = {}
    last = last if isinstance(last, dict) else {}
    known = {
        name: last[name] if last.get(name) in [v for v, _ in choices] else choices[0][0]
        for name, _, choices in QUESTIONS
    }
    return known, bool(last)


def save(choice):
    store().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    store().write_text(json.dumps(choice, indent=2) + "\n")


def describe(choice):
    return [
        f"{question.rstrip('?')}: {dict(choices)[choice[name]]}"
        for name, question, choices in QUESTIONS
        if asked(choice, name)
    ]


def select(question, labels, default):
    print(f"\n{question}")
    for number, label in enumerate(labels, 1):
        print(f"  {number}  {label}" + ("  ←" if number == default + 1 else ""))
    while True:
        answer = input(f"Enter = {default + 1}: ").strip()
        if not answer:
            return default
        if answer.isdecimal() and 1 <= int(answer) <= len(labels):
            return int(answer) - 1
        print(f"Bitte 1 bis {len(labels)}.")


def recommended():
    return {name: choices[0][0] for name, _, choices in QUESTIONS}


def show(title, choice):
    print(f"\n{title}")
    for line in describe(choice):
        print("  " + line)


def choose():
    """Ask what to start. None when the user leaves."""
    choice, before = load()
    best = recommended()
    print("Buddy")
    actions = [("best", "Mit empfohlenen Einstellungen starten")]
    if before and choice != best:
        show("Letztes Mal", choice)
        actions.insert(0, ("last", "Starten wie letztes Mal"))
    elif before:
        actions = [("best", "Starten wie letztes Mal (empfohlene Einstellungen)")]
    show("Empfohlen", best)
    actions += [("change", "Einstellungen ändern"), ("leave", "Beenden")]
    labels = [label for _, label in actions]
    action = actions[select("Was möchtest du?", labels, 0)][0]
    if action == "leave":
        return None
    if action == "best":
        choice = best
    if action == "change":
        for name, question, choices in QUESTIONS:
            if asked(choice, name):
                values = [value for value, _ in choices]
                labels = [label for _, label in choices]
                default = values.index(choice[name])
                choice[name] = values[select(question, labels, default)]
    save(choice)
    return choice

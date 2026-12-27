"""A scripted session. It needs no key, microphone or screen and controls nothing.

BUDDY_DEMO_LOG names a file that gets every command of the client, for tests/rig_check.py.
"""

import asyncio
import json
import math
import os
import random
import time

SCRIPT = {
    "en": [
        ("heard", "Open the browser and look up the opening hours of the Belvedere"),
        ("act", "Open the browser", [{"kind": "key", "text": "super"}]),
        ("act", "Search for the opening hours", [
            {"kind": "key", "text": "ctrl+l"},
            {"kind": "type", "text": "Belvedere Vienna opening hours"},
            {"kind": "key", "text": "enter"},
        ]),
        ("heard", " no wait, the Lower Belvedere"),
        ("result", "corrected"),
        ("act", "Correct the search", [
            {"kind": "type", "text": "Lower Belvedere opening hours"},
            {"kind": "key", "text": "enter"},
        ]),
        ("blocked", "Open the official page", "changed"),
        ("act", "Open the official page", [{"kind": "click", "x": 412, "y": 318}]),
        ("say", "The Lower Belvedere is open daily from 10 am to 6 pm. On 24 December it closes at 3 pm.", None),
        ("warn", "silent"),
        ("warn", "heard"),
        ("heard", " Great, write Anna that we meet there at two"),
        ("act", "Open the chat with Anna", [{"kind": "click", "x": 96, "y": 240}]),
        ("act", "Write the message", [
            {"kind": "type", "text": "Shall we meet at the Lower Belvedere at two?"}
        ]),
        ("act", "Send the message", [{"kind": "key", "text": "enter"}]),
        ("heard", " and delete the old note about it"),
        ("act", "Select the old note", [{"kind": "click", "x": 300, "y": 420}]),
        ("say", "Delete the note “Belvedere, maybe Sunday”?", "deletes"),
        ("act", "Delete the note", [{"kind": "key", "text": "delete"}]),
    ],
    "de": [
        ("heard", "Öffne den Browser und such die Öffnungszeiten vom Belvedere"),
        ("act", "Browser öffnen", [{"kind": "key", "text": "super"}]),
        ("act", "Öffnungszeiten suchen", [
            {"kind": "key", "text": "ctrl+l"},
            {"kind": "type", "text": "Belvedere Wien Öffnungszeiten"},
            {"kind": "key", "text": "enter"},
        ]),
        ("heard", " nein warte, vom Unteren Belvedere"),
        ("result", "corrected"),
        ("act", "Suche korrigieren", [
            {"kind": "type", "text": "Unteres Belvedere Öffnungszeiten"},
            {"kind": "key", "text": "enter"},
        ]),
        ("blocked", "Offizielle Seite öffnen", "changed"),
        ("act", "Offizielle Seite öffnen", [{"kind": "click", "x": 412, "y": 318}]),
        ("say", "Das Untere Belvedere ist täglich von 10 bis 18 Uhr geöffnet. Am 24. Dezember schließt es schon um 15 Uhr.", None),
        ("warn", "silent"),
        ("warn", "heard"),
        ("heard", " Super, schreib Anna, dass wir uns dort um zwei treffen"),
        ("act", "Chat mit Anna öffnen", [{"kind": "click", "x": 96, "y": 240}]),
        ("act", "Nachricht schreiben", [
            {"kind": "type", "text": "Treffen wir uns um zwei beim Unteren Belvedere?"}
        ]),
        ("act", "Nachricht abschicken", [{"kind": "key", "text": "enter"}]),
        ("heard", " und lösch die alte Notiz dazu"),
        ("act", "Alte Notiz auswählen", [{"kind": "click", "x": 300, "y": 420}]),
        ("say", "Die Notiz „Belvedere, vielleicht Sonntag“ löschen?", "deletes"),
        ("act", "Notiz löschen", [{"kind": "key", "text": "delete"}]),
    ],
}


async def play(write, commands, options):
    pace = options.get("pace", 1.0)
    loud = 0.0
    muted = False
    hands = ends = 0.0
    log = os.environ.get("BUDDY_DEMO_LOG")
    said, free = asyncio.Event(), asyncio.Event()
    free.set()
    stop = asyncio.Event()

    async def level():
        phase = 0.0
        while True:
            phase += 0.55
            wave = 0.55 + 0.3 * math.sin(phase) + random.uniform(-0.15, 0.15)
            write("level", v=0 if muted else round(max(0.03, loud * wave), 3))
            await asyncio.sleep(0.08)

    async def obey():
        nonlocal muted, ends
        while command := await commands.get():
            if log:
                with open(log, "a", encoding="utf-8") as file:
                    file.write(json.dumps(command) + "\n")
            if command.get("do") == "stop":
                break
            if command.get("do") == "mute":
                muted = bool(command.get("on"))
            elif command.get("do") == "typing":
                free.clear() if command.get("on") else free.set()
            elif command.get("do") == "extend" and ends:
                ends += command["seconds"]
                write("limit", left=ends - time.monotonic())
            elif command.get("do") == "say" and time.monotonic() < hands:
                # The same rule as in the real service.
                write("refused", text=command["text"])
            elif command.get("do") == "say":
                write("heard", text=" " + command["text"])
                said.set()
        stop.set()

    async def script():
        nonlocal loud, hands, ends
        number = 0
        write("early")
        for stage in ("microphone", "screens", "connect"):
            write("stage", stage=stage)
            await asyncio.sleep(0.5 * pace)
        write("live", seconds=options.get("seconds") or None, record=None)
        ends = time.monotonic() + options["seconds"] if options.get("seconds") else 0.0
        await asyncio.sleep(0.8 * pace)
        for kind, text, *rest in SCRIPT[options.get("language", "en")]:
            if kind == "heard":
                loud = 1.0
                for word in text.split(" "):
                    write("heard", text=word + " " if word else "")
                    await asyncio.sleep(0.16 * pace)
                loud = 0.0
            elif kind == "act":
                await free.wait()
                # Large enough for every arrangement of monitors.
                write("look", boxes=[[-20000, -20000, 40000, 40000]])
                number += 1
                write("plan", response=f"plan{number}", ms=random.randint(900, 1900), speaking=False, stale=False,
                      behind=0, heard="", seen=text, aim=text, steps=[s.get("text") or s["kind"] for s in rest[0]], effect="local", say="")
                hands = math.inf
                write("act", aim=text, steps=rest[0])
                if rest[0][0]["kind"] == "click":
                    write("click")
                await asyncio.sleep(0.5 * pace)
                write("delivered")
                hands = time.monotonic() + 1
                await asyncio.sleep(0.4 * pace)
            elif kind == "result":
                write("result", state=text)
            elif kind == "blocked":
                write("result", state="blocked", aim=text, why=rest[0])
                await asyncio.sleep(2 * pace)
            elif kind == "warn":
                write("warn", code=text)
                await asyncio.sleep(2 * pace)
            else:
                said.clear()
                write("say", text=text, ask=bool(rest[0]), lock=rest[0])
                if rest[0]:
                    await said.wait()
                await asyncio.sleep((1.2 if rest[0] else 2.5) * pace)
        await asyncio.sleep(1.5 * pace)

    helpers = [asyncio.create_task(level()), asyncio.create_task(obey())]
    main = asyncio.create_task(script())
    ended = asyncio.create_task(stop.wait())
    await asyncio.wait((main, ended), return_when=asyncio.FIRST_COMPLETED)
    for task in (*helpers, main, ended):
        task.cancel()
    return {"reason": "stop" if stop.is_set() else "finished", "actions": 0}

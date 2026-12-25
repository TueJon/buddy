"""Where the time of spoken requests goes on a real phone. Harmless tasks, every setting is put back.

    python -m tests.android_speed SERIAL OUT.jsonl [TASK ...]

The clock starts when the request is known as text and includes the connection to the phone.
"""

import json
import re
import signal
import sys
import time

from buddy import android
from buddy.codex import Codex

SAVED = ("system screen_off_timeout", "system font_scale", "secure ui_night_mode")
TASKS = {
    "timeout": "Stell bitte ein, dass der Bildschirm nach fünf Minuten ausgeht, nein warte, nach zwei Minuten.",
    "dark": "Mach den Dunkelmodus {}.",
    "font": "Die Schrift ist so klein, mach sie eine Stufe größer.",
    "calc": "Was ist 128 mal 37 minus 99?",
    "battery": "Wie viel Prozent Akku hat das Handy noch?",
    "version": "Welche Android-Version läuft da drauf?",
}


def main():
    serial, out, *names = sys.argv[1:]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # A timeout must still put the settings back.
    side = android.Device(serial)
    get = lambda name: side.shell(f"settings get {name}").strip()
    before = {name: get(name) for name in SAVED}
    night, scale = before[SAVED[2]] == "2", before[SAVED[1]]
    level = re.search(r"level: (\d+)", side.shell("dumpsys battery")).group(1)
    release = side.shell("getprop ro.build.version.release").strip()
    side.close()  # Android allows one reader at a time. Plain commands still work.
    checks = {
        "timeout": lambda say: get(SAVED[0]) == "120000",
        "dark": lambda say: get(SAVED[2]) == ("1" if night else "2"),
        "font": lambda say: float(get(SAVED[1])) > float(scale if scale != "null" else 1),
        "calc": lambda say: "4637" in re.sub(r"\D", "", say),
        "battery": lambda say: level in say,
        "version": lambda say: re.search(rf"\b{release}\b", say) is not None,
    }

    def restore():
        side.shell(f"settings put {SAVED[0]} {before[SAVED[0]]}")
        side.shell(f"settings delete {SAVED[1]}" if scale == "null" else f"settings put {SAVED[1]} {scale}")
        side.shell(f"cmd uimode night {'yes' if night else 'no'}")

    codex = Codex()
    codex.open()
    try:
        for name in names or TASKS:
            for package in android.APPS.values():
                side.shell(f"am force-stop {package}")
            side.shell("input keyevent 224; wm dismiss-keyguard; input keyevent 3")
            for worker in codex.warm(android.role(side), android.SCHEMA):  # As the server does while nobody speaks.
                worker.join()
            clock = time.monotonic()
            phone = android.Device(serial)
            phone.wake()
            ready = time.monotonic() - clock
            result = android.run(phone, codex, TASKS[name].format("aus" if night else "ein"), log=lambda _: None)
            total = time.monotonic() - clock
            phone.close()
            time.sleep(0.4)
            row = {"task": name, "right": bool(checks[name](result["say"])), "total": round(total, 1), "ready": round(ready, 2), **result}
            with open(out, "a") as file:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
            parts = " ".join(f"{r['look']}/{r['plan']}/{r['act']}{'*' if r.get('sure') else ''}" for r in result["rounds"])
            print(name, "ok" if row["right"] else "WRONG", row["total"], "ready", row["ready"], "look/plan/act", parts, "|", result["say"][:70], flush=True)
            restore()
    finally:
        codex.close()
        restore()
        for package in android.APPS.values():
            side.shell(f"am force-stop {package}")
        side.shell("input keyevent 3; input keyevent 223")
        print("restored", {name: get(name) for name in SAVED} == before)


if __name__ == "__main__":
    main()

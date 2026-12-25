"""Harmless tasks on a real Android device. Android itself says whether they worked."""

import argparse
import json
import re
import signal
import sys
import time

from buddy.android import APPS, Device, Stop, run
from buddy.codex import Codex

SAVED = ("system screen_off_timeout", "system font_scale", "secure ui_night_mode")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial")
    parser.add_argument("out")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--picture", action="store_true")
    parser.add_argument("--only")
    args = parser.parse_args()
    # A timeout must still put the settings back.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    device = Device(args.serial)
    assert device.shell("getprop ro.product.model").strip() == "Pixel 8 Pro"
    get = lambda name: device.shell(f"settings get {name}").strip()
    before = {name: get(name) for name in SAVED}
    print("before", before)
    night = "yes" if before["secure ui_night_mode"] == "2" else "no"
    build = device.shell("getprop ro.build.id").strip()

    def restore():
        device.shell(f"settings put system screen_off_timeout {before['system screen_off_timeout']}")
        if before["system font_scale"] == "null":
            device.shell("settings delete system font_scale")
        else:
            device.shell(f"settings put system font_scale {before['system font_scale']}")
        device.shell(f"cmd uimode night {night}")

    def screen():
        return " ".join(item["label"] for item in device.read())

    scale = float(before["system font_scale"]) if before["system font_scale"] != "null" else 1.0
    wanted = "aus" if night == "yes" else "ein"
    tasks = {
        "timeout": ("Stell ein, dass sich der Bildschirm erst nach fünf Minuten ausschaltet.",
                    lambda say: get("system screen_off_timeout") == "300000"),
        "dark": (f"Schalte den Dunkelmodus {wanted}.",
                 lambda say: get("secure ui_night_mode") == ("1" if night == "yes" else "2")),
        "font": ("Mach die Schrift eine Stufe größer.",
                 lambda say: float(get("system font_scale")) > scale),
        "calc": ("Öffne den Rechner und rechne 47 mal 86 plus 19.",
                 lambda say: "4061" in re.sub(r"[.,\s]", "", screen() + say)),
        "search": ("Such in den Einstellungen nach NFC und öffne die Seite dazu.",
                   lambda say: "NFC" in screen() and "Search" not in screen()[:40]),
        "build": ("Welche Build-Nummer hat dieses Handy?",
                  lambda say: build.lower() in say.lower()),
    }
    if args.only:
        tasks = {name: tasks[name] for name in args.only.split(",")}
    codex = Codex()
    codex.open()
    try:
        with open(args.out, "a") as out:
            for trial in range(args.trials):
                for name, (request, check) in tasks.items():
                    device.wake()
                    for package in APPS.values():
                        device.shell(f"am force-stop {package}")
                    device.send("open", "settings")
                    time.sleep(1.5)
                    result = run(device, codex, request, picture=args.picture, log=lambda _: None)
                    time.sleep(0.5)
                    try:
                        verified = check(result["say"])
                    except (Stop, ValueError):
                        verified = False
                    row = {"task": name, "trial": trial, "picture": args.picture,
                           "verified": verified, **result}
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
                    print(name, "verified" if verified else "FAILED", "claimed" if result["ok"] else "-",
                          result["seconds"], "s", len(result["rounds"]), "rounds", result["say"][:120], flush=True)
                    restore()
    finally:
        codex.close()
        restore()
        for package in APPS.values():
            device.shell(f"am force-stop {package}")
        device.shell("input keyevent 3; input keyevent 223")
        device.close()
        print("after", {name: get(name) for name in SAVED})


if __name__ == "__main__":
    main()

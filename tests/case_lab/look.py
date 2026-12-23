import json, sys
from playwright.sync_api import sync_playwright
from cases import CASES
from pathlib import Path
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    for n in map(int, sys.argv[2].split(",")):
        c = CASES[n]
        for m, mon in enumerate(c["desk"]["monitors"]):
            w, h, s = mon["size"]
            page = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=s)
            page.on("pageerror", lambda e: print("ERR", e))
            page.goto(Path("desk.html").resolve().as_uri())
            page.evaluate("c => setup(c)", mon)
            page.screenshot(path=f"{sys.argv[1]}/c{n}m{m}.png")

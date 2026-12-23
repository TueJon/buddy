"""Harder drawn screens: every window looks alike on all monitors, small dark text, 12 to 16 px targets."""

import json
import random
import sys
from pathlib import Path

W, H = 1920, 1080
CSS = """*{box-sizing:border-box;margin:0}body{width:1920px;height:1080px;overflow:hidden;background:#16181d;color:#c3c8d1;
font:11px Ubuntu,'Noto Sans',sans-serif}.g{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;padding:6px;height:1080px}
.p{background:#1f2228;border:1px solid #30343c;border-radius:5px;overflow:hidden}.h{height:24px;background:#2a2e36;display:flex;
align-items:center;padding:0 6px;gap:6px}.r{height:19px;display:flex;align-items:center;gap:7px;padding:0 6px;border-bottom:1px solid #272a31;
white-space:nowrap}.i{width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;font-size:11px;flex:none}
.c{width:12px;height:12px;border:1px solid #7a808c;border-radius:2px;flex:none}.s{flex:1}.d{color:#868d99}"""
AREAS = ["Lager", "Versand", "Einkauf", "Technik", "Vertrieb", "Personal"]
WORDS = "Pumpe|Ventil|Motor|Kabel|Filter|Sensor|Riemen|Lampe|Schalter|Dichtung".split("|")


def main(folder, zoom=1.0):
    css = CSS.replace("width:1920px;height:1080px", f"zoom:{zoom};width:{1920 / zoom}px;height:{1080 / zoom}px").replace(
        "height:1080px}", f"height:{1080 / zoom}px}}"
    )
    from playwright.sync_api import sync_playwright

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    r, tasks = random.Random(77), []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome")
        page = browser.new_page(viewport={"width": W, "height": H})
        for s in range(3):
            layout = [r.sample(AREAS, 3) for _ in range(3)]
            for m in range(3):
                html, rows = "", []
                for a, area in enumerate(layout[m]):
                    lines = ""
                    codes = r.sample(range(1000, 9999), 50)
                    for i, code in enumerate(codes):
                        # Neighbours differ in one digit.
                        code = codes[i - 1] + 1 if i % 2 and codes[i - 1] % 10 < 9 else code
                        value = f"{r.randint(1, 99)},{r.randint(10, 99)}"
                        name = f"a{a}i{i}"
                        lines += (
                            f'<div class="r"><span class="c" data-t="box.{name}"></span><span class="d" style="width:34px">{code}</span>'
                            f'<span class="s">{r.choice(WORDS)} {r.choice("ABCDEFGH")}{r.randint(10, 99)}</span><span data-v="{name}">{value} €</span>'
                            f'<span class="i" data-t="edit.{name}">✎</span><span class="i" data-t="info.{name}">ⓘ</span><span class="i" data-t="bin.{name}">✕</span></div>'
                        )
                        rows.append((area, code, value, name))
                    html += f'<div class="p"><div class="h"><b>{area}</b><span class="s"></span><span class="i" data-t="gear.a{a}">⚙</span><span class="i">✕</span></div>{lines}</div>'
                page.set_content(f"<!doctype html><meta charset=utf-8><style>{css}</style><div class=g>{html}</div>")
                page.screenshot(path=folder / f"s{s}m{m}.png")
                boxes = page.evaluate("Object.fromEntries([...document.querySelectorAll('[data-t]')].map(e=>{const b=e.getBoundingClientRect();return [e.dataset.t,[b.x,b.y,b.width,b.height]]}))")
                for k, (area, code, value, name) in enumerate(r.sample(rows, 8)):
                    kind = ("tiny", "icon", "icon", "read")[k % 4]
                    entry = {"scene": s, "monitor": m, "kind": kind}
                    if kind == "read":
                        entry |= {"text": f"was kostet der Artikel {code} bei {area}, sag mir den Preis", "answer": value}
                    else:
                        what, text = [("box", "hak das Kästchen an"), ("edit", "klick auf den Stift"), ("info", "klick auf das Info-Symbol")][k % 4]
                        entry |= {"text": f"{text} beim Artikel {code} bei {area}", "boxes": [boxes[f"{what}.{name}"]]}
                    entry["twins"] = sum(area in x for x in layout) > 1
                    tasks.append(entry)
                for a, area in enumerate(layout[m]):
                    if sum(area in x for x in layout) > 1:
                        # The same panel is on several monitors. Only the pointer tells which one is meant.
                        tasks.append({"scene": s, "monitor": m, "kind": "here", "twins": False, "text": f"klick hier beim Bereich {area} auf das Zahnrad", "boxes": [boxes[f"gear.a{a}"]]})
        browser.close()
    (folder / "tasks.json").write_text(json.dumps(tasks, indent=1, ensure_ascii=False))
    from collections import Counter

    print(Counter(t["kind"] for t in tasks))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)

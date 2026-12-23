"""One rule for every set of monitors, tried on five of them. dynamic.py build OUT | dynamic.py run OUT RESULT PART/PARTS"""

import json
import os
import random
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


# Width and height in real pixels, and the scale set in GNOME.
LAYOUTS = {
    "one Full HD": [(1920, 1080, 1)],
    "laptop 200 % + ultrawide": [(2880, 1800, 2), (3440, 1440, 1)],
    "4K at 200 % + two Full HD": [(3840, 2160, 2), (1920, 1080, 1), (1920, 1080, 1)],
    "two WQHD": [(2560, 1440, 1), (2560, 1440, 1)],
    "four Full HD": [(1920, 1080, 1)] * 4,
}
SHARP, CALM = 1.0, 2 / 3


def sizes(monitors, focus):
    """Text is as large as the scale makes it, so the picture follows logical pixels: all of them where the user
    is, two thirds elsewhere, and never more than the monitor has."""
    out = []
    for i, (w, h, scale) in enumerate(monitors):
        share = min(1, (SHARP if i == focus else CALM) / scale)
        out.append((round(w * share), round(h * share)))
    return out


def build(folder):
    from hard import AREAS, CSS, WORDS
    from playwright.sync_api import sync_playwright

    folder.mkdir(parents=True, exist_ok=True)
    r, tasks = random.Random(11), []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome")
        for s, (name, monitors) in enumerate(LAYOUTS.items()):
            areas = r.sample([f"{a} {k}" for a in AREAS for k in "AB"], 3 * len(monitors))
            for m, (w, h, scale) in enumerate(monitors):
                w, h = w // scale, h // scale
                page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
                html, rows = "", []
                for a, area in enumerate(areas[3 * m : 3 * m + 3]):
                    lines, codes = "", r.sample(range(1000, 9999), (h - 40) // 19)
                    for i, code in enumerate(codes):
                        code = codes[i - 1] + 1 if i % 2 else code
                        value, key = f"{r.randint(1, 99)},{r.randint(10, 99)}", f"a{a}i{i}"
                        lines += (
                            f'<div class="r"><span class="c" data-t="box.{key}"></span><span class="d" style="width:34px">{code}</span>'
                            f'<span class="s">{r.choice(WORDS)} {r.choice("ABCDEFGH")}{r.randint(10, 99)}</span><span>{value} €</span>'
                            f'<span class="i" data-t="edit.{key}">✎</span><span class="i" data-t="info.{key}">ⓘ</span><span class="i">✕</span></div>'
                        )
                        rows.append((area, code, value, key))
                    html += f'<div class="p"><div class="h"><b>{area}</b><span class="s"></span><span class="i">✕</span></div>{lines}</div>'
                css = CSS.replace("width:1920px;height:1080px", f"width:{w}px;height:{h}px").replace("height:1080px}", f"height:{h}px}}")
                page.set_content(f"<!doctype html><meta charset=utf-8><style>{css}</style><div class=g>{html}</div>")
                page.screenshot(path=folder / f"s{s}m{m}.png")
                boxes = page.evaluate("Object.fromEntries([...document.querySelectorAll('[data-t]')].map(e=>{const b=e.getBoundingClientRect();return [e.dataset.t,[b.x,b.y,b.width,b.height]]}))")
                page.close()
                for k, (area, code, value, key) in enumerate(r.sample(rows, 12 // len(monitors))):
                    what, text = [("box", "hak das Kästchen an"), ("edit", "klick auf den Stift"), ("info", "klick auf das Info-Symbol")][k % 3]
                    base = {"scene": s, "monitor": m, "layout": name}
                    if k % 4 == 3:
                        tasks.append(base | {"kind": "read", "say": f"was kostet der Artikel {code} bei {area}, sag mir den Preis", "answer": value})
                    else:
                        tasks.append(base | {"kind": what, "say": f"{text} beim Artikel {code} bei {area}", "boxes": [[v * scale for v in boxes[f"{what}.{key}"]]]})
        browser.close()
    (folder / "tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=1))
    print(len(tasks), "tasks")


def run(folder, result, share):
    from lab import ALONE, PICTURES, Image, Lab, jpeg, judge, part

    lab = Lab(folder)
    number, parts = map(int, share.split("/"))
    tasks = json.loads((folder / "tasks.json").read_text())
    for i, t in enumerate(tasks):
        # The pointer is on the wanted monitor in two of three cases.
        n = len(LAYOUTS[t["layout"]])
        t["focus"] = t["monitor"] if i % 3 else (t["monitor"] + 1) % n

    if only := os.environ.get("LAYOUTS"):
        tasks = [t for t in tasks if t["layout"] in only.split(";")]

    def work(task):
        monitors, focus, looked = LAYOUTS[task["layout"]], task["focus"], 0
        log = {"seconds": 0, "rounds": 0, "tokens": 0, "fresh": 0}
        for _ in range(3):
            size = sizes(monitors, focus)
            shots = [lab.screen(task["scene"], i).resize(s, Image.Resampling.LANCZOS) for i, s in enumerate(size)]
            PICTURES["dynamic"] = "PLACE"
            role, schema = lab.role("dynamic", 1)
            what = (
                f"{len(size)} picture(s), one per monitor from left to right, numbered from 1, with these pixel sizes: "
                + ", ".join(f"{i} is {w}x{h}" for i, (w, h) in enumerate(size, 1))
                + f". Picture {focus + 1} is sharp. Every pointer step names the monitor first, then the pixels in its own picture: "
                "click N X Y, for example click 1 640 200. If the target is on another picture and you cannot read its label for "
                "certain, return the single step look N, you then get monitor N sharp"
            )
            role = (*role[:2], role[2].replace("PLACE", what))
            says = {"type": "text", "text": ALONE + f"User: {task['say']}\n\nThe user has paused.\nThe mouse pointer of the user is on monitor {task['focus'] + 1}."}
            answer = lab.ask(role, schema, [says, *(part(jpeg(im, 75)) for im in shots)], log)
            look = next((s.split() for s in answer["steps"] if s.startswith("look ")), None)
            if not look or not look[1].isdigit() or not 1 <= int(look[1]) <= len(size):
                break
            focus, looked = int(look[1]) - 1, looked + 1
        point = None
        for step in answer["steps"]:
            word, *v = step.split()
            if word in ("click", "double", "rightclick") and len(v) >= 3:
                m = int(v[0]) - 1
                if m < len(size):
                    point = [m, float(v[1]) * monitors[m][0] / size[m][0], float(v[2]) * monitors[m][1] / size[m][1]]
                break
        log.update(point=point, said=answer["say"], steps=answer["steps"], looked=looked)
        return log

    def job(task):
        try:
            log = work(task)
            log["ok"] = judge(task, log)
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            log = {"error": str(error), "ok": False}
        log |= {k: task[k] for k in ("layout", "monitor", "focus", "kind", "say")}
        with lab.guard, result.open("a") as file:
            file.write(json.dumps(log, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(job, tasks[number::parts]))
    lab.codex.close()


def table(result):
    rows = [json.loads(x) for x in result.open()]
    for name, monitors in LAYOUTS.items():
        mine = [r for r in rows if r["layout"] == name]
        good = [r for r in mine if "error" not in r]
        print(f"{name:28} hits {sum(r['ok'] for r in good)}/{len(good)}, no answer {len(mine) - len(good)}, median {st.median(r['seconds'] for r in good):.2f} s, "
              f"looked {sum(r['looked'] > 0 for r in good)}, new tokens {st.mean(r['fresh'] / r['rounds'] for r in good):.0f}, sizes {sizes(monitors, 0)}")
    for r in rows:
        if not r["ok"]:
            print(r["layout"], r["kind"], r["say"], r["monitor"] + 1, r["focus"] + 1, r.get("steps"), r.get("said"), r.get("error"))


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    if command == "build":
        build(folder)
    elif command == "run":
        run(folder, Path(sys.argv[3]), sys.argv[4])
    else:
        table(folder)

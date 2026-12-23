"""Drawn monitors, 1920x1080 each, with known places of every target. Nothing here is real data."""

import json
import random
from pathlib import Path

W, H = 1920, 1080
CSS = """*{box-sizing:border-box;margin:0}body{width:1920px;height:1080px;overflow:hidden;background:#2b3245;
font:14px Ubuntu,Cantarell,'Noto Sans',sans-serif;color:#222}.top{height:32px;background:#111;color:#eee;display:flex;
justify-content:space-between;align-items:center;padding:0 14px;font-size:13px}.win{position:absolute;background:#fafafa;
border-radius:10px;overflow:hidden;box-shadow:0 6px 30px #0008;display:flex;flex-direction:column}.bar{height:38px;flex:none;
background:#e4e4e6;display:flex;align-items:center;padding:0 8px;gap:4px;font-size:13px}.bar .t{padding:6px 10px;border-radius:7px;
max-width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bar .on{background:#fff}.sp{flex:1}.ic{width:22px;height:22px;
display:inline-flex;align-items:center;justify-content:center;border-radius:5px;font-size:14px;color:#555;flex:none}.row{display:flex;
align-items:center;border-bottom:1px solid #e5e5e5;gap:10px;padding:0 10px;white-space:nowrap;overflow:hidden}.body{display:flex;flex:1;
min-height:0}.side{width:230px;background:#f0f0f2;border-right:1px solid #ddd;padding:8px;flex:none;font-size:13px}.mono{font:13px/18px
'Ubuntu Mono','DejaVu Sans Mono',monospace;white-space:pre}.box{width:14px;height:14px;border:1px solid #888;border-radius:3px;
background:#fff;display:inline-block;flex:none}.dim{color:#777}.x{width:14px;height:14px;font-size:11px;line-height:14px;text-align:center;
color:#666;display:inline-block}"""
NAMES = "Lena Brandt|Markus Hofer|Sofia Reiter|Paul Winkler|Nina Koller|David Egger|Anna Pichler|Tobias Maier|Eva Lang|Simon Bauer".split("|")
SUBJECTS = "Angebot Nordbau|Angebot Nordlicht|Rechnung 4471|Rechnung 4417|Termin Donnerstag|Termin Dienstag|Protokoll Baustelle|Protokoll Werkstatt|Zugang zum Server|Rückfrage zum Plan".split("|")
FILES = "invoice_parser.py|invoice_printer.py|user_store.py|user_state.py|session.py|sessions.py|config_loader.py|config_reader.py|export_pdf.py|export_pdfs.py|main.py|mail.py|queue_worker.py|quote_worker.py|retry.py|report.py".split("|")
DOCS = "Rechnung-2026-11.pdf|Rechnung-2026-12.pdf|Rechnung-2025-12.pdf|Plan-EG-v3.dwg|Plan-EG-v8.dwg|Plan-OG-v3.dwg|Fotos Dach|Fotos Dachboden|Stundenliste.ods|Stundenlisten alt|Vertrag_final.odt|Vertrag_final2.odt|notizen.txt|budget.ods".split("|")


def t(name, html, cls="", style="", tag="span"):
    return f'<{tag} data-t="{name}" class="{cls}" style="{style}">{html}</{tag}>'


def window(x, y, w, h, bar, body):
    return f'<div class="win" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px"><div class="bar">{bar}<span class="sp"></span>{t("min","–","ic")}{t("max","▢","ic")}{t("close","✕","ic")}</div>{body}</div>'


def mail(r, x, y, w, h):
    rows, tasks = "", []
    people = r.choices(NAMES, k=60)
    n = min(26, (h - 90) // 34)
    used = set()
    for i in range(n):
        subject = r.choice(SUBJECTS)
        while (people[i], subject) in used:
            people[i], subject = r.choice(NAMES), r.choice(SUBJECTS)
        used.add((people[i], subject))
        rows += f'<div class="row" style="height:34px">{t(f"box{i}","","box")}{t(f"star{i}","☆","ic")}<span style="width:150px"><b>{people[i]}</b></span>{t(f"mail{i}",subject,"","width:220px;height:30px;line-height:30px")}<span class="dim sp">Hallo, anbei wie besprochen die Unterlagen und</span>{t(f"arch{i}","🗄","ic")}{t(f"later{i}","🕓","ic")}<span class="dim">{r.randint(7,18)}:{r.randint(10,59)}</span></div>'
    for i in r.sample(range(n), 5):
        who, what = people[i], (rows.split(f'data-t="mail{i}"')[1].split(">")[1].split("<")[0])
        tasks += [(f"öffne die Mail von {who} mit dem Betreff {what}", [f"mail{i}"], "text"),
                  (f"hak das Kästchen an bei der Mail von {who}, {what}", [f"box{i}"], "tiny"),
                  (f"gib der Mail von {who}, {what} einen Stern", [f"star{i}"], "icon")]
    body = f'<div class="body"><div class="side"><p>Posteingang</p><p>Entwürfe</p><p>Gesendet</p><p>Spam</p></div><div style="flex:1;overflow:hidden">{rows}</div></div>'
    return window(x, y, w, h, '<span class="t on">Posteingang – Mail</span><span class="t">Kalender</span>', body), tasks, "in der Mail-App"


def editor(r, x, y, w, h):
    files = r.sample(FILES, 14)
    tree = "".join(f'<div style="height:22px;display:flex;align-items:center;gap:4px">{t(f"file{i}",f,"","height:22px;line-height:22px;flex:1")}</div>' for i, f in enumerate(files))
    tabs = "".join(f'<span class="t {"on" if i == 1 else ""}">{f} {t(f"tabx{i}","✕","x")}</span>' for i, f in enumerate(files[:4]))
    names = r.sample("load_invoice parse_line sum_total check_tax read_header write_row open_store close_store".split(), 6)
    lines, code = [], []
    for name in names:
        lines += [f"def {name}(path, limit={r.randint(10,99)}):", '    """Read one entry."""', f"    result = {r.choice(names)}(path)", f"    if len(result) > {r.randint(100,999)}:", "        return None", "    return result", ""]
    for i, line in enumerate(lines[: (h - 90) // 18]):
        code.append(f'<div style="height:18px">{t(f"line{i+1}",f"{i+1:>4} ","dim")} {line}</div>')
    tasks = [(f"öffne im Dateibaum die Datei {files[i]}", [f"file{i}"], "text") for i in r.sample(range(4, 14), 4)]
    i = r.randrange(4)
    tasks += [(f"klick auf das kleine x am Editor-Tab {files[i]}, mit der Maus", [f"tabx{i}"], "tiny")]
    i = r.randrange(12, min(len(code), 40))
    tasks += [(f"klick auf die Zeilennummer {i}, da will ich einen Breakpoint", [f"line{i}"], "tiny")]
    where = r.randrange(6)
    limit = lines[where * 7].split("limit=")[1][:2]
    tasks += [(f"welchen Wert hat limit bei der Funktion {names[where]}, sag mir die Zahl", limit, "read")]
    body = f'<div class="body"><div class="side">{tree}</div><div class="mono" style="flex:1;background:#fff;padding:8px;overflow:hidden">{"".join(code)}</div></div>'
    return window(x, y, w, h, tabs, body), tasks, "im Editor"


def terminal(r, x, y, w, h):
    code = f"E{r.randint(1000,9999)}"
    path = f"/srv/{r.choice(['nord','sued','ost'])}/build-{r.randint(100,999)}/out.log"
    names = r.sample(["deploy", "deploy-old", "logs", "logs-db", "server", "server2"], 4)
    tabs = "".join(t(f"tab{i}", n, "t on" if i == 0 else "t") for i, n in enumerate(names))
    out = ["$ make release"] + [f"[{r.randint(10,59)}:{r.randint(10,59)}] step {i} compile module_{r.randint(10,99)}.c ok" for i in range((h - 190) // 18)]
    out += [f"error {code}: cannot write {path}", "make: *** [release] Error 2", "$ █"]
    i = r.randrange(1, 4)
    tasks = [(f"klick im Terminal auf den Tab {names[i]}", [f"tab{i}"], "text"),
             ("welche Fehlernummer steht im Terminal, sag sie mir genau", code[1:], "read"),
             ("in welche Datei konnte er im Terminal nicht schreiben, sag mir den Pfad", path, "read")]
    body = f'<div class="mono" style="flex:1;background:#1d1f28;color:#d8dee9;padding:8px">' + "\n".join(out) + "</div>"
    return window(x, y, w, h, tabs, body), tasks, "im Terminal"


def files(r, x, y, w, h):
    names = r.sample(DOCS, 14)
    rows = "".join(f'<div class="row" style="height:30px">{t(f"pick{i}","","box")}{t(f"doc{i}",n,"","width:260px;height:26px;line-height:26px")}<span class="dim sp">{r.randint(1,900)} kB</span>{t(f"dots{i}","⋮","ic")}</div>' for i, n in enumerate(names))
    tasks = []
    for i in r.sample(range(14), 4):
        tasks += [(f"wähl im Dateimanager {names[i]} aus", [f"doc{i}", f"pick{i}"], "text"),
                  (f"mach im Dateimanager das Menü mit den drei Punkten bei {names[i]} auf", [f"dots{i}"], "icon")]
    body = f'<div class="body"><div class="side"><p>Zuletzt</p><p>Dokumente</p><p>Downloads</p></div><div style="flex:1">{rows}</div></div>'
    return window(x, y, w, h, '<span class="ic">‹</span><span class="ic">›</span><span class="t on">Dokumente</span>', body), tasks, "im Dateimanager"


def table(r, x, y, w, h):
    n = min(30, (h - 100) // 28)
    ids = r.sample(range(1010, 1099), n)
    rows = "".join(f'<div class="row" style="height:28px"><span style="width:60px" class="dim">#{k}</span>{t(f"pr{i}",r.choice(["Fix","Add","Drop"])+" "+r.choice(["login","export","cache","search"])+" "+r.choice(["timeout","button","index","layout"]),"","width:260px")}<span class="sp dim">{r.choice(NAMES)}</span>{t(f"ok{i}","✓","ic")}{t(f"no{i}","✕","ic")}{t(f"edit{i}","✎","ic")}</div>' for i, k in enumerate(ids))
    tasks = []
    for i in r.sample(range(n), 3):
        tasks += [(f"klick in der Ticketliste bei Nummer {ids[i]} auf den Bearbeiten-Stift", [f"edit{i}"], "icon"),
                  (f"klick in der Ticketliste bei Nummer {ids[i]} auf den Haken", [f"ok{i}"], "icon")]
    pages = "".join(t(f"page{i}", str(i), "ic") for i in range(1, 9))
    tasks += [("geh in der Ticketliste unten auf Seite " + str(k), [f"page{k}"], "icon") for k in r.sample(range(1, 9), 1)]
    body = f'<div style="flex:1">{rows}<div style="padding:6px">{pages}</div></div>'
    return window(x, y, w, h, '<span class="t on">Tickets – Browser</span><span class="t">Doku</span><span class="t">Wiki</span>', body), tasks, "in der Ticketliste"


APPS = {"mail": mail, "editor": editor, "terminal": terminal, "files": files, "table": table}
# Each scene: the windows of its three monitors, left to right. Terminals and tables repeat on purpose.
SCENES = [
    [["editor"], ["mail"], ["terminal", "files"]],
    [["terminal", "table"], ["editor"], ["terminal", "mail"]],
    [["files", "table"], ["terminal"], ["table", "editor"]],
    [["mail"], ["terminal", "files"], ["editor"]],
]


def monitor(r, apps):
    html, tasks = "", []
    for k, app in enumerate(apps):
        w = 1900 if len(apps) == 1 else 945
        part, some, _ = APPS[app](r, 10 + k * 955, 42, w, 1028)
        html += part.replace('data-t="', f'data-t="{k}{app}.')
        for text, target, kind in some:
            tasks.append((text, [f"{k}{app}.{n}" for n in target] if kind != "read" else target, kind, app))
    top = '<div class="top"><span>Aktivitäten</span><span>Mi 23. Dez 18:42</span><span>🔊 🔋 ⏻</span></div>'
    return f"<!doctype html><meta charset=utf-8><style>{CSS}</style>{top}{html}", tasks


def build(folder, chrome="/usr/bin/google-chrome"):
    from playwright.sync_api import sync_playwright

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    r = random.Random(23)
    everything = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome)
        page = browser.new_page(viewport={"width": W, "height": H})
        for s, scene in enumerate(SCENES):
            found = []
            for m, apps in enumerate(scene):
                html, tasks = monitor(r, apps)
                page.set_content(html)
                page.screenshot(path=folder / f"s{s}m{m}.png")
                boxes = page.evaluate("Object.fromEntries([...document.querySelectorAll('[data-t]')].map(e=>{const b=e.getBoundingClientRect();return [e.dataset.t,[b.x,b.y,b.width,b.height]]}))")
                found.append((tasks, boxes, apps))
            for m, (tasks, boxes, apps) in enumerate(found):
                for text, target, kind, app in tasks:
                    twins = sum(app in a for a in scene) > 1
                    entry = {"scene": s, "monitor": m, "text": text, "kind": kind, "twins": twins}
                    if kind == "read":
                        entry["answer"] = target
                    else:
                        entry["boxes"] = [boxes[n] for n in target]
                        if any(b[1] + b[3] > 1070 or b[2] == 0 for b in entry["boxes"]):
                            continue
                    everything.append(entry)
        browser.close()
    (folder / "tasks.json").write_text(json.dumps(everything, indent=1, ensure_ascii=False))
    return everything


if __name__ == "__main__":
    import sys

    from collections import Counter

    tasks = build(sys.argv[1])
    print(len(tasks), Counter(t["kind"] for t in tasks))

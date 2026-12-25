"""Turn the files of one session into a page that shows what happened and why.

python -m buddy.report [FOLDER]

Without a folder it takes the newest session. The page only links to the files next to it.
"""

import json
import os
import sys
from html import escape
from pathlib import Path

STYLE = """
:root{color-scheme:light dark;--line:light-dark(#ddd,#444);--soft:light-dark(#f4f4f6,#26262a);--dim:light-dark(#666,#aaa)}
body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:16px 20px 80px}
h1{font-size:22px}.dim{color:var(--dim)}
header{position:sticky;top:0;background:light-dark(#fff,#1c1c1f);border-bottom:1px solid var(--line);padding:8px 0;z-index:1}
header{display:grid;grid-template-columns:auto 1fr;gap:0 16px;align-items:center}header>div:has(video){grid-row:span 2}audio{width:100%;height:36px}video{display:block;max-width:100%;max-height:26vh}
.row{display:grid;grid-template-columns:76px 96px 1fr;gap:12px;padding:8px 0;border-top:1px solid var(--line)}
.time{all:unset;cursor:pointer;color:light-dark(#0b57d0,#8ab4f8);font-variant-numeric:tabular-nums}
.time:focus-visible{outline:2px solid}
.plan>div:last-child{display:grid;grid-template-columns:260px 1fr;gap:14px}
img{width:100%;border:1px solid var(--line)}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--soft);padding:10px;margin:6px 0;font-size:13px}
.bad{color:light-dark(#b3261e,#f2b8b5)}.words{font-weight:600}
@media(max-width:700px){.row{grid-template-columns:64px 1fr}.row>div:last-child{grid-column:1/-1}.plan>div:last-child{grid-template-columns:1fr}}
"""
# A recording made live has no length in its file. Reading to the end once makes it seekable.
SCRIPT = """
const media=[...document.querySelectorAll('header audio,header video')];
for(const m of media)m.addEventListener('loadedmetadata',()=>{if(m.duration===Infinity){m.currentTime=1e7;m.addEventListener('timeupdate',()=>{m.currentTime=0},{once:true})}},{once:true});
document.addEventListener('click',e=>{const t=e.target.closest('.time');if(t)for(const m of media)m.currentTime=Math.max(0,(t.dataset.ms-m.dataset.start)/1000)});
"""


def lines(folder):
    for line in (folder / "events.jsonl").read_text().splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue  # The last line of a killed session can be cut.


def step(data):
    kind = data.get("kind")
    if kind in ("click", "double_click", "right_click", "move"):
        return f"{kind} {data.get('x')} {data.get('y')}"
    return json.dumps(data, ensure_ascii=False)


def details(title, text):
    return f"<details><summary>{escape(title)}</summary><pre>{escape(text)}</pre></details>"


def pretty(data):
    return json.dumps(data, ensure_ascii=False, indent=1)


def model_row(note, verdict):
    answer, name = note.get("answer") or {}, note["name"]
    file = f"models/{note['file']}" if note.get("file") else ""
    text = f"<div class=dim>{escape(name)} · answered after {note['took']} ms"
    text += f" · {escape(verdict)}</div>" if verdict else "</div>"
    if note.get("error"):
        text += f"<div class=bad>{escape(note['error'])}</div>"
    if name.startswith("check"):
        text += f"<div class=words>{escape(answer.get('heard') or '')}</div>"
        text += f'<audio controls preload=none src="{file}"></audio>' if file else ""
        return "check", "Check", text + details("What it was told", note.get("sent") or "")
    for label, key in (("Saw", "seen"), ("Aim", "aim"), ("Said", "say")):
        if answer.get(key):
            text += f"<div><span class=dim>{label}:</span> {escape(answer[key])}</div>"
    if answer.get("steps"):
        text += f"<div class=words>{escape(' → '.join(answer['steps']))}</div>"
    text += details("Text it got", note.get("sent") or "") + details("Full answer", pretty(answer))
    files = [(file, "")] if file else []
    for shown in note.get("pictures") or []:
        size = f"Monitor {shown['monitor']}, {shown['width']}x{shown['height']}"
        files.append((f"models/{shown['file']}", size))
    pictures = "".join(
        f'<a href="{path}" target=_blank><img loading=lazy src="{path}" alt="Picture sent with {name}"></a>'
        + (f"<div class=dim>{size}</div>" if size else "")
        for path, size in files
    )
    if len(files) > 1 or files and files[0][1]:
        pictures = f"<div>{pictures}</div>"
    none = "No new picture" if "pictures" in note else "No picture"
    pictures = pictures or f"<div class=dim>{none}</div>"
    return "plan", "Planner", f"{pictures}<div>{text}</div>"


def rows(folder, events):
    plans = {e["data"]["response"]: e["data"] for e in events if e["kind"] == "plan"}
    known = set()
    for path in (folder / "models").glob("*.json"):
        try:
            note = json.loads(path.read_text())
        except ValueError:
            continue
        known.add(note["name"])
        used = plans.get(note["name"], {})
        verdict = "came too late, not used" if used.get("stale") else ""
        yield note["ms"], *model_row(note, verdict)
    spoken = {}
    for e in events:
        kind, data, at = e["kind"], e["data"], e["ms"]
        if kind == "heard":
            spoken.setdefault("at", at)
            spoken["text"] = spoken.get("text", "") + data["text"]
            continue
        if spoken and (kind in ("dispatch", "stop") or at - spoken["at"] > 4000):
            yield spoken["at"], "", "Heard live", f"<div class=words>{escape(spoken['text'])}</div>"
            spoken = {}
        if kind == "plan" and data["response"] not in known:
            yield at, "", "Planner", f"{data['ms']} ms{details('Answer', pretty(data))}"
        elif kind == "ear" and not known:
            yield at, "", "Check", f"<div class=words>{escape(data.get('heard') or '')}</div>"
        elif kind == "dispatch":
            done = " → ".join(step(s) for s in data["steps"])
            yield at, "", "Does", f"<div>{escape(data.get('aim') or '')}</div><pre>{escape(done)}</pre>"
        elif kind == "result":
            payload = data.get("payload") or {}
            bad = "" if payload.get("state") == "sent" else " class=bad"
            yield at, "", "Result", f"<div{bad}>{escape(str(payload.get('state')))}</div>" + details("Details", pretty(payload))
        elif kind in ("correction", "stop", "reconnect") or "error" in kind or "failed" in kind:
            yield at, "", kind.capitalize(), f"<pre>{escape(pretty(data))}</pre>"
    if spoken:
        yield spoken["at"], "", "Heard live", f"<div class=words>{escape(spoken['text'])}</div>"


def build(folder):
    folder = Path(folder)
    events = list(lines(folder))
    starts = {e["data"]["name"]: e["ms"] for e in events if e["kind"] == "recording"}
    players = ""
    for name, tag in (("screen", "video"), ("microphone", "audio"), ("reply", "audio")):
        if (folder / f"{name}.webm").exists():
            players += f'<div><span class=dim>{name}</span><{tag} controls src="{name}.webm" data-start="{starts.get(name, 0)}"></{tag}></div>'
    body = ""
    for ms, style, title, text in sorted(rows(folder, events), key=lambda r: r[0]):
        clock = f"{int(ms // 60000)}:{ms / 1000 % 60:04.1f}"
        body += f'<div class="row {style}"><div><button class=time data-ms="{ms}">{clock}</button></div><div class=dim>{escape(title)}</div><div>{text}</div></div>\n'
    rules = folder / "instructions.txt"
    extra = details("Standing instructions of the planner", rules.read_text()) if rules.exists() else ""
    hint = "Click a time to jump there in the recordings. The pictures below are exactly what the planner got. The video shows the time in between." if players else "Debug mode was off, so there are no pictures and no sound."
    page = (
        f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Session {escape(folder.name)}</title><style>{STYLE}</style>"
        f"<h1>Session {escape(folder.name)}</h1><p class=dim>{hint}</p><header>{players}</header>{extra}{body}<script>{SCRIPT}</script></html>"
    )
    path = folder / "report.html"
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(page)
    return path


if __name__ == "__main__":
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    chosen = sys.argv[1] if len(sys.argv) > 1 else max((state / "buddy/sessions").iterdir())
    print(build(chosen))

"""Turn the files of one session into a page that goes through it turn by turn.

python -m buddy.report [FOLDER]

Without a folder it takes the newest session. The page only links to the files next to it.
A turn begins when the user starts to speak and lasts until they start again. It shows the
words, what was understood, every answer of the planner with the pictures it got, and what
was done. With recordings a turn can be played, sound and screen together.
"""

import json
import os
import re
import statistics
import sys
from html import escape
from pathlib import Path

from .tuning import KNOBS
from .ui.i18n import _, language

# Words after a silence of this many milliseconds begin a new turn.
SILENCE = 2500

STYLE = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#1b1b1e);--line:light-dark(#dedee3,#3b3b41);--soft:light-dark(#f5f5f8,#26262b);--dim:light-dark(#5f5f68,#a9a9b3);--link:light-dark(#0b57d0,#8ab4f8);--voice:#8b5cf6;--plan:light-dark(#3b82f6,#60a5fa);--late:light-dark(#b4b4bd,#66666f);--bad:light-dark(#c5221f,#f2938c);--do:light-dark(#188038,#81c995)}
*{box-sizing:border-box}body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);margin:0;padding:0 20px 80px}
main,.top{max-width:1180px;margin:0 auto}h1{font-size:22px;margin:18px 0 2px}h2{font-size:17px;margin:0}.dim{color:var(--dim)}.small{font-size:13px}
.tiles{display:flex;flex-wrap:wrap;gap:10px;margin:14px 0}.tile{background:var(--soft);border-radius:10px;padding:8px 14px}.tile b{display:block;font-size:20px;font-variant-numeric:tabular-nums}
.player{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 0}.player>div{max-width:1180px;margin:0 auto;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.player video{max-height:24vh;max-width:min(60%,720px);background:#000;border-radius:6px}.controls{display:grid;gap:6px;flex:1;min-width:220px}.controls input[type=range]{width:100%}
button,summary{cursor:pointer}button{font:inherit;border:1px solid var(--line);border-radius:99px;background:var(--soft);color:inherit;padding:4px 14px}button:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid var(--link)}
.turn{border-top:1px solid var(--line);padding:18px 0}.turn.on{background:color-mix(in srgb,var(--plan) 6%,transparent)}.head{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.words{font-size:18px;font-weight:600;margin:8px 0 2px;overflow-wrap:anywhere}.bad{color:var(--bad)}.tag{border-radius:99px;padding:1px 10px;font-size:13px;background:var(--soft)}
.bar{position:relative;margin:12px 0 4px;background:var(--soft);border-radius:6px}.bar i{position:absolute;height:12px;border-radius:3px;min-width:3px}.scale{display:flex;justify-content:space-between}
.key i{display:inline-block;width:10px;height:10px;border-radius:3px;margin:0 5px 0 12px}
.voice{background:var(--voice)}.plan{background:var(--plan)}.late{background:var(--late)}.fail{background:var(--bad)}.do{background:var(--do)}
.card{display:grid;grid-template-columns:300px 1fr;gap:16px;margin:12px 0;padding:12px;border:1px solid var(--line);border-radius:10px}.card.none{grid-template-columns:1fr}
.card img{width:100%;border:1px solid var(--line);border-radius:4px}.steps{font:600 14px ui-monospace,monospace;overflow-wrap:anywhere}
.event{margin:8px 0;padding-left:12px;border-left:3px solid var(--do);overflow-wrap:anywhere}.event.wrong{border-color:var(--bad)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--soft);padding:10px;margin:6px 0;font-size:13px;border-radius:6px}table{border-collapse:collapse;width:100%}td{border-top:1px solid var(--line);padding:4px 10px 4px 0;vertical-align:top}td:nth-child(2){white-space:nowrap;font-variant-numeric:tabular-nums}
.troubled .turn:not(.trouble){display:none}@media(max-width:760px){.card{grid-template-columns:1fr}.player video{max-width:100%}}
"""
# A recording made live has no length in its file. Reading to the end once makes it seekable.
SCRIPT = """
const media=[...document.querySelectorAll('.player video,.player audio')],seek=document.querySelector('#seek'),clock=document.querySelector('#clock'),play=document.querySelector('#play');
let at=0,end=Infinity,last=0,on=false;
const place=m=>Math.max(0,(at-m.dataset.start)/1000);
for(const m of media)m.addEventListener('loadedmetadata',()=>{if(m.duration===Infinity){m.currentTime=1e7;m.addEventListener('timeupdate',()=>{m.currentTime=place(m)},{once:true})}},{once:true});
const text=ms=>Math.floor(ms/60000)+':'+(ms/1000%60).toFixed(1).padStart(4,'0');
function show(){if(!seek)return;seek.value=at;clock.textContent=text(at);for(const t of document.querySelectorAll('.turn'))t.classList.toggle('on',on&&at>=t.dataset.from&&at<t.dataset.to)}
function go(ms,stop=Infinity){at=Math.max(0,+ms);end=+stop;on=true;last=performance.now();for(const m of media){m.currentTime=place(m);if(at>=m.dataset.start)m.play()}play.textContent='⏸';show()}
function halt(){on=false;for(const m of media)m.pause();if(play)play.textContent='▶';show()}
setInterval(()=>{if(!on)return;const n=performance.now();at+=n-last;last=n;for(const m of media)if(at>=m.dataset.start&&!m.ended){if(m.paused)m.play();if(Math.abs(m.currentTime-place(m))>.25)m.currentTime=place(m)}if(at>=end||at>=seek.max)halt();show()},100);
document.addEventListener('click',e=>{const b=e.target.closest('[data-at]');if(b)go(b.dataset.at,b.dataset.end);if(e.target===play)on?halt():go(at)});
seek?.addEventListener('input',()=>{const was=on;at=+seek.value;for(const m of media)m.currentTime=place(m);if(was)go(at);else show()});
document.querySelector('#trouble')?.addEventListener('change',e=>document.body.classList.toggle('troubled',e.target.checked));
"""


def lines(folder):
    for line in (folder / "events.jsonl").read_text().splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue  # The last line of a killed session can be cut.


def clock(ms):
    return f"{int(ms // 60000)}:{ms / 1000 % 60:04.1f}"


def seconds(ms):
    return f"{ms / 1000:.1f} s"


def pretty(data):
    return json.dumps(data, ensure_ascii=False, indent=1)


def details(title, text):
    return f"<details><summary>{escape(title)}</summary><pre>{escape(text)}</pre></details>"


def step(data):
    kind = data.get("kind", "")
    if kind in ("type", "key"):
        return f"{kind} {data.get('text', '')}"
    if "x" in data:
        return " ".join(str(data[k]) for k in ("kind", "x", "y", "x2", "y2", "n") if k in data)
    return kind if len(data) == 1 else json.dumps(data, ensure_ascii=False)


def starts(events):
    """When each recording really begins.

    The recorder is started before the first sound or picture arrives, up to two seconds
    earlier. Its first piece of data, at time zero of the file, marks the true beginning.
    """
    found = {e["data"]["name"]: e["ms"] for e in events if e["kind"] == "recording"}
    known = set()
    for e in events:
        if e["kind"] == "chunk" and e["data"]["name"] not in known:
            known.add(e["data"]["name"])
            found[e["data"]["name"]] = e["ms"] - round(e["data"].get("timecode") or 0)
    return found


def questions(folder, events):
    """Every question to the planner: from the log, and with pictures and text when kept."""
    found = {}
    for e in events:
        if e["kind"] == "ask":
            found[e["data"]["response"]] = {"name": e["data"]["response"], "ms": e["ms"]}
        elif e["kind"] == "plan":
            data = e["data"]
            one = found.setdefault(data["response"], {"name": data["response"], "ms": e["ms"] - data["ms"]})
            one.update(took=data["ms"], answer=data, late=bool(data.get("stale")))
    others = []
    for path in sorted((folder / "models").glob("*.json")):
        try:
            note = json.loads(path.read_text())
        except ValueError:
            continue
        if note["name"].startswith("plan"):
            one = found.setdefault(note["name"], {"name": note["name"], "ms": note["ms"]})
            one.update({k: v for k, v in note.items() if k not in ("ms", "answer")})
            one["answer"] = {**(note.get("answer") or {}), **(one.get("answer") or {})}
            one.setdefault("took", note["took"])
        else:
            others.append(note)
    # Without the debug mode a failed question only leaves its fault.
    for one in found.values():
        if "took" not in one:
            fault = next((e for e in events if e["kind"] == "provider.error" and e["ms"] >= one["ms"]), None)
            one["took"] = fault["ms"] - one["ms"] if fault else 0
            one["error"] = str(fault["data"].get("message")) if fault else _("No answer")
    return sorted(found.values(), key=lambda q: q["ms"]), others


def split(events, plans, others):
    """The session as turns. What happens before the first word belongs to a turn without words."""
    turns = [{"at": 0, "words": [], "plans": [], "events": [], "checks": []}]
    last = None
    for e in events:
        if e["kind"] != "heard":
            continue
        if last is None or e["ms"] - last > SILENCE:
            turns.append({"at": e["ms"], "words": [], "plans": [], "events": [], "checks": []})
        turns[-1]["words"].append((e["ms"], e["data"]["text"]))
        last = e["ms"]

    def turn(ms):
        return next(t for t in reversed(turns) if t["at"] <= ms)

    for plan in plans:
        turn(plan["ms"])["plans"].append(plan)
    for note in others:
        turn(note["ms"])["checks"].append(note)
    kept = any(n["name"].startswith("check") for n in others)
    for e in events:
        if e["kind"] in ("dispatch", "result", "correction", "stop", "reconnect", "model") or "error" in e["kind"]:
            turn(e["ms"])["events"].append(e)
        elif e["kind"] == "ear" and not kept:
            turn(e["ms"])["checks"].append({"name": "check", "ms": e["ms"], "took": e["data"].get("ms", 0), "answer": e["data"]})
    for before, after in zip(turns, turns[1:]):
        before["end"] = after["at"]
    turns[-1]["end"] = events[-1]["ms"] if events else 0
    return [t for t in turns if t["words"] or t["plans"] or t["events"]]


def refused(event):
    payload = event["data"].get("payload") or {} if event["kind"] == "result" else {}
    return payload.get("state") not in (None, "sent")


def failed(event):
    """Faults of the planner stand at the question itself."""
    return "error" in event["kind"] and not str((event["data"] or {}).get("message") if isinstance(event["data"], dict) else "").startswith("planner")


def bar(turn):
    """Speech, questions and input of a turn on one line of time."""
    begin = turn["at"] if turn["words"] else min([p["ms"] for p in turn["plans"]] or [turn["at"]])
    spans = []
    if turn["words"]:
        spans.append((0, "voice", turn["words"][0][0], turn["words"][-1][0] + 200, _("Speech")))
    lanes = []
    for plan in turn["plans"]:
        lane = next((i for i, busy in enumerate(lanes) if busy <= plan["ms"]), len(lanes))
        lanes[lane : lane + 1] = [plan["ms"] + plan["took"]]
        kind = "fail" if plan.get("error") else "late" if plan.get("late") else "plan"
        spans.append((1 + lane, kind, plan["ms"], plan["ms"] + plan["took"], f"{plan['name']}: {seconds(plan['took'])}"))
    below = 1 + len(lanes)
    for e in turn["events"]:
        if e["kind"] == "dispatch":
            spans.append((below, "do", e["ms"], e["ms"] + 60, e["data"].get("aim") or _("Input")))
    if not spans:
        return ""
    begin = min(begin, *(s[2] for s in spans))
    long = max(1000, max(s[3] for s in spans) - begin)
    rows = max(s[0] for s in spans) + 1
    parts = "".join(
        f'<i class={kind} title="{escape(title, quote=True)}" style="top:{4 + 16 * row}px;left:{100 * (a - begin) / long:.2f}%;width:{100 * (b - a) / long:.2f}%"></i>'
        for row, kind, a, b, title in spans
    )
    return f'<div class=bar style="height:{16 * rows + 4}px">{parts}</div><div class="scale dim small"><span>0 s</span><span>{seconds(long)}</span></div>'


def plan_card(plan):
    answer = plan.get("answer") or {}
    state = _("failed") if plan.get("error") else _("came too late, not used") if plan.get("late") else ""
    kind = "fail" if plan.get("error") else "late" if plan.get("late") else "plan"
    text = f'<div class="small dim"><button data-at={plan["ms"]}>{clock(plan["ms"])}</button> {escape(plan["name"])} · {seconds(plan["took"])}'
    model = answer.get("model") or plan.get("model")
    text += f" · {escape(model)}" if model else ""
    text += f' · <span class="{"bad" if kind == "fail" else ""}">{escape(state)}</span></div>' if state else "</div>"
    if plan.get("error"):
        text += f"<div class=bad>{escape(plan['error'])}</div>"
    for name, key in ((_("Saw"), "seen"), (_("Aim"), "aim"), (_("On the control"), "on"), (_("Said"), "say")):
        if answer.get(key):
            text += f"<div><span class=dim>{escape(name)}:</span> {escape(str(answer[key]))}</div>"
    if answer.get("steps"):
        text += f"<div class=steps>{escape(' → '.join(answer['steps']))}</div>"
    elif not plan.get("error"):
        text += f"<div class=dim>{escape(_('No step'))}</div>"
    if plan.get("sent"):
        text += details(_("Text it got"), plan["sent"])
    if answer:
        text += details(_("Full answer"), pretty(answer))
    files = [(plan["file"], "")] if plan.get("file") else []
    for shown in plan.get("pictures") or []:
        files.append((shown["file"], _("Screen {number}").format(number=shown["monitor"]) + f", {shown['width']}x{shown['height']}"))
    pictures = "".join(
        f'<a href="models/{f}" target=_blank><img loading=lazy src="models/{f}" alt="{escape(_("Picture the planner got"))}"></a>'
        + (f'<div class="dim small">{escape(size)}</div>' if size else "")
        for f, size in files
    )
    if pictures:
        return f"<div class=card><div>{pictures}</div><div>{text}</div></div>"
    if "pictures" in plan:
        text += f'<div class="dim small">{escape(_("No new picture, the screen was unchanged"))}</div>'
    return f'<div class="card none"><div>{text}</div></div>'


def event_line(event):
    kind, data = event["kind"], event["data"]
    if kind == "dispatch":
        done = " → ".join(step(s) for s in data["steps"])
        return f'<div class=event><span class="dim small">{clock(event["ms"])} {escape(_("Does"))}</span> {escape(data.get("aim") or "")}<div class=steps>{escape(done)}</div></div>'
    if kind == "result":
        if not refused(event):
            return ""
        payload = data["payload"]
        why = str(payload.get("reason") or payload.get("state"))
        return f'<div class="event wrong"><span class="dim small">{clock(event["ms"])} {escape(_("Held back"))}</span> <span class=bad>{escape(why)}</span></div>'
    if kind == "model" or "error" in kind and not failed(event):
        return ""
    name = {"correction": _("Correction by the user"), "stop": _("End"), "reconnect": _("New connection")}.get(kind, _("Fault"))
    said = data if isinstance(data, str) else data.get("message") or data.get("heard") or data.get("reason") or "" if isinstance(data, dict) else ""
    said = {"voice": _("by voice"), "timeout": _("time is up")}.get(data.get("reason"), data.get("reason")) if kind == "stop" and isinstance(data, dict) else said
    return f'<div class="event wrong"><span class="dim small">{clock(event["ms"])} {escape(name)}</span> {escape(str(said or ""))}</div>'


def first_input(turn):
    """Milliseconds from the last word to the first input after the turn began, or None."""
    done = next((e["ms"] for e in turn["events"] if e["kind"] == "dispatch"), None)
    return done - turn["words"][-1][0] if done is not None and turn["words"] else None


def turn_part(number, turn, players):
    words = re.sub(r"\s+", " ", "".join(t for _ms, t in turn["words"])).strip()
    begin, end = max(0, turn["at"] - 900), turn["end"]
    faults = sum(bool(p.get("error")) for p in turn["plans"])
    held = sum(refused(e) for e in turn["events"])
    trouble = faults or held or any(e["kind"] == "correction" or failed(e) for e in turn["events"])
    tags = []
    if (wait := first_input(turn)) is not None:
        tags.append(_("first input {time} after the last word").format(time=seconds(wait)) if wait >= 0 else _("first input while speaking"))
    if faults:
        tags.append(_("{n} failed questions").format(n=faults))
    if held:
        tags.append(_("{n} held back").format(n=held))
    html = f'<section class="turn{" trouble" if trouble else ""}" data-from={begin} data-to={end}><div class=head><h2>{number}</h2><span class=dim>{clock(turn["at"])}</span>'
    if players and turn["words"]:
        html += f'<button data-at={begin} data-end={turn["words"][-1][0] + 900}>▶ {escape(_("Your words"))}</button>'
    if players:
        html += f'<button data-at={begin} data-end={end}>▶ {escape(_("Whole turn"))}</button>'
    html += "".join(f"<span class=tag>{escape(t)}</span>" for t in tags) + "</div>"
    html += f"<div class=words>{escape(words) if words else '<span class=dim>' + escape(_('No words')) + '</span>'}</div>"
    for check in turn["checks"]:
        heard = (check.get("answer") or {}).get("heard")
        if check["name"].startswith("check") and (heard or check.get("error")):
            html += f"<div><span class=dim>{escape(_('Second listen'))}:</span> {escape(heard or check['error'])}</div>"
        elif check["name"].startswith("look"):
            html += details(_("Second look before a click"), pretty({k: check.get(k) for k in ("sent", "answer", "error") if check.get(k)}))
    html += bar(turn)
    things = [(p["ms"], plan_card(p)) for p in turn["plans"]] + [(e["ms"], event_line(e)) for e in turn["events"]]
    return html + "".join(text for _ms, text in sorted(things, key=lambda t: t[0])) + "</section>"


def summary(events, turns, plans):
    took = [p["took"] for p in plans if not p.get("error")]
    waits = [w for t in turns if (w := first_input(t)) is not None and w >= 0]
    held = sum(refused(e) for e in events)
    tiles = [
        (clock(events[-1]["ms"])[:-2] if events else "0:00", _("Length")),
        (str(sum(bool(t["words"]) for t in turns)), _("Turns")),
        (str(len(plans)), _("Questions to the planner")),
        (str(sum(bool(p.get("error")) for p in plans)), _("of them failed")),
        (str(sum(bool(p.get("late")) for p in plans)), _("of them too late")),
        (seconds(statistics.median(took)) if took else "–", _("Typical answer")),
        (seconds(statistics.median(waits)) if waits else "–", _("Last word to first input")),
        (str(sum(e["kind"] == "dispatch" for e in events)), _("Inputs")),
        (str(held), _("Inputs held back")),
    ]
    html = "<div class=tiles>" + "".join(f"<div class=tile><b>{escape(v)}</b><span class='dim small'>{escape(n)}</span></div>" for v, n in tiles) + "</div>"
    faults = {}
    for text in [p["error"] for p in plans if p.get("error")] + [
        str(e["data"]["payload"].get("reason")) for e in events if refused(e)
    ]:
        faults[text] = faults.get(text, 0) + 1
    if faults:
        rows = "".join(f"<tr><td>{escape(t)}</td><td>{n}×</td></tr>" for t, n in sorted(faults.items(), key=lambda f: -f[1]))
        html += f"<details open><summary>{escape(_('What went wrong'))}</summary><table>{rows}</table></details>"
    return html


def values(events):
    used = next((e["data"] for e in events if e["kind"] == "tuning"), None)
    if not used:
        return ""
    rows = ""
    if who := next((e["data"] for e in events if e["kind"] == "planner"), None):
        rows += f"<tr><td>{escape(_('Planner'))}</td><td>{escape(who['model'])}, {escape(who['effort'])}</td><td class=dim>{escape(who['through'])}</td></tr>"
    for name, value in used.items():
        if knob := KNOBS.get(name):
            changed = "" if value == knob.value else f" ({_('normally {value}').format(value=f'{knob.value:g}')})"
            rows += f"<tr><td>{escape(_(knob.what))}</td><td>{value:g} {knob.unit}{escape(changed)}</td><td class=dim>{name}</td></tr>"
    return f"<details><summary>{escape(_('Values used in this session'))}</summary><table>{rows}</table></details>"


def build(folder):
    folder = Path(folder)
    events = list(lines(folder))
    begins = starts(events)
    players = ""
    for name, tag in (("screen", "video"), ("microphone", "audio"), ("reply", "audio")):
        if (folder / f"{name}.webm").exists():
            players += f'<{tag} preload=auto src="{name}.webm" data-start="{begins.get(name, 0)}"{" muted" if tag == "video" else ""}></{tag}>'
    plans, others = questions(folder, events)
    turns = split(events, plans, others)
    body = "".join(turn_part(i, t, players) for i, t in enumerate(turns, 1))
    rules = folder / "instructions.txt"
    extra = values(events) + (details(_("Standing instructions of the planner"), rules.read_text()) if rules.exists() else "")
    hint = (
        _("Every turn from your first word to the next one. The pictures are exactly what the planner got, the video shows the time in between.")
        if players else _("Debug mode was off, so there are no pictures and no sound.")
    )
    if players:
        long = events[-1]["ms"] if events else 0
        players = (
            f"<div class=player><div>{players}<div class=controls><div><button id=play>▶</button> <span id=clock>0:00.0</span></div>"
            f'<input id=seek type=range min=0 max={long} value=0 aria-label="{escape(_("Time"))}"></div></div></div>'
        )
    key = "".join(
        f"<i class={kind}></i>{escape(name)}"
        for kind, name in (("voice", _("Speech")), ("plan", _("Planner")), ("late", _("too late")), ("fail", _("failed")), ("do", _("Input")))
    )
    title = _("Session {name}").format(name=folder.name)
    page = (
        f"<!doctype html><html lang={language()}><meta charset=utf-8><meta name=viewport content='width=device-width'><title>{escape(title)}</title><style>{STYLE}</style>"
        f"<div class=top><h1>{escape(title)}</h1><p class=dim>{escape(hint)}</p>{summary(events, turns, plans)}{extra}"
        f"<p class=small><label><input type=checkbox id=trouble> {escape(_('Only turns with a problem'))}</label><span class=key>{key}</span></p></div>"
        f"{players}<main>{body}</main><script>{SCRIPT}</script></html>"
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

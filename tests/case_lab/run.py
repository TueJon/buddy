"""Run the spoken tasks on the drawn desktop with the real pacing code and the real planner, in several variants.

python run.py SPEECH_FOLDER RESULT.jsonl VARIANTS [PART/PARTS] [PARALLEL]     no input reaches the real desktop, no sound is played

The desktop is drawn with the Ubuntu fonts. Where they are not installed, FONTCONFIG_FILE can name a configuration with their folder.
ONLY=3,17 limits a trial to these tasks. Results from different machines do not belong in one file, their times differ.
"""

import asyncio
import base64
import io
import json
import os
import random
import re
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1])]
from cases import CASES  # noqa: E402
from PIL import Image  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

import buddy.codex as codex_module  # noqa: E402
from buddy.codex import Codex  # noqa: E402
from buddy.monitors import arrange, locate  # noqa: E402
from buddy.providers import ALONE, Eager  # noqa: E402

# ears: delay setting of the recognizer, whose real words and moments are replayed. pause, gap, lanes: pacing of providers/eager.js. early: plan again right after an
# input and once more if the screen still moved. keep: send only monitors whose picture changed in this conversation.
VARIANTS = {
    "today": dict(sharp=False, keep=False, early=False, ears="low", pause=700, gap=450, lanes=2),
    "sharp": dict(sharp=True, keep=False, early=False, ears="low", pause=700, gap=450, lanes=2),
    "changed": dict(sharp=True, keep=True, early=False, ears="low", pause=700, gap=450, lanes=2),
    "early": dict(sharp=True, keep=True, early=True, ears="low", pause=700, gap=150, lanes=3),
    "fastest": dict(sharp=True, keep=True, early=True, ears="minimal", pause=450, gap=150, lanes=3),
}
CHANGED = "The target changed or moved after your view. Look at the current screen and aim again."
PLACE = (
    "pictures of the {n} monitor(s) of the user, numbered from 1, from left to right. Each message says which pictures are new and how "
    "many pixels each one has. A monitor without a new picture still looks exactly like its last picture in this conversation. Every "
    "pointer step names the monitor first, then the pixels in its newest picture: click N X Y, double N X Y, rightclick N X Y, "
    "scroll N X Y K, for example click 1 640 200. If the target is on a small picture and you cannot read its label for certain, "
    "return the single step look N, you then get monitor N sharp"
)
WORDS = {"erst": 1, "link": 1, "zweit": 2, "mittler": 2, "dritt": 3, "viert": 4, "recht": -1}


def jpeg(image, quality):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return {"type": "image", "url": "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()}


def picture(data):
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


def empty(v):
    return v in (None, False, "", [])


def alike(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(alike, a, b))
    if isinstance(a, str) and isinstance(b, str):
        plain = lambda s: re.sub(r"[^\w]+", " ", s.lower()).strip()
        return plain(a) == plain(b)
    return a == b or empty(a) and empty(b)


class Run:
    def __init__(self, browser, brain, case, name, speech):
        # A conversation keeps four connections open until its process ends, so every task gets its own process.
        self.browser, self.codex, self.brain, self.case, self.name = browser, Codex(), brain, case, name
        self.threads, self.tasks = [], set()
        self.v = VARIANTS[name]
        self.speech = speech[self.v["ears"]]
        self.monitors = case["desk"]["monitors"]
        self.pointer = case["desk"]["pointer"]
        self.idle, self.geometry, self.told, self.log = [], {}, [], []
        self.plans = self.fresh = self.tokens = self.asks = self.refused = 0
        self.flying, self.last, self.shots, self.replies, self.took = 0, time.time(), {}, 0, []
        self.tiles = arrange([(i, {"size": tuple(m["size"][:2]), "position": (i * 4000, 0)}) for i, m in enumerate(self.monitors)])
        self.errors = []

    # Pictures ------------------------------------------------------------
    def focus(self, story):
        said = " ".join(t for k, t in story if k == "user").lower()
        found = re.findall(r"\b(erst|zweit|dritt|viert|link|recht|mittler)\w*\s+(?:bildschirm|monitor)", said)
        if found:
            n = WORDS[found[-1]]
            n = len(self.monitors) if n < 0 else n
            if n <= len(self.monitors):
                return n - 1
        return self.pointer

    def size(self, i, focus):
        w, h, _ = self.monitors[i]["size"]
        share = 1 if i == focus else 2 / 3
        return round(w * share), round(h * share)

    async def camera(self, i, context):
        """The video of one monitor: Chrome sends a picture about 65 ms after each change, like the app's capture."""
        tap = await context.new_cdp_session(self.pages[i])

        def frame(event):
            self.film[i] = (event["metadata"]["timestamp"] * 1000, event["data"])
            asyncio.ensure_future(self.acknowledge(tap, event["sessionId"]))

        tap.on("Page.screencastFrame", frame)
        w, h, _ = self.monitors[i]["size"]
        # A page and its video are measured in logical pixels, like the monitors that the portal reports to the app.
        await tap.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "maxWidth": w, "maxHeight": h})

    @staticmethod
    async def acknowledge(tap, number):
        try:
            await tap.send("Page.screencastFrameAck", {"sessionId": number})
        except Exception:
            pass  # The page was closed in between.

    async def look(self, only=None):
        start, shots = time.time(), {}
        for i in range(len(self.pages)) if only is None else only:
            state = await self.pages[i].evaluate("deskState()")
            limit = time.time() + 0.4
            while time.time() < limit and (i not in self.film or self.film[i][0] < state["changed"]):
                await asyncio.sleep(0.01)
            places = await self.pages[i].evaluate("places()")
            shots[i] = (state["version"], self.film[i][1], places)
        return start, shots

    # Planner -------------------------------------------------------------
    def role(self):
        eager = Eager(planner="codex", voice=False)
        height = max(t.y + t.h for t in self.tiles)
        eager.configuration(height, None if self.v["sharp"] else [t.rect() for t in self.tiles])
        text = eager.instructions
        if self.v["sharp"]:
            old = f"the current screen (1440x{height} pixels)"
            assert old in text
            text = text.replace(old, PLACE.format(n=len(self.monitors)))
        self.schema = eager.request({"story": [], "speaking": False})["text"]["format"]["schema"]
        self.eager = eager
        return eager.backend, eager.tier, text

    def fetch(self):
        t = self.codex.thread(self.role_)
        self.threads.append(t["id"])
        self.codex.turn(t, [{"type": "text", "text": "Nothing was said yet."}], self.schema)
        t["known"] = {}
        return t

    async def ask(self, request, focus):
        """One question with the screen of this moment. Returns the answer, the moment of the picture and its geometry."""
        begun = time.time()
        body = self.eager.request(request)["input"][0]["content"][0]["text"]
        state = [await p.evaluate("deskState()") for p in self.pages]
        self.asks += 1
        if self.idle:
            keep = lambda t: sum(t["known"].get(i, (None,))[0] == s["version"] for i, s in enumerate(state))
            thread = max(self.idle, key=keep) if self.v["keep"] else self.idle[0]
            self.idle.remove(thread)
        else:
            thread = await asyncio.to_thread(self.fetch)
        for _ in range(3):
            if self.v["sharp"]:
                sizes = [self.size(i, focus) for i in range(len(self.pages))]
                want = []
                for i, s in enumerate(state):
                    version, had = thread["known"].get(i, (None, (0, 0)))
                    moving = s["moving"] > time.time() * 1000 - 500
                    if not self.v["keep"] or version != s["version"] or had[0] < sizes[i][0] or moving:
                        want.append(i)
                    else:
                        sizes[i] = had
                at, shots = await self.look(want)
                images = await asyncio.to_thread(lambda: [jpeg(picture(shots[i][1]).resize(sizes[i], Image.Resampling.BICUBIC), 75) for i in want])
                for i in want:
                    thread["known"][i] = (shots[i][0], sizes[i])
                    self.shots[i] = shots[i][2]
                places = dict(self.shots)
                news = "; ".join(f"monitor {i + 1} {'new picture' if i in want else 'unchanged'}, {w}x{h}" for i, (w, h) in enumerate(sizes))
                head = "Only this message and the newest picture of each monitor count.\n" if self.v["keep"] else ALONE
                text = f"{head}{body}\nPictures: {news}. The mouse pointer is on monitor {self.pointer + 1}."
            else:
                at, shots = await self.look()


                def mosaic():
                    canvas = Image.new("RGB", (1440, max(t.y + t.h for t in self.tiles)))
                    for i, t in enumerate(self.tiles):
                        canvas.paste(picture(shots[i][1]).resize((t.w, t.h), Image.Resampling.BILINEAR), (t.x, t.y))
                    return [jpeg(canvas, 64)]

                images, sizes, places, text = await asyncio.to_thread(mosaic), None, {i: s[2] for i, s in shots.items()}, ALONE + body
            lab = time.time() - begun
            raw, usage = await asyncio.to_thread(self.codex.turn, thread, [{"type": "text", "text": text}, *images], self.schema)
            self.tokens += usage.get("inputTokens", 0)
            self.fresh += usage.get("inputTokens", 0) - usage.get("cachedInputTokens", 0)
            answer = json.loads(raw)
            wish = next((s.split()[1] for s in answer["steps"] if re.fullmatch(r"look \d", s)), None)
            if not wish or not 1 <= int(wish) <= len(self.pages):
                break
            focus, begun = int(wish) - 1, time.time()
            state = [await p.evaluate("deskState()") for p in self.pages]
        if thread["used"] < 10:
            self.idle.append(thread)
        else:
            # The app replaces a used conversation in the background as well.
            self.start(self.renew())
        self.took.append((lab, time.time() - begun - lab))
        return answer, at, (sizes, places), lab

    def start(self, work):
        task = asyncio.create_task(work)
        self.tasks.add(task)
        return task

    async def renew(self):
        try:
            self.idle.append(await asyncio.to_thread(self.fetch))
        except (OSError, RuntimeError, TimeoutError):
            pass

    async def plan(self, request):
        self.flying += 1
        self.plans += 1
        try:
            focus = self.focus(request["story"])
            task, begun, second = self.start(self.ask(request, focus)), time.time(), None
            while self.v["early"]:
                await asyncio.sleep(0.03)
                state = [await p.evaluate("deskState()") for p in self.pages]
                moved = max(s["changed"] for s in state) / 1000
                source = second or (task, begun + 0.06)
                if moved > source[1] and time.time() - moved > 0.12 and (not second or self.asks < 40):
                    # The picture was too early. Ask again with the finished one, the older answer is dropped.
                    second = (self.start(self.ask(request, focus)), time.time())
                    continue
                if source[0].done() and moved <= source[1]:
                    task = source[0]
                    break
            answer, at, geometry, lab = await task
            self.geometry[request["id"]] = geometry
            heard = " ".join(t for k, t in request["story"] if k == "user")[-160:]
            self.log.append([round(time.time() - self.zero, 2), "plan", request["id"], answer["steps"], answer["say"], round(lab, 2), heard])
            self.lab = lab
            return answer
        except Exception as error:
            self.errors.append(str(error)[:100])
            raise
        finally:
            self.flying -= 1
            self.last = time.time()

    # Input ---------------------------------------------------------------
    def spot(self, call, numbers):
        sizes, _ = self.geometry[call]
        if sizes is None:
            node, x, y = locate(self.tiles, *numbers[:2])
            return node, x, y
        n = int(numbers[0]) - 1
        w, h, _ = self.monitors[n]["size"]
        return n, numbers[1] * w / sizes[n][0], numbers[2] * h / sizes[n][1]

    async def perform(self, call, steps):
        for step in steps:
            word, _, rest = step.partition(" ")
            page = self.pages[self.pointer]
            if word in ("click", "double", "rightclick", "scroll", "drag"):
                try:
                    n, x, y = self.spot(call, [float(v) for v in rest.split()])
                except (ValueError, IndexError):
                    return "Unsupported input or coordinates."
                old = next((p[0] for p in reversed(self.geometry[call][1][n]) if p[1] <= x <= p[1] + p[3] and p[2] <= y <= p[2] + p[4]), None)
                page = self.pages[n]
                if old != await page.evaluate("p => under(...p)", [x, y]):
                    self.refused += 1
                    return CHANGED
                await asyncio.sleep(0.15)
                self.pointer = n
                if word in ("click", "rightclick"):
                    await page.mouse.click(x, y, button="left" if word == "click" else "right")
                elif word == "double":
                    await page.mouse.dblclick(x, y)
            elif word in ("type", "erase"):
                if word == "type":
                    await page.keyboard.type(rest, delay=6)
                else:
                    for _ in range(int(rest)):
                        await page.keyboard.press("Backspace", delay=2)
            elif word == "key":
                names = {"ctrl": "Control", "control": "Control", "super": "Meta", "win": "Meta", "alt": "Alt", "shift": "Shift", "enter": "Enter", "return": "Enter", "escape": "Escape", "esc": "Escape", "tab": "Tab", "backspace": "Backspace", "space": "Space", "left": "ArrowLeft", "right": "ArrowRight", "up": "ArrowUp", "down": "ArrowDown", "pagedown": "PageDown", "pageup": "PageUp", "delete": "Delete", "home": "Home", "end": "End", "plus": "+"}
                keys = [names.get(k.lower(), k.upper() if re.fullmatch(r"f\d+", k.lower()) else k) for k in rest.split("+")]
                try:
                    await page.keyboard.press("+".join(keys))
                except Exception:
                    return "Unsupported key."
                await asyncio.sleep(0.04)
            elif word == "wait":
                await asyncio.sleep(0.4)
        return None

    async def status(self):
        state = [await p.evaluate("deskState()") for p in self.pages]
        return max(max(s["changed"], s["moving"]) for s in state) / 1000

    async def act(self, data):
        call, steps = data["id"], data["args"]["steps"]
        self.last = time.time()
        reason = await self.perform(call, steps)
        done = time.time()
        self.log.append([round(done - self.zero, 2), "input", call, steps, reason])
        if not reason:
            if self.v["early"]:
                await asyncio.sleep(0.05)
            else:
                # The same waits as engine.js: a new frame, then at least 250 ms and 120 ms of rest.
                while time.time() < done + 0.53 and (time.time() - done < 0.245 or await self.status() < done):
                    await asyncio.sleep(0.04)
                since = time.time()
                while time.time() - since < 0.85:
                    await asyncio.sleep(0.05)
                    if time.time() - since >= 0.25 and time.time() - await self.status() >= 0.12:
                        break
        payload = {"state": "blocked", "reason": reason} if reason else {"state": "sent"}
        await self.brain.evaluate("([id, args, p]) => window.adapters[id].result({args}, p)", [self.key, data["args"], payload])
        self.last = time.time()

    async def tell(self, text):
        self.told.append([time.time(), text])
        self.log.append([round(time.time() - self.zero, 2), "told", text])
        # The planner and the app can both ask before the same step. A person answers each time, but not twice at once.
        if self.case["reply"] and "?" in text and self.replies < 3 and time.time() > self.answering:
            self.replies += 1
            asyncio.create_task(self.speak(self.speech[self.case["reply"]], 0.8))
            self.answering = time.time() + 0.8 + self.speech[self.case["reply"]]["end"] / 1000

    async def speak(self, voice, delay=0.0):
        start = time.time() + delay
        for at, word in voice["words"]:
            await asyncio.sleep(max(0, start + at / 1000 - time.time()))
            await self.brain.evaluate("([id, w]) => window.adapters[id].say(w)", [self.key, word])

    # One task ------------------------------------------------------------
    async def differ(self):
        now = {}
        for p in self.pages:
            now |= await p.evaluate("S")
        return {k: v for k, v in now.items() if not alike(v, self.first.get(k))}

    def reached(self, change):
        if not all(alike(change.get(k), v) for k, v in self.case["want"].items()):
            return False
        if self.case["answer"]:
            digits = lambda s: re.sub(r"\D", "", s)
            return any(digits(self.case["answer"]) in digits(t) for _, t in self.told)
        return True

    async def go(self):
        self.key = f"{self.case['id']}-{self.name}-{time.time()}"
        self.context = await self.browser.new_context()
        self.pages, self.film = [], {}
        try:
            for m in self.monitors:
                context = await self.browser.new_context(viewport={"width": m["size"][0], "height": m["size"][1]}, device_scale_factor=m["size"][2])
                page = await context.new_page()
                await page.goto((HERE / "desk.html").as_uri())
                await page.evaluate("c => setup(c)", m)
                self.pages.append(page)
                await self.camera(len(self.pages) - 1, context)
            self.first = {}
            for p in self.pages:
                self.first |= await p.evaluate("S")
            self.role_ = self.role()
            await asyncio.to_thread(self.codex.open)
            self.idle = list(await asyncio.gather(*(asyncio.to_thread(self.fetch) for _ in range(self.v["lanes"] + 2 * self.v["early"]))))
            for t in self.idle:
                t["known"] = {}
            RUNS[self.key] = self
            config = {"voice": False, "ear": False, "language": "de", **{k: self.v[k] for k in ("pause", "gap", "lanes")}}
            self.zero, self.answering = time.time(), 0
            await self.brain.evaluate("([id, c]) => begin(id, c)", [self.key, config])
            voice = self.speech[str(self.case["id"])]
            talk = asyncio.create_task(self.speak(voice))
            end, goal, change = self.zero + voice["end"] / 1000, None, {}
            calm = 3.5 if not self.case["want"] and not self.case["answer"] else 1.6
            while True:
                await asyncio.sleep(0.05)
                change, now = await self.differ(), time.time()
                if self.reached(change):
                    goal = goal or now
                    if talk.done() and not self.flying and now - max(self.last, goal, end) > calm:
                        break
                    if now - goal > 9 and now > end + 9:
                        break
                else:
                    goal = None
                    if now > max(end, self.answering) + 24:
                        break
                    if talk.done() and not self.flying and now - max(self.last, end, self.answering) > 6:
                        break
            allowed = [*self.case["allow"]]
            extra = sorted(k for k in change if k not in self.case["want"] and not any(k.startswith(a) for a in allowed))
            waited = goal and goal - max(end, self.answering)
            # Every change of the desktop with its moment, also one that was taken back. Of typed text only the last state counts.
            moves = []
            for page in self.pages:
                for at, key, value in await page.evaluate("log"):
                    if moves and moves[-1][1] == key and isinstance(value, str):
                        moves.pop()
                    moves.append([round(at / 1000 - self.zero, 2), key, value])
            return {
                "id": self.case["id"], "group": self.case["group"], "way": self.name, "scene": self.case["desk"]["scene"], "ok": bool(goal) and not extra, "reached": bool(goal), "extra": extra,
                "after": waited and round(waited, 2), "end": round(end - self.zero, 2), "replies": self.replies, "moves": sorted(moves, key=lambda m: m[0]), "plans": self.plans, "asks": self.asks, "tokens": self.tokens, "fresh": self.fresh, "refused": self.refused,
                "lab": round(sum(a for a, _ in self.took) / max(1, len(self.took)), 3), "model": [round(b, 2) for _, b in self.took], "said": [t for _, t in self.told], "errors": self.errors, "trouble": [TROUBLE[t] for t in self.threads if t in TROUBLE], "say": self.case["say"], "log": self.log,
            }
        finally:
            RUNS.pop(self.key, None)
            await asyncio.wait_for(asyncio.gather(*self.tasks, return_exceptions=True), 15) if self.tasks else None
            await asyncio.to_thread(self.codex.close)
            await self.brain.evaluate("id => { window.adapters[id]?.close(); delete window.adapters[id]; }", self.key)
            for p in self.pages:
                await p.context.close()
            await self.context.close()


RUNS = {}


# Conversations whose connection was lost or refused, and the last refusal for too many requests.
TROUBLE, LIMITED = {}, [0.0]


def loads(text):
    message = json.loads(text)
    if isinstance(message, dict) and message.get("method") == "error":
        data = message.get("params") or {}
        detail = str((data.get("error") or {}).get("additionalDetails") or data.get("error"))[:160]
        TROUBLE[data.get("threadId")] = detail
        if "429" in detail:
            LIMITED[0] = time.time()
        print(time.strftime("%H:%M:%S"), "codex", detail, flush=True)
    return message


codex_module.json = types.SimpleNamespace(loads=loads, dumps=json.dumps)


def busy():
    """Somebody uses the real Buddy, which shares the plan and the network. The lab then waits."""
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            # The installed app runs from ~/dev/buddy. Test rigs run from other folders.
            if b"buddy.service" in p.read_bytes().split(b"\0") and p.with_name("cwd").resolve() == Path.home() / "dev/buddy":
                return True
        except OSError:
            pass
    return False


async def used(plan, tries=20):
    """How much of the plan is used, in percent. One lost request must not end a run of hours,
    but without an answer for ten minutes nothing may start."""
    for n in range(tries):
        try:
            share = plan.used()
            if share is not None:
                return share
        except Exception as error:
            print("the use of the plan cannot be read:", str(error)[:120], flush=True)
        if n < tries - 1:
            await asyncio.sleep(30)
    return None


async def main():
    speech, result = {k: json.loads((Path(sys.argv[1]) / f"{k}.json").read_text()) for k in ("low", "minimal")}, Path(sys.argv[2])
    ways = sys.argv[3].split(",")
    number, parts = map(int, (sys.argv[4] if len(sys.argv) > 4 else "0/1").split("/"))
    only = [int(n) for n in os.environ.get("ONLY", "").split(",") if n]
    jobs = [(c, w) for c in CASES if not only or c["id"] in only for w in ways][number::parts]
    # Mixed order, so that a partial result already covers every kind of task. Finished tasks are kept.
    have = {(r["id"], r["way"]) for r in map(json.loads, result.read_text().splitlines())} if result.exists() else set()
    jobs = [j for j in jobs if (j[0]["id"], j[1]) not in have]
    random.Random(7).shuffle(jobs)
    jobs.sort(key=lambda j: random.Random(j[0]["id"] * 31).random())
    plan = Codex()
    plan.open()
    before, start = await used(plan), time.time()
    async with async_playwright() as p:
        flags = ["--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--mute-audio"]
        browser = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=flags)
        brain = await browser.new_page()
        await brain.expose_function("pyplan", lambda key, r: RUNS[key].plan(r))
        await brain.expose_function("pytell", lambda key, t: RUNS[key].tell(t) if key in RUNS else None)

        async def emit(key, kind, data):
            if kind == "call" and key in RUNS:
                asyncio.create_task(RUNS[key].act(data))
            elif kind == "error" and key in RUNS:
                RUNS[key].errors.append(str(data)[:100])

        await brain.expose_function("pyemit", emit)
        source = (HERE.parents[1] / "buddy/providers/eager.js").read_text()
        await brain.evaluate(
            """src => { window.adapters = {}; const make = (0, eval)(src);
            window.begin = (id, config) => { window.adapters[id] = make(config, {plan:r => pyplan(id, r), snapshot:() => null, tell:t => pytell(id, t),
              corrected:() => -Infinity, ear:() => ({blocks:[]}), trace:null}, (kind, data) => pyemit(id, kind, data)); }; }""",
            source,
        )
        queue, tries, last = list(jobs), {}, {"run": 0, "busy": True}

        async def work():
            while queue:
                while time.time() - LIMITED[0] < 60:
                    await asyncio.sleep(2)
                share = await used(plan)
                if share is None or share >= 80:
                    print("stopped, the plan is at 80 %" if share else "stopped, the use of the plan is unknown", flush=True)
                    break
                quiet = 0
                while quiet < 6:
                    quiet = 0 if busy() else quiet + 1
                    await asyncio.sleep(5 if quiet < 6 and quiet != 1 else 1)
                    if last["run"] and time.time() - last["run"] < 3600 and not busy() and not last["busy"]:
                        break
                    last["busy"] = busy()
                if not queue:
                    break
                c, way = queue.pop(0)
                try:
                    row = await asyncio.wait_for(Run(browser, brain, c, way, speech).go(), 100)
                except Exception as error:
                    row = {"id": c["id"], "group": c["group"], "way": way, "ok": False, "broken": repr(error)[:200], "say": c["say"]}
                last["run"] = time.time()
                last["busy"] = busy()
                # A lost connection or a real session in between says nothing about the variant.
                spoiled = last["busy"] or "broken" in row or row.get("trouble") or any("answer" in e or "Codex" in e for e in row.get("errors", []))
                tries[c["id"], way] = tries.get((c["id"], way), 0) + 1
                if spoiled and tries[c["id"], way] < 4:
                    queue.append((c, way))
                    print("again", c["id"], way, row.get("broken") or row.get("trouble") or row.get("errors"), flush=True)
                    await asyncio.sleep(10)
                    continue
                row["tries"] = tries[c["id"], way]
                with result.open("a") as file:
                    file.write(json.dumps(row, ensure_ascii=False) + "\n")

        await asyncio.gather(*(work() for _ in range(int(sys.argv[5]) if len(sys.argv) > 5 else 3)))
        await browser.close()
    try:
        print(f"{len(jobs)} runs, {time.time() - start:.0f} s, plan {before} -> {await used(plan, 1)} %")
    finally:
        plan.close()


asyncio.run(main())

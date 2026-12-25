"""The application without a window: settings, history, events and what a session shows."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from buddy import service
from buddy.monitors import arrange, project
from buddy.ui import history
from buddy.ui.settings import DEFAULTS, Settings

try:
    from buddy.ui import buddy as model
except ImportError:  # The engine's own environment has no PyGObject.
    model = None


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_settings_survive_and_ignore_nonsense(self):
        path = self.folder / "app.json"
        path.write_text(json.dumps({"seconds": 300, "debug": "yes", "unknown": 1}))
        settings = Settings(path)
        self.assertEqual((settings["seconds"], settings["debug"]), (300, False))
        settings.put("keywords", ["Grafana"])
        self.assertEqual(Settings(path)["keywords"], ["Grafana"])
        self.assertEqual(Settings(path).keys(), DEFAULTS.keys())
        path.write_text("broken")
        self.assertEqual(dict(Settings(path)), DEFAULTS)

    def test_history_is_private_and_bounded(self):
        with patch.object(history, "KEEP", 2):
            for began in (1000, 2000, 3000):
                path = history.save({"began": began, "seconds": 1, "items": []}, self.folder)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual([r["began"] for r in history.load(self.folder)], [3000, 2000])
        history.clear(self.folder)
        self.assertEqual(history.load(self.folder), [])

    def test_logs_go_with_the_history_but_recordings_stay(self):
        logs = self.folder / "sessions"
        for name in ("1", "2", "3", "4"):
            (logs / name).mkdir(parents=True)
            (logs / name / "events.jsonl").touch()
        (logs / "1/microphone.webm").touch()
        with patch.object(history, "KEEP", 2):
            history.save({"began": 1, "seconds": 1, "items": []}, self.folder, logs)
        self.assertEqual(sorted(p.name for p in logs.iterdir()), ["1", "3", "4"])
        history.clear(self.folder, logs)
        self.assertEqual([p.name for p in logs.iterdir()], ["1"])


class Events(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.feed = service.Feed(lambda event, **fields: self.out.append((event, fields)))

    def test_input_carries_its_own_aim(self):
        steps = [{"kind": "click", "x": 1, "y": 2}, {"kind": "wait"}]
        self.feed.event("request", {"args": {"aim": "the next one", "steps": []}})
        self.feed.event("dispatch", {"steps": steps, "aim": "Open the tab"})
        self.feed.event("dispatch", {"steps": [{"kind": "wait"}]})
        self.assertEqual(self.out, [("act", {"aim": "Open the tab", "steps": steps[:1]})])

    def test_a_question_before_sending_or_deleting_is_marked(self):
        for effect in ("reaches_people", "deletes", "unclear"):
            self.feed.tell("Really.", effect)
            self.assertEqual(self.out[-1][1]["lock"], effect)
            self.assertTrue(self.out[-1][1]["ask"])
        # What the planner says about its step does not decide.
        self.feed.event("plan", {"effect": "deletes"})
        self.feed.tell("At ten.")
        self.assertFalse(self.out[-1][1]["ask"])

    def test_debug_mode_keeps_what_the_models_got_and_builds_a_page(self):
        import base64
        from types import SimpleNamespace

        from buddy import report
        from buddy.debug import Trace, watch
        from buddy.providers import ALONE

        with tempfile.TemporaryDirectory() as folder:
            trace = Trace(Path(folder))
            text = {"content": [{"text": "User: <b>open</b>"}]}
            provider = SimpleNamespace(
                planner="codex", listener="check", spelling=lambda: "Keywords: Tab.",
                request=lambda _r: {"model": "m", "instructions": "Rules", "input": [text]},
                plan=lambda _r: {"steps": ["click 1 2"], "seen": "A tab"},
                hear=lambda _c: 1 / 0,
                glance=lambda _r: "A click goes there.",
                look=lambda _r: {"text": "Send", "readable": True},
            )
            watch(provider, trace)
            picture = base64.b64encode(b"exact bytes").decode()
            answer = provider.plan({"id": "plan1", "image": "data:image/jpeg;base64," + picture})
            self.assertEqual(answer["steps"], ["click 1 2"])
            with self.assertRaises(ZeroDivisionError):
                provider.hear({"audio": picture, "before": ""})
            self.assertEqual(provider.look({"image": "data:image/jpeg;base64," + picture})["text"], "Send")
            trace.event("heard", {"text": "open"})
            trace.event("stop", {})
            models = trace.path / "models"
            self.assertEqual((models / "plan1.jpg").read_bytes(), b"exact bytes")
            self.assertEqual(json.loads((models / "plan1.json").read_text())["sent"], ALONE + "User: <b>open</b>")
            self.assertIn("ZeroDivisionError", (models / "check1.json").read_text())
            self.assertEqual((models / "look1.jpg").read_bytes(), b"exact bytes")
            self.assertEqual(json.loads((models / "look1.json").read_text())["sent"], "A click goes there.")
            page = report.build(trace.path)
            self.assertEqual(page.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("<b>open</b>", page.read_text())
            for part in ("models/plan1.jpg", "click 1 2", "Heard live", "ZeroDivisionError"):
                self.assertIn(part, page.read_text())

    def test_debug_mode_keeps_every_monitor_that_was_sent(self):
        import base64
        from unittest.mock import Mock

        from buddy import report
        from buddy.debug import Trace, watch

        def plan(request):
            for text, numbers in (("Monitor 1: new picture", (0, 1)), ("Monitor 2: unchanged", ())):
                shown = [{"index": i, "width": 1280, "height": 720, "jpeg": base64.b64encode(b"%d" % i).decode()} for i in numbers]
                request["keep"](text, shown)
            return {"steps": [], "seen": ""}

        with tempfile.TemporaryDirectory() as folder:
            trace = Trace(Path(folder))
            provider = Mock(planner="codex", listener="off", sharp=True, plan=plan,
                            request=lambda _r: {"model": "m", "instructions": "Rules", "input": [{"content": [{"text": ""}]}]})
            watch(provider, trace)
            request = {"id": "plan1"}
            provider.plan(request)
            self.assertNotIn("keep", request)
            trace.event("stop", {})
            note = json.loads((trace.path / "models/plan1.json").read_text())
            self.assertEqual(note["sent"], "Monitor 1: new picture\n\nMonitor 2: unchanged")
            self.assertEqual([p["monitor"] for p in note["pictures"]], [1, 2])
            self.assertEqual((trace.path / "models" / note["pictures"][1]["file"]).read_bytes(), b"1")
            page = report.build(trace.path).read_text()
            for picture in note["pictures"]:
                self.assertIn(f"models/{picture['file']}", page)
            self.assertIn("Monitor 2, 1280x720", page)

    def test_a_full_disk_ends_the_log_but_not_the_session(self):
        class Full:
            def event(self, *_args):
                raise OSError("No space left")

        feed = service.Feed(self.feed.write, Full())
        feed.event("correction")
        self.assertIsNone(feed.recorder)
        self.assertEqual(self.out[-1], ("result", {"state": "corrected"}))
        with self.assertRaises(OSError):
            service.Feed(self.feed.write, Full(), ("microphone",)).event("correction")

    def test_the_buddy_cannot_answer_its_own_question(self):
        self.assertFalse(self.feed.own_input())
        self.feed.event("dispatch", {"steps": [{"kind": "click", "x": 1, "y": 2}]})
        self.assertTrue(self.feed.own_input())
        # A refusal of another call must not end the watch over the running one.
        self.feed.event("result", {"payload": {"state": "blocked"}})
        self.assertTrue(self.feed.own_input())
        self.feed.event("delivered", {"state": "dispatched"})
        self.assertTrue(self.feed.own_input())
        with patch.object(service.time, "monotonic", return_value=service.time.monotonic() + 1.1):
            self.assertFalse(self.feed.own_input())

    def test_a_refused_input_says_what_and_why(self):
        for text, code in (
            ("The target changed or moved after your view. Look again.", "changed"),
            ("Your own status window covers that place. Ask the user to move it.", "covered"),
            ("The user corrected the task.", ""),
            ("no picture of this monitor yet, act only on monitors that show one", "unseen"),
            ("one monitor has no picture yet, so the keyboard may reach a hidden window.", "unseen"),
            ("Too many pending inputs.", "refused"),
            (None, ""),
        ):
            self.feed.event("request", {"call": "plan1", "args": {"aim": "Open the tab"}})
            self.feed.event("result", {"call": "plan1", "payload": {"state": "blocked", "reason": text}})
            self.assertEqual(self.out[-1], ("result", {"state": "blocked", "aim": "Open the tab", "why": code}))

    def test_failures_have_stable_codes(self):
        for text, name, code in (
            ("no signal", "MicError", "microphone"),
            ("HTTP Error 401: invalid_api_key", "HTTPError", "key"),
            ("planner: HTTP 429", "", "quota"),
            ("No desktop authorization", "RuntimeError", "refused"),
            ("PipeWire · Monitor 2 · kein Bild", "CaptureError", "screens"),
            ("Codex does not answer", "TimeoutError", "codex"),
            ("planner: Codex does not answer: last status: 429 Too Many Requests", "", "crowded"),
            ("planner: Codex does not answer: stream disconnected: Network unreachable (os error 101)", "", "network"),
            ("", "TimeoutError", "network"),
            ("something else", "ValueError", "unknown"),
        ):
            self.assertEqual(service.explain(text, name)["code"], code, text)

    def test_the_overlay_is_found_in_the_video(self):
        screens = [(n, {"size": (1920, 1080), "position": (x, 0)}) for n, x in ((1, 0), (2, 1920))]
        tiles = arrange(screens)
        places = [t.place() for t in tiles]
        rects = [t.rect() for t in tiles]
        self.assertEqual(project(rects, places, [1920 + 690, 42, 540, 150]), [None, [978, 15, 204, 57]])
        self.assertEqual(project(rects, places, [5000, 0, 10, 10]), [None, None])
        # Dragged across two monitors it is hidden on both.
        self.assertEqual(project(rects, places, [1900, 0, 40, 40]), [[712, 0, 8, 15], [720, 0, 8, 15]])

    def test_the_session_waits_for_typing_and_follows_the_window(self):
        import asyncio
        from types import SimpleNamespace

        calls = []

        class Page:
            async def evaluate(self, _code, value):
                calls.append(value)

        async def engine(_worker, _task, *, local, **_more):
            local.trace.page = Page()
            tiles = {"tiles": [[0, 0, 720, 450]], "places": [[0, 0, 1440, 900]]}
            self.assertEqual(local.mask(tiles), [[0, 0, 50, 50]])
            self.assertFalse(await local.yielded())
            local.trace.commands.put_nowait({"do": "typing", "on": True})
            await asyncio.sleep(0.01)
            waiting = asyncio.create_task(local.yielded())
            await asyncio.sleep(0.05)
            self.assertFalse(waiting.done())
            for command in ({"do": "say", "text": "the other one"}, {"do": "typing", "on": False},
                            {"do": "cover", "box": [200, 200, 20, 20]}, {"do": "cover", "box": None}):
                local.trace.commands.put_nowait(command)
            self.assertTrue(await waiting)
            await asyncio.sleep(0.01)
            return {}

        async def run():
            commands = asyncio.Queue()
            with (patch("buddy.rtc.run", engine), patch.object(service.Feed, "commands", commands, create=True),
                  patch("buddy.providers.Eager", lambda **_o: SimpleNamespace(connect=lambda: None))):
                return await service.session({"overlay": [0, 0, 100, 100]}, lambda *_a, **_f: None, commands)

        self.assertEqual(asyncio.run(run())["reason"], "finished")
        # The text arrives before the input goes on, so the next plan knows it.
        self.assertEqual(calls, ["the other one", [[100, 100, 10, 10]], None])

    def test_the_choice_of_picture_the_pointer_and_the_window_reach_the_planner(self):
        import asyncio
        from types import SimpleNamespace

        points, options, covers = [], [], []
        sharp = SimpleNamespace(point=points.append, hide=covers.append)

        def provider(**given):
            options.append(given["picture"])
            return SimpleNamespace(connect=lambda: None, sharp=sharp if given["picture"] == "sharp" else None)

        async def engine(_worker, _task, *, local, **_more):
            for command in ({"do": "pointer", "at": [2000, 10]}, {"do": "cover", "box": [5, 5, 20, 20]}):
                local.trace.commands.put_nowait(command)
            await asyncio.sleep(0.01)
            return {}

        async def run(**chosen):
            commands = asyncio.Queue()
            with (patch("buddy.rtc.run", engine), patch.object(service.Feed, "commands", commands, create=True),
                  patch("buddy.providers.Eager", provider)):
                return await service.session({"overlay": [0, 0, 9, 9], **chosen}, lambda *_a, **_f: None, commands)

        for picture, expected, at in (("sharp", [[0, 0, 9, 9], [5, 5, 20, 20]], [[2000, 10]]), ("overview", [], [])):
            covers.clear()
            points.clear()
            self.assertEqual(asyncio.run(run(picture=picture))["reason"], "finished")
            self.assertEqual((covers, points, options[-1]), (expected, at, picture))

    def test_monitors_without_a_picture_are_reported_once_by_place(self):
        import asyncio
        from types import SimpleNamespace

        out = []

        async def engine(_worker, _task, *, local, observe, **_more):
            local.mask({"tiles": [], "places": [[1920 * n, 0, 1920, 1080] for n in (1, 0)]})
            for missing in ([], [0, 1], [0, 1], [1], []):
                observe({"ready": True, "frames": 1, "now": 0, "missing": missing})
            return {}

        async def run():
            with (patch("buddy.rtc.run", engine),
                  patch("buddy.providers.Eager", lambda **_o: SimpleNamespace(connect=lambda: None))):
                await service.session({}, lambda e, **f: out.append((e, f)), asyncio.Queue())

        asyncio.run(run())
        left, right = {"number": 2, "where": "left"}, {"number": 1, "where": "right"}
        self.assertEqual([f["missing"] for e, f in out if e == "screens"], [[right, left], [left], []])

    def test_shown_models_are_the_ones_the_engine_uses(self):
        from buddy.providers import Eager

        for provider in ("silent", "eager"):
            for listener in ("check", "codex", "off"):
                options = {"provider": provider, "planner": "codex", "listener": listener}
                shown = {role: (model, way) for role, model, way in service.models(options)}
                engine = Eager(voice=provider == "eager", planner="codex", listener=listener)
                sent = json.dumps(engine.configuration(810))
                first = shown.get("voice") or shown["recognition"]
                self.assertIn(f'"{first[0]}"', sent)
                self.assertEqual(shown["planner"], (engine.backend, "codex"))
                self.assertEqual("check" in shown, listener != "off")
                if listener == "codex":
                    self.assertEqual(shown["check"], (engine.ear, "codex"))

    def test_estimates_follow_the_choices(self):
        cheap = service.rate({"provider": "silent", "planner": "codex", "listener": "check"})
        self.assertAlmostEqual(cheap, 0.0215)
        self.assertGreater(service.rate({"provider": "eager", "planner": "api", "listener": "api"}), 0.5)


@unittest.skipUnless(model, "needs PyGObject")
class Session(unittest.TestCase):
    def setUp(self):
        self.buddy = model.Buddy({**DEFAULTS, "history": False}, demo=True)
        self.buddy.state, self.buddy.began = "starting", 0
        self.sent = []
        self.buddy.send = lambda **command: self.sent.append(command)
        self.buddy.take({"e": "live", "seconds": 600, "record": None})

    def test_words_grow_until_something_happens(self):
        for event in (
            {"e": "heard", "text": " Open"},
            {"e": "heard", "text": " the browser"},
            {"e": "act", "aim": "Open it", "steps": [{"kind": "key", "text": "super"}]},
            {"e": "result", "state": "blocked"},
            {"e": "heard", "text": " and then"},
        ):
            self.buddy.take(event)
        kinds = [(i["kind"], i["text"]) for i in self.buddy.items]
        self.assertEqual(kinds, [("user", "Open the browser"), ("act", "Open it"), ("user", "and then")])
        self.assertEqual(self.buddy.items[1]["detail"], "Press Super")
        self.assertEqual(self.buddy.items[1]["state"], "blocked")

    def test_a_question_stays_until_new_words(self):
        self.buddy.take({"e": "say", "text": "Send it?", "ask": True, "lock": "reaches_people"})
        self.assertEqual(self.buddy.question["lock"], "reaches_people")
        self.buddy.say(" Yes ")
        self.assertEqual(self.sent, [{"do": "say", "text": "Yes"}])
        self.buddy.take({"e": "heard", "text": " Yes"})
        self.assertIsNone(self.buddy.question)

    def test_an_answer_stays_until_it_was_read_or_the_user_goes_on(self):
        say = {"e": "say", "text": "Open until six.", "ask": False, "lock": None}
        act = {"e": "act", "aim": "Scroll", "steps": [{"kind": "scroll"}]}
        self.buddy.take(say)
        self.buddy.take(act)
        self.assertEqual(self.buddy.message, "Open until six.")
        now = model.time.monotonic()
        with patch.object(model.time, "monotonic", return_value=now + 5):
            self.assertEqual(self.buddy.message, "")
        self.buddy.take(say)
        self.buddy.take({"e": "heard", "text": " Thanks"})
        self.assertEqual(self.buddy.message, "")

    def test_a_refused_input_is_a_notice_and_leaves_the_last_step_alone(self):
        self.buddy.take({"e": "act", "aim": "Open the tab", "steps": [{"kind": "click"}]})
        self.assertTrue(self.buddy.hands)
        self.buddy.take({"e": "delivered"})
        self.assertFalse(self.buddy.hands)
        self.buddy.take({"e": "result", "state": "blocked", "aim": "Press Send", "why": "changed"})
        self.assertNotIn("state", self.buddy.items[-1])
        self.assertEqual((self.buddy.notice["step"], self.buddy.notice["why"]), ("Press Send", "changed"))
        # The user's own correction needs no warning.
        self.buddy.note = None
        self.buddy.take({"e": "result", "state": "cancelled", "aim": "Open the tab", "why": ""})
        self.assertIsNone(self.buddy.notice)
        self.assertEqual(self.buddy.items[-1]["state"], "cancelled")

    def test_a_missing_screen_is_named_until_its_picture_arrives(self):
        left, third = {"number": 1, "where": "left"}, {"number": 3, "where": ""}
        self.buddy.take({"e": "screens", "missing": [left, third]})
        notice = self.buddy.notice
        self.assertEqual((notice["kind"], notice["screens"]), ("missing", [left, third]))
        text = model.unseen(notice["screens"])
        self.assertIn(model.SCREENS["left"], text)
        self.assertIn("3", text)
        # A silent microphone matters more.
        self.buddy.take({"e": "warn", "code": "silent"})
        self.assertEqual(self.buddy.notice["kind"], "silent")
        self.buddy.take({"e": "warn", "code": "heard"})
        self.buddy.take({"e": "screens", "missing": []})
        self.assertIsNone(self.buddy.notice)
        self.assertEqual(model.unseen([]), "")

    def test_a_refused_text_goes_back_to_where_it_was_typed(self):
        for origin, back in (("window", None), ("overlay", "the other one")):
            self.buddy.say("the other one", origin)
            self.buddy.take({"e": "refused", "text": "the other one"})
            self.assertEqual((self.buddy.notice or {}).get("back"), back)
        self.buddy.note = None
        self.buddy.take({"e": "warn", "code": "silent"})
        self.assertEqual(self.buddy.notice["kind"], "silent")

    def test_ending_reports_the_reason_once(self):
        seen = []
        self.buddy.connect("ended", lambda _p, *why: seen.append(why))
        self.buddy.finish("quota", "429")
        self.buddy.finish("quota", "429")
        self.assertEqual((seen, self.buddy.state), ([("quota", "429")], "idle"))


if __name__ == "__main__":
    unittest.main()

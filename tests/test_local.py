import asyncio
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from buddy.keymap import keys
from buddy.local import configuration, main, start
from buddy.session import Controller
from buddy.visual import perform


class NativeTests(unittest.TestCase):
    def test_microphone_missing_time(self):
        controller = Controller(["mock"])
        for at in (None, float("nan"), float("inf"), float("-inf")):
            controller.observe(
                {"history": [{"at": at, "result": {"state": "dispatched"}}]}
            )
            self.assertEqual(controller.status["dispatch_ms"], [])

    def test_real_monitor(self):
        cfg = configuration(810)
        tool = cfg["delegation"]["responses"]["tools"][0]
        self.assertIn("1440x810", tool["description"])
        self.assertNotIn("disposable", cfg["instructions"])

    def test_the_provider_is_chosen_explicitly(self):
        used = []

        async def record(*args, **kwargs):
            used.append(kwargs["provider"])
            return {}

        with (
            tempfile.TemporaryDirectory() as root,
            patch("buddy.local.run", record),
            patch("builtins.print"),
        ):
            for name in ("openai", "gemini"):
                args = SimpleNamespace(batches=1, seconds=1, provider=name)
                asyncio.run(start(args, Path(root) / "test.sock"))
        self.assertIsNone(used[0])
        self.assertEqual(used[1].model, "gemini-live-1")

    def test_each_provider_needs_its_own_key_and_the_worker_gets_none(self):
        with tempfile.TemporaryDirectory() as root:
            env = {"XDG_RUNTIME_DIR": root, "OPENAI_API_KEY": "a"}
            with patch.dict(os.environ, env, clear=True):
                with self.assertRaisesRegex(SystemExit, "GEMINI_API_KEY fehlt"):
                    main(["--provider", "gemini", "--check"])
                os.environ["GEMINI_API_KEY"] = "b"
                with (
                    patch("buddy.local.subprocess.run") as check,
                    patch("builtins.print"),
                ):
                    main(["--provider", "gemini", "--check"])
        seen = check.call_args.kwargs["env"]
        self.assertFalse({"OPENAI_API_KEY", "GEMINI_API_KEY"} & seen.keys())

    def test_layout(self):
        table = keys("at")
        self.assertEqual(table["z"], (21,))
        self.assertEqual(table["Y"], (42, 44))
        self.assertEqual(table["@"], (100, 16))
        events = []
        perform(
            {"steps": [{"kind": "type", "text": "Äz"}]},
            lambda m, p, a: events.append(a),
            threading.Event(),
            keymap=table,
        )
        self.assertEqual(
            events,
            [(42, True), (40, True), (40, False), (42, False), (21, True), (21, False)],
        )

    def test_native_shortcuts_and_scroll(self):
        from buddy.compact import expand

        batch = expand({"steps": ["key ctrl+l", "scroll 420 340 -3"]}, native=True)
        actions = []
        perform(
            batch,
            lambda method, signature, value: actions.append((method, value)),
            threading.Event(),
        )
        self.assertEqual(
            [x[1] for x in actions[:4]],
            [(29, True), (38, True), (38, False), (29, False)],
        )
        self.assertIn(("NotifyPointerAxisDiscrete", (0, -3)), actions)
        for bad in ["scroll 1 1 99", "key ctrl+alt+f2", "key super+l", "key foo+a", "key ab"]:
            with self.assertRaises(ValueError):
                expand({"steps": [bad]}, native=True)

    def test_every_key_follows_the_layout_and_can_be_switched_off(self):
        from buddy.compact import expand
        from buddy.keymap import keys
        from buddy.visual import chord

        try:
            table = keys("at")
        except OSError:
            self.skipTest("libxkbcommon is missing")
        self.assertEqual(chord("print", table), (99,))
        self.assertEqual(chord("Druck", table), (99,))
        self.assertEqual(chord("ctrl+shift+t", table), (29, 42, 20))
        # Z and Y have changed places on a German keyboard, and / is Shift+7.
        self.assertEqual(chord("ctrl+z", table), (29, 21))
        self.assertEqual(chord("ctrl+z"), (29, 44))
        self.assertEqual(chord("ctrl+/", table), (29, 42, 8))
        self.assertEqual(chord("ctrl++", table), (29, 27))
        self.assertEqual(chord("alt+f4", table), (56, 62))
        for bad in ("ctrl+alt+f3", "ctrl+alt+delete", "strg+alt+entf", "ctrl+alt+backspace", "win+l", "ab", "+", "ctrl+", ""):
            with self.assertRaises(ValueError, msg=bad):
                chord(bad, table)
        self.assertEqual(chord("ctrl+plus", table), (29, 27))
        self.assertEqual((chord("W", table), chord("shift+z", table)), ((17,), (42, 21)))
        for line in ("key print", "print", "ctrl+c", "volumeup"):
            self.assertEqual(expand({"steps": [line]}, native=True)["steps"][0]["kind"], "key")
        expand({"steps": ["key ctrl+w"]}, native=True, every=False)
        for options in ({"native": True, "every": False}, {}):
            for line in ("key print", "key w"):
                with self.assertRaises(ValueError):
                    expand({"steps": [line]}, **options)

    def test_media_keys(self):
        from buddy.compact import expand

        for name, code in (("mute", 113), ("volumedown", 114), ("volumeup", 115)):
            request = {"steps": ["key " + name]}
            with self.assertRaises(ValueError):
                expand(request)
            events = []
            perform(
                expand(request, native=True),
                lambda method, sig, args, events=events: events.append((method, args)),
                threading.Event(),
            )
            self.assertEqual(
                events,
                [
                    ("NotifyKeyboardKeycode", (code, True)),
                    ("NotifyKeyboardKeycode", (code, False)),
                ],
            )

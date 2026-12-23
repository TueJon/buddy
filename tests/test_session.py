import asyncio
import unittest
from unittest.mock import patch

from buddy.session import Controller


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_shot_no_implicit_capture_or_transcript(self):
        controller = Controller(["worker"])
        started = asyncio.Event()

        async def watch(*args, **kwargs):
            kwargs["observe"]({"heard": "private", "bytes": 12, "requests": 1})
            started.set()
            await asyncio.Event().wait()

        with patch("buddy.session.run", side_effect=watch) as run:
            self.assertEqual(await controller.handle("status"), {"state": "idle"})
            run.assert_not_called()
            self.assertEqual(
                (await controller.handle("start"))["state"], "awaiting consent"
            )
            await asyncio.wait_for(started.wait(), 1)
            status = await controller.handle("start")
            self.assertEqual(status["state"], "streaming")
            self.assertNotIn("private", str(status))
            self.assertEqual((await controller.handle("stop"))["state"], "stopped")
            self.assertTrue(controller.task.done())
            self.assertEqual((await controller.handle("start"))["state"], "stopped")
            run.assert_awaited_once()

    async def test_preemptive_stop(self):
        controller = Controller(["worker"])
        await controller.handle("stop")
        self.assertEqual((await controller.handle("start"))["state"], "stopped")
        self.assertIsNone(controller.task)

    async def test_only_explicit_text_mode_accepts_task(self):
        for controller, task in [
            (Controller(["worker"]), "test"),
            (Controller(["worker"], text_mode=True), None),
            (Controller(["worker"], text_mode=True), "a" * 501),
        ]:
            self.assertEqual(
                (await controller.handle("start", task))["state"], "blocked"
            )
            self.assertIsNone(controller.task)

    async def test_follow_up_only_with_valid_synthetic_tasks(self):
        controller = Controller(["worker"], text_mode=True)
        for follow in ("", "b" * 501):
            self.assertEqual(
                (await controller.handle("start", "hello", follow))["state"], "blocked"
            )
        with patch(
            "buddy.session.run",
            return_value={"usage": {"seconds": 2}, "actions": 0, "waits": 1},
        ) as run:
            await controller.handle("start", "hello", "again")
            await controller.task
            self.assertEqual(run.await_args.kwargs["follow_up"], "again")
            self.assertEqual(controller.status["state"], "no_input")
            self.assertEqual(controller.status["wait_only"], 1)

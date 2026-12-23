"""No desktop or network. Test cancellation while a request is pending."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from buddy.local import start


class LocalStopTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_pending(self):
        ready = asyncio.Event()
        stopped = asyncio.Event()

        async def hold(*args, **kwargs):
            ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with (
            tempfile.TemporaryDirectory() as root,
            patch("buddy.local.run", hold),
        ):
            path = Path(root) / "buddy.sock"
            proc = asyncio.create_task(start(SimpleNamespace(batches=2), path))
            await asyncio.wait_for(ready.wait(), 1)
            _, writer = await asyncio.open_unix_connection(str(path))
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(proc, 1)
            self.assertTrue(stopped.is_set())
            self.assertFalse(path.exists())

    async def test_timeout_warnings(self):
        async def expire(*args, **kwargs):
            for remaining in (3599, 59, 58, 9, 8):
                kwargs["observe"](
                    {
                        "now": (3600 - remaining) * 1000,
                        "deadline": 3600000,
                        "frames": 1,
                        "bytes": 42,
                    }
                )
            return {"stopped": "timeout"}

        with (
            tempfile.TemporaryDirectory() as root,
            patch("buddy.local.run", expire),
            patch("builtins.print") as output,
        ):
            await start(
                SimpleNamespace(batches=0, seconds=3600), Path(root) / "test.sock"
            )
        messages = [c.args[0] for c in output.call_args_list]
        self.assertEqual(messages.count("Live endet in 60 Sekunden."), 1)
        self.assertEqual(messages.count("Live endet in 10 Sekunden."), 1)
        self.assertTrue(any(m.startswith("\aZeitlimit") for m in messages))

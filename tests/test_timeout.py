import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from buddy.rtc import command


class TimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_unresponsive_worker(self):
        writer = Mock(drain=AsyncMock())
        reply = asyncio.get_running_loop().create_future()
        outcome = await command(
            writer, reply, {"app": "editor", "value": "Test"}, timeout=0.005
        )
        self.assertEqual(outcome, {"state": "blocked", "reason": "timeout"})
        writer.write.assert_called_with(b'"stop"\n')
        writer.close.assert_called_once()
        self.assertTrue(reply.cancelled())

    async def test_transport_closed(self):
        writer = Mock(drain=AsyncMock(side_effect=BrokenPipeError))
        self.assertEqual((await command(writer, None, {}))["state"], "blocked")
        writer.close.assert_called_once()

    async def test_backpressure(self):
        writer = Mock(drain=asyncio.Event().wait)
        outcome = await command(writer, None, {}, timeout=0.005)
        self.assertEqual(outcome["reason"], "timeout")
        writer.close.assert_called_once()

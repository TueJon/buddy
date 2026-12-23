"""Offline denial and pre-connection interruption with Chromium fake devices."""

import unittest
from unittest.mock import patch

from playwright.async_api import BrowserType, Page

from buddy.rtc import run


class ConsentTests(unittest.IsolatedAsyncioTestCase):
    async def probe(self, approve):
        launch = BrowserType.launch
        wait = Page.wait_for_function

        async def fake(browser, **kwargs):
            kwargs["headless"] = True
            kwargs["args"].extend(
                ["--mute-audio", "--use-fake-device-for-media-stream"]
            )
            return await launch(browser, **kwargs)

        async def interrupt(page, expr, **kwargs):
            self.assertFalse(await page.evaluate("Boolean(window.mic)"))
            if approve:
                await page.locator("#start").click()
                await page.locator("#start").click()
            else:
                await page.keyboard.press("Escape")
            return await wait(page, expr, **kwargs)

        with (
            patch.object(BrowserType, "launch", fake),
            patch.object(Page, "wait_for_function", interrupt),
            patch("buddy.rtc.offer") as offer,
        ):
            result = await run(["must-never-start"], None)
            self.assertEqual(result["stopped"], "cancelled")
            offer.assert_not_called()

    async def test_cancel_before_consent(self):
        await self.probe(False)

    async def test_cancel_during_setup(self):
        await self.probe(True)

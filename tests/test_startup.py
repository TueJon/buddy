"""A monitor without a picture holds up neither the start nor the other monitors."""

import threading
import time
import unittest

from buddy.monitors import Tile
from buddy.startup import SILENT, Opening, share

TILES = [Tile(n, 1920, 1080, 480 * n, 0, 480, 270, 1920 * n) for n in range(4)]


class Fake:
    """A capture whose picture arrives after ``delay`` seconds, or that fails."""

    def __init__(self, delay, log):
        self.delay, self.log = delay, log

    def first(self, seconds, closed):
        if isinstance(self.delay, str):
            return None, self.delay
        if isinstance(self.delay, Exception):
            raise self.delay
        silent = self.delay is None or (seconds is not None and self.delay > seconds)
        if closed.wait(seconds if silent else self.delay) or silent:
            return None, SILENT
        return "picture", "ok"

    def close(self):
        self.log.append(self)


class Desktop:
    def __init__(self, count):
        self.closed, self.tiles = threading.Event(), TILES[:count]


class Startup(unittest.TestCase):
    def begin(self, plan, patience=(0.05, 0.05, None), settle=0.2, limit=0.6):
        """Start with one delay per attempt for every monitor. The last one repeats."""
        self.desktop = desktop = Desktop(len(plan))
        self.closed, self.lines, self.shown = [], [], []

        def view(tile, attempt):
            tries = plan[tile.node]
            return Fake(tries[min(attempt, len(tries)) - 1], self.closed)

        self.opening = Opening(
            desktop.tiles, view, desktop.closed, patience=patience, pause=0.01
        )
        self.addCleanup(self.opening.close)
        self.addCleanup(desktop.closed.set)
        self.began = time.monotonic()
        self.started = share(
            desktop,
            self.opening,
            lambda **line: self.lines.append(line),
            lambda index, view, first: self.shown.append(index),
            settle=settle,
            limit=limit,
            height=270,
        )
        self.took = time.monotonic() - self.began
        return desktop

    def until(self, check):
        end = time.monotonic() + 3
        while not check() and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(check())

    def test_all_monitors_start_together(self):
        for count in range(1, 5):
            desktop = self.begin([[0.1]] * count, patience=(1, None))
            self.assertTrue(self.started)
            # One after the other four of them would need 0.4 s.
            self.assertLess(self.took, 0.35)
            self.assertEqual(self.shown, list(range(count)))
            self.assertEqual(self.lines[0]["missing"], [])
            self.assertEqual((desktop.tiles, desktop.missing), (TILES[:count], []))
            self.assertEqual(self.lines[0]["height"], 270)

    def test_a_silent_monitor_does_not_block_the_others(self):
        for silent in range(3):
            desktop = self.begin([[None] if n == silent else [0] for n in range(3)])
            self.assertTrue(self.started)
            self.assertLess(self.took, 0.5)
            self.assertTrue(self.lines[0]["ready"])
            self.assertEqual(self.lines[0]["missing"], [silent])
            self.assertNotIn(silent, self.shown)
            self.assertEqual(desktop.missing, [TILES[silent]])
            self.assertNotIn(TILES[silent], desktop.tiles)

    def test_a_late_monitor_joins_the_running_session(self):
        desktop = self.begin([[0], [None, None, 0.4], [0]], settle=0.1)
        self.assertEqual(self.lines[0]["missing"], [1])
        self.until(lambda: len(self.lines) == 2)
        self.assertEqual(self.lines[1]["missing"], [])
        self.assertEqual(self.shown, [0, 2, 1])
        self.assertEqual((desktop.tiles, desktop.missing), (TILES[:3], []))

    def test_a_second_attempt_is_enough(self):
        self.begin([[None, 0], [0]])
        self.assertEqual(self.lines[0]["missing"], [])
        tries = [
            (c["monitor"], c["attempt"], c["result"]) for c in self.lines[0]["capture"]
        ]
        self.assertEqual(sorted(tries), [(1, 1, SILENT), (1, 2, "ok"), (2, 1, "ok")])
        self.assertEqual(len(self.closed), 1)

    def test_no_picture_at_all_ends_the_start(self):
        desktop = self.begin([[None], [None]])
        self.assertFalse(self.started)
        self.assertGreater(self.took, 0.5)
        self.assertIs(self.lines[0]["ready"], False)
        self.assertEqual({c["monitor"] for c in self.lines[0]["capture"]}, {1, 2})
        self.assertEqual(self.shown, [])
        self.assertEqual(desktop.tiles, TILES[:2])

    def test_errors_everywhere_end_the_start_early(self):
        self.begin([["no such node"], [OSError("broken")]], limit=5)
        self.assertFalse(self.started)
        self.assertLess(self.took, 2)
        results = {c["result"] for c in self.lines[0]["capture"]}
        self.assertEqual(results, {"no such node", "broken"})

    def test_a_broken_monitor_does_not_block_the_others(self):
        self.begin([[OSError("broken")], [0]])
        self.assertTrue(self.started)
        self.assertEqual(self.lines[0]["missing"], [0])

    def test_a_closed_desktop_ends_the_wait(self):
        desktop = Desktop(1)
        opening = Opening(desktop.tiles, lambda *_: Fake(None, []), desktop.closed)
        threading.Timer(0.05, desktop.closed.set).start()
        with self.assertRaises(RuntimeError):
            opening.wait(limit=5)
        opening.close()
        self.assertFalse(any(t.is_alive() for t in opening.threads))

    def test_a_desktop_closed_with_the_last_picture_does_not_start(self):
        desktop = Desktop(1)
        opening = Opening(desktop.tiles, lambda *_: Fake(0, []), desktop.closed)
        self.addCleanup(opening.close)
        arrives = opening.next

        def closing(seconds):
            item = arrives(1)
            desktop.closed.set()
            return item

        opening.next = closing
        with self.assertRaises(RuntimeError):
            share(desktop, opening, self.fail, self.fail)

    def test_nothing_joins_a_closed_desktop(self):
        desktop = self.begin([[0], [None, None, None]], settle=0.05)
        lines, arrives = len(self.lines), self.opening.next

        def closing(seconds):
            desktop.closed.set()
            return 1, None, "picture"

        self.opening.next = closing
        self.until(desktop.closed.is_set)
        self.opening.next = arrives
        time.sleep(0.05)
        self.assertEqual((len(self.lines), self.shown), (lines, [0]))
        self.assertEqual(desktop.missing, [TILES[1]])


if __name__ == "__main__":
    unittest.main()

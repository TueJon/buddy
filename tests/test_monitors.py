import unittest

from buddy.monitors import arrange, check_targets, locate


class Monitors(unittest.TestCase):
    def test_single(self):
        tiles = arrange([(5, {"size": (1920, 1080)})])
        self.assertEqual(tiles[0].rect(), [0, 0, 1440, 810])
        self.assertEqual(locate(tiles, 900, 450), (5, 1200, 600))

    def test_order_and_edges(self):
        screens = [
            (n, {"size": (1920, 1080), "position": (x, 0)})
            for n, x in [(15, 1920), (42, -1920), (7, 0)]
        ]
        tiles = arrange(screens)
        self.assertEqual(locate(tiles, 719, 0)[0], 42)
        self.assertEqual(locate(tiles, 720, 0), (7, 0, 0))
        self.assertEqual(locate(tiles, 360, 606), (15, 960, 540))
        with self.assertRaises(ValueError):
            locate(tiles, 720, 404)
        with self.assertRaises(ValueError):
            check_targets(
                tiles, [{"kind": "drag", "x": 1439, "y": 400, "x2": 600, "y2": 800}]
            )

    def test_mixed(self):
        tiles = arrange(
            [
                (i, {"size": size})
                for i, size in enumerate(
                    [(1080, 1920), (2560, 1440), (1280, 1024), (1920, 1200)]
                )
            ]
        )
        for t in tiles:
            self.assertEqual(
                locate(tiles, t.x + t.w / 2, t.y + t.h / 2),
                (t.node, t.width / 2, t.height / 2),
            )
        with self.assertRaises(ValueError):
            locate(tiles, 0, 0)
        with self.assertRaises(ValueError):
            arrange([])

import unittest

from buddy.monitors import arrange, check_targets, locate, places, route


def state(*screens, layout=1):
    """Mutter's ``GetCurrentState`` for screens of ``(x, y, width, height, scale, transform)``."""
    monitors, logical = [], []
    for n, (x, y, width, height, scale, transform) in enumerate(screens):
        spec = (f"DP-{n}", "", "", "")
        other = ("small", 640, 480, 60.0, 1.0, [1.0], {"is-preferred": True})
        used = ("used", width, height, 60.0, 1.0, [1.0], {"is-current": True})
        monitors.append((spec, [other, used], {}))
        logical.append((x, y, scale, transform, n == 0, [spec], {}))
    # A monitor that is switched off has no current mode and no place.
    monitors.append((("HDMI-9", "", "", ""), [other], {}))
    return 1, monitors, logical, {"layout-mode": layout}


class Monitors(unittest.TestCase):
    def test_the_area_of_a_monitor_is_the_one_mutter_uses(self):
        for screen, area in [
            ((0, 0, 1920, 1080, 1.0, 0), (0, 0, 1920, 1080)),
            ((-1920, 40, 3840, 2160, 2.0, 0), (-1920, 40, 1920, 1080)),
            ((0, 0, 3840, 2160, 1.25, 0), (0, 0, 3072, 1728)),
            ((0, 0, 2560, 1440, 1.5, 0), (0, 0, 1707, 960)),
            ((0, 0, 1366, 768, 1.3333333730697632, 0), (0, 0, 1024, 576)),
            ((0, 0, 1925, 1085, 2.0, 0), (0, 0, 963, 543)),  # A half goes up.
            ((0, 0, 1920, 1080, 1.0, 1), (0, 0, 1080, 1920)),
            ((0, 0, 1920, 1080, 1.0, 2), (0, 0, 1920, 1080)),
            ((0, 0, 3840, 2160, 1.5, 3), (0, 0, 1440, 2560)),
            ((0, 0, 1920, 1080, 1.0, 6), (0, 0, 1920, 1080)),
            ((0, 0, 1920, 1080, 1.0, 7), (0, 0, 1080, 1920)),
        ]:
            with self.subTest(screen):
                self.assertEqual(places(state(screen)), [area])

    def test_a_desktop_in_physical_pixels_does_not_count_the_scale(self):
        screens = (0, 0, 3840, 2160, 2.0, 0), (3840, 0, 1920, 1080, 1.0, 1)
        self.assertEqual(
            places(state(*screens, layout=2)), [(0, 0, 3840, 2160), (3840, 0, 1080, 1920)]
        )

    def test_a_mode_that_mutter_does_not_list_leaves_the_size_open(self):
        serial, monitors, logical, about = state(
            (0, 0, 640, 400, 1.0, 0), (640, 0, 1920, 1080, 1.0, 0)
        )
        spec, (other, _), options = monitors[0]
        monitors[0] = spec, [other], options
        self.assertEqual(
            places((serial, monitors, logical, about)), [None, (640, 0, 1920, 1080)]
        )

    def test_single(self):
        tiles = arrange([(5, {"size": (1920, 1080)})])
        self.assertEqual(tiles[0].rect(), [0, 0, 1440, 810])
        self.assertEqual(locate(tiles, 900, 450), (5, 1200, 600))

    def test_a_scaled_monitor_counts_in_pixels_of_its_picture(self):
        tiles = arrange([
            (5, {"size": (1920, 1080), "position": (0, 0)}),
            (6, {"size": (1920, 1080), "position": (1920, 0)}),
        ])
        real = {5: (3840, 2160)}
        self.assertEqual(locate(tiles, 360, 202, real), (5, 1920, 1080))
        self.assertEqual(locate(tiles, 1080, 202, real), (6, 960, 540))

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
                tiles, [{"kind": "drag", "x": 1439, "y": 400, "x2": 600, "y2": 820}]
            )

    def test_a_drag_between_monitors_crosses_only_what_lies_between_them(self):
        tiles = arrange(
            [(n, {"size": (1920, 1080), "position": (1920 * n, 0)}) for n in range(3)]
        )

        def way(x, y, x2, y2):
            step = {"kind": "drag", "x": x, "y": y, "x2": x2, "y2": y2}
            check_targets(tiles, [step])
            points = route(tiles, step)
            self.assertEqual((len(points), points[0], points[-1]), (13, (x, y), (x2, y2)))
            found = [locate(tiles, *point) for point in points]
            return [(node, 1920 * node + left, top) for node, left, top in found]

        # The third monitor lies below the first in the video, but right of the second.
        across = way(1430, 200, 370, 606)
        self.assertEqual([node for node, *_ in across], [1] * 1 + [2] * 12)
        self.assertEqual([n for n, *_ in way(10, 200, 370, 606)], [0] * 5 + [1] * 5 + [2] * 3)
        steps = [b[1] - a[1] for a, b in zip(across, across[1:])]
        self.assertLess(max(steps) - min(steps), 1)
        # Within one monitor it is the straight way it always was.
        self.assertEqual([n for n, *_ in way(10, 20, 700, 300)], [0] * 13)

    def test_a_drag_over_a_gap_in_the_desktop_stays_on_the_monitors(self):
        tiles = arrange(
            [
                (0, {"size": (1920, 1080), "position": (0, 0)}),
                (1, {"size": (1280, 1024), "position": (1920, 1500)}),
            ]
        )
        first, second = tiles
        step = {"kind": "drag", "x": first.x + 5, "y": first.y + 5,
                "x2": second.x + 300, "y2": second.y + 300}
        check_targets(tiles, [step])

    def test_unknown_places_leave_the_straight_way(self):
        tiles = arrange([(n, {"size": (1920, 1080)}) for n in range(2)])
        step = {"kind": "drag", "x": 0, "y": 0, "x2": 1200, "y2": 240}
        self.assertEqual(route(tiles, step)[6], (600, 120))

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

import math
import os
import sys
import unittest

from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for p in (ROOT, os.path.join(ROOT, "third_party", "aicnc-studio", "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)

from integration.extrusion.feature_cam import (  # noqa: E402
    pocket_polygon_moves, circle_hole_moves, arm_gap_moves, open_end_trim_moves, deep_thin_slot_moves,
)

TOOL2 = {"diameter": 2.0, "feed_xy": 480, "feed_z": 110, "rpm": 10000, "tool_number": 1, "name": "D2"}
TOOL15 = {"diameter": 1.5, "feed_xy": 280, "feed_z": 70, "rpm": 10000, "tool_number": 3, "name": "D1.5"}


def swept_2d(moves, r):
    shapes = []
    for m in moves:
        if m.kind == "rapid":
            continue
        if math.hypot(m.x2 - m.x1, m.y2 - m.y1) < 1e-9:
            shapes.append(Point(m.x1, m.y1).buffer(r, quad_segs=10))
        else:
            shapes.append(LineString([(m.x1, m.y1), (m.x2, m.y2)]).buffer(r, quad_segs=10))
    return unary_union(shapes)


def assert_rapid_xy_safe(tc, moves):
    """Every G00 move that changes X or Y must happen at Z >= 0 (AICNC linter rule)."""
    cur_z = None
    for m in moves:
        if m.kind == "rapid" and (abs(m.x2 - m.x1) > 1e-6 or abs(m.y2 - m.y1) > 1e-6):
            tc.assertGreaterEqual(min(m.z1, m.z2), -0.1, msg="rapid XY below stock top")


class TestFeatureCam(unittest.TestCase):
    def test_pocket_polygon_rounded_square(self):
        poly = box(-0.25, -0.25, 0.25, 0.25).buffer(2.0, quad_segs=12)
        moves, stats = pocket_polygon_moves(poly, TOOL2, safe_z=6.0, approach_z=0.8, z_top=0.0, z_bottom=-1.0, step_down=0.5, step_over=0.8)
        self.assertGreater(len(moves), 20)
        self.assertAlmostEqual(min(min(m.z1, m.z2) for m in moves), -1.0, places=4)
        sw = swept_2d(moves, 1.0)
        self.assertGreater(sw.intersection(poly).area / poly.area, 0.995)
        self.assertLess(sw.difference(poly.buffer(0.05)).area, 0.02)
        assert_rapid_xy_safe(self, moves)

    def test_arm_gap_flat_walls_and_no_overcut(self):
        moves, stats = arm_gap_moves(100.0, 6.0, 5.195, 6.005, 2.0, safe_z=6.0, approach_z=-7.6, z_top=-8.5, z_bottom=-14.62, step_down=0.65, feed_xy=480, feed_z=110)
        self.assertEqual(stats["levels"], 10)
        sw = swept_2d(moves, 1.0)
        target = box(94.0, 5.195, 106.0, 6.005)
        self.assertGreater(target.intersection(sw).area / target.area, 0.999)
        # no cutting into the remaining arm material adjacent to the gap ends
        over = sw.intersection(box(60.0, 5.195, 140.0, 6.005)).difference(target.buffer(0.02)).area
        self.assertLess(over, 1e-6)
        self.assertAlmostEqual(sw.bounds[0], 94.0, places=2)
        self.assertAlmostEqual(sw.bounds[2], 106.0, places=2)
        assert_rapid_xy_safe(self, moves)
        # no XY rapid at negative Z (all rapids with XY changes happen at safe Z=6)
        cur = [(0.0, 0.0, 6.0)]
        for m in moves:
            if m.kind == "rapid" and (abs(m.x2 - m.x1) > 1e-6 or abs(m.y2 - m.y1) > 1e-6):
                self.assertGreaterEqual(m.z1, 5.99)

    def test_open_end_trim(self):
        moves, stats = open_end_trim_moves(1.0, 4.876, 5.195, 6.005, 2.0, safe_z=6.0, approach_z=-7.6, z_top=-8.5, z_bottom=-14.62, step_down=0.65, feed_xy=480, feed_z=110)
        sw = swept_2d(moves, 1.0)
        target = box(0.0, 5.195, 5.876, 6.005)
        self.assertGreater(target.intersection(sw).area / target.area, 0.99)
        self.assertLessEqual(sw.bounds[2], 5.876 + 1e-6)
        assert_rapid_xy_safe(self, moves)

    def test_circle_hole_moves(self):
        moves, stats = circle_hole_moves(50.0, 6.625, 8.0, 6.0, safe_z=6.0, approach_z=-13.8, z_top=-14.2, z_bottom=-15.7, step_down=0.5, feed_xy=900, feed_z=150)
        self.assertEqual(stats["levels"], 3)
        self.assertAlmostEqual(min(min(m.z1, m.z2) for m in moves), -15.7, places=4)
        sw = swept_2d(moves, 3.0)
        target = Point(50.0, 6.625).buffer(4.0, quad_segs=24)
        self.assertGreater(target.intersection(sw).area / target.area, 0.995)
        assert_rapid_xy_safe(self, moves)

    def test_deep_thin_slot(self):
        moves, stats = deep_thin_slot_moves(0.0, 11.6, 11.505, 13.170, 1.5, safe_z=6.0, approach_z=-3.4, z_top=-4.0, z_bottom=-14.1, step_down=0.35, feed_xy=280, feed_z=70)
        self.assertEqual(stats["levels"], 29)
        self.assertAlmostEqual(min(min(m.z1, m.z2) for m in moves), -14.1, places=4)
        sw = swept_2d(moves, 0.75)
        target = box(0.0, 11.505, 11.6, 13.170)
        coverage = target.intersection(sw).area / target.area
        self.assertGreater(coverage, 0.97)
        # no overcut below the finished floor line in Y (tool stays inside Y walls)
        self.assertGreaterEqual(sw.bounds[1], 11.505 - 1e-6)
        self.assertLessEqual(sw.bounds[3], 13.170 + 1e-6)
        # only one final retract; all rapid XY at safe Z
        assert_rapid_xy_safe(self, moves)
        rapids = [m for m in moves if m.kind == "rapid"]
        # zigzag is continuous: at most upward final retract plus any initial rapid moves
        self.assertTrue(all((abs(m.x2 - m.x1) < 1e-9 and abs(m.y2 - m.y1) < 1e-9) or m.z1 >= 0 for m in rapids))


if __name__ == "__main__":
    unittest.main(verbosity=2)

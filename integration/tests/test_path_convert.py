import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from integration.path_convert import (
    arc_center_from_r,
    commands_to_moves,
    gcode_to_moves,
    parse_gcode,
)


class TestPathConvert(unittest.TestCase):
    def test_linear_and_plunge(self):
        text = """
        %
        G17 G40 G49 G54 G90 G21
        G0 X0 Y0 Z10
        G1 Z-1.5 F200
        G1 X10 Y0 F800
        G1 X10 Y5
        G0 Z10
        M30
        %"""
        moves, warns = gcode_to_moves(text, default_feed=600, default_plunge_feed=200)
        self.assertEqual(warns, [])
        kinds = [m.kind for m in moves]
        self.assertEqual(kinds[0], "rapid")
        self.assertIn("plunge", kinds)
        cuts = [m for m in moves if m.kind == "cut"]
        self.assertEqual(len(cuts), 2)
        self.assertAlmostEqual(cuts[0].x2, 10.0)
        self.assertAlmostEqual(cuts[0].y2, 0.0)
        self.assertEqual(cuts[0].feed, 800)
        self.assertAlmostEqual(cuts[1].y2, 5.0)
        self.assertEqual(cuts[1].feed, 800)  # modal feed
        # plunge feed: F200 given on the plunge line
        plunge = next(m for m in moves if m.kind == "plunge")
        self.assertAlmostEqual(plunge.z2, -1.5)
        self.assertEqual(plunge.feed, 200)

    def test_arc_ijk(self):
        text = "G0 X0 Y0 Z5\nG1 Z-1 F200\nG3 X10 Y0 I5 J0 F500\nG2 X0 Y0 I-5 J0"
        moves, warns = gcode_to_moves(text)
        arcs = [m for m in moves if m.kind.startswith("arc")]
        self.assertEqual(len(arcs), 2)
        self.assertEqual(arcs[0].kind, "arc_ccw")
        self.assertAlmostEqual(arcs[0].i, 5.0)
        self.assertAlmostEqual(arcs[0].j, 0.0)
        self.assertAlmostEqual(arcs[0].z2, -1.0)
        self.assertEqual(arcs[0].feed, 500)
        self.assertEqual(arcs[1].kind, "arc_cw")

    def test_arc_r_minor_and_major(self):
        # CCW quarter arc from (0,0) to (5,5) radius 5 -> centre (0,5)
        c = arc_center_from_r(0, 0, 5, 5, 5, clockwise=False)
        self.assertIsNotNone(c)
        self.assertAlmostEqual(c[0], 0.0, places=6)
        self.assertAlmostEqual(c[1], 5.0, places=6)
        # CW quarter arc -> centre (5,0)
        c = arc_center_from_r(0, 0, 5, 5, 5, clockwise=True)
        self.assertAlmostEqual(c[0], 5.0, places=6)
        self.assertAlmostEqual(c[1], 0.0, places=6)
        # negative R selects the major arc -> opposite side of chord
        c2 = arc_center_from_r(0, 0, 5, 5, -5, clockwise=False)
        self.assertAlmostEqual(c2[0], 5.0, places=6)
        self.assertAlmostEqual(c2[1], 0.0, places=6)
        # too-long chord -> None
        self.assertIsNone(arc_center_from_r(0, 0, 20, 0, 5, clockwise=False))

    def test_gcode_r_arc(self):
        moves, warns = gcode_to_moves("G0 X0 Y0 Z0\nG3 X10 Y0 R5 F500")
        arc = [m for m in moves if m.kind == "arc_ccw"][0]
        self.assertAlmostEqual(arc.i, 5.0)
        self.assertAlmostEqual(arc.j, 0.0, places=5)
        self.assertEqual(arc.feed, 500)

    def test_canned_cycle_warns_and_skips(self):
        moves, warns = gcode_to_moves("G0 X0 Y0 Z5\nG98 G83 X0 Y0 Z-10 R2 Q2 F100\nG80")
        self.assertTrue(any("canned" in w for w in warns))
        self.assertEqual([m.kind for m in moves], ["rapid"])

    def test_commands_dict_form(self):
        cmds = [
            {"name": "G0", "params": {"X": 0, "Y": 0, "Z": 5}},
            {"name": "G1", "params": {"Z": -1, "F": 150}},
            {"name": "G1", "params": {"X": 20, "F": 900}},
            {"name": "G0", "params": {"Z": 5}},
        ]
        moves, warns = commands_to_moves(cmds)
        self.assertEqual(warns, [])
        self.assertEqual([m.kind for m in moves], ["rapid", "plunge", "cut", "rapid"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

import base64
import io
import json
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AICNC_BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, AICNC_BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

from integration.extrusion import profiles, sim  # noqa: E402
from integration.extrusion.engine import plan_extrusion_job  # noqa: E402


def load_example():
    with open(os.path.join(ROOT, "examples", "extrusion_4040_top_side.json"), encoding="utf-8") as f:
        return json.load(f)


def make_dxf_bytes():
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    # outer profile 30 x 20 with a rectangular notch on the right side
    pts = [(0, 0), (30, 0), (30, 8), (25, 8), (25, 12), (30, 12), (30, 20), (0, 20)]
    msp.add_lwpolyline(pts, close=True)
    msp.add_circle((15, 10), radius=4)
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")


class TestProfiles(unittest.TestCase):
    def test_presets_valid(self):
        for key in ("2020", "3030", "4040", "8080"):
            p = profiles.get_profile({"preset": key})
            self.assertEqual(p["source"], "preset")
            self.assertGreater(len(p["outer"]), 8)
            self.assertEqual(len(p["holes"]), 1)
            poly = profiles.profile_polygon(p)
            self.assertTrue(poly.is_valid, msg=key)
            self.assertGreater(poly.area, 0)
            size = float(key[:2])
            self.assertEqual(p["bbox"], [size, size])
        with self.assertRaises(ValueError):
            profiles.get_profile({"preset": "9999"})

    def test_custom_normalised(self):
        p = profiles.get_profile({
            "name": "custom",
            "outer": [[10, 5], [40, 5], [40, 25], [10, 25]],
            "holes": [[[20, 10], [30, 10], [30, 20], [20, 20]]],
        })
        self.assertEqual(p["source"], "custom")
        self.assertEqual(p["bbox"], [30.0, 20.0])
        self.assertEqual(len(p["holes"]), 1)
        self.assertEqual(min(x for x, y in p["outer"]), 0.0)
        self.assertEqual(min(y for x, y in p["outer"]), 0.0)
        poly = profiles.profile_polygon(p)
        self.assertTrue(poly.is_valid)
        # area = 30*20 - 10*10 = 500
        self.assertAlmostEqual(poly.area, 500.0, places=1)

    def test_dxf_extract(self):
        data = make_dxf_bytes()
        p = profiles.profile_from_dxf(data, "my_profile.dxf")
        self.assertEqual(p["source"], "dxf")
        self.assertEqual(p["name"], "my_profile")
        self.assertEqual(p["bbox"], [30.0, 20.0])
        self.assertEqual(len(p["holes"]), 1)
        poly = profiles.profile_polygon(p)
        self.assertTrue(poly.is_valid)
        # outer 600 minus notch 5*4=20 minus circle pi*16 ~= 50.27 -> ~529.7
        self.assertAlmostEqual(poly.area, 600 - 20 - 3.14159265 * 16, delta=2.0)
        with self.assertRaises(ValueError):
            profiles.profile_from_dxf(b"not a dxf", "bad.dxf")


class TestFrames(unittest.TestCase):
    def test_face_normals_become_local_z(self):
        L, W, H = 100.0, 40.0, 40.0
        for face, info in sim.FACE_DEFS.items():
            fr = sim.compute_frame(face, L, W, H)
            R = np.array(fr["rows"], dtype=float)
            n = np.array(info["normal"], dtype=float)
            np.testing.assert_allclose(R @ n, [0, 0, 1], atol=1e-9)
            self.assertAlmostEqual(float(np.linalg.det(R)), 1.0, places=9)
            ext = fr["extents"]
            self.assertGreater(ext["x"], 0); self.assertGreater(ext["y"], 0); self.assertGreater(ext["z"], 0)
            # local coords of every stock corner: X/Y >= 0, Z <= 0, top at 0
            import itertools
            for c in itertools.product([0.0, L], [0.0, W], [0.0, H]):
                p = R @ np.array(c, dtype=float) + np.array(fr["translation"])
                self.assertGreaterEqual(p[0], -1e-9); self.assertLessEqual(p[0], ext["x"] + 1e-9)
                self.assertGreaterEqual(p[1], -1e-9); self.assertLessEqual(p[1], ext["y"] + 1e-9)
                self.assertLessEqual(p[2], 1e-9); self.assertGreaterEqual(p[2], -ext["z"] - 1e-9)

    def test_rotation_axis_relations(self):
        top = sim.compute_frame("top", 100, 40, 40)
        spy = sim.compute_frame("side_pos_y", 100, 40, 40)
        sny = sim.compute_frame("side_neg_y", 100, 40, 40)
        # local Z of +Y setup = model +Y ; local Z of -Y setup = model -Y
        np.testing.assert_allclose(np.array(spy["rows"])[2], [0, 1, 0])
        np.testing.assert_allclose(np.array(sny["rows"])[2], [0, -1, 0])
        np.testing.assert_allclose(np.array(top["translation"]), [0, 0, -40])


class TestEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = load_example()
        cls.res = plan_extrusion_job(cls.job)

    def test_setups_and_gcode(self):
        r = self.res
        self.assertEqual(len(r["setups"]), 3)
        self.assertEqual([s["id"] for s in r["setups"]], ["S1", "S2", "S3"])
        self.assertEqual([s["face"] for s in r["setups"]], ["top", "side_pos_y", "side_neg_y"])
        for s in r["setups"]:
            p = s["plan"]
            self.assertTrue(p["can_export"], msg=(s["id"], [(c["id"], c["detail"]) for c in p["safety_checks"] if c["status"] == "error"]))
            self.assertFalse(any(c["status"] == "error" for c in p["safety_checks"]))
            self.assertTrue(p["gcode_files"])
            self.assertTrue(p["gcode_files"][0]["filename"].startswith(s["id"] + "_"))
            self.assertGreater(len(p["toolpath_segments"]), 50)
            self.assertTrue(any("装夹序" in x for x in p["setup_sheet"]["operator_reminders"]))
            # hole ops must map to helical_bore (not pocket_adaptive)
            types = {o["id"]: o["op_type"] for o in p["operations"]}
            if "top_hole" in types:
                self.assertEqual(types["top_hole"], "helical_bore")
        # side setups rotate the stock: local Y extent is the old Z height
        s2 = r["setups"][1]
        self.assertEqual(s2["extents"], {"x": 100.0, "y": 40.0, "z": 40.0})
        self.assertIn("+90", s2["rotation_desc"])

    def test_gcode_has_setup_local_coords(self):
        s2 = self.res["setups"][1]["plan"]
        g = s2["gcode_files"][0]["content"]
        self.assertIn("S2", s2["gcode_files"][0]["filename"])
        self.assertIn("G54", g)
        self.assertIn("S9000", g) if "S9000" in g else self.assertIn("S12000", g)
        # all coordinates in setup-local range: X within 0..100, Y within 0..40
        for line in g.splitlines():
            if line.startswith(("G00", "G01", "G02", "G03")):
                for tok in line.split():
                    if tok.startswith("X"):
                        self.assertLessEqual(float(tok[1:]), 100.01)
                        self.assertGreaterEqual(float(tok[1:]), -0.01)
                    if tok.startswith("Y"):
                        self.assertLessEqual(float(tok[1:]), 40.01)
                        self.assertGreaterEqual(float(tok[1:]), -0.01)

    def test_voxel_simulation_progress(self):
        r = self.res
        self.assertEqual(r["simulation"]["voxel_mm"], 1.5)
        self.assertGreater(r["simulation"]["initial_voxels"], r["simulation"]["final_voxels"])
        prev = None
        for s in r["setups"]:
            m = s["simulation"]
            occ = sim.unpack_occupancy(m["occupancy"], (m["nx"], m["ny"], m["nz"]))
            self.assertEqual(int(occ.sum()), m["filled"])
            self.assertLess(m["filled"], prev if prev is not None else r["simulation"]["initial_voxels"])
            prev = m["filled"]
            self.assertGreater(s["sim_stats"]["removed"], 100)
        # final stock equals last setup's remaining voxels count
        self.assertEqual(prev, r["simulation"]["final_voxels"])
        # Top hole at S1: (x=20,y=10), z=-5 -> must be empty in S1 local occupancy
        s1 = r["setups"][0]["simulation"]
        occ1 = sim.unpack_occupancy(s1["occupancy"], (s1["nx"], s1["ny"], s1["nz"]))
        r = s1["res"]
        ix = int(20.0 // r); iy = int(10.0 // r); iz = int((-5.0 + 40.0) // r)
        self.assertFalse(bool(occ1[ix, iy, iz]))
        # control voxel far from top features at depth -30 should still be solid (center of corner region)
        ix2 = int(50.0 // r); iy2 = int(8.0 // r); iz2 = int((-30.0 + 40.0) // r)
        self.assertTrue(bool(occ1[ix2, iy2, iz2]))


class TestExtrusionApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from fastapi.testclient import TestClient
            from app.main_integrated import app
        except Exception as exc:  # pragma: no cover
            raise unittest.SkipTest(str(exc))
        cls.client = TestClient(app)
        cls.job = load_example()

    def test_examples_endpoint(self):
        r = self.client.get("/api/extrusion/examples")
        self.assertEqual(r.status_code, 200)
        ex = r.json()["examples"]
        self.assertGreaterEqual(len(ex), 1)
        self.assertTrue(any(e["mode"] == "extrusion" and e["spec"]["profile"].get("preset") for e in ex))

    def test_plan_endpoint(self):
        r = self.client.post("/api/extrusion/plan", json={"job": self.job})
        self.assertEqual(r.status_code, 200, msg=r.text[:1000])
        d = r.json()
        self.assertEqual(len(d["setups"]), 3)
        self.assertIn("simulation", d)
        self.assertTrue(all(s["plan"]["can_export"] for s in d["setups"]))

    def test_plan_endpoint_error(self):
        bad = json.loads(json.dumps(self.job)); bad["profile"] = {"preset": "does-not-exist"}
        r = self.client.post("/api/extrusion/plan", json={"job": bad})
        self.assertEqual(r.status_code, 400)
        self.assertIn("unknown profile preset", r.json()["detail"])

    def test_dxf_upload_endpoint(self):
        dxf = make_dxf_bytes()
        r = self.client.post("/api/extrusion/profile-from-dxf", files={"file": ("custom.dxf", dxf, "application/dxf")})
        self.assertEqual(r.status_code, 200, msg=r.text[:800])
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertEqual(d["profile"]["bbox"], [30.0, 20.0])
        self.assertEqual(len(d["profile"]["holes"]), 1)
        r = self.client.post("/api/extrusion/profile-from-dxf", files={"file": ("bad.txt", b"abc", "text/plain")})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)

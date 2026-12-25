import importlib.util
import json
import os
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AICNC_BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, AICNC_BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

from integration.bridge import run_ocl_worker  # noqa: E402
from integration.service import build_hybrid_plan_response, build_plan_response  # noqa: E402

HAS_OCL = importlib.util.find_spec("opencamlib") is not None


def write_box_stl(path, x0, x1, y0, y1, z0, z1):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    with open(path, "wb") as f:
        f.write(b"integration test box".ljust(80, b"\0"))
        f.write(struct.pack("<I", len(faces)))
        for a, b, c in faces:
            f.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for idx in (a, b, c):
                f.write(struct.pack("<3f", *v[idx]))
            f.write(struct.pack("<H", 0))


def box_spec(stl_path, tool_number=2, strategy="parallel"):
    return {
        "cutter": {"type": "ball", "diameter": 6.0, "length": 30.0},
        "stl_path": stl_path,
        "strategy": strategy,
        "step_over": 2.0,
        "step_down": 1.0,
        "sampling": 1.0,
        "safe_z": 20.0,
        "operation": {
            "id": "ocl_surface", "order": 50, "op_type": "surface" if strategy == "parallel" else "waterline",
            "label": "OCL 测试精加工", "feature_name": "OCL 顶面",
            "tool_number": tool_number, "tool_name": "D6 球头刀", "tool_diameter": 6.0,
            "rpm": 9000, "feed_xy": 1500, "feed_z": 250,
        },
    }


def make_req():
    from app.models.schemas import FeatureItem, PartModel, PlanRequest

    part = PartModel(
        id="hybrid_box", name="混合引擎测试块", source="preset",
        length_x=40.0, width_y=30.0, thickness_z=5.0,
        stock_x=40.0, stock_y=30.0, stock_z=5.0, stock_top_allowance=0.0,
        material_id="al_6061", dimensions_verified=True,
        features=[FeatureItem(id="f_top", name="顶面飞面找平", type="top_face", x=20.0, y=15.0, length=40.0, width=30.0, depth=0.0)],
    )
    return PlanRequest(part=part, machine_id="mitsubishi_m70_manual", tool_change_mode="split_by_tool", tools=[])


@unittest.skipUnless(HAS_OCL, "opencamlib is not installed in this interpreter")
class TestOclBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ocl_test_")
        cls.stl = os.path.join(cls.tmp.name, "box.stl")
        write_box_stl(cls.stl, 0.0, 40.0, 0.0, 30.0, -5.0, 0.0)
        cls.result = run_ocl_worker(box_spec(cls.stl), timeout=120)
        cls.req = make_req()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_worker_ok_and_flat_surface_z(self):
        r = self.result
        self.assertTrue(r.ok, msg=r.error + str(r.meta))
        self.assertEqual(len(r.operations), 1)
        op = r.operations[0]
        self.assertEqual(op.op_type, "surface")
        cuts = [m for m in op.moves if m.kind != "rapid"]
        self.assertGreater(len(cuts), 100)
        zs = [m.z2 for m in cuts]
        self.assertAlmostEqual(min(zs), 0.0, places=3)
        self.assertAlmostEqual(max(zs), 0.0, places=3)
        self.assertGreater(op.estimated_seconds(), 0.0)

    def test_external_only_plan_response(self):
        resp = build_plan_response(self.req, self.result)
        self.assertEqual(len(resp.operations), 1)
        self.assertEqual(resp.operations[0].op_type, "surface_finish")
        self.assertTrue(resp.can_export)
        self.assertTrue(resp.gcode_files)
        self.assertEqual(resp.operations[0].tool_number, 2)
        self.assertIn("T02", resp.gcode_files[0].filename)
        self.assertTrue(any(s.status == "ok" and "刀路来源" in s.title for s in resp.safety_checks))
        self.assertFalse(any(s.status == "error" for s in resp.safety_checks), msg=[(s.id, s.detail) for s in resp.safety_checks if s.status == "error"])
        content = resp.gcode_files[0].content
        self.assertIn("S9000 M03", content)
        self.assertIn("G01", content)

    def test_hybrid_merges_native_and_external(self):
        resp = build_hybrid_plan_response(self.req, self.result)
        ids = [o.id for o in resp.operations]
        self.assertTrue(any(i.startswith("ext_ocl_surface") for i in ids), msg=ids)
        self.assertTrue(any(not i.startswith("ext_") for i in ids), msg=ids)
        self.assertTrue(resp.gcode_files)
        self.assertTrue(resp.can_export)
        self.assertFalse(any(s.status == "error" for s in resp.safety_checks), msg=[(s.id, s.detail) for s in resp.safety_checks if s.status == "error"])

    def test_hybrid_remaps_conflicting_tool_number(self):
        # T1 collides with the native D50 face mill, but has a different diameter -> must be remapped.
        res = run_ocl_worker(box_spec(self.stl, tool_number=1), timeout=120)
        self.assertTrue(res.ok, msg=res.error)
        resp = build_hybrid_plan_response(self.req, res)
        ext = [o for o in resp.operations if o.id.startswith("ext_")]
        self.assertEqual(len(ext), 1)
        self.assertNotEqual(ext[0].tool_number, 1)
        self.assertEqual(ext[0].tool_diameter, 6.0)
        ext_segs = [s for s in resp.toolpath_segments if s.op_id == ext[0].id]
        self.assertTrue(ext_segs)
        self.assertTrue(all(s.tool_number == ext[0].tool_number for s in ext_segs))

    def test_waterline_strategy_runs(self):
        res = run_ocl_worker(box_spec(self.stl, strategy="waterline"), timeout=120)
        self.assertTrue(res.ok, msg=res.error + str(res.meta))
        op = res.operations[0]
        self.assertEqual(op.op_type, "waterline")
        self.assertTrue(op.moves)

    def test_bad_spec_fails_cleanly(self):
        res = run_ocl_worker({"strategy": "parallel"}, timeout=60)
        self.assertFalse(res.ok)
        self.assertTrue(res.error)


if __name__ == "__main__":
    unittest.main(verbosity=2)

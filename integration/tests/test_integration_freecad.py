import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AICNC_BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, AICNC_BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

from integration.bridge import find_freecad_cmd, run_freecad_worker  # noqa: E402
from integration.service import build_hybrid_plan_response, build_plan_response  # noqa: E402

HAS_FREECAD = find_freecad_cmd() is not None
STEP = os.path.join(ROOT, "examples", "aluminum_plate_6061.step")


def load_example(name: str) -> dict:
    with open(os.path.join(ROOT, "examples", name), encoding="utf-8") as f:
        return json.load(f)


def make_req(features=None, dims=(80.0, 60.0, 20.0), stock=(84.0, 64.0, 21.0)):
    from app.models.schemas import PartModel, PlanRequest

    part = PartModel(
        id="al_plate_6061", name="6061 铝板测试件 80x60x20", source="preset",
        length_x=dims[0], width_y=dims[1], thickness_z=dims[2],
        stock_x=stock[0], stock_y=stock[1], stock_z=stock[2], stock_top_allowance=1.0,
        material_id="al_6061", dimensions_verified=True, features=features or [],
    )
    return PlanRequest(part=part, machine_id="mitsubishi_m70_manual", tool_change_mode="split_by_tool", tools=[])


@unittest.skipUnless(HAS_FREECAD, "FreeCADCmd not available (set CNC_FREECAD_CMD or install FreeCAD 26.3)")
class TestFreeCADBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = run_freecad_worker(load_example("freecad_profile_6061.json"), timeout=300)

    def test_probe_lists_faces(self):
        res = run_freecad_worker({"action": "probe", "model": {"path": STEP}}, timeout=180)
        self.assertTrue(res.ok, msg=res.error + str(res.meta.get("stderr_tail", "")))
        probe = res.meta["probe"]
        self.assertTrue(probe["faces"])
        self.assertTrue(probe["top_face"])
        self.assertTrue(any(f["normal"][2] > 0.9 for f in probe["faces"]))

    def test_profile_worker_toolpath(self):
        r = self.profile
        self.assertTrue(r.ok, msg=r.error + str(r.warnings))
        self.assertEqual(len(r.operations), 1)
        op = r.operations[0]
        self.assertEqual(op.op_type, "profile")
        kinds = {m.kind for m in op.moves}
        self.assertIn("rapid", kinds)
        self.assertIn("plunge", kinds)
        self.assertTrue(any(k.startswith("arc") for k in kinds) or "cut" in kinds)
        zs = [m.z2 for m in op.moves if m.kind != "rapid"]
        self.assertAlmostEqual(min(zs), -20.0, places=3)
        feeds = {m.feed for m in op.moves if m.feed}
        self.assertIn(1200, feeds)
        self.assertIn("fanuc", r.gcode_by_post)
        fanuc = r.gcode_by_post["fanuc"]
        self.assertIn("G21", fanuc)
        self.assertIn("M6 T1", fanuc)
        # FreeCAD Path F is mm/s internally; the exported post must still be mm/min (1200 not 72000)
        self.assertTrue(("F1200" in fanuc) or ("F1200." in fanuc), msg=fanuc[:800])

    def test_external_profile_plan_response(self):
        resp = build_plan_response(make_req(), self.profile)
        self.assertEqual(len(resp.operations), 1)
        self.assertEqual(resp.operations[0].op_type, "contour_finish")
        self.assertTrue(resp.can_export)
        self.assertTrue(resp.gcode_files)
        content = resp.gcode_files[0].content
        self.assertIn("F1200", content)
        self.assertIn("F250", content)
        self.assertFalse(any(s.status == "error" for s in resp.safety_checks), msg=[(s.id, s.detail) for s in resp.safety_checks if s.status == "error"])

    def test_hybrid_merges_native_and_freecad(self):
        resp = build_hybrid_plan_response(make_req(), self.profile)
        ids = [o.id for o in resp.operations]
        self.assertTrue(any(i.startswith("ext_fc_profile") for i in ids), msg=ids)
        self.assertTrue(any(not i.startswith("ext_") for i in ids), msg=ids)
        self.assertTrue(resp.can_export)
        self.assertTrue(resp.gcode_files)

    def test_adaptive_and_pocket_worker(self):
        # Both ops run on Face45 (pocket floor of the shipped sample STEP).
        res = run_freecad_worker(load_example("freecad_adaptive_pocket_6061.json"), timeout=300)
        self.assertTrue(res.ok, msg=res.error + str(res.warnings))
        self.assertEqual({o.op_type for o in res.operations}, {"adaptive", "pocket"})
        for op in res.operations:
            self.assertTrue(op.moves, msg=op.id)
            zs = [m.z2 for m in op.moves if m.kind != "rapid"]
            self.assertAlmostEqual(min(zs), -8.0, places=2, msg=op.id)
        self.assertLessEqual(len(res.operations[0].moves), 30000)  # sanity: adaptive output is dense but bounded

    def test_bad_model_fails_cleanly(self):
        res = run_freecad_worker({"model": {"path": "no_such_file.step"}, "tools": [], "operations": []}, timeout=60)
        self.assertFalse(res.ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)

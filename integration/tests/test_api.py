import importlib.util
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AICNC_BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, AICNC_BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

HAS_OCL = importlib.util.find_spec("opencamlib") is not None
HAS_TESTCLIENT = importlib.util.find_spec("fastapi") is not None and importlib.util.find_spec("httpx") is not None


@unittest.skipUnless(HAS_OCL and HAS_TESTCLIENT, "fastapi/httpx/opencamlib required")
class TestIntegratedApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from app.main_integrated import app

        cls.client = TestClient(app)
        with open(os.path.join(ROOT, "examples", "ocl_parallel_6061.json"), encoding="utf-8") as f:
            cls.ocl_spec = json.load(f)
        cls.plan_request = {
            "part": {
                "id": "sample", "name": "6061 测试件", "source": "preset",
                "length_x": 60.0, "width_y": 40.0, "thickness_z": 12.0,
                "stock_x": 60.0, "stock_y": 40.0, "stock_z": 12.0, "stock_top_allowance": 0.0,
                "material_id": "al_6061", "dimensions_verified": True, "features": [],
            },
            "machine_id": "mitsubishi_m70_manual",
            "tool_change_mode": "split_by_tool",
            "tools": [],
        }

    def test_engines_endpoint(self):
        r = self.client.get("/api/integration/engines")
        self.assertEqual(r.status_code, 200)
        engines = r.json()["engines"]
        self.assertTrue(engines["builtin"]["available"])
        self.assertIn("freecad", engines)
        self.assertIn("opencamlib", engines)
        self.assertIn("hybrid", engines)

    def test_external_plan_endpoint(self):
        body = {"engine": "opencamlib", "spec": self.ocl_spec, "plan_request": self.plan_request}
        r = self.client.post("/api/integration/plan", json=body)
        self.assertEqual(r.status_code, 200, msg=r.text[:1500])
        d = r.json()
        self.assertEqual(d["operations"][0]["op_type"], "surface_finish")
        self.assertTrue(d["gcode_files"])
        self.assertTrue(d["can_export"])
        self.assertTrue(any("刀路来源" in s["title"] for s in d["safety_checks"]))

    def test_hybrid_plan_endpoint(self):
        req = json.loads(json.dumps(self.plan_request))
        req["part"]["features"] = [{
            "id": "f_top", "name": "顶面飞面找平", "type": "top_face",
            "x": 30.0, "y": 20.0, "length": 60.0, "width": 40.0, "depth": 0.0,
        }]
        body = {"external_engine": "opencamlib", "spec": self.ocl_spec, "plan_request": req}
        r = self.client.post("/api/integration/hybrid/plan", json=body)
        self.assertEqual(r.status_code, 200, msg=r.text[:1500])
        d = r.json()
        ids = [o["id"] for o in d["operations"]]
        self.assertTrue(any(i.startswith("ext_") for i in ids))
        self.assertTrue(any(not i.startswith("ext_") for i in ids))
        self.assertTrue(d["can_export"])
        self.assertGreaterEqual(len(d["gcode_files"]), 2)

    def test_unknown_engine_rejected(self):
        body = {"engine": "nope", "spec": {}, "plan_request": self.plan_request}
        r = self.client.post("/api/integration/plan", json=body)
        self.assertIn(r.status_code, (400, 422))


if __name__ == "__main__":
    unittest.main(verbosity=2)

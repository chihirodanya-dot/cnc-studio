import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AICNC_BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, AICNC_BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    import httpx  # noqa: F401
    from fastapi.testclient import TestClient  # noqa: F401
    HAS_CLIENT = True
except Exception:  # pragma: no cover
    HAS_CLIENT = False

try:
    import opencamlib  # noqa: F401
    HAS_OCL = True
except Exception:  # pragma: no cover
    HAS_OCL = False


@unittest.skipUnless(HAS_CLIENT, "fastapi/httpx TestClient required")
class TestConsoleApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from app.main_integrated import app

        cls.client = TestClient(app)
        r = cls.client.get("/api/integration/examples")
        cls.examples = r.json()["examples"] if r.status_code == 200 else []
        cls.by_id = {e["id"]: e for e in cls.examples}

    def test_console_pages(self):
        r = self.client.get("/console")
        self.assertEqual(r.status_code, 200)
        self.assertIn("CNC 集成终端", r.text)
        self.assertIn("/console/app.js", r.text)
        r = self.client.get("/console/app.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("async function runPlan", r.text)
        r = self.client.get("/console/styles.css")
        self.assertEqual(r.status_code, 200)
        self.assertIn("--teal", r.text)
        # 3D preview assets (vendored three.js r149 + MIT license) are served locally for offline use
        r = self.client.get("/console/vendor/three.min.js")
        self.assertEqual(r.status_code, 200)
        self.assertGreater(len(r.content), 100000)
        r = self.client.get("/console/vendor/THREE-LICENSE.txt")
        self.assertEqual(r.status_code, 200)
        self.assertIn("MIT", r.text)
        # unknown vendor asset must not leak other files
        r = self.client.get("/console/vendor/..%2Fapp.js")
        self.assertEqual(r.status_code, 404)
        r = self.client.get("/", follow_redirects=False)
        self.assertIn(r.status_code, (307, 302, 301))
        self.assertEqual(r.headers.get("location"), "/console")

    def test_examples_endpoint(self):
        self.assertEqual(len(self.examples), 7)
        ids = set(self.by_id)
        for expected in ("ocl_parallel", "ocl_waterline", "freecad_profile",
                         "freecad_adaptive_pocket", "hybrid_ocl", "hybrid_freecad", "builtin"):
            self.assertIn(expected, ids)
        for e in self.examples:
            self.assertTrue(e["title"])
            self.assertTrue(e["mode"])
            self.assertIn("plan_request", e)
            if e["mode"] != "builtin":
                self.assertIsInstance(e["spec"], dict)
                self.assertIn("plan_request", e)

    def test_builtin_example_runs(self):
        e = self.by_id["builtin"]
        r = self.client.post("/api/plan", json=e["plan_request"])
        self.assertEqual(r.status_code, 200, msg=r.text[:1200])
        d = r.json()
        self.assertTrue(d["can_export"], msg=[(s["id"], s["detail"]) for s in d["safety_checks"] if s["status"] == "error"])
        self.assertTrue(d["gcode_files"])
        self.assertGreater(len(d["operations"]), 0)

    @unittest.skipUnless(HAS_OCL, "opencamlib required")
    def test_ocl_examples_run(self):
        for cid in ("ocl_parallel", "ocl_waterline"):
            e = self.by_id[cid]
            body = {"engine": "opencamlib", "spec": e["spec"], "plan_request": e["plan_request"]}
            r = self.client.post("/api/integration/plan", json=body)
            self.assertEqual(r.status_code, 200, msg=f"{cid}: {r.text[:1200]}")
            d = r.json()
            self.assertTrue(d["can_export"], msg=(cid, [(s["id"], s["detail"]) for s in d["safety_checks"] if s["status"] == "error"]))
            self.assertTrue(d["gcode_files"])
            self.assertGreater(len(d["toolpath_segments"]), 100)

    def test_freecad_example_runs(self):
        if not self.by_id["freecad_profile"]:
            self.skipTest("no examples")
        from integration.bridge import find_freecad_cmd
        if not find_freecad_cmd():
            self.skipTest("FreeCADCmd not available")
        e = self.by_id["freecad_profile"]
        body = {"engine": "freecad", "spec": e["spec"], "plan_request": e["plan_request"]}
        r = self.client.post("/api/integration/plan", json=body)
        self.assertEqual(r.status_code, 200, msg=r.text[:1200])
        d = r.json()
        self.assertTrue(d["can_export"], msg=[(s["id"], s["detail"]) for s in d["safety_checks"] if s["status"] == "error"])
        self.assertTrue(d["gcode_files"])

    def test_hybrid_examples_run(self):
        from integration.bridge import find_freecad_cmd
        if not find_freecad_cmd():
            self.skipTest("FreeCADCmd not available")
        # hybrid_ocl needs opencamlib, hybrid_freecad needs FreeCAD
        for cid, need_ocl in (("hybrid_ocl", True), ("hybrid_freecad", False)):
            if need_ocl and not HAS_OCL:
                continue
            e = self.by_id[cid]
            ext = "opencamlib" if cid == "hybrid_ocl" else "freecad"
            body = {"external_engine": ext, "spec": e["spec"], "plan_request": e["plan_request"]}
            r = self.client.post("/api/integration/hybrid/plan", json=body)
            self.assertEqual(r.status_code, 200, msg=f"{cid}: {r.text[:1500]}")
            d = r.json()
            ids = [o["id"] for o in d["operations"]]
            self.assertTrue(any(i.startswith("ext_") for i in ids), msg=ids)
            self.assertTrue(any(not i.startswith("ext_") for i in ids), msg=ids)
            self.assertTrue(d["can_export"], msg=[(s["id"], s["detail"]) for s in d["safety_checks"] if s["status"] == "error"])
            self.assertGreaterEqual(len(d["gcode_files"]), 2)

    def test_upload_and_probe(self):
        from integration.bridge import find_freecad_cmd
        step_path = os.path.join(ROOT, "examples", "aluminum_plate_6061.step")
        with open(step_path, "rb") as f:
            data = f.read()
        r = self.client.post("/api/integration/upload", files={"file": ("demo_plate.step", data, "application/step")})
        self.assertEqual(r.status_code, 200, msg=r.text[:600])
        up = r.json()
        self.assertTrue(up["ok"])
        self.assertEqual(up["kind"], "step")
        self.assertTrue(os.path.exists(up["stored_path"]))
        try:
            self.assertIn("_demo_plate", os.path.basename(up["stored_path"]))
            if find_freecad_cmd():
                r = self.client.post("/api/integration/probe", json={"model_path": up["stored_path"]})
                self.assertEqual(r.status_code, 200, msg=r.text[:800])
                p = r.json()
                self.assertTrue(p["ok"])
                self.assertTrue(p["probe"]["faces"])
                self.assertTrue(p["probe"]["top_face"])
            # wrong extension rejected
            r = self.client.post("/api/integration/upload", files={"file": ("bad.txt", b"abc", "text/plain")})
            self.assertEqual(r.status_code, 400)
        finally:
            try:
                os.remove(up["stored_path"])
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for p in (ROOT, os.path.join(ROOT, "third_party", "aicnc-studio", "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)


class TestAutocamApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from fastapi.testclient import TestClient
            from app.main_integrated import app
        except Exception as exc:  # pragma: no cover
            raise unittest.SkipTest(str(exc))
        cls.client = TestClient(app)

    def test_examples(self):
        r = self.client.get("/api/autocam/examples")
        self.assertEqual(r.status_code, 200)
        ex = r.json()["examples"]
        self.assertEqual(len(ex), 1)
        e = ex[0]
        self.assertEqual(e["id"], "autocam_lower_aluminum")
        self.assertEqual(e["mode"], "autocam")
        self.assertEqual(e["spec"]["case_id"], "lower_aluminum")
        self.assertIn("S1", e["spec"]["programs"])
        self.assertIn("S2", e["spec"]["programs"])
        self.assertIn("同一把 M3", e["spec"]["processing_sequence"])
        self.assertIn("不用清边", e["spec"]["processing_sequence"])
        self.assertEqual(len(e["spec"]["tools"]), 1)
        self.assertEqual(e["spec"]["tools"][0]["T"], 3)
        self.assertEqual(e["spec"]["tools"][0]["diameter"], 3.0)

    def test_case_detail(self):
        r = self.client.get("/api/autocam/cases/lower_aluminum")
        self.assertEqual(r.status_code, 200, msg=r.text[:400])
        d = r.json()
        self.assertIn("下铝件", d["project"])
        # sequence: finish the whole top face S1 first, then flip and finish S2
        self.assertEqual([s["id"] for s in d["setups"]], ["S1", "S2"])
        self.assertEqual([s["program_no"] for s in d["setups"]], ["O1001", "O1002"])
        self.assertEqual([s["program_file"] for s in d["setups"]], ["S1_M80_ATC_ALL_OPS.nc", "S2_M80_ATC_ALL_OPS.nc"])
        self.assertNotIn("pending_setups", d)
        self.assertIn("先干完一面再干另一面", d["sequence_note"])
        self.assertIn("同一把 M3", d["sequence_note"])
        self.assertIn("不用清边", d["sequence_note"])
        self.assertEqual([o["id"] for o in d["setups"][0]["plan"]["operations"]],
                         ["s1_left_cap_notch_and_setback", "s1_left_square_window", "s1_right_square_window"])
        self.assertEqual(len(d["setups"][1]["plan"]["operations"]), 20)
        for s in d["setups"]:
            p = s["plan"]
            self.assertTrue(p["can_export"])
            self.assertGreater(len(p["toolpath_segments"]), 400)
            self.assertTrue(any(g["filename"].startswith(s["id"] + "_") for g in p["gcode_files"]))
            self.assertFalse(any(c["status"] == "error" for c in p["safety_checks"]))
            self.assertEqual(set(seg["tool_number"] for seg in p["toolpath_segments"]), {3})
            self.assertEqual(p.get("tool_changes_count", 0), 0)
            self.assertGreater(s["model_mesh"]["triangles"], 1000)
            self.assertEqual(len(s["model_mesh"]["positions"]), s["model_mesh"]["triangles"] * 9)
            self.assertEqual(s["model_mesh"]["setup"], s["id"])
        self.assertLess(d["setups"][0]["estimated_min"], 1.5)
        self.assertLess(d["setups"][1]["estimated_min"], 10.0)
        self.assertEqual(len(d["setups"][0]["plan"]["gcode_files"][0]["content"].splitlines()), d["setups"][0]["plan"]["gcode_files"][0]["line_count"])
        self.assertEqual(d["setups"][0]["extents"]["x"], 806.9923)
        self.assertEqual(d["setups"][1]["extents"]["y"], 13.67)
        self.assertEqual(d["setups"][1]["extents"]["z"], 40.70)
        v = d["validation"]
        self.assertAlmostEqual(v["removed_volume_cm3"], 1.4396, places=3)
        self.assertEqual(v["removed_solid_count"], 19)
        self.assertEqual(len(d["tools"]), 1)
        self.assertEqual(d["tools"][0]["tool_number"], 3)
        self.assertEqual(d["tools"][0]["diameter"], 3.0)
        self.assertEqual(v["tool_count"], 1)
        self.assertEqual(v["tools_used"], [3])
        self.assertEqual(v["tool_changes"], 0)
        self.assertEqual(v["s1_coverage_pct"], 71.3)
        self.assertTrue(v["s2_foot_relief_skipped"])

    def test_unknown_case(self):
        r = self.client.get("/api/autocam/cases/nope")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)

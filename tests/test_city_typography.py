from pathlib import Path
import tempfile
import unittest

import numpy as np
from fontTools.ttLib import TTFont

from tools.city_building_details import run as detail_city
from tools.city_design import run as design_city
from tools.city_finish import gltf_triangles, run as finish_city
from tools.city_intersections import run as intersections_city
from tools.city_package import digest, validate
from tools.city_typography import available_board_widths, run
from tools.city_wayfinding import run as sign_city
from tools.reconstruct import ROOT, read_json, write_json
from tools.sign_lettering import FONT_PATH, text_faces, text_width, unit_glyph


class TypographyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        plan = read_json(ROOT/"examples/civic_parking_plan.json")
        plan["buildings"].append(dict(building_id="demo/building/west", style="heritage_shopfront"))
        plan["streets"] = read_json(ROOT/"examples/design_plan.json")["streets"]
        write_json(cls.folder/"design.json", plan)
        design_city(ROOT/"examples/demo_city/city.json", cls.folder/"design.json", cls.folder/"designed", True)
        finish_city(cls.folder/"designed/city.json", cls.folder/"finished", acknowledge=True)
        sign_city(cls.folder/"finished/city.json", ROOT/"examples/wayfinding_plan.json", cls.folder/"signs")
        detail_city(cls.folder/"signs/city.json", cls.folder/"details", True)
        controls = read_json(ROOT/"examples/intersection_plan.json")
        controls["junctions"][0].update(control="minor_stop", stop_road_ids=["demo/road/east_west/line/0"])
        write_json(cls.folder/"controls.json", controls)
        cls.source = cls.folder/"controls"
        intersections_city(cls.folder/"details/city.json", cls.folder/"controls.json", cls.source)
        cls.before = validate(cls.source/"city.json")
        cls.output = cls.folder/"typography"
        cls.report = run(cls.source/"city.json", cls.output)
        cls.after = validate(cls.output/"city.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_real_bundled_font_has_proportional_not_monospaced_widths(self):
        with TTFont(FONT_PATH) as font:
            self.assertIn("Barlow", font["name"].getDebugName(1))
        self.assertGreater(text_width("WWW", .18), text_width("III", .18)*2)
        self.assertTrue(unit_glyph("O").interiors)
        self.assertGreater(len(unit_glyph("S").exterior.coords), 20)

    def test_text_fits_board_without_distorting_font_proportions(self):
        faces = text_faces("N VIRGINIA ST", .18, 3, .039, maximum_width=.75)
        points = np.asarray([p for face in faces for p in face])
        self.assertLessEqual(np.ptp(points[:, 0]), .750001)
        self.assertAlmostEqual(float(points[:, 0].min()), -float(points[:, 0].max()), places=6)
        self.assertLess(np.ptp(points[:, 1]), .18)
        for height in (0, -1, float("nan"), True):
            with self.assertRaises(ValueError):
                text_faces("TEST", height, 0, 0)

    def test_all_inherited_assets_and_non_sign_state_remain_unchanged(self):
        for relative, sha in self.before["files"].items():
            self.assertEqual(digest(self.source/relative), sha)
            self.assertEqual(digest(self.output/relative), sha)
        self.assertEqual(self.before["visual_overrides"], self.after["visual_overrides"])
        self.assertEqual(self.before["presentation"], self.after["presentation"])
        self.assertEqual(self.before["map"], self.after["map"])
        self.assertFalse(self.report["sign_positions_changed"])
        self.assertFalse(self.report["sign_boards_changed"])
        self.assertFalse(self.report["collision_changed"])

    def test_only_letter_primitives_change_and_layer_placement_is_preserved(self):
        targets = {j["source"]: j for j in self.report["jobs"]}
        self.assertTrue(targets)
        for before, after in zip(self.before["visual_layers"], self.after["visual_layers"]):
            for key, value in before.items():
                if key not in ("scene", "attribution"):
                    self.assertEqual(after[key], value)
            if before["scene"] not in targets:
                self.assertEqual(before, after)
        for job in targets.values():
            old = read_json(self.source/job["source"])
            for node in old["nodes"]:
                role = node.get("name")
                if "mesh" in node and role != job["role"]:
                    np.testing.assert_array_equal(gltf_triangles(self.source/job["source"], role),
                                                  gltf_triangles(self.output/job["target"], role))

    def test_all_three_lettering_types_are_updated_and_credited(self):
        roles = {j["role"] for j in self.report["jobs"]}
        self.assertTrue({"Wayfinding_letter", "Traffic_letter", "Detail_0_89_0_84_0_69"} <= roles)
        self.assertIn("STOP", self.report["labels"])
        self.assertIn("MARKET", self.report["labels"])
        self.assertTrue((self.output/"typography/OFL.txt").is_file())
        self.assertEqual(self.report["font_sha256"], digest(FONT_PATH))
        for key in ("wayfinding", "intersections", "building_details"):
            self.assertTrue(self.after[key].startswith("typography/"))

    def test_board_measurements_use_real_geometry_and_updated_reports_point_to_active_assets(self):
        before = read_json(self.source/self.before["wayfinding"])
        after = read_json(self.output/self.after["wayfinding"])
        for old, new in zip(before["instances"], after["instances"]):
            widths = available_board_widths(self.source/old["scene"], old)
            self.assertTrue(all(v > 0 for v in widths.values()))
            self.assertIn(new["scene"], self.after["files"])
            self.assertEqual(old["position"], new["position"])

    def test_repeat_and_existing_outputs_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source/"city.json", self.output)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output/"city.json", self.folder/"repeat")
        with self.assertRaisesRegex(ValueError, "separate"):
            run(self.source/"city.json", self.source/"nested")
        self.assertFalse((self.folder/"repeat").exists())


if __name__ == "__main__":
    unittest.main()

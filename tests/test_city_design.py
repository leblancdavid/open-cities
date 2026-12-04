import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import LineString, Polygon

from tools.city_design import road_faces, road_front, run, street_design
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import build, validate_config


class CityDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.source = ROOT / "examples/demo_city/city.json"
        cls.map = read_json(cls.source.parent / "map.json")
        cls.plan = cls.folder / "plan.json"
        write_json(cls.plan, dict(schema_version=1,
            buildings=[dict(building_id=cls.map["buildings"][0]["id"], style="brick_retail")],
            streets=dict(road_ids=[r["id"] for r in cls.map["roads"]])))
        cls.output = cls.folder / "designed"
        cls.report = run(cls.source, cls.plan, cls.output, True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_source_and_existing_base_assets_remain_byte_identical(self):
        source = read_json(self.source)
        result = validate(self.output / "city.json")
        for key in ("map", "scene"):
            self.assertEqual(digest(self.source.parent / source[key]), digest(self.output / result[key]))
        self.assertFalse(self.report["collision_changed"])
        self.assertFalse(self.report["network_used"])
        self.assertFalse(self.report["inference_ran"])

    def test_generated_content_and_plan_stay_in_the_output_package(self):
        data = validate(self.output / "city.json")
        self.assertEqual(len(data["visual_overrides"]), 2)
        self.assertIn("design/plan.json", data["files"])
        self.assertIn("design/report.json", data["files"])
        self.assertFalse((self.output / "game").exists())
        self.assertFalse(data["redistribution_approved"])
        self.assertEqual(self.report["buildings"][0]["kind"], "SYNTHETIC_CITY_BUILDING_DESIGN_FIXTURE")

    def test_shell_quality_and_source_footprint_preserved(self):
        report = self.report["buildings"][0]
        quality = report["quality"]
        self.assertEqual(quality["connected_components"], 1)
        self.assertEqual(quality["boundary_edges"], 0)
        self.assertEqual(quality["nonmanifold_edges"], 0)
        self.assertEqual(quality["euler_characteristic"], 2)
        restored = np.asarray(report["base_footprint_local"])+report["source_center_xz"]
        np.testing.assert_allclose(restored, np.asarray(self.map["buildings"][0]["footprint"])[:, [0, 2]], atol=1e-6)

    def test_street_paving_does_not_cover_roads_buildings_or_water(self):
        report = self.report["streets"]
        for key in ("sidewalk_overlap_with_roads_m2", "sidewalk_overlap_with_buildings_m2", "sidewalk_overlap_with_water_m2"):
            self.assertLess(report[key], 1e-7)
        self.assertGreater(report["areas_m2"]["sidewalk"], 10)
        self.assertFalse(report["collision_changed"])

    def test_existing_road_face_positions_preserved_in_street_asset(self):
        data = copy.deepcopy(self.map)
        data["road_collision_faces"] = [[[0, 0.025, 0], [0, 0.025, 1], [1, 0.025, 0]]]
        faces = road_faces(data)
        self.assertEqual(faces, data["road_collision_faces"])
        surfaces, _ = street_design(data, [r["id"] for r in data["roads"]])
        self.assertEqual(surfaces[0][1], faces[0])

    def test_named_style_profiles_are_bounded_and_deterministic(self):
        base = read_json(ROOT / "config/regularized_building.json")
        styles = read_json(ROOT / "config/architecture_styles.json")["styles"]
        building = copy.deepcopy(self.map["buildings"][1])
        building["height_m"] = 21
        building["properties"]["building:levels"] = "7"
        first = build(building, {**base, **styles["modern_office"]})
        second = build(building, {**base, **styles["modern_office"]})
        np.testing.assert_array_equal(first[0], second[0])
        np.testing.assert_array_equal(first[1], second[1])
        self.assertEqual(first[3]["levels"], 7)
        self.assertEqual(first[3]["quality"]["boundary_edges"], 0)
        for style in styles.values():
            validate_config({**base, **style})

    def test_road_front_follows_geometry_not_north_facing_guess(self):
        building = dict(footprint=[[0, 0, 0], [12, 0, 0], [12, 0, 10], [0, 0, 10]])
        road = dict(centerline=[[20, 0.025, -20], [20, 0.025, 30]])
        self.assertEqual(road_front(building, [road]), 1)

    def test_elevated_approaches_are_not_given_flat_sidewalks(self):
        data = copy.deepcopy(self.map)
        road = data["roads"][0]
        road["centerline"][0][1] = 1.5
        _, report = street_design(data, [r["id"] for r in data["roads"]])
        self.assertIn(road["id"], report["skipped_elevated_road_ids"])

    def test_bad_profiles_and_road_selections_rejected(self):
        for settings in ({"sidewalk_width_m": 100}, {"frontage_paving_m": -1}, {"marking_width_m": float("nan")}):
            with self.assertRaises(ValueError):
                street_design(self.map, [self.map["roads"][0]["id"]], settings)
        with self.assertRaisesRegex(ValueError, "existing road"):
            street_design(self.map, ["missing"])
        cfg = read_json(ROOT / "config/regularized_building.json")
        with self.assertRaisesRegex(ValueError, "Window ratios"):
            validate_config({**cfg, "window_height_ratio": 1.2})
        for value in (True, "wide", 5):
            with self.assertRaisesRegex(ValueError, "Window width"):
                validate_config({**cfg, "max_window_width_m": value})

    def test_nonempty_output_and_missing_acknowledgment_never_overwrite(self):
        before = digest(self.output / "city.json")
        with self.assertRaisesRegex(ValueError, "allow-private"):
            run(self.source, self.plan, self.folder / "unauthorized")
        self.assertFalse((self.folder / "unauthorized").exists())
        with self.assertRaisesRegex(ValueError, "empty"):
            run(self.source, self.plan, self.output, True)
        self.assertEqual(before, digest(self.output / "city.json"))

    def test_duplicate_building_selection_is_not_silently_rendered_twice(self):
        plan = read_json(self.plan)
        plan["buildings"] *= 2
        path = self.folder / "duplicate.json"
        write_json(path, plan)
        with self.assertRaisesRegex(ValueError, "already overridden"):
            run(self.source, path, self.folder / "duplicates", True)
        self.assertFalse((self.folder / "duplicates").exists())

    def test_later_pass_archives_reports_and_preserves_every_inherited_asset(self):
        source = self.output / "city.json"
        before = validate(source)
        plan = self.folder / "later_plan.json"
        write_json(plan, dict(schema_version=1, buildings=[
            dict(building_id=self.map["buildings"][1]["id"], style="olive_residential")]))
        output = self.folder / "later"
        run(source, plan, output, True)
        after = validate(output / "city.json")
        for relative, sha in before["files"].items():
            self.assertEqual(digest(output / relative), sha)
            self.assertEqual(digest(source.parent / relative), sha)
        self.assertEqual(after["visual_overrides"][:-1], before["visual_overrides"])
        self.assertEqual(after.get("visual_layers", []), before.get("visual_layers", []))
        self.assertEqual(after["design_passes"][:-1], before["design_passes"])
        latest = after["design_passes"][-1]
        self.assertTrue(latest["report"].startswith("design/passes/"))
        self.assertNotEqual(latest["report"], "design/report.json")
        self.assertEqual(after["attribution"], latest["attribution"])
        for field in ("plan", "report", "attribution"):
            self.assertIn(latest[field], after["files"])
        latest_report = read_json(output / latest["report"])
        self.assertEqual(latest_report["source_city_manifest_sha256"], digest(source))
        self.assertEqual(latest_report["buildings"][0]["style"], "olive_residential")


if __name__ == "__main__":
    unittest.main()

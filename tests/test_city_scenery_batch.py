import copy
from pathlib import Path
import tempfile
import unittest

from tests import test_city_pipeline
from tools.city_package import digest, validate
from tools.city_pipeline import build as build_pipeline, profile
from tools.city_scenery_batch import build
from tools.reconstruct import read_json


class CitySceneryBatchTests(unittest.TestCase):
    def test_generic_pipeline_runs_multiple_additive_passes_from_one_profile(self):
        def tag_surfaces(layout):
            for feature in layout["features"]:
                if feature["id"] == "fixture/parking":
                    feature["properties"]["surface"] = "asphalt"
                if feature["id"] == "fixture/park":
                    feature["properties"] = {"landuse": "grass"}

        from tools.reconstruct import write_json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = test_city_pipeline.CityPipelineTests.make_city(root/"source", tag_surfaces)
            cfg = profile()
            cfg["stages"] = {name: name == "scenery_materials" for name in cfg["stages"]}
            profile_path = root/"profile.json"
            write_json(profile_path, cfg)
            result = build_pipeline(source, root/"candidate", profile_path, scenery_batch=True)
            stage = next(row for row in result["stages"] if row["stage"] == "scenery_batch")
            self.assertTrue({"mapped_paving", "mapped_grass"} <= set(stage["applied"]), stage["passes"])
            self.assertEqual((stage["pass_limit"], stage["attempted_passes"], stage["stop_reason"]),
                             (1, 1, "pass_limit_reached"))
            after = validate(root/"candidate/city.json")
            self.assertTrue(validate(source)["files"].items() <= after["files"].items())
            self.assertIn("scenery_finish", after)
            self.assertIn("detail_coverage", after)

    def test_plaza_uses_explicit_polygon_and_preserves_inherited_layers(self):
        def tag_plaza(layout):
            plaza = next(row for row in layout["features"] if row["id"] == "fixture/park")
            plaza["properties"] = dict(highway="pedestrian", area="yes", surface="concrete")
            private = copy.deepcopy(plaza)
            private["id"] = "fixture/a-private"
            private["properties"]["access"] = "private"
            linear = copy.deepcopy(plaza)
            linear["id"] = "fixture/a-linear"
            linear["geometry"] = dict(type="LineString", coordinates=plaza["geometry"]["coordinates"][0][:2])
            layout["features"][:0] = [private, linear]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = test_city_pipeline.CityPipelineTests.make_city(root/"source", tag_plaza)
            before = validate(source)
            candidate = root/"candidate"
            stages, applied = build(source, candidate)
            self.assertIn("mapped_plaza", applied, stages)
            after = validate(candidate/"city.json")
            self.assertTrue(before["files"].items() <= after["files"].items())
            self.assertEqual(before["map"], after["map"])
            report = read_json(candidate/after["mapped_plaza"])
            self.assertEqual([row["source_feature_id"] for row in report["placements"]], ["fixture/park"])
            self.assertIn("fixture/a-linear", [row["source_feature_id"] for row in report["skipped"]])
            self.assertNotIn("terrain_sidewalks", after)
            self.assertNotIn("lamp_props", after)

    def test_multiple_passes_preserve_source_and_report_unsupported_stages(self):
        def tag_surfaces(layout):
            for feature in layout["features"]:
                if "building" in feature["properties"]:
                    feature["properties"]["building"] = "yes"
                if feature["id"] == "fixture/parking":
                    feature["properties"]["surface"] = "asphalt"
                if feature["id"] == "fixture/park":
                    feature["properties"] = {"landuse": "grass"}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = test_city_pipeline.CityPipelineTests.make_city(root/"source", tag_surfaces)
            before = validate(source)
            source_hash = digest(source)
            candidate = root/"candidate"
            stages, applied = build(source, candidate)
            self.assertTrue({"mapped_paving", "mapped_grass"} <= applied)
            after = validate(candidate/"city.json")
            self.assertEqual(digest(source), source_hash)
            self.assertTrue(before["files"].items() <= after["files"].items())
            self.assertEqual(before["map"], after["map"])
            self.assertEqual(next(s for s in stages if s["stage"] == "lane_markings")["status"], "review_required")
            report = read_json(candidate/after["detail_coverage"])
            self.assertIn("mapped_paving", report["counts"]["features"])
            self.assertIn("mapped_grass", report["counts"]["features"])
            next_stages, next_applied = build(candidate/"city.json", root/"repeat")
            self.assertFalse(next_applied)
            self.assertFalse((root/"repeat").exists())
            self.assertEqual(next(s for s in next_stages if s["stage"] == "mapped_grass")["status"], "retained")

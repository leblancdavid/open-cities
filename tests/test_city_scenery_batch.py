from pathlib import Path
import tempfile
import unittest

from tests import test_city_pipeline
from tools.city_package import digest, validate
from tools.city_scenery_batch import build
from tools.reconstruct import read_json


class CitySceneryBatchTests(unittest.TestCase):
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

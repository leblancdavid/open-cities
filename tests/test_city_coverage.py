from pathlib import Path
import tempfile
import unittest

from tools.city_coverage import inventory, publish, spatial_report, svg
from tools.city_package import digest, validate
from tools.city_pipeline import copy_package
from tools.reconstruct import ROOT, read_json, write_json


class CoverageTests(unittest.TestCase):
    def test_grid_is_not_a_completion_claim(self):
        data = dict(ground=dict(center=[0, 0, 0], size=[100, .2, 100]))
        records = [
            dict(id="test/a", category="building", status="detailed",
                 footprint=[[-40, -40], [-30, -40], [-30, -30], [-40, -30]]),
            dict(id="test/b", category="building", status="blockout",
                 footprint=[[-20, -20], [-10, -20], [-10, -10], [-20, -10]])]
        report = spatial_report(data, records)
        self.assertEqual(report["counts"]["cells"], dict(partial=1, unassessed=3))
        self.assertEqual(report["counts"]["missing_buildings"], 1)
        self.assertIn("NOT complete", report["policy"])
        self.assertIn("north up", svg(report))

    def test_expansion_and_order_keep_cell_identity_and_overlap(self):
        data = dict(ground=dict(center=[0, 0, 0], size=[100, .2, 100]))
        records = [dict(id="test/edge", category="tree", status="detail",
                        footprint=[[-2, -2], [2, -2], [2, 2], [-2, 2]])]
        first = spatial_report(data, records)
        self.assertTrue(all(c["detail_ids"] for c in first["cells"]))
        data["ground"] = dict(center=[50, 0, -25], size=[200, .2, 150])
        later = spatial_report(data, list(reversed(records)))
        indexed = {c["id"]: c for c in later["cells"]}
        for cell in first["cells"]:
            self.assertEqual(cell, indexed[cell["id"]])

    def test_bounds_and_budget(self):
        data = dict(ground=dict(center=[0, 0, 0], size=[100000, .2, 100000]))
        for value in (0, float("nan"), True, 501, 10):
            with self.assertRaises(ValueError):
                spatial_report(data, [], value)

    def test_package_preservation_and_active_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            candidate = copy_package(ROOT / "examples/demo_city/city.json", Path(temp) / "candidate")
            original = validate(candidate)
            report = publish(candidate)
            final = validate(candidate)
            for relative, sha in original["files"].items():
                self.assertEqual(final["files"][relative], sha)
                self.assertEqual(digest(candidate.parent / relative), sha)
            self.assertEqual(final["map"], original["map"])
            self.assertFalse(report["collision_changed"])
            self.assertTrue(final["detail_coverage"] in final["files"])
            self.assertEqual(report["counts"]["missing_buildings"], len(report["features"]))
            with self.assertRaises(ValueError):
                publish(candidate)

    def test_active_reports_supersede_legacy_trees_and_escape_svg(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "city.json"
            write_json(path, {})
            tree = dict(identity="synthetic/<tree>", footprint=[[1, 1], [2, 1], [2, 2], [1, 2]])
            write_json(path.parent / "new.json", dict(trees=[tree], clusters=[]))
            city = dict(files={}, visual_overrides=[], natural_planting="new.json",
                        vegetation="not-read.json")
            data = dict(buildings=[], ground=dict(center=[0, 0, 0], size=[100, .2, 100]))
            records, sources = inventory(path, city, data)
            self.assertEqual(len(records), 1)
            self.assertEqual(list(sources), ["new.json"])
            self.assertIn("&lt;tree&gt;", svg(spatial_report(data, records)))

    def test_open_roofs_are_not_missing_enclosed_buildings(self):
        data = dict(buildings=[dict(id="fixture/roof", properties={"building": "roof"},
                                   footprint=[[1, 0, 1], [2, 0, 1], [2, 0, 2], [1, 0, 2]])],
                    ground=dict(center=[0, 0, 0], size=[100, .2, 100]))
        records, _ = inventory(Path("unused.json"), dict(visual_overrides=[], files={}), data)
        report = spatial_report(data, records)
        self.assertEqual(report["counts"]["missing_buildings"], 0)
        self.assertEqual(records[0]["status"], "source_preserved")


if __name__ == "__main__":
    unittest.main()

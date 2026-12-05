"""Synthetic package preservation and support tests, independent of private maps."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.city_lamp_props import build, check_native_support
from tools.city_package import build as package_city, digest, validate
from tools.city_pipeline import build as finish_city, profile
from tools.map_layout import run as layout_city
from tools.reconstruct import ROOT, read_json, write_json


class CityLampPropsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        layout_city(ROOT / "examples/template_city/layout.geojson",
                    ROOT / "examples/template_city/source_manifest.json",
                    cls.folder / "layout", read_json(ROOT / "config/map.json"))
        package_city(cls.folder / "layout", cls.folder / "raw", "lamp_fixture", "Lamp fixture")
        cfg = profile()
        cfg["stages"] = {key: False for key in cfg["stages"]}
        write_json(cls.folder / "profile.json", cfg)
        write_json(cls.folder / "overrides.json", dict(schema_version=1, buildings={
            "fixture/house": dict(variant="house_gable"),
            "fixture/shop": dict(variant="compact_shop")}))
        finish_city(cls.folder / "raw/city.json", cls.folder / "finished",
                    cls.folder / "profile.json", overrides_path=cls.folder / "overrides.json")
        cls.source = cls.folder / "finished/city.json"
        cls.city = validate(cls.source)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_additive_preservation_and_material_coverage(self):
        out = self.folder / "candidate"
        report = build(self.source, out)
        city = validate(out / "city.json")
        self.assertGreater(report["wall_count"], 0)
        self.assertFalse(report["active_lights_added"])
        self.assertEqual(city["map"], self.city["map"])
        self.assertEqual(city["visual_overrides"], self.city["visual_overrides"])
        self.assertEqual(city["visual_layers"][:-len(report["placements"])], self.city.get("visual_layers", []))
        for relative, sha in self.city["files"].items():
            self.assertEqual(digest(out / relative), sha)
        coverage = read_json(out / city["scenery_finish"])
        scenes = {p["scene"] for p in report["placements"]}
        assignments = [r for r in coverage["assignments"] if r["scene"] in scenes]
        self.assertEqual(len(assignments), 2*len(scenes))
        for p in report["placements"]:
            self.assertIn("elevation_m", p["support"])
            self.assertIn("footprint", p)
            self.assertEqual(p["basis"], "artist_inferred")
        with self.assertRaisesRegex(ValueError, "already applied"):
            build(out / "city.json", self.folder / "duplicate")
        with self.assertRaisesRegex(ValueError, "new, separate"):
            build(self.source, out)

    def test_inherited_rigid_height_and_feature_order(self):
        # Change support transform only. Shared local wall triangles remain identical.
        city = copy.deepcopy(self.city)
        city["visual_overrides"].reverse()
        for entry in city["visual_overrides"]:
            if entry.get("building_id"):
                entry["translation"][1] = 3.25
        source = self.source.parent / "lifted.json"
        write_json(source, city)
        normal = build(self.source, self.folder / "normal")
        lifted = build(source, self.folder / "lifted")
        a = {p["anchor_id"]: p for p in normal["placements"]}
        b = {p["anchor_id"]: p for p in lifted["placements"]}
        self.assertEqual(a.keys(), b.keys())
        for key in a:
            self.assertEqual(a[key]["variant"], b[key]["variant"])
            self.assertAlmostEqual(a[key]["position"][1]+3.25, b[key]["position"][1])

    def test_modified_reviewed_geometry_is_not_used_as_an_attachment_surface(self):
        folder = self.folder / "modified_source"
        shutil.copytree(self.source.parent, folder)
        city = copy.deepcopy(self.city)
        entry = next(e for e in city["visual_overrides"] if e.get("building_id") == "fixture/house")
        path = folder / entry["scene"]
        scene = read_json(path)
        node = next(n for n in scene["nodes"] if "mesh" in n)
        node["translation"] = [.1, 0, 0]
        write_json(path, scene)
        city["files"][entry["scene"]] = digest(path)
        write_json(folder / "city.json", city)
        report = build(folder / "city.json", self.folder / "changed_candidate")
        self.assertNotIn("fixture/house", [p.get("building_id") for p in report["placements"]])
        self.assertTrue(any(s.get("building_id") == "fixture/house" and "geometry changed" in s["reason"]
                            for s in report["skipped"]))
        self.assertEqual(digest(self.folder / "changed_candidate" / entry["scene"]), digest(path))

    def test_graded_exported_paving_support_is_recorded_without_changing_source_assets(self):
        from tests.export_graded_fixture_support import make_source
        from tools.map_generator import tree_hashes
        source = make_source(self.source, self.folder / "graded")
        old = validate(source)
        before = tree_hashes(source.parent)
        report = build(source, self.folder / "graded_candidate")
        self.assertGreater(report["street_count"], 0)
        for item in report["placements"]:
            if item["kit"] == "street_furniture":
                self.assertEqual(item["support"]["method"], "whole_base_clipped_exported_triangles")
                self.assertAlmostEqual(item["position"][1], item["support"]["elevation_m"])
                self.assertLess(item["support"]["relief_m"], .06)
        self.assertEqual(before, tree_hashes(source.parent))
        for relative, value in old["files"].items():
            self.assertEqual(digest(self.folder / "graded_candidate" / relative), value)
        target = next(item for item in report["placements"] if item["kit"] == "street_furniture")
        # Legacy positions are XYZ; proximity must use XZ, not X/elevation.
        relative = "finish/report.json"
        write_json(source.parent / relative, dict(instances_data=[dict(kind="lamp", position=target["position"])]))
        old["files"][relative] = digest(source.parent / relative)
        write_json(source, old)
        preserved = build(source, self.folder / "graded_with_inherited_lamp")
        self.assertNotIn(target["anchor_id"], {item["anchor_id"] for item in preserved["placements"]})

    def test_zero_exit_or_unstructured_output_cannot_substitute_for_native_support_evidence(self):
        from unittest.mock import patch
        import json
        records = dict(placements=[dict(support=dict(method="whole_base_clipped_exported_triangles"))])
        with patch("tools.city_lamp_props.read_json", return_value=records), \
                patch("tools.city_lamp_props.asset_path", return_value=self.source):
            city = dict(lamp_props="fixture/report.json")
            for text in ("", "PASS all fixtures", "FIXTURE_SUPPORT: "+json.dumps(dict(
                    kind="EXPORTED_FIXTURE_SUPPORT", passed=True, qualified_street_bases=0)),
                    "FIXTURE_SUPPORT: "+json.dumps(dict(kind="EXPORTED_FIXTURE_SUPPORT", passed=True,
                                                        qualified_street_bases=True))):
                with self.assertRaisesRegex(ValueError, "support evidence"):
                    check_native_support(text, self.source, city)
            report = dict(kind="EXPORTED_FIXTURE_SUPPORT", passed=True, qualified_street_bases=1)
            self.assertEqual(check_native_support("FIXTURE_SUPPORT: "+json.dumps(report), self.source, city), report)


if __name__ == "__main__":
    unittest.main()

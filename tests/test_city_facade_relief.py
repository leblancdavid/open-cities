import copy
from pathlib import Path
import tempfile
import unittest

from tools.city_facade_relief import build, relief_for
from tools.city_package import build as package_city, digest, validate
from tools.city_pipeline import build as finish_city, profile
from tools.map_layout import run as layout_city
from tools.reconstruct import ROOT, read_json, write_json


class CityFacadeReliefTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        layout_city(ROOT / "examples/template_city/layout.geojson",
                    ROOT / "examples/template_city/source_manifest.json",
                    cls.folder / "layout", read_json(ROOT / "config/map.json"))
        package_city(cls.folder / "layout", cls.folder / "raw", "relief_fixture", "Relief fixture")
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
        cls.data = read_json(cls.source.parent / cls.city["map"])

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_preserves_assets_collision_and_reviewed_overrides_with_material_coverage(self):
        out = self.folder / "candidate"
        report = build(self.source, out)
        city = validate(out / "city.json")
        self.assertEqual(len(report["placements"]), 2)
        self.assertEqual(city["map"], self.city["map"])
        self.assertEqual(city["visual_overrides"], self.city["visual_overrides"])
        self.assertEqual(city["visual_layers"][:-2], self.city.get("visual_layers", []))
        for relative, sha in self.city["files"].items():
            self.assertEqual(digest(out / relative), sha)
        coverage = read_json(out / city["scenery_finish"])
        scenes = {p["scene"] for p in report["placements"]}
        self.assertEqual(len([r for r in coverage["assignments"] if r["scene"] in scenes]), 2)
        for p in report["placements"]:
            self.assertEqual(p["basis"], "artist_inferred")
            self.assertLess(p["triangles"], 20000)
        with self.assertRaisesRegex(ValueError, "already applied"):
            build(out / "city.json", self.folder / "duplicate")
        with self.assertRaisesRegex(ValueError, "new and separate"):
            build(self.source, out)

    def test_support_translation_and_source_order_do_not_change_local_geometry(self):
        entry = next(e for e in self.city["visual_overrides"] if e["building_id"] == "fixture/house")
        b = next(b for b in self.data["buildings"] if b["id"] == entry["building_id"])
        expected = relief_for(self.source, entry, b)
        lifted = copy.deepcopy(b)
        moved = copy.deepcopy(entry)
        moved["translation"][1] = 3.25
        for p in lifted["footprint"]:
            p[1] = 3.25
        self.assertEqual(relief_for(self.source, moved, lifted), expected)
        for other in reversed(self.city["visual_overrides"]):
            if other["building_id"] == entry["building_id"]:
                self.assertEqual(relief_for(self.source, other, b), expected)
        lifted["footprint"][0][1] += .2
        with self.assertRaisesRegex(ValueError, "rigid-support"):
            relief_for(self.source, moved, lifted)

    def test_changed_footprint_or_mapped_levels_require_review(self):
        entry = next(e for e in self.city["visual_overrides"] if e["building_id"] == "fixture/house")
        b = next(b for b in self.data["buildings"] if b["id"] == entry["building_id"])
        changed = copy.deepcopy(b)
        for p in changed["footprint"]:
            p[0] *= 1.03
        with self.assertRaisesRegex(ValueError, "changed|differs"):
            relief_for(self.source, entry, changed)
        changed = copy.deepcopy(b)
        changed["properties"]["building:levels"] = "2"
        with self.assertRaises(ValueError):
            relief_for(self.source, entry, changed)


if __name__ == "__main__":
    unittest.main()

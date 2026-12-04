import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tools.city_building_details import detail_geometry, extend_window_shades
from tools.city_design import run as design_city
from tools.city_package import digest, validate
from tools.city_pipeline import copy_package
from tools.reconstruct import ROOT, read_json, write_json


class WindowShadeExtensionTests(unittest.TestCase):
    def design(self, folder, source=None, identity="demo/building/north", style="framed_office"):
        source = source or ROOT / "examples/demo_city/city.json"
        plan = folder.parent / (folder.name+"_plan.json")
        write_json(plan, dict(schema_version=1, buildings=[dict(building_id=identity, style=style)]))
        design_city(source, plan, folder, True)
        return folder / "city.json"

    def test_shade_only_geometry_has_stable_anchors_and_protected_upper_panes(self):
        cfg = read_json(ROOT / "config/regularized_building.json")
        cfg.update(read_json(ROOT / "config/architecture_styles.json")["styles"]["warm_residential"])
        cfg["front_edge"] = 0
        b = dict(id="synthetic/shades", height_m=18, properties={},
                 footprint=[[0, 0, 0], [24, 0, 0], [24, 0, 18], [0, 0, 18]])
        report = dict(config=cfg, levels=6, style="warm_residential")
        expected = detail_geometry(b, report, window_shades_only=True)
        self.assertEqual(expected, detail_geometry(b, report, window_shades_only=True))
        surfaces, records = expected
        self.assertTrue(surfaces)
        self.assertEqual({r["kind"] for r in records}, {"window_shade", "shade_bottom_rail"})
        self.assertEqual(len(records), len({r["anchor_id"] for r in records}))
        self.assertLessEqual(sum(r["kind"] == "window_shade" for r in records), 24)
        self.assertTrue(all(r["bounds_min"][1] >= cfg["ground_floor_height_m"] for r in records))
        angle = .37
        rotated = copy.deepcopy(b)
        for p in rotated["footprint"]:
            x, _, z = p
            p[0], p[2] = np.cos(angle)*x-np.sin(angle)*z, np.sin(angle)*x+np.cos(angle)*z
        rotated_records = detail_geometry(rotated, report, window_shades_only=True)[1]
        self.assertEqual([r["anchor_id"] for r in records], [r["anchor_id"] for r in rotated_records])

    def test_preservation_coverage_expansion_and_duplicate_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.design(root / "source")
            before = validate(source)
            first = root / "first"
            report = extend_window_shades(source, first)
            after = validate(first / "city.json")
            self.assertEqual(len(report["buildings"]), 1)
            self.assertEqual(after["visual_overrides"], before["visual_overrides"])
            self.assertEqual(after["map"], before["map"])
            for relative, sha in before["files"].items():
                self.assertEqual(digest(first / relative), sha)
            coverage = read_json(first / after["scenery_finish"])
            scenes = {r["scene"] for r in report["buildings"]}
            self.assertTrue(any(r["scene"] in scenes for r in coverage["assignments"]))
            self.assertFalse(any(r["scene"] in scenes and r["status"] == "review_required"
                                 for r in coverage["coverage"]))
            with self.assertRaisesRegex(ValueError, "No eligible"):
                extend_window_shades(first / "city.json", root / "duplicate")
            self.assertFalse((root / "duplicate").exists())
            expanded = self.design(root / "expanded", first / "city.json",
                                   "demo/building/concave", "olive_residential")
            later = root / "later"
            new = extend_window_shades(expanded, later)
            self.assertEqual(len(new["buildings"]), 2)
            self.assertEqual(new["buildings"][0], report["buildings"][0])
            self.assertEqual(new["triangles"], report["triangles"]+new["added_triangles"])
            self.assertLessEqual(new["triangles"], 10000)
            for relative, sha in validate(expanded)["files"].items():
                self.assertEqual(digest(later / relative), sha)

    def test_lifted_support_and_reordering_reuse_local_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.design(root / "source")
            a = extend_window_shades(source, root / "flat")
            moved = copy_package(source, root / "moved")
            city = read_json(moved)
            city["visual_overrides"].reverse()
            city["visual_overrides"][0]["translation"][1] = 3.5
            data = read_json(moved.parent / city["map"])
            data["buildings"].reverse()
            for b in data["buildings"]:
                if b["id"] == "demo/building/north":
                    for p in b["footprint"]:
                        p[1] = 3.5
            write_json(moved.parent / city["map"], data)
            city["files"][city["map"]] = digest(moved.parent / city["map"])
            write_json(moved, city)
            b = extend_window_shades(moved, root / "lifted")
            one, two = a["buildings"][0], b["buildings"][0]
            self.assertEqual(digest(root / "flat" / one["scene"]), digest(root / "lifted" / two["scene"]))
            for old, new in zip(one["details"], two["details"]):
                self.assertEqual(old["anchor_id"], new["anchor_id"])
                self.assertAlmostEqual(new["bounds_min"][1]-old["bounds_min"][1], 3.5)

    def test_custom_geometry_is_preserved_and_never_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.design(root / "source")
            city = read_json(source)
            scene = city["visual_overrides"][0]["scene"]
            gltf = read_json(source.parent / scene)
            gltf["nodes"][0]["translation"] = [.05, 0, 0]
            write_json(source.parent / scene, gltf)
            city["files"][scene] = digest(source.parent / scene)
            write_json(source, city)
            with self.assertRaisesRegex(ValueError, "No eligible"):
                extend_window_shades(source, root / "rejected")
            self.assertFalse((root / "rejected").exists())

    def test_expansion_cannot_exceed_cumulative_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.design(root / "source")
            extend_window_shades(source, root / "first")
            expanded = self.design(root / "expanded", root / "first/city.json",
                                   "demo/building/concave", "olive_residential")
            city = read_json(expanded)
            relative = city["window_shades"]
            report = read_json(expanded.parent / relative)
            report["triangles"] = 10000
            write_json(expanded.parent / relative, report)
            city["files"][relative] = digest(expanded.parent / relative)
            write_json(expanded, city)
            with self.assertRaisesRegex(ValueError, "No eligible"):
                extend_window_shades(expanded, root / "over_budget")
            self.assertFalse((root / "over_budget").exists())


if __name__ == "__main__":
    unittest.main()

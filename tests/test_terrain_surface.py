import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Point, box

from tests.test_terrain_elevation import fixture
from tools.city_package import build as package, validate, digest
from tools.map_layout import build_layout, run
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_conform import support_field
from tools.terrain_elevation import SupportGrid, settings
from tools.terrain_refine import build
from tools.terrain_surface import inherit_surface, refined_support


class SurfaceRefinementTests(unittest.TestCase):
    def nonlinear(self):
        data = fixture()
        yy, xx = np.mgrid[:41, :41]
        data["heights_m"] = (100+.35*np.cos(xx*np.pi)+.25*np.cos(yy*np.pi)).tolist()
        return data

    def test_actual_geometry_is_finer_and_less_angular(self):
        data = self.nonlinear()
        fine = refined_support(data, Point(0, 0).buffer(1).difference(Point(0, 0).buffer(2)))
        self.assertEqual(fine["spacing_m"], 4)
        self.assertEqual(len(fine["heights_m"]), 121)
        original = SupportGrid(data)
        result = SupportGrid(fine)
        xs = np.arange(-120, 121, 4)
        before = np.array([original.height(x, 120) for x in xs])
        after = np.array([result.height(x, 120) for x in xs])
        self.assertLess(np.max(np.abs(np.diff(after, n=2))), np.max(np.abs(np.diff(before, n=2)))*.1)
        self.assertLess(np.ptp(after), np.ptp(before)*.1)
        self.assertLessEqual(fine["processing"]["surface_refinement"]["maximum_applied_change_m"], 1.5)

    def test_occupied_footprints_and_cell_boundary_support_remain_exact(self):
        data = self.nonlinear()
        fine = refined_support(data, box(-30, -30, 30, 30))
        old, new = SupportGrid(data), SupportGrid(fine)
        for x in np.linspace(-30, 30, 19):
            for z in np.linspace(-30, 30, 17):
                self.assertAlmostEqual(old.height(x, z), new.height(x, z), places=10)

    def test_expansion_retains_every_inherited_fine_sample(self):
        data = self.nonlinear()
        first = refined_support(data, box(-10, -10, 10, 10))
        changed = copy.deepcopy(data)
        changed["heights_m"] = (np.asarray(data["heights_m"])+10).tolist()
        copied = inherit_surface(changed, first)
        final = refined_support(copied, box(-10, -10, 10, 10), previous=first)
        self.assertEqual(first["heights_m"], final["heights_m"])

    def test_land_foundations_and_fine_surface_survive_reimport(self):
        data = read_json(ROOT/"examples/map_fixture/layout.geojson")
        manifest = read_json(ROOT/"examples/map_fixture/manifest.json")
        cfg = read_json(ROOT/"config/map.json")
        elevation = fixture(.04)
        _, first = build_layout(data, manifest, cfg, elevation)
        previous = first["terrain"]["support_grid"]
        _, second = build_layout(data, manifest, cfg, elevation, previous)
        self.assertEqual(first["buildings"], second["buildings"])
        self.assertEqual(previous["heights_m"], second["terrain"]["support_grid"]["heights_m"])

    def test_constrained_expansion_accepts_fine_support_with_coarse_dem(self):
        data = read_json(ROOT/"examples/map_fixture/layout.geojson")
        manifest = read_json(ROOT/"examples/map_fixture/manifest.json")
        cfg = read_json(ROOT/"config/map.json")
        _, baseline = build_layout(data, manifest, cfg)
        raw = fixture(.04)
        first = support_field(baseline, raw)
        self.assertEqual(first["spacing_m"], 4)
        second = support_field(baseline, raw, previous=first)
        self.assertEqual(first["heights_m"], second["heights_m"])

    def test_package_preserves_assets_roads_buildings_water_and_supports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = read_json(ROOT/"examples/map_fixture/layout.geojson")
            manifest = read_json(ROOT/"examples/map_fixture/manifest.json")
            write_json(root/"source/layout.geojson", data)
            write_json(root/"source/manifest.json", {**manifest, "elevation": "elevation/elevation.json"})
            write_json(root/"source/elevation/elevation.json", self.nonlinear())
            cfg = settings()
            cfg["surface_refinement"]["enabled"] = False
            with patch("tools.terrain_elevation.settings", return_value=cfg):
                run(root/"source/layout.geojson", root/"source/manifest.json", root/"layout",
                    read_json(ROOT/"config/map.json"))
            package(root/"layout", root/"city", "terrain", "Synthetic terrain")
            source = validate(root/"city/city.json")
            before = read_json(root/"city"/source["map"])
            report = build(root/"city/city.json", root/"refined")
            result = validate(root/"refined/city.json")
            after = read_json(root/"refined"/result["map"])
            self.assertTrue(report["ground_collision_changed"])
            self.assertGreater(report["meshes"][0]["refined_triangles"], report["meshes"][0]["source_triangles"])
            for name, expected in source["files"].items():
                self.assertEqual(digest(root/"refined"/name), expected)
            for field in ("roads", "road_collision_faces", "buildings", "bridge_rails", "spawn"):
                self.assertEqual(before[field], after[field])
            self.assertAlmostEqual(report["footprint_area_before_m2"], report["footprint_area_after_m2"], delta=.02)
            self.assertEqual(source["visual_overrides"], result["visual_overrides"])

    def test_invalid_resolution_and_unbounded_change_are_rejected(self):
        cfg = copy.deepcopy(settings()["surface_refinement"])
        cfg["spacing_m"] = 5
        with self.assertRaisesRegex(ValueError, "divide"):
            refined_support(fixture(), box(0, 0, 1, 1), cfg)
        cfg["spacing_m"], cfg["maximum_height_change_m"] = 4, 100
        with self.assertRaisesRegex(ValueError, "settings"):
            refined_support(fixture(), box(0, 0, 1, 1), cfg)


if __name__ == "__main__":
    unittest.main()

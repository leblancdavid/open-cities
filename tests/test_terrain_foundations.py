import copy
import unittest

import numpy as np
from shapely.geometry import Point, Polygon

from tests.test_terrain_elevation import fixture
from tools.map_layout import build_layout
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import SupportGrid, settings
from tools.terrain_foundations import edge_samples, generate


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT/"examples/map_fixture/layout.geojson")
        self.manifest = read_json(ROOT/"examples/map_fixture/manifest.json")
        self.cfg = read_json(ROOT/"config/map.json")
        self.elevation = fixture(.06)

    def test_sloped_buildings_have_level_floor_and_grounded_skirts(self):
        surfaces, report = build_layout(self.data, self.manifest, self.cfg, self.elevation)
        grid = SupportGrid(self.elevation)
        skirts = [s for s in surfaces if s[0].startswith("foundation_")]
        self.assertTrue(skirts)
        for building in report["buildings"]:
            foundation = building["foundation"]
            self.assertEqual(len({p[1] for p in building["footprint"]}), 1)
            self.assertGreater(foundation["floor_y"], foundation["terrain_max_y"])
            self.assertLess(foundation["collision_bottom_y"], foundation["terrain_min_y"])
            self.assertFalse(foundation["engineering_verified"])
            self.assertFalse(foundation["entrances_inferred"])
        for _, face, _, _ in skirts:
            for p in (face[0], face[3]):
                self.assertAlmostEqual(p[1], grid.height(p[0], p[2])-.08)
        # Foundation boundaries do not introduce legal/access or site geometry.
        footprints = [Polygon([(p[0], p[2]) for p in b["footprint"]]) for b in report["buildings"]]
        self.assertTrue(all(any(poly.distance(Point(p[0], p[2])) < 1e-7 for poly in footprints)
                            for _, face, _, _ in skirts for p in face))

    def test_boundary_sampling_includes_grid_diagonals_and_is_order_independent(self):
        grid = SupportGrid(self.elevation)
        samples = edge_samples([-21, -17], [33, 19], grid)
        reverse = edge_samples([33, 19], [-21, -17], grid)
        self.assertTrue(np.allclose(samples, list(reversed(reverse))))
        self.assertGreater(len(samples), 5)
        for a, b in zip(samples, samples[1:]):
            middle = (a+b)/2
            self.assertAlmostEqual(grid.height(*middle), (grid.height(*a)+grid.height(*b))/2)

    def test_foundations_persist_across_expansion_and_feature_reordering(self):
        _, first = build_layout(self.data, self.manifest, self.cfg, self.elevation)
        self.data["features"].reverse()
        road = copy.deepcopy(self.data["features"][0])
        road.update(id="fixture/expanded")
        road["geometry"] = dict(type="LineString", coordinates=[[-.001, .0008], [.001, .0008]])
        road["properties"] = {"highway": "residential"}
        self.data["features"].append(road)
        _, expanded = build_layout(self.data, self.manifest, self.cfg, self.elevation)
        self.assertEqual(first["buildings"], expanded["buildings"])

    def test_steep_site_requires_review_and_material_is_registered(self):
        building = {"id": "fixture/building", "height_m": 9,
                    "footprint": [[0, 0, 0], [24, 0, 0], [24, 0, 24], [0, 0, 24]]}
        with self.assertRaisesRegex(ValueError, "foundation relief requires review"):
            generate(building, SupportGrid(self.elevation), 0, 5, settings())
        materials = read_json(ROOT/"config/scenery_materials.json")
        self.assertEqual(materials["roles"]["Foundation_concrete"], "concrete_cast")
        capabilities = read_json(ROOT/"config/building_templates.json")["support_capabilities"]
        self.assertEqual(capabilities["sloped_terrain_foundation"]["status"], "available_for_dem_source_blockouts")


if __name__ == "__main__":
    unittest.main()

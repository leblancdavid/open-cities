from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon, box, shape
from shapely.ops import unary_union

from tools.city_urban_surfaces import build, generate, policy
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json
from tests import test_city_pipeline


def fixture():
    footprint = [[-10, 0, -15], [10, 0, -15], [10, 0, 15], [-10, 0, 15]]
    data = dict(buildings=[dict(id="fixture/office", footprint=footprint, height_m=12, properties={"building": "office"})])
    faces = np.array([[[-50, -7.5, -50], [50, 2.5, -50], [-50, -2.5, 50]],
                      [[50, 2.5, -50], [50, 7.5, 50], [-50, -2.5, 50]]], dtype=float)
    return data, faces


class UrbanSurfaceTests(unittest.TestCase):
    def test_actual_support_and_green_holes(self):
        data, faces = fixture()
        green = box(11, -10, 16, 10)
        forbidden = unary_union([box(-10, -15, 10, 15), green])
        placements, skipped, geometry = generate(data, faces, forbidden, policy())
        self.assertEqual(len(placements), 1)
        area = shape(placements[0]["geometry"])
        self.assertLess(area.intersection(green).area, 1e-8)
        self.assertLess(area.intersection(box(-10, -15, 10, 15)).area, 1e-8)
        for _, surfaces in geometry:
            for _, face, _, _ in surfaces:
                for x, y, z in face:
                    self.assertAlmostEqual(y, .1*x+.05*z+.018, places=5)
        self.assertIn("exported_ground", placements[0]["support"]["kind"])

    def test_order_expansion_and_preserved_anchors(self):
        data, faces = fixture()
        first = generate(data, faces, Polygon(), policy())[0]
        extra = dict(data["buildings"][0], id="fixture/other",
                     footprint=[[x+30, y, z] for x, y, z in data["buildings"][0]["footprint"]])
        data["buildings"].append(extra)
        a = generate(data, faces, Polygon(), policy())[0]
        data["buildings"].reverse()
        b = generate(data, faces, Polygon(), policy())[0]
        self.assertEqual(a, b)
        # A previous applied anchor is not replaced or randomly moved.
        later = generate(data, faces, shape(first[0]["geometry"]), policy(), ["fixture/office"])[0]
        self.assertTrue(all(p["building_id"] != "fixture/office" for p in later))

    def test_slope_and_finite_budget_do_not_publish_partial_building(self):
        data, faces = fixture()
        cfg = policy()
        cfg["triangle_budget"] = 1
        self.assertFalse(generate(data, faces, Polygon(), cfg)[0])
        faces[:, :, 1] = faces[:, :, 0]*2
        self.assertFalse(generate(data, faces, Polygon(), policy())[0])
        self.assertFalse(generate(data, fixture()[1], box(-100, -100, 100, 100), policy())[0])

    def test_new_package_preserves_all_inherited_assets_and_material_roles(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = test_city_pipeline.CityPipelineTests.make_city(folder / "source")
            before = validate(source)
            result = build(source, folder / "candidate")
            self.assertGreater(result["added_buildings"], 0)
            candidate = folder / "candidate/city.json"
            after = validate(candidate)
            for relative, sha in before["files"].items():
                self.assertEqual(after["files"][relative], sha)
                self.assertEqual(digest(asset_path(candidate, relative)), sha)
            self.assertEqual(before["map"], after["map"])
            self.assertEqual(before["visual_overrides"], after["visual_overrides"])
            self.assertFalse(result["collision_changed"])
            coverage = read_json(asset_path(candidate, after["scenery_finish"]))
            self.assertFalse(any(r.get("status") == "review_required" and r.get(
                "material_name") == "Urban_concrete" for r in coverage["coverage"]))


if __name__ == "__main__":
    unittest.main()

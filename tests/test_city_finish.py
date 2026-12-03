import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from tools.city_design import run as design_city
from tools.city_finish import KINDS, furniture_geometry, gltf_triangles, place_furniture, run, validate_furniture
from tools.city_package import digest, validate, validate_presentation
from tools.reconstruct import ROOT, read_json, write_json


class CityFinishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        plan = read_json(ROOT / "examples/design_plan.json")
        plan["streets"]["settings"]["frontage_paving_m"] = 3
        write_json(cls.folder / "plan.json", plan)
        cls.source = cls.folder / "designed"
        design_city(ROOT / "examples/demo_city/city.json", cls.folder / "plan.json", cls.source, True)
        cls.output = cls.folder / "finished"
        cls.report = run(cls.source / "city.json", cls.output, acknowledge=True)
        cls.profile = read_json(ROOT / "config/city_finish.json")
        cls.map = read_json(cls.source / "map.json")
        faces = gltf_triangles(cls.source / "design/streets/streets.gltf", "sidewalk")
        cls.paving = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in faces])
        cls.roads = [r["id"] for r in cls.map["roads"]]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_finish_is_a_valid_self_contained_data_package(self):
        data = validate(self.output / "city.json")
        self.assertEqual(data["presentation"], "finish/profile.json")
        self.assertEqual(len(data["visual_layers"]), 1)
        self.assertIn("finish/furniture.gltf", data["files"])
        self.assertFalse(data["redistribution_approved"])
        self.assertGreater(self.report["instances"], 0)
        self.assertLessEqual(self.report["instances"], self.profile["furniture"]["max_instances"])

    def test_source_map_all_geometry_and_source_manifest_unchanged(self):
        source = validate(self.source / "city.json")
        for relative, expected in source["files"].items():
            if relative == source["attribution"]:
                continue
            self.assertEqual(digest(self.output / relative), expected)
            self.assertEqual(digest(self.source / relative), expected)
        self.assertEqual(digest(self.source / "city.json"), self.report["source_manifest_sha256"])
        self.assertFalse(self.report["collision_added"])
        self.assertFalse(self.report["network_used"])
        self.assertFalse(self.report["imagery_used"])

    def test_placement_is_deterministic(self):
        a, ar = place_furniture(self.map, self.paving, self.roads, self.profile["furniture"])
        b, br = place_furniture(self.map, self.paving, self.roads, self.profile["furniture"])
        self.assertEqual(a, b)
        self.assertEqual(ar, br)

    def test_full_footprints_clear_roads_buildings_and_walking_strips(self):
        for item in self.report["instances_data"]:
            self.assertGreaterEqual(item["road_clearance_m"], self.profile["furniture"]["road_clearance_m"])
            self.assertGreaterEqual(item["building_clearance_m"], self.profile["furniture"]["building_clearance_m"])
            self.assertEqual(item["walking_strip_overlap_m2"], 0)
            self.assertTrue(self.paving.covers(Polygon(item["footprint"])))

    def test_water_exclusion_rejects_an_otherwise_valid_slot(self):
        old = self.report["instances_data"][0]
        polygon = Polygon(old["footprint"]).buffer(2).envelope
        points = list(polygon.exterior.coords)[:4]
        data = copy.deepcopy(self.map)
        data["water"] = {"triangles": [[[x, -3, z] for x, z in [points[0], points[1], points[2]]],
                                       [[x, -3, z] for x, z in [points[0], points[2], points[3]]]]}
        placed, _ = place_furniture(data, self.paving, self.roads, self.profile["furniture"])
        self.assertNotIn(old["position"], [p["position"] for p in placed])
        for item in placed:
            self.assertGreaterEqual(item["water_clearance_m"], self.profile["furniture"]["water_clearance_m"])

    def test_no_safe_paving_does_not_weaken_clearance_rules(self):
        placed, report = place_furniture(self.map, Polygon(), self.roads, self.profile["furniture"])
        self.assertEqual(placed, [])
        self.assertGreater(report["rejected_candidates"], 0)

    def test_all_kit_items_have_finite_regular_nondegenerate_geometry(self):
        for kind in KINDS:
            item = dict(kind=kind, position=[0, 0], tangent=[1, 0], outward=[0, 1])
            surfaces = furniture_geometry([item], 0.12)
            self.assertGreater(len(surfaces), 0)
            for _, vertices, _, _ in surfaces:
                v = np.asarray(vertices, dtype=np.float32)
                self.assertTrue(np.isfinite(v).all())
                self.assertGreaterEqual(v[:, 1].min(), 0.11999)
                self.assertLessEqual(v[:, 1].max(), 5.5)
                self.assertGreater(np.linalg.norm(np.cross(v[1]-v[0], v[2]-v[0])), 1e-8)

    def test_foreign_or_sparse_geometry_does_not_silently_change_coordinates(self):
        gltf = read_json(self.source / "design/streets/streets.gltf")
        node = next(n for n in gltf["nodes"] if n["name"] == "sidewalk")
        node["translation"] = [10, 0, 0]
        path = self.folder / "moved.gltf"
        write_json(path, gltf)
        with self.assertRaisesRegex(ValueError, "identity"):
            gltf_triangles(path, "sidewalk")

    def test_presentation_values_are_bounded(self):
        validate_presentation(self.profile)
        for value in (True, float("inf"), -1, 10):
            bad = copy.deepcopy(self.profile)
            bad["lighting"]["sun_energy"] = value
            with self.assertRaises(ValueError):
                validate_presentation(bad)
        bad = copy.deepcopy(self.profile)
        bad["materials"]["asphalt"]["variation"] = 0.9
        with self.assertRaisesRegex(ValueError, "material out of bounds"):
            validate_presentation(bad)

    def test_furniture_spacing_budget_and_types_are_bounded(self):
        for key, value in (("slot_spacing_m", 1), ("road_clearance_m", 0), ("max_instances", 10000),
                           ("walking_strip_width_m", 0.5), ("pattern", ["unknown"])):
            bad = copy.deepcopy(self.profile["furniture"])
            bad[key] = value
            with self.assertRaises(ValueError):
                validate_furniture(bad)

    def test_missing_ack_nonempty_destination_and_duplicate_finish_are_rejected(self):
        before = digest(self.output / "city.json")
        with self.assertRaisesRegex(ValueError, "allow-private"):
            run(self.source / "city.json", self.folder / "unauthorized")
        self.assertFalse((self.folder / "unauthorized").exists())
        with self.assertRaisesRegex(ValueError, "empty"):
            run(self.source / "city.json", self.output, acknowledge=True)
        with self.assertRaisesRegex(ValueError, "stack duplicate"):
            run(self.output / "city.json", self.folder / "stacked", acknowledge=True)
        self.assertFalse((self.folder / "stacked").exists())
        self.assertEqual(before, digest(self.output / "city.json"))

    def test_package_requires_hashed_presentation_and_layer_assets(self):
        data = read_json(self.output / "city.json")
        data["presentation"] = "missing.json"
        # A portable copy is required so failure can't be confused with missing
        # original runtime assets.
        invalid = self.output / "invalid.json"
        write_json(invalid, data)
        with self.assertRaisesRegex(ValueError, "must be hashed"):
            validate(invalid)
        data = read_json(self.output / "city.json")
        data["visual_layers"][0]["scene"] = "missing.gltf"
        write_json(invalid, data)
        with self.assertRaisesRegex(ValueError, "requires hashed"):
            validate(invalid)


if __name__ == "__main__":
    unittest.main()

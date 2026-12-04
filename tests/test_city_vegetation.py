import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tools.city_design import run as design
from tools.city_finish import PALETTE, furniture_geometry, run as finish
from tools.city_package import digest, valid_foliage_wind, validate
from tools.city_vegetation import VARIANTS, load_profile, place_tree_wells, run, tree_geometry
from tools.city_wayfinding import scene_constraints
from shapely.geometry import Polygon
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.regularized_building import mesh_quality
from tools.visual_primitives import ellipsoid_faces


def welded(faces):
    points, triangles, lookup = [], [], {}
    for face in faces:
        indices = []
        for p in face:
            key = tuple(np.asarray(p, dtype=np.float32))
            if key not in lookup:
                lookup[key] = len(points)
                points.append(key)
            indices.append(lookup[key])
        triangles.append(indices)
    return np.asarray(points), np.asarray(triangles)


class VegetationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        design(ROOT / "examples/demo_city/city.json", ROOT / "examples/design_plan.json", cls.folder / "designed", True)
        finish(cls.folder / "designed/city.json", cls.folder / "finished", acknowledge=True)
        cls.source = cls.folder / "finished/city.json"
        cls.before = validate(cls.source)
        cls.source_report = read_json(cls.source.parent / "finish/report.json")
        cfg = read_json(ROOT / "config/vegetation_profile.json")
        cfg["coverage"]["enabled"] = False
        cls.profile_path = cls.folder / "profile.json"
        write_json(cls.profile_path, cfg)
        cls.output = cls.folder / "vegetation"
        cls.report = run(cls.source, cls.output, cls.profile_path)
        cls.after = validate(cls.output / "city.json")
        cls.cfg = load_profile(cls.profile_path)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_every_inherited_asset_and_architecture_map_paving_profile_unchanged(self):
        for path, sha in self.before["files"].items():
            self.assertEqual(digest(self.source.parent / path), sha)
            self.assertEqual(digest(self.output / path), sha)
        self.assertEqual(self.before["visual_overrides"], self.after["visual_overrides"])
        self.assertEqual(self.before["presentation"], self.after["presentation"])
        self.assertFalse(self.report["collision_changed"])
        self.assertFalse(self.report["source_map_changed"])
        self.assertEqual(self.report["new_placements"], 0)

    def test_existing_placements_frames_and_ground_bases_are_preserved(self):
        for tree in self.report["trees"]:
            old = self.source_report["instances_data"][tree["source_index"]]
            for key in ("position", "footprint", "tangent", "outward"):
                self.assertEqual(tree[key], old[key])
            self.assertEqual(tree["base_y"], self.source_report["source_paving_y"])
            gltf = read_json(self.output / tree["scene"])
            from tools.city_finish import gltf_triangles
            new = gltf_triangles(self.output / tree["scene"], "Vegetation_stone")
            actual = sorted(tuple(np.round(np.array(p)+[tree["position"][0], tree["base_y"], tree["position"][1]], 5))
                            for tri in new for p in tri)
            faces = [s[1] for s in furniture_geometry([old], tree["base_y"]) if s[0].startswith("stone_")]
            expected = sorted(tuple(np.round(p, 5)) for f in faces for p in
                              [f[0], f[1], f[2], f[0], f[2], f[3]])
            self.assertEqual(actual, expected)
            self.assertNotIn("textures", gltf)

    def test_non_planter_furniture_regenerates_identically_from_original_records(self):
        remaining = [i for i in self.source_report["instances_data"] if i["kind"] != "planter"]
        expected = self.folder / "expected_furniture.gltf"
        export_gltf(furniture_geometry(remaining, self.source_report["source_paving_y"]), expected,
                    batch_prefixes={r+"_": "Furniture_"+r for r in PALETTE})
        self.assertEqual(digest(expected), digest(self.output / "vegetation/finish_furniture.gltf"))
        self.assertFalse(self.report["non_planter_furniture_changed"])
        self.assertFalse(any(layer["scene"] == "finish/furniture.gltf" for layer in self.after["visual_layers"]))

    def test_all_silhouettes_differ_with_finite_nondegenerate_bounded_geometry(self):
        silhouettes = []
        for variant in VARIANTS:
            faces = tree_geometry(variant, self.cfg["leaf_palettes"][0], self.cfg["flower_colors"][0], self.cfg["bark"])
            points = np.array([p for f in faces for p in f[1]])
            self.assertTrue(np.isfinite(points).all())
            self.assertLessEqual(points[:, 1].max(), 4.6)
            self.assertGreaterEqual(points[:, 1].min(), 0)
            self.assertLessEqual(np.abs(points[:, 0]).max()+.06, 1)
            self.assertLessEqual(np.abs(points[:, 2]).max()+.06, .85)
            for _, vertices, _, _ in faces:
                v = np.asarray(vertices, dtype=np.float32)
                self.assertGreater(np.linalg.norm(np.cross(v[1]-v[0], v[2]-v[0])), 1e-8)
            silhouettes.append(points[:, 1].max())
        self.assertEqual(len(set(silhouettes)), 3)

    def test_shared_ellipsoids_are_closed_outward_float32_solids(self):
        for sides, bands in ((6, 4), (10, 6), (12, 8)):
            v, t = welded(ellipsoid_faces([.1, 3.4, -.2], [.8, 1.1, .7], sides, bands))
            quality = mesh_quality(v, t)
            self.assertEqual(quality["boundary_edges"], 0)
            self.assertEqual(quality["nonmanifold_edges"], 0)
            self.assertGreater(quality["signed_volume_m3"], 0)
        for radii in ([0, 1, 1], [float("nan"), 1, 1]):
            with self.assertRaises(ValueError):
                ellipsoid_faces([0, 0, 0], radii)

    def test_wind_is_explicit_bounded_and_planters_are_not_duplicated(self):
        layers = [l for l in self.after["visual_layers"] if "foliage_wind" in l]
        self.assertEqual(len(layers), len(self.report["trees"]))
        for layer in layers:
            self.assertTrue(valid_foliage_wind(layer["foliage_wind"]))
            self.assertLessEqual(layer["foliage_wind"]["amplitude_m"], .06)
        for settings in ({"amplitude_m": True, "speed": .5, "phase": 0},
                         {"amplitude_m": .2, "speed": .5, "phase": 0},
                         {"amplitude_m": .04, "speed": float("nan"), "phase": 0},
                         {"amplitude_m": .04, "speed": .5, "phase": 0, "script": "anything"}):
            self.assertFalse(valid_foliage_wind(settings))

    def test_deterministic_geometry_palette_phase_and_package_hashes(self):
        output = self.folder / "again"
        again = run(self.source, output, self.profile_path)
        self.assertEqual(again, self.report)
        self.assertEqual(validate(output / "city.json")["files"], self.after["files"])

    def test_profile_and_repeat_output_guards(self):
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source, self.output)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output / "city.json", self.folder / "repeat")
        for key, value in (("maximum_trees", True), ("triangle_budget", 1000000), ("variants", ["rounded"])):
            cfg = copy.deepcopy(self.cfg)
            cfg[key] = value
            write_json(self.folder / "invalid.json", cfg)
            with self.assertRaises(ValueError):
                load_profile(self.folder / "invalid.json")

    def test_new_coverage_uses_full_paved_clearances_and_is_deterministic(self):
        cfg = load_profile(ROOT / "config/vegetation_profile.json")["coverage"]
        data = read_json(self.source.parent / self.before["map"])
        items, report = place_tree_wells(self.source, self.before, data, cfg)
        self.assertTrue(items, "coverage pass must add actual trees, not only restyle existing ones")
        self.assertEqual(items, place_tree_wells(self.source, self.before, data, cfg)[0])
        constraints = scene_constraints(self.source, self.before, data)
        placed = []
        for item in items:
            foot = Polygon(item["footprint"])
            self.assertTrue(constraints["paving"].covers(foot.buffer(.08)))
            self.assertFalse(foot.intersects(constraints["walking"]))
            self.assertFalse(foot.intersects(constraints["apron"].buffer(.5)))
            self.assertGreaterEqual(foot.distance(constraints["roads"]), cfg["road_clearance_m"])
            self.assertGreaterEqual(foot.distance(constraints["buildings"]), cfg["building_clearance_m"])
            self.assertGreaterEqual(foot.distance(constraints["occupied"]), 2)
            self.assertTrue(all(foot.distance(p) >= cfg["minimum_tree_spacing_m"] for p in placed))
            placed.append(foot)

    def test_new_well_base_and_trunk_reach_ground_without_expanding_footprint(self):
        surfaces = tree_geometry("rounded", self.cfg["leaf_palettes"][0], self.cfg["flower_colors"][0], self.cfg["bark"], "well")
        base = np.array([p for s in surfaces if s[0].startswith(("stone_", "soil_")) for p in s[1]])
        bark = np.array([p for s in surfaces if s[0].startswith("bark_") for p in s[1]])
        self.assertLessEqual(np.abs(base[:, [0, 2]]).max(), .32)
        self.assertLessEqual(base[:, 1].max(), .06)
        self.assertAlmostEqual(bark[:, 1].min(), .05)


if __name__ == "__main__":
    unittest.main()

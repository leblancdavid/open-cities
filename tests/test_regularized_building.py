import base64
import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, Polygon

from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import build, export, mesh_quality, run, validate_config, wall_features


def fixture_building(concave=False):
    ring = [[0, 0], [14, 0], [14, 6], [7, 6], [7, 13], [0, 13]] if concave else [
        [0, 0], [12, 0], [12, 10], [0, 10]]
    return dict(id="osm/way/386061225", footprint=[[x, 0, z] for x, z in ring],
                height_m=12, height_source="synthetic unit-test height",
                properties={"building:levels": "4", "name": "Synthetic unit-test building"})


def accessor(gltf, binary, index):
    spec = gltf["accessors"][index]
    view = gltf["bufferViews"][spec["bufferView"]]
    width = {"VEC3": 3, "SCALAR": 1}[spec["type"]]
    dtype = {5126: "<f4", 5125: "<u4"}[spec["componentType"]]
    return np.frombuffer(binary, dtype=dtype, count=spec["count"]*width,
                         offset=view.get("byteOffset", 0)+spec.get("byteOffset", 0)).reshape(-1, width)


class RegularizedBuildingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = read_json(ROOT / "config/regularized_building.json")
        cls.result = build(fixture_building(), cls.cfg)

    def test_single_watertight_oriented_shell_with_architectural_details(self):
        vertices, triangles, materials, report = self.result
        quality = report["quality"]
        self.assertEqual(quality["connected_components"], 1)
        self.assertEqual(quality["boundary_edges"], 0)
        self.assertEqual(quality["nonmanifold_edges"], 0)
        self.assertEqual(quality["euler_characteristic"], 2)
        self.assertGreater(quality["signed_volume_m3"], 1000)
        self.assertEqual(set(materials), set(self.cfg["palette"]))
        self.assertGreater(report["feature_count"], 20)
        self.assertGreater(len(set(vertices[:, 1])), 10)
        self.assertLess(len(triangles), self.cfg["triangle_budget"])

    def test_no_random_geometry_and_original_base_footprint_preserved(self):
        vertices, triangles, materials, report = self.result
        second = build(fixture_building(), self.cfg)
        np.testing.assert_array_equal(vertices, second[0])
        np.testing.assert_array_equal(triangles, second[1])
        self.assertEqual(materials, second[2])
        self.assertAlmostEqual(Polygon(report["base_footprint_local"]).area, 120)
        self.assertEqual(float(vertices[:, 1].min()), 0)
        self.assertEqual(float(vertices[:, 1].max()), 12)
        original = Polygon(report["base_footprint_local"])
        for point in vertices[vertices[:, 1] == 0]:
            self.assertLess(original.boundary.distance(Point(point[[0, 2]])), 1e-6)

    def test_concave_footprint_is_not_filled_with_a_convex_hull(self):
        vertices, triangles, materials, report = build(fixture_building(True), self.cfg)
        original = Polygon(report["base_footprint_local"])
        self.assertLess(original.area, original.convex_hull.area)
        allowed = original.buffer(0.041, join_style="mitre")
        for face, material in zip(triangles, materials):
            if material == "roof":
                triangle = Polygon(vertices[face][:, [0, 2]])
                self.assertLess(triangle.difference(allowed).area, 1e-7)
        self.assertEqual(report["quality"]["boundary_edges"], 0)

    def test_open_duplicate_flipped_and_degenerate_triangles_rejected(self):
        v, t, _, _ = self.result
        with self.assertRaisesRegex(ValueError, "Open"):
            mesh_quality(v, t[:-1])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            mesh_quality(v, np.vstack([t, t[0]]))
        reversed_face = t.copy()
        reversed_face[0] = reversed_face[0][::-1]
        with self.assertRaisesRegex(ValueError, "winding"):
            mesh_quality(v, reversed_face)
        collapsed = t.copy()
        collapsed[0, 1] = collapsed[0, 0]
        with self.assertRaisesRegex(ValueError, "Degenerate"):
            mesh_quality(v, collapsed)

    def test_disconnected_geometry_is_not_accepted_as_one_building(self):
        v, t, _, _ = self.result
        with self.assertRaisesRegex(ValueError, "connected"):
            mesh_quality(np.vstack([v, v+[40, 0, 0]]), np.vstack([t, t+len(v)]))

    def test_regular_bays_and_high_level_detail_not_noisy_samples(self):
        features, piers, cuts = wall_features(20, 12, 4, True, self.cfg)
        signs = [f for f in features if f["kind"] == "sign"]
        centers = np.array([(f["left"]+f["right"])/2 for f in signs])
        np.testing.assert_allclose(np.diff(centers), 5)
        self.assertEqual(len(piers), 3)
        self.assertEqual(sum(f["kind"] == "door" for f in features), 1)
        self.assertEqual(wall_features(2, 12, 4, False, self.cfg), ([], [], []))

    def test_invalid_noisy_or_unbounded_profiles_rejected(self):
        for key, value in (("frame_bevel_m", 0.0001), ("cornice_outset_m", 1),
                           ("bay_spacing_m", float("nan")), ("max_bays_per_edge", 100)):
            cfg = copy.deepcopy(self.cfg)
            cfg[key] = value
            with self.assertRaises(ValueError):
                validate_config(cfg)
        cfg = copy.deepcopy(self.cfg)
        cfg["triangle_budget"] = 10
        with self.assertRaisesRegex(ValueError, "triangle budget"):
            build(fixture_building(), cfg)

    def test_invalid_footprints_and_heights_rejected(self):
        building = fixture_building()
        building["footprint"].reverse()
        with self.assertRaisesRegex(ValueError, "CCW"):
            build(building, self.cfg)
        for height in (float("nan"), 100):
            building = fixture_building()
            building["height_m"] = height
            with self.assertRaises(ValueError):
                build(building, self.cfg)

    def test_export_keeps_geometry_closed_and_normals_finite_after_material_splits(self):
        v, t, materials, _ = self.result
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "building.gltf"
            export(v, t, materials, self.cfg, path)
            gltf = read_json(path)
            binary = base64.b64decode(gltf["buffers"][0]["uri"].split(",", 1)[1])
            self.assertEqual(len(gltf["nodes"]), 1)
            self.assertNotIn("textures", gltf)
            self.assertNotIn("images", gltf)
            welded, points, faces = {}, [], []
            for primitive in gltf["meshes"][0]["primitives"]:
                positions = accessor(gltf, binary, primitive["attributes"]["POSITION"])
                normals = accessor(gltf, binary, primitive["attributes"]["NORMAL"])
                indices = accessor(gltf, binary, primitive["indices"]).reshape(-1, 3)
                self.assertTrue(np.isfinite(normals).all())
                np.testing.assert_allclose(np.linalg.norm(normals, axis=1), 1, atol=1e-6)
                mapping = []
                for point in positions:
                    key = tuple(map(float, point))
                    if key not in welded:
                        welded[key] = len(points)
                        points.append(point)
                    mapping.append(welded[key])
                faces.extend(np.asarray(mapping)[indices])
            quality = mesh_quality(np.asarray(points), np.asarray(faces))
            self.assertEqual(quality["triangles"], len(t))
            self.assertEqual(quality["boundary_edges"], 0)
            self.assertTrue(all(not material["doubleSided"] for material in gltf["materials"]))

    def test_private_output_gate_provenance_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source, cfg_path = folder / "map.json", folder / "profile.json"
            write_json(source, dict(provenance=dict(kind="OSM_MAP_BLOCKOUT"), buildings=[fixture_building()]))
            write_json(cfg_path, self.cfg)
            before = source.read_bytes()
            output = folder / "preview"
            with self.assertRaisesRegex(ValueError, "allow-private"):
                run(source, cfg_path, output)
            self.assertFalse(output.exists())
            report = run(source, cfg_path, output, True)
            self.assertFalse(report["depth_mesh_used"])
            self.assertFalse(report["photo_textures_used"])
            self.assertFalse(report["inference_ran"])
            self.assertFalse(report["active_map_modified"])
            self.assertFalse(report["permission_to_integrate_with_map"])
            self.assertTrue((output / "preview.gd").exists())
            self.assertTrue((output / "project.godot").exists())
            self.assertEqual(source.read_bytes(), before)
            with self.assertRaisesRegex(ValueError, "empty"):
                run(source, cfg_path, output, True)

    def test_real_reno_preview_meets_budget_without_changing_active_assets(self):
        path = ROOT / "cities/reno/map.json"
        if not path.is_file():
            self.skipTest("Optional local Reno city package is not installed")
        before = path.read_bytes()
        source = read_json(path)
        building = next(b for b in source["buildings"] if b["id"] == self.cfg["building_id"])
        _, _, _, report = build(building, self.cfg)
        self.assertEqual(report["quality"]["connected_components"], 1)
        self.assertLess(report["quality"]["triangles"], self.cfg["triangle_budget"])
        self.assertEqual(report["levels"], 4)
        self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

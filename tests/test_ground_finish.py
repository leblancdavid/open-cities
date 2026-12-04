import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from tools.city_design import run as design_city
from tools.city_elevation import accessor, load_scene
from tools.city_finish import run as finish_city
from tools.city_package import digest, validate
from tools.gltf_mesh import set_mesh
from tools.ground_finish import build
from tools.paving_uv import aligned_regions, align_preserving_surface, region_coordinates, road_charts
from tools.reconstruct import ROOT, read_json, write_json
from tools.scenery_materials import build as finish_scenery


class GroundFinishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        designed = cls.folder / "designed"
        design_city(ROOT / "examples/demo_city/city.json", ROOT / "examples/design_plan.json", designed, True)
        finished = cls.folder / "finished"
        finish_city(designed / "city.json", finished, acknowledge=True)
        cls.source = cls.folder / "scenery"
        finish_scenery(finished / "city.json", cls.source, retrofit=True)
        cls.city = validate(cls.source / "city.json")
        cls.map = read_json(cls.source / cls.city["map"])
        cls.street = next(e for e in cls.city["visual_overrides"] if "mapped_roads" in e["original_visual_names"]
                          or any(n.startswith("road_") for n in e["original_visual_names"]))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_upgrade_preserves_every_inherited_file_map_terrain_and_placement(self):
        output = self.folder / "upgraded"
        report = build(self.source / "city.json", output, retrofit=True)
        result = validate(output / "city.json")
        for relative, sha in self.city["files"].items():
            self.assertEqual(digest(output / relative), sha)
        for field in ("map", "visual_layers", "georeference"):
            self.assertEqual(result.get(field), self.city.get(field))
        self.assertTrue(report["changed_surfaces"])
        self.assertTrue(report["terrain_preserved"])
        self.assertFalse(report["collision_changed"])
        self.assertLess(report["paving"]["symmetric_difference_m2"], .02)
        self.assertGreater(report["paving"]["charts"], 0)
        coverage = read_json(output / result["scenery_finish"])
        for row in coverage["assignments"]:
            if row["material_name"] == "sidewalk":
                self.assertEqual(row["selection"]["material"], "concrete_paving_v2")
                self.assertTrue(row["scene"].startswith("ground_finish/"))
        with self.assertRaisesRegex(ValueError, "new and separate"):
            build(self.source / "city.json", output, retrofit=True)

    def test_inherited_reviewed_finishes_require_explicit_upgrade(self):
        output = self.folder / "preserved"
        report = build(self.source / "city.json", output)
        result = validate(output / "city.json")
        self.assertEqual(report["changed_surfaces"], [])
        self.assertIsNone(report["paving"])
        self.assertEqual(result["visual_overrides"], self.city["visual_overrides"])

    def test_new_build_policy_finishes_only_eligible_scenes(self):
        output = self.folder / "automatic"
        report = build(self.source / "city.json", output, inherited_scenes=set())
        self.assertTrue(report["changed_surfaces"])
        self.assertIsNotNone(report["paving"])

    def test_junction_regions_are_affine_not_mixed_uv_frames(self):
        data = {"roads": [
            dict(id="fixture/east-west", centerline=[[-20, .025, 0], [20, .025, 0]], width_m=6),
            dict(id="fixture/north-south", centerline=[[0, .025, -20], [0, .025, 20]], width_m=6)]}
        road_area = unary_union([LineString([(p[0], p[2]) for p in r["centerline"]]).buffer(3)
                                for r in data["roads"]])
        paving = box(-14, -14, 14, 14).difference(road_area)
        regions = aligned_regions(paving, road_charts(data, [r["id"] for r in data["roads"]]))
        junctions = [r for r in regions if r["kind"] == "junction"]
        self.assertTrue(junctions)
        for region in junctions:
            p = np.array(region["area"].representative_point().coords[0])
            a, b = p+np.array([.1, .2]), p-np.array([.1, .2])
            np.testing.assert_allclose(region_coordinates(region, p),
                (np.array(region_coordinates(region, a))+region_coordinates(region, b))/2, atol=1e-10)
        self.assertLess(paving.symmetric_difference(unary_union([r["area"] for r in regions])).area, 1e-7)

    def test_sloped_paving_keeps_exact_height_field_and_other_primitives(self):
        source = self.source / self.street["scene"]
        gltf, buffers = load_scene(source)
        node = next(n for n in gltf["nodes"] if n.get("name") == "sidewalk")
        primitive = gltf["meshes"][node["mesh"]]["primitives"][0]
        positions = accessor(gltf, buffers, primitive["attributes"]["POSITION"]).copy()
        positions[:, 1] = .12+.025*positions[:, 0]-.013*positions[:, 2]
        normal = np.array([-.025, 1, .013])
        normal /= np.linalg.norm(normal)
        indices = accessor(gltf, buffers, primitive["indices"])
        uvs = accessor(gltf, buffers, primitive["attributes"]["TEXCOORD_0"]) if "TEXCOORD_0" in primitive["attributes"] else positions[:, [0, 2]]
        set_mesh(gltf, "sidewalk", positions, np.tile(normal, (len(positions), 1)), indices, uvs=uvs)
        sloped = self.folder / "sloped.gltf"
        write_json(sloped, gltf)
        aligned = self.folder / "sloped_aligned.gltf"
        report = align_preserving_surface(sloped, aligned, self.map, [r["id"] for r in self.map["roads"]])
        after, data = load_scene(aligned)
        node = next(n for n in after["nodes"] if n.get("name") == "sidewalk")
        prim = after["meshes"][node["mesh"]]["primitives"][0]
        vertices = accessor(after, data, prim["attributes"]["POSITION"])
        np.testing.assert_allclose(vertices[:, 1], .12+.025*vertices[:, 0]-.013*vertices[:, 2], atol=1e-6)
        self.assertGreater(np.ptp(vertices[:, 1]), .3)
        self.assertEqual(report["maximum_height_error_m"], 0)
        for before_node in gltf["nodes"]:
            if before_node.get("name") != "sidewalk" and "mesh" in before_node:
                self.assertEqual(after["meshes"][before_node["mesh"]], gltf["meshes"][before_node["mesh"]])

    def test_reordered_road_features_keep_same_regions_and_uvs(self):
        first = self.folder / "ordered.gltf"
        second = self.folder / "reordered.gltf"
        ids = [r["id"] for r in self.map["roads"]]
        align_preserving_surface(self.source / self.street["scene"], first, self.map, ids)
        data = copy.deepcopy(self.map)
        data["roads"].reverse()
        align_preserving_surface(self.source / self.street["scene"], second, data, ids[::-1])
        self.assertEqual(digest(first), digest(second))

    def test_bad_budget_does_not_publish_partial_asset(self):
        output = self.folder / "over_budget.gltf"
        with self.assertRaisesRegex(ValueError, "budget"):
            align_preserving_surface(self.source / self.street["scene"], output, self.map,
                                     [r["id"] for r in self.map["roads"]], triangle_budget=100)
        self.assertFalse(output.exists())

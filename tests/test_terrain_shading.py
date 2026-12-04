import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tests.test_terrain_elevation import fixture
from tools.city_elevation import accessor, load_scene
from tools.city_package import build as package, validate, digest
from tools.map_layout import run
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.terrain_elevation import SupportGrid
from tools.terrain_shading import build, smooth_scene, support_normals


class TerrainShadingTests(unittest.TestCase):
    def test_normals_are_unit_upward_and_match_a_plane(self):
        grid = SupportGrid(fixture())
        result = support_normals([[0, 0, 0], [48, 1, 12], [-72, 0, -24]], grid, 12)
        expected = np.array([-.025, 1, -.01])
        expected /= np.linalg.norm(expected)
        self.assertTrue(np.allclose(result, expected))
        self.assertTrue(np.allclose(np.linalg.norm(result, axis=1), 1))
        with self.assertRaisesRegex(ValueError, "radius"):
            support_normals([[0, 0, 0]], grid, 0)

    def test_duplicate_and_t_junction_vertices_get_identical_normals(self):
        grid_data = fixture()
        grid_data["heights_m"] = [[100+.002*abs(-240+x*12)+.003*abs(-240+z*12)
                                  for x in range(41)] for z in range(41)]
        grid = SupportGrid(grid_data)
        positions = [[0, 0, 0], [0, 0, 0], [0, 0, 0], [12, 0, 0], [-12, 0, 0]]
        normals = support_normals(positions, grid, 12)
        self.assertTrue(np.array_equal(normals[0], normals[1]))
        self.assertTrue(np.array_equal(normals[1], normals[2]))
        self.assertTrue(np.allclose(normals[0], [0, 1, 0]))
        self.assertGreater(normals[-1][0], normals[-2][0])

    def test_only_ground_normal_accessor_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/"scene.gltf"
            export_gltf([
                ("inferred_land", [[0, 0, 0], [0, 0, 24], [24, 0, 0]], [.3, .5, .3], True),
                ("inferred_banks", [[0, 0, 0], [24, 0, 0], [0, -3, 0]], [.3, .5, .3], True),
                ("wall", [[0, 0, 0], [24, 0, 0], [0, 10, 0]], [.6, .5, .4], True)],
                path)
            gltf, buffers = load_scene(path)
            before = copy.deepcopy(gltf)
            report = smooth_scene(gltf, buffers, SupportGrid(fixture()))
            self.assertEqual([m["mesh"] for m in report["meshes"]], ["inferred_land"])
            self.assertEqual(gltf["nodes"], before["nodes"])
            self.assertEqual(gltf["materials"], before["materials"])
            self.assertEqual(gltf["meshes"][1:], before["meshes"][1:])
            a = before["meshes"][0]["primitives"][0]
            b = gltf["meshes"][0]["primitives"][0]
            self.assertEqual(a["indices"], b["indices"])
            self.assertEqual(a["attributes"]["POSITION"], b["attributes"]["POSITION"])
            self.assertNotEqual(a["attributes"]["NORMAL"], b["attributes"]["NORMAL"])

    def test_imported_dem_uses_shared_smooth_policy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_json(root/"source/layout.geojson", read_json(ROOT/"examples/map_fixture/layout.geojson"))
            write_json(root/"source/manifest.json", {
                **read_json(ROOT/"examples/map_fixture/manifest.json"), "elevation": "elevation/elevation.json"})
            write_json(root/"source/elevation/elevation.json", fixture())
            result = run(root/"source/layout.geojson", root/"source/manifest.json",
                         root/"layout", read_json(ROOT/"config/map.json"))
            self.assertEqual(result["terrain"]["rendering"]["policy"], "support_gradient_normals_v1")
            package(root/"layout", root/"city", "terrain", "Terrain")
            before = validate(root/"city/city.json")
            report = build(root/"city/city.json", root/"smooth")
            after = validate(root/"smooth/city.json")
            self.assertFalse(report["collision_changed"])
            self.assertEqual(before["map"], after["map"])
            for name, expected in before["files"].items():
                self.assertEqual(digest(root/"smooth"/name), expected)
            self.assertEqual(before["visual_overrides"], after["visual_overrides"])
            self.assertNotEqual(before["scene"], after["scene"])
            # The active map, including support state and collision, is byte-identical.
            self.assertEqual((root/"city"/before["map"]).read_bytes(),
                             (root/"smooth"/after["map"]).read_bytes())


if __name__ == "__main__":
    unittest.main()

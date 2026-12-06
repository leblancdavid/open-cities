import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from tests.test_terrain_elevation import fixture, tile_payload
from tools.city_elevation import build, conform_scene, load_scene, accessor
from tools.city_package import build as package, digest, validate
from tools.map_layout import build_layout, run
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.terrain_conform import conform_faces, conform_map, split_triangle, support_field
from tools.terrain_elevation import SupportGrid, acquire_for_area


def river_fixture():
    data = read_json(ROOT/"examples/map_fixture/layout.geojson")
    data["features"][-1]["properties"].update(bridge="yes", layer="1")
    data["features"].append(dict(type="Feature", id="fixture/water", properties={"natural": "water"},
        geometry=dict(type="Polygon", coordinates=[[[-.00055, -.00003], [.00055, -.00003],
                                                   [.00055, .00003], [-.00055, .00003],
                                                   [-.00055, -.00003]]])))
    return data, read_json(ROOT/"examples/map_fixture/manifest.json"), read_json(ROOT/"config/map.json")


class CityElevationTests(unittest.TestCase):
    def test_protected_profiles_and_feature_order(self):
        data, manifest, cfg = river_fixture()
        _, baseline = build_layout(data, manifest, cfg)
        source = fixture()
        field = support_field(baseline, source)
        migrated = conform_map(baseline, SupportGrid(field))
        self.assertEqual(baseline["water"], migrated["water"])
        self.assertEqual(baseline["bridge_rails"], migrated["bridge_rails"])
        for before, after in zip(baseline["buildings"], migrated["buildings"]):
            self.assertEqual([p[::2] for p in before["footprint"]], [p[::2] for p in after["footprint"]])
            self.assertEqual(before["height_m"], after["height_m"])
        shuffled = copy.deepcopy(baseline)
        shuffled["buildings"].reverse()
        self.assertEqual(field["heights_m"], support_field(shuffled, source)["heights_m"])

    def test_expansion_support_is_immutable_even_when_source_changes(self):
        _, report = build_layout(*river_fixture())
        elevation = fixture()
        first = support_field(report, elevation)
        changed = copy.deepcopy(elevation)
        changed["heights_m"] = (np.asarray(changed["heights_m"])+20).tolist()
        second = support_field(report, changed, previous=first)
        self.assertEqual(first["heights_m"], second["heights_m"])
        changed["vertical_origin_m"] += 1
        with self.assertRaisesRegex(ValueError, "vertical reference"):
            support_field(report, changed, previous=first)

    def test_triangle_splits_preserve_xz_area_and_uvs(self):
        grid = SupportGrid(fixture())
        vertices = [[-35, 0, -15], [60, 0, -15], [-35, 0, 50]]
        uv = [[p[0]/10, p[2]/10] for p in vertices]
        output = list(split_triangle(vertices, grid, uv))
        area = sum(abs(float(np.cross(t[1, :3]-t[0, :3], t[2, :3]-t[0, :3])[1]))/2
                   for t in output)
        self.assertAlmostEqual(area, 95*65/2, places=5)
        self.assertGreater(len(output), 10)
        for tri in output:
            self.assertTrue(np.allclose(tri[:, 3:5], tri[:, [0, 2]]/10))

    def test_conformed_faces_exclude_grid_slivers_that_collapse_in_gltf(self):
        grid = SupportGrid(fixture())
        face = [[-120.0000001, 0, -20], [-100, 0, -20], [-120.0000001, 0, -5]]
        conformed = conform_faces([face], grid)
        self.assertLess(len(conformed), len(list(split_triangle(face, grid))))
        area = sum(abs(np.cross(np.subtract(b, a), np.subtract(c, a))[1])/2
                   for a, b, c in conformed)
        self.assertAlmostEqual(area, 150, places=4)
        with tempfile.TemporaryDirectory() as temporary:
            surfaces = [("roof", face, [.3, .3, .3], True) for face in conformed]
            output = Path(temporary)/"out.gltf"
            export_gltf(surfaces, output)
            self.assertTrue(output.exists())

    def test_deduplicated_export_keeps_triangle_order_and_hard_edges(self):
        # Coplanar neighboring faces share vertices, but the adjoining vertical
        # face needs its own normal at each shared corner.
        a, b, c, d, e = [0, 0, 0], [0, 0, 2], [2, 0, 0], [2, 0, 2], [0, 2, 0]
        surfaces = [("surface", face, [.3, .3, .3], True)
                    for face in ([a, b, c], [c, b, d], [a, e, b])]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            decoded = []
            for compact in (False, True):
                output = root/"out.gltf"
                export_gltf(surfaces, output, deduplicate_vertices=compact)
                gltf, buffers = load_scene(output)
                primitive = gltf["meshes"][0]["primitives"][0]
                indices = accessor(gltf, buffers, primitive["indices"]).reshape(-1)
                vertices, normals = (accessor(gltf, buffers, primitive["attributes"][attr])
                                     for attr in ("POSITION", "NORMAL"))
                decoded.append((vertices[indices], normals[indices]))
                self.assertEqual(len(vertices), 7 if compact else 9)
            for before, after in zip(*decoded):
                np.testing.assert_array_equal(before, after)

    def test_mesh_drape_keeps_material_and_exact_support(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            export_gltf([("road", [[-35, .025, -15], [60, .025, -15], [-35, .025, 50]],
                          [.2, .2, .2], True)], folder/"source.gltf")
            before = read_json(folder/"source.gltf")
            field = SupportGrid(fixture())
            conform_scene(folder/"source.gltf", folder/"output.gltf", field)
            after, buffers = load_scene(folder/"output.gltf")
            self.assertEqual(before["materials"], after["materials"])
            primitive = after["meshes"][0]["primitives"][0]
            positions = accessor(after, buffers, primitive["attributes"]["POSITION"])
            for x, y, z in positions:
                self.assertAlmostEqual(y, field.height(x, z)+.025, places=4)

    def test_new_river_import_and_inherited_expansion_state(self):
        data, manifest, cfg = river_fixture()
        elevation = fixture()
        _, before = build_layout(data, manifest, cfg, elevation)
        data["features"].reverse()
        _, expanded = build_layout(data, manifest, cfg, elevation, before["terrain"]["support_grid"])
        self.assertEqual(before["water"], expanded["water"])
        self.assertEqual(before["roads"], expanded["roads"])
        self.assertEqual(before["buildings"], expanded["buildings"])

    def test_package_migration_preserves_all_source_assets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, manifest, cfg = river_fixture()
            write_json(root/"input/layout.geojson", data)
            write_json(root/"input/manifest.json", manifest)
            run(root/"input/layout.geojson", root/"input/manifest.json", root/"layout", cfg)
            package(root/"layout", root/"city", "synthetic", "Synthetic")
            before = validate(root/"city/city.json")
            write_json(root/"source/elevation.json", fixture())
            result = build(root/"city/city.json", root/"candidate", root/"source/elevation.json")
            after = validate(root/"candidate/city.json")
            self.assertTrue(result["source_assets_preserved"])
            for name, expected in before["files"].items():
                self.assertEqual(expected, digest(root/"candidate"/name))
                self.assertEqual(expected, digest(root/"city"/name))
            self.assertEqual(before["files"].items() & after["files"].items(), before["files"].items())
            self.assertNotEqual(before["map"], after["map"])
            from tools.city_pipeline import plan
            choices = plan(root/"candidate/city.json")
            self.assertIn("terrain_state", choices)
            write_json(root/"choices.json", choices)
            with self.assertRaisesRegex(ValueError, "require DEM terrain"):
                plan(root/"city/city.json", state_path=root/"choices.json")
            with self.assertRaisesRegex(ValueError, "already has elevation"):
                build(root/"candidate/city.json", root/"double", root/"source/elevation.json")
            self.assertFalse((root/"double").exists())

    def test_expansion_acquisition_reuses_origin_profile_and_support(self):
        data, manifest, cfg = river_fixture()
        _, report = build_layout(data, manifest, cfg)
        old = fixture()
        old["processing"].update(zoom=12, buffer_m=100)
        old["provenance"]["source_tiles"] = []
        support = support_field(report, old)
        with tempfile.TemporaryDirectory() as temporary:
            with patch("tools.terrain_elevation.load_city_state", return_value=(old, support)), \
                    patch("tools.terrain_elevation.download_tile", return_value=tile_payload(100)):
                # acquire's injected fetch avoids network in synthetic tests.
                from tools.terrain_elevation import acquire
                def local_acquire(bounds, origin, output, settings):
                    return acquire(bounds, origin, output, settings, lambda _: tile_payload(100))
                with patch("tools.terrain_elevation.acquire", side_effect=local_acquire):
                    result = acquire_for_area(data, [-.0006, -.0006, .0006, .0006],
                                              [0, 0], temporary, previous_city="fixture/city.json")
            self.assertEqual(result["vertical_origin_m"], old["vertical_origin_m"])
            self.assertEqual(read_json(Path(temporary)/"previous_support.json"), support)
            grid = SupportGrid(result)
            self.assertEqual(grid.height(0, 0), SupportGrid(old).height(0, 0))
            self.assertEqual(result["inheritance"]["policy"], "immutable_overlapping_source_and_support")


if __name__ == "__main__":
    unittest.main()

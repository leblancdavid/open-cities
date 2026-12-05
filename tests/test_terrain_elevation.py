import copy
from io import BytesIO
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from tools.city_package import build as package, validate
from tools.map_layout import build_layout, run
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_elevation import SupportGrid, acquire, decode_tile, settings


def tile_payload(height=123):
    pixels = np.empty((256, 256, 3), dtype=np.uint8)
    value = height+32768
    pixels[:, :, 0] = math.floor(value/256)
    pixels[:, :, 1] = math.floor(value % 256)
    pixels[:, :, 2] = math.floor((value % 1)*256)
    stream = BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    return stream.getvalue()


def fixture(slope=.025, origin=None):
    # A broad, invented sloped DEM in meters; no real-city data.
    return dict(schema_version=1, provider="synthetic", origin_lon_lat=origin or [0, 0],
                x0=-240, z0=-240, spacing_m=12, vertical_origin_m=100,
                heights_m=[[100+slope*(-240+12*x)+.01*(-240+12*z)
                            for x in range(41)] for z in range(41)],
                processing={"smoothing_sigma_m": 18},
                provenance=dict(attribution="Synthetic terrain fixture, CC0", source_tiles=[]))


class TerrainTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT / "examples/map_fixture/layout.geojson")
        self.manifest = read_json(ROOT / "examples/map_fixture/manifest.json")
        self.cfg = read_json(ROOT / "config/map.json")

    def test_decode_and_invalid_tiles(self):
        self.assertTrue(np.allclose(decode_tile(tile_payload(-17.25)), -17.25))
        with self.assertRaises(Exception):
            decode_tile(b"not an image")
        stream = BytesIO()
        Image.new("RGBA", (256, 256), (128, 0, 0, 0)).save(stream, format="PNG")
        with self.assertRaisesRegex(ValueError, "missing"):
            decode_tile(stream.getvalue())

    def test_piecewise_planar_not_bilinear(self):
        grid_data = fixture()
        grid_data.update(x0=0, z0=0, heights_m=[[100, 100], [100, 112]])
        grid = SupportGrid(grid_data)
        self.assertEqual(grid.height(3, 3), 0)
        self.assertAlmostEqual(grid.height(9, 9), 6)
        with self.assertRaisesRegex(ValueError, "coverage"):
            grid.height(-1, 0)
        grid_data["heights_m"][0][0] = None
        with self.assertRaisesRegex(ValueError, "missing"):
            SupportGrid(grid_data)

    def test_acquisition_caches_sources_and_stable_grid(self):
        payload = tile_payload(123.25)
        urls = []
        with tempfile.TemporaryDirectory() as tmp:
            cfg = settings()
            first = acquire([-.0004, -.0004, .0004, .0004], [0, 0], Path(tmp)/"one",
                            cfg, lambda url: urls.append(url) or payload)
            second = acquire([-.0006, -.0005, .0006, .0005], [0, 0], Path(tmp)/"two",
                             cfg, lambda url: payload)
            a, b = SupportGrid(first), SupportGrid(second)
            self.assertAlmostEqual(a.height(0, 0), 123.25)
            self.assertEqual(a.height(0, 0), b.height(0, 0))
            self.assertTrue(urls and all(url.startswith("https://") for url in urls))
            self.assertTrue(first["provenance"]["source_tiles"])
            self.assertTrue((Path(tmp)/"one/elevation.json").exists())
            self.assertTrue((Path(tmp)/"one/ATTRIBUTION.md").exists())
            self.assertEqual(first["raw_heights_m"], first["heights_m"])
            with self.assertRaisesRegex(ValueError, "new/empty"):
                acquire([-.0004, -.0004, .0004, .0004], [0, 0], Path(tmp)/"one", cfg, lambda _: payload)

    def test_smoothing_preserves_slope_and_reduces_spike(self):
        def payload(url):
            # Identical global plane on either side of tile edges.
            tx, ty = map(int, url.removesuffix(".png").split("/")[-2:])
            yy, xx = np.mgrid[:256, :256]
            height = 100 + (xx+(tx-2048)*256)*.02 + (yy+(ty-2048)*256)*.01
            # Source spike at a sample near the synthetic origin.
            height[0, 0] += 100
            values = height+32768
            pixels = np.stack([np.floor(values/256), np.floor(values % 256),
                               np.floor((values % 1)*256)], axis=2).astype(np.uint8)
            stream = BytesIO()
            Image.fromarray(pixels).save(stream, format="PNG")
            return stream.getvalue()
        with tempfile.TemporaryDirectory() as tmp:
            result = acquire([-.0004, -.0004, .0004, .0004], [0, 0], tmp, fetch=payload)
            raw = np.asarray(result["raw_heights_m"])
            smooth = np.asarray(result["heights_m"])
            self.assertLess(np.max(smooth), np.max(raw))
            self.assertGreater(np.ptp(smooth), 0)

    def test_ground_roads_buildings_and_spawn_use_same_support(self):
        elevation = fixture()
        grid = SupportGrid(elevation)
        surfaces, report = build_layout(self.data, self.manifest, self.cfg, elevation)
        for face in report["ground_collision_faces"]:
            for x, y, z in face:
                self.assertAlmostEqual(y, grid.height(x, z))
        for face in report["road_collision_faces"]:
            for x, y, z in face:
                self.assertAlmostEqual(y, grid.height(x, z)+.025)
        rendered = [s[1] for s in surfaces if s[0].startswith("elevation_ground_")]
        self.assertEqual(rendered, report["ground_collision_faces"])
        for building in report["buildings"]:
            self.assertEqual(len({p[1] for p in building["footprint"]}), 1)
            self.assertGreater(building["support"]["base_y"], building["support"]["terrain_max_y"])
            self.assertLess(building["foundation"]["collision_bottom_y"], building["support"]["terrain_min_y"])
            self.assertGreater(building["support"]["base_y"]+building["height_m"],
                               building["support"]["terrain_max_y"])
            import re
            prefix = re.sub(r"[^A-Za-z0-9_]", "_", building["id"])+"_inferred_wall_"
            walls = [surface[1] for surface in surfaces if surface[0].startswith(prefix)]
            self.assertTrue(walls)
            for wall in walls:
                self.assertAlmostEqual(min(p[1] for p in wall), building["support"]["base_y"])
                self.assertAlmostEqual(max(p[1] for p in wall), building["support"]["base_y"]+building["height_m"])
        x, y, z = report["spawn"]
        self.assertAlmostEqual(y, grid.height(x, z)+.8)
        self.assertTrue(report["fall_reset_y"] < report["terrain_height_range"][0])
        self.assertFalse(any(s[0] == "inferred_flat_ground" for s in surfaces))
        self.assertEqual(report["terrain"]["status"], "applied")
        self.assertNotIn("flat ground at y=0", report["inferred"])

    def test_feature_order_and_expansion_preserve_support(self):
        elevation = fixture()
        _, before = build_layout(self.data, self.manifest, self.cfg, elevation)
        self.data["features"].reverse()
        _, reordered = build_layout(self.data, self.manifest, self.cfg, elevation)
        self.assertEqual(before, reordered)
        expanded = copy.deepcopy(self.data["features"][0])
        expanded["id"] = "fixture/expansion"
        expanded["geometry"] = dict(type="LineString", coordinates=[[-.001, .0008], [.001, .0008]])
        expanded["properties"] = {"highway": "residential"}
        self.data["features"].append(expanded)
        _, after = build_layout(self.data, self.manifest, self.cfg, elevation)
        self.assertEqual(before["buildings"], after["buildings"])
        lookup = {r["id"]: r for r in after["roads"]}
        self.assertTrue(all(r == lookup[r["id"]] for r in before["roads"]))

    def test_missing_coverage_origin_and_steep_foundations_fail(self):
        for value, message in [(fixture(origin=[1, 0]), "origins differ"), (fixture(1), "foundation")]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                build_layout(self.data, self.manifest, self.cfg, value)
        elevation = fixture()
        elevation["x0"] = 0
        with self.assertRaisesRegex(ValueError, "coverage"):
            build_layout(self.data, self.manifest, self.cfg, elevation)

    def test_water_profile_preserved_and_labeled_inferred(self):
        self.data["features"][-1]["properties"].update(bridge="yes", layer="1")
        self.data["features"].append(dict(id="fixture/water", properties={"natural": "water"},
            geometry=dict(type="Polygon", coordinates=[[[-.00055, -.00003], [.00055, -.00003],
                                                       [.00055, .00003], [-.00055, .00003],
                                                       [-.00055, -.00003]]])))
        _, baseline = build_layout(self.data, self.manifest, self.cfg)
        _, report = build_layout(self.data, self.manifest, self.cfg, fixture())
        self.assertEqual(baseline["water"], report["water"])
        self.assertEqual(baseline["bridge_rails"], report["bridge_rails"])
        self.assertIn("inferred", report["terrain"]["review_required"][0])

    def test_valley_relief_and_shared_road_node(self):
        elevation = fixture()
        elevation["heights_m"] = [[100+.015*abs(-240+x*12)
                                   for x in range(41)] for z in range(41)]
        _, report = build_layout(self.data, self.manifest, self.cfg, elevation)
        grid = SupportGrid(elevation)
        self.assertLess(grid.height(0, 0), grid.height(120, 0))
        nodes = [p for road in report["roads"] for p in road["centerline"]
                 if abs(p[0])+abs(p[2]) < 1e-7]
        self.assertGreaterEqual(len(nodes), 2)
        self.assertTrue(all(abs(p[1]-.025) < 1e-7 for p in nodes))

    def test_cached_tile_tampering_rejected_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"source"
            source.mkdir()
            elevation = fixture()
            elevation["provenance"]["source_tiles"] = [
                dict(path="12_0_0.png", sha256="0"*64)]
            write_json(source/"layout.geojson", self.data)
            write_json(source/"elevation/elevation.json", elevation)
            (source/"elevation/12_0_0.png").write_bytes(tile_payload())
            write_json(source/"manifest.json", {**self.manifest, "elevation": "elevation/elevation.json"})
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                run(source/"layout.geojson", source/"manifest.json", Path(tmp)/"output", self.cfg)
            self.assertFalse((Path(tmp)/"output").exists())

    def test_packaging_and_finish_preserve_grounded_blockout(self):
        from tools.city_pipeline import build as finish
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/"source"
            source.mkdir()
            write_json(source/"layout.geojson", self.data)
            write_json(source/"elevation/elevation.json", fixture())
            write_json(source/"manifest.json", {**self.manifest, "elevation": "elevation/elevation.json"})
            report = run(source/"layout.geojson", source/"manifest.json", root/"layout", self.cfg)
            package(root/"layout", root/"city", "terrain_fixture", "Terrain fixture")
            self.assertIn("elevation/elevation.json", validate(root/"city/city.json")["files"])
            baseline = (root/"city/map.json").read_bytes()
            result = finish(root/"city/city.json", root/"finished")
            self.assertEqual(baseline, (root/"city/map.json").read_bytes())
            self.assertEqual(baseline, (root/"finished/map.json").read_bytes())
            self.assertTrue(result["review_required"])
            self.assertTrue(all(not r.get("applied") for r in
                                read_json(root/"finished"/result["choices"])["buildings"]))
            self.assertEqual(report["terrain"]["source"], "elevation/elevation.json")

    def test_live_area_capture_acquires_elevation_by_default(self):
        import json
        from tools.fetch_osm import main
        raw = {"elements": [
            dict(type="way", id=1, tags={"building": "yes"}, geometry=[
                {"lon": x, "lat": y} for x, y in [[0, 0], [.0001, 0], [.0001, .0001], [0, 0]]])]}
        class Response:
            headers = type("Headers", (), {"get_content_type": lambda _: "application/json"})()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, size):
                return json.dumps(raw).encode()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"capture"
            with patch("sys.argv", ["fetch_osm", "--bbox", "-.0002", "-.0002", ".0002", ".0002",
                                    "--allow-download", "--output", str(output)]), \
                    patch("tools.fetch_osm.urlopen", return_value=Response()), \
                    patch("tools.terrain_elevation.acquire_for_area") as fetch:
                main()
            fetch.assert_called_once()
            self.assertEqual(read_json(output/"manifest.json")["elevation"], "elevation/elevation.json")


if __name__ == "__main__":
    unittest.main()

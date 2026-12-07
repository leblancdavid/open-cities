import tempfile
import unittest
from pathlib import Path

from shapely.geometry import Point, Polygon

from tools.fetch_osm import bbox_query, clip_line, normalize
from tools.map_layout import (ROOT, building_height, build_layout, point_inside,
                              run, signed_area, triangulate)
from tools.reconstruct import read_json


class MapLayoutTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT / "examples/map_fixture/layout.geojson")
        self.manifest = read_json(ROOT / "examples/map_fixture/manifest.json")
        self.config = read_json(ROOT / "config/map.json")

    def build(self):
        return build_layout(self.data, self.manifest, self.config)

    def test_project_scale_axes_and_tags(self):
        _, report = self.build()
        self.assertEqual(report["georeference"]["origin_lon_lat"], [0, 0])
        self.assertEqual(len(report["buildings"]), 3)
        self.assertEqual(len(report["roads"]), 2)
        building = next(b for b in report["buildings"] if b["id"].endswith("concave"))
        self.assertAlmostEqual(building["footprint"][0][0], 11.131949, places=4)
        self.assertAlmostEqual(building["footprint"][0][2], 11.131949, places=4)
        self.assertEqual(building["height_m"], 9)
        self.assertIn("levels", building["height_source"])
        west = next(b for b in report["buildings"] if b["id"].endswith("west"))
        self.assertEqual(west["height_m"], 12)
        self.assertFalse(report["provenance"]["model_ran"])
        self.assertFalse(report["provenance"]["imagery_used"])

    def test_concave_triangulation_does_not_fill_recess(self):
        _, report = self.build()
        building = next(b for b in report["buildings"] if b["id"].endswith("concave"))
        ring = [[p[0], p[2]] for p in building["footprint"]]
        area = sum(abs(signed_area([ring[i] for i in tri])) for tri in building["collision_triangles"])
        self.assertAlmostEqual(area, abs(signed_area(ring)), places=5)
        recess = [28, 28]
        self.assertFalse(point_inside(recess, ring))
        for tri in building["collision_triangles"]:
            self.assertFalse(point_inside(recess, [ring[i] for i in tri]))

    def test_courtyard_skipped_not_filled(self):
        polygon = self.data["features"][0]["geometry"]["coordinates"]
        polygon.append([[.00012, -.00012], [.00014, -.00012], [.00014, -.00014], [.00012, -.00012]])
        _, report = self.build()
        self.assertEqual(len(report["buildings"]), 2)
        self.assertIn("Courtyard", report["skipped"][0]["reason"])

    def test_reversed_ring_works(self):
        self.data["features"][0]["geometry"]["coordinates"][0].reverse()
        _, report = self.build()
        building = next(b for b in report["buildings"] if b["id"].endswith("concave"))
        self.assertEqual(len(building["collision_triangles"]), 4)

    def test_stable_ids_and_spawn(self):
        _, first = self.build()
        self.data["features"].reverse()
        _, second = self.build()
        self.assertEqual(first["spawn"], second["spawn"])
        self.assertEqual([b["id"] for b in first["buildings"]], [b["id"] for b in second["buildings"]])
        for b in first["buildings"]:
            self.assertFalse(point_inside([first["spawn"][0], first["spawn"][2]],
                                          [[p[0], p[2]] for p in b["footprint"]]))

    def test_road_bevel_fills_only_the_outside_for_both_directions(self):
        road = next(f for f in self.data["features"] if "highway" in f["properties"])
        road["geometry"] = dict(type="LineString", coordinates=[
            [-.0003, 0], [0, 0], [.0003, -.00008]])
        surfaces, joined = self.build()
        name = "road_0_join_1"
        bevel = next(points for key, points, _, _ in surfaces if key == name)
        ring = [(p[0], p[2]) for p in bevel]
        self.assertLess(signed_area(ring), 0)
        patch = Polygon(ring)
        width = joined["roads"][0]["width_m"]
        self.assertTrue(all(Point(x, z).distance(Point(0, 0)) <= width/2+1e-9 for x, z in ring))
        self.assertLessEqual(patch.bounds[3], 0)  # Opposite the bend.

        road["geometry"]["coordinates"].reverse()
        self.data["features"].reverse()
        reversed_surfaces, _ = self.build()
        self.assertTrue(patch.equals(Polygon([(p[0], p[2]) for key, points, _, _ in reversed_surfaces
                                             if key == name for p in points])))

        self.config.pop("road_join_max_turn_deg")
        legacy, _ = self.build()
        self.assertFalse(any(key == name for key, *_ in legacy))
        self.assertEqual([row for row in reversed_surfaces if row[0] != name], legacy)

    def test_sharper_road_bend_remains_review_required(self):
        road = next(f for f in self.data["features"] if "highway" in f["properties"])
        road["geometry"] = dict(type="LineString", coordinates=[
            [-.0003, 0], [0, 0], [0, -.0003]])
        surfaces, report = self.build()
        self.assertFalse(any("_join_" in key for key, *_ in surfaces))
        self.assertTrue(any("Road bend exceeds" in row["reason"] for row in report["skipped"]))

    def test_export_keeps_provenance_and_enrichment_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            run(ROOT / "examples/map_fixture/layout.geojson",
                ROOT / "examples/map_fixture/manifest.json", tmp, self.config)
            targets = read_json(Path(tmp) / "enrichment_targets.json")
            self.assertEqual(len(targets["buildings"]), 3)
            self.assertTrue(all(not b["candidate_images"] for b in targets["buildings"]))
            self.assertTrue((Path(tmp) / "source_layout.geojson").exists())
            self.assertEqual(read_json(Path(tmp) / "source_manifest.json"), self.manifest)

    def test_large_extent_rejected(self):
        self.config["max_extent_m"] = 5
        with self.assertRaisesRegex(ValueError, "extent too large"):
            self.build()

    def test_nonmap_license_rejected(self):
        self.manifest["source_type"] = "google_maps"
        with self.assertRaisesRegex(ValueError, "licensed OSM"):
            self.build()

    def test_grade_separated_road_not_flattened(self):
        self.data["features"][-1]["properties"]["bridge"] = "yes"
        _, report = self.build()
        self.assertEqual(len(report["roads"]), 1)
        self.assertTrue(any("Grade-separated" in s["reason"] for s in report["skipped"]))

    def test_invalid_polygon_fails(self):
        with self.assertRaisesRegex(ValueError, "Self-intersecting"):
            triangulate([[0, 0], [10, 10], [0, 10], [10, 0]])

    def test_height_units_and_default(self):
        self.assertAlmostEqual(building_height({"height": "30 ft"}, self.config)[0], 9.144)
        self.assertEqual(building_height({"height": "unknown"}, self.config)[0], 9)

    def test_overpass_bbox_small_and_correct_order(self):
        query = bbox_query([-73.001, 45, -73, 45.001])
        self.assertIn("(45,-73.001,45.001,-73)", query)
        with self.assertRaisesRegex(ValueError, "small block"):
            bbox_query([-74, 45, -73, 46])

    def test_overpass_normalization(self):
        points = [{"lon": x, "lat": y} for x, y in [[0, 0], [.0001, 0], [.0001, .0001], [0, 0]]]
        raw = {"elements": [
            dict(type="way", id=1, tags={"building": "yes"}, geometry=points),
            dict(type="way", id=2, tags={"highway": "residential"}, geometry=points[:2])]}
        result, warnings = normalize(raw)
        self.assertEqual(len(result["features"]), 2)
        self.assertEqual(result["features"][0]["id"], "osm/way/1")
        self.assertFalse(warnings)
        raw["remark"] = "runtime error: Query timed out"
        with self.assertRaisesRegex(ValueError, "incomplete"):
            normalize(raw)

    def test_relation_members_not_duplicate_buildings(self):
        ring = [{"lon": x, "lat": y} for x, y in [[0, 0], [.0001, 0], [.0001, .0001], [0, 0]]]
        raw = {"elements": [
            dict(type="way", id=10, tags={"building": "yes"}, geometry=ring),
            dict(type="relation", id=20, tags={"building": "yes"}, members=[
                dict(type="way", ref=10, role="outer", geometry=ring)])]}
        result, _ = normalize(raw)
        self.assertEqual(len(result["features"]), 1)
        self.assertEqual(result["features"][0]["id"], "osm/relation/20")

    def test_road_clipping_at_download_boundary(self):
        result = clip_line([[-2, 0], [2, 0]], [-1, -1, 1, 1])
        self.assertEqual(result, [[[-1, 0], [1, 0]]])
        self.assertFalse(clip_line([[-2, 2], [2, 2]], [-1, -1, 1, 1]))
        self.assertEqual(clip_line([[0, -2], [0, 2]], [-1, -1, 1, 1]),
                         [[[0, -1], [0, 1]]])


class RenoSnapshotTests(unittest.TestCase):
    def test_cached_real_snapshot_generates_without_network(self):
        source = ROOT / "cities/reno/sources/reno_first_block"
        if not source.is_dir():
            self.skipTest("Optional local Reno source snapshot is not installed")
        data = read_json(source / "layout.geojson")
        manifest = read_json(source / "manifest.json")
        cfg = read_json(ROOT / "config/map.json")
        _, report = build_layout(data, manifest, cfg)
        self.assertEqual(report["georeference"]["origin_lon_lat"], [-119.812979, 39.525849])
        self.assertEqual(report["provenance"]["kind"], "OSM_MAP_BLOCKOUT")
        self.assertFalse(report["provenance"]["model_ran"])
        self.assertFalse(report["provenance"]["imagery_used"])
        self.assertEqual(report["license"], "ODbL-1.0")
        self.assertEqual(len(report["buildings"]), 41)
        connector = "osm/way/458353098"
        self.assertNotIn(connector, {row["id"] for row in report["buildings"]})
        self.assertIn(dict(id=connector, reason="Elevated connector needs a qualified building passage; not grounded"),
                      report["skipped"])
        self.assertEqual(len(report["roads"]), 42)
        self.assertEqual(len(report["skipped"]), 16)
        self.assertEqual(sum(row["reason"].startswith("Building passage:") for row in report["skipped"]), 4)

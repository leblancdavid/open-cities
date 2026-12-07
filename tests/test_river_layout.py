import unittest
import tempfile
from pathlib import Path

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from tools.fetch_osm import normalize
from tools.fetch_osm_xml import read_elements, to_overpass
from tools.map_layout import ROOT, build_layout
from tools.reconstruct import export_gltf, read_json
from tools.river_layout import bridge_distances, network, shortest, triangles


class RiverGeometryTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT / "examples/map_fixture/layout.geojson")
        self.manifest = read_json(ROOT / "examples/map_fixture/manifest.json")
        self.cfg = read_json(ROOT / "config/map.json")
        self.data["features"][-1]["properties"].update(bridge="yes", layer="1")
        self.data["features"].append(dict(
            type="Feature", id="demo/water", properties=dict(natural="water", water="river"),
            geometry=dict(type="Polygon", coordinates=[[[-.00055, -.00003], [.00055, -.00003],
                                                        [.00055, .00003], [-.00055, .00003],
                                                        [-.00055, -.00003]]])))

    def test_ground_cutout_has_no_triangles_over_river(self):
        _, report = build_layout(self.data, self.manifest, self.cfg)
        land = unary_union([Polygon([[p[0], p[2]] for p in tri])
                            for tri in report["ground_collision_faces"]])
        water = unary_union([Polygon([[p[0], p[2]] for p in tri])
                             for tri in report["water"]["triangles"]])
        self.assertLess(land.intersection(water).area, 1e-7)
        ground = report["ground"]
        self.assertAlmostEqual(land.area+water.area, ground["size"][0]*ground["size"][2], places=5)
        self.assertGreater(water.area, 500)

    def test_bridge_decks_and_guardrails_are_generated(self):
        _, report = build_layout(self.data, self.manifest, self.cfg)
        bridge = next(r for r in report["roads"] if r["is_bridge"])
        self.assertTrue(report["bridge_collision_faces"])
        self.assertTrue(report["bridge_rails"])
        self.assertTrue(all(abs(p[1]-1.525) < 1e-8 for p in bridge["centerline"]))
        self.assertFalse(report["bridge_assumptions"]["surveyed_elevations"])
        self.assertFalse(any("Grade-separated" in s["reason"] for s in report["skipped"]))

    def test_terrain_triangulation_preserves_island_holes(self):
        polygon = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)],
                          holes=[[(3, 3), (7, 3), (7, 7), (3, 7)]])
        result = unary_union([Polygon(t) for t in triangles(polygon)])
        self.assertAlmostEqual(result.area, 84)
        self.assertLess(result.symmetric_difference(polygon).area, 1e-8)

    def test_source_water_clipped_and_relation_duplicates_suppressed(self):
        geometry = [dict(lon=x, lat=y) for x, y in [(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)]]
        raw = dict(elements=[
            dict(type="way", id=1, tags=dict(natural="water"), geometry=geometry),
            dict(type="relation", id=2, tags=dict(natural="water"), members=[
                dict(type="way", ref=1, role="outer", geometry=geometry)])])
        result, warnings = normalize(raw, [.5, .5, 1.5, 1.5])
        self.assertFalse(warnings)
        self.assertEqual(len(result["features"]), 1)
        from shapely.geometry import shape
        self.assertAlmostEqual(shape(result["features"][0]["geometry"]).area, 1)

    def test_missing_inner_member_is_not_filled(self):
        raw = dict(elements=[dict(
            type="relation", id=1, tags=dict(building="yes"), members=[
                dict(type="way", ref=2, role="outer", geometry=[
                    dict(lon=x, lat=y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 0)]]),
                dict(type="way", ref=3, role="inner", geometry=[])])])
        result, warnings = normalize(raw)
        self.assertFalse(result["features"])
        self.assertIn("Incomplete", warnings[0]["reason"])

    def test_graph_respects_oneway_and_ramp_distance_uses_network(self):
        roads = [dict(id="bridge", points=[[0, 0], [10, 0]], is_bridge=True,
                      properties=dict(oneway="yes")),
                 dict(id="approach", points=[[10, 0], [20, 0], [40, 0]], is_bridge=False,
                      properties={})]
        directed = network(roads, directed=True)
        path, _ = shortest(directed, (0, 0), (40, 0))
        self.assertEqual(path[-1], (40, 0))
        with self.assertRaisesRegex(ValueError, "disconnected"):
            shortest(directed, (40, 0), (0, 0))
        distances = bridge_distances(roads, 22)
        self.assertEqual(distances[(20, 0)], 10)
        self.assertNotIn((40, 0), distances)

    def test_xml_preserves_missing_nodes_instead_of_shortcutting(self):
        xml = b'''<osm><node id="1" lat="0" lon="0"/><node id="3" lat="1" lon="1"/>
        <way id="2"><nd ref="1"/><nd ref="999"/><nd ref="3"/><tag k="highway" v="residential"/></way></osm>'''
        raw = to_overpass(read_elements([xml]))
        self.assertEqual(raw["elements"][0]["geometry"], [])

    def test_triangle_batch_export_preserves_indices(self):
        surfaces = [("road_a", [[0, 0, 0], [0, 0, 1], [1, 0, 0]], [.3, .3, .3], True),
                    ("road_b", [[1, 0, 0], [0, 0, 1], [1, 0, 1]], [.3, .3, .3], True)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "batch.gltf"
            export_gltf(surfaces, path, batch_prefixes={"road_": "roads"})
            gltf = read_json(path)
        self.assertEqual(len(gltf["meshes"]), 1)
        primitive = gltf["meshes"][0]["primitives"][0]
        self.assertEqual(gltf["accessors"][primitive["indices"]]["count"], 6)
        self.assertEqual(gltf["accessors"][primitive["attributes"]["POSITION"]]["count"], 6)


class RealRiverSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = ROOT / "cities/reno/sources/reno_river_route"
        if not source.is_dir():
            raise unittest.SkipTest("Optional local Reno source snapshot is not installed")
        cls.data = read_json(source / "layout.geojson")
        cls.manifest = read_json(source / "manifest.json")
        cls.cfg = read_json(ROOT / "config/map.json")
        cls.cfg["reference_route"] = read_json(ROOT / "cities/reno/sources/reno_route.json")
        cls.surfaces, cls.report = build_layout(cls.data, cls.manifest, cls.cfg)

    def test_closed_real_loop_contains_both_bridges(self):
        route = self.report["reference_route"]
        self.assertTrue(route["closed"])
        self.assertTrue(route["obeys_source_oneway"])
        self.assertEqual(len(route["bridge_ids"]), 4)
        self.assertGreater(route["length_m"], 700)
        self.assertLess(route["length_m"], 730)
        self.assertEqual(route["points"][0], route["points"][-1])

    def test_ramps_are_continuous_without_endpoint_steps(self):
        heights = {}
        for road in self.report["roads"]:
            for p in road["centerline"]:
                key = (round(p[0], 3), round(p[2], 3))
                if key in heights:
                    self.assertAlmostEqual(p[1], heights[key], places=6)
                heights[key] = p[1]
            for a, b in zip(road["centerline"], road["centerline"][1:]):
                distance = np.linalg.norm(np.asarray(b)[[0, 2]]-np.asarray(a)[[0, 2]])
                if distance > .001:
                    self.assertLessEqual(abs(b[1]-a[1])/distance, 1.5/22+.0001)

    def test_water_provenance_and_inference_labels(self):
        self.assertEqual(self.report["water"]["source_feature_ids"], ["osm/relation/5882288"])
        self.assertGreater(self.report["water"]["area_m2"], 13000)
        self.assertFalse(self.report["provenance"]["model_ran"])
        self.assertFalse(self.report["bridge_assumptions"]["surveyed_elevations"])
        self.assertTrue(self.manifest["normalization_warnings"])
        self.assertEqual(len(self.report["buildings"]), 40)
        omitted = {row["id"] for row in self.report["skipped"]
                   if row.get("capability") == "mapped_open_structure_geometry_v1"}
        mapped_open = {row["id"] for row in self.data["features"]
                       if row["properties"].get("building") in ("roof", "carport", "canopy")}
        self.assertEqual(len(omitted), 9)
        self.assertEqual(omitted, mapped_open)
        self.assertTrue(omitted.isdisjoint({row["id"] for row in self.report["buildings"]}))
        connector = "osm/way/458353098"
        self.assertNotIn(connector, {row["id"] for row in self.report["buildings"]})
        self.assertIn(dict(id=connector, reason="Elevated connector needs a qualified building passage; not grounded"),
                      self.report["skipped"])
        self.assertEqual(len(self.report["roads"]), 65)

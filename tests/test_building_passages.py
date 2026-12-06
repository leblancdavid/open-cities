import copy
import math
from pathlib import Path
import tempfile
import unittest

from shapely.geometry import Point, Polygon

from tests.test_terrain_elevation import fixture
from tools.building_passages import apply
from tools.city_building_passages import build, verify_preservation
from tools.city_package import build as package, digest, validate
from tools.fetch_osm import normalize
from tools.map_layout import EARTH_RADIUS, build_layout, run
from tools.reconstruct import ROOT, read_json, write_json


def source(combined=False, angle=0):
    scale = 180/(EARTH_RADIUS*math.pi)

    def coordinates(points):
        return [[scale*(x*math.cos(angle)-z*math.sin(angle)),
                 -scale*(x*math.sin(angle)+z*math.cos(angle))] for x, z in points]

    def road(identity, points, **tags):
        return dict(id=identity, properties=dict(highway="residential", width="8", **tags),
                    geometry=dict(type="LineString", coordinates=coordinates(points)))

    tags = dict(building="commercial", height="20") if combined else {
        "building:part": "yes", "bridge": "yes", "layer": "1", "height": "10", "min_height": "6"}
    features = [road("south", [(0, 70), (0, 7)]),
                road("passage", [(0, 7), (0, -7)], tunnel="building_passage"),
                road("north", [(0, -7), (0, -64)]),
                road("true-tunnel", [(18, 16), (18, -12)], tunnel="yes"),
                dict(id="unrelated", properties=dict(building="yes"), geometry=dict(type="Polygon", coordinates=[
                    coordinates([(22, 15), (34, 15), (34, 30), (22, 30), (22, 15)])])),
                dict(id="building", properties=tags, geometry=dict(type="Polygon", coordinates=[
                    coordinates([(-16, -6), (16, -6), (16, 6), (-16, 6), (-16, -6)])]))]
    return dict(type="FeatureCollection", features=features)


class BuildingPassageTests(unittest.TestCase):
    def setUp(self):
        self.manifest = read_json(ROOT/"examples/map_fixture/manifest.json")
        self.cfg = read_json(ROOT/"config/map.json")

    def test_mapped_span_on_real_exported_grade_and_stable_feature_order(self):
        for angle in (0, .61):
            with self.subTest(angle=angle):
                layout = source(angle=angle)
                surfaces, data = build_layout(layout, self.manifest, self.cfg, fixture(.02))
                passage, = data["building_passages"]
                self.assertEqual(passage["basis"], "mapped_polygon_and_dimensions")
                self.assertGreater(passage["minimum_modeled_clearance_m"], 4.5)
                self.assertAlmostEqual(passage["top_y"]-passage["underside_y"], 4)
                self.assertNotIn("building", [b["id"] for b in data["buildings"]])
                self.assertIn("true-tunnel", [r["id"] for r in data["skipped"]])
                self.assertNotIn("passage", [r["id"] for r in data["skipped"]])
                self.assertTrue(any(name.startswith("Passage_glazing_") for name, *_ in surfaces))
                self.assertTrue(any(Polygon([(p[0], p[2]) for p in face]).covers(Point(0, 0))
                                    for face in data["road_collision_faces"]))
                layout["features"].reverse()
                self.assertEqual(build_layout(layout, self.manifest, self.cfg, fixture(.02))[1], data)
                layout["features"].append(dict(id="extension", properties=dict(highway="residential"),
                    geometry=dict(type="LineString", coordinates=[[.0008, -.001], [.0011, -.001]])))
                _, expanded = build_layout(layout, self.manifest, self.cfg, fixture(.02),
                                           terrain_state=data["terrain"]["support_grid"])
                self.assertEqual(expanded["building_passages"], data["building_passages"])

    def test_incomplete_or_restricted_passage_is_reported(self):
        layout = source()
        del layout["features"][-1]["properties"]["min_height"]
        _, data = build_layout(layout, self.manifest, self.cfg)
        self.assertNotIn("building_passages", data)
        self.assertIn("min_height", next(r["reason"] for r in data["skipped"] if r["id"] == "passage"))
        self.assertNotIn("building", [r["id"] for r in data["buildings"]])
        layout = source()
        layout["features"][1]["properties"]["motor_vehicle"] = "no"
        _, data = build_layout(layout, self.manifest, self.cfg)
        self.assertNotIn("building_passages", data)
        self.assertIn("restricted", next(r["reason"] for r in data["skipped"] if r["id"] == "passage"))

    def test_combined_blockout_requires_local_plan_and_preserves_inherited_files(self):
        layout = source(combined=True)
        _, baseline = build_layout(layout, self.manifest, self.cfg)
        self.assertNotIn("building_passages", baseline)
        review = next(r for r in baseline["skipped"] if r["id"] == "passage")
        self.assertEqual(review["affected_buildings"], ["building"])
        rows = {"passage": dict(mode="split_blockout", building_id="building", clearance_m=5.2,
                               span_height_m=3.2, side_margin_m=1, basis="synthetic fixture")}
        with self.assertRaisesRegex(ValueError, "protected"):
            apply(baseline, layout, rows, locked_buildings=["building"])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_json(root/"source.geojson", layout)
            write_json(root/"source.json", self.manifest)
            run(root/"source.geojson", root/"source.json", root/"layout", self.cfg)
            package(root/"layout", root/"raw", "passage_fixture", "Passage fixture")
            parent = root/"raw/city.json"
            old = validate(parent)
            write_json(root/"plan.json", dict(schema_version=1, source_city_sha256=digest(parent), passages=rows))
            build(parent, root/"plan.json", root/"candidate")
            manifest = root/"candidate/city.json"
            city = validate(manifest)
            verify_preservation(parent, manifest, old, city)
            self.assertLessEqual(old["files"].items(), city["files"].items())
            data = read_json(manifest.parent/city["map"])
            self.assertEqual(data["ground"], baseline["ground"])
            building, unrelated = data["buildings"]
            self.assertEqual(unrelated, baseline["buildings"][1])
            self.assertEqual(building["footprint"], baseline["buildings"][0]["footprint"])
            self.assertTrue(building["passage_ground_triangles"])
            self.assertFalse(any(Polygon([(p[0], p[2]) for p in face]).covers(Point(0, 0))
                                 for face in building["passage_ground_triangles"]))

    def test_acquisition_keeps_mapped_bridge_building_part(self):
        raw = dict(elements=[dict(type="way", id=1, tags={"building:part": "yes", "bridge": "yes"},
                                  geometry=[dict(lon=x, lat=y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 0)]])])
        layout, warnings = normalize(copy.deepcopy(raw))
        self.assertEqual(warnings, [])
        self.assertEqual(layout["features"][0]["geometry"]["type"], "Polygon")

import copy
from pathlib import Path
import tempfile
import unittest

from tools.city_package import digest, validate
from tools.city_traffic_data import run as enrich
from tools.fetch_osm import bbox_query, normalize
from tools.fetch_osm_xml import read_elements, to_overpass
from tools.map_layout import build_layout
from tools.reconstruct import ROOT, read_json, write_json
from tools.road_metadata import road_facts


class RoadMetadataTests(unittest.TestCase):
    def test_unknowns_are_not_invented_from_width_or_road_class(self):
        result = road_facts({"highway": "residential", "width": "9.6"})
        self.assertEqual(result["direction"], "unknown")
        self.assertEqual(result["direction_basis"], "missing")
        self.assertTrue(all(value is None for value in result["lanes"].values()))

    def test_all_explicit_direction_values(self):
        for tag in ("yes", "1", "true"):
            self.assertEqual(road_facts({"oneway": tag})["direction"], "forward")
        for tag in ("no", "0", "false"):
            self.assertEqual(road_facts({"oneway": tag})["direction"], "both")
        self.assertEqual(road_facts({"oneway": "-1"})["direction"], "reverse")
        self.assertEqual(road_facts({"oneway": "-1"}, True)["direction"], "forward")
        self.assertEqual(road_facts({"oneway": "reversible"})["direction"], "unknown")

    def test_roundabout_default_is_not_claimed_as_an_explicit_tag(self):
        result = road_facts({"junction": "roundabout"})
        self.assertEqual(result["direction"], "forward")
        self.assertEqual(result["direction_basis"], "osm_roundabout_default")
        self.assertEqual(road_facts({"junction": "roundabout", "oneway": "no"})["direction"], "both")

    def test_directional_lane_counts_swap_but_turn_lane_order_does_not_mirror(self):
        tags = {"oneway": "-1", "lanes": "3", "lanes:forward": "1", "lanes:backward": "2",
                "turn:lanes:backward": "left|through;right", "turn:lanes:forward": "right"}
        result = road_facts(tags, True)
        self.assertEqual(result["lanes"]["forward"], 2)
        self.assertEqual(result["lanes"]["backward"], 1)
        self.assertEqual(result["turn_lanes"]["forward"], "left|through;right")
        self.assertEqual(result["source_tags"], tags)
        self.assertEqual(result["warnings"], [])

    def test_bad_lane_tags_and_contradictions_are_reported_not_silently_repaired(self):
        for value in ("2;3", "-1", "2.5", True, "99", "0"):
            self.assertIsNone(road_facts({"lanes": value})["lanes"]["total"])
            self.assertTrue(road_facts({"lanes": value})["warnings"])
        result = road_facts({"lanes": "3", "lanes:forward": "2", "lanes:backward": "2"})
        self.assertEqual(result["lanes"]["total"], 3)
        self.assertTrue(result["warnings"])
        self.assertEqual(road_facts({"lanes:backward": "0"})["lanes"]["backward"], 0)

    def test_speed_turn_destinations_and_access_source_tags_are_retained(self):
        tags = {"maxspeed": "25 mph", "turn:lanes": "left|through|right", "destination:lanes": "A|B|C",
                "access": "destination", "motor_vehicle": "yes"}
        result = road_facts(tags)
        self.assertEqual(result["maxspeed"], "25 mph")
        self.assertEqual(result["source_tags"], tags)

    def test_xml_retains_control_nodes_original_way_membership_and_versions(self):
        xml = b'''<osm>
          <node id="1" lon="0" lat="0" version="3"><tag k="highway" v="traffic_signals"/></node>
          <node id="2" lon="0.0001" lat="0"/>
          <way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/><tag k="lanes" v="2"/></way>
        </osm>'''
        raw = to_overpass(read_elements([xml]))
        self.assertEqual(next(e for e in raw["elements"] if e["type"] == "way")["nodes"], [1, 2])
        layout, warnings = normalize(raw)
        self.assertEqual(warnings, [])
        node = next(f for f in layout["features"] if f["id"] == "osm/node/1")
        self.assertEqual(node["geometry"]["type"], "Point")
        self.assertEqual(node["properties"]["source_way_ids"], ["osm/way/10"])
        self.assertEqual(node["properties"]["osm_version"], 3)

    def test_bbox_filters_control_nodes_and_query_requests_them(self):
        raw = {"elements": [
            {"type": "node", "id": i, "lon": lon, "lat": 0, "tags": {"highway": "stop"}}
            for i, lon in ((1, 0), (2, .01))]}
        layout, _ = normalize(raw, [-.001, -.001, .001, .001])
        self.assertEqual([f["id"] for f in layout["features"]], ["osm/node/1"])
        query = bbox_query([-.001, -.001, .001, .001])
        self.assertIn('traffic_signals|stop|give_way|crossing', query)
        self.assertIn('node["traffic_sign"]', query)

    def test_build_layout_preserves_control_facts_without_geometry_changes(self):
        layout = read_json(ROOT / "examples/map_fixture/layout.geojson")
        manifest = read_json(ROOT / "examples/map_fixture/manifest.json")
        cfg = read_json(ROOT / "config/map.json")
        # Fix origin so adding source metadata cannot move the local frame.
        manifest["origin_lon_lat"] = [0, 0]
        baseline_faces, baseline = build_layout(layout, manifest, cfg)
        modified = copy.deepcopy(layout)
        road = next(f for f in modified["features"] if f["geometry"]["type"] == "LineString")
        point = road["geometry"]["coordinates"][0]
        road["properties"].update(lanes="3", oneway="no", maxspeed="30")
        modified["features"].append(dict(type="Feature", id="synthetic/control",
            properties=dict(highway="stop", source_way_ids=[road["id"]]),
            geometry=dict(type="Point", coordinates=point)))
        faces, result = build_layout(modified, manifest, cfg)
        # Lane tags affect inferred width by design. Supply old width explicitly
        # to isolate metadata from the independent width-generation contract.
        road["properties"]["width"] = str(baseline["roads"][0]["width_m"])
        faces, result = build_layout(modified, manifest, cfg)
        self.assertEqual(len(result["traffic_controls"]), 1)
        self.assertEqual(result["traffic_controls"][0]["association_basis"], "source_node_membership")
        exported = next(r for r in result["roads"] if r["source_feature_id"] == road["id"])
        self.assertEqual(exported["traffic"]["lanes"]["total"], 3)
        self.assertEqual(exported["traffic"]["direction"], "both")
        self.assertEqual(result["buildings"], baseline["buildings"])

    def test_package_enrichment_preserves_every_asset_except_map_metadata(self):
        source = ROOT / "examples/demo_city/city.json"
        before = validate(source)
        m = read_json(source.parent / before["map"])
        lon0, lat0 = m["georeference"]["origin_lon_lat"]
        radius = 6378137
        import math

        def lon_lat(p):
            return [lon0+math.degrees(p[0]/(radius*math.cos(math.radians(lat0)))),
                    lat0-math.degrees(p[2]/radius)]

        features = [dict(type="Feature", id=r["source_feature_id"], geometry=dict(
            type="LineString", coordinates=[lon_lat(p) for p in r["centerline"]]),
            properties=dict(highway="residential", lanes="2", oneway="no")) for r in m["roads"]]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            layout = root / "layout.geojson"
            source_manifest = root / "manifest.json"
            write_json(layout, dict(type="FeatureCollection", features=features))
            write_json(source_manifest, dict(source_type="synthetic_map_fixture", attribution="Synthetic", license="CC0"))
            output = root / "result"
            report = enrich(source, layout, source_manifest, output)
            after = validate(output / "city.json")
            self.assertFalse(report["geometry_changed"])
            self.assertFalse(report["collision_changed"])
            for relative, sha in before["files"].items():
                if relative != before["map"]:
                    self.assertEqual(digest(output / relative), sha)
            updated = read_json(output / after["map"])
            for old, new in zip(m["roads"], updated["roads"]):
                without_facts = {k: v for k, v in new.items() if k != "traffic"}
                self.assertEqual({k: v for k, v in old.items() if k != "traffic"}, without_facts)
            with self.assertRaisesRegex(ValueError, "never overwritten"):
                enrich(source, layout, source_manifest, output)
            features[0]["geometry"]["coordinates"][0][0] += .01
            write_json(layout, dict(type="FeatureCollection", features=features))
            with self.assertRaisesRegex(ValueError, "does not match"):
                enrich(source, layout, source_manifest, root / "mismatch")
            self.assertFalse((root / "mismatch").exists())


if __name__ == "__main__":
    unittest.main()

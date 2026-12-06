from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shapely.geometry import LineString, Polygon, box

from tools.city_lane_markings import build, lane_count, load_profile, review_views, stripes
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery_batch import build as build_batch
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json, write_json


class LaneMarkingTests(unittest.TestCase):
    def test_bulk_continuation_retains_existing_paint_and_visits_remaining_roads(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT/"examples/demo_city/city.json", root/"source")
            city = validate(source)
            map_path = asset_path(source, city["map"])
            data = read_json(map_path)
            data.update(roads=[], buildings=[], road_collision_faces=[])
            # Reversed inventory order exercises deterministic selection.
            for name, z in (("west", 25), ("east", -25)):
                a, b, c, d = [0, 3, z-3.5], [90, 4, z-3.5], [90, 4, z+3.5], [0, 3, z+3.5]
                data["road_collision_faces"].extend([[a, b, c], [a, c, d]])
                data["roads"].append(dict(id=name, width_m=7, centerline=[[0, 3, z], [90, 4, z]],
                                          properties=dict(highway="residential", oneway="yes", lanes="2",
                                                          surface="asphalt")))
            write_json(map_path, data)
            city["files"][city["map"]] = digest(map_path)
            write_json(source, city)

            regional = "us_urban_oneway"
            initial = root/"initial"
            with patch("tools.city_lane_markings.MAX_NEW_ROADS", 1):
                first = build(source, initial, regional)
            self.assertEqual([row["road_id"] for row in first["placements"]], ["east"])
            self.assertIn("budget", first["skipped"][0]["reason"])
            previous_path = initial/"city.json"
            before = validate(previous_path)
            prior = read_json(asset_path(previous_path, before["lane_markings"]))
            cfg = load_profile(regional)
            with patch("tools.city_lane_markings.load_profile", return_value=dict(cfg, dash_m=cfg["dash_m"]+.1)):
                with self.assertRaisesRegex(ValueError, "same regional profile"):
                    build(previous_path, root/"changed-profile", regional)

            target = root/"continued"
            stages, applied = build_batch(previous_path, target, lane_profile=regional)
            self.assertIn("lane_markings", applied, stages)
            candidate = target/"city.json"
            after = validate(candidate)
            result = read_json(asset_path(candidate, after["lane_markings"]))
            self.assertEqual(result["placements"][:1], prior["placements"])
            self.assertEqual((result["retained_roads"], result["added_roads"]), (1, 1))
            self.assertEqual(result["placements"][1]["road_id"], "west")
            self.assertEqual(len(review_views(result)), 1)
            self.assertEqual(before["map"], after["map"])
            self.assertTrue(before["files"].items() <= after["files"].items())
            self.assertEqual(before["visual_layers"], after["visual_layers"][:len(before["visual_layers"])])
            stages, _ = build_batch(candidate, root/"repeat", lane_profile=regional)
            lane_stage = next(row for row in stages if row["stage"] == "lane_markings")
            self.assertEqual(lane_stage["status"], "retained")
            self.assertEqual(lane_stage["retained_roads"], 2)

    def test_eligibility_requires_explicit_direction_lanes_and_supported_road(self):
        tags = dict(highway="secondary", oneway="yes", lanes="3", surface="asphalt")
        road = dict(width_m=9.6, properties=tags)
        self.assertEqual(lane_count(road), 3)
        for change in ({"lanes": None}, {"oneway": None}, {"bridge": "yes"}, {"lane_markings": "no"},
                       {"turn:lanes": "left|through|right"}, {"surface": "gravel"}, {"junction": "roundabout"}):
            self.assertEqual(lane_count(dict(road, properties=dict(tags, **change))), 0)
        self.assertEqual(lane_count(dict(road, width_m=6)), 0)

    def test_each_dash_stays_on_one_lane_separator_and_avoids_reserved_areas(self):
        def point(x, z):
            return [x, 10+x*.03, z]

        a, b, c, d = point(0, -4.8), point(65, -4.8), point(65, 4.8), point(0, 4.8)
        faces = [[a, b, c], [a, c, d]]
        line = LineString([(0, 0), (65, 0)])
        cfg = read_json(ROOT/"config/lane_markings.json")["profiles"]["us_urban_oneway"]
        blocked = box(16, -5, 25, 5)
        paint = stripes(line, 9.6, 3, TriangleSurface(faces), blocked, cfg)
        self.assertGreater(len(paint), 4)
        for dash, support in paint:
            self.assertFalse(dash.intersects(blocked))
            self.assertAlmostEqual(abs(dash.centroid.y), 1.6)
            self.assertAlmostEqual(support["elevation_m"], 10+dash.bounds[0]*.03)
            self.assertGreaterEqual(dash.bounds[0], cfg["end_clearance_m"])
        reordered = stripes(line, 9.6, 3, TriangleSurface(faces[::-1]), blocked, cfg)
        self.assertEqual(paint, reordered)
        self.assertEqual(stripes(line, 9.6, 3, TriangleSurface(faces), line.buffer(5), cfg), [])

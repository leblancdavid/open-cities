import unittest

from shapely.geometry import LineString, Polygon, box

from tools.city_lane_markings import lane_count, stripes
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json


class LaneMarkingTests(unittest.TestCase):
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

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shapely.geometry import LineString, MultiLineString, Polygon, box

from tools.city_mapped_crossings import build, crossing_faces, eligible_crossing, mapped_zebra, paved_alignment
from tools.city_package import digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json, write_json


class MappedCrossingTests(unittest.TestCase):
    def test_bulk_crossings_past_old_limits_and_preserve_earlier_batches(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT/"examples/demo_city/city.json", root/"source")
            city = read_json(source)
            map_path = source.parent/city["map"]
            data = read_json(map_path)
            a, b, c, d = [-6, 0, -40], [6, 0, -40], [6, 0, 40], [-6, 0, 40]
            data.update(buildings=[], roads=[], road_collision_faces=[[a, b, c], [a, c, d]])
            write_json(map_path, data)
            unproject = projection(data["georeference"]["origin_lon_lat"], inverse=True)
            layout = "sources/source_layout.geojson"
            rows = []
            for index in range(145):
                z = -35+index*4.5 if index < 16 else 60+index
                rows.append(dict(id=f"fixture/{index:03}", properties=dict(highway="footway", footway="crossing"),
                                 geometry=dict(type="LineString", coordinates=[unproject(-5, z), unproject(5, z)])))
            write_json(source.parent/layout, dict(type="FeatureCollection", features=rows[::-1]))
            city["files"][layout] = digest(source.parent/layout)
            city["files"][city["map"]] = digest(map_path)
            write_json(source, city)

            first = root/"first"
            with (patch("tools.city_mapped_crossings.MAX_AUTOMATIC_ADDITIONS", 14),
                  patch("tools.city_mapped_crossings.MAX_AUTOMATIC_CANDIDATES", 140)):
                report = build(source, None, first)
            self.assertEqual((report["candidate_count"], report["scanned_count"], report["added_crossings"]),
                             (145, 140, 14))
            self.assertEqual(report["unscanned_count"], 5)
            self.assertTrue(any("budget reached" in row["reason"] for row in report["skipped"]))
            prior = validate(first/"city.json")
            second = root/"second"
            result = build(first/"city.json", None, second)
            self.assertEqual((result["retained_crossings"], result["added_crossings"]), (14, 2))
            self.assertEqual(result["unscanned_count"], 0)
            self.assertEqual(result["placements"][:14], read_json(first/prior["mapped_crossings"])["placements"])
            self.assertTrue(prior["files"].items() <= validate(second/"city.json")["files"].items())

    def test_automatic_search_preserves_legacy_paint_and_skips_unmarked_ways(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT / "examples/demo_city/city.json", root / "source")
            city = read_json(source)
            data = read_json(source.parent / city["map"])
            data["road_collision_faces"] = [
                [[-12, 0, -20], [12, 0, -20], [12, 0, 20]],
                [[-12, 0, -20], [12, 0, 20], [-12, 0, 20]],
                [[-4, 0, 30], [4, 0, 30], [4, 0, 60]],
                [[-4, 0, 30], [4, 0, 60], [-4, 0, 60]],
            ]
            data["roads"] = [dict(id="fixture/road", centerline=[[0, 0, 30], [0, 0, 60]])]
            data["buildings"] = []
            write_json(source.parent / city["map"], data)
            unproject = projection(data["georeference"]["origin_lon_lat"], inverse=True)
            features = []
            for key, z, tags in (("z-existing", -12, {}), ("b-new", 8, {}), ("a-new", 0, {}),
                                 ("m-unmarked", 14, {"crossing:markings": "no"})):
                props = dict(highway="footway", footway="crossing", **tags)
                features.append(dict(id=key, properties=props, geometry=dict(type="LineString",
                    coordinates=[unproject(-10, z), unproject(10, z)])))
            for key, z, marking in (("c-long-zebra", 40, "zebra"), ("d-other-shape", 50, "toucan")):
                features.append(dict(id=key, properties=dict(highway="footway", footway="crossing"),
                                     geometry=dict(type="MultiLineString",
                                                   coordinates=[[unproject(-13, z), unproject(13, z)]])))
                features.append(dict(id=key+"-node", properties=dict(highway="crossing", crossing_ref=marking,
                                                                     source_way_ids=[key]),
                                     geometry=dict(type="Point", coordinates=unproject(0, z))))
            layout = "sources/source_layout.geojson"
            write_json(source.parent / layout, dict(type="FeatureCollection", features=features))
            for relative in (city["map"], layout):
                city["files"][relative] = digest(source.parent / relative)
            write_json(source, city)
            plan = root / "plan.json"
            write_json(plan, dict(schema_version=1, source_city_sha256=digest(source),
                                  source_feature_ids=["z-existing"]))
            first = root / "first"
            build(source, plan, first)
            prior = validate(first / "city.json")
            prior_report = read_json(first / prior["mapped_crossings"])
            # Exercise migration from a report written before cumulative counts.
            del prior_report["triangles"]
            write_json(first / prior["mapped_crossings"], prior_report)
            prior["files"][prior["mapped_crossings"]] = digest(first / prior["mapped_crossings"])
            write_json(first / "city.json", prior)
            result = build(first / "city.json", None, root / "extended")
            self.assertEqual(result["placements"][:1], prior_report["placements"])
            self.assertEqual([p["source_feature_id"] for p in result["placements"]],
                             ["z-existing", "a-new", "b-new", "c-long-zebra"])
            self.assertEqual(result["placements"][-1]["source_road_id"], "fixture/road")
            self.assertEqual(result["placements"][-1]["marking_evidence"], "mapped_zebra")
            self.assertEqual([row["source_feature_id"] for row in result["skipped"]], ["d-other-shape"])
            self.assertTrue(prior["files"].items() <= validate(root / "extended/city.json")["files"].items())

    def test_explicitly_incompatible_markings_or_access_are_ineligible(self):
        tags = dict(highway="footway", footway="crossing")
        self.assertTrue(eligible_crossing(tags))
        for key, value in (("crossing", "unmarked"), ("crossing:markings", "lines"), ("foot", "private")):
            self.assertFalse(eligible_crossing(dict(tags, **{key: value})))
        self.assertFalse(mapped_zebra(tags, []))
        self.assertTrue(mapped_zebra(tags, [{"crossing_ref": "zebra"}]))
        self.assertFalse(mapped_zebra({"crossing:markings": "zebra"}, [{"crossing_ref": "toucan"}]))

    def test_paint_follows_actual_sloped_exported_planes(self):
        def point(x, z):
            return [x, 20+.04*x, z]

        a, b, c, d = point(-3, -3), point(9, -3), point(9, 3), point(-3, 3)
        road = TriangleSurface([[a, b, c], [a, c, d]])
        surfaces, record = crossing_faces(LineString([(-2, 0), (8, 0)]), road, Polygon())
        self.assertGreaterEqual(record["stripes"], 4)
        self.assertEqual(len(record["support_sha256"]), record["stripes"])
        for name, triangle, _, _ in surfaces:
            self.assertTrue(name.startswith("white_"))
            for x, y, _ in triangle:
                self.assertAlmostEqual(y, 20+.04*x+.018)

    def test_gap_and_curved_path_require_review(self):
        a, b, c, d = [-3, 0, -3], [9, 0, -3], [9, 0, 3], [-3, 0, 3]
        road = TriangleSurface([[a, b, c], [a, c, d]])
        with self.assertRaisesRegex(ValueError, "contiguous"):
            crossing_faces(LineString([(-2, 0), (8, 0)]), road, box(2, -2, 4, 2))
        with self.assertRaisesRegex(ValueError, "Curved"):
            crossing_faces(LineString([(-2, 0), (3, 2), (8, 0)]), road, Polygon())

    def test_long_mapped_approaches_keep_paint_on_one_complete_deck(self):
        def slab(left, right):
            a, b, c, d = [left, 1, -7], [right, 1, -7], [right, 1.3, 7], [left, 1.3, 7]
            return [[a, b, c], [a, c, d]]

        road = TriangleSurface(slab(-4, 4))
        line = LineString([(-13, 1), (0, 1), (13, 1)])
        axis = LineString([(0, -7), (0, 7)])
        with self.assertRaisesRegex(ValueError, "Too much"):
            crossing_faces(line, road, Polygon())
        deck, road_id = paved_alignment(line, road, [("main", axis)])
        self.assertEqual((road_id, deck.length), ("main", 8))
        self.assertEqual(deck, paved_alignment(MultiLineString([line]), road, [("main", axis)])[0])
        self.assertEqual(deck, paved_alignment(LineString(list(line.coords)[::-1]), road, [("main", axis)])[0])
        faces, _ = crossing_faces(deck, road, Polygon(), require_full_span=True)
        self.assertTrue(all(-4 < point[0] < 4 for _, triangle, _, _ in faces for point in triangle))
        with self.assertRaisesRegex(ValueError, "interrupts"):
            crossing_faces(deck, road, box(-3.7, 0, -3, 2), require_full_span=True)
        split = TriangleSurface(slab(-4, -.3) + slab(.3, 4))
        with self.assertRaisesRegex(ValueError, "unambiguous"):
            paved_alignment(line, split, [("main", axis)])
        with self.assertRaisesRegex(ValueError, "unambiguous"):
            paved_alignment(line, road, [("main", axis), ("another", LineString([(2, -7), (2, 7)]))])


if __name__ == "__main__":
    unittest.main()

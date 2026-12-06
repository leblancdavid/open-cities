from pathlib import Path
import tempfile
import unittest

from shapely.geometry import LineString, Polygon, box

from tools.city_mapped_crossings import build, crossing_faces, eligible_crossing
from tools.city_package import digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json, write_json


class MappedCrossingTests(unittest.TestCase):
    def test_automatic_search_preserves_legacy_paint_and_skips_unmarked_ways(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT / "examples/demo_city/city.json", root / "source")
            city = read_json(source)
            data = read_json(source.parent / city["map"])
            data["road_collision_faces"] = [
                [[-12, 0, -20], [12, 0, -20], [12, 0, 20]],
                [[-12, 0, -20], [12, 0, 20], [-12, 0, 20]],
            ]
            data["buildings"] = []
            write_json(source.parent / city["map"], data)
            unproject = projection(data["georeference"]["origin_lon_lat"], inverse=True)
            features = []
            for key, z, tags in (("z-existing", -12, {}), ("b-new", 8, {}), ("a-new", 0, {}),
                                 ("m-unmarked", 14, {"crossing:markings": "no"})):
                props = dict(highway="footway", footway="crossing", **tags)
                features.append(dict(id=key, properties=props, geometry=dict(type="LineString",
                    coordinates=[unproject(-10, z), unproject(10, z)])))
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
            self.assertEqual([p["source_feature_id"] for p in result["placements"]], ["z-existing", "a-new", "b-new"])
            self.assertTrue(prior["files"].items() <= validate(root / "extended/city.json")["files"].items())

    def test_explicitly_incompatible_markings_or_access_are_ineligible(self):
        tags = dict(highway="footway", footway="crossing")
        self.assertTrue(eligible_crossing(tags))
        for key, value in (("crossing", "unmarked"), ("crossing:markings", "lines"), ("foot", "private")):
            self.assertFalse(eligible_crossing(dict(tags, **{key: value})))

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


if __name__ == "__main__":
    unittest.main()

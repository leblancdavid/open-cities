import unittest
from unittest.mock import patch

from shapely.geometry import Polygon, box

from tests.test_terrain_sidewalks import source_fixture
from tools import city_graded_furniture as furniture
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import build as pipeline
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import read_json, write_json


class GradedFurnitureTests(unittest.TestCase):
    def test_a_graded_base_and_clear_walking_strip_are_required(self):
        def tile(identity, x):
            return dict(anchor_id=identity, source_road_id="fixture/road",
                        footprint=[[x, 0], [x+16, 0], [x+16, 4.5], [x, 4.5], [x, 0]])

        a, b, c, d = [0, 3, 0], [32, 3.64, 0], [32, 3.64, 4.5], [0, 3, 4.5]
        faces = [[a, b, c], [a, c, d]]
        tiles = [tile("first", 0), tile("next", 16)]
        walk = box(0, 1.75, 32, 3.55)
        output = furniture.placements(tiles, TriangleSurface(faces), Polygon(), walk)
        self.assertEqual(len(output), 2)
        self.assertEqual(output, furniture.placements(tiles[::-1], TriangleSurface(faces[::-1]), Polygon(), walk))
        for row in output:
            self.assertFalse(Polygon(row["footprint"]).intersects(walk))
            support = row["support"]
            self.assertAlmostEqual(row["position"][1], support["elevation_m"])
            self.assertGreater(support["relief_m"], 0)
        self.assertEqual(furniture.placements(tiles, TriangleSurface(faces), box(0, 0, 32, 1.7), walk), [])
        self.assertEqual(furniture.placements(tiles, TriangleSurface([]), Polygon(), walk), [])
        narrow = dict(tile("narrow", 0), footprint=[[0, 0], [16, 0], [16, 2], [0, 2], [0, 0]])
        review = dict(skipped=[], deferred=[])
        self.assertEqual(furniture.placements([narrow, *tiles], TriangleSurface(faces), Polygon(), walk, 1,
                                              review=review), output[:1])
        self.assertEqual([row["source_tile_id"] for row in review["skipped"]], ["narrow"])
        self.assertEqual([row["source_tile_id"] for row in review["deferred"]], ["next"])

    def test_batch_continuation_keeps_existing_furniture_and_support(self):
        fixture = source_fixture(self)
        first = fixture.folder/"first_furniture"
        with patch.object(furniture, "MAX_NEW_FURNITURE", 1):
            pipeline(fixture.parent, first, scenery_batch=True)
        manifest = first/"city.json"
        before = validate(manifest)
        original = read_json(asset_path(manifest, before["graded_furniture"]))
        self.assertEqual(original["added_furniture"], 1)
        self.assertGreater(original["deferred_count"], 0)

        target = fixture.folder/"continued_furniture"
        pipeline(manifest, target, scenery_batch=True)
        after = validate(target/"city.json")
        report = read_json(asset_path(target/"city.json", after["graded_furniture"]))
        self.assertGreater(report["added_furniture"], 0)
        self.assertEqual(report["placements"][:report["retained_furniture"]], original["placements"])
        self.assertTrue(before["files"].items() <= after["files"].items())
        self.assertEqual(before["map"], after["map"])
        self.assertEqual(before["visual_layers"], after["visual_layers"][:len(before["visual_layers"])])
        incumbent = Polygon(original["placements"][0]["footprint"]).buffer(furniture.FURNITURE_SPACING_M)
        self.assertTrue(all(not incumbent.intersects(Polygon(row["footprint"]))
                            for row in report["placements"][report["retained_furniture"]:]))

        bad = asset_path(manifest, before["graded_furniture"])
        original["placements"][0]["support"]["support_sha256"] = "0"*64
        write_json(bad, original)
        before["files"][before["graded_furniture"]] = digest(bad)
        write_json(manifest, before)
        with self.assertRaisesRegex(ValueError, "backing support changed"):
            furniture.build(manifest, fixture.folder/"bad_support")

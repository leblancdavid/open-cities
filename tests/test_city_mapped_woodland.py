import unittest

from shapely.geometry import Polygon, box, mapping
from shapely.ops import transform

from tests.test_terrain_sidewalks import source_fixture
from tools.city_mapped_woodland import build, place, review_views
from tools.city_occupancy import park_tree_geometry
from tools.city_package import asset_path, digest, validate
from tools.city_scenery import projection
from tools.natural_planting import policy
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import read_json, write_json


class MappedWoodlandTests(unittest.TestCase):
    def test_new_woodland_source_preserves_the_original_woodland_and_crowns(self):
        fixture = source_fixture(self)
        source = fixture.parent
        original = validate(source)
        data = read_json(asset_path(source, original["map"]))
        unproject = projection(data["georeference"]["origin_lon_lat"], inverse=True)
        relative = "woodland_fixture.geojson"

        def feature(identity, area):
            return dict(type="Feature", id=identity, properties={"natural": "wood"},
                        geometry=mapping(transform(unproject, area)))

        first_wood = feature("fixture/wood/a", box(-50, -49, -16, -14))
        layout = source.parent / relative
        write_json(layout, dict(type="FeatureCollection", features=[first_wood]))
        original["files"][relative] = digest(layout)
        original["generation_sources"] = dict(layout=relative)
        write_json(source, original)
        first = fixture.folder / "first_woodland"
        result = build(source, first)
        self.assertGreater(result["added_trees"], 0)
        prior = first/"city.json"
        inherited = validate(prior)
        old = read_json(asset_path(prior, inherited["mapped_woodland"]))

        new_wood = feature("fixture/wood/b", box(-48, 12, -12, 48))
        edited_wood = feature("fixture/wood/a", box(-51, -50, -13, -13))
        write_json(first/relative, dict(type="FeatureCollection", features=[new_wood, edited_wood]))
        inherited["files"][relative] = digest(first/relative)
        write_json(prior, inherited)
        second = fixture.folder/"continued_woodland"
        continued = build(prior, second)
        old_count = len(old["trees"])
        self.assertEqual(continued["retained_trees"], old_count)
        self.assertEqual(continued["trees"][:old_count], old["trees"])
        self.assertGreater(continued["added_trees"], 0)
        self.assertEqual({row["source_feature_id"] for row in continued["trees"][old_count:]}, {"fixture/wood/b"})
        self.assertEqual(len(review_views(continued)), 1)
        after = validate(second/"city.json")
        self.assertTrue(inherited["files"].items() <= after["files"].items())
        self.assertEqual(inherited["map"], after["map"])
        self.assertEqual(inherited["visual_layers"], after["visual_layers"][:len(inherited["visual_layers"])])

    def test_stable_whole_crowns_and_trunk_support_on_a_grade(self):
        a, b, c, d = [0, 7, 0], [40, 8, 0], [40, 8, 40], [0, 7, 40]
        faces = [[a, b, c], [a, c, d]]
        excluded = box(16, 0, 24, 40)
        area = box(2, 2, 38, 38).difference(excluded)
        cfg = policy()
        trees, _ = place("fixture/wood", area, TriangleSurface(faces), Polygon(), cfg, 6)
        self.assertEqual(len(trees), 6)
        reordered, _ = place("fixture/wood", area, TriangleSurface(faces[::-1]), box(50, 50, 55, 55), cfg, 6)
        self.assertEqual(trees, reordered)
        crowns = []
        for tree in trees:
            envelope = Polygon(tree["footprint"])
            self.assertTrue(area.covers(envelope))
            self.assertTrue(all(envelope.distance(old) >= cfg["crown_gap_m"] for old in crowns))
            crowns.append(envelope)
            x, y, z = tree["position"]
            self.assertAlmostEqual(y+.02, 7+(x-.11*tree["scale"])/40)
            for _, face, _, _ in park_tree_geometry((0, 0, 0), tree["form"]):
                for px, _, pz in face:
                    self.assertTrue(envelope.covers(box(x+px*tree["scale"]-.001, z+pz*tree["scale"]-.001,
                                                       x+px*tree["scale"]+.001, z+pz*tree["scale"]+.001)))

    def test_steep_or_missing_support_never_forces_placement(self):
        area = box(1, 1, 20, 20)
        faces = [[[0, 0, 0], [21, 8, 21], [21, 8, 0]], [[0, 0, 0], [0, 0, 21], [21, 8, 21]]]
        for surface in (TriangleSurface([]), TriangleSurface(faces)):
            trees, _ = place("fixture/wood", area, surface, Polygon(), policy(), 6)
            self.assertEqual(trees, [])

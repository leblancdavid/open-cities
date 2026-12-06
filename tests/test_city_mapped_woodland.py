import unittest

from shapely.geometry import Polygon, box

from tools.city_mapped_woodland import place
from tools.city_occupancy import park_tree_geometry
from tools.natural_planting import policy
from tools.placement_surfaces import TriangleSurface


class MappedWoodlandTests(unittest.TestCase):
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

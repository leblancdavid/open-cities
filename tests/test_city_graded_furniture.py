import unittest

from shapely.geometry import Polygon, box

from tools.city_graded_furniture import placements
from tools.placement_surfaces import TriangleSurface


class GradedFurnitureTests(unittest.TestCase):
    def test_a_graded_base_and_clear_walking_strip_are_required(self):
        def tile(identity, x):
            return dict(anchor_id=identity, source_road_id="fixture/road",
                        footprint=[[x, 0], [x+16, 0], [x+16, 4.5], [x, 4.5], [x, 0]])

        a, b, c, d = [0, 3, 0], [32, 3.64, 0], [32, 3.64, 4.5], [0, 3, 4.5]
        faces = [[a, b, c], [a, c, d]]
        tiles = [tile("first", 0), tile("next", 16)]
        walk = box(0, 1.75, 32, 3.55)
        output = placements(tiles, TriangleSurface(faces), Polygon(), walk)
        self.assertEqual(len(output), 2)
        self.assertEqual(output, placements(tiles[::-1], TriangleSurface(faces[::-1]), Polygon(), walk))
        for row in output:
            self.assertFalse(Polygon(row["footprint"]).intersects(walk))
            support = row["support"]
            self.assertAlmostEqual(row["position"][1], support["elevation_m"])
            self.assertGreater(support["relief_m"], 0)
        self.assertEqual(placements(tiles, TriangleSurface(faces), box(0, 0, 32, 1.7), walk), [])
        self.assertEqual(placements(tiles, TriangleSurface([]), Polygon(), walk), [])

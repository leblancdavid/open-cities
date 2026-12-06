import unittest

from shapely.geometry import LineString, Polygon, box

from tools.city_mapped_crossings import crossing_faces
from tools.placement_surfaces import TriangleSurface


class MappedCrossingTests(unittest.TestCase):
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

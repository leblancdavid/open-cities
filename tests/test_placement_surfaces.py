import unittest
import numpy as np
from shapely.geometry import box
from tools.placement_surfaces import TriangleSurface


class PlacementSurfaceTests(unittest.TestCase):
    def test_remote_high_road_and_unclipped_triangle_extrema_are_not_local_support(self):
        # One sloping road rises to 10 m far beyond the queried canopy.
        slope = [[[0, 0, 0], [10, 10, 0], [0, 0, 10]]]
        remote = [[[50, 25, 50], [60, 25, 50], [50, 25, 60]]]
        sampler = TriangleSurface(slope+remote)
        self.assertAlmostEqual(sampler.maximum(box(.1, .1, 1, 1)), 1.)
        self.assertAlmostEqual(sampler.maximum(box(51, 51, 52, 52)), 25.)
        self.assertIsNone(sampler.maximum(box(-20, -20, -10, -10)))
        other = TriangleSurface(list(reversed(slope+remote)))
        self.assertEqual(sampler.maximum(box(.1, .1, 1, 1)), other.maximum(box(.1, .1, 1, 1)))

    def test_other_grade_direction_and_degenerate_faces(self):
        triangles = np.array([[[0, 3, 0], [4, 3, 0], [0, 7, 4]],
                              [[0, 0, 0], [0, 1, 0], [0, 2, 0]]])
        sampler = TriangleSurface(triangles)
        self.assertAlmostEqual(sampler.maximum(box(.1, .1, .2, .4)), 3.4)
        self.assertIsNone(TriangleSurface([]).maximum(box(0, 0, 1, 1)))

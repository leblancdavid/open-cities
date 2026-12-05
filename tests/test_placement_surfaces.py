import unittest
import numpy as np
from shapely.geometry import box
from tools.placement_surfaces import TriangleSurface, support_policy


def rectangle(x0=-2, z0=-2, x1=2, z1=2, sx=.025, sz=.01, y=3):
    def p(x, z):
        return [x, y+sx*x+sz*z, z]
    return [[p(x0, z0), p(x1, z0), p(x1, z1)], [p(x0, z0), p(x1, z1), p(x0, z1)]]


class PlacementSurfaceTests(unittest.TestCase):
    def test_full_base_grade_relief_and_support_record_are_exact(self):
        area = box(-.16, -.16, .16, .16)
        record = TriangleSurface(rectangle()).qualify(area, support_policy())
        self.assertAlmostEqual(record["elevation_m"], 3-.16*.035)
        self.assertAlmostEqual(record["maximum_elevation_m"], 3+.16*.035)
        self.assertAlmostEqual(record["relief_m"], .32*.035)
        self.assertAlmostEqual(record["maximum_slope"], np.hypot(.025, .01))
        self.assertEqual(record["contributing_triangles"], 2)
        self.assertEqual(record["method"], "whole_base_clipped_exported_triangles")
        self.assertEqual(len(record["support_sha256"]), 64)

    def test_local_fingerprint_survives_face_order_winding_and_remote_expansion(self):
        area = box(-.16, -.16, .16, .16)
        faces = rectangle()
        before = TriangleSurface(faces).qualify(area, support_policy())
        after = TriangleSurface([face[::-1] for face in faces[::-1]]+
                                rectangle(20, 20, 30, 30, y=100)).qualify(area, support_policy())
        self.assertEqual(before["support_sha256"], after["support_sha256"])
        self.assertAlmostEqual(before["elevation_m"], after["elevation_m"])
        changed = TriangleSurface(rectangle(y=4)).qualify(area, support_policy())
        self.assertNotEqual(before["support_sha256"], changed["support_sha256"])

    def test_small_interior_overlap_missed_by_corner_and_center_samples_is_rejected(self):
        faces = rectangle()+rectangle(.05, .05, .09, .09, sx=0, sz=0, y=3.1)
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            TriangleSurface(faces).qualify(box(-.16, -.16, .16, .16), support_policy())

    def test_holes_missing_support_and_empty_surface_require_review(self):
        ring = (rectangle(-2, -2, .05, 2)+rectangle(.09, -2, 2, 2)+
                rectangle(.05, -2, .09, .05)+rectangle(.05, .09, .09, 2))
        for faces in (ring, [], rectangle(0, 0, 2, 2)):
            with self.subTest(triangles=len(faces)):
                with self.assertRaisesRegex(ValueError, "missing"):
                    TriangleSurface(faces).qualify(box(-.16, -.16, .16, .16), support_policy())

    def test_steep_grade_relief_steps_and_budget_do_not_publish_a_support_record(self):
        area = box(-.16, -.16, .16, .16)
        for kind, faces in (
                ("steep", rectangle(sx=.16, sz=0)),
                ("relief", rectangle(sx=.1, sz=.1)),
                ("Ambiguous", rectangle(-2, -2, 0, 2, sx=0, sz=0)+
                 rectangle(0, -2, 2, 2, sx=0, sz=0, y=3.1))):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, kind):
                    TriangleSurface(faces).qualify(area, support_policy())
        with self.assertRaisesRegex(ValueError, "budget"):
            TriangleSurface(rectangle()).qualify(area, dict(support_policy(), maximum_intersecting_triangles=1))

    def test_coincident_shared_edges_and_duplicate_same_height_faces_are_not_false_steps(self):
        record = TriangleSurface(rectangle()+rectangle()).qualify(box(-.16, -.16, .16, .16), support_policy())
        self.assertAlmostEqual(record["maximum_overlap_delta_m"], 0)
        self.assertEqual(record["contributing_triangles"], 4)

    def test_small_steep_fold_without_overlapping_faces_is_not_missed(self):
        rim = [[-.16, 0, -.16], [.16, 0, -.16], [.16, 0, .16], [-.16, 0, .16]]
        peak = [.07, .025, .07]
        faces = [[rim[i], rim[(i+1) % 4], peak] for i in range(4)]
        with self.assertRaisesRegex(ValueError, "steep"):
            TriangleSurface(faces).qualify(box(-.16, -.16, .16, .16), support_policy())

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

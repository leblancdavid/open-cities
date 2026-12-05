import copy
import unittest

import numpy as np
from shapely.geometry import Polygon, box

from tools.natural_planting import policy
from tools.natural_tree_anatomy import anatomy_policy, interpolated, natural_wood, surface_clearance


class SurfaceGuard:
    roads = box(2, -1, 4, 1)
    paving = Polygon()
    road_bias = .025
    paving_bias = .12
    settings = dict(road_headroom_m=5.2, pedestrian_headroom_m=2.8)

    def ground_height(self, area):
        return .1


class NaturalTreeAnatomyTests(unittest.TestCase):
    def leaves(self):
        rng = np.random.default_rng(27)
        p = rng.normal(size=(600, 3))*[1.5, .8, 1.2]+[.4, 5.5, -.2]
        return p.reshape(-1, 3)

    def test_radii_taper_without_crown_scale_bulge(self):
        for street in (False, True):
            wood, report = natural_wood(np.zeros(3), .07 if street else .3,
                self.leaves(), "synthetic/tree", street, anatomy_policy(policy()))
            radii = report["leader_radii_m"]
            self.assertTrue(np.isfinite(wood).all())
            self.assertTrue((np.diff(radii) < 0).all())
            self.assertLess(radii[-1], radii[0]*.03)
            self.assertGreater(np.diff(report["leader_knots"]).min(), .001)
            triangles = wood.reshape(-1, 3, 3)
            self.assertGreater(np.linalg.norm(np.cross(triangles[:, 1]-triangles[:, 0],
                                                       triangles[:, 2]-triangles[:, 0]), axis=1).min(), 1e-12)
            self.assertGreaterEqual(report["scaffold_count"], 4)
            branches = {row["id"]: row for row in report["branches"]}
            for branch in report["branches"]:
                self.assertTrue((np.diff(branch["radii_m"]) < 0).all())
                if branch["kind"] == "scaffold":
                    start = interpolated(report["leader_centerline"], branch["attach_fraction"],
                                         report["leader_knots"])
                    np.testing.assert_allclose(start, branch["centerline"][0])
                else:
                    start = interpolated(branches[branch["parent"]]["centerline"], branch["attach_fraction"])
                    np.testing.assert_allclose(start, branch["centerline"][0])
            again, second = natural_wood(np.zeros(3), .07 if street else .3,
                self.leaves(), "synthetic/tree", street, anatomy_policy(policy()))
            np.testing.assert_array_equal(wood, again)
            self.assertEqual(report, second)

    def test_street_scaffolds_start_near_crown_not_at_the_ground(self):
        _, report = natural_wood(np.zeros(3), .06, self.leaves()+[0, 2, 0],
                                 "synthetic/street", True, anatomy_policy(policy()))
        for row in report["branches"]:
            if row["kind"] == "scaffold":
                self.assertGreater(row["centerline"][0][1], 4)
        self.assertGreater(report["leader_radii_m"][0], .06)

    def test_actual_swept_triangles_not_distant_low_leaves_determine_headroom(self):
        leaves = np.array([[0, 2, 0], [.1, 2.1, .1], [0, 2.1, .1],
                           [2.5, 6, 0], [2.6, 6.1, .1], [2.5, 6.1, .1]])
        self.assertAlmostEqual(surface_clearance(leaves, SurfaceGuard(), .06), .675)
        # A low blade moved towards the road must include its full wind sweep.
        leaves[:3, 0] += 1.85
        self.assertLess(surface_clearance(leaves, SurfaceGuard(), .06), 0)
        # Exact supported planter soil may exempt ground-contact wood only.
        self.assertTrue(np.isinf(surface_clearance(leaves, SurfaceGuard(), soil=box(-1, -1, 5, 2))))

    def test_profile_bounds_are_finite(self):
        cfg = copy.deepcopy(policy())
        cfg["tree_anatomy"]["lower_street_crowns_m"] = 99
        with self.assertRaises(ValueError):
            anatomy_policy(cfg)

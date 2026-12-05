import unittest

import numpy as np
from shapely.geometry import Polygon, box

from tools.natural_planting import policy
from tools.natural_crown_resize import larger_foliage, required_lift, resize_crown, resize_policy, warp_upper


class ClearGuard:
    def __init__(self):
        self.roads = self.paving = Polygon()
        self.road_bias = self.paving_bias = 0.
        self.parks = {}
        self.settings = dict(maximum_crown_raise_m=4., pedestrian_headroom_m=2.8, road_headroom_m=5.2)

    def crown_offsets(self, item):
        yield np.zeros(3)

    def crown_raise(self, foliage, item):
        return 0., None

    def validate_structure(self, wood, foliage, item):
        return None


class CrownResizeTests(unittest.TestCase):
    def parts(self):
        blade = np.array([[-.08, 0, 0], [0, .01, -.04], [.08, 0, 0],
                          [-.08, 0, 0], [.08, 0, 0], [0, .01, .04]])
        leaves = np.concatenate([blade+[x, y, z] for x, y, z in
                                ((-1, 2, -1), (1, 4, 1), (-1, 3.9, 1), (1, 2.2, -1))])
        return [("Scenery_leaf0", leaves)]

    def test_measured_width_and_height_double_with_unchanged_leaf_dimensions(self):
        parts = self.parts()
        result, _, _, _, measured = larger_foliage(parts, np.zeros(3), "fixture/tree", resize_policy(policy()))
        p, q = parts[0][1], result[0][1]
        self.assertTrue((np.array(measured) >= 2).all())
        self.assertTrue((np.ptp(q, axis=0)/np.ptp(p, axis=0) >= 2).all())
        self.assertAlmostEqual(q[:, 1].min(), p[:, 1].min())
        self.assertEqual(len(q), len(p)*4)
        sizes = np.ptp(p.reshape(-1, 6, 3), axis=1)
        for copy in q.reshape(4, -1, 6, 3):
            np.testing.assert_allclose(np.ptp(copy, axis=1), sizes, atol=1e-10)
        reversed_parts = [(parts[0][0], p.reshape(-1, 6, 3)[::-1].reshape(-1, 3))]
        other = larger_foliage(reversed_parts, np.zeros(3), "fixture/tree", resize_policy(policy()))[0]
        np.testing.assert_allclose(np.unique(q, axis=0), np.unique(other[0][1], axis=0))

    def test_lower_trunk_and_active_forked_roots_are_exactly_preserved(self):
        lower = np.array([[.1, .1, 0], [0, .4, .1], [.1, .7, .1]])
        roots = np.array([[.2, 0, 0], [1, -.006, 0], [.7, -.02, .05]])
        wood = np.concatenate([lower, [[0, 2, 0], [.1, 3, 0], [0, 4, .1]], roots])
        parts = self.parts()+[("Scenery_bark", wood)]
        previous = dict(root_vertex_count=3, roots=[dict(end=[1, -.006, 0])],
                        leader_base=[0, 2, 0], leader_tip=[0, 4, .1])
        for cluster in ("park", "street_unchanged"):
            result, report = resize_crown(parts, dict(position=[0, 0, 0], identity="fixture/"+cluster,
                cluster=cluster, ground_footprint=[[-1, -1], [1, -1], [1, 1], [-1, 1]]),
                resize_policy(policy()), previous, ClearGuard())
            q = dict(result)["Scenery_bark"]
            np.testing.assert_array_equal(q[:3], lower)
            np.testing.assert_array_equal(q[-3:], roots)
            self.assertEqual(report["roots"], previous["roots"])
            self.assertTrue(report["canopy_resized"])
            self.assertFalse(report["wood_preserved"])
            self.assertFalse(report["inherited_foliage_preserved"])
        # The warp is continuous at the stationary-trunk threshold.
        q = warp_upper(np.array([[.1, 1.4-1e-8, 0], [.1, 1.4+1e-8, 0]]),
                       np.zeros(3), np.array([0, 2, 0]), np.ones(3)*2, np.ones(3), 2)
        self.assertLess(np.linalg.norm(q[1]-q[0]), 1e-6)

    def test_unsafe_full_growth_fails_without_partial_size_substitution(self):
        class Blocked(ClearGuard):
            def crown_raise(self, foliage, item):
                return None, "Mapped park boundary"
        parts = self.parts()+[("Scenery_bark", np.array([[0, 0, 0], [0, 2, 0], [0, 3, 0],
                                                       [0, 0, 0], [1, 0, 0], [1, -.01, .1]]))]
        result, report = resize_crown(parts, dict(position=[0, 0, 0], identity="fixture/blocked"),
            resize_policy(policy()), dict(root_vertex_count=3), Blocked())
        self.assertIsNone(result)
        self.assertEqual(report["blocked_reason"], "Mapped park boundary")
        cfg = policy()
        cfg["crown_resize"]["triangle_budget"] = 99999999
        with self.assertRaises(ValueError):
            resize_policy(cfg)

    def test_existing_stationary_lower_trunk_is_not_a_new_headroom_intrusion(self):
        guard = ClearGuard()
        guard.roads = box(-1, -1, 1, 1)
        guard.heights = lambda x, z: np.zeros_like(x)
        self.assertAlmostEqual(required_lift(np.array([[0, .2, 0], [0, 4., 0]]),
                                            np.array([0., 1.]), guard, None), 1.2)

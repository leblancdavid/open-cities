import copy
import unittest

import numpy as np
from shapely.geometry import Polygon, box

from tests.test_terrain_elevation import fixture
from tools.natural_bulk import root_geometry
from tools.natural_canopy import soften_wood
from tools.natural_planting import policy
from tools.natural_props import tapered_segment
from tools.natural_tree_scale import (
    OverheadPlanting, expanded_leaves, gentler_trunk, scale_policy)
from tools.terrain_elevation import SupportGrid


class NaturalTreeScaleTests(unittest.TestCase):
    def leaves(self):
        return np.array([[[x-.08, y, z], [x, y+.01, z-.04], [x+.08, y, z],
                          [x-.08, y, z], [x+.08, y, z], [x, y+.01, z+.04]]
                         for x, y, z in ((-.6, 3, -.4), (.5, 3.5, .5), (.1, 2.8, -.2))])

    def test_measured_double_width_preserves_leaf_size_and_area_density(self):
        leaves = self.leaves()
        p = leaves.reshape(-1, 3)
        result, measured, _ = expanded_leaves([("Scenery_leaf0", p)], np.zeros(3), 2.05, 4, "fixture/tree")
        q = result[0][1].reshape(-1, 6, 3)
        self.assertEqual(len(q), len(leaves)*4)
        self.assertTrue((np.array(measured) >= 2).all())
        before = np.ptp(leaves, axis=1)
        for i in range(4):
            np.testing.assert_allclose(np.ptp(q[i*len(leaves):(i+1)*len(leaves)], axis=1), before, atol=1e-10)
        other, _, _ = expanded_leaves([("Scenery_leaf0", leaves[::-1].reshape(-1, 3))],
                                      np.zeros(3), 2.05, 4, "fixture/tree")
        np.testing.assert_allclose(np.unique(q.reshape(-1, 3), axis=0),
                                   np.unique(other[0][1], axis=0))

    def test_trunk_taper_has_measured_top_to_base_ratio(self):
        source = np.concatenate([
            tapered_segment([0, 0, 0], [.03, 1.5, 0], .3, .12),
            tapered_segment([.03, 1.5, 0], [0, 2.8, 0], .12, .025)])
        smooth, _ = soften_wood(source, 0, "fixture/wood")
        q, radius, top = gentler_trunk(smooth, np.zeros(3), scale_policy(policy()), 0)
        base_center, top_center = q[504], q[507]
        base_ring = q[np.arange(14)*6]
        top_ring = q[5*84+np.arange(14)*6+5]
        ratio = np.linalg.norm(top_ring-top_center, axis=1).mean()/np.linalg.norm(base_ring-base_center, axis=1).mean()
        self.assertAlmostEqual(ratio, .78, places=5)
        np.testing.assert_allclose(base_center, [0, 0, 0], atol=1e-6)
        self.assertAlmostEqual(top, 2.8, places=5)

    def guard(self):
        guard = OverheadPlanting.__new__(OverheadPlanting)
        support = fixture()
        support["heights_m"] = [[100]*41 for _ in range(41)]
        guard.grid = SupportGrid(support)
        guard.settings = scale_policy(policy())
        guard.roads, guard.paving = box(0, -2, 10, 0), box(0, 2, 10, 6)
        guard.supported, guard.blocked = box(-20, -20, 20, 20), Polygon()
        guard.road_bias, guard.paving_bias = .025, .12
        guard.fixtures, guard.parks = [], {}
        return guard

    def test_actual_paving_height_and_fixture_clearances(self):
        guard = self.guard()
        leaf = np.array([[4, 1, 3], [6, 2, 3], [5, 1, 5]])
        raise_m, reason = guard.crown_raise([("leaf", leaf)], {})
        self.assertIsNone(reason)
        self.assertAlmostEqual(raise_m, 1.92)
        guard.fixtures = [(box(4, 3, 6, 5), 0, 6)]
        self.assertIsNotNone(guard.crown_raise([("leaf", leaf)], {})[1])
        road_leaf = leaf.copy()
        road_leaf[:, 2] -= 4
        guard.fixtures = []
        self.assertIsNotNone(guard.crown_raise([("leaf", road_leaf)], {})[1])

    def test_support_peak_under_crown_cannot_be_missed(self):
        guard = self.guard()
        data = fixture()
        data.update(x0=0, z0=0, spacing_m=4,
                    heights_m=[[100, 100, 100], [100, 110, 100], [100, 100, 100]])
        guard.grid = SupportGrid(data)
        conflict = box(3.1, 3.1, 3.2, 3.2)
        self.assertEqual(guard.ground_height(conflict), 10)
        self.assertGreaterEqual(guard.ground_height(conflict), guard.grid.height(3.2, 3.2))

    def test_prominent_roots_gain_visible_bulk_without_floating_tips(self):
        height = lambda x, z: .01*x-.02*z
        old, _ = root_geometry([0, 0, 0], .2, "fixture/tree", height, box(-2, -2, 2, 2))
        new, roots = root_geometry([0, 0, 0], .2, "fixture/tree", height, box(-2, -2, 2, 2),
                                  maximum_spread=1.65, prominence=2, spread_factor=1.5)
        self.assertGreater(new[:, 1].max(), old[:, 1].max()*1.5)
        self.assertGreater(np.ptp(new[:, 0]), np.ptp(old[:, 0])*1.2)
        for item in roots:
            x, y, z = item["end"]
            self.assertAlmostEqual(y, height(x, z)-.006)

    def test_policy_limits_are_explicit(self):
        for key, value in (("canopy_width_multiplier", 1.5), ("triangle_budget", 999999),
                           ("root_prominence", 10), ("maximum_crown_offset_m", 50)):
            cfg = copy.deepcopy(policy())
            cfg["tree_scale"][key] = value
            with self.assertRaises(ValueError):
                scale_policy(cfg)


if __name__ == "__main__":
    unittest.main()

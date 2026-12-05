import unittest
import numpy as np
from shapely.geometry import Polygon, box
from tools.natural_planting import policy
from tools.natural_street_height import capped_foliage, height_plan, height_policy


class StreetHeightTests(unittest.TestCase):
    def test_cap_uses_maximum_relative_height_not_world_altitude_and_not_every_tree(self):
        def row(identity, base, height, cluster="street_unchanged"):
            return dict(identity=identity, position=[0, base, 0], cluster=cluster,
                        bounds=dict(maximum=[1, base+height, 1]))
        rows = [row("short", 100, 4), row("tall", -20, 9), row("medium", 0, 7),
                row("park", 0, 50, "park")]
        spec = height_policy(policy())
        plan = height_plan(rows, spec)
        self.assertAlmostEqual(plan["maximum_street_height_m"], 6.03)
        self.assertEqual(plan["affected_ids"], ["medium", "tall"])
        self.assertEqual(plan, height_plan(rows[::-1], spec))
        with self.assertRaises(ValueError):
            height_plan([rows[-1]], spec)

    def test_blades_keep_shape_and_horizontal_location_with_real_headroom(self):
        class Guard:
            roads = box(.5, -2, 3, 3)
            paving = box(-3, -3, .4, 3)
            road_bias = paving_bias = 99.  # Deliberately irrelevant remote offsets.
            settings = dict(road_headroom_m=5.2, pedestrian_headroom_m=2.8)

            def surface_height(self, area, kind):
                return .05 if kind == "road" else .12
        blade = np.array([[-.08, 0, 0], [0, .01, -.04], [.08, 0, 0],
                          [-.08, 0, 0], [.08, 0, 0], [0, .01, .04]])
        p = np.concatenate([blade+[x, y, z] for x, y, z in
                            ((1, 6, 0), (1.2, 8, .2), (-.5, 5, -.2), (-.4, 7, .3))])
        result, error = capped_foliage([("Vegetation_leaf", p)], np.zeros(3), 5.77, Guard())
        self.assertIsNone(error)
        q = result[0][1]
        np.testing.assert_allclose(q[:, [0, 2]], p[:, [0, 2]])
        np.testing.assert_allclose(np.ptp(q.reshape(-1, 6, 3), axis=1),
                                   np.ptp(p.reshape(-1, 6, 3), axis=1))
        self.assertLessEqual(q[:, 1].max(), 5.77)
        self.assertGreaterEqual(q[:12, 1].min(), 5.25)
        self.assertGreaterEqual(q[12:, 1].min(), 2.92)
        _, error = capped_foliage([("Vegetation_leaf", p)], np.zeros(3), 4.5, Guard())
        self.assertIsNotNone(error)

    def test_policy_rejects_unbounded_caps(self):
        cfg = policy()
        cfg["street_tree_height"]["maximum_height_multiplier"] = .1
        with self.assertRaises(ValueError):
            height_policy(cfg)

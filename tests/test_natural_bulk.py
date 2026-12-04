import copy
import unittest

import numpy as np
from shapely.geometry import Point, box

from tools.natural_bulk import (
    assign_triangles, bulk_policy, grow_parts, inflate_tubes, root_geometry)
from tools.natural_planting import policy
from tools.natural_props import tapered_segment
from tools.visual_primitives import ellipsoid_faces


class NaturalBulkTests(unittest.TestCase):
    def test_thickened_tubes_retain_axes_and_attachment_points(self):
        p = tapered_segment([0, .2, 0], [.4, 2, .6], .1, .035)
        q, radius = inflate_tubes(p, 3, .2)
        np.testing.assert_allclose(q[6], p[6])
        np.testing.assert_allclose(q[9], p[9])
        self.assertGreater(radius, .28)
        self.assertTrue(np.isfinite(q).all())
        with self.assertRaises(ValueError):
            inflate_tubes(p[:15], 3, .2)
        with self.assertRaises(ValueError):
            inflate_tubes(p[::-1], 3, .2)

    def test_roots_are_deterministic_supported_and_within_soil_mask(self):
        height = lambda x, z: .025*x-.015*z
        mask = box(-.65, -.65, .65, .65)
        p, records = root_geometry([0, 0, 0], .18, "fixture/tree", height, mask)
        again, other = root_geometry([0, 0, 0], .18, "fixture/tree", height, mask)
        np.testing.assert_array_equal(p, again)
        self.assertEqual(records, other)
        self.assertGreaterEqual(len(records), 3)
        for x, y, z in p:
            self.assertTrue(mask.covers(Point(x, z)))
            self.assertGreaterEqual(y+1e-8, height(x, z)-.035)
        for record in records:
            x, y, z = record["end"]
            self.assertAlmostEqual(y, height(x, z)-.006)
        # No root is forced across a planter edge to fill the requested count.
        _, tiny = root_geometry([0, 0, 0], .18, "fixture/tree", height, box(-.02, -.02, .02, .02))
        self.assertEqual(tiny, [])

    def test_stocky_tree_and_low_props_keep_anchor_and_gain_volume(self):
        cfg = bulk_policy(policy())
        bark = tapered_segment([0, 0, 0], [0, 2.6, 0], .07, .025)
        leaves = np.array(ellipsoid_faces([0, 3.4, 0], [.45, 1, .4])).reshape(-1, 3)
        item = dict(identity="fixture/young", position=[0, 0, 0])
        parts, result = grow_parts([("Scenery_bark", bark), ("Scenery_leaf0", leaves)], item,
                                  1, cfg, lambda x, z: 0, box(-2, -2, 2, 2))
        self.assertGreater(result["collar_radius_m"], result["previous_collar_radius_m"]*1.5)
        self.assertGreater(result["width_factor"], 1.45)
        self.assertTrue(result["roots"])
        np.testing.assert_allclose(parts[0][1][6], bark[6])
        for kind, role in (("stones", "Riverfront_rock"), ("shrub", "Riverfront_shrub")):
            p = np.array(ellipsoid_faces([0, .25, 0], [.4, .25, .3])).reshape(-1, 3)
            grown, detail = grow_parts([(role, p)], dict(item, kind=kind), 1, cfg,
                                       lambda x, z: 0, box(-2, -2, 2, 2))
            self.assertTrue((np.ptp(grown[0][1], axis=0) > np.ptp(p, axis=0)).all())
            self.assertFalse(detail["roots"])

    def test_envelope_ownership_handles_different_sizes_and_reorder(self):
        p = np.array([[0, 0, 0], [1, 1, 0], [0, 1, 1],
                      [5, 0, 0], [5.1, 1, 0], [5, 1, .1]])
        triangles = np.arange(6).reshape(-1, 3)
        records = [dict(bounds=dict(minimum=[-1, 0, -1], maximum=[3, 2, 3])),
                   dict(bounds=dict(minimum=[4.9, 0, -.1], maximum=[5.2, 2, .2]))]
        np.testing.assert_array_equal(assign_triangles(p, triangles, records), [0, 1])
        np.testing.assert_array_equal(assign_triangles(p, triangles, records[::-1]), [1, 0])
        with self.assertRaises(ValueError):
            assign_triangles(p, triangles, records[:1])

    def test_unbounded_profiles_are_rejected(self):
        for key, value in (("wood_radius_range", [1, 50]), ("root_count_range", [1, 500]),
                           ("maximum_root_spread_m", 500), ("maximum_crown_width_factor", 99)):
            cfg = copy.deepcopy(policy())
            cfg["bulk"][key] = value
            with self.assertRaises(ValueError):
                bulk_policy(cfg)


if __name__ == "__main__":
    unittest.main()

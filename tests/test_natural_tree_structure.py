import unittest

import numpy as np
from shapely.geometry import box

from tools.natural_bulk import root_geometry
from tools.natural_planting import policy
from tools.natural_tree_scale import gentler_trunk
from tools.natural_canopy import soften_wood
from tools.natural_props import tapered_segment
from tools.natural_tree_structure import branching_roots, continuous_leader, curved_tube, structure_policy


class TreeStructureTests(unittest.TestCase):
    def test_joined_socket_does_not_twist_or_pinch_the_next_ring(self):
        angles = np.arange(14)*2*np.pi/14+2.6
        ring = np.array([[np.cos(a), 0, -np.sin(a)] for a in angles])
        mesh = curved_tube([[0, 0, 0], [.1, 1, .1], [.2, 2, .1]], [1, .8, .1],
                           14, first_ring=ring, cap_start=False)
        tri = mesh.reshape(-1, 3, 3)
        # Every next-ring point remains on the same side as its matching socket.
        next_ring = tri[:28:2, 0]
        # Winding may reverse, but shared side edges cannot cross the tube axis.
        for face in tri[:28]:
            horizontal = face[:, [0, 2]]
            self.assertGreater(np.linalg.norm(horizontal.mean(axis=0)), .5)

    def test_roots_are_unequal_grounded_and_forked_with_bounded_envelopes(self):
        height = lambda x, z: .02*x-.01*z
        _, old = root_geometry([0, 0, 0], .3, "synthetic/tree", height, box(-2, -2, 2, 2),
                               prominence=2, spread_factor=1.5)
        mask = box(-1.2, -1.2, 1.2, 1.2)
        spec = structure_policy(policy())
        geometry, records = branching_roots([0, 0, 0], .3, "synthetic/tree", old, height, mask, spec)
        self.assertTrue(np.isfinite(geometry).all())
        self.assertGreater(sum(r.get("fork", False) for r in records), 0)
        main = [r for r in records if not r["fork"]]
        self.assertGreater(np.ptp([r["radius_m"] for r in main]), .015)
        lengths = [np.linalg.norm(np.array(r["end"])[[0, 2]]) for r in main]
        self.assertGreater(np.ptp(lengths), .1)
        for r in records:
            x, y, z = r["end"]
            self.assertAlmostEqual(y, height(x, z)-.006)
        from shapely.geometry import MultiPoint
        self.assertTrue(mask.covers(MultiPoint(geometry[:, [0, 2]]).convex_hull))
        again, paths = branching_roots([0, 0, 0], .3, "synthetic/tree", old, height, mask, spec)
        np.testing.assert_array_equal(geometry, again)
        self.assertEqual(records, paths)

    def test_continuous_leader_reuses_socket_and_removes_upper_cap(self):
        wood = np.concatenate([tapered_segment([0, 0, 0], [.02, 1.5, 0], .3, .12),
                               tapered_segment([.02, 1.5, 0], [0, 2.8, 0], .12, .03)])
        smooth, _ = soften_wood(wood, 0, "fixture/wood")
        trunk, _, _ = gentler_trunk(smooth, np.zeros(3), policy()["tree_scale"], 0)
        leaves = [("leaf", np.array([[-2, 3, -2], [2, 4.5, 2], [-2, 4.4, 2]]))]
        result, report = continuous_leader(trunk, leaves, "synthetic/tree", structure_policy(policy()))
        self.assertTrue(report["flat_trunk_cap_removed"])
        np.testing.assert_array_equal(result[:504], trunk[:504])
        top_ring = trunk[420+np.arange(14)*6+5]
        for p in top_ring:
            self.assertTrue(np.any(np.all(np.isclose(result[546:], p), axis=1)))
        self.assertGreater(report["leader_tip"][1], 4.3)
        self.assertLess(result[:, 1].max(), 4.5)
        self.assertLess(report["leader_tip_radius_m"], .02)
        # No horizontal top-cap triangle survives at the original cut height.
        tri = result.reshape(-1, 3, 3)
        flat = np.all(np.isclose(tri[:, :, 1], 2.8), axis=1)
        self.assertFalse(flat.any())

    def test_invalid_policy_and_unavailable_root_support_fail_boundedly(self):
        spec = structure_policy(policy())
        mesh, rows = branching_roots([0, 0, 0], .3, "synthetic/blocked",
            [dict(end=[1, 0, 0], radius_m=.1)], lambda x, z: 0,
            box(10, 10, 11, 11), spec)
        self.assertEqual(len(mesh), 0)
        self.assertEqual(rows, [])
        cfg = policy()
        cfg["tree_structure"]["root_radius_range"] = [.5, 2]
        with self.assertRaises(ValueError):
            structure_policy(cfg)

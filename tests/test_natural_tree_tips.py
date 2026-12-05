import copy
import unittest

import numpy as np
from shapely.geometry import box

from tools.natural_planting import policy
from tools.natural_tree_tips import cover_tip, tip_policy


class Guard:
    def crown_raise(self, foliage, item):
        return 0., None


class TipFoliageTests(unittest.TestCase):
    def fixture(self):
        blade = np.array([[-.08, 0, 0], [0, .01, -.04], [.08, 0, 0],
                          [-.08, 0, 0], [.08, 0, 0], [0, .01, .04]])
        leaves = np.concatenate([blade+[x, y, z] for x, y, z in
            ((-1, 2, -1), (1, 3.2, 1), (-1, 3, 1), (1, 2, -1))])
        wood = np.array([[0, 0, 0], [.2, 2, 0], [0, 3.1, 0]])
        parts = [("Scenery_bark", wood), ("Scenery_leaf0", leaves)]
        item = dict(identity="synthetic/tree/17", canopy_footprint=list(box(-1.2, -1.2, 1.2, 1.2).exterior.coords))
        prior = dict(flat_trunk_cap_removed=True, leader_base=[0, 2, 0], leader_tip=[0, 3.1, 0],
                     collar_radius_m=.3, roots=[dict(end=[1, 0, 0])], foliage_preserved=True)
        return parts, item, prior

    def test_adds_local_whole_blades_without_changing_wood_or_old_leaves(self):
        parts, item, previous = self.fixture()
        result, detail = cover_tip(parts, item, tip_policy(policy()), previous, Guard())
        q = dict(result)
        np.testing.assert_array_equal(q["Scenery_bark"], parts[0][1])
        np.testing.assert_array_equal(q["Scenery_leaf0"][:len(parts[1][1])], parts[1][1])
        added = q["Scenery_leaf0"][len(parts[1][1]):].reshape(-1, 6, 3)
        self.assertEqual(len(added), 135)
        self.assertEqual(detail["added_leaf_count"], len(added))
        self.assertEqual(detail["roots"], previous["roots"])
        self.assertTrue(detail["wood_preserved"])
        # Every extra blade retains an existing blade's dimensions, and stays local.
        source_sizes = np.ptp(parts[1][1].reshape(-1, 6, 3), axis=1)
        for blade in added:
            self.assertTrue(np.any(np.all(np.isclose(source_sizes, np.ptp(blade, axis=0)), axis=1)))
        self.assertLess(np.linalg.norm(added.mean(axis=1)[:, [0, 2]], axis=1).max(), .6)
        np.testing.assert_array_equal(q["Scenery_leaf0"].min(axis=0), parts[1][1].min(axis=0))
        np.testing.assert_array_equal(q["Scenery_leaf0"].max(axis=0), parts[1][1].max(axis=0))
        again, _ = cover_tip(parts[::-1], item, tip_policy(policy()), previous, Guard())
        np.testing.assert_array_equal(q["Scenery_leaf0"], dict(again)["Scenery_leaf0"])

    def test_unsafe_missing_leader_and_unbounded_policy_are_not_silently_approved(self):
        parts, item, previous = self.fixture()
        bad = copy.deepcopy(previous)
        bad.pop("leader_tip")
        self.assertIsNone(cover_tip(parts, item, tip_policy(policy()), bad, Guard())[0])
        class Blocked:
            def crown_raise(self, foliage, item):
                return None, "Fixture exclusion"
        self.assertIsNone(cover_tip(parts, item, tip_policy(policy()), previous, Blocked())[0])
        cfg = policy()
        cfg["tip_foliage"]["leaves_per_spray"] = 99999
        with self.assertRaises(ValueError):
            tip_policy(cfg)

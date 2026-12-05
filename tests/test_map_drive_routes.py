import copy
import unittest
from unittest.mock import patch

from tools import map_drive_routes as routes


def fixture():
    grid = dict(schema_version=1, x0=-100, z0=-100, spacing_m=10,
                vertical_origin_m=0, origin_lon_lat=[0, 0],
                provenance=dict(attribution="Invented CC0 support fixture"),
                heights_m=[[.03*(-100+x*10)+.02*(-100+z*10) for x in range(31)]
                           for z in range(21)])
    old = dict(id="fixture/old", source_feature_id="fixture/source",
               centerline=[[-40, -1.175, 0], [40, 1.225, 0]], width_m=6, properties={})
    added = dict(id="fixture/continuation", source_feature_id="fixture/source",
                 centerline=[[40, 1.225, 0], [100, 3.025, 0]], width_m=6, properties={})
    parent = dict(ground=dict(center=[0, 0, 0], size=[100, .2, 40]), roads=[old])
    candidate = dict(ground=dict(center=[30, 0, 0], size=[160, .2, 40]),
                     roads=[copy.deepcopy(old), added],
                     terrain=dict(status="applied", support_grid=grid))
    return parent, candidate


class SeamRouteTests(unittest.TestCase):
    def test_route_crosses_explicit_join_and_ground_boundary_on_shared_support(self):
        parent, candidate = fixture()
        before = copy.deepcopy((parent, candidate))
        plan = routes.seam_routes(parent, candidate)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(len(plan["candidates"]), 1)
        row = plan["candidates"][0]
        self.assertEqual(row["road_join"][::2], [40, 0])
        self.assertAlmostEqual(row["road_join"][1], 1.225)
        self.assertAlmostEqual(row["terrain_seam"][0], 50)
        self.assertLess(row["start"][0], 40)
        self.assertGreater(row["end"][0], 50+7.9)
        self.assertGreaterEqual(row["length_m"], 25)
        for x, y, z in row["samples"]:
            self.assertAlmostEqual(y, .03*x+.02*z+.025)
        self.assertEqual((parent, candidate), before)

    def test_order_reversal_and_second_expansion_shape_keep_stable_route_identity(self):
        parent, candidate = fixture()
        extra = dict(id="fixture/other", source_feature_id="fixture/other",
                     centerline=[[-20, 0, -15], [20, 0, -15]], width_m=6, properties={})
        parent["roads"].append(extra)
        candidate["roads"].insert(1, copy.deepcopy(extra))
        first = routes.seam_routes(parent, candidate)
        parent["roads"].reverse()
        candidate["roads"][:2] = copy.deepcopy(parent["roads"])
        self.assertEqual(routes.seam_routes(parent, candidate), first)
        for row in parent["roads"]+candidate["roads"]:
            row["centerline"].reverse()
        self.assertEqual(routes.seam_routes(parent, candidate), first)
        # Northward rather than eastward expansion, with different envelope proportions.
        parent, candidate = fixture()
        for row in parent["roads"]+candidate["roads"]:
            for point in row["centerline"]:
                point[0], point[2] = point[2], point[0]
        parent["ground"]["size"] = [40, .2, 100]
        candidate["ground"] = dict(center=[0, 0, 30], size=[40, .2, 160])
        second = routes.seam_routes(parent, candidate)
        self.assertEqual(second["status"], "planned")
        self.assertAlmostEqual(second["candidates"][0]["terrain_seam"][2], 50)

    def test_short_curved_disconnected_and_different_source_roads_need_review(self):
        for kind in ("short", "curved", "gap", "different_source", "bridge", "narrow", "tangent"):
            with self.subTest(kind=kind):
                parent, candidate = fixture()
                added = candidate["roads"][-1]
                if kind == "short":
                    added["centerline"][-1][0] = 55
                elif kind == "curved":
                    added["centerline"] = [[40, 0, 0], [50, 0, 12], [100, 0, 12]]
                elif kind == "gap":
                    added["centerline"][0][0] += .01
                elif kind == "different_source":
                    added["source_feature_id"] = "fixture/unassociated"
                elif kind == "bridge":
                    added["properties"]["bridge"] = "yes"
                elif kind == "narrow":
                    added["width_m"] = 1
                else:
                    added["centerline"] = [[40, 0, 0], [50, 0, 0], [40, 0, 5]]
                plan = routes.seam_routes(parent, candidate)
                self.assertEqual(plan["status"], "review_required")
                self.assertEqual(plan["candidates"], [])

    def test_no_terrain_missing_enlargement_and_insufficient_extent_are_not_passes(self):
        for kind in ("terrain", "equal", "extent"):
            with self.subTest(kind=kind):
                parent, candidate = fixture()
                if kind == "terrain":
                    candidate["terrain"] = {}
                elif kind == "equal":
                    candidate["ground"] = copy.deepcopy(parent["ground"])
                else:
                    candidate["ground"] = dict(center=[2.5, 0, 0], size=[105, .2, 40])
                self.assertEqual(routes.seam_routes(parent, candidate)["status"], "review_required")

    def test_changed_inherited_roads_are_not_accepted(self):
        parent, candidate = fixture()
        candidate["roads"][0]["width_m"] += 1
        with self.assertRaisesRegex(ValueError, "unchanged inherited"):
            routes.seam_routes(parent, candidate)

    def test_pair_budget_is_finite_and_missing_coverage_remains_review_required(self):
        parent, candidate = fixture()
        settings = routes.read_json(routes.ROOT / "config/map_generator.json")
        settings["capabilities"]["isolated_native_smoke_v1"]["seam_route_limits"]["maximum_pairs"] = 1
        wrong = copy.deepcopy(candidate["roads"][-1])
        wrong["id"] = "fixture/aaa"
        wrong["centerline"][0][0] += 1
        candidate["roads"].append(wrong)
        with patch.object(routes, "read_json", return_value=settings):
            plan = routes.seam_routes(parent, candidate)
        self.assertEqual(plan["examined"], 1)
        self.assertTrue(plan["search_truncated"])
        self.assertEqual(plan["status"], "review_required")


if __name__ == "__main__":
    unittest.main()

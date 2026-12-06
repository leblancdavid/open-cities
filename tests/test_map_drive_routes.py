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
    def test_multiple_boundaries_have_stable_separate_native_obligations(self):
        parent, candidate = fixture()
        candidate["ground"] = dict(center=[0, 0, 0], size=[220, .2, 160])
        vertical = dict(id="fixture/vertical", source_feature_id="fixture/vertical",
                        centerline=[[0, 0, -10], [0, 0, 10]], width_m=6, properties={})
        parent["roads"].append(vertical)
        candidate["roads"].insert(1, copy.deepcopy(vertical))
        for side, source, points in (
                ("west", "fixture/source", [[-40, 0, 0], [-100, 0, 0]]),
                ("south", "fixture/vertical", [[0, 0, 10], [0, 0, 70]]),
                ("north", "fixture/vertical", [[0, 0, -10], [0, 0, -70]])):
            candidate["roads"].append(dict(id="fixture/"+side, source_feature_id=source,
                                            centerline=points, width_m=6, properties={}))
        plan = routes.seam_routes(parent, candidate)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual([g["id"] for g in plan["coverage_groups"]], ["east", "north", "south", "west"])
        self.assertEqual(plan["uncovered_boundaries"], [])
        self.assertEqual(len(plan["candidates"]), 4)
        for group in plan["coverage_groups"]:
            self.assertEqual(group["candidate_ids"], [row["id"] for row in plan["candidates"]
                                                      if row["boundary"] == group["boundary"]])
        self.assertLess(next(row for row in plan["candidates"] if row["boundary"] == "north")["end"][2], 0)
        candidate["roads"][2:] = reversed(candidate["roads"][2:])
        self.assertEqual(routes.seam_routes(parent, candidate), plan)

    def test_unmapped_sides_are_explicitly_uncovered_not_invented_routes(self):
        parent, candidate = fixture()
        candidate["ground"]["size"][2] = 100
        plan = routes.seam_routes(parent, candidate)
        self.assertEqual([g["id"] for g in plan["coverage_groups"]], ["east"])
        self.assertEqual(plan["uncovered_boundaries"], ["north", "south"])

    def test_truncated_search_cannot_claim_complete_boundary_plan_even_with_a_route(self):
        parent, candidate = fixture()
        extra = copy.deepcopy(candidate["roads"][-1])
        extra["id"] = "fixture/z-extra"
        candidate["roads"].append(extra)
        config = routes.read_json(routes.ROOT / "config/map_generator.json")
        config["capabilities"]["isolated_native_smoke_v1"]["seam_route_limits"]["maximum_pairs"] = 1
        with patch.object(routes, "read_json", return_value=config):
            plan = routes.seam_routes(parent, candidate)
        self.assertTrue(plan["candidates"])
        self.assertTrue(plan["search_truncated"])
        self.assertEqual(plan["status"], "review_required")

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

    def test_gentle_curve_follows_mapped_points_and_keeps_join_and_boundary_samples(self):
        parent, candidate = fixture()
        candidate["roads"][-1]["centerline"] = [
            [40, 0, 0], [45, 0, .5], [50, 0, 1.5], [55, 0, 3], [100, 0, 16.5]]
        plan = routes.seam_routes(parent, candidate)
        self.assertEqual(plan["status"], "planned")
        row, = plan["candidates"]
        self.assertEqual(row["path_kind"], "gentle_curve")
        self.assertEqual(row["terrain_seam"][::2], [50, 1.5])
        self.assertIn(row["terrain_seam"], row["samples"])
        self.assertIn(row["road_join"], row["samples"])
        for sample in row["samples"]:
            self.assertAlmostEqual(sample[1], .03*sample[0]+.02*sample[2]+.025)
        for road in parent["roads"]+candidate["roads"]:
            road["centerline"].reverse()
        self.assertEqual(routes.seam_routes(parent, candidate), plan)

        for data in (parent, candidate):
            size = data["ground"]["size"]
            center = data["ground"]["center"]
            size[0], size[2] = size[2], size[0]
            center[0], center[2] = center[2], -center[0]
            for road in data["roads"]:
                for point in road["centerline"]:
                    point[0], point[2] = point[2], -point[0]
        rotated, = routes.seam_routes(parent, candidate)["candidates"]
        self.assertEqual(rotated["path_kind"], "gentle_curve")
        self.assertEqual(rotated["boundary"], "north")
        self.assertEqual(rotated["terrain_seam"][::2], [1.5, -50])

    def test_short_sharp_disconnected_and_different_source_roads_need_review(self):
        for kind in ("short", "sharp", "gap", "different_source", "bridge", "narrow", "tangent"):
            with self.subTest(kind=kind):
                parent, candidate = fixture()
                added = candidate["roads"][-1]
                if kind == "short":
                    added["centerline"][-1][0] = 55
                elif kind == "sharp":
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

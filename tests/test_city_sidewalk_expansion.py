import copy
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon, box

from tests.test_terrain_sidewalks import fixture as geometry_fixture
from tests.test_map_sidewalk_preservation import fixture as package_fixture
from tools import city_sidewalk_expansion as expansion
from tools import city_terrain_sidewalks as sidewalks
from tools import map_expansion_build as assembly
from tools.city_package import validate
from tools.map_generator import tree_hashes
from tools.reconstruct import read_json, write_json


def geometry():
    data, faces = geometry_fixture()
    before = dict(roads=[], ground=dict(center=[-80, 0, 0], size=[160, 0, 320]))
    road = copy.deepcopy(data["roads"][0])
    road["id"], road["source_feature_id"] = "synthetic/old", "synthetic/old"
    road["centerline"] = [[-112, 0, 0], [-20, 0, 0]]
    before["roads"].append(road)
    data["roads"].insert(0, copy.deepcopy(road))
    return data, before, faces


class ExpansionSidewalkPlanTests(unittest.TestCase):
    def test_only_exact_shared_expansion_names_are_ground_support(self):
        from tools.terrain_shading import is_ground
        for name in ("elevation_ground", "elevation_ground_0", "inferred_flat_ground",
                     "expansion_0123456789abcdef_elevation_ground",
                     "expansion_0123456789abcdef_elevation_ground_2"):
            self.assertTrue(is_ground(name), name)
        for name in ("expansion_custom_elevation_ground", "expansion_0123456789abcdeg_elevation_ground",
                     "expansion_0123456789abcdef_road_0", "authored_elevation_ground",
                     "expansion_0123456789abcdef_expansion_0123456789abcdef_elevation_ground"):
            self.assertFalse(is_ground(name), name)

    def test_added_records_only_full_width_support_and_whole_inherited_ground_reserved(self):
        data, before, faces = geometry()
        original = copy.deepcopy((data, before))
        result = expansion.propose(data, before, faces, Polygon(), sidewalks.policy(), [])
        self.assertTrue(result["proposals"])
        self.assertEqual(result["assessed_road_ids"], ["synthetic/road/line/0"])
        self.assertEqual((data, before), original)
        for row in result["proposals"]:
            self.assertEqual(row["source_road_id"], "synthetic/road/line/0")
            self.assertGreater(Polygon(row["footprint"]).bounds[0], .25)
            self.assertEqual(row["observed"]["width_m"], 4.5)
            self.assertNotIn("scene", row)
            self.assertEqual(row["support"]["kind"], "exported_ground_triangles")
        # An added road in the inherited ground cannot backfill old empty space.
        data["roads"][-1]["centerline"] = [[-112, 0, 25], [-20, 0, 25]]
        self.assertEqual(expansion.propose(data, before, faces, Polygon(), sidewalks.policy(), [])["proposals"], [])

    def test_cumulative_tile_and_triangle_limits_do_not_drop_retained_rows(self):
        data, before, faces = geometry()
        cfg = sidewalks.policy()
        retained = [dict(anchor_id="old/0", triangles=cfg["triangle_budget"])]
        original = copy.deepcopy(retained)
        result = expansion.propose(data, before, faces, Polygon(), cfg, retained)
        self.assertEqual(result["proposals"], [])
        self.assertEqual(retained, original)
        self.assertEqual(result["skipped"], [])
        self.assertEqual([item["budget"] for item in result["deferred"]], ["triangle_budget"])
        retained[0]["triangles"] += 1
        with self.assertRaisesRegex(ValueError, "budget"):
            expansion.propose(data, before, faces, Polygon(), cfg, retained)
        cfg["maximum_tiles"] = 2
        retained = [dict(anchor_id="old/0", triangles=1)]
        result = expansion.propose(data, before, faces, Polygon(), cfg, retained)
        self.assertEqual(len(result["proposals"]), 1)
        self.assertEqual(result["budgets"]["retained_tiles"], 1)
        self.assertEqual(result["budgets"]["proposed_tiles"], 1)
        self.assertTrue(result["deferred"])
        self.assertTrue(all(item["budget"] == "maximum_tiles" for item in result["deferred"]))

    def test_order_rotation_reservations_and_missing_evidence_remain_conservative(self):
        data, before, faces = geometry()
        cfg = sidewalks.policy()
        expected = expansion.propose(data, before, faces, Polygon(), cfg, [])
        self.assertEqual(expansion.propose(data, before, faces[::-1], Polygon(), cfg, [])["proposals"],
                         expected["proposals"])
        blocked = box(-160, -160, 160, 160)
        self.assertEqual(expansion.propose(data, before, faces, blocked, cfg, [])["proposals"], [])
        data["roads"][-1]["properties"].pop("sidewalk:both:width")
        result = expansion.propose(data, before, faces, Polygon(), cfg, [])
        self.assertEqual(result["proposals"], [])
        self.assertIn("width", result["skipped"][0]["reason"])
        # Different shape/orientation, with no invented default widths.
        data, before, faces = geometry()
        for value in (data, before):
            for road in value["roads"]:
                for point in road["centerline"]:
                    point[0], point[2] = point[2], -point[0]
        before["ground"] = dict(center=[0, 0, 80], size=[320, 0, 160])
        result = expansion.propose(data, before, faces, Polygon(), cfg, [])
        self.assertTrue(result["proposals"])
        self.assertTrue(all(Polygon(row["footprint"]).bounds[3] < -.25 for row in result["proposals"]))

    def test_changed_old_records_and_duplicate_road_ids_fail_closed(self):
        data, before, faces = geometry()
        data["roads"][0]["width_m"] += 1
        with self.assertRaisesRegex(ValueError, "Inherited road"):
            expansion.propose(data, before, faces, Polygon(), sidewalks.policy(), [])
        data, before, faces = geometry()
        data["roads"][-1]["id"] = before["roads"][0]["id"]
        with self.assertRaisesRegex(ValueError, "identity"):
            expansion.propose(data, before, faces, Polygon(), sidewalks.policy(), [])

    def test_exact_expansion_pair_immutable_plan_replay_and_staleness(self):
        case, cache = package_fixture(self)
        output = case.folder / "expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        before = tree_hashes(case.parent.parent), tree_hashes(output)
        path = case.folder / "new_area_plan.json"
        report = expansion.write_plan(case.parent, candidate, path)
        self.assertFalse(report["publishes_geometry"])
        self.assertFalse(report["selection_changed"])
        self.assertEqual(report["status"], "review_required_plan_only")
        self.assertTrue(report["assessed_road_ids"])
        self.assertTrue(report["proposals"])  # Includes exported namespaced expansion ground.
        self.assertEqual(expansion.check_plan(case.parent, candidate, path), read_json(path))
        self.assertEqual(before, (tree_hashes(case.parent.parent), tree_hashes(output)))
        with self.assertRaisesRegex(ValueError, "new plan"):
            expansion.write_plan(case.parent, candidate, path)
        with self.assertRaisesRegex(ValueError, "immutable"):
            expansion.write_plan(case.parent, candidate, output / "plan.json")
        report = read_json(path)
        report["publishes_geometry"] = True
        write_json(path, report)
        with self.assertRaisesRegex(ValueError, "stale"):
            expansion.check_plan(case.parent, candidate, path)
        report["publishes_geometry"] = False
        write_json(path, report)
        with patch.object(expansion, "framework_state", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "stale"):
                expansion.check_plan(case.parent, candidate, path)
        city = validate(candidate)
        city["visual_layers"][0]["translation"][0] += 1
        write_json(candidate, city)
        with self.assertRaises(ValueError):
            expansion.plan(case.parent, candidate)


if __name__ == "__main__":
    unittest.main()

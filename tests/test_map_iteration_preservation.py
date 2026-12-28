import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_sidewalk_publication_iteration import project_fixture
from tests.test_map_sidewalk_preservation import capture
from tests.test_map_street_height_iteration import altered, inventory
from tools import city_iterate, city_sidewalk_expansion as planner
from tools import map_expansion_build as assembly, map_iteration_preservation as state
from tools import map_native_validation as native
from tools.city_package import asset_path, digest, select, validate, selected_manifest
from tools.city_pipeline import copy_package
from tools.map_generator import tree_hashes
from tools.reconstruct import read_json, write_json

SECOND = [-.0013, -.0009, .0022, .0018]
THIRD = [-.0014, -.001, .0024, .002]


class IterationStateExpansionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name) / "project"
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case, previous, cls.source, plan = project_fixture(owner, cls.root)
        output = cls.root / "cities/published"
        city_iterate.build(output, root=cls.root, publish_expansion_sidewalks=True,
                           expansion_parent=previous, sidewalk_plan=plan)
        cls.parent = output / "city.json"
        cls.before = tree_hashes(cls.parent.parent)
        cls.cache = capture(cls.case, cls.parent, SECOND, "state_second")
        output = cls.root / "cities/expanded"
        cls.build_report = assembly.build(cls.parent, cls.cache, output, preserve_reviewed=True)
        cls.candidate = output / "city.json"

    def setUp(self):
        select(self.source, self.root)

    def test_explicit_state_keeps_reports_framework_tiles_assets_and_marks_new_area_unassessed(self):
        old, city = validate(self.parent), validate(self.candidate)
        report = read_json(asset_path(self.candidate, city["iteration"]))
        original = read_json(asset_path(self.parent, old["iteration"]))
        self.assertEqual(report["kind"], state.KIND)
        self.assertEqual(report["framework_files"], original["framework_files"])
        self.assertEqual(report["framework_sha256"], original["framework_sha256"])
        self.assertEqual(set(report["inherited_iteration"]), {
            "capability", "report", "report_sha256", "framework_files_sha256",
            "inherited_building_ids", "inherited_road_ids"})
        self.assertEqual(report["enabled"], {})
        self.assertEqual(report["verification"], "pending")
        self.assertEqual(report["visual_review"], "pending")
        self.assertEqual(report["new_area_status"], "unassessed_review_required")
        self.assertTrue(report["added_road_ids"])
        self.assertTrue(report["review_required"])
        self.assertEqual(city["visual_layers"], old["visual_layers"])
        self.assertEqual(tree_hashes(self.parent.parent), self.before)
        self.assertTrue(all(city["files"][key] == value for key, value in old["files"].items()))
        self.assertEqual(digest(asset_path(self.candidate, old["iteration"])), old["files"][old["iteration"]])
        native.preservation(self.parent, self.candidate)
        plan = city_iterate.plan(self.candidate, self.root)
        self.assertFalse(plan["initial_framework_inventory"])
        with self.assertRaises(ValueError):
            assembly.build(self.parent, self.cache, self.root / "cities/no_opt_in")

    def test_historical_state_cannot_be_verified_or_promoted_as_a_new_iteration(self):
        path = self.root / "work/fake_receipt.json"
        write_json(path, {"passed": True})
        with self.assertRaisesRegex(ValueError, "Historical"):
            city_iterate.verification(self.candidate, self.root / "missing_engine", self.root / "work/no_verify", self.root)
        with self.assertRaisesRegex(ValueError, "Historical"):
            city_iterate.promote(self.candidate, path, True, self.root)
        self.assertEqual(selected_manifest(self.root), self.source)
        self.assertFalse((self.root / "work/no_verify").exists())

    def test_sidewalk_history_checks_the_actual_published_map_and_new_road_boundary(self):
        city = validate(self.candidate)
        original = inventory(self.candidate)
        with altered(self.candidate, city["iteration"]) as (doc, save):
            inherited = doc["inherited_iteration"]
            inherited["inherited_road_ids"].append(doc["added_road_ids"].pop())
            inherited["inherited_road_ids"].sort()
            save()
            with altered(self.candidate, city["expansion"]) as (report, update):
                native.layer_proof(report, "iteration").update(inherited)
                report["counts"]["added_road_records"] -= 1
                update()
                changed = validate(self.candidate)
                with self.assertRaisesRegex(ValueError, "map prefix: roads"):
                    inventory(self.candidate)
                data = read_json(asset_path(self.candidate, city["map"]))
                blockers = assembly.parent_blockers(self.candidate, changed, data, preserve_reviewed=True)
                self.assertIn("iteration_preservation_required", {row["code"] for row in blockers})
        parent = validate(self.parent)
        for field in ("map", "terrain_sidewalks"):
            with self.subTest(field=field), altered(self.candidate, parent[field]) as (doc, save):
                if field == "map":
                    doc["roads"].pop()
                else:
                    doc["expansion_publication"]["plan_sha256"] = "0"*64
                save()
                with self.assertRaisesRegex(ValueError, "Historical sidewalk publication"):
                    inventory(self.candidate)
        self.assertEqual(inventory(self.candidate), original)

    def test_changed_framework_lineage_frame_or_approval_claim_fails(self):
        for kind in ("framework", "lineage", "map", "terrain", "approval", "mode"):
            with self.subTest(kind=kind):
                candidate = copy_package(self.candidate, self.root / ("cities/tamper_"+kind))
                city = validate(candidate)
                relative = city["iteration"]
                path = asset_path(candidate, relative)
                report = read_json(path)
                if kind == "framework":
                    report["framework_files"][next(iter(report["framework_files"]))] = "0"*64
                elif kind == "lineage":
                    report["inherited_iteration"]["report_sha256"] = "0"*64
                elif kind == "map":
                    report["source_map_sha256"] = "0"*64
                elif kind == "terrain":
                    report["terrain_state"] = {}
                elif kind == "approval":
                    report["visual_review"] = "explicitly_reviewed"
                else:
                    report["enabled"] = {"publish_expansion_sidewalks": True}
                write_json(path, report)
                city["files"][relative] = digest(path)
                write_json(candidate, city)
                with self.assertRaises(ValueError):
                    native.preservation(self.parent, candidate)

    def test_repeated_expansion_and_new_scoped_publication_keep_historical_chain(self):
        self.case.raw["elements"].reverse()
        cache = capture(self.case, self.candidate, THIRD, "state_third")
        output = self.root / "cities/expanded_again"
        assembly.build(self.candidate, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        native.preservation(self.candidate, candidate)
        self.assertEqual(validate(candidate)["visual_layers"], validate(self.parent)["visual_layers"])
        # A new explicit selected publication can use the historical state,
        # without stripping old records or carrying forward native approval.
        plan = self.root / "work/next_plan.json"
        planner.write_plan(self.parent, self.candidate, plan)
        select(self.candidate, self.root)
        output = self.root / "cities/republished"
        city_iterate.build(output, root=self.root, publish_expansion_sidewalks=True,
                           expansion_parent=self.parent, sidewalk_plan=plan)
        current = output / "city.json"
        city = validate(current)
        self.assertEqual(city["visual_layers"][:len(validate(self.candidate)["visual_layers"])],
                         validate(self.candidate)["visual_layers"])
        self.assertTrue(read_json(asset_path(current, city["iteration"]))["enabled"]["publish_expansion_sidewalks"])
        native.preservation(self.parent, current)
        # Publishing again must not reset the historical depth budget.
        cache = capture(self.case, current, THIRD, "after_republication")
        following = self.root / "cities/after_republication"
        assembly.build(current, cache, following, preserve_reviewed=True)
        native.preservation(current, following / "city.json")
        with patch.object(state, "policy", return_value=dict(state.policy(), maximum_chain_depth=3)):
            inventory(current)
            with self.assertRaisesRegex(ValueError, "depth budget"):
                inventory(following / "city.json")
        first = validate(self.candidate)
        with altered(following / "city.json", first["expansion"]) as (report, save):
            report["counts"]["added_ground_faces"] += 1
            save()
            with self.assertRaisesRegex(ValueError, "Historical sidewalk publication"):
                inventory(following / "city.json")

    def test_history_budgets_block_atomically_and_legacy_modes_stay_unsupported(self):
        limits = state.policy()
        for kind, value in (("files", dict(limits, maximum_framework_files=0)),
                            ("bytes", dict(limits, maximum_json_bytes=1)),
                            ("depth", dict(limits, maximum_chain_depth=1))):
            with self.subTest(kind=kind):
                output = self.root / ("cities/blocked_"+kind)
                with patch.object(state, "policy", return_value=value):
                    with self.assertRaises(ValueError):
                        assembly.build(self.parent, self.cache, output, preserve_reviewed=True)
                self.assertFalse(output.exists())
        candidate = copy_package(self.parent, self.root / "cities/legacy")
        city = validate(candidate)
        path = asset_path(candidate, city["iteration"])
        run = read_json(path)
        run["enabled"] = {"tree_scale": True}
        write_json(path, run)
        city["files"][city["iteration"]] = digest(path)
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "Unsupported parent finish/runtime"):
            state.inventory(candidate, city, read_json(asset_path(candidate, city["map"])))
        self.assertEqual(tree_hashes(self.parent.parent), self.before)


if __name__ == "__main__":
    unittest.main()

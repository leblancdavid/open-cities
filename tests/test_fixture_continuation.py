import copy
import unittest
from unittest.mock import patch

from tests import test_city_lamp_props as fixtures
from tests.export_graded_fixture_support import extend_paving, make_source
from tools import city_lamp_props as lamps, city_iterate, fixture_continuation
from tools.city_package import asset_path, digest, select, validate
from tools.city_pipeline import build as pipeline, copy_package
from tools.city_scenery_batch import build as batch
from tools.map_generator import tree_hashes
from tools.reconstruct import ROOT, read_json, write_json


class FixtureContinuationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.CityLampPropsTests.setUpClass()
        cls.folder = fixtures.CityLampPropsTests.folder / "continuation"
        cls.folder.mkdir()
        cls.source = make_source(fixtures.CityLampPropsTests.source, cls.folder / "partial_source", support_end_x=0)
        lamps.build(cls.source, cls.folder / "first")
        cls.first = cls.folder / "first/city.json"
        cls.extended = extend_paving(cls.first, cls.folder / "extended_support")
        cls.original = read_json(asset_path(cls.first, validate(cls.first)["lamp_props"]))

    @classmethod
    def tearDownClass(cls):
        fixtures.CityLampPropsTests.tearDownClass()

    def output(self, suffix=""):
        return self.folder / (self._testMethodName+suffix)

    def edit_document(self, manifest, path, document):
        write_json(path, document)
        city = read_json(manifest)
        city["files"][path.relative_to(manifest.parent).as_posix()] = digest(path)
        write_json(manifest, city)

    def test_only_new_street_slots_are_added_and_inherited_rows_assets_and_walls_stay_exact(self):
        before = tree_hashes(self.extended.parent)
        old = validate(self.extended)
        output = self.output()
        report = lamps.build(self.extended, output, extend_existing=True)
        city = validate(output / "city.json")
        self.assertGreater(report["added_street_count"], 0)
        self.assertEqual(report["retained_instances"], len(self.original["placements"]))
        self.assertEqual(report["placements"][:len(self.original["placements"])], self.original["placements"])
        self.assertEqual(report["wall_count"], self.original["wall_count"])
        self.assertEqual(report["street_count"], 13)
        self.assertEqual(report["geometry_triangles"], self.original["geometry_triangles"]+report["new_geometry_triangles"])
        self.assertEqual(city["visual_layers"][:len(old["visual_layers"])], old["visual_layers"])
        self.assertEqual(city["visual_overrides"], old["visual_overrides"])
        self.assertEqual(city["map"], old["map"])
        self.assertIn(city["detail_coverage"], city["files"])
        self.assertEqual(before, tree_hashes(self.extended.parent))
        self.assertTrue(all(digest(output / path) == value for path, value in old["files"].items()))
        self.assertEqual(report["inherited_report"], dict(path=old["lamp_props"], sha256=old["files"][old["lamp_props"]]))

    def test_bulk_reruns_continue_street_slots_with_frozen_fixture_state(self):
        first = self.output("_first")
        with patch.object(lamps, "MAX_NEW_BATCH_STREET_FIXTURES", 1):
            pipeline(self.extended, first, scenery_batch=True)
        manifest = first / "city.json"
        before = validate(manifest)
        report = read_json(asset_path(manifest, before["lamp_props"]))
        self.assertEqual(report["added_street_count"], 1)
        self.assertGreater(report["deferred_count"], 0)
        self.assertEqual(report["placements"][:report["retained_instances"]], self.original["placements"])

        final = self.output("_final")
        pipeline(manifest, final, scenery_batch=True)
        after = validate(final / "city.json")
        continued = read_json(asset_path(final / "city.json", after["lamp_props"]))
        self.assertEqual(continued["street_count"], 13)
        self.assertEqual(continued["added_wall_count"], 0)
        self.assertEqual(continued["placements"][:continued["retained_instances"]], report["placements"])
        self.assertTrue(before["files"].items() <= after["files"].items())
        self.assertEqual(before["map"], after["map"])
        self.assertTrue(continued["skipped"])

        legacy = copy_package(self.extended, self.output("_legacy"))
        city = validate(legacy)
        path = asset_path(legacy, city["lamp_props"])
        state = read_json(path)
        state.pop("continuation_state")
        self.edit_document(legacy, path, state)
        stages, applied = batch(legacy, self.output("_review"))
        self.assertNotIn("lamp_props", applied)
        stage = next(row for row in stages if row["stage"] == "lamp_props")
        self.assertEqual(stage["status"], "review_required")
        self.assertIn("legacy migration", stage["reason"])

    def test_unchanged_map_has_no_new_slots_and_no_duplicate_or_partial_package(self):
        before = tree_hashes(self.first.parent)
        with self.assertRaisesRegex(ValueError, "already applied"):
            lamps.build(self.first, self.output())
        with self.assertRaisesRegex(ValueError, "No new safe"):
            lamps.build(self.first, self.output(), extend_existing=True)
        self.assertFalse(self.output().exists())
        self.assertEqual(before, tree_hashes(self.first.parent))

    def test_repeated_continuation_retains_prior_rows_and_deterministic_new_choices(self):
        partial = extend_paving(self.first, self.output("_patch_a"), end_x=30)
        first_output = self.output("_first")
        first = lamps.build(partial, first_output, extend_existing=True)
        self.assertGreater(first["added_street_count"], 0)
        final_source = extend_paving(first_output / "city.json", self.output("_patch_b"), start_x=30)
        final = lamps.build(final_source, self.output("_final"), extend_existing=True)
        self.assertEqual(final["placements"][:len(first["placements"])], first["placements"])
        self.assertEqual(final["street_count"], 13)
        direct = lamps.build(self.extended, self.output("_direct"), extend_existing=True)
        a = {row["anchor_id"]: row for row in final["placements"]}
        b = {row["anchor_id"]: row for row in direct["placements"]}
        self.assertEqual(a.keys(), b.keys())
        for key in a:
            self.assertEqual(a[key]["variant"], b[key]["variant"])
            for left, right in zip(a[key]["position"], b[key]["position"]):
                self.assertAlmostEqual(left, right, places=7)
            # Different upstream float32 paving tessellations may legitimately
            # have different local fingerprints; inherited rows still stay exact.
            if a[key]["kit"] == "street_furniture":
                self.assertEqual(a[key]["support"]["method"], b[key]["support"]["method"])
                self.assertEqual(a[key]["support"]["limits"], b[key]["support"]["limits"])

    def test_road_prefix_width_support_recipe_and_legacy_state_changes_fail_closed(self):
        for kind in ("road_prefix", "road_width", "support", "recipe", "legacy", "duplicate",
                     "descriptor", "asset", "slot", "envelope", "triangles", "paving"):
            with self.subTest(kind=kind):
                manifest = copy_package(self.extended, self.output("_"+kind))
                city = validate(manifest)
                if kind in ("road_prefix", "road_width"):
                    path = asset_path(manifest, city["map"])
                    data = read_json(path)
                    road = next(row for row in data["roads"] if "east_west" in row["id"])
                    if kind == "road_prefix":
                        road["centerline"].reverse()
                    else:
                        road["width_m"] += .1
                    self.edit_document(manifest, path, data)
                elif kind == "descriptor":
                    city["visual_layers"][0]["translation"][1] += 1
                    write_json(manifest, city)
                elif kind == "asset":
                    path = asset_path(manifest, self.original["placements"][0]["scene"])
                    document = read_json(path)
                    document["nodes"][0]["translation"] = [0, 1, 0]
                    self.edit_document(manifest, path, document)
                elif kind == "paving":
                    path = asset_path(manifest, "graded_paving/paving.gltf")
                    document = read_json(path)
                    node = next(node for node in document["nodes"] if node["name"] == "sidewalk")
                    node["translation"] = [0, .1, 0]
                    self.edit_document(manifest, path, document)
                else:
                    path = asset_path(manifest, city["lamp_props"])
                    report = read_json(path)
                    if kind == "support":
                        street = next(row for row in report["placements"] if row["kit"] == "street_furniture")
                        street["support"]["support_sha256"] = "0"*64
                    elif kind == "recipe":
                        report["profile"]["spacing_m"] += 1
                    elif kind == "legacy":
                        report.pop("continuation_state")
                    elif kind == "slot":
                        row = next(row for row in report["placements"] if row["kit"] == "street_furniture")
                        row["source_distance_m"] += 1
                    elif kind == "envelope":
                        report["placements"][0]["footprint"] = [[0, 0], [.01, 0], [.01, .01]]
                    elif kind == "triangles":
                        report["geometry_triangles"] -= 1
                    else:
                        report["placements"].append(copy.deepcopy(report["placements"][0]))
                    self.edit_document(manifest, path, report)
                output = self.output("_blocked_"+kind)
                before = tree_hashes(manifest.parent)
                with self.assertRaises(ValueError):
                    lamps.build(manifest, output, extend_existing=True)
                self.assertFalse(output.exists())
                self.assertEqual(before, tree_hashes(manifest.parent))

    def test_kit_geometry_update_requires_review_instead_of_rerolling_existing_assets(self):
        before = tree_hashes(self.extended.parent)
        with patch.object(fixture_continuation, "fixture_geometry", return_value=[]):
            with self.assertRaisesRegex(ValueError, "recipe/frame"):
                lamps.build(self.extended, self.output(), extend_existing=True)
        self.assertEqual(before, tree_hashes(self.extended.parent))
        self.assertFalse(self.output().exists())

    def test_only_reviewed_authored_additive_paving_can_support_new_slots(self):
        manifest = copy_package(self.extended, self.output("_source"))
        city = read_json(manifest)
        entry = next(layer for layer in city["visual_layers"] if layer.get("kind") == "authored_sidewalk_support")
        entry["reviewed"] = False
        write_json(manifest, city)
        with self.assertRaisesRegex(ValueError, "No new safe"):
            lamps.build(manifest, self.output(), extend_existing=True)
        self.assertFalse(self.output().exists())

    def test_source_feature_order_and_appended_road_prefix_do_not_change_inherited_rows(self):
        city = validate(self.extended)
        data = read_json(asset_path(self.extended, city["map"]))
        data["roads"].reverse()
        data["buildings"].reverse()
        road = next(row for row in data["roads"] if "east_west" in row["id"])
        end = road["centerline"][-1]
        road["centerline"].append([end[0]+24, end[1], end[2]])
        result = fixture_continuation.load(self.extended, city, data, lamps.policy(),
                                          lamps.Paving(lamps.sidewalk_faces(self.extended, city)))
        self.assertEqual(result["placements"], self.original["placements"])

    def test_report_byte_budget_blocks_without_dropping_old_rows(self):
        with patch.object(fixture_continuation, "MAXIMUM_REPORT_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "byte budget"):
                lamps.build(self.extended, self.output(), extend_existing=True)
        self.assertFalse(self.output().exists())

    def test_instance_and_triangle_budgets_are_cumulative(self):
        for kind in ("instances", "triangles"):
            with self.subTest(kind=kind):
                cfg = lamps.policy()
                if kind == "instances":
                    cfg["maximum_street_instances"] = self.original["street_count"]
                else:
                    cfg["triangle_budget"] = self.original["geometry_triangles"]+50
                path = self.output("_"+kind+".json")
                write_json(path, cfg)
                first_output = self.output("_first_"+kind)
                lamps.build(self.source, first_output, path)
                source = extend_paving(first_output / "city.json", self.output("_source_"+kind))
                output = self.output("_blocked_"+kind)
                with self.assertRaisesRegex(ValueError, "No new safe|triangle budget"):
                    lamps.build(source, output, path, extend_existing=True)
                self.assertFalse(output.exists())

    def test_failed_audit_does_not_publish_partial_candidate_or_modify_source(self):
        before = tree_hashes(self.extended.parent)
        with patch.object(lamps, "audit", side_effect=ValueError("synthetic audit failure")):
            with self.assertRaisesRegex(ValueError, "audit failure"):
                lamps.build(self.extended, self.output(), extend_existing=True)
        self.assertFalse(self.output().exists())
        self.assertEqual(before, tree_hashes(self.extended.parent))

    def test_existing_iteration_loop_exposes_explicit_continuation_without_selecting_it(self):
        root = self.output("_root")
        source = copy_package(self.extended, root / "cities/source")
        write_json(root / "config/mapillary.json", read_json(ROOT / "config/mapillary.json"))
        select(source, root)
        def pipeline(source, output, *args, **kwargs):
            copy_package(source, output)
            return dict(review_required=True)
        with patch("tools.city_pipeline.build", side_effect=pipeline) as finish:
            result = city_iterate.build(root / "cities/candidate", root=root, extend_street_props=True)
        finish.assert_not_called()
        self.assertTrue(result["enabled"]["extend_street_props"])
        self.assertFalse(result["selection_changed_during_build"])
        self.assertEqual(read_json(root / "city.local.json")["city"], "res://cities/source/city.json")
        candidate = root / "cities/candidate/city.json"
        receipt = dict(kind="CITY_ITERATION_VERIFICATION", passed=True, candidate_sha256=digest(candidate),
                       source_city_sha256=digest(source), runtime_sha256=city_iterate.runtime_state(root),
                       checks=[dict(check=label, passed=True) for label in
                               ("import", "drive", "baseline", "candidate", "fixture_support")])
        write_json(root / "work/missing_preservation.json", receipt)
        with self.assertRaisesRegex(ValueError, "inherited fixture preservation"):
            city_iterate.promote(candidate, root / "work/missing_preservation.json", True, root)
        with self.assertRaisesRegex(ValueError, "not both"):
            city_iterate.build(root / "cities/invalid", root=root, street_props=True, extend_street_props=True)


if __name__ == "__main__":
    unittest.main()

import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as fixtures
from tests import test_map_native_validation as native_fixtures
from tests.test_map_expansion_build import fixture
from tests.export_reviewed_expansion_fixture import add_finished_assets
from tools import city_pipeline, map_finish_preservation as finish, map_reviewed_preservation as reviewed
from tools import map_expansion_build as assembly, map_native_validation as native, map_generator as generator
from tools import map_acquisition as acquisition
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json, write_json


def choices_for(parent):
    city = validate(parent)
    report = read_json(asset_path(parent, city["pipeline"]))
    return asset_path(parent, report["choices"])


class FinishInventoryTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.parent = add_finished_assets(self.case.parent)

    def inventory(self):
        city = validate(self.parent)
        data = read_json(asset_path(self.parent, city["map"]))
        return finish.inventory(self.parent, city, data)

    def write_document(self, path, value):
        write_json(path, value)
        city = read_json(self.parent)
        city["files"][path.relative_to(self.parent.parent).as_posix()] = digest(path)
        write_json(self.parent, city)

    def test_actual_pipeline_state_and_static_finish_are_inventoried_without_changes(self):
        before = generator.tree_hashes(self.parent.parent)
        inventory = self.inventory()
        choices = read_json(choices_for(self.parent))
        self.assertEqual(inventory["pipeline"]["seed"], "fixture-preserved-finish-seed")
        self.assertEqual(inventory["pipeline"]["inherited_feature_ids"], [row["id"] for row in choices["buildings"]])
        self.assertTrue(choices["buildings"][0]["surface_material_signatures"])
        self.assertEqual(choices["buildings"][0]["variant"], "fixture_legacy_variant")
        self.assertTrue(inventory["presentation"]["material_selectors"])
        self.assertEqual(before, generator.tree_hashes(self.parent.parent))

    def test_stale_frame_seed_missing_rows_and_material_changes_fail_closed(self):
        path = choices_for(self.parent)
        original = read_json(path)
        for kind in ("terrain", "map", "seed", "missing", "material", "definition"):
            with self.subTest(kind=kind):
                choices = copy.deepcopy(original)
                if kind == "terrain":
                    choices["terrain_state"]["support_sha256"] = "0"*64
                elif kind == "map":
                    choices["source_map_sha256"] = "0"*64
                elif kind == "seed":
                    choices["profile"]["seed"] = "different"
                elif kind == "missing":
                    choices["buildings"] = []
                elif kind == "material":
                    next(iter(choices["buildings"][0]["surface_materials"].values()))["strength"] = .1
                else:
                    choices["buildings"][0]["surface_material_signatures"] = {}
                self.write_document(path, choices)
                with self.assertRaises(ValueError):
                    self.inventory()

    def test_glazing_unknown_lighting_uv_and_missing_selectors_require_review(self):
        city = validate(self.parent)
        path = asset_path(self.parent, city["presentation"])
        original = read_json(path)
        for kind in ("glazing", "lighting", "uv", "selector"):
            with self.subTest(kind=kind):
                profile = copy.deepcopy(original)
                if kind == "glazing":
                    profile["architectural_glazing"] = read_json(ROOT / "config/architectural_glazing.json")["render"]
                elif kind == "lighting":
                    profile["lighting"]["unreviewed_controller"] = True
                elif kind == "uv":
                    next(iter(profile["materials"].values()))["coordinates"] = "road_uv"
                else:
                    profile["materials"] = {"missing_mesh": next(iter(profile["materials"].values()))}
                self.write_document(path, profile)
                with self.assertRaises(ValueError):
                    self.inventory()

    def test_pipeline_decisions_cannot_substitute_for_missing_assets(self):
        city = validate(self.parent)
        data = read_json(asset_path(self.parent, city["map"]))
        city.pop("presentation")
        city["visual_overrides"] = []
        with self.assertRaisesRegex(ValueError, "no inherited asset"):
            finish.inventory(self.parent, city, data)

    def test_unknown_report_and_state_budgets_are_not_silently_dropped(self):
        limits = finish.policy()
        with patch.object(finish, "policy", return_value=dict(limits, maximum_choice_rows=0)):
            with self.assertRaisesRegex(ValueError, "budget"):
                self.inventory()
        with patch.object(finish, "policy", return_value=dict(limits, maximum_json_bytes=1)):
            with self.assertRaisesRegex(ValueError, "byte budget"):
                self.inventory()
        city = validate(self.parent)
        path = asset_path(self.parent, city["pipeline"])
        report = read_json(path)
        report["kind"] = "UNSUPPORTED_PIPELINE"
        self.write_document(path, report)
        with self.assertRaisesRegex(ValueError, "Unsupported pipeline"):
            self.inventory()


class FinishExpansionTests(unittest.TestCase):
    def test_native_pass_flag_without_lighting_proof_cannot_approve_finish_preservation(self):
        case, cache = fixture(self, decorate_parent=add_finished_assets)
        output = case.folder / "finished-expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        runner = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        def missing_lighting(command, **kwargs):
            result = runner.run_engine(command, **kwargs)
            if "res://tests/godot_generator_preservation.gd" in command:
                path = Path(command[-1])
                report = read_json(path)
                report.pop("lighting_preserved")
                write_json(path, report)
            return result
        review = case.folder / "native"
        with patch.object(native.subprocess, "run", side_effect=missing_lighting):
            with self.assertRaisesRegex(ValueError, "preservation evidence"):
                native.verify(output / "city.json", runner.engine, review, case.parent)
        self.assertFalse(read_json(review / "verification.json")["passed"])

    def test_continuation_retains_rows_profiles_materials_and_usable_terrain_state(self):
        case, cache = fixture(self, decorate_parent=add_finished_assets)
        original = validate(case.parent)
        prior = read_json(choices_for(case.parent))
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder / "finished-expanded"
        with self.assertRaises(ValueError):
            assembly.build(case.parent, cache, output)
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        child_path = output / "city.json"
        child = validate(child_path)
        continuation = read_json(asset_path(child_path, child["pipeline"]))
        choices = read_json(choices_for(child_path))
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        self.assertEqual(original["presentation"], child["presentation"])
        self.assertEqual(choices["buildings"][:len(prior["buildings"])], prior["buildings"])
        for key in ("seed", "profile", "registry", "prop_kits"):
            self.assertEqual(choices[key], prior[key])
        self.assertTrue(continuation["review_required"])
        self.assertFalse(any(row["status"] in ("applied", "validated") for row in continuation["stages"]))
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"]["pipeline"]["seed"], prior["seed"])
        added = [row for row in choices["buildings"] if row["id"] not in {r["id"] for r in prior["buildings"]}]
        self.assertEqual(len(added), 1)
        self.assertTrue(all(r["status"] == "review_required" and r["applied"] is False and "variant" not in r for r in added))
        native.preservation(case.parent, child_path)
        (case.folder / "finished_fixture_profile.json").unlink()  # Only this test's temporary source recipe.
        plan = city_pipeline.plan(child_path, profile_path=asset_path(child_path, continuation["profile"]),
                                  state_path=choices_for(child_path))
        inherited = next(row for row in plan["buildings"] if row["id"] == prior["buildings"][0]["id"])
        for key in ("archetype", "variant", "template_sha256", "front_edge", "surface_materials", "surface_material_signatures"):
            self.assertEqual(inherited[key], prior["buildings"][0][key])
        self.assertNotEqual(inherited["observed_archetype"], inherited["archetype"])
        # Changing active state, even while archived source assets still match, is rejected.
        choices["buildings"][0]["variant"] = "unreviewed-reroll"
        path = choices_for(child_path)
        write_json(path, choices)
        child["files"][path.relative_to(output).as_posix()] = digest(path)
        write_json(child_path, child)
        with self.assertRaisesRegex(ValueError, "pipeline rows changed"):
            native.preservation(case.parent, child_path)

    def test_repeated_expansion_with_reordered_sources_retains_continuation_and_reviews(self):
        case, cache = fixture(self, decorate_parent=add_finished_assets)
        first = case.folder / "first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        parent = first / "city.json"
        prior = read_json(choices_for(parent))
        road = next(row for row in case.raw["elements"] if row["id"] == 100)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = -.001, .0022
        case.raw["elements"].append(dict(type="way", id=103, tags={"building": "yes"}, geometry=[
            dict(lon=.0019, lat=.0011), dict(lon=.00198, lat=.0011), dict(lon=.00198, lat=.00118),
            dict(lon=.0019, lat=.00118), dict(lon=.0019, lat=.0011)]))
        case.raw["elements"].reverse()
        job = case.folder / "next-capture"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            generator.acquire_expansion(parent, [-.001, -.0008, .0022, .0018], job, allow_download=True)
        cache = generator.export(job, case.folder / "next-cache")
        second = case.folder / "second"
        assembly.build(parent, cache, second, preserve_reviewed=True)
        self.assertEqual(read_json(choices_for(second / "city.json"))["buildings"][:len(prior["buildings"])],
                         prior["buildings"])
        native.preservation(parent, second / "city.json")
        current = validate(second / "city.json")
        report = read_json(asset_path(second / "city.json", current["pipeline"]))
        city_pipeline.plan(second / "city.json", profile_path=asset_path(second / "city.json", report["profile"]),
                           state_path=choices_for(second / "city.json"))

    def test_exhausted_choice_budget_blocks_instead_of_discarding_inherited_state(self):
        case, cache = fixture(self, decorate_parent=add_finished_assets)
        before = generator.tree_hashes(case.parent.parent)
        limits = finish.policy()
        output = case.folder / "over-budget"
        with patch.object(finish, "policy", return_value=dict(limits, maximum_choice_rows=1)):
            with self.assertRaisesRegex(ValueError, "choice budget"):
                assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertFalse(output.exists())
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))

    def test_pipeline_only_parent_gets_no_phantom_layer_blocker_waiver(self):
        def decorate(parent):
            profile = read_json(ROOT / "config/city_pipeline.json")
            profile["stages"] = {key: False for key in profile["stages"]}
            path = parent.parent.parent / "plain_pipeline_profile.json"
            write_json(path, profile)
            output = parent.parent.parent / "plain_pipeline_parent"
            city_pipeline.build(parent, output, profile_path=path)
            return output / "city.json"
        case, cache = fixture(self, decorate_parent=decorate)
        output = case.folder / "pipeline-only-expanded"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["accepted_preflight_blockers"], [])
        self.assertEqual(report["reviewed_preservation"]["instances"], [])
        native.preservation(case.parent, output / "city.json")


if __name__ == "__main__":
    unittest.main()

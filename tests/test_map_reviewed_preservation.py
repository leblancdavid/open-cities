import copy
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from PIL import Image

from tests import test_map_expansion_acquisition as fixtures, test_map_native_validation as native_fixtures
from tests.export_reviewed_expansion_fixture import add_reviewed_assets
from tests.test_map_expansion_build import fixture, BOUNDS
from tests.export_native_glb_fixture import encode_glb
from tools import map_acquisition as acquisition, map_expansion_build as assembly, map_generator as generator
from tools import map_native_validation as native, map_reviewed_preservation as reviewed
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


class ReviewedInventoryTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.parent = self.case.parent
        add_reviewed_assets(self.parent)

    def inventory(self):
        city = validate(self.parent)
        return reviewed.inventory(self.parent, city, read_json(asset_path(self.parent, city["map"])))

    def edit_asset(self, relative, edit):
        path = self.parent.parent / relative
        data = read_json(path)
        edit(data)
        write_json(path, data)
        city = read_json(self.parent)
        city["files"][relative] = digest(path)
        write_json(self.parent, city)

    def test_inventory_has_whole_object_bounds_stable_ids_and_material_choices(self):
        before = generator.tree_hashes(self.parent.parent)
        record = self.inventory()
        self.assertEqual(len(record["instances"]), 2)
        self.assertFalse(record["placements_changed"])
        self.assertFalse(record["collision_changed"])
        self.assertTrue(all(row["bounds_max"][1] > row["bounds_min"][1] for row in record["instances"]))
        city = validate(self.parent)
        data = read_json(asset_path(self.parent, city["map"]))
        views = native.camera_plan(data, record["instances"])
        self.assertEqual(len(views), 4)
        self.assertEqual(views, native.camera_plan(data, list(reversed(record["instances"]))))
        self.assertEqual(before, generator.tree_hashes(self.parent.parent))
        city = read_json(self.parent)
        extra = copy.deepcopy(city["visual_layers"][0])
        extra.update(id="fixture/other-bench", anchor_id="fixture/other-anchor", translation=[-35, 0, -20])
        city["visual_layers"].append(extra)
        write_json(self.parent, city)
        first = self.inventory()
        city["visual_layers"].reverse()
        write_json(self.parent, city)
        self.assertEqual(self.inventory()["instances"], first["instances"])

    def test_planning_counts_repeated_instances_and_archived_bytes_separately(self):
        city = validate(self.parent)
        data = read_json(asset_path(self.parent, city["map"]))
        original = self.inventory()["vertices"]
        extra = dict(city["visual_layers"][0], anchor_id="other", translation=[-35, 0, -20])
        city["visual_layers"].append(extra)
        write_json(self.parent, city)
        repeated = self.inventory()["vertices"]
        self.assertGreater(repeated, original)
        size = self.parent.stat().st_size+sum(asset_path(self.parent, key).stat().st_size for key in city["files"])
        with patch.object(reviewed, "policy", return_value=dict(reviewed.policy(), maximum_vertices=original)), \
                patch("tools.map_native_resources.MAX_PACKAGE_BYTES", size-1):
            failed = {row["code"]: row for row in assembly.parent_blockers(self.parent, city, data, True)}
            vertices = failed["reviewed_vertex_budget_exceeded"]
            self.assertEqual(vertices["position_vertices"], repeated)
            self.assertEqual(vertices["maximum_vertices"], original)
            resources = failed["native_resource_budget_exceeded"]
            self.assertEqual(resources["package_bytes"], size)
            self.assertEqual(resources["resources"], {})
        self.assertEqual(reviewed.budget_blockers(self.parent, city), [])

    def test_incomplete_natural_history_blocks_planning_and_assembly(self):
        city = validate(self.parent)
        data = read_json(asset_path(self.parent, city["map"]))
        # An orphaned revision must be recognized even without the active
        # planting field. Preserve the unrelated reviewed layers for review.
        relative = "natural_tree_anatomy/report.json"
        write_json(self.parent.parent / relative, dict(revision=11))
        city["files"][relative] = digest(self.parent.parent / relative)
        city["natural_tree_anatomy"] = relative
        write_json(self.parent, city)
        before = generator.tree_hashes(self.parent.parent)
        plan = assembly.preflight.plan(self.parent, fixtures.NEW_BOUNDS)
        self.assertEqual(plan["assembly_preflight"]["status"], "blocked")
        issue, = plan["assembly_preflight"]["blockers"]
        self.assertEqual(issue["code"], "natural_planting_preservation_required")
        self.assertIn("revision archive", issue["required_action"])
        with self.assertRaisesRegex(ValueError, "complete"):
            assembly.eligible(self.parent, city, data, preserve_reviewed=True)
        self.assertEqual(generator.tree_hashes(self.parent.parent), before)

    def test_outside_ground_dynamic_controller_and_missing_building_association_block(self):
        original = read_json(self.parent)
        for kind in ("outside", "controller", "association", "source_target"):
            with self.subTest(kind=kind):
                city = copy.deepcopy(original)
                if kind == "outside":
                    city["visual_layers"][0]["translation"][0] = 500
                elif kind == "controller":
                    city["visual_layers"][0]["signal_axis"] = 0
                elif kind == "association":
                    city["visual_overrides"][0]["building_id"] = "fixture/missing"
                else:
                    city["visual_overrides"][0]["original_visual_names"] = ["mapped_roads"]
                write_json(self.parent, city)
                with self.assertRaises(ValueError):
                    self.inventory()

    def test_rotation_animation_and_import_collision_hints_are_not_migrated(self):
        relative = "reviewed_fixture/bench.gltf"
        original = read_json(self.parent.parent / relative)
        for kind in ("rotation", "animation", "collision"):
            with self.subTest(kind=kind):
                data = copy.deepcopy(original)
                if kind == "rotation":
                    data["nodes"][0]["rotation"] = [0, 0, 0, 1]
                elif kind == "animation":
                    data["animations"] = [dict(channels=[], samplers=[])]
                else:
                    data["nodes"][0]["name"] += "-colonly"
                self.edit_asset(relative, lambda target: (target.clear(), target.update(data)))
                with self.assertRaises(ValueError):
                    self.inventory()

    def test_glb_and_geometry_budget_remain_explicit_limits(self):
        limits = reviewed.policy()
        with patch.object(reviewed, "policy", return_value=dict(limits, maximum_vertices=1)):
            with self.assertRaisesRegex(ValueError, "vertex budget"):
                self.inventory()
        city = read_json(self.parent)
        path = self.parent.parent / "reviewed_fixture/bench.glb"
        path.write_bytes(encode_glb(read_json(self.parent.parent / "reviewed_fixture/bench.gltf")))
        city["files"]["reviewed_fixture/bench.glb"] = digest(path)
        city["visual_layers"][0]["scene"] = "reviewed_fixture/bench.glb"
        material_path = self.parent.parent / city["scenery_finish"]
        materials = read_json(material_path)
        for row in materials["assignments"]:
            if row["scene"] == "reviewed_fixture/bench.gltf":
                row["scene"] = "reviewed_fixture/bench.glb"
        write_json(material_path, materials)
        city["files"][city["scenery_finish"]] = digest(material_path)
        write_json(self.parent, city)
        with self.assertRaisesRegex(ValueError, "Unsupported import resource"):
            self.inventory()
        # An unsupported archived resource is not silently stripped either.
        city["visual_layers"][0]["scene"] = "reviewed_fixture/bench.gltf"
        for row in materials["assignments"]:
            if row["scene"] == "reviewed_fixture/bench.glb":
                row["scene"] = "reviewed_fixture/bench.gltf"
        write_json(material_path, materials)
        city["files"][city["scenery_finish"]] = digest(material_path)
        write_json(self.parent, city)
        with self.assertRaisesRegex(ValueError, "Unsupported import resource"):
            self.inventory()

    def test_external_image_dependency_requires_review_before_portable_handoff(self):
        image = self.parent.parent / "reviewed_fixture/external.png"
        Image.new("RGB", (4, 4), "red").save(image)
        city = read_json(self.parent)
        city["files"]["reviewed_fixture/external.png"] = digest(image)
        write_json(self.parent, city)
        self.edit_asset("reviewed_fixture/bench.gltf",
                        lambda scene: scene.update(images=[dict(uri="external.png")]))
        with self.assertRaisesRegex(ValueError, "embedded glTF"):
            self.inventory()

    def test_whole_envelopes_reserve_the_acquisition_buffer_not_only_source_footprints(self):
        city = read_json(self.parent)
        city["visual_layers"][0]["translation"] = [75, 0, 0]
        write_json(self.parent, city)
        record = self.inventory()
        with self.assertRaisesRegex(ValueError, "protected reviewed envelope"):
            reviewed.check_additions(record, [[[73, 0, -3], [78, 0, -3], [78, 0, 3]]], [], 3)
        reviewed.check_additions(record, [[[-60, 0, 15], [-55, 0, 15], [-55, 0, 18]]], [], 3)


class ReviewedExpansionTests(unittest.TestCase):
    def test_repeated_expansion_and_reordered_sources_keep_reviewed_instances(self):
        case, cache = fixture(self, decorate_parent=add_reviewed_assets)
        first = case.folder / "first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        parent = first / "city.json"
        old = validate(parent)
        road = next(row for row in case.raw["elements"] if row["id"] == 100)
        road["geometry"][0]["lon"] = -.001
        road["geometry"][-1]["lon"] = .0022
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
        report = assembly.build(parent, cache, second, preserve_reviewed=True)
        child = validate(second / "city.json")
        self.assertEqual(report["counts"]["added_buildings"], 1)
        self.assertEqual(old["visual_overrides"], child["visual_overrides"])
        self.assertEqual(old["visual_layers"], child["visual_layers"])
        self.assertTrue(all(child["files"][p] == value for p, value in old["files"].items()))
        native.preservation(parent, second / "city.json")

    def test_expansion_job_pins_opt_in_and_resumes_without_changing_reviewed_choices(self):
        case, _ = fixture(self, decorate_parent=add_reviewed_assets)
        job = case.folder / "reviewed-job"
        with patch.object(acquisition, "download_bbox") as download:
            with self.assertRaisesRegex(ValueError, "--allow-download"):
                generator.expand(case.parent, BOUNDS, job, preserve_reviewed=True)
            download.assert_not_called()
        self.assertTrue(read_json(job / "expansion-job.json")["preserve_reviewed"])
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.resume(job, allow_download=True)
        self.assertEqual(state["status"], "candidate_ready")
        self.assertTrue(state["preserve_reviewed"])
        manifest = generator.export(job, case.folder / "job-export")
        self.assertEqual(read_json(manifest)["visual_layers"], read_json(case.parent)["visual_layers"])
        native.preservation(job / "capture/parent/city.json", manifest)

    def test_opt_in_preserves_assets_descriptors_materials_collision_and_coverage(self):
        def approved_parent(parent):
            add_reviewed_assets(parent)
            city = read_json(parent)
            city["redistribution_approved"] = True  # Does not approve the later enlargement.
            write_json(parent, city)
        case, cache = fixture(self, decorate_parent=approved_parent)
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder / "reviewed-expansion"
        self.assertEqual(read_json(cache)["preflight_status"], "blocked")
        with self.assertRaisesRegex(ValueError, "migration adapter"):
            assembly.build(case.parent, cache, output)
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        parent, child = validate(case.parent), validate(output / "city.json")
        self.assertEqual(report["accepted_preflight_blockers"], ["reviewed_layer_migration_required"])
        self.assertEqual(len(report["reviewed_preservation"]["instances"]), 2)
        self.assertEqual(child["visual_overrides"], parent["visual_overrides"])
        self.assertEqual(child["visual_layers"], parent["visual_layers"])
        self.assertFalse(child["redistribution_approved"])
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        self.assertTrue(child["detail_coverage"] in child["files"])
        native.preservation(case.parent, output / "city.json")
        # Inherited finish selections remain pinned across the base-scene rebase.
        prior = read_json(asset_path(case.parent, parent["scenery_finish"]))["assignments"]
        current = read_json(asset_path(output / "city.json", child["scenery_finish"]))["assignments"]
        self.assertTrue(prior)
        for row in prior:
            self.assertIn(dict(row, scene=child["scene"]) if row["scope"] == "base" else row, current)
        # Exact descriptor association/placement must not be weakened after build.
        child["visual_layers"][0]["translation"][0] += 1
        write_json(output / "city.json", child)
        with self.assertRaisesRegex(ValueError, "descriptors changed"):
            native.preservation(case.parent, output / "city.json")

    def test_paving_conflict_blocks_without_moving_reviewed_scenery(self):
        def decorate(parent):
            add_reviewed_assets(parent)
            city = read_json(parent)
            city["visual_layers"][0]["translation"] = [75, 0, 0]
            write_json(parent, city)
        case, cache = fixture(self, decorate_parent=decorate)
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder / "conflict"
        with self.assertRaisesRegex(ValueError, "protected reviewed envelope"):
            assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertFalse(output.exists())
        self.assertEqual(generator.tree_hashes(case.parent.parent), before)

    def test_native_rechecks_added_paving_against_reviewed_envelopes(self):
        case, cache = fixture(self, decorate_parent=add_reviewed_assets)
        output = case.folder / "reviewed-expansion"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        manifest = output / "city.json"
        child = validate(manifest)
        x, y, z = child["visual_layers"][0]["translation"]
        path = asset_path(manifest, child["map"])
        data = read_json(path)
        data["road_collision_faces"].append([[x, y, z], [x+.1, y, z], [x, y, z+.1]])
        write_json(path, data)
        child["files"][child["map"]] = digest(path)
        write_json(manifest, child)
        with self.assertRaisesRegex(ValueError, "protected reviewed envelope"):
            native.preservation(case.parent, manifest)

    def test_review_opt_in_does_not_waive_overlapping_source_changes(self):
        case, _ = fixture(self, decorate_parent=add_reviewed_assets)
        case.raw["elements"][1]["tags"]["height"] = "25"
        job = case.folder / "changed-capture"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            generator.acquire_expansion(case.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, case.folder / "changed-cache")
        with self.assertRaisesRegex(ValueError, "source_changed"):
            assembly.build(case.parent, cache, case.folder / "changed-output", preserve_reviewed=True)

    def test_missing_native_render_preservation_evidence_cannot_pass(self):
        case, cache = fixture(self, decorate_parent=add_reviewed_assets)
        output = case.folder / "reviewed-expansion"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        runner = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        def missing(command, **kwargs):
            if "res://tests/godot_generator_preservation.gd" in command:
                write_json(Path(command[-1]), dict(kind="MAP_GENERATOR_INHERITED_VISUALS", passed=False))
                return subprocess.CompletedProcess(command, 0)
            return runner.run_engine(command, **kwargs)
        review = case.folder / "native"
        with patch.object(native.subprocess, "run", side_effect=missing):
            with self.assertRaisesRegex(ValueError, "preservation evidence"):
                native.verify(output / "city.json", runner.engine, review, case.parent)
        self.assertFalse(read_json(review / "verification.json")["passed"])


if __name__ == "__main__":
    unittest.main()

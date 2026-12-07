import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import map_generator as generator
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json, write_json


class MapGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.sources = self.folder / "source"
        self.sources.mkdir()
        for name in ("layout.geojson", "manifest.json"):
            shutil.copyfile(ROOT / "examples/map_fixture" / name, self.sources / name)
        self.request = self.folder / "request.json"
        self.recipe = dict(schema_version=1, id="test_map", name="Synthetic test map",
                           input="source/layout.geojson", manifest="source/manifest.json",
                           quality="blockout", seed="test-scenery")
        write_json(self.request, self.recipe)
        self.job = self.folder / "job"

    def build(self):
        generator.run(self.request, self.job)
        self.output = self.folder / "export"
        return generator.export(self.job, self.output)

    def test_complete_export_and_install_do_not_need_sources_or_modify_selection(self):
        manifest = self.build()
        data = validate(manifest)
        self.assertEqual(data["id"], "test_map")
        self.assertIn("detail_coverage", data)
        self.assertEqual(read_json(self.job / "job.json")["status"], "completed_with_review")
        self.assertEqual(read_json(self.output / "generator_validation.json")["native_validation"], "not_run")
        root = self.folder / "game"
        root.mkdir()
        selection = root / "city.local.json"
        selection.write_text('{"city":"res://existing/city.json"}', encoding="utf-8")
        before = selection.read_bytes()
        # Remove only test-owned caches, proving the exported package is independent.
        shutil.rmtree(self.sources)
        shutil.rmtree(self.job)
        self.request.unlink()
        installed = generator.install(manifest, root / "cities/revision", root)
        self.assertEqual(validate(installed), data)
        self.assertEqual(selection.read_bytes(), before)
        self.assertEqual(generator.tree_hashes(installed.parent), generator.tree_hashes(self.output))
        self.assertFalse((installed.parent / "project.godot").exists())

    def test_fresh_jobs_and_export_paths_are_byte_reproducible(self):
        self.build()
        second = self.folder / "second_job"
        generator.run(self.request, second)
        generator.export(second, self.folder / "second_export")
        self.assertEqual(generator.tree_hashes(self.output),
                         generator.tree_hashes(self.folder / "second_export"))
        self.assertNotIn(str(self.folder), (self.output / "generator.json").read_text())

    def test_order_independent_geometry_and_spawn_on_another_shape(self):
        first = self.build()
        layout = read_json(self.sources / "layout.geojson")
        # Extend a road and move a remote building; compare both enumerations.
        layout["features"][0]["geometry"]["coordinates"][0][2][0] += .00003
        layout["features"][-1]["geometry"]["coordinates"][-1][1] += .0001
        write_json(self.sources / "layout.geojson", layout)
        second = self.folder / "changed_job"
        generator.run(self.request, second)
        output = self.folder / "changed"
        generator.export(second, output)
        layout["features"].reverse()
        write_json(self.sources / "layout.geojson", layout)
        third = self.folder / "reordered_job"
        generator.run(self.request, third)
        reordered = self.folder / "reordered"
        generator.export(third, reordered)
        self.assertEqual(digest(output / "corner.gltf"), digest(reordered / "corner.gltf"))
        self.assertEqual(read_json(output / "map.json"), read_json(reordered / "map.json"))
        self.assertNotEqual(digest(first.parent / "corner.gltf"), digest(output / "corner.gltf"))

    def test_resume_uses_snapshot_not_original_paths_and_skips_finished_stages(self):
        original = generator.execute_stage

        def fail_package(name, *args):
            if name == "package":
                raise RuntimeError("simulated interruption")
            return original(name, *args)

        with patch.object(generator, "execute_stage", side_effect=fail_package):
            with self.assertRaises(RuntimeError):
                generator.run(self.request, self.job)
        state = read_json(self.job / "job.json")
        self.assertEqual(state["status"], "failed")
        checkpoint = copy.deepcopy(state["stages"]["layout"])
        shutil.rmtree(self.sources)
        self.request.unlink()
        state = generator.resume(self.job)
        self.assertEqual(state["stages"]["layout"], checkpoint)
        self.assertEqual(state["stages"]["package"]["attempts"], 2)
        validate(generator.export(self.job, self.folder / "recovered"))

    def test_scenery_job_resumes_into_one_portable_candidate(self):
        from tests.test_terrain_elevation import fixture
        manifest_path = self.sources/"manifest.json"
        manifest = read_json(manifest_path)
        manifest["elevation"] = "elevation.json"
        write_json(manifest_path, manifest)
        write_json(self.sources/"elevation.json", fixture())
        layout_path = self.sources/"layout.geojson"
        layout = read_json(layout_path)
        road = next(row for row in layout["features"] if row["id"] == "demo/road/east_west")
        road["properties"].update(oneway="yes", lanes="2", surface="asphalt")
        for name, x in (("east", .00038), ("west", -.00044)):
            layout["features"].append(dict(
                type="Feature", id="fixture/crossing/"+name,
                properties={"highway": "footway", "footway": "crossing", "crossing:markings": "zebra"},
                geometry=dict(type="LineString", coordinates=[[x, -.00012], [x, .00012]])))
        write_json(layout_path, layout)
        write_json(self.request, dict(self.recipe, quality="scenery", lane_markings="us_urban_oneway", scenery_passes=4))
        execute = generator.execute_stage

        def fail_scenery(name, *args):
            if name == "scenery":
                raise RuntimeError("simulated scenery interruption")
            return execute(name, *args)

        with patch.object(generator, "execute_stage", side_effect=fail_scenery):
            with self.assertRaisesRegex(RuntimeError, "scenery interruption"):
                generator.run(self.request, self.job)
        before = read_json(self.job/"job.json")
        raw = generator.stage_folder(self.job, before, "package")/"city.json"
        raw_city = validate(raw)
        self.assertNotIn("mapped_crossings", raw_city)
        profile = read_json(self.job/"inputs/city_pipeline.json")
        self.assertEqual(profile["seed"], self.recipe["seed"])
        self.assertEqual(profile["lane_markings"], "us_urban_oneway")
        self.assertEqual(profile["scenery_passes"], 4)
        self.assertTrue(profile["stages"]["scenery_batch"])
        shutil.rmtree(self.sources)
        self.request.unlink()
        with patch("tools.city_mapped_crossings.MAX_AUTOMATIC_ADDITIONS", 1):
            state = generator.resume(self.job)
        self.assertEqual(state["stages"]["package"], before["stages"]["package"])
        self.assertEqual(state["stages"]["scenery"]["attempts"], 2)

        result = generator.export(self.job, self.folder/"export")
        city = validate(result)
        self.assertEqual(city["map"], raw_city["map"])
        self.assertTrue(raw_city["files"].items() <= city["files"].items())
        crossings = read_json(result.parent/city["mapped_crossings"])
        self.assertEqual((crossings["retained_crossings"], crossings["added_crossings"]), (1, 1))
        pipeline = read_json(result.parent/city["pipeline"])
        stage = next(row for row in pipeline["stages"] if row["stage"] == "scenery_batch")
        self.assertEqual((stage["attempted_passes"], stage["pass_limit"], stage["stop_reason"]),
                         (3, 4, "no_new_scenery"))
        self.assertIn("mapped_crossings", stage["applied"])
        first = next(row for row in stage["prior_rounds"][0]["passes"] if row["stage"] == "mapped_crossings")
        initial = read_json(result.parent/first["report"])
        self.assertEqual(crossings["placements"][:1], initial["placements"])
        self.assertTrue(any("budget" in row["reason"] for row in initial["skipped"]))
        final = next(row for row in stage["passes"] if row["stage"] == "mapped_crossings")
        self.assertEqual(final["status"], "retained")
        paint = read_json(result.parent/city["lane_markings"])
        self.assertEqual(paint["profile"], "us_urban_oneway")
        self.assertGreater(len(paint["placements"]), 0)
        self.assertEqual(read_json(result.parent/"generator_validation.json")["quality"], "scenery")
        from tools.map_native_validation import job_candidate
        native, parent = job_candidate(self.job)
        self.assertEqual(validate(native)["mapped_crossings"], city["mapped_crossings"])
        self.assertIsNone(parent)

    def test_keyboard_interrupt_and_abandoned_running_attempt_resume(self):
        with patch.object(generator, "execute_stage", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                generator.run(self.request, self.job)
        state = read_json(self.job / "job.json")
        self.assertEqual(state["status"], "interrupted")
        state["stages"]["layout"]["status"] = "running"
        write_json(self.job / "job.json", state)
        self.assertEqual(generator.resume(self.job)["status"], "completed_with_review")

    def test_locked_input_and_completed_artifact_tampering_are_rejected(self):
        self.build()
        source = self.job / "inputs/map_config.json"
        before = source.read_bytes()
        source.write_bytes(before + b"\n")
        with self.assertRaisesRegex(ValueError, "Locked input changed"):
            generator.resume(self.job)
        source.write_bytes(before)
        state = read_json(self.job / "job.json")
        folder = generator.stage_folder(self.job, state, "layout")
        (folder / "corner.gltf").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "artifact changed"):
            generator.resume(self.job)

    def test_toolchain_changes_require_new_revision(self):
        self.build()
        with patch.object(generator, "toolchain", return_value={}):
            with self.assertRaisesRegex(ValueError, "toolchain changed"):
                generator.resume(self.job)

    def test_new_job_output_and_install_never_overwrite(self):
        manifest = self.build()
        before = generator.tree_hashes(self.output)
        with self.assertRaises(FileExistsError):
            generator.run(self.request, self.job)
        with self.assertRaisesRegex(ValueError, "new and separate"):
            generator.export(self.job, self.output)
        with self.assertRaisesRegex(ValueError, "cities"):
            generator.install(manifest, self.folder / "not_cities", self.folder)
        self.assertEqual(generator.tree_hashes(self.output), before)

    def test_only_manifest_files_are_installed_and_scripts_are_rejected(self):
        manifest = self.build()
        (self.output / "private.env").write_text("test-only-secret")
        root = self.folder / "game"
        root.mkdir()
        installed = generator.install(manifest, root / "cities/first", root)
        self.assertFalse((installed.parent / "private.env").exists())
        data = read_json(manifest)
        (self.output / "payload.gd").write_text("extends Node")
        data["files"]["payload.gd"] = digest(self.output / "payload.gd")
        write_json(manifest, data)
        with self.assertRaisesRegex(ValueError, "resource type"):
            generator.install(manifest, root / "cities/rejected", root)
        self.assertFalse((root / "cities/rejected").exists())

    def test_import_rejects_gltf_extensions_and_traversal(self):
        manifest = self.build()
        data = read_json(manifest)
        scene = self.output / data["scene"]
        gltf = read_json(scene)
        gltf["nodes"][0]["extras"] = {"test": "unsupported"}
        write_json(scene, gltf)
        data["files"][data["scene"]] = digest(scene)
        write_json(manifest, data)
        with self.assertRaisesRegex(ValueError, "extras/extensions"):
            generator.copy_package(manifest, self.folder / "rejected")
        data["files"]["../escape.json"] = "anything"
        write_json(manifest, data)
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            generator.copy_package(manifest, self.folder / "rejected")

    def test_missing_elevation_real_area_and_unsupported_request_are_refused(self):
        source = read_json(self.sources / "manifest.json")
        source["source_type"] = "openstreetmap"
        write_json(self.sources / "manifest.json", source)
        with self.assertRaisesRegex(ValueError, "require cached elevation"):
            generator.run(self.request, self.job)
        self.assertFalse((self.job / "job.json").exists())
        self.recipe["quality"] = "photorealistic"
        write_json(self.request, self.recipe)
        with self.assertRaisesRegex(ValueError, "Choose blockout or scenery quality"):
            generator.run(self.request, self.folder / "unsupported")

    def test_lane_paint_requires_a_known_profile_and_scenery_quality(self):
        write_json(self.request, dict(self.recipe, lane_markings="us_urban_oneway"))
        with self.assertRaisesRegex(ValueError, "requires scenery quality"):
            generator.run(self.request, self.job)
        write_json(self.request, dict(self.recipe, quality="scenery", lane_markings="unsupported"))
        with self.assertRaisesRegex(ValueError, "supported road paint"):
            generator.run(self.request, self.folder/"bad-profile")

    def test_scenery_pass_limit_requires_scenery_and_a_bounded_integer(self):
        write_json(self.request, dict(self.recipe, scenery_passes=2))
        with self.assertRaisesRegex(ValueError, "requires scenery quality"):
            generator.run(self.request, self.job)
        for index, invalid in enumerate((0, 9, True, 2.5, None)):
            with self.subTest(limit=invalid):
                write_json(self.request, dict(self.recipe, quality="scenery", scenery_passes=invalid))
                with self.assertRaisesRegex(ValueError, "integer from 1 to 8"):
                    generator.run(self.request, self.folder/f"bad-limit-{index}")

    def test_cached_elevation_is_frozen_packaged_and_replayable(self):
        from tests.test_terrain_elevation import fixture
        source = read_json(self.sources / "manifest.json")
        source["elevation"] = "elevation/elevation.json"
        (self.sources / "elevation").mkdir()
        write_json(self.sources / "elevation/elevation.json", fixture())
        write_json(self.sources / "manifest.json", source)
        manifest = self.build()
        data = validate(manifest)
        report = read_json(manifest.parent / data["map"])
        self.assertEqual(report["terrain"]["status"], "applied")
        self.assertIn("elevation/elevation.json", data["files"])
        self.assertEqual(generator.resume(self.job)["status"], "completed_with_review")

    def test_duplicate_ids_and_incomplete_inputs_are_rejected(self):
        layout = read_json(self.sources / "layout.geojson")
        layout["features"].append(layout["features"][0])
        write_json(self.sources / "layout.geojson", layout)
        with self.assertRaisesRegex(ValueError, "unique stable"):
            generator.run(self.request, self.job)
        (self.sources / "layout.geojson").unlink()
        with self.assertRaisesRegex(ValueError, "Missing or oversized"):
            generator.run(self.request, self.folder / "missing")

    def test_concurrent_writer_is_refused_and_lock_is_released(self):
        self.job.mkdir()
        with generator.exclusive(self.job):
            with self.assertRaisesRegex(ValueError, "already in use"):
                with generator.exclusive(self.job):
                    self.fail("Concurrent writer acquired lock")
        with generator.exclusive(self.job):
            pass


if __name__ == "__main__":
    unittest.main()

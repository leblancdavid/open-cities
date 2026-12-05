import unittest
from contextlib import redirect_stdout
import io
from unittest.mock import patch

from tools import map_acquisition as acquisition, map_expansion_job as workflow
from tools import map_generator as generator
from tools.city_package import validate
from tools.reconstruct import read_json, write_json
from tests.test_map_expansion_build import BOUNDS
from tests import test_map_expansion_acquisition as fixtures


class ExpansionJobTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.job = self.case.folder / "workflow"
        self.output = self.case.folder / "expanded"
        self.case.raw["elements"][0]["geometry"][0]["lon"] = BOUNDS[0]
        self.case.raw["elements"][0]["geometry"][-1]["lon"] = BOUNDS[2]
        for point in self.case.raw["elements"][-1]["geometry"]:
            point["lon"] += .0006

    def start(self, allow_download=True):
        return generator.expand(self.case.parent, BOUNDS, self.job, allow_download)

    def providers(self):
        return (patch.object(acquisition, "download_bbox", side_effect=self.case.download),
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation))

    def test_permission_resume_export_and_offline_idempotence(self):
        before = generator.tree_hashes(self.case.parent.parent)
        osm_patch, dem_patch = self.providers()
        with osm_patch as osm, dem_patch as dem:
            with self.assertRaisesRegex(ValueError, "--allow-download"):
                self.start(False)
            self.assertEqual(workflow.load(self.job)["status"], "awaiting_download")
            osm.assert_not_called()
            dem.assert_not_called()
            state = generator.resume(self.job, allow_download=True)
            self.assertEqual(state["status"], "candidate_ready")
            self.assertEqual((osm.call_count, dem.call_count), (1, 1))
        manifest = generator.export(self.job, self.output)
        validate(manifest)
        self.assertEqual(before, generator.tree_hashes(self.case.parent.parent))
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(workflow.assembly, "build", side_effect=AssertionError("rebuild")):
            self.assertEqual(generator.resume(self.job), state)
            generator.export(self.job, self.case.folder / "again")
        self.assertEqual(generator.tree_hashes(self.output), generator.tree_hashes(self.case.folder / "again"))
        self.assertFalse(state["selection_changed"])
        self.assertEqual(state["native_validation"], "not_run")
        with self.assertRaisesRegex(ValueError, "new and separate"):
            generator.export(self.job, self.output)

    def test_interrupted_assembly_keeps_cache_and_retries_in_new_attempt(self):
        osm_patch, dem_patch = self.providers()
        with osm_patch, dem_patch, patch.object(workflow.assembly, "build", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.start()
        state = workflow.load(self.job)
        self.assertEqual(state["status"], "interrupted")
        cache = state["stages"]["cache"].copy()
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            resumed = generator.resume(self.job)
        self.assertEqual(resumed["stages"]["cache"], cache)
        self.assertEqual(resumed["stages"]["assemble"]["attempts"], 2)
        validate(generator.export(self.job, self.output))

    def test_changed_checkpoint_blocks_before_network_or_rebuild(self):
        osm_patch, dem_patch = self.providers()
        with osm_patch, dem_patch:
            state = self.start()
        cache = workflow.checkpoint(self.job, state["stages"]["cache"])
        (cache / "ATTRIBUTION.md").write_text("changed", encoding="utf-8")
        with patch.object(acquisition, "download_bbox") as download:
            with self.assertRaisesRegex(ValueError, "checkpoint changed"):
                generator.resume(self.job, allow_download=True)
            download.assert_not_called()
        with self.assertRaisesRegex(ValueError, "checkpoint changed"):
            generator.export(self.job, self.output)
        self.assertFalse(self.output.exists())

    def test_finished_parent_rejected_before_capture_or_network(self):
        city = read_json(self.case.parent)
        city["visual_layers"] = [dict(scene=city["scene"], attribution=city["attribution"], translation=[0, 0, 0])]
        write_json(self.case.parent, city)
        with patch.object(acquisition, "download_bbox") as download:
            with self.assertRaisesRegex(ValueError, "migration adapter"):
                self.start()
            download.assert_not_called()
        self.assertFalse((self.job / "capture").exists())

    def test_changed_framework_blocks_resume(self):
        with self.assertRaisesRegex(ValueError, "--allow-download"):
            self.start(False)
        with patch.object(workflow, "toolchain", return_value={}):
            with self.assertRaisesRegex(ValueError, "framework changed"):
                generator.resume(self.job)

    def test_failed_cache_export_reuses_capture_and_ignores_partial_attempt(self):
        osm_patch, dem_patch = self.providers()
        real_export = workflow.capture.export

        def partial(job, output):
            output.mkdir()
            (output / "partial.json").write_text("{}", encoding="utf-8")
            raise OSError("simulated disk failure")

        with osm_patch, dem_patch, patch.object(workflow.capture, "export", side_effect=partial):
            with self.assertRaisesRegex(OSError, "disk failure"):
                self.start()
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(workflow.capture, "export", side_effect=real_export):
            state = generator.resume(self.job)
        self.assertEqual(state["stages"]["cache"]["attempts"], 2)
        self.assertEqual(len(list((self.job / "attempts").rglob("partial.json"))), 1)
        validate(generator.export(self.job, self.output))

    def test_mutated_candidate_and_escaping_export_are_rejected(self):
        osm_patch, dem_patch = self.providers()
        with osm_patch, dem_patch:
            state = self.start()
        with self.assertRaisesRegex(ValueError, "new and separate"):
            generator.export(self.job, self.job / "published")
        candidate = workflow.checkpoint(self.job, state["stages"]["assemble"])
        (candidate / "city.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "checkpoint changed"):
            generator.export(self.job, self.output)

    def test_cli_expand_pause_resume_status_and_export(self):
        args = ["map_generator", "expand", "--parent", str(self.case.parent), "--bbox",
                *map(str, BOUNDS), "--job", str(self.job), "--output", str(self.output)]
        with patch("sys.argv", args), self.assertRaisesRegex(SystemExit, "--allow-download"):
            generator.main()
        osm_patch, dem_patch = self.providers()
        with osm_patch, dem_patch, redirect_stdout(io.StringIO()), patch("sys.argv", [
                "map_generator", "resume", "--job", str(self.job), "--output", str(self.output),
                "--allow-download"]):
            generator.main()
        validate(self.output / "city.json")
        output = io.StringIO()
        with redirect_stdout(output), patch("sys.argv", ["map_generator", "status", "--job", str(self.job)]):
            generator.main()
        self.assertIn("candidate_ready", output.getvalue())
        with redirect_stdout(io.StringIO()), patch("sys.argv", [
                "map_generator", "export", "--job", str(self.job), "--output", str(self.case.folder / "cli_again")]):
            generator.main()
        self.assertEqual(generator.tree_hashes(self.output), generator.tree_hashes(self.case.folder / "cli_again"))


if __name__ == "__main__":
    unittest.main()

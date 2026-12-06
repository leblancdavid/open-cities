import io
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tests import test_map_native_validation as native_fixtures
from tools import map_generator as generator, map_handoff as handoff, map_native_validation as native
from tools.reconstruct import read_json, write_json


class VerifiedHandoffTests(unittest.TestCase):
    def setUp(self):
        self.fixture = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.folder = self.fixture.case.folder
        self.job = self.fixture.case.job
        self.engine = self.fixture.engine
        self.work = self.folder / "verified-work"
        self.output = self.folder / "verified-export"

    def export(self, output=None):
        return generator.export(self.job, output or self.output, require_verification=True,
                                godot=self.engine, verification_work=self.work)

    def state(self):
        return read_json(self.work / "handoff.json")

    def receipt(self):
        return self.work / self.state()["current_receipt"]

    def test_run_with_native_gate_resumes_without_rebuilding_scenery(self):
        request = self.fixture.case.request
        write_json(request, dict(read_json(request), quality="scenery"))
        self.job = self.folder / "scenery-job"
        handoff_args = ["--job", str(self.job), "--output", str(self.output),
                        "--require-verification", "--godot", str(self.engine), "--verification-work", str(self.work)]
        def fail(command, **kwargs):
            kwargs["stdout"].write("SCRIPT ERROR: synthetic failed import\n")
            return subprocess.CompletedProcess(command, 0)

        with patch("sys.argv", ["map_generator", "run", "--request", str(request), *handoff_args]), \
                patch.object(native.subprocess, "run", side_effect=fail):
            with self.assertRaisesRegex(SystemExit, "gate failed"):
                generator.main()
        self.assertFalse(self.output.exists())
        journal = read_json(self.job / "job.json")
        self.assertEqual(journal["status"], "completed_with_review")
        self.assertEqual(journal["stages"]["scenery"]["status"], "succeeded")
        self.assertEqual(self.state()["attempts"][0]["status"], "failed")

        self.fixture.candidate, _ = handoff.checked_snapshot(self.work, self.state())
        with patch("sys.argv", ["map_generator", "resume", *handoff_args]), \
                patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine), \
                patch.object(generator, "execute_stage", side_effect=AssertionError("must reuse stage checkpoints")), \
                patch.object(generator, "_export_locked", side_effect=AssertionError("must reuse handoff snapshot")):
            generator.main()
        manifest = self.output / "city.json"
        native.check(manifest, self.engine, self.receipt())
        self.assertEqual([a["status"] for a in self.state()["attempts"]], ["failed", "passed"])
        self.assertEqual(read_json(self.job / "job.json")["stages"], journal["stages"])
        self.assertEqual(read_json(self.output / "generator_validation.json")["quality"], "scenery")
        self.assertFalse(self.state()["selection_changed"])

    def test_acquire_preflights_native_arguments_before_creating_a_job(self):
        new_job = self.folder / "no-acquisition"
        with patch("sys.argv", ["map_generator", "acquire", "--bbox", "-.0005", "-.0005", ".0005", ".0005",
                                "--id", "fixture", "--name", "Fixture", "--job", str(new_job),
                                "--output", str(self.output), "--allow-download", "--require-verification"]), \
                patch.object(generator, "acquire", side_effect=AssertionError("must preflight before acquisition")):
            with self.assertRaisesRegex(SystemExit, "requires --godot and --verification-work"):
                generator.main()
        self.assertFalse(new_job.exists())
        self.assertFalse(self.output.exists())

    def test_final_export_identity_is_verified_without_mutating_checkpoints(self):
        before = generator.tree_hashes(self.job)
        state, _ = generator.load_job(self.job)
        internal = generator.stage_folder(self.job, state, "package") / "city.json"
        seen = []
        original = native.verify
        def verify_final(manifest, *args, **kwargs):
            self.assertIn("generator_validation.json", read_json(manifest)["files"])
            self.assertNotEqual(generator.digest(manifest), generator.digest(internal))
            seen.append(generator.digest(manifest))
            return original(manifest, *args, **kwargs)
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine), \
                patch.object(native, "verify", side_effect=verify_final):
            manifest = self.export()
        self.assertEqual(seen, [generator.digest(manifest)])
        self.assertEqual(before, generator.tree_hashes(self.job))
        native.check(manifest, self.engine, self.receipt())
        self.assertFalse(self.state()["selection_changed"])
        self.assertEqual(self.state()["visual_review"], "pending")
        self.assertEqual(self.state()["status"], "published")
        self.assertEqual(read_json(manifest.parent / "generator_validation.json")["native_validation"], "not_run")

    def test_failed_attempt_is_retained_and_resume_does_not_need_original_job(self):
        def fail(command, **kwargs):
            kwargs["stdout"].write("SCRIPT ERROR: synthetic failed import\n")
            return subprocess.CompletedProcess(command, 0)
        with patch.object(native.subprocess, "run", side_effect=fail):
            with self.assertRaisesRegex(ValueError, "gate failed"):
                self.export()
        self.assertFalse(self.output.exists())
        failed = self.work / self.state()["attempts"][0]["path"] / "verification.json"
        before = failed.read_bytes()
        snapshot = handoff.checked_snapshot(self.work, self.state())[0]
        snapshot_hashes = generator.tree_hashes(snapshot.parent)
        root = self.folder / "game"
        with self.assertRaisesRegex(ValueError, "stale or failed"):
            generator.install(snapshot, root / "cities/failed", root,
                              require_verification=True, godot=self.engine, receipt=failed)
        self.assertFalse((root / "cities/failed").exists())
        self.job.rename(self.folder / "archived-job")  # Only this test's own temporary job.
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine), \
                patch.object(generator, "_export_locked", side_effect=AssertionError("must reuse final snapshot")):
            manifest = self.export()
        self.assertEqual(failed.read_bytes(), before)
        self.assertEqual([a["status"] for a in self.state()["attempts"]], ["failed", "passed"])
        self.assertEqual(generator.tree_hashes(manifest.parent), snapshot_hashes)

    def test_current_receipt_is_reused_without_rerunning_native_or_export(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            first = self.export()
        with patch.object(native, "verify", side_effect=AssertionError("native should be reused")), \
                patch.object(generator, "_export_locked", side_effect=AssertionError("no re-export")):
            second = self.export(self.folder / "second-export")
        self.assertEqual(generator.tree_hashes(first.parent), generator.tree_hashes(second.parent))
        self.assertEqual(len(self.state()["attempts"]), 1)
        self.assertEqual(len(self.state()["publications"]), 2)

    def test_changed_engine_requires_a_new_retained_native_attempt(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            self.export()
            old_receipt = self.receipt()
            before = old_receipt.read_bytes()
            self.engine.write_bytes(b"explicitly supplied new mock engine")
            second = self.export(self.folder / "second-export")
        self.assertEqual(old_receipt.read_bytes(), before)
        self.assertEqual(len(self.state()["attempts"]), 2)
        self.assertIn("reuse_rejected", self.state())
        native.check(second, self.engine, self.receipt())
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(second, self.engine, old_receipt)

    def test_changed_snapshot_is_not_silently_regenerated(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            self.export()
        manifest, _ = handoff.checked_snapshot(self.work, self.state())
        city = read_json(manifest)
        city["name"] = "Changed immutable snapshot"
        write_json(manifest, city)
        target = self.folder / "second-export"
        with patch.object(native, "verify") as verifier:
            with self.assertRaisesRegex(ValueError, "snapshot changed"):
                self.export(target)
            verifier.assert_not_called()
        self.assertFalse(target.exists())

    def test_atomic_export_rechecks_receipt_after_staging_before_publication(self):
        original = generator.copy_package
        def copy(manifest, output, receipt=None, *, before_publish=None):
            if Path(output) == self.output:
                def stale(staged):
                    self.assertFalse(self.output.exists())
                    self.engine.write_bytes(b"changed while copying")
                    before_publish(staged)
                return original(manifest, output, receipt, before_publish=stale)
            return original(manifest, output, receipt, before_publish=before_publish)
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine), \
                patch.object(generator, "copy_package", side_effect=copy):
            with self.assertRaisesRegex(ValueError, "stale"):
                self.export()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.state()["attempts"][0]["status"], "passed")
        self.assertTrue(self.receipt().exists())

    def test_install_checks_final_receipt_and_does_not_select(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            manifest = self.export()
        root = self.folder / "game"
        root.mkdir()
        selection = root / "city.local.json"
        selection.write_bytes(b'{"city":"res://existing/city.json"}')
        before = selection.read_bytes()
        installed = generator.install(manifest, root / "cities/new", root,
                                      require_verification=True, godot=self.engine, receipt=self.receipt())
        self.assertEqual(generator.tree_hashes(installed.parent), generator.tree_hashes(manifest.parent))
        self.assertEqual(selection.read_bytes(), before)
        self.engine.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "stale"):
            generator.install(manifest, root / "cities/stale", root,
                              require_verification=True, godot=self.engine, receipt=self.receipt())
        self.assertFalse((root / "cities/stale").exists())

    def test_internal_stage_receipt_cannot_authorize_final_export_install(self):
        state, _ = generator.load_job(self.job)
        stage = generator.stage_folder(self.job, state, "package") / "city.json"
        output = self.folder / "stage-native"
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            native.verify(stage, self.engine, output)
        root = self.folder / "game"
        with self.assertRaisesRegex(ValueError, "stale"):
            generator.install(self.fixture.candidate, root / "cities/new", root,
                              require_verification=True, godot=self.engine,
                              receipt=output / "verification.json")
        self.assertFalse((root / "cities/new").exists())

    def test_install_freshness_is_checked_again_on_staged_bytes(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            manifest = self.export()
        root = self.folder / "game"
        original, calls = native.check, []
        def check(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 2:
                raise ValueError("stale after staging")
            return original(path, *args, **kwargs)
        with patch.object(native, "check", side_effect=check):
            with self.assertRaisesRegex(ValueError, "stale after staging"):
                generator.install(manifest, root / "cities/new", root,
                                  require_verification=True, godot=self.engine, receipt=self.receipt())
        self.assertEqual(len(calls), 2)
        self.assertFalse((root / "cities/new").exists())

    def test_path_overlap_unrelated_work_and_missing_opt_in_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "require --require-verification"):
            generator.export(self.job, self.output, godot=self.engine)
        with self.assertRaisesRegex(ValueError, "require --require-verification"):
            generator.install(self.fixture.candidate, self.folder / "game/cities/new",
                              self.folder / "game", receipt=self.folder / "receipt.json")
        with self.assertRaisesRegex(ValueError, "requires --godot"):
            generator.export(self.job, self.output, require_verification=True)
        for work in (self.job / "work", self.output, self.output / "work"):
            with self.assertRaisesRegex(ValueError, "must be separate"):
                generator.export(self.job, self.output, require_verification=True,
                                 godot=self.engine, verification_work=work)
        self.work.mkdir()
        (self.work / "unrelated.txt").write_text("preserve", encoding="utf-8")
        before = generator.tree_hashes(self.work)
        with self.assertRaisesRegex(ValueError, "no handoff journal"):
            self.export()
        self.assertEqual(generator.tree_hashes(self.work), before)

    def test_verified_export_cli_reports_the_external_receipt(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine), \
                patch("sys.argv", ["map_generator", "export", "--job", str(self.job),
                                   "--output", str(self.output), "--require-verification",
                                   "--godot", str(self.engine), "--verification-work", str(self.work)]), \
                patch("sys.stdout", new_callable=io.StringIO) as stdout:
            generator.main()
        self.assertIn("Native receipt:", stdout.getvalue())
        self.assertIn("visual approval/selection remain separate", stdout.getvalue())

    def test_expansion_handoff_freezes_parent_and_requires_seam_receipt_for_install(self):
        from tests.test_map_expansion_job import ExpansionJobTests
        workflow = ExpansionJobTests("test_permission_resume_export_and_offline_idempotence")
        workflow.setUp()
        self.addCleanup(workflow.doCleanups)
        osm, dem = workflow.providers()
        with osm, dem:
            workflow.start()
        self.job = workflow.job
        with patch.object(native.subprocess, "run", side_effect=self.fixture.run_engine):
            manifest = self.export()
        _, parent = handoff.checked_snapshot(self.work, self.state())
        self.assertEqual(parent.read_bytes(), workflow.case.parent.read_bytes())
        self.assertTrue(read_json(self.receipt())["seam_drive"]["passed"])
        root = self.folder / "game"
        with self.assertRaises(ValueError):
            generator.install(manifest, root / "cities/missing_parent", root,
                              require_verification=True, godot=self.engine, receipt=self.receipt())
        installed = generator.install(manifest, root / "cities/expanded", root,
                                      require_verification=True, godot=self.engine,
                                      receipt=self.receipt(), parent=parent)
        native.check(installed, self.engine, self.receipt(), parent)


if __name__ == "__main__":
    unittest.main()

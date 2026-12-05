import io
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from PIL import Image
from tests import test_map_generator as fixtures
from tools import map_generator as generator, map_native_validation as native
from tools.reconstruct import read_json, write_json


class NativeValidationTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.MapGeneratorTests("test_fresh_jobs_and_export_paths_are_byte_reproducible")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.candidate = self.case.build()
        self.output = self.case.folder / "native"
        self.engine = self.case.folder / "godot.exe"
        self.engine.write_bytes(b"mock native executable")
        self.calls = []

    def run_engine(self, command, *, cwd, stdout, stderr, timeout):
        self.calls.append(command)
        if "--import" in command:
            self.assertFalse((Path(cwd) / "city.local.json").exists())
        elif "res://tests/godot_building_integration_smoke.gd" in command:
            stdout.write('{"kind":"CITY_PACKAGE_INTEGRATION","passed":true}\n')
        elif "res://tests/godot_generator_drive.gd" in command:
            write_json(Path(command[-1]), dict(kind="MAP_GENERATOR_NATIVE_DRIVE", passed=True,
                                              status="passed", cases=[]))
        elif "res://tests/godot_city_elevation_capture.gd" in command:
            output = Path(command[-1])
            output.mkdir()
            for view in read_json(Path(command[-2])):
                Image.new("RGB", (100, 100), "gray").save(output / (view["name"]+".png"))
        else:
            self.fail("Unexpected native command: "+str(command))
        return subprocess.CompletedProcess(command, 0)

    def verify(self, **kwargs):
        return native.verify(self.candidate, self.engine, self.output, **kwargs)

    def test_isolation_binding_captures_and_freshness(self):
        before = generator.tree_hashes(self.candidate.parent)
        with patch.object(native.subprocess, "run", side_effect=self.run_engine):
            receipt = self.verify()
        self.assertTrue(receipt["passed"])
        self.assertEqual(receipt["visual_review"], "pending")
        self.assertFalse(receipt["selection_changed"])
        self.assertEqual(before, generator.tree_hashes(self.candidate.parent))
        self.assertEqual({c["check"] for c in receipt["checks"]},
                         {"bootstrap_import", "import", "integration", "drive", "candidate"})
        self.assertTrue(all("--path" in c and str(self.output / "project") in c for c in self.calls))
        self.assertEqual(native.check(self.candidate, self.engine, self.output / "verification.json"), receipt)
        self.engine.write_bytes(b"changed engine")
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(self.candidate, self.engine, self.output / "verification.json")

    def test_native_error_logs_fail_even_with_zero_exit(self):
        def error(command, **kwargs):
            kwargs["stdout"].write("SCRIPT ERROR: simulated\n")
            return subprocess.CompletedProcess(command, 0)
        with patch.object(native.subprocess, "run", side_effect=error):
            with self.assertRaisesRegex(ValueError, "gate failed"):
                self.verify()
        receipt = read_json(self.output / "verification.json")
        self.assertFalse(receipt["passed"])
        self.assertFalse(receipt["checks"][0]["passed"])

    def test_timeout_records_failed_gate(self):
        with patch.object(native.subprocess, "run", side_effect=subprocess.TimeoutExpired("godot", 240)):
            with self.assertRaisesRegex(ValueError, "timed out"):
                self.verify()
        self.assertEqual(read_json(self.output / "verification.json")["checks"][0]["reason"], "timeout")

    def test_nonzero_exit_without_error_text_is_recorded_and_rejected(self):
        with patch.object(native.subprocess, "run", return_value=subprocess.CompletedProcess([], 123)):
            with self.assertRaisesRegex(ValueError, "gate failed"):
                self.verify()
        self.assertEqual(read_json(self.output / "verification.json")["checks"][0]["exit_code"], 123)

    def test_missing_structured_integration_report_is_not_success(self):
        with patch.object(native.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            with self.assertRaisesRegex(ValueError, "integration report"):
                self.verify()
        self.assertFalse(read_json(self.output / "verification.json")["passed"])

    def test_no_drive_span_requires_review_not_approval(self):
        def missing_span(command, **kwargs):
            result = self.run_engine(command, **kwargs)
            if "res://tests/godot_generator_drive.gd" in command:
                write_json(Path(command[-1]), dict(kind="MAP_GENERATOR_NATIVE_DRIVE", passed=False,
                                                  status="review_required", cases=[]))
            return result
        with patch.object(native.subprocess, "run", side_effect=missing_span):
            with self.assertRaisesRegex(ValueError, "drive needs review"):
                self.verify()
        receipt = read_json(self.output / "verification.json")
        self.assertEqual(receipt["status"], "review_required")
        self.assertFalse(receipt["passed"])

    def test_capture_tampering_blocks_freshness(self):
        with patch.object(native.subprocess, "run", side_effect=self.run_engine):
            self.verify()
        (self.output / "candidate/overview.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "artifact changed"):
            native.check(self.candidate, self.engine, self.output / "verification.json")

    def test_runtime_change_during_verification_is_rejected(self):
        files = native.runtime_files(native.ROOT)
        with patch.object(native.subprocess, "run", side_effect=self.run_engine), \
                patch.object(native, "runtime_files", side_effect=[files, dict(files, changed="test")]):
            with self.assertRaisesRegex(ValueError, "changed during verification"):
                self.verify()
        self.assertFalse(read_json(self.output / "verification.json")["passed"])

    def test_package_change_after_verification_is_rejected(self):
        with patch.object(native.subprocess, "run", side_effect=self.run_engine):
            self.verify()
        city = read_json(self.candidate)
        city["name"] = "Different package"
        write_json(self.candidate, city)
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(self.candidate, self.engine, self.output / "verification.json")

    def test_output_never_overwrites_or_enters_package(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "new and separate"):
            self.verify()
        with self.assertRaisesRegex(ValueError, "new and separate"):
            native.verify(self.candidate, self.engine, self.candidate.parent / "native")

    def test_cli_job_resolution_and_verification(self):
        with patch.object(native.subprocess, "run", side_effect=self.run_engine), \
                patch("sys.argv", ["map_generator", "verify", "--job", str(self.case.job), "--godot",
                                   str(self.engine), "--output", str(self.output)]), \
                patch("sys.stdout", new_callable=io.StringIO):
            generator.main()
        self.assertTrue(read_json(self.output / "verification.json")["passed"])

    def test_job_verification_cannot_mutate_its_checkpoint_tree(self):
        with patch("sys.argv", ["map_generator", "verify", "--job", str(self.case.job), "--godot",
                               str(self.engine), "--output", str(self.case.job / "native")]):
            with self.assertRaisesRegex(SystemExit, "immutable job"):
                generator.main()

    def test_expansion_preservation_parent_binding_and_matched_views(self):
        from tests.test_map_expansion_build import fixture
        from tools.map_expansion_build import build
        case, cache = fixture(self)
        destination = case.folder / "expanded"
        build(case.parent, cache, destination)
        self.candidate = destination / "city.json"
        with self.assertRaisesRegex(ValueError, "exact --parent"):
            self.verify()
        with patch.object(native.subprocess, "run", side_effect=self.run_engine):
            receipt = self.verify(parent=case.parent)
        self.assertEqual(receipt["parent_sha256"], generator.digest(case.parent))
        capture_commands = [c for c in self.calls if "res://tests/godot_city_elevation_capture.gd" in c]
        self.assertEqual(len(capture_commands), 2)
        self.assertEqual(capture_commands[0][-2], capture_commands[1][-2])
        native.check(self.candidate, self.engine, self.output / "verification.json", case.parent)
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(self.candidate, self.engine, self.output / "verification.json")

    def test_missing_capture_cannot_pass(self):
        def missing_capture(command, **kwargs):
            if "res://tests/godot_city_elevation_capture.gd" in command:
                return subprocess.CompletedProcess(command, 0)
            return self.run_engine(command, **kwargs)
        with patch.object(native.subprocess, "run", side_effect=missing_capture):
            with self.assertRaises(FileNotFoundError):
                self.verify()
        self.assertFalse(read_json(self.output / "verification.json")["passed"])

    def test_plain_text_license_transfers_without_enabling_scripts(self):
        from tools.city_package import digest
        license_path = self.candidate.parent / "OFL.txt"
        license_path.write_text("Synthetic licence fixture", encoding="utf-8")
        city = read_json(self.candidate)
        city["files"]["OFL.txt"] = digest(license_path)
        write_json(self.candidate, city)
        copied = generator.copy_package(self.candidate, self.case.folder / "with_license")
        self.assertEqual((copied.parent / "OFL.txt").read_bytes(), license_path.read_bytes())
        script = self.candidate.parent / "untrusted.gd"
        script.write_text("extends Node", encoding="utf-8")
        city["files"]["untrusted.gd"] = digest(script)
        write_json(self.candidate, city)
        with self.assertRaisesRegex(ValueError, "Unsupported import resource"):
            generator.copy_package(self.candidate, self.case.folder / "with_script")


if __name__ == "__main__":
    unittest.main()

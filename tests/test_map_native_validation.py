import io
import copy
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from PIL import Image
from tests import test_map_generator as fixtures
from tools import map_generator as generator, map_native_validation as native
from tools.reconstruct import read_json, write_json
from tools import map_native_resources as resources
from tests.export_native_glb_fixture import convert_scene, encode_glb


class CameraPlanTests(unittest.TestCase):
    def test_elevated_overview_uses_terrain_height_not_ground_descriptor(self):
        data = dict(ground=dict(center=[10, -.1, 20], size=[400, .2, 250]),
                    overview=dict(center=[10, 1368, 20]),
                    terrain_height_range=[1364, 1375], spawn=[0, 1367, 0])
        overview, spawn = native.camera_plan(data)
        self.assertEqual(overview["target"], [10, 1368, 20])
        self.assertGreater(overview["position"][1], 1375)
        self.assertEqual(spawn["target"], data["spawn"])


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
            arguments = command[command.index("--")+1:]
            report = dict(kind="MAP_GENERATOR_NATIVE_DRIVE", passed=True, status="passed", cases=[])
            if len(arguments) == 3:
                routes = read_json(Path(arguments[-1]))
                self.assertTrue(routes["candidates"])
                route = routes["candidates"][0]
                report["route_id"] = route["id"]
                report["cases"] = [dict(reverse=reverse, passed=True, driven_m=route["length_m"],
                                        road_join_crossed=True, terrain_seam_crossed=True,
                                        airborne_frames=0, off_road_frames=0, contacts=False, resets=0,
                                        maximum_lateral_error_m=0) for reverse in (False, True)]
            write_json(Path(arguments[1]), report)
        elif "res://tests/godot_generator_preservation.gd" in command:
            parent = read_json(Path(cwd) / "cities/parent/city.json")
            data = read_json(Path(cwd) / "cities/parent" / parent["map"])
            args = command[command.index("--")+1:]
            report = dict(
                kind="MAP_GENERATOR_INHERITED_VISUALS", passed=True, inherited_meshes=1,
                lighting_preserved=True, failures=[], inherited_building_colliders=len(data["buildings"]),
                reviewed_instances=len(parent["visual_overrides"])+len(parent.get("visual_layers", [])))
            if len(args) == 4:
                city = read_json(self.candidate)
                report["added_reviewed_instances"] = len(city.get("visual_layers", []))-len(parent.get("visual_layers", []))
            write_json(Path(args[2]), report)
        elif "res://tests/godot_fixture_support_smoke.gd" in command:
            from tools.city_package import asset_path
            city = read_json(self.candidate)
            count = sum(item.get("support", {}).get("method") == "whole_base_clipped_exported_triangles"
                        for item in read_json(asset_path(self.candidate, city["lamp_props"]))["placements"])
            stdout.write('FIXTURE_SUPPORT: '+json.dumps(dict(
                kind="EXPORTED_FIXTURE_SUPPORT", passed=True, qualified_street_bases=count, failures=[]))+'\n')
        elif "res://tests/godot_terrain_sidewalks_smoke.gd" in command:
            from tools.city_terrain_sidewalks import support_entries
            count = len(support_entries(self.candidate, read_json(self.candidate)))
            stdout.write("TERRAIN_SIDEWALKS: "+json.dumps(dict(
                kind="NATIVE_TERRAIN_SIDEWALKS", passed=True, tiles=count, vertices=count*3, failures=[]))+"\n")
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

    def test_fixture_support_requires_structured_native_evidence_and_freshness_gate(self):
        city = read_json(self.candidate)
        path = self.candidate.parent / "fixture_support.json"
        write_json(path, dict(placements=[
            dict(position=[0, 0, 0], outward=[1, 0], tangent=[0, 1],
                 support=dict(method="whole_base_clipped_exported_triangles"))
        ]))
        city.update(lamp_props=path.name)
        city["files"][path.name] = generator.digest(path)
        write_json(self.candidate, city)
        with patch.object(native.subprocess, "run", side_effect=self.run_engine):
            receipt = self.verify()
        self.assertEqual(receipt["fixture_support"]["qualified_street_bases"], 1)
        self.assertIn("new_fixture_0", {view["name"] for view in read_json(self.output / "views.json")})
        native.check(self.candidate, self.engine, self.output / "verification.json")
        receipt["checks"] = [row for row in receipt["checks"] if row["check"] != "fixture_support"]
        write_json(self.output / "verification.json", receipt)
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(self.candidate, self.engine, self.output / "verification.json")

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

    def test_preserve_authored_texture_settings_and_exclude_package_sidecars(self):
        textures = native.ROOT / "assets/materials/surfaces"
        authored = {p.relative_to(native.ROOT).as_posix()+".import" for p in textures.glob("*.png")}
        self.assertTrue(authored)
        scene = self.candidate.parent / read_json(self.candidate)["scene"]
        scene.with_suffix(".gltf.import").write_text("unlisted settings")

        def change_settings(command, **kwargs):
            project = Path(kwargs["cwd"])
            self.assertFalse(list((project/"cities").rglob("*.import")))
            file = project/sorted(authored)[0]
            file.write_text("mipmaps/generate=false")
            return self.run_engine(command, **kwargs)

        with patch.object(native.subprocess, "run", side_effect=change_settings):
            with self.assertRaisesRegex(ValueError, "changed authored surface texture"):
                self.verify()
        receipt = read_json(self.output/"verification.json")
        self.assertFalse(receipt["passed"])
        self.assertEqual({key for key in receipt["runtime_files"] if key.endswith(".import")}, authored)
        private = self.output/"project"
        self.assertNotEqual(receipt["runtime_files"], native.runtime_files(private))
        (private/sorted(authored)[0]).unlink()
        with self.assertRaisesRegex(ValueError, "Missing authored"):
            native.runtime_files(private)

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
        self.assertTrue(receipt["seam_drive"]["passed"])
        self.assertEqual(receipt["seam_drive"]["required_groups"], ["east", "west"])
        self.assertEqual(len(receipt["seam_drive"]["cases"]), 4)
        self.assertEqual(len([command for command in self.calls
                              if command[-1].endswith("seam_routes.json")]), 2)
        self.assertTrue(all(c["terrain_seam_crossed"] and c["road_join_crossed"]
                            for c in receipt["seam_drive"]["cases"]))
        capture_commands = [c for c in self.calls if "res://tests/godot_city_elevation_capture.gd" in c]
        self.assertEqual(len(capture_commands), 2)
        self.assertEqual(capture_commands[0][-2], capture_commands[1][-2])
        self.assertTrue(all(c[c.index("--fixed-fps")+1] == "60" for c in capture_commands))
        native.check(self.candidate, self.engine, self.output / "verification.json", case.parent)
        incomplete = copy.deepcopy(receipt)
        incomplete["seam_drive"]["groups"].pop()
        write_json(self.output / "verification.json", incomplete)
        with self.assertRaisesRegex(ValueError, "seam coverage"):
            native.check(self.candidate, self.engine, self.output / "verification.json", case.parent)
        write_json(self.output / "verification.json", receipt)
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(self.candidate, self.engine, self.output / "verification.json")

    def test_expansion_missing_native_seam_coverage_requires_review(self):
        from tests.test_map_expansion_build import fixture
        from tools.map_expansion_build import build
        case, cache = fixture(self)
        destination = case.folder / "expanded"
        build(case.parent, cache, destination)
        self.candidate = destination / "city.json"
        def no_route(command, **kwargs):
            if "res://tests/godot_generator_drive.gd" in command and command[-1].endswith("seam_routes.json"):
                write_json(Path(command[-2]), dict(kind="MAP_GENERATOR_NATIVE_DRIVE",
                                                   passed=False, status="review_required", cases=[]))
                return subprocess.CompletedProcess(command, 0)
            return self.run_engine(command, **kwargs)
        with patch.object(native.subprocess, "run", side_effect=no_route):
            with self.assertRaisesRegex(ValueError, "seam drive needs review"):
                self.verify(parent=case.parent)
        receipt = read_json(self.output / "verification.json")
        self.assertEqual(receipt["status"], "review_required")
        self.assertFalse(receipt["passed"])
        self.assertTrue(receipt["drive"]["passed"])

    def test_expansion_pass_flag_without_crossing_evidence_cannot_pass(self):
        from tests.test_map_expansion_build import fixture
        from tools.map_expansion_build import build
        case, cache = fixture(self)
        destination = case.folder / "expanded"
        build(case.parent, cache, destination)
        self.candidate = destination / "city.json"
        def false_success(command, **kwargs):
            result = self.run_engine(command, **kwargs)
            if "res://tests/godot_generator_drive.gd" in command and command[-1].endswith("seam_routes.json"):
                path = Path(command[-2])
                report = read_json(path)
                report["cases"][0]["terrain_seam_crossed"] = False
                write_json(path, report)
            return result
        with patch.object(native.subprocess, "run", side_effect=false_success):
            with self.assertRaisesRegex(ValueError, "seam drive needs review"):
                self.verify(parent=case.parent)
        self.assertFalse(read_json(self.output / "verification.json")["passed"])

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

    def test_glb_native_snapshot_preserves_bytes_and_install_stays_strict(self):
        convert_scene(self.candidate)
        before = generator.tree_hashes(self.candidate.parent)
        with patch.object(native.subprocess, "run", side_effect=self.run_engine):
            receipt = self.verify()
        self.assertTrue(receipt["passed"])
        self.assertEqual(before, generator.tree_hashes(self.candidate.parent))
        self.assertEqual(before, generator.tree_hashes(self.output / "project/cities/candidate"))
        native.check(self.candidate, self.engine, self.output / "verification.json")
        with self.assertRaisesRegex(ValueError, "Unsupported import resource"):
            generator.copy_package(self.candidate, self.case.folder / "install_glb")

    def test_glb_external_buffer_is_hashed_and_copied(self):
        convert_scene(self.candidate, external=True)
        copied = resources.copy_snapshot(self.candidate, self.case.folder / "snapshot")
        self.assertEqual(generator.tree_hashes(copied.parent),
                         generator.tree_hashes(self.candidate.parent))

    def test_glb_local_image_dependency_and_unhashed_image_rejection(self):
        target = convert_scene(self.candidate)
        document, binary = resources.gltf_document(target)
        image = target.parent / "texture.png"
        Image.new("RGB", (4, 4), "red").save(image)
        document["images"] = [dict(uri="texture.png")]
        target.write_bytes(encode_glb(document, binary))
        city = read_json(self.candidate)
        city["files"][target.name] = generator.digest(target)
        write_json(self.candidate, city)
        with self.assertRaisesRegex(ValueError, "Missing/unhashed"):
            resources.inspect_package(self.candidate)
        city["files"]["texture.png"] = generator.digest(image)
        write_json(self.candidate, city)
        copied = resources.copy_snapshot(self.candidate, self.case.folder / "with_image")
        self.assertEqual((copied.parent / "texture.png").read_bytes(), image.read_bytes())
        image.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            resources.inspect_package(self.candidate)

    def test_glb_dependency_symlink_escape_rejected(self):
        target = convert_scene(self.candidate, external=True)
        dependency = target.with_suffix(".bin")
        outside = self.case.folder / "outside.bin"
        outside.write_bytes(dependency.read_bytes())
        dependency.unlink()
        try:
            dependency.symlink_to(outside)
        except OSError:
            self.skipTest("Creating symlinks requires Windows developer mode or privilege.")
        with self.assertRaisesRegex(ValueError, "escaping"):
            resources.inspect_package(self.candidate)

    def test_glb_dependency_attacks_fail_before_engine(self):
        target = convert_scene(self.candidate, external=True)
        original, _ = resources.gltf_document(target)
        for uri in ("../outside.bin", "/absolute.bin", "https://host/a.bin",
                    "res://game/a.bin", "%2e%2e/escape.bin", "a.bin?query", "a\\b.bin",
                    "missing.bin", "untrusted.gd", "shader.gdshader", "import.tres"):
            with self.subTest(uri=uri):
                document = copy.deepcopy(original)
                document["buffers"][0]["uri"] = uri
                target.write_bytes(encode_glb(document))
                city = read_json(self.candidate)
                city["files"][target.name] = generator.digest(target)
                write_json(self.candidate, city)
                with patch.object(native.subprocess, "run") as engine:
                    with self.assertRaises(ValueError):
                        self.verify()
                    engine.assert_not_called()

    def test_glb_malformed_chunks_and_unsafe_metadata_rejected(self):
        target = convert_scene(self.candidate)
        document, binary = resources.gltf_document(target)
        unsafe = copy.deepcopy(document)
        unsafe["nodes"][0]["extras"] = {"godot_script": "res://evil.gd"}
        extensions = copy.deepcopy(document)
        extensions["extensionsUsed"] = ["unknown"]
        for raw in (b"bad", target.read_bytes()[:-1], encode_glb(unsafe, binary),
                    encode_glb(extensions, binary), encode_glb(document, b"")):
            with self.subTest(size=len(raw)):
                target.write_bytes(raw)
                city = read_json(self.candidate)
                city["files"][target.name] = generator.digest(target)
                write_json(self.candidate, city)
                with self.assertRaises(ValueError):
                    resources.inspect_package(self.candidate)

    def test_resource_budget_and_executable_files_rejected(self):
        target = convert_scene(self.candidate)
        with patch.object(resources, "MAX_RESOURCE_BYTES", target.stat().st_size - 1):
            with self.assertRaisesRegex(ValueError, "budget"):
                resources.inspect_package(self.candidate)
        for name in ("evil.gd", "evil.tscn", "evil.tres", "scene.glb.import"):
            path = self.candidate.parent / name
            path.write_text("untrusted", encoding="utf-8")
            city = read_json(self.candidate)
            city["files"][name] = generator.digest(path)
            write_json(self.candidate, city)
            with self.assertRaisesRegex(ValueError, "Unsupported native resource"):
                resources.inspect_package(self.candidate)
            del city["files"][name]
            write_json(self.candidate, city)


if __name__ == "__main__":
    unittest.main()

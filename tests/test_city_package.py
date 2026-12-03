import copy
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.city_package import asset_path, build, digest, select, selected_asset, selected_manifest, validate
from tools.reconstruct import ROOT, read_json, write_json


class CityPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.package = self.folder / "city"
        shutil.copytree(ROOT / "examples/demo_city", self.package)
        self.manifest = self.package / "city.json"
        self.data = read_json(self.manifest)

    def save(self):
        write_json(self.manifest, self.data)

    def override(self):
        return dict(scene=self.data["scene"], attribution=self.data["attribution"],
                    translation=[0, 0, 0], original_visual_names=["synthetic_wall"])

    def test_tracked_demo_is_synthetic_and_self_contained(self):
        data = validate(self.manifest)
        self.assertEqual(data["provenance"]["kind"], "SYNTHETIC_MAP_FIXTURE")
        self.assertFalse(data["provenance"]["imagery_used"])
        self.assertEqual(data["visual_overrides"], [])
        self.assertNotIn("reno", str(data).lower())
        self.assertEqual(data["units"], "meters")
        self.assertIn("/examples/demo_city/** -text", (ROOT / ".gitattributes").read_text())

    def test_package_is_portable_without_source_or_game_files(self):
        output = self.folder / "portable"
        build(self.package, output, "my_city", "My City")
        shutil.rmtree(self.package)  # Test-owned temporary copy only.
        data = validate(output / "city.json")
        self.assertEqual(data["id"], "my_city")
        self.assertFalse((output / "project.godot").exists())
        self.assertFalse((output / "game").exists())

    def test_hash_tampering_is_rejected(self):
        with (self.package / self.data["map"]).open("a") as file:
            file.write("\n")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            validate(self.manifest)

    def test_required_assets_must_be_hashed(self):
        del self.data["files"][self.data["attribution"]]
        self.save()
        with self.assertRaisesRegex(ValueError, "no hash"):
            validate(self.manifest)

    def test_missing_asset_rejected(self):
        (self.package / self.data["scene"]).unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            validate(self.manifest)

    def test_traversal_and_absolute_paths_rejected(self):
        for path in ("../private.json", "/tmp/private", "C:/private", "https://host/file",
                     "res://private", "a\\b", "./map.json", "a//b"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Unsafe"):
                asset_path(self.manifest, path)

    def test_unsupported_schema_or_axes_rejected(self):
        original = copy.deepcopy(self.data)
        for key, value in (("schema_version", 99), ("units", "feet"), ("up", "+Z"), ("forward", "+Z")):
            self.data = copy.deepcopy(original)
            self.data[key] = value
            self.save()
            with self.assertRaisesRegex(ValueError, "schema/coordinate"):
                validate(self.manifest)

    def test_nonfinite_override_translation_rejected(self):
        entry = self.override()
        for value in (float("inf"), "0", True):
            entry["translation"] = [value, 0, 0]
            self.data["visual_overrides"] = [entry]
            self.save()
            with self.assertRaisesRegex(ValueError, "finite translation"):
                validate(self.manifest)

    def test_duplicate_override_meshes_rejected(self):
        entry = self.override()
        self.data["visual_overrides"] = [entry, copy.deepcopy(entry)]
        self.save()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate(self.manifest)

    def test_override_cannot_load_unhashed_or_script_scene(self):
        entry = self.override()
        entry["scene"] = "unhashed.gltf"
        self.data["visual_overrides"] = [entry]
        self.save()
        with self.assertRaisesRegex(ValueError, "hashed scene"):
            validate(self.manifest)
        entry["scene"] = self.data["map"]
        self.save()
        with self.assertRaisesRegex(ValueError, "glTF/GLB"):
            validate(self.manifest)

    def test_invalid_inspection_camera_rejected(self):
        entry = self.override()
        entry["inspection_camera"] = dict(position=[0, 0, 0], target=[0, 0, 1], fov=500)
        self.data["visual_overrides"] = [entry]
        self.save()
        with self.assertRaisesRegex(ValueError, "camera"):
            validate(self.manifest)

    def test_unhashed_gltf_dependency_rejected(self):
        scene = self.package / self.data["scene"]
        gltf = read_json(scene)
        gltf["buffers"][0]["uri"] = "private.bin"
        write_json(scene, gltf)
        (self.package / "private.bin").write_bytes(b"test")
        self.data["files"][self.data["scene"]] = digest(scene)
        self.save()
        with self.assertRaisesRegex(ValueError, "Unhashed glTF dependency"):
            validate(self.manifest)

    def test_build_refuses_external_gltf_before_creating_output(self):
        scene = self.package / self.data["scene"]
        gltf = read_json(scene)
        gltf["buffers"][0]["uri"] = "private.bin"
        write_json(scene, gltf)
        output = self.folder / "new"
        with self.assertRaisesRegex(ValueError, "self-contained"):
            build(self.package, output, "new", "New")
        self.assertFalse(output.exists())

    def test_nonempty_output_never_overwritten(self):
        before = self.manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, "empty"):
            build(self.package, self.package, "new", "New")
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_build_rejects_unapproved_override_before_copy(self):
        approval = self.folder / "approval.json"
        write_json(approval, {"active_scene_replacement_approved": False})
        output = self.folder / "new"
        with self.assertRaisesRegex(ValueError, "approval"):
            build(self.package, output, "new", "New", [approval])
        self.assertFalse(output.exists())

    def test_build_keeps_approved_override_and_credits_in_package_data(self):
        visual = self.folder / "visual"
        visual.mkdir()
        shutil.copyfile(self.package / self.data["scene"], visual / "building.gltf")
        (visual / "ATTRIBUTION.md").write_text("Synthetic building credit. No source imagery.", encoding="utf-8")
        approval = visual / "approval.json"
        node_name = read_json(self.package / self.data["scene"])["nodes"][0]["name"]
        write_json(approval, dict(active_scene_replacement_approved=True,
                   baseline_source_hashes={"map_sha256": digest(self.package / self.data["map"])},
                   replacement_gltf_sha256=digest(visual / "building.gltf"),
                   building_id="demo/building", original_visual_names=[node_name],
                   replacement_translation=[0, 0, 0],
                   front_edge_world=[[0, 0, 0], [10, 0, 0]],
                   inspection_camera={"position": [5, 5, -10], "target": [5, 5, 0], "fov": 70}))
        output = self.folder / "approved"
        data = build(self.package, output, "approved", "Approved synthetic", [approval])
        validate(output / "city.json")
        self.assertEqual(len(data["visual_overrides"]), 1)
        self.assertIn("buildings/0/approval.json", data["files"])
        self.assertIn("Synthetic building credit", (output / data["attribution"]).read_text())
        self.assertFalse(data["redistribution_approved"])

    def test_local_selection_is_separate_from_package_and_defaults_to_demo(self):
        root = self.folder
        self.assertEqual(selected_manifest(root), root / "examples/demo_city/city.json")
        before = self.manifest.read_bytes()
        select(self.manifest, root=root)
        self.assertEqual(read_json(root / "city.local.json"), {"city": "res://city/city.json"})
        self.assertEqual(selected_asset("map", root), self.package / "map.json")
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_selection_rejects_external_city_or_invalid_package(self):
        root = self.folder / "project"
        root.mkdir()
        with self.assertRaisesRegex(ValueError, "inside"):
            select(self.manifest, root=root)
        self.assertFalse((root / "city.local.json").exists())
        self.data["schema_version"] = 0
        self.save()
        with self.assertRaisesRegex(ValueError, "schema"):
            select(self.manifest, root=self.folder)
        self.assertFalse((self.folder / "city.local.json").exists())

    def test_malformed_local_selection_does_not_silently_fall_back(self):
        write_json(self.folder / "city.local.json", {"city": "../outside"})
        with self.assertRaisesRegex(ValueError, "selection"):
            selected_manifest(self.folder)

    def test_framework_scene_has_no_city_specific_asset_paths(self):
        scene = (ROOT / "game/main.tscn").read_text()
        self.assertIn("res://game/city_world.gd", scene)
        for relative in ("game/world.gd", "game/city_world.gd", "game/city_package.gd"):
            code = (ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("res://generated/", code)
            self.assertNotIn("cities/reno", code)
            self.assertNotIn("386061225", code)


if __name__ == "__main__":
    unittest.main()

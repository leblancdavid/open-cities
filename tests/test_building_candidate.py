import copy
from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np
from shapely.geometry import LineString, Polygon

from tools.building_candidate import BASELINE_FILES, inspection_view, run, validate_preview
from tools.facade_depth_trial import sha256
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import build, export
from tools.map_layout import run as make_map


class BuildingCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.preview = Path(cls.temp.name) / "preview"
        cls.source = Path(cls.temp.name) / "source"
        make_map(ROOT / "examples/map_fixture/layout.geojson", ROOT / "examples/map_fixture/manifest.json",
                 cls.source / "generated", read_json(ROOT / "config/map.json"))
        map_path = cls.source / "generated/map.json"
        data = read_json(map_path)
        data["reference_route"] = {"points": [[-60, 0, 0], [60, 0, 0]]}
        write_json(map_path, data)
        for relative in ("project.godot", "game/main.tscn", "game/baseline.tscn", "game/world.gd",
                         "game/car.gd", "game/city_package.gd", "tests/godot_route_smoke.gd",
                         "tools/candidate_world.gd", "tests/godot_building_candidate_smoke.gd",
                         "tests/godot_building_candidate_capture.gd"):
            destination = cls.source / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        write_json(cls.source / "docs/route_smoke_result.json",
                   dict(completed=True, failures=[], **{key: sha256(cls.source / path) for key, path in BASELINE_FILES.items()}))
        cfg = read_json(ROOT / "config/regularized_building.json")
        cfg["building_id"] = data["buildings"][0]["id"]
        cls.profile = Path(cls.temp.name) / "profile.json"
        write_json(cls.profile, cfg)
        cls.preview.mkdir()
        vertices, triangles, materials, report = build(data["buildings"][0], cfg)
        export(vertices, triangles, materials, cfg, cls.preview / "building.gltf")
        write_json(cls.preview / "mesh_geometry.json", {"vertices": vertices.tolist()})
        write_json(cls.preview / "building_preview.json", dict(
            **report, kind="SYNTHETIC_BUILDING_CANDIDATE_TEST_FIXTURE",
            building_id=cfg["building_id"], map_sha256=sha256(map_path),
            gltf_sha256=sha256(cls.preview / "building.gltf"),
            geometry_sha256=sha256(cls.preview / "mesh_geometry.json"),
            inferred=["Synthetic architectural details"], imagery_review={"source_type": "synthetic; no imagery"}))
        (cls.preview / "ATTRIBUTION.md").write_text("Synthetic test geometry; no OSM or imagery.", encoding="utf-8")

    def run_candidate(self, preview, output, acknowledge=False):
        return run(preview, output, acknowledge, source_root=self.source)

    def validate_candidate(self, preview):
        return validate_preview(preview, source_root=self.source)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def copy_preview(self, folder):
        preview = folder / "preview"
        preview.mkdir()
        for name in ("building_preview.json", "building.gltf", "mesh_geometry.json", "ATTRIBUTION.md"):
            shutil.copyfile(self.preview / name, preview / name)
        return preview

    def test_private_acknowledgement_required_before_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "candidate"
            with self.assertRaisesRegex(ValueError, "allow-private"):
                self.run_candidate(self.preview, output)
            self.assertFalse(output.exists())

    def test_candidate_preserves_baseline_assets_and_separate_fallback(self):
        before = {path: sha256(self.source / path) for path in BASELINE_FILES.values()}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "candidate"
            report = self.run_candidate(self.preview, output, True)
            for path, digest in report["copied_source_sha256"].items():
                self.assertEqual(sha256(output / path), digest)
            for key, path in BASELINE_FILES.items():
                self.assertEqual(sha256(output / path), report["baseline_source_hashes"][key])
            baseline_scene = self.source / "game/baseline.tscn"
            if not baseline_scene.is_file():
                baseline_scene = self.source / "game/main.tscn"
            self.assertEqual((output / "game/baseline.tscn").read_bytes(), baseline_scene.read_bytes())
            self.assertIn('path="res://candidate_world.gd"', (output / "game/main.tscn").read_text())
            self.assertEqual((output / "candidate/building.gltf").read_bytes(), (self.preview / "building.gltf").read_bytes())
            self.assertEqual((output / "candidate/ATTRIBUTION.md").read_bytes(), (self.preview / "ATTRIBUTION.md").read_bytes())
            self.assertTrue((output / "tests/godot_building_candidate_smoke.gd").is_file())
            self.assertFalse(report["active_source_modified"])
            self.assertFalse(report["active_scene_replacement_approved"])
            self.assertFalse(report["redistribution_approved"])
            self.assertFalse(list(output.rglob("*.png")))
        self.assertEqual(before, {path: sha256(self.source / path) for path in BASELINE_FILES.values()})

    def test_exact_placement_and_visual_selection(self):
        report, baseline, building, names, clearance = self.validate_candidate(self.preview)
        restored = np.asarray(report["base_footprint_local"])+report["source_center_xz"]
        np.testing.assert_allclose(restored, np.asarray(building["footprint"])[:, [0, 2]], atol=1e-6)
        self.assertEqual(len(names), len(building["footprint"]) + len(building["collision_triangles"]))
        self.assertEqual(len(set(names)), len(names))
        self.assertTrue(all(name.startswith("demo_building_concave_inferred_") for name in names))
        self.assertGreater(clearance, 2)

    def test_wrong_map_or_asset_hash_rejected_without_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            preview = self.copy_preview(folder)
            original = read_json(preview / "building_preview.json")
            for key in ("map_sha256", "gltf_sha256", "geometry_sha256"):
                report = copy.deepcopy(original)
                report[key] = "bad"
                write_json(preview / "building_preview.json", report)
                with self.assertRaisesRegex(ValueError, "different map|hash mismatch"):
                    self.run_candidate(preview, folder / "candidate", True)
                self.assertFalse((folder / "candidate").exists())

    def test_wrong_preview_translation_rejected_without_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            preview = self.copy_preview(folder)
            report = read_json(preview / "building_preview.json")
            report["source_center_xz"][0] += 1
            write_json(preview / "building_preview.json", report)
            with self.assertRaisesRegex(ValueError, "placement"):
                self.run_candidate(preview, folder / "candidate", True)
            self.assertFalse((folder / "candidate").exists())

    def test_visual_outlier_cannot_hide_behind_a_clearance_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            preview = self.copy_preview(folder)
            geometry = read_json(preview / "mesh_geometry.json")
            vertex = next(point for point in geometry["vertices"] if point[1] > 1)
            vertex[0] += 100
            write_json(preview / "mesh_geometry.json", geometry)
            report = read_json(preview / "building_preview.json")
            report["geometry_sha256"] = sha256(preview / "mesh_geometry.json")
            write_json(preview / "building_preview.json", report)
            with self.assertRaisesRegex(ValueError, "decorative envelope"):
                self.run_candidate(preview, folder / "candidate", True)
            self.assertFalse((folder / "candidate").exists())

    def test_existing_and_active_asset_directories_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "candidate"
            output.mkdir()
            note = output / "user_notes.txt"
            note.write_text("keep me", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "empty"):
                self.run_candidate(self.preview, output, True)
            self.assertEqual(note.read_text(), "keep me")
        for directory in ("game", "generated", "docs"):
            with self.assertRaisesRegex(ValueError, "active source"):
                run(self.preview, ROOT / directory / "should_not_be_created_by_candidate_test", True)

    def test_changed_baseline_is_not_silently_packaged(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source"
            for name in list(BASELINE_FILES.values())+["docs/route_smoke_result.json"]:
                (source / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.source / name, source / name)
            with (source / "game/car.gd").open("a", encoding="utf-8") as file:
                file.write("\n# Deliberate test-only baseline mismatch\n")
            with self.assertRaisesRegex(ValueError, "baseline changed"):
                run(self.preview, folder / "candidate", True, source_root=source)
            self.assertFalse((folder / "candidate").exists())

    def test_inspection_camera_is_not_inside_or_behind_opposite_building(self):
        map_data = read_json(self.source / "generated/map.json")
        report, baseline, building, names, clearance = self.validate_candidate(self.preview)
        camera = inspection_view(building, report["front_edge"], map_data)
        line = LineString([np.array(camera["position"])[[0, 2]], np.array(camera["target"])[[0, 2]]])
        for other in map_data["buildings"]:
            if other["id"] == building["id"]:
                continue
            self.assertFalse(Polygon(np.asarray(other["footprint"])[:, [0, 2]]).buffer(0.5).intersects(line))
        blocked = dict(buildings=[
            dict(id="target", footprint=[[0, 0, 0], [10, 0, 0], [10, 0, 10], [0, 0, 10]]),
            dict(id="blocker", footprint=[[-2, 0, -20], [12, 0, -20], [12, 0, -0.1], [-2, 0, -0.1]])])
        with self.assertRaisesRegex(ValueError, "No conservative"):
            inspection_view(blocked["buildings"][0], 0, blocked)


if __name__ == "__main__":
    unittest.main()

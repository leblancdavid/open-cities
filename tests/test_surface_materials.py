import copy
import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np
from PIL import Image

from tools.city_package import digest, validate
from tools.city_surface_materials import eligible, run
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.surface_materials import ASSETS, bake, catalog, validate_selection
from tools.visual_primitives import box_faces


class SurfaceLibraryTests(unittest.TestCase):
    def test_catalog_and_shipped_assets_are_complete_and_reproducible(self):
        data = catalog()
        self.assertEqual(len(data["materials"]), 45)
        hashes = set()
        manifest = read_json(ASSETS / "manifest.json")
        for name, spec in data["materials"].items():
            with Image.open(ASSETS / (name+".png")) as image:
                pixels = np.array(image)
            self.assertEqual(pixels.shape, (512, 512, 4))
            np.testing.assert_array_equal(pixels, bake(spec))
            self.assertGreater(pixels[:, :, 2].std(), 2)
            self.assertEqual(digest(ASSETS / (name+".png")), manifest["files"][name+".png"])
            settings = (ASSETS / (name+".png.import")).read_text(encoding="utf-8")
            self.assertIn("mipmaps/generate=true", settings)
            self.assertIn("process/fix_alpha_border=false", settings)
            hashes.add(hashlib.sha256(pixels.tobytes()).hexdigest())
        self.assertEqual(len(hashes), 45)
        self.assertEqual(data["capability"]["pipeline_status"], "available_new_templates")

    def test_periodic_edges_do_not_have_an_artificial_wrap_seam(self):
        for name, spec in catalog()["materials"].items():
            pixels = bake(spec).astype(float)
            # A boundary should behave like other adjacent samples, including
            # deliberate periodic mortar/board seams; not an unrelated edge.
            for axis in (0, 1):
                differences = np.abs(np.diff(pixels, axis=axis))
                seam = np.abs(np.take(pixels, 0, axis)-np.take(pixels, -1, axis))
                self.assertLess(seam.mean(), max(15, differences.mean()*5), name)

    def test_invalid_selection_is_rejected(self):
        good = {"wall": {"material": "stucco_fine", "strength": .75}}
        validate_selection(good)
        for value in (None, {}, {"": good["wall"]}, {"x": {"material": "../bad", "strength": 1}},
                      {"x": {"material": "stucco_fine", "strength": True}},
                      {"x": {"material": "stucco_fine", "strength": float("nan")}},
                      {"x": {"material": "stucco_fine", "strength": 0}}):
            with self.assertRaises(ValueError):
                validate_selection(value)

    def test_custom_materials_are_not_eligible(self):
        self.assertTrue(eligible({"name": "wall"}))
        for extra in ({"normalTexture": {}}, {"alphaMode": "BLEND"}, {"emissiveFactor": [1, 0, 0]},
                      {"pbrMetallicRoughness": {"baseColorTexture": {}}},
                      {"extensions": {"KHR_materials_unlit": {}}}):
            self.assertFalse(eligible(extra))


class SurfacePackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / "source"
        shutil.copytree(ROOT / "examples/demo_city", self.source)
        self.data = read_json(self.source / "city.json")
        geometry = [("wall_"+str(i), face, [.6, .5, .4], True)
                    for i, face in enumerate(box_faces([0, 2, 0], [4, 4, 7]))]
        export_gltf(geometry, self.source / "building.gltf", batch_prefixes={"wall_": "wall"})
        self.data["files"]["building.gltf"] = digest(self.source / "building.gltf")
        self.entry = dict(building_id="fixture/stable-a", scene="building.gltf",
                          attribution=self.data["attribution"], original_visual_names=["fixture_a"], translation=[0, 0, 0])
        self.data["visual_overrides"] = [self.entry]
        self.save()
        self.plan = dict(schema_version=1, selections=[dict(building_id="fixture/stable-a",
                         material_name="wall", material="stucco_fine", strength=.75,
                         basis="inferred", approved=True)])
        self.output = self.folder / "candidate"

    def save(self):
        write_json(self.source / "city.json", self.data)

    def apply(self, output=None):
        path = self.folder / "plan.json"
        write_json(path, self.plan)
        return run(self.source / "city.json", path, output or self.output)

    def test_new_package_preserves_every_inherited_byte_and_annotation(self):
        before = digest(self.source / "city.json")
        report = self.apply()
        after = validate(self.output / "city.json")
        for relative, sha in self.data["files"].items():
            self.assertEqual(digest(self.output / relative), sha)
        self.assertEqual(digest(self.source / "city.json"), before)
        entry = copy.deepcopy(after["visual_overrides"][0])
        self.assertEqual(entry.pop("surface_materials"), {"wall": {"material": "stucco_fine", "strength": .75}})
        self.assertEqual(entry, self.entry)
        self.assertFalse(report["geometry_changed"])
        self.assertFalse(report["network_used"])

    def test_feature_order_and_expansion_do_not_change_selection(self):
        self.apply()
        first = validate(self.output / "city.json")["visual_overrides"][0]["surface_materials"]
        other = copy.deepcopy(self.entry)
        # A second geometry shape, rotated relative to the first, must not
        # change an inherited material choice or inherit that choice itself.
        geometry = []
        angle = .6
        rotation = np.array([[np.cos(angle), 0, np.sin(angle)], [0, 1, 0],
                             [-np.sin(angle), 0, np.cos(angle)]])
        for i, face in enumerate(box_faces([0, 3, 0], [9, 6, 3])):
            geometry.append(("wall_"+str(i), (np.asarray(face) @ rotation.T).tolist(), [.4, .5, .6], True))
        export_gltf(geometry, self.source / "expanded.gltf", batch_prefixes={"wall_": "wall"})
        self.data["files"]["expanded.gltf"] = digest(self.source / "expanded.gltf")
        other.update(building_id="fixture/new-b", scene="expanded.gltf",
                     original_visual_names=["fixture_b"], translation=[20, 0, 10])
        self.data["visual_overrides"].insert(0, other)
        self.save()
        self.apply(self.folder / "expanded")
        after = validate(self.folder / "expanded/city.json")
        self.assertNotIn("surface_materials", after["visual_overrides"][0])
        self.assertEqual(after["visual_overrides"][1]["surface_materials"], first)

    def test_unapproved_missing_duplicate_and_unknown_choices_fail_before_output(self):
        original = copy.deepcopy(self.plan)
        for change in ({"approved": False}, {"building_id": "missing"}, {"material_name": "missing"},
                       {"material": "missing"}, {"basis": "streetview_guess"}):
            self.plan = copy.deepcopy(original)
            self.plan["selections"][0].update(change)
            with self.assertRaises(ValueError):
                self.apply()
            self.assertFalse(self.output.exists())
        self.plan = copy.deepcopy(original)
        self.plan["selections"] *= 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.apply()

    def test_existing_textures_glazing_and_surface_details_are_protected(self):
        self.entry["glazing_materials"] = ["wall"]
        self.save()
        with self.assertRaisesRegex(ValueError, "protected"):
            self.apply()
        self.entry.pop("glazing_materials")
        self.entry["surface_materials"] = {"wall": {"material": "concrete_cast", "strength": .5}}
        self.save()
        with self.assertRaisesRegex(ValueError, "protected"):
            self.apply()
        self.entry.pop("surface_materials")
        gltf = read_json(self.source / "building.gltf")
        gltf["materials"][0]["normalTexture"] = {"index": 0}
        write_json(self.source / "building.gltf", gltf)
        self.data["files"]["building.gltf"] = digest(self.source / "building.gltf")
        self.save()
        with self.assertRaisesRegex(ValueError, "protected"):
            self.apply()

    def test_imagery_evidence_requires_explicit_permission_and_review(self):
        row = self.plan["selections"][0]
        row["basis"] = "imagery_review"
        with self.assertRaisesRegex(ValueError, "Imagery review"):
            self.apply()
        row["evidence"] = dict(source="permissioned-local-image-1", license="CC0", reviewer="fixture",
                               surface="visible front facade only", confidence=.8, permission_to_process=True)
        report = self.apply()
        self.assertFalse(report["imagery_processed"])
        self.assertEqual(report["selected"][0]["evidence"], row["evidence"])

    def test_outputs_and_nested_paths_are_never_overwritten(self):
        self.apply()
        before = digest(self.output / "city.json")
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            self.apply()
        self.assertEqual(digest(self.output / "city.json"), before)
        with self.assertRaisesRegex(ValueError, "separate"):
            self.apply(self.source / "nested")


if __name__ == "__main__":
    unittest.main()

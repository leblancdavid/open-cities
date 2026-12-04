import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.city_package import digest, validate
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit, build, classify_material, legacy_roles, policy, rebase_scene_paths, validate_report
from tools.surface_materials import ASSETS, STANDARD_TEXTURES
from tools.visual_primitives import box_faces


class SceneryMaterialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / "source"
        shutil.copytree(ROOT / "examples/demo_city", self.source)
        self.data = read_json(self.source / "city.json")
        self.add_layer("kit.gltf", ["Furniture_wood", "Vegetation_bark", "StreetLife_paper",
                                    "Wayfinding_letter", "Unregistered_new_prop"])
        write_json(self.source / "city.json", self.data)

    def add_layer(self, relative, roles):
        geometry = []
        for i, role in enumerate(roles):
            geometry.extend((role+"_"+str(j), face, [.4, .5, .6], True)
                            for j, face in enumerate(box_faces([i*3, 1, 0], [2, 2, 2])))
        export_gltf(geometry, self.source / relative,
                    batch_prefixes={role+"_": role for role in roles})
        self.data["files"][relative] = digest(self.source / relative)
        self.data.setdefault("visual_layers", []).append(dict(scene=relative, attribution=self.data["attribution"]))

    def test_semantic_kit_roles_are_material_specific_and_unknown_roles_are_reviews(self):
        report = audit(self.source / "city.json")
        rows = {r["material_name"]: r for r in report["assignments"] if r["scene"] == "kit.gltf"}
        self.assertEqual(rows["Furniture_wood"]["selection"]["material"], "wood_weathered")
        self.assertEqual(rows["Vegetation_bark"]["selection"]["material"], "bark_ridged")
        self.assertEqual(rows["StreetLife_paper"]["selection"]["material"], "paper_fiber")
        self.assertNotIn("Wayfinding_letter", rows)
        self.assertNotIn("Unregistered_new_prop", rows)
        self.assertTrue(any(r["material_name"] == "Unregistered_new_prop" and r["status"] == "review_required"
                            for r in report["coverage"]))

    def test_all_inherited_files_and_visual_records_remain_byte_identical(self):
        output = self.folder / "finished"
        before = digest(self.source / "city.json")
        build(self.source / "city.json", output)
        after = validate(output / "city.json")
        for relative, sha in self.data["files"].items():
            self.assertEqual(digest(output / relative), sha)
        self.assertEqual(after["visual_layers"], self.data["visual_layers"])
        self.assertEqual(after["visual_overrides"], self.data["visual_overrides"])
        self.assertEqual(digest(self.source / "city.json"), before)

    def test_expansion_and_layer_reorder_preserve_existing_assignments(self):
        first = self.folder / "first"
        build(self.source / "city.json", first)
        data = validate(first / "city.json")
        old = read_json(first / data["scenery_finish"])
        # Add a separately shaped/scaled fixture, without reusing old list indices.
        geometry = [("Furniture_metal_"+str(i), face, [.3, .4, .4], True)
                    for i, face in enumerate(box_faces([9, 3, 2], [1, 6, 4]))]
        export_gltf(geometry, first / "expanded.gltf", batch_prefixes={"Furniture_metal_": "Furniture_metal"})
        data["files"]["expanded.gltf"] = digest(first / "expanded.gltf")
        data["visual_layers"].reverse()
        data["visual_layers"].insert(0, dict(scene="expanded.gltf", attribution=data["attribution"]))
        write_json(first / "city.json", data)
        next_report = audit(first / "city.json")
        for row in old["assignments"]:
            self.assertIn(row, next_report["assignments"])
        self.assertTrue(any(r["scene"] == "expanded.gltf" for r in next_report["assignments"]))

    def test_authored_textures_are_not_replaced(self):
        gltf = read_json(self.source / "kit.gltf")
        gltf["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
        write_json(self.source / "kit.gltf", gltf)
        self.data["files"]["kit.gltf"] = digest(self.source / "kit.gltf")
        write_json(self.source / "city.json", self.data)
        report = audit(self.source / "city.json")
        self.assertFalse(any(r["material_name"] == "Furniture_wood" for r in report["assignments"]))
        self.assertTrue(any(r["material_name"] == "Furniture_wood" and r["status"] == "preserved_authored_material"
                            for r in report["coverage"]))

    def test_inherited_building_override_requires_explicit_retrofit(self):
        self.data["visual_overrides"] = [dict(scene="kit.gltf", attribution=self.data["attribution"],
            building_id="fixture/reviewed", original_visual_names=["fixture"], translation=[0, 0, 0])]
        self.data["visual_layers"] = []
        write_json(self.source / "city.json", self.data)
        inherited = set(self.data["files"])
        safe = audit(self.source / "city.json", inherited_scenes=inherited)
        self.assertFalse(any(r["scope"] == "override" for r in safe["assignments"]))
        approved = audit(self.source / "city.json", retrofit=True, inherited_scenes=inherited)
        self.assertTrue(any(r["scope"] == "override" for r in approved["assignments"]))

    def test_legacy_vehicle_role_contract_and_semantic_metadata_do_not_use_rgb_guessing(self):
        cfg = policy()
        legacy = legacy_roles(cfg)
        self.assertEqual(classify_material("", {"pbrMetallicRoughness": {"roughnessFactor": .95}},
                                          "ParkedCars_05", cfg, legacy)[0], "rubber_fine")
        self.assertEqual(classify_material("", {"pbrMetallicRoughness": {"roughnessFactor": .95}},
                                          "UnknownObject", cfg, legacy)[1], "unknown_role_requires_review")
        self.assertEqual(classify_material("arbitrary", {"extras": {"surface_roles": ["shade"]}},
                                          "anything", cfg, legacy)[0], "fabric_canvas")

    def test_report_rejects_unsafe_targets_duplicates_and_unknown_materials(self):
        good = audit(self.source / "city.json")
        for key, value in (("scene", "../outside.gltf"), ("scope", "runtime_script"), ("surface", True),
                           ("mode", "exec"), ("selection", {"material": "unknown", "strength": .5})):
            bad = copy.deepcopy(good)
            bad["assignments"][0][key] = value
            with self.assertRaises(ValueError):
                validate_report(bad, self.data)
        bad = copy.deepcopy(good)
        bad["assignments"].append(copy.deepcopy(bad["assignments"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_report(bad, self.data)

    def test_output_is_never_overwritten(self):
        output = self.folder / "finished"
        build(self.source / "city.json", output)
        with self.assertRaisesRegex(ValueError, "new and separate"):
            build(self.source / "city.json", output)
        with self.assertRaisesRegex(ValueError, "new and separate"):
            build(self.source / "city.json", self.source / "nested")

    def test_controller_standard_maps_are_baked_and_mipmapped(self):
        for name in STANDARD_TEXTURES:
            for suffix in ("color", "normal"):
                self.assertTrue((ASSETS / (name+"_"+suffix+".png")).is_file())
                settings = (ASSETS / (name+"_"+suffix+".png.import")).read_text()
                self.assertIn("mipmaps/generate=true", settings)

    def test_scene_relocation_retains_material_choices_and_archives_original_report(self):
        output = self.folder / "relocated"
        build(self.source / "city.json", output)
        original = validate(output / "city.json")
        report_hash = digest(output / original["scenery_finish"])
        result = copy.deepcopy(original)
        result["scene"] = "relocated/base.gltf"
        result["visual_layers"][0]["scene"] = "relocated/kit.gltf"
        rebase_scene_paths(output, original, result, "relocated/finish.json")
        report = read_json(output / result["scenery_finish"])
        self.assertEqual(digest(output / original["scenery_finish"]), report_hash)
        for row in report["assignments"]:
            self.assertEqual(row["scene"], "relocated/base.gltf" if row["scope"] == "base" else "relocated/kit.gltf")
        self.assertTrue(report["scene_paths_rebased"])

    def test_external_asset_is_not_classified_by_coincidental_kit_role_name(self):
        gltf = read_json(self.source / "kit.gltf")
        gltf["asset"]["generator"] = "Third party authored asset"
        write_json(self.source / "kit.gltf", gltf)
        self.data["files"]["kit.gltf"] = digest(self.source / "kit.gltf")
        write_json(self.source / "city.json", self.data)
        report = audit(self.source / "city.json")
        self.assertFalse(any(r["scene"] == "kit.gltf" for r in report["assignments"]))

    def test_glazed_door_uses_optical_detail_not_opaque_door_paint(self):
        self.add_layer("door.gltf", ["door"])
        write_json(self.source / "presentation.json", dict(schema_version=1,
            architectural_glazing=read_json(ROOT / "config/architectural_glazing.json")["render"]))
        self.data["presentation"] = "presentation.json"
        self.data["files"]["presentation.json"] = digest(self.source / "presentation.json")
        self.data["visual_overrides"] = [dict(scene="door.gltf", attribution=self.data["attribution"],
            building_id="fixture/glass-door", original_visual_names=["fixture"], translation=[0, 0, 0],
            glazing_materials=["door"])]
        self.data["visual_layers"] = self.data["visual_layers"][:1]
        write_json(self.source / "city.json", self.data)
        report = audit(self.source / "city.json", retrofit=True)
        row = next(r for r in report["assignments"] if r["scope"] == "override")
        self.assertEqual(row["mode"], "special")
        self.assertEqual(row["selection"]["material"], "glass_clean")

    def test_changed_inherited_material_definition_is_reported_not_reshuffled(self):
        output = self.folder / "pinned"
        build(self.source / "city.json", output)
        data = validate(output / "city.json")
        before = read_json(output / data["scenery_finish"])
        with patch("tools.scenery_materials.signature", return_value="changed"):
            later = audit(output / "city.json")
        self.assertEqual(later["assignments"], before["assignments"])
        self.assertTrue(any(r["status"] == "review_required" and "definition changed" in r.get("reason", "")
                            for r in later["coverage"]))


if __name__ == "__main__":
    unittest.main()

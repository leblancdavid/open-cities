import copy
from pathlib import Path
import tempfile
import unittest

from tools.city_design import run as design_city
from tools.city_finish import run as finish_city
from tools.city_glazing import run
from tools.city_package import digest, material_names, validate, validate_glazing, validate_presentation
from tools.reconstruct import ROOT, read_json, write_json


class GlazingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        plan = read_json(ROOT / "examples/civic_parking_plan.json")
        plan["streets"] = read_json(ROOT / "examples/design_plan.json")["streets"]
        write_json(cls.folder / "plan.json", plan)
        design_city(ROOT / "examples/demo_city/city.json", cls.folder / "plan.json", cls.folder / "designed", True)
        cls.source = cls.folder / "finished"
        finish_city(cls.folder / "designed/city.json", cls.source, acknowledge=True)
        cls.before = validate(cls.source / "city.json")
        cls.output = cls.folder / "glazing"
        cls.report = run(cls.source / "city.json", cls.output)
        cls.result = validate(cls.output / "city.json")
        cls.profile = read_json(ROOT / "config/architectural_glazing.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_all_inherited_assets_stay_byte_identical(self):
        for path, sha in self.before["files"].items():
            self.assertEqual(digest(self.source / path), sha)
            self.assertEqual(digest(self.output / path), sha)
        self.assertFalse(self.report["geometry_changed"])
        self.assertFalse(self.report["collision_changed"])
        self.assertFalse(self.report["network_used"])
        self.assertFalse(self.report["imagery_used"])
        self.assertEqual(self.before["visual_layers"], self.result["visual_layers"])

    def test_opaque_parking_bays_are_not_treated_as_glass(self):
        self.assertEqual(len(self.report["selected"]), 1)
        self.assertEqual(self.report["selected"][0]["building_id"], "demo/building/concave")
        self.assertEqual(self.report["skipped"], [dict(building_id="demo/building/north", program="parking")])
        self.assertEqual(self.report["surface_count"], 2)
        parking = next(e for e in self.result["visual_overrides"] if e.get("building_id") == "demo/building/north")
        self.assertNotIn("glazing_materials", parking)
        for entry in self.result["visual_overrides"]:
            if "building_id" not in entry:
                self.assertNotIn("glazing_materials", entry)

    def test_only_named_material_annotations_change_on_visual_overrides(self):
        for before, after in zip(self.before["visual_overrides"], self.result["visual_overrides"]):
            after = copy.deepcopy(after)
            after.pop("glazing_materials", None)
            self.assertEqual(before, after)

    def test_lighting_road_materials_and_existing_profile_settings_are_preserved(self):
        old = read_json(self.source / self.before["presentation"])
        new = read_json(self.output / self.result["presentation"])
        for key, value in old.items():
            self.assertEqual(new[key], value)
        self.assertEqual(new["architectural_glazing"], self.profile["render"])
        self.assertEqual(new["architectural_glazing"]["interior_band_strength"], 0)
        self.assertIn("glazing/report.json", self.result["files"])

    def test_legacy_profiles_still_validate_without_glazing(self):
        old = read_json(ROOT / "config/city_finish.json")
        self.assertNotIn("architectural_glazing", old)
        validate_presentation(old)
        old["architectural_glazing"] = self.profile["render"]
        validate_presentation(old)

    def test_invalid_render_settings_are_rejected(self):
        for key, value in (("roughness", 0), ("specular", True), ("reflection_strength", 1),
                           ("band_spacing_m", float("nan")), ("sky_color", [1, 2, 3]),
                           ("ground_color", [False, 0, 0]), ("interior_band_strength", -0.1)):
            profile = copy.deepcopy(self.profile["render"])
            profile[key] = value
            with self.assertRaises(ValueError):
                validate_glazing(profile)
        for change in ("remove", "add"):
            profile = copy.deepcopy(self.profile["render"])
            if change == "remove":
                profile.pop("roughness")
            else:
                profile["custom_shader"] = "untrusted.gdshader"
            with self.assertRaises(ValueError):
                validate_glazing(profile)

    def test_material_selection_is_bounded_and_duplicate_free(self):
        for value in (None, [], [""], ["window", "window"], [True], ["x"*65], list(map(str, range(9)))):
            self.assertFalse(material_names(value))
        self.assertTrue(material_names(["window", "door"]))
        self.assertTrue(material_names(["CustomWindowMaterial"]))
        data = copy.deepcopy(self.result)
        data["visual_overrides"][0]["glazing_materials"] = ["window", "window"]
        write_json(self.output / "invalid.json", data)
        with self.assertRaisesRegex(ValueError, "glazing material"):
            validate(self.output / "invalid.json")

    def test_existing_outputs_and_repeat_passes_are_rejected(self):
        before = digest(self.output / "city.json")
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source / "city.json", self.output)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output / "city.json", self.folder / "double")
        self.assertEqual(digest(self.output / "city.json"), before)
        self.assertFalse((self.folder / "double").exists())

    def test_later_buildings_inherit_glazing_without_changing_existing_overrides(self):
        # Leave the demo's concave building free for a later architecture pass.
        plan = read_json(ROOT / "examples/design_plan.json")
        plan["buildings"] = [{"building_id": "demo/building/north", "style": "framed_office"}]
        write_json(self.folder / "later_source_plan.json", plan)
        source = self.folder / "later_designed"
        design_city(ROOT / "examples/demo_city/city.json", self.folder / "later_source_plan.json", source, True)
        finished = self.folder / "later_finished"
        finish_city(source / "city.json", finished, acknowledge=True)
        glazed = self.folder / "later_glazed"
        run(finished / "city.json", glazed)
        before = validate(glazed / "city.json")
        for style, expected in (("warm_residential", ["window", "door"]), ("parking_concrete", None)):
            plan = {"schema_version": 1, "buildings": [
                {"building_id": "demo/building/concave", "style": style}]}
            write_json(self.folder / "later_plan.json", plan)
            output = self.folder / ("later_"+style)
            design_city(glazed / "city.json", self.folder / "later_plan.json", output, True)
            after = validate(output / "city.json")
            self.assertEqual(after["visual_overrides"][:-1], before["visual_overrides"])
            self.assertEqual(after["visual_overrides"][-1].get("glazing_materials"), expected)
            self.assertEqual(after["presentation"], before["presentation"])

    def test_missing_targets_fail_before_creating_an_output(self):
        profile = copy.deepcopy(self.profile)
        profile["material_names"] = ["missing"]
        write_json(self.folder / "missing_profile.json", profile)
        with self.assertRaisesRegex(ValueError, "No eligible"):
            run(self.source / "city.json", self.folder / "missing", self.folder / "missing_profile.json")
        self.assertFalse((self.folder / "missing").exists())


if __name__ == "__main__":
    unittest.main()

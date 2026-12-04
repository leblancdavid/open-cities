import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.city_package import build as package_city, digest, validate
from tools.city_pipeline import build, profile
from tools.city_surface_materials import run as apply_surfaces
from tools.map_layout import run as layout_city
from tools.reconstruct import ROOT, read_json, write_json
from tools.surface_policy import automatic_plan, existing_template_plan, policy, resolve, signatures


class SurfacePipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.source = cls.make_city(cls.folder / "source")
        cls.config = profile()
        cls.config["stages"] = {key: key == "surface_materials" for key in cls.config["stages"]}
        cls.profile_path = cls.folder / "profile.json"
        write_json(cls.profile_path, cls.config)
        cls.first = cls.folder / "first"
        build(cls.source, cls.first, cls.profile_path)
        cls.city = validate(cls.first / "city.json")
        cls.report = read_json(cls.first / cls.city["pipeline"])
        cls.state = cls.first / cls.report["choices"]
        cls.choices = read_json(cls.state)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def make_city(cls, folder, expand=False):
        layout = read_json(ROOT / "examples/template_city/layout.geojson")
        if expand:
            layout["features"].reverse()
            layout["features"].append(dict(type="Feature", id="fixture/added-house",
                properties={"building": "house", "height": "4.5", "building:levels": "1"},
                geometry=dict(type="Polygon", coordinates=[[[.0005, .0005], [.00063, .0005],
                    [.00063, .00058], [.0005, .00058], [.0005, .0005]]])))
        write_json(folder / "layout.geojson", layout)
        layout_city(folder / "layout.geojson", ROOT / "examples/template_city/source_manifest.json",
                    folder / "layout", read_json(ROOT / "config/map.json"))
        package_city(folder / "layout", folder / "city", "surface_fixture", "Synthetic surface city")
        return folder / "city/city.json"

    def test_enabled_by_default_and_records_real_template_assignments(self):
        self.assertTrue(profile()["stages"]["surface_materials"])
        self.assertTrue(any(s["stage"] == "surface_materials" and s["status"] == "applied"
                            for s in self.report["stages"]))
        self.assertEqual(len(self.city["visual_overrides"]), 4)
        for entry in self.city["visual_overrides"]:
            self.assertEqual(set(entry["surface_materials"]), {"wall", "roof", "plinth"})
            row = next(r for r in self.choices["buildings"] if r["id"] == entry["building_id"])
            self.assertEqual(row["surface_materials"], entry["surface_materials"])
            self.assertEqual(row["surface_material_signatures"], signatures(entry["surface_materials"]))
        for relative, sha in validate(self.source)["files"].items():
            self.assertEqual(digest(self.first / relative), sha)

    def test_expansion_reorders_features_and_adds_different_shape_without_reshuffling(self):
        source = self.make_city(self.folder / "expanded", expand=True)
        config = copy.deepcopy(self.config)
        changed_policy = policy()
        # A future policy may add candidates, but old pinned choices still win.
        for recipe in changed_policy["lowrise"].values():
            if "plaster_brushed" not in recipe["wall"]["materials"]:
                recipe["wall"]["materials"].append("plaster_brushed")
        config["surface_material_policy"] = changed_policy
        path = self.folder / "expanded_profile.json"
        write_json(path, config)
        output = self.folder / "expanded_result"
        build(source, output, path, state_path=self.state)
        after = validate(output / "city.json")
        before = {e["building_id"]: e["surface_materials"] for e in self.city["visual_overrides"]}
        for entry in after["visual_overrides"]:
            if entry["building_id"] in before:
                self.assertEqual(entry["surface_materials"], before[entry["building_id"]])
        added = next(e for e in after["visual_overrides"] if e["building_id"] == "fixture/added-house")
        self.assertEqual(set(added["surface_materials"]), {"wall", "roof", "plinth"})

    def test_inherited_overrides_and_disabled_stage_are_protected(self):
        output = self.folder / "inherited"
        report = build(self.first / "city.json", output, self.profile_path)
        after = validate(output / "city.json")
        self.assertEqual(after["visual_overrides"], self.city["visual_overrides"])
        self.assertTrue(any(s["stage"] == "surface_materials" and s["status"] == "preserved"
                            for s in report["stages"]))
        for relative, sha in self.city["files"].items():
            self.assertEqual(digest(output / relative), sha)
        config = copy.deepcopy(self.config)
        config["stages"]["surface_materials"] = False
        path = self.folder / "disabled_profile.json"
        write_json(path, config)
        output = self.folder / "disabled"
        build(self.source, output, path)
        self.assertTrue(all("surface_materials" not in e for e in validate(output / "city.json")["visual_overrides"]))

    def test_unknown_style_and_changed_definition_are_actionable_reviews(self):
        with self.assertRaisesRegex(ValueError, "No surface recipe"):
            resolve("fixture/a", {"generator": "regularized", "style": "unknown"}, "seed")
        prior = {"wall": {"material": "stucco_fine", "strength": .7}}
        with self.assertRaisesRegex(ValueError, "signature is missing"):
            resolve("fixture/a", {}, "seed", prior)
        with patch("tools.surface_policy.signature", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "definition changed"):
                resolve("fixture/a", {}, "seed", prior, {"wall": "old"})
        templates = {e["building_id"]: {"generator": "regularized", "style": "unknown"}
                     for e in self.city["visual_overrides"]}
        # Existing annotations win even when the policy no longer recognizes a style.
        plan, reviews, preserved = automatic_plan(self.first / "city.json", templates, "seed")
        self.assertFalse(plan["selections"])
        self.assertFalse(reviews)
        self.assertEqual(len(preserved), 4)

    def test_changed_pinned_definition_is_reported_not_silently_reselected(self):
        with patch("tools.surface_policy.signature", return_value="changed"):
            output = self.folder / "changed_definition"
            report = build(self.source, output, self.profile_path, state_path=self.state)
        self.assertTrue(any(s["stage"] == "surface_materials" and s["status"] == "review_required"
                            and "definition changed" in s["reason"] for s in report["stages"]))
        self.assertTrue(all("surface_materials" not in e for e in validate(output / "city.json")["visual_overrides"]))

    def test_explicit_retrofit_updates_expansion_state_without_altering_prior_reports(self):
        # Add one previously unassigned role, representing a reviewed retrofit.
        name = next(e["building_id"] for e in self.city["visual_overrides"])
        plan = self.folder / "retrofit_plan.json"
        write_json(plan, dict(schema_version=1, selections=[dict(building_id=name, material_name="trim",
            material="plaster_smooth", strength=.4, approved=True, basis="inferred")]))
        output = self.folder / "retrofit"
        apply_surfaces(self.first / "city.json", plan, output)
        after = validate(output / "city.json")
        report = read_json(output / after["pipeline"])
        state = read_json(output / report["choices"])
        row = next(r for r in state["buildings"] if r["id"] == name)
        self.assertEqual(row["surface_materials"]["trim"]["material"], "plaster_smooth")
        for relative, sha in self.city["files"].items():
            self.assertEqual(digest(output / relative), sha)
        rebuilt = self.folder / "retrofit_rebuilt"
        build(self.source, rebuilt, self.profile_path, state_path=output / report["choices"])
        restored = next(e for e in validate(rebuilt / "city.json")["visual_overrides"] if e["building_id"] == name)
        self.assertEqual(restored["surface_materials"], row["surface_materials"])

    def test_explicit_retrofit_proposal_skips_bespoke_overrides_and_binds_source(self):
        config = copy.deepcopy(self.config)
        config["stages"]["surface_materials"] = False
        path = self.folder / "retrofit_source_profile.json"
        write_json(path, config)
        source = self.folder / "retrofit_source"
        build(self.source, source, path)
        proposal = existing_template_plan(source / "city.json", self.config["seed"])
        self.assertEqual(len(proposal["selections"]), 12)
        self.assertEqual(proposal["source_city_sha256"], digest(source / "city.json"))
        # An override cannot become eligible just because its material is called wall.
        data = validate(source / "city.json")
        entry = copy.deepcopy(data["visual_overrides"][0])
        entry.update(building_id="fixture/bespoke", original_visual_names=["bespoke"],
                     scene=data["scene"])
        data["visual_overrides"].append(entry)
        write_json(source / "city.json", data)
        later = existing_template_plan(source / "city.json", self.config["seed"])
        self.assertTrue(any(r["building_id"] == "fixture/bespoke" for r in later["skipped"]))
        write_json(self.folder / "stale_retrofit_plan.json", proposal)
        with self.assertRaisesRegex(ValueError, "source changed"):
            apply_surfaces(source / "city.json", self.folder / "stale_retrofit_plan.json", self.folder / "stale_output")


if __name__ == "__main__":
    unittest.main()

import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.city_package import build as package_city, digest, validate
from tools.city_pipeline import build, plan, profile, prop_catalog
from tools.map_layout import run as layout_city
from tools.reconstruct import ROOT, read_json, write_json
from tools.city_design import run as design_city


class CityPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.source = cls.make_city(cls.folder / "source")
        cls.cfg = profile()
        cls.cfg["stages"] = {key: False for key in cls.cfg["stages"]}
        cls.arch_profile = cls.folder / "architecture_only.json"
        write_json(cls.arch_profile, cls.cfg)
        cls.first = plan(cls.source, cls.arch_profile)

    @classmethod
    def make_city(cls, folder, modify=None):
        folder.mkdir()
        layout = read_json(ROOT / "examples/template_city/layout.geojson")
        if modify:
            modify(layout)
        write_json(folder / "layout.geojson", layout)
        layout_city(folder / "layout.geojson", ROOT / "examples/template_city/source_manifest.json",
                    folder / "layout", read_json(ROOT / "config/map.json"))
        package_city(folder / "layout", folder / "city", "template_fixture", "Synthetic template city")
        return folder / "city/city.json"

    def test_scenery_batch_continues_verified_storefronts_without_finished_streets(self):
        def shops(layout):
            for feature in layout["features"]:
                if feature["id"] in ("fixture/house", "fixture/fuel"):
                    feature["properties"] = {"building": "retail", "shop": "convenience",
                                             "height": "4.2", "building:levels": "1"}
            layout["features"].reverse()

        source = self.make_city(self.folder / "batch_shops", shops)
        templated = self.folder / "templated_batch_shops"
        build(source, templated, self.arch_profile)
        source = templated / "city.json"
        city = validate(source)
        bad_shop = next(e for e in city["visual_overrides"] if e.get("building_id") == "fixture/fuel")
        relative = (Path(bad_shop["scene"]).parent / "design.json").as_posix()
        design = read_json(templated / relative)
        design["openings"][0]["width_m"] += .2
        write_json(templated / relative, design)
        city["files"][relative] = digest(templated / relative)
        write_json(source, city)
        first = self.folder / "first_batch_shops"
        with patch("tools.city_street_life.MAX_DISPLAY_BUILDINGS", 1):
            build(source, first, scenery_batch=True)
        start_path = first / "city.json"
        start = validate(start_path)
        old = read_json(start_path.parent / start["street_life"])
        self.assertEqual(old["added_buildings"], 1)
        self.assertGreater(old["deferred_count"], 0)
        self.assertEqual(old["details"], [])

        second = self.folder / "continued_batch_shops"
        build(start_path, second, scenery_batch=True)
        end = validate(second / "city.json")
        report = read_json(second / end["street_life"])
        self.assertGreater(report["added_buildings"], 0)
        self.assertTrue(any(row["building_id"] == "fixture/fuel" and "openings" in row["reason"]
                            for row in report["skipped"]))
        self.assertEqual(report["displays"][:report["retained_displays"]], old["displays"])
        self.assertTrue(start["files"].items() <= end["files"].items())
        self.assertEqual(start["map"], end["map"])
        self.assertEqual(report["details"], [])

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_supported_types_and_actionable_unsupported_cases(self):
        rows = {r["id"]: r for r in self.first["buildings"]}
        for key in ("house", "shop", "apartments", "condos"):
            self.assertEqual(rows["fixture/"+key]["status"], "ready")
        self.assertEqual(rows["fixture/house"]["template"]["roof"], "gable")
        self.assertEqual(rows["fixture/shop"]["template"]["generator"], "lowrise")
        for key in ("fuel", "mall"):
            self.assertEqual(rows["fixture/"+key]["status"], "review_required")
            self.assertTrue(rows["fixture/"+key]["reason"])
        self.assertNotIn("fixture/canopy", rows)
        omission = next(row for row in self.first["source_import_skips"] if row["id"] == "fixture/canopy")
        self.assertEqual(omission["capability"], "mapped_open_structure_geometry_v1")
        self.assertTrue(omission["required_action"])
        self.assertFalse(self.first["network_used"])

    def test_mapped_hipped_roof_selects_shared_hip_template(self):
        def hip(layout):
            next(f for f in layout["features"] if f["id"] == "fixture/house")["properties"]["roof:shape"] = "hipped"
        with tempfile.TemporaryDirectory() as temp:
            source = self.make_city(Path(temp) / "hipped", hip)
            choices = plan(source, self.arch_profile)
        house = next(r for r in choices["buildings"] if r["id"] == "fixture/house")
        self.assertEqual(house["status"], "ready")
        self.assertEqual(house["template"]["roof"], "hip")
        self.assertEqual(house["observed_roof_shape"], "hipped")

    def test_expansion_and_feature_order_preserve_cached_choices(self):
        state = self.folder / "expansion_state.json"
        first = copy.deepcopy(self.first)
        for row in first["buildings"]:
            if row["status"] == "ready":
                row["applied"] = True
        write_json(state, first)
        def expand(layout):
            layout["features"].reverse()
            layout["features"].append(dict(type="Feature", id="fixture/new_house",
                properties={"building": "house", "height": "4.5", "building:levels": "1"},
                geometry=dict(type="Polygon", coordinates=[[[.0005,.0005],[.00062,.0005],
                    [.00062,.00059],[.0005,.00059],[.0005,.0005]]])))
        with tempfile.TemporaryDirectory() as temp:
            expanded = self.make_city(Path(temp) / "expanded", expand)
            later = plan(expanded, self.arch_profile, state_path=state)
        prior = {r["id"]: r for r in first["buildings"]}
        after = {r["id"]: r for r in later["buildings"]}
        self.assertEqual(after["fixture/new_house"]["status"], "ready")
        for key, row in prior.items():
            if row["status"] == "ready":
                self.assertEqual(after[key]["variant"], row["variant"])
                self.assertEqual(after[key]["front_edge"], row["front_edge"])
                self.assertEqual(after[key]["choice_basis"], "previous_state")

    def test_added_registry_variants_do_not_reshuffle_previous_choices(self):
        state = self.folder / "registry_state.json"
        write_json(state, self.first)
        catalog = copy.deepcopy(self.first["registry"])
        catalog["archetypes"]["apartments"]["variants"].append(
            dict(id="new_apartment_variant", generator="regularized", style="olive_residential"))
        path = self.folder / "new_registry.json"
        write_json(path, catalog)
        later = plan(self.source, self.arch_profile, path, state)
        first = {r["id"]: r for r in self.first["buildings"]}
        for row in later["buildings"]:
            if row["status"] == "ready":
                self.assertEqual(row["variant"], first[row["id"]]["variant"])

    def test_changed_palette_requires_explicit_variant_approval(self):
        from tools.building_templates import lowrise_profiles
        state = self.folder / "palette_state.json"
        write_json(state, self.first)
        palettes = lowrise_profiles()
        palettes["palettes"]["warm_residential"]["wall"] = [.2, .3, .4]
        with patch("tools.building_templates.lowrise_profiles", return_value=palettes):
            later = plan(self.source, self.arch_profile, state_path=state)
            house = next(r for r in later["buildings"] if r["id"] == "fixture/house")
            self.assertEqual(house["status"], "review_required")
            self.assertIn("definition changed", house["reason"])
            approval = self.folder / "palette_approval.json"
            write_json(approval, dict(schema_version=1, buildings={
                "fixture/house": dict(variant="house_gable", note="Reviewed new palette")}))
            approved = plan(self.source, self.arch_profile, state_path=state, overrides_path=approval)
        new_house = next(r for r in approved["buildings"] if r["id"] == "fixture/house")
        old_house = next(r for r in self.first["buildings"] if r["id"] == "fixture/house")
        self.assertEqual(new_house["status"], "ready")
        self.assertNotEqual(new_house["template_sha256"], old_house["template_sha256"])
        self.assertTrue(all(r["status"] == "ready" for r in later["buildings"]
                            if r["id"] in ("fixture/apartments", "fixture/condos", "fixture/shop")))

    def test_legacy_state_cannot_silently_accept_current_template_definitions(self):
        legacy = copy.deepcopy(self.first)
        for row in legacy["buildings"]:
            row.pop("template_sha256", None)
        state = self.folder / "legacy_state.json"
        write_json(state, legacy)
        later = plan(self.source, self.arch_profile, state_path=state)
        for row in later["buildings"]:
            if row["id"] in ("fixture/house", "fixture/shop", "fixture/apartments", "fixture/condos"):
                self.assertEqual(row["status"], "review_required")
                self.assertIn("signature is missing", row["reason"])

    def test_changed_variant_definition_does_not_reuse_its_old_identity(self):
        state = self.folder / "definition_state.json"
        write_json(state, self.first)
        catalog = copy.deepcopy(self.first["registry"])
        selected = next(r["variant"] for r in self.first["buildings"] if r["id"] == "fixture/house")
        for variant in catalog["archetypes"]["house"]["variants"]:
            if variant["id"] == selected:
                variant["palette"] = "neutral"
        path = self.folder / "changed_definition.json"
        write_json(path, catalog)
        later = plan(self.source, self.arch_profile, registry_path=path, state_path=state)
        house = next(r for r in later["buildings"] if r["id"] == "fixture/house")
        self.assertEqual(house["status"], "review_required")
        self.assertIn("definition changed", house["reason"])

    def test_reservations_persist_and_bad_overrides_are_not_ignored(self):
        path = self.folder / "reserved.json"
        write_json(path, dict(schema_version=1, buildings={"fixture/house": {
            "action": "preserve", "note": "Reserved for reviewed reconstruction"}}))
        reserved = plan(self.source, self.arch_profile, overrides_path=path)
        state = self.folder / "reserved_state.json"
        write_json(state, reserved)
        later = plan(self.source, self.arch_profile, state_path=state)
        house = next(r for r in later["buildings"] if r["id"] == "fixture/house")
        self.assertEqual(house["status"], "preserved")
        self.assertTrue(house["reservation"])
        write_json(path, dict(schema_version=1, buildings={"missing_feature": {"action": "preserve"}}))
        with self.assertRaisesRegex(ValueError, "absent"):
            plan(self.source, self.arch_profile, overrides_path=path)

    def test_existing_reviewed_override_wins_and_missing_reconstruction_is_flagged(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            design_plan = folder / "plan.json"
            write_json(design_plan, dict(schema_version=1, buildings=[
                dict(building_id="fixture/apartments", style="olive_residential")]))
            design_city(self.source, design_plan, folder / "reviewed", True)
            reviewed = plan(folder / "reviewed/city.json", self.arch_profile)
            row = next(r for r in reviewed["buildings"] if r["id"] == "fixture/apartments")
            self.assertTrue(row["protected_override"])
            self.assertEqual(row["status"], "preserved")
            state = folder / "state.json"
            write_json(state, reviewed)
            fresh = plan(self.source, self.arch_profile, state_path=state)
            missing = next(r for r in fresh["buildings"] if r["id"] == "fixture/apartments")
            self.assertEqual(missing["status"], "review_required")
            self.assertIn("reattach", missing["reason"])

    def test_budget_cannot_silently_drop_applied_choices(self):
        config = copy.deepcopy(self.cfg)
        config["maximum_buildings"] = 1
        path = self.folder / "small_budget.json"
        write_json(path, config)
        state = copy.deepcopy(self.first)
        for row in state["buildings"]:
            if row["status"] == "ready":
                row["applied"] = True
        state_path = self.folder / "budget_state.json"
        write_json(state_path, state)
        with self.assertRaisesRegex(ValueError, "retain"):
            plan(self.source, path, state_path=state_path)

    def test_final_package_preserves_source_and_is_deterministic(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("one", "two"):
                build(self.source, folder / name, self.arch_profile)
            original = validate(self.source)
            result = validate(folder / "one/city.json")
            self.assertEqual(result["files"], validate(folder / "two/city.json")["files"])
            for relative, sha in original["files"].items():
                self.assertEqual(digest(folder / "one" / relative), sha)
                self.assertEqual(digest(self.source.parent / relative), sha)
            report = read_json(folder / "one" / result["pipeline"])
            choices = read_json(folder / "one" / report["choices"])
            self.assertEqual(sum(r.get("applied", False) for r in choices["buildings"]), 4)
            self.assertFalse(report["collision_changed"])
            self.assertFalse(report["network_used"])
            self.assertEqual(len(result["visual_overrides"]), 4)
            with self.assertRaisesRegex(ValueError, "new and separate"):
                build(self.source, folder / "one", self.arch_profile)
            with self.assertRaisesRegex(ValueError, "new and separate"):
                build(self.source, self.source.parent / "nested", self.arch_profile)

    def test_manual_archetype_choice_persists_but_removed_variant_needs_review(self):
        path = self.folder / "manual_condo.json"
        write_json(path, dict(schema_version=1, buildings={"fixture/apartments": {
            "archetype": "condominium", "variant": "olive_residential", "note": "Reviewed housing use"}}))
        first = plan(self.source, self.arch_profile, overrides_path=path)
        state = self.folder / "manual_condo_state.json"
        write_json(state, first)
        later = plan(self.source, self.arch_profile, state_path=state)
        condo = next(r for r in later["buildings"] if r["id"] == "fixture/apartments")
        self.assertEqual(condo["archetype"], "condominium")
        self.assertEqual(condo["classification_basis"], "previous_manual_override")
        self.assertEqual(condo["variant"], "olive_residential")
        catalog = copy.deepcopy(first["registry"])
        selected = next(r["variant"] for r in first["buildings"] if r["id"] == "fixture/house")
        catalog["archetypes"]["house"]["variants"] = [
            v for v in catalog["archetypes"]["house"]["variants"] if v["id"] != selected]
        registry_path = self.folder / "removed_variant.json"
        write_json(registry_path, catalog)
        unsupported = plan(self.source, self.arch_profile, registry_path, state)
        house = next(r for r in unsupported["buildings"] if r["id"] == "fixture/house")
        self.assertEqual(house["status"], "review_required")
        self.assertNotIn("variant", house)

    def test_default_finish_runs_without_city_specific_plans(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "full"
            report = build(self.source, output)
            city = validate(output / "city.json")
            self.assertIn("presentation", city)
            self.assertIn("scenery", city)
            self.assertIn("vegetation", city)
            self.assertIn("street_life", city)
            coverage = read_json(output / city["detail_coverage"])
            self.assertEqual(coverage["kind"], "CITY_SPATIAL_DETAIL_COVERAGE")
            self.assertFalse(coverage["collision_changed"])
            self.assertTrue((output / city["detail_coverage"]).with_name("map.svg").is_file())
            stages = {s["stage"]: s for s in report["stages"]}
            self.assertEqual(stages["mapped_controls_and_entrance_connections"]["status"], "review_required")
            self.assertEqual(stages["occupancy"]["status"], "review_required")
            self.assertEqual(stages["finish"]["status"], "applied")
            self.assertEqual(stages["water"]["status"], "not_applicable")
            self.assertTrue(report["review_required"])
            self.assertEqual({r["feature_id"] for r in report["review_queue"] if r["kind"] == "building"},
                             {"fixture/fuel", "fixture/mall"})
            for relative, sha in validate(self.source)["files"].items():
                self.assertEqual(digest(output / relative), sha)

    def test_optional_planning_failure_is_reported_and_later_stages_continue(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "optional_failure"
            with patch("tools.city_scenery.plan", side_effect=ValueError("Synthetic unsupported region")):
                report = build(self.source, output)
            city = validate(output / "city.json")
            self.assertNotIn("scenery", city)
            self.assertIn("street_life", city)
            self.assertTrue(any(r.get("stage") == "mapped_scenery" and
                                r["reason"] == "Synthetic unsupported region" for r in report["review_queue"]))
            for relative, sha in validate(self.source)["files"].items():
                self.assertEqual(digest(output / relative), sha)

    def test_new_shop_extends_existing_street_life_without_replacing_it(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            cfg = copy.deepcopy(self.cfg)
            for key in ("streets", "finish", "street_life"):
                cfg["stages"][key] = True
            write_json(folder / "profile.json", cfg)
            write_json(folder / "reserve.json", dict(schema_version=1, buildings={
                "fixture/shop": dict(action="preserve", note="Await shop design")}))
            build(self.source, folder / "first", folder / "profile.json", overrides_path=folder / "reserve.json")
            original = validate(folder / "first/city.json")
            old_life = read_json(folder / "first" / original["street_life"])
            report = build(folder / "first/city.json", folder / "next", folder / "profile.json")
            result = validate(folder / "next/city.json")
            new_life = read_json(folder / "next" / result["street_life"])
            self.assertTrue(any(s["stage"] == "storefront_extension" and s["status"] == "applied" for s in report["stages"]))
            self.assertGreater(new_life["added_displays"], 0)
            self.assertEqual(new_life["details"], old_life["details"])
            for relative, sha in original["files"].items():
                self.assertEqual(digest(folder / "next" / relative), sha)

    def test_shared_prop_catalog_has_real_shared_owners(self):
        data = prop_catalog()
        for key in ("parked_cars", "storefront_displays", "street_wear", "traffic_controls"):
            self.assertIn(key, data["kits"])
        self.assertTrue(data["record_contract"]["required_for_new_placements"])


if __name__ == "__main__":
    unittest.main()

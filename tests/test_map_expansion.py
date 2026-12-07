import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import map_expansion as expansion, map_generator as generator
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_elevation import load_city_state
from tests.test_terrain_elevation import fixture, tile_payload


OLD_BOUNDS = [-.00055, -.00055, .00055, .00055]
NEW_BOUNDS = [-.0008, -.0008, .0008, .0008]


class MapExpansionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / "source"
        self.source.mkdir()
        shutil.copyfile(ROOT / "examples/map_fixture/layout.geojson", self.source / "layout.geojson")
        manifest = read_json(ROOT / "examples/map_fixture/manifest.json")
        manifest.update(bbox=OLD_BOUNDS, elevation="elevation/elevation.json")
        write_json(self.source / "manifest.json", manifest)
        (self.source / "elevation").mkdir()
        elevation = fixture()
        elevation["processing"].update(zoom=12, buffer_m=100)
        elevation["raw_heights_m"] = copy.deepcopy(elevation["heights_m"])
        tile = self.source / "elevation/fixture.png"
        tile.write_bytes(tile_payload(100))
        elevation["provenance"]["source_tiles"] = [
            dict(path="fixture.png", sha256=digest(tile), url="https://example.invalid/synthetic-fixture.png")]
        write_json(self.source / "elevation/elevation.json", elevation)
        request = dict(schema_version=1, id="expansion_parent", name="Synthetic expansion parent",
                       input="source/layout.geojson", manifest="source/manifest.json")
        write_json(self.folder / "request.json", request)
        generator.run(self.folder / "request.json", self.folder / "job")
        self.parent = generator.export(self.folder / "job", self.folder / "parent")
        self.old_elevation, self.old_support = load_city_state(self.parent)
        self.candidate = self.folder / "candidate"
        self.candidate.mkdir()
        self.layout = read_json(self.source / "layout.geojson")
        self.layout["features"].append(dict(
            type="Feature", id="fixture/new_building", properties={"building": "yes"},
            geometry=dict(type="Polygon", coordinates=[[
                [.00065, .00065], [.00073, .00065], [.00073, .00073],
                [.00065, .00073], [.00065, .00065]]])))
        self.manifest = dict(manifest, bbox=NEW_BOUNDS, terrain_state="elevation/previous_support.json")
        self.elevation = copy.deepcopy(self.old_elevation)
        self.elevation.update(x0=-300, z0=-300,
                              heights_m=[[100+.025*(-300+x*12)+.01*(-300+z*12)
                                          for x in range(51)] for z in range(51)])
        self.elevation["raw_heights_m"] = copy.deepcopy(self.elevation["heights_m"])
        self.elevation["inheritance"] = dict(previous_support_sha256=expansion.support_hash(self.old_support))
        self.save_candidate()

    def save_candidate(self):
        write_json(self.candidate / "layout.geojson", self.layout)
        write_json(self.candidate / "manifest.json", self.manifest)
        (self.candidate / "elevation").mkdir(exist_ok=True)
        write_json(self.candidate / "elevation/elevation.json", self.elevation)
        write_json(self.candidate / "elevation/previous_support.json", self.old_support)
        shutil.copyfile(self.source / "elevation/fixture.png", self.candidate / "elevation/fixture.png")

    def plan(self, **kwargs):
        return expansion.plan(self.parent, NEW_BOUNDS,
                              self.candidate / "layout.geojson", self.candidate / "manifest.json", **kwargs)

    def codes(self, report):
        return {row["code"] for row in report["blockers"]}

    def test_parent_contract_and_additive_cached_preflight_without_mutation_or_network(self):
        before = generator.tree_hashes(self.parent.parent)
        with patch("tools.fetch_osm.urlopen", side_effect=AssertionError("network")), \
                patch("tools.terrain_elevation.urlopen", side_effect=AssertionError("network")):
            result = self.plan()
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["blockers"], [])
        self.assertFalse(result["automatic_expansion_build"])
        self.assertFalse(result["network_used"])
        self.assertTrue(result["review_required"])
        self.assertEqual(result["parent"]["manifest_sha256"], digest(self.parent))
        self.assertEqual(result["parent"]["terrain"]["support_sha256"], expansion.support_hash(self.old_support))
        self.assertEqual(result["source_diff"]["added"], ["fixture/new_building"])
        self.assertEqual(len(result["source_diff"]["unchanged"]), 5)
        self.assertEqual(generator.tree_hashes(self.parent.parent), before)
        self.assertTrue(expansion.check(result, self.parent,
                                       self.candidate / "layout.geojson", self.candidate / "manifest.json")["matches"])

    def test_bounds_only_preflight_and_metadata_only_source_refresh(self):
        result = expansion.plan(self.parent, NEW_BOUNDS)
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["assembly_preflight"]["status"], "requires_further_validation")
        self.assertEqual(result["assembly_preflight"]["blockers"], [])
        self.assertEqual(result["assembly_preflight"]["scope"], "parent_contracts_only")
        self.assertIsNone(result["source_diff"])
        self.assertEqual(result["acquisition_contract"]["origin_lon_lat"], [0, 0])
        self.assertEqual(result["acquisition_contract"]["coordinator_integration"], "parent_aware_capture_only")
        self.layout["features"][0]["properties"]["osm_timestamp"] = "2030-01-01T00:00:00Z"
        self.save_candidate()
        result = self.plan()
        self.assertEqual(result["source_diff"]["metadata_only"], ["demo/building/concave"])
        self.assertEqual(result["status"], "planned")

    def test_reordering_and_another_expansion_shape_keep_existing_decisions(self):
        first = self.plan()
        self.layout["features"].reverse()
        self.save_candidate()
        later = self.plan()
        self.assertEqual(first["source_diff"], later["source_diff"])
        self.assertEqual(first["parent"], later["parent"])
        wider = expansion.plan(self.parent, [-.0009, -.00055, .00055, .00055])
        self.assertEqual(wider["status"], "planned")
        self.assertEqual(wider["parent"], first["parent"])
        self.assertEqual(wider["parent"]["spawn"], read_json(self.parent.parent / "map.json")["spawn"])

    def test_assembly_diagnostics_collect_all_parent_gates_without_weakening_eligibility(self):
        from tools.map_expansion_build import eligible, parent_blockers
        city = read_json(self.parent)
        data = read_json(self.parent.parent / city["map"])
        before = generator.tree_hashes(self.parent.parent)
        city["unsupported_fixture_finish"] = "reviewed"
        city["files"].pop("generator.json")
        data["terrain"]["capability"] = "synthetic_constrained_support"
        data["water"] = {"source": "synthetic"}
        data["roads"][0]["is_bridge"] = True
        data["roads"][1]["maximum_grade"] = 1
        for row in data["buildings"][:2]:
            row["properties"] = {"building": "roof"}
        result = parent_blockers(self.parent, city, data, preserve_reviewed=True)
        codes = {row["code"] for row in result}
        self.assertEqual(codes, {"unsupported_parent_contracts", "generator_ownership_required",
                                 "constrained_terrain_adapter_required", "unsupported_parent_road",
                                 "open_roof_adapter_required"})
        self.assertEqual(result[0]["contracts"], ["unsupported_fixture_finish"])
        self.assertEqual(sum(row["code"] == "unsupported_parent_road" for row in result), 2)
        self.assertEqual(sum(row["code"] == "open_roof_adapter_required" for row in result), 2)
        self.assertTrue(all(row["required_action"] for row in result))
        data["roads"].reverse()
        data["buildings"].reverse()
        self.assertEqual(result, parent_blockers(self.parent, city, data, preserve_reviewed=True))
        with self.assertRaisesRegex(ValueError, "Unsupported parent finish/runtime contracts"):
            eligible(self.parent, city, data, preserve_reviewed=True)
        self.assertEqual(before, generator.tree_hashes(self.parent.parent))

    def test_assembly_diagnostics_are_separate_from_capture_preconditions(self):
        city = read_json(self.parent)
        city["unsupported_fixture_finish"] = "reviewed"
        write_json(self.parent, city)
        before = generator.tree_hashes(self.parent.parent)
        with patch("tools.fetch_osm.urlopen", side_effect=AssertionError("network")), \
                patch("tools.terrain_elevation.urlopen", side_effect=AssertionError("network")):
            result = expansion.plan(self.parent, [-.0009, -.00055, .00055, .00055])
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["blockers"], [])
        assembly = result["assembly_preflight"]
        self.assertEqual(assembly["status"], "blocked")
        self.assertEqual(assembly["blockers"][0]["contracts"], ["unsupported_fixture_finish"])
        self.assertFalse(assembly["automatic_expansion_build"])
        self.assertTrue(assembly["remaining_checks"])
        self.assertEqual(before, generator.tree_hashes(self.parent.parent))

    def test_clipped_road_extension_is_not_confused_with_changed_overlap(self):
        road = next(f for f in self.layout["features"] if f["id"] == "demo/road/east_west")
        road["geometry"]["coordinates"][0][0] = NEW_BOUNDS[0]
        road["geometry"]["coordinates"][-1][0] = NEW_BOUNDS[2]
        self.save_candidate()
        result = self.plan()
        self.assertEqual(result["source_diff"]["boundary_extensions"], ["demo/road/east_west"])
        self.assertNotIn("source_changed", self.codes(result))
        road["geometry"]["coordinates"][1][1] = .00001
        self.save_candidate()
        self.assertIn("source_changed", self.codes(self.plan()))

    def test_changed_removed_and_new_inherited_area_features_require_review(self):
        self.layout["features"][0]["properties"]["height"] = "30"
        del self.layout["features"][1]
        self.layout["features"][-1]["geometry"]["coordinates"] = [[
            [-.0001, .0001], [0, .0001], [0, .0002], [-.0001, .0002], [-.0001, .0001]]]
        self.save_candidate()
        result = self.plan()
        self.assertEqual(result["status"], "blocked")
        self.assertTrue({"source_changed", "source_removed", "source_added_in_inherited_area"} <= self.codes(result))

    def test_wrong_origin_missing_terrain_and_missing_support_fail_closed(self):
        self.manifest["origin_lon_lat"] = [.0001, 0]
        self.manifest.pop("terrain_state")
        self.save_candidate()
        result = self.plan()
        self.assertTrue({"candidate_origin_changed", "candidate_missing_terrain_inheritance"} <= self.codes(result))
        self.manifest.pop("elevation")
        self.save_candidate()
        self.assertIn("candidate_missing_terrain_inheritance", self.codes(self.plan()))

    def test_changed_source_samples_processing_reference_and_support_are_blocked(self):
        self.elevation["heights_m"][10][10] += .1
        self.elevation["vertical_origin_m"] += 1
        self.elevation["processing"]["smoothing_sigma_m"] += 1
        self.old_support["heights_m"][0][0] += .1
        self.save_candidate()
        result = self.plan()
        self.assertTrue({"candidate_source_samples_changed", "candidate_terrain_reference_changed",
                         "candidate_terrain_processing_changed", "candidate_support_changed"} <= self.codes(result))

    def test_shifted_or_truncated_source_grid_cannot_fake_inherited_samples(self):
        self.elevation["x0"] += 1
        self.save_candidate()
        self.assertIn("candidate_source_samples_changed", self.codes(self.plan()))
        self.elevation["x0"] = -120
        self.elevation["z0"] = -120
        self.elevation["heights_m"] = [[100] * 21 for _ in range(21)]
        self.save_candidate()
        self.assertIn("candidate_source_samples_changed", self.codes(self.plan()))

    def test_shrinking_equal_and_over_budget_bounds_do_not_authorize_acquisition(self):
        for bbox, code in (([-.0001, -.0001, .0008, .0008], "request_shrinks_parent"),
                           (OLD_BOUNDS, "request_not_enlarged"), ([-1, -1, 1, 1], "acquisition_bounds_limit")):
            result = expansion.plan(self.parent, bbox)
            self.assertEqual(result["status"], "blocked")
            self.assertIn(code, self.codes(result))
        for bbox in ([0, 0, float("nan"), .001], [False, 0, .001, .001], [179, 0, -179, 1]):
            with self.assertRaises(ValueError):
                expansion.plan(self.parent, bbox)

    def test_parent_overrides_and_choices_are_reserved_not_reconstructed(self):
        city = read_json(self.parent)
        original = read_json(city_path := self.parent.parent / "corner.gltf")["nodes"][0]["name"]
        city["visual_overrides"] = [dict(scene=city["scene"], attribution=city["attribution"],
                                        original_visual_names=[original], translation=[0, 0, 0])]
        write_json(self.parent.parent / "choices.json", {"seed": "fixture", "buildings": []})
        write_json(self.parent.parent / "pipeline.json", {"choices": "choices.json"})
        for path in ("choices.json", "pipeline.json"):
            city["files"][path] = digest(self.parent.parent / path)
        city["pipeline"] = "pipeline.json"
        write_json(self.parent, city)
        validate(self.parent)
        result = self.plan()
        self.assertIn("reviewed_layer_migration_required", self.codes(result))
        self.assertEqual(result["parent"]["protected_visual_overrides"], 1)
        self.assertEqual(result["parent"]["choice_state"]["sha256"], city["files"]["choices.json"])
        self.assertEqual(digest(city_path), city["files"]["corner.gltf"])

    def test_stale_parent_cached_source_framework_and_omitted_candidate_are_refused(self):
        report = self.plan()
        with patch.object(expansion, "toolchain", return_value={}):
            with self.assertRaisesRegex(ValueError, "stale"):
                expansion.check(report, self.parent, self.candidate / "layout.geojson",
                                self.candidate / "manifest.json")
        with self.assertRaisesRegex(ValueError, "stale"):
            expansion.check(report, self.parent)
        self.layout["features"][-1]["properties"]["building:levels"] = "2"
        self.save_candidate()
        with self.assertRaisesRegex(ValueError, "stale"):
            expansion.check(report, self.parent, self.candidate / "layout.geojson",
                            self.candidate / "manifest.json")
        city = read_json(self.parent)
        city["name"] += " updated"
        write_json(self.parent, city)
        with self.assertRaisesRegex(ValueError, "stale"):
            expansion.check(report, self.parent, self.candidate / "layout.geojson",
                            self.candidate / "manifest.json")

    def test_duplicate_ids_invalid_geometry_and_half_candidate_are_refused(self):
        with self.assertRaisesRegex(ValueError, "both cached"):
            expansion.plan(self.parent, NEW_BOUNDS, self.candidate / "layout.geojson")
        self.layout["features"].append(self.layout["features"][0])
        self.save_candidate()
        with self.assertRaisesRegex(ValueError, "unique stable"):
            self.plan()
        self.layout["features"].pop()
        self.layout["features"][0]["geometry"]["coordinates"] = [[]]
        self.save_candidate()
        with self.assertRaisesRegex(ValueError, "Invalid source geometry"):
            self.plan()

    def test_flat_parent_is_a_migration_case_not_an_approved_expansion(self):
        report = expansion.plan(ROOT / "examples/demo_city/city.json", NEW_BOUNDS)
        self.assertEqual(report["status"], "blocked")
        self.assertIn("terrain_migration_required", self.codes(report))
        self.assertFalse(report["automatic_expansion_build"])

    def test_raw_dem_provider_tiles_and_datum_changes_require_review(self):
        self.elevation["raw_heights_m"][10][10] += .01
        self.elevation["provenance"]["vertical_reference"] = "different-test-datum"
        self.elevation["provenance"]["source_tiles"] = []
        self.save_candidate()
        result = self.plan()
        self.assertTrue({"candidate_raw_samples_changed", "candidate_source_tiles_changed",
                         "candidate_terrain_datum_changed"} <= self.codes(result))
        self.elevation["provenance"]["source_tiles"] = copy.deepcopy(
            self.old_elevation["provenance"]["source_tiles"])
        self.save_candidate()
        (self.candidate / "elevation/fixture.png").write_bytes(tile_payload(101))
        self.assertIn("candidate_tile_tampered", self.codes(self.plan()))

    def test_parent_active_terrain_dependencies_must_be_hashed(self):
        city = read_json(self.parent)
        del city["files"]["elevation/elevation.json"]
        write_json(self.parent, city)
        result = expansion.plan(self.parent, NEW_BOUNDS)
        self.assertIn("unhashed_terrain_dependency", self.codes(result))

    def test_cli_creates_and_checks_plan_but_never_overwrites_or_writes_into_parent(self):
        output = self.folder / "plan.json"
        argv = ["map_generator", "plan-expansion", "--parent", str(self.parent),
                "--bbox", *map(str, NEW_BOUNDS), "--output", str(output)]
        with patch("sys.argv", argv):
            generator.main()
        before = output.read_bytes()
        with patch("sys.argv", argv), self.assertRaisesRegex(SystemExit, "new file"):
            generator.main()
        self.assertEqual(output.read_bytes(), before)
        argv[-1] = str(self.parent.parent / "new_plan.json")
        with patch("sys.argv", argv), self.assertRaisesRegex(SystemExit, "immutable parent"):
            generator.main()
        with patch("sys.argv", ["map_generator", "check-expansion", "--parent", str(self.parent),
                                "--plan", str(output)]):
            generator.main()


if __name__ == "__main__":
    unittest.main()

import copy
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as acquisition_fixtures
from tests import test_map_native_validation as native_fixtures
from tests.test_terrain_sidewalks import source_fixture
from tools import city_pipeline, city_terrain_sidewalks as sidewalks, map_acquisition as acquisition
from tools import map_expansion_build as assembly, map_generator as generator, map_native_validation as native
from tools import map_sidewalk_preservation as state, map_reviewed_preservation as reviewed
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json

BOUNDS = [-.0011, -.0007, .0018, .0015]


def capture(case, parent, bounds, suffix):
    road = next(row for row in case.raw["elements"] if row.get("tags", {}).get("highway") == "residential")
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
    job = case.folder / ("capture_"+suffix)
    with patch.object(acquisition, "download_bbox", side_effect=case.download), \
            patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
        generator.acquire_expansion(parent, bounds, job, allow_download=True)
    return generator.export(job, case.folder / ("cache_"+suffix))


def fixture(owner, with_tiles=True, pipeline=False):
    if with_tiles:
        case = source_fixture(owner)
    else:
        case = acquisition_fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
        case.setUp()
        owner.addCleanup(case.doCleanups)
    output = case.folder / "sidewalk_parent"
    sidewalks.build(case.parent, output)
    case.parent = output / "city.json"
    if pipeline:
        cfg = city_pipeline.profile()
        cfg["stages"] = {key: False for key in cfg["stages"]}
        path = case.folder / "profile.json"
        write_json(path, cfg)
        destination = case.folder / "pipeline_parent"
        city_pipeline.build(case.parent, destination, path)
        case.parent = destination / "city.json"
    building = next(row for row in case.raw["elements"] if row["id"] == 102)
    for point in building["geometry"]:
        point["lon"] += .0006
    return case, capture(case, case.parent, BOUNDS, "first")


def path_fixture(owner, *, publication_paths=False, road_sides=False, inherited_width=True, tile_limit=None):
    raw = copy.deepcopy(acquisition_fixtures.RAW)
    if road_sides:
        raw["elements"][0]["tags"].update(sidewalk="left", **{"sidewalk:left:width": "4.5"})

    def sidewalk(identity, west, east, lat):
        return dict(type="way", id=identity, tags=dict(highway="footway", footway="sidewalk", width="2.5"),
                    geometry=[dict(lon=west, lat=lat), dict(lon=east, lat=lat)])

    raw["elements"].extend([sidewalk(201, -.00040, .00040, -.000075),
                            sidewalk(202, -.00040, .00040, -.00013)])
    if not inherited_width:
        for path in raw["elements"][-2:]:
            path["tags"].pop("width")
    case = acquisition_fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(acquisition_fixtures, "RAW", raw):
        case.setUp()
    output = case.folder/"path_parent"
    if tile_limit is None:
        sidewalks.build(case.parent, output)
    else:
        profile = case.folder/"bounded_sidewalk_profile.json"
        write_json(profile, dict(sidewalks.policy(), maximum_tiles=tile_limit))
        sidewalks.build(case.parent, output, profile)
    case.parent = output/"city.json"
    building = next(row for row in case.raw["elements"] if row["id"] == 102)
    for point in building["geometry"]:
        point["lon"] += .0006
    case.raw["elements"].append(sidewalk(203, .00095, .00160, -.00012))
    if publication_paths:
        case.raw["elements"].append(sidewalk(204, .00092, .00160, -.00023))
        case.raw["elements"].append(sidewalk(205, .00056, .00105, -.00016))
        unknown = sidewalk(206, .00098, .00160, -.00040)
        unknown["tags"].pop("width")
        case.raw["elements"].append(unknown)
        if tile_limit is not None:
            case.raw["elements"].append(sidewalk(207, .00098, .00160, -.00045))
    case.raw["elements"].reverse()
    return case, capture(case, case.parent, BOUNDS, "path_growth")


def active(parent):
    city = validate(parent)
    return read_json(asset_path(parent, city["terrain_sidewalks"]))


class SidewalkPreservationTests(unittest.TestCase):
    def test_unfinished_inherited_paths_do_not_hide_new_paths_from_review(self):
        case, cache = path_fixture(self, publication_paths=True, inherited_width=False)
        original = active(case.parent)
        self.assertEqual(original["placements"], [])
        self.assertEqual({row["source_path_id"] for row in original["skipped"] if "source_path_id" in row},
                         {"osm/way/201", "osm/way/202"})

        output = case.folder/"expanded_unfinished_paths"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        current = active(candidate)
        added = [f"osm/way/{identity}" for identity in (203, 204, 205, 206)]
        self.assertEqual(current["placements"], [])
        self.assertEqual(current["expansion_continuation"]["added_path_ids"], added)
        self.assertEqual(current["source_layout_sha256"], city["files"][city["generation_sources"]["layout"]])
        self.assertEqual(current["skipped"][:len(original["skipped"])], original["skipped"])
        self.assertEqual([row["source_path_id"] for row in current["skipped"]
                          if row.get("scope") == "new_area" and "source_path_id" in row], added)
        native.preservation(case.parent, candidate)

        relative = city["terrain_sidewalks"]
        current["expansion_continuation"]["added_path_ids"].pop()
        write_json(output/relative, current)
        city["files"][relative] = digest(output/relative)
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "new-area review state"):
            native.preservation(case.parent, candidate)

    def test_expansion_retains_multiple_paths_and_leaves_new_paths_unassessed(self):
        case, cache = path_fixture(self)
        parent = validate(case.parent)
        old = active(case.parent)
        self.assertEqual({row["source_path_id"] for row in old["placements"]}, {"osm/way/201", "osm/way/202"})

        output = case.folder/"expanded_paths"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        current = active(candidate)
        self.assertEqual(current["placements"], old["placements"])
        self.assertEqual(city["visual_layers"], parent["visual_layers"])
        self.assertTrue(parent["files"].items() <= city["files"].items())
        self.assertEqual(current["source_layout_sha256"], city["files"][city["generation_sources"]["layout"]])
        self.assertNotEqual(current["source_layout_sha256"], old["source_layout_sha256"])
        continued = current["expansion_continuation"]
        self.assertEqual(continued["added_path_ids"], ["osm/way/203"])
        self.assertEqual(set(continued["path_evidence_sha256"]), {"osm/way/201", "osm/way/202"})
        self.assertTrue(any(row.get("source_path_id") == "osm/way/203" and row.get("scope") == "new_area"
                            for row in current["skipped"]))
        self.assertEqual(sidewalks.support_entries(candidate, city, road_only=True), [])
        native.preservation(case.parent, candidate)

        another_cache = capture(case, candidate, [-.0013, -.0009, .0022, .0018], "second_path_growth")
        second = case.folder/"expanded_paths_again"
        assembly.build(candidate, another_cache, second, preserve_reviewed=True)
        next_candidate = second/"city.json"
        again = active(next_candidate)
        self.assertEqual(again["placements"], old["placements"])
        self.assertEqual(again["expansion_continuation"]["binding_profiles"], continued["binding_profiles"])
        self.assertEqual(again["expansion_continuation"]["added_path_ids"], [])
        native.preservation(candidate, next_candidate)

        paths, _ = state.mapped_paths(asset_path(candidate, city["generation_sources"]["layout"]))
        paths["osm/way/201"]["geometry"]["coordinates"][0][0][0] += .0001
        data = read_json(asset_path(candidate, city["map"]))
        with self.assertRaisesRegex(ValueError, "no longer agrees"):
            state.validate_path_rows(current["placements"], paths, data["georeference"]["origin_lon_lat"], current["profile"])

    def test_explicit_expansion_preserves_rows_assets_bindings_and_pipeline_state(self):
        case, cache = fixture(self, pipeline=True)
        parent = validate(case.parent)
        old = active(case.parent)
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder / "expanded"
        with self.assertRaises(ValueError):
            assembly.build(case.parent, cache, output)
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        city = validate(candidate)
        current = active(candidate)
        self.assertEqual(current["placements"], old["placements"])
        self.assertEqual(current["profile"], old["profile"])
        self.assertEqual(current["inferred_finish"], old["inferred_finish"])
        self.assertEqual(current["added_tiles"], 0)
        self.assertEqual(current["new_area_status"], "unassessed_review_required")
        self.assertNotEqual(current["source_map_sha256"], old["source_map_sha256"])
        self.assertNotEqual(current["terrain_state"], old["terrain_state"])
        self.assertEqual(city["visual_layers"], parent["visual_layers"])
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        self.assertTrue(all(digest(output / path) == value for path, value in parent["files"].items()))
        self.assertIn("terrain_sidewalks", report["reviewed_preservation"]["finish_contracts"])
        self.assertEqual(len(sidewalks.support_entries(candidate, city)), len(old["placements"]))
        self.assertTrue(current["expansion_continuation"]["added_road_ids"])
        self.assertTrue(any(row.get("scope") == "new_area" for row in current["skipped"]))
        native.preservation(case.parent, candidate)
        pipeline = read_json(asset_path(candidate, city["pipeline"]))
        city_pipeline.plan(candidate, profile_path=asset_path(candidate, pipeline["profile"]),
                           state_path=asset_path(candidate, pipeline["choices"]))

    def test_repeated_expansion_and_source_order_keep_original_descriptor_reports(self):
        case, cache = fixture(self)
        first = case.folder / "first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        parent = first / "city.json"
        old = active(parent)
        original_descriptors = validate(case.parent)["visual_layers"]
        case.raw["elements"].reverse()
        bounds = [-.0013, -.0009, .0022, .0018]
        cache = capture(case, parent, bounds, "second")
        second = case.folder / "second"
        assembly.build(parent, cache, second, preserve_reviewed=True)
        candidate = second / "city.json"
        city = validate(candidate)
        self.assertEqual(active(candidate)["placements"], old["placements"])
        self.assertEqual(city["visual_layers"], original_descriptors)
        self.assertEqual(sidewalks.support_entries(candidate, city), original_descriptors)
        native.preservation(parent, candidate)

    def test_changed_active_rows_lineage_headers_and_archive_bindings_cannot_pass(self):
        case, cache = fixture(self)
        output = case.folder / "expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        city = validate(candidate)
        path = asset_path(candidate, city["terrain_sidewalks"])
        original = read_json(path)
        for kind in ("row", "frame", "finish", "review", "lineage", "binding"):
            with self.subTest(kind=kind):
                value = copy.deepcopy(original)
                if kind == "row":
                    value["placements"][0]["observed"]["width_m"] += .1
                elif kind == "frame":
                    value["source_map_sha256"] = "0"*64
                elif kind == "finish":
                    value["inferred_finish"]["color"] = [.9, .9, .9]
                elif kind == "review":
                    value["new_area_status"] = "finished"
                elif kind == "lineage":
                    value["expansion_continuation"]["report_sha256"] = "0"*64
                else:
                    key = next(iter(value["expansion_continuation"]["binding_profiles"]))
                    value["expansion_continuation"]["binding_profiles"][key] = city["terrain_sidewalks"]
                write_json(path, value)
                city["files"][city["terrain_sidewalks"]] = digest(path)
                write_json(candidate, city)
                with self.assertRaises(ValueError):
                    native.preservation(case.parent, candidate)

    def test_byte_row_and_lineage_budgets_block_without_dropping_old_tiles(self):
        case, cache = fixture(self)
        before = generator.tree_hashes(case.parent.parent)
        limits = state.policy()
        for kind, limit in (("rows", dict(limits, maximum_tiles=0)),
                            ("bytes", dict(limits, maximum_json_bytes=1)),
                            ("depth", dict(limits, maximum_chain_depth=1))):
            with self.subTest(kind=kind):
                output = case.folder / ("blocked_"+kind)
                with patch.object(state, "policy", return_value=limit):
                    with self.assertRaises(ValueError):
                        assembly.build(case.parent, cache, output, preserve_reviewed=True)
                self.assertFalse(output.exists())
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))

    def test_inherited_actual_tile_envelope_is_reserved_against_new_geometry(self):
        case, _ = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        record = reviewed.inventory(case.parent, city, data)
        footprint = record["instances"][0]["footprint"]
        x = sum(p[0] for p in footprint[:-1])/(len(footprint)-1)
        z = sum(p[1] for p in footprint[:-1])/(len(footprint)-1)
        with self.assertRaisesRegex(ValueError, "protected reviewed envelope"):
            reviewed.check_additions(record, [[[x, 0, z], [x+.1, 0, z], [x, 0, z+.1]]], [], .2)

    def test_zero_tile_report_is_rebased_without_phantom_geometry_or_waivers(self):
        case, cache = fixture(self, with_tiles=False)
        output = case.folder / "expanded"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        self.assertEqual(active(candidate)["placements"], [])
        self.assertEqual(report["reviewed_preservation"]["instances"], [])
        self.assertEqual(report["accepted_preflight_blockers"], [])
        self.assertEqual(sidewalks.support_entries(candidate, validate(candidate)), [])
        native.preservation(case.parent, candidate)

    def test_malformed_iteration_and_fixture_references_remain_explicitly_blocked(self):
        case, cache = fixture(self)
        for field in ("iteration", "lamp_props"):
            with self.subTest(field=field):
                city = validate(case.parent)
                city[field] = city["terrain_sidewalks"]
                write_json(case.parent, city)
                data = read_json(asset_path(case.parent, city["map"]))
                reason = "Unsupported parent finish/runtime"
                if field == "lamp_props":
                    self.assertIn("lamp_preservation_required", {
                        blocker["code"] for blocker in assembly.parent_blockers(case.parent, city, data, True)})
                    reason = "Invalid lamp profile"
                with self.assertRaisesRegex(ValueError, reason):
                    assembly.eligible(case.parent, city, data, True)
                city.pop(field)
                write_json(case.parent, city)

    def test_zero_tile_contract_still_requires_native_inherited_render_and_lighting_proof(self):
        case, cache = fixture(self, with_tiles=False)
        output = case.folder / "expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        runner = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        runner.candidate = output / "city.json"
        def missing_lighting(command, **kwargs):
            result = runner.run_engine(command, **kwargs)
            if "res://tests/godot_generator_preservation.gd" in command:
                from pathlib import Path
                path = Path(command[-1])
                report = read_json(path)
                report.pop("lighting_preserved")
                write_json(path, report)
            return result
        review = case.folder / "native_missing"
        with patch.object(native.subprocess, "run", side_effect=missing_lighting):
            with self.assertRaisesRegex(ValueError, "preservation evidence"):
                native.verify(runner.candidate, runner.engine, review, case.parent)
        self.assertFalse(read_json(review / "verification.json")["passed"])
        review = case.folder / "native_good"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(runner.candidate, runner.engine, review, case.parent)
        native.check(runner.candidate, runner.engine, review / "verification.json", case.parent)
        self.assertEqual(receipt["terrain_sidewalks"]["tiles"], 0)
        self.assertTrue(receipt["inherited_visuals"]["lighting_preserved"])
        receipt["checks"] = [row for row in receipt["checks"] if row["check"] != "inherited_visuals"]
        write_json(review / "verification.json", receipt)
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(runner.candidate, runner.engine, review / "verification.json", case.parent)


if __name__ == "__main__":
    unittest.main()

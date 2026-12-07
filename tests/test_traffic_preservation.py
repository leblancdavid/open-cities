import copy
import unittest
from unittest.mock import patch

from tests.test_map_acquisition import BBOX
from tests import test_map_expansion_acquisition as sources
from tests.test_map_constrained_expansion import capture
from tests.test_source_baseline import fixture as imported_fixture
from tools import city_traffic_data as traffic, map_traffic_preservation as preservation
from tools import map_expansion_build as assembly, map_expansion as preflight, map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.fetch_osm import normalize
from tools.reconstruct import read_json, write_json


def fixture(owner, *, constrained=True, imported=True, conflict=False, historical=False):
    raw = copy.deepcopy(sources.RAW)
    raw["elements"][0]["nodes"] = [800, 501, 801]
    with patch.object(sources, "RAW", raw):
        case = imported_fixture(owner, constrained=constrained)
    if not imported:
        case.parent = case.folder/"parent/city.json"
    controls = [
        dict(type="node", id=501, lon=0, lat=0, tags=dict(highway="stop")),
        dict(type="node", id=801, lon=.00055, lat=0, tags=dict(highway="traffic_signals")),
        dict(type="node", id=999, lon=-.0003, lat=.0003, tags=dict(highway="give_way")),
    ]
    snapshot_raw = copy.deepcopy(case.raw)
    snapshot_raw["elements"].extend(controls)
    layout, _ = normalize(snapshot_raw, BBOX)
    if conflict or historical:
        road = next(row for row in layout["features"] if row["id"] == "osm/way/100")
        road["properties"].update(lanes="3", **{"lanes:forward": "1", "lanes:backward": "1"})
    folder = case.folder/"later_archive"
    layout_path, manifest_path = folder/"layout.geojson", folder/"manifest.json"
    write_json(layout_path, layout)
    write_json(manifest_path, read_json(case.source/"manifest.json"))
    output = case.folder/"traffic_parent"
    traffic.run(case.parent, layout_path, manifest_path, output)
    case.parent = output/"city.json"
    if historical:
        city = validate(case.parent)
        path = asset_path(case.parent, city["map"])
        data = read_json(path)
        next(row for row in data["roads"] if row["source_feature_id"] == "osm/way/100")["traffic"]["warnings"].append(
            "Directional lane counts disagree with total.")
        write_json(path, data)
        city["files"][city["map"]] = digest(path)
        write_json(case.parent, city)
    # These exact already-owned controls reappear in the expanded base capture.
    case.raw["elements"].extend(controls)
    case.raw["elements"].append(dict(type="node", id=990, lon=.001, lat=.001,
                                     tags=dict(highway="stop")))
    return case


class TrafficPreservationTests(unittest.TestCase):
    def test_repeated_expansion_preserves_historical_scope_and_new_base_controls(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        first = case.folder/"first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, first/"city.json", bounds, name="second_capture")
        second = case.folder/"second"
        result = assembly.build(first/"city.json", cache, second, preserve_reviewed=True)
        self.assertEqual(result["traffic_preservation"]["additional_base_control_ids"], ["osm/node/990"])
        native.preservation(first/"city.json", second/"city.json")

    def test_new_road_fact_conflicts_are_review_cases_not_silent_authority_merges(self):
        case = fixture(self, constrained=False, conflict=True)
        cache = capture(case, case.parent)
        output = case.folder/"conflict"
        with self.assertRaisesRegex(ValueError, "conflicts with the frozen traffic archive"):
            assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertFalse(output.exists())

    def test_changed_or_unknown_control_evidence_in_the_old_area_is_still_blocked(self):
        case = fixture(self)
        next(row for row in case.raw["elements"] if row["id"] == 501)["tags"]["highway"] = "give_way"
        case.raw["elements"].append(dict(type="node", id=888, lon=.0001, lat=.0004,
                                         tags=dict(highway="stop")))
        cache = capture(case, case.parent)
        report = preflight.plan(case.parent, read_json(cache)["bbox"], cache.parent/"layout.geojson",
                                cache.parent/"manifest.json")
        self.assertEqual(report["source_diff"]["added_in_inherited_area"], ["osm/node/501", "osm/node/888"])
        with self.assertRaises(ValueError):
            assembly.build(case.parent, cache, case.folder/"blocked", preserve_reviewed=True)

    def test_moving_archived_control_into_new_geography_does_not_evade_source_review(self):
        case = fixture(self)
        control = next(row for row in case.raw["elements"] if row["id"] == 999)
        control.update(lon=.0011, lat=.0012)
        cache = capture(case, case.parent)
        report = preflight.plan(case.parent, read_json(cache)["bbox"], cache.parent/"layout.geojson",
                                cache.parent/"manifest.json")
        self.assertTrue(any(row["code"] == "traffic_source_changed" and row.get("feature_id") == "osm/node/999"
                            for row in report["blockers"]))
        with self.assertRaises(ValueError):
            assembly.build(case.parent, cache, case.folder/"relocated", preserve_reviewed=True)

    def test_historical_warning_is_pinned_without_changing_mapped_lane_facts(self):
        case = fixture(self, historical=True)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = preservation.inventory(case.parent, city, data)
        self.assertEqual(proof["retained_historical_warning_road_ids"], ["osm/way/100/line/0"])
        actual = next(row for row in data["roads"] if row["source_feature_id"] == "osm/way/100")["traffic"]
        self.assertIsNone(actual["lanes"]["both_ways"])
        modified = copy.deepcopy(data)
        modified["roads"][0]["traffic"]["warnings"].append("invented diagnostic")
        with self.assertRaises(ValueError):
            preservation.inventory(case.parent, city, modified)
        from tools import map_constrained_preservation as constrained
        geometry = copy.deepcopy(data)
        next(row for row in geometry["roads"] if row["source_feature_id"] == "osm/way/100")["centerline"][0][1] += .1
        with self.assertRaisesRegex(ValueError, "profile"):
            constrained.check_replay(constrained.inventory(case.parent, city, data), data, geometry,
                                     traffic_road_ids=proof["historical_road_ids"])
        cache = capture(case, case.parent)
        output = case.folder/"historic"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        native.preservation(case.parent, output/"city.json")

    def test_missing_hashed_archive_budget_stops_and_forged_report_counts_are_refused(self):
        case = fixture(self, constrained=False)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        changed = copy.deepcopy(city)
        changed["files"].pop("traffic_data/source_layout.geojson")
        with self.assertRaisesRegex(ValueError, "hashed"):
            preservation.inventory(case.parent, changed, data)
        with patch.object(preservation, "policy", return_value=dict(preservation.policy(), maximum_source_features=1)):
            with self.assertRaisesRegex(ValueError, "budget"):
                preservation.inventory(case.parent, city, data)
        path = asset_path(case.parent, city["traffic_data"])
        report = read_json(path)
        report["control_counts"]["stop"] += 1
        write_json(path, report)
        city["files"][city["traffic_data"]] = digest(path)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "counts"):
            preservation.inventory(case.parent, city, data)

    def test_tampered_association_position_and_rehashed_missing_proof_are_rejected(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        for mode in ("association", "position", "facts"):
            modified = copy.deepcopy(data)
            if mode == "association":
                modified["traffic_controls"][0]["exported_road_ids"] = []
            elif mode == "position":
                modified["traffic_controls"][0]["position"][0] += .01
            else:
                modified["roads"][0]["traffic"]["lanes"]["total"] = 12
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                preservation.inventory(case.parent, city, modified)
        cache = capture(case, case.parent)
        output = case.folder/"proof"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        candidate = validate(path)
        report_path = output/candidate["expansion"]
        report = read_json(report_path)
        report.pop("traffic_preservation")
        write_json(report_path, report)
        candidate["files"][candidate["expansion"]] = digest(report_path)
        write_json(path, candidate)
        with self.assertRaisesRegex(ValueError, "traffic archive preservation"):
            native.preservation(case.parent, path)

    def test_generator_owned_at_grade_receipt_requires_the_traffic_render_gate(self):
        from tests.test_map_native_validation import NativeValidationTests
        case = fixture(self, constrained=False, imported=False)
        cache = capture(case, case.parent)
        output = case.folder/"generator_traffic"
        result = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertNotIn("source_baseline", result)
        runner = NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.calls, runner.candidate = [], output/"city.json"
        engine = case.folder/"mock_godot.exe"
        engine.write_bytes(b"mock engine")
        review = case.folder/"native"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(runner.candidate, engine, review, parent=case.parent)
        self.assertEqual(native.check(runner.candidate, engine, review/"verification.json", parent=case.parent), receipt)
        receipt["checks"] = [row for row in receipt["checks"] if row["check"] != "inherited_visuals"]
        write_json(review/"verification.json", receipt)
        with self.assertRaisesRegex(ValueError, "verification"):
            native.check(runner.candidate, engine, review/"verification.json", parent=case.parent)

    def test_coordinator_resumes_the_complete_multi_archive_batch(self):
        from tests.test_map_constrained_expansion import BOUNDS
        from tools import map_acquisition as acquisition, map_generator as generator
        case = fixture(self)
        job = case.folder/"traffic_job"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.expand(case.parent, BOUNDS, job, allow_download=True, preserve_reviewed=True)
        self.assertEqual(state["status"], "candidate_ready")
        path = generator.export(job, case.folder/"traffic_export")
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            generator.resume(job)
        native.preservation(case.parent, path)

    def test_batch_preserves_later_archive_and_recognizes_exact_source_carry_over(self):
        case = fixture(self)
        old = validate(case.parent)
        before = read_json(asset_path(case.parent, old["map"]))
        proof = preservation.inventory(case.parent, old, before)
        self.assertEqual(len(proof["archived_control_ids"]), 3)
        cache = capture(case, case.parent)
        output = case.folder/"expanded"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["traffic_preservation"], proof)
        city = validate(output/"city.json")
        after = read_json(asset_path(output/"city.json", city["map"]))
        self.assertEqual(after["traffic_controls"][:3], before["traffic_controls"])
        self.assertEqual(len(after["traffic_controls"]), 4)
        self.assertEqual(city["traffic_data"], old["traffic_data"])
        self.assertLessEqual(old["files"].items(), city["files"].items())
        assessment = preflight.plan(case.parent, read_json(cache)["bbox"], cache.parent/"layout.geojson",
                                    cache.parent/"manifest.json")
        self.assertEqual(assessment["source_diff"]["retained_traffic_controls"],
                         ["osm/node/501", "osm/node/801", "osm/node/999"])
        self.assertFalse(assessment["source_diff"]["added_in_inherited_area"])
        native.preservation(case.parent, output/"city.json")


if __name__ == "__main__":
    unittest.main()

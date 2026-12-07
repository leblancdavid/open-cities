import copy
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import fixture as coordinated_fixture, capture
from tools import map_expansion_build as assembly, map_generator as generator, map_native_validation as native
from tools import map_source_baseline as baseline, map_acquisition as acquisition
from tools.city_package import asset_path, build as package_build, digest, validate
from tools.map_layout import run as layout_run
from tools.reconstruct import read_json, write_json


def fixture(owner, *, constrained=True):
    if constrained:
        case = coordinated_fixture(owner, double=True)
    else:
        from tests.test_map_expansion_build import fixture as at_grade_fixture
        case, _ = at_grade_fixture(owner)
        road = next(row for row in case.raw["elements"] if row["id"] == 100)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = -.0012, .0016
    old = validate(case.parent)
    config = read_json(asset_path(case.parent, old["map"]))["config"]
    layout = case.folder/"legacy_layout"
    layout_run(case.source/"layout.geojson", case.source/"manifest.json", layout, config)
    output = case.folder/"legacy_import"
    package_build(layout, output, "static_import_fixture", "Invented static imported baseline")
    case.parent = output/"city.json"
    assert "generator.json" not in validate(case.parent)["files"]
    return case


class SourceBaselineTests(unittest.TestCase):
    def test_at_grade_native_receipts_require_inherited_render_gate(self):
        from tests.test_map_native_validation import NativeValidationTests
        case = fixture(self, constrained=False)
        cache = capture(case, case.parent)
        output = case.folder/"expanded_static"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        runner = NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.calls, runner.candidate = [], output/"city.json"
        engine = case.folder/"mock_godot.exe"
        engine.write_bytes(b"synthetic native")
        review = case.folder/"native"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(runner.candidate, engine, review, parent=case.parent)
        self.assertIn("inherited_visuals", {row["check"] for row in receipt["checks"]})
        self.assertEqual(native.check(runner.candidate, engine, review/"verification.json", parent=case.parent), receipt)
        receipt["checks"] = [row for row in receipt["checks"] if row["check"] != "inherited_visuals"]
        write_json(review/"verification.json", receipt)
        with self.assertRaisesRegex(ValueError, "verification"):
            native.check(runner.candidate, engine, review/"verification.json", parent=case.parent)

    def test_static_import_expansion_pins_sources_and_never_fabricates_generator_history(self):
        for constrained in (False, True):
            with self.subTest(constrained=constrained):
                case = fixture(self, constrained=constrained)
                cache = capture(case, case.parent)
                before = generator.tree_hashes(case.parent.parent)
                output = case.folder/"expanded_static"
                report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
                proof = report["source_baseline"]
                self.assertFalse(proof["generator_provenance_claimed"])
                self.assertTrue(proof["scan_complete"])
                self.assertGreater(proof["source_count"], 0)
                self.assertEqual(before, generator.tree_hashes(case.parent.parent))
                city = validate(output/"city.json")
                self.assertNotIn("generator.json", city["files"])
                self.assertLessEqual(validate(case.parent)["files"].items(), city["files"].items())
                native.preservation(case.parent, output/"city.json")

    def test_reordered_repeated_expansion_preserves_the_legacy_baseline(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        first = case.folder/"first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, first/"city.json", bounds, name="second")
        second = case.folder/"second_output"
        assembly.build(first/"city.json", cache, second, preserve_reviewed=True)
        native.preservation(first/"city.json", second/"city.json")

    def test_coordinator_resume_and_export_include_the_same_non_generator_proof(self):
        from tests.test_map_constrained_expansion import BOUNDS
        case = fixture(self)
        job = case.folder/"coordinator"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.expand(case.parent, BOUNDS, job, allow_download=True, preserve_reviewed=True)
        self.assertEqual(state["status"], "candidate_ready")
        path = generator.export(job, case.folder/"exported_static")
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            generator.resume(job)
        native.preservation(case.parent, path)
        self.assertNotIn("generator.json", validate(path)["files"])

    def test_unreviewed_unknown_map_missing_sources_and_changed_horizontal_bindings_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        with self.assertRaisesRegex(ValueError, "generator-owned"):
            assembly.eligible(case.parent, city, data)
        for mode in ("unknown", "building", "road", "missing"):
            with self.subTest(mode=mode):
                changed = copy.deepcopy(data)
                if mode == "unknown":
                    changed["unrecognized_controller"] = {"enabled": True}
                elif mode == "building":
                    changed["buildings"][0]["footprint"][0][0] += 1
                elif mode == "road":
                    changed["roads"][0]["centerline"][0][0] += 1
                else:
                    changed["buildings"][0]["source_feature_id"] = "missing/source"
                with self.assertRaises(ValueError):
                    baseline.inventory(case.parent, city, changed)

    def test_native_refuses_missing_or_rehashed_forged_baseline_proof(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        output = case.folder/"expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city = validate(path)
        report_path = output/city["expansion"]
        original = report_path.read_bytes()
        for mode in ("missing", "forged"):
            with self.subTest(mode=mode):
                try:
                    report = read_json(report_path)
                    if mode == "missing":
                        report.pop("source_baseline")
                    else:
                        report["source_baseline"]["generator_provenance_claimed"] = True
                    write_json(report_path, report)
                    altered = copy.deepcopy(city)
                    altered["files"][city["expansion"]] = digest(report_path)
                    write_json(path, altered)
                    with self.assertRaisesRegex(ValueError, "baseline"):
                        native.preservation(case.parent, path)
                finally:
                    report_path.write_bytes(original)
                    write_json(path, city)


if __name__ == "__main__":
    unittest.main()

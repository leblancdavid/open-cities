import copy
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture
from tools import ground_finish, map_expansion_build as assembly, map_native_validation as native
from tools import map_ground_finish_archive as archive, scenery_materials
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.surface_policy import signature


def fixture(owner, *, legacy=False):
    case = constrained_fixture(owner, double=True)
    audited = case.folder/"audited"
    scenery_materials.build(case.parent, audited, retrofit=True)
    output = case.folder/"unchanged"
    ground_finish.build(audited/"city.json", output)
    case.parent = output/"city.json"
    city = validate(case.parent)
    path = asset_path(case.parent, city[archive.FIELD])
    if legacy:
        report = read_json(path)
        del report["source_coverage"]
        write_json(path, report)
        city["files"][city[archive.FIELD]] = digest(path)
    # A distinct later material choice must survive; the historical no-op
    # report is no longer the active coverage report.
    coverage = read_json(asset_path(case.parent, city["scenery_finish"]))
    row = next(row for row in coverage["assignments"] if row["scope"] == "base" and row["mesh"] == "mapped_roads")
    row["selection"]["strength"] = .2
    row["definition_sha256"] = signature(row["selection"])
    path = output/"later_coverage.json"
    write_json(path, coverage)
    city["scenery_finish"] = path.name
    city["files"][path.name] = digest(path)
    write_json(case.parent, city)
    return case, copy.deepcopy(row)


class GroundFinishArchiveTests(unittest.TestCase):
    def test_legacy_archive_and_later_materials_survive_reordered_repeat(self):
        case, current = fixture(self, legacy=True)
        city = validate(case.parent)
        proof = archive.inventory(case.parent, city)
        self.assertTrue(proof["source_coverage"].startswith("scenery_finish/"))
        self.assertNotEqual(proof["coverage"], city["scenery_finish"])
        self.assertFalse(proof["historical_verification_reused"])
        data = read_json(asset_path(case.parent, city["map"]))
        self.assertTrue(assembly.parent_blockers(case.parent, city, data))

        cache = capture(case, case.parent)
        first = case.folder/"first"
        with patch.object(ground_finish, "build", side_effect=AssertionError("historical finish replay")):
            report = assembly.build(case.parent, cache, first, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][archive.FIELD], proof)
        manifest = first/"city.json"
        result = validate(manifest)
        self.assertLessEqual(city["files"].items(), result["files"].items())
        coverage = read_json(asset_path(manifest, result["scenery_finish"]))
        self.assertIn(dict(current, scene=result["scene"]), coverage["assignments"])
        native.preservation(case.parent, manifest)

        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, manifest, bounds, name="repeat")
        output = case.folder/"expanded_again"
        report = assembly.build(manifest, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][archive.FIELD], proof)
        repeated = output/"city.json"
        native.preservation(manifest, repeated)
        result = validate(repeated)
        event = asset_path(repeated, result["expansion"])
        report["reviewed_preservation"]["finish_contracts"][archive.FIELD]["historical_verification_reused"] = True
        write_json(event, report)
        result["files"][result["expansion"]] = digest(event)
        write_json(repeated, result)
        with self.assertRaisesRegex(ValueError, "Reviewed preservation inventory"):
            native.preservation(manifest, repeated)

    def test_pinned_input_and_rehashed_false_noop_claims(self):
        case, _ = fixture(self)
        city = validate(case.parent)
        proof = archive.inventory(case.parent, city)
        report_name, coverage_name = (proof[key] for key in ("report", "coverage"))
        for name, edit, expected in (
                (report_name, lambda doc: doc.update(changed_surfaces=[{"mesh": "paving"}]), "no-op"),
                (report_name, lambda doc: doc.update(paving={}), "no-op"),
                (report_name, lambda doc: doc["source_coverage"].update(path=coverage_name), "Pinned"),
                (coverage_name, lambda doc: doc["coverage"][0].update(status="changed"), "Pinned"),
        ):
            with self.subTest(name=name, expected=expected):
                path = asset_path(case.parent, name)
                frozen = path.read_bytes()
                try:
                    value = read_json(path)
                    edit(value)
                    write_json(path, value)
                    changed = copy.deepcopy(city)
                    changed["files"][name] = digest(path)
                    with self.assertRaisesRegex(ValueError, expected):
                        archive.inventory(case.parent, changed)
                finally:
                    path.write_bytes(frozen)
        for name in (report_name, coverage_name, proof["source_coverage"]):
            missing = copy.deepcopy(city)
            del missing["files"][name]
            with self.assertRaisesRegex(ValueError, "repair evidence|Pinned|report and coverage output"):
                archive.inventory(case.parent, missing)

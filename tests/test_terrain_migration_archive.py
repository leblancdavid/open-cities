import shutil
import unittest

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture
from tools import city_elevation, map_expansion_build as assembly, map_native_validation as native
from tools import map_terrain_migration_archive as archive
from tools.city_package import asset_path, build as package_build, digest, validate
from tools.map_layout import run as layout_run
from tools.reconstruct import read_json, write_json


def fixture(owner):
    case = constrained_fixture(owner, double=True)
    city = validate(case.parent)
    config = read_json(asset_path(case.parent, city["map"]))["config"]
    source = case.folder/"flat_source"
    source.mkdir()
    layout = source/"layout.geojson"
    shutil.copyfile(case.source/"layout.geojson", layout)
    manifest = read_json(case.source/"manifest.json")
    elevation = case.source/manifest.pop("elevation")
    write_json(source/"manifest.json", manifest)
    layout_run(layout, source/"manifest.json", case.folder/"flat_layout", config)
    flat = case.folder/"flat_city"
    package_build(case.folder/"flat_layout", flat, "terrain_archive_fixture", "Terrain archive fixture")
    output = case.folder/"migrated_city"
    city_elevation.build(flat/"city.json", output, elevation)
    case.parent = output/"city.json"
    return case


class TerrainMigrationArchiveTests(unittest.TestCase):
    def test_expansion_and_reordered_repeat_preserve_archive(self):
        case = fixture(self)
        old = validate(case.parent)
        before = read_json(asset_path(case.parent, old["map"]))
        proof = archive.inventory(case.parent, old, before)
        cache = capture(case, case.parent)
        output = case.folder/"expanded"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][archive.FIELD], proof)
        path = output/"city.json"
        self.assertLessEqual(old["files"].items(), validate(path)["files"].items())
        native.preservation(case.parent, path)

        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, path, bounds, name="repeat")
        second = case.folder/"second"
        report = assembly.build(path, cache, second, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][archive.FIELD], proof)
        result = second/"city.json"
        native.preservation(path, result)
        city = validate(result)
        report["reviewed_preservation"]["finish_contracts"][archive.FIELD]["historical_verification_reused"] = True
        evidence = asset_path(result, city["expansion"])
        write_json(evidence, report)
        city["files"][city["expansion"]] = digest(evidence)
        write_json(result, city)
        with self.assertRaisesRegex(ValueError, "Reviewed preservation inventory"):
            native.preservation(path, result)

    def test_rehashed_report_cannot_claim_a_different_baseline(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        path = asset_path(case.parent, city[archive.FIELD])
        report = read_json(path)
        report["source_city_sha256"] = "0"*64
        write_json(path, report)
        city["files"][city[archive.FIELD]] = digest(path)
        write_json(case.parent, city)
        blockers = assembly.parent_blockers(case.parent, validate(case.parent), data, preserve_reviewed=True)
        self.assertTrue(any(row["code"] == "terrain_migration_archive_required" for row in blockers))

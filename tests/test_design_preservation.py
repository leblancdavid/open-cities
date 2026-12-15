import copy
import shutil
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as fixtures
from tests.test_map_constrained_expansion import capture
from tools import city_design, map_design_preservation as design, map_expansion_build as assembly
from tools import map_native_validation as native
from tools.city_package import asset_path, build as package_build, digest, validate
from tools.map_layout import run as layout_run
from tools.reconstruct import ROOT, read_json, write_json

BOUNDS = [-.0012, -.0008, .0016, .0015]


def fixture(owner):
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    raw = copy.deepcopy(fixtures.RAW)
    raw["elements"].append(dict(type="way", id=201, tags={"building": "yes"}, geometry=[
        dict(lon=x, lat=y) for x, y in [(-.00035, .00014), (-.00021, .00014),
                                      (-.00021, .00029), (-.00035, .00029), (-.00035, .00014)]]))
    with patch.object(fixtures, "RAW", raw):
        case.setUp()
    # The historical producer requires flat ground. Preserve its genuine
    # archives alongside the later DEM fixture, as a rigidly lifted finish.
    source = case.folder/"flat_source"
    source.mkdir()
    layout = source/"layout.geojson"
    shutil.copyfile(case.source/"layout.geojson", layout)
    manifest = read_json(case.source/"manifest.json")
    manifest.pop("elevation")
    write_json(source/"manifest.json", manifest)
    layout_run(layout, source/"manifest.json", case.folder/"flat_layout", read_json(ROOT/"config/map.json"))
    package_build(case.folder/"flat_layout", case.folder/"flat_package", "design_fixture", "Design archive fixture")
    designed = case.folder/"flat_package/city.json"
    for index, identity in enumerate(("osm/way/101", "osm/way/201")):
        manifest = validate(designed)
        data = read_json(asset_path(designed, manifest["map"]))
        row = next(row for row in data["buildings"] if row["id"] == identity)
        x, y, z = [sum(p[i] for p in row["footprint"])/len(row["footprint"]) for i in range(3)]
        view = dict(name="Facade", position=[x+18, y+6, z+22], target=[x, y+4, z], fov=60)
        path = case.folder/f"plan_{index}.json"
        write_json(path, dict(schema_version=1, buildings=[
            dict(building_id=identity, style="banded_commercial", front_edge=0)], capture_views=[view]))
        output = case.folder/f"designed_{index}"
        city_design.run(designed, path, output, True)
        designed = output/"city.json"
    city = validate(case.parent)
    historical = validate(designed)
    for relative in [historical["map"], historical["scene"], historical["attribution"],
                     *(name for name in historical["files"] if name.startswith("design/"))]:
        path = case.parent.parent/relative
        if relative in city["files"] and city["files"][relative] != historical["files"][relative]:
            # Input paths may coincide; the historical report binds by hash.
            relative = "before_elevation/"+relative
            path = case.parent.parent/relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(designed, relative.removeprefix("before_elevation/")), path)
        city["files"][relative] = digest(path)
    data = read_json(asset_path(case.parent, city["map"]))
    floors = {row["id"]: row["footprint"][0][1] for row in data["buildings"]}
    city["visual_overrides"] = historical["visual_overrides"]
    for row in city["visual_overrides"]:
        row["translation"][1] += floors[row["building_id"]]
    city["design_passes"] = historical["design_passes"]
    city["design_views"] = historical["design_views"]
    city["design_views"].append(dict(city["design_views"][0], fov=55))
    write_json(case.parent, city)
    road = case.raw["elements"][0]["geometry"]
    road[0]["lon"], road[-1]["lon"] = BOUNDS[0], BOUNDS[2]
    case.raw["elements"].append(dict(type="way", id=203, tags={"highway": "residential"},
        geometry=[dict(lon=.0011, lat=-.00062), dict(lon=.0013, lat=-.00062)]))
    return case


class HistoricalDesignTests(unittest.TestCase):
    def test_expansion_and_repeat_keep_archived_passes_and_ordered_camera_labels(self):
        case = fixture(self)
        old = validate(case.parent)
        before = read_json(asset_path(case.parent, old["map"]))
        expected = design.inventory(case.parent, old, before)
        self.assertEqual(len(expected["passes"]), 2)
        self.assertEqual((expected["view_count"], expected["matched_capture_count"], expected["uncaptured_view_count"]),
                         (3, 2, 1))
        cache = capture(case, case.parent, BOUNDS)
        output = case.folder/"expanded"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"]["historical_design"], expected)
        path = output/"city.json"
        city = validate(path)
        self.assertEqual(city["design_views"], old["design_views"])
        self.assertEqual(city["design_passes"], old["design_passes"])
        self.assertNotIn("inspection_views", city)
        self.assertLessEqual(old["files"].items(), city["files"].items())
        native.preservation(case.parent, path)

        case.raw["elements"].reverse()
        bounds = [-.0017, -.001, .0021, .0019]
        road = next(row for row in case.raw["elements"] if row["id"] == 100)["geometry"]
        road[0]["lon"], road[-1]["lon"] = bounds[0], bounds[2]
        case.raw["elements"].append(dict(type="way", id=204, tags={"highway": "residential"},
            geometry=[dict(lon=.0017, lat=-.00088), dict(lon=.00195, lat=-.00088)]))
        cache = capture(case, path, bounds, name="repeat")
        second = case.folder/"second"
        repeated = assembly.build(path, cache, second, preserve_reviewed=True)
        self.assertEqual(repeated["reviewed_preservation"]["finish_contracts"]["historical_design"], expected)
        native.preservation(path, second/"city.json")

    def test_broken_archive_bindings_streets_and_invalid_cameras_block(self):
        case = fixture(self)
        original = validate(case.parent)
        data = read_json(asset_path(case.parent, original["map"]))
        report_path = asset_path(case.parent, original["design_passes"][0]["report"])
        payload = report_path.read_bytes()
        for mode in ("archive", "street", "association", "camera"):
            with self.subTest(mode=mode):
                city = copy.deepcopy(original)
                try:
                    if mode == "camera":
                        city["design_views"][0]["fov"] = float("nan")
                    else:
                        report = read_json(report_path)
                        if mode == "archive":
                            report["base_scene_sha256"] = "0"*64
                        elif mode == "street":
                            report["streets"] = {}
                        else:
                            report["buildings"][0]["config"]["front_edge"] = 1
                        write_json(report_path, report)
                        city["files"][city["design_passes"][0]["report"]] = digest(report_path)
                    with self.assertRaises(ValueError):
                        design.inventory(case.parent, city, data)
                    self.assertTrue(any(item["code"] == "historical_design_preservation_required"
                                        for item in assembly.parent_blockers(case.parent, city, data, True)))
                finally:
                    report_path.write_bytes(payload)

    def test_receipt_requires_matched_cameras_and_refuses_edited_view_descriptors(self):
        from tests.test_map_native_validation import NativeValidationTests

        case = fixture(self)
        cache = capture(case, case.parent, BOUNDS)
        output = case.folder/"expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        runner = NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.calls, runner.candidate = [], path
        engine = case.folder/"mock_godot.exe"
        engine.write_bytes(b"synthetic engine")
        review = case.folder/"native"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(path, engine, review, parent=case.parent)
        receipt_path = review/"verification.json"
        self.assertEqual(native.check(path, engine, receipt_path, parent=case.parent), receipt)
        receipt["artifacts"].pop("baseline/legacy_design_00.png")
        write_json(receipt_path, receipt)
        with self.assertRaisesRegex(ValueError, "matched historical design camera"):
            native.check(path, engine, receipt_path, parent=case.parent)
        city = validate(path)
        city["design_views"].reverse()
        write_json(path, city)
        with self.assertRaisesRegex(ValueError, "finish contract reference"):
            native.preservation(case.parent, path)

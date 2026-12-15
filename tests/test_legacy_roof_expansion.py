import copy
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture
from tests import test_map_expansion_acquisition as fixtures
from tools import building_templates, map_expansion_build as assembly, map_legacy_roofs as legacy
from tools import map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.city_coverage import inventory as coverage_inventory

BOUNDS = [-.0012, -.0008, .0016, .0015]


def roof(identity, x, y, kind):
    return dict(type="way", id=identity, tags={"building": kind}, geometry=[
        dict(lon=lon, lat=lat) for lon, lat in
        [(x, y), (x+.00008, y), (x+.00008, y+.00007), (x, y+.00007), (x, y)]])


def fixture(owner):
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    raw = copy.deepcopy(fixtures.RAW)
    raw["elements"] += [roof(301, -.0003, .0002, "roof"), roof(302, .00024, -.0002, "carport")]
    classify = building_templates.classify

    def legacy_classify(tags):
        # Reproduce the pre-omission importer path only for the fixture parent.
        return ("generic", "legacy fixture") if classify(tags)[0] == "roof_only" else classify(tags)

    with patch.object(fixtures, "RAW", raw), patch.object(building_templates, "classify", legacy_classify):
        case.setUp()
    road = case.raw["elements"][0]["geometry"]
    road[0]["lon"], road[-1]["lon"] = BOUNDS[0], BOUNDS[2]
    case.raw["elements"] += [roof(303, .0011, .0011, "roof"), roof(304, .0012, -.00065, "canopy")]
    return case


class LegacyRoofExpansionTests(unittest.TestCase):
    def test_batched_preservation_keeps_old_collision_and_omits_new_open_structures(self):
        case = fixture(self)
        old = validate(case.parent)
        before = read_json(asset_path(case.parent, old["map"]))
        proof = legacy.inventory(case.parent, old, before)
        self.assertEqual(set(proof["records"]), {"osm/way/301", "osm/way/302"})
        cache = capture(case, case.parent, BOUNDS)
        output = case.folder/"expanded"
        with self.assertRaisesRegex(ValueError, "preserve-reviewed"):
            assembly.build(case.parent, cache, output)
        record = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(record["legacy_roof_preservation"], proof)
        self.assertEqual(record["added_open_structures"], ["osm/way/303", "osm/way/304"])
        path = output/"city.json"
        city = validate(path)
        after = read_json(asset_path(path, city["map"]))
        self.assertEqual(legacy.rows(before), legacy.rows(after))
        self.assertFalse({"osm/way/301", "osm/way/302"} & {row["id"] for row in after["skipped"]})
        records, _ = coverage_inventory(path, city, after)
        self.assertEqual({row["id"] for row in records if row["basis"] == "legacy_enclosed_roof_blockout"},
                         {"osm/way/301", "osm/way/302"})
        overlapping = copy.deepcopy(after)
        blockout = legacy.rows(before)[0]
        overlapping["road_collision_faces"].extend(
            [[blockout["footprint"][i] for i in tri] for tri in blockout["collision_triangles"]])
        with self.assertRaisesRegex(ValueError, "paving conflicts"):
            legacy.check_added_paving(before, overlapping)
        native.preservation(case.parent, path)

        case.raw["elements"].reverse()
        bounds = [-.0017, -.001, .0021, .0019]
        road = next(row for row in case.raw["elements"] if row["id"] == 100)["geometry"]
        road[0]["lon"], road[-1]["lon"] = bounds[0], bounds[2]
        case.raw["elements"] += [roof(305, .0018, -.00085, "roof"), roof(306, .0018, .0017, "roof")]
        cache = capture(case, path, bounds, name="repeat")
        second = case.folder/"second"
        repeated = assembly.build(path, cache, second, preserve_reviewed=True)
        self.assertEqual(repeated["legacy_roof_preservation"], proof)
        native.preservation(path, second/"city.json")

    def test_ambiguous_bindings_and_edited_source_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        broken = copy.deepcopy(data)
        legacy.rows(broken)[0]["collision_triangles"].pop()
        with self.assertRaisesRegex(ValueError, "collider"):
            legacy.inventory(case.parent, city, broken)
        row = next(row for row in case.raw["elements"] if row["id"] == 301)
        row["tags"]["height"] = "5"
        cache = capture(case, case.parent, BOUNDS)
        output = case.folder/"changed"
        with self.assertRaisesRegex(ValueError, "source_changed"):
            assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertFalse(output.exists())

    def test_native_rejects_rehashed_forged_legacy_inventory(self):
        case = fixture(self)
        cache = capture(case, case.parent, BOUNDS)
        output = case.folder/"candidate"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city = validate(path)
        report = asset_path(path, city["expansion"])
        data = read_json(report)
        data["legacy_roof_preservation"]["records"].pop("osm/way/301")
        write_json(report, data)
        city["files"][city["expansion"]] = digest(report)
        write_json(path, city)
        with self.assertRaisesRegex(ValueError, "legacy roof preservation inventory"):
            native.preservation(case.parent, path)

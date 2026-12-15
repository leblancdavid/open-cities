import copy
from pathlib import PurePosixPath
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture, fixtures
from tests.test_map_facade_relief_preservation import FIRST_BOUNDS, building
from tests.test_map_window_shade_preservation import install_shell, repeat_capture
from tools import city_frontage, map_expansion_build, map_frontage_preservation as frontage, map_native_validation
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.scenery_materials import audit


def fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    raw["elements"].extend([
        building(105, -.00043, .00012, -.00026, .00031),
        building(106, -.00046, -.00042, -.00029, -.00025),
    ])
    for row in raw["elements"]:
        if row["id"] in (101, 105, 106):
            row["tags"]["height"] = "13"
    with patch.object(fixtures, "RAW", raw):
        case = constrained_fixture(owner, double=True)
    for identity, style in ((101, "brick_retail"), (105, "light_storefront"), (106, "parking_concrete")):
        install_shell(case.parent, identity, style)
    city = validate(case.parent)
    for entry in city["visual_overrides"]:
        relative = (PurePosixPath(entry["scene"]).parent/"design.json").as_posix()
        file = asset_path(case.parent, relative)
        design = read_json(file)
        write_json(file, dict(design, source_height_m=design["height_m"], source_height_basis="synthetic height"))
        city["files"][relative] = digest(file)
    write_json(case.parent, city)
    output = case.folder/"frontage_candidate"
    city_frontage.run(case.parent, output, acknowledge=True)
    case.parent = output/"city.json"
    city = validate(case.parent)
    coverage = output/"coverage.json"
    write_json(coverage, audit(case.parent))
    city["scenery_finish"] = coverage.name
    city["files"][coverage.name] = digest(coverage)
    write_json(case.parent, city)
    case.raw["elements"].append(building(107, .00226, .00012, .00239, .00025))
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][-1]["lon"] = FIRST_BOUNDS[2]
    return case


class FrontagePreservationTests(unittest.TestCase):
    def test_full_batch_through_initial_and_reordered_repeat_expansion(self):
        case = fixture(self)
        city = validate(case.parent)
        proof = frontage.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertEqual(len(proof["hosts"]), 2)
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_frontage, "run", side_effect=AssertionError("frontage retrofit replay")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, FIRST_BOUNDS),
                                               first, preserve_reviewed=True)
            path = first/"city.json"
            self.assertGreater(result["counts"]["added_buildings"], 0)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["frontage"], proof)
            self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
            map_native_validation.preservation(case.parent, path)
            result = map_expansion_build.build(path, repeat_capture(case, path), second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["frontage"], proof)
            map_native_validation.preservation(path, second/"city.json")

    def test_missing_evidence_moved_host_and_rehashed_overlay_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        missing = copy.deepcopy(city)
        del missing["files"][frontage.ATTRIBUTION]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            frontage.inventory(case.parent, missing, data)
        moved = copy.deepcopy(city)
        moved["visual_overrides"][0]["translation"][1] += .3
        with self.assertRaisesRegex(ValueError, "rigid transform|installed regularized design"):
            frontage.inventory(case.parent, moved, data)
        path = asset_path(case.parent, frontage.SCENE)
        doc = read_json(path)
        doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .23
        write_json(path, doc)
        city["files"][frontage.SCENE] = digest(path)
        with self.assertRaisesRegex(ValueError, "overlay geometry or base material"):
            frontage.inventory(case.parent, city, data)

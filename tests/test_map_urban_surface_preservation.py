import copy
from pathlib import PurePosixPath
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture, fixtures
from tests.test_map_facade_relief_preservation import FIRST_BOUNDS, building
from tests.test_map_window_shade_preservation import repeat_capture
from tools import city_urban_surfaces, map_expansion_build, map_native_validation
from tools import map_urban_surface_preservation as urban
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


def fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    raw["elements"].extend([
        building(105, -.00043, .00012, -.00026, .00031),
        building(106, -.00046, -.00042, -.00029, -.00025),
    ])
    raw["elements"][-1]["tags"]["height"] = "3"
    with patch.object(fixtures, "RAW", raw):
        case = constrained_fixture(owner, double=True)
    profile = case.folder/"urban_profile.json"
    write_json(profile, dict(city_urban_surfaces.policy(), minimum_building_area_m2=100, minimum_building_height_m=4))
    output = case.folder/"urban"
    city_urban_surfaces.build(case.parent, output, profile)
    case.parent = output/"city.json"
    case.raw["elements"].append(building(107, .00226, .00012, .00239, .00025))
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][-1]["lon"] = FIRST_BOUNDS[2]
    return case


class UrbanSurfacePreservationTests(unittest.TestCase):
    def test_aprons_retained_through_reordered_repeat_expansion(self):
        case = fixture(self)
        city = validate(case.parent)
        report = read_json(asset_path(case.parent, city[urban.FIELD]))
        self.assertEqual(len(report["placements"]), 2)
        self.assertEqual(len(report["skipped"]), 1)
        proof = urban.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        first, second = case.folder/"first", case.folder/"second"
        path = first/"city.json"
        cache = capture(case, case.parent, FIRST_BOUNDS)
        with patch.object(city_urban_surfaces, "build", side_effect=AssertionError("urban surfacing replay")):
            result = map_expansion_build.build(case.parent, cache, first, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"][urban.FIELD], proof)
            self.assertGreater(result["counts"]["added_buildings"], 0)
            self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
            map_native_validation.preservation(case.parent, path)
            result = map_expansion_build.build(path, repeat_capture(case, path), second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"][urban.FIELD], proof)
            map_native_validation.preservation(path, second/"city.json")

    def test_rehashed_material_missing_coverage_and_changed_support_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        row = read_json(asset_path(case.parent, city[urban.FIELD]))["placements"][0]
        missing = copy.deepcopy(city)
        del missing["files"][(PurePosixPath(city[urban.FIELD]).parent/"scenery_finish.json").as_posix()]
        with self.assertRaisesRegex(ValueError, "complete active batch"):
            urban.inventory(case.parent, missing, data)
        ground = city_urban_surfaces.ground_faces(case.parent, city)
        ground[:, :, 1] += .04
        with patch.object(urban, "ground_faces", return_value=ground):
            with self.assertRaisesRegex(ValueError, "ground support"):
                urban.inventory(case.parent, city, data)
        path = asset_path(case.parent, row["scene"])
        document = read_json(path)
        document["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .31
        write_json(path, document)
        city["files"][row["scene"]] = digest(path)
        with self.assertRaisesRegex(ValueError, "static concrete mesh"):
            urban.inventory(case.parent, city, data)

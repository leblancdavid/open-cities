import copy
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture
from tests.test_map_rendering_preservation import shade_two_ground_meshes
from tools import map_expansion_build as assembly, map_native_validation as native
from tools import map_rendering_preservation as rendering, terrain_refine
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.terrain_elevation import settings


def fixture(owner):
    coarse = settings()
    coarse["surface_refinement"]["enabled"] = False
    with patch("tools.terrain_elevation.settings", return_value=coarse):
        case = constrained_fixture(owner, double=True)
    shaded = shade_two_ground_meshes(case.parent)
    output = case.folder/"refined"
    terrain_refine.build(shaded, output)
    case.parent = output/"city.json"
    return case


class RefinedTerrainPreservationTests(unittest.TestCase):
    def test_refined_ground_and_archived_normals_survive_reordered_repeat(self):
        case = fixture(self)
        city = validate(case.parent)
        before = read_json(asset_path(case.parent, city["map"]))
        proof = rendering.inventory(case.parent, city, before)
        self.assertEqual(len(proof["meshes"]), 2)
        self.assertEqual(len(proof["superseded_normals"]["meshes"]), 2)
        self.assertFalse(proof["historical_verification_reused"])
        source = read_json(asset_path(case.parent, before["terrain"]["support"]))
        self.assertEqual(source["spacing_m"], 4)
        self.assertEqual(source["processing"]["surface_refinement"]["source_spacing_m"], 12)
        cache = capture(case, case.parent)
        output = case.folder/"first"
        with patch.object(terrain_refine, "build", side_effect=AssertionError("historical repair replay")):
            report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][rendering.FIELD], proof)
        first = output/"city.json"
        self.assertLessEqual(city["files"].items(), validate(first)["files"].items())
        native.preservation(case.parent, first)

        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        case.raw["elements"].insert(0, dict(type="way", id=300, tags=dict(highway="residential", width="7"),
            geometry=[dict(lon=.0019, lat=-.00095), dict(lon=.0019, lat=.0016)]))
        cache = capture(case, first, bounds, name="repeat")
        output = case.folder/"second"
        report = assembly.build(first, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][rendering.FIELD], proof)
        native.preservation(first, output/"city.json")

    def test_rehashed_reports_support_collision_and_mesh_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        report = city[rendering.FIELD][rendering.SURFACE]
        for relative, edit, expected in (
            (report, lambda doc: doc["meshes"][0].update(refined_triangles=1), "mesh counts"),
            (data["terrain"]["support"], lambda doc: doc["heights_m"][0].__setitem__(0, -10), "height-change"),
            (city["map"], lambda doc: doc["ground_collision_faces"][0][0].__setitem__(1, 9), "support grid|footprint area"),
            (city["scene"], lambda doc: doc["materials"][0].update(name="changed"), "outside its ground primitives"),
        ):
            with self.subTest(relative=relative):
                path = asset_path(case.parent, relative)
                original = path.read_bytes()
                try:
                    changed = read_json(path)
                    edit(changed)
                    write_json(path, changed)
                    edited_city = copy.deepcopy(city)
                    edited_city["files"][relative] = digest(path)
                    edited_map = changed if relative == city["map"] else data
                    with self.assertRaisesRegex(ValueError, expected):
                        rendering.inventory(case.parent, edited_city, edited_map)
                finally:
                    path.write_bytes(original)
        missing = copy.deepcopy(city)
        del missing["files"][data["terrain"]["support"]]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            rendering.inventory(case.parent, missing, data)

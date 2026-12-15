import copy
import re
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import BOUNDS, capture, fixture as constrained_fixture, fixtures
from tools import city_facade_relief, map_expansion_build as assembly, map_facade_relief_preservation as relief
from tools import map_native_validation as native
from tools.building_templates import generate
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import export_gltf, read_json, write_json

FIRST_BOUNDS = [*BOUNDS[:2], .00243, BOUNDS[3]]


def building(identity, west, south, east, north):
    return dict(type="way", id=identity, tags={"building": "house", "height": "7"}, geometry=[
        dict(lon=x, lat=y) for x, y in [(west, south), (east, south), (east, north), (west, north), (west, south)]])


def fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    raw["elements"].extend([
        building(105, -.00043, .00012, -.00026, .00031),
        building(106, -.00046, -.00042, -.00029, -.00025),
    ])
    with patch.object(fixtures, "RAW", raw):
        case = constrained_fixture(owner, double=True)
    city = validate(case.parent)
    data = read_json(asset_path(case.parent, city["map"]))
    base = read_json(asset_path(case.parent, city["scene"]))
    for record in data["buildings"]:
        identity = record["id"]
        local = copy.deepcopy(record)
        support_y = record["footprint"][0][1]
        for point in local["footprint"]:
            point[1] = 0
        variant = dict(generator="lowrise", roof="gable", layout="residential")
        if record["source_feature_id"] == "osm/way/106":
            variant["facade_detail"] = "framed"  # An existing detailed shell is ineligible for the extra layer.
        surfaces, design = generate(local, variant, 0)
        folder = "templates/"+city_facade_relief.relief_asset_name(identity).removesuffix(".gltf")
        directory = case.parent.parent/folder
        directory.mkdir(parents=True)
        scene = folder+"/building.gltf"
        export_gltf(surfaces, case.parent.parent/scene, batch_prefixes={role+"_": role for role in design["palette"]})
        write_json(directory/"design.json", design)
        for path in directory.iterdir():
            city["files"][(path.relative_to(case.parent.parent)).as_posix()] = digest(path)
        prefix = re.sub(r"[^A-Za-z0-9_]", "_", identity)+"_inferred_"
        x, z = design["source_center_xz"]
        city["visual_overrides"].append(dict(building_id=identity, scene=scene, attribution=city["attribution"],
            original_visual_names=[node["name"] for node in base["nodes"] if node["name"].startswith(prefix)],
            translation=[x, support_y, z]))
    write_json(case.parent, city)
    output = case.folder/"trimmed"
    city_facade_relief.build(case.parent, output)
    case.parent = output/"city.json"
    # Place a new rigid pad beyond the parent's already frozen support grid.
    case.raw["elements"].append(building(107, .00226, .00012, .00239, .00025))
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][-1]["lon"] = FIRST_BOUNDS[2]
    return case


class FacadeReliefPreservationTests(unittest.TestCase):
    def test_multi_building_trim_survives_reordered_repeat_without_new_trim(self):
        case = fixture(self)
        city = validate(case.parent)
        proof = relief.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertEqual(len(proof["bindings"]), 2)
        self.assertEqual(len(proof["capture_views"]), 2)
        self.assertEqual(len(read_json(asset_path(case.parent, city[relief.FIELD]))["skipped"]), 1)
        cache = capture(case, case.parent, FIRST_BOUNDS)
        output = case.folder/"first"
        with patch.object(city_facade_relief, "build", side_effect=AssertionError("historical trim retrofit replay")):
            report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][relief.FIELD], proof)
        self.assertGreater(report["counts"]["added_buildings"], 0)
        path = output/"city.json"
        result = validate(path)
        self.assertEqual(result["visual_layers"], city["visual_layers"])
        self.assertLessEqual(city["files"].items(), result["files"].items())
        native.preservation(case.parent, path)
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .00250, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, path, bounds, name="repeat")
        second = case.folder/"second"
        report = assembly.build(path, cache, second, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][relief.FIELD], proof)
        native.preservation(path, second/"city.json")

    def test_missing_or_rehashed_trim_and_moved_support_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        report = read_json(asset_path(case.parent, city[relief.FIELD]))
        row = report["placements"][0]
        name = row["scene"]
        missing = copy.deepcopy(city)
        del missing["files"][name]
        with self.assertRaisesRegex(ValueError, "entire archived trim batch"):
            relief.inventory(case.parent, missing, data)
        wrong = copy.deepcopy(city)
        for entry in wrong["visual_layers"]:
            if entry["scene"] == name:
                entry["translation"][1] += .3
        with self.assertRaisesRegex(ValueError, "trim transform"):
            relief.inventory(case.parent, wrong, data)
        report_path = asset_path(case.parent, city[relief.FIELD])
        original = report_path.read_bytes()
        try:
            write_json(report_path, dict(report, placements=report["placements"][1:]))
            incomplete = copy.deepcopy(city)
            incomplete["files"][city[relief.FIELD]] = digest(report_path)
            with self.assertRaisesRegex(ValueError, "entire archived trim batch"):
                relief.inventory(case.parent, incomplete, data)
        finally:
            report_path.write_bytes(original)
        path = asset_path(case.parent, name)
        changed = read_json(path)
        changed["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .45
        write_json(path, changed)
        city["files"][name] = digest(path)
        with self.assertRaisesRegex(ValueError, "differ from the shared recipe"):
            relief.inventory(case.parent, city, data)

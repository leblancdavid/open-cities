import copy
import re
import unittest
from unittest.mock import patch

from tests.test_map_sidewalk_preservation import BOUNDS, capture
from tests.test_terrain_sidewalks import source_fixture
from tools import city_lamp_props as lamps, city_terrain_sidewalks as sidewalks, map_expansion_build, map_native_validation
from tools import map_lamp_preservation as lamp
from tools.building_templates import generate
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import export_gltf, read_json, write_json


REPEAT_BOUNDS = [-.0013, -.0009, .0022, .0018]


def fixture(owner):
    case = source_fixture(owner)
    city = validate(case.parent)
    data = read_json(asset_path(case.parent, city["map"]))
    base = read_json(asset_path(case.parent, city["scene"]))
    record = data["buildings"][0]
    local = copy.deepcopy(record)
    for point in local["footprint"]:
        point[1] = 0
    surfaces, design = generate(local, dict(generator="lowrise", roof="gable", layout="residential"), 0)
    folder = case.parent.parent/"templates/fixture"
    folder.mkdir(parents=True)
    export_gltf(surfaces, folder/"building.gltf", batch_prefixes={role+"_": role for role in design["palette"]})
    write_json(folder/"design.json", design)
    for path in folder.iterdir():
        city["files"][path.relative_to(case.parent.parent).as_posix()] = digest(path)
    prefix = re.sub(r"[^A-Za-z0-9_]", "_", record["id"])+"_inferred_"
    x, z = design["source_center_xz"]
    city["visual_overrides"].append(dict(building_id=record["id"], scene="templates/fixture/building.gltf",
        attribution=city["attribution"], original_visual_names=[n["name"] for n in base["nodes"] if n["name"].startswith(prefix)],
        translation=[x, record["footprint"][0][1], z]))
    write_json(case.parent, city)
    output = case.folder/"sidewalks"
    sidewalks.build(case.parent, output)
    target = case.folder/"lamps"
    lamps.build(output/"city.json", target)
    case.parent = target/"city.json"
    city = validate(case.parent)
    report_path = asset_path(case.parent, city[lamp.FIELD])
    modern = lamp.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
    # The older producer did not publish continuation state or clipped-base
    # evidence. Keep the same installed fixtures and model those saved rows.
    report = read_json(report_path)
    for key in ("continuation_state", "retained_instances", "added_street_count", "new_geometry_triangles"):
        del report[key]
    for row in report["placements"]:
        del row["scene_sha256"], row["instance_sha256"]
        if row["kit"] == "street_furniture":
            row["support"] = {key: row["support"][key] for key in ("kind", "elevation_m", "relief_m")}
    write_json(report_path, report)
    city["files"][city[lamp.FIELD]] = digest(report_path)
    write_json(case.parent, city)
    case.raw["elements"] = copy.deepcopy(case.raw["elements"])
    building = next(row for row in case.raw["elements"] if row["id"] == 102)
    for point in building["geometry"]:
        point["lon"] += .0006
    return case, modern


class LampPreservationTests(unittest.TestCase):
    def test_legacy_wall_and_street_batch_survives_initial_and_repeat_expansion(self):
        case, modern = fixture(self)
        city = validate(case.parent)
        proof = lamp.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertGreaterEqual(proof["street_count"], 2)
        self.assertGreaterEqual(proof["wall_count"], 2)
        self.assertEqual(proof["triangles"], modern["triangles"])
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(lamps, "build", side_effect=AssertionError("lamp batch replay")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                               first, preserve_reviewed=True)
            path = first/"city.json"
            self.assertGreater(result["counts"]["added_buildings"], 0)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"][lamp.FIELD], proof)
            self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
            map_native_validation.preservation(case.parent, path)
            case.raw["elements"].reverse()
            result = map_expansion_build.build(path, capture(case, path, REPEAT_BOUNDS, "repeat"),
                                               second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"][lamp.FIELD], proof)
            map_native_validation.preservation(path, second/"city.json")

    def test_removed_support_and_rehashed_mesh_are_refused(self):
        case, _ = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        report = read_json(asset_path(case.parent, city[lamp.FIELD]))
        with patch.object(lamps, "sidewalk_faces", return_value=[]):
            with self.assertRaisesRegex(ValueError, "missing exported support"):
                lamp.inventory(case.parent, city, data)
        missing = copy.deepcopy(city)
        del missing["files"][report["placements"][0]["scene"]]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            lamp.inventory(case.parent, missing, data)
        name = report["placements"][-1]["scene"]
        path = asset_path(case.parent, name)
        document = read_json(path)
        document["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .31
        write_json(path, document)
        city["files"][name] = digest(path)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "geometry or base material"):
            lamp.inventory(case.parent, city, data)

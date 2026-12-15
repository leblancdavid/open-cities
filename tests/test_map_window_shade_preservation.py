import copy
import re
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture, fixtures
from tests.test_map_facade_relief_preservation import FIRST_BOUNDS, building
from tools import city_building_details, map_expansion_build, map_native_validation, regularized_building
from tools import map_window_shade_preservation as shades
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json, write_json


def install_shell(parent, source_id, style, *, front_edge=0):
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    original = read_json(asset_path(parent, city["scene"]))
    record = next(row for row in data["buildings"] if row["source_feature_id"] == f"osm/way/{source_id}")
    local = copy.deepcopy(record)
    local["properties"]["building:levels"] = "3"
    for point in local["footprint"]:
        point[1] = 0
    cfg = read_json(ROOT/"config/regularized_building.json")
    cfg.update(read_json(ROOT/"config/architecture_styles.json")["styles"][style])
    cfg["front_edge"] = front_edge
    vertices, faces, materials, report = regularized_building.build(local, cfg)
    folder = f"test_shells/{source_id}"
    directory = parent.parent/folder
    directory.mkdir(parents=True)
    scene = folder+"/building.gltf"
    regularized_building.export(vertices, faces, materials, cfg, parent.parent/scene)
    write_json(directory/"design.json", dict(report, config=cfg, style=style))
    for path in directory.iterdir():
        city["files"][path.relative_to(parent.parent).as_posix()] = digest(path)
    prefix = re.sub(r"[^A-Za-z0-9_]", "_", record["id"])+"_inferred_"
    x, z = report["source_center_xz"]
    city["visual_overrides"].append(dict(building_id=record["id"], scene=scene, attribution=city["attribution"],
        original_visual_names=[node["name"] for node in original["nodes"] if node["name"].startswith(prefix)],
        translation=[x, record["footprint"][0][1], z]))
    write_json(parent, city)


def fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    for row in [next(item for item in raw["elements"] if item["id"] == 101),
                building(105, -.00043, .00012, -.00026, .00031),
                building(106, -.00046, -.00042, -.00029, -.00025)]:
        row["tags"]["height"] = "13"
        if row["id"] != 101:
            raw["elements"].append(row)
    with patch.object(fixtures, "RAW", raw):
        case = constrained_fixture(owner, double=True)
    install_shell(case.parent, 101, "framed_office")
    first = case.folder/"shades_one"
    city_building_details.extend_window_shades(case.parent, first)
    install_shell(first/"city.json", 105, "warm_residential")
    install_shell(first/"city.json", 106, "civic_stone")
    second = case.folder/"shades_two"
    city_building_details.extend_window_shades(first/"city.json", second)
    case.parent = second/"city.json"
    case.raw["elements"].append(building(107, .00226, .00012, .00239, .00025))
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][-1]["lon"] = FIRST_BOUNDS[2]
    return case


def repeat_capture(case, parent):
    case.raw["elements"].reverse()
    bounds = [-.0016, -.001, .00250, .0018]
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
    return capture(case, parent, bounds, name="repeat")


class WindowShadePreservationTests(unittest.TestCase):
    def test_chain_survives_two_expansions_with_no_shades_on_added_building(self):
        case = fixture(self)
        city = validate(case.parent)
        report = read_json(asset_path(case.parent, city[shades.FIELD]))
        proof = shades.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertIn(report["previous_report"], proof["evidence"])
        self.assertEqual(len(proof["bindings"]), 2)
        self.assertEqual(len(report["skipped"]), 2)
        cache = capture(case, case.parent, FIRST_BOUNDS)
        with patch.object(city_building_details, "extend_window_shades", side_effect=AssertionError("shade replay")):
            first = case.folder/"expansion"
            result = map_expansion_build.build(case.parent, cache, first, preserve_reviewed=True)
            self.assertGreater(result["counts"]["added_buildings"], 0)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"][shades.FIELD], proof)
            path = first/"city.json"
            self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
            map_native_validation.preservation(case.parent, path)
            second = case.folder/"repeat_expansion"
            result = map_expansion_build.build(path, repeat_capture(case, path), second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"][shades.FIELD], proof)
            map_native_validation.preservation(path, second/"city.json")

    def test_missing_history_and_rehashed_mesh_or_material_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        report = read_json(asset_path(case.parent, city[shades.FIELD]))
        missing = copy.deepcopy(city)
        del missing["files"][report["previous_report"]]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            shades.inventory(case.parent, missing, data)
        scene = report["buildings"][-1]["scene"]
        moved = copy.deepcopy(city)
        next(row for row in moved["visual_layers"] if row["scene"] == scene)["translation"][1] += .3
        with self.assertRaisesRegex(ValueError, "rigid transform"):
            shades.inventory(case.parent, moved, data)
        for relative, expected in ((scene, "differs from the shared recipe"),
                                   (city["scenery_finish"], "registered panel or rail role")):
            path = asset_path(case.parent, relative)
            original = path.read_bytes()
            doc = read_json(path)
            if relative == scene:
                doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .23
            else:
                row = next(row for row in doc["assignments"] if row["scene"] == scene)
                row["selection"]["material"] = "plaster_smooth"
                row["definition_sha256"] = shades.material_signature(row["selection"])
            try:
                write_json(path, doc)
                rehashed = copy.deepcopy(city)
                rehashed["files"][relative] = digest(path)
                with self.assertRaisesRegex(ValueError, expected):
                    shades.inventory(case.parent, rehashed, data)
            finally:
                path.write_bytes(original)

import copy
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon

from tests import test_map_expansion_acquisition as base_fixture
from tests.test_map_sidewalk_preservation import BOUNDS, capture
from tests.test_terrain_sidewalks import source_fixture
from tools import city_finish, city_terrain_sidewalks as sidewalks, map_bicycle_rack_preservation as racks
from tools import map_expansion_build, map_native_validation, map_reviewed_preservation
from tools.city_lamp_props import sidewalk_faces
from tools.city_package import asset_path, digest, validate
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json, write_json

REPEAT_BOUNDS = [-.0013, -.0009, .0022, .0018]


def flat_elevation(document):
    document["heights_m"] = [[100] * len(row) for row in document["heights_m"]]
    document["raw_heights_m"] = copy.deepcopy(document["heights_m"])
    return document


def fixture(owner):
    with patch.object(base_fixture, "fixture", return_value=flat_elevation(base_fixture.fixture())):
        case = source_fixture(owner)
    acquire_elevation = case.elevation

    def elevation(data, bounds, origin, output, *, previous_city=None):
        result = flat_elevation(acquire_elevation(data, bounds, origin, output, previous_city=previous_city))
        write_json(output/"elevation.json", result)
        return result

    case.elevation = elevation
    output = case.folder/"sidewalks"
    sidewalks.build(case.parent, output)
    parent = output/"city.json"
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    faces = sidewalk_faces(parent, city)
    paving = TriangleSurface(faces)
    cfg = read_json(ROOT/"config/city_finish.json")["furniture"]
    cfg.update(pattern=["bike_rack"], max_instances=8, slot_spacing_m=24, building_clearance_m=2)
    target = case.folder/"racks"
    instances, report = city_finish.place_furniture(data, paving.coverage, {row["id"] for row in data["roads"]}, cfg)
    city_finish.publish_bicycle_racks(parent, target, city, instances, report, float(faces[0, 0, 1]))
    case.parent = target/"city.json"
    city = validate(case.parent)
    from tools.scenery_materials import audit
    coverage = target/"rack_coverage.json"
    write_json(coverage, audit(case.parent))
    city["scenery_finish"] = coverage.name
    city["files"][coverage.name] = digest(coverage)
    write_json(case.parent, city)
    building = next(row for row in case.raw["elements"] if row["id"] == 102)
    for point in building["geometry"]:
        point["lon"] += .0006
    return case


class BicycleRackPreservationTests(unittest.TestCase):
    def test_batch_and_bicycle_envelopes_survive_initial_and_reordered_expansion(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = racks.inventory(case.parent, city, data)
        self.assertGreaterEqual(len(proof["bindings"]), 2)
        first, second = case.folder/"first", case.folder/"second"
        result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                           first, preserve_reviewed=True)
        path = first/"city.json"
        self.assertGreater(result["counts"]["added_buildings"], 0)
        self.assertEqual(result["reviewed_preservation"]["finish_contracts"][racks.FIELD], proof)
        self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
        map_native_validation.preservation(case.parent, path)
        case.raw["elements"].reverse()
        result = map_expansion_build.build(path, capture(case, path, REPEAT_BOUNDS, "repeat"),
                                           second, preserve_reviewed=True)
        self.assertEqual(result["reviewed_preservation"]["finish_contracts"][racks.FIELD], proof)
        map_native_validation.preservation(path, second/"city.json")
        reviewed = result["reviewed_preservation"]
        item = proof["bindings"][0]
        reserved = next(row for row in reviewed["instances"] if row["scene"] == item["scene"])
        self.assertTrue(Polygon(reserved["footprint"]).covers(Polygon(item["envelope"])))
        # The bicycle space is wider than the metal rack. It must still reject
        # a new surface at one of the envelope corners.
        x, z = item["envelope"][0]
        with self.assertRaisesRegex(ValueError, "protected reviewed envelope"):
            map_reviewed_preservation.check_additions(dict(reviewed, instances=[reserved]),
                                                       [[[x, 0, z], [x+.03, 0, z], [x, 0, z+.03]]], [], .005)

    def test_shifted_paving_and_rehashed_rack_material_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        paving = sidewalk_faces(case.parent, city)
        paving[:, :, 1] += .015
        with patch.object(racks, "sidewalk_faces", return_value=paving):
            with self.assertRaisesRegex(ValueError, "mounting feet"):
                racks.inventory(case.parent, city, data)
        relative = "furniture_extension/rack_0.gltf"
        path = asset_path(case.parent, relative)
        document = read_json(path)
        document["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .5
        write_json(path, document)
        city["files"][relative] = digest(path)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "base metal"):
            racks.inventory(case.parent, city, data)

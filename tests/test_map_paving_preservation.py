import base64
import copy
import unittest
from unittest.mock import patch

import numpy as np

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture
from tools import ground_finish, map_expansion_build as assembly, map_native_validation as native
from tools import map_paving_preservation as paving, scenery_materials
from tools.city_elevation import load_scene
from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh_faces
from tools.reconstruct import read_json, write_json
from tools.terrain_elevation import SupportGrid, load_city_state


def fixture(owner):
    case = constrained_fixture(owner, double=True)
    city = validate(case.parent)
    data = read_json(asset_path(case.parent, city["map"]))
    scene, buffers = load_scene(asset_path(case.parent, city["scene"]))
    _, primitive = paving.mesh(scene, "mapped_roads")
    values, indices = paving.attributes(scene, buffers, primitive)
    asphalt = values["POSITION"][indices]
    scene["nodes"] = []
    scene["meshes"] = []
    scene["scenes"][0]["nodes"] = []
    set_mesh_faces(scene, "asphalt", asphalt, primitive["material"])
    _, support = load_city_state(case.parent)
    grid = SupportGrid(support)
    roads = [row for row in data["roads"] if row["source_feature_id"] in {"osm/way/103", "osm/way/104"}]
    faces = []
    for road in roads:
        z = road["centerline"][0][2] + road["width_m"]/2 + .3
        for start in range(-54, 54, 3):
            points = [(start, z), (start+3, z), (start+3, z+1.4), (start, z+1.4)]
            corners = [[x, grid.height(x, v)+.10, v] for x, v in points]
            faces.extend(([corners[i] for i in (0, 2, 1)], [corners[i] for i in (0, 3, 2)]))
    material = len(scene["materials"])
    scene["materials"].append(dict(name="sidewalk", pbrMetallicRoughness=dict(baseColorFactor=[.58,.57,.54,1])))
    set_mesh_faces(scene, "sidewalk", faces, material)

    def publish(relative, doc):
        path = case.parent.parent/relative
        path.parent.mkdir(exist_ok=True)
        write_json(path, doc)
        city["files"][relative] = digest(path)

    street = "street/streets.gltf"
    publish(street, scene)
    publish("street/design.json", dict(decorated_road_ids=[row["id"] for row in roads]))
    city["visual_overrides"].append(dict(scene=street, original_visual_names=["mapped_roads"],
                                         attribution=city["attribution"], translation=[0, 0, 0]))
    city["presentation"] = "street/presentation.json"
    publish(city["presentation"], dict(schema_version=1,
            lighting=dict(sun_energy=1.2, ambient_energy=.45, shadow_distance_m=120),
            materials=dict(sidewalk=dict(kind="concrete", color=[.58,.57,.54]),
                           asphalt=dict(kind="asphalt", color=[.29,.31,.32]))))
    city["inspection_views"] = [dict(name="Inherited sidewalk and road", target=[47, 0, -53],
                                     position=[55, 6, -47], fov=60),
                                dict(name="Eastern asphalt join", target=[60, -1, -55],
                                     position=[65, 7, -45], fov=60)]
    write_json(case.parent, city)
    coverage = scenery_materials.audit(case.parent, retrofit=True)
    city["scenery_finish"] = "street/coverage.json"
    publish(city["scenery_finish"], coverage)
    write_json(case.parent, city)
    output = case.folder/"repaired_paving"
    ground_finish.build(case.parent, output, inherited_scenes=set(city["files"])-{street})
    case.parent = output/"city.json"
    return case


class PavingPreservationTests(unittest.TestCase):
    def test_two_chart_owners_and_reordered_expansion_preserve_the_street(self):
        case = fixture(self)
        city = validate(case.parent)
        before = read_json(asset_path(case.parent, city["map"]))
        proof = paving.inventory(case.parent, city, before)
        self.assertEqual(len(proof["source_road_ids"]), 2)
        cache = capture(case, case.parent)
        output = case.folder/"first"
        with patch.object(ground_finish, "align_preserving_surface", side_effect=AssertionError("paving repair replay")):
            report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"]["rendering_repairs"]["paving_uv"], proof)
        self.assertEqual(len(report["paving_asphalt_added"]), 1)
        first = output/"city.json"
        self.assertLessEqual(city["files"].items(), validate(first)["files"].items())
        native.preservation(case.parent, first)
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, first, bounds, name="repeat")
        output = case.folder/"second"
        report = assembly.build(first, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"]["rendering_repairs"]["paving_uv"], proof)
        native.preservation(first, output/"city.json")

    def test_missing_rehashed_and_unsupported_evidence_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        before = read_json(asset_path(case.parent, city["map"]))
        original = city["rendering_repairs"]["paving_uv"]
        for path, edit, expected in (
                (original, lambda doc: doc.update(charts=99), "consistent V2"),
                (city["presentation"], lambda doc: doc["materials"]["sidewalk"].update(coordinates="world"), "road_uv"),
                (city["map"], lambda doc: doc["road_collision_faces"][0][0].__setitem__(1, 9), "input pins changed")):
            with self.subTest(path=path):
                asset = asset_path(case.parent, path)
                frozen = asset.read_bytes()
                try:
                    doc = read_json(asset)
                    edit(doc)
                    write_json(asset, doc)
                    current = copy.deepcopy(city)
                    current["files"][path] = digest(asset)
                    with self.assertRaisesRegex(ValueError, expected):
                        paving.inventory(case.parent, current, doc if path == city["map"] else before)
                finally:
                    asset.write_bytes(frozen)
        missing = copy.deepcopy(city)
        del missing["files"][original]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            paving.inventory(case.parent, missing, before)

        # Alter a UV beyond the eight witnesses; the full-chart check still
        # rejects it even after the active scene is rehashed.
        scene_name = paving.street_owner(city)["scene"]
        path = asset_path(case.parent, scene_name)
        scene = read_json(path)
        _, primitive = paving.mesh(scene, "sidewalk")
        spec = scene["accessors"][primitive["attributes"]["TEXCOORD_0"]]
        view = scene["bufferViews"][spec["bufferView"]]
        buffer = scene["buffers"][view["buffer"]]
        prefix, encoded = buffer["uri"].split(",", 1)
        binary = bytearray(base64.b64decode(encoded))
        uv = np.frombuffer(binary, dtype="<f4", count=2, offset=view["byteOffset"]+10*8)
        uv[0] += 2
        buffer["uri"] = prefix+","+base64.b64encode(binary).decode("ascii")
        write_json(path, scene)
        city["files"][scene_name] = digest(path)
        with self.assertRaisesRegex(ValueError, "do not match their archived road charts"):
            paving.inventory(case.parent, city, before)

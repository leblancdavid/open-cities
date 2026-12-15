import copy
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture
from tests.test_map_expansion_build import fixture
from tools import map_expansion_build as assembly, map_native_validation as native
from tools import map_rendering_preservation as repairs, terrain_shading
from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh_faces
from tools.reconstruct import read_json, write_json


def shade_two_ground_meshes(parent):
    city = validate(parent)
    scene_path = asset_path(parent, city["scene"])
    scene = read_json(scene_path)
    ground, = [node for node in scene["nodes"] if terrain_shading.is_ground(node["name"])]
    material = scene["meshes"][ground["mesh"]]["primitives"][0]["material"]
    faces = read_json(asset_path(parent, city["map"]))["ground_collision_faces"]
    middle = len(faces)//2
    set_mesh_faces(scene, ground["name"], faces[:middle])
    set_mesh_faces(scene, "elevation_ground_second", faces[middle:], material)
    write_json(scene_path, scene)
    city["files"][city["scene"]] = digest(scene_path)
    write_json(parent, city)
    output = parent.parent.parent/"shaded"
    terrain_shading.build(parent, output, radius=9)
    return output/"city.json"


class RenderingPreservationTests(unittest.TestCase):
    def test_expansion_and_reordered_repeat_preserve_both_repaired_meshes(self):
        case, cache = fixture(self, decorate_parent=shade_two_ground_meshes)
        old = validate(case.parent)
        proof = repairs.normal_archive(case.parent, old)
        self.assertEqual(len(proof["meshes"]), 2)
        output = case.folder/"expanded"
        with patch.object(terrain_shading, "build", side_effect=AssertionError("legacy repair rerun")):
            report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][repairs.FIELD], proof)
        self.assertEqual(report["native_validation"], "not_run")
        path = output/"city.json"
        self.assertLessEqual(old["files"].items(), validate(path)["files"].items())
        native.preservation(case.parent, path)

        case.raw["elements"].reverse()
        bounds = [-.0011, -.0007, .0018, .0015]
        road = next(row for row in case.raw["elements"] if row["id"] == 100)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, path, bounds, name="repeat")
        second = case.folder/"second"
        report = assembly.build(path, cache, second, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"][repairs.FIELD], proof)
        result = second/"city.json"
        native.preservation(path, result)
        city = validate(result)
        evidence = asset_path(result, city["expansion"])
        report["reviewed_preservation"]["finish_contracts"][repairs.FIELD]["historical_verification_reused"] = True
        write_json(evidence, report)
        city["files"][city["expansion"]] = digest(evidence)
        write_json(result, city)
        with self.assertRaisesRegex(ValueError, "Reviewed preservation inventory"):
            native.preservation(path, result)

    def test_refuses_missing_changed_rehashed_and_unsupported_evidence(self):
        case, _ = fixture(self, decorate_parent=shade_two_ground_meshes)
        city = validate(case.parent)
        relative = city[repairs.FIELD][repairs.NORMALS]
        path = asset_path(case.parent, relative)
        report = read_json(path)
        missing_hash = copy.deepcopy(city)
        del missing_hash["files"][relative]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            repairs.normal_archive(case.parent, missing_hash)
        write_json(path, dict(report, meshes=report["meshes"][:1]))
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            repairs.normal_archive(case.parent, city)
        city["files"][relative] = digest(path)
        with self.assertRaisesRegex(ValueError, "does not match"):
            repairs.normal_archive(case.parent, city)
        write_json(path, dict(report, source_scene_sha256="0"*64))
        city["files"][relative] = digest(path)
        with self.assertRaisesRegex(ValueError, "hashed source scene"):
            repairs.normal_archive(case.parent, city)
        write_json(path, report)
        city["files"][relative] = digest(path)

        active = read_json(asset_path(case.parent, city["scene"]))
        active["materials"][0]["name"] = "changed_material"
        replacement = case.parent.parent/"later_ground.gltf"
        write_json(replacement, active)
        city["files"]["later_ground.gltf"] = digest(replacement)
        with self.assertRaisesRegex(ValueError, "no longer active"):
            repairs.normal_archive(case.parent, dict(city, scene="later_ground.gltf"))
        city[repairs.FIELD].update(paving_uv="paving.json", unknown_repair="unknown.json")
        before = read_json(asset_path(case.parent, city["map"]))
        blockers = assembly.parent_blockers(case.parent, city, before, preserve_reviewed=True)
        self.assertTrue(any(row["code"] == "rendering_repair_preservation_required" and
                            "paving_uv, unknown_repair" in row["reason"] for row in blockers))
        city[repairs.FIELD] = {repairs.NORMALS: relative}
        path.unlink()
        with self.assertRaisesRegex(ValueError, "Missing/escaping city asset"):
            repairs.normal_archive(case.parent, city)

    def test_native_evidence_requires_both_meshes_and_collision_bodies(self):
        proof = dict(meshes=[dict(mesh="inferred_land"), dict(mesh="elevation_ground_second")])
        expansion = dict(reviewed_preservation=dict(finish_contracts={repairs.FIELD: proof}))
        data = dict(ground_collision_faces=[None]*4, road_collision_faces=[None]*2)
        visuals = dict(repaired_normals=dict(inferred_land=1, elevation_ground_second=1),
                       repaired_collision_faces=dict(RoadCollision=4, MappedRoadDecks=2))
        native.check_rendering_repairs(visuals, expansion, data)
        for field in visuals:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "normal/collision evidence"):
                native.check_rendering_repairs(dict(visuals, **{field: {}}), expansion, data)

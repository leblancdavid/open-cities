import copy
import hashlib
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import shape

from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tests.test_map_window_shade_preservation import install_shell
from tests import test_map_expansion_acquisition as source_fixture
from tools import city_riverfront, map_expansion_build, map_native_validation, map_reviewed_preservation
from tools import map_riverfront_preservation as riverfront
from tools.city_package import asset_path, validate
from tools.reconstruct import read_json, write_json


def flat_finish(parent, output, *, spacing=3.4):
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    site = data["buildings"][0]
    ring = np.array(site["footprint"])[:, [0, 2]]
    edge = min(range(len(ring)), key=lambda i: abs((ring[i][1]+ring[(i+1) % len(ring)][1])/2))
    install_shell(parent, 101, "brick_retail", front_edge=edge)
    road_ids = read_json(parent.parent/"street/design.json")["decorated_road_ids"]
    road = next(row["id"] for row in data["roads"] if row["source_feature_id"] == "osm/way/100")
    water = np.asarray(data["water"]["triangles"]).reshape(-1, 3)[:, [0, 2]]
    limits = [*(water.min(axis=0)-9), *(water.max(axis=0)+9)]
    plan = parent.parent/"riverfront_plan.json"
    write_json(plan, dict(schema_version=1, road_ids=road_ids,
        connections=[dict(building_id=site["id"], road_id=road, kind="pedestrian", width_m=3)],
        riverfront=dict(bounds_xz=limits, maximum_clusters=6, spacing_m=spacing, bank_width_m=8)))
    city_riverfront.run(parent, plan, output, acknowledge=True)


def riverfront_fixture(owner):
    raw = copy.deepcopy(source_fixture.RAW)
    next(row for row in raw["elements"] if row["id"] == 101)["tags"]["height"] = "13"
    with patch.object(source_fixture, "RAW", raw):
        return fixture(owner, flat_finish=flat_finish)


class RiverfrontPreservationTests(unittest.TestCase):
    def test_bank_and_approach_survive_initial_and_reordered_expansion(self):
        case = riverfront_fixture(self)
        city = validate(case.parent)
        proof = riverfront.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertGreater(len(proof["bindings"]), 1)
        self.assertEqual(len(proof["routes"]), 1)
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_riverfront, "run", side_effect=AssertionError("riverfront generation replayed")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                               first, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["riverfront"], proof)
            map_native_validation.preservation(case.parent, first/"city.json")
            repeat_source(case)
            result = map_expansion_build.build(first/"city.json", capture(case, first/"city.json", REPEAT_BOUNDS, "repeat"),
                                               second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["riverfront"], proof)
            map_native_validation.preservation(first/"city.json", second/"city.json")
        x, z = shape(proof["bindings"][0]["footprint"]).representative_point().coords[0]
        with self.assertRaisesRegex(ValueError, "inherited riverfront landscaping"):
            map_reviewed_preservation.check_additions(
                dict(instances=[], finish_contracts={"riverfront": proof}),
                [[[x, 0, z], [x+.01, 0, z], [x, 0, z+.01]]], [], .01)

    def test_unmounted_and_moved_geometry_are_refused(self):
        case = riverfront_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        load = riverfront.scene_geometry
        entry = next(layer for layer in city["visual_layers"] if layer["attribution"] == riverfront.ATTRIBUTION)
        active = asset_path(case.parent, entry["scene"])

        def moved_earth(path):
            geometry = load(path)
            if path == active:
                geometry["Riverfront_earth", 0][:, 0] += 30
            return geometry

        with patch.object(riverfront, "scene_geometry", side_effect=moved_earth):
            with self.assertRaisesRegex(ValueError, "missing its earth mount"):
                riverfront.inventory(case.parent, city, data)
        ground = riverfront.ground_faces(case.parent, city)
        ground[:, :, 1] += .1
        with patch.object(riverfront, "ground_faces", return_value=ground):
            with self.assertRaisesRegex(ValueError, "flat ground support"):
                riverfront.inventory(case.parent, city, data)

    def test_revision_chain_rejects_unrelated_scene_or_terrain_changes(self):
        source = "terrain/example.gltf"
        for folder, kind, revision in riverfront.REVISION_STEPS:
            target = f"{folder}/"+hashlib.sha256(source.encode()).hexdigest()[:20]+".gltf"
            report = dict(schema_version=1, kind=kind, revision=revision,
                          terrain_changed=False, collision_changed=False, scenes={source: target})
            self.assertEqual(riverfront.historical_successor(source, folder, report, kind, revision), target)
            with self.assertRaisesRegex(ValueError, "broken landscaping revision"):
                riverfront.historical_successor(source, folder, dict(report, terrain_changed=True), kind, revision)
            source = target
        with self.assertRaisesRegex(ValueError, "broken landscaping revision"):
            riverfront.historical_successor(source, folder, report, kind, revision)

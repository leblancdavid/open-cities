import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Point, Polygon

from tests import test_map_expansion_acquisition as source_fixture
from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tests.test_map_facade_relief_preservation import building
from tests.test_map_window_shade_preservation import install_shell
from tools import city_pedestrian, map_expansion_build, map_native_validation
from tools import map_pedestrian_preservation as pedestrian, map_reviewed_preservation
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import gltf_document, read_json, write_json


def flat_finish(parent, output):
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    road = next(row["id"] for row in data["roads"] if row["source_feature_id"] == "osm/way/100")
    selections = []
    for number, style, kind, width in ((101, "brick_retail", "pedestrian", 3),
                                       (107, "parking_concrete", "driveway", 5)):
        record = next(row for row in data["buildings"] if row["source_feature_id"] == f"osm/way/{number}")
        ring = np.array(record["footprint"])[:, [0, 2]]
        edge = min(range(len(ring)), key=lambda i: abs((ring[i][1]+ring[(i+1) % len(ring)][1])/2))
        install_shell(parent, number, style, front_edge=edge)
        selections.append(dict(building_id=record["id"], road_id=road, kind=kind, width_m=width))
    plan = parent.parent/"pedestrian_plan.json"
    road_ids = read_json(parent.parent/"street/design.json")["decorated_road_ids"]
    write_json(plan, dict(schema_version=1, connections=selections, road_ids=road_ids))
    city_pedestrian.run(parent, plan, output, True)


def pedestrian_fixture(owner):
    raw = copy.deepcopy(source_fixture.RAW)
    raw["elements"].append(building(107, -.00036, -.00028, -.00016, -.00009))
    for row in raw["elements"]:
        if row["id"] in (101, 107):
            row["tags"]["height"] = "13"
    with patch.object(source_fixture, "RAW", raw):
        return fixture(owner, flat_finish=flat_finish)


class PedestrianPreservationTests(unittest.TestCase):
    def test_historical_planter_stays_archived_and_reinstatement_is_rejected(self):
        item = dict(kind="planter", position=[0, 0], tangent=[1, 0], outward=[0, 1])
        report = dict(planter_instances=[item], settings={"curb_height_m": .12})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"planting.gltf"
            write_json(path, gltf_document(pedestrian.furniture_geometry([item], .12),
                                           batch_prefixes={role+"_": "Furniture_"+role for role in pedestrian.PALETTE}))
            city = dict(files={pedestrian.PLANTING: digest(path)})
            self.assertEqual(pedestrian.planter_status(city, {}, None, report, None,
                                                       lambda *_args, **_kwargs: path), "archived")
            city["visual_layers"] = [dict(scene=pedestrian.PLANTING, attribution=pedestrian.ATTRIBUTION)]
            with self.assertRaisesRegex(ValueError, "unexpectedly reinstated"):
                pedestrian.planter_status(city, {}, None, report, None, lambda *_args, **_kwargs: path)

    def test_routes_survive_initial_and_reordered_expansion(self):
        case = pedestrian_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = pedestrian.inventory(case.parent, city, data)
        self.assertEqual({row["kind"] for row in proof["bindings"]}, {"pedestrian", "driveway"})
        hosts = {row["id"]: Polygon([(x, z) for x, _, z in row["footprint"]]) for row in data["buildings"]}
        for row, view in zip(proof["bindings"], proof["capture_views"]):
            self.assertFalse(hosts[row["building_id"]].covers(Point(view["position"][::2])))
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_pedestrian, "run", side_effect=AssertionError("pedestrian generation replayed")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                               first, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["pedestrian"], proof)
            map_native_validation.preservation(case.parent, first/"city.json")
            repeat_source(case)
            result = map_expansion_build.build(first/"city.json", capture(case, first/"city.json", REPEAT_BOUNDS, "repeat"),
                                               second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["pedestrian"], proof)
            map_native_validation.preservation(first/"city.json", second/"city.json")
        x, z = Polygon(proof["bindings"][0]["area"]["coordinates"][0]).representative_point().coords[0]
        with self.assertRaisesRegex(ValueError, "inherited pedestrian approach"):
            map_reviewed_preservation.check_additions(
                dict(instances=[], finish_contracts={"pedestrian": proof}),
                [[[x, 0, z], [x+.02, 0, z], [x, 0, z+.02]]], [], .01)

    def test_moved_host_missing_paving_and_rehashed_report_are_refused(self):
        case = pedestrian_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        moved = copy.deepcopy(city)
        host = next(row for row in moved["visual_overrides"] if "building_id" in row)
        host["translation"][0] += .3
        with self.assertRaisesRegex(ValueError, "host moved"):
            pedestrian.inventory(case.parent, moved, data)
        load = pedestrian.scene_geometry
        active = asset_path(case.parent, pedestrian.street_owner(city)["scene"])

        def missing_sidewalk(path):
            geometry = load(path)
            if path == active:
                del geometry["sidewalk", 0]
            return geometry

        with patch.object(pedestrian, "scene_geometry", side_effect=missing_sidewalk):
            with self.assertRaisesRegex(ValueError, "missing exported paving"):
                pedestrian.inventory(case.parent, city, data)

        def raised_driveway(path):
            geometry = load(path)
            if path == active:
                geometry["driveway", 0][:, 1] += .03
            return geometry

        with patch.object(pedestrian, "scene_geometry", side_effect=raised_driveway):
            with self.assertRaisesRegex(ValueError, "driveway profile or geometry changed"):
                pedestrian.inventory(case.parent, city, data)

        path = asset_path(case.parent, city["pedestrian"])
        report = read_json(path)
        report["connections"][0]["entrance"][0] += 1
        write_json(path, report)
        city["files"][city["pedestrian"]] = digest(path)
        with self.assertRaisesRegex(ValueError, "lost original baseline assets"):
            pedestrian.inventory(case.parent, city, data)

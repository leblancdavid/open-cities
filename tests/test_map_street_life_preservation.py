import copy
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import shape

from tests import test_map_expansion_acquisition as source_fixture
from tests.test_map_facade_relief_preservation import building
from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tests.test_map_window_shade_preservation import install_shell
from tools import city_intersections, city_street_life, map_expansion_build, map_native_validation
from tools import map_reviewed_preservation, map_street_life_preservation as street_life
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


def install_storefront(parent, identity):
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    record = next(row for row in data["buildings"] if row["source_feature_id"] == f"osm/way/{identity}")
    ring = np.array(record["footprint"])[:, [0, 2]]
    edge = min(range(len(ring)), key=lambda i: abs((ring[i][1]+ring[(i+1) % len(ring)][1])/2))
    install_shell(parent, identity, "heritage_shopfront", front_edge=edge)


def flat_finish(parent, output):
    plan = parent.parent/"junction_plan.json"
    connected = read_json(parent.parent/"street/design.json")["decorated_road_ids"]
    write_json(plan, dict(schema_version=1, junctions=[dict(road_ids=connected, control="signals", basis="artist_inferred")]))
    junction = output.parent/"junction"
    city_intersections.run(parent, plan, junction)
    install_storefront(junction/"city.json", 101)
    first = output.parent/"street_life_base"
    city_street_life.build(junction/"city.json", first)
    install_storefront(first/"city.json", 107)
    city_street_life.extend_displays(first/"city.json", output)


def street_life_fixture(owner):
    raw = copy.deepcopy(source_fixture.RAW)
    raw["elements"].append(building(107, -.00036, -.00028, -.00016, -.00009))
    for row in raw["elements"]:
        if row["id"] in (101, 107):
            row["tags"]["height"] = "13"
    with patch.object(source_fixture, "RAW", raw):
        return fixture(owner, flat_finish=flat_finish)


class StreetLifePreservationTests(unittest.TestCase):
    def test_displays_and_street_wear_survive_initial_and_reordered_expansion(self):
        case = street_life_fixture(self)
        city = validate(case.parent)
        proof = street_life.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertEqual(len(proof["host_ids"]), 2)
        self.assertGreater(proof["display_count"], 2)
        self.assertGreater(len(proof["details"]), 2)
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_street_life, "build", side_effect=AssertionError("street-life generation replayed")), \
                patch.object(city_street_life, "extend_displays", side_effect=AssertionError("display extension replayed")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                               first, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["street_life"], proof)
            map_native_validation.preservation(case.parent, first/"city.json")
            repeat_source(case)
            result = map_expansion_build.build(first/"city.json", capture(case, first/"city.json", REPEAT_BOUNDS, "repeat"),
                                               second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["street_life"], proof)
            map_native_validation.preservation(first/"city.json", second/"city.json")
        x, z = shape(proof["details"][0]).representative_point().coords[0]
        with self.assertRaisesRegex(ValueError, "inherited street-life treatment"):
            map_reviewed_preservation.check_additions(
                dict(instances=[], finish_contracts={"street_life": proof}),
                [[[x, 0, z], [x+.01, 0, z], [x, 0, z+.01]]], [], .01)

    def test_changed_pane_record_host_and_asphalt_are_refused(self):
        case = street_life_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        changed = copy.deepcopy(city)
        host = next(row for row in changed["visual_overrides"] if "building_id" in row)
        host["translation"][0] += .2
        with self.assertRaisesRegex(ValueError, "original rigid host"):
            street_life.inventory(case.parent, changed, data)
        geometry = street_life.scene_geometry

        def raised_asphalt(path):
            values = geometry(path)
            values["asphalt", 0][:, 1] += .12
            return values

        with patch.object(street_life, "scene_geometry", side_effect=raised_asphalt):
            with self.assertRaisesRegex(ValueError, "flat asphalt support"):
                street_life.inventory(case.parent, city, data)

        path = asset_path(case.parent, city["street_life"])
        report = read_json(path)
        report["displays"][-1]["pane_bounds"][0] += .2
        write_json(path, report)
        city["files"][city["street_life"]] = digest(path)
        with self.assertRaisesRegex(ValueError, "lost original baseline assets"):
            street_life.inventory(case.parent, city, data)

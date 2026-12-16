import copy
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import shape

from tests import test_map_expansion_acquisition as source_fixture
from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tools import city_intersections, city_scenery, map_expansion_build, map_native_validation
from tools import map_reviewed_preservation, map_scenery_preservation as scenery
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


def mapped_area(identity, xmin, ymin, xmax, ymax, **tags):
    ring = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)]
    return dict(type="way", id=identity, tags=dict(area="yes", **tags),
                geometry=[dict(lon=x, lat=y) for x, y in ring])


def flat_finish(parent, output):
    plan = parent.parent/"junction_plan.json"
    connected = read_json(parent.parent/"street/design.json")["decorated_road_ids"]
    write_json(plan, dict(schema_version=1, junctions=[dict(road_ids=connected, control="signals", basis="artist_inferred")]))
    junction = output.parent/"junction"
    city_intersections.run(parent, plan, junction)
    source = junction/"city.json"
    review = output.parent/"scenery_review"
    checked = city_scenery.plan(source, review)
    approved = [dict(id=row["id"], kind=row["kind"]) for row in checked["candidates"]
                if row.get("source_id") in {"osm/way/108", "osm/way/109", "osm/way/110"}]
    approval = review/"approval.json"
    write_json(approval, dict(schema_version=1, plan_sha256=digest(review/"plan.json"), selections=approved))
    city_scenery.apply(source, review/"plan.json", approval, output)


def scenery_fixture(owner):
    raw = copy.deepcopy(source_fixture.RAW)
    raw["elements"].extend([
        mapped_area(108, .00025, -.00052, .00051, -.00030, amenity="parking", parking="surface"),
        mapped_area(109, -.0005, .00022, -.00029, .00039, landuse="grass"),
        mapped_area(110, .00032, .00015, .00052, .00032, natural="wood"),
        mapped_area(111, -.00026, -.00051, -.00011, -.00035, landuse="grass"),
    ])
    with patch.object(source_fixture, "RAW", raw):
        return fixture(owner, flat_finish=flat_finish)


class SceneryPreservationTests(unittest.TestCase):
    def test_mixed_ground_roles_survive_initial_and_reordered_expansion(self):
        case = scenery_fixture(self)
        city = validate(case.parent)
        proof = scenery.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertEqual({row["role"] for row in proof["selections"]}, {"parking", "grass", "woodland"})
        self.assertEqual({row["source_id"] for row in proof["selections"]},
                         {"osm/way/108", "osm/way/109", "osm/way/110"})
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_scenery, "apply", side_effect=AssertionError("scenery producer replayed")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                               first, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["scenery"], proof)
            map_native_validation.preservation(case.parent, first/"city.json")
            repeat_source(case)
            result = map_expansion_build.build(first/"city.json", capture(case, first/"city.json", REPEAT_BOUNDS, "repeat"),
                                               second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["scenery"], proof)
            map_native_validation.preservation(first/"city.json", second/"city.json")
        x, z = shape(proof["selections"][0]["area"]).representative_point().coords[0]
        with self.assertRaisesRegex(ValueError, "inherited reviewed scenery"):
            map_reviewed_preservation.check_additions(dict(instances=[], finish_contracts={"scenery": proof}),
                                                       [[[x, 0, z], [x+.01, 0, z], [x, 0, z+.01]]], [], .01)

    def test_changed_source_role_and_raised_support_are_refused(self):
        case = scenery_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        original_ground = scenery.ground_faces(case.parent, city)
        raised = np.asarray(original_ground)+[0, .08, 0]
        with patch.object(scenery, "ground_faces", return_value=raised):
            with self.assertRaisesRegex(ValueError, "height above the exported ground"):
                scenery.inventory(case.parent, city, data)
        path = asset_path(case.parent, city["scenery"])
        report = read_json(path)
        report["selections"][0]["kind"] = "plaza"
        write_json(path, report)
        city["files"][city["scenery"]] = digest(path)
        with self.assertRaisesRegex(ValueError, "lost original baseline assets"):
            scenery.inventory(case.parent, city, data)

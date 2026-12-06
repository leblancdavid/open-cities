import copy
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon, box

from tests import test_map_expansion_acquisition as fixtures
from tools.city_graded_wayfinding import junctions, place
from tools.city_scenery_batch import build
from tools.city_package import asset_path, validate
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json
from tools.city_wayfinding import load_profile


def source_fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    tags = {"highway": "residential", "width": "7", "sidewalk": "both", "sidewalk:both:width": "4.5"}
    raw["elements"][0]["tags"] = dict(tags, name="Oak Street")
    raw["elements"].append(dict(type="way", id=102, tags=dict(tags, name="Elm Street"),
        geometry=[dict(lon=0, lat=-.00055), dict(lon=0, lat=0), dict(lon=0, lat=.00055)]))
    fixture = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(fixture.doCleanups)
    with patch.object(fixtures, "RAW", raw):
        fixture.setUp()
    return fixture


class GradedWayfindingTests(unittest.TestCase):
    def test_shared_at_grade_junction_and_clear_envelope_are_required(self):
        def road(identity, name, coords, **tags):
            return {"id": identity, "properties": dict(tags, highway="residential", name=name),
                    "centerline": [[x, 3, z] for x, z in coords]}

        oak = road("oak", "Oak Street", [(-40, 0), (0, 0), (40, 0)])
        elm = road("elm", "Elm Street", [(0, -40), (0, 0), (0, 40)])
        separate = road("elm", "Elm Street", [(0, -40), (0, 40)])
        self.assertEqual(list(junctions([oak, separate])), [])
        self.assertEqual(list(junctions([oak, dict(elm, is_bridge=True)])), [])
        self.assertEqual(list(junctions([oak, elm])), list(junctions([elm, oak])))
        tile = dict(anchor_id="fixture/sidewalk", source_road_id="oak",
                    footprint=[[9, 4], [25, 4], [25, 8.5], [9, 8.5], [9, 4]])
        a, b, c, d = [9, 3, 4], [25, 3.24, 4], [25, 3.24, 8.5], [9, 3, 8.5]
        support = TriangleSurface([[a, b, c], [a, c, d]])
        cfg = load_profile(ROOT/"config/wayfinding_profile.json")
        walk = box(9, 6, 25, 7.8)
        records, _ = place([oak, elm], [tile], support, Polygon(), walk, Polygon(), cfg)
        self.assertEqual(len(records), 1)
        self.assertEqual({b["source_name"] for b in records[0]["blades"]}, {"Oak Street", "Elm Street"})
        self.assertFalse(Polygon(records[0]["pole_footprint"]).intersects(walk))
        distant = road("distant", "Pine Street", [(70, 20), (95, 30)])
        self.assertEqual(place([distant, elm, oak], [tile], support, Polygon(), walk, Polygon(), cfg)[0], records)
        self.assertFalse(place([oak, elm], [tile], support, Polygon(), walk, box(8, 3, 26, 9), cfg)[0])

    def test_batch_adds_wayfinding_without_replacing_reviewed_files(self):
        case = source_fixture(self)
        before = validate(case.parent)
        output = case.folder/"scenery"
        stages, applied = build(case.parent, output)
        self.assertIn("graded_wayfinding", applied, stages)
        city_path = output/"city.json"
        after = validate(city_path)
        self.assertTrue(before["files"].items() <= after["files"].items())
        self.assertEqual(before["map"], after["map"])
        report = read_json(asset_path(city_path, after["graded_wayfinding"]))
        self.assertEqual(len(report["placements"]), 1)

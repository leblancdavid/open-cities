import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon

from tools.city_bridge_finish import BridgeReviewRequired, build, coping, review_views
from tools.city_package import asset_path, build as package_city, digest, validate
from tools.city_pipeline import build as pipeline
from tools.map_layout import ROOT, run as layout_city
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import read_json, write_json


def bridge_fixture(folder, *, reverse=False):
    layout = read_json(ROOT / "examples/map_fixture/layout.geojson")
    road = next(f for f in layout["features"] if f["id"] == "demo/road/north_south")
    road["properties"].update(bridge="yes", layer="1")
    river = [[-.00055, -.00003], [.00055, -.00003], [.00055, .00003], [-.00055, .00003], [-.00055, -.00003]]
    layout["features"].append(dict(type="Feature", id="demo/water", properties=dict(natural="water", water="river"),
                                   geometry=dict(type="Polygon", coordinates=[river])))
    for identity, x in (("demo/bridge/east", .00047), ("demo/bridge/west", -.00047)):
        bridge = copy.deepcopy(road)
        bridge["id"] = identity
        for point in bridge["geometry"]["coordinates"]:
            point[0] = x
        layout["features"].append(bridge)
    layout["features"].append(dict(
        type="Feature", id="demo/approach/south_bank", properties=dict(highway="residential", width="7"),
        geometry=dict(type="LineString", coordinates=[[-.00043, -.00046], [-.00039, -.00046], [.00043, -.00046]])))
    if reverse:
        layout["features"].reverse()
    folder.mkdir()
    path = folder / "layout.geojson"
    write_json(path, layout)
    layout_city(path, ROOT / "examples/map_fixture/manifest.json", folder / "layout", read_json(ROOT / "config/map.json"))
    package_city(folder / "layout", folder / "city", "bridge_fixture", "Synthetic bridge fixture")
    return folder / "city/city.json"


class BridgeFinishTests(unittest.TestCase):
    def test_generic_batch_preserves_legacy_bridge_finish_and_continues_in_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = bridge_fixture(root / "source", reverse=True)
            city = validate(source)
            map_path = asset_path(source, city["map"])
            data = read_json(map_path)
            unsupported = "demo/road/north_south"
            data["bridge_rails"] = [row for row in data["bridge_rails"] if row["source_feature_id"] != unsupported]
            write_json(map_path, data)
            city["files"][city["map"]] = digest(map_path)
            write_json(source, city)
            first = root / "first"
            with patch("tools.city_bridge_finish.MAX_NEW_BRIDGES", 1):
                pipeline(source, first, scenery_batch=True)
            before_path = first / "city.json"
            before = validate(before_path)
            prior_path = asset_path(before_path, before["bridge_finish"])
            prior = read_json(prior_path)
            self.assertEqual(prior["deferred_count"], 1)
            self.assertEqual(prior["placements"][0]["source_feature_id"], "demo/bridge/east")
            self.assertEqual(prior["skipped"][0]["source_feature_id"], unsupported)
            # Old reports use the same placement rows but do not have a triangle count.
            spent = prior.pop("triangles")
            write_json(prior_path, prior)
            before["files"][before["bridge_finish"]] = digest(prior_path)
            write_json(before_path, before)

            blocked = root / "blocked"
            with patch("tools.city_bridge_finish.MAX_TRIANGLES", spent), self.assertRaises(BridgeReviewRequired) as error:
                build(before_path, blocked)
            self.assertFalse(blocked.exists())
            self.assertEqual(error.exception.counts["retained_bridges"], 1)
            self.assertEqual(error.exception.deferred[0]["source_feature_id"], "demo/bridge/west")

            continued = root / "continued"
            pipeline(before_path, continued, scenery_batch=True)
            after_path = continued / "city.json"
            after = validate(after_path)
            report = read_json(asset_path(after_path, after["bridge_finish"]))
            self.assertEqual((report["retained_bridges"], report["added_bridges"]), (1, 1))
            self.assertEqual(report["placements"][0], prior["placements"][0])
            self.assertEqual(report["placements"][1]["source_feature_id"], "demo/bridge/west")
            self.assertEqual(len(review_views(report)), 1)
            self.assertEqual(after["map"], before["map"])
            self.assertEqual(after["visual_layers"][:len(before["visual_layers"])], before["visual_layers"])
            self.assertTrue(before["files"].items() <= after["files"].items())

    def test_inset_tracks_exported_grade_and_uses_same_support_after_reordering(self):
        top = [[0, 2, 0], [4, 2.12, 0], [4, 2.12, .3], [0, 2, .3]]
        base = [[x, y-.9, z] for x, y, z in top]
        rail = dict(vertices=base+top)
        faces = [[top[i] for i in (0, 1, 2)], [top[i] for i in (2, 3, 0)]]
        parts, inset, signature = coping(rail, TriangleSurface(faces))
        bounds = Polygon([p[::2] for p in top])
        self.assertTrue(bounds.covers(inset))
        self.assertGreater(inset.distance(bounds.boundary), .03)
        for _, triangle, _, _ in parts:
            for x, y, _ in triangle:
                self.assertAlmostEqual(y, 2+.03*x+.018)
        self.assertEqual(signature, coping(rail, TriangleSurface(faces[::-1]))[2])

    def test_incomplete_or_wrong_height_visual_support_rejects_finish(self):
        top = [[0, 2, 0], [4, 2, 0], [4, 2, .3], [0, 2, .3]]
        base = [[x, y-.9, z] for x, y, z in top]
        rail = dict(vertices=base+top)
        with self.assertRaisesRegex(ValueError, "missing exported support"):
            coping(rail, TriangleSurface([top[:3]]))
        faces = [[base[i] for i in (0, 1, 2)], [base[i] for i in (2, 3, 0)]]
        with self.assertRaisesRegex(ValueError, "does not match"):
            coping(rail, TriangleSurface(faces))

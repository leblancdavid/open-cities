from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from shapely.geometry import Polygon, box, mapping, shape
from shapely.ops import transform

from tools.city_package import digest, validate
from tools.city_scenery import (apply, constraints, load_aerial, paint_mask, plan,
                                projection, scenery_geometry, surface_hint)
from tools.fetch_aerial import SERVICE, fetch
from tools.fetch_osm import bbox_query, normalize
from tools.reconstruct import ROOT, read_json, write_json
from tools.scenery_data import scenery_kind


class SceneryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.city_path = ROOT / "examples/demo_city/city.json"
        self.city = validate(self.city_path)
        self.data = read_json(self.city_path.parent / self.city["map"])
        self.source = read_json(self.city_path.parent / "sources/source_manifest.json")
        self.source["origin_lon_lat"] = [0, 0]
        self.source_path = self.folder / "manifest.json"
        write_json(self.source_path, self.source)
        self.allowed = constraints(self.city_path, self.city, self.data)["allowed"]
        # Deliberately includes cutouts for all baseline buildings/roads.
        self.region = self.allowed.envelope
        self.layout = dict(type="FeatureCollection", features=[
            dict(type="Feature", id="fixture/parking", properties={"amenity": "parking"},
                 geometry=mapping(transform(projection([0, 0], True), self.region)))])
        self.layout_path = self.folder / "layout.geojson"
        write_json(self.layout_path, self.layout)

    def review(self, name="review"):
        return plan(self.city_path, self.folder / name, self.layout_path, self.source_path)

    def approve(self, folder="review", selections=None):
        path = self.folder / folder / "plan.json"
        selections = selections or [dict(id=c["id"], kind=c["kind"])
                                    for c in read_json(path)["candidates"] if c["basis"] == "mapped"]
        approval = self.folder / "approval.json"
        write_json(approval, dict(schema_version=1, plan_sha256=digest(path), selections=selections))
        return approval

    def test_semantics_do_not_invent_parks_or_surface_garages(self):
        self.assertEqual(scenery_kind({"leisure": "park"}), "park")
        self.assertEqual(scenery_kind({"landuse": "grass"}), "grass")
        self.assertEqual(scenery_kind({"highway": "pedestrian", "area": "yes"}), "plaza")
        for tags in ({"landuse": "residential"}, {"highway": "pedestrian"},
                     {"amenity": "parking", "parking": "multi-storey"},
                     {"amenity": "parking", "location": "underground"},
                     {"amenity": "parking", "layer": "-1"},
                     {"amenity": "parking", "building": "parking"}):
            self.assertIsNone(scenery_kind(tags))

    def test_existing_riverfront_meadow_is_reserved(self):
        city = dict(self.city)
        city["riverfront"] = "riverfront.json"
        meadow = self.allowed.representative_point().buffer(2).intersection(self.allowed)
        report = self.folder / "riverfront.json"
        write_json(report, dict(meadow_geometry=mapping(meadow)))
        from tools.city_scenery import asset_path as resolve
        def local_asset(manifest, relative):
            return report if relative == "riverfront.json" else resolve(manifest, relative)
        with patch("tools.city_scenery.asset_path", side_effect=local_asset):
            result = constraints(self.city_path, city, self.data)
        self.assertLess(result["allowed"].intersection(meadow).area, 1e-8)
        self.assertGreater(self.allowed.intersection(meadow).area, 1)

    def test_normalizer_preserves_area_holes_and_suppresses_members(self):
        def ring(points):
            return [dict(lon=x, lat=y) for x, y in points]
        outer = ring([(0, 0), (.001, 0), (.001, .001), (0, .001), (0, 0)])
        inner = ring([(.0002, .0002), (.0004, .0002), (.0004, .0004), (.0002, .0002)])
        raw = dict(elements=[
            dict(type="way", id=1, tags={"leisure": "park"}, geometry=outer),
            dict(type="relation", id=2, tags={"type": "multipolygon", "leisure": "park"},
                 members=[dict(type="way", ref=1, role="outer", geometry=outer),
                          dict(type="way", ref=3, role="inner", geometry=inner)])])
        normalized, warnings = normalize(raw)
        self.assertEqual(warnings, [])
        self.assertEqual(len(normalized["features"]), 1)
        geo = shape(normalized["features"][0]["geometry"])
        self.assertEqual(len(geo.geoms[0].interiors), 1)
        raw["elements"][1]["members"][1]["geometry"] = []
        normalized, warnings = normalize(raw)
        self.assertEqual(normalized["features"], [])
        self.assertEqual(len(warnings), 1)

    def test_query_includes_scenery_without_changing_download_bounds(self):
        query = bbox_query([-.001, -.001, .001, .001])
        for tag in ('"amenity"="parking"', '"leisure"', '"landuse"', '"area"="yes"'):
            self.assertIn(tag, query)
        with self.assertRaises(ValueError):
            bbox_query([-1, -1, 1, 1])

    def test_projection_roundtrip_uses_city_axes(self):
        geo = box(-119.814, 39.524, -119.812, 39.526)
        origin = [-119.813, 39.525]
        local = transform(projection(origin), geo)
        self.assertLess(local.bounds[1], 0)
        restored = transform(projection(origin, True), local)
        np.testing.assert_allclose(restored.bounds, geo.bounds, atol=1e-10)

    def test_review_apply_preserves_every_inherited_asset_and_collision(self):
        report = self.review()
        self.assertTrue((self.folder / "review/review.png").exists())
        self.assertTrue(report["candidates"])
        self.assertTrue(all(c["approval_required"] for c in report["candidates"]))
        for candidate in report["candidates"]:
            self.assertLess(shape(candidate["geometry"]).difference(self.allowed).area, 1e-7)
        approval = self.approve()
        result = apply(self.city_path, self.folder / "review/plan.json", approval, self.folder / "built")
        built = validate(self.folder / "built/city.json")
        for relative, sha in self.city["files"].items():
            self.assertEqual(digest(self.folder / "built" / relative), sha)
        self.assertEqual(built["visual_overrides"], self.city["visual_overrides"])
        self.assertFalse(result["collision_changed"])
        self.assertFalse(result["driveway_access_verified"])
        self.assertGreater(result["triangles"], 0)
        self.assertEqual(built["scenery"], "scenery/report.json")
        with self.assertRaisesRegex(ValueError, "already applied"):
            plan(self.folder / "built/city.json", self.folder / "again")

    def test_repeat_reviews_and_builds_are_deterministic(self):
        one, two = self.review(), self.review("review2")
        self.assertEqual(one, two)
        self.assertEqual(digest(self.folder / "review/review.png"), digest(self.folder / "review2/review.png"))
        approval = self.approve()
        for name in ("first", "second"):
            apply(self.city_path, self.folder / "review/plan.json", approval, self.folder / name)
        self.assertEqual(validate(self.folder / "first/city.json")["files"],
                         validate(self.folder / "second/city.json")["files"])

    def test_approval_requires_exact_plan_and_no_semantic_relabeling(self):
        self.review()
        plan_path = self.folder / "review/plan.json"
        approval = self.approve(selections=[dict(id="M001", kind="park")])
        with self.assertRaisesRegex(ValueError, "relabeled"):
            apply(self.city_path, plan_path, approval, self.folder / "bad")
        self.assertFalse((self.folder / "bad").exists())
        approval = self.approve()
        report = read_json(plan_path)
        report["policy"] += " changed"
        write_json(plan_path, report)
        with self.assertRaisesRegex(ValueError, "exact plan"):
            apply(self.city_path, plan_path, approval, self.folder / "bad")

    def test_stale_review_and_tampered_sources_rejected_before_writes(self):
        self.review()
        path = self.folder / "review/plan.json"
        approval = self.approve()
        (self.folder / "review/source_layout.geojson").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "snapshot hash"):
            apply(self.city_path, path, approval, self.folder / "bad")
        report = read_json(path)
        report["source_city_sha256"] = "stale"
        write_json(path, report)
        with self.assertRaisesRegex(ValueError, "stale"):
            apply(self.city_path, path, approval, self.folder / "bad")
        self.assertFalse((self.folder / "bad").exists())

    def test_overwrite_and_origin_guards(self):
        self.review()
        with self.assertRaisesRegex(ValueError, "must be new"):
            self.review()
        self.source["origin_lon_lat"] = [1, 1]
        write_json(self.source_path, self.source)
        with self.assertRaisesRegex(ValueError, "origin"):
            self.review("wrong_origin")

    def test_mask_and_hints_respect_holes_nodata_and_coverage(self):
        area = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)],
                       holes=[[(40, 40), (60, 40), (60, 60), (40, 60)]])
        mask = paint_mask(area, (100, 100), (0, 0, 100, 100))
        self.assertEqual(mask.getpixel((50, 50)), 0)
        self.assertEqual(mask.getpixel((10, 10)), 255)
        for color, expected in (((55, 120, 45, 255), "vegetation_hint"),
                                ((140, 140, 140, 255), "paved_hint"),
                                ((150, 120, 85, 255), "bare_ground_hint"),
                                ((0, 0, 0, 0), "unknown")):
            aerial = ({}, Image.new("RGBA", (100, 100), color), (0, 0, 100, 100))
            self.assertEqual(surface_hint(area, aerial)[0], expected)
            self.assertEqual(surface_hint(box(90, 90, 110, 110), aerial)[0], "unknown")
        self.assertEqual(surface_hint(area, None)[0], "unknown")

    def test_generated_surfaces_stay_inside_approved_footprints(self):
        area = box(0, 0, 35, 35).difference(box(12, 12, 18, 18))
        for kind in ("parking", "park", "woodland", "grass", "plaza"):
            surfaces, trees = scenery_geometry([dict(id="test", kind=kind, geometry=mapping(area))])
            self.assertTrue(surfaces)
            for name, points, _, _ in surfaces:
                if name.startswith(("leaf_", "bark_")):
                    continue
                polygon = Polygon(np.asarray(points)[:, [0, 2]])
                self.assertLess(polygon.difference(area).area, 1e-7)
            for tree in trees:
                x, z = tree["position"]
                self.assertTrue(area.covers(box(x-1, z-1, x+1, z+1)))

    def test_aerial_cache_is_opt_in_bounded_and_records_actual_extent(self):
        bbox = [-.001, -.001, .001, .001]
        with patch("tools.fetch_aerial.request_json") as request:
            with self.assertRaisesRegex(ValueError, "Network disabled"):
                fetch(bbox, self.folder / "aerial")
            request.assert_not_called()
        # For this equatorial bbox the downloader requests 372 x 372 pixels.
        payload = BytesIO()
        Image.new("RGBA", (372, 372), (70, 120, 50, 255)).save(payload, format="PNG")
        catalog = {"features": [{"attributes": {"Year": 2022}}]}
        exported = dict(href=SERVICE+"/test.png",
                        extent=dict(xmin=-.001, ymin=-.001, xmax=.001, ymax=.001,
                                    spatialReference={"wkid": 4326}))
        with patch("tools.fetch_aerial.request_json", side_effect=[catalog, exported]), \
                patch("tools.fetch_aerial.request_bytes", return_value=payload.getvalue()):
            meta = fetch(bbox, self.folder / "aerial", True)
        self.assertEqual(meta["bbox"], bbox)
        self.assertEqual(meta["catalog_candidates"], catalog["features"])
        load_aerial(self.folder / "aerial/manifest.json", [0, 0])
        (self.folder / "aerial/aerial.png").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            load_aerial(self.folder / "aerial/manifest.json", [0, 0])
        with self.assertRaisesRegex(ValueError, "must be new"):
            fetch(bbox, self.folder / "aerial", True)


if __name__ == "__main__":
    unittest.main()

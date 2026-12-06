from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon, box

from tests import test_city_pipeline
from tools.city_mapped_paving import build, material, review_views, supported_lot
from tools.city_package import asset_path, validate
from tools.city_scenery_batch import build as build_batch
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import export_gltf, read_json


class MappedPavingTests(unittest.TestCase):
    def test_bulk_continuation_for_all_ground_types_keeps_reviewed_overlays(self):
        cases = (
            ("parking", "mapped_paving", dict(amenity="parking", parking="surface", surface="asphalt")),
            ("grass", "mapped_grass", {"landuse": "grass"}),
            ("plaza", "mapped_plaza", dict(highway="pedestrian", area="yes", surface="concrete")),
        )
        for cover, field, tags in cases:
            with self.subTest(cover=cover), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)

                def tag_surfaces(layout):
                    for feature in layout["features"]:
                        if feature["id"] in ("fixture/parking", "fixture/park"):
                            feature["properties"] = dict(tags)

                source = test_city_pipeline.CityPipelineTests.make_city(root/"source", tag_surfaces)
                first = root/"first"
                with patch("tools.city_mapped_paving.MAX_NEW_AREAS", 1):
                    initial = build(source, first, cover=cover)
                self.assertEqual(initial["added_areas"], 1)
                self.assertTrue(any("budget" in row["reason"] for row in initial["skipped"]))
                inherited = first/"city.json"
                before = validate(inherited)
                old_report = read_json(asset_path(inherited, before[field]))

                target = root/"continued"
                stages, applied = build_batch(inherited, target)
                self.assertIn(field, applied, stages)
                manifest = target/"city.json"
                after = validate(manifest)
                report = read_json(asset_path(manifest, after[field]))
                self.assertEqual((report["retained_areas"], report["added_areas"]), (1, 1))
                self.assertEqual(report["placements"][:1], old_report["placements"])
                self.assertEqual(before["map"], after["map"])
                self.assertEqual(before["visual_layers"], after["visual_layers"][:len(before["visual_layers"])])
                self.assertTrue(before["files"].items() <= after["files"].items())
                data = read_json(asset_path(manifest, after["map"]))
                self.assertEqual(len(review_views(report, cover, data)), 1)
                stages, applied = build_batch(manifest, root/"repeat")
                self.assertFalse(applied)
                self.assertEqual(next(s for s in stages if s["stage"] == field)["status"], "retained")

    def test_grass_uses_explicit_landcover_and_keeps_source_assets(self):
        def tag_grass(layout):
            for feature in layout["features"]:
                if feature["id"] == "fixture/park":
                    feature["properties"] = {"landuse": "grass"}

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = test_city_pipeline.CityPipelineTests.make_city(root / "source", tag_grass)
            before = validate(source)
            result = build(source, root / "candidate", cover="grass")
            candidate = root / "candidate"
            after = validate(candidate / "city.json")
            self.assertTrue(before["files"].items() <= after["files"].items())
            self.assertEqual(before["map"], after["map"])
            self.assertEqual([row["source_feature_id"] for row in result["placements"]], ["fixture/park"])
            audit = read_json(candidate / after["scenery_finish"])
            self.assertTrue(any(row["material_name"] == "Scenery_grass" and row["status"] == "textured"
                                for row in audit["coverage"]))

    def test_package_adds_only_eligible_lots_and_preserves_inherited_files(self):
        def tag_lots(layout):
            for feature in layout["features"]:
                if feature["properties"].get("amenity") == "parking":
                    feature["properties"].update(parking="surface", surface="concrete")

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = test_city_pipeline.CityPipelineTests.make_city(root / "source", tag_lots)
            before = validate(source)
            result = build(source, root / "candidate")
            candidate = root / "candidate"
            after = validate(candidate / "city.json")
            self.assertTrue(before["files"].items() <= after["files"].items())
            self.assertEqual(before["map"], after["map"])
            self.assertTrue(result["placements"])
            self.assertTrue(all(row["material"] == "concrete" for row in result["placements"]))
            materials = read_json(candidate / after["scenery_finish"])
            self.assertTrue(any(row["material_name"] == "Urban_concrete" and row["status"] == "textured"
                                for row in materials["coverage"]))

    def test_only_mapped_surface_materials_are_eligible(self):
        tags = dict(amenity="parking", parking="surface", surface="asphalt")
        self.assertEqual(material(tags), ("asphalt", "Scenery_parking"))
        self.assertEqual(material(dict(tags, surface="concrete")), ("sidewalk", "Urban_concrete"))
        for patch in ({"surface": None}, {"parking": "multi-storey"}, {"building": "yes"},
                      {"location": "roof"}, {"covered": "yes"}, {"layer": "1"}):
            self.assertIsNone(material(dict(tags, **patch)))

    def test_overlay_follows_terrain_and_clips_clearances_independently_of_face_order(self):
        a, b, c, d = (0, 7, 0), (20, 8, 0), (20, 8, 20), (0, 7, 20)
        ground = [[a, b, c], [a, c, d]]
        lot = box(2, 2, 18, 18)
        reserved = box(8, 8, 12, 12)
        for faces in (ground, ground[::-1]):
            parts, area, _ = supported_lot(lot, TriangleSurface(faces), reserved, "asphalt", None)
            self.assertAlmostEqual(area.area, lot.area-reserved.area)
            self.assertAlmostEqual(area.intersection(reserved).area, 0)
            for _, face, _, _ in parts:
                for x, y, _ in face:
                    self.assertAlmostEqual(y, 7+x*.05+.018)
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            supported_lot(lot, TriangleSurface(ground+ground), Polygon(), "asphalt", None)

    def test_clipping_slivers_cannot_break_float32_export(self):
        def panel(lo, hi):
            a, b, c, d = (lo, 7, 0), (hi, 7, 0), (hi, 7, 20), (lo, 7, 20)
            return [[a, b, c], [a, c, d]]

        lot = box(2, 2, 10.0000001, 18)
        surface = TriangleSurface(panel(0, 10) + panel(10, 20))
        parts, added, origin = supported_lot(lot, surface, Polygon(), "asphalt", None)
        self.assertGreater(added.area, 127.99)
        self.assertLess(added.area, lot.area)
        with tempfile.TemporaryDirectory() as temp:
            export_gltf([(name, [(point-origin).tolist() for point in face], color, inferred)
                         for name, face, color, inferred in parts], Path(temp)/"clipped.gltf")

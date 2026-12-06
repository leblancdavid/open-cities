from pathlib import Path
import tempfile
import unittest

from shapely.geometry import Polygon, box

from tests import test_city_pipeline
from tools.city_mapped_paving import build, material, supported_lot
from tools.city_package import validate
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import read_json


class MappedPavingTests(unittest.TestCase):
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
            parts, area = supported_lot(lot, TriangleSurface(faces), reserved, "asphalt", None)
            self.assertAlmostEqual(area.area, lot.area-reserved.area)
            self.assertAlmostEqual(area.intersection(reserved).area, 0)
            for _, face, _, _ in parts:
                for x, y, _ in face:
                    self.assertAlmostEqual(y, 7+x*.05+.018)
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            supported_lot(lot, TriangleSurface(ground+ground), Polygon(), "asphalt", None)

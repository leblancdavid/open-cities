import copy
import unittest

import numpy as np

from tools.building_templates import classify, generate, levels_for, lowrise_build, registry, stable_key


class BuildingTemplateTests(unittest.TestCase):
    def building(self, **changes):
        b = dict(id="fixture/house", footprint=[[0, 0, 0], [12, 0, 0], [12, 0, 8], [0, 0, 8]],
                 height_m=4.5, properties={"building": "house", "building:levels": "1"})
        b.update(changes)
        return b

    def test_registry_capabilities_and_tag_priority(self):
        catalog = registry()
        for tags, kind in [
            ({"building": "roof", "amenity": "fuel"}, "roof_only"),
            ({"building": "commercial", "amenity": "fuel"}, "gas_station"),
            ({"shop": "mall"}, "mall"), ({"shop": "convenience"}, "convenience_store"),
            ({"building": "apartments"}, "apartments"),
            ({"building": "residential"}, "residential"),
            ({"building": "commercial"}, "commercial"),
            ({"building": "apartments", "residential": "condominium"}, "condominium"),
            ({"building": "detached"}, "house"), ({"building": "church"}, "religious"),
            ({"parking": "multi-storey"}, "parking_structure"), ({"amenity": "library"}, "civic"),
            ({"shop": "books"}, "retail"), ({"office": "company"}, "office"),
            ({"building": "yes", "name": "Grand Condo Mall Fuel Station"}, "generic")]:
            with self.subTest(tags=tags):
                result, evidence = classify(tags)
                self.assertEqual(result, kind)
                self.assertIn(kind, catalog["archetypes"])
                self.assertNotIn("name", evidence)
        for kind in ("mall", "gas_station", "religious"):
            self.assertEqual(catalog["archetypes"][kind]["status"], "needs_template")
            self.assertFalse(catalog["archetypes"][kind]["variants"])

    def test_lowrise_roofs_have_closed_outward_source_height_shells(self):
        for roof in ("flat", "gable", "hip"):
            for angle in (0, .45, 1.57):
                b = self.building()
                c, s = np.cos(angle), np.sin(angle)
                for point in b["footprint"]:
                    x, _, z = point
                    point[0], point[2] = c*x-s*z+45, s*x+c*z-18
                surfaces, report = lowrise_build(b, dict(roof=roof, layout="residential"), 0)
                quality = report["shell_quality"]
                self.assertEqual(quality["connected_components"], 1)
                self.assertEqual(quality["boundary_edges"], 0)
                self.assertEqual(quality["nonmanifold_edges"], 0)
                self.assertGreater(quality["signed_volume_m3"], 0)
                points = np.asarray([p for _, face, _, _ in surfaces for p in face])
                self.assertAlmostEqual(points[:, 1].max(), b["height_m"])
                self.assertAlmostEqual(points[:, 1].min(), 0)
                self.assertTrue(np.isfinite(points).all())
                for _, face, _, _ in surfaces:
                    normal = np.cross(np.asarray(face)[1]-face[0], np.asarray(face)[2]-face[0])
                    self.assertGreater(np.linalg.norm(normal), 1e-8)
                self.assertEqual(report["levels"], 1)
                self.assertTrue(report["opaque_facade_overlays"])
                self.assertTrue(any(o["kind"] == "door" for o in report["openings"]))

    def test_hip_roofs_cover_square_near_square_and_rotated_footprints(self):
        for width, depth in ((8, 8), (8, 8.01), (8, 8.03), (8, 14), (14, 8)):
            for offset in range(4):
                ring = [[0, 0, 0], [width, 0, 0], [width, 0, depth], [0, 0, depth]]
                b = self.building(footprint=ring[offset:]+ring[:offset])
                surfaces, report = lowrise_build(b, dict(roof="hip", layout="residential"), 0)
                self.assertEqual(report["shell_quality"]["boundary_edges"], 0)
                self.assertEqual(report["shell_quality"]["nonmanifold_edges"], 0)
                self.assertGreater(report["shell_quality"]["signed_volume_m3"], 0)
                for _, face, _, _ in surfaces:
                    self.assertGreater(np.linalg.norm(np.cross(np.subtract(face[1], face[0]),
                                                               np.subtract(face[2], face[0]))), 1e-8)

    def test_base_bands_leave_doors_clear_and_details_stay_below_roof(self):
        for roof in ("flat", "gable", "hip"):
            _, report = lowrise_build(self.building(), dict(roof=roof, layout="residential"), 0)
            self.assertTrue(report["facade_details"])
            for detail in report["facade_details"]:
                self.assertGreaterEqual(detail["bottom"], 0)
                self.assertLessEqual(detail["top"], report["height_m"])
                if detail["role"] == "plinth":
                    for opening in report["openings"]:
                        if opening["side"] == detail["side"] and opening["kind"] == "door":
                            self.assertTrue(detail["right"] < opening["center_u_m"]-opening["width_m"]/2 or
                                            detail["left"] > opening["center_u_m"]+opening["width_m"]/2)

    def test_lowrise_rejects_unsafe_or_unsupported_envelopes(self):
        for change in [
            dict(height_m=2), dict(height_m=13), dict(properties={"building:levels": "4"}),
            dict(properties={"building:levels": "2.5"}),
            dict(footprint=[[0, 0, 0], [12, 0, 0], [10, 0, 8], [0, 0, 8]]),
            dict(footprint=[[0, 1, 0], [12, 1, 0], [12, 1, 8], [0, 1, 8]]),
            dict(footprint=[[0, 0, 0], [40, 0, 0], [40, 0, 40], [0, 0, 40]])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                lowrise_build(self.building(**change), dict(roof="gable", layout="residential"), 0)

    def test_unmapped_house_levels_use_eaves_not_total_roof_height(self):
        _, report = lowrise_build(self.building(properties={}), dict(roof="gable", layout="residential"), 0)
        self.assertEqual(report["levels"], 1)
        self.assertEqual(report["levels_basis"], "inferred")

    def test_generation_is_deterministic_and_never_mutates_source(self):
        b = self.building()
        before = copy.deepcopy(b)
        variant = dict(generator="lowrise", roof="flat", layout="shop")
        self.assertEqual(generate(b, variant, 1), generate(b, variant, 1))
        self.assertEqual(b, before)
        _, warm = generate(b, variant, 1)
        _, neutral = generate(b, {**variant, "palette": "neutral"}, 1)
        self.assertEqual(neutral["palette_name"], "neutral")
        self.assertNotEqual(warm["palette"]["wall"], neutral["palette"]["wall"])
        self.assertEqual(warm["shell_quality"], neutral["shell_quality"])
        self.assertEqual(stable_key("seed", b["id"], "variant"), stable_key("seed", b["id"], "variant"))
        self.assertNotEqual(stable_key("seed", b["id"], "variant"), stable_key("other", b["id"], "variant"))

    def test_non_integer_or_oversized_levels_do_not_silently_round(self):
        for value in ("nan", "two", "2.5", "17"):
            with self.assertRaises(ValueError):
                levels_for(self.building(properties={"building:levels": value}))


if __name__ == "__main__":
    unittest.main()

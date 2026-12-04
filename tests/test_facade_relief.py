"""Synthetic architectural-detail coverage, independent of any city."""
import copy
import unittest

import numpy as np

from tools.building_templates import generate, registry, template_signature


class FacadeReliefTests(unittest.TestCase):
    def building(self, width=12, depth=8):
        return dict(id="synthetic/house", height_m=4.5, properties={},
                    footprint=[[0, 0, 0], [width, 0, 0], [width, 0, depth], [0, 0, depth]])

    def variant(self, layout="residential", roof="gable"):
        return dict(generator="lowrise", roof=roof, layout=layout, facade_detail="framed")

    def test_geometry_bounds_roles_and_opening_clearance(self):
        for width, depth in ((3, 6), (12, 8), (8, 14)):
            for roof in ("flat", "gable", "hip"):
                for layout in ("residential", "shop", "neutral"):
                    with self.subTest(width=width, depth=depth, roof=roof, layout=layout):
                        building = self.building(width, depth)
                        surfaces, report = generate(building, self.variant(layout, roof), 0)
                        plain, baseline = generate(building, dict(generator="lowrise", roof=roof,
                                                                 layout=layout), 0)
                        self.assertEqual(report["openings"], baseline["openings"])
                        self.assertEqual(report["shell_quality"], baseline["shell_quality"])
                        self.assertGreater(len(surfaces), len(plain))
                        self.assertLess(report["triangles"], 5000)
                        self.assertTrue(all(name.split("_")[0] in report["palette"]
                                            for name, _, _, _ in surfaces))
                        for _, face, _, _ in surfaces:
                            points = np.asarray(face)
                            self.assertTrue(np.isfinite(points).all())
                            self.assertGreater(np.linalg.norm(np.cross(points[1]-points[0],
                                                                       points[2]-points[0])), 1e-8)
                            self.assertGreaterEqual(points[:, 1].min(), 0)
                            self.assertLessEqual(points[:, 1].max(), building["height_m"])
                        relief = [d for d in report["facade_details"] if "kind" in d]
                        self.assertTrue(relief)
                        for d in relief:
                            self.assertLessEqual(d["projection_m"], .15+1e-9)
                            for opening in report["openings"]:
                                if opening["side"] != d["side"]:
                                    continue
                                if opening["kind"] == "door" or layout != "residential":
                                    self.assertTrue(
                                        d["right"] <= opening["center_u_m"]-opening["width_m"]/2 or
                                        d["left"] >= opening["center_u_m"]+opening["width_m"]/2 or
                                        d["top"] <= opening["bottom"] or d["bottom"] >= opening["top"])

    def test_rotated_and_reordered_footprints_and_expansion(self):
        variant = self.variant()
        building = self.building(11.8, 8.2)
        original = copy.deepcopy(building)
        expected = generate(building, variant, 0)
        generate(self.building(15, 10), variant, 2)
        self.assertEqual(generate(building, variant, 0), expected)
        self.assertEqual(building, original)
        for offset in range(4):
            b = copy.deepcopy(building)
            ring = b["footprint"]
            b["footprint"] = ring[offset:]+ring[:offset]
            for p in b["footprint"]:
                x, _, z = p
                p[0], p[2] = .8*x-.6*z+123, .6*x+.8*z-456
            _, report = generate(b, variant, (-offset) % 4)
            self.assertEqual(report["triangles"], expected[1]["triangles"])
            self.assertEqual(report["shell_quality"]["boundary_edges"], 0)

    def test_registered_variants_and_signatures(self):
        variants = registry()["archetypes"]["house"]["variants"]
        self.assertTrue(any(v.get("facade_detail") == "framed" for v in variants))
        plain = dict(generator="lowrise", layout="residential", roof="gable")
        self.assertNotEqual(template_signature(plain), template_signature(self.variant()))
        with self.assertRaisesRegex(ValueError, "facade detail"):
            generate(self.building(), {**plain, "facade_detail": "unknown"}, 0)


if __name__ == "__main__":
    unittest.main()

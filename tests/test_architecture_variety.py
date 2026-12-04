import copy
import unittest

import numpy as np

from tools.reconstruct import ROOT, read_json
from tools.regularized_building import build, validate_config, wall_features


class ArchitectureVarietyTests(unittest.TestCase):
    def config(self, style):
        cfg = read_json(ROOT / "config/regularized_building.json")
        cfg.update(read_json(ROOT / "config/architecture_styles.json")["styles"][style])
        return cfg

    def test_profiles_are_distinct_closed_height_preserving_shells(self):
        building = dict(footprint=[[0, 0, 0], [24, 0, 0], [24, 0, 18], [0, 0, 18]],
                        height_m=18, properties={"building:levels": "6"})
        counts = []
        for style in ("heritage_shopfront", "framed_office", "warm_residential"):
            with self.subTest(style=style):
                cfg = self.config(style)
                vertices, faces, materials, report = build(building, cfg)
                quality = report["quality"]
                self.assertEqual(quality["connected_components"], 1)
                self.assertEqual(quality["boundary_edges"], 0)
                self.assertEqual(quality["nonmanifold_edges"], 0)
                self.assertEqual(quality["euler_characteristic"], 2)
                self.assertGreater(quality["signed_volume_m3"], 0)
                self.assertLessEqual(quality["triangles"], cfg["triangle_budget"])
                self.assertEqual(vertices[:, 1].max(), 18)
                self.assertEqual(vertices[:, 1].min(), 0)
                roof = [vertices[f] for f, m in zip(faces, materials)
                        if m == "roof" and np.ptp(vertices[f, 1]) < 1e-6]
                self.assertTrue(roof)
                self.assertTrue(all(np.allclose(f[:, 1], 18-cfg["parapet_height_m"]) for f in roof))
                counts.append(report["feature_count"])
        self.assertEqual(len(set(counts)), 3)

    def test_office_columns_keep_outer_width_and_ground_floor(self):
        cfg = self.config("framed_office")
        single = copy.deepcopy(cfg)
        single.pop("upper_window_columns")
        single.pop("upper_window_column_gap_m")
        features = wall_features(24, 18, 6, True, cfg)[0]
        old = wall_features(24, 18, 6, True, single)[0]
        ground = cfg["ground_floor_height_m"]
        self.assertEqual([f for f in features if f["bottom"] < ground],
                         [f for f in old if f["bottom"] < ground])
        upper = [f for f in features if f["bottom"] >= ground]
        old_upper = [f for f in old if f["bottom"] >= ground]
        self.assertEqual(len(upper), 3*len(old_upper))
        for i, original in enumerate(old_upper):
            group = upper[3*i:3*i+3]
            self.assertAlmostEqual(group[0]["left"], original["left"])
            self.assertAlmostEqual(group[-1]["right"], original["right"])
            for a, b in zip(group, group[1:]):
                self.assertAlmostEqual(b["left"]-a["right"], 0.16)

    def test_invalid_column_profiles_rejected(self):
        for key, value in (("upper_window_columns", True), ("upper_window_columns", 0),
                           ("upper_window_columns", 4), ("upper_window_columns", 2.5),
                           ("upper_window_column_gap_m", float("nan")),
                           ("upper_window_column_gap_m", 0.9),
                           ("upper_window_pair_gap_m", 0.2)):
            cfg = self.config("framed_office")
            cfg[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_config(cfg)
        cfg = self.config("framed_office")
        cfg["max_window_width_m"] = 1
        with self.assertRaisesRegex(ValueError, "too narrow"):
            wall_features(24, 18, 6, True, cfg)

    def test_completion_styles_are_closed_distinct_and_height_preserving(self):
        building = dict(footprint=[[0, 0, 0], [28, 0, 0], [28, 0, 18], [0, 0, 18]],
                        height_m=18, properties={"building:levels": "6"})
        colours, counts = [], []
        for style in ("banded_commercial", "sandstone_civic", "olive_residential"):
            cfg = self.config(style)
            validate_config(cfg)
            vertices, faces, materials, report = build(building, cfg)
            self.assertEqual(report["quality"]["connected_components"], 1)
            self.assertEqual(report["quality"]["boundary_edges"], 0)
            self.assertEqual(report["quality"]["nonmanifold_edges"], 0)
            self.assertGreater(report["quality"]["signed_volume_m3"], 0)
            self.assertEqual(vertices[:, 1].min(), 0)
            self.assertEqual(vertices[:, 1].max(), 18)
            self.assertLessEqual(len(faces), cfg["triangle_budget"])
            roof = [vertices[face] for face, material in zip(faces, materials)
                    if material == "roof" and np.ptp(vertices[face, 1]) < 1e-6]
            self.assertTrue(roof)
            self.assertTrue(all(np.allclose(face[:, 1], 18-cfg["parapet_height_m"]) for face in roof))
            colours.append(tuple(cfg["palette"]["wall"]))
            counts.append(report["feature_count"])
        self.assertEqual(len(set(colours)), 3)
        self.assertEqual(len(set(counts)), 3)

    def test_banded_commercial_supports_source_maximum_height_and_storeys(self):
        building = dict(footprint=[[0, 0, 0], [18, 0, 0], [18, 0, 24], [0, 0, 24]],
                        height_m=48, properties={"building:levels": "16"})
        vertices, faces, _, report = build(building, self.config("banded_commercial"))
        self.assertEqual(report["levels"], 16)
        self.assertEqual(vertices[:, 1].max(), 48)
        self.assertEqual(report["quality"]["boundary_edges"], 0)
        self.assertLess(len(faces), 60000)


if __name__ == "__main__":
    unittest.main()

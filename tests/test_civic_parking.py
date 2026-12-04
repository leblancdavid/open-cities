import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from tools.city_design import run
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import build, validate_config, wall_features


class CivicParkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = read_json(ROOT / "config/regularized_building.json")
        styles = read_json(ROOT / "config/architecture_styles.json")["styles"]
        cls.configs = {name: {**base, **styles[name]} for name in ("civic_stone", "parking_concrete")}
        cls.building = dict(id="fixture/program", footprint=[[0, 0, 0], [28, 0, 0], [28, 0, 22], [0, 0, 22]],
                            height_m=9, height_source="synthetic", properties={"building:levels": "3"})

    def test_both_programs_are_closed_bounded_solids_at_source_height(self):
        for cfg in self.configs.values():
            vertices, _, _, report = build(self.building, cfg)
            self.assertEqual(report["quality"]["connected_components"], 1)
            self.assertEqual(report["quality"]["boundary_edges"], 0)
            self.assertEqual(report["quality"]["nonmanifold_edges"], 0)
            self.assertEqual(report["quality"]["euler_characteristic"], 2)
            self.assertLessEqual(report["quality"]["triangles"], cfg["triangle_budget"])
            self.assertEqual(vertices[:, 1].min(), 0)
            self.assertEqual(vertices[:, 1].max(), 9)
            restored = np.array(report["base_footprint_local"])+report["source_center_xz"]
            np.testing.assert_allclose(restored, np.array(self.building["footprint"])[:, [0, 2]])
            self.assertEqual(report["facade_program"], cfg["facade_program"])

    def test_civic_portal_is_centred_with_odd_and_even_bays(self):
        cfg = self.configs["civic_stone"]
        for length in (14, 21, 28, 49):
            features, _, _ = wall_features(length, 9, 3, True, cfg)
            doors = [f for f in features if f["kind"] == "door"]
            self.assertEqual(len(doors), 1)
            door = doors[0]
            self.assertAlmostEqual((door["left"]+door["right"])/2, length/2)
            self.assertAlmostEqual(door["bottom"], 0.12)
            for window in [f for f in features if f["kind"] == "window" and f["top"] < 3.6]:
                self.assertTrue(window["right"] < door["left"]-0.4 or window["left"] > door["right"]+0.4)
            self.assertGreaterEqual(sum(f["kind"] == "trim" for f in features), 7)

    def test_civic_service_edges_do_not_invent_extra_portals(self):
        features = wall_features(28, 9, 3, False, self.configs["civic_stone"])[0]
        self.assertFalse(any(f["kind"] == "door" for f in features))
        self.assertFalse(any(f["kind"] == "sign" for f in features))

    def test_parking_upper_slots_are_horizontal_not_residential_windows(self):
        cfg = self.configs["parking_concrete"]
        features = wall_features(74, 9, 3, True, cfg)[0]
        slots = [f for f in features if f["kind"] == "window" and f["bottom"] >= cfg["ground_floor_height_m"]]
        self.assertTrue(slots)
        for slot in slots:
            self.assertGreater((slot["right"]-slot["left"])/(slot["top"]-slot["bottom"]), 4)
        doors = [f for f in features if f["kind"] == "door"]
        self.assertEqual(len(doors), 1)
        self.assertGreaterEqual(doors[0]["right"]-doors[0]["left"], 5)
        self.assertAlmostEqual(doors[0]["bottom"], 0.12)
        self.assertEqual(sum(f["kind"] == "sign" for f in features), 1)
        self.assertEqual(sum(f["kind"] == "trim" for f in features), 4)

    def test_parking_deck_bands_and_recess_depth_are_explicit(self):
        cfg = self.configs["parking_concrete"]
        _, _, _, report = build(self.building, cfg)
        self.assertEqual(report["storey_band_count"], 1)
        self.assertEqual(cfg["storey_band_interval"], 1)
        self.assertGreater(cfg["storey_band_height_m"], 0.32)
        self.assertGreater(cfg["window_inset_m"], 0.1)

    def test_bad_programs_and_wide_legacy_windows_rejected(self):
        base = read_json(ROOT / "config/regularized_building.json")
        for changes in (dict(facade_program="stadium"), dict(facade_program="civic"),
                        dict(max_window_width_m=6), dict(storey_band_height_m=0.4),
                        dict(storey_band_interval=True), dict(storey_band_interval=0)):
            with self.assertRaises(ValueError):
                validate_config({**base, **changes})
        for width in (True, 9, float("nan")):
            with self.assertRaises(ValueError):
                validate_config({**self.configs["parking_concrete"], "max_window_width_m": width})
        for height in (True, -0.1, 1, float("nan")):
            with self.assertRaises(ValueError):
                validate_config({**self.configs["parking_concrete"], "storey_band_height_m": height})

    def test_legacy_band_profile_is_unchanged_by_explicit_default_height(self):
        base = read_json(ROOT / "config/regularized_building.json")
        styles = read_json(ROOT / "config/architecture_styles.json")["styles"]
        cfg = {**base, **styles["limestone_residential"]}
        building = copy.deepcopy(self.building)
        building["height_m"] = 21
        building["properties"]["building:levels"] = 7
        first = build(building, cfg)
        second = build(building, {**cfg, "storey_band_height_m": 0.32})
        np.testing.assert_array_equal(first[0], second[0])
        np.testing.assert_array_equal(first[1], second[1])
        self.assertEqual(first[2], second[2])

    def test_explicit_front_selection_is_exported_and_cannot_overwrite_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = ROOT / "examples/demo_city/city.json"
            original = validate(source)
            before = {p: digest(source.parent / p) for p in original["files"]}
            with patch("tools.city_design.road_front", side_effect=AssertionError("Explicit front must bypass heuristic.")):
                summary = run(source, ROOT / "examples/civic_parking_plan.json", folder / "city", True)
            result = validate(folder / "city/city.json")
            self.assertEqual([r["front_edge"] for r in summary["buildings"]], [0, 2])
            self.assertEqual([r["facade_program"] for r in summary["buildings"]], ["civic", "parking"])
            self.assertFalse(summary["collision_changed"])
            self.assertFalse(result["redistribution_approved"])
            for p, sha in before.items():
                self.assertEqual(digest(source.parent / p), sha)
                if p != original["attribution"]:
                    self.assertEqual(digest(folder / "city" / p), sha)
            plan = read_json(ROOT / "examples/civic_parking_plan.json")
            plan["buildings"][0]["front_edge"] = True
            write_json(folder / "bad.json", plan)
            with self.assertRaisesRegex(ValueError, "front_edge"):
                run(source, folder / "bad.json", folder / "bad_output", True)
            self.assertFalse((folder / "bad_output").exists())


if __name__ == "__main__":
    unittest.main()

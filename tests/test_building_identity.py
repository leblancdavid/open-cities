import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, Polygon

from tools.city_design import run as design_city
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import build, validate_config, wall_features


class BuildingIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = read_json(ROOT / "config/regularized_building.json")
        cls.cfg.update(read_json(ROOT / "config/architecture_styles.json")["styles"]["limestone_residential"])
        # Invented concave tower, deliberately not a real building footprint.
        cls.building = dict(id="fixture/identity_tower", height_m=39,
                            height_source="synthetic test height",
                            footprint=[[x, 0, z] for x, z in
                                       [[0, 0], [24, 0], [24, 30], [16, 30], [16, 36], [8, 36], [8, 30], [0, 30]]],
                            properties={"building:levels": "13"})
        cls.result = build(cls.building, cls.cfg)

    def test_recessed_roof_remains_one_watertight_oriented_solid(self):
        quality = self.result[3]["quality"]
        self.assertEqual(quality["connected_components"], 1)
        self.assertEqual(quality["boundary_edges"], 0)
        self.assertEqual(quality["nonmanifold_edges"], 0)
        self.assertEqual(quality["euler_characteristic"], 2)
        self.assertGreater(quality["signed_volume_m3"], 0)
        self.assertLessEqual(quality["triangles"], self.cfg["triangle_budget"])

    def test_roof_depresses_without_raising_source_height_or_changing_base(self):
        vertices, faces, materials, report = self.result
        self.assertEqual(float(vertices[:, 1].max()), self.building["height_m"])
        self.assertEqual(float(vertices[:, 1].min()), 0)
        roof_y = self.building["height_m"]-self.cfg["parapet_height_m"]
        roof_faces = [vertices[f] for f, m in zip(faces, materials)
                      if m == "roof" and np.ptp(vertices[f, 1]) < 1e-6]
        self.assertTrue(roof_faces)
        self.assertTrue(all(abs(face[0, 1]-roof_y) < 1e-6 for face in roof_faces))
        original = Polygon(report["base_footprint_local"])
        for vertex in vertices[vertices[:, 1] == 0]:
            self.assertLess(original.boundary.distance(Point(vertex[[0, 2]])), 1e-6)
        for face in roof_faces:
            self.assertLess(Polygon(face[:, [0, 2]]).difference(original).area, 1e-7)

    def test_paired_lights_keep_a_regular_gap_and_do_not_change_ground_floor(self):
        features = wall_features(24, 39, 13, True, self.cfg)[0]
        legacy = copy.deepcopy(self.cfg)
        legacy.pop("upper_window_pair_gap_m")
        old = wall_features(24, 39, 13, True, legacy)[0]
        ground = self.cfg["ground_floor_height_m"]
        self.assertEqual([f for f in features if f["top"] < ground],
                         [f for f in old if f["top"] < ground])
        upper = [f for f in features if f["bottom"] >= ground]
        self.assertEqual(len(upper), 2*len([f for f in old if f["bottom"] >= ground]))
        first_y = min(f["bottom"] for f in upper)
        first_row = sorted([f for f in upper if f["bottom"] == first_y], key=lambda f: f["left"])
        for a, b in zip(first_row[::2], first_row[1::2]):
            self.assertAlmostEqual(b["left"]-a["right"], self.cfg["upper_window_pair_gap_m"])

    def test_floor_bands_are_bounded_regular_and_below_roof(self):
        vertices = self.result[0]
        self.assertEqual(self.result[3]["storey_band_count"], 3)
        upper = (39-0.55-self.cfg["ground_floor_height_m"])/12
        for floor in (3, 6, 9):
            y = self.cfg["ground_floor_height_m"]+floor*upper
            self.assertTrue(np.any(np.isclose(vertices[:, 1], y-0.08)))
            self.assertTrue(np.any(np.isclose(vertices[:, 1], y+0.08)))
        self.assertTrue(all(bays <= self.cfg["max_bays_per_edge"] for bays in self.result[3]["facade_bays"]))

    def test_invalid_identity_profiles_fail_explicitly(self):
        for name, value in (("parapet_height_m", float("nan")), ("parapet_thickness_m", True),
                            ("parapet_height_m", 8), ("upper_window_pair_gap_m", -0.1),
                            ("storey_band_interval", 0), ("storey_band_interval", 3.2),
                            ("triangle_budget", 60001)):
            cfg = copy.deepcopy(self.cfg)
            cfg[name] = value
            with self.assertRaises(ValueError):
                validate_config(cfg)
        cfg = copy.deepcopy(self.cfg)
        cfg.pop("parapet_thickness_m")
        with self.assertRaisesRegex(ValueError, "required together"):
            validate_config(cfg)

    def test_legacy_profile_keeps_its_flat_roof(self):
        cfg = read_json(ROOT / "config/regularized_building.json")
        cfg.update(read_json(ROOT / "config/architecture_styles.json")["styles"]["modern_office"])
        building = copy.deepcopy(self.building)
        building["height_m"] = 12
        building["properties"]["building:levels"] = 4
        vertices, faces, materials, report = build(building, cfg)
        roof_faces = [vertices[f] for f, m in zip(faces, materials) if m == "roof"]
        self.assertTrue(all(np.allclose(f[:, 1], 12) for f in roof_faces))
        self.assertEqual(report["parapet_height_m"], 0)
        self.assertEqual(report["storey_band_count"], 0)

    def test_identity_generation_preserves_prior_buildings_streets_and_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "designed"
            plan = read_json(ROOT / "examples/design_plan.json")
            plan["capture_views"] = [dict(name="existing_view", position=[20, 8, 20], target=[0, 3, 0], fov=65)]
            write_json(folder / "first_plan.json", plan)
            design_city(ROOT / "examples/demo_city/city.json", folder / "first_plan.json", source, True)
            manifest = validate(source / "city.json")
            before = {p: digest(source / p) for p in manifest["files"]}
            output = folder / "identity"
            summary = design_city(source / "city.json", ROOT / "examples/identity_plan.json", output, True)
            result = validate(output / "city.json")
            self.assertEqual(len(result["visual_overrides"]), len(manifest["visual_overrides"])+1)
            self.assertEqual(result["visual_overrides"][:-1], manifest["visual_overrides"])
            self.assertEqual(result["design_views"][:-1], manifest.get("design_views", []))
            self.assertEqual(result["design_views"][-1]["name"], "identity_demo")
            self.assertEqual(len(result["credits"].splitlines()), len(set(result["credits"].splitlines())))
            for path, sha in before.items():
                self.assertEqual(digest(source / path), sha)
                if path not in ("design/plan.json", "design/report.json", manifest["attribution"]):
                    self.assertEqual(digest(output / path), sha)
            self.assertEqual(summary["buildings"][0]["kind"], "SYNTHETIC_CITY_BUILDING_DESIGN_FIXTURE")
            self.assertFalse(summary["collision_changed"])
            self.assertFalse(summary["network_used"])
            self.assertFalse(result["redistribution_approved"])


if __name__ == "__main__":
    unittest.main()

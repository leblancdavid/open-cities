import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon

from tools.city_design import run as design_city
from tools.city_finish import run as finish_city
from tools.city_glazing import run as glaze_city
from tools.city_package import digest, validate
from tools.city_wayfinding import load_profile, run, scene_constraints, signage_geometry
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import mesh_quality
from tools.sign_lettering import GLYPHS, street_label, text_faces, validate_label
from tools.visual_primitives import box_faces


def welded_mesh(faces):
    points, triangles, lookup = [], [], {}
    for face in faces:
        ids = []
        for point in face:
            key = tuple(np.asarray(point, dtype=np.float32))
            if key not in lookup:
                lookup[key] = len(points)
                points.append(key)
            ids.append(lookup[key])
        triangles.append(ids[:3])
        if len(ids) == 4:
            triangles.append([ids[0], ids[2], ids[3]])
    return np.asarray(points), np.asarray(triangles)


class WayfindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        plan = read_json(ROOT / "examples/civic_parking_plan.json")
        plan["streets"] = read_json(ROOT / "examples/design_plan.json")["streets"]
        plan["streets"]["settings"]["curb_height_m"] = 0.1
        write_json(cls.folder / "design.json", plan)
        design_city(ROOT / "examples/demo_city/city.json", cls.folder / "design.json", cls.folder / "designed", True)
        finish_city(cls.folder / "designed/city.json", cls.folder / "finished", acknowledge=True)
        cls.source = cls.folder / "glazed"
        glaze_city(cls.folder / "finished/city.json", cls.source)
        cls.before = validate(cls.source / "city.json")
        cls.cfg = load_profile(ROOT / "config/wayfinding_profile.json")
        cls.output = cls.folder / "wayfinding"
        cls.report = run(cls.source / "city.json", ROOT / "examples/wayfinding_plan.json", cls.output)
        cls.result = validate(cls.output / "city.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_existing_architecture_materials_geometry_and_source_files_preserved(self):
        for path, sha in self.before["files"].items():
            self.assertEqual(digest(self.source / path), sha)
            self.assertEqual(digest(self.output / path), sha)
        self.assertEqual(self.before["visual_overrides"], self.result["visual_overrides"])
        self.assertEqual(self.before["presentation"], self.result["presentation"])
        self.assertEqual(self.result["visual_layers"][:-3], self.before["visual_layers"])
        self.assertFalse(self.report["existing_geometry_changed"])
        self.assertFalse(self.report["collision_changed"])
        self.assertFalse(self.report["imagery_used"])

    def test_unnamed_demo_labels_are_explicitly_artist_authored(self):
        signs = [i for i in self.report["instances"] if i["kind"] == "street_names"]
        self.assertEqual(len(signs), 1)
        self.assertEqual({b["label_basis"] for b in signs[0]["blades"]}, {"artist_authored"})
        self.assertTrue(all(b["source_name"] is None for b in signs[0]["blades"]))
        self.assertEqual({i["label"] for i in self.report["instances"] if i["kind"] == "wall_marker"}, {"CIVIC", "PARKING"})
        self.assertEqual(self.report["skipped"], [])

    def test_posts_clear_roads_walking_space_existing_props_and_paving_edges(self):
        data = read_json(self.source / self.before["map"])
        constraints = scene_constraints(self.source / "city.json", self.before, data)
        for item in self.report["instances"]:
            if item["kind"] != "street_names":
                self.assertEqual(item["footprint"], [])
                continue
            pole = Polygon(item["footprint"])
            self.assertTrue(constraints["paving"].covers(pole.buffer(0.1)))
            self.assertAlmostEqual(item["base_y"], 0.1)
            self.assertEqual(item["walking_strip_overlap_m2"], 0)
            self.assertGreaterEqual(item["road_clearance_m"], self.cfg["road_clearance_m"])
            self.assertGreaterEqual(pole.distance(constraints["occupied"]), self.cfg["prop_clearance_m"])

    def test_all_font_glyphs_are_capped_oriented_float32_solids(self):
        for char in GLYPHS:
            for height in (0, 3.04):
                with self.subTest(char=char, height=height):
                    v, t = welded_mesh(text_faces(char, 0.18, height, 0))
                    quality = mesh_quality(v, t)
                    self.assertEqual(quality["connected_components"], 1)
                    self.assertEqual(quality["boundary_edges"], 0)
                    self.assertEqual(quality["nonmanifold_edges"], 0)
                    self.assertGreater(quality["signed_volume_m3"], 0)

    def test_street_text_reads_left_to_right_on_both_sides_not_mirrored(self):
        item = dict(kind="street_names", blades=[dict(label="L", tangent=[1, 0])])
        surfaces = signage_geometry(item, self.cfg)
        points = np.concatenate([np.asarray(f[1]) for f in surfaces if f[0].startswith("letter_")])
        for z, screen_right in [(-0.0415, -1), (0.0415, 1)]:
            cap = points[np.isclose(points[:, 2], z, atol=1e-7)]
            bottom = cap[cap[:, 1] < 3.04-0.07]
            top = cap[cap[:, 1] > 3.04+0.07]
            self.assertGreater((bottom[:, 0]*screen_right).max(), (top[:, 0]*screen_right).max()+0.05)

    def test_text_assets_use_local_coordinates_and_no_runtime_fonts_or_textures(self):
        self.assertLess(self.report["triangles"], self.cfg["triangle_budget"])
        for item in self.report["instances"]:
            gltf = read_json(self.output / item["scene"])
            self.assertNotIn("textures", gltf)
            self.assertNotIn("images", gltf)
            for accessor in gltf["accessors"]:
                if accessor.get("type") == "VEC3" and "max" in accessor:
                    self.assertLess(max(abs(v) for v in accessor["max"]), 4.1)
                    self.assertLess(max(abs(v) for v in accessor["min"]), 4.1)

    def test_street_name_shortening_retains_meaning_and_rejects_unsupported_glyphs(self):
        self.assertEqual(street_label("West 3rd Street"), "W 3RD ST")
        self.assertEqual(street_label("North Cedar Avenue"), "N CEDAR AVE")
        for label in ("", "lowercase", "PRIVATE@SIGN", "A"*25, "ÉCOLE"):
            with self.assertRaises(ValueError):
                validate_label(label)

    def test_bad_budgets_and_geometry_overrides_are_rejected_before_copy(self):
        for key, value in (("letter_height_m", float("nan")), ("triangle_budget", True), ("maximum_instances", 100)):
            cfg = copy.deepcopy(self.cfg)
            cfg[key] = value
            write_json(self.folder / "invalid_profile.json", cfg)
            with self.assertRaises(ValueError):
                load_profile(self.folder / "invalid_profile.json")
        plan = read_json(ROOT / "examples/wayfinding_plan.json")
        plan["junctions"][0]["position"] = [0, 0]
        write_json(self.folder / "geometry_override.json", plan)
        with self.assertRaisesRegex(ValueError, "geometry overrides"):
            run(self.source / "city.json", self.folder / "geometry_override.json", self.folder / "invalid_output")
        self.assertFalse((self.folder / "invalid_output").exists())

    def test_duplicate_selection_existing_output_and_repeat_pass_never_overwrite(self):
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source / "city.json", ROOT / "examples/wayfinding_plan.json", self.output)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output / "city.json", ROOT / "examples/wayfinding_plan.json", self.folder / "repeat")
        plan = read_json(ROOT / "examples/wayfinding_plan.json")
        plan["markers"].append(plan["markers"][0])
        write_json(self.folder / "duplicates.json", plan)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            run(self.source / "city.json", self.folder / "duplicates.json", self.folder / "duplicates")
        self.assertFalse((self.folder / "duplicates").exists())

    def test_shared_boxes_remain_capped_outward_and_finite(self):
        faces = box_faces([1, 2, 3], [2, 3, 4])
        v, t = welded_mesh(faces)
        self.assertEqual(mesh_quality(v, t)["boundary_edges"], 0)
        self.assertAlmostEqual(mesh_quality(v, t)["signed_volume_m3"], 24)
        for size in ([0, 1, 1], [float("nan"), 1, 1]):
            with self.assertRaises(ValueError):
                box_faces([0, 0, 0], size)


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon, box

from tools.city_building_details import detail_geometry, run, wall_label_faces
from tools.city_design import run as design_city
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json
from tools.regularized_building import mesh_quality
from tools.sign_lettering import text_faces
from tools.visual_primitives import box_faces


class BuildingDetailsTests(unittest.TestCase):
    def test_lettering_is_readable_outside_and_reflection_corrects_winding(self):
        original = text_faces("OFFICES", 0.18, 3, 0.2)
        reflected = wall_label_faces("OFFICES", 12, 3, 0.2)
        for before, after in zip(original, reflected):
            expected = [[12-x, y, z] for x, y, z in reversed(before)]
            self.assertEqual(after, expected)

    def fixture(self, style="warm_residential"):
        cfg = read_json(ROOT/"config/regularized_building.json")
        cfg.update(read_json(ROOT/"config/architecture_styles.json")["styles"][style])
        cfg["front_edge"] = 0
        b = dict(id="synthetic/details", height_m=18, properties={"building:levels": "6"},
                 footprint=[[0, 0, 0], [24, 0, 0], [24, 0, 18], [0, 0, 18]])
        return b, dict(config=cfg, levels=6, style=style)

    def test_deterministic_window_shades_equipment_and_entrances(self):
        b, report = self.fixture()
        a = detail_geometry(b, report)
        self.assertEqual(a, detail_geometry(b, report))
        kinds = {d["kind"] for d in a[1]}
        self.assertTrue({"window_shade", "roof_equipment", "roof_grille", "entrance_kit",
                         "entrance_lamp_housing", "generic_entrance_label"} <= kinds)
        self.assertLessEqual(sum(d["kind"] == "window_shade" for d in a[1]), 24)

    def test_retail_lettering_is_in_front_of_canopy_and_has_contrast_backing(self):
        b, r = self.fixture("heritage_shopfront")
        _, records = detail_geometry(b, r)
        backing = next(d for d in records if d["kind"] == "entrance_label_backing")
        label = next(d for d in records if d["kind"] == "generic_entrance_label")
        # First wall faces -Z: smaller world Z is farther outward.
        self.assertLess(label["bounds_max"][2], backing["bounds_min"][2])
        self.assertLess(backing["bounds_max"][2], -0.91)

    def test_roof_equipment_is_inside_footprint_and_below_original_height(self):
        b, report = self.fixture()
        _, records = detail_geometry(b, report)
        safe = Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(-1)
        equipment = [r for r in records if r["kind"].startswith("roof_")]
        self.assertTrue(equipment)
        for record in equipment:
            self.assertTrue(safe.covers(Polygon(record["footprint"])))
            self.assertLess(record["bounds_max"][1], b["height_m"])
            self.assertGreaterEqual(record["bounds_min"][1],
                                    b["height_m"]-report["config"]["parapet_height_m"])
        vertices = np.asarray([p for _, face, _, _ in detail_geometry(b, report)[0] for p in face])
        self.assertGreaterEqual(vertices[:, 1].min(), 0)
        self.assertLessEqual(vertices[:, 1].max(), b["height_m"])

    def test_shades_stay_inside_pane_recess_not_above_wall(self):
        b, report = self.fixture()
        _, records = detail_geometry(b, report)
        first_wall_shades = [r for r in records if r["kind"] == "window_shade"
                             and r["bounds_max"][2] < 1]
        self.assertTrue(first_wall_shades)
        # Side 0 faces -Z. A negative local depth is inside the wall (+Z).
        for r in first_wall_shades:
            self.assertGreater(r["bounds_min"][2], 0)
            self.assertLess(r["bounds_max"][2], report["config"]["window_inset_m"])
            self.assertGreater(r["bounds_min"][1], report["config"]["ground_floor_height_m"])

    def test_opaque_programs_and_finished_frontages_are_not_double_detailed(self):
        for style in ("parking_concrete", "civic_stone"):
            b, r = self.fixture(style)
            self.assertEqual(detail_geometry(b, r), ([], []))
        b, r = self.fixture()
        r["frontage_pass"] = "existing"
        kinds = {d["kind"] for d in detail_geometry(b, r)[1]}
        self.assertNotIn("entrance_kit", kinds)
        self.assertIn("window_shade", kinds)
        r["config"].pop("parapet_height_m")
        self.assertFalse(any(d["kind"].startswith("roof_") for d in detail_geometry(b, r)[1]))

    def test_obstacles_reject_geometry(self):
        b, r = self.fixture()
        self.assertEqual(detail_geometry(b, r, [box(-20, -20, 50, 50)])[0], [])

    def test_mirrored_wall_boxes_are_outward_closed_solids(self):
        # Reproduce the exact mirrored-basis mapping used by emit().
        faces = [[list(p) for p in reversed(face)] for face in box_faces([0, 2, 0], [1, 1, 1])]
        vertices, triangles, lookup = [], [], {}
        for face in faces:
            indices = []
            for x, y, z in face:
                p = (x, y, -z)
                if p not in lookup:
                    lookup[p] = len(vertices)
                    vertices.append(p)
                indices.append(lookup[p])
            triangles.extend([[indices[0], indices[i], indices[i+1]] for i in range(1, len(indices)-1)])
        q = mesh_quality(np.asarray(vertices), np.asarray(triangles))
        self.assertGreater(q["signed_volume_m3"], 0)
        self.assertEqual(q["boundary_edges"], 0)

    def test_package_is_additive_and_repeat_pass_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/"source"
            design_city(ROOT/"examples/demo_city/city.json",
                        ROOT/"examples/architecture_variety_plan.json", source, True)
            before = validate(source/"city.json")
            output = root/"detailed"
            summary = run(source/"city.json", output, True)
            after = validate(output/"city.json")
            self.assertEqual(before["visual_overrides"], after["visual_overrides"])
            self.assertEqual(len(after["visual_layers"]), len(before.get("visual_layers", []))+1)
            for path, sha in before["files"].items():
                self.assertEqual(digest(source/path), sha)
                self.assertEqual(digest(output/path), sha)
            self.assertFalse(summary["collision_changed"])
            self.assertFalse(summary["source_shells_changed"])
            self.assertLessEqual(summary["added_triangles"], 30000)
            with self.assertRaisesRegex(ValueError, "already applied"):
                run(output/"city.json", root/"repeat", True)
            with self.assertRaisesRegex(ValueError, "never overwritten"):
                run(source/"city.json", output, True)
            with self.assertRaisesRegex(ValueError, "separate"):
                run(source/"city.json", source/"nested", True)
            self.assertFalse((root/"repeat").exists())


if __name__ == "__main__":
    unittest.main()

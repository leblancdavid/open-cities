import copy
from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from tools.city_design import run as design_city
from tools.city_finish import existing_prop_footprints, run as finish_city
from tools.city_frontage import run as frontage_city
from tools.city_package import digest, validate
from tools.city_street_life import build, display_geometry, display_jobs, extend_displays, flat_street_masks, street_geometry
from tools.reconstruct import ROOT, read_json


class StreetLifeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        design_city(ROOT / "examples/demo_city/city.json", ROOT / "examples/design_plan.json",
                    cls.folder / "designed", True)
        finish_city(cls.folder / "designed/city.json", cls.folder / "finished", acknowledge=True)
        frontage_city(cls.folder / "finished/city.json", cls.folder / "source", True)
        cls.source = cls.folder / "source/city.json"
        cls.city = validate(cls.source)
        cls.data = read_json(cls.source.parent / cls.city["map"])
        cls.entry = next(entry for entry in cls.city["visual_overrides"] if "building_id" in entry)
        cls.building = next(b for b in cls.data["buildings"] if b["id"] == cls.entry["building_id"])
        relative = Path(cls.entry["scene"]).parent / "design.json"
        cls.design = read_json(cls.source.parent / relative)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_displays_are_bounded_recessed_and_deterministic(self):
        geometry, records = display_geometry(self.building, self.design)
        self.assertTrue(records)
        self.assertLessEqual(len(records), 4)
        self.assertEqual((geometry, records), display_geometry(self.building, self.design))
        self.assertEqual({record["theme"] for record in records}, {"books", "ceramics", "prints"})
        ring = np.asarray(self.building["footprint"])[:, [0, 2]]
        for record in records:
            side = record["side"]
            a, b = ring[side], ring[(side+1) % len(ring)]
            tangent = (b-a)/np.linalg.norm(b-a)
            normal = np.array([tangent[1], -tangent[0]])
            self.assertLess(record["depth_range"][1], 0)
            # Records retain the actual parent-pane location, not invented doors.
            self.assertGreater(record["pane_bounds"][1], .2)
            self.assertLess(record["pane_bounds"][3], 2.8)
            envelope = Polygon(record["footprint"])
            self.assertTrue(envelope.is_valid)
        for _, face, _, _ in geometry:
            points = np.asarray(face)
            self.assertTrue(np.isfinite(points).all())
            self.assertGreater(np.linalg.norm(np.cross(points[1]-points[0], points[2]-points[0])), 1e-8)
            self.assertGreater(points[:, 1].min(), .2)
            self.assertLess(points[:, 1].max(), 2.8)

    def test_displays_skip_other_uses_shallow_panes_and_obstacles(self):
        for layout in ("lobby", None):
            report = copy.deepcopy(self.design)
            report["config"]["frontage_layout"] = layout
            self.assertEqual(display_geometry(self.building, report), ([], []))
        report = copy.deepcopy(self.design)
        report["config"]["window_inset_m"] = .04
        self.assertEqual(display_geometry(self.building, report), ([], []))
        obstacle = Polygon(np.asarray(self.building["footprint"])[:, [0, 2]]).buffer(3)
        self.assertEqual(display_geometry(self.building, self.design, [obstacle]), ([], []))

    def test_shared_display_kit_accepts_lowrise_shop_opening_catalog(self):
        from tools.building_templates import lowrise_build
        building = dict(id="synthetic/shop", footprint=[[0, 0, 0], [16, 0, 0], [16, 0, 10], [0, 0, 10]],
                        height_m=4.2, properties={"building:levels": "1"})
        _, report = lowrise_build(building, dict(roof="flat", layout="shop"), 0)
        geometry, displays = display_geometry(building, report)
        self.assertTrue(geometry)
        self.assertTrue(displays)
        self.assertTrue(all(d["mode"] == "opaque_mounted_vignette" for d in displays))
        self.assertTrue(all(d["depth_range"][0] > .046 for d in displays))
        reordered = copy.deepcopy(report)
        reordered["openings"].reverse()
        _, reordered_displays = display_geometry(building, reordered)
        self.assertEqual({d["anchor_id"]: d["theme"] for d in displays},
                         {d["anchor_id"]: d["theme"] for d in reordered_displays})
        self.assertTrue(all(d["kit_version"] == 1 and d["choice_basis"] == "stable_opening_id" for d in displays))
        _, house = lowrise_build(building, dict(roof="gable", layout="residential"), 0)
        self.assertEqual(display_geometry(building, house), ([], []))

    def test_actual_vertex_projections_stay_in_selected_panes(self):
        geometry, records = display_geometry(self.building, self.design, theme_choices=["plants"])
        self.assertTrue(records)
        self.assertTrue(all(r["theme"] == "plants" and r["kit_version"] == 2 for r in records))
        ring = np.asarray(self.building["footprint"])[:, [0, 2]]
        for _, face, _, _ in geometry:
            for x, y, z in face:
                matches = []
                for record in records:
                    a, b = ring[record["side"]], ring[(record["side"]+1) % len(ring)]
                    tangent = (b-a)/np.linalg.norm(b-a)
                    normal = np.array([tangent[1], -tangent[0]])
                    u = (np.array([x, z])-a) @ tangent
                    depth = (np.array([x, z])-a) @ normal
                    left, bottom, right, top = record["pane_bounds"]
                    low, high = record["depth_range"]
                    matches.append(left-1e-6 <= u <= right+1e-6 and bottom-1e-6 <= y <= top+1e-6
                                   and low-1e-6 <= depth <= high+1e-6)
                self.assertTrue(any(matches))

    def test_new_theme_choices_are_stable_under_reordering_and_exclusions(self):
        choices = ["books", "ceramics", "prints", "plants"]
        _, original = display_jobs(self.source, self.city, self.data, theme_choices=choices)
        city, data = copy.deepcopy(self.city), copy.deepcopy(self.data)
        city["visual_overrides"].reverse()
        data["buildings"].reverse()
        _, reordered = display_jobs(self.source, city, data, theme_choices=choices)
        self.assertEqual(original, reordered)
        first = original[0]["building_id"]
        _, later = display_jobs(self.source, city, data, excluded_ids={first}, theme_choices=choices)
        self.assertEqual(later, [d for d in original if d["building_id"] != first])
        self.assertTrue(all(d["choice_basis"] == "stable_opening_id" for d in original))

    def test_additive_extension_preserves_assets_and_never_repeats_street_wear(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            first_id = self.entry["building_id"]
            with patch("tools.city_street_life.display_jobs", side_effect=lambda a, b, c:
                       display_jobs(a, b, c, eligible_ids={first_id})):
                initial_report = build(self.source, folder / "initial")
            initial = validate(folder / "initial/city.json")
            initial_report = read_json(folder / "initial" / initial["street_life"])
            jobs, records = display_jobs(folder / "initial/city.json", initial, self.data,
                                         excluded_ids={first_id}, theme_choices=["plants"])
            over_budget = [(entry, geometry*200, displays) for entry, geometry, displays in jobs]
            with patch("tools.city_street_life.display_jobs", return_value=(over_budget, records)):
                with self.assertRaisesRegex(ValueError, "budget exceeded"):
                    extend_displays(folder / "initial/city.json", folder / "over_budget")
            self.assertFalse((folder / "over_budget").exists())
            report = extend_displays(folder / "initial/city.json", folder / "extended")
            result = validate(folder / "extended/city.json")
            self.assertGreater(report["added_displays"], 0)
            self.assertEqual(report["details"], initial_report["details"])
            self.assertEqual(report["displays"][:len(initial_report["displays"])], initial_report["displays"])
            self.assertEqual(report["triangles"], initial_report["triangles"]+report["added_triangles"])
            self.assertEqual(result["visual_overrides"], initial["visual_overrides"])
            self.assertEqual(result["visual_layers"][:len(initial["visual_layers"])], initial["visual_layers"])
            for relative, sha in initial["files"].items():
                self.assertEqual(digest(folder / "extended" / relative), sha)
            old_ids = {d["building_id"] for d in initial_report["displays"]}
            self.assertTrue(all(d["building_id"] not in old_ids for d in report["displays"][len(initial_report["displays"]):]))
            occupied = existing_prop_footprints(folder / "extended/city.json", result)
            self.assertTrue(all(occupied.covers(Polygon(d["footprint"])) for d in report["displays"]))
            with self.assertRaisesRegex(ValueError, "No eligible"):
                extend_displays(folder / "extended/city.json", folder / "repeat")
            self.assertFalse((folder / "repeat").exists())

    def test_extension_requires_inherited_pass_and_valid_themes(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, "existing street-life"):
                extend_displays(self.source, Path(temp) / "missing")
        with self.assertRaisesRegex(ValueError, "themes"):
            display_geometry(self.building, self.design, theme_choices=["unknown"])

    def street_fixture(self):
        data = dict(roads=[dict(id="synthetic", centerline=[[0, .025, 0], [0, .025, 200]], width_m=10)])
        asphalt = box(-5, 0, 5, 200)
        protected = box(-5, 45, 5, 60)
        masks = dict(asphalt=asphalt, protected=protected,
                     allowed=asphalt.buffer(-.1).difference(protected), surface_y=.025)
        return data, masks

    def test_street_details_respect_masks_spacing_and_budgets(self):
        data, masks = self.street_fixture()
        before = copy.deepcopy(data)
        surfaces, records = street_geometry(data, masks, [0, 0])
        self.assertEqual(data, before)
        self.assertEqual((surfaces, records), street_geometry(data, masks, [0, 0]))
        counts = Counter(record["kind"] for record in records)
        self.assertEqual(set(counts), {"patch", "cover", "drain", "dirt"})
        for kind, cap in dict(patch=8, cover=8, drain=12, dirt=40).items():
            self.assertLessEqual(counts[kind], cap)
        for index, record in enumerate(records):
            envelope = Polygon(record["footprint"])
            self.assertTrue(masks["allowed"].covers(envelope))
            self.assertTrue(envelope.disjoint(masks["protected"]))
            for other in records[index+1:]:
                self.assertGreater(envelope.distance(Polygon(other["footprint"])), .59)
        for _, face, _, _ in surfaces:
            area = Polygon(np.asarray(face)[:, [0, 2]])
            self.assertLess(area.difference(masks["allowed"]).area, 1e-8)
            self.assertTrue(.046 <= np.asarray(face)[:, 1].min() <= .064)
            normal = np.cross(np.asarray(face)[1]-face[0], np.asarray(face)[2]-face[0])
            self.assertGreater(normal[1], 0)

    def test_no_street_details_on_bridges_slopes_or_blocked_ground(self):
        data, masks = self.street_fixture()
        data["roads"][0]["is_bridge"] = True
        self.assertEqual(street_geometry(data, masks, [0, 0]), ([], []))
        data["roads"][0].pop("is_bridge")
        data["roads"][0]["centerline"][1][1] = 1
        self.assertEqual(street_geometry(data, masks, [0, 0]), ([], []))
        data, masks = self.street_fixture()
        masks["allowed"] = Polygon()
        self.assertEqual(street_geometry(data, masks, [0, 0]), ([], []))

    def test_finished_mesh_masks_protect_markings(self):
        masks = flat_street_masks(self.source, self.city, self.data)
        self.assertTrue(masks["allowed"].difference(masks["asphalt"]).is_empty)
        self.assertLess(masks["allowed"].intersection(masks["protected"]).area, 1e-8)
        self.assertAlmostEqual(masks["surface_y"], .025, places=4)

    def test_package_preserves_all_assets_and_future_reservations(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "life"
            report = build(self.source, output)
            result = validate(output / "city.json")
            self.assertTrue(report["displays"])
            self.assertTrue(report["details"])
            self.assertFalse(report["collision_changed"])
            self.assertFalse(report["source_shells_changed"])
            self.assertFalse(report["interiors_modeled"])
            for relative, sha in self.city["files"].items():
                self.assertEqual(digest(output / relative), sha)
            self.assertEqual(result["visual_overrides"], self.city["visual_overrides"])
            self.assertEqual(result["visual_layers"][:len(self.city["visual_layers"])], self.city["visual_layers"])
            self.assertLess(report["triangles"], 18000)
            occupied = existing_prop_footprints(output / "city.json", result)
            for detail in report["details"]:
                self.assertTrue(occupied.covers(Polygon(detail["footprint"])))
            with self.assertRaisesRegex(ValueError, "already applied"):
                build(output / "city.json", Path(temp) / "repeat")
            with self.assertRaisesRegex(ValueError, "new and separate"):
                build(self.source, output)


if __name__ == "__main__":
    unittest.main()

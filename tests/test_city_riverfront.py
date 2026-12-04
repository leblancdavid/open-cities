import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, Polygon, box, shape
from shapely.ops import unary_union

from tools.city_design import run as design_city
from tools.city_finish import existing_prop_footprints, gltf_triangles, run as finish_city
from tools.city_package import digest, validate
from tools.city_pedestrian import entrance, geometry, horizontal_area, profile
from tools.city_riverfront import bank_geometry, bank_profile, place_banks, place_benches, run
from tools.city_wayfinding import scene_constraints
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import mesh_quality
from tools.repair_city_rendering import run as repair_city


class RiverfrontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        design = cls.folder/"designed"
        design_city(ROOT/"examples/demo_city/city.json", ROOT/"examples/design_plan.json", design, True)
        cls.source = cls.folder/"source"
        finish_city(design/"city.json", cls.source, acknowledge=True)
        cls.path = cls.source/"city.json"
        city = validate(cls.path)
        data = read_json(cls.source/city["map"])
        # Invented water outside all roads/buildings, not a real-location cache.
        data["water"] = dict(triangles=[[[60, -1, 10], [75, -1, 10], [75, -1, 65]],
                                        [[60, -1, 10], [75, -1, 65], [60, -1, 65]]])
        write_json(cls.source/city["map"], data)
        city["files"][city["map"]] = digest(cls.source/city["map"])
        write_json(cls.path, city)
        cls.city, cls.data = validate(cls.path), data
        cls.settings = dict(bounds_xz=[40, 6, 79, 75], maximum_clusters=8, spacing_m=3.6, bank_width_m=8)
        cls.plan = dict(schema_version=1, riverfront=cls.settings,
                        road_ids=["demo/road/east_west/line/0"],
                        connections=[dict(building_id="demo/building/concave",
                                          road_id="demo/road/east_west/line/0", kind="pedestrian", width_m=2.4)])
        cls.plan_path = cls.folder/"plan.json"
        write_json(cls.plan_path, cls.plan)
        cls.output = cls.folder/"riverfront"
        cls.stats = run(cls.path, cls.plan_path, cls.output, True)
        cls.result = validate(cls.output/"city.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_inherited_files_architecture_layers_and_map_are_preserved(self):
        for path, sha in self.city["files"].items():
            self.assertEqual(digest(self.source/path), sha)
            self.assertEqual(digest(self.output/path), sha)
        before = [e for e in self.city["visual_overrides"] if e.get("building_id")]
        after = [e for e in self.result["visual_overrides"] if e.get("building_id")]
        self.assertEqual(before, after)
        self.assertEqual(self.result["visual_layers"][:-1], self.city.get("visual_layers", []))
        self.assertFalse(self.stats["source_map_changed"])
        self.assertFalse(self.stats["collision_changed"])

    def test_asphalt_markings_and_old_paving_area_stay_intact(self):
        before = self.source/"design/streets/streets.gltf"
        after = self.output/"riverfront/streets.gltf"
        for role in ("asphalt", "white", "yellow"):
            np.testing.assert_array_equal(gltf_triangles(before, role), gltf_triangles(after, role))
        self.assertLess(horizontal_area(before, "sidewalk").difference(
            horizontal_area(after, "sidewalk")).area, .001)
        self.assertGreater(self.stats["new_paving_area_m2"], 1)
        for key in ("sidewalk_overlap_with_roads_m2", "new_paving_overlap_with_buildings_m2",
                    "new_paving_overlap_with_water_m2", "old_driveway_overlap_m2"):
            self.assertLess(self.stats[key], 1e-6)

    def test_connections_reach_door_without_changing_terrain(self):
        pavement = shape(self.stats["geometry"]["sidewalk"])
        for r in self.stats["connections"]:
            line = shape(r["centerline"])
            self.assertLess(line.difference(pavement.buffer(.03)).length, .06)
            self.assertLess(shape(r["route"]).difference(pavement).area, 1e-6)
        self.assertLessEqual(read_json(self.output/"riverfront/paving_uv.json")["symmetric_difference_m2"], .01)

    def test_full_cluster_envelopes_clear_water_roads_paving_and_walking(self):
        c = scene_constraints(self.path, self.city, self.data)
        allowed = shape(self.stats["allowed_bank_geometry"])
        paving = shape(self.stats["geometry"]["sidewalk"])
        for item in self.stats["clusters"]:
            foot = Polygon(item["footprint"])
            self.assertTrue(allowed.covers(foot))
            self.assertGreaterEqual(foot.distance(c["water"]), 1.2)
            self.assertGreaterEqual(foot.distance(c["roads"]), 3)
            self.assertGreaterEqual(foot.distance(paving), .35)
            self.assertEqual(item["walking_overlap_m2"], 0)
        self.assertEqual(len(self.stats["clusters"]), 8)
        meadow = shape(self.stats["meadow_geometry"])
        self.assertLess(meadow.difference(allowed).area, 1e-7)
        self.assertLess(meadow.intersection(paving).area, 1e-7)
        self.assertGreater(self.stats["meadow_area_m2"], 0)

    def test_planting_is_deterministic_and_rejects_waterless_or_blocked_land(self):
        c = scene_constraints(self.path, self.city, self.data)
        a = place_banks(self.data, c, c["paving"], c["walking"], self.settings)[0]
        b = place_banks(self.data, c, c["paving"], c["walking"], self.settings)[0]
        self.assertEqual(a, b)
        self.assertTrue(a)
        blocked = copy.copy(c)
        blocked["occupied"] = box(-100, -100, 100, 100)
        with self.assertRaisesRegex(ValueError, "No safe"):
            place_banks(self.data, blocked, c["paving"], c["walking"], self.settings)
        blocked["water"] = unary_union([])
        with self.assertRaisesRegex(ValueError, "mapped water"):
            place_banks(self.data, blocked, c["paving"], c["walking"], self.settings)

    def test_bridge_approaches_and_nonflat_terrain_are_not_planted(self):
        c = scene_constraints(self.path, self.city, self.data)
        settings = {**self.settings, "bounds_xz": [48, 15, 59, 60]}
        blocked = copy.deepcopy(self.data)
        blocked["roads"].append(dict(id="fixture/bridge", width_m=6, is_bridge=True,
                                     centerline=[[55, 1.525, 5], [55, 1.525, 70]]))
        with self.assertRaisesRegex(ValueError, "No safe"):
            place_banks(blocked, c, c["paving"], c["walking"], settings)
        blocked = copy.deepcopy(self.data)
        blocked["ground_collision_faces"] = [
            [[48, 0, 15], [59, -2, 15], [48, 0, 60]],
            [[48, 0, 60], [59, -2, 15], [59, -2, 60]]]
        with self.assertRaisesRegex(ValueError, "No safe"):
            place_banks(blocked, c, c["paving"], c["walking"], settings)

    def test_low_capped_solids_fit_full_reported_envelopes(self):
        for item in self.stats["clusters"]:
            surfaces = bank_geometry([item])
            vertices, faces, lookup = [], [], {}
            for _, points, _, _ in surfaces:
                ids = []
                for p in points:
                    key = tuple(np.round(p, 8))
                    if key not in lookup:
                        lookup[key] = len(vertices)
                        vertices.append(p)
                    ids.append(lookup[key])
                    self.assertTrue(Polygon(item["footprint"]).covers(Point(p[0], p[2])))
                faces.append(ids)
            vertices = np.asarray(vertices)
            self.assertGreaterEqual(vertices[:, 1].min(), 0)
            self.assertLess(vertices[:, 1].max(), 1.1)
            # A cluster deliberately has several overlapping capped solids.
            # Verify each primitive, rather than requiring one connected shell.
            counts = [48]+([24]*9 if item["kind"] == "grass" else [48]*3)
            offset = 0
            for count in counts:
                body = np.asarray(faces[offset:offset+count])
                used = sorted(set(body.flat))
                remap = {old: new for new, old in enumerate(used)}
                quality = mesh_quality(vertices[used], np.asarray([[remap[i] for i in f] for f in body]))
                self.assertEqual(quality["boundary_edges"], 0)
                self.assertEqual(quality["nonmanifold_edges"], 0)
                self.assertGreater(quality["signed_volume_m3"], 0)
                offset += count
            self.assertEqual(offset, len(faces))

    def test_later_tools_reserve_new_paths_and_landscape_footprints(self):
        c = scene_constraints(self.output/"city.json", self.result, self.data)
        occupied = existing_prop_footprints(self.output/"city.json", self.result)
        for item in self.stats["clusters"]:
            self.assertTrue(occupied.covers(Polygon(item["footprint"])))
        for connection in self.stats["connections"]:
            self.assertLess(shape(connection["centerline"]).difference(c["walking"]).length, 1e-7)

    def test_optional_seating_needs_clear_paved_space(self):
        paving = box(5, -20, 15, 20)
        walking = box(5, -20, 8, 20)
        items = place_benches({}, {"water": box(20, -30, 40, 30)}, paving, walking, unary_union([]))
        self.assertTrue(items)
        self.assertLessEqual(len(items), 3)
        for item in items:
            foot = Polygon(item["footprint"])
            self.assertTrue(paving.covers(foot.buffer(.15)))
            self.assertFalse(foot.intersects(walking))
        self.assertEqual(place_benches({}, {"water": box(20, -30, 40, 30)},
                                      paving, paving, unary_union([])), [])

    def test_new_street_report_remains_compatible_with_shared_uv_repair(self):
        output = self.folder/"repaired"
        repair_city(self.output/"city.json", output)
        result = validate(output/"city.json")
        self.assertEqual(result["riverfront"], self.result["riverfront"])
        self.assertEqual(result["visual_layers"], self.result["visual_layers"])

    def test_protected_driveway_is_not_refilled(self):
        street = self.source/"design/streets/streets.gltf"
        protected = box(15, 5, 18, 8)
        old = horizontal_area(street, "sidewalk").difference(protected)
        spec = self.plan["connections"][0]
        conn = {**entrance(self.path, self.city, self.data, spec), **spec}
        paved = geometry(self.data, self.plan["road_ids"], [conn], old,
                         horizontal_area(street, "curb"), profile(), protected=protected)[0]
        self.assertLess(paved.intersection(protected).area, 1e-7)

    def test_bad_profiles_repeat_outputs_and_geometry_overrides_are_guarded(self):
        for key, value in (("maximum_clusters", True), ("maximum_clusters", 1000),
                           ("spacing_m", float("nan")), ("bank_width_m", 100),
                           ("bounds_xz", [0, 0, 0, 0])):
            cfg = copy.deepcopy(self.settings)
            cfg[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                bank_profile(cfg)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.path, self.plan_path, self.output, True)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output/"city.json", self.plan_path, self.folder/"repeat", True)
        with self.assertRaisesRegex(ValueError, "allow-private"):
            run(self.path, self.plan_path, self.folder/"unauthorized")
        bad = copy.deepcopy(self.plan)
        bad["connections"][0]["position"] = [0, 0]
        write_json(self.folder/"bad_plan.json", bad)
        with self.assertRaisesRegex(ValueError, "geometry overrides"):
            run(self.path, self.folder/"bad_plan.json", self.folder/"bad", True)
        self.assertFalse((self.folder/"bad").exists())


if __name__ == "__main__":
    unittest.main()

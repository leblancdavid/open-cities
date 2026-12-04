import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union

from tools.city_design import flat_road_sections, land_geometry, run as design_city
from tools.city_finish import gltf_triangles, run as finish_city
from tools.city_package import digest, validate
from tools.city_pedestrian import profile, run
from tools.gltf_mesh import set_mesh
from tools.reconstruct import ROOT, read_json, write_json
from tools.repair_city_rendering import run as repair_city


class PedestrianTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        design = read_json(ROOT / "examples/civic_parking_plan.json")
        design["streets"] = read_json(ROOT / "examples/design_plan.json")["streets"]
        write_json(cls.folder / "design.json", design)
        designed = cls.folder / "designed"
        design_city(ROOT / "examples/demo_city/city.json", cls.folder / "design.json", designed, True)
        cls.source = cls.folder / "finished"
        finish_city(designed / "city.json", cls.source, acknowledge=True)
        cls.manifest = validate(cls.source / "city.json")
        cls.output = cls.folder / "pedestrian"
        cls.stats = run(cls.source / "city.json", ROOT / "examples/pedestrian_plan.json", cls.output, True)
        cls.result = validate(cls.output / "city.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_existing_files_and_buildings_remain_byte_identical(self):
        for relative, sha in self.manifest["files"].items():
            self.assertEqual(digest(self.source / relative), sha)
            self.assertEqual(digest(self.output / relative), sha)
        before = [e for e in self.manifest["visual_overrides"] if "building_id" in e]
        after = [e for e in self.result["visual_overrides"] if "building_id" in e]
        self.assertEqual(before, after)
        self.assertFalse(self.stats["collision_changed"])
        self.assertFalse(self.stats["network_used"])
        self.assertFalse(self.result["redistribution_approved"])

    def test_asphalt_and_existing_markings_are_exactly_preserved(self):
        source = self.source / "design/streets/streets.gltf"
        destination = self.output / "pedestrian/streets.gltf"
        for role in ("asphalt", "white", "yellow"):
            np.testing.assert_array_equal(gltf_triangles(source, role), gltf_triangles(destination, role))

    def test_shared_clipping_keeps_paving_off_roads_buildings_and_water(self):
        for key in ("sidewalk_overlap_with_roads_m2", "new_paving_overlap_with_buildings_m2",
                    "new_paving_overlap_with_water_m2", "driveway_overlap_with_roads_m2"):
            self.assertLess(self.stats[key], 1e-7)
        self.assertGreater(self.stats["new_paving_area_m2"], 1)

    def test_new_routes_reach_entrances_and_share_connected_paving(self):
        paving = shape(self.stats["geometry"]["sidewalk"])
        apron = shape(self.stats["geometry"]["driveway"])
        for connection in self.stats["connections"]:
            route = shape(connection["route"])
            center = shape(connection["centerline"])
            self.assertLess(center.difference(route.buffer(0.025)).length, 0.05)
            self.assertLess(route.difference(paving.union(apron)).area, 1e-5)
            self.assertEqual(route.geom_type, "Polygon")

    def test_driveway_cuts_old_paving_and_curb_instead_of_overlaying(self):
        self.assertGreater(self.stats["removed_old_paving_m2"], 1)
        self.assertGreater(self.stats["removed_old_curb_m2"], 0)
        paving = shape(self.stats["geometry"]["sidewalk"])
        curb = shape(self.stats["geometry"]["curb"])
        apron = shape(self.stats["geometry"]["driveway"])
        self.assertLess(paving.intersection(apron).area, 1e-7)
        self.assertLess(curb.intersection(apron).area, 1e-7)
        old = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in
                           gltf_triangles(self.source / "design/streets/streets.gltf", "sidewalk")])
        self.assertLess(old.difference(paving.union(apron)).area, 1e-5)

    def test_driveway_has_a_bounded_visual_ramp(self):
        faces = np.asarray(gltf_triangles(self.output / "pedestrian/streets.gltf", "driveway"))
        self.assertGreater(len(faces), 2)
        self.assertGreaterEqual(faces[:, :, 1].min(), 0.029)
        self.assertLessEqual(faces[:, :, 1].max(), 0.121)
        self.assertGreater(np.ptp(faces[:, :, 1]), 0.05)

    def test_curb_local_uvs_use_the_shared_adapter_and_survive_repair(self):
        uv = read_json(self.output / "pedestrian/paving_uv.json")
        self.assertGreater(uv["charts"], 0)
        self.assertLess(uv["symmetric_difference_m2"], 0.01)
        self.assertLessEqual(uv["output_triangles"], profile()["paving_triangle_budget"])
        self.assertEqual(self.result["rendering_repairs"]["paving_uv"], "pedestrian/paving_uv.json")
        rebuilt = self.folder / "repaired_again"
        repair_city(self.output / "city.json", rebuilt)
        validate(rebuilt / "city.json")

    def test_reused_planter_kit_leaves_the_walking_strip_clear(self):
        for item in self.stats["planter_instances"]:
            self.assertEqual(item["kind"], "planter")
            self.assertEqual(item["walking_strip_overlap_m2"], 0)
            self.assertGreaterEqual(item["road_clearance_m"], 0.65)
            self.assertGreaterEqual(item["building_clearance_m"], 0.65)
            self.assertTrue(shape(self.stats["geometry"]["sidewalk"]).covers(Polygon(item["footprint"])))

    def test_flat_section_extraction_preserves_source_and_excludes_bridge_ramps(self):
        road = dict(id="fixture/road", width_m=6, centerline=[
            [0, 1.525, 0], [0, 0.4, 5], [0, 0.025, 10], [0, 0.025, 15], [0, 0.025, 20], [0, 0.5, 25]])
        data = dict(roads=[road])
        before = copy.deepcopy(data)
        sections = flat_road_sections(data, [road["id"]])
        self.assertEqual(data, before)
        self.assertEqual(len(sections), 1)
        self.assertEqual(sections[0]["source_vertex_range"], [2, 4])
        self.assertEqual(sections[0]["centerline"], road["centerline"][2:5])
        data["roads"][0]["is_bridge"] = True
        with self.assertRaisesRegex(ValueError, "No flat"):
            flat_road_sections(data, [road["id"]])

    def test_flat_land_filter_does_not_project_paths_onto_banks_or_raised_ground(self):
        data = dict(ground_collision_faces=[
            [[0, 0, 0], [10, 0, 0], [0, 0, 10]],
            [[20, 0, 0], [30, -2, 0], [20, 0, 10]]])
        self.assertAlmostEqual(land_geometry(data).area, 100)
        self.assertAlmostEqual(land_geometry(data, flat_only=True).area, 50)
        self.assertTrue(land_geometry(dict(ground=dict(center=[0, 2, 0], size=[10, 1, 10])), flat_only=True).is_empty)

    def test_bad_settings_and_geometry_overrides_are_rejected(self):
        for settings in (dict(sidewalk_width_m=float("nan")), dict(curb_height_m=3),
                         dict(paving_triangle_budget=100.5), dict(unknown=1)):
            with self.assertRaises(ValueError):
                profile(settings)
        plan = read_json(ROOT / "examples/pedestrian_plan.json")
        plan["connections"][0]["position"] = [0, 0]
        write_json(self.folder / "bad_geometry.json", plan)
        with self.assertRaisesRegex(ValueError, "geometry overrides"):
            run(self.source / "city.json", self.folder / "bad_geometry.json", self.folder / "bad_geometry", True)
        self.assertFalse((self.folder / "bad_geometry").exists())

    def test_acknowledgment_duplicates_and_existing_outputs_are_guarded(self):
        with self.assertRaisesRegex(ValueError, "allow-private"):
            run(self.source / "city.json", ROOT / "examples/pedestrian_plan.json", self.folder / "unauthorized")
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source / "city.json", ROOT / "examples/pedestrian_plan.json", self.output, True)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output / "city.json", ROOT / "examples/pedestrian_plan.json", self.folder / "double", True)
        plan = read_json(ROOT / "examples/pedestrian_plan.json")
        plan["connections"].append(plan["connections"][0])
        write_json(self.folder / "duplicates.json", plan)
        with self.assertRaisesRegex(ValueError, "one connection"):
            run(self.source / "city.json", self.folder / "duplicates.json", self.folder / "duplicates", True)

    def test_shared_mesh_writer_rejects_invalid_geometry(self):
        gltf = read_json(self.source / "design/streets/streets.gltf")
        with self.assertRaisesRegex(ValueError, "Non-finite"):
            set_mesh(gltf, "sidewalk", [[0, float("nan"), 0]], [[0, 1, 0]], [0, 0, 0])
        with self.assertRaisesRegex(ValueError, "UV"):
            set_mesh(gltf, "sidewalk", [[0, 0, 0]], [[0, 1, 0]], [0, 0, 0], uvs=[[0, float("inf")]])


if __name__ == "__main__":
    unittest.main()

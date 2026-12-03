from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from tools.city_design import run as design_city
from tools.city_finish import gltf_triangles
from tools.city_package import digest, validate, validate_presentation
from tools.paving_uv import bake_scene, coordinates, road_charts
from tools.reconstruct import ROOT, read_json
from tools.repair_city_rendering import run as repair_city
from tools.city_finish import run as finish_city


class PavingUVTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.source = cls.folder / "designed"
        design_city(ROOT / "examples/demo_city/city.json", ROOT / "examples/design_plan.json", cls.source, True)
        cls.map = read_json(cls.source / "map.json")
        cls.roads = [r["id"] for r in cls.map["roads"]]
        cls.scene = cls.source / "design/streets/streets.gltf"
        cls.baked = cls.folder / "aligned.gltf"
        cls.stats = bake_scene(cls.scene, cls.baked, cls.map, cls.roads)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def chart(self, points, width=6):
        data = {"roads": [dict(id="synthetic/road", centerline=[[x, 0.025, z] for x, z in points], width_m=width)]}
        return road_charts(data, ["synthetic/road"])

    def test_rotated_street_uses_road_coordinates_not_world_axes(self):
        angle = 0.42
        tangent = np.array([np.cos(angle), np.sin(angle)])
        normal = np.array([-tangent[1], tangent[0]])
        origin = np.array([10, 20])
        chart = self.chart([origin, origin+tangent*30])[0]
        np.testing.assert_allclose(coordinates(chart, origin+tangent*7+normal*4), [7, 1], atol=1e-6)
        np.testing.assert_allclose(coordinates(chart, origin+tangent*7-normal*4), [7, 1], atol=1e-6)

    def test_gentle_bend_tracks_arc_length_and_local_curb(self):
        chart = self.chart([[0, 0], [10, 0], [20, 2]])[0]
        tangent = np.array([10, 2])/np.linalg.norm([10, 2])
        parameter = 8/np.linalg.norm([10, 2])
        miter = chart["miters"][1]*(1-parameter)+chart["miters"][2]*parameter
        point = np.array([10, 0])+tangent*8+miter*4
        np.testing.assert_allclose(coordinates(chart, point), [18, 1], atol=1e-6)

    def test_bend_cross_section_has_continuous_uvs_on_both_curb_sides(self):
        chart = self.chart([[0, 0], [10, 0], [20, 2]])[0]
        for side in (-1, 1):
            point = chart["points"][1]+chart["miters"][1]*4*side
            np.testing.assert_allclose(coordinates(chart, point), [10, 1], atol=1e-6)
            a = np.asarray(coordinates(chart, point-np.array([0.001, 0])))
            b = np.asarray(coordinates(chart, point+np.array([0.001, 0])))
            self.assertLess(np.linalg.norm(a-b), 0.01)

    def test_sharp_corner_has_chart_boundary_not_smeared_grid(self):
        charts = self.chart([[0, 0], [10, 0], [10, 10]])
        self.assertEqual(len(charts), 2)

    def test_path_ends_extend_instead_of_collapsing_uv_to_one_joint(self):
        chart = self.chart([[0, 0], [10, 0]])[0]
        np.testing.assert_allclose(coordinates(chart, [-3, 4]), [-3, 1], atol=1e-6)
        np.testing.assert_allclose(coordinates(chart, [13, 4]), [13, 1], atol=1e-6)

    def test_paving_shape_and_height_preserved_after_refinement(self):
        old = gltf_triangles(self.scene, "sidewalk")
        new = gltf_triangles(self.baked, "sidewalk")
        a = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in old])
        b = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in new])
        self.assertLess(a.symmetric_difference(b).area, 0.01)
        self.assertLess(np.ptp(np.asarray(new)[:, :, 1]), 1e-6)
        self.assertEqual(np.asarray(old)[0, 0, 1], np.asarray(new)[0, 0, 1])
        self.assertFalse(self.stats["collision_changed"])

    def test_non_paving_geometry_is_byte_equivalent_in_its_accessors(self):
        for name in ("asphalt", "curb", "white", "yellow"):
            np.testing.assert_array_equal(gltf_triangles(self.scene, name), gltf_triangles(self.baked, name))

    def test_export_has_metre_uv_attribute_and_bounded_triangles(self):
        data = read_json(self.baked)
        node = next(n for n in data["nodes"] if n.get("name") == "sidewalk")
        primitive = data["meshes"][node["mesh"]]["primitives"][0]
        accessor = data["accessors"][primitive["attributes"]["TEXCOORD_0"]]
        self.assertEqual(accessor["type"], "VEC2")
        self.assertGreater(accessor["count"], 10)
        self.assertLess(self.stats["output_triangles"], 40000)
        faces = np.asarray(gltf_triangles(self.baked, "sidewalk"))
        for side in range(3):
            self.assertLessEqual(np.linalg.norm(faces[:, side]-faces[:, (side+1) % 3], axis=1).max(), 1.501)

    def test_source_and_existing_outputs_never_overwritten(self):
        before = digest(self.scene)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            bake_scene(self.scene, self.scene, self.map, self.roads)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            bake_scene(self.scene, self.baked, self.map, self.roads)
        self.assertEqual(before, digest(self.scene))

    def test_refinement_budget_fails_before_writing_asset(self):
        path = self.folder / "over_budget.gltf"
        with self.assertRaisesRegex(ValueError, "budget"):
            bake_scene(self.scene, path, self.map, self.roads, triangle_budget=100)
        self.assertFalse(path.exists())

    def test_coordinate_mode_validation_rejects_unknown_modes(self):
        profile = read_json(ROOT / "config/city_finish.json")
        profile["materials"]["sidewalk"]["coordinates"] = "road_uv"
        validate_presentation(profile)
        profile["materials"]["sidewalk"]["coordinates"] = "camera_space"
        with self.assertRaisesRegex(ValueError, "coordinate"):
            validate_presentation(profile)

    def test_repaired_package_keeps_map_buildings_and_furniture_unchanged(self):
        finished = self.folder / "finished"
        finish_city(self.source / "city.json", finished, acknowledge=True)
        output = self.folder / "repaired"
        original = validate(finished / "city.json")
        repair_city(finished / "city.json", output)
        repaired = validate(output / "city.json")
        for relative in original["files"]:
            if relative not in {"design/streets/streets.gltf", original["presentation"]}:
                self.assertEqual(digest(finished / relative), digest(output / relative))
        self.assertEqual(read_json(output / repaired["presentation"])["materials"]["sidewalk"]["coordinates"], "road_uv")
        self.assertIn("rendering_repairs/paving_uv.json", repaired["files"])
        self.assertFalse(repaired["redistribution_approved"])


if __name__ == "__main__":
    unittest.main()

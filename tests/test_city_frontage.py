import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon, box
from shapely.strtree import STRtree

from tools.city_blockout_frontage import automatic_rows, build as build_blockout, wall_panels
from tools.city_design import run as design_city
from tools.city_frontage import frontage_geometry, run, street_edges, validate_style
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, read_json, write_json
from tools.regularized_building import build, validate_config, wall_features


class BlockoutWallTests(unittest.TestCase):
    def test_automatic_plan_skips_occlusion_and_is_stable_across_input_order(self):
        def building(x, low=0, high=8):
            return dict(height_m=9, properties={"building": "commercial"},
                        footprint=[[x, 0, low], [x+14, 0, low], [x+14, 0, high], [x, 0, high]])

        buildings = {"fixture/a": building(0), "fixture/b": building(30)}
        road = dict(width_m=7, properties={"name": "Fixture Street", "highway": "secondary"},
                    centerline=[[-10, 0, -11], [54, 0, -11]])
        roads = {"fixture/road": road}
        styles = {"commercial": ["cream_gallery", "office_lobby"]}
        rows = list(automatic_rows(buildings, roads, [], styles, []))
        self.assertEqual([(r["building_id"], r["edge"]) for r in rows], [("fixture/a", 0), ("fixture/b", 0)])
        self.assertEqual(rows, list(automatic_rows(dict(reversed(list(buildings.items()))), roads, [], styles, [])))
        buildings["fixture/obstacle"] = dict(building(0, -6, -3), properties={"building": "yes"})
        self.assertEqual([r["building_id"] for r in automatic_rows(buildings, roads, [], styles, [])], ["fixture/b"])

    def test_append_keeps_existing_walls_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = ROOT / "examples/demo_city/city.json"
            east_west = dict(building_id="demo/building/concave", edge=0,
                             road_id="demo/road/east_west/line/0", style="cream_gallery")
            north_south = dict(east_west, edge=5, road_id="demo/road/north_south/line/0")
            west_building = dict(east_west, building_id="demo/building/west")
            plan = folder / "plan.json"
            write_json(plan, dict(schema_version=1, source_city_sha256=digest(source), walls=[east_west]))
            build_blockout(source, plan, folder / "first")
            source = folder / "first/city.json"
            before = validate(source)
            first = read_json(source.parent / before["frontage"])
            continuation = dict(schema_version=1, source_city_sha256=digest(source), continue_existing=True)
            write_json(plan, dict(continuation, walls=[east_west]))
            with self.assertRaisesRegex(ValueError, "unclaimed"):
                build_blockout(source, plan, folder / "duplicate")
            for index, walls in enumerate(([west_building, north_south], [north_south, west_building])):
                write_json(plan, dict(continuation, walls=walls))
                output = folder / f"continued_{index}"
                extended = build_blockout(source, plan, output)
                self.assertEqual(extended["placements"][:1], first["placements"])
                self.assertEqual(extended["added_walls"], 2)
                after = validate(output / "city.json")
                self.assertEqual(after["visual_layers"][:1], before["visual_layers"])
                self.assertTrue(before["files"].items() <= after["files"].items())
                self.assertEqual([p["edge"] for p in extended["placements"]], [0, 5, 0])

    def test_panels_keep_elevation_and_clear_obstructions(self):
        building = dict(footprint=[[0, 12, 0], [18, 12, 0], [18, 12, 7], [0, 12, 7]],
                        height_m=9, properties={"building:levels": "2"})
        recipe = read_json(ROOT / "config/regularized_building.json")
        style = read_json(ROOT / "config/frontage_styles.json")["styles"]["cream_gallery"]
        details, record = wall_panels(building, 0, style, recipe, STRtree([]))
        self.assertTrue(any(name.startswith("window_") for name, *_ in details))
        self.assertGreater(record["bounds_min"][1], 12)
        self.assertLess(record["bounds_max"][1], 21)
        self.assertLess(record["bounds_min"][2], 0)
        self.assertGreater(record["bounds_min"][2], -.04)
        with self.assertRaisesRegex(ValueError, "No unobstructed"):
            wall_panels(building, 0, style, recipe, STRtree([box(0, -.1, 18, 0)]))
        building["footprint"][0][1] += .1
        with self.assertRaisesRegex(ValueError, "level"):
            wall_panels(building, 0, style, recipe, STRtree([]))


class CityFrontageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.source = cls.folder / "designed"
        design_city(ROOT / "examples/demo_city/city.json", ROOT / "examples/design_plan.json", cls.source, True)
        cls.manifest = validate(cls.source / "city.json")
        cls.building = read_json(cls.source / "map.json")["buildings"][0]
        cls.building["properties"]["building:levels"] = 3
        cls.cfg = read_json(ROOT / "config/regularized_building.json")
        cls.cfg.update(read_json(ROOT / "config/architecture_styles.json")["styles"]["brick_retail"])
        cls.cfg.update(frontage_layout="retail", front_edges=[0], front_edge=0)
        cls.styles = read_json(ROOT / "config/frontage_styles.json")["styles"]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_styles_are_bounded_and_distinct(self):
        for style in self.styles.values():
            validate_style(style)
        self.assertEqual(len({tuple(s["accent"]) for s in self.styles.values()}), 4)
        for bad in (float("nan"), True, 3):
            style = copy.deepcopy(self.styles["terracotta_shop"])
            style["canopy_depth_m"] = bad
            with self.assertRaises(ValueError):
                validate_style(style)

    def test_frontage_door_reaches_paving_and_shop_windows_are_broader(self):
        features, _, _ = wall_features(20, 12, 3, True, self.cfg)
        doors = [f for f in features if f["kind"] == "door"]
        self.assertEqual(len(doors), 1)
        self.assertAlmostEqual(doors[0]["bottom"], 0.12)
        windows = [f for f in features if f["kind"] == "window" and f["top"] < 3]
        self.assertTrue(all(f["right"]-f["left"] > 3 for f in windows))

    def test_legacy_features_unchanged_when_no_frontage_layout(self):
        cfg = copy.deepcopy(self.cfg)
        cfg.pop("frontage_layout")
        features, _, _ = wall_features(20, 12, 3, True, cfg)
        self.assertAlmostEqual(next(f for f in features if f["kind"] == "door")["bottom"], 0.35)
        self.assertEqual(wall_features(20, 12, 3, False, self.cfg),
                         wall_features(20, 12, 3, False, cfg))

    def test_all_frontage_shells_remain_one_closed_solid(self):
        for style in self.styles.values():
            cfg = copy.deepcopy(self.cfg)
            cfg["frontage_layout"] = style["layout"]
            _, _, _, report = build(self.building, cfg)
            self.assertEqual(report["quality"]["connected_components"], 1)
            self.assertEqual(report["quality"]["boundary_edges"], 0)
            self.assertEqual(report["height_m"], self.building["height_m"])

    def test_boxes_are_closed_outward_and_above_pavement_except_threshold(self):
        geometry, details = frontage_geometry(self.building, self.cfg, self.styles["terracotta_shop"])
        self.assertGreater(len(geometry), 30)
        self.assertEqual(len(geometry) % 6, 0)
        for start in range(0, len(geometry), 6):
            faces = [np.asarray(s[1]) for s in geometry[start:start+6]]
            center = np.concatenate(faces).mean(axis=0)
            for face in faces:
                normal = np.cross(face[1]-face[0], face[2]-face[0])
                self.assertGreater(normal @ (face.mean(axis=0)-center), 0)
        self.assertTrue(any(d.get("kind") == "door" for d in details))
        self.assertTrue(any(d.get("canopy") for d in details))

    def test_obstacles_reject_overlays(self):
        obstacle = Polygon(np.asarray(self.building["footprint"])[:, [0, 2]]).buffer(10)
        geometry, _ = frontage_geometry(self.building, self.cfg, self.styles["terracotta_shop"], [obstacle])
        self.assertEqual(geometry, [])

    def test_unknown_layout_or_invalid_front_edges_rejected(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["frontage_layout"] = "random"
        with self.assertRaises(ValueError):
            validate_config(cfg)
        for fronts in ([0, 0], [-1], [999], [True], []):
            cfg = copy.deepcopy(self.cfg)
            cfg["front_edges"] = fronts
            with self.assertRaisesRegex(ValueError, "front_edges"):
                build(self.building, cfg)

    def test_street_edges_retain_primary_and_avoid_opposite_facade(self):
        building = dict(footprint=[[0, 0, 0], [20, 0, 0], [20, 0, 10], [0, 0, 10]])
        roads = [dict(centerline=[[-10, 0.025, -8], [30, 0.025, -8]], width_m=6)]
        self.assertEqual(street_edges(building, roads, 0), [0])

    def test_new_package_preserves_all_non_frontage_assets_and_source(self):
        before = {p: digest(self.source / p) for p in self.manifest["files"]}
        output = self.folder / "frontage"
        summary = run(self.source / "city.json", output, True)
        result = validate(output / "city.json")
        changed = {e["scene"] for e in self.manifest["visual_overrides"] if "building_id" in e}
        changed |= {str(Path(p).parent / "design.json").replace("\\", "/") for p in list(changed)}
        for p, sha in before.items():
            self.assertEqual(digest(self.source / p), sha)
            if p not in changed:
                self.assertEqual(digest(output / p), sha)
        self.assertFalse(summary["collision_changed"])
        self.assertFalse(result["redistribution_approved"])
        self.assertIn("frontage/details.gltf", result["files"])
        self.assertGreater(summary["added_triangles"], 0)
        self.assertGreater(len(result["design_views"]), len(self.manifest.get("design_views", [])))
        self.assertTrue(all(v["position"][1] == 2.2 for v in result["design_views"]
                            if v["name"].startswith("entrance_")))
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(output / "city.json", self.folder / "double", True)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source / "city.json", output, True)

    def test_requires_explicit_private_design_acknowledgment(self):
        with self.assertRaisesRegex(ValueError, "allow-private-design"):
            run(self.source / "city.json", self.folder / "unauthorized")


if __name__ == "__main__":
    unittest.main()

import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, Polygon, box, mapping

from tools.natural_planting import (
    build, choose_placement, cluster_candidates, detailed_crown, policy, tree_transform)
from tools.natural_props import build as natural_build
from tools.city_riverfront import bank_geometry
from tools.city_elevation import load_scene, accessor
from tools.city_finish import existing_prop_footprints
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.visual_primitives import box_faces, ellipsoid_faces
from tests.test_terrain_elevation import fixture


class NaturalPlantingTests(unittest.TestCase):
    def test_whole_envelopes_holes_clearances_and_support(self):
        cfg = policy()
        area = box(-25, -20, 25, 20).difference(box(-4, -20, 4, 6))
        occupied, positions = [], []
        bounds = [[-1.2, 0, -.9], [1.2, 5, .9]]
        for i in range(16):
            record = choose_placement(f"fixture/anchor/{i}", "fixture/park", area,
                bounds, occupied, lambda x, z: .005*x+.008*z, cfg)
            self.assertIsNotNone(record)
            foot = Polygon(record["footprint"])
            self.assertTrue(area.covers(foot))
            self.assertTrue(all(foot.distance(old) >= cfg["crown_gap_m"] for old in occupied))
            x, y, z = record["position"]
            self.assertAlmostEqual(y, .005*x+.008*z-.025)
            occupied.append(foot)
            positions.append([x, z])
        # A mixture of clearings and nearby crowns, not a perturbed lattice.
        distances = np.linalg.norm(np.array(positions)[:, None]-np.array(positions)[None, :], axis=2)
        np.fill_diagonal(distances, np.inf)
        nearest = distances.min(axis=1)
        self.assertGreater(nearest.max()/nearest.min(), 1.8)

    def test_determinism_reordering_feature_expansion_and_pinned_choices(self):
        cfg = policy()
        area, bounds = box(-30, -30, 30, 30), [[-1, 0, -1], [1, 5, 1]]
        before = {key: choose_placement(key, "fixture/park", area, bounds, [],
                  lambda x, z: 2, cfg) for key in ("a", "b", "c")}
        after = {key: choose_placement(key, "fixture/park", area, bounds, [],
                 lambda x, z: 2, cfg) for key in ("c", "new", "b", "a")}
        self.assertEqual(before, {key: after[key] for key in before})
        expanded = area.union(box(30, 0, 50, 20))
        pinned = choose_placement("a", "fixture/park", expanded, bounds, [],
                                 lambda x, z: 2, cfg, previous=before["a"])
        self.assertEqual(pinned, before["a"])
        self.assertIsNone(choose_placement("a", "fixture/park", expanded, bounds, [],
            lambda x, z: 3, cfg, previous=before["a"]))

    def test_finite_failures_never_weaken_clearances_or_fill_quota(self):
        cfg = policy()
        bounds = [[-2, 0, -2], [2, 7, 2]]
        self.assertIsNone(choose_placement("a", "park", box(0, 0, 1, 1), bounds, [],
                                          lambda x, z: 0, cfg))
        self.assertIsNone(choose_placement("a", "park", box(-20, -20, 20, 20), bounds, [],
                                          lambda x, z: x, cfg))
        self.assertEqual(len(list(cluster_candidates("park", "a", box(0, 0, 10, 10), cfg))),
                         cfg["attempts_per_tree"])

    def test_multilobed_detail_is_bounded_deterministic_and_non_degenerate(self):
        points = np.array(ellipsoid_faces([0, 4, 0], [1, 1.3, .9])).reshape(-1, 3)
        q = detailed_crown(points, "fixture/tree/crown")
        np.testing.assert_array_equal(q, detailed_crown(points[::-1], "fixture/tree/crown"))
        self.assertGreater(len(q), len(points)*3)
        self.assertTrue(np.isfinite(q).all())
        self.assertTrue((q.min(axis=0) >= points.min(axis=0)).all())
        self.assertTrue((q.max(axis=0) <= points.max(axis=0)).all())
        faces = q.reshape(-1, 3, 3)
        areas = np.linalg.norm(np.cross(faces[:, 1]-faces[:, 0], faces[:, 2]-faces[:, 0]), axis=1)
        self.assertTrue((areas > 1e-10).all())

    def test_rooted_transforms_have_distinct_scales_and_no_order_dependency(self):
        cfg = policy()
        p = np.array([[0, 0, 0], [-1, 2, -.8], [1, 4, .8]])
        spans = []
        for i, form in enumerate(cfg["park_forms"]):
            identity = f"fixture/tree/{i}"
            transformed = tree_transform(p, np.zeros(3), [p.min(axis=0), p.max(axis=0)],
                                         form["scale"], identity)
            np.testing.assert_array_equal(transformed[0], [0, 0, 0])
            np.testing.assert_array_equal(transformed[::-1], tree_transform(
                p[::-1], np.zeros(3), [p.min(axis=0), p.max(axis=0)], form["scale"], identity))
            spans.append(np.ptp(transformed, axis=0))
        self.assertGreater(np.max(spans, axis=0)[1]/np.min(spans, axis=0)[1], 2.5)

    def test_synthetic_package_tree_bank_preservation_current_reservations_and_repeat(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder/"source"
            source.mkdir()
            city = read_json(ROOT/"examples/demo_city/city.json")
            for relative in city["files"]:
                path = source/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT/"examples/demo_city"/relative).read_bytes())
            data = read_json(source/city["map"])
            data.update(buildings=[], roads=[], water={},
                road_collision_faces=[], bridge_collision_faces=[],
                ground_collision_faces=[[[-70, 0, -50], [-70, 0, 50], [70, 0, 50]],
                                        [[-70, 0, -50], [70, 0, 50], [70, 0, -50]]],
                terrain=dict(status="applied", source="support.json", support="support.json"))
            write_json(source/city["map"], data)
            support = fixture()
            support["heights_m"] = [[100]*41 for _ in range(41)]
            write_json(source/"support.json", support)
            park = box(-30, -30, 30, 10)
            trees, faces = [], []
            for x in (-12, 0, 12):
                trees.append(dict(candidate_id="fixture/park", position=[x, -10],
                    footprint=list(box(x-2, -12, x+2, -8).exterior.coords)))
                faces += [("bark", (np.asarray(f)+[x, 0, -10]).tolist(), [.28, .22, .15], True)
                          for f in box_faces([0, 1.3, 0], [.22, 2.6, .22])]
                faces += [("leaf", (np.asarray(f)+[x, 0, -10]).tolist(), [.3, .4, .2], True)
                          for f in ellipsoid_faces([0, 3.3, 0], [1, 1.1, .9])]
            export_gltf(faces, source/"trees.gltf", batch_prefixes={
                "bark": "Scenery_bark", "leaf": "Scenery_leaf0"})
            items = [dict(kind=kind, seed=hashlib.sha256(kind.encode()).hexdigest(),
                          position=[x, 25], footprint=list(box(x-1.15, 23.85, x+1.15, 26.15).exterior.coords))
                     for x, kind in ((-15, "shrub"), (0, "stones"), (15, "grass"))]
            export_gltf(bank_geometry(items), source/"bank.gltf", batch_prefixes={
                role+"_": "Riverfront_"+role for role in ("rock_light", "earth", "grass", "gold", "shrub", "leaf", "rock")})
            write_json(source/"riverfront.json", dict(clusters=items, benches=[], connections=[],
                allowed_bank_geometry=mapping(box(-30, 20, 30, 35)),
                meadow_geometry=mapping(box(-30, 20, 30, 35))))
            write_json(source/"occupancy.json", dict(trees=trees, vehicles=[]))
            write_json(source/"scenery.json", dict(trees=trees, selections=[dict(id="fixture/park",
                source_id="fixture/mapped_park", kind="park", basis="mapped",
                area_m2=park.area, geometry=mapping(park))]))
            city.update(occupancy="occupancy.json", scenery="scenery.json", riverfront="riverfront.json")
            city["visual_layers"] = [dict(scene=scene, attribution=city["attribution"])
                                     for scene in ("trees.gltf", "bank.gltf")]
            for path in source.iterdir():
                if path.is_file():
                    city["files"][path.name] = digest(path)
            write_json(source/"city.json", city)
            natural_build(source/"city.json", folder/"natural")
            natural_build(folder/"natural/city.json", folder/"branching", branching=True)
            before = validate(folder/"branching/city.json")
            result = build(folder/"branching/city.json", folder/"candidate")
            after = validate(folder/"candidate/city.json")
            self.assertEqual(len(result["trees"]), 3)
            self.assertEqual(len(result["clusters"]), 3)
            self.assertEqual(before["map"], after["map"])
            self.assertEqual(before["scene"], after["scene"])
            for relative, sha in before["files"].items():
                self.assertEqual(digest(folder/"candidate"/relative), sha)
            old_finish = read_json(folder/"branching"/before["scenery_finish"])
            new_finish = read_json(folder/"candidate"/after["scenery_finish"])
            self.assertEqual([r["selection"] for r in old_finish["assignments"]],
                             [r["selection"] for r in new_finish["assignments"]
                              if r["material_name"] != "Riverfront_bark"])
            self.assertTrue(any(r["material_name"] == "Riverfront_bark" for r in new_finish["assignments"]))
            reservations = existing_prop_footprints(folder/"candidate/city.json", after)
            for item in result["trees"]+result["clusters"]:
                self.assertTrue(reservations.buffer(1e-6).covers(Polygon(item["footprint"])))
            current = read_json(folder/"candidate"/after["scenery"])
            self.assertEqual(current["trees"], read_json(folder/"candidate"/after["occupancy"])["trees"])
            with self.assertRaises(ValueError):
                build(folder/"candidate/city.json", folder/"repeat")
            from tools.natural_bulk import build as bulk_build
            bulk = bulk_build(folder/"candidate/city.json", folder/"bulk")
            bulk_city = validate(folder/"bulk/city.json")
            self.assertTrue(any(item["roots"] for item in bulk["objects"]))
            for relative, sha in after["files"].items():
                self.assertEqual(digest(folder/"bulk"/relative), sha)
            for field in ("map", "scene", "visual_overrides"):
                self.assertEqual(after[field], bulk_city[field])
            planting = read_json(folder/"bulk"/bulk_city["natural_planting"])
            self.assertEqual([i["position"] for i in result["trees"]+result["clusters"]],
                             [i["position"] for i in planting["trees"]+planting["clusters"]])
            self.assertEqual([r["selection"] for r in new_finish["assignments"]],
                [r["selection"] for r in read_json(folder/"bulk"/bulk_city["scenery_finish"])["assignments"]])
            grass = next(i for i in result["clusters"] if i["kind"] == "grass")
            self.assertEqual(grass, next(i for i in planting["clusters"] if i["kind"] == "grass"))
            with self.assertRaises(ValueError):
                bulk_build(folder/"bulk/city.json", folder/"bulk_repeat")
            canopy = bulk_build(folder/"bulk/city.json", folder/"canopy", canopy=True)
            canopy_city = validate(folder/"canopy/city.json")
            for relative, sha in bulk_city["files"].items():
                self.assertEqual(digest(folder/"canopy"/relative), sha)
            for field in ("map", "scene", "visual_overrides", "riverfront", "natural_bulk"):
                self.assertEqual(bulk_city[field], canopy_city[field])
            canopy_planting = read_json(folder/"canopy"/canopy_city["natural_planting"])
            self.assertEqual([i["position"] for i in planting["trees"]],
                             [i["position"] for i in canopy_planting["trees"]])
            self.assertTrue(all(i["opaque_crown_solids"] == 0 for i in canopy["objects"]))
            canopy_finish = read_json(folder/"canopy"/canopy_city["scenery_finish"])
            self.assertGreater(canopy_finish["counts"].get("explicit_material_migration", 0), 0)
            # Existing bank geometry/materials are outside this tree-only scope.
            before_scenes = set(planting["scenes"].values())
            after_scenes = set(canopy_planting["scenes"].values())
            self.assertTrue(before_scenes & after_scenes)
            with self.assertRaises(ValueError):
                bulk_build(folder/"canopy/city.json", folder/"canopy_repeat", canopy=True)
            from tools.city_iterate import build as iterate_build, reviewed_tree_layer_migration
            from tools.city_package import select
            select(folder/"canopy/city.json", folder)
            iterate_build(folder/"cities/double", root=folder, tree_scale=True)
            double_folder = folder/"cities/double"
            double_city = validate(double_folder/"city.json")
            scaled = read_json(double_folder/double_city["natural_tree_scale"])
            double_planting = read_json(double_folder/double_city["natural_planting"])
            self.assertTrue(any(item.get("canopy_doubled") for item in scaled["objects"]))
            for relative, sha in canopy_city["files"].items():
                self.assertEqual(digest(double_folder/relative), sha)
            for field in ("map", "scene", "visual_overrides", "riverfront", "lamp_props"):
                self.assertEqual(canopy_city.get(field), double_city.get(field))
            self.assertEqual([i["position"] for i in canopy_planting["trees"]],
                             [i["position"] for i in double_planting["trees"]])
            roots = []
            for item in double_planting["trees"]:
                self.assertIn("geometry_ranges", item)
                foot = Polygon(item["ground_footprint"])
                self.assertTrue(all(foot.distance(old) >= .3-1e-4 for old in roots))
                roots.append(foot)
            for item in scaled["objects"]:
                if item.get("canopy_doubled"):
                    self.assertTrue(min(item["measured_width_factors"]) >= 2)
            self.assertIn("detail_coverage", double_city)
            coverage = read_json(double_folder/double_city["detail_coverage"])
            self.assertEqual(coverage["report_sources"][double_city["natural_planting"]],
                             digest(double_folder/double_city["natural_planting"]))
            run = read_json(double_folder/double_city["iteration"])
            self.assertTrue(reviewed_tree_layer_migration(double_folder/"city.json", double_city, canopy_city, run))
            tampered = copy.deepcopy(double_city)
            tampered["visual_layers"][0]["translation"] = [999, 0, 0]
            self.assertFalse(reviewed_tree_layer_migration(double_folder/"city.json", tampered, canopy_city, run))
            with self.assertRaises(ValueError):
                bulk_build(double_folder/"city.json", folder/"double_repeat", scale_trees=True)
            refined = bulk_build(double_folder/"city.json", folder/"structure", structure_trees=True)
            refined_city = validate(folder/"structure/city.json")
            refined_planting = read_json(folder/"structure"/refined_city["natural_planting"])
            self.assertEqual(refined["review"], [])
            self.assertTrue(all(o["flat_trunk_cap_removed"] and o["foliage_preserved"] for o in refined["objects"]))
            for relative, sha in double_city["files"].items():
                self.assertEqual(digest(folder/"structure"/relative), sha)
            self.assertEqual([i["position"] for i in refined_planting["trees"]],
                             [i["position"] for i in double_planting["trees"]])
            for old_item, new_item in zip(double_planting["trees"], refined_planting["trees"]):
                self.assertEqual(old_item["canopy_footprint"], new_item["canopy_footprint"])
            with self.assertRaises(ValueError):
                bulk_build(folder/"structure/city.json", folder/"structure_repeat", structure_trees=True)
            from tools.city_pipeline import copy_package
            reordered_path = copy_package(double_folder/"city.json", folder/"reordered")
            reordered_city = read_json(reordered_path)
            reordered_report = read_json(reordered_path.parent/reordered_city["natural_planting"])
            reordered_report["trees"].reverse()
            write_json(reordered_path.parent/reordered_city["natural_planting"], reordered_report)
            reordered_city["files"][reordered_city["natural_planting"]] = digest(
                reordered_path.parent/reordered_city["natural_planting"])
            write_json(reordered_path, reordered_city)
            reordered = bulk_build(reordered_path, folder/"structure_reordered", structure_trees=True)
            self.assertEqual(refined["objects"], reordered["objects"])
            for path in refined["scenes"].values():
                self.assertEqual(digest(folder/"structure"/path), digest(folder/"structure_reordered"/path))
            tipped = bulk_build(folder/"structure/city.json", folder/"tips", tip_foliage=True)
            tipped_city = validate(folder/"tips/city.json")
            self.assertEqual(tipped["review"], [])
            self.assertTrue(all(row["added_leaf_count"] > 0 for row in tipped["objects"]))
            self.assertEqual([row["roots"] for row in refined["objects"]],
                             [row["roots"] for row in tipped["objects"]])
            for relative, sha in refined_city["files"].items():
                self.assertEqual(digest(folder/"tips"/relative), sha)
            tipped_planting = read_json(folder/"tips"/tipped_city["natural_planting"])
            for old_item, new_item in zip(refined_planting["trees"], tipped_planting["trees"]):
                self.assertEqual(old_item["canopy_footprint"], new_item["canopy_footprint"])
                self.assertEqual(old_item["position"], new_item["position"])
            with self.assertRaises(ValueError):
                bulk_build(folder/"tips/city.json", folder/"tips_repeat", tip_foliage=True)
            resized = bulk_build(folder/"tips/city.json", folder/"resized", resize_crowns=True)
            resized_city = validate(folder/"resized/city.json")
            self.assertTrue(any(row.get("canopy_resized") for row in resized["objects"]))
            for relative, sha in tipped_city["files"].items():
                self.assertEqual(digest(folder/"resized"/relative), sha)
            self.assertEqual([row["roots"] for row in tipped["objects"]],
                             [row["roots"] for row in resized["objects"]])
            for row in resized["objects"]:
                if row.get("canopy_resized"):
                    self.assertTrue(min(row["canopy_dimensions_factors"]) >= 2)
                else:
                    self.assertEqual(row["canopy_dimensions_factors"], [1., 1., 1.])
            with self.assertRaises(ValueError):
                bulk_build(folder/"resized/city.json", folder/"resized_repeat", resize_crowns=True)
            anatomy = bulk_build(folder/"resized/city.json", folder/"anatomy", anatomy_trees=True)
            anatomy_city = validate(folder/"anatomy/city.json")
            anatomy_planting = read_json(folder/"anatomy"/anatomy_city["natural_planting"])
            self.assertEqual(anatomy["review"], [])
            self.assertTrue(all(row["anatomy_refined"] for row in anatomy["objects"]))
            self.assertEqual([row["roots"] for row in resized["objects"]],
                             [row["roots"] for row in anatomy["objects"]])
            for relative, sha in resized_city["files"].items():
                self.assertEqual(digest(folder/"anatomy"/relative), sha)
            for row in anatomy["objects"]:
                self.assertTrue(all(b < a for a, b in zip(row["leader_radii_m"], row["leader_radii_m"][1:])))
                self.assertFalse(row["source_wood_stretched"])
                self.assertTrue(row["canopy_dimensions_preserved"])
            for old_row, new_row in zip(read_json(folder/"resized"/resized_city["natural_planting"])["trees"],
                                        anatomy_planting["trees"]):
                np.testing.assert_allclose(np.ptp(old_row["canopy_footprint"], axis=0),
                                           np.ptp(new_row["canopy_footprint"], axis=0), atol=2e-5)
            with self.assertRaises(ValueError):
                bulk_build(folder/"anatomy/city.json", folder/"anatomy_repeat", anatomy_trees=True)


if __name__ == "__main__":
    unittest.main()

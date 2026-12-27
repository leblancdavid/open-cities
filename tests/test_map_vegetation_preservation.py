import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box

from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tools import city_finish, city_vegetation, ground_finish, map_expansion_build, map_native_validation as native
from tools import map_reviewed_preservation as reviewed, map_vegetation_preservation as vegetation
from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh_faces
from tools.natural_street_height import height_plan
from tools.natural_tree_scale import ground_envelope
from tools.reconstruct import ROOT, read_json, write_json


def flat_finish(parent, output):
    city = validate(parent)
    city.pop("presentation")
    write_json(parent, city)
    cfg = read_json(ROOT/"config/city_finish.json")
    cfg["furniture"].update(pattern=["bench", "planter", "planter"], max_instances=3)
    profile = output.parent/"finish_profile.json"
    write_json(profile, cfg)
    furniture = output.parent/"furniture"
    city_finish.run(parent, furniture, profile, acknowledge=True)
    cfg = read_json(ROOT/"config/vegetation_profile.json")
    cfg["coverage"]["maximum_new_trees"] = 3
    profile = output.parent/"tree_profile.json"
    write_json(profile, cfg)
    city_vegetation.run(furniture/"city.json", output, profile)


def vegetation_fixture(owner):
    # Keep the synthetic paving repair small while using the real chart,
    # exported-triangle and support checks.
    profile = dict(ground_finish.profile(), maximum_edge_m=3.)
    with patch.object(ground_finish, "profile", return_value=profile):
        return fixture(owner, flat_finish=flat_finish)


class VegetationPreservationTests(unittest.TestCase):
    def test_wells_and_replaced_planters_survive_reordered_expansion(self):
        case = vegetation_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = vegetation.inventory(case.parent, city, data)
        self.assertEqual(proof["retained"], 5)
        self.assertEqual([row["group"] for row in proof["bindings"]].count("finish"), 2)
        self.assertEqual({row["variant"] for row in proof["bindings"]}, set(city_vegetation.VARIANTS))
        self.assertEqual(proof["triangles"], proof["original_triangles"])
        self.assertFalse(proof["historical_verification_reused"])
        self.assertIn("vegetation/finish_furniture.gltf", proof["files"])
        reordered = dict(city, visual_layers=city["visual_layers"][::-1])
        self.assertEqual(vegetation.inventory(case.parent, reordered, data), proof)
        for view in proof["capture_views"]:
            line = LineString([view[k][::2] for k in ("position", "target")])
            self.assertGreaterEqual(line.distance(Point(data["spawn"][::2])), 3)
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_vegetation, "run", side_effect=AssertionError("vegetation producer replayed")), \
                patch.object(city_vegetation, "place_tree_wells", side_effect=AssertionError("placement replayed")):
            initial = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                                first, preserve_reviewed=True)
            self.assertEqual(native.layer_proof(initial, "vegetation"), proof)
            self.assertEqual(validate(first/"city.json")["visual_layers"], city["visual_layers"])
            native.preservation(case.parent, first/"city.json")
            repeat_source(case)
            repeated = map_expansion_build.build(first/"city.json", capture(case, first/"city.json", REPEAT_BOUNDS, "repeat"),
                                                 second, preserve_reviewed=True)
            self.assertEqual(native.layer_proof(repeated, "vegetation"), proof)
            native.preservation(first/"city.json", second/"city.json")

        tree = proof["bindings"][0]
        obstacles = city_finish.existing_prop_footprints(second/"city.json", validate(second/"city.json"))
        self.assertTrue(all(obstacles.covers(box(*r["envelope"])) for r in proof["bindings"]))
        instance, = [row for row in initial["reviewed_preservation"]["instances"] if row["scene"] == tree["scene"]]
        self.assertTrue(Polygon(instance["footprint"]).covers(box(*tree["envelope"])))
        self.assertGreater(tree["envelope"][2], tree["bounds_max"][0])
        x = tree["bounds_max"][0]+tree["descriptor"]["foliage_wind"]["amplitude_m"]*.9
        z = tree["descriptor"]["translation"][2]
        with self.assertRaisesRegex(ValueError, "protected reviewed envelope"):
            reviewed.check_additions(dict(instances=[instance]),
                                     [[[x, 0, z], [x+.001, 0, z], [x, 0, z+.001]]], [], 0)

        visuals = dict(vegetation={r["scene"]: copy.deepcopy(r["native"]) for r in proof["bindings"]})
        native.check_detail_layers(visuals, initial)
        visuals["vegetation"][tree["scene"]]["wind_roles"].append(vegetation.WOOD)
        with self.assertRaisesRegex(ValueError, "native planter vegetation"):
            native.check_detail_layers(visuals, initial)
        with self.assertRaisesRegex(ValueError, "native planter vegetation"):
            native.check_detail_layers({}, initial)
        views = proof["capture_views"]
        write_json(case.folder/"views.json", views)
        artifacts = {"views.json": "hash", **{f"{side}/{view['name']}.png": "hash"
                                              for view in views for side in ("candidate", "baseline")}}
        artifacts.pop("baseline/vegetation_00.png")
        with self.assertRaisesRegex(ValueError, "matched planter vegetation"):
            native.check_matched_views(case.folder/"verification.json", {"artifacts": artifacts},
                                       views, "vegetation_", "planter vegetation")

    def test_only_complete_wind_owners_and_verified_support_are_admitted(self):
        case = vegetation_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        for change in ("wind", "sprays", "moved", "missing", "duplicate", "extra"):
            with self.subTest(change=change):
                copied = copy.deepcopy(city)
                layers = copied["visual_layers"]
                layer = next(r for r in layers if "foliage_wind" in r)
                if change == "wind":
                    layer["foliage_wind"]["speed"] *= .9
                elif change == "sprays":
                    layer["leaf_sprays"] = True
                elif change == "moved":
                    layer["translation"][0] += .01
                elif change == "missing":
                    layers.remove(layer)
                elif change == "duplicate":
                    layers.append(copy.deepcopy(layer))
                else:
                    layer["signal_axis"] = 0
                with self.assertRaisesRegex(ValueError, "ownership changed"):
                    vegetation.inventory(case.parent, copied, data)
        # Reinstalling a superseded asset under another credit must also fail
        # when it is presented as an ordinary static layer.
        for field in ("visual_layers", "visual_overrides"):
            copied = copy.deepcopy(city)
            alias = dict(scene="vegetation/tree_0.gltf", attribution=city["attribution"], translation=[0, 0, 0])
            if field == "visual_overrides":
                alias.update(building_id=data["buildings"][0]["id"], original_visual_names=["fixture_inferred_wall_0"])
            copied[field].append(alias)
            with self.assertRaisesRegex(ValueError, "Unbound vegetation layer"):
                vegetation.inventory(case.parent, copied, data)
        copied = copy.deepcopy(city)
        copied["natural_props"] = "natural_props/report.json"
        codes = {r["code"] for r in map_expansion_build.parent_blockers(case.parent, copied, data, True)}
        self.assertTrue({"natural_planting_preservation_required", "vegetation_preservation_required"} <= codes)
        paving = vegetation.scene_geometry(asset_path(case.parent, vegetation.street_owner(city)["scene"]))
        paving["sidewalk", 0] += np.array([0, .005, 0])
        with patch.object(vegetation, "scene_geometry", return_value=paving):
            with self.assertRaisesRegex(ValueError, "exported sidewalk support"):
                vegetation.inventory(case.parent, city, data)

    def test_a_hole_under_one_base_or_an_exceeded_budget_blocks_the_batch(self):
        case = vegetation_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = vegetation.inventory(case.parent, city, data)
        cfg = ROOT/"config/map_generator.json"
        for key, limit in (("maximum_trees", proof["retained"]-1), ("maximum_triangles", proof["triangles"]-1)):
            settings = read_json(cfg)
            settings["capabilities"][vegetation.CAPABILITY][key] = limit
            with self.subTest(limit=key), patch.object(vegetation, "read_json",
                    side_effect=lambda path: settings if path == cfg else read_json(path)):
                with self.assertRaisesRegex(ValueError, "planter batch|geometry budget"):
                    vegetation.inventory(case.parent, city, data)

        # A gap under part of one stone base must survive the fallback to
        # checking the full exported paving mesh.
        paving = vegetation.scene_geometry(asset_path(case.parent, vegetation.street_owner(city)["scene"]))
        faces = paving["sidewalk", 0].reshape(-1, 3, 3)
        base = Polygon(proof["bindings"][0]["support"]["footprint"])
        missing = next(i for i, face in enumerate(faces) if Polygon(face[:, ::2]).intersection(base).area > 1e-5)
        paving["sidewalk", 0] = np.delete(faces, missing, axis=0).reshape(-1, 3)
        with patch.object(vegetation, "scene_geometry", return_value=paving):
            with self.assertRaisesRegex(ValueError, "missing exported support"):
                vegetation.inventory(case.parent, city, data)

    def test_missing_or_rehashed_evidence_and_changed_special_shader_fail(self):
        case = vegetation_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        layer = next(row for row in city["visual_layers"] if "foliage_wind" in row)
        del city["files"][layer["scene"]]
        with self.assertRaisesRegex(ValueError, "terrain alias"):
            vegetation.inventory(case.parent, city, data)
        scene = asset_path(case.parent, layer["scene"])
        original = scene.read_bytes()
        edited = read_json(scene)
        edited["nodes"][0]["translation"] = [0, .01, 0]
        write_json(scene, edited)
        with self.assertRaisesRegex(ValueError, "City asset hash mismatch"):
            validate(case.parent)
        city["files"][layer["scene"]] = digest(scene)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "terrain alias"):
            vegetation.inventory(case.parent, validate(case.parent), data)
        scene.write_bytes(original)
        city["files"][layer["scene"]] = digest(scene)
        coverage = asset_path(case.parent, city["scenery_finish"])
        original = coverage.read_bytes()
        report = read_json(coverage)
        next(r for r in report["assignments"] if r["scene"] == layer["scene"] and r["mode"] == "special")["mode"] = "detail"
        write_json(coverage, report)
        city["files"][city["scenery_finish"]] = digest(coverage)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "wind ownership changed"):
            vegetation.inventory(case.parent, validate(case.parent), data)
        coverage.write_bytes(original)
        city["files"][city["scenery_finish"]] = digest(coverage)
        path = asset_path(case.parent, city["vegetation"])
        report = read_json(path)
        report["trees"][0]["source_index"] += 1
        write_json(path, report)
        city["files"][city["vegetation"]] = digest(path)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "lost original baseline assets"):
            vegetation.inventory(case.parent, validate(case.parent), data)

    def test_camera_sampling_avoids_buildings_and_neighboring_crowns(self):
        def tree(group, key, x, z):
            return dict(identity=key, original=key, group=group, outward=[1, 0],
                        descriptor=dict(translation=[x, .1, z]), bounds_max=[x+1, 4.1, z+1],
                        envelope=[x-1, z-1, x+1, z+1])

        bindings = [tree("finish", "a", 0, 0), tree("finish", "b", 3, 0),
                    tree("pedestrian", "c", 15, 0), tree("street_coverage", "d", 25, 0)]
        wall = box(-4, -2, -2, 2)
        source = dict(spawn=[0, .8, 5], buildings=[dict(footprint=[[x, 0, z] for x, z in wall.exterior.coords])])
        views = vegetation.capture_views(bindings, 3, source)
        self.assertEqual(views, vegetation.capture_views(bindings[::-1], 3, source))
        self.assertEqual([v["target"][0] for v in views], [0, 15, 25])
        sightline = LineString([views[0][k][::2] for k in ("position", "target")])
        self.assertTrue(sightline.disjoint(wall))
        self.assertTrue(sightline.disjoint(box(*bindings[1]["envelope"])))
        self.assertGreaterEqual(sightline.distance(Point(source["spawn"][::2])), 3)

    def test_revised_buffers_cannot_rebind_or_modify_the_archived_tree(self):
        triangle = [[[0, 0, 0], [1, 0, 0], [0, 1, 0]]]
        original = dict(nodes=[], meshes=[], materials=[], buffers=[], bufferViews=[], accessors=[],
                        scene=0, scenes=[dict(nodes=[])], asset={})
        for index, role in enumerate(("Vegetation_stone", vegetation.WOOD, "Vegetation_leaf")):
            original["materials"].append(dict(name=role))
            set_mesh_faces(original, role, triangle, material=index)
        revised = copy.deepcopy(original)
        for role in (vegetation.WOOD, "Vegetation_leaf"):
            set_mesh_faces(revised, role, np.asarray(triangle)+[0, 1, 0])
        vegetation.check_mesh_revision(original, revised, 11)
        rerouted = copy.deepcopy(revised)
        rerouted["meshes"][2] = original["meshes"][2]
        with self.assertRaisesRegex(ValueError, "appended geometry"):
            vegetation.check_mesh_revision(original, rerouted, 11)
        revised["buffers"][0]["uri"] = revised["buffers"][-1]["uri"]
        with self.assertRaisesRegex(ValueError, "mesh lineage"):
            vegetation.check_mesh_revision(original, revised, 11)

    def test_height_report_requires_all_prior_passes_and_the_original_street_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            city = {}
            for name, kind, revision in vegetation.TREE_REVISIONS:
                (root/name).mkdir()
                city[name] = name+"/report.json"
                write_json(root/city[name], dict(schema_version=1, kind=kind, revision=revision,
                           placements_changed=False, street_anchors_changed=False, anchors_changed=False,
                           terrain_changed=False, collision_changed=False, profile=dict(bark_material="bark_fissured_v1")))
            trees = [dict(identity=key, cluster="street_unchanged", position=[x, 1, 0],
                          bounds=dict(maximum=[x+1, top, 1])) for key, x, top in (("short", 0, 4), ("tall", 20, 9))]
            trees.append(dict(identity="park", cluster="park", position=[5, 0, 5], bounds=dict(maximum=[6, 18, 6])))
            anatomy = dict(read_json(root/city["natural_planting"]), visual_revision=11,
                           anatomy_report=city["natural_tree_anatomy"], trees=trees)
            write_json(root/"natural_tree_anatomy/planting.json", anatomy)
            height = root/city["natural_street_height"]
            spec = dict(maximum_height_multiplier=.75, triangle_budget=1500000)
            report = dict(read_json(height), profile=dict(spec, **height_plan(trees, spec)))
            write_json(height, report)
            city["natural_planting"] = "natural_street_height/planting.json"
            write_json(root/city["natural_planting"], dict(anatomy, visual_revision=12,
                       street_height_report=city["natural_street_height"], trees=trees[::-1]))
            history = vegetation.revisions(city, root.joinpath)
            self.assertEqual(history["reports"][12]["profile"]["affected_ids"], ["tall"])
            incomplete = dict(city)
            del incomplete["natural_branching"]
            with self.assertRaisesRegex(ValueError, "Incomplete natural tree revision"):
                vegetation.revisions(incomplete, root.joinpath)
            report["profile"]["affected_ids"].append("short")
            write_json(height, report)
            with self.assertRaisesRegex(ValueError, "previous tree batch"):
                vegetation.revisions(city, root.joinpath)

    def test_height_cap_keeps_the_root_vertices_and_horizontal_leaf_positions(self):
        leaf = "Vegetation_leaf"
        wood = np.arange(18).reshape(6, 3).astype(float)
        old = {vegetation.WOOD: wood, leaf: wood + [0, 4, 0]}
        current = {vegetation.WOOD: wood.copy(), leaf: old[leaf] - [0, 1, 0]}
        previous = dict(root_vertex_count=3)
        capped = dict(previous, roots_preserved=True, canopy_width_preserved=True)
        vegetation.check_height_cap(old, current, previous, capped)
        for role in (vegetation.WOOD, leaf):
            changed = copy.deepcopy(current)
            changed[role][-1, 2] += .01
            with self.assertRaisesRegex(ValueError, "roots or horizontal foliage"):
                vegetation.check_height_cap(old, changed, previous, capped)
        with self.assertRaisesRegex(ValueError, "roots or horizontal foliage"):
            vegetation.check_height_cap(old, current, previous, dict(capped, root_vertex_count=1))

    def test_revised_crown_ranges_mount_height_and_wind_envelopes_are_measured(self):
        root = np.array([4, .17, 7])
        wood = np.array([[0, 0, 0], [.1, 0, 0], [0, 0, .1], [0, 0, 0], [0, 3, 0], [0, 0, .1]])
        leaves = np.array([[0, 3, -1], [-1, 3, 0], [0, 3.3, 1], [0, 3, -1], [0, 3.3, 1], [1, 3, 0]])
        meshes = {vegetation.WOOD: wood, "Vegetation_leaf": leaves}
        points = np.concatenate([wood, leaves])+root
        row = dict(geometry_ranges={k: dict(start_vertex=0, vertex_count=6) for k in meshes},
                   bounds=dict(minimum=points.min(axis=0), maximum=points.max(axis=0)), position=root,
                   ground_footprint=ground_envelope(wood+root, root[1]).exterior.coords,
                   canopy_footprint=vegetation.hull(leaves+root).buffer(.06).exterior.coords,
                   footprint=vegetation.hull(points).buffer(.08).exterior.coords,
                   canopy_min_y_m=3.17, kit_version=12)
        detail = dict(height_after_m=3.3, maximum_street_height_m=3.4)
        vegetation.check_revised_geometry(meshes, root, root, row, detail)
        for changed in (dict(geometry_ranges={}), dict(position=root+[.1, 0, 0]), dict(canopy_min_y_m=3.2)):
            with self.assertRaisesRegex(ValueError, "Revised street-tree"):
                vegetation.check_revised_geometry(meshes, root, root, dict(row, **changed), detail)
        with self.assertRaisesRegex(ValueError, "Revised planting reservation"):
            outside = dict(row, canopy_footprint=box(3, 6, 5, 8).exterior.coords)
            vegetation.check_revised_geometry(meshes, root, root, outside, detail)
        leaves[2, 1] += .15
        with self.assertRaisesRegex(ValueError, "height changed"):
            vegetation.check_revised_geometry(meshes, root, root, row, detail)

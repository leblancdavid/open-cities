"""Synthetic, already integrated visual replacements on a terrain-migrated map."""
import copy
import re
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as source
from tests.test_map_facade_relief_preservation import building
from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tools import city_traffic_data, map_expansion_build as assembly, map_native_validation as native
from tools import regularized_building
from tools.building_candidate import inspection_view
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json, write_json


def approved(layout):
    """Create two archived approvals using the package importer's inputs."""
    path = layout/"map.json"
    data = read_json(path)
    data.pop("traffic_controls", None)
    for road in data["roads"]:
        road.pop("traffic", None)
    write_json(path, data)
    scene = read_json(layout/"corner.gltf")
    manifests = []
    for row in reversed(data["buildings"]):
        if row["height_m"] < 8:
            continue
        folder = layout.parent/f"approved_{len(manifests)}"
        folder.mkdir()
        key = row["id"]
        cfg = dict(read_json(ROOT/"config/regularized_building.json"), building_id=key)
        vertices, triangles, materials, report = regularized_building.build(row, cfg)
        regularized_building.export(vertices, triangles, materials, cfg, folder/"building.gltf")
        write_json(folder/"mesh_geometry.json", dict(vertices=vertices.tolist(), faces=triangles.tolist()))
        (folder/"ATTRIBUTION.md").write_text("Synthetic approval fixture. No imagery used.", encoding="utf-8")
        report.update(kind="SYNTHETIC_BUILDING_CANDIDATE_TEST_FIXTURE", building_id=key, config=cfg,
                      map_sha256=digest(path), gltf_sha256=digest(folder/"building.gltf"),
                      geometry_sha256=digest(folder/"mesh_geometry.json"), network_used=False, inference_ran=False,
                      depth_mesh_used=False, photo_textures_used=False, redistribution_approved=False,
                      permission_to_integrate_with_map=False, active_map_modified=False,
                      imagery_review=dict(private_review_only=True, source_type="synthetic"),
                      inferred=["Synthetic facade"])
        write_json(folder/"building_preview.json", report)
        prefix = re.sub("[^A-Za-z0-9_]", "_", key)+"_inferred_"
        names = [n["name"] for n in scene["nodes"] if n["name"].startswith(prefix)]
        front, ring = report["front_edge"], row["footprint"]
        x, z = report["source_center_xz"]
        approval = dict(kind="SYNTHETIC_APPROVED_BUILDING", building_id=key, status="ACTIVE_ENGINE_INTEGRATION_AND_FULL_ROUTE_PASSED",
                        active_scene_replacement_approved=True, redistribution_approved=False, active_source_modified=True,
                        original_private_preview_gates_preserved=True, footprint_and_collision_surveyed=False,
                        network_used=False, inference_ran=False,
                        collision_policy="Original map data and inherited collision code, unchanged.",
                        baseline_source_hashes=dict(map_sha256=digest(path), mesh_sha256=digest(layout/"corner.gltf")),
                        replacement_gltf_sha256=report["gltf_sha256"], replacement_geometry_sha256=report["geometry_sha256"],
                        replacement_report_sha256=digest(folder/"building_preview.json"),
                        replacement_translation=[x, 0, z], replacement_scale=[1, 1, 1], replacement_rotation=[0, 0, 0],
                        replacement_bounds_min=report["bounds_min"], replacement_bounds_max=report["bounds_max"],
                        replacement_triangles=len(triangles), original_visual_names=names, original_gltf_node_count=len(scene["nodes"]),
                        target_footprint=ring, height_m=row["height_m"], target_collision_shape_count=len(row["collision_triangles"]),
                        front_edge_world=[ring[front], ring[(front+1) % len(ring)]], decorative_envelope_m=.25,
                        inspection_camera=inspection_view(row, front, data), imagery_review=report["imagery_review"],
                        approximation_inferred=report["inferred"])
        manifests.append(folder/"approval.json")
        write_json(manifests[-1], approval)
    return manifests


def approved_fixture(owner):
    def traffic(parent, output):
        sources = parent.parent/"sources"
        city_traffic_data.run(parent, sources/"source_layout.geojson", sources/"source_manifest.json", output)

    raw = copy.deepcopy(source.RAW)
    raw["elements"].extend([building(107, -.00043, .00012, -.00028, .00028),
                            building(108, .00035, -.00045, .00048, -.00032)])
    for row in raw["elements"]:
        if row["id"] in (101, 107):
            row["tags"]["height"] = "12"
    with patch.object(source, "RAW", raw):
        return fixture(owner, flat_finish=traffic, flat_overrides=approved)


class ApprovedOverrideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case = approved_fixture(owner)
        cls.parent = cls.case.parent
        cls.city = validate(cls.parent)
        cls.data = read_json(asset_path(cls.parent, cls.city["map"]))

    def test_retains_only_explicit_approvals_through_reordered_expansion(self):
        from tools import map_approved_overrides as approvals

        proof = approvals.inventory(self.parent, self.city, self.data)
        self.assertEqual([r["building_id"] for r in proof["bindings"]], ["osm/way/101", "osm/way/107"])
        self.assertEqual(proof["retained"], 2)
        self.assertEqual(len(proof["capture_views"]), 2)
        self.assertTrue(proof["pre_traffic_map"])
        self.assertFalse(proof["historical_verification_reused"])
        reordered = dict(self.city, visual_overrides=list(reversed(self.city["visual_overrides"])))
        self.assertEqual(approvals.inventory(self.parent, reordered, self.data), proof)
        parent = self.parent
        with patch.object(regularized_building, "build", side_effect=AssertionError("override regeneration")):
            for name, bounds in (("first", BOUNDS), ("repeat", REPEAT_BOUNDS)):
                if name == "repeat":
                    repeat_source(self.case)
                cache = capture(self.case, parent, bounds, name+"_sources")
                out = self.case.folder/name
                result = assembly.build(parent, cache, out, preserve_reviewed=True)
                self.assertEqual(native.layer_proof(result, "approved_overrides"), proof)
                child = out/"city.json"
                city = validate(child)
                self.assertEqual(city["visual_overrides"], self.city["visual_overrides"])
                self.assertTrue(validate(parent)["files"].items() <= city["files"].items())
                current = read_json(asset_path(child, city["map"]))
                self.assertEqual(current["buildings"][:len(self.data["buildings"])], self.data["buildings"])
                self.assertEqual(approvals.inventory(child, city, current), proof)
                native.preservation(parent, child)
                parent = child
        self.assertFalse(city["redistribution_approved"])

    def test_refuses_moved_unapproved_stale_or_ambiguous_replacements(self):
        from tools import map_approved_overrides as approvals

        for edit in (lambda o: o.pop("front_edge_world"), lambda o: o.pop("collision_policy"),
                     lambda o: o.update(collision_policy="replace"), lambda o: o["translation"].__setitem__(1, 5),
                     lambda o: o["front_edge_world"].reverse(), lambda o: o["original_visual_names"].pop(),
                     lambda o: o["inspection_camera"].update(fov=59), lambda o: o.update(building_id="osm/way/108")):
            city = copy.deepcopy(self.city)
            row = next(o for o in city["visual_overrides"] if "front_edge_world" in o)
            edit(row)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                approvals.inventory(self.parent, city, self.data)
        issues = assembly.parent_blockers(self.parent, city, self.data, preserve_reviewed=True)
        self.assertTrue(any(i["code"] == "override_preservation_required" and i["required_action"] for i in issues))
        for key in ("collision_triangles", "footprint"):
            data = copy.deepcopy(self.data)
            next(row for row in data["buildings"] if row["id"] == "osm/way/101")[key].reverse()
            with self.subTest(key=key), self.assertRaises(ValueError):
                approvals.inventory(self.parent, self.city, data)
        with patch.object(approvals, "policy", return_value=dict(approvals.policy(), maximum_overrides=1)), \
                self.assertRaisesRegex(ValueError, "budget"):
            approvals.inventory(self.parent, self.city, self.data)

    def test_rehashed_archive_still_needs_the_approval_preview_and_exact_source(self):
        from tools import map_approved_overrides as approvals

        # Rebind every enclosing hash, so the content checks have to detect the change.
        folder = self.parent.parent
        before = digest(self.parent)
        archive = "terrain/baseline_city.json"
        migration = self.city["terrain_migration"]
        for filename, change in (
                ("approval.json", lambda a: a.update(active_scene_replacement_approved=False)),
                ("approval.json", lambda a: a.update(target_collision_shape_count=1)),
                ("approval.json", lambda a: a["baseline_source_hashes"].update(mesh_sha256="1"*64)),
                ("approval.json", lambda a: a.update(replacement_geometry_sha256="1"*64)),
                ("building_preview.json", lambda v: v.update(photo_textures_used=True)),
                ("building_preview.json", lambda v: v["quality"].update(vertices=17)),
                ("building_preview.json", lambda v: v["imagery_review"].update(private_review_only=False))):
            with self.subTest(file=filename, edit=change):
                city = copy.deepcopy(self.city)
                baseline = read_json(folder/archive)
                manifest = read_json(folder/migration)
                report = "buildings/0/building_preview.json"
                approval = "buildings/0/approval.json"
                original = {p: p.read_bytes() for p in
                            (self.parent, folder/approval, folder/report, folder/archive, folder/migration)}
                try:
                    relative = "buildings/0/"+filename
                    doc = read_json(folder/relative)
                    change(doc)
                    write_json(folder/relative, doc)
                    if relative == report:
                        a = read_json(folder/approval)
                        a["replacement_report_sha256"] = digest(folder/report)
                        write_json(folder/approval, a)
                    for key in (approval, report):
                        baseline["files"][key] = city["files"][key] = digest(folder/key)
                    write_json(folder/archive, baseline)
                    manifest["source_city_sha256"] = city["files"][archive] = digest(folder/archive)
                    write_json(folder/migration, manifest)
                    city["files"][migration] = digest(folder/migration)
                    write_json(self.parent, city)
                    with self.assertRaisesRegex(ValueError, "approval|topology"):
                        approvals.inventory(self.parent, city, self.data)
                finally:
                    for path, contents in original.items():
                        path.write_bytes(contents)
        original = read_json(folder/archive)
        flat = read_json(folder/original["map"])
        with self.assertRaisesRegex(ValueError, "pre-traffic"):
            approvals.check_map(self.parent, original, flat, "0"*64)
        self.assertEqual(digest(self.parent), before)

    def test_camera_hidden_sources_and_collider_counts_are_required_per_building(self):
        from tools import map_approved_overrides as approvals

        proof = approvals.inventory(self.parent, self.city, self.data)
        expansion = dict(reviewed_preservation=dict(finish_contracts=dict(approved_overrides=proof)))
        expected = {r["building_id"]: r["native"] for r in proof["bindings"]}
        native.check_detail_layers(dict(approved_overrides=expected), expansion)
        for identity in expected:
            for field in expected[identity]:
                broken = copy.deepcopy(expected)
                broken[identity][field] -= 1
                with self.subTest(identity=identity, field=field), self.assertRaisesRegex(ValueError, "approved"):
                    native.check_detail_layers(dict(approved_overrides=broken), expansion)
        with self.assertRaisesRegex(ValueError, "matched"):
            native.check_matched_views(self.case.folder/"receipt.json", dict(artifacts={}),
                                       proof["capture_views"], "approved_overrides_", "approved buildings")


if __name__ == "__main__":
    unittest.main()

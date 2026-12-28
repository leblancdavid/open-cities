"""Preserve the selected-map history of a scoped bridge finish."""
import copy
from contextlib import ExitStack
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from PIL import Image

from tests.test_bridge_approaches import constrained, expand_again, fixture as joined_fixture
from tests.test_map_natural_preservation import natural_fixture, source_fixture
from tests.test_map_street_height_iteration import altered, inventory
from tools import city_bridge_finish, city_iterate, map_expansion_build as assembly
from tools import map_generator as generator, map_native_validation as native
from tools.city_package import asset_path, digest, select, selected_manifest, validate
from tools.reconstruct import ROOT, read_json, write_json


def publication(owner, *, trees=False, godot=None):
    if trees:
        raw = copy.deepcopy(source_fixture.RAW)
        # A straight bridge over the fixture pond with both approaches inside the map.
        for i, (a, b) in enumerate([(-.00055, -.00038), (-.00038, -.00028), (-.00028, -.00006)]):
            tags = dict(highway="residential", width="7")
            if i == 1:
                tags.update(bridge="yes", layer="1")
            raw["elements"].append(dict(type="way", id=800+i, tags=tags,
                                        geometry=[dict(lon=-.00033, lat=z) for z in (a, b)]))
        with patch.object(source_fixture, "RAW", raw):
            case = natural_fixture(owner, godot=godot, iterations=True)
    else:
        case = joined_fixture(owner)
        (case.folder/"config").mkdir()
        shutil.copyfile(ROOT/"config/mapillary.json", case.folder/"config/mapillary.json")
        case.parent = generator.copy_package(case.parent, case.folder/"cities/blockout")
    select(case.parent, case.folder)
    folder = case.folder/"cities/rails"
    city_iterate.build(folder, root=case.folder, bridge_finish=True)
    case.parent = folder/"city.json"
    return case


class BridgePublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case = publication(owner)
        cls.path = cls.case.parent
        cls.city = validate(cls.path)
        cls.source = selected_manifest(cls.case.folder)

    def check_archived_boundary(self, child, current, first):
        # Move a road from the first expansion into the second. Both map
        # prefixes, counts, inventories and report links now agree, but the
        # acquisition captured the original first map before the second build.
        with ExitStack() as stack:
            def edit(name):
                return stack.enter_context(altered(child, name))

            data, save = edit(first["map"])
            moved = data["roads"].pop()["id"]
            save()
            changed = digest(asset_path(child, first["map"]))
            earlier, save = edit(first["iteration"])
            earlier["added_road_ids"].remove(moved)
            earlier["source_map_sha256"] = changed
            save()
            report, save = edit(first["expansion"])
            report["counts"]["added_road_records"] -= 1
            save()
            later, save = edit(current["iteration"])
            inherited = later["inherited_iteration"]
            inherited["report_sha256"] = digest(asset_path(child, first["iteration"]))
            inherited["inherited_road_ids"].remove(moved)
            later["added_road_ids"] = sorted([*later["added_road_ids"], moved])
            save()
            report, save = edit(current["expansion"])
            report["counts"]["added_road_records"] += 1
            report["inherited_map_sha256"] = changed
            native.layer_proof(report, "iteration").update(inherited)
            save()
            validate(child)
            with self.assertRaisesRegex(ValueError, "archived acquisition"):
                inventory(child)

    def test_preserves_a_publication_across_two_expansions_without_a_live_selection(self):
        proof = inventory(self.path)["bridge_finish"]
        self.assertEqual(proof["build_manifest_sha256"], digest(self.path))
        self.assertEqual(proof["source_manifest_sha256"], digest(self.source))
        self.assertEqual(proof["retained"], 2)
        self.assertFalse(proof["historical_verification_reused"])
        self.assertNotIn("street_height", proof)
        parent = self.path
        with patch.object(city_iterate, "selected_manifest", side_effect=AssertionError("live selection")), \
                patch.object(city_bridge_finish, "build", side_effect=AssertionError("bridge regeneration")):
            for label in ("first", "repeat"):
                bounds = constrained.BOUNDS if label == "first" else expand_again(self.case)
                cache = constrained.capture(self.case, parent, bounds, label+"_cache_job")
                output = self.case.folder/label
                report = assembly.build(parent, cache, output, preserve_reviewed=True)
                child = output/"city.json"
                current = validate(child)
                self.assertEqual(native.layer_proof(report, "iteration")["bridge_finish"], proof)
                self.assertEqual(generator.signature(native.layer_proof(report, "bridge_finish")),
                                 proof["bridge_finish_sha256"])
                self.assertEqual(inventory(child)["bridge_finish"], proof)
                self.assertLessEqual(validate(parent)["files"].items(), current["files"].items())
                archives = [k for k in current["files"] if k.endswith("/iteration_state/source_city.json")]
                self.assertEqual(len(archives), 1)
                self.assertEqual(asset_path(child, archives[0]).read_bytes(), self.path.read_bytes())
                state = read_json(asset_path(child, current["iteration"]))
                self.assertEqual(state["verification"], "pending")
                self.assertEqual(state["visual_review"], "pending")
                self.assertTrue(state["review_required"])
                self.assertEqual(state["enabled"], {})
                self.assertTrue(state["added_road_ids"])
                native.preservation(parent, child)
                # Moving the first appended road across the boundary must fail
                # even if both inventories AND the assembly count agree.
                data = read_json(asset_path(child, current["map"]))
                first_new = data["roads"][-report["counts"]["added_road_records"]]["id"]
                with altered(child, current["iteration"]) as (doc, save):
                    doc["added_road_ids"].remove(first_new)
                    inherited = doc["inherited_iteration"]
                    inherited["inherited_road_ids"] = sorted([*inherited["inherited_road_ids"], first_new])
                    save()
                    with altered(child, current["expansion"]) as (expansion, update):
                        native.layer_proof(expansion, "iteration").update(inherited)
                        update()
                        with self.assertRaisesRegex(ValueError, "map prefix"):
                            inventory(child)
                        expansion["counts"]["added_road_records"] -= 1
                        update()
                        with self.assertRaisesRegex(ValueError, "map prefix"):
                            inventory(child)
                if label == "first":
                    first_map = data
                    first = current
                parent = child
        self.assertEqual(selected_manifest(self.case.folder), self.source)
        self.check_archived_boundary(child, current, first)
        preflight = first["expansion"].removesuffix("report.json")+"sources/parent-preflight.json"
        for key, change in (
                (archives[0], lambda doc: doc.update(name="unrelated")),
                (current["iteration"], lambda doc: doc.update(visual_review="approved")),
                (current["iteration"], lambda doc: doc["inherited_iteration"].pop("bridge_finish")),
                (preflight, lambda doc: doc.update(network_used=True)),
                (first["expansion"], lambda doc: doc["counts"].update(added_road_faces=0)),
                (first["expansion"], lambda doc: doc.update(inherited_collision_prefixes_preserved=False)),
                (first["expansion"], lambda doc: doc.update(counts=[])),
                (current["expansion"], lambda doc: doc.update(parent_files_sha256="0"*64)),
                (current["expansion"], lambda doc: doc["counts"].update(added_ground_faces=True)),
                (current["expansion"], lambda doc: native.layer_proof(doc, "bridge_finish").update(retained=1))):
            with self.subTest(key=key), altered(child, key) as (doc, save):
                change(doc)
                save()
                with self.assertRaises(ValueError):
                    inventory(child)
        # The first extension is now inherited too. Rehash the current map
        # and state while keeping IDs and counts intact.
        for field in ("roads", "road_collision_faces", "ground_collision_faces", "bridge_collision_faces"):
            with self.subTest(field=field), altered(child, current["map"]) as (data, save):
                row = data[field][len(first_map[field])-1]
                if field == "roads":
                    row["width_m"] += 1
                else:
                    row[0][1] += .1
                save()
                with altered(child, current["iteration"]) as (doc, update):
                    doc["source_map_sha256"] = digest(asset_path(child, current["map"]))
                    update()
                    with self.assertRaisesRegex(ValueError, "prefix changed|inherited structures"):
                        inventory(child)
        self.assertEqual(inventory(child)["bridge_finish"], proof)

    def test_rejects_incomplete_changed_and_mixed_publications(self):
        for key, change in (
                ("iteration", lambda doc: doc.update(network_used=True)),
                ("iteration", lambda doc: doc.update(selection_changed_during_build=True)),
                ("iteration", lambda doc: doc["enabled"].update(tree_scale=True)),
                ("iteration", lambda doc: doc.update(verification="passed")),
                ("iteration", lambda doc: doc.update(source_city_sha256="0"*64)),
                ("iteration", lambda doc: doc.update(source_map_sha256="1"*64)),
                ("iteration", lambda doc: doc.update(source_selection="res://../city.json")),
                ("iteration", lambda doc: doc.update(coverage={})),
                ("iteration", lambda doc: doc["imagery_query_plan"].update(network_used=True)),
                ("iteration", lambda doc: doc.update(initial_framework_inventory=False)),
                ("iteration", lambda doc: doc["review_queue"].clear()),
                ("scenery_finish", lambda doc: doc.update(source_manifest_sha256="0"*64)),
                ("detail_coverage", lambda doc: doc["features"].pop()),
                ("bridge_finish", lambda doc: doc.update(deferred_count=1)),
                (None, lambda doc: doc["visual_layers"].reverse()),
                (None, lambda doc: doc.update(name="changed"))):
            with self.subTest(key=key, change=change), altered(self.path, self.city.get(key)) as (doc, save):
                change(doc)
                save()
                with self.assertRaises(ValueError):
                    inventory(self.path)
        city = dict(self.city)
        del city["iteration"]
        data = read_json(asset_path(self.path, city["map"]))
        reasons = assembly.parent_blockers(self.path, city, data, True)
        self.assertIn("iteration", [r.get("field") for r in reasons if r["code"] == "missing_finish_report"])
        self.assertTrue(assembly.parent_blockers(self.path, self.city, data))
        svg = asset_path(self.path, self.city["detail_coverage"]).with_name("map.svg")
        original = svg.read_bytes()
        try:
            with altered(self.path) as (doc, save):
                svg.write_bytes(b"<svg/>")
                doc["files"][svg.relative_to(self.path.parent).as_posix()] = digest(svg)
                save()
                with self.assertRaisesRegex(ValueError, "spatial coverage"):
                    inventory(self.path)
        finally:
            svg.write_bytes(original)

    def test_promotion_rechecks_all_bridge_drives_and_frozen_pairs(self):
        root = self.case.folder
        output = root/"work/bridge_verification"
        scripts = root/"tests"
        scripts.mkdir()
        for name in ("godot_constrained_preservation.gd", "godot_city_elevation_capture.gd"):
            shutil.copyfile(ROOT/"tests"/name, scripts/name)
        data = read_json(asset_path(self.path, self.city["map"]))
        ids = sorted(row["id"] for row in data["roads"] if row.get("is_bridge"))
        evidence = dict(kind="INHERITED_CONSTRAINED_BRIDGE_DRIVE", passed=True, failures=[],
                        bridge_count=len(ids), deferred_bridge_ids=[], support=[constrained.support_report(i) for i in ids],
                        cases=[dict(bridge_id=i, reverse=reverse, passed=True, driven_m=18, maximum_lateral_error_m=0,
                                    airborne_frames=0, off_road_frames=0, contacts=False, resets=0)
                               for i in ids for reverse in (False, True)])

        def run(command, **kwargs):
            if "--script" in command:
                script = command[command.index("--script")+1]
                path = Path(command[-1])
                if script.endswith("godot_generator_drive.gd"):
                    write_json(path, dict(kind="MAP_GENERATOR_NATIVE_DRIVE", passed=True))
                elif script.endswith("godot_city_elevation_capture.gd"):
                    self.assertEqual(command[command.index("--fixed-fps")+1], "60")
                    path.mkdir()
                    for view in read_json(Path(command[-2])):
                        Image.new("RGB", (100, 100), "gray").save(path/(view["name"]+".png"))
                elif script.endswith("godot_constrained_preservation.gd"):
                    write_json(path, evidence)
                else:
                    self.assertTrue(script.endswith("godot_building_integration_smoke.gd"))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(city_iterate.subprocess, "run", side_effect=run):
            receipt = city_iterate.verification(self.path, root/"mock.exe", output, root)
        path = output/"verification.json"
        self.assertEqual(len(receipt["bridge_evidence"]["artifacts"]), 6)
        self.assertTrue(receipt["passed"])
        for change in ("legacy", "check", "framework", "view", "drive", "rehashed"):
            edited = copy.deepcopy(receipt)
            image = output/"candidate/bridge_01.png"
            original = image.read_bytes()
            bridge = output/"bridge_drive.json"
            if change == "legacy":
                del edited["bridge_evidence"]
            elif change == "check":
                edited["checks"] = [row for row in edited["checks"] if row["check"] != "bridge_drive"]
            elif change == "framework":
                edited["framework_sha256"] = "0"*64
            elif change == "view":
                image.unlink()
            else:
                broken = copy.deepcopy(evidence)
                broken["support"][1]["ray_count"] -= 1
                write_json(bridge, broken)
                if change == "rehashed":
                    edited["bridge_evidence"]["artifacts"][bridge.name] = digest(bridge)
            write_json(path, edited)
            with self.subTest(change=change), self.assertRaises(ValueError):
                city_iterate.promote(self.path, path, True, root)
            self.assertEqual(selected_manifest(root), self.source)
            image.write_bytes(original)
            write_json(bridge, evidence)
        write_json(path, receipt)
        try:
            city_iterate.promote(self.path, path, True, root)
            self.assertEqual(selected_manifest(root), self.path)
        finally:
            select(self.source, root)

    def test_proves_both_tree_publications_beneath_a_new_rail_finish(self):
        case = publication(self, trees=True)
        old = selected_manifest(case.folder)
        height = inventory(old)["street_height"]
        path = case.parent
        city = validate(path)
        data = read_json(asset_path(path, city["map"]))
        self.assertEqual(assembly.parent_blockers(path, city, data, True), [])
        proof = inventory(path)["bridge_finish"]
        self.assertEqual(proof["source_manifest_sha256"], digest(old))
        self.assertEqual(proof["street_height"], height)
        self.assertEqual(proof["retained"], 1)
        with altered(path, city["iteration"]) as (doc, save):
            doc["changed_framework_files"] = ["tools/imaginary.py"]
            save()
            with self.assertRaises(ValueError):
                inventory(path)
        with altered(path, city["scenery_finish"]) as (doc, save):
            doc["assignments"].pop(0)
            save()
            with self.assertRaises(ValueError):
                inventory(path)

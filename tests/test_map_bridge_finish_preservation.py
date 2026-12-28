"""Verify original rail coping and base textures through two expansions."""
import copy
import unittest
from unittest.mock import patch

from tests.test_bridge_approaches import constrained, expand_again, fixture as joined_fixture, read_map
from tools import city_bridge_finish, ground_finish, map_expansion_build as assembly, scenery_materials
from tools import map_finish_preservation as finish, map_generator as generator, map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.map_expansion import source_paths
from tools.reconstruct import read_json, write_json
from tools.surface_policy import signature as material_signature


def fixture(owner):
    case = joined_fixture(owner)
    request = read_json(case.folder/"joined.json")
    request["quality"] = "scenery"
    write_json(case.folder/"finished.json", request)
    job = case.folder/"finished_job"
    generator.run(case.folder/"finished.json", job)
    case.parent = generator.export(job, case.folder/"finished")
    return case


class BridgeFinishPreservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case = fixture(owner)
        cls.parent = cls.case.parent
        cls.city = validate(cls.parent)
        cls.data = read_map(cls.parent)

    def test_scenery_import_supports_reordered_repeat_without_replacing_assets(self):
        case, parent = self.case, self.parent
        self.assertTrue(assembly.parent_blockers(parent, self.city, self.data))
        self.assertEqual(assembly.parent_blockers(parent, self.city, self.data, True), [])
        contracts = finish.inventory(parent, self.city, self.data)
        caps = contracts["bridge_finish"]
        self.assertEqual(caps["retained"], 2)
        self.assertEqual(len(caps["capture_views"]), 2)
        self.assertEqual(caps["triangles"], sum(b["native"]["triangles"] for b in caps["bindings"]))
        self.assertEqual(set(contracts["ground_finish"]["native"]), {"inferred_land", "inferred_banks", "mapped_roads"})
        self.assertEqual(len(contracts["ground_finish"]["capture_views"]), 3)
        source = read_json(asset_path(parent, self.city["scenery_finish"]))
        with patch.object(ground_finish, "build", side_effect=AssertionError("ground replacement")), \
                patch.object(city_bridge_finish, "build", side_effect=AssertionError("rail replacement")):
            for name in ("first", "repeat"):
                before = generator.tree_hashes(parent.parent)
                bounds = constrained.BOUNDS if name == "first" else expand_again(case)
                osm, dem = case.providers()
                job = case.folder/name
                with osm, dem:
                    result = generator.expand(parent, bounds, job, preserve_reviewed=True, allow_download=True)
                self.assertEqual(result["status"], "candidate_ready")
                self.assertEqual(generator.resume(job), result)
                child = generator.export(job, case.folder/(name+"_export"))
                self.assertEqual(before, generator.tree_hashes(parent.parent))
                current = validate(child)
                self.assertLessEqual(validate(parent)["files"].items(), current["files"].items())
                self.assertEqual(current["visual_layers"], self.city["visual_layers"])
                report = read_json(asset_path(child, current["expansion"]))
                proof = report["reviewed_preservation"]["finish_contracts"]
                for field in ("bridge_finish", "ground_finish"):
                    self.assertEqual(proof[field], contracts[field])
                    self.assertEqual(current[field], self.city[field])
                self.assertEqual(report["constrained_preservation"]["approach_joins"]["retained"], 2)
                coverage = read_json(asset_path(child, current["scenery_finish"]))
                self.assertFalse(coverage["review_required"])
                added = [r for r in coverage["assignments"] if r["mesh"].startswith("expansion_")]
                self.assertTrue(added)
                self.assertTrue(all(row["basis"] == "shared_kit_role" for row in added))
                for row in source["assignments"]:
                    expected = dict(row, scene=current["scene"]) if row["scope"] == "base" else row
                    self.assertIn(expected, coverage["assignments"])
                views = native.capture_plan(child, current, report)
                self.assertEqual([v for v in views if v["name"].startswith("bridge_finish_")], caps["capture_views"])
                self.assertEqual([v for v in views if v["name"].startswith("ground_finish_")],
                                 contracts["ground_finish"]["capture_views"])
                self.assertEqual(len(views), len({v["name"] for v in views}))
                native.preservation(parent, child)
                parent = child
        event = asset_path(child, current["expansion"])
        proof["bridge_finish"]["retained"] = 1
        write_json(event, report)
        current["files"][current["expansion"]] = digest(event)
        write_json(child, current)
        with self.assertRaisesRegex(ValueError, "Reviewed preservation inventory"):
            native.preservation(case.folder/"first_export/city.json", child)

    def test_separate_cap_and_legacy_ground_passes_on_one_straight_bridge(self):
        case = constrained.fixture(self)
        city_bridge_finish.build(case.parent, case.folder/"caps")
        caps = case.folder/"caps/city.json"
        data = read_map(caps)
        city = validate(caps)
        self.assertNotIn("ground_finish", city)
        self.assertIsNone(native.bridge_gate(data, None))
        self.assertEqual(native.bridge_gate(data, None, has_coping=True), "bridge_drive")
        self.assertEqual(assembly.parent_blockers(caps, city, data, True), [])
        self.assertEqual(finish.inventory(caps, city, data)["bridge_finish"]["retained"], 1)

        scenery_materials.build(case.parent, case.folder/"audited")
        ground_finish.build(case.folder/"audited/city.json", case.folder/"ground", inherited_scenes=set())
        path = case.folder/"ground/city.json"
        city = validate(path)
        self.assertNotIn("bridge_finish", city)
        report = asset_path(path, city["ground_finish"])
        doc = read_json(report)
        source = doc.pop("source_coverage")
        write_json(report, doc)
        city["files"][city["ground_finish"]] = digest(report)
        write_json(path, city)
        self.assertEqual(assembly.parent_blockers(path, validate(path), data, True), [])
        proof = finish.inventory(path, city, data)["ground_finish"]
        self.assertEqual(proof["source_coverage"], source["path"])
        other = read_json(asset_path(path, source["path"]))
        other["source_manifest_sha256"] = "0"*64
        second = scenery_materials.coverage_path(other)
        write_json(path.parent/second, other)
        city["files"][second] = digest(path.parent/second)
        with self.assertRaisesRegex(ValueError, "unique matching"):
            finish.inventory(path, city, data)

    def test_orphaned_reports_and_changed_support_need_review(self):
        for field in ("bridge_finish", "ground_finish"):
            city = copy.deepcopy(self.city)
            del city[field]
            missing = [b["field"] for b in assembly.parent_blockers(self.parent, city, self.data, True)
                       if b["code"] == "missing_finish_report"]
            self.assertEqual(missing, [field])
        for field in ("road_collision_faces", "ground_collision_faces"):
            data = copy.deepcopy(self.data)
            data[field][0][0][1] += .01
            self.assertIn("ground_finish_archive_required",
                          {b["code"] for b in assembly.parent_blockers(self.parent, self.city, data, True)})
        data = copy.deepcopy(self.data)
        a, b = data["bridge_rails"][0], data["bridge_rails"][-1]
        a["vertices"], b["vertices"] = b["vertices"], a["vertices"]
        with self.assertRaisesRegex(ValueError, "match their deck"):
            finish.inventory(self.parent, self.city, data)
        data = copy.deepcopy(self.data)
        data["bridge_rails"].reverse()
        self.assertEqual(finish.inventory(self.parent, self.city, data)["bridge_finish"],
                         finish.inventory(self.parent, self.city, self.data)["bridge_finish"])

    def reject(self, relative, change, code):
        path = asset_path(self.parent, relative)
        before = path.read_bytes()
        city = copy.deepcopy(self.city)
        try:
            doc = read_json(path)
            change(doc)
            write_json(path, doc)
            city["files"][relative] = digest(path)
            blockers = assembly.parent_blockers(self.parent, city, self.data, True)
            self.assertIn(code, {b["code"] for b in blockers}, blockers)
        finally:
            path.write_bytes(before)

    def test_rehashed_coping_changes_and_incomplete_batches_need_review(self):
        field = self.city["bridge_finish"]
        report = read_json(asset_path(self.parent, field))
        code = "bridge_finish_preservation_required"
        for edit in (
                lambda r: r.update(deferred_count=1, deferred=[{"source_feature_id": "unresolved"}]),
                lambda r: r.update(collision_changed=True),
                lambda r: r.update(triangles=r["triangles"]-1),
                lambda r: r["placements"][0].update(support_sha256=[]),
                lambda r: r["placements"][1].update(geometry=r["placements"][0]["geometry"]),
                lambda r: r["placements"].reverse(),
                lambda r: r["placements"].pop()):
            with self.subTest(change=edit):
                self.reject(field, edit, code)
        self.reject(report["placements"][0]["scene"], lambda doc: doc["nodes"][0].update(translation=[0, 1, 0]), code)
        self.reject(self.city["scene"], lambda doc: next(
            n for n in doc["nodes"] if n["name"] == city_bridge_finish.RAIL_NODE).update(name="hidden"), code)
        archived = next(name for name in self.city["files"] if name.endswith("/scenery_finish.json"))
        self.reject(archived, lambda doc: next(r for r in doc["coverage"] if
                    r["mesh"] == city_bridge_finish.COPING_NODE).update(texture="metal_painted"), code)
        self.reject(source_paths(self.city)[0], lambda doc: next(f["properties"] for f in doc["features"]
                    if f["properties"].get("bridge") == "yes").update(width="12"), code)
        city = copy.deepcopy(self.city)
        city["visual_layers"][0]["translation"][1] += .1
        self.assertIn(code, {b["code"] for b in assembly.parent_blockers(self.parent, city, self.data, True)})
        data = copy.deepcopy(self.data)
        data["bridge_rails"].pop()
        self.assertIn(code, {b["code"] for b in assembly.parent_blockers(self.parent, self.city, data, True)})

    def test_rehashed_coverage_and_material_changes_need_review(self):
        code = "ground_finish_archive_required"
        field = self.city["ground_finish"]
        for edit in (lambda r: r["changed_surfaces"].pop(),
                     lambda r: r["changed_surfaces"][0]["previous"].update(strength=.25),
                     lambda r: r["changed_surfaces"][0].update(scope="layer"),
                     lambda r: r["profile"].update(strength=.25),
                     lambda r: r.update(paving={}),
                     lambda r: r.update(changed_surfaces=[])):
            with self.subTest(change=edit):
                self.reject(field, edit, code)
        source = next(f for f in self.city["files"] if f.startswith("scenery_finish/"))
        self.reject(source, lambda d: d["assignments"].pop(), code)

        def retexture(doc, name):
            row = next(r for r in doc["assignments"] if r["mesh"] == name)
            row["selection"]["strength"] = .23
            row["definition_sha256"] = material_signature(row["selection"])

        self.reject(self.city["scenery_finish"], lambda d: retexture(d, "mapped_roads"), code)
        self.reject(self.city["scenery_finish"], lambda d: retexture(d, city_bridge_finish.COPING_NODE),
                    "bridge_finish_preservation_required")
        self.reject(self.city["scene"], lambda doc: next(
            m for m in doc["materials"] if m["name"] == "inferred_land").update(name="unknown"), code)

    def test_native_evidence_covers_all_changed_surfaces_and_coping(self):
        proof = finish.inventory(self.parent, self.city, self.data)
        expansion = dict(reviewed_preservation=dict(finish_contracts=proof))
        evidence = dict(bridge_finish={r["scene"]: r["native"] for r in proof["bridge_finish"]["bindings"]},
                        ground_finish=proof["ground_finish"]["native"])
        native.check_detail_layers(evidence, expansion)
        for key in evidence:
            changed = copy.deepcopy(evidence)
            changed[key].popitem()
            with self.assertRaisesRegex(ValueError, "native"):
                native.check_detail_layers(changed, expansion)
        changed = copy.deepcopy(evidence)
        next(iter(changed["bridge_finish"].values()))["selection"]["strength"] = .2
        with self.assertRaisesRegex(ValueError, "native bridge rail"):
            native.check_detail_layers(changed, expansion)
        changed = copy.deepcopy(evidence)
        changed["ground_finish"]["mapped_roads"]["material"] = "asphalt_fine"
        with self.assertRaisesRegex(ValueError, "native base ground"):
            native.check_detail_layers(changed, expansion)

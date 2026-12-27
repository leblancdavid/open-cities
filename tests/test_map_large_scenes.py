import base64
import copy
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tests import export_large_scene_fixture as fixture, test_map_expansion_acquisition as sources
from tests import test_map_native_validation as mocks
from tools import map_expansion_build as assembly, map_generator as generator
from tools import map_native_resources as resources, map_native_validation as native
from tools import map_reviewed_preservation as reviewed
from tools.city_package import asset_path, digest, validate
from tools.embedded_geometry import EmbeddedGeometry, PREFIX
from tools.reconstruct import read_json, write_json


class LargeSceneTests(unittest.TestCase):
    def setUp(self):
        self.case = sources.ExpansionAcquisitionTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.parent, self.folder = self.case.parent, self.case.folder
        fixture.decorate(self.parent, levels=2)
        self.city = validate(self.parent)
        self.enterContext(patch.object(resources, "MAX_RESOURCE_BYTES", 2_000_000))
        self.enterContext(patch.object(resources, "MAX_JSON_BYTES", 1_000_000))

    def test_active_repeated_and_archived_scenes_are_copied_and_measured_independently(self):
        before = generator.tree_hashes(self.parent.parent)
        city, records = resources.inspect_snapshot(self.parent)
        self.assertEqual(list(records), [fixture.ACTIVE, fixture.ARCHIVE])
        self.assertEqual([r["instances"] for r in records.values()], [2, 0])
        self.assertEqual([sum(r["meshes"].values()) for r in records.values()], [2880, 2880])
        self.assertEqual(reviewed.budget_blockers(self.parent, city), [])
        for path in (resources.copy_snapshot(self.parent, self.folder/"snapshot"),
                     generator.copy_package(self.parent, self.folder/"transfer")):
            self.assertEqual(generator.tree_hashes(path.parent), before)
        self.assertEqual(before, generator.tree_hashes(self.parent.parent))
        city["files"] = dict(reversed(city["files"].items()))
        city["visual_layers"].reverse()
        write_json(self.parent, city)
        self.assertEqual(records, resources.inspect_snapshot(self.parent)[1])
        self.assertEqual(reviewed.geometry_counts(self.parent, city)[:2], (17302, 5770))

    def test_independent_budgets_apply_before_decoding_or_launching_godot(self):
        limits = resources.large_policy()
        _, records = resources.inspect_snapshot(self.parent)
        decoded = sum(r["decoded_bytes"] for r in records.values())
        for field, maximum in (("maximum_decoded_bytes", decoded-1), ("maximum_scenes", 1),
                               ("maximum_scene_triangles", 2879), ("maximum_import_triangles", 5759),
                               ("maximum_instanced_triangles", 5759)):
            with self.subTest(field=field), patch.object(resources, "large_policy", return_value={
                    **limits, field: maximum}), patch.object(EmbeddedGeometry, "buffer") as decode, \
                    patch.object(native.subprocess, "run") as run:
                for inspect in (resources.inspect_package, generator.transfer_profile):
                    with self.assertRaisesRegex(ValueError, "budget"):
                        inspect(self.parent)
                with self.assertRaisesRegex(ValueError, "budget"):
                    native.verify(self.parent, self.parent, self.folder/"native")
                decode.assert_not_called()
                run.assert_not_called()
        with patch.object(reviewed, "policy", return_value=dict(
                reviewed.policy(), maximum_vertices=17301, maximum_triangles=5769)):
            issues = reviewed.budget_blockers(self.parent, self.city)
            self.assertEqual({row["code"] for row in issues},
                             {"reviewed_vertex_budget_exceeded", "reviewed_triangle_budget_exceeded"})
        size = sum(asset_path(self.parent, k).stat().st_size for k in self.city["files"])
        with patch.object(resources, "MAX_PACKAGE_BYTES", size):
            with self.assertRaisesRegex(ValueError, "budget"):
                generator.copy_package(self.parent, self.folder/"too_large")
            self.assertFalse((self.folder/"too_large").exists())
        # Recreate the pre-export package; the fixture is already an export.
        self.city["files"].pop("generator_validation.json")
        size -= (self.parent.parent/"generator_validation.json").stat().st_size
        write_json(self.parent, self.city)
        with patch.object(resources, "MAX_PACKAGE_BYTES", size+self.parent.stat().st_size):
            generator.transfer_profile(self.parent)
            with self.assertRaisesRegex(ValueError, "budget"):
                generator.copy_package(self.parent, self.folder/"over", receipt={"validation": "complete"})
            self.assertFalse((self.folder/"over").exists())

    def test_only_strict_batches_qualify_for_the_higher_per_scene_limit(self):
        limits = dict(reviewed.policy(), maximum_scene_bytes=resources.MAX_JSON_BYTES, maximum_scene_vertices=8639)
        data = read_json(asset_path(self.parent, self.city["map"]))
        with patch.object(reviewed, "policy", return_value=limits):
            result = reviewed.inventory(self.parent, self.city, data)
            self.assertEqual((result["vertices"], result["triangles"]), (17302, 5770))
            with patch.object(resources, "MAX_RESOURCE_BYTES", 3_000_000):
                issue, = reviewed.budget_blockers(self.parent, self.city)
                self.assertEqual(issue["oversized_scenes"], {fixture.ACTIVE: 8640})
                with self.assertRaisesRegex(ValueError, "vertex budget"):
                    reviewed.inventory(self.parent, self.city, data)

    def test_large_base_and_unrelated_files_remain_ordinary_resources(self):
        for key in ("scene", "map", "presentation", "attribution", "expansion"):
            write_json(self.parent, {**self.city, key: fixture.ARCHIVE})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "ordinary byte budget"):
                resources.inspect_package(self.parent)
        write_json(self.parent, dict(self.city, visual_layers=[{}]))
        with self.assertRaisesRegex(ValueError, "scene reference"):
            generator.transfer_profile(self.parent)
        other = self.parent.parent/"unrelated.txt"
        other.write_bytes(b"x"*2_000_001)
        self.city["files"][other.name] = digest(other)
        write_json(self.parent, self.city)
        for inspect in (resources.inspect_package, generator.transfer_profile):
            with self.assertRaisesRegex(ValueError, "ordinary byte budget"):
                inspect(self.parent)

    def test_rehashed_invalid_history_or_live_data_never_reaches_the_importer(self):
        path = asset_path(self.parent, fixture.ARCHIVE)
        original = read_json(path)
        for kind in ("overlap", "alias", "hint", "material", "extras", "external", "bounds", "indices",
                     "old_normal", "tail", "transform", "boolean_factor", "boolean_bound"):
            with self.subTest(kind=kind):
                doc = copy.deepcopy(original)
                if kind == "overlap":
                    doc["bufferViews"][1]["byteOffset"] = 0
                elif kind == "alias":
                    a, b = doc["meshes"]
                    b["primitives"][0] = dict(a["primitives"][0], material=1)
                elif kind == "hint":
                    for field in ("materials", "meshes", "nodes"):
                        doc[field][0]["name"] += "_colonly"
                elif kind == "material":
                    doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = 2
                elif kind == "boolean_factor":
                    doc["materials"][0]["pbrMetallicRoughness"]["roughnessFactor"] = True
                elif kind == "boolean_bound":
                    doc["accessors"][1]["max"][1] = True
                elif kind == "extras":
                    doc["nodes"][0]["extras"]["script"] = "unknown"
                elif kind == "external":
                    doc["images"] = [dict(uri="image.png")]
                elif kind == "bounds":
                    doc["accessors"][0]["max"][0] += .1
                elif kind == "transform":
                    doc["nodes"][0]["translation"] = [1, 2, 3]
                else:
                    entry = doc["buffers"][0 if kind == "old_normal" else -1]
                    raw = bytearray(base64.b64decode(entry["uri"][len(PREFIX):]))
                    if kind == "indices":
                        raw[-4:] = bytes(4)  # Valid index, wrong ownership.
                    elif kind == "old_normal":
                        offset = doc["bufferViews"][1]["byteOffset"]
                        raw[offset:offset+12] = bytes(12)
                    else:
                        raw += bytes(4)
                        entry["byteLength"] = len(raw)
                    entry["uri"] = PREFIX+base64.b64encode(raw).decode()
                write_json(path, doc)
                self.city["files"][fixture.ARCHIVE] = digest(path)
                write_json(self.parent, self.city)
                for inspect in (resources.inspect_package, generator.transfer_profile):
                    with self.assertRaises(ValueError):
                        inspect(self.parent)

    def test_interrupted_import_restores_private_snapshot_and_fails_closed(self):
        output = self.folder/"native"
        engine = self.folder/"godot.exe"
        engine.write_bytes(b"test")

        def interrupt(command, **kwargs):
            root = Path(kwargs["cwd"])/"cities/candidate"
            if (root/fixture.ACTIVE).exists():
                self.assertFalse((root/fixture.ARCHIVE).exists())
                raise subprocess.TimeoutExpired(command, 240)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(native.subprocess, "run", side_effect=interrupt), self.assertRaisesRegex(
                ValueError, "timed out: large_import_00"):
            native.verify(self.parent, engine, output)
        self.assertFalse(read_json(output/"verification.json")["passed"])
        self.assertFalse(list(output.glob("pending_*.gltf")))
        self.assertEqual(generator.tree_hashes(self.parent.parent),
                         generator.tree_hashes(output/"project/cities/candidate"))
        self.assertEqual(digest(output/"project/project.godot"), native.runtime_files(native.ROOT)["project.godot"])

    def test_nested_parent_contracts_are_reported_together_even_when_budgets_pass(self):
        city = self.city
        city["visual_overrides"][0].update(front_edge_world=[1, 0], collision_policy="legacy")
        city["iteration"] = city["detail_coverage"]
        city["presentation"] = "lighting.json"
        write_json(self.parent.parent/"lighting.json", dict(schema_version=1, lighting={}, environment={}))
        city["files"]["lighting.json"] = digest(self.parent.parent/"lighting.json")
        write_json(self.parent, city)
        issues = assembly.parent_blockers(self.parent, city, read_json(asset_path(self.parent, city["map"])), True)
        self.assertEqual({r["code"] for r in issues}, {"iteration_preservation_required",
                         "presentation_preservation_required", "override_preservation_required"})
        self.assertEqual(issues[-1]["fields"], ["collision_policy", "front_edge_world"])
        self.assertTrue(all(r["required_action"] for r in issues))


class LargeExpansionTests(unittest.TestCase):
    def test_serial_import_and_readback_required_for_both_snapshots_and_reordered_expansion(self):
        self.enterContext(patch.object(resources, "MAX_RESOURCE_BYTES", 8*1024**2))
        limits = dict(reviewed.policy(), maximum_scene_bytes=8*1024**2, maximum_scene_vertices=50000)
        self.enterContext(patch.object(reviewed, "policy", return_value=limits))
        case, cache = fixture.fixture(self, bounds=fixture.FIRST, decorate_parent=lambda p: fixture.decorate(p, 3))
        engine = case.folder/"godot.exe"
        engine.write_bytes(b"test")
        output = case.folder/"native"
        first = case.folder/"first"
        prior = assembly.build(case.parent, cache, first, preserve_reviewed=True)["reviewed_preservation"]
        self.assertEqual(prior["vertices"], 69142)
        self.assertEqual(prior["triangles"], 23050)
        self.assertEqual(prior["large_scenes"][fixture.ACTIVE]["instances"], 2)
        fixture.repeat_source(case)
        more = fixture.capture(case, first/"city.json", fixture.REPEAT, "more")
        repeated = assembly.build(first/"city.json", more, case.folder/"repeat", preserve_reviewed=True)
        self.assertEqual(prior, repeated["reviewed_preservation"])
        runner = mocks.NativeValidationTests()
        runner.candidate, runner.calls = first/"city.json", []
        imports = []

        def run(command, **kwargs):
            root = Path(kwargs["cwd"])
            if "--import" in command:
                imports.append(sum((root/"cities"/label/key).exists()
                                   for label in ("candidate", "parent") for key in (fixture.ARCHIVE, fixture.ACTIVE)))
            if "res://tests/godot_large_scene_import.gd" in command:
                path, *uris = command[command.index("--")+1:]
                report = {}
                for uri in uris:
                    file = root/uri.removeprefix("res://")
                    report[uri] = dict(sha256=digest(file), meshes=EmbeddedGeometry(file).batch_triangles())
                write_json(path, report)
                return subprocess.CompletedProcess(command, 0)
            return runner.run_engine(command, **kwargs)

        with patch.object(native.subprocess, "run", side_effect=run):
            original = native.verify(runner.candidate, engine, output, case.parent)
        self.assertEqual(imports, [0, 1, 2, 3, 4, 4])
        receipt = output/"verification.json"
        self.assertEqual(native.check(runner.candidate, engine, receipt, case.parent), original)
        readback = output/"large_scenes.json"
        saved = read_json(readback)
        views = read_json(output/"views.json")
        visuals = read_json(output/"inherited_visuals.json")
        self.assertEqual(len(saved), 4)
        for kind in ("import", "omit_archive", "rehash_count", "rehash_source", "omit_log", "instances",
                     "order", "exit", "camera", "missing_capture", "rehash_instances"):
            with self.subTest(kind=kind):
                altered, report = copy.deepcopy(original), copy.deepcopy(saved)
                captures = copy.deepcopy(views)
                inherited = copy.deepcopy(visuals)
                key = "cities/parent/"+fixture.ARCHIVE
                if kind == "import":
                    altered["checks"] = [c for c in altered["checks"] if c["check"] != "large_import_02"]
                elif kind == "order":
                    altered["checks"][1:3] = reversed(altered["checks"][1:3])
                elif kind == "exit":
                    altered["checks"][2]["exit_code"] = 1
                elif kind == "camera":
                    captures[2]["target"][0] += 1
                elif kind == "missing_capture":
                    del altered["artifacts"]["baseline/"+views[2]["name"]+".png"]
                elif kind == "rehash_instances":
                    inherited["reviewed_instances"] -= 1
                    altered["inherited_visuals"] = inherited
                elif kind == "omit_archive":
                    del report["res://"+key]
                elif kind == "rehash_count":
                    report["res://"+key]["meshes"]["Furniture_metal"] -= 1
                elif kind == "rehash_source":
                    report["res://"+key]["sha256"] = "0"*64
                elif kind == "omit_log":
                    del altered["artifacts"]["large_import_03.log"]
                else:
                    altered["large_scenes"][key]["instances"] = 1
                for name, data in ((readback.name, report), ("views.json", captures), ("inherited_visuals.json", inherited)):
                    write_json(output/name, data)
                    altered["artifacts"][name] = digest(output/name)
                write_json(receipt, altered)
                with self.assertRaises(ValueError):
                    native.check(runner.candidate, engine, receipt, case.parent)

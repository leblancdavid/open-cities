import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon, shape

from tests.test_map_sidewalk_preservation import fixture, capture, path_fixture, active
from tests import test_map_native_validation as native_fixtures
from tools import city_sidewalk_expansion as planner, sidewalk_expansion_publication as publication
from tools import city_terrain_sidewalks as sidewalks, map_native_validation as native
from tools import map_expansion_build as assembly
from tools.city_pipeline import copy_package
from tools.city_package import asset_path, digest, validate
from tools.map_generator import tree_hashes
from tools.reconstruct import read_json, write_json


class SeparatePathPublicationTests(unittest.TestCase):
    def test_plan_and_publication_qualify_several_added_paths_only_on_new_ground(self):
        case, cache = path_fixture(self, publication_paths=True, tile_limit=15)
        source_dir = case.folder/"expanded_paths"
        assembly.build(case.parent, cache, source_dir, preserve_reviewed=True)
        source = source_dir/"city.json"
        old_city = validate(source)
        original = active(source)
        plan_path = case.folder/"separate_path_plan.json"
        plan = planner.write_plan(case.parent, source, plan_path)
        self.assertEqual(plan["assessed_path_ids"], [f"osm/way/{i}" for i in (203, 204, 205, 206, 207)])
        protected = shape(plan["inherited_ground_exclusion"])
        self.assertGreater(len(plan["proposals"]), 1)
        for row in plan["proposals"]:
            self.assertFalse(protected.intersects(Polygon(row["footprint"])))
            self.assertNotIn("source_road_id", row)
        self.assertTrue({"osm/way/203", "osm/way/204"} <= {row["source_path_id"] for row in plan["proposals"]})
        for identity, reason in (("osm/way/205", "conflicts"), ("osm/way/206", "width required")):
            self.assertTrue(any(row.get("source_path_id") == identity and reason in row["reason"] for row in plan["skipped"]))
        self.assertEqual({(row["source_path_id"], row["budget"]) for row in plan["deferred"]},
                         {("osm/way/207", "maximum_tiles")})

        output = case.folder/"published_paths"
        report = publication.build(case.parent, source, plan_path, output)
        candidate = output/"city.json"
        city = validate(candidate)
        self.assertEqual(report["added_path_tiles"], len(plan["proposals"]))
        self.assertEqual(report["deferred"], plan["deferred"])
        self.assertEqual(report["placements"][:len(original["placements"])], original["placements"])
        self.assertEqual(old_city["visual_layers"], city["visual_layers"][:len(old_city["visual_layers"])])
        self.assertTrue(old_city["files"].items() <= city["files"].items())
        self.assertEqual(old_city["map"], city["map"])
        self.assertEqual(sidewalks.support_entries(candidate, city, road_only=True), [])
        native.preservation(case.parent, candidate)

        next_cache = capture(case, candidate, [-.0013, -.0009, .0022, .0018], "published_path_growth")
        expanded = case.folder/"published_paths_expanded"
        assembly.build(candidate, next_cache, expanded, preserve_reviewed=True)
        grown = expanded/"city.json"
        self.assertEqual(active(grown)["placements"], report["placements"])
        native.preservation(candidate, grown)

    def test_historical_road_only_publication_does_not_replay_unassessed_paths(self):
        case, cache = path_fixture(self, road_sides=True)
        source_dir = case.folder/"expanded_mixed"
        assembly.build(case.parent, cache, source_dir, preserve_reviewed=True)
        source = source_dir/"city.json"
        plan_path = case.folder/"historical_road_plan.json"
        output = case.folder/"historical_road_publication"
        original_proposals = planner.proposal_geometry

        def historical_proposals(*args, **kwargs):
            kwargs["report_deferrals"] = False
            return original_proposals(*args, **kwargs)

        with patch.object(planner, "added_paths", return_value={}), \
                patch.object(planner, "proposal_geometry", side_effect=historical_proposals):
            prior = planner.write_plan(case.parent, source, plan_path)
            self.assertNotIn("assessed_path_ids", prior)
            self.assertNotIn("deferred", prior)
            self.assertTrue(prior["proposals"])
            publication.build(case.parent, source, plan_path, output)
        self.assertIn("osm/way/203", planner.plan(case.parent, source)["assessed_path_ids"])
        native.preservation(case.parent, output/"city.json")


class SidewalkPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Build expensive immutable inputs once. Every tampering test clones
        # its own output; no mutable generated cache is shared between tests.
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case, cache = fixture(owner, pipeline=True)
        cls.parent = cls.case.parent
        cls.source = cls.case.folder / "expanded/city.json"
        assembly.build(cls.parent, cache, cls.source.parent, preserve_reviewed=True)
        cls.plan_path = cls.case.folder / "plan.json"
        cls.plan = planner.write_plan(cls.parent, cls.source, cls.plan_path)
        cls.output = cls.case.folder / "published"
        cls.before = tree_hashes(cls.parent.parent), tree_hashes(cls.source.parent)
        cls.report = publication.build(cls.parent, cls.source, cls.plan_path, cls.output)
        cls.candidate = cls.output / "city.json"

    def clone(self, suffix):
        return copy_package(self.candidate, self.case.folder / suffix)

    def test_complete_publication_retains_every_old_byte_row_descriptor_material_and_collision(self):
        old, city = validate(self.source), validate(self.candidate)
        previous = read_json(asset_path(self.source, old["terrain_sidewalks"]))
        report = read_json(asset_path(self.candidate, city["terrain_sidewalks"]))
        count = len(previous["placements"])
        self.assertGreater(report["added_tiles"], 0)
        self.assertEqual(report["added_tiles"], len(self.plan["proposals"]))
        self.assertEqual(report["placements"][:count], previous["placements"])
        self.assertEqual(report["profile"], previous["profile"])
        self.assertEqual(report["inferred_finish"], previous["inferred_finish"])
        self.assertEqual(city["visual_layers"][:len(old["visual_layers"])], old["visual_layers"])
        self.assertEqual(city["map"], old["map"])
        self.assertEqual(city["scene"], old["scene"])
        self.assertFalse(city["redistribution_approved"])
        for relative, value in old["files"].items():
            self.assertEqual(city["files"][relative], value)
            self.assertEqual(digest(asset_path(self.candidate, relative)), value)
        self.assertEqual(self.before, (tree_hashes(self.parent.parent), tree_hashes(self.source.parent)))
        self.assertEqual(len(sidewalks.support_entries(self.candidate, city)), len(report["placements"]))
        native.preservation(self.parent, self.candidate)

    def test_changed_rows_descriptors_geometry_materials_and_source_snapshot_fail(self):
        for field in ("old_row", "new_row", "descriptor", "geometry", "source", "materials", "rights", "contract"):
            with self.subTest(field=field):
                candidate = self.clone("tamper_"+field)
                city = validate(candidate)
                relative = city["terrain_sidewalks"]
                report_path = asset_path(candidate, relative)
                report = read_json(report_path)
                count = report["expansion_publication"]["retained_tiles"]
                if field in ("old_row", "new_row"):
                    report["placements"][0 if field == "old_row" else count]["source_distance_m"] += 1
                    write_json(report_path, report)
                    city["files"][relative] = digest(report_path)
                elif field == "descriptor":
                    city["visual_layers"][-1]["translation"][0] += .2
                elif field == "geometry":
                    row = report["placements"][-1]
                    path = asset_path(candidate, row["scene"])
                    gltf = read_json(path)
                    gltf["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][0] = .99
                    write_json(path, gltf)
                    row["scene_sha256"] = city["files"][row["scene"]] = digest(path)
                    write_json(report_path, report)
                    city["files"][relative] = digest(report_path)
                elif field == "source":
                    source = report["expansion_publication"]["source_city"]
                    path = asset_path(candidate, source)
                    baseline = read_json(path)
                    baseline["visual_layers"][0]["translation"][0] += .2
                    write_json(path, baseline)
                    city["files"][source] = digest(path)
                elif field == "materials":
                    path = asset_path(candidate, city["scenery_finish"])
                    finish = read_json(path)
                    finish["assignments"][0]["selection"]["strength"] += .01
                    write_json(path, finish)
                    city["files"][city["scenery_finish"]] = digest(path)
                elif field == "rights":
                    city["redistribution_approved"] = True
                else:
                    report["expansion_publication"] = None
                    write_json(report_path, report)
                    city["files"][relative] = digest(report_path)
                write_json(candidate, city)
                with self.assertRaises(ValueError):
                    native.preservation(self.parent, candidate)

    def test_extra_untracked_asset_or_layer_does_not_get_an_additive_waiver(self):
        for kind in ("asset", "layer"):
            candidate = self.clone("extra_"+kind)
            city = validate(candidate)
            if kind == "asset":
                path = candidate.parent / "untracked.json"
                write_json(path, {})
                city["files"][path.name] = digest(path)
            else:
                city["visual_layers"].append(copy.deepcopy(city["visual_layers"][-1]))
            write_json(candidate, city)
            with self.assertRaises(ValueError):
                native.preservation(self.parent, candidate)

    def test_stale_plan_and_repeated_publication_block_without_touching_source(self):
        path = self.case.folder / "changed_plan.json"
        plan = copy.deepcopy(self.plan)
        plan["proposals"][0]["source_distance_m"] += 1
        write_json(path, plan)
        output = self.case.folder / "blocked"
        with self.assertRaisesRegex(ValueError, "stale"):
            publication.build(self.parent, self.source, path, output)
        self.assertFalse(output.exists())
        with self.assertRaises(ValueError):
            planner.plan(self.parent, self.candidate)
        self.assertEqual(self.before, (tree_hashes(self.parent.parent), tree_hashes(self.source.parent)))

    def test_export_failure_leaves_no_partial_package_or_source_changes(self):
        output = self.case.folder / "failed_export"
        with patch.object(sidewalks, "write_tiles", side_effect=ValueError("synthetic exporter failure")):
            with self.assertRaisesRegex(ValueError, "exporter failure"):
                publication.build(self.parent, self.source, self.plan_path, output)
        self.assertFalse(output.exists())
        self.assertFalse(list(self.case.folder.glob(".sidewalk-publication-*")))
        self.assertEqual(self.before, (tree_hashes(self.parent.parent), tree_hashes(self.source.parent)))

    def test_unrelated_finish_roots_do_not_enter_the_publisher(self):
        baseline = validate(self.source)
        for field in ("iteration", "lamp_props"):
            with self.subTest(field=field):
                changed = dict(baseline, **{field: baseline["terrain_sidewalks"]})
                with self.assertRaisesRegex(ValueError, "root contracts"):
                    publication.geometry(self.parent, self.source, changed)

    def test_future_expansion_keeps_all_published_rows_and_original_producer_bindings(self):
        self.case.raw["elements"].reverse()
        cache = capture(self.case, self.candidate, [-.0013, -.0009, .0022, .0018], "published_second")
        output = self.case.folder / "next_expansion"
        assembly.build(self.candidate, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        city = validate(candidate)
        current = read_json(asset_path(candidate, city["terrain_sidewalks"]))
        self.assertEqual(current["placements"], self.report["placements"])
        self.assertEqual(city["visual_layers"], validate(self.candidate)["visual_layers"])
        self.assertNotIn("expansion_publication", current)
        self.assertEqual(len(sidewalks.support_entries(candidate, city)), len(self.report["placements"]))
        native.preservation(self.candidate, candidate)

    def test_native_additive_evidence_and_new_tile_cameras_are_mandatory(self):
        runner = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        runner.candidate = self.candidate
        output = self.case.folder / "native_good"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(self.candidate, runner.engine, output, self.parent)
        self.assertEqual(receipt["inherited_visuals"]["added_reviewed_instances"], self.report["added_tiles"])
        self.assertTrue(any("new_sidewalk" in view["name"] for view in read_json(output / "views.json")))
        native.check(self.candidate, runner.engine, output / "verification.json", self.parent)
        changed = copy.deepcopy(receipt)
        changed["inherited_visuals"].pop("added_reviewed_instances")
        write_json(output / "verification.json", changed)
        with self.assertRaisesRegex(ValueError, "additive"):
            native.check(self.candidate, runner.engine, output / "verification.json", self.parent)
        write_json(output / "verification.json", receipt)

        def omit_additions(command, **kwargs):
            result = runner.run_engine(command, **kwargs)
            if "res://tests/godot_generator_preservation.gd" in command:
                args = command[command.index("--")+1:]
                path = Path(args[2])
                report = read_json(path)
                report.pop("added_reviewed_instances", None)
                write_json(path, report)
            return result
        output = self.case.folder / "native_missing"
        with patch.object(native.subprocess, "run", side_effect=omit_additions):
            with self.assertRaisesRegex(ValueError, "preservation evidence"):
                native.verify(self.candidate, runner.engine, output, self.parent)


class EmptySidewalkPublicationTests(unittest.TestCase):
    def test_empty_assessment_preserves_state_without_phantom_tiles_or_additive_waiver(self):
        case, cache = fixture(self, with_tiles=False)
        output = case.folder / "expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        source = output / "city.json"
        plan = case.folder / "empty_plan.json"
        planner.write_plan(case.parent, source, plan)
        output = case.folder / "empty_published"
        report = publication.build(case.parent, source, plan, output)
        candidate = output / "city.json"
        city = validate(candidate)
        self.assertEqual(report["placements"], [])
        self.assertEqual(report["added_tiles"], 0)
        self.assertEqual(city.get("visual_layers", []), validate(source).get("visual_layers", []))
        self.assertEqual(sidewalks.support_entries(candidate, city), [])
        native.preservation(case.parent, candidate)


if __name__ == "__main__":
    unittest.main()

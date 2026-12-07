from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from tests import test_map_native_validation as native_fixtures
from tests.test_map_sidewalk_preservation import fixture
from tools import city_iterate, city_pipeline, city_sidewalk_expansion as planner
from tools import map_expansion_build as assembly, map_native_validation as native
from tools import sidewalk_publication_iteration as iteration
from tools.city_package import asset_path, digest, select, selected_manifest, validate
from tools.map_generator import tree_hashes
from tools.reconstruct import ROOT, read_json, write_json


def project_fixture(owner, root):
    case, cache = fixture(owner, pipeline=True)
    assembly.build(case.parent, cache, case.folder / "expanded", preserve_reviewed=True)
    parent = city_pipeline.copy_package(case.parent, root / "cities/parent")
    source = city_pipeline.copy_package(case.folder / "expanded/city.json", root / "cities/source")
    # Private complete runtime/verifier snapshot; tests never touch real selection.
    for relative in set(native.runtime_files(ROOT)) | set(native.VERIFIER_FILES) | {"config/mapillary.json"}:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    select(source, root)
    plan_path = root / "work/plan.json"
    planner.write_plan(parent, source, plan_path)
    return case, parent, source, plan_path


class PublicationIterationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name) / "project"
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case, cls.parent, cls.source, cls.plan_path = project_fixture(owner, cls.root)
        cls.before = tree_hashes(cls.source.parent)
        cls.output = cls.root / "cities/candidate"
        with patch.object(city_pipeline, "build") as unrelated:
            cls.build_record = city_iterate.build(cls.output, root=cls.root, publish_expansion_sidewalks=True,
                expansion_parent=cls.parent, sidewalk_plan=cls.plan_path)
        unrelated.assert_not_called()
        cls.candidate = cls.output / "city.json"
        runner = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.setUp()
        cls.addClassCleanup(runner.doCleanups)
        runner.candidate = cls.candidate
        cls.runner = runner
        cls.review = cls.root / "work/review"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            cls.receipt = city_iterate.verification(cls.candidate, runner.engine, cls.review, cls.root)

    def setUp(self):
        select(self.source, self.root)

    def review_copy(self, name):
        path = self.root / ("work/"+name)
        shutil.copytree(self.review, path, ignore=shutil.ignore_patterns("project"))
        return path / "verification.json"

    def test_scoped_build_preserves_selected_expansion_and_complete_native_checks(self):
        self.assertTrue(self.build_record["enabled"]["publish_expansion_sidewalks"])
        self.assertEqual(selected_manifest(self.root), self.source)
        self.assertEqual(tree_hashes(self.source.parent), self.before)
        city = validate(self.candidate)
        old = validate(self.source)
        for relative, value in old["files"].items():
            self.assertEqual(city["files"][relative], value)
        self.assertEqual(city["map"], old["map"])
        self.assertEqual(city["scene"], old["scene"])
        self.assertTrue(self.receipt["passed"])
        self.assertTrue({"terrain_sidewalks", "inherited_visuals", "seam_drive",
            "selected_baseline", "expansion_sidewalk_publication"} <=
            {row["check"] for row in self.receipt["checks"]})
        iteration.check(self.candidate, self.review / "verification.json", self.root)
        native.preservation(self.parent, self.candidate)  # Bound metadata is the only extra asset waiver.

    def test_missing_changed_native_receipt_or_capture_blocks_promotion(self):
        for kind in ("gate", "native", "capture", "parent"):
            with self.subTest(kind=kind):
                path = self.review_copy("bad_"+kind)
                receipt = read_json(path)
                if kind == "gate":
                    receipt["checks"] = [r for r in receipt["checks"] if r["check"] != "selected_baseline"]
                    write_json(path, receipt)
                elif kind == "native":
                    receipt["native_receipt_sha256"] = "0"*64
                    write_json(path, receipt)
                elif kind == "capture":
                    image = next((path.parent / "selected_baseline").glob("*.png"))
                    image.write_bytes(b"tampered")
                else:
                    receipt["candidate_sha256"] = "0"*64
                    write_json(path, receipt)
                with self.assertRaises(ValueError):
                    city_iterate.promote(self.candidate, path, True, self.root)
                self.assertEqual(selected_manifest(self.root), self.source)

    def test_explicit_review_and_unchanged_selection_are_required_before_switch(self):
        path = self.review_copy("promote")
        with self.assertRaises(ValueError):
            city_iterate.promote(self.candidate, path, False, self.root)
        newer = city_pipeline.copy_package(self.source, self.root / "cities/newer")
        select(newer, self.root)
        with self.assertRaisesRegex(ValueError, "Selection changed"):
            city_iterate.promote(self.candidate, path, True, self.root)
        select(self.source, self.root)
        city_iterate.promote(self.candidate, path, True, self.root)
        self.assertEqual(selected_manifest(self.root), self.candidate)

    def test_mixed_modes_and_missing_inputs_fail_before_build(self):
        for options in (dict(terrain_sidewalks=True), dict(street_props=True), dict(urban=True),
                        dict(extend_street_props=True), dict(tree_scale=True)):
            with self.subTest(options=options):
                with self.assertRaisesRegex(ValueError, "separately"):
                    city_iterate.build(self.root / "cities/not_built", root=self.root,
                        publish_expansion_sidewalks=True, expansion_parent=self.parent,
                        sidewalk_plan=self.plan_path, **options)
        with self.assertRaisesRegex(ValueError, "requires"):
            city_iterate.build(self.root / "cities/not_built", root=self.root, publish_expansion_sidewalks=True)
        self.assertFalse((self.root / "cities/not_built").exists())

    def test_unbound_or_altered_iteration_metadata_is_not_a_general_waiver(self):
        for stage, value in (("street_props", True), ("lane_markings", "mapped")):
            with self.subTest(stage=stage):
                candidate = city_pipeline.copy_package(self.candidate, self.root / ("cities/bad_"+stage))
                city = validate(candidate)
                relative = city["iteration"]
                path = asset_path(candidate, relative)
                run = read_json(path)
                run["enabled"][stage] = value
                write_json(path, run)
                city["files"][relative] = digest(path)
                write_json(candidate, city)
                with self.assertRaisesRegex(ValueError, "iteration metadata"):
                    native.preservation(self.parent, candidate)


if __name__ == "__main__":
    unittest.main()

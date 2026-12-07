from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.city_iterate import (build, framework_state, inspection_plan_from_captures, plan, promote,
                                publish_at_selected_path, runtime_state)
from tools.city_package import digest, select, selected_manifest, validate
from tools.city_pipeline import copy_package
from tools.reconstruct import ROOT, read_json, write_json


class IterationTests(unittest.TestCase):
    def test_inspection_plan_appends_named_cameras_without_changing_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"config").mkdir()
            shutil.copyfile(ROOT/"config/mapillary.json", root/"config/mapillary.json")
            source = copy_package(ROOT/"examples/demo_city/city.json", root/"cities/source")
            select(source, root)
            before = validate(source)
            view = dict(name="Example plaza", position=[10, 2, 5], target=[12, 0, 8], fov=55)
            request = root/"inspection.json"
            output = root/"cities/candidate"
            write_json(request, dict(schema_version=1, source_city_sha256="stale", views=[view]))
            with self.assertRaisesRegex(ValueError, "pinned"):
                build(output, root=root, inspection_plan=request)
            write_json(request, dict(schema_version=1, source_city_sha256=digest(source),
                                     views=[dict(view, target=view["position"])]))
            with self.assertRaisesRegex(ValueError, "inspection view"):
                build(output, root=root, inspection_plan=request)
            self.assertFalse(output.exists())
            captures = root/"views.json"
            capture = dict(view, name="crossing_00")
            write_json(captures, [dict(capture, name="overview"), capture])
            with self.assertRaisesRegex(ValueError, "Expected one"):
                inspection_plan_from_captures(source, captures, [("missing", view["name"])])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                inspection_plan_from_captures(source, captures, [("crossing_00", view["name"]),
                                                               ("overview", view["name"])])
            write_json(request, inspection_plan_from_captures(source, captures, [("crossing_00", view["name"])]))
            build(output, root=root, inspection_plan=request)
            after = validate(output/"city.json")
            self.assertEqual(after["inspection_views"], [view])
            self.assertEqual(after["map"], before["map"])
            self.assertTrue(before["files"].items() <= after["files"].items())
            self.assertEqual(selected_manifest(root), source)

    def test_framework_fingerprints_use_content(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tools").mkdir()
            path = root / "tools/example.py"
            path.write_text("one")
            first = framework_state(root)
            path.write_text("two")
            self.assertNotEqual(first[0], framework_state(root)[0])
            self.assertEqual(list(first[1]), ["tools/example.py"])

    def test_plan_keeps_imagery_unknown(self):
        result = plan(ROOT / "examples/demo_city/city.json")
        self.assertFalse(result["network_used"])
        self.assertTrue(result["initial_framework_inventory"])
        self.assertTrue(all(r["imagery"] == "not_visually_reviewed" for r in result["review_queue"]))

    def test_promotion_requires_review_verification_and_unchanged_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT / "examples/demo_city/city.json", root / "cities/source")
            select(source, root)
            candidate = copy_package(source, root / "cities/candidate")
            c = read_json(candidate)
            run = dict(source_selection="res://cities/source/city.json", source_city_sha256=digest(source))
            relative = "iteration/report.json"
            write_json(candidate.parent / relative, run)
            c["files"][relative] = digest(candidate.parent / relative)
            c["iteration"] = relative
            write_json(candidate, c)
            receipt = dict(kind="CITY_ITERATION_VERIFICATION", candidate_sha256=digest(candidate),
                           source_city_sha256=digest(source), framework_sha256=framework_state(root)[0],
                           runtime_sha256=runtime_state(root),
                           passed=True, checks=[dict(check=k, passed=True) for k in ("import", "drive", "baseline", "candidate")])
            receipt_path = root / "work/verification.json"
            write_json(receipt_path, receipt)
            with self.assertRaises(ValueError):
                promote(candidate, receipt_path, root=root)
            other = copy_package(source, root / "cities/newer")
            select(other, root)
            with self.assertRaises(ValueError):
                promote(candidate, receipt_path, True, root)
            select(source, root)
            receipt["candidate_sha256"] = "stale"
            write_json(receipt_path, receipt)
            with self.assertRaises(ValueError):
                promote(candidate, receipt_path, True, root)
            receipt["candidate_sha256"] = digest(candidate)
            write_json(receipt_path, receipt)
            (root / "game").mkdir()
            (root / "game/example.gd").write_text("changed runtime")
            with self.assertRaises(ValueError):
                promote(candidate, receipt_path, True, root)
            receipt["runtime_sha256"] = runtime_state(root)
            write_json(receipt_path, receipt)
            promote(candidate, receipt_path, True, root)
            self.assertEqual(read_json(root / "city.local.json")["city"], "res://cities/candidate/city.json")
            self.assertEqual(read_json(receipt_path)["visual_review"], "explicitly_reviewed")

    def test_tree_mode_requires_its_own_native_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT/"examples/demo_city/city.json", root/"cities/source")
            select(source, root)
            candidate = copy_package(source, root/"cities/candidate")
            c = read_json(candidate)
            run = dict(source_selection="res://cities/source/city.json", source_city_sha256=digest(source),
                       enabled=dict(tree_scale=True))
            write_json(candidate.parent/"iteration/report.json", run)
            c["files"]["iteration/report.json"] = digest(candidate.parent/"iteration/report.json")
            c["iteration"] = "iteration/report.json"
            write_json(candidate, c)
            receipt = dict(kind="CITY_ITERATION_VERIFICATION", candidate_sha256=digest(candidate),
                source_city_sha256=digest(source), framework_sha256=framework_state(root)[0], passed=True,
                runtime_sha256=runtime_state(root),
                checks=[dict(check=k, passed=True) for k in ("import", "drive", "baseline", "candidate")])
            path = root/"work/receipt.json"
            write_json(path, receipt)
            with self.assertRaisesRegex(ValueError, "double-width tree"):
                promote(candidate, path, True, root)

    def test_stable_path_publishes_only_after_import_and_can_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT / "examples/demo_city/city.json", root / "cities/source")
            select(source, root)
            candidate = copy_package(source, root / "cities/review")
            city = validate(candidate)
            relative = "iteration/review.json"
            write_json(candidate.parent / relative, {"test": "additive"})
            city["files"][relative] = digest(candidate.parent / relative)
            city["iteration"] = relative
            write_json(candidate, city)
            receipt = dict(source_city_sha256=digest(source), candidate_sha256=digest(candidate),
                           runtime_sha256=runtime_state(root))
            with patch("tools.city_iterate.subprocess.run") as run:
                run.return_value.returncode = 1
                run.return_value.stdout = run.return_value.stderr = ""
                with self.assertRaisesRegex(ValueError, "Import at the selected path failed"):
                    publish_at_selected_path(source, candidate, city, receipt, "godot", root)
                self.assertEqual(digest(source), receipt["source_city_sha256"])
                run.return_value.returncode = 0
                publish_at_selected_path(source, candidate, city, receipt, "godot", root)
            self.assertEqual(selected_manifest(root), source)
            self.assertEqual(validate(source), city)

    def test_fixture_batch_requires_native_support_and_preservation_before_promotion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = copy_package(ROOT / "examples/demo_city/city.json", root / "cities/source")
            select(source, root)
            candidate = copy_package(source, root / "cities/candidate")
            city = read_json(candidate)
            run = dict(source_selection="res://cities/source/city.json", source_city_sha256=digest(source),
                       enabled=dict(scenery_batch=True, lamp_props=True))
            write_json(candidate.parent / "iteration/report.json", run)
            write_json(candidate.parent / "fixture_report.json", dict(placements=[]))
            for relative in ("iteration/report.json", "fixture_report.json"):
                city["files"][relative] = digest(candidate.parent / relative)
            city.update(iteration="iteration/report.json", lamp_props="fixture_report.json")
            write_json(candidate, city)
            receipt = dict(kind="CITY_ITERATION_VERIFICATION", candidate_sha256=digest(candidate),
                           source_city_sha256=digest(source), runtime_sha256=runtime_state(root), passed=True,
                           checks=[dict(check=name, passed=True) for name in ("import", "drive", "baseline", "candidate")])
            path = root / "work/receipt.json"
            write_json(path, receipt)
            with self.assertRaisesRegex(ValueError, "fixture support"):
                promote(candidate, path, True, root)
            receipt["checks"].append(dict(check="fixture_support", passed=True))
            write_json(path, receipt)
            with self.assertRaisesRegex(ValueError, "inherited fixture preservation"):
                promote(candidate, path, True, root)
            self.assertEqual(read_json(root / "city.local.json")["city"], "res://cities/source/city.json")


if __name__ == "__main__":
    unittest.main()

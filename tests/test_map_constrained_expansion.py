import copy
import unittest
from unittest.mock import patch

from tools import map_acquisition as acquisition, map_expansion_build as assembly
from tools import map_generator as generator, map_native_validation as native
from tools.map_constrained_preservation import check_bridge_drive
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tests import test_map_expansion_acquisition as fixtures

BOUNDS = [-.0012, -.0008, .0016, .0015]


def support_report(identity):
    return dict(bridge_id=identity, shape_issues=[], misses=[], ray_count=369, maximum_height_error_m=.4)


def fixture(owner, *, double=False, boundary=False, angled_approach=False):
    raw = copy.deepcopy(fixtures.RAW)

    def road(identity, points, **tags):
        return dict(type="way", id=identity, tags=dict(highway="residential", width="7", **tags),
                    geometry=[dict(lon=x, lat=y) for x, y in points])

    raw["elements"].extend([
        road(103, [(-.00055, .0005), (.00055, .0005)]),
        road(104, [(-.00055, -.00055), (.00055, -.00055)]),
        road(200, [(-.0001, -.0004), (-.0001, -.00025)]),
        road(201, [(-.0001, -.00025), (-.0001, -.00015)], bridge="yes", layer="1"),
        road(202, [(-.0001, -.00015), (-.0001, 0)]),
        dict(type="way", id=203, tags=dict(natural="water", water="pond"), geometry=[
            dict(lon=x, lat=y) for x, y in [(-.00023, -.00023), (.00003, -.00023),
                (.00003, -.00017), (-.00023, -.00017), (-.00023, -.00023)]])])
    if double:
        for identity, source_id in ((210, 200), (211, 201), (212, 202), (213, 203)):
            row = copy.deepcopy(next(row for row in raw["elements"] if row["id"] == source_id))
            row["id"] = identity
            for point in row["geometry"]:
                point["lon"] += .00034
            raw["elements"].append(row)
    if angled_approach:
        # Only one deck meets a bent approach. The uncovered wedge must fail native support.
        next(row for row in raw["elements"] if row["id"] == 200)["geometry"][0]["lon"] = -.00005
    if boundary:
        raw["elements"] = [row for row in raw["elements"] if row["id"] != 104]
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(fixtures, "RAW", raw):
        case.setUp()
    # Keep constrained sources complete; extend only the distant northern road.
    case.raw["elements"] = copy.deepcopy(raw["elements"])
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = BOUNDS[0], BOUNDS[2]
    return case


def capture(case, parent, bounds=BOUNDS, name="capture"):
    with patch.object(acquisition, "download_bbox", side_effect=case.download), \
            patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
        generator.acquire_expansion(parent, bounds, case.folder/name, allow_download=True)
    return generator.export(case.folder/name, case.folder/(name+"_cache"))


class ConstrainedExpansionTests(unittest.TestCase):
    def test_native_receipts_require_complete_bridge_and_inherited_render_evidence(self):
        from tests.test_map_native_validation import NativeValidationTests

        case = fixture(self, double=True)
        cache = capture(case, case.parent)
        output = case.folder/"expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city = validate(path)
        data = read_json(asset_path(path, city["map"]))
        engine = case.folder/"mock_godot.exe"
        engine.write_bytes(b"synthetic engine")
        runner = NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.calls, runner.candidate = [], path

        def run(command, **kwargs):
            if "res://tests/godot_constrained_preservation.gd" in command:
                import math
                import subprocess
                report = dict(kind="INHERITED_CONSTRAINED_BRIDGE_DRIVE", passed=True, failures=[],
                              bridge_count=2, cases=[], support=[], deferred_bridge_ids=[])
                for road in data["roads"]:
                    if road.get("is_bridge"):
                        report["support"].append(support_report(road["id"]))
                        a, b = road["centerline"][0], road["centerline"][-1]
                        for reverse in (False, True):
                            report["cases"].append(dict(bridge_id=road["id"], reverse=reverse, passed=True,
                                driven_m=math.hypot(b[0]-a[0], b[2]-a[2])+6, maximum_lateral_error_m=0,
                                airborne_frames=0, off_road_frames=0, contacts=False, resets=0))
                write_json(case.folder/"native/inherited_bridge_drive.json", report)
                return subprocess.CompletedProcess(command, 0)
            return runner.run_engine(command, **kwargs)

        review = case.folder/"native"
        with patch.object(native.subprocess, "run", side_effect=run):
            receipt = native.verify(path, engine, review, parent=case.parent)
        receipt_path = review/"verification.json"
        self.assertEqual(native.check(path, engine, receipt_path, parent=case.parent), receipt)
        for missing in ("inherited_visuals", "inherited_bridge_drive"):
            changed = copy.deepcopy(receipt)
            changed["checks"] = [row for row in changed["checks"] if row["check"] != missing]
            write_json(receipt_path, changed)
            with self.assertRaisesRegex(ValueError, "verification"):
                native.check(path, engine, receipt_path, parent=case.parent)
        for change in ("cases", "support", "miss", "order", "receipt_only"):
            changed = copy.deepcopy(receipt)
            report = changed["inherited_bridge_drive"]
            if change == "miss":
                report["support"][0]["misses"].append(dict(index=4, reason="no_hit"))
            elif change == "order":
                report["support"].reverse()
            elif change == "receipt_only":
                report["support"][0]["ray_count"] = 369.0
            else:
                report[change][-1] = copy.deepcopy(report[change][0])
            write_json(review/"inherited_bridge_drive.json",
                       receipt["inherited_bridge_drive"] if change == "receipt_only" else report)
            changed["artifacts"]["inherited_bridge_drive.json"] = digest(review/"inherited_bridge_drive.json")
            write_json(receipt_path, changed)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "bridge drive"):
                native.check(path, engine, receipt_path, parent=case.parent)

    def test_boundary_support_is_an_actionable_blocker_not_a_waiver(self):
        case = fixture(self, boundary=True)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        blockers = assembly.parent_blockers(case.parent, city, data, preserve_reviewed=True)
        self.assertTrue(any(row["code"] == "constrained_terrain_adapter_required" and
                            "boundary" in row["reason"] and row["required_action"] for row in blockers))

    def test_coordinator_resume_export_preserve_the_bound_batch_inventory(self):
        case = fixture(self, double=True)
        job = case.folder/"coordinator"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            result = generator.expand(case.parent, BOUNDS, job, allow_download=True, preserve_reviewed=True)
        self.assertEqual(result["status"], "candidate_ready")
        path = generator.export(job, case.folder/"exported")
        before = generator.tree_hashes(path.parent)
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            generator.resume(job)
        self.assertEqual(before, generator.tree_hashes(path.parent))
        native.preservation(case.parent, path)

    def test_batch_and_repeated_expansion_preserve_two_bridges_and_water_bodies(self):
        case = fixture(self, double=True)
        cache = capture(case, case.parent)
        first = case.folder/"first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        path = first/"city.json"
        city = validate(path)
        data = read_json(asset_path(path, city["map"]))
        self.assertEqual(len(data["water"]["source_feature_ids"]), 2)
        self.assertEqual(sum(bool(row.get("is_bridge")) for row in data["roads"]), 2)
        native.preservation(case.parent, path)
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, path, bounds, name="second_capture")
        second = case.folder/"second"
        assembly.build(path, cache, second, preserve_reviewed=True)
        native.preservation(path, second/"city.json")

    def test_land_only_expansion_retains_water_bridge_approaches_and_support(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder/"expanded"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertIn("constrained_preservation", report)
        self.assertGreater(report["counts"]["added_ground_faces"], 0)
        self.assertGreater(report["counts"]["added_road_records"], 0)
        city = validate(output/"city.json")
        old_city = validate(case.parent)
        a = read_json(asset_path(case.parent, old_city["map"]))
        b = read_json(asset_path(output/"city.json", city["map"]))
        for key in ("water", "bridge_collision_faces", "bridge_rails", "bridge_assumptions"):
            self.assertEqual(a[key], b[key])
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        native.preservation(case.parent, output/"city.json")

    def test_changed_bridge_or_water_and_new_constraints_are_refused(self):
        for mode in ("bridge", "water", "new"):
            with self.subTest(mode=mode):
                case = fixture(self)
                if mode == "bridge":
                    next(row for row in case.raw["elements"] if row["id"] == 201)["tags"]["width"] = "8"
                elif mode == "water":
                    next(row for row in case.raw["elements"] if row["id"] == 203)["geometry"][1]["lon"] += .00001
                else:
                    water = copy.deepcopy(next(row for row in case.raw["elements"] if row["id"] == 203))
                    water["id"] = 204
                    for p in water["geometry"]:
                        p["lon"] += .001
                    case.raw["elements"].append(water)
                cache = capture(case, case.parent)
                with self.assertRaises(ValueError):
                    assembly.build(case.parent, cache, case.folder/"bad", preserve_reviewed=True)
                self.assertFalse((case.folder/"bad").exists())

    def test_requires_explicit_reviewed_mode(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        with self.assertRaisesRegex(ValueError, "dedicated adapter"):
            assembly.build(case.parent, cache, case.folder/"unreviewed")

    def test_native_rejects_rehashed_collision_water_support_and_missing_inventory(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        output = case.folder/"expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city = validate(path)
        map_path, report_path = output/city["map"], output/city["expansion"]
        originals = {p: p.read_bytes() for p in (path, map_path, report_path)}
        for mode in ("collision", "water", "support", "inventory"):
            with self.subTest(mode=mode):
                try:
                    changed = copy.deepcopy(city)
                    data = read_json(map_path)
                    if mode == "collision":
                        data["bridge_collision_faces"][0][0][1] += .1
                    elif mode == "water":
                        data["water"]["reset_y"] -= 1
                    elif mode == "support":
                        data["terrain"]["support_grid"]["heights_m"][20][20] += 1
                    else:
                        report = read_json(report_path)
                        report.pop("constrained_preservation")
                        write_json(report_path, report)
                    write_json(map_path, data)
                    for relative in (city["map"], city["expansion"]):
                        changed["files"][relative] = digest(output/relative)
                    write_json(path, changed)
                    with self.assertRaises(ValueError):
                        native.preservation(case.parent, path)
                finally:
                    for p, content in originals.items():
                        p.write_bytes(content)


class BridgeDriveEvidenceTests(unittest.TestCase):
    def test_each_bridge_direction_requires_successful_finite_full_distance_metrics(self):
        data = dict(roads=[dict(id="bridge/a", is_bridge=True, centerline=[[0, 1, 0], [10, 1, 0]])])
        baseline = dict(kind="INHERITED_CONSTRAINED_BRIDGE_DRIVE", passed=True, failures=[], bridge_count=1,
                        support=[support_report("bridge/a")], deferred_bridge_ids=[],
                        cases=[dict(bridge_id="bridge/a", reverse=reverse, passed=True, driven_m=16,
                                    maximum_lateral_error_m=0, airborne_frames=0, off_road_frames=0,
                                    contacts=False, resets=0) for reverse in (False, True)])
        self.assertEqual(check_bridge_drive(baseline, data), baseline)
        for report, inherited in ((None, data), (baseline, dict(roads=data["roads"]*2)),
                                  (dict(baseline, cases=[None, None]), data)):
            with self.assertRaises(ValueError):
                check_bridge_drive(report, inherited)
        for field, value in (("bridge_count", True), ("deferred_bridge_ids", ["bridge/b"]), ("support", []),
                             ("support", None), ("ray_count", 368), ("ray_count", 369.0),
                             ("bridge_id", "bridge/b"), ("shape_issues", ["too short"]),
                             ("misses", [dict(index=20, reason="height")]), ("maximum_height_error_m", .901),
                             ("maximum_height_error_m", -1), ("maximum_height_error_m", float("nan")),
                             ("maximum_height_error_m", False)):
            report = copy.deepcopy(baseline)
            target = report if field in report else report["support"][0]
            target[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                check_bridge_drive(report, data)
        for mode in ("missing", "duplicate", "short", "airborne", "nan", "wrong_id"):
            with self.subTest(mode=mode):
                report = copy.deepcopy(baseline)
                if mode == "missing":
                    report["cases"].pop()
                elif mode == "duplicate":
                    report["cases"][1]["reverse"] = False
                else:
                    key, value = {"short": ("driven_m", 15), "airborne": ("airborne_frames", 1),
                                  "nan": ("maximum_lateral_error_m", float("nan")),
                                  "wrong_id": ("bridge_id", "other")}[mode]
                    report["cases"][0][key] = value
                with self.assertRaises(ValueError):
                    check_bridge_drive(report, data)


if __name__ == "__main__":
    unittest.main()

import copy
from pathlib import Path
import tempfile
import unittest

from tests.test_map_drive_routes import fixture
from tools import map_drive_routes as routes, map_native_validation as native
from tools.reconstruct import read_json, write_json


def two_sides():
    parent, candidate = fixture()
    candidate["ground"] = dict(center=[0, 0, 0], size=[220, .2, 40])
    candidate["roads"].append(dict(id="fixture/west", source_feature_id="fixture/source",
                                   centerline=[[-40, 0, 0], [-100, 0, 0]], width_m=6, properties={}))
    return routes.seam_routes(parent, candidate)


class SeamCoverageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.plan = two_sides()
        self.calls = []

    def engine(self, label, arguments):
        self.calls.append(label)
        plan = read_json(Path(arguments[-1]))
        self.assertEqual(len(plan["coverage_groups"]), 1)
        self.assertTrue(all(row["boundary"] == plan["coverage_groups"][0]["boundary"]
                            for row in plan["candidates"]))
        route = plan["candidates"][0]
        report = dict(kind="MAP_GENERATOR_NATIVE_DRIVE", passed=True, status="passed",
                      route_id=route["id"], cases=[
                          dict(reverse=reverse, passed=True, driven_m=route["length_m"],
                               road_join_crossed=True, terrain_seam_crossed=True, airborne_frames=0,
                               off_road_frames=0, contacts=False, resets=0, maximum_lateral_error_m=0)
                          for reverse in (False, True)])
        write_json(Path(arguments[-2]), report)

    def test_every_planned_side_is_driven_both_ways_and_reported(self):
        summary = native.drive_seam_groups(self.plan, self.output, "res://fixture/city.json", self.engine)
        self.assertTrue(native.valid_seam_coverage(self.plan, summary))
        self.assertEqual(self.calls, ["seam_drive", "seam_drive_west"])
        self.assertEqual(len(summary["cases"]), 4)
        self.assertEqual(read_json(self.output / "seam_drive.json"), summary)
        self.assertEqual(summary["uncovered_boundaries"], [])

    def test_passing_first_side_cannot_hide_blocked_second_side(self):
        def blocked(label, arguments):
            self.engine(label, arguments)
            if label == "seam_drive_west":
                write_json(Path(arguments[-2]), dict(kind="MAP_GENERATOR_NATIVE_DRIVE",
                                                    passed=False, status="review_required", cases=[]))
        summary = native.drive_seam_groups(self.plan, self.output, "res://fixture/city.json", blocked)
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["status"], "review_required")
        self.assertTrue(summary["groups"][0]["result"]["passed"])
        self.assertFalse(native.valid_seam_coverage(self.plan, summary))

    def test_native_crash_retains_partial_side_evidence_without_approval(self):
        def crash(label, arguments):
            if label == "seam_drive_west":
                raise ValueError("Mock native crash")
            self.engine(label, arguments)
        with self.assertRaisesRegex(ValueError, "crash"):
            native.drive_seam_groups(self.plan, self.output, "res://fixture/city.json", crash)
        summary = read_json(self.output / "seam_drive.json")
        self.assertFalse(summary["passed"])
        self.assertEqual(len(summary["groups"]), 1)

    def test_truncated_and_over_budget_plans_do_not_launch_native_or_claim_success(self):
        for kind in ("truncated", "budget", "missing"):
            with self.subTest(kind=kind):
                plan = copy.deepcopy(self.plan)
                if kind == "truncated":
                    plan.update(status="review_required", search_truncated=True)
                elif kind == "budget":
                    plan["limits"]["maximum_boundary_groups"] = 1
                else:
                    plan["coverage_groups"] = []
                summary = native.drive_seam_groups(plan, self.output, "res://fixture/city.json", self.engine)
                self.assertFalse(summary["passed"])
                self.assertEqual(self.calls, [])

    def test_inconsistent_native_evidence_is_rejected(self):
        original = native.drive_seam_groups(self.plan, self.output, "res://fixture/city.json", self.engine)
        for kind in ("missing", "duplicate", "wrong_side", "crossing", "direction", "path_kind"):
            with self.subTest(kind=kind):
                summary = copy.deepcopy(original)
                if kind == "missing":
                    summary["groups"].pop()
                elif kind == "duplicate":
                    summary["groups"][1] = copy.deepcopy(summary["groups"][0])
                elif kind == "wrong_side":
                    summary["groups"][1]["result"] = copy.deepcopy(summary["groups"][0]["result"])
                elif kind == "crossing":
                    summary["groups"][1]["result"]["cases"][0]["terrain_seam_crossed"] = False
                elif kind == "direction":
                    summary["groups"][1]["result"]["cases"][0]["reverse"] = 0
                else:
                    summary["groups"][1]["result"]["path_kind"] = "gentle_curve"
                self.assertFalse(native.valid_seam_coverage(self.plan, summary))


if __name__ == "__main__":
    unittest.main()

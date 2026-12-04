import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Point, Polygon

from tools.city_design import run as design
from tools.city_finish import run as finish
from tools.city_intersections import fixture_geometry, geometry, place_fixture, profile, run
from tools.complete_signals import run as complete_signals
from tools.far_side_signals import run as far_side_signals
from tools.city_package import digest, validate
from tools.city_wayfinding import scene_constraints
from tools.reconstruct import ROOT, read_json, write_json
from tools.street_network import approaches


class IntersectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        design(ROOT / "examples/demo_city/city.json", ROOT / "examples/design_plan.json", cls.folder / "designed", True)
        finish(cls.folder / "designed/city.json", cls.folder / "finished", acknowledge=True)
        cls.source = cls.folder / "finished/city.json"
        cls.before = validate(cls.source)
        cls.map = read_json(cls.source.parent / cls.before["map"])
        cls.cfg = profile(ROOT / "config/intersection_profile.json")
        cls.spec = read_json(ROOT / "examples/intersection_plan.json")["junctions"][0]
        cls.constraints = scene_constraints(cls.source, cls.before, cls.map)
        cls.output = cls.folder / "intersections"
        cls.report = run(cls.source, ROOT / "examples/intersection_plan.json", cls.output)
        cls.after = validate(cls.output / "city.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_connected_approaches_not_road_bends(self):
        node, branches = approaches(self.map, self.spec["road_ids"])
        self.assertEqual(len(branches), 4)
        self.assertTrue(all(b["line"].distance(Point(node)) < .01 for b in branches))
        with self.assertRaises(ValueError):
            approaches(self.map, ["missing", self.spec["road_ids"][0]])

    def test_road_collision_architecture_and_inherited_files_unchanged(self):
        for path, sha in self.before["files"].items():
            self.assertEqual(digest(self.output / path), sha)
        self.assertEqual(self.before["presentation"], self.after["presentation"])
        self.assertEqual(self.after["rendering_repairs"]["paving_uv"], "intersections/paving_uv.json")
        self.assertFalse(self.report["collision_changed"])
        self.assertFalse(self.report["road_geometry_changed"])
        self.assertEqual(read_json(self.output / self.after["map"]), self.map)
        for a, b in zip(self.before["visual_overrides"], self.after["visual_overrides"]):
            if not a["scene"].endswith("streets.gltf"):
                self.assertEqual(a, b)

    def test_poles_avoid_walking_roads_and_props(self):
        item = geometry(self.map, self.spec, self.constraints, self.cfg)
        self.assertGreater(len(item["fixtures"]), 0)
        for f in item["fixtures"]:
            pole = Polygon(f["footprint"])
            self.assertTrue(self.constraints["paving"].covers(pole.buffer(.1)))
            self.assertEqual(f["walking_strip_overlap_m2"], 0)
            self.assertGreaterEqual(f["road_clearance_m"], .5)
            self.assertFalse(pole.intersects(self.constraints["buildings"]))

    def test_stop_and_signal_controls_are_not_combined(self):
        spec = {**self.spec, "stop_road_ids": [self.spec["road_ids"][0]]}
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            geometry(self.map, spec, self.constraints, self.cfg)
        spec = {**self.spec, "control": "minor_stop", "stop_road_ids": [self.spec["road_ids"][0]]}
        result = geometry(self.map, spec, self.constraints, self.cfg)
        self.assertTrue(all(f["kind"] == "stop" for f in result["fixtures"]))
        for fixture in result["fixtures"]:
            self.assertGreater(np.dot(np.asarray(fixture["position"])-result["node"], fixture["outward"]), 0)

    def test_signals_face_drivers_from_across_the_junction(self):
        result = geometry(self.map, self.spec, self.constraints, self.cfg)
        self.assertEqual(len(result["fixtures"]), 4)
        for fixture in result["fixtures"]:
            self.assertEqual(fixture["mounting"], "far_side")
            offset = np.asarray(fixture["position"])-result["node"]
            self.assertLess(np.dot(offset, fixture["outward"]), -3)
            self.assertGreater(np.dot(np.asarray(result["node"])-fixture["position"], fixture["outward"]), 3)

    def test_existing_near_side_signals_move_without_changing_streets_or_phases(self):
        near = self.folder / "near_side"
        with patch("tools.city_intersections.place_far_signal",
                   side_effect=lambda b, branches, at, constraints, occupied:
                   place_fixture(b, at, "signal", constraints, occupied)):
            run(self.source, ROOT / "examples/intersection_plan.json", near)
        before = validate(near / "city.json")
        old = read_json(near / before["intersections"])
        output = self.folder / "far_side"
        self.assertEqual(far_side_signals(near / "city.json", output), 4)
        after = validate(output / "city.json")
        report = read_json(output / after["intersections"])
        signal_scenes = {f["scene"] for j in old["junctions"] for f in j["fixtures"] if f["kind"] == "signal"}
        for relative, sha in before["files"].items():
            if relative not in signal_scenes | {before["intersections"]}:
                self.assertEqual(digest(output / relative), sha)
        self.assertEqual(old["junctions"][0]["crossings"], report["junctions"][0]["crossings"])
        for original, moved in zip(old["junctions"][0]["fixtures"], report["junctions"][0]["fixtures"]):
            self.assertEqual(original["axis"], moved["axis"])
            self.assertEqual(original["source_node_ids"], moved["source_node_ids"])
            self.assertLess(np.dot(np.asarray(moved["position"])-report["junctions"][0]["node"], moved["outward"]), 0)
        self.assertEqual(far_side_signals(output / "city.json", self.folder / "far_side_again"), 0)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            far_side_signals(near / "city.json", output)

    def test_signals_cover_all_four_arms_even_outgoing_oneway(self):
        mapped = copy.deepcopy(self.map)
        for road in mapped["roads"]:
            road["traffic"] = {**road.get("traffic", {}), "direction": "forward"}
        before = copy.deepcopy(mapped)
        _, branches = approaches(mapped, self.spec["road_ids"])
        self.assertTrue(any(not b["incoming"] for b in branches))
        # Use the expanded safe paving from the completed intersection pass.
        constraints = scene_constraints(self.output / "city.json", self.after, mapped)
        result = geometry(mapped, self.spec, constraints, self.cfg)
        self.assertEqual(len(result["fixtures"]), 4)
        for branch in branches:
            tangent = np.asarray(branch["line"].interpolate(10).coords[0])-np.asarray(result["node"])
            tangent /= np.linalg.norm(tangent)
            heads = [f for f in result["fixtures"] if np.dot(f["outward"], tangent) > .85]
            self.assertEqual(len(heads), 1)
        self.assertEqual(sorted(f["axis"] for f in result["fixtures"]), [0, 0, 1, 1])
        self.assertEqual(mapped, before)

    def test_automatic_mapped_control_needs_node_evidence(self):
        spec = {**self.spec, "control": "auto", "basis": "mapped_nodes"}
        empty = geometry(self.map, spec, self.constraints, self.cfg)
        self.assertEqual(empty["fixtures"], [])
        node, _ = approaches(self.map, self.spec["road_ids"])
        mapped = copy.deepcopy(self.map)
        source_ids = [r["source_feature_id"] for r in mapped["roads"]]
        mapped["traffic_controls"] = [dict(id="synthetic/signal", kind="traffic_signals", position=[node[0], .025, node[1]],
                                          source_way_ids=source_ids)]
        result = geometry(mapped, spec, self.constraints, self.cfg)
        self.assertTrue(result["fixtures"])
        self.assertTrue(all(f["source_node_ids"] == ["synthetic/signal"] and f["control_basis"] == "mapped_node"
                            for f in result["fixtures"]))
        # A nearby but unlinked node must never become a source-backed claim.
        mapped["traffic_controls"][0]["source_way_ids"] = []
        self.assertEqual(geometry(mapped, spec, self.constraints, self.cfg)["fixtures"], [])

    def test_budget_validation_and_new_output_guards(self):
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            run(self.source, ROOT / "examples/intersection_plan.json", self.output)
        with self.assertRaisesRegex(ValueError, "already applied"):
            run(self.output / "city.json", ROOT / "examples/intersection_plan.json", self.folder / "repeat")
        cfg = copy.deepcopy(self.cfg)
        cfg["stripe_width_m"] = float("nan")
        write_json(self.folder / "invalid.json", cfg)
        with self.assertRaises(ValueError):
            profile(self.folder / "invalid.json")

    def test_existing_package_completion_preserves_assets_and_is_repeatable(self):
        source = self.folder / "incomplete"
        import shutil
        shutil.copytree(self.output, source)
        manifest = read_json(source / "city.json")
        report = read_json(source / manifest["intersections"])
        removed = report["junctions"][0]["fixtures"].pop()
        manifest["visual_layers"] = [layer for layer in manifest["visual_layers"]
                                     if layer["scene"] != removed["scene"]]
        write_json(source / manifest["intersections"], report)
        manifest["files"][manifest["intersections"]] = digest(source / manifest["intersections"])
        write_json(source / "city.json", manifest)
        output = self.folder / "completed"
        self.assertEqual(complete_signals(source / "city.json", output), 1)
        after = validate(output / "city.json")
        completed = read_json(output / after["intersections"])
        self.assertEqual(len(completed["junctions"][0]["fixtures"]), 4)
        for relative, sha in manifest["files"].items():
            if relative != manifest["intersections"]:
                self.assertEqual(digest(output / relative), sha)
        self.assertEqual(complete_signals(output / "city.json", self.folder / "again"), 0)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            complete_signals(source / "city.json", output)

    def test_stop_lettering_and_lenses_have_no_texture_dependencies(self):
        for kind in ("stop", "signal"):
            surfaces = fixture_geometry(dict(kind=kind, outward=[0, 1]), self.cfg)
            self.assertTrue(surfaces)
            self.assertTrue(all(np.isfinite(np.asarray(f[1])).all() for f in surfaces))
            self.assertLess(sum(len(s[1])-2 for s in surfaces), 3000)
            if kind == "stop":
                high_metal = [p for s in surfaces if s[0].startswith("metal_") for p in s[1] if p[1] > 2]
                self.assertTrue(all(p[2] < -.04 for p in high_metal), "stop post must stay behind the sign face")
        self.assertLess(self.report["fixture_triangles"], self.cfg["triangle_budget"])


if __name__ == "__main__":
    unittest.main()

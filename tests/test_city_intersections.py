import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, Polygon

from tools.city_design import run as design
from tools.city_finish import run as finish
from tools.city_intersections import fixture_geometry, geometry, profile, run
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

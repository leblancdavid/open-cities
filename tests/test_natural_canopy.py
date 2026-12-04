import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import box

from tools.natural_canopy import canopy_policy, leaf_cloud, natural_crown, soften_wood
from tools.natural_bulk import root_geometry
from tools.natural_planting import policy, rng
from tools.natural_props import tapered_segment
from tools.visual_primitives import ellipsoid_faces
from tools.city_package import validate
from tools.reconstruct import ROOT, read_json, write_json


class NaturalCanopyTests(unittest.TestCase):
    def fixture(self):
        wood = np.concatenate([
            tapered_segment([0, 0, 0], [.03, 1.5, 0], .18, .12),
            tapered_segment([.03, 1.5, 0], [0, 2.8, 0], .12, .05)])
        roots, records = root_geometry([0, 0, 0], .18, "fixture/rooted", lambda x, z: 0, box(-2, -2, 2, 2))
        leaves = np.array(ellipsoid_faces([0, 3.2, 0], [1, .9, .85])).reshape(-1, 3)
        return [("Scenery_bark", np.concatenate([wood, roots])), ("Scenery_leaf0", leaves)], records

    def test_leaf_cloud_uses_only_bounded_budgeted_folded_blades(self):
        p = leaf_cloud(np.zeros(3), np.array([.4, .3, .35]), 100, rng("fixture/leaves"), [.065, .12])
        q = leaf_cloud(np.zeros(3), np.array([.4, .3, .35]), 100, rng("fixture/leaves"), [.065, .12])
        np.testing.assert_array_equal(p, q)
        self.assertEqual(len(p), 600)
        self.assertTrue(np.isfinite(p).all())
        tri = p.reshape(-1, 3, 3)
        areas = np.linalg.norm(np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0]), axis=1)
        self.assertTrue((areas > 1e-8).all())

    def test_roots_are_exactly_preserved_when_body_is_softened(self):
        parts, records = self.fixture()
        source = parts[0][1]
        wood, ends = soften_wood(source, len(records), "fixture/tree")
        tail = len(records)*168
        np.testing.assert_array_equal(wood[-tail:], source[-tail:])
        np.testing.assert_allclose(ends, [[.03, 1.5, 0], [0, 2.8, 0]])
        self.assertGreater(len(wood), len(source))
        self.assertTrue(np.isfinite(wood).all())

    def test_canopy_has_no_opaque_solids_and_retains_roots_roles_identity(self):
        parts, roots = self.fixture()
        item = dict(identity="fixture/tree", position=[0, 0, 0])
        cfg = canopy_policy(policy())
        result, report = natural_crown(parts, item, 1, cfg, len(roots))
        self.assertEqual(report["opaque_crown_solids"], 0)
        self.assertEqual(report["roots_preserved"], len(roots))
        leaves = dict(result)["Scenery_leaf0"]
        self.assertEqual(len(leaves), report["leaf_count"]*6)
        self.assertGreater(report["width_factor"], 1)
        np.testing.assert_array_equal(dict(result)["Scenery_bark"][-len(roots)*168:],
                                      parts[0][1][-len(roots)*168:])
        other, other_report = natural_crown(parts[::-1], item, 1, cfg, len(roots))
        self.assertEqual(report, other_report)
        for role, geometry in result:
            np.testing.assert_array_equal(geometry, dict(other)[role])
        # Unrelated feature expansion never changes the original choice.
        natural_crown(parts, dict(item, identity="fixture/new"), 1, cfg, len(roots))
        again, _ = natural_crown(parts, item, 1, cfg, len(roots))
        np.testing.assert_array_equal(leaves, dict(again)["Scenery_leaf0"])

    def test_profile_rejects_unbounded_geometry(self):
        for key, value in (("leaf_count_range", [1, 100000]), ("width_range", [1, 4]),
                           ("spray_count_range", [1, 1000])):
            cfg = copy.deepcopy(policy())
            cfg["canopy"][key] = value
            with self.assertRaises(ValueError):
                canopy_policy(cfg)

    def test_leaf_spray_render_flag_is_explicit_and_requires_wind_ownership(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            city = read_json(ROOT/"examples/demo_city/city.json")
            for relative in city["files"]:
                path = folder/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT/"examples/demo_city"/relative).read_bytes())
            entry = dict(scene=city["scene"], attribution=city["attribution"], leaf_sprays=True,
                         foliage_wind=dict(amplitude_m=.04, speed=.5, phase=0))
            city["visual_layers"] = [entry]
            write_json(folder/"city.json", city)
            validate(folder/"city.json")
            entry["leaf_sprays"] = 1
            write_json(folder/"city.json", city)
            with self.assertRaises(ValueError):
                validate(folder/"city.json")
            entry["leaf_sprays"] = True
            entry.pop("foliage_wind")
            write_json(folder/"city.json", city)
            with self.assertRaises(ValueError):
                validate(folder/"city.json")


if __name__ == "__main__":
    unittest.main()

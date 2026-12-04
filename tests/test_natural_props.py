import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tools.city_elevation import accessor, load_scene
from tools.city_package import digest, validate
from tools.natural_props import build, components, leaf_sprays, normals, organic, vary_scene
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.visual_primitives import ellipsoid_faces


class NaturalPropsTests(unittest.TestCase):
    def test_bounded_varied_shapes_support_and_determinism(self):
        for role in ("leaf", "rock", "grass"):
            p = np.array(ellipsoid_faces([2, 3, -4], [1.5, 2, .8])).reshape(-1, 3)
            shapes = []
            for i in range(16):
                q = organic(p, f"synthetic/{i}", role)
                np.testing.assert_array_equal(q, organic(p, f"synthetic/{i}", role))
                self.assertTrue((q.min(axis=0) >= p.min(axis=0)-1e-8).all())
                self.assertTrue((q.max(axis=0) <= p.max(axis=0)+1e-8).all())
                self.assertAlmostEqual(q[:, 1].min(), p[:, 1].min())
                shapes.append(np.ptp(q, axis=0))
            self.assertGreater(np.ptp(shapes, axis=0).min(), .1)

    def test_geometry_reordering_and_expansion_do_not_reshuffle(self):
        p = np.array(ellipsoid_faces([0, 2, 0], [1, 1, 1])).reshape(-1, 3)
        order = np.random.default_rng(9).permutation(len(p))
        q = organic(p, "fixture/tree", "leaf")
        np.testing.assert_allclose(organic(p[order], "fixture/tree", "leaf"), q[order])
        organic(p+[10, 0, 0], "fixture/new", "leaf")
        np.testing.assert_array_equal(organic(p, "fixture/tree", "leaf"), q)

    def test_welded_components_and_smooth_normals(self):
        p = np.array(ellipsoid_faces([0, 0, 0], [1, 1, 1])).reshape(-1, 3)
        p = np.concatenate([p, p+[6, 0, 0]])
        ids = np.arange(len(p))
        self.assertEqual(len(components(p, ids)), 2)
        n = normals(p, ids, True)
        np.testing.assert_allclose(np.linalg.norm(n, axis=1), 1, atol=1e-6)
        for point in np.unique(p, axis=0):
            group = np.all(p == point, axis=1)
            np.testing.assert_allclose(n[group], np.tile(n[group][0], (sum(group), 1)))

    def test_leaf_sprays_are_finite_bounded_and_budgeted(self):
        shell = np.array(ellipsoid_faces([0, 3, 0], [.8, 1.2, .6])).reshape(-1, 3)
        leaves = leaf_sprays(shell, "fixture/leaf")
        self.assertGreater(len(leaves), 120)
        self.assertLessEqual(len(leaves), 440*12)
        self.assertTrue(np.isfinite(leaves).all())
        self.assertTrue((leaves.min(axis=0) >= shell.min(axis=0)).all())
        self.assertTrue((leaves.max(axis=0) <= shell.max(axis=0)).all())
        np.testing.assert_array_equal(leaves, leaf_sprays(shell, "fixture/leaf"))

    def test_native_scene_preserves_unrelated_mesh_and_material_roles(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"fixture.gltf"
            faces = []
            for role, center in (("Vegetation_leaf", [0, 3, 0]), ("Vegetation_stone", [0, .2, 0])):
                faces.extend((role, f, [.3, .4, .2], True)
                             for f in ellipsoid_faces(center, [.7, .4, .6]))
            export_gltf(faces, path, batch_prefixes={r: r for r in ("Vegetation_leaf", "Vegetation_stone")})
            gltf, buffers = load_scene(path)
            before = copy.deepcopy(gltf)
            records = vary_scene(gltf, buffers, "synthetic/source")
            self.assertTrue(records)
            for old, new in zip(before["nodes"], gltf["nodes"]):
                if old["name"] == "Vegetation_stone":
                    self.assertEqual(before["meshes"][old["mesh"]], gltf["meshes"][new["mesh"]])
            self.assertEqual([m["name"] for m in before["materials"]], [m["name"] for m in gltf["materials"]])

    def test_package_preserves_source_and_rejects_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/"source"
            source.mkdir()
            original = read_json(ROOT/"examples/demo_city/city.json")
            for relative in original["files"]:
                target = source/relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT/"examples/demo_city"/relative).read_bytes())
            path = source/"natural.gltf"
            faces = [("leaf", f, [.3, .4, .2], True)
                     for f in ellipsoid_faces([0, 3, 0], [.7, .9, .6])]
            export_gltf(faces, path, batch_prefixes={"leaf": "Vegetation_leaf"})
            original["files"]["natural.gltf"] = digest(path)
            original.setdefault("visual_layers", []).append(dict(
                scene="natural.gltf", attribution=original["attribution"], translation=[3, 0, 8]))
            write_json(source/"city.json", original)
            out = Path(folder)/"candidate"
            build(source/"city.json", out)
            result = validate(out/"city.json")
            for relative, sha in original["files"].items():
                self.assertEqual(digest(out/relative), sha)
            for key in ("map", "scene", "visual_overrides"):
                self.assertEqual(original[key], result[key])
            self.assertEqual(result["visual_layers"][-1]["translation"], [3, 0, 8])
            with self.assertRaises(ValueError):
                build(source/"city.json", out)
            with self.assertRaises(ValueError):
                build(out/"city.json", Path(folder)/"repeat")


if __name__ == "__main__":
    unittest.main()

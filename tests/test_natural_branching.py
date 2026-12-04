import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tools.city_elevation import load_scene
from tools.city_package import digest, validate
from tools.natural_props import branching_tree, branch_scene, build, tapered_segment, vary_scene
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.visual_primitives import box_faces, ellipsoid_faces


def triangle_points(faces):
    return np.asarray([tri for f in faces for tri in (
        [f[0], f[i], f[i+1]] for i in range(1, len(f)-1))]).reshape(-1, 3)


class BranchingTests(unittest.TestCase):
    def test_tapered_segments_have_finite_non_degenerate_outward_faces(self):
        p = tapered_segment([0, 0, 0], [.2, 1, .4], .12, .025)
        tri = p.reshape(-1, 3, 3)
        self.assertTrue(np.isfinite(p).all())
        self.assertTrue((np.linalg.norm(np.cross(tri[:, 1]-tri[:, 0],
                                                tri[:, 2]-tri[:, 0]), axis=1) > 1e-8).all())
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                tapered_segment([0, 0, 0], [0, 1, 0], bad, .01)

    def test_tree_variety_connectivity_support_envelopes_and_reorder(self):
        trunk = triangle_points(box_faces([0, 1.4, 0], [.22, 2.8, .22]))
        crowns = [np.array(ellipsoid_faces([0, 3.2, 0], [1, 1.1, .8])).reshape(-1, 3)]
        radii, counts = [], set()
        for i in range(25):
            p, record = branching_tree(trunk, crowns, f"fixture/tree/{i}")
            np.testing.assert_array_equal(p, branching_tree(trunk[::-1], [crowns[0][::-1]], f"fixture/tree/{i}")[0])
            self.assertAlmostEqual(p[:, 1].min(), 0)
            self.assertTrue((p.min(axis=0) >= record["bounds"]["minimum"]).all())
            self.assertTrue((p.max(axis=0) <= record["bounds"]["maximum"]).all())
            radii.append(record["radius_m"])
            counts.add(len(record["branches"]))
            for branch in record["branches"]:
                self.assertGreater(branch["end"][1], branch["start"][1])
                self.assertLess(branch["radius_m"], record["radius_m"])
        self.assertGreater(np.ptp(radii), .03)
        self.assertGreater(len(counts), 2)

    def test_branch_scene_reorder_and_different_shape_expansion(self):
        with tempfile.TemporaryDirectory() as folder:
            def fixture(name, extra=False):
                faces = []
                for shift, radii in ([([0, 0, 0], [.8, .9, .7]), ([8, 0, 3], [.5, 1.3, .6])]
                                     if extra else [([0, 0, 0], [.8, .9, .7])]):
                    shift = np.asarray(shift)
                    faces += [("bark", (np.asarray(f)+shift).tolist(), [.28, .22, .15], True)
                              for f in box_faces([0, 1.4, 0], [.22, 2.8, .22])]
                    faces += [("leaf", (np.asarray(f)+shift).tolist(), [.3, .4, .2], True)
                              for f in ellipsoid_faces([0, 3.3, 0], radii)]
                path = Path(folder)/name
                export_gltf(faces, path, batch_prefixes={"bark": "Scenery_bark", "leaf": "Scenery_leaf0"})
                g, b = load_scene(path)
                vary_scene(g, b, "fixture/source")
                write_json(path, g)
                return load_scene(path)
            g, b = fixture("base.gltf")
            reversed_g = copy.deepcopy(g)
            reversed_g["nodes"].reverse()
            before = branch_scene(g, b, "fixture/reviewed")
            after = branch_scene(reversed_g, b, "fixture/reviewed")
            trees = lambda rows: sorted((r for r in rows if r["role"] == "branching_tree"), key=lambda r: r["identity"])
            self.assertEqual(trees(before), trees(after))
            expanded, expanded_buffers = fixture("expanded.gltf", True)
            extension = branch_scene(expanded, expanded_buffers, "fixture/reviewed")
            self.assertEqual(trees(before)[0], trees(extension)[0])

    def test_package_preserves_all_source_bytes_finishes_and_rejects_repeat(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/"source"
            source.mkdir()
            city = read_json(ROOT/"examples/demo_city/city.json")
            for relative in city["files"]:
                target = source/relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT/"examples/demo_city"/relative).read_bytes())
            faces = [("bark", f, [.28, .22, .15], True)
                     for f in box_faces([0, 1.4, 0], [.22, 2.8, .22])]
            faces += [("leaf", f, [.3, .4, .2], True)
                      for f in ellipsoid_faces([0, 3.3, 0], [.8, .9, .7])]
            export_gltf(faces, source/"trees.gltf", batch_prefixes={
                "bark": "Vegetation_bark", "leaf": "Vegetation_leaf"})
            city["files"]["trees.gltf"] = digest(source/"trees.gltf")
            city.setdefault("visual_layers", []).append(dict(
                scene="trees.gltf", attribution=city["attribution"], translation=[7, 0, 5]))
            write_json(source/"city.json", city)
            natural = Path(folder)/"natural"
            build(source/"city.json", natural)
            candidate = Path(folder)/"branching"
            report = build(natural/"city.json", candidate, branching=True)
            old, new = validate(natural/"city.json"), validate(candidate/"city.json")
            for relative, sha in old["files"].items():
                self.assertEqual(digest(candidate/relative), sha)
            for key in ("map", "scene", "visual_overrides", "natural_props"):
                self.assertEqual(old[key], new[key])
            old_finish = read_json(natural/old["scenery_finish"])
            new_finish = read_json(candidate/new["scenery_finish"])
            self.assertEqual([r["selection"] for r in old_finish["assignments"]],
                             [r["selection"] for r in new_finish["assignments"]])
            self.assertTrue(any(r["role"] == "branching_tree" for r in report["objects"]))
            with self.assertRaises(ValueError):
                build(candidate/"city.json", Path(folder)/"repeat", branching=True)
            with self.assertRaises(ValueError):
                build(source/"city.json", Path(folder)/"unsupported", branching=True)


if __name__ == "__main__":
    unittest.main()

"""Byte-exact package limits and the bounded, many-mesh expansion base profile."""
import copy
import unittest
from unittest.mock import patch

import numpy as np

from tests.export_large_scene_fixture import FIRST, REPEAT, capture, fixture, repeat_source, subdivide
from tests.export_reviewed_expansion_fixture import add_reviewed_assets
from tools import map_expansion_build as assembly, map_generator as generator, map_native_resources as resources
from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh
from tools.reconstruct import gltf_document, read_json, write_json


def dense_parent(parent, *, full=False):
    """Split existing synthetic ground into 700 tiles and a remainder. Keep the original collision."""
    add_reviewed_assets(parent)
    city = validate(parent)
    path = asset_path(parent, city["scene"])
    base = read_json(path)
    name, points, normals = next(subdivide(base, 0))
    assert name == "elevation_ground" and len(points) > 700
    tiles = gltf_document([(f"elevation_ground_{i}", triangle, [.5]*3, True)
                           for i, triangle in enumerate(points[:700])])
    for material in tiles["materials"]:
        material.update(base["materials"][0])
    points, normals = points[700:], normals[700:]
    if full:
        # Use the same planes at a finer resolution to cross the real 16 MiB
        # boundary with additions. Keep each original face or all of its children.
        _, fine, smooth = next(subdivide(base, 4))
        _, coarse, rough = next(subdivide(base, 3))
        cut = 700+392
        points = np.concatenate([fine[700*256:cut*256], coarse[cut*64:]])
        normals = np.concatenate([smooth[700*256:cut*256], rough[cut*64:]])
    set_mesh(base, name, points.reshape(-1, 3), normals.reshape(-1, 3), np.arange(3*len(points)))
    generator.atomic_json(path, assembly.merge_scene(base, tiles, ""), compact=True)
    city["files"][city["scene"]] = digest(path)
    write_json(parent, city)


class ExpansionCapacityTests(unittest.TestCase):
    def test_dense_merge_and_its_archive_retain_their_exact_sources_and_independent_budgets(self):
        case, cache = fixture(self, bounds=FIRST, decorate_parent=dense_parent)
        parent = case.parent
        original = validate(parent)
        baseline = asset_path(parent, original["scene"])
        self.assertGreater(len(read_json(baseline)["accessors"]), 2048)
        # Exercise the same profile on a smaller array payload in the unit suite.
        self.enterContext(patch.object(resources, "MAX_JSON_BYTES", baseline.stat().st_size+1))
        for name in ("first", "repeat"):
            if name == "repeat":
                repeat_source(case)
                cache = capture(case, parent, REPEAT, "repeat_capture")
            output = case.folder/name
            report = assembly.build(parent, cache, output, preserve_reviewed=True)
            path = output/"city.json"
            city = generator.transfer_profile(path)
            self.assertEqual(city, resources.inspect_package(path))
            self.assertTrue(validate(parent)["files"].items() <= city["files"].items())
            combined = asset_path(path, city["scene"])
            self.assertGreater(combined.stat().st_size, resources.MAX_JSON_BYTES)
            with self.assertRaisesRegex(ValueError, "flat offline"):
                resources.gltf_document(combined)  # No package evidence.
            for relative in (city["map"], city["scene"], city["expansion"], city["detail_coverage"],
                             city["scenery_finish"], report["added_scene"]):
                payload = asset_path(path, relative).read_bytes()
                self.assertEqual(payload.count(b"\n"), 1)
                self.assertLess(len(payload), len(generator.canonical(read_json(asset_path(path, relative)))))
            self.assertEqual(report, read_json(asset_path(path, city["expansion"])))
            parent = path

        for relative in (report["parent_scene"], city["scene"], report["added_scene"], city["expansion"]):
            with self.subTest(relative=relative):
                target = asset_path(path, relative)
                saved = target.read_bytes()
                try:
                    doc = read_json(target)
                    if relative == city["expansion"]:
                        doc["parent_scene"] = city["scene"]
                    else:
                        buffer = doc["buffers"][0]
                        uri, payload = buffer["uri"].split(",")
                        buffer["uri"] = uri+","+("A" if payload[0] != "A" else "B")+payload[1:]
                    generator.atomic_json(target, doc, compact=True)
                    edited = copy.deepcopy(city)
                    edited["files"][relative] = digest(target)
                    write_json(path, edited)
                    for inspect in (generator.transfer_profile, resources.inspect_package):
                        with self.assertRaisesRegex(ValueError, "Indexed expansion base|ownership"):
                            inspect(path)
                finally:
                    target.write_bytes(saved)
        self.assertEqual(original, validate(case.parent))

    def test_one_byte_over_the_complete_output_keeps_parent_and_cache_unchanged(self):
        case, cache = fixture(self, decorate_parent=add_reviewed_assets)
        before = [generator.tree_hashes(p.parent) for p in (case.parent, cache)]
        folder = case.folder/"measured"
        assembly.build(case.parent, cache, folder, preserve_reviewed=True)
        old, new = assembly.check_capacity(folder, validate(case.parent)["files"])
        self.assertEqual(old+new, sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()))
        self.assertGreater(new, (folder/"city.json").stat().st_size)
        with patch.object(assembly, "policy", return_value=dict(assembly.policy(), maximum_package_bytes=old+new-1)):
            with self.assertRaisesRegex(ValueError, "budget by 1 byte "):
                assembly.build(case.parent, cache, case.folder/"refused", preserve_reviewed=True)
        self.assertFalse((case.folder/"refused").exists())
        self.assertEqual(before, [generator.tree_hashes(p.parent) for p in (case.parent, cache)])


if __name__ == "__main__":
    unittest.main()

import copy
import shutil
import unittest
from unittest.mock import patch

from shapely.geometry import box

from tools import map_terrain_coverage as coverage, map_expansion_build as assembly, map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.river_layout import triangles
from tests.test_map_constrained_expansion import fixture, capture


def faces(polygon):
    return [[[x, 0, z] for x, z in row] for row in triangles(polygon)]


def data():
    area, water = box(-100, -100, 100, 100), box(-5, -5, 5, 5)
    return dict(ground=dict(center=[0, 0, 0], size=[200.000006, .2, 200]),
                ground_collision_faces=faces(area.difference(water)),
                water=dict(triangles=faces(water)))


def precision_parent(parent, output):
    """Synthetic descriptor rounding case; original scene/collision stay exact."""
    shutil.copytree(parent.parent, output)
    city = validate(parent)
    old = read_json(asset_path(parent, city["map"]))
    old["ground"]["size"][0] += .000012
    relative = "precision/map.json"
    write_json(output/relative, old)
    city["map"] = relative
    city["files"][relative] = digest(output/relative)
    write_json(output/"city.json", city)
    return output/"city.json"


class CoveragePrecisionTests(unittest.TestCase):
    def test_native_conversion_uses_the_original_area_budget_without_rewriting_geometry(self):
        source = data()
        before = copy.deepcopy(source)
        report = coverage.require(source)
        self.assertEqual(report["mode"], "native_float32")
        self.assertGreater(report["authored"]["symmetric_difference_m2"], .001)
        self.assertEqual(report["native_float32"]["symmetric_difference_m2"], 0)
        self.assertLess(report["maximum_coordinate_rounding_m"], .0001)
        self.assertFalse(report["coordinates_rewritten"])
        self.assertTrue(report["scan_complete"])
        self.assertEqual(source, before)

    def test_exact_authored_coverage_keeps_the_existing_contract(self):
        source = data()
        source["ground"]["size"][0] = 200
        self.assertEqual(coverage.require(source)["mode"], "authored")

    def test_real_interior_holes_overlaps_and_boundary_gaps_stay_blocked(self):
        for mode in ("interior", "overlap", "boundary"):
            with self.subTest(mode=mode):
                source = data()
                water = box(-5, -5, 5, 5)
                land = box(-100, -100, 100, 100).difference(water)
                if mode == "interior":
                    land = land.difference(box(20, 20, 20.1, 20.1))
                elif mode == "boundary":
                    land = land.difference(box(99.99, -100, 100, 100))
                else:
                    source["water"]["triangles"] = faces(box(-5.1, -5, 5, 5))
                source["ground_collision_faces"] = faces(land)
                report = coverage.analyze(source)
                self.assertFalse(report["accepted"])
                self.assertEqual(report["mode"], "review_required")
                with self.assertRaises(coverage.CoverageReviewRequired):
                    coverage.require(source)

    def test_reordering_and_another_axis_do_not_change_the_decision(self):
        source = data()
        first = coverage.require(source)
        source["ground_collision_faces"].reverse()
        source["water"]["triangles"].reverse()
        second = coverage.require(source)
        self.assertEqual({k: v for k, v in first.items() if k != "source_geometry_sha256"},
                         {k: v for k, v in second.items() if k != "source_geometry_sha256"})
        source["ground"]["size"] = [200, .2, 200.000006]
        self.assertEqual(coverage.require(source)["mode"], "native_float32")

    def test_large_rounding_missing_faces_and_incomplete_budgets_cannot_pass(self):
        source = data()
        source["ground"]["center"][0] = 10000000.2
        for group in (source["ground_collision_faces"], source["water"]["triangles"]):
            for row in group:
                for p in row:
                    p[0] += 10000000.2
        report = coverage.analyze(source)
        self.assertFalse(report["accepted"])
        self.assertGreater(report["maximum_coordinate_rounding_m"], .0001)
        with patch.object(coverage, "policy", return_value=dict(coverage.policy(), maximum_faces=1)):
            with self.assertRaisesRegex(ValueError, "budget"):
                coverage.analyze(data())
        source = data()
        source["ground_collision_faces"] = []
        with self.assertRaises(ValueError):
            coverage.analyze(source)

    def test_new_ground_reserves_authored_and_native_footprints(self):
        source = data()
        reserved = coverage.conservative_reservation(source)
        self.assertTrue(reserved.covers(box(-100.000003, -100, 100.000003, 100)))
        coverage.check_new_ground(source, faces(box(100.1, -10, 101, 10)))
        with self.assertRaisesRegex(ValueError, "overlaps"):
            coverage.check_new_ground(source, faces(box(100.000002, -10, 101, 10)))

    def test_new_clipped_support_omits_only_native_zero_footprint_shards(self):
        class Field:
            def height(self, x, z):
                return x-100

        # Nonzero 3-D area can survive while x/z collapses to a line.
        shard = [[100, 0, 0], [100.0000001, 0, 0], [100, 0, 1]]
        self.assertEqual(assembly.clipped_faces([shard], box(-10, -10, 10, 10), Field(), 0, 1e-5), [])
        regular = [[100, 0, 0], [101, 0, 0], [100, 0, 1]]
        self.assertTrue(assembly.clipped_faces([regular], box(-10, -10, 10, 10), Field(), 0, 1e-5))


class PrecisionExpansionTests(unittest.TestCase):
    def test_repeated_expansion_preserves_native_fringe_with_reordered_sources(self):
        case = fixture(self, double=True)
        parent = precision_parent(case.parent, case.folder/"precision_parent")
        cache = capture(case, parent)
        first = case.folder/"first"
        assembly.build(parent, cache, first, preserve_reviewed=True)
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, first/"city.json", bounds, name="second_capture")
        second = case.folder/"second"
        assembly.build(first/"city.json", cache, second, preserve_reviewed=True)
        native.preservation(first/"city.json", second/"city.json")

    def test_batch_expansion_preserves_both_bridges_and_the_exact_original_arrays(self):
        case = fixture(self, double=True)
        parent = precision_parent(case.parent, case.folder/"precision_parent")
        city = validate(parent)
        old = read_json(asset_path(parent, city["map"]))
        self.assertEqual(coverage.require(old)["mode"], "native_float32")
        cache = capture(case, parent)
        output = case.folder/"expanded"
        report = assembly.build(parent, cache, output, preserve_reviewed=True)
        self.assertIn("coverage_precision", report["constrained_preservation"])
        native.preservation(parent, output/"city.json")
        new_city = validate(output/"city.json")
        current = read_json(asset_path(output/"city.json", new_city["map"]))
        self.assertEqual(current["ground_collision_faces"][:len(old["ground_collision_faces"])],
                         old["ground_collision_faces"])
        self.assertLessEqual(city["files"].items(), new_city["files"].items())

    def test_rehashed_forged_precision_inventory_or_overlapping_new_ground_is_rejected(self):
        case = fixture(self)
        parent = precision_parent(case.parent, case.folder/"precision_parent")
        cache = capture(case, parent)
        output = case.folder/"expanded"
        assembly.build(parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city = validate(path)
        report_path, map_path = output/city["expansion"], output/city["map"]
        originals = {p: p.read_bytes() for p in (path, report_path, map_path)}
        for mode in ("proof", "overlap", "envelope"):
            with self.subTest(mode=mode):
                try:
                    changed = copy.deepcopy(city)
                    if mode == "proof":
                        report = read_json(report_path)
                        report["constrained_preservation"]["coverage_precision"]["native_float32"]["overlap_m2"] = 1
                        write_json(report_path, report)
                    elif mode == "overlap":
                        current = read_json(map_path)
                        current["ground_collision_faces"].extend(faces(box(50, -50, 51, -49)))
                        write_json(map_path, current)
                    else:
                        current = read_json(map_path)
                        current["ground"]["size"][0] = 10
                        write_json(map_path, current)
                    for relative in (city["map"], city["expansion"]):
                        changed["files"][relative] = digest(output/relative)
                    write_json(path, changed)
                    with self.assertRaises(ValueError):
                        native.preservation(parent, path)
                finally:
                    for p, payload in originals.items():
                        p.write_bytes(payload)


if __name__ == "__main__":
    unittest.main()

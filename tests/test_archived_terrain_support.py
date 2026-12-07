import copy
import shutil
import unittest

from tests.test_map_constrained_expansion import fixture, capture
from tools import map_constrained_preservation as constrained, map_expansion_build as assembly
from tools import map_generator as generator, map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.terrain_elevation import load_city_state


def externalize(parent, output, *, duplicate=False):
    """Invented packaging variant, never an ownership/provenance migration."""
    shutil.copytree(parent.parent, output)
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    support = data["terrain"]["support_grid"]
    if not duplicate:
        data["terrain"].pop("support_grid")
    support_path, map_path = "terrain_state/support.json", "terrain_state/map.json"
    data["terrain"]["support"] = support_path
    write_json(output/support_path, support)
    write_json(output/map_path, data)
    city["map"] = map_path
    for relative in (support_path, map_path):
        city["files"][relative] = digest(output/relative)
    write_json(output/"city.json", city)
    return output/"city.json"


class ArchivedSupportTests(unittest.TestCase):
    def test_at_grade_expansion_uses_the_same_archived_support_loader(self):
        from tests.test_map_expansion_build import fixture as at_grade_fixture

        case, _ = at_grade_fixture(self)
        parent = externalize(case.parent, case.folder/"external_at_grade")
        cache = capture(case, parent, name="archived_at_grade")
        output = case.folder/"at_grade_expanded"
        report = assembly.build(parent, cache, output)
        self.assertNotIn("constrained_preservation", report)
        self.assertGreater(report["counts"]["added_buildings"], 0)
        city = validate(output/"city.json")
        self.assertEqual(city["files"]["terrain_state/support.json"], digest(parent.parent/"terrain_state/support.json"))
        native.preservation(parent, output/"city.json")

    def test_loader_and_inventory_match_inline_state_without_altering_any_asset(self):
        case = fixture(self, double=True)
        parent = externalize(case.parent, case.folder/"external")
        before = generator.tree_hashes(parent.parent)
        self.assertEqual(load_city_state(case.parent), load_city_state(parent))
        records = []
        for path in (case.parent, parent):
            city = validate(path)
            data = read_json(asset_path(path, city["map"]))
            records.append(constrained.inventory(path, city, data))
        archived = records[1].pop("archived_support")
        self.assertEqual(records[0], records[1])
        self.assertEqual(archived["sha256"], digest(parent.parent/archived["path"]))
        self.assertEqual(before, generator.tree_hashes(parent.parent))

    def test_expansion_additions_match_inline_parent_and_preserve_sidecar_bytes(self):
        case = fixture(self, double=True)
        external = externalize(case.parent, case.folder/"external")
        results = []
        for name, parent in (("inline", case.parent), ("external", external)):
            cache = capture(case, parent, name=name+"_capture")
            output = case.folder/(name+"_expanded")
            before = generator.tree_hashes(parent.parent)
            report = assembly.build(parent, cache, output, preserve_reviewed=True)
            path = output/"city.json"
            city = validate(path)
            results.append((report, read_json(asset_path(path, city["map"]))))
            self.assertEqual(before, generator.tree_hashes(parent.parent))
            self.assertLessEqual(validate(parent)["files"].items(), city["files"].items())
            native.preservation(parent, path)
        for key in ("buildings", "roads", "ground_collision_faces", "road_collision_faces",
                    "bridge_collision_faces", "bridge_rails", "water", "spawn", "spawn_yaw", "georeference"):
            self.assertEqual(results[0][1][key], results[1][1][key], key)
        self.assertEqual(results[0][0]["counts"], results[1][0]["counts"])
        self.assertEqual(results[0][1]["terrain"]["support_grid"], results[1][1]["terrain"]["support_grid"])
        self.assertIn("archived_support", results[1][0]["constrained_preservation"])

    def test_repeated_expansion_can_switch_storage_without_changing_inherited_support(self):
        case = fixture(self, double=True)
        parent = externalize(case.parent, case.folder/"external")
        cache = capture(case, parent)
        first = case.folder/"first"
        assembly.build(parent, cache, first, preserve_reviewed=True)
        again = externalize(first/"city.json", case.folder/"external_again")
        case.raw["elements"].reverse()
        bounds = [-.0016, -.001, .002, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 103)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        cache = capture(case, again, bounds, name="next_capture")
        second = case.folder/"second"
        assembly.build(again, cache, second, preserve_reviewed=True)
        native.preservation(again, second/"city.json")

    def test_unhashed_missing_conflicting_and_changed_reference_support_are_rejected(self):
        case = fixture(self)
        parent = externalize(case.parent, case.folder/"external", duplicate=True)
        city = validate(parent)
        map_path = parent.parent/city["map"]
        support_path = parent.parent/"terrain_state/support.json"
        originals = {path: path.read_bytes() for path in (parent, map_path, support_path)}
        self.assertEqual(load_city_state(case.parent), load_city_state(parent))
        for mode in ("unhashed_support", "unhashed_source", "missing", "conflict", "frame", "samples"):
            with self.subTest(mode=mode):
                try:
                    changed = copy.deepcopy(city)
                    data = read_json(map_path)
                    support = read_json(support_path)
                    if mode.startswith("unhashed"):
                        changed["files"].pop("terrain_state/support.json" if mode == "unhashed_support"
                                             else data["terrain"]["source"])
                    elif mode == "missing":
                        data["terrain"]["support"] = "missing.json"
                    elif mode == "conflict":
                        data["terrain"]["support_grid"]["heights_m"][0][0] += 1
                    else:
                        data["terrain"].pop("support_grid")
                        if mode == "frame":
                            support["vertical_origin_m"] += 1
                        else:
                            support["heights_m"][0][0] = float("nan")
                        write_json(support_path, support)
                        changed["files"]["terrain_state/support.json"] = digest(support_path)
                    write_json(map_path, data)
                    changed["files"][changed["map"]] = digest(map_path)
                    write_json(parent, changed)
                    with self.assertRaises(ValueError):
                        load_city_state(parent)
                    from tools.map_expansion import plan
                    from tests.test_map_constrained_expansion import BOUNDS
                    review = plan(parent, BOUNDS)
                    self.assertEqual(review["status"], "blocked")
                    self.assertTrue(any(row["code"] == "invalid_parent_terrain_state"
                                        for row in review["blockers"]))
                    self.assertIsNone(review["parent"]["terrain"])
                finally:
                    for path, payload in originals.items():
                        path.write_bytes(payload)

    def test_coordinator_exports_portable_archived_support_and_resumes_offline(self):
        from unittest.mock import patch
        from tools import map_acquisition as acquisition
        from tests.test_map_constrained_expansion import BOUNDS

        case = fixture(self, double=True)
        parent = externalize(case.parent, case.folder/"external")
        job = case.folder/"coordinator"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.expand(parent, BOUNDS, job, allow_download=True, preserve_reviewed=True)
        self.assertEqual(state["status"], "candidate_ready")
        path = generator.export(job, case.folder/"exported")
        before = generator.tree_hashes(path.parent)
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            generator.resume(job)
        self.assertEqual(before, generator.tree_hashes(path.parent))
        native.preservation(parent, path)


if __name__ == "__main__":
    unittest.main()

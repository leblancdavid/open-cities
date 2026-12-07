import copy
import unittest
from unittest.mock import patch

from shapely.geometry import shape
from shapely.ops import transform

from tests.test_map_roof_preservation import BOUNDS, capture, fixture as parent_fixture
from tools import city_open_roofs as roofs
from tools import map_acquisition as acquisition, map_expansion_build as assembly, map_generator as generator
from tools import map_native_validation as native
from tools.city_finish import existing_prop_footprints
from tools.city_package import asset_path, digest, validate
from tools.map_expansion import source_paths
from tools.reconstruct import read_json, write_json


def fixture(owner, *, enabled=True, pipeline=False, cameras=False):
    case = parent_fixture(owner, pipeline=pipeline, cameras=cameras)
    if not enabled:
        case.parent = case.folder/"parent/city.json"
    for identity, west, south in ((601, .00110, .00110), (602, .00130, .00110),
                                  (603, .00095, .00135), (604, .00130, .00135),
                                  (605, .00065, .00010)):
        tags = dict(building="roof", height="4.2", min_height="3.9", **{"roof:shape": "flat"})
        if identity == 603:
            tags.pop("min_height")
        if identity == 604:
            tags["roof:shape"] = "gabled"
        case.raw["elements"].append(dict(type="way", id=identity, tags=tags,
            geometry=[dict(lon=x, lat=y) for x, y in [
                (west, south), (west+.00006, south), (west+.00006, south+.00006),
                (west, south+.00006), (west, south)]]))
    if cameras:
        # Invented fixture-only views of the future additions, not inferred real access.
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        project = roofs.projection(data["georeference"]["origin_lon_lat"])
        for index, (lon, lat) in enumerate(((.00113, .00113), (.00133, .00113))):
            x, z = project(lon, lat)
            y = .025*x+.01*z+4.2
            city.setdefault("inspection_views", []).append(dict(
                name=f"New roof {index+1}", target=[x, y, z], position=[x+10, y+6, z+10], fov=60))
        write_json(case.parent, city)
    return case


def assessment(path):
    city = validate(path)
    record = read_json(asset_path(path, city["expansion"]))
    report = read_json(asset_path(path, record["new_area_roofs"]["assessment"]))
    return city, record, report


class NewAreaRoofTests(unittest.TestCase):
    def test_expansion_finishes_two_new_roofs_and_reserves_three_unsupported_sources(self):
        case = fixture(self, pipeline=True)
        cache = capture(case, case.parent)
        before = generator.tree_hashes(case.parent.parent)
        original = validate(case.parent)
        previous = read_json(asset_path(case.parent, original["mapped_open_roofs"]))
        output = case.folder/"new_roofs"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city, record, report = assessment(path)
        self.assertEqual((report["candidate_count"], report["added_roofs"], len(report["skipped"])), (5, 2, 3))
        self.assertEqual({row["source_feature_id"] for row in report["skipped"]},
                         {"osm/way/603", "osm/way/604", "osm/way/605"})
        self.assertEqual(report["mode"], "continue_enabled_visuals")
        self.assertTrue(report["scan_complete"])
        self.assertFalse(report["supports_verified"])
        current = read_json(asset_path(path, city["mapped_open_roofs"]))
        self.assertEqual(current["placements"][:2], previous["placements"])
        self.assertEqual(current["triangles"], 48)
        self.assertEqual(record["counts"]["added_roof_triangles"], 24)
        self.assertEqual(record["counts"]["added_triangles"], record["counts"]["added_base_triangles"]+24)
        self.assertLessEqual(original["files"].items(), city["files"].items())
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        source = read_json(asset_path(path, source_paths(city)[0]))
        data = read_json(asset_path(path, city["map"]))
        self.assertFalse(set(report["added_source_ids"]) & {row["source_feature_id"] for row in data["buildings"]})
        reserved = existing_prop_footprints(path, city)
        project = roofs.projection(data["georeference"]["origin_lon_lat"])
        for feature in source["features"]:
            if feature["id"] in report["added_source_ids"]:
                self.assertTrue(reserved.covers(transform(project, shape(feature["geometry"]))))
        native.preservation(case.parent, path)

    def test_blockout_parent_keeps_new_roofs_as_omissions_without_enabling_visuals(self):
        case = fixture(self, enabled=False)
        cache = capture(case, case.parent)
        output = case.folder/"omissions"
        assembly.build(case.parent, cache, output)
        city, _, report = assessment(output/"city.json")
        self.assertEqual(report["mode"], "omissions_only")
        self.assertEqual(report["added_roofs"], 0)
        self.assertEqual(len(report["skipped"]), 5)
        self.assertNotIn("mapped_open_roofs", city)
        native.preservation(case.parent, output/"city.json")

    def test_multiple_passes_and_scan_stops_have_separate_complete_accounting(self):
        for mode in ("passes", "scan"):
            with self.subTest(mode=mode):
                case = fixture(self)
                cache = capture(case, case.parent)
                output = case.folder/"bounded"
                with patch.object(roofs, "MAX_NEW" if mode == "passes" else "MAX_SCAN", 1):
                    assembly.build(case.parent, cache, output, preserve_reviewed=True)
                    _, _, report = assessment(output/"city.json")
                    if mode == "passes":
                        self.assertEqual(report["added_roofs"], 2)
                        self.assertEqual(len(report["rounds"]), 3)
                        self.assertTrue(report["scan_complete"])
                    else:
                        self.assertEqual(report["added_roofs"], 1)
                        self.assertEqual(report["unscanned_count"], 4)
                        self.assertEqual(report["next_source_feature_id"], "osm/way/602")
                        self.assertFalse(report["scan_complete"])
                        self.assertTrue(report["required_action"])
                    native.preservation(case.parent, output/"city.json")

    def test_expansion_and_cumulative_budgets_defer_without_dropping_existing_shells(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        first = case.folder/"normal"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        _, record, _ = assessment(first/"city.json")
        base = record["counts"]["added_base_triangles"]
        for mode in ("expansion", "cumulative"):
            with self.subTest(mode=mode):
                output = case.folder/mode
                limits = dict(assembly.policy(), maximum_new_triangles=base+12)
                with patch.object(assembly, "policy", return_value=limits), \
                        patch.object(roofs, "MAX_TRIANGLES", 24 if mode == "cumulative" else roofs.MAX_TRIANGLES):
                    assembly.build(case.parent, cache, output, preserve_reviewed=True)
                    city, current, report = assessment(output/"city.json")
                    self.assertEqual(report["retained_roofs"], 2)
                    self.assertEqual(report["added_roofs"], 0 if mode == "cumulative" else 1)
                    self.assertTrue(report["deferred"])
                    self.assertLessEqual(current["counts"]["added_triangles"], base+12)
                    self.assertTrue(all(row["required_action"] for row in report["deferred"]))
                    self.assertLessEqual(validate(case.parent)["files"].items(), city["files"].items())
                    native.preservation(case.parent, output/"city.json")

    def test_reordered_sources_and_repeated_expansion_preserve_old_and_new_roof_rows(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        first = case.folder/"first_roofs"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        a, _, report = assessment(first/"city.json")
        case.raw["elements"].reverse()
        reordered = capture(case, case.parent, name="reordered_roofs")
        other = case.folder/"other_roofs"
        assembly.build(case.parent, reordered, other, preserve_reviewed=True)
        _, _, repeated = assessment(other/"city.json")
        for left, right in zip(report["placements"], repeated["placements"]):
            self.assertEqual({k: v for k, v in left.items() if k != "scene"},
                             {k: v for k, v in right.items() if k != "scene"})
        bounds = [-.0018, -.0008, .0022, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 100)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        case.raw["elements"].append(dict(type="way", id=606,
            tags=dict(building="roof", height="4.2", min_height="3.9", **{"roof:shape": "flat"}),
            geometry=[dict(lon=x, lat=y) for x, y in [
                (.00195, .0015), (.00201, .0015), (.00201, .00156), (.00195, .00156), (.00195, .0015)]]))
        cache = capture(case, first/"city.json", bounds, name="next_roofs")
        second = case.folder/"second_roofs"
        assembly.build(first/"city.json", cache, second, preserve_reviewed=True)
        city, _, current = assessment(second/"city.json")
        self.assertEqual(current["retained_roofs"], 4)
        self.assertEqual(current["added_roofs"], 1)
        old_rows = read_json(asset_path(first/"city.json", a["mapped_open_roofs"]))["placements"]
        rows = read_json(asset_path(second/"city.json", city["mapped_open_roofs"]))["placements"]
        self.assertEqual(rows[:4], old_rows)
        native.preservation(first/"city.json", second/"city.json")

    def test_native_proof_rejects_missing_assessment_extra_layers_and_rehashed_forged_assets(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        output = case.folder/"proof_roofs"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        path = output/"city.json"
        city, record, report = assessment(path)
        family = city["mapped_open_roofs"]
        stage = record["new_area_roofs"]["assessment"]
        scene = report["placements"][0]["scene"]
        relatives = [family, stage, scene, city["expansion"]]
        originals = {relative: (output/relative).read_bytes() for relative in relatives}
        manifest = path.read_bytes()
        for mode in ("missing", "extra", "forged"):
            with self.subTest(mode=mode):
                try:
                    changed = copy.deepcopy(city)
                    expansion = read_json(output/city["expansion"])
                    if mode == "missing":
                        expansion.pop("new_area_roofs")
                    elif mode == "extra":
                        changed["visual_layers"].append(copy.deepcopy(changed["visual_layers"][-1]))
                    else:
                        gltf = read_json(output/scene)
                        gltf["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"] = [.9, .1, .1, 1]
                        write_json(output/scene, gltf)
                        altered_hash = digest(output/scene)
                        for relative in (stage, family):
                            metadata = read_json(output/relative)
                            next(row for row in metadata["placements"] if row["scene"] == scene)["scene_sha256"] = altered_hash
                            write_json(output/relative, metadata)
                        expansion["new_area_roofs"]["assessment_sha256"] = digest(output/stage)
                    write_json(output/city["expansion"], expansion)
                    for relative in relatives:
                        changed["files"][relative] = digest(output/relative)
                    write_json(path, changed)
                    validate(path)
                    with self.assertRaisesRegex(ValueError, "roof"):
                        native.preservation(case.parent, path)
                finally:
                    for relative, payload in originals.items():
                        (output/relative).write_bytes(payload)
                    path.write_bytes(manifest)

    def test_coordinator_resume_and_export_include_the_same_additive_roof_proof(self):
        case = fixture(self)
        job = case.folder/"new_roof_job"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.expand(case.parent, BOUNDS, job, allow_download=True, preserve_reviewed=True)
        self.assertEqual(state["status"], "candidate_ready")
        output = case.folder/"job_roofs"
        path = generator.export(job, output)
        _, _, report = assessment(path)
        self.assertEqual(report["added_roofs"], 2)
        before = generator.tree_hashes(output)
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            generator.resume(job)
        self.assertEqual(before, generator.tree_hashes(output))
        native.preservation(case.parent, path)

    def test_new_proof_dependencies_are_part_of_receipt_freshness(self):
        case = fixture(self)
        root = case.folder/"fingerprint"
        for relative in native.VERIFIER_FILES:
            target = root/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("synthetic verifier input", encoding="utf-8")
        before = native.verifier_state(root)
        for relative in ("tools/map_roof_additions.py", "tools/city_open_roofs.py", "config/open_roofs.json"):
            target = root/relative
            target.write_text("changed", encoding="utf-8")
            self.assertNotEqual(before, native.verifier_state(root))
            target.write_text("synthetic verifier input", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()

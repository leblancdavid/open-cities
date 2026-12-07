import copy
import unittest
from unittest.mock import patch

from tests.test_city_open_roofs import fixture as source_fixture
from tools import city_open_roofs as roofs
from tools import map_acquisition as acquisition, map_expansion_build as assembly, map_generator as generator
from tools import map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.map_finish_preservation import roof_inventory, policy
from tools.reconstruct import read_json, write_json


BOUNDS = [-.0015, -.0007, .0015, .0015]


def fixture(owner, *, pipeline=False, cameras=False):
    case = source_fixture(owner)
    output = case.folder/"roof_parent"
    if pipeline:
        from tools.city_pipeline import build, profile
        cfg = profile()
        cfg["stages"] = {name: name == "scenery_materials" for name in cfg["stages"]}
        profile_path = case.folder/"pipeline_profile.json"
        write_json(profile_path, cfg)
        build(case.parent, output, profile_path, scenery_batch=True)
    else:
        roofs.build(case.parent, output)
    case.parent = output/"city.json"
    if cameras:
        city = validate(case.parent)
        report = read_json(asset_path(case.parent, city["mapped_open_roofs"]))
        city["inspection_views"] = [dict(view, name=f"Retained roof {index+1}")
                                    for index, view in enumerate(roofs.review_views(report))]
        write_json(case.parent, city)
    road = next(row for row in case.raw["elements"] if row["id"] == 100)
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = BOUNDS[0], BOUNDS[2]
    for point in next(row for row in case.raw["elements"] if row["id"] == 102)["geometry"]:
        point["lon"] += .0006
    return case


def capture(case, parent, bounds=BOUNDS, name="roof_capture"):
    with patch.object(acquisition, "download_bbox", side_effect=case.download), \
            patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
        generator.acquire_expansion(parent, bounds, case.folder/name, allow_download=True)
    return generator.export(case.folder/name, case.folder/(name+"_cache"))


class RoofPreservationTests(unittest.TestCase):
    def test_two_roofs_and_unsupported_omissions_survive_explicit_expansion(self):
        case = fixture(self, cameras=True)
        cache = capture(case, case.parent)
        before = generator.tree_hashes(case.parent.parent)
        original = validate(case.parent)
        output = case.folder/"expanded"
        with self.assertRaises(ValueError):
            assembly.build(case.parent, cache, output)
        self.assertFalse(output.exists())
        record = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        self.assertLessEqual(original["files"].items(), city["files"].items())
        self.assertEqual(original["mapped_open_roofs"], city["mapped_open_roofs"])
        self.assertEqual(original["visual_layers"], city["visual_layers"])
        self.assertEqual(original["inspection_views"], city["inspection_views"])
        contract = record["reviewed_preservation"]["finish_contracts"]["mapped_open_roofs"]
        self.assertEqual(contract["retained_source_ids"], ["osm/way/301", "osm/way/302"])
        self.assertEqual(contract["triangles"], 24)
        self.assertFalse(contract["new_roof_geometry"])
        self.assertFalse(contract["supports_verified"])
        self.assertFalse(contract["access_verified"])
        self.assertEqual(record["open_structure_preservation"]["retained_source_ids"],
                         ["osm/way/301", "osm/way/302", "osm/way/303", "osm/way/304"])
        native.preservation(case.parent, candidate)

    def test_pipeline_roof_state_and_choice_rows_continue_together(self):
        case = fixture(self, pipeline=True)
        cache = capture(case, case.parent)
        output = case.folder/"pipeline_expanded"
        record = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        city = validate(output/"city.json")
        contracts = record["reviewed_preservation"]["finish_contracts"]
        self.assertIn("mapped_open_roofs", contracts)
        self.assertIn("pipeline", contracts)
        report = read_json(asset_path(output/"city.json", city["pipeline"]))
        choices = read_json(asset_path(output/"city.json", report["choices"]))
        added = next(row for row in choices["buildings"] if row["id"] == "osm/way/102")
        self.assertEqual(added["status"], "review_required")
        self.assertFalse(added["applied"])
        native.preservation(case.parent, output/"city.json")

    def test_reordered_capture_and_second_expansion_keep_exact_roof_bindings(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        first = case.folder/"first"
        record = assembly.build(case.parent, cache, first, preserve_reviewed=True)
        contract = record["reviewed_preservation"]["finish_contracts"]["mapped_open_roofs"]
        case.raw["elements"].reverse()
        reordered = capture(case, case.parent, name="reordered")
        other = case.folder/"other"
        repeated = assembly.build(case.parent, reordered, other, preserve_reviewed=True)
        self.assertEqual(contract, repeated["reviewed_preservation"]["finish_contracts"]["mapped_open_roofs"])
        bounds = [-.0018, -.0008, .0022, .0018]
        road = next(row for row in case.raw["elements"] if row["id"] == 100)
        road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
        case.raw["elements"].append(dict(type="way", id=103, tags={"building": "yes"}, geometry=[
            dict(lon=x, lat=y) for x, y in [(.00195, .0011), (.00203, .0011),
                (.00203, .00118), (.00195, .00118), (.00195, .0011)]]))
        cache = capture(case, first/"city.json", bounds, name="second")
        second = case.folder/"second_expanded"
        final = assembly.build(first/"city.json", cache, second, preserve_reviewed=True)
        self.assertEqual(contract, final["reviewed_preservation"]["finish_contracts"]["mapped_open_roofs"])
        original, current = validate(first/"city.json"), validate(second/"city.json")
        self.assertLessEqual(original["files"].items(), current["files"].items())
        native.preservation(first/"city.json", second/"city.json")

    def test_tampered_parent_contracts_are_not_accepted_as_preserved_roofs(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        path = asset_path(case.parent, city["mapped_open_roofs"])
        original = path.read_bytes()
        original_city = case.parent.read_bytes()
        for mutation in ("evidence", "support", "recipe", "approval", "descriptor", "omission", "schema"):
            with self.subTest(mutation=mutation):
                changed = copy.deepcopy(city)
                changed_data = copy.deepcopy(data)
                report = read_json(path)
                try:
                    if mutation == "evidence":
                        report["placements"][0]["source_evidence_sha256"] = "0"*64
                    elif mutation == "support":
                        report["placements"][0]["support"]["support_sha256"] = "0"*64
                    elif mutation == "recipe":
                        report["placements"][0]["recipe_sha256"] = "0"*64
                    elif mutation == "approval":
                        report["supports_verified"] = True
                    elif mutation == "descriptor":
                        changed["visual_layers"][0]["translation"][0] += .1
                    elif mutation == "schema":
                        report["placements"][0] = "not a placement record"
                    else:
                        changed_data["skipped"] = [row for row in changed_data["skipped"] if row["id"] != "osm/way/301"]
                    write_json(path, report)
                    changed["files"][city["mapped_open_roofs"]] = digest(path)
                    write_json(case.parent, changed)
                    with self.assertRaisesRegex(ValueError, "open-roof"):
                        roof_inventory(case.parent, changed, changed_data, policy())
                finally:
                    path.write_bytes(original)
                    case.parent.write_bytes(original_city)

    def test_changed_sources_block_but_added_roofs_use_the_scoped_adapter(self):
        for mode in ("changed", "added"):
            with self.subTest(mode=mode):
                case = fixture(self)
                if mode == "changed":
                    next(row for row in case.raw["elements"] if row["id"] == 301)["tags"]["height"] = "4.3"
                else:
                    case.raw["elements"].append(dict(type="way", id=405,
                        tags={"building": "roof", "roof:shape": "flat", "height": "4.2", "min_height": "3.9"},
                        geometry=[dict(lon=x, lat=y) for x, y in [
                            (.0012, .0012), (.00126, .0012), (.00126, .00126), (.0012, .00126), (.0012, .0012)]]))
                cache = capture(case, case.parent)
                before = generator.tree_hashes(case.parent.parent)
                output = case.folder/"blocked"
                if mode == "changed":
                    with self.assertRaises(ValueError):
                        assembly.build(case.parent, cache, output, preserve_reviewed=True, replan=True)
                    self.assertFalse(output.exists())
                else:
                    report = assembly.build(case.parent, cache, output, preserve_reviewed=True, replan=True)
                    self.assertEqual(report["counts"]["added_roofs"], 1)
                    native.preservation(case.parent, output/"city.json")
                self.assertEqual(before, generator.tree_hashes(case.parent.parent))

    def test_native_preservation_requires_the_roof_report_and_inventory(self):
        case = fixture(self)
        cache = capture(case, case.parent)
        output = case.folder/"expanded"
        assembly.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        original_city = candidate.read_bytes()
        changed = copy.deepcopy(city)
        changed.pop("mapped_open_roofs")
        write_json(candidate, changed)
        with self.assertRaisesRegex(ValueError, "finish contract reference"):
            native.preservation(case.parent, candidate)
        candidate.write_bytes(original_city)
        path = asset_path(candidate, city["expansion"])
        report = read_json(path)
        report["reviewed_preservation"]["finish_contracts"]["mapped_open_roofs"]["placements_sha256"] = "0"*64
        write_json(path, report)
        city["files"][city["expansion"]] = digest(path)
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "preservation inventory"):
            native.preservation(case.parent, candidate)

    def test_resumable_expansion_coordinator_exports_the_same_preserved_roofs(self):
        case = fixture(self)
        job = case.folder/"roof_job"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.expand(case.parent, BOUNDS, job, allow_download=True, preserve_reviewed=True)
        self.assertEqual(state["status"], "candidate_ready")
        output = case.folder/"job_export"
        candidate = generator.export(job, output)
        native.preservation(case.parent, candidate)
        before = generator.tree_hashes(output)
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")):
            generator.resume(job)
        self.assertEqual(before, generator.tree_hashes(output))


if __name__ == "__main__":
    unittest.main()

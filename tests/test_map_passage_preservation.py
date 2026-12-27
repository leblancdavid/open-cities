"""Preservation-only review of blocked roads and historical grounded spans."""
import copy
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as fixtures
from tests.test_map_constrained_expansion import BOUNDS, capture
from tools import building_passages, map_expansion_build as assembly, map_native_validation as native
from tools import map_passage_preservation as passages
from tools.city_coverage import inventory as coverage
from tools.city_package import asset_path, digest, validate
from tools.map_expansion import features, source_paths
from tools.reconstruct import read_json, write_json


def fixture(owner, *, legacy=True):
    raw = copy.deepcopy(fixtures.RAW)
    for identity, x in ((500, .00031), (300, -.00031), (400, 0)):
        tags = dict(building="commercial", height="9")
        if identity != 400 and legacy:
            tags.update(bridge="yes", layer="1")
        corners = [(x-.00008, -.00035), (x+.00008, -.00035),
                   (x+.00008, -.00015), (x-.00008, -.00015)]
        raw["elements"].extend([
            dict(type="way", id=identity, tags=tags,
                 geometry=[dict(lon=a, lat=b) for a, b in corners+corners[:1]]),
            dict(type="way", id=identity+1, tags=dict(highway="service", tunnel="building_passage", width="5"),
                 geometry=[dict(lon=x, lat=b) for b in (-.00035, -.00015)])])
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(fixtures, "RAW", raw):
        if legacy:
            # Reproduce a pre-passage import once. All expansion uses the current pipeline.
            with patch.object(building_passages, "is_connector", return_value=False), \
                    patch.object(building_passages, "apply", side_effect=lambda data, source: (data, {}, [])):
                case.setUp()
        else:
            case.setUp()
    case.raw["elements"] = raw["elements"]
    grow(case, BOUNDS)
    return case


def grow(case, bounds):
    case.raw["elements"].reverse()
    line = next(row["geometry"] for row in case.raw["elements"] if row["id"] == 100)
    line[0]["lon"], line[-1]["lon"] = bounds[0], bounds[2]


def read(path):
    city = validate(path)
    return city, read_json(asset_path(path, city["map"]))


class BlockedPassageTests(unittest.TestCase):
    def test_two_grounded_connectors_and_ordinary_blockout_remain_closed_through_repeat(self):
        case = fixture(self)
        parent = case.parent
        old, data = read(parent)
        proof, _ = passages.inventory(parent, old, data)
        self.assertEqual(list(proof["records"]), ["osm/way/301", "osm/way/401", "osm/way/501"])
        self.assertEqual(proof["grounded_connectors"], ["osm/way/300", "osm/way/500"])
        self.assertFalse(proof["access_inferred"] or proof["geometry_generated"] or proof["collision_changed"])
        self.assertTrue(proof["review_required"])
        self.assertEqual(len(proof["capture_views"]), 3)
        with self.assertRaisesRegex(ValueError, "preserve-reviewed"):
            assembly.eligible(parent, old, data)
        for i, bounds in enumerate((BOUNDS, [-.0017, -.0012, .0021, .0018])):
            if i:
                grow(case, bounds)
            cache = capture(case, parent, bounds, f"capture_{i}")
            output = case.folder/f"expanded_{i}"
            report = assembly.build(parent, cache, output, preserve_reviewed=True)
            self.assertEqual(report["blocked_passage_preservation"], proof)
            child = output/"city.json"
            city, after = read(child)
            self.assertEqual(data["skipped"], after["skipped"])
            self.assertEqual(data["buildings"], after["buildings"])
            self.assertFalse(after.get("building_passages"))
            self.assertFalse(set(proof["records"]) & {r["source_feature_id"] for r in after["roads"]})
            rows, _ = coverage(child, city, after)
            self.assertEqual([r["id"] for r in rows if r["basis"] == "legacy_grounded_connector"],
                             proof["grounded_connectors"])
            self.assertEqual(proof["capture_views"], native.capture_plan(child, city, report)[-3:])
            native.preservation(parent, child)
            if i:
                target = asset_path(child, city["expansion"])
                report["blocked_passage_preservation"]["records"].popitem()
                write_json(target, report)
                city["files"][city["expansion"]] = digest(target)
                write_json(child, city)
                with self.assertRaisesRegex(ValueError, "passage preservation inventory"):
                    native.preservation(parent, child)
            parent = child

    def test_modern_omissions_require_the_same_replay_reason_and_affected_building(self):
        case = fixture(self, legacy=False)
        city, data = read(case.parent)
        proof, _ = passages.inventory(case.parent, city, data)
        self.assertEqual(proof["grounded_connectors"], [])
        passages.check_replay(proof, copy.deepcopy(data))
        for field, value in (("reason", "Building passage: unrelated"), ("affected_buildings", [])):
            edited = copy.deepcopy(data)
            edited["skipped"][0][field] = value
            with self.assertRaisesRegex(ValueError, "changed the blocked"):
                passages.check_replay(proof, edited)
        with self.assertRaisesRegex(ValueError, "opened"):
            passages.check_replay(proof, dict(data, roads=[dict(source_feature_id="osm/way/301")]))

    def test_native_verification_requires_matched_views_and_inherited_collision_check(self):
        from tests.test_map_native_validation import NativeValidationTests

        case = fixture(self, legacy=False)
        cache = capture(case, case.parent)
        folder = case.folder/"expanded"
        report = assembly.build(case.parent, cache, folder, preserve_reviewed=True)
        path = folder/"city.json"
        engine = case.folder/"mock_engine.exe"
        engine.write_bytes(b"mock native executable")
        runner = NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.calls, runner.candidate = [], path
        output = case.folder/"native"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(path, engine, output, parent=case.parent)
        receipt_path = output/"verification.json"
        self.assertEqual(native.check(path, engine, receipt_path, case.parent), receipt)
        missing = copy.deepcopy(receipt)
        missing["checks"] = [row for row in receipt["checks"] if row["check"] != "inherited_visuals"]
        write_json(receipt_path, missing)
        with self.assertRaisesRegex(ValueError, "verification"):
            native.check(path, engine, receipt_path, case.parent)
        view = report["blocked_passage_preservation"]["capture_views"][0]
        missing = copy.deepcopy(receipt)
        del missing["artifacts"]["baseline/"+view["name"]+".png"]
        write_json(receipt_path, missing)
        with self.assertRaisesRegex(ValueError, "matched blocked passage"):
            native.check(path, engine, receipt_path, case.parent)
        views = read_json(output/"views.json")
        next(v for v in views if v["name"] == view["name"])["target"][1] += .1
        write_json(output/"views.json", views)
        receipt["artifacts"]["views.json"] = digest(output/"views.json")
        write_json(receipt_path, receipt)
        with self.assertRaisesRegex(ValueError, "matched blocked passage"):
            native.check(path, engine, receipt_path, case.parent)

    def test_rejects_altered_sources_missing_skips_ambiguous_geometry_and_new_work(self):
        case = fixture(self)
        city, data = read(case.parent)
        proof, area = passages.inventory(case.parent, city, data)
        indexed = features(read_json(asset_path(case.parent, source_paths(city)[0])))
        for change in ("new", "removed", "access", "moved", "connector"):
            source = copy.deepcopy(indexed)
            key = "osm/way/301"
            if change == "new":
                source["extra"] = dict(source[key], id="extra")
            elif change == "removed":
                del source[key]
            elif change == "access":
                source[key]["properties"]["access"] = "private"
            elif change == "moved":
                source[key]["geometry"]["coordinates"][0][0][0] += .00001
            else:
                source["osm/way/300"]["properties"]["min_height"] = "5"
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "passage"):
                passages.check_sources(proof, source, data)
        for change in ("omit", "duplicate", "collision", "height", "wing", "override", "road", "ambiguous"):
            before, old = copy.deepcopy(data), copy.deepcopy(city)
            building = next(row for row in before["buildings"] if row["id"] == "osm/way/300")
            if change == "omit":
                before["skipped"].pop()
            elif change == "duplicate":
                before["skipped"].append(before["skipped"][0])
            elif change == "collision":
                building["collision_triangles"].pop()
            elif change == "height":
                building["height_m"] += 1
            elif change == "wing":
                building["passage_ground_triangles"] = []
            elif change == "override":
                old["visual_overrides"].append(dict(building_id=building["id"], original_visual_names=[]))
            elif change == "road":
                before["roads"].append(dict(source_feature_id="osm/way/301"))
            else:
                before["buildings"].append(dict(building, id="extra"))
            with self.subTest(change=change), self.assertRaises(ValueError):
                passages.inventory(case.parent, old, before)
        paving = [[[-2, 0, 19], [2, 0, 19], [2, 0, 38]]]
        road = dict(width_m=3, centerline=[[0, 0, 10], [0, 0, 50]])
        for additions in ((paving, [], [], []), ([], paving, [], []),
                          ([], [], [dict(footprint=paving[0])], []), ([], [], [], [road])):
            with self.assertRaisesRegex(ValueError, "conflicts"):
                passages.check_additions(area, *additions)
        cfg = read_json(passages.ROOT/"config/map_generator.json")
        settings = cfg["capabilities"][passages.CAPABILITY]
        settings["capture_budget"] = 2
        with patch.object(passages, "read_json", side_effect=lambda p: cfg if p.name == "map_generator.json" else read_json(p)):
            sample, _ = passages.inventory(case.parent, city, data)
            self.assertEqual(sample["capture_views"], proof["capture_views"][:2])
            self.assertEqual(sample["uncaptured_source_ids"], ["osm/way/501"])
            settings["maximum_omissions"] = 2
            with self.assertRaisesRegex(ValueError, "Review all 3"):
                passages.inventory(case.parent, city, data)

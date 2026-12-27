"""Offline acquisition and replay of terrain and pedestrian bridge evidence."""
import copy
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as mocked
from tests.test_map_constrained_expansion import BOUNDS, capture, fixture
from tests.test_map_landscape_preservation import expand_again
from tests.test_terrain_elevation import fixture as elevation_fixture, tile_payload
from tools import map_constrained_preservation as constraints, map_expansion_build as assembly
from tools import map_native_validation as native, terrain_elevation as terrain
from tools.city_package import asset_path, digest, validate
from tools.map_expansion import features, source_overlap, source_paths
from tools.reconstruct import read_json, write_json
from tools.terrain_conform import lift
from tools.terrain_surface import resample_for_inheritance


def pedestrian_fixture(owner):
    raw = copy.deepcopy(mocked.RAW)
    for identity, x in ((301, -.00018), (300, .00032)):
        raw["elements"].append(dict(type="way", id=identity, tags=dict(highway="footway", bridge="yes", layer="1"),
                                    geometry=[dict(lon=x, lat=y) for y in (-.00028, -.00014)]))
    with patch.object(mocked, "RAW", raw):
        return fixture(owner, double=True)


class InheritedConstraintsTests(unittest.TestCase):
    def test_terrain_capture_keeps_an_oversized_prior_grid_through_asymmetric_growth(self):
        origin = [10., -10.]
        initial = [9.995, -10.003, 10.002, -9.996]
        payload = tile_payload(90)
        acquire = terrain.acquire

        def offline(*args):
            return acquire(*args, fetch=lambda _: payload)

        with tempfile.TemporaryDirectory() as folder, patch.object(terrain, "acquire", side_effect=offline):
            root = Path(folder)
            prior = offline(initial, origin, root/"initial")
            # Distinct recorded values must be copied, even from the outermost rows.
            prior["heights_m"][0][-1] += .125
            prior["raw_heights_m"][-1][0] += .25
            for i, (bbox, expected) in enumerate((
                    ([9.999, -10.001, 10.004, -9.999], [9.995, -10.003, 10.004, -9.996]),
                    ([9.998, -10.006, 10.004, -9.998], [9.995, -10.006, 10.004, -9.996]))):
                support = resample_for_inheritance(prior, 4)
                saved = copy.deepcopy(prior)
                output = root/str(i)
                with patch.object(terrain, "load_city_state", return_value=(prior, support)):
                    new = terrain.acquire_for_area({"features": []}, bbox, origin, output, previous_city="parent")
                self.assertEqual(prior, saved)
                self.assertEqual(new["provenance"]["bounds_lon_lat"], expected)
                self.assertTrue(source_overlap(prior, new))
                self.assertTrue(source_overlap(prior, new, "raw_heights_m"))
                self.assertEqual(read_json(output/"previous_support.json"), support)
                self.assertEqual(read_json(output/"elevation.json"), new)
                direct = offline(expected, origin, root/("direct"+str(i)))
                self.assertEqual(terrain.SupportGrid(new).heights.shape, terrain.SupportGrid(direct).heights.shape)
                prior = new

    def test_malformed_historical_bounds_and_sample_budget_stop_before_fetch(self):
        old = elevation_fixture()
        old["processing"].update(zoom=12, buffer_m=100)
        with tempfile.TemporaryDirectory() as folder, patch.object(terrain, "load_city_state", return_value=(old, old)):
            for extent, failure in (([.1, .1, .2, .2], "bounds"), ([0, -1, None, 1], "bounds"),
                                    ([-1., -1., 1., 1.], "sample budget")):
                old["provenance"]["bounds_lon_lat"] = extent
                with self.assertRaisesRegex(ValueError, failure), patch("tools.terrain_elevation.urlopen",
                                                                       side_effect=AssertionError("network")):
                    terrain.acquire_for_area({"features": []}, BOUNDS, [0, 0], folder, previous_city="parent")
                self.assertFalse(list(Path(folder).iterdir()))

    def test_partial_tile_history_and_misaligned_samples_cannot_be_published_as_inherited(self):
        prior = elevation_fixture()
        prior["processing"].update(zoom=12, buffer_m=100)
        prior["provenance"]["source_tiles"] = [dict(path="fixture.png", sha256="a"*64)]
        saved = copy.deepcopy(prior)
        with tempfile.TemporaryDirectory() as folder, patch.object(terrain, "load_city_state", return_value=(prior, prior)):
            for change, reason in (("missing", "tiles"), ("changed", "tiles"), ("shifted", "aligned"),
                                   ("short", "aligned")):
                value = copy.deepcopy(prior)
                if change == "missing":
                    value["provenance"]["source_tiles"].clear()
                elif change == "changed":
                    value["provenance"]["source_tiles"][0]["sha256"] = "b"*64
                elif change == "shifted":
                    value["z0"] -= .05
                else:
                    value["heights_m"].pop()
                with self.subTest(change=change), patch.object(terrain, "acquire", return_value=value):
                    with self.assertRaisesRegex(ValueError, reason):
                        terrain.acquire_for_area({"features": []}, BOUNDS, [0, 0], folder, previous_city="parent")
                self.assertFalse(list(Path(folder).iterdir()))
                self.assertEqual(prior, saved)

    def test_only_exact_at_grade_replays_on_both_grids_can_differ(self):
        original = terrain.SupportGrid(elevation_fixture())
        fine = resample_for_inheritance(original.data, 4)
        active = terrain.SupportGrid(fine)
        before = dict(water=dict(source_feature_ids=["pond"]), roads=[])
        after = dict(water=before["water"], roads=[], terrain=dict(support_grid=fine))
        for i, p in enumerate(([1.25, .025, 5], [3, .025, .5])):
            a, b = lift(p, original), lift(p, active)
            self.assertNotEqual(a, b)
            for data, point in ((before, a), (after, b)):
                data["roads"].append(dict(id=str(i), is_bridge=False, width_m=5, centerline=[[0, .025, 0], point]))
        record = dict(retained_road_ids=["0", "1"])
        prior = copy.deepcopy(before)
        constraints.check_replay(record, before, after, original_grid=original)
        self.assertEqual(prior, before)
        with self.assertRaisesRegex(ValueError, "profile"):
            constraints.check_replay(record, before, after)
        for change in ("elevated", "wrong_height", "moved", "width", "bridge", "missing"):
            a, b = copy.deepcopy(before), copy.deepcopy(after)
            point = b["roads"][0]["centerline"][1]
            if change == "elevated":
                for data in (a, b):
                    data["roads"][0]["centerline"][1][1] += .5
            elif change == "wrong_height":
                point[1] = math.nextafter(point[1], 0)
            elif change == "moved":
                point[0] += .001
            elif change == "width":
                b["roads"][0]["width_m"] += .01
            elif change == "bridge":
                for data in (a, b):
                    data["roads"][0]["is_bridge"] = True
            else:
                b["roads"].pop()
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "profile"):
                constraints.check_replay(record, a, b, original_grid=original)

    def test_archived_footbridges_stay_unmodeled_across_reordered_expansions(self):
        case = pedestrian_fixture(self)
        parent = case.parent
        for name in ("first", "repeat"):
            bounds = BOUNDS if name == "first" else expand_again(case)
            cache = capture(case, parent, bounds, name+"_capture")
            output = case.folder/name
            report = assembly.build(parent, cache, output, preserve_reviewed=True)
            proof = report["constrained_preservation"]["unmodeled_footbridges"]
            self.assertEqual(list(proof["source_evidence"]), ["osm/way/300", "osm/way/301"])
            self.assertEqual(proof["retained"], 2)
            self.assertFalse(proof["geometry_generated"])
            self.assertTrue(proof["review_required"])
            path = output/"city.json"
            native.preservation(parent, path)
            city = validate(path)
            data = read_json(asset_path(path, city["map"]))
            self.assertEqual(sum(r.get("is_bridge", False) for r in data["roads"]), 2)
            self.assertFalse(set(proof["source_evidence"]) & {r["source_feature_id"] for r in data["roads"]})
            from tools.city_finish import existing_prop_footprints
            source = features(read_json(asset_path(path, source_paths(city)[0])))
            area = constraints.footbridge_reservation(data, {key: source[key] for key in proof["source_evidence"]})
            self.assertTrue(existing_prop_footprints(path, city).covers(area))
            self.assertTrue(existing_prop_footprints(path, city, reserve_open_structures=False).covers(area))
            missing = copy.deepcopy(city)
            missing["files"].pop(source_paths(city)[0])
            with self.assertRaisesRegex(ValueError, "present and hashed"):
                existing_prop_footprints(path, missing)
            if name == "repeat":
                target = asset_path(path, city["expansion"])
                proof["source_evidence"].popitem()
                write_json(target, report)
                city["files"][city["expansion"]] = digest(target)
                write_json(path, city)
                with self.assertRaisesRegex(ValueError, "inventory"):
                    native.preservation(parent, path)
                with self.assertRaisesRegex(ValueError, "bridge"):
                    existing_prop_footprints(path, city)
            parent = path

    def test_new_changed_repurposed_and_over_budget_footbridges_are_refused(self):
        case = pedestrian_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        source = features(read_json(asset_path(case.parent, source_paths(city)[0])))
        record = constraints.inventory(case.parent, city, data)
        key = "osm/way/300"
        for change in ("removed", "added", "extended", "drivable"):
            edited = copy.deepcopy(source)
            if change == "removed":
                del edited[key]
            elif change == "added":
                edited["other"] = dict(edited[key], id="other")
            elif change == "extended":
                edited[key]["geometry"]["coordinates"][0][0][0] += .00001
            else:
                edited[key]["properties"]["highway"] = "residential"
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "bridge"):
                constraints.check_sources(record, edited)
        with self.assertRaisesRegex(ValueError, "inventory limit"):
            constraints.footbridges(source, data, assembly.ground_box(data), 1)
        with self.assertRaisesRegex(ValueError, "footbridge"):
            constraints.check_unmodeled(record, dict(roads=[dict(source_feature_id=key)]))
        # Test the independent exclusion away from the modeled water buffer.
        line = dict(geometry=dict(type="LineString", coordinates=[[.00047, .00045], [.00049, .00045]]))
        paving = [[[52, 0, -49], [54, 0, -49], [54, 0, -51]]]
        constraints.check_additions(data, [], paving, [])
        with self.assertRaisesRegex(ValueError, "conflict"):
            constraints.check_additions(data, [], paving, [], unmodeled={key: line})
        source[key]["properties"]["tunnel"] = "yes"
        with self.assertRaisesRegex(ValueError, "Unsupported inherited footbridge"):
            constraints.footbridges(source, data, assembly.ground_box(data), 2)

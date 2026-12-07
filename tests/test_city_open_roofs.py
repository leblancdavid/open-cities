import copy
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from tests import test_map_expansion_acquisition as fixtures
from tools import city_open_roofs as roofs
from tools.city_finish import existing_prop_footprints, gltf_triangles
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.map_expansion import source_paths
from tools.map_generator import tree_hashes
from tools.reconstruct import read_json, write_json


def fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    for identity, kind, west in ((301, "roof", -.0004), (302, "carport", -.0002),
                                  (303, "canopy", .00005), (304, "roof", .0003)):
        tags = {"building": kind, "height": "4.2", "min_height": "3.9", "roof:shape": "flat"}
        if identity == 303:
            tags.pop("min_height")
        if identity == 304:
            tags["roof:shape"] = "gabled"
        raw["elements"].append(dict(type="way", id=identity, tags=tags,
            geometry=[dict(lon=x, lat=y) for x, y in
                      [(west, .00024), (west+.00006, .00024), (west+.00006, .00030),
                       (west, .00030), (west, .00024)]]))
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(fixtures, "RAW", raw):
        case.setUp()
    return case


class OpenRoofTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture(self)
        self.source = self.case.parent
        self.output = self.case.folder/"roofs"

    def test_batch_adds_only_dimensioned_shells_and_preserves_all_inherited_content(self):
        before = tree_hashes(self.source.parent)
        original = validate(self.source)
        report = roofs.build(self.source, self.output)
        city_path = self.output/"city.json"
        city = validate(city_path)
        self.assertEqual((report["candidate_count"], report["added_roofs"], len(report["skipped"])), (4, 2, 2))
        self.assertFalse(report["collision_changed"])
        self.assertFalse(report["access_verified"])
        self.assertFalse(report["supports_verified"])
        self.assertTrue(report["review_required"])
        self.assertEqual(city["map"], original["map"])
        self.assertEqual(city["scene"], original["scene"])
        self.assertLessEqual(original["files"].items(), city["files"].items())
        self.assertEqual(tree_hashes(self.source.parent), before)
        reserved = existing_prop_footprints(city_path, city)
        from shapely.geometry import Polygon
        for row in report["placements"]:
            faces = np.asarray(gltf_triangles(self.output/row["scene"], roofs.NODE))
            self.assertEqual(faces.shape, (12, 3, 3))
            self.assertGreater(row["bounds_min"][1], row["support"]["maximum_elevation_m"]+3.8)
            self.assertTrue(reserved.covers(Polygon(row["footprint"])))
        coverage = read_json(self.output/city["detail_coverage"])
        self.assertEqual(sum(row["category"] == "open_roof_visual" for row in coverage["features"]), 2)
        with self.assertRaises(roofs.RoofReviewRequired) as raised:
            roofs.build(city_path, self.case.folder/"no_remaining_roofs")
        self.assertEqual(raised.exception.counts["retained_roofs"], 2)
        self.assertEqual(len(raised.exception.skipped), 2)

    def test_per_pass_and_scan_deferrals_continue_without_replacing_old_shells(self):
        with patch.object(roofs, "MAX_NEW", 1), patch.object(roofs, "MAX_SCAN", 2):
            first = roofs.build(self.source, self.output)
        self.assertEqual(first["added_roofs"], 1)
        self.assertEqual(first["deferred_count"], 1)
        self.assertEqual(first["unscanned_count"], 2)
        self.assertEqual(first["next_source_feature_id"], "osm/way/303")
        old_path = self.output/"city.json"
        old = validate(old_path)
        target = self.case.folder/"continued"
        second = roofs.build(old_path, target)
        final = validate(target/"city.json")
        self.assertEqual(second["retained_roofs"], 1)
        self.assertEqual(second["added_roofs"], 1)
        self.assertEqual(len(second["skipped"]), 2)
        self.assertEqual(second["placements"][0], first["placements"][0])
        self.assertLessEqual(old["files"].items(), final["files"].items())

    def test_reordered_features_keep_anchor_geometry_and_source_pins(self):
        first = roofs.build(self.source, self.output)
        reordered = self.case.folder/"reordered_source"
        source = copy_package(self.source, reordered)
        city = validate(source)
        relative, _ = source_paths(city)
        layout = read_json(reordered/relative)
        layout["features"].reverse()
        write_json(reordered/relative, layout)
        city["files"][relative] = digest(reordered/relative)
        write_json(source, city)
        target = self.case.folder/"reordered_roofs"
        second = roofs.build(source, target)
        for a, b in zip(first["placements"], second["placements"]):
            self.assertEqual({k: v for k, v in a.items() if k != "scene"},
                             {k: v for k, v in b.items() if k != "scene"})
            self.assertEqual(digest(self.output/a["scene"]), digest(target/b["scene"]))

    def test_changed_inherited_dimensions_are_not_silently_rebuilt(self):
        roofs.build(self.source, self.output)
        source = self.output/"city.json"
        city = validate(source)
        relative, _ = source_paths(city)
        layout = read_json(self.output/relative)
        next(row for row in layout["features"] if row["id"] == "osm/way/301")["properties"]["height"] = "4.3"
        write_json(self.output/relative, layout)
        city["files"][relative] = digest(self.output/relative)
        write_json(source, city)
        with self.assertRaisesRegex(ValueError, "evidence, recipe or support changed"):
            roofs.build(source, self.case.folder/"changed_roof")

    def test_shared_scenery_batch_calls_the_same_adapter(self):
        from tools.city_scenery_batch import build
        stages, applied = build(self.source, self.output)
        self.assertIn("mapped_open_roofs", applied)
        row = next(row for row in stages if row["stage"] == "mapped_open_roofs")
        self.assertEqual(row["status"], "applied_with_review")
        self.assertEqual(row["added_roofs"], 2)
        self.assertEqual(len(row["skipped"]), 2)
        city = validate(self.output/"city.json")
        self.assertIn("mapped_open_roofs", city)

    def test_generic_pipeline_batches_roofs_without_retemplating_dem_buildings(self):
        from tools.city_pipeline import build, profile
        cfg = profile()
        cfg["stages"] = {name: name == "scenery_materials" for name in cfg["stages"]}
        path = self.case.folder/"roof_profile.json"
        write_json(path, cfg)
        original = validate(self.source)
        result = build(self.source, self.output, path, scenery_batch=True)
        stage = next(row for row in result["stages"] if row["stage"] == "scenery_batch")
        self.assertIn("mapped_open_roofs", stage["applied"])
        final = validate(self.output/"city.json")
        report = read_json(self.output/final["mapped_open_roofs"])
        self.assertEqual(report["added_roofs"], 2)
        self.assertEqual(len(report["skipped"]), 2)
        self.assertLessEqual(original["files"].items(), final["files"].items())
        self.assertEqual(original["map"], final["map"])
        self.assertEqual(original["visual_overrides"], final["visual_overrides"])

    def test_inherited_transform_and_material_edits_require_review(self):
        report = roofs.build(self.source, self.output)
        source = self.output/"city.json"
        original = source.read_bytes()
        city = validate(source)
        scene = self.output/report["placements"][0]["scene"]
        original_scene = scene.read_bytes()
        try:
            changed = copy.deepcopy(city)
            changed["visual_layers"][0]["translation"][0] += .1
            write_json(source, changed)
            with self.assertRaisesRegex(ValueError, "Inherited open-roof"):
                roofs.build(source, self.case.folder/"moved")
            source.write_bytes(original)
            gltf = read_json(scene)
            gltf["materials"][0]["pbrMetallicRoughness"]["roughnessFactor"] = .25
            write_json(scene, gltf)
            changed = copy.deepcopy(city)
            changed["files"][report["placements"][0]["scene"]] = digest(scene)
            write_json(source, changed)
            with self.assertRaisesRegex(ValueError, "Inherited open-roof"):
                roofs.build(source, self.case.folder/"repainted")
        finally:
            scene.write_bytes(original_scene)
            source.write_bytes(original)

    def test_source_change_during_assembly_never_publishes_a_candidate(self):
        export = roofs.export_gltf
        changed = False

        def concurrent_change(*args, **kwargs):
            nonlocal changed
            result = export(*args, **kwargs)
            if not changed:
                source = read_json(self.source)
                source["name"] += " changed by synthetic concurrency test"
                write_json(self.source, source)
                changed = True
            return result

        with patch.object(roofs, "export_gltf", side_effect=concurrent_change):
            with self.assertRaisesRegex(ValueError, "source changed during assembly"):
                roofs.build(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_missing_archives_are_unassessed_not_zero_eligible_coverage(self):
        with patch.object(roofs, "source_paths", side_effect=ValueError("Synthetic missing source archive")):
            with self.assertRaises(roofs.RoofReviewRequired) as raised:
                roofs.build(self.source, self.output)
        self.assertFalse(raised.exception.counts["source_discovery_complete"])
        self.assertFalse(raised.exception.counts["scan_complete"])
        self.assertFalse(self.output.exists())

    def test_unowned_visual_content_is_retained_without_guessing_envelopes(self):
        city = validate(self.source)
        city["visual_layers"] = [dict(scene=city["scene"], attribution=city["attribution"])]
        write_json(self.source, city)
        before = tree_hashes(self.source.parent)
        with self.assertRaises(roofs.RoofReviewRequired) as raised:
            roofs.build(self.source, self.output)
        self.assertEqual(len(raised.exception.skipped), 4)
        self.assertEqual(raised.exception.counts["added_roofs"], 0)
        self.assertFalse(raised.exception.counts["scan_complete"])
        self.assertEqual(before, tree_hashes(self.source.parent))
        self.assertFalse(self.output.exists())

    def test_no_default_dimensions_or_complex_geometry_are_invented(self):
        city = validate(self.source)
        data = read_json(asset_path(self.source, city["map"]))
        layout, _ = source_paths(city)
        feature = next(row for row in read_json(asset_path(self.source, layout))["features"]
                       if row["id"] == "osm/way/301")
        surface = roofs.TriangleSurface(roofs.ground_faces(self.source, city))
        project = roofs.projection(data["georeference"]["origin_lon_lat"])
        for value in (None, "3 levels", "12 ft", "NaN", "-2"):
            changed = copy.deepcopy(feature)
            changed["properties"]["min_height"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                roofs.shell(changed, project, surface)
        changed = copy.deepcopy(feature)
        changed["geometry"]["coordinates"].append(changed["geometry"]["coordinates"][0])
        with self.assertRaisesRegex(ValueError, "without holes"):
            roofs.shell(changed, project, surface)

    def test_whole_roof_support_rejects_hidden_holes_and_excess_grade(self):
        city = validate(self.source)
        data = read_json(asset_path(self.source, city["map"]))
        layout, _ = source_paths(city)
        feature = next(row for row in read_json(asset_path(self.source, layout))["features"]
                       if row["id"] == "osm/way/301")
        project = roofs.projection(data["georeference"]["origin_lon_lat"])

        def ground(left, right, slope=0):
            a, b, c, d = [[x, slope*x, z] for x, z in
                          [(left, -100), (left, 100), (right, 100), (right, -100)]]
            return [[a, b, c], [a, c, d]]

        hole = roofs.TriangleSurface(ground(-100, -42)+ground(-40, 100))
        steep = roofs.TriangleSurface(ground(-100, 100, .1))
        for surface in (hole, steep):
            with self.assertRaises(ValueError):
                roofs.shell(feature, project, surface)

    def test_overlapping_mapped_roofs_require_review_not_double_geometry(self):
        city = validate(self.source)
        relative, _ = source_paths(city)
        layout = read_json(asset_path(self.source, relative))
        first = next(row for row in layout["features"] if row["id"] == "osm/way/301")
        second = next(row for row in layout["features"] if row["id"] == "osm/way/302")
        second["geometry"] = copy.deepcopy(first["geometry"])
        write_json(self.source.parent/relative, layout)
        city["files"][relative] = digest(self.source.parent/relative)
        write_json(self.source, city)
        with self.assertRaises(roofs.RoofReviewRequired) as raised:
            roofs.build(self.source, self.output)
        self.assertEqual(sum("conflicts" in row["reason"] for row in raised.exception.skipped), 2)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()

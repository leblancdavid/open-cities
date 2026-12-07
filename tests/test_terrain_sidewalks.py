import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Polygon, box
from shapely.geometry import mapping
from shapely.ops import transform

from tests import test_map_expansion_acquisition as acquisition_fixtures
from tests import test_map_native_validation as native_fixtures
from tests.test_city_elevation import river_fixture
from tests.test_placement_surfaces import rectangle
from tests.test_terrain_elevation import fixture as elevation_fixture
from tools import city_terrain_sidewalks as sidewalks, city_pipeline
from tools import city_iterate, map_native_validation as native
from tools.city_lamp_props import sidewalk_faces, Paving, street_placements, policy as lamp_policy
from tools.city_package import asset_path, build as package_city, digest, select, validate
from tools.map_layout import run as layout_city
from tools.placement_surfaces import TriangleSurface
from tools.map_generator import tree_hashes
from tools.reconstruct import ROOT, read_json, write_json


def source_fixture(owner):
    raw = copy.deepcopy(acquisition_fixtures.RAW)
    road = next(row for row in raw["elements"] if row.get("tags", {}).get("highway"))
    road["tags"].update(sidewalk="both", **{"sidewalk:both:width": "4.5", "sidewalk:surface": "concrete"})
    case = acquisition_fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    with patch.object(acquisition_fixtures, "RAW", raw):
        case.setUp()
    owner.addCleanup(case.doCleanups)
    return case


def separate_path_source(source, *, reverse=False):
    city = validate(source)
    map_path = asset_path(source, city["map"])
    data = read_json(map_path)
    for road in data["roads"]:
        road["properties"].pop("sidewalk:both:width", None)
    write_json(map_path, data)
    city["files"][city["map"]] = digest(map_path)
    relative = "sidewalk_paths.geojson"
    path = source.parent/relative
    features = []
    for name, lat, tags in (
        ("south", -.00013, {"width": "2.5"}),
        ("near", -.000075, {"width": "3 m", "surface": "concrete"}),
        ("without_ground", -.00026, {"width": "2.5"}),
        ("unknown", -.00040, {}),
        ("bridge", .00040, {"width": "2.5", "bridge": "yes"}),
        ("conflict", 0, {"width": "2.5"}),
    ):
        coords = [[-.00040, lat], [.00040, lat]]
        features.append(dict(type="Feature", id=f"fixture/sidewalk/{name}",
                             properties=dict(highway="footway", footway="sidewalk", **tags),
                             geometry=dict(type="LineString", coordinates=coords[::-1] if reverse else coords)))
    write_json(path, dict(type="FeatureCollection", features=features[::-1] if reverse else features))
    city["files"][relative] = digest(path)
    city["generation_sources"] = dict(layout=relative)
    write_json(source, city)


def constrained_path_source(folder, *, road_sides=False):
    layout, manifest, cfg = river_fixture()
    water = next(row for row in layout["features"] if row["id"] == "fixture/water")
    for point in water["geometry"]["coordinates"][0]:
        point[0] *= 2.5
    bank_tags = dict(highway="residential", width="7")
    if road_sides:
        bank_tags.update(sidewalk="left", **{"sidewalk:left:width": "4.5"})
        water_road = next(row for row in layout["features"] if row["id"] == "demo/road/east_west")
        water_road["properties"].update(bank_tags)
    layout["features"].append(dict(type="Feature", id="demo/approach/bank", properties=bank_tags,
        geometry=dict(type="LineString", coordinates=[[-.00135, -.00128], [-.00130, -.00128], [.00085, -.00128]])))
    for identity, lo, hi, lat in (
        ("dry_inner", -.00125, -.00072, -.00074),
        ("dry_outer", -.00124, -.00071, -.00096),
        ("near_water", -.00125, -.00072, -.00018),
        ("near_approach", -.00043, .00020, -.00042),
        ("across_water", -.00110, -.00110, 0),
    ):
        points = [[lo, lat], [hi, lat]] if lo != hi else [[lo, -.00035], [hi, .00035]]
        layout["features"].append(dict(type="Feature", id="fixture/path/"+identity,
            properties=dict(highway="footway", footway="sidewalk", width="2.5"),
            geometry=dict(type="LineString", coordinates=points)))
    folder.mkdir()
    manifest["elevation"] = "elevation.json"
    write_json(folder/"input.geojson", layout)
    write_json(folder/"manifest.json", manifest)
    write_json(folder/"elevation.json", elevation_fixture())
    layout_city(folder/"input.geojson", folder/"manifest.json", folder/"layout", cfg)
    package_city(folder/"layout", folder/"city", "constrained_sidewalk_fixture", "Constrained sidewalk fixture")
    return folder/"city/city.json"


def fixture():
    road = dict(id="synthetic/road/line/0", source_feature_id="synthetic/road", width_m=6,
        centerline=[[0, 3, 0], [112, 5.8, 0]], traffic=dict(geometry_reversed_from_source=False),
        properties=dict(highway="residential", sidewalk="both", **{"sidewalk:both:width": "4.5"}))
    return dict(roads=[road], buildings=[]), rectangle(-160, -160, 160, 160)


class TerrainSidewalkGeometryTests(unittest.TestCase):
    def test_constrained_road_side_rejects_a_continuous_but_raised_deck(self):
        limits = sidewalks.policy()["support"]
        ground = TriangleSurface(rectangle(0, 0, 10, 10, sx=0, sz=0, y=0))
        level = TriangleSurface(rectangle(0, 0, 10, 10, sx=0, sz=0, y=.025))
        raised = TriangleSurface(rectangle(0, 0, 10, 10, sx=0, sz=0, y=.18))
        corridor, probe = box(1, 1, 9, 9), box(2, 2, 8, 3)
        self.assertTrue(sidewalks.adjacent_road_qualification(corridor, probe, Polygon(), ground, ground, level, limits))
        with self.assertRaisesRegex(ValueError, "not at grade"):
            sidewalks.adjacent_road_qualification(corridor, probe, Polygon(), ground, ground, raised, limits)

    def test_ground_agreement_detects_an_interior_collision_seam(self):
        a, b, c, d = [0, 0, 0], [10, 0, 0], [10, 0, 10], [0, 0, 10]
        visible = TriangleSurface([[a, b, c], [a, c, d]])
        center = [5, .02, 5]
        physical = TriangleSurface([[a, b, center], [b, c, center], [c, d, center], [d, a, center]])
        area = box(0, 0, 10, 10)
        self.assertTrue(sidewalks.collision_qualification(area, visible, visible, sidewalks.policy()["support"]))
        with self.assertRaisesRegex(ValueError, "ground collision disagree"):
            sidewalks.collision_qualification(area, visible, physical, sidewalks.policy()["support"])

    def test_profile_palette_is_explicit_inferred_style_and_does_not_change_existing_street_defaults(self):
        from tools.city_design import STREET_PALETTE
        data, faces = fixture()
        cfg = sidewalks.policy()
        _, _, geometry = sidewalks.generate(data, faces, Polygon(), cfg)
        self.assertEqual(geometry[0][0][2], cfg["sidewalk_color"])
        self.assertEqual(STREET_PALETTE["sidewalk"], [.67, .65, .59])
        for color in ([1, 1], [float("nan"), .3, .3], [2, .3, .3]):
            with self.assertRaisesRegex(ValueError, "palette"):
                sidewalks.validate_policy(dict(cfg, sidewalk_color=color))

    def test_whole_width_tiles_use_observed_sides_widths_and_exact_graded_support(self):
        data, faces = fixture()
        before = copy.deepcopy(data)
        rows, skipped, geometry = sidewalks.generate(data, faces, Polygon(), sidewalks.policy())
        self.assertEqual(len(rows), 10)
        self.assertEqual(skipped, [])
        self.assertEqual(data, before)
        for row, parts in zip(rows, geometry):
            self.assertAlmostEqual(Polygon(row["footprint"]).area, 16*4.5)
            self.assertEqual(row["observed"]["width_tag"], "sidewalk:both:width")
            self.assertEqual(row["basis"], "mapped_presence_and_width_inferred_alignment_and_finish")
            if row["source_side"] == "left":
                self.assertLess(max(p[1] for p in row["footprint"]), 0) # x=east, z=south.
            else:
                self.assertGreater(min(p[1] for p in row["footprint"]), 0)
            for name, face, _, _ in parts:
                self.assertTrue(name.startswith("sidewalk_"))
                for x, y, z in face:
                    self.assertAlmostEqual(y, 3+.025*x+.01*z+.015)

    def test_source_reversal_order_and_another_map_shape_preserve_source_side_contract(self):
        data, faces = fixture()
        expected = sidewalks.generate(data, faces, Polygon(), sidewalks.policy())
        data["roads"][0]["centerline"].reverse()
        data["roads"][0]["traffic"]["geometry_reversed_from_source"] = True
        self.assertEqual(sidewalks.generate(data, faces[::-1], Polygon(), sidewalks.policy())[0],
                         expected[0])
        data, faces = fixture()
        for point in data["roads"][0]["centerline"]:
            point[0], point[2] = point[2], -point[0]
        other = copy.deepcopy(data["roads"][0])
        other["id"], other["source_feature_id"] = "synthetic/other", "synthetic/other"
        other["properties"]["sidewalk"] = "no"
        data["roads"].append(other)
        a = sidewalks.generate(data, faces, Polygon(), sidewalks.policy())[0]
        data["roads"].reverse()
        self.assertEqual(a, sidewalks.generate(data, faces, Polygon(), sidewalks.policy())[0])
        self.assertTrue(all(max(p[0] for p in row["footprint"]) < 0 for row in a if row["source_side"] == "left"))

    def test_unknown_conflicting_width_side_direction_access_or_structure_never_invents_sidewalks(self):
        for kind in ("presence", "width", "narrow", "separate", "conflict", "direction", "private", "bridge", "tunnel", "surface", "curved"):
            with self.subTest(kind=kind):
                data, faces = fixture()
                road, tags = data["roads"][0], data["roads"][0]["properties"]
                if kind == "presence":
                    tags.pop("sidewalk")
                elif kind == "width":
                    tags.pop("sidewalk:both:width")
                elif kind == "narrow":
                    tags["sidewalk:both:width"] = "1.2"
                elif kind == "separate":
                    tags["sidewalk:both"] = "separate"
                elif kind == "conflict":
                    tags["sidewalk:left"] = "no"
                elif kind == "direction":
                    road["traffic"] = {}
                elif kind == "private":
                    tags["access"] = "private"
                elif kind in ("bridge", "tunnel"):
                    tags[kind] = "yes"
                elif kind == "surface":
                    tags["sidewalk:surface"] = "gravel"
                else:
                    road["centerline"].insert(1, [50, 3, 10])
                rows, skipped, _ = sidewalks.generate(data, faces, Polygon(), sidewalks.policy())
                self.assertEqual(rows, [])
                self.assertTrue(skipped)

    def test_obstacles_holes_overlap_and_steep_support_skip_full_tiles_not_narrow_slivers(self):
        data, faces = fixture()
        rows, skipped, _ = sidewalks.generate(data, faces, box(10.1, -7, 11, -4), sidewalks.policy())
        self.assertEqual(len(rows), 9)
        self.assertTrue(skipped)
        self.assertTrue(all(abs(Polygon(row["footprint"]).area-72) < 1e-8 for row in rows))
        overlap = faces+rectangle(10.1, -7, 11, -4, sx=0, sz=0, y=4)
        self.assertEqual(len(sidewalks.generate(data, overlap, Polygon(), sidewalks.policy())[0]), 9)
        steep = rectangle(-160, -160, 160, 160, sx=.15)
        self.assertEqual(sidewalks.generate(data, steep, Polygon(), sidewalks.policy())[0], [])
        missing = (rectangle(-160, -160, 10.1, 160)+rectangle(11, -160, 160, 160)+
                   rectangle(10.1, -160, 11, -7)+rectangle(10.1, -4, 11, 160))
        self.assertEqual(len(sidewalks.generate(data, missing, Polygon(), sidewalks.policy())[0]), 9)

    def test_tile_triangle_candidate_and_source_budgets_are_finite_and_honest(self):
        data, faces = fixture()
        cfg = sidewalks.policy()
        self.assertEqual(len(sidewalks.generate(data, faces, Polygon(), dict(cfg, maximum_tiles=1))[0]), 1)
        self.assertEqual(sidewalks.generate(data, faces, Polygon(), dict(cfg, triangle_budget=1))[0], [])
        rows, skipped, _ = sidewalks.generate(data, faces, Polygon(), dict(cfg, maximum_candidates=2))
        self.assertEqual(len(rows), 2)
        self.assertTrue(any("search incomplete" in row["reason"] for row in skipped))
        deferred = []
        limited = copy.deepcopy(data)
        limited["roads"].append(dict(copy.deepcopy(data["roads"][0]), id="zz/unscanned"))
        paths = [{"id": "fixture/path/z"}, {"id": "fixture/path/a"}]
        detailed, skipped, _ = sidewalks.generate(limited, faces, Polygon(), dict(cfg, maximum_candidates=2),
                                                   paths=paths, deferred=deferred)
        self.assertEqual(detailed, rows)
        self.assertEqual(skipped, [])
        self.assertEqual(deferred[0]["budget"], "maximum_candidates")
        self.assertEqual(deferred[0]["unscanned_roads"], 1)
        self.assertGreater(deferred[0]["unscanned_slots"], 0)
        self.assertEqual(deferred[1]["unscanned_paths"], 2)
        self.assertEqual(deferred[1]["next_source_path_id"], "fixture/path/a")
        data["roads"].append(copy.deepcopy(data["roads"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            sidewalks.generate(data, faces, Polygon(), cfg)


class TerrainSidewalkPackageTests(unittest.TestCase):
    def setUp(self):
        self.case = source_fixture(self)

    def test_batch_builds_sidewalk_support_before_using_it_for_fixtures(self):
        from tools.city_scenery_batch import build
        source = self.case.parent
        before = validate(source)
        target = self.case.folder/"scenery_batch"
        stages, applied = build(source, target)
        self.assertTrue({"terrain_sidewalks", "lamp_props"} <= applied)
        city = validate(target/"city.json")
        self.assertTrue(before["files"].items() <= city["files"].items())
        self.assertEqual(city["map"], before["map"])
        order = [row["stage"] for row in stages]
        self.assertLess(order.index("terrain_sidewalks"), order.index("lamp_props"))
        lamps = read_json(asset_path(target/"city.json", city["lamp_props"]))
        self.assertGreater(lamps["added_street_count"], 0)
        self.assertTrue(all(row["support"]["method"] == "whole_base_clipped_exported_triangles"
                            for row in lamps["placements"]))

    def test_batch_reports_budget_deferrals_separately_from_unsupported_paths(self):
        from tools.city_scenery_batch import build
        source = self.case.parent
        separate_path_source(source, reverse=True)
        target = self.case.folder/"bounded_sidewalks"
        cfg = dict(sidewalks.policy(), maximum_tiles=1)
        with patch.object(sidewalks, "policy", return_value=cfg):
            stages, applied = build(source, target)
        stage = next(row for row in stages if row["stage"] == "terrain_sidewalks")
        self.assertIn("terrain_sidewalks", applied)
        self.assertEqual(stage["status"], "applied_with_review")
        manifest = target/"city.json"
        city = validate(manifest)
        report = read_json(asset_path(manifest, city["terrain_sidewalks"]))
        self.assertEqual(report["added_tiles"], 1)
        self.assertEqual(stage["deferred"], report["deferred"])
        self.assertTrue(stage["deferred"])
        self.assertTrue(all(row["budget"] == "maximum_tiles" for row in stage["deferred"]))
        self.assertTrue(any(row.get("source_path_id") == "fixture/sidewalk/unknown" for row in stage["skipped"]))
        self.assertFalse(any("budget" in row["reason"] for row in stage["skipped"]))

    def test_batch_reports_missing_width_without_publishing_empty_support(self):
        from tools.city_scenery_batch import build
        source = self.case.parent
        manifest = validate(source)
        path = asset_path(source, manifest["map"])
        data = read_json(path)
        for road in data["roads"]:
            road["properties"].pop("sidewalk:both:width", None)
        write_json(path, data)
        manifest["files"][manifest["map"]] = digest(path)
        relative = "active_layout.geojson"
        path = source.parent / relative
        features = []
        for suffix, lat, tags in (("z", .0001, {"width": "2.5", "surface": "gravel"}), ("a", -.0001, {})):
            features.append(dict(type="Feature", id="fixture/sidewalk/"+suffix,
                                 properties=dict(highway="footway", footway="sidewalk", **tags),
                                 geometry=dict(type="LineString", coordinates=[[-.0004, lat], [.0004, lat]])))
        write_json(path, dict(type="FeatureCollection", features=features))
        manifest["files"][relative] = digest(path)
        manifest["generation_sources"] = dict(layout=relative)
        write_json(source, manifest)
        target = self.case.folder/"unsupported_batch"
        stages, applied = build(source, target)
        self.assertFalse({"terrain_sidewalks", "lamp_props"} & applied)
        sidewalk = next(row for row in stages if row["stage"] == "terrain_sidewalks")
        self.assertEqual(sidewalk["status"], "review_required")
        self.assertTrue(any("Mapped numeric sidewalk width required" in row["reason"] for row in sidewalk["skipped"]))
        evidence = sidewalk["evidence"]
        self.assertEqual(evidence["road_side_evidence_count"], 0)
        self.assertIsNone(evidence["terrain_blocker"])
        self.assertEqual(evidence["separate_paths_count"], 2)
        self.assertEqual(evidence["separate_paths_missing_width_count"], 1)
        self.assertEqual(evidence["source_layout_sha256"], manifest["files"][relative])
        self.assertEqual([row["mapped_width"] for row in evidence["separate_paths_review"]], [None, "2.5"])
        if target.exists():
            self.assertNotIn("terrain_sidewalks", validate(target/"city.json"))

    def test_separate_paths_use_explicit_widths_without_road_fixture_associations(self):
        source = self.case.parent
        separate_path_source(source, reverse=True)
        before = validate(source)
        output = self.case.folder/"separate_walks"
        city_pipeline.build(source, output, scenery_batch=True)
        manifest = output/"city.json"
        city = validate(manifest)
        report = read_json(asset_path(manifest, city["terrain_sidewalks"]))
        expected = {"fixture/sidewalk/near", "fixture/sidewalk/south"}
        self.assertEqual(report["separate_path_candidates"], 6)
        self.assertEqual({row["source_path_id"] for row in report["placements"]}, expected)
        self.assertEqual(report["added_path_tiles"], len(report["placements"]))
        self.assertTrue(all("source_road_id" not in row for row in report["placements"]))
        for row in report["placements"]:
            self.assertAlmostEqual(Polygon(row["footprint"]).area, row["observed"]["width_m"]*16)
        for suffix, reason in (("unknown", "width"), ("bridge", "Grade-separated"), ("conflict", "conflicts"),
                               ("without_ground", "missing exported support")):
            self.assertTrue(any(row.get("source_path_id") == "fixture/sidewalk/"+suffix and reason in row["reason"]
                                for row in report["skipped"]))
        self.assertEqual(len(sidewalks.support_entries(manifest, city)), report["added_path_tiles"])
        self.assertEqual(sidewalks.support_entries(manifest, city, road_only=True), [])
        self.assertFalse(len(sidewalk_faces(manifest, city, road_only=True)))
        self.assertNotIn("lamp_props", city)
        self.assertNotIn("graded_furniture", city)
        self.assertNotIn("graded_wayfinding", city)
        self.assertTrue(before["files"].items() <= city["files"].items())
        self.assertEqual(before["map"], city["map"])

    def test_constrained_paths_publish_only_on_matched_dry_ground(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = constrained_path_source(root/"fixture")
            before = validate(source)
            output = root/"candidate"
            city_pipeline.build(source, output, scenery_batch=True)
            manifest = output/"city.json"
            city = validate(manifest)
            report = read_json(asset_path(manifest, city["terrain_sidewalks"]))
            self.assertEqual({row["source_path_id"] for row in report["placements"]},
                             {"fixture/path/dry_inner", "fixture/path/dry_outer"})
            self.assertTrue(all("ground_collision_qualification" in row["support"] for row in report["placements"]))
            for identity in ("near_water", "near_approach", "across_water"):
                self.assertTrue(any(row.get("source_path_id") == "fixture/path/"+identity
                                    and "protected water" in row["reason"] for row in report["skipped"]))
            self.assertFalse(sidewalks.support_entries(manifest, city, road_only=True))
            self.assertTrue(before["files"].items() <= city["files"].items())
            self.assertEqual(before["map"], city["map"])

    def test_constrained_road_side_adds_only_dry_at_grade_road_tiles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = constrained_path_source(root/"fixture", road_sides=True)
            before = validate(source)
            output = root/"candidate"
            city_pipeline.build(source, output, scenery_batch=True)
            manifest = output/"city.json"
            city = validate(manifest)
            report = read_json(asset_path(manifest, city["terrain_sidewalks"]))
            road_tiles = [row for row in report["placements"] if "source_road_id" in row]
            self.assertGreater(len(road_tiles), 1)
            self.assertEqual({row["source_feature_id"] for row in road_tiles}, {"demo/approach/bank"})
            self.assertTrue(all("adjacent_road" in row["support"] for row in road_tiles))
            self.assertEqual(len(sidewalks.support_entries(manifest, city, road_only=True)), len(road_tiles))
            self.assertTrue(any(row.get("anchor_id", "").startswith("demo/road/east_west/") and
                                "protected water" in row["reason"] for row in report["skipped"]))
            self.assertTrue(before["files"].items() <= city["files"].items())
            self.assertEqual(before["map"], city["map"])

    def test_additive_package_materials_coverage_and_existing_fixture_kit_support(self):
        source = read_json(self.case.parent)
        source["redistribution_approved"] = True
        write_json(self.case.parent, source)
        before = tree_hashes(self.case.parent.parent)
        old = validate(self.case.parent)
        output = self.case.folder / "sidewalks"
        report = sidewalks.build(self.case.parent, output)
        city = validate(output / "city.json")
        self.assertGreater(report["added_tiles"], 0)
        self.assertFalse(report["collision_changed"])
        self.assertFalse(report["legal_access_verified"])
        self.assertTrue(report["review_required"])
        self.assertFalse(city["redistribution_approved"])
        self.assertEqual(before, tree_hashes(self.case.parent.parent))
        for relative, value in old["files"].items():
            self.assertEqual(digest(output / relative), value)
        self.assertEqual(city["map"], old["map"])
        self.assertEqual(city["scene"], old["scene"])
        self.assertEqual(city["visual_overrides"], old["visual_overrides"])
        self.assertIn(city["detail_coverage"], city["files"])
        self.assertEqual(len(sidewalks.support_entries(output / "city.json", city)), report["added_tiles"])
        coverage = read_json(asset_path(output / "city.json", city["scenery_finish"]))
        self.assertFalse(coverage["review_required"])
        data = read_json(asset_path(output / "city.json", city["map"]))
        placed, _ = street_placements(data, Paving(sidewalk_faces(output / "city.json", city)), Polygon(), [], lamp_policy())
        self.assertTrue(placed)
        with self.assertRaisesRegex(ValueError, "already recorded"):
            sidewalks.build(output / "city.json", self.case.folder / "duplicate")

    def test_opt_in_pipeline_stage_and_legacy_profile_default_do_not_modify_frozen_recipe(self):
        cfg = city_pipeline.profile()
        cfg["stages"] = {key: False for key in cfg["stages"]}
        cfg["stages"].pop("terrain_sidewalks")
        path = self.case.folder / "legacy_profile.json"
        write_json(path, cfg)
        before = path.read_bytes()
        self.assertIs(city_pipeline.profile(path)["stages"]["terrain_sidewalks"], False)
        self.assertEqual(path.read_bytes(), before)
        cfg["stages"]["terrain_sidewalks"] = True
        write_json(path, cfg)
        output = self.case.folder / "pipeline"
        report = city_pipeline.build(self.case.parent, output, path)
        city = validate(output / "city.json")
        self.assertIn("terrain_sidewalks", city)
        stage = next(row for row in report["stages"] if row["stage"] == "terrain_sidewalks")
        self.assertEqual(stage["status"], "review_required")
        self.assertEqual(city["files"][city["map"]], validate(self.case.parent)["files"][validate(self.case.parent)["map"]])

    def test_failed_material_audit_never_publishes_or_overwrites_source(self):
        output = self.case.folder / "failed"
        before = tree_hashes(self.case.parent.parent)
        with patch.object(sidewalks, "audit", side_effect=ValueError("synthetic coverage failure")):
            with self.assertRaisesRegex(ValueError, "coverage failure"):
                sidewalks.build(self.case.parent, output)
        self.assertFalse(output.exists())
        self.assertEqual(before, tree_hashes(self.case.parent.parent))

    def test_active_source_greenery_reserves_tiles_instead_of_using_historical_layout(self):
        from tools.city_scenery import projection
        original = validate(self.case.parent)
        data = read_json(asset_path(self.case.parent, original["map"]))
        baseline = sidewalks.build(self.case.parent, self.case.folder / "baseline")
        target = baseline["placements"][0]
        park = Polygon(target["footprint"])
        geographic = transform(projection(data["georeference"]["origin_lon_lat"], inverse=True), park)
        relative = "active_layout.geojson"
        path = self.case.parent.parent / relative
        write_json(path, dict(type="FeatureCollection", features=[
            dict(type="Feature", id="synthetic/park", properties=dict(leisure="park"), geometry=mapping(geographic))]))
        original["files"][relative] = digest(path)
        original["generation_sources"] = dict(layout=relative)
        write_json(self.case.parent, original)
        report = sidewalks.build(self.case.parent, self.case.folder / "protected_park")
        self.assertNotIn(target["anchor_id"], {row["anchor_id"] for row in report["placements"]})
        self.assertTrue(all(not Polygon(row["footprint"]).intersects(park) for row in report["placements"]))

    def test_actual_imported_road_flare_is_reserved_beyond_nominal_road_width(self):
        city = validate(self.case.parent)
        path = asset_path(self.case.parent, city["map"])
        data = read_json(path)
        baseline = sidewalks.build(self.case.parent, self.case.folder / "before_flare")
        target = baseline["placements"][0]
        ring = target["footprint"]
        center = Polygon(ring).centroid
        data["road_collision_faces"].append([
            [center.x-.5, 0, center.y-.5], [center.x+.5, 0, center.y-.5], [center.x, 0, center.y+.5]])
        write_json(path, data)
        city["files"][city["map"]] = digest(path)
        write_json(self.case.parent, city)
        result = sidewalks.build(self.case.parent, self.case.folder / "after_flare")
        self.assertNotIn(target["anchor_id"], {row["anchor_id"] for row in result["placements"]})

    def test_backing_report_or_layer_changes_are_not_accepted_as_fixture_support(self):
        output = self.case.folder / "sidewalks"
        sidewalks.build(self.case.parent, output)
        manifest = output / "city.json"
        city = validate(manifest)
        original = copy.deepcopy(city)
        next(entry for entry in city["visual_layers"] if entry.get("kind") == "terrain_sidewalk_support")["translation"][1] += 1
        write_json(manifest, city)
        with self.assertRaisesRegex(ValueError, "descriptor"):
            sidewalk_faces(manifest, city)
        city = original
        city["visual_layers"].append(copy.deepcopy(city["visual_layers"][0]))
        with self.assertRaisesRegex(ValueError, "inventory"):
            sidewalks.support_entries(manifest, city)

    def test_native_zero_exit_without_typed_support_evidence_cannot_approve_tiles(self):
        output = self.case.folder / "sidewalks"
        sidewalks.build(self.case.parent, output)
        candidate = output / "city.json"
        runner = native_fixtures.NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        runner.candidate = candidate
        def missing(command, **kwargs):
            if "res://tests/godot_terrain_sidewalks_smoke.gd" in command:
                import subprocess
                return subprocess.CompletedProcess(command, 0)
            return runner.run_engine(command, **kwargs)
        review = self.case.folder / "native_missing_evidence"
        with patch.object(native.subprocess, "run", side_effect=missing):
            with self.assertRaisesRegex(ValueError, "sidewalk evidence"):
                native.verify(candidate, runner.engine, review)
        self.assertFalse(read_json(review / "verification.json")["passed"])
        review = self.case.folder / "native_good"
        with patch.object(native.subprocess, "run", side_effect=runner.run_engine):
            receipt = native.verify(candidate, runner.engine, review)
        native.check(candidate, runner.engine, review / "verification.json")
        receipt["checks"] = [row for row in receipt["checks"] if row["check"] != "terrain_sidewalks"]
        write_json(review / "verification.json", receipt)
        with self.assertRaisesRegex(ValueError, "stale"):
            native.check(candidate, runner.engine, review / "verification.json")

    def test_selected_iteration_scope_and_promotion_require_native_sidewalk_evidence(self):
        from tools.city_pipeline import copy_package
        root = self.case.folder / "iteration"
        source = copy_package(self.case.parent, root / "cities/source")
        select(source, root)
        write_json(root / "config/mapillary.json", read_json(ROOT / "config/mapillary.json"))
        output = root / "cities/candidate"
        with patch.object(city_pipeline, "build") as unrelated:
            result = city_iterate.build(output, root=root, terrain_sidewalks=True)
        unrelated.assert_not_called()
        self.assertTrue(result["enabled"]["terrain_sidewalks"])
        self.assertEqual(read_json(root / "city.local.json")["city"], "res://cities/source/city.json")
        candidate = output / "city.json"
        receipt = dict(kind="CITY_ITERATION_VERIFICATION", passed=True, candidate_sha256=digest(candidate),
            source_city_sha256=digest(source), runtime_sha256=city_iterate.runtime_state(root),
            checks=[dict(check=label, passed=True) for label in ("import", "drive", "baseline", "candidate")])
        path = root / "work/missing.json"
        write_json(path, receipt)
        with self.assertRaisesRegex(ValueError, "mapped sidewalk"):
            city_iterate.promote(candidate, path, True, root)
        receipt["checks"].append(dict(check="terrain_sidewalks", passed=True))
        write_json(path, receipt)
        with self.assertRaisesRegex(ValueError, "inherited sidewalk preservation"):
            city_iterate.promote(candidate, path, True, root)

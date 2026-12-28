import copy
import math
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from shapely.geometry import Point, Polygon

from tests import test_map_expansion_acquisition as acquisition
from tests.test_map_sidewalk_preservation import BOUNDS, capture
from tests.test_map_street_height_iteration import altered, inventory
from tests.test_terrain_elevation import fixture
from tools.building_passages import apply
from tools.city_building_passages import build, inherited_passage_entries, recover_source_archive, verify_preservation
from tools.city_package import asset_path, build as package, digest, select, selected_manifest, validate
from tools.fetch_osm import normalize
from tools import city_iterate, city_pipeline, map_expansion_build as expansion, map_native_validation as native
from tools.map_layout import EARTH_RADIUS, build_layout, run
from tools.reconstruct import ROOT, read_json, write_json
from tools.scenery_materials import audit
from tools.terrain_foundations import isolate_passage_candidates


def source(combined=False, angle=0):
    scale = 180/(EARTH_RADIUS*math.pi)

    def coordinates(points):
        return [[scale*(x*math.cos(angle)-z*math.sin(angle)),
                 -scale*(x*math.sin(angle)+z*math.cos(angle))] for x, z in points]

    def road(identity, points, **tags):
        return dict(id=identity, properties=dict(highway="residential", width="8", **tags),
                    geometry=dict(type="LineString", coordinates=coordinates(points)))

    tags = dict(building="commercial", height="20") if combined else {
        "building:part": "yes", "bridge": "yes", "layer": "1", "height": "10", "min_height": "6"}
    features = [road("south", [(0, 70), (0, 7)]),
                road("passage", [(0, 7), (0, -7)], tunnel="building_passage"),
                road("north", [(0, -7), (0, -64)]),
                road("true-tunnel", [(18, 16), (18, -12)], tunnel="yes"),
                dict(id="unrelated", properties=dict(building="yes"), geometry=dict(type="Polygon", coordinates=[
                    coordinates([(22, 15), (34, 15), (34, 30), (22, 30), (22, 15)])])),
                dict(id="building", properties=tags, geometry=dict(type="Polygon", coordinates=[
                    coordinates([(-16, -6), (16, -6), (16, 6), (-16, 6), (-16, -6)])]))]
    return dict(type="FeatureCollection", features=features)


def foundation_candidate_layout():
    layout = source(combined=True)
    for feature in copy.deepcopy(layout["features"]):
        if feature["id"] not in {"south", "passage", "north", "building"}:
            continue
        feature["id"] += "-second"
        geometry = feature["geometry"]
        rings = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
        for ring in rings:
            for point in ring:
                point[0] -= .00055
        layout["features"].insert(0, feature)
    return layout


def passage_expansion_fixture(owner, *, local_span=False, via_iteration=False, split_blockouts=False):
    raw = copy.deepcopy(acquisition.RAW)
    scale = 180/(EARTH_RADIUS*math.pi)

    def way(identity, points, tags):
        return dict(type="way", id=identity, tags=tags,
                    geometry=[dict(lon=x*scale, lat=-z*scale) for x, z in points])

    for identity, z in ((300, 19), (400, 46)):
        road = dict(highway="residential", width="8")
        span = {"building:part": "yes", "bridge": "yes", "layer": "1"}
        if split_blockouts:
            span = {"building": "commercial", "height": "20"}
        elif identity != 300 or not local_span:
            span.update(height="10", min_height="6")
        raw["elements"].extend([
            way(identity, [(-45, z), (-7, z)], road),
            way(identity+1, [(-7, z), (7, z)], dict(road, tunnel="building_passage")),
            way(identity+2, [(7, z), (45, z)], road),
            way(identity+3, [(-6, z-10), (6, z-10), (6, z+10), (-6, z+10), (-6, z-10)], span),
        ])
    case = acquisition.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(acquisition, "RAW", raw):
        case.setUp()
    if local_span or split_blockouts:
        if via_iteration:
            root = case.folder/"project"
            case.parent = city_pipeline.copy_package(case.parent, root/"cities/source")
            (root/"config").mkdir()
            shutil.copyfile(ROOT/"config/mapillary.json", root/"config/mapillary.json")
            select(case.parent, root)
        plan_path = case.folder/"modeled_span.json"
        if split_blockouts:
            selection = {f"osm/way/{identity+1}": dict(mode="split_blockout", building_id=f"osm/way/{identity+3}",
                         clearance_m=5.2, span_height_m=4, side_margin_m=1, basis="synthetic fixture")
                         for identity in (300, 400)}
        else:
            selection = {"osm/way/301": dict(mode="mapped_span", building_id="osm/way/303",
                                              clearance_m=5.2, span_height_m=4, basis="synthetic fixture")}
        write_json(plan_path, dict(schema_version=1, source_city_sha256=digest(case.parent), passages=selection))
        if via_iteration:
            output = root/"cities/modeled_parent"
            city_iterate.build(output, root=root, passage_plan=plan_path)
            if selected_manifest(root) != case.parent:
                raise AssertionError("Passage iteration changed the fixture selection.")
        else:
            output = case.folder/"modeled_parent"
            build(case.parent, plan_path, output)
        case.parent = output/"city.json"
    case.raw["elements"][1:] = reversed(case.raw["elements"][1:])
    return case, capture(case, case.parent, BOUNDS, "passages")


class BuildingPassageTests(unittest.TestCase):
    def setUp(self):
        self.manifest = read_json(ROOT/"examples/map_fixture/manifest.json")
        self.cfg = read_json(ROOT/"config/map.json")

    def test_mapped_span_on_real_exported_grade_and_stable_feature_order(self):
        for angle in (0, .61):
            with self.subTest(angle=angle):
                layout = source(angle=angle)
                surfaces, data = build_layout(layout, self.manifest, self.cfg, fixture(.02))
                passage, = data["building_passages"]
                self.assertEqual(passage["basis"], "mapped_polygon_and_dimensions")
                self.assertGreater(passage["minimum_modeled_clearance_m"], 4.5)
                self.assertAlmostEqual(passage["top_y"]-passage["underside_y"], 4)
                self.assertNotIn("building", [b["id"] for b in data["buildings"]])
                self.assertIn("true-tunnel", [r["id"] for r in data["skipped"]])
                self.assertNotIn("passage", [r["id"] for r in data["skipped"]])
                self.assertTrue(any(name.startswith("Passage_glazing_") for name, *_ in surfaces))
                self.assertTrue(any(Polygon([(p[0], p[2]) for p in face]).covers(Point(0, 0))
                                    for face in data["road_collision_faces"]))
                layout["features"].reverse()
                self.assertEqual(build_layout(layout, self.manifest, self.cfg, fixture(.02))[1], data)
                layout["features"].append(dict(id="extension", properties=dict(highway="residential"),
                    geometry=dict(type="LineString", coordinates=[[.0008, -.001], [.0011, -.001]])))
                _, expanded = build_layout(layout, self.manifest, self.cfg, fixture(.02),
                                           terrain_state=data["terrain"]["support_grid"])
                self.assertEqual(expanded["building_passages"], data["building_passages"])

    def test_incomplete_or_restricted_passage_is_reported(self):
        layout = source()
        del layout["features"][-1]["properties"]["min_height"]
        _, data = build_layout(layout, self.manifest, self.cfg)
        self.assertNotIn("building_passages", data)
        self.assertIn("min_height", next(r["reason"] for r in data["skipped"] if r["id"] == "passage"))
        self.assertNotIn("building", [r["id"] for r in data["buildings"]])
        layout = source()
        layout["features"][1]["properties"]["motor_vehicle"] = "no"
        _, data = build_layout(layout, self.manifest, self.cfg)
        self.assertNotIn("building_passages", data)
        self.assertIn("restricted", next(r["reason"] for r in data["skipped"] if r["id"] == "passage"))

    def test_dem_build_isolates_two_candidate_foundations_without_changing_collision(self):
        layout = foundation_candidate_layout()
        elevation = fixture()
        baseline = build_layout(layout, self.manifest, self.cfg, elevation)[1]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_json(root/"input.geojson", layout)
            write_json(root/"source.json", dict(self.manifest, elevation="elevation.json"))
            write_json(root/"elevation.json", elevation)
            run(root/"input.geojson", root/"source.json", root/"layout", self.cfg)
            data = read_json(root/"layout/map.json")
            self.assertEqual(data["road_collision_faces"], baseline["road_collision_faces"])
            self.assertEqual(data["ground_collision_faces"], baseline["ground_collision_faces"])
            owned = {}
            for row, original in zip(data["buildings"], baseline["buildings"]):
                name = row["foundation"].pop("scene_mesh", None)
                if name:
                    owned[row["id"]] = name
                self.assertEqual(row, original)
            self.assertEqual(set(owned), {"building", "building-second"})
            self.assertEqual(len(set(owned.values())), 2)
            gltf = read_json(root/"layout/corner.gltf")
            self.assertTrue({*owned.values(), "Foundation_concrete"} <= {node["name"] for node in gltf["nodes"]})
            package(root/"layout", root/"city", "foundation_ownership", "Foundation ownership fixture")
            finish = audit(root/"city/city.json")
            self.assertFalse(finish["review_required"])
            self.assertEqual({row["material_name"]: row["selection"]["material"] for row in finish["assignments"]
                              if row["material_name"] in owned.values()},
                             {name: "concrete_cast" for name in owned.values()})

    def test_ambiguous_foundation_identity_stays_shared(self):
        buildings = [dict(id=identity, foundation=dict(material_role="Foundation_concrete"))
                     for identity in ("osm/way/1", "osm_way_1")]
        report = dict(buildings=buildings, skipped=[dict(reason="Building passage: review",
                                                       affected_buildings=["osm/way/1"])])
        surfaces = [("foundation_osm_way_1_0", [], [], True)]
        self.assertEqual(isolate_passage_candidates(surfaces, report), (surfaces, {}))
        self.assertTrue(all("scene_mesh" not in row["foundation"] for row in buildings))

    def test_two_dem_splits_replace_only_owned_foundations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_json(root/"input.geojson", foundation_candidate_layout())
            write_json(root/"source.json", dict(self.manifest, elevation="elevation.json"))
            write_json(root/"elevation.json", fixture())
            run(root/"input.geojson", root/"source.json", root/"layout", self.cfg)
            package(root/"layout", root/"source", "dem_split_fixture", "DEM split fixture")
            parent = root/"source/city.json"
            old = validate(parent)
            baseline = read_json(asset_path(parent, old["map"]))
            selection = {f"passage{suffix}": dict(mode="split_blockout", building_id=f"building{suffix}",
                                                   clearance_m=5.2, span_height_m=3.2, side_margin_m=1,
                                                   basis="synthetic fixture")
                         for suffix in ("", "-second")}
            plan_path = root/"split_plan.json"
            write_json(plan_path, dict(schema_version=1, source_city_sha256=digest(parent), passages=selection))
            report = build(parent, plan_path, root/"split")
            candidate = root/"split/city.json"
            city = validate(candidate)
            verify_preservation(parent, candidate, old, city)
            self.assertLessEqual(old["files"].items(), city["files"].items())
            self.assertEqual({row["source_feature_id"] for row in report["placements"]}, set(selection))
            data = read_json(asset_path(candidate, city["map"]))
            self.assertEqual(data["ground_collision_faces"], baseline["ground_collision_faces"])
            self.assertEqual(data["road_collision_faces"][:len(baseline["road_collision_faces"])],
                             baseline["road_collision_faces"])
            for before, after in zip(baseline["buildings"], data["buildings"]):
                if before["id"] not in {"building", "building-second"}:
                    self.assertEqual(before, after)
                    continue
                foundation = copy.deepcopy(before["foundation"])
                self.assertIn(foundation.pop("scene_mesh"), report["replaced_meshes"])
                self.assertEqual(after["foundation"], foundation)
                span = next(row for row in report["placements"] if row["building_id"] == before["id"])
                x, _, z = span["span_probe"]
                self.assertFalse(any(Polygon([(p[0], p[2]) for p in face]).covers(Point(x, z))
                                     for face in after["passage_ground_triangles"]))
            scene = read_json(asset_path(candidate, city["scene"]))
            self.assertTrue(any(node["name"] == "Foundation_concrete" and "mesh" in node for node in scene["nodes"]))
            finish = read_json(asset_path(candidate, city["scenery_finish"]))
            self.assertFalse(finish["review_required"])
            self.assertTrue(any(row["material_name"] == "Passage_foundation"
                                and row["selection"]["material"] == "concrete_cast"
                                for row in finish["assignments"]))

            # A legacy shared batch cannot be claimed for replacement.
            baseline["buildings"][0]["foundation"].pop("scene_mesh")
            map_path = asset_path(parent, old["map"])
            write_json(map_path, baseline)
            old["files"][old["map"]] = digest(map_path)
            write_json(parent, old)
            write_json(plan_path, dict(schema_version=1, source_city_sha256=digest(parent), passages=selection))
            with self.assertRaisesRegex(ValueError, "requires its own generated"):
                build(parent, plan_path, root/"unsupported")
            self.assertFalse((root/"unsupported").exists())

    def test_at_grade_expansion_preserves_two_resolved_mapped_passages(self):
        case, cache = passage_expansion_fixture(self)
        city = validate(case.parent)
        original = read_json(asset_path(case.parent, city["map"]))
        self.assertEqual({row["source_feature_id"] for row in original["building_passages"]},
                         {"osm/way/301", "osm/way/401"})
        output = case.folder/"expanded_passages"
        expansion.build(case.parent, cache, output)
        candidate = output/"city.json"
        new_city = validate(candidate)
        self.assertLessEqual(city["files"].items(), new_city["files"].items())
        map_path = asset_path(candidate, new_city["map"])
        result = read_json(map_path)
        self.assertEqual(original["building_passages"], result["building_passages"])
        self.assertGreater(len(result["road_collision_faces"]), len(original["road_collision_faces"]))
        native.preservation(case.parent, candidate)

        result["building_passages"][0]["collision_faces"].pop()
        write_json(map_path, result)
        new_city["files"][new_city["map"]] = digest(map_path)
        write_json(candidate, new_city)
        with self.assertRaisesRegex(ValueError, "overhead collision changed"):
            native.preservation(case.parent, candidate)

        unresolved = next(way for way in case.raw["elements"] if way["id"] == 303)
        added = copy.deepcopy(unresolved)
        added["id"] = 503
        for point in added["geometry"]:
            point["lon"] += .001
        case.raw["elements"].append(added)
        new_cache = capture(case, case.parent, BOUNDS, "new_connector")
        with self.assertRaisesRegex(ValueError, "New or unresolved building connectors"):
            expansion.build(case.parent, new_cache, case.folder/"unsupported")

    def test_reviewed_mapped_span_replays_archived_local_dimensions(self):
        case, cache = passage_expansion_fixture(self, local_span=True)
        old = validate(case.parent)
        original = read_json(asset_path(case.parent, old["map"]))
        self.assertEqual([row["basis"] for row in original["building_passages"]],
                         ["mapped_polygon_and_dimensions", "local_inferred_dimensions"])
        output = case.folder/"expanded_modeled_spans"
        with self.assertRaisesRegex(ValueError, "requires preserve-reviewed"):
            expansion.build(case.parent, cache, output)
        expansion.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        self.assertEqual(city["building_passages"], old["building_passages"])
        self.assertEqual(city["visual_layers"], old["visual_layers"])
        self.assertLessEqual(old["files"].items(), city["files"].items())
        expanded = read_json(asset_path(candidate, city["map"]))
        self.assertEqual(expanded["building_passages"], original["building_passages"])
        native.preservation(case.parent, candidate)

        city.pop("building_passages")
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "passage records or overhead collision changed"):
            native.preservation(case.parent, candidate)

    def test_expansion_archives_scoped_passage_iteration(self):
        case, cache = passage_expansion_fixture(self, local_span=True, via_iteration=True)
        old = validate(case.parent)
        old_report = read_json(asset_path(case.parent, old["iteration"]))
        output = case.folder/"expanded_passage_iteration"
        expansion.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        current = read_json(asset_path(candidate, city["iteration"]))
        self.assertLessEqual(old["files"].items(), city["files"].items())
        self.assertEqual(current["kind"], "CITY_ITERATION_STATE")
        self.assertEqual(current["inherited_iteration"]["report"], old["iteration"])
        self.assertEqual(current["framework_files"], old_report["framework_files"])
        self.assertEqual(current["verification"], "pending")
        self.assertEqual(current["visual_review"], "pending")
        self.assertTrue(current["historical_approvals_only"])
        native.preservation(case.parent, candidate)

        next_cache = capture(case, candidate, [-.0013, -.0009, .0022, .0018], "passage_history_again")
        second = case.folder/"expanded_passage_iteration_again"
        expansion.build(candidate, next_cache, second, preserve_reviewed=True)
        native.preservation(candidate, second/"city.json")
        # The build records its pre-retrofit input, but the first expansion
        # must inherit the completed passage and its new collision.
        self.assertNotEqual(old_report["source_map_sha256"], old["files"][old["map"]])
        with altered(second/"city.json", city["expansion"]) as (report, save):
            self.assertEqual(report["inherited_map_sha256"], old["files"][old["map"]])
            report["inherited_map_sha256"] = old_report["source_map_sha256"]
            save()
            with self.assertRaisesRegex(ValueError, "expansion parent"):
                inventory(second/"city.json")
        with altered(second/"city.json", old["map"]) as (data, save):
            data["road_collision_faces"][-1][0][1] += .1
            save()
            with self.assertRaisesRegex(ValueError, "prefix changed: road_collision_faces"):
                inventory(second/"city.json")

        path = asset_path(case.parent, old["iteration"])
        old_report["source_map_sha256"] = "0"*64
        write_json(path, old_report)
        old["files"][old["iteration"]] = digest(path)
        write_json(case.parent, old)
        data = read_json(asset_path(case.parent, old["map"]))
        with self.assertRaisesRegex(ValueError, "source map frame changed"):
            expansion.eligible(case.parent, old, data, preserve_reviewed=True)

    def test_expansion_keeps_two_split_blockouts_and_wing_foundations(self):
        case, cache = passage_expansion_fixture(self, via_iteration=True, split_blockouts=True)
        old = validate(case.parent)
        original = read_json(asset_path(case.parent, old["map"]))
        self.assertEqual([row["mode"] for row in original["building_passages"]], ["split_blockout"]*2)
        output = case.folder/"expanded_split_passages"
        expansion.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        self.assertLessEqual(old["files"].items(), city["files"].items())
        self.assertEqual(old["visual_layers"], city["visual_layers"])
        current = read_json(asset_path(candidate, city["map"]))
        self.assertEqual(current["building_passages"], original["building_passages"])
        self.assertEqual(current["buildings"][:len(original["buildings"])], original["buildings"])
        self.assertGreater(len(current["ground_collision_faces"]), len(original["ground_collision_faces"]))
        native.preservation(case.parent, candidate)

        next_cache = capture(case, candidate, [-.0013, -.0009, .0022, .0018], "split_again")
        second = case.folder/"expanded_split_passages_again"
        expansion.build(candidate, next_cache, second, preserve_reviewed=True)
        native.preservation(candidate, second/"city.json")
        with altered(second/"city.json", city["expansion"]) as (report, save):
            report["counts"]["added_buildings"] -= 1
            save()
            with self.assertRaisesRegex(ValueError, "map prefix: buildings"):
                inventory(second/"city.json")

        map_path = asset_path(candidate, city["map"])
        wing = next(row for row in current["buildings"] if row["id"] == "osm/way/303")
        wing["passage_ground_triangles"].pop()
        write_json(map_path, current)
        city["files"][city["map"]] = digest(map_path)
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "map/collision prefix changed: buildings"):
            native.preservation(case.parent, candidate)

    def test_recover_legacy_passage_archive_without_rewriting_the_report(self):
        case, _ = passage_expansion_fixture(self, via_iteration=True, split_blockouts=True)
        source = case.folder/"project/cities/source/city.json"
        city = validate(case.parent)
        path = asset_path(case.parent, city["building_passages"])
        report = read_json(path)
        archive = report.pop("source_city")
        city["files"].pop(archive)
        write_json(path, report)
        city["files"][city["building_passages"]] = digest(path)
        write_json(case.parent, city)
        parent_hash = digest(case.parent)

        output = case.folder/"recovered"
        with self.assertRaisesRegex(ValueError, "does not match"):
            recover_source_archive(case.parent, case.parent, output)
        self.assertFalse(output.exists())
        self.assertEqual(recover_source_archive(case.parent, source, output), archive)
        candidate = output/"city.json"
        recovered = validate(candidate)
        self.assertEqual(recovered, dict(city, files=dict(city["files"], **{archive: digest(source)})))
        self.assertEqual(asset_path(candidate, archive).read_bytes(), source.read_bytes())
        self.assertEqual(digest(case.parent), parent_hash)
        data = read_json(asset_path(candidate, recovered["map"]))
        self.assertEqual(set(inherited_passage_entries(candidate, recovered, data, replay_split=True)),
                         {"osm/way/301", "osm/way/401"})

    def test_combined_blockout_requires_local_plan_and_preserves_inherited_files(self):
        layout = source(combined=True)
        _, baseline = build_layout(layout, self.manifest, self.cfg)
        self.assertNotIn("building_passages", baseline)
        review = next(r for r in baseline["skipped"] if r["id"] == "passage")
        self.assertEqual(review["affected_buildings"], ["building"])
        rows = {"passage": dict(mode="split_blockout", building_id="building", clearance_m=5.2,
                               span_height_m=3.2, side_margin_m=1, basis="synthetic fixture")}
        with self.assertRaisesRegex(ValueError, "protected"):
            apply(baseline, layout, rows, locked_buildings=["building"])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_json(root/"source.geojson", layout)
            write_json(root/"source.json", self.manifest)
            run(root/"source.geojson", root/"source.json", root/"layout", self.cfg)
            package(root/"layout", root/"raw", "passage_fixture", "Passage fixture")
            parent = root/"raw/city.json"
            old = validate(parent)
            write_json(root/"plan.json", dict(schema_version=1, source_city_sha256=digest(parent), passages=rows))
            build(parent, root/"plan.json", root/"candidate")
            manifest = root/"candidate/city.json"
            city = validate(manifest)
            verify_preservation(parent, manifest, old, city)
            self.assertLessEqual(old["files"].items(), city["files"].items())
            data = read_json(manifest.parent/city["map"])
            self.assertEqual(data["ground"], baseline["ground"])
            building, unrelated = data["buildings"]
            self.assertEqual(unrelated, baseline["buildings"][1])
            self.assertEqual(building["footprint"], baseline["buildings"][0]["footprint"])
            self.assertTrue(building["passage_ground_triangles"])
            self.assertFalse(any(Polygon([(p[0], p[2]) for p in face]).covers(Point(0, 0))
                                 for face in building["passage_ground_triangles"]))

    def test_acquisition_keeps_mapped_bridge_building_part(self):
        raw = dict(elements=[dict(type="way", id=1, tags={"building:part": "yes", "bridge": "yes"},
                                  geometry=[dict(lon=x, lat=y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 0)]])])
        layout, warnings = normalize(copy.deepcopy(raw))
        self.assertEqual(warnings, [])
        self.assertEqual(layout["features"][0]["geometry"]["type"], "Polygon")

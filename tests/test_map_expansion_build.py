import copy
import unittest
from unittest.mock import patch

from tools import city_lane_markings as lanes, city_mapped_crossings as crossings
from tools import city_mapped_paving as ground, city_scenery_batch as scenery
from tools import city_mapped_woodland as woodland
from tools import map_acquisition as acquisition, map_expansion as preflight, map_native_validation as native
from tools import map_expansion_build as assembler, map_generator as generator
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.terrain_elevation import load_city_state
from tests import test_map_expansion_acquisition as fixtures

BOUNDS = [-.0008, -.0007, .0015, .0015]


def fixture(test, extend_roads=True, decorate_parent=None, bounds=None, curve=None):
    bounds = BOUNDS if bounds is None else bounds
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    case.setUp()
    test.addCleanup(case.doCleanups)
    if decorate_parent:
        decorated = decorate_parent(case.parent)
        if decorated is not None:
            case.parent = decorated
    if curve == "bevel":
        case.raw["elements"][0]["geometry"].extend([
            dict(lon=.00062, lat=0), dict(lon=.00069, lat=-.000010),
            dict(lon=.00076, lat=-.000033), dict(lon=.00083, lat=-.000061),
            dict(lon=bounds[2], lat=-.000350)])
    elif curve == "gentle":
        case.raw["elements"][0]["geometry"].extend([
            dict(lon=.00062, lat=0), dict(lon=.00068, lat=-.000006),
            dict(lon=.000745, lat=-.000019), dict(lon=.00081, lat=-.000038),
            dict(lon=bounds[2], lat=-.000285)])
    elif extend_roads:
        case.raw["elements"][0]["geometry"][0]["lon"] = bounds[0]
        case.raw["elements"][0]["geometry"][-1]["lon"] = bounds[2]
    for point in case.raw["elements"][-1]["geometry"]:
        point["lon"] += .0006
    with patch.object(acquisition, "download_bbox", side_effect=case.download), \
            patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
        generator.acquire_expansion(case.parent, bounds, case.job, allow_download=True)
    cache = generator.export(case.job, case.folder / "cache")
    return case, cache


def ground_finish_fixture(owner, *, with_woodland=False):
    raw = copy.deepcopy(fixtures.RAW)
    parking = dict(amenity="parking", parking="surface", surface="asphalt")

    def area(identity, west, south, tags):
        east, north = west+.00017, south+.00016
        return dict(type="way", id=identity, tags=tags, geometry=[
            dict(lon=x, lat=y) for x, y in [(west, south), (east, south), (east, north), (west, north), (west, south)]
        ])

    raw["elements"].extend([
        area(201, -.00049, -.00042, parking),
        area(202, -.00025, -.00042, dict(landuse="grass")),
        area(203, .00003, -.00042, dict(highway="pedestrian", area="yes", surface="concrete")),
    ])
    if with_woodland:
        raw["elements"].extend([area(301, -.00049, .00024, dict(natural="wood")),
                                area(302, -.00024, .00024, dict(natural="wood"))])
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(fixtures, "RAW", raw):
        case.setUp()
    for cover in ground.GROUND_FINISHES:
        output = case.folder/cover
        ground.build(case.parent, output, cover=cover)
        case.parent = output/"city.json"
    city = validate(case.parent)
    paving = asset_path(case.parent, city["mapped_paving"])
    report = read_json(paving)
    report.pop("triangles")  # Legacy reports carry counts on their placement rows only.
    write_json(paving, report)
    city["files"][city["mapped_paving"]] = digest(paving)
    write_json(case.parent, city)
    if with_woodland:
        output = case.folder/"woodland_parent"
        report = woodland.build(case.parent, output)
        case.parent = output/"city.json"
        city = validate(case.parent)
        city["inspection_views"] = [dict(view, name=f"Mapped grove {index + 1}")
                                    for index, view in enumerate(woodland.review_views(report))]
        write_json(case.parent, city)
    bounds = [-.0011, -.0007, .0018, .0015]
    case.raw["elements"][0]["geometry"][0]["lon"] = bounds[0]
    case.raw["elements"][0]["geometry"][-1]["lon"] = bounds[2]
    building = next(row for row in case.raw["elements"] if row["id"] == 102)
    for point in building["geometry"]:
        point["lon"] += .0006
    case.raw["elements"].extend([area(204, .00094, -.00043, parking),
                                 area(205, .00119, -.00043, dict(parking, surface="gravel"))])
    if with_woodland:
        case.raw["elements"].append(area(303, .00094, .00024, dict(natural="wood")))
    case.raw["elements"].reverse()
    with patch.object(acquisition, "download_bbox", side_effect=case.download), \
            patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
        generator.acquire_expansion(case.parent, bounds, case.job, allow_download=True)
    return case, generator.export(case.job, case.folder/"cache")


def open_structure_fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    for identity, kind, west in ((301, "roof", -.0003), (302, "carport", .0002), (303, "canopy", .00035)):
        raw["elements"].append(dict(
            type="way", id=identity, tags={"building": kind},
            geometry=[dict(lon=x, lat=y) for x, y in
                      [(west, .0002), (west+.00008, .0002), (west+.00008, .00028),
                       (west, .00028), (west, .0002)]]))
    with patch.object(fixtures, "RAW", raw):
        return fixture(owner, bounds=[-.0015, -.0007, .0015, .0015])


class OpenStructureExpansionTests(unittest.TestCase):
    def test_missing_inherited_omission_is_not_silently_migrated(self):
        case, _ = open_structure_fixture(self)
        city = validate(case.parent)
        map_path = asset_path(case.parent, city["map"])
        data = read_json(map_path)
        data["skipped"] = [row for row in data["skipped"] if row["id"] != "osm/way/301"]
        write_json(map_path, data)
        city["files"][city["map"]] = digest(map_path)
        write_json(case.parent, city)
        job = case.folder / "missing_omission_capture"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            generator.acquire_expansion(case.parent, [-.0015, -.0007, .0015, .0015], job, allow_download=True)
        cache = generator.export(job, case.folder / "missing_omission_cache")
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder / "missing_omission_expanded"
        with self.assertRaisesRegex(ValueError, "must not be enclosed"):
            assembler.build(case.parent, cache, output)
        self.assertFalse(output.exists())
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))

    def test_unchanged_omissions_survive_reordered_and_repeated_expansion(self):
        case, cache = open_structure_fixture(self)
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder / "open_structures_expanded"
        assembler.build(case.parent, cache, output)
        candidate = output / "city.json"
        city = validate(candidate)
        parent_city = validate(case.parent)
        data = read_json(asset_path(candidate, city["map"]))
        prior = read_json(asset_path(case.parent, parent_city["map"]))
        retained = ["osm/way/301", "osm/way/302", "osm/way/303"]
        report = read_json(asset_path(candidate, city["expansion"]))["open_structure_preservation"]
        self.assertEqual(report["retained_source_ids"], retained)
        self.assertFalse(report["geometry_generated"])
        self.assertTrue(report["review_required"])
        self.assertEqual(data["skipped"][:len(prior["skipped"])], prior["skipped"])
        self.assertFalse(set(retained) & {row["source_feature_id"] for row in data["buildings"]})
        self.assertLessEqual(parent_city["files"].items(), city["files"].items())
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        native.preservation(case.parent, candidate)
        from tools.city_finish import existing_prop_footprints
        from tools.city_scenery import projection
        from shapely.geometry import shape
        from shapely.ops import transform
        project = projection(data["georeference"]["origin_lon_lat"])
        source, _ = preflight.source_paths(parent_city)
        archived = read_json(asset_path(case.parent, source))
        reservations = existing_prop_footprints(candidate, city)
        from tools.city_urban_surfaces import reservations as surface_reservations
        from tools.natural_planting import planting_area
        surface_exclusions = surface_reservations(candidate, city, data)
        plantable = planting_area(candidate, city, data)
        for feature in archived["features"]:
            if feature["id"] in retained:
                area = transform(project, shape(feature["geometry"]))
                self.assertTrue(reservations.covers(area))
                self.assertTrue(surface_exclusions.covers(area))
                self.assertTrue(plantable.intersection(area).is_empty)
        missing_source = copy.deepcopy(city)
        missing_source["files"].pop(preflight.source_paths(city)[0])
        with self.assertRaisesRegex(ValueError, "present and hashed"):
            existing_prop_footprints(candidate, missing_source)
        record_path = asset_path(candidate, city["expansion"])
        original_record, original_city = record_path.read_bytes(), candidate.read_bytes()
        try:
            tampered = read_json(record_path)
            tampered["open_structure_preservation"]["retained_source_ids"].pop()
            write_json(record_path, tampered)
            changed = copy.deepcopy(city)
            changed["files"][city["expansion"]] = digest(record_path)
            write_json(candidate, changed)
            with self.assertRaisesRegex(ValueError, "omission inventory"):
                native.preservation(case.parent, candidate)
        finally:
            record_path.write_bytes(original_record)
            candidate.write_bytes(original_city)

        bounds = [-.0018, -.0008, .0022, .0018]
        case.raw["elements"][0]["geometry"][0]["lon"] = bounds[0]
        case.raw["elements"][0]["geometry"][-1]["lon"] = bounds[2]
        case.raw["elements"].reverse()
        job = case.folder / "open_structures_second_capture"
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            generator.acquire_expansion(candidate, bounds, job, allow_download=True)
        second_cache = generator.export(job, case.folder / "open_structures_second_cache")
        second = case.folder / "open_structures_second"
        assembler.build(candidate, second_cache, second)
        final = validate(second / "city.json")
        final_data = read_json(asset_path(second / "city.json", final["map"]))
        self.assertEqual(final_data["skipped"][:len(data["skipped"])], data["skipped"])
        self.assertLessEqual(city["files"].items(), final["files"].items())
        final_report = read_json(asset_path(second / "city.json", final["expansion"]))
        self.assertEqual(final_report["open_structure_preservation"], report)
        self.assertTrue(existing_prop_footprints(second / "city.json", final).equals(reservations))
        native.preservation(candidate, second / "city.json")


class MappedGroundExpansionTests(unittest.TestCase):
    def test_ground_reports_and_layers_survive_expansion_then_scenery_can_continue(self):
        case, cache = ground_finish_fixture(self)
        parent = validate(case.parent)
        output = case.folder/"expanded_ground"
        assembler.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        self.assertLessEqual(parent["files"].items(), city["files"].items())
        self.assertEqual(parent["visual_layers"], city["visual_layers"])
        for field in ("mapped_paving", "mapped_grass", "mapped_plaza"):
            self.assertEqual(city[field], parent[field])
            self.assertEqual(digest(asset_path(candidate, city[field])), parent["files"][parent[field]])
        native.preservation(case.parent, candidate)

        finished = case.folder/"finished_expanded_ground"
        stages, applied = scenery.build(candidate, finished)
        self.assertIn("mapped_paving", applied)
        stage = next(row for row in stages if row["stage"] == "mapped_paving")
        self.assertEqual(stage["added_areas"], 1)
        self.assertEqual(stage["retained_areas"], 1)
        grown = finished/"city.json"
        result = validate(grown)
        report = read_json(asset_path(grown, result["mapped_paving"]))
        self.assertEqual([row["source_feature_id"] for row in report["placements"]], ["osm/way/201", "osm/way/204"])
        self.assertEqual([row["source_feature_id"] for row in report["skipped"]], ["osm/way/205"])
        self.assertLessEqual(city["files"].items(), result["files"].items())

        layout = asset_path(candidate, city["generation_sources"]["layout"])
        source = read_json(layout)
        for feature in source["features"]:
            if feature["id"] == "osm/way/201":
                feature["properties"]["surface"] = "concrete"
        write_json(layout, source)
        city["files"][city["generation_sources"]["layout"]] = digest(layout)
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "ground placement lost its source"):
            native.preservation(case.parent, candidate)

    def test_woodland_and_inspection_views_survive_expansion(self):
        case, cache = ground_finish_fixture(self, with_woodland=True)
        original = validate(case.parent)
        output = case.folder/"expanded_woodland"
        record = assembler.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        contracts = record["reviewed_preservation"]["finish_contracts"]
        bindings = contracts["mapped_woodland"]["bindings"]
        self.assertEqual({key.split("/woodland-tree/")[0] for key in bindings}, {"osm/way/301", "osm/way/302"})
        self.assertEqual(contracts["inspection_views"]["count"], 2)
        self.assertEqual(city["mapped_woodland"], original["mapped_woodland"])
        self.assertEqual(city["inspection_views"], original["inspection_views"])
        self.assertEqual(city["visual_layers"], original["visual_layers"])
        native.preservation(case.parent, candidate)

        later = case.folder/"new_woodland"
        finished = woodland.build(candidate, later)
        self.assertEqual(finished["retained_trees"], len(bindings))
        new_trees = finished["trees"][len(bindings):]
        self.assertEqual({row["source_feature_id"] for row in new_trees}, {"osm/way/303"})
        self.assertEqual(validate(later/"city.json")["inspection_views"], original["inspection_views"])

        city["inspection_views"][0]["target"][0] += .5
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "Inherited finish contract reference changed"):
            native.preservation(case.parent, candidate)


def road_paint_fixture(owner):
    raw = copy.deepcopy(fixtures.RAW)
    raw["elements"][0]["tags"].update(oneway="yes", surface="asphalt", lanes="2", width="8")

    def crossing(identity, lon, marking="zebra"):
        return dict(type="way", id=identity, tags=dict(highway="footway", footway="crossing",
                    **{"crossing:markings": marking}), geometry=[
                        dict(lon=lon, lat=-.000032), dict(lon=lon, lat=.000032)])

    raw["elements"].extend([crossing(201, -.00024), crossing(202, .00022), crossing(203, 0, "toucan")])
    case = fixtures.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(fixtures, "RAW", raw):
        case.setUp()
    plan = case.folder/"crossing_plan.json"
    write_json(plan, dict(schema_version=1, source_city_sha256=digest(case.parent),
                          source_feature_ids=["osm/way/201"]))
    first = case.folder/"paint_one"
    crossings.build(case.parent, plan, first)
    painted = case.folder/"paint_preserved"
    crossings.build(first/"city.json", None, painted)
    lane_output = case.folder/"lane_parent"
    lanes.build(painted/"city.json", lane_output, "us_urban_oneway")
    case.parent = lane_output/"city.json"
    bounds = [-.0011, -.0007, .0018, .0015]
    case.raw["elements"][0]["geometry"][0]["lon"] = bounds[0]
    case.raw["elements"][0]["geometry"][-1]["lon"] = bounds[2]
    building = next(row for row in case.raw["elements"] if row["id"] == 102)
    for point in building["geometry"]:
        point["lon"] += .0006
    case.raw["elements"].append(crossing(204, .0012))
    case.raw["elements"].reverse()
    with patch.object(acquisition, "download_bbox", side_effect=case.download), \
            patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
        generator.acquire_expansion(case.parent, bounds, case.job, allow_download=True)
    return case, generator.export(case.job, case.folder/"cache")


class RoadPaintExpansionTests(unittest.TestCase):
    def test_road_paint_keeps_both_crossing_generations_and_original_lane_road(self):
        case, cache = road_paint_fixture(self)
        original = validate(case.parent)
        output = case.folder/"expanded_paint"
        record = assembler.build(case.parent, cache, output, preserve_reviewed=True)
        candidate = output/"city.json"
        city = validate(candidate)
        paint = record["reviewed_preservation"]["finish_contracts"]["road_paint"]
        sources = paint["mapped_crossings"]["bindings"]
        self.assertEqual(set(sources), {"osm/way/201", "osm/way/202"})
        self.assertNotEqual(sources["osm/way/201"]["scene"], sources["osm/way/202"]["scene"])
        self.assertEqual(set(paint["lane_markings"]["bindings"]), {"osm/way/100/line/0"})
        self.assertEqual(original["visual_layers"], city["visual_layers"])
        self.assertLessEqual(original["files"].items(), city["files"].items())
        native.preservation(case.parent, candidate)

        finished = case.folder/"later_paint"
        stages, applied = scenery.build(candidate, finished, lane_profile="us_urban_oneway")
        self.assertIn("mapped_crossings", applied)
        stage = next(row for row in stages if row["stage"] == "mapped_crossings")
        self.assertEqual(stage["added_crossings"], 1)
        grown = validate(finished/"city.json")
        self.assertLessEqual(city["files"].items(), grown["files"].items())

        layout = asset_path(candidate, city["generation_sources"]["layout"])
        source = read_json(layout)
        next(feature for feature in source["features"]
             if feature["id"] == "osm/way/201")["properties"]["crossing:markings"] = "toucan"
        write_json(layout, source)
        city["files"][city["generation_sources"]["layout"]] = digest(layout)
        write_json(candidate, city)
        with self.assertRaisesRegex(ValueError, "crossing lost its mapped path"):
            native.preservation(case.parent, candidate)


class ExpansionBuildTests(unittest.TestCase):
    def setUp(self):
        self.case, self.cache = fixture(self)
        self.parent = self.case.parent
        self.folder = self.case.folder
        self.output = self.folder / "expanded"

    def build(self, **kwargs):
        return assembler.build(self.parent, self.cache, self.output, **kwargs)

    def test_additive_package_keeps_assets_collision_records_spawn_and_support(self):
        parent = validate(self.parent)
        old = read_json(asset_path(self.parent, parent["map"]))
        before = generator.tree_hashes(self.parent.parent)
        report = self.build()
        manifest = self.output / "city.json"
        city = validate(manifest)
        data = read_json(asset_path(manifest, city["map"]))
        self.assertEqual(generator.tree_hashes(self.parent.parent), before)
        for relative, expected in parent["files"].items():
            self.assertEqual(city["files"][relative], expected)
            self.assertEqual(digest(self.output / relative), expected)
        for key in ("buildings", "roads", "ground_collision_faces", "road_collision_faces", "traffic_controls"):
            self.assertEqual(data[key][:len(old[key])], old[key])
        self.assertEqual(data["spawn"], old["spawn"])
        self.assertEqual(data["spawn_yaw"], old["spawn_yaw"])
        original_scene = read_json(asset_path(self.parent, parent["scene"]))
        combined = read_json(asset_path(manifest, city["scene"]))
        for key in ("nodes", "meshes", "materials", "accessors", "bufferViews", "buffers"):
            self.assertEqual(combined[key][:len(original_scene[key])], original_scene[key])
        self.assertEqual(report["counts"]["added_buildings"], 1)
        self.assertGreater(report["counts"]["added_road_records"], 0)
        self.assertGreater(report["counts"]["added_ground_faces"], 0)
        self.assertGreater(report["counts"]["added_road_faces"], 0)
        _, prior = load_city_state(self.parent)
        _, expanded = load_city_state(manifest)
        self.assertTrue(preflight.source_overlap(prior, expanded))
        materials = read_json(asset_path(manifest, city["scenery_finish"]))
        self.assertFalse(materials["review_required"])
        self.assertTrue(all(row["scope"] == "base" and row["mesh"].startswith("expansion_")
                            for row in materials["assignments"]))
        self.assertTrue(city["detail_coverage"] in city["files"])
        self.assertEqual(report["native_validation"], "not_run")
        self.assertFalse(report["selection_changed"])
        added = read_json(asset_path(manifest, report["added_scene"]))
        from tools.city_elevation import accessor, load_scene
        mesh_data, buffers = load_scene(asset_path(manifest, report["added_scene"]))
        new_building = next(row for row in data["buildings"] if row["source_feature_id"] == "osm/way/102")
        bottoms, tops = [], []
        for node in added["nodes"]:
            if node["name"].startswith("osm_way_102_inferred_wall_"):
                primitive = mesh_data["meshes"][node["mesh"]]["primitives"][0]
                vertices = accessor(mesh_data, buffers, primitive["attributes"]["POSITION"])
                bottoms.append(float(vertices[:, 1].min()))
                tops.append(float(vertices[:, 1].max()))
        self.assertTrue(bottoms)
        self.assertTrue(all(abs(value-new_building["support"]["base_y"]) < 1e-5 for value in bottoms))
        self.assertTrue(all(abs(value-new_building["support"]["base_y"]-new_building["height_m"]) < 1e-5
                            for value in tops))

    def test_repeated_builds_are_byte_identical_and_output_is_never_overwritten(self):
        self.build()
        again = self.folder / "again"
        assembler.build(self.parent, self.cache, again)
        self.assertEqual(generator.tree_hashes(self.output), generator.tree_hashes(again))
        before = generator.tree_hashes(self.output)
        with self.assertRaisesRegex(ValueError, "new output"):
            self.build()
        self.assertEqual(generator.tree_hashes(self.output), before)

    def test_finished_parent_layers_and_authored_state_are_not_rebuilt(self):
        city = read_json(self.parent)
        city["visual_layers"] = [dict(scene=city["scene"], attribution=city["attribution"], translation=[0, 0, 0])]
        write_json(self.parent, city)
        with self.assertRaisesRegex(ValueError, "migration adapter"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_stale_plan_requires_explicit_replan_but_never_allows_changed_sources(self):
        with patch.object(preflight, "toolchain", return_value={}):
            with self.assertRaisesRegex(ValueError, "stale"):
                self.build()
            assembler.build(self.parent, self.cache, self.output, replan=True)
        self.assertTrue(read_json(asset_path(self.output / "city.json",
                                             validate(self.output / "city.json")["expansion"]))["explicit_replan"])

    def test_cumulative_budgets_fail_without_dropping_parent_features(self):
        limits = dict(assembler.policy(), maximum_new_triangles=1)
        before = generator.tree_hashes(self.parent.parent)
        with patch.object(assembler, "policy", return_value=limits):
            with self.assertRaisesRegex(ValueError, "triangle budget"):
                self.build()
        self.assertFalse(self.output.exists())
        self.assertEqual(generator.tree_hashes(self.parent.parent), before)

    def test_new_building_in_parent_buffer_is_a_review_case(self):
        for point in self.case.raw["elements"][-1]["geometry"]:
            point["lon"] -= .0006
            point["lat"] -= .00045
        # Capture another immutable cache; never edit an accepted cache's hashes.
        job = self.folder / "close_building_job"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(self.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, self.folder / "close_cache")
        with self.assertRaisesRegex(ValueError, "protected terrain"):
            assembler.build(self.parent, cache, self.output)
        self.assertFalse(self.output.exists())

    def test_material_definition_unknown_role_is_not_hidden(self):
        with patch("tools.scenery_materials.classify_material", return_value=(None, "unknown_role_requires_review")):
            with self.assertRaisesRegex(ValueError, "material coverage"):
                self.build()
        self.assertFalse(self.output.exists())

    def test_next_expansion_uses_active_sources_and_preserves_earlier_layer(self):
        self.build()
        manifest = self.output / "city.json"
        city = validate(manifest)
        layout, source = preflight.source_paths(city)
        self.assertTrue(layout.startswith("expansions/"))
        self.assertEqual(read_json(asset_path(manifest, source))["bbox"], BOUNDS)
        report = preflight.plan(manifest, [-.001, -.0008, .0016, .0016])
        self.assertEqual(report["parent"]["source_bounds"], BOUNDS)
        self.assertEqual(report["status"], "planned")
        assembler.eligible(manifest, city, read_json(asset_path(manifest, city["map"])))
        old_map = read_json(asset_path(manifest, city["map"]))
        self.case.raw["elements"][0]["geometry"][0]["lon"] = -.001
        self.case.raw["elements"][0]["geometry"][-1]["lon"] = .0022
        self.case.raw["elements"].append(dict(
            type="way", id=103, tags={"building": "yes"}, geometry=[
                dict(lon=.0019, lat=.0011), dict(lon=.00198, lat=.0011),
                dict(lon=.00198, lat=.00118), dict(lon=.0019, lat=.00118),
                dict(lon=.0019, lat=.0011)]))
        job = self.folder / "second_capture"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(manifest, [-.001, -.0008, .0022, .0018], job, allow_download=True)
        cache = generator.export(job, self.folder / "second_cache")
        destination = self.folder / "second_expanded"
        assembler.build(manifest, cache, destination)
        second_city = validate(destination / "city.json")
        second = read_json(asset_path(destination / "city.json", second_city["map"]))
        for key in ("buildings", "roads", "ground_collision_faces", "road_collision_faces"):
            self.assertEqual(second[key][:len(old_map[key])], old_map[key])
        self.assertEqual(second_city.get("visual_layers", []), [])
        for relative, expected in city["files"].items():
            self.assertEqual(second_city["files"][relative], expected)
        self.assertEqual(len(second["buildings"]), len(old_map["buildings"])+1)
        old_finish = read_json(asset_path(manifest, city["scenery_finish"]))
        new_finish = read_json(asset_path(destination / "city.json", second_city["scenery_finish"]))
        for row in old_finish["assignments"]:
            match = next(r for r in new_finish["assignments"] if
                         r["mesh"] == row["mesh"] and r["surface"] == row["surface"])
            self.assertEqual(match["selection"], row["selection"])
            self.assertEqual(match["definition_sha256"], row["definition_sha256"])

    def test_source_order_does_not_change_geometry_or_choice_records(self):
        self.build()
        self.case.raw["elements"].reverse()
        job = self.folder / "reordered_capture"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(self.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, self.folder / "reordered_cache")
        destination = self.folder / "reordered"
        assembler.build(self.parent, cache, destination)
        first_city, second_city = validate(self.output / "city.json"), validate(destination / "city.json")
        first = read_json(asset_path(self.output / "city.json", first_city["map"]))
        second = read_json(asset_path(destination / "city.json", second_city["map"]))
        first["terrain"].pop("source")
        second["terrain"].pop("source")
        self.assertEqual(first, second)
        a = read_json(asset_path(self.output / "city.json", first_city["expansion"]))["added_scene"]
        b = read_json(asset_path(destination / "city.json", second_city["expansion"]))["added_scene"]
        self.assertEqual(digest(self.output / a), digest(destination / b))

    def test_changed_source_is_blocked_even_when_framework_replan_is_requested(self):
        self.case.raw["elements"][1]["tags"]["height"] = "30"
        job = self.folder / "changed_capture"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(self.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, self.folder / "changed_cache")
        with self.assertRaisesRegex(ValueError, "review is blocked"):
            assembler.build(self.parent, cache, self.output, replan=True)
        self.assertFalse(self.output.exists())

    def test_new_water_requires_a_dedicated_adapter(self):
        self.case.raw["elements"].append(dict(
            type="way", id=200, tags={"natural": "water"}, geometry=[
                dict(lon=.0012, lat=.0011), dict(lon=.0013, lat=.0011),
                dict(lon=.0013, lat=.0012), dict(lon=.0012, lat=.0012),
                dict(lon=.0012, lat=.0011)]))
        job = self.folder / "water_capture"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(self.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, self.folder / "water_cache")
        with self.assertRaisesRegex(ValueError, "Water, bridges and tunnels"):
            assembler.build(self.parent, cache, self.output)
        self.assertFalse(self.output.exists())

    def test_other_new_building_shape_uses_shared_concave_blockout_and_foundation(self):
        points = self.case.raw["elements"][-1]["geometry"]
        left, right = min(p["lon"] for p in points), max(p["lon"] for p in points)
        bottom, top = min(p["lat"] for p in points), max(p["lat"] for p in points)
        midx, midy = (left+right)/2, (bottom+top)/2
        self.case.raw["elements"][-1]["geometry"] = [
            dict(lon=x, lat=y) for x, y in [(left, bottom), (right, bottom),
            (right, midy), (midx, midy), (midx, top), (left, top), (left, bottom)]]
        job = self.folder / "concave_capture"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(self.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, self.folder / "concave_cache")
        assembler.build(self.parent, cache, self.output)
        city = validate(self.output / "city.json")
        data = read_json(asset_path(self.output / "city.json", city["map"]))
        new = next(row for row in data["buildings"] if row["source_feature_id"] == "osm/way/102")
        self.assertEqual(len(new["footprint"]), 6)
        self.assertFalse(new["foundation"]["entrances_inferred"])

    def test_mapped_open_roof_is_not_silently_enclosed(self):
        self.case.raw["elements"][-1]["tags"]["building"] = "roof"
        job = self.folder / "roof_capture"
        with patch.object(acquisition, "download_bbox", side_effect=self.case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.case.elevation):
            generator.acquire_expansion(self.parent, BOUNDS, job, allow_download=True)
        cache = generator.export(job, self.folder / "roof_cache")
        result = assembler.build(self.parent, cache, self.output)
        city = validate(self.output/"city.json")
        data = read_json(asset_path(self.output/"city.json", city["map"]))
        self.assertNotIn("osm/way/102", {row["source_feature_id"] for row in data["buildings"]})
        self.assertNotIn("mapped_open_roofs", city)
        assessment = read_json(asset_path(self.output/"city.json", result["new_area_roofs"]["assessment"]))
        self.assertEqual(assessment["mode"], "omissions_only")
        self.assertEqual(assessment["added_roofs"], 0)
        self.assertEqual(assessment["skipped"][0]["source_feature_id"], "osm/way/102")
        native.preservation(self.parent, self.output/"city.json")


if __name__ == "__main__":
    unittest.main()

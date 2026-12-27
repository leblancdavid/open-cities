import copy
import shutil
import unittest
from unittest.mock import patch

from shapely.strtree import STRtree

from tests import test_map_expansion_acquisition as source_fixture
from tests.test_map_bicycle_rack_preservation import flat_elevation
from tests.test_map_constrained_expansion import capture
from tests.test_map_facade_relief_preservation import building
from tests.test_map_sidewalk_preservation import BOUNDS
from tools import city_design, city_elevation, city_intersections, ground_finish, map_expansion_build, map_native_validation
from tools import map_intersection_preservation as intersections, map_reviewed_preservation
from tools.city_package import asset_path, build as package_city, digest, validate
from tools.gltf_mesh import set_mesh_faces
from tools.map_layout import run as layout_run
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_materials import audit

REPEAT_BOUNDS = [-.0013, -.0009, .0022, .0018]


def repeat_source(case):
    # The first capture already reserves terrain support beyond its bounds.
    # Add an actual source feature in the repeat-only region without editing
    # the roads inside the constrained water-support area.
    case.raw["elements"].append(building(105, .00202, -.00065, .00210, -.00057))
    next(row for row in case.raw["elements"] if row["id"] == 106)["geometry"][-1]["lon"] = REPEAT_BOUNDS[2]
    case.raw["elements"].reverse()


def fixture(owner, *, flat_finish=None, flat_overrides=None):
    raw = copy.deepcopy(source_fixture.RAW)
    raw["elements"].append(dict(type="way", id=103, tags=dict(highway="residential", width="7"),
        geometry=[dict(lon=0, lat=y) for y in (-.00055, 0, .00055)]))
    # A distant inherited pond exercises the real constrained terrain
    # migration path while leaving the junction and its approaches clear.
    raw["elements"].append(dict(type="way", id=104, tags=dict(natural="water", water="pond"),
        geometry=[dict(lon=x, lat=z) for x, z in [(-.00037, -.00037), (-.00029, -.00037),
                                                (-.00029, -.00029), (-.00037, -.00029), (-.00037, -.00037)]]))
    raw["elements"].append(dict(type="way", id=106, tags=dict(highway="residential", width="7"),
        geometry=[dict(lon=x, lat=.00046) for x in (-.0002, .00055)]))
    case = source_fixture.ExpansionAcquisitionTests("test_frozen_parent_origin_portable_cache_and_offline_replay")
    owner.addCleanup(case.doCleanups)
    with patch.object(source_fixture, "RAW", raw), patch.object(
            source_fixture, "fixture", return_value=flat_elevation(source_fixture.fixture())):
        case.setUp()
    acquire_elevation = case.elevation

    def elevation(data, bounds, origin, output, *, previous_city=None):
        result = flat_elevation(acquire_elevation(data, bounds, origin, output, previous_city=previous_city))
        write_json(output/"elevation.json", result)
        return result

    case.elevation = elevation
    city = validate(case.parent)
    config = read_json(asset_path(case.parent, city["map"]))["config"]
    source = case.folder/"flat_source"
    source.mkdir()
    layout = source/"layout.geojson"
    shutil.copyfile(case.source/"layout.geojson", layout)
    manifest = read_json(case.source/"manifest.json")
    dem = case.source/manifest.pop("elevation")
    write_json(source/"manifest.json", manifest)
    layout_run(layout, source/"manifest.json", case.folder/"flat_layout", config)
    flat = case.folder/"flat"
    overrides = flat_overrides(case.folder/"flat_layout") if flat_overrides else ()
    package_city(case.folder/"flat_layout", flat, "intersection_fixture", "Synthetic intersection fixture", overrides)
    parent = flat/"city.json"
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    connected = [row["id"] for row in data["roads"] if row["source_feature_id"] in {"osm/way/100", "osm/way/103"}]
    surfaces, report = city_design.street_design(data, connected, dict(sidewalk_width_m=3, frontage_paving_m=4))
    (flat/"street").mkdir()
    scene = "street/streets.gltf"
    export_gltf(surfaces, flat/scene,
                batch_prefixes={role+"_": role for role in ("asphalt", "sidewalk", "curb", "white", "yellow")})
    write_json(flat/"street/design.json", report)
    city["visual_overrides"].append(dict(scene=scene, original_visual_names=["mapped_roads"],
                                         attribution=city["attribution"], translation=[0, 0, 0]))
    city["presentation"] = "street/presentation.json"
    write_json(flat/city["presentation"], dict(schema_version=1,
        lighting=dict(sun_energy=1.2, ambient_energy=.45, shadow_distance_m=120),
        materials=dict(sidewalk=dict(kind="concrete", color=[.58,.57,.54]),
                       asphalt=dict(kind="asphalt", color=[.29,.31,.32]))))
    for asset in (flat/"street").iterdir():
        city["files"][asset.relative_to(flat).as_posix()] = digest(asset)
    write_json(parent, city)
    completed = case.folder/"intersection"
    if flat_finish:
        flat_finish(parent, completed)
    else:
        plan = case.folder/"junction_plan.json"
        write_json(plan, dict(schema_version=1, junctions=[dict(road_ids=connected, control="signals", basis="artist_inferred")]))
        city_intersections.run(parent, plan, completed)
    terrain = case.folder/"terrain_city"
    city_elevation.build(completed/"city.json", terrain, dem)
    parent = terrain/"city.json"
    city = validate(parent)
    entry = next(entry for entry in city["visual_overrides"] if "mapped_roads" in entry["original_visual_names"])
    # This old flat fixture was tessellated twice from floats. Give both
    # synthetic asphalt exports the same inherited collision triangulation.
    # Archived producer scenes and the migration state stay intact.
    synchronized = terrain/"fixture_road_frame"
    synchronized.mkdir()
    road_faces = read_json(asset_path(parent, city["map"]))["road_collision_faces"]
    for relative, role, name in ((city["scene"], "mapped_roads", "base.gltf"),
                                  (entry["scene"], "asphalt", "streets.gltf")):
        doc = read_json(asset_path(parent, relative))
        set_mesh_faces(doc, role, road_faces)
        target = synchronized/name
        write_json(target, doc)
        city["files"][target.relative_to(terrain).as_posix()] = digest(target)
    city["scene"] = "fixture_road_frame/base.gltf"
    entry["scene"] = street = "fixture_road_frame/streets.gltf"
    write_json(parent, city)
    coverage = terrain/"street_coverage.json"
    write_json(coverage, audit(parent, retrofit=True))
    city["scenery_finish"] = coverage.name
    city["files"][coverage.name] = digest(coverage)
    write_json(parent, city)
    repaired = case.folder/"repaired"
    ground_finish.build(parent, repaired, inherited_scenes=set(city["files"])-{street})
    case.parent = repaired/"city.json"
    for point in next(row for row in case.raw["elements"] if row["id"] == 102)["geometry"]:
        point["lon"] += .0006
    next(row for row in case.raw["elements"] if row["id"] == 106)["geometry"][-1]["lon"] = BOUNDS[2]
    return case


class IntersectionPreservationTests(unittest.TestCase):
    def test_signal_phases_and_crossings_survive_initial_and_reordered_expansion(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = intersections.inventory(case.parent, city, data)
        self.assertEqual(len(proof["bindings"]), 4)
        self.assertEqual(len(proof["crossings"]), 4)
        self.assertEqual({row["native"]["axis"] for row in proof["bindings"]}, {0, 1})
        first, second = case.folder/"first", case.folder/"second"
        result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                           first, preserve_reviewed=True)
        path = first/"city.json"
        self.assertGreater(result["counts"]["added_buildings"], 0)
        self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["intersections"], proof)
        self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
        map_native_validation.preservation(case.parent, path)
        repeat_source(case)
        result = map_expansion_build.build(path, capture(case, path, REPEAT_BOUNDS, "repeat"),
                                           second, preserve_reviewed=True)
        self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["intersections"], proof)
        map_native_validation.preservation(path, second/"city.json")
        x, z = proof["crossings"][0]["coordinates"][0][0]
        revised = dict(result["reviewed_preservation"], instances=[])
        revised["finish_contracts"] = {"intersections": proof}
        with self.assertRaisesRegex(ValueError, "inherited intersection crossing"):
            map_reviewed_preservation.check_additions(revised,
                                                       [[[x, 0, z], [x+.03, 0, z], [x, 0, z+.03]]], [], .01)

    def test_changed_intersection_evidence_is_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        moved = copy.deepcopy(city)
        layer = next(row for row in moved["visual_layers"] if "signal_axis" in row)
        layer["signal_axis"] = 1-layer["signal_axis"]
        with self.assertRaisesRegex(ValueError, "transform or credit changed"):
            intersections.inventory(case.parent, moved, data)
        path = asset_path(case.parent, city["intersections"])
        report = read_json(path)
        road_id = report["junctions"][0]["fixtures"][0]["road_id"]
        changed = copy.deepcopy(data)
        next(row for row in changed["roads"] if row["id"] == road_id)["source_feature_id"] = "osm/way/999"
        with self.assertRaisesRegex(ValueError, "changed inherited roads binding"):
            intersections.inventory(case.parent, city, changed)

        active_street = asset_path(case.parent, intersections.street_owner(city)["scene"])
        marking_index = intersections.marking_index

        def missing_white(scene):
            result = marking_index(scene)
            if scene == active_street:
                empty = result["white"][0][:0]
                result["white"] = (empty, STRtree(empty))
            return result

        with patch.object(intersections, "marking_index", side_effect=missing_white):
            with self.assertRaisesRegex(ValueError, "markings differ"):
                intersections.inventory(case.parent, city, data)

        raised = [[[x, y+.1, z] for x, y, z in face]
                  for face in intersections.sidewalk_faces(case.parent, city)]
        with patch.object(intersections, "sidewalk_faces", return_value=raised):
            with self.assertRaisesRegex(ValueError, "lost its original flat mount support"):
                intersections.inventory(case.parent, city, data)

        first = report["junctions"][0]["fixtures"][0]
        first["axis"] = 1-first["axis"]
        write_json(path, report)
        city["files"][city["intersections"]] = digest(path)
        write_json(case.parent, city)
        with self.assertRaisesRegex(ValueError, "lost original baseline assets"):
            intersections.inventory(case.parent, city, data)

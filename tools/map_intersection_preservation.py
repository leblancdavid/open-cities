"""Preserve inherited crossing markings, paved mounts and visual-only signal phases."""
from pathlib import PurePosixPath
import math
import re

import numpy as np
import shapely
from shapely.geometry import Point, Polygon, shape
from shapely.strtree import STRtree

from tools.city_elevation import embedded_buffers
from tools.city_facade_relief import indexed_geometry, scene_geometry
from tools.city_intersections import fixture_geometry, frame, rectangle
from tools.city_lamp_props import sidewalk_faces
from tools.map_paving_preservation import street_owner
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, gltf_document, read_json
from tools.surface_policy import signature as material_signature
from tools.street_network import approaches

FIELD = "intersections"
CAPABILITY = "inherited_intersections_expansion_v1"
ORIGINAL_REPORT = "intersections/report.json"
ORIGINAL_STREET = "intersections/streets.gltf"
ATTRIBUTION = "intersections/ATTRIBUTION.md"
LENSES = {"Traffic_red", "Traffic_amber", "Traffic_green"}
TOLERANCE_M = .0002


def marking_index(path):
    geometry = scene_geometry(path)
    result = {}
    for role in ("white", "yellow"):
        polygons = shapely.polygons(geometry.get((role, 0), np.empty((0, 3))).reshape(-1, 3, 3)[:, :, [0, 2]])
        valid = polygons[shapely.area(polygons) > 1e-10]
        result[role] = (valid, STRtree(valid))
    return result


def marking_area(index, role, envelope):
    polygons, tree = index[role]
    return shapely.union_all(shapely.intersection(polygons[tree.query(envelope, predicate="intersects")], envelope))


def same_markings(original, active, envelope, role):
    before = marking_area(original, role, envelope)
    after = marking_area(active, role, envelope)
    if before.symmetric_difference(after).area > .002:
        # Float32 tessellation can move a boundary by micrometres without
        # changing the retained stripe. Both covers checks reject real gaps.
        if not before.buffer(TOLERANCE_M).covers(after) or not after.buffer(TOLERANCE_M).covers(before):
            raise ValueError("Inherited intersection markings differ from the archived treatment.")
    return before


def source_control(identity, kind, original_controls, controls, road_ids):
    old, live = original_controls[identity], controls[identity]
    if (old["kind"] != kind or live["kind"] != kind or not road_ids.intersection(old["source_way_ids"]) or
            live["source_way_ids"] != old["source_way_ids"] or live["position"][::2] != old["position"][::2]):
        raise ValueError("Intersection fixture or crossing lost its mapped source control.")
    return old


def crossing_area(row, branches, roads, original_controls, controls, mapped, cfg):
    center = Point(row["center"])
    branch = min((arm for arm in branches if arm["road_id"] == row["road_id"]),
                 key=lambda arm: arm["line"].distance(center))
    p, tangent, right = frame(branch["line"], branch["line"].project(center))
    width = branch["width_m"]
    expected = rectangle(p, tangent, right, cfg["crosswalk_depth_m"]/2, -width/2+.12, width/2-.12)
    area = shape(row["area"])
    endpoints = [p+right*side*(width/2+.35) for side in (-1, 1)]
    if (not area.is_valid or not area.equals_exact(expected, .0001) or
            not np.allclose(row["endpoints"], endpoints, atol=.0001, rtol=0) or
            row["dimensions_basis"] != "artist_inferred" or
            row["basis"] != ("mapped_node" if mapped else "artist_inferred") or
            row["stripes"] != len(np.arange(-width/2+.5, width/2-.3, cfg["stripe_spacing_m"]))):
        raise ValueError("Inherited crossing geometry no longer matches its source approach.")
    identity = row["source_node_id"]
    if mapped:
        control = source_control(identity, "crossing", original_controls, controls,
                                 {roads[row["road_id"]]["source_feature_id"]})
        point = Point(control["position"][::2])
        if branch["line"].distance(point) >= .15 or point.distance(center) >= .15:
            raise ValueError("Inherited crossing no longer matches its mapped node position.")
    elif identity is not None:
        raise ValueError("Inferred crossing cannot claim a mapped source node.")
    return area


def verify_approach(item, branches, node, control_type, mapped, roads, original_controls, controls):
    signal = item["kind"] == "signal"
    facing = np.asarray(item["outward"])
    arm, = [branch for branch in branches if branch["road_id"] == item["road_id"] and
            frame(branch["line"], 1)[1] @ facing > .85]
    principal = frame(max(branches, key=lambda branch: branch["width_m"])["line"], 1)[1]
    if (item["kind"] != {"signals": "signal", "minor_stop": "stop"}.get(control_type) or
            type(item["axis"]) is not int or item["axis"] != (0 if abs(frame(arm["line"], 1)[1] @ principal) > .85 else 1) or
            not math.isclose(float(np.linalg.norm(facing)), 1, abs_tol=1e-8, rel_tol=0) or
            item["control_basis"] != ("mapped_node" if mapped else "artist_inferred") or
            item["walking_strip_overlap_m2"] != 0 or item["road_clearance_m"] < .5):
        raise ValueError("Intersection control lost its inherited approach, phase or placement basis.")
    offset = (np.asarray(item["position"])-node) @ facing
    if signal:
        if (item.get("mounting") != "far_side" or offset >= 0 or
                item.get("mount_road_id") not in {branch["road_id"] for branch in branches}):
            raise ValueError("Signal lost its recorded far-side mount.")
    elif offset <= 0 or not arm["incoming"]:
        raise ValueError("Stop sign no longer serves an incoming inherited approach.")
    ids = item["source_node_ids"]
    if (mapped and not ids) or (not mapped and ids) or len(set(ids)) != len(ids):
        raise ValueError("Intersection control source node inventory changed.")
    road_ids = ({roads[branch["road_id"]]["source_feature_id"] for branch in branches} if signal
                else {roads[item["road_id"]]["source_feature_id"]})
    for identity in ids:
        control = source_control(identity, "traffic_signals" if signal else "stop", original_controls, controls, road_ids)
        point = Point(control["position"][::2])
        if (signal and (point.distance(Point(node)) >= 3 or len(road_ids.intersection(control["source_way_ids"])) < 2)
                or (not signal and arm["line"].distance(point) >= .15)):
            raise ValueError("Intersection control is outside its original source-node scope.")
    return (arm["road_id"], arm["line"].wkt)


def material_rows(report, scene, document, signal, roles):
    names = {material["name"] for material in document["materials"]}
    rows = sorted((row for row in report["assignments"] if row["scene"] == scene), key=lambda row: row["mesh"])
    if [row["mesh"] for row in rows] != sorted(names-{"Traffic_letter"}):
        raise ValueError("Intersection fixture is missing its semantic material surfaces.")
    for row in rows:
        role = row["mesh"]
        mode = "standard" if signal and role in LENSES else "detail"
        if ((row["scope"], row["surface"], row["material_name"], row["mode"]) != ("layer", 0, role, mode) or
                row["selection"]["material"] != roles[role] or
                row["definition_sha256"] != material_signature(row["selection"])):
            raise ValueError("Intersection fixture material or controller ownership changed.")
    if "Traffic_letter" in names:
        clean, = [row for row in report["coverage"] if row["scene"] == scene and row["mesh"] == "Traffic_letter"]
        if clean["status"] != "intentional_clean":
            raise ValueError("Inherited stop sign lettering lost its clean material.")
    return rows


def verify_fixture(item, cfg, document, lettered):
    expected = gltf_document(fixture_geometry(item, cfg),
                             batch_prefixes={role+"_": "Traffic_"+role for role in cfg["palette"]})
    if lettered:
        if item["kind"] != "stop":
            raise ValueError("Lettering cannot own a signal controller.")
        # The separately verified font pass can only replace the letter
        # primitive. The protected board and pole still match this kit.
        a = indexed_geometry(expected, embedded_buffers(expected))
        b = indexed_geometry(document, embedded_buffers(document))
        if (a.keys() != b.keys() or expected["materials"] != document["materials"] or
                any(not np.array_equal(a[key], b[key]) for key in a if key[0] != "Traffic_letter")):
            raise ValueError("Lettered stop sign lost its shared board and pole geometry.")
    elif document != expected:
        raise ValueError("Inherited intersection fixture geometry differs from the shared kit.")


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Intersection preservation needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        file = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return file

    path = city[FIELD]
    if path not in (ORIGINAL_REPORT, "typography/intersections_report.json"):
        raise ValueError("Unsupported intersection producer report path.")
    report = read_json(pinned(path))
    cfg, junctions = report["profile"], report["junctions"]
    if (report.get("kind") != "SOURCE_LINKED_OR_EXPLICITLY_INFERRED_INTERSECTION_VISUALS" or
            not re.fullmatch(r"[0-9a-f]{64}", report["source_manifest_sha256"]) or
            report["paving_geometry_changed"] is not True or
            any(report.get(key) is not False for key in ("collision_changed", "road_geometry_changed", "imagery_used", "network_used")) or
            not 1 <= len(junctions) <= limits["maximum_junctions"] or
            len({tuple(row["node"]) for row in junctions}) != len(junctions) or
            not city.get("rendering_repairs", {}).get("paving_uv")):
        raise ValueError("Intersection preservation requires the archived treatment and its separately verified paving.")
    pinned(ATTRIBUTION)
    plan = read_json(pinned("intersections/plan.json"))
    if plan.get("schema_version") != 1 or plan.get("junctions") != [row["selection"] for row in junctions]:
        raise ValueError("Intersection report no longer agrees with its original junction selections.")
    pinned("intersections/paving_uv.json")
    baseline_path, baseline, original_data = archived_context(parent, city, data, pinned)
    source_map = baseline["map"]
    if not baseline_path and city.get("expansion"):
        prior = read_json(hashed_asset(parent, city, city["expansion"], limits["maximum_json_bytes"]))
        contract = prior.get("reviewed_preservation", {}).get("finish_contracts", {}).get(FIELD)
        if contract:
            source_map = contract["source_map"]
            original_data = read_json(pinned(source_map))
    pinned(source_map)
    if baseline.get(FIELD) != path or baseline["files"].get(path) != evidence[path]:
        raise ValueError("Intersection report disagrees with the archived terrain baseline.")
    old_markings = marking_index(pinned(ORIGINAL_STREET, scene=True))
    street = street_owner(city)["scene"]
    current_markings = marking_index(pinned(street, scene=True))
    paving = TriangleSurface(sidewalk_faces(parent, city))
    roles = read_json(ROOT/"config/scenery_materials.json")["roles"]
    active = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    roads = {row["id"]: row for row in original_data["roads"]}
    current_roads = {row["id"]: row for row in data["roads"]}
    original_controls = {row["id"]: row for row in original_data.get("traffic_controls", [])}
    controls = {row["id"]: row for row in data.get("traffic_controls", [])}
    lettering_jobs = {}
    if path != ORIGINAL_REPORT:
        # The lettering preservation contract checks these patched documents
        # in full. Unlettered fixtures still match the shared intersection kit.
        letter_report = read_json(pinned(city["typography"]))
        pinned(ORIGINAL_REPORT)
        lettering_jobs = {job["target"]: job for job in letter_report["jobs"] if job["role"] == "Traffic_letter"}
    bindings, crossings, views = [], [], []
    for junction in sorted(junctions, key=lambda row: row["node"]):
        spec = junction["selection"]
        node, arms = approaches(original_data, spec["road_ids"], spec.get("junction_index", 0))
        for identity in {arm["road_id"] for arm in arms}:
            before, after = roads[identity], current_roads[identity]
            if (any(before.get(key) != after.get(key) for key in ("source_feature_id", "width_m", "properties")) or
                    [p[::2] for p in before["centerline"]] != [p[::2] for p in after["centerline"]]):
                raise ValueError("Intersection source approach changed during expansion.")
        mapped = spec.get("control") == "auto"
        if (junction["node"] != node.tolist() or junction["control_basis"] != ("mapped_nodes" if mapped else "artist_inferred") or
                spec.get("basis", "artist_inferred") != junction["control_basis"]):
            raise ValueError("Intersection lost its original source junction or evidence basis.")
        zone = shape(junction["treatment_area"])
        if zone.is_empty or not zone.is_valid or zone.geom_type not in {"Polygon", "MultiPolygon"}:
            raise ValueError("Invalid historical intersection treatment envelope.")
        for role in ("white", "yellow"):
            same_markings(old_markings, current_markings, zone, role)
        for crossing in junction["crossings"]:
            area = crossing_area(crossing, arms, roads, original_controls, controls, mapped, cfg)
            if (same_markings(old_markings, current_markings, area, "white").area <= 0 or
                    any(paving.coverage.distance(Point(point)) >= .55 for point in crossing["endpoints"])):
                raise ValueError("Inherited crossing lacks its markings or existing paved landings.")
            crossings.append(crossing["area"])
        seen = set()
        for item in sorted(junction["fixtures"], key=lambda row: row["scene"]):
            key = verify_approach(item, arms, node, junction["control_type"], mapped, roads, original_controls, controls)
            if key in seen:
                raise ValueError("Duplicate inherited fixture on one intersection approach.")
            seen.add(key)
            scene = item["scene"]
            document = read_json(pinned(scene, scene=True))
            signal = item["kind"] == "signal"
            credit = "typography/ATTRIBUTION.md" if scene in lettering_jobs else ATTRIBUTION
            verify_fixture(item, cfg, document, scene in lettering_jobs)
            entry = static_layer(city, baseline, baseline_path, scene, credit, pinned)
            x, z = item["position"]
            y = item["base_y"]
            expected = dict(scene=entry["scene"], attribution=credit, translation=[x, y, z])
            if signal:
                expected["signal_axis"] = item["axis"]
            pole = Point(x, z).buffer(.19, quad_segs=4)
            if entry != expected or not pole.equals_exact(Polygon(item["footprint"]), TOLERANCE_M):
                raise ValueError("Intersection fixture transform, envelope or signal axis changed.")
            support = paving.qualify(pole, support_policy())
            if any(abs(support[key]-y) > TOLERANCE_M for key in ("elevation_m", "maximum_elevation_m")):
                raise ValueError("Intersection fixture lost its original flat mount support.")
            cycle = (["red", "red", "red", "green", "amber", "red"] if item["axis"]
                     else ["green", "amber", "red", "red", "red", "red"])
            native = dict(axis=item["axis"], phases=cycle) if signal else dict(axis=-1, phases=[])
            triangles = sum(document["accessors"][primitive["indices"]]["count"]//3
                            for mesh in document["meshes"] for primitive in mesh["primitives"])
            bindings.append(dict(scene=entry["scene"], native=native, triangles=triangles, support=support,
                                 materials=material_rows(active, entry["scene"], document, signal, roles)))
        x, z = node
        views.append(dict(name=f"intersections_{len(views):02d}", position=[x+11, 13, z+13],
                          target=[x, 1, z], fov=60))
    active_scenes = {row["scene"] for row in bindings}
    count = sum(row["triangles"] for row in bindings)
    if (len(active_scenes) != len(bindings) or len(bindings) > limits["maximum_fixtures"] or
            len(crossings) > limits["maximum_crossings"] or
            count != report["fixture_triangles"] or count > cfg["triangle_budget"] or
            any(row["scene"] not in active_scenes for row in city.get("visual_layers", [])
                if row.get("attribution") == ATTRIBUTION or "signal_axis" in row)):
        raise ValueError("Intersection report does not account for the complete active fixture batch.")
    return dict(capability=CAPABILITY, report=path, source_map=source_map, evidence=evidence, bindings=bindings,
                crossings=crossings, capture_views=views[:limits["capture_budget"]], triangles=count,
                historical_verification_reused=False)

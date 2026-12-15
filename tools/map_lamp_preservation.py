"""Retain a complete unlit fixture batch with independently verified support."""
import hashlib
import math
from pathlib import PurePosixPath
import re

import numpy as np
from shapely.geometry import LineString, MultiPoint, Polygon

from tools import city_lamp_props as lamps, fixture_continuation
from tools.city_package import vector
from tools.map_rendering_preservation import hashed_asset
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, read_json
from tools.scenery_materials import policy as material_policy
from tools.surface_policy import signature as material_signature

FIELD = "lamp_props"
CAPABILITY = "inherited_unlit_lamps_expansion_v1"


def material_rows(report, scene, roles):
    rows = sorted((row for row in report["assignments"] if row["scene"] == scene), key=lambda row: row["mesh"])
    if [row["mesh"] for row in rows] != sorted(roles):
        raise ValueError("Inherited fixture is missing its two semantic material surfaces.")
    for row in rows:
        if ((row["scope"], row["surface"], row["material_name"], row["mode"]) != ("layer", 0, row["mesh"], "detail") or
                row["selection"]["material"] != roles[row["mesh"]] or
                row["definition_sha256"] != material_signature(row["selection"])):
            raise ValueError("Inherited fixture material assignment changed.")
    return rows


def street_support(item, road, cfg, paving, modern):
    side, along = item["source_side"], item["source_distance_m"]
    if (not lamps.supported_street_road(road) or type(side) is not int or side not in (-1, 1) or
            type(along) not in (int, float) or not math.isfinite(along)):
        raise ValueError("Invalid inherited fixture road or source slot.")
    line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
    start = cfg["end_clearance_m"]+(cfg["spacing_m"]/2 if side == 1 else 0)
    slot = round((along-start)/cfg["spacing_m"])
    if (slot < 0 or not math.isclose(along, start+slot*cfg["spacing_m"], abs_tol=1e-8, rel_tol=0) or
            along >= line.length-cfg["end_clearance_m"] or item["anchor_id"] != f"{road['id']}/lamp/{side}/{slot}"):
        raise ValueError("Inherited fixture no longer agrees with its frozen road slot.")
    anchor, tangent, outward = lamps.street_anchor(line, road["width_m"], side, along)
    if (not np.allclose(anchor, np.asarray(item["position"])[[0, 2]], atol=1e-8, rtol=0) or
            not np.allclose(tangent, item["tangent"], atol=1e-8, rtol=0) or
            not np.allclose(outward, item["outward"], atol=1e-8, rtol=0) or
            item["kit_version"] != 3 or item["variant"] != lamps.variant_for(road["id"], cfg["street_variants"])):
        raise ValueError("Inherited street fixture transform or variant differs from its source anchor.")
    support = item["support"]
    if support["kind"] != "exported_sidewalk_triangles":
        raise ValueError("Inherited street fixture needs exported sidewalk support.")
    if modern:
        qualified = support  # Validated by the frozen continuation-state reader.
    else:
        if set(support) != {"kind", "elevation_m", "relief_m"}:
            raise ValueError("Unsupported legacy fixture support record.")
        qualified = paving.qualify(lamps.street_base(anchor, tangent, outward), support_policy())
        if any(not math.isclose(qualified[key], support[key], abs_tol=.0002, rel_tol=0)
               for key in ("elevation_m", "relief_m")):
            raise ValueError("Legacy street fixture no longer agrees with whole-base sidewalk support.")
    if not math.isclose(item["position"][1], qualified["elevation_m"], abs_tol=.0002, rel_tol=0):
        raise ValueError("Inherited street fixture base elevation changed.")
    return qualified


def closeup(item):
    x, y, z = item["position"]
    nx, nz = item["outward"]
    tx, tz = item["tangent"]
    if item["kit"] == "street_furniture":
        nx, nz = -nx, -nz
    rise, distance = (2, 6) if item["kit"] == "street_furniture" else (0, 3)
    return dict(name="lamp_props_"+fixture_continuation.signature(item["anchor_id"])[:16], fov=53,
                target=[x, y+rise, z], position=[x+nx*distance+tx, y+rise+.4, z+nz*distance+tz])


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Lamp preservation needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        file = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return file

    path = city[FIELD]
    if not isinstance(path, str):
        raise ValueError("Inherited lamps need a hashed producer report.")
    report = read_json(pinned(path))
    source = report.get("source_city_sha256")
    cfg = lamps.validate_policy(report["profile"])
    modern = "continuation_state" in report
    if (not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source) or
            path != f"lamp_props/{source[:16]}/report.json" or report.get("schema_version") != 1 or
            report.get("kind") != "INFERRED_UNLIT_FIXTURE_PROPS" or
            report.get("inherited_assets_preserved") is not True or
            report.get("automatic_pipeline_adapter") not in {"review_required_explicit_additive_adapter_only",
                                                             "available_with_review_limits"} or
            any(report.get(key) is not False for key in ("map_changed", "collision_changed", "active_lights_added")) or
            report.get("retained_instances", 0) != 0 or "inherited_report" in report):
        raise ValueError("Lamp preservation needs one full initial unlit batch; additive continuations need review.")
    rows = report["placements"]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= cfg["maximum_street_instances"]+cfg["maximum_wall_instances"] or
            any(not isinstance(row.get("anchor_id"), str) or row.get("kit") not in ("street_furniture", "building_life")
                for row in rows) or len({row["anchor_id"] for row in rows}) != len(rows)):
        raise ValueError("Inherited fixture anchors must be unique and within the batch budget.")
    folder = PurePosixPath(path).parent.as_posix()
    attribution, coverage = folder+"/ATTRIBUTION.md", folder+"/scenery_finish.json"
    all_layers = [entry for entry in city.get("visual_layers", []) if entry["scene"].startswith("lamp_props/")]
    layers = {entry["scene"]: entry for entry in all_layers}
    if (len(all_layers) != len(rows) or set(layers) != {row["scene"] for row in rows} or
            any(entry["scene"].startswith("lamp_props/") for entry in city["visual_overrides"])):
        raise ValueError("Fixture report does not account for the complete active batch.")
    pinned(attribution)
    historical = read_json(pinned(coverage))
    active = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    roles = {role: material_policy()["roles"][role] for role in ("Fixture_metal", "Fixture_lamp")}
    streets = sum(row["kit"] == "street_furniture" for row in rows)
    paving = TriangleSurface(lamps.sidewalk_faces(parent, city)) if streets else None
    if modern:
        fixture_continuation.load(parent, city, data, cfg, paving)
    roads, buildings = ({row["id"]: row for row in data[key]} for key in ("roads", "buildings"))
    hosts, mounts = {}, {}
    bindings, views = [], {"street_furniture": [], "building_life": []}
    triangles = 0
    for row in sorted(rows, key=lambda row: row["anchor_id"]):
        anchor, scene = row["anchor_id"], row["scene"]
        name = hashlib.sha256(anchor.encode()).hexdigest()[:20]+".gltf"
        if (scene != folder+"/"+name or not vector(row["position"]) or
                layers[scene] != dict(scene=scene, attribution=attribution, translation=row["position"]) or
                row["basis"] != "artist_inferred" or row["profile_version"] != cfg["version"]):
            raise ValueError("Fixture descriptor lost its stable anchor or transform.")
        if row["kit"] == "street_furniture":
            support = street_support(row, roads[row["source_road_id"]], cfg, paving, modern)
        else:
            identity = row["building_id"]
            if identity not in mounts:
                host, = [entry for entry in city["visual_overrides"] if entry.get("building_id") == identity]
                design_path = (PurePosixPath(host["scene"]).parent/"design.json").as_posix()
                pinned(host["scene"], scene=True)
                design = read_json(pinned(design_path))
                mounts[identity] = {item["anchor_id"]: item for item in
                                    lamps.verified_wall_mounts(parent, host, buildings[identity], design, cfg)}
                hosts[identity] = dict(descriptor=host, building_sha256=fixture_continuation.signature(buildings[identity]))
            mount = mounts[identity].get(anchor)
            if mount is None or any(row.get(key) != value for key, value in mount.items()):
                raise ValueError("Inherited wall fixture no longer agrees with its verified low-rise mount.")
            support = row["support"]
        geometry = lamps.world_geometry(row)
        document = lamps.fixture_document(geometry, row["position"])
        if read_json(pinned(scene, scene=True)) != document:
            raise ValueError("Inherited fixture geometry or base material differs from its shared kit.")
        points = np.asarray([point for _, face, _, _ in geometry for point in face])
        if (not np.allclose(points.min(axis=0), row["bounds_min"], rtol=0, atol=1e-6) or
                not np.allclose(points.max(axis=0), row["bounds_max"], rtol=0, atol=1e-6) or
                Polygon(row["footprint"]).hausdorff_distance(MultiPoint(points[:, [0, 2]]).convex_hull) > 1e-6):
            raise ValueError("Inherited fixture geometry and reported envelope disagree.")
        surfaces = {node["name"]: document["accessors"][document["meshes"][node["mesh"]]["primitives"][0]["indices"]]["count"]//3
                    for node in document["nodes"]}
        triangles += sum(surfaces.values())
        bindings.append(dict(scene=scene, anchor_id=anchor, surfaces=surfaces, support=support,
                             historical_materials=material_rows(historical, scene, roles),
                             active_materials=material_rows(active, scene, roles)))
        views[row["kit"]].append(closeup(row))
    walls = len(rows)-streets
    if ((streets, walls, triangles) != (report["street_count"], report["wall_count"], report["geometry_triangles"]) or
            streets > cfg["maximum_street_instances"] or walls > cfg["maximum_wall_instances"] or
            triangles > cfg["triangle_budget"]):
        raise ValueError("Fixture report totals disagree with the inherited batch or budget.")
    captures = sorted([(i, kind, view) for kind, items in views.items() for i, view in enumerate(items)])
    return dict(capability=CAPABILITY, report=path, evidence=evidence, bindings=bindings, hosts=hosts,
                street_count=streets, wall_count=walls, triangles=triangles,
                capture_views=[view for _, _, view in captures[:limits["capture_budget"]]],
                historical_verification_reused=False)

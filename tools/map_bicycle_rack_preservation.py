"""Preserve installed bicycle racks, physical mounting feet and bicycle space."""
import math
import re

import numpy as np
from shapely.geometry import LineString, Polygon

from tools.city_finish import (bicycle_rack_anchor, bicycle_rack_document, furniture_geometry, furniture_slot,
                               prop_footprint, validate_furniture)
from tools.city_lamp_props import sidewalk_faces, supported_street_road
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, read_json
from tools.surface_policy import signature as material_signature

FIELD = "furniture_extension"
CAPABILITY = "inherited_bicycle_racks_expansion_v1"
REPORT = "furniture_extension/report.json"
ATTRIBUTION = "furniture_extension/ATTRIBUTION.md"
ROLE = "Furniture_metal"
POSITION_TOLERANCE_M = .0002


def slot_envelope(item, road, cfg):
    side, along = item["source_side"], item["source_distance_m"]
    if (not supported_street_road(road) or type(side) is not int or side not in (-1, 1) or
            type(along) not in (int, float) or not math.isfinite(along)):
        raise ValueError("Invalid inherited bicycle rack road or curb slot.")
    line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
    start = 10+(cfg["slot_spacing_m"]/2 if side == 1 else 0)
    slot = round((along-start)/cfg["slot_spacing_m"])
    if (slot < 0 or not math.isclose(along, start+slot*cfg["slot_spacing_m"], abs_tol=1e-8, rel_tol=0) or
            along >= line.length-10 or item["anchor_id"] != bicycle_rack_anchor(item)):
        raise ValueError("Inherited bicycle rack lost its stable road slot.")
    _, tangent, outward, anchor = furniture_slot(line, road["width_m"], side, along, "bike_rack")
    if (not np.allclose(tangent, item["tangent"], atol=1e-8, rtol=0) or
            not np.allclose(outward, item["outward"], atol=1e-8, rtol=0) or
            not np.allclose(anchor, item["position"], atol=1e-8, rtol=0)):
        raise ValueError("Inherited bicycle rack transform differs from its curb slot.")
    envelope = prop_footprint("bike_rack", anchor, tangent, outward)
    recorded = Polygon(item["footprint"])
    if (not recorded.is_valid or not envelope.equals_exact(recorded, 1e-8) or
            item["reserved_bicycle_envelope"] is not True or item["walking_strip_overlap_m2"] != 0):
        raise ValueError("Inherited bicycle rack lost its full reserved bicycle envelope.")
    return envelope


def foot_support(geometry, elevation, paving):
    feet = [Polygon([(x, z) for x, _, z in face]) for _, face, _, _ in geometry
            if all(y == elevation for _, y, _ in face)]
    if len(feet) != 4:
        raise ValueError("Bicycle rack does not have its four shared-kit mounting feet.")
    limits = support_policy()
    supports = [paving.qualify(foot, limits) for foot in feet]
    if any(abs(record[key]-elevation) > POSITION_TOLERANCE_M for record in supports
           for key in ("elevation_m", "maximum_elevation_m")):
        raise ValueError("Inherited bicycle rack mounting feet no longer meet the flat sidewalk.")
    return supports


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Rack preservation needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        asset = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return asset

    if city.get(FIELD) != REPORT:
        raise ValueError("Bicycle rack preservation requires the original furniture-extension report.")
    report = read_json(pinned(REPORT))
    cfg, rows, elevation = report["settings"], report["instances_data"], report["source_paving_y"]
    validate_furniture(cfg)
    if (report.get("kind") != "INFERRED_ADDITIVE_BICYCLE_RACKS" or
            not re.fullmatch(r"[0-9a-f]{64}", report["source_manifest_sha256"]) or
            any(report.get(key) is not False for key in ("collision_changed", "collision_added", "network_used")) or
            type(elevation) not in (int, float) or not math.isfinite(elevation) or
            cfg["pattern"] != ["bike_rack"] or cfg["slot_spacing_m"] != 24 or cfg["building_clearance_m"] != 2 or
            cfg["max_instances"] != 8 or report["reserved_walking_strip_width_m"] != cfg["walking_strip_width_m"] or
            not isinstance(rows, list) or not 1 <= len(rows) <= cfg["max_instances"] or report["instances"] != len(rows) or
            report["counts"].get("bike_rack") != len(rows) or sum(report["counts"].values()) != len(rows) or
            len({row["anchor_id"] for row in rows}) != len(rows)):
        raise ValueError("Unsupported or incomplete bicycle-rack producer report.")
    scenes = [f"furniture_extension/rack_{i}.gltf" for i in range(len(rows))]
    if {path for path in city["files"] if path.startswith("furniture_extension/")} != {REPORT, ATTRIBUTION, *scenes}:
        raise ValueError("Bicycle rack report does not account for the entire archived batch.")
    pinned(ATTRIBUTION)
    baseline_path, baseline, _ = archived_context(parent, city, data, pinned)
    if baseline.get(FIELD) != REPORT or baseline["files"].get(REPORT) != evidence[REPORT]:
        raise ValueError("Bicycle rack report disagrees with the archived terrain baseline.")
    roads = {road["id"]: road for road in data["roads"]}
    coverage = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    paving = TriangleSurface(sidewalk_faces(parent, city))
    available = paving.coverage.buffer(POSITION_TOLERANCE_M)
    bindings, views = [], {}
    for item, scene in zip(rows, scenes):
        if (item["kind"] != "bike_rack" or item["kit"] != "street_furniture" or item["kit_version"] != 2 or
                item["placement"] != "artist_inferred" or item["support"] != dict(kind="exported_sidewalk", elevation_m=elevation)):
            raise ValueError("Unsupported inherited bicycle rack kit or support.")
        x, z = item["position"]
        installed = read_json(pinned(scene, scene=True))
        layer = static_layer(city, baseline, baseline_path, scene, ATTRIBUTION, pinned)
        if layer.get("translation") != [x, 0, z]:
            raise ValueError("Inherited bicycle rack layer moved from its curb slot.")
        envelope = slot_envelope(item, roads[item["source_road_id"]], cfg)
        if not available.covers(envelope):
            raise ValueError("Inherited bicycle envelope no longer has full sidewalk coverage.")
        geometry = furniture_geometry([item], elevation)
        if installed != bicycle_rack_document(item, geometry):
            raise ValueError("Bicycle rack mesh or base metal differs from the shared kit.")
        support = foot_support(geometry, elevation, paving)
        material, = [row for row in coverage["assignments"] if row["scene"] == layer["scene"]]
        if ((material["scope"], material["mesh"], material["surface"], material["material_name"], material["mode"]) !=
                ("layer", ROLE, 0, ROLE, "detail") or material["selection"]["material"] != "metal_painted" or
                material["definition_sha256"] != material_signature(material["selection"])):
            raise ValueError("Inherited bicycle rack lost its applied metal assignment.")
        bindings.append(dict(scene=layer["scene"], anchor_id=item["anchor_id"], material=material,
                             envelope=item["footprint"], feet=support,
                             triangles=sum(len(face)-2 for _, face, _, _ in geometry)))
        views[item["anchor_id"]] = dict(name="furniture_extension_"+item["anchor_id"].split("/")[1], fov=55,
                                       position=[x+4, elevation+2, z+4], target=[x, elevation+.4, z])
    active = {row["scene"] for row in bindings}
    if (active != {row["scene"] for row in city.get("visual_layers", []) if row.get("attribution") == ATTRIBUTION} or
            any(row["scene"] in active | set(scenes) for row in city["visual_overrides"])):
        raise ValueError("Bicycle rack report does not account for the complete active batch.")
    count = sum(row["triangles"] for row in bindings)
    if count != report["geometry_triangles"] or count > 4000:
        raise ValueError("Bicycle rack report triangle total is inconsistent.")
    captures = [views[key] for key in sorted(views)[:limits["capture_budget"]]]
    return dict(capability=CAPABILITY, report=REPORT, evidence=evidence, bindings=bindings,
                capture_views=captures, triangles=count, historical_verification_reused=False)

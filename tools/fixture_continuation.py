"""Frozen street-fixture continuation state. No reviewed geometry is regenerated."""
import copy
import hashlib
import json
import math

import numpy as np
from shapely.geometry import LineString, MultiPoint, Polygon

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_package import asset_path, digest
from tools.lamp_props import STREET_VARIANTS, WALL_VARIANTS, fixture_geometry
from tools.placement_surfaces import support_policy
from tools.reconstruct import read_json

MAXIMUM_REPORT_BYTES = 16*1024*1024


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def state(data, placements, city):
    ids = {item["source_road_id"] for item in placements if item["kit"] == "street_furniture"}
    roads = {}
    for road in data["roads"]:
        if road["id"] in ids:
            roads[road["id"]] = {key: copy.deepcopy(road.get(key)) for key in (
                "source_feature_id", "width_m", "centerline", "is_bridge", "is_tunnel", "properties")}
    if set(roads) != ids:
        raise ValueError("Fixture continuation lost its source road identity.")
    building_ids = {item["building_id"] for item in placements if item["kit"] == "building_life"}
    buildings = {}
    for building in data["buildings"]:
        if building["id"] in building_ids:
            entries = [entry for entry in city["visual_overrides"] if entry.get("building_id") == building["id"]]
            if len(entries) != 1:
                raise ValueError("Inherited wall fixture has no unique building override.")
            entry = entries[0]
            buildings[building["id"]] = dict(source=copy.deepcopy(building), override=copy.deepcopy(entry),
                                              scene_sha256=city["files"][entry["scene"]])
    if set(buildings) != building_ids:
        raise ValueError("Fixture continuation lost its wall association.")
    return dict(version=1, georeference=copy.deepcopy(data.get("georeference")),
                support_policy=support_policy(),
                kit_geometry_sha256=signature({variant: fixture_geometry(variant)
                                               for variant in STREET_VARIANTS+WALL_VARIANTS}),
                source_roads=roads, source_buildings=buildings)


def load(city_path, city, data, cfg, paving):
    relative = city["lamp_props"]
    if relative not in city["files"]:
        raise ValueError("Inherited fixture report must be hashed.")
    path = asset_path(city_path, relative)
    if path.stat().st_size > MAXIMUM_REPORT_BYTES:
        raise ValueError("Fixture continuation report exceeds its byte budget.")
    report = read_json(path)
    if (report.get("schema_version") != 1 or report.get("kind") != "INFERRED_UNLIT_FIXTURE_PROPS" or
            report.get("profile") != cfg or not isinstance(report.get("continuation_state"), dict)):
        raise ValueError("Fixture continuation needs matching frozen recipe and explicit state; legacy migration requires review.")
    placements = report.get("placements", [])
    if (not isinstance(placements, list) or not placements or
            len(placements) > cfg["maximum_street_instances"]+cfg["maximum_wall_instances"] or
            any(not isinstance(item.get("anchor_id"), str) for item in placements) or
            len({item["anchor_id"] for item in placements}) != len(placements)):
        raise ValueError("Inherited fixture anchors must be unique.")
    expected = state(data, placements, city)
    prior = report["continuation_state"]
    for key in ("version", "georeference", "support_policy", "kit_geometry_sha256", "source_buildings"):
        if prior.get(key) != expected[key]:
            raise ValueError("Fixture continuation recipe/frame changed; reviewed props require explicit review.")
    if set(prior.get("source_roads", {})) != set(expected["source_roads"]):
        raise ValueError("Fixture continuation road inventory changed.")
    for identity, before in prior["source_roads"].items():
        current = expected["source_roads"][identity]
        for key in before:
            if key == "centerline":
                if current[key][:len(before[key])] != before[key]:
                    raise ValueError("Inherited fixture source-road prefix changed: "+identity)
            elif current[key] != before[key]:
                raise ValueError("Inherited fixture source-road frame changed: "+identity)
    counts = dict(street_furniture=0, building_life=0)
    triangles = 0
    for item in placements:
        if item.get("kit") not in counts:
            raise ValueError("Unknown inherited fixture kit; review required.")
        counts[item["kit"]] += 1
        scene = item.get("scene")
        if (scene not in city["files"] or city["files"][scene] != item.get("scene_sha256") or
                digest(asset_path(city_path, scene)) != item["scene_sha256"]):
            raise ValueError("Inherited fixture backing asset changed.")
        layers = [layer for layer in city.get("visual_layers", []) if layer.get("scene") == scene]
        if len(layers) != 1 or signature(layers[0]) != item.get("instance_sha256"):
            raise ValueError("Inherited fixture descriptor/placement changed.")
        if layers[0].get("translation", [0, 0, 0]) != item["position"]:
            raise ValueError("Inherited fixture transform no longer agrees with its anchor.")
        document, buffers = load_scene(asset_path(city_path, scene))
        if document.get("animations") or document.get("skins"):
            raise ValueError("Unsupported inherited fixture animation/controller.")
        offsets, positions = node_offsets(document), []
        for index, node in enumerate(document["nodes"]):
            for primitive in document["meshes"][node["mesh"]]["primitives"]:
                if primitive.get("mode", 4) != 4 or "indices" not in primitive:
                    raise ValueError("Unsupported inherited fixture geometry.")
                count = document["accessors"][primitive["indices"]]["count"]
                if type(count) is not int or count <= 0 or count % 3:
                    raise ValueError("Invalid inherited fixture triangle count.")
                triangles += count//3
                positions.extend(accessor(document, buffers, primitive["attributes"]["POSITION"])+
                                 offsets[index]+np.asarray(item["position"]))
        positions = np.asarray(positions)
        footprint = Polygon(item["footprint"])
        if (not np.isfinite(positions).all() or not footprint.is_valid or
                not np.allclose(positions.min(axis=0), item["bounds_min"], rtol=0, atol=1e-5) or
                not np.allclose(positions.max(axis=0), item["bounds_max"], rtol=0, atol=1e-5) or
                footprint.hausdorff_distance(MultiPoint(positions[:, [0, 2]]).convex_hull) > 1e-5):
            raise ValueError("Inherited fixture bounds/envelope disagree with its asset.")
        if item["kit"] == "street_furniture":
            from tools.city_lamp_props import street_anchor
            road = next(row for row in data["roads"] if row["id"] == item["source_road_id"])
            side, along = item.get("source_side"), item.get("source_distance_m")
            if type(side) is not int or side not in (-1, 1) or type(along) not in (int, float) or not math.isfinite(along):
                raise ValueError("Invalid inherited street-fixture source slot.")
            start = cfg["end_clearance_m"]+(cfg["spacing_m"]/2 if side == 1 else 0)
            slot = round((along-start)/cfg["spacing_m"])
            line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
            anchor, tangent, outward = street_anchor(line, road["width_m"], side, along)
            base = Polygon([anchor+tangent*x+outward*z for x, z in
                            [(-.16, -.16), (.16, -.16), (.16, .16), (-.16, .16)]])
            if (slot < 0 or abs(along-(start+slot*cfg["spacing_m"])) > 1e-8 or
                    along > line.length-cfg["end_clearance_m"] or
                    item["anchor_id"] != f"{road['id']}/lamp/{side}/{slot}" or
                    not np.allclose(anchor, np.asarray(item["position"])[[0, 2]], rtol=0, atol=1e-8) or
                    not np.allclose(tangent, item["tangent"], rtol=0, atol=1e-8) or
                    not np.allclose(outward, item["outward"], rtol=0, atol=1e-8) or
                    base.hausdorff_distance(Polygon(item["support"]["footprint"])) > 1e-8):
                raise ValueError("Inherited fixture anchor no longer agrees with its frozen road slot.")
            support = item.get("support", {})
            if support.get("method") != "whole_base_clipped_exported_triangles":
                raise ValueError("Legacy street-fixture support requires migration review.")
            current = paving.qualify(Polygon(support["footprint"]), support_policy())
            numeric = {"elevation_m", "maximum_elevation_m", "relief_m", "maximum_slope", "maximum_overlap_delta_m"}
            if (any(current.get(key) != support.get(key) for key in current if key not in numeric) or
                    any(not math.isclose(current[key], support.get(key, float("inf")), rel_tol=0, abs_tol=1e-8)
                        for key in numeric)):
                raise ValueError("Inherited fixture local support changed; no automatic relocation.")
    if (counts["street_furniture"] != report.get("street_count") or
            counts["building_life"] != report.get("wall_count") or
            type(report.get("street_count")) is not int or type(report.get("wall_count")) is not int or
            counts["street_furniture"] > cfg["maximum_street_instances"] or
            counts["building_life"] > cfg["maximum_wall_instances"] or
            type(report.get("geometry_triangles")) is not int or report["geometry_triangles"] != triangles or
            not 0 <= triangles <= cfg["triangle_budget"]):
        raise ValueError("Inherited fixture inventory exceeds or disagrees with cumulative budgets.")
    return report

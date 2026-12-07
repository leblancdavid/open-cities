"""Bind reviewed road paint to immutable layers, mapped evidence and road records."""
import math
import re

from shapely.geometry import LineString, Polygon, shape
from shapely.ops import transform

from tools.city_lane_markings import MAX_TRIANGLES as LANE_TRIANGLES, elevated, lane_count
from tools.city_mapped_crossings import MAX_TRIANGLES as CROSSING_TRIANGLES, eligible_crossing, mapped_zebra, single_line
from tools.city_package import asset_path
from tools.city_scenery import projection
from tools.map_expansion import METADATA_TAGS, features, source_paths
from tools.map_generator import signature
from tools.reconstruct import read_json

FIELDS = {"mapped_crossings", "lane_markings"}
PAINT_LAYER = re.compile(r"mapped_crossings/[0-9a-f]{16}/paint\.gltf")
LANE_LAYER = re.compile(r"lane_markings/[0-9a-f]{16}/road_[0-9]+\.gltf")


def triangle_count(parent, scene):
    gltf = read_json(asset_path(parent, scene))
    total = 0
    for mesh in gltf["meshes"]:
        for primitive in mesh["primitives"]:
            count = gltf["accessors"][primitive["indices"]]["count"]
            if primitive.get("mode", 4) != 4 or type(count) is not int or count <= 0 or count % 3:
                raise ValueError("Inherited road paint must have indexed triangle geometry.")
            total += count//3
    return total


def evidence(feature):
    return signature(dict(geometry=feature["geometry"],
                          properties={k: v for k, v in feature["properties"].items() if k not in METADATA_TAGS}))


def crossing_inventory(parent, city, data, report, layers, load_report):
    layout, _ = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    linked = {}
    for feature in source.values():
        tags = feature["properties"]
        if feature["geometry"]["type"] == "Point" and tags.get("highway") == "crossing":
            for key in tags.get("source_way_ids") or []:
                linked.setdefault(key, []).append(feature)
    project = projection(data["georeference"]["origin_lon_lat"])
    roads = {row["id"]: row for row in data["roads"]}
    rows = report["placements"]
    placements = {row["source_feature_id"]: row for row in rows}
    if len(placements) != len(rows):
        raise ValueError("Inherited crossing placements have duplicate source identities.")
    triangles, bindings = 0, {}
    for scene, layer in sorted(layers.items()):
        if not PAINT_LAYER.fullmatch(scene):
            continue
        path = scene.removesuffix("paint.gltf")+"report.json"
        producer = load_report(path, "MAPPED_CROSSING_PAINT", "access_verified")
        original_rows = producer["placements"]
        retained = producer.get("retained_crossings", 0)
        if (rows[:len(original_rows)] != original_rows or type(retained) is not int or
                not 0 <= retained < len(original_rows) or
                producer.get("added_crossings", len(original_rows)-retained) != len(original_rows)-retained or
                layer.get("translation", [0, 0, 0]) != [0, 0, 0]):
            raise ValueError("Inherited crossing layer no longer matches its producer report.")
        triangles += triangle_count(parent, scene)
        for row in original_rows[retained:]:
            identity = row["source_feature_id"]
            feature = source.get(identity)
            if (identity in bindings or feature is None or not eligible_crossing(feature["properties"]) or
                    row.get("anchor_id") != identity+"/paint" or
                    row.get("basis") != "mapped_crossing_alignment_inferred_paint"):
                raise ValueError("Inherited crossing lost its mapped path or original layer binding.")
            path_line = single_line(transform(project, shape(feature["geometry"])))
            footprint = Polygon(row["footprint"])
            if (path_line.geom_type != "LineString" or not footprint.is_valid or footprint.is_empty or
                    not path_line.buffer(1.6).covers(footprint)):
                raise ValueError("Inherited crossing paint no longer fits its mapped path.")
            nodes = sorted(linked.get(identity, []), key=lambda item: item["id"])
            road = roads.get(row.get("source_road_id"))
            if row.get("marking_evidence") == "mapped_zebra" and (
                    road is None or elevated(road) or not mapped_zebra(feature["properties"],
                                                                     [node["properties"] for node in nodes])):
                raise ValueError("Inherited clipped crossing lost its zebra evidence or road-deck binding.")
            bindings[identity] = dict(scene=scene, report=path, source=evidence(feature),
                                      nodes=[evidence(node) for node in nodes], road=signature(road))
    if bindings.keys() != placements.keys() or triangles > CROSSING_TRIANGLES or (
            "triangles" in report and report["triangles"] != triangles):
        raise ValueError("Inherited crossing layers or triangle totals do not match the active report.")
    return dict(bindings=bindings, triangles=triangles)


def lane_inventory(parent, data, report, layers):
    dimensions = report.get("dimensions")
    if (not isinstance(report.get("profile"), str) or not report["profile"] or
            not isinstance(dimensions, dict) or not dimensions or any(
                type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                for value in dimensions.values())):
        raise ValueError("Inherited lane paint needs a frozen regional profile.")
    roads = {row["id"]: row for row in data["roads"]}
    bindings, scenes, triangles = {}, set(), 0
    for row in report["placements"]:
        key, scene = row["road_id"], row["scene"]
        road = roads.get(key)
        lanes = lane_count(road) if road else 0
        if (key in bindings or scene in scenes or scene not in layers or road is None or
                not LANE_LAYER.fullmatch(scene) or not lanes or row.get("lanes") != lanes or
                row.get("anchor_id") != key+"/oneway-lane-paint" or
                row.get("basis") != "mapped_oneway_lane_count_inferred_white_dividers" or
                layers[scene].get("translation") != row.get("review_camera", {}).get("target")):
            raise ValueError("Inherited lane paint lost its mapped road or layer binding.")
        axis = LineString([point[::2] for point in road["centerline"]])
        area = shape(row["geometry"])
        if not area.is_valid or area.is_empty or not axis.buffer(road["width_m"]/2+.05).covers(area):
            raise ValueError("Inherited lane paint no longer fits its mapped road.")
        bindings[key] = dict(scene=scene, road=signature(road))
        scenes.add(scene)
        triangles += triangle_count(parent, scene)
    if triangles > LANE_TRIANGLES or report.get("triangles") != triangles:
        raise ValueError("Inherited lane paint triangle total does not match its layers.")
    return dict(bindings=bindings, triangles=triangles)


def inventory(parent, city, data, limits):
    from tools.map_finish_preservation import document

    def load_report(path, kind, unchanged):
        report = document(parent, city, path, limits)
        if (report.get("schema_version") != 1 or report.get("kind") != kind or
                report.get("collision_changed") is not False or report.get(unchanged) is not False or
                not isinstance(report.get("placements"), list) or not report["placements"] or
                not isinstance(report.get("source_layout_sha256"), str) or
                report["source_layout_sha256"] not in city["files"].values()):
            raise ValueError("Unsupported inherited road paint report: "+path)
        return report

    layers = {row["scene"]: row for row in city.get("visual_layers", [])}
    result = {}
    if path := city.get("mapped_crossings"):
        report = load_report(path, "MAPPED_CROSSING_PAINT", "access_verified")
        result["mapped_crossings"] = dict(report=path, sha256=city["files"][path],
                                         **crossing_inventory(parent, city, data, report, layers, load_report))
    if path := city.get("lane_markings"):
        report = load_report(path, "INFERRED_LANE_DIVIDERS", "traffic_changed")
        result["lane_markings"] = dict(report=path, sha256=city["files"][path],
                                       **lane_inventory(parent, data, report, layers))
    return result

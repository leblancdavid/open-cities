"""Source-backed static import preservation, never fabricated generator history."""
from collections import defaultdict
from pathlib import Path
import math

from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import transform, unary_union

from tools.city_package import asset_path
from tools.city_scenery import projection
from tools.map_expansion import features, source_evidence, source_paths
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import load_city_state

CAPABILITY = "source_backed_static_baseline_v1"
MAP_FIELDS = {
    "schema_version", "units", "up", "forward", "ground", "buildings", "roads", "config", "spawn", "spawn_yaw",
    "georeference", "attribution", "license", "license_url", "provenance", "inferred", "scale_status", "overview",
    "fall_reset_y", "skipped", "source_warnings", "traffic_controls", "terrain", "terrain_height_range",
    "ground_collision_faces", "road_collision_faces", "water", "bridge_assumptions", "bridge_collision_faces",
    "bridge_rails", "reference_route",
}


def generator_owned(parent, city):
    return ("generator.json" in city["files"] and
            read_json(asset_path(parent, "generator.json")).get("kind") == "MAP_GENERATOR_BUILD")


def inventory(parent, city, data):
    from tools.map_expansion_build import check_exporter_scene

    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False:
        raise ValueError("Source-backed baseline capability requires its declared reviewed limits.")
    if (type(cfg["maximum_source_features"]) is not int or not 1 <= cfg["maximum_source_features"] <= 100000 or
            type(cfg["maximum_horizontal_error_m"]) not in (int, float) or
            not math.isfinite(cfg["maximum_horizontal_error_m"]) or
            not 0 < cfg["maximum_horizontal_error_m"] <= .0001):
        raise ValueError("Source-baseline scan/horizontal binding limits must remain bounded.")
    if ("generator.json" in city["files"] or (Path(parent).parent/"generator.json").is_file() or
            "sources/original_layout.geojson" in city["files"]):
        raise ValueError("Incomplete coordinator provenance must be repaired, not adopted as a legacy import.")
    unknown = sorted(set(data)-MAP_FIELDS)
    if unknown:
        raise ValueError("Unsupported source-baseline map contracts: "+", ".join(unknown))
    if data.get("provenance", {}).get("kind") not in ("OSM_MAP_BLOCKOUT", "SYNTHETIC_MAP_FIXTURE"):
        raise ValueError("Source-backed baseline requires an explicitly archived map import.")
    layout, manifest = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    metadata = read_json(asset_path(parent, manifest))
    if (metadata.get("source_type") not in ("openstreetmap", "synthetic_map_fixture") or
            not all(metadata.get(key) for key in ("license", "attribution", "source_url")) or
            metadata.get("origin_lon_lat") != data["georeference"]["origin_lon_lat"]):
        raise ValueError("Source-backed baseline requires licensed frozen source metadata in the same frame.")
    if len(source) > cfg["maximum_source_features"]:
        raise ValueError("Source-baseline scan budget exceeded; review/chunk the complete archive before expansion.")
    load_city_state(parent)  # No flat fallback or implicit terrain adoption.
    scene = read_json(asset_path(parent, city["scene"]))
    check_exporter_scene(scene)
    project = projection(data["georeference"]["origin_lon_lat"])
    tolerance = cfg["maximum_horizontal_error_m"]
    bound = set()
    for row in data["buildings"]:
        identity = row["source_feature_id"]
        if identity not in source or not source[identity]["properties"].get("building"):
            raise ValueError("Building baseline lacks mapped source evidence: "+identity)
        area = transform(project, shape(source[identity]["geometry"]))
        footprint = Polygon([(p[0], p[2]) for p in row["footprint"]])
        if (area.geom_type != "Polygon" or area.interiors or
                footprint.hausdorff_distance(area) > tolerance or
                footprint.symmetric_difference(area).area > max(1e-5, area.length*tolerance)):
            raise ValueError("Building baseline footprint needs a dedicated preservation adapter: "+identity)
        bound.add(identity)
    roads = defaultdict(list)
    road_sources = {}
    for row in data["roads"]:
        roads[row["source_feature_id"]].append(LineString([(p[0], p[2]) for p in row["centerline"]]))
        road_sources[row["id"]] = row["source_feature_id"]
    for identity, lines in sorted(roads.items()):
        if identity not in source or not source[identity]["properties"].get("highway"):
            raise ValueError("Road baseline lacks mapped source evidence: "+identity)
        line = transform(project, shape(source[identity]["geometry"]))
        if line.geom_type not in ("LineString", "MultiLineString") or unary_union(lines).hausdorff_distance(line) > tolerance:
            raise ValueError("Road baseline differs from the archived horizontal alignment: "+identity)
        bound.add(identity)
    for row in data.get("skipped", []):
        identity = row["id"]
        identity = road_sources.get(identity, identity)
        if identity not in source:
            raise ValueError("Unresolved baseline omission identity needs review: "+identity)
        bound.add(identity)
    for identity in data.get("water", {}).get("source_feature_ids", []):
        if identity not in source or not (source[identity]["properties"].get("natural") == "water" or
                                         source[identity]["properties"].get("waterway") == "riverbank"):
            raise ValueError("Water baseline lacks mapped source evidence: "+identity)
        bound.add(identity)
    traffic = None
    if city.get("traffic_data"):
        from tools.map_traffic_preservation import inventory as traffic_inventory
        traffic = traffic_inventory(parent, city, data)
    archived_controls = set(traffic["archived_control_ids"]) if traffic else set()
    for row in data.get("traffic_controls", []):
        identity = row["source_feature_id"]
        if identity in archived_controls:
            if identity in source:
                bound.add(identity)
            continue
        if (identity not in source or source[identity]["geometry"]["type"] != "Point" or
                transform(project, shape(source[identity]["geometry"])).distance(
                    Point(row["position"][0], row["position"][2])) > tolerance):
            raise ValueError("Traffic control baseline lacks its mapped horizontal anchor: "+identity)
        bound.add(identity)
    result = dict(capability=CAPABILITY, kind="SOURCE_BACKED_STATIC_IMPORT_BASELINE",
                parent_map_sha256=city["files"][city["map"]], parent_scene_sha256=city["files"][city["scene"]],
                parent_files_sha256=signature(city["files"]), source_layout_sha256=city["files"][layout],
                source_manifest_sha256=city["files"][manifest], source_count=len(source), scan_complete=True,
                bound_source_ids=sorted(bound), unmodeled_source_ids=sorted(source.keys()-bound),
                source_evidence_sha256=signature({key: source_evidence(source[key]) for key in sorted(source)}),
                building_count=len(data["buildings"]), road_record_count=len(data["roads"]),
                omission_count=len(data.get("skipped", [])), generator_provenance_claimed=False,
                inferred_profiles_regenerated=False, review_required=True)
    if traffic:
        result["traffic_archive"] = traffic
    return result

"""Network-free parent-preservation preflight; never rebuilds or selects a map."""
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from shapely.geometry import box, shape

from tools.city_package import asset_path, digest, validate
from tools.fetch_osm import bbox_query
from tools.map_generator import signature, toolchain
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import SupportGrid, load_city_state, state_record

CAPABILITY = "parent_preservation_preflight_v1"
SOURCE_LAYOUT = "sources/source_layout.geojson"
SOURCE_MANIFEST = "sources/source_manifest.json"
METADATA_TAGS = {"osm_version", "osm_timestamp", "geometry_note"}
PREFIX_FIELDS = ("buildings", "roads", "traffic_controls", "ground_collision_faces", "road_collision_faces", "skipped")


def check_map_prefix(before, after):
    """Expansion appends records; the inherited rows keep their order and contents."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("Inherited map/collision prefix requires two map objects.")
    for key in PREFIX_FIELDS:
        rows, current = before.get(key, []), after.get(key, [])
        if not isinstance(rows, list) or not isinstance(current, list) or current[:len(rows)] != rows:
            raise ValueError("Inherited map/collision prefix changed: "+key)


def source_paths(city):
    paths = city.get("generation_sources", dict(layout=SOURCE_LAYOUT, manifest=SOURCE_MANIFEST))
    if not isinstance(paths, dict) or set(paths) != {"layout", "manifest"}:
        raise ValueError("Unsupported active generation-source references.")
    if any(not isinstance(value, str) or value not in city["files"] for value in paths.values()):
        raise ValueError("Active generation sources must be present and hashed.")
    return paths["layout"], paths["manifest"]


def bounds(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 4 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value)):
        raise ValueError("Expansion bounds require four finite WGS84 values.")
    west, south, east, north = value
    if not (-180 < west < east < 180 and -80 < south < north < 80):
        raise ValueError("Expansion requires non-dateline WGS84 bounds within ±80°.")
    return list(value)


def features(data):
    if (not isinstance(data, dict) or data.get("type") != "FeatureCollection" or
            data.get("crs") or not isinstance(data.get("features"), list)):
        raise ValueError("Expansion sources require a WGS84 GeoJSON FeatureCollection.")
    result = {}
    for feature in data["features"]:
        key = feature.get("id")
        if not isinstance(key, str) or not key or key in result:
            raise ValueError("Expansion sources need unique stable string feature IDs.")
        if not isinstance(feature.get("properties"), dict):
            raise ValueError("Expansion feature properties must be an object: " + key)
        geometry = feature.get("geometry", {})
        if geometry.get("type") not in ("Point", "LineString", "MultiLineString", "Polygon", "MultiPolygon"):
            raise ValueError("Unsupported source geometry: " + key)
        polygon = shape(geometry)
        if polygon.is_empty or not polygon.is_valid:
            raise ValueError("Invalid source geometry: " + key)
        lowx, lowy, highx, highy = polygon.bounds
        if not (-180 <= lowx <= highx <= 180 and -80 <= lowy <= highy <= 80):
            raise ValueError("Source geometry exceeds supported WGS84 bounds: " + key)
        signature(feature)  # Reject non-finite/non-JSON properties as well.
        result[key] = feature
    if not result:
        raise ValueError("Expansion source is empty.")
    return result


def source_evidence(feature):
    return signature(dict(geometry=feature["geometry"],
                          properties={k: v for k, v in feature["properties"].items() if k not in METADATA_TAGS}))


def feature_diff(previous, candidate, inherited_bounds):
    region = box(*inherited_bounds)
    result = {key: [] for key in ("unchanged", "metadata_only", "boundary_extensions",
                                 "changed", "removed", "added", "added_in_inherited_area")}
    for key in sorted(previous.keys() | candidate.keys()):
        old, new = previous.get(key), candidate.get(key)
        if old is None:
            result["added"].append(key)
            if shape(new["geometry"]).intersects(region):
                result["added_in_inherited_area"].append(key)
        elif new is None:
            result["removed"].append(key)
        elif old == new:
            result["unchanged"].append(key)
        else:
            old_tags = {k: v for k, v in old["properties"].items() if k not in METADATA_TAGS}
            new_tags = {k: v for k, v in new["properties"].items() if k not in METADATA_TAGS}
            if old["geometry"] == new["geometry"] and old_tags == new_tags:
                result["metadata_only"].append(key)
            elif (old_tags == new_tags and new_tags.get("highway") and
                  old["geometry"]["type"] in ("LineString", "MultiLineString") and
                  new["geometry"]["type"] in ("LineString", "MultiLineString") and
                  shape(new["geometry"]).intersection(region).equals(shape(old["geometry"]))):
                result["boundary_extensions"].append(key)
            else:
                result["changed"].append(key)
    return result


def support_hash(support):
    # Match the existing terrain adapter's inheritance hash, not a new encoding.
    return hashlib.sha256(json.dumps(support, sort_keys=True).encode()).hexdigest()


def source_overlap(previous, candidate, field="heights_m"):
    """Exact aligned-grid overlap, never interpolation that hides changed samples."""
    old, new = np.asarray(previous[field], dtype=float), np.asarray(candidate.get(field, []), dtype=float)
    if old.ndim != 2 or new.ndim != 2:
        return False
    spacing = previous["spacing_m"]
    if candidate["spacing_m"] != spacing:
        return False
    ox = (previous["x0"] - candidate["x0"]) / spacing
    oz = (previous["z0"] - candidate["z0"]) / spacing
    if abs(ox-round(ox)) > 1e-9 or abs(oz-round(oz)) > 1e-9:
        return False
    x, z = round(ox), round(oz)
    if x < 0 or z < 0 or z+old.shape[0] > new.shape[0] or x+old.shape[1] > new.shape[1]:
        return False
    return np.array_equal(old, new[z:z+old.shape[0], x:x+old.shape[1]])


def plan(parent_path, requested_bounds, input_path=None, manifest_path=None):
    if (input_path is None) != (manifest_path is None):
        raise ValueError("Supply both cached --input and --manifest, or neither.")
    parent_path = Path(parent_path)
    requested_bounds = bounds(requested_bounds)
    city = validate(parent_path)
    data = read_json(asset_path(parent_path, city["map"]))
    registry = read_json(ROOT / "config/map_generator.json")
    capability = registry["capabilities"][CAPABILITY]
    if capability.get("status") != "available_preflight_only" or capability.get("automatic_expansion_build") is not False:
        raise ValueError("Expansion capability metadata must declare the current preflight-only limit.")
    blockers, reviews = [], []

    def block(code, reason, feature_id=None):
        row = dict(code=code, reason=reason)
        if feature_id:
            row["feature_id"] = feature_id
        blockers.append(row)

    try:
        bbox_query(requested_bounds)
    except ValueError as error:
        block("acquisition_bounds_limit", str(error))

    origin = data.get("georeference", {}).get("origin_lon_lat")
    if (not isinstance(origin, list) or len(origin) != 2 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in origin)):
        block("missing_coordinate_frame", "Parent must have a finite persistent geographic origin.")
    elif not (requested_bounds[0] <= origin[0] <= requested_bounds[2] and
              requested_bounds[1] <= origin[1] <= requested_bounds[3]):
        block("origin_outside_request", "Expansion must retain the parent origin inside the acquired area.")
    if city.get("georeference") != data.get("georeference"):
        block("coordinate_frame_mismatch", "Parent package and active map geographic frames differ.")
    reference = data.get("georeference", {})
    if (reference.get("crs") != "EPSG:4326" or reference.get("axes") != dict(x="east", y="up", z="south") or
            reference.get("projection") != "local equirectangular, WGS84 sphere radius 6378137 m"):
        block("unsupported_coordinate_frame", "This preflight requires the registered local equirectangular frame.")

    old_features, old_manifest, inherited_bounds = {}, {}, None
    try:
        source_layout, source_manifest = source_paths(city)
    except ValueError:
        block("missing_source_provenance", "Parent needs hashed archived source layout and manifest.")
    else:
        old_features = features(read_json(asset_path(parent_path, source_layout)))
        old_manifest = read_json(asset_path(parent_path, source_manifest))
        if old_manifest.get("origin_lon_lat") != origin:
            block("source_origin_mismatch", "Archived sources must record the active parent's horizontal origin.")
        if old_manifest.get("bbox") is not None:
            inherited_bounds = bounds(old_manifest["bbox"])
        else:
            extents = [shape(f["geometry"]).bounds for f in old_features.values()]
            inherited_bounds = [min(b[0] for b in extents), min(b[1] for b in extents),
                                max(b[2] for b in extents), max(b[3] for b in extents)]
        if any((requested_bounds[0] > inherited_bounds[0], requested_bounds[1] > inherited_bounds[1],
                requested_bounds[2] < inherited_bounds[2], requested_bounds[3] < inherited_bounds[3])):
            block("request_shrinks_parent", "Expansion bounds must enclose the inherited source selection.")
        if requested_bounds == inherited_bounds:
            block("request_not_enlarged", "Choose a strictly larger selection, not a source-refresh request.")

    if city.get("visual_overrides") or city.get("visual_layers"):
        block("reviewed_layer_migration_required",
              "Inherited visual overrides/layers require preservation-aware package assembly, not retemplating.")
    choices = None
    if city.get("pipeline"):
        relative = city["pipeline"]
        if relative not in city["files"]:
            block("unhashed_choice_report", "Parent pipeline report must be hashed.")
        else:
            report = read_json(asset_path(parent_path, relative))
            choice_path = report.get("choices")
            if choice_path not in city["files"]:
                block("missing_choice_state", "Parent pipeline choices must be present and hashed.")
            else:
                choices = dict(path=choice_path, sha256=city["files"][choice_path])

    previous_elevation, previous_support, terrain = None, None, None
    if data.get("terrain", {}).get("status") != "applied":
        block("terrain_migration_required", "Parent has no DEM support; do not silently expand it onto flat ground.")
    else:
        for key in ("source", "support"):
            relative = data["terrain"].get(key)
            if relative and relative not in city["files"]:
                block("unhashed_terrain_dependency", "Parent terrain dependency must be hashed: " + relative)
        try:
            previous_elevation, previous_support = load_city_state(parent_path)
        except (ValueError, KeyError, TypeError) as error:
            block("invalid_parent_terrain_state", "Parent terrain state requires review: "+str(error))
        else:
            terrain = dict(state_record(previous_elevation, previous_support),
                           provider=previous_elevation["provider"],
                           processing=previous_elevation["processing"],
                           support_spacing_m=previous_support["spacing_m"],
                           source_tiles={tile["path"]: tile["sha256"]
                                         for tile in previous_elevation["provenance"].get("source_tiles", [])})
            if previous_elevation["origin_lon_lat"] != origin or previous_support["origin_lon_lat"] != origin:
                block("terrain_origin_mismatch", "Parent terrain, support and map must share one horizontal origin.")
            vertical = previous_elevation["vertical_origin_m"]
            if (previous_support["vertical_origin_m"] != vertical or
                    data.get("georeference", {}).get("vertical_origin_m", vertical) != vertical):
                block("terrain_vertical_reference_mismatch", "Parent source, support and map vertical references must agree.")
            elevation_path = asset_path(parent_path, data["terrain"]["source"])
            for tile in previous_elevation["provenance"].get("source_tiles", []):
                relative = (Path(data["terrain"]["source"]).parent / tile["path"]).as_posix()
                if relative not in city["files"] or digest(asset_path(elevation_path, tile["path"])) != tile["sha256"]:
                    block("parent_source_tile_integrity", "Inherited provider tile must be hashed and unchanged: " + relative)
            for key in ("zoom", "smoothing_sigma_m", "buffer_m"):
                if key not in previous_elevation["processing"]:
                    block("incomplete_terrain_processing", "Inherited acquisition settings missing: " + key)
        reviews.extend(data["terrain"].get("review_required", []))

    candidate = None
    diff = None
    if input_path is not None:
        input_path, manifest_path = Path(input_path), Path(manifest_path)
        incoming = features(read_json(input_path))
        manifest = read_json(manifest_path)
        candidate = dict(input_sha256=digest(input_path), manifest_sha256=digest(manifest_path), files={})
        if manifest.get("origin_lon_lat") != origin:
            block("candidate_origin_changed", "Cached expansion must use the parent's origin, not the new bbox center.")
        if old_manifest and manifest.get("source_type") != old_manifest.get("source_type"):
            block("candidate_source_type_changed", "Source-family migration needs separate review.")
        if manifest.get("bbox") is None or bounds(manifest["bbox"]) != requested_bounds:
            block("candidate_bounds_mismatch", "Cached manifest must declare the exact requested bbox.")
        if old_features and inherited_bounds:
            diff = feature_diff(old_features, incoming, inherited_bounds)
            if city.get("traffic_data"):
                from tools.map_traffic_preservation import carry_over
                try:
                    traffic_delta = carry_over(parent_path, city, data, incoming, diff["added"])
                except (ValueError, KeyError, TypeError) as error:
                    block("traffic_archive_preservation_required", "Traffic archive requires review: "+str(error))
                else:
                    retained = traffic_delta["retained"]
                    for identity in traffic_delta["changed"]:
                        block("traffic_source_changed",
                              "Archived control source authority changed; explicit source review is required.", identity)
                    if retained:
                        diff["retained_traffic_controls"] = retained
                        diff["added_in_inherited_area"] = sorted(set(diff["added_in_inherited_area"])-set(retained))
            for key in ("changed", "removed", "added_in_inherited_area"):
                for feature_id in diff[key]:
                    block("source_" + key, "Preserve inherited content; this source change requires review.", feature_id)
            if diff["boundary_extensions"]:
                reviews.append("Boundary road extensions need seam/junction/collision validation; they are not approved merges.")
        if not manifest.get("elevation") or not manifest.get("terrain_state"):
            block("candidate_missing_terrain_inheritance",
                  "Acquire with --terrain-state <parent city.json>; both elevation and previous support are required.")
        else:
            ep = asset_path(manifest_path, manifest["elevation"])
            sp = asset_path(manifest_path, manifest["terrain_state"])
            elevation, support = read_json(ep), read_json(sp)
            SupportGrid(elevation)
            SupportGrid(support)
            candidate["files"].update({manifest["elevation"]: digest(ep), manifest["terrain_state"]: digest(sp)})
            for tile in elevation["provenance"].get("source_tiles", []):
                path = asset_path(ep, tile["path"])
                if digest(path) != tile["sha256"]:
                    block("candidate_tile_tampered", "Cached provider tile does not match its hash: " + tile["path"])
                candidate["files"][(Path(manifest["elevation"]).parent / tile["path"]).as_posix()] = digest(path)
            if terrain:
                for key in ("origin_lon_lat", "vertical_origin_m", "spacing_m", "provider"):
                    if elevation.get(key) != previous_elevation.get(key):
                        block("candidate_terrain_reference_changed", "Inherited source reference changed: " + key)
                for key in ("zoom", "smoothing_sigma_m", "buffer_m"):
                    if elevation["processing"].get(key) != previous_elevation["processing"].get(key):
                        block("candidate_terrain_processing_changed", "Inherited source processing changed: " + key)
                for key in ("horizontal_reference", "vertical_reference"):
                    if elevation["provenance"].get(key) != previous_elevation["provenance"].get(key):
                        block("candidate_terrain_datum_changed", "Provider reference metadata changed: " + key)
                expected = terrain["support_sha256"]
                if (support_hash(support) != expected or
                        elevation.get("inheritance", {}).get("previous_support_sha256") != expected):
                    block("candidate_support_changed", "Previous support bytes/hash must match the protected parent field.")
                if not source_overlap(previous_elevation, elevation):
                    block("candidate_source_samples_changed", "Expansion must retain every inherited source-grid sample.")
                if previous_elevation.get("raw_heights_m") is not None and not source_overlap(
                        previous_elevation, elevation, "raw_heights_m"):
                    block("candidate_raw_samples_changed", "Expansion must retain inherited raw DEM samples.")
                tiles = {tile["path"]: tile["sha256"] for tile in elevation["provenance"].get("source_tiles", [])}
                if any(tiles.get(key) != value for key, value in terrain["source_tiles"].items()):
                    block("candidate_source_tiles_changed", "Inherited provider tiles must remain present and unchanged.")

    if not isinstance(data.get("config"), dict) or not data["config"]:
        block("missing_generation_config", "Parent needs recorded generation settings before a compatible rebuild.")
    from tools.map_expansion_build import parent_blockers
    assembly_blockers = parent_blockers(parent_path, city, data, preserve_reviewed=True)
    return dict(
        schema_version=1, kind="MAP_GENERATOR_EXPANSION_PLAN", capability=CAPABILITY,
        status="blocked" if blockers else "planned", review_required=True, network_used=False,
        automatic_expansion_build=capability["automatic_expansion_build"], selection_changed=False,
        framework_sha256=signature(toolchain()), request=dict(bbox=requested_bounds),
        parent=dict(manifest_sha256=digest(parent_path), files_sha256=signature(city["files"]),
                    map_sha256=city["files"][city["map"]], source_bounds=inherited_bounds,
                    georeference=data.get("georeference"), spawn=data["spawn"], spawn_yaw=data.get("spawn_yaw"),
                    generation_config_sha256=signature(data.get("config")),
                    protected_file_count=len(city["files"]),
                    protected_visual_overrides=len(city.get("visual_overrides", [])),
                    protected_visual_layers=len(city.get("visual_layers", [])),
                    choice_state=choices, terrain=terrain),
        acquisition_contract=dict(
            terrain_state_required=True, origin_lon_lat=origin, previous_city_sha256=digest(parent_path),
            adapter="tools.terrain_elevation.acquire_for_area",
            coordinator_integration="parent_aware_capture_only",
            instruction="Use the parent's terrain state and choice state; independent acquire is NOT expansion."),
        candidate=candidate, source_diff=diff, blockers=blockers,
        assembly_preflight=dict(
            mode="preserve_reviewed", scope="parent_contracts_only",
            status="blocked" if assembly_blockers else "requires_further_validation",
            blockers=assembly_blockers, automatic_expansion_build=False,
            remaining_checks=["Reviewed asset/state inventories", "Expanded source and terrain compatibility",
                              "Geometry assembly", "Native preservation and driving", "Matched visual review"]),
        inherited_review_reasons=reviews,
        preservation_contract=[
            "Archive all inherited hashed assets; preserve reviewed descriptors, controller ownership and attribution.",
            "Retain overlapping support, source geometry/collision, building/material choices and existing prop anchors.",
            "Do not allocate new budgets by dropping inherited features; preserve spawn unless explicitly reviewed.",
            "Reject stale parent/source/toolchain plans before building; require native and frozen-camera review before selection."],
        integration_limit="Preflight only. No expanded package, geometry merge, downloads or selection is implemented.")


def check(report, parent_path, input_path=None, manifest_path=None):
    if report.get("schema_version") != 1 or report.get("kind") != "MAP_GENERATOR_EXPANSION_PLAN":
        raise ValueError("Unsupported expansion plan.")
    current = plan(parent_path, report["request"]["bbox"], input_path, manifest_path)
    if report != current:
        raise ValueError("Expansion plan is stale; parent, cached sources or framework changed.")
    return dict(kind="MAP_GENERATOR_EXPANSION_CHECK", matches=True,
                status=current["status"], automatic_expansion_build=False, review_required=True)

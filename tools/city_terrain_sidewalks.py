"""Bounded mapped-evidence sidewalk overlays on exported DEM ground, not invented access."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from tools.city_package import asset_path, digest, validate
from tools.city_design import STREET_PALETTE, supported_paving_faces
from tools.city_scenery import projection
from tools.city_urban_surfaces import ground_faces, reservations as shared_reservations
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit
from tools.terrain_conform import CONFORMANCE_METHOD, CONSTRAINED_CAPABILITY, water_support_areas

CAPABILITY = "mapped_terrain_sidewalks_v1"
KIND = "MAPPED_TERRAIN_SIDEWALKS"
PATH_BASIS = "mapped_path_alignment_and_width_inferred_finish"
NUMERIC_WIDTH = re.compile(r"\d+(?:\.\d+)?\s*(?:m)?")
ROAD_SURFACE_OFFSET_M = .025


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def policy(path=ROOT / "config/terrain_sidewalks.json"):
    return validate_policy(read_json(path))


def validate_policy(cfg):
    if cfg.get("schema_version") != 1 or cfg.get("version") != 1:
        raise ValueError("Unsupported terrain sidewalk policy.")
    bounds = dict(tile_length_m=(8, 24), end_clearance_m=(10, 30), road_gap_m=(.31, 1),
                  surface_offset_m=(.01, .025), minimum_width_m=(1.8, 3), maximum_width_m=(3, 5),
                  straight_tolerance_m=(.001, .05), maximum_road_records=(1, 512),
                  maximum_points_per_road=(2, 128), maximum_source_length_m=(40, 1000),
                  maximum_candidates=(1, 512), maximum_tiles=(1, 128), triangle_budget=(1, 20000))
    for key, (low, high) in bounds.items():
        value = cfg.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError("Invalid terrain sidewalk policy: "+key)
        if (key.startswith("maximum_") and key != "maximum_width_m" or key == "triangle_budget") and type(value) is not int:
            raise ValueError("Terrain sidewalk budgets must be integers.")
    for key, high in (("maximum_slope", .1), ("maximum_relief_m", 2),
                      ("maximum_overlap_delta_m", .02), ("maximum_intersecting_triangles", 256)):
        value = cfg.get("support", {}).get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= high:
            raise ValueError("Invalid sidewalk support policy: "+key)
    if type(cfg["support"]["maximum_intersecting_triangles"]) is not int:
        raise ValueError("Sidewalk support budget must be an integer.")
    color = np.asarray(cfg.get("sidewalk_color", STREET_PALETTE["sidewalk"]), dtype=float)
    if color.shape != (3,) or not np.isfinite(color).all() or (color < 0).any() or (color > 1).any():
        raise ValueError("Invalid inferred sidewalk finish palette.")
    return cfg


def observed_sides(road, cfg):
    tags = road.get("properties", {})
    if (road.get("is_bridge") or road.get("is_tunnel") or tags.get("bridge") not in (None, "no") or
            tags.get("tunnel") not in (None, "no") or str(tags.get("layer", "0")) != "0"):
        raise ValueError("Bridge/tunnel/layer sidewalk needs a dedicated support adapter.")
    if tags.get("highway") not in ("residential", "living_street", "service", "unclassified", "tertiary", "secondary"):
        raise ValueError("Unsupported mapped road family.")
    if tags.get("access") in ("no", "private") or tags.get("foot") in ("no", "private"):
        raise ValueError("Restricted access requires explicit site review; no access inference.")
    side = tags.get("sidewalk")
    if side not in ("both", "left", "right"):
        raise ValueError("Explicit sidewalk=both/left/right evidence required; separate/unknown geometry is not inferred.")
    if (tags.get("sidewalk:both") not in (None, "yes") or
            side == "left" and tags.get("sidewalk:right") not in (None, "no") or
            side == "right" and tags.get("sidewalk:left") not in (None, "no")):
        raise ValueError("Conflicting or separately mapped sidewalk evidence requires review.")
    if type(road.get("traffic", {}).get("geometry_reversed_from_source")) is not bool:
        raise ValueError("Sidewalk side needs an explicit source-centerline direction binding.")
    result = []
    for name in (("left", "right") if side == "both" else (side,)):
        if tags.get("sidewalk:"+name) not in (None, "yes"):
            raise ValueError("Conflicting/separately mapped sidewalk side requires review.")
        keys = ("sidewalk:"+name+":width", "sidewalk:both:width", "sidewalk:width")
        key = next((key for key in keys if key in tags), None)
        value = str(tags.get(key, "")).strip()
        if not NUMERIC_WIDTH.fullmatch(value):
            raise ValueError("Mapped numeric sidewalk width required for "+name+"; no default width invented.")
        width = float(value.rstrip("m").strip())
        if not cfg["minimum_width_m"] <= width <= cfg["maximum_width_m"]:
            raise ValueError("Mapped sidewalk width outside the supported safe range.")
        surface = tags.get("sidewalk:"+name+":surface", tags.get("sidewalk:surface"))
        if surface not in (None, "concrete", "paved"):
            raise ValueError("Mapped sidewalk surface requires a different shared finish adapter.")
        result.append(dict(side=name, width_m=width, width_tag=key, width_value=tags[key]))
    return result


def separate_paths(city_path, city):
    relative = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    layout_hash = city["files"].get(relative)
    features = read_json(asset_path(city_path, relative))["features"] if layout_hash else []
    paths = [feature for feature in features if feature.get("properties", {}).get("highway") == "footway"
             and feature["properties"].get("footway") == "sidewalk"]
    return sorted(paths, key=lambda row: row["id"]), layout_hash


def path_alignment(feature, project, cfg):
    tags = feature["properties"]
    width_tag = str(tags.get("width", "")).strip()
    if not NUMERIC_WIDTH.fullmatch(width_tag):
        raise ValueError("Mapped numeric width required for a separate sidewalk path.")
    width = float(width_tag.rstrip("m").strip())
    if not cfg["minimum_width_m"] <= width <= cfg["maximum_width_m"]:
        raise ValueError("Mapped sidewalk width outside the supported safe range.")
    if (tags.get("bridge") not in (None, "no") or tags.get("tunnel") not in (None, "no")
            or str(tags.get("layer", "0")) != "0" or tags.get("covered") not in (None, "no")
            or tags.get("indoor") not in (None, "no")):
        raise ValueError("Grade-separated or covered sidewalk path requires review.")
    if tags.get("access") in ("no", "private") or tags.get("foot") in ("no", "private"):
        raise ValueError("Restricted access requires explicit site review; no access inference.")
    if tags.get("surface") not in (None, "concrete", "paved"):
        raise ValueError("Mapped sidewalk surface requires a different shared finish adapter.")
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates", [])
    if geometry.get("type") == "MultiLineString" and len(coordinates) == 1:
        coordinates = coordinates[0]  # Acquisition wraps even a single clipped way segment.
    elif geometry.get("type") != "LineString":
        raise ValueError("Separate sidewalk needs one continuous mapped line; multiple segments require review.")
    points = np.asarray(coordinates, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 2 or not 2 <= len(points) <= cfg["maximum_points_per_road"]
            or not np.isfinite(points).all() or (np.abs(points) > [180, 90]).any()):
        raise ValueError("Invalid or oversized separate sidewalk alignment.")
    points = np.column_stack(project(*points.T))
    if tuple(points[0]) > tuple(points[-1]):
        points = points[::-1]
    line = LineString(points)
    chord = LineString([points[0], points[-1]])
    if (line.is_closed or not line.is_simple or chord.length < 1 or line.length > cfg["maximum_source_length_m"]
            or line.length-chord.length > cfg["straight_tolerance_m"]
            or any(shapely.Point(p).distance(chord) > cfg["straight_tolerance_m"] for p in points)):
        raise ValueError("Curved, looped or oversized separate sidewalk alignment requires review.")
    return chord, width


def path_tile(line, width, along, length):
    a0, b0 = np.asarray(line.coords)
    tangent = (b0-a0)/line.length
    normal = np.array([tangent[1], -tangent[0]])*(width/2)
    a = a0+tangent*along
    b = a0+tangent*(along+length)
    return Polygon([a-normal, b-normal, b+normal, a+normal])


def path_width_evidence(feature, width):
    return dict(footway="sidewalk", width_m=width, width_tag="width", width_value=feature["properties"]["width"])


def review_views(report):
    paths, roads = {}, {}
    for row in report["placements"]:
        if "source_path_id" in row:
            paths.setdefault(row["source_path_id"], row)
        elif "adjacent_road" in row["support"]:
            roads.setdefault((row["source_road_id"], row["source_side"]), row)
    views = []
    for name, groups in (("sidewalk_path", paths), ("sidewalk_road", roads)):
        for index, row in enumerate(list(groups.values())[:4]):
            low, high = np.asarray(row["bounds_min"]), np.asarray(row["bounds_max"])
            center = (low+high)/2
            views.append(dict(name=f"{name}_{index:02}", target=center.tolist(),
                              position=(center+[11, 10, 8]).tolist(), fov=60))
    return views


def reservations(city_path, city, data):
    from tools.map_reviewed_preservation import visual_bounds, policy as preservation_policy
    from tools.city_finish import entrance_reservations
    shapes = [shared_reservations(city_path, city, data), entrance_reservations(city_path, city, data)]
    if city.get("intersections"):
        junctions = read_json(asset_path(city_path, city["intersections"]))
        shapes.extend(shapely.shape(crossing["area"]).buffer(3)
                      for junction in junctions["junctions"] for crossing in junction.get("crossings", []))
    if city.get("mapped_crossings"):
        report = read_json(asset_path(city_path, city["mapped_crossings"]))
        shapes.extend(Polygon(row["footprint"]).buffer(3) for row in report["placements"])
    limits = preservation_policy()
    for entry in city["visual_overrides"]+city.get("visual_layers", []):
        low, high, _, _ = visual_bounds(asset_path(city_path, entry["scene"]), limits)
        offset = np.asarray(entry.get("translation", [0, 0, 0]))
        low, high = low+offset, high+offset
        shapes.append(box(low[0], low[2], high[0], high[2]).buffer(.15))
    return unary_union(shapes)


def constrained_reservations(data, spacing):
    water = data.get("water")
    bridge_roads = any(road.get("is_bridge") for road in data["roads"])
    decks = data.get("bridge_collision_faces", [])
    rails = data.get("bridge_rails", [])
    approach = data.get("bridge_assumptions", {}).get("approach_length_m")
    if (water and not water.get("triangles") or bridge_roads and not decks or rails and not decks
            or (water or decks) and (type(approach) not in (int, float) or not math.isfinite(approach) or approach < 0)):
        raise ValueError("Constrained sidewalk safety needs an inspectable water and bridge approach inventory.")
    # Expand the conformance envelope by a source cell to keep the banks and
    # transitions near inferred bridge approaches out of the path adapter.
    shapes = [area.buffer(spacing) for area in water_support_areas(data, spacing)]
    shapes.extend(Polygon([p[::2] for p in tri]).buffer(spacing) for tri in decks)
    shapes.extend(Polygon([p[::2] for p in rail["vertices"][:4]]).buffer(spacing) for rail in rails)
    if not water:
        shapes.extend(LineString([p[::2] for p in road["centerline"]]).buffer(approach+spacing+road["width_m"])
                      for road in data["roads"] if road.get("is_bridge"))
    return unary_union(shapes)


def surfaces_agree(area, upper, lower, *, offset=0, tolerance=.0003):
    """Compare clipped piecewise planes, including their internal seams."""
    for upper_index in upper.tree.query(area, predicate="intersects"):
        clipped = upper.polygons[upper_index].intersection(area)
        for lower_index in lower.tree.query(clipped, predicate="intersects"):
            common = clipped.intersection(lower.polygons[lower_index])
            xy = shapely.get_coordinates(common)
            if not len(xy):
                continue
            sx, sz, base = upper.planes[upper_index]-lower.planes[lower_index]
            if np.any(np.abs(xy[:, 0]*sx+xy[:, 1]*sz+base-offset) > tolerance):
                return False
    return True


def collision_qualification(area, rendered, collision, limits):
    try:
        qualification = collision.qualify(area, limits)
    except ValueError as error:
        raise ValueError("Ground collision does not fully support this sidewalk tile: "+str(error)) from error
    if not surfaces_agree(area, rendered, collision):
        raise ValueError("Rendered ground and ground collision disagree within the sidewalk tile.")
    return qualification


def adjacent_road_qualification(corridor, probe, protected, rendered, collision, road_deck, limits):
    """Prove the ground reaches a supported dry, at-grade edge of the mapped road."""
    if protected.intersects(corridor):
        raise ValueError("Adjacent road edge enters protected water, bridge, rail or approach terrain.")
    rendered.qualify(corridor, limits)
    ground = collision_qualification(corridor, rendered, collision, limits)
    try:
        deck = road_deck.qualify(probe, limits)
    except ValueError as error:
        raise ValueError("Adjacent road edge lacks a continuous qualified road deck: "+str(error)) from error
    if not surfaces_agree(probe, road_deck, collision, offset=ROAD_SURFACE_OFFSET_M, tolerance=.012):
        raise ValueError("Adjacent road deck is not at grade with the sidewalk ground.")
    return dict(ground=ground, deck=deck, expected_road_offset_m=ROAD_SURFACE_OFFSET_M)


def generate(data, faces, forbidden, cfg, *, paths=(), constrained=None, deferred=None):
    roads = data["roads"]
    if len(roads) > cfg["maximum_road_records"] or len({row["id"] for row in roads}) != len(roads):
        raise ValueError("Sidewalk road inventory exceeds its budget or has duplicate stable IDs.")
    support = TriangleSurface(faces)
    placed, skipped, geometry = [], [], []
    collision, protected, road_deck = constrained if constrained is not None else (None, None, None)
    examined, used = 0, 0
    occupied = Polygon()

    def defer(row, budget, **remaining):
        # Expansion proof replay still uses the original skip records.
        if deferred is None:
            skipped.append(row)
        else:
            deferred.append(dict(row, budget=budget, **remaining))

    def add_tile(record, area, *, approach=None):
        nonlocal used, occupied
        context = {"anchor_id": record["anchor_id"]}
        if "source_path_id" in record:
            context["source_path_id"] = record["source_path_id"]
        source = {"source_road_id": record["source_road_id"]} if "source_road_id" in record else {}
        if len(placed) >= cfg["maximum_tiles"]:
            defer(dict(context, reason="Cumulative sidewalk tile budget exhausted."), "maximum_tiles", **source)
            return
        if protected is not None and protected.intersects(area):
            raise ValueError("Whole-width tile enters protected water, bridge, rail or approach terrain.")
        if forbidden.intersects(area) or occupied.intersection(area).area > 1e-8:
            raise ValueError("Whole-width tile conflicts with inherited roads, buildings, greenery, water, paving or props.")
        qualification = support.qualify(area, cfg["support"])
        support_record = dict(kind="exported_ground_triangles", qualification=qualification,
                              offset_m=cfg["surface_offset_m"])
        if collision is not None:
            support_record["ground_collision_qualification"] = collision_qualification(
                area, support, collision, cfg["support"])
        if approach is not None:
            corridor, probe = approach
            support_record["adjacent_road"] = adjacent_road_qualification(
                corridor, probe, protected, support, collision, road_deck, cfg["support"])
        parts = supported_paving_faces(support, area, cfg["surface_offset_m"], color=cfg.get("sidewalk_color"))
        if not parts and deferred is not None:
            raise ValueError("Exported ground produced no whole-tile paving geometry.")
        if not parts or used+len(parts) > cfg["triangle_budget"]:
            defer(dict(context, reason="Sidewalk triangle budget exhausted; no partial tile published."),
                  "triangle_budget", **source)
            return
        covered_area = sum(Polygon(np.asarray(face)[:, [0, 2]]).area for _, face, _, _ in parts)
        if abs(covered_area-area.area) > 1e-6:
            raise ValueError("Duplicated or incomplete exported ground triangulation requires review.")
        xyz = np.asarray([point for _, face, _, _ in parts for point in face])
        placed.append(dict(record, kit="street_paving", kit_version=1, profile_version=cfg["version"],
                           footprint=[list(point) for point in area.exterior.coords],
                           bounds_min=xyz.min(axis=0).tolist(), bounds_max=xyz.max(axis=0).tolist(),
                           support=support_record, triangles=len(parts)))
        geometry.append(parts)
        used += len(parts)
        occupied = occupied.union(area)  # Shared tile edges are allowed, never area overlaps.

    for road_index, road in enumerate(sorted(roads, key=lambda row: row["id"])):
        try:
            sides = observed_sides(road, cfg)
            if constrained is not None and road_deck is None:
                raise ValueError("Constrained road-side sidewalks need inspectable road collision.")
            points = np.asarray(road["centerline"], dtype=float)
            if (points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all() or
                    not 2 <= len(points) <= cfg["maximum_points_per_road"] or
                    not isinstance(road.get("source_feature_id"), str) or not road["source_feature_id"] or
                    type(road.get("width_m")) not in (int, float) or not 2 <= road["width_m"] <= 30):
                raise ValueError("Missing/oversized source road geometry, stable association or width.")
            if road["traffic"]["geometry_reversed_from_source"]:
                points = points[::-1]
            line = LineString(points[:, [0, 2]])
            chord = LineString([line.coords[0], line.coords[-1]])
            if (not line.is_simple or chord.length < 1 or line.length > cfg["maximum_source_length_m"] or
                    any(shapely.Point(point).distance(chord) > cfg["straight_tolerance_m"] for point in line.coords)):
                raise ValueError("Curved, looped or oversized sidewalk alignment requires review.")
            count = math.floor((line.length-2*cfg["end_clearance_m"])/cfg["tile_length_m"])
            if count <= 0:
                raise ValueError("No full sidewalk tile fits between protected endpoints.")
            tangent = (points[-1, [0, 2]]-points[0, [0, 2]])/chord.length
            for side_index, side in enumerate(sides):
                normal = np.array([tangent[1], -tangent[0]])*(1 if side["side"] == "left" else -1)
                for slot in range(count):
                    identity = f"{road['id']}/sidewalk/{side['side']}/{slot}/v1"
                    if examined >= cfg["maximum_candidates"]:
                        defer(dict(source_id=road["id"], reason="Sidewalk candidate budget exhausted; search incomplete."),
                              "maximum_candidates", next_anchor_id=identity, unscanned_roads=len(roads)-road_index-1,
                              unscanned_slots=(len(sides)-side_index)*count-slot)
                        if paths:
                            defer(dict(reason="Separate sidewalk paths not scanned after the candidate budget stop.",
                                       unscanned_paths=len(paths)), "maximum_candidates",
                                  next_source_path_id=min(path["id"] for path in paths))
                        return placed, skipped, geometry
                    examined += 1
                    along = cfg["end_clearance_m"]+slot*cfg["tile_length_m"]
                    a, b = (np.asarray(line.interpolate(distance).coords[0]) for distance in
                            (along, along+cfg["tile_length_m"]))
                    inner = road["width_m"]/2+cfg["road_gap_m"]
                    area = Polygon([a+normal*inner, b+normal*inner,
                                    b+normal*(inner+side["width_m"]), a+normal*(inner+side["width_m"])])
                    approach = None
                    if constrained is not None:
                        # The half-metre strip inside the nominal edge should follow
                        # actual asphalt support. The gap to the tile must not hide a drop.
                        inset = road["width_m"]/2-.75
                        start, end = a+normal*inset, b+normal*inset
                        probe = Polygon([start, end, end+normal*.5, start+normal*.5])
                        corridor = Polygon([start, end, b+normal*inner, a+normal*inner])
                        approach = corridor, probe
                    try:
                        add_tile(dict(anchor_id=identity, source_road_id=road["id"],
                             source_feature_id=road["source_feature_id"], source_side=side["side"],
                             source_distance_m=along, observed=dict(sidewalk=road["properties"]["sidewalk"], **side),
                             basis="mapped_presence_and_width_inferred_alignment_and_finish"), area, approach=approach)
                    except ValueError as error:
                        skipped.append(dict(anchor_id=identity, reason=str(error)))
        except ValueError as error:
            skipped.append(dict(source_id=road["id"], reason=str(error)))
    if not paths:
        return placed, skipped, geometry

    project = projection(data["georeference"]["origin_lon_lat"])
    paths = sorted(paths, key=lambda row: row["id"])
    if len({row["id"] for row in paths}) != len(paths):
        raise ValueError("Separate sidewalk paths need unique stable IDs.")
    for index, path in enumerate(paths):
        if index >= cfg["maximum_road_records"]:
            defer(dict(unscanned_paths=len(paths)-index, reason="Separate sidewalk source inventory budget exhausted."),
                  "maximum_road_records", next_source_path_id=path["id"])
            break
        identity = path["id"]
        try:
            line, width = path_alignment(path, project, cfg)
            count = math.floor((line.length-2*cfg["end_clearance_m"])/cfg["tile_length_m"])
            if count <= 0:
                raise ValueError("No full sidewalk tile fits between protected path endpoints.")
        except (ValueError, TypeError, KeyError) as error:
            skipped.append(dict(source_path_id=identity, reason=str(error)))
            continue
        for slot in range(count):
            anchor = f"{identity}/sidewalk-path/{slot}/v1"
            if examined >= cfg["maximum_candidates"]:
                defer(dict(anchor_id=anchor, source_path_id=identity, unscanned_paths=len(paths)-index-1,
                           reason="Sidewalk candidate budget exhausted; path scan incomplete."),
                      "maximum_candidates", unscanned_slots=count-slot)
                return placed, skipped, geometry
            examined += 1
            along = cfg["end_clearance_m"]+slot*cfg["tile_length_m"]
            area = path_tile(line, width, along, cfg["tile_length_m"])
            try:
                add_tile(dict(anchor_id=anchor, source_feature_id=identity, source_path_id=identity,
                              source_distance_m=along, observed=path_width_evidence(path, width), basis=PATH_BASIS), area)
            except ValueError as error:
                skipped.append(dict(anchor_id=anchor, source_path_id=identity, reason=str(error)))
    return placed, skipped, geometry


def terrain_blocker(data):
    from tools.terrain_elevation import settings
    terrain = data.get("terrain", {})
    if terrain.get("status") != "applied":
        return "Mapped terrain sidewalks require inherited applied DEM support."
    if terrain.get("capability") == CONSTRAINED_CAPABILITY:
        if terrain.get("processing", {}).get("conformance") != CONFORMANCE_METHOD:
            return "Constrained sidewalk paths require the recognized inherited terrain conformance."
        return None
    if data.get("water") or data.get("bridge_rails") or terrain.get("capability") != settings()["capability"]:
        return "Constrained water/bridge/ramp terrain requires a dedicated sidewalk adapter."
    return None


def review_evidence(city_path, city):
    """Report mapped inputs independently of whether this terrain can be built on."""
    data = read_json(asset_path(city_path, city["map"]))
    cfg = policy()
    road_rows = []
    eligible_roads = 0
    for road in sorted(data["roads"], key=lambda row: row["id"]):
        tags = road.get("properties", {})
        if tags.get("sidewalk") not in ("both", "left", "right", "separate", "yes"):
            continue
        try:
            observed_sides(road, cfg)
        except ValueError as error:
            road_rows.append(dict(source_road_id=road["id"], sidewalk=tags["sidewalk"], reason=str(error)))
        else:
            eligible_roads += 1

    features, layout_hash = separate_paths(city_path, city)
    paths = []
    for feature in features:
        width = feature["properties"].get("width")
        reason = ("Record a mapped or measured width before reviewing this alignment."
                  if width is None or not str(width).strip()
                  else "Requires an eligible straight path and continuous exported ground support.")
        paths.append(dict(source_feature_id=feature["id"], mapped_width=width, reason=reason))
    return dict(terrain_blocker=terrain_blocker(data), road_side_evidence_count=eligible_roads,
                road_side_review_count=len(road_rows), road_side_review=road_rows[:100],
                source_layout_sha256=layout_hash, separate_paths_count=len(paths) if layout_hash else None,
                separate_paths_missing_width_count=sum(row["mapped_width"] is None or
                                                       not str(row["mapped_width"]).strip()
                                                       for row in paths) if layout_hash else None,
                separate_paths_review=paths[:100])


def build(city_path, output, profile=ROOT / "config/terrain_sidewalks.json"):
    from tools.city_pipeline import copy_package
    city_path, output = Path(city_path).resolve(), Path(output).resolve()
    original = validate(city_path)
    if (output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output)):
        raise ValueError("Use a new separate sidewalk package.")
    if original.get("terrain_sidewalks"):
        raise ValueError("Sidewalks already recorded; preserve reviewed tiles. Continuation needs a dedicated adapter.")
    data = read_json(asset_path(city_path, original["map"]))
    if blocker := terrain_blocker(data):
        raise ValueError(blocker)
    from tools.terrain_elevation import load_city_state, state_record
    elevation, terrain_support = load_city_state(city_path)
    cfg = policy(profile)
    paths, layout_hash = separate_paths(city_path, original)
    constrained = None
    if data["terrain"]["capability"] == CONSTRAINED_CAPABILITY:
        has_path_width = any(NUMERIC_WIDTH.fullmatch(str(path["properties"].get("width", "")).strip()) for path in paths)
        has_road_width = any(key.startswith("sidewalk:") and key.endswith(":width")
                             or key == "sidewalk:width" for road in data["roads"] for key in road["properties"])
        if not has_path_width and not has_road_width:
            raise ValueError("Constrained terrain sidewalks need mapped numeric widths on a road side or separate path.")
        physical = data.get("ground_collision_faces", [])
        if not physical:
            raise ValueError("Constrained sidewalk paths require inspectable inherited ground collision.")
        spacing = max(terrain_support["spacing_m"], elevation["spacing_m"])
        road_faces = data.get("road_collision_faces", [])
        deck = TriangleSurface(np.asarray(road_faces, dtype=np.float32)) if road_faces else None
        constrained = (TriangleSurface(np.asarray(physical, dtype=np.float32)),
                       constrained_reservations(data, spacing), deck)
    deferred = []
    placed, skipped, geometry = generate(data, ground_faces(city_path, original),
                                           reservations(city_path, original, data), cfg, paths=paths,
                                           constrained=constrained, deferred=deferred)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".terrain-sidewalks-", dir=output.parent))
    try:
        candidate = copy_package(city_path, temporary / "package")
        root = candidate.parent
        city = validate(candidate)
        city["redistribution_approved"] = False # Old approval cannot approve the added inferred geometry.
        prefix = "terrain_sidewalks/"+digest(city_path)[:16]
        folder = root / prefix
        folder.mkdir(parents=True)
        (folder / "ATTRIBUTION.md").write_text(cfg["policy"]+"\nNo new collision, lights, navigation or network activity.\n", encoding="utf-8")
        write_tiles(root, city, prefix, placed, geometry)
        report = dict(schema_version=1, kind=KIND, capability=CAPABILITY, profile=cfg, profile_sha256=signature(cfg),
            source_city_sha256=digest(city_path), source_map_sha256=original["files"][original["map"]],
            terrain_state=state_record(elevation, terrain_support),
            inferred_finish=dict(material="sidewalk", color=cfg.get("sidewalk_color", list(STREET_PALETTE["sidewalk"]))),
             placements=placed, skipped=skipped, deferred=deferred, added_tiles=len(placed), review_required=True,
             source_layout_sha256=layout_hash, separate_path_candidates=len(paths),
             added_path_tiles=sum("source_path_id" in row for row in placed),
            collision_changed=False, map_changed=False, inherited_assets_preserved=True,
            legal_access_verified=False, network_used=False, policy=cfg["policy"])
        write_json(folder / "report.json", report)
        city["terrain_sidewalks"] = prefix+"/report.json"
        for path in folder.iterdir():
            city["files"][path.relative_to(root).as_posix()] = digest(path)
        write_json(candidate, city)
        coverage = audit(candidate, inherited_scenes=set(original["files"]), preserve_inherited=True)
        if coverage["review_required"]:
            raise ValueError("Sidewalk scenery-material coverage requires review.")
        write_json(folder / "scenery_finish.json", coverage)
        city.update(scenery_finish=prefix+"/scenery_finish.json")
        city["files"][city["scenery_finish"]] = digest(folder / "scenery_finish.json")
        write_json(candidate, city)
        from tools.city_coverage import publish
        publish(candidate, prefix+"/coverage")
        final = validate(candidate)
        if (any(final["files"].get(path) != value or digest(root / path) != value for path, value in original["files"].items())
                or validate(city_path) != original or output.exists()):
            raise ValueError("Inherited source or destination changed during sidewalk assembly.")
        root.rename(output)
        return report
    finally:
        shutil.rmtree(temporary) # Only this invocation's private assembly directory.


def write_tiles(root, city, prefix, placements, geometry):
    """One shared exporter/descriptor contract for initial and additive sidewalks."""
    if len(placements) != len(geometry):
        raise ValueError("Each complete sidewalk record needs exactly one geometry group.")
    for record, parts in zip(placements, geometry):
        origin = np.asarray(record["bounds_min"])
        scene = prefix+"/"+hashlib.sha256(record["anchor_id"].encode()).hexdigest()[:20]+".gltf"
        local = [(name, (np.asarray(face)-origin).tolist(), color, inferred) for name, face, color, inferred in parts]
        export_gltf(local, root / scene, batch_prefixes={"sidewalk_": "sidewalk"})
        record.update(scene=scene, scene_sha256=digest(root / scene), translation=origin.tolist())
        layer = dict(scene=scene, attribution=prefix+"/ATTRIBUTION.md",
             translation=origin.tolist(), kind="terrain_sidewalk_support", kit="street_paving",
             anchor_id=record["anchor_id"], profile=prefix+"/report.json")
        if "source_path_id" in record:
            layer["road_fixture_support"] = False
        city.setdefault("visual_layers", []).append(layer)


def support_entries(city_path, city, *, road_only=False):
    if not city.get("terrain_sidewalks"):
        return []
    relative = city["terrain_sidewalks"]
    if relative not in city["files"]:
        raise ValueError("Terrain sidewalk support requires a hashed report.")
    report = read_json(asset_path(city_path, relative))
    if (report.get("schema_version") != 1 or report.get("kind") != KIND or report.get("capability") != CAPABILITY or
            report.get("source_map_sha256") != city["files"][city["map"]]):
        raise ValueError("Terrain sidewalk support report/map frame changed.")
    cfg = validate_policy(report["profile"])
    if report.get("profile_sha256") != signature(cfg):
        raise ValueError("Terrain sidewalk recipe binding changed.")
    from tools.terrain_elevation import load_city_state, state_record
    elevation, terrain_support = load_city_state(city_path)
    if report.get("terrain_state") != state_record(elevation, terrain_support):
        raise ValueError("Terrain sidewalk inherited elevation frame changed.")
    placements = report.get("placements")
    layers = [entry for entry in city.get("visual_layers", []) if entry.get("kind") == "terrain_sidewalk_support"]
    if (not isinstance(placements, list) or len(placements) > cfg["maximum_tiles"] or
            any(not isinstance(item, dict) or not isinstance(item.get("anchor_id"), str) for item in placements) or
            len(layers) != len(placements) or len({item["anchor_id"] for item in placements}) != len(placements)):
        raise ValueError("Invalid or untracked terrain sidewalk support inventory.")
    if any("source_path_id" in item for item in placements):
        relative_layout = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
        if (not report.get("source_layout_sha256")
                or city["files"].get(relative_layout) != report["source_layout_sha256"]):
            raise ValueError("Separate sidewalk source layout binding changed.")
    if terrain_support.get("processing", {}).get("conformance") == CONFORMANCE_METHOD and any(
            "source_road_id" in item and "adjacent_road" not in item.get("support", {}) for item in placements):
        raise ValueError("Constrained road-side sidewalk support lacks an adjacent-road qualification.")
    if "expansion_continuation" in report or "expansion_publication" in report:
        from tools.map_sidewalk_preservation import resolve_bindings
        bindings = resolve_bindings(city_path, city, report, relative)
    else:
        bindings = {row["anchor_id"]: relative for row in placements}
    entries = []
    for item in placements:
        matches = [entry for entry in layers if entry.get("anchor_id") == item["anchor_id"]]
        road_support = "source_path_id" not in item
        if (len(matches) != 1 or matches[0]["scene"] != item["scene"] or
                matches[0].get("translation", [0, 0, 0]) != item["translation"] or
                matches[0].get("profile") != bindings.get(item["anchor_id"]) or
                matches[0].get("road_fixture_support", True) is not road_support or
                city["files"].get(item["scene"]) != item["scene_sha256"]):
            raise ValueError("Terrain sidewalk support backing scene/descriptor changed.")
        if not road_only or road_support:
            entries.append(matches[0])
    return entries


def check_native(text, city_path, city):
    expected = len(support_entries(city_path, city))
    reports = [json.loads(line.split("TERRAIN_SIDEWALKS: ", 1)[1]) for line in text.splitlines()
               if line.startswith("TERRAIN_SIDEWALKS: ")]
    if (len(reports) != 1 or reports[0].get("kind") != "NATIVE_TERRAIN_SIDEWALKS" or
            reports[0].get("passed") is not True or type(reports[0].get("tiles")) is not int or
            reports[0]["tiles"] != expected or type(reports[0].get("vertices")) is not int or
            reports[0]["vertices"] < expected*3 or reports[0].get("failures")):
        raise ValueError("Missing or failed native terrain sidewalk evidence.")
    return reports[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/terrain_sidewalks.json")
    args = parser.parse_args()
    report = build(args.city, args.output, args.profile)
    print("Mapped terrain sidewalk tiles:", report["added_tiles"], "; review/skips:", len(report["skipped"]))


if __name__ == "__main__":
    main()

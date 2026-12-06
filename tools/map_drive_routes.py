"""Evidence-backed seam routes, grouped by inherited terrain boundary."""
import math
from itertools import pairwise

from shapely.geometry import LineString, Point, box
from shapely.ops import substring

from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import SupportGrid


def ground_bounds(data):
    center, size = data["ground"]["center"], data["ground"]["size"]
    return box(center[0]-size[0]/2, center[2]-size[2]/2,
               center[0]+size[0]/2, center[2]+size[2]/2)


def supported_road(row):
    tags = row.get("properties", {})
    return (not row.get("is_bridge") and not row.get("is_tunnel") and
            tags.get("bridge") in (None, "no") and tags.get("tunnel") in (None, "no") and
            str(tags.get("layer", "0")) == "0" and row.get("width_m", 0) >= 2.2)


def gentle_curve(path, chord, limits):
    """Require forward-only geometry with bounded turns, including at the join."""
    (x0, z0), (x1, z1) = chord.coords
    heading = math.atan2(z1-z0, x1-x0)
    previous = None
    for (x0, z0), (x1, z1) in pairwise(path.coords):
        if (x0, z0) == (x1, z1):
            continue
        bearing = math.atan2(z1-z0, x1-x0)
        if abs(math.remainder(bearing-heading, math.tau)) > math.radians(
                limits["maximum_curve_heading_from_chord_deg"]):
            return False
        if previous is not None and abs(math.remainder(bearing-previous, math.tau)) > math.radians(
                limits["maximum_curve_vertex_turn_deg"]):
            return False
        previous = bearing
    return True


def sample_offsets(breaks, spacing):
    offsets = [breaks[0]]
    for start, end in pairwise(breaks):
        steps = math.ceil((end-start) / spacing)
        offsets.extend(start+(end-start)*i/steps for i in range(1, steps))
        if steps:
            offsets.append(end)
    return offsets


def seam_routes(parent, candidate):
    """Propose routes, not support approval. Native collision must accept one.

    Only explicit same-source inherited/added road endpoints may connect. No
    nearest-road guesses, navigation graph inference, or invented access.
    """
    limits = read_json(ROOT / "config/map_generator.json")["capabilities"][
        "isolated_native_smoke_v1"]["seam_route_limits"]
    result = dict(schema_version=1, kind="MAP_GENERATOR_SEAM_ROUTES",
                   status="review_required", candidates=[], rejected=[], examined=0,
                   search_truncated=False, limits=limits,
                   coverage_groups=[], uncovered_boundaries=[],
                   coverage="One supported straight or gently curved mapped join per planned terrain-boundary side, both directions; not all roads or seams.")
    prior, after = parent.get("roads", []), candidate.get("roads", [])
    if after[:len(prior)] != prior:
        raise ValueError("Seam planning requires unchanged inherited road prefixes.")
    if (candidate.get("terrain", {}).get("status") != "applied" or
            "support_grid" not in candidate["terrain"]):
        result["reason"] = "Terrain-aware seam planning needs an applied inline support grid."
        return result
    if len(after) > limits["maximum_road_records"]:
        result["reason"] = "Road inventory exceeds the bounded seam-planning budget."
        return result
    old_bounds, new_bounds = ground_bounds(parent), ground_bounds(candidate)
    if old_bounds.equals(new_bounds) or not new_bounds.covers(old_bounds):
        result["reason"] = "No supported enlarged terrain envelope."
        return result
    # The package frame is x=east, z=south (not Cartesian y=north).
    west, north, east, south = old_bounds.bounds
    new_west, new_north, new_east, new_south = new_bounds.bounds
    expanded = sorted(name for name, changed in (
        ("west", new_west < west), ("north", new_north < north),
        ("east", new_east > east), ("south", new_south > south)) if changed)
    field = SupportGrid(candidate["terrain"]["support_grid"])
    inherited = {}
    for row in sorted(prior, key=lambda r: r["id"]):
        if row.get("source_feature_id"):
            inherited.setdefault(row["source_feature_id"], []).append(row)
    approach, departure = limits["approach_m"], limits["departure_m"]
    tolerance = limits["endpoint_tolerance_m"]
    for added in sorted(after[len(prior):], key=lambda r: r["id"]):
        for old in inherited.get(added.get("source_feature_id"), []):
            if result["examined"] >= limits["maximum_pairs"]:
                result["search_truncated"] = True
                break
            result["examined"] += 1
            reason = None
            if not supported_road(old) or not supported_road(added):
                reason = "Unsupported road width, bridge, tunnel or layer."
            rows = [old.get("centerline", []), added.get("centerline", [])]
            if any(not 2 <= len(points) <= limits["maximum_points_per_road"] for points in rows):
                reason = "Missing/oversized centerline."
            if reason:
                result["rejected"].append(dict(old_id=old["id"], added_id=added["id"], reason=reason))
                continue
            found = False
            for old_reverse in (False, True):
                before = rows[0][::-1] if old_reverse else rows[0]
                for added_reverse in (False, True):
                    tail = rows[1][::-1] if added_reverse else rows[1]
                    anchor = Point(before[-1][0], before[-1][2])
                    if anchor.distance(Point(tail[0][0], tail[0][2])) > tolerance:
                        continue
                    old_line = LineString([(p[0], p[2]) for p in before])
                    new_points = [(p[0], p[2]) for p in tail]
                    new_points[0] = anchor.coords[0]  # Numerical endpoint tolerance only.
                    new_line = LineString(new_points)
                    if old_line.length < approach or new_line.length < departure:
                        continue
                    window = substring(new_line, 0, min(new_line.length, limits["maximum_length_m"]-approach))
                    crossing = window.intersection(old_bounds.boundary)
                    if crossing.geom_type != "Point":
                        continue  # Tangency, multiple crossings and corners/loops need review.
                    sides = [name for name, delta in (
                        ("west", crossing.x-west), ("east", crossing.x-east),
                        ("south", crossing.y-south), ("north", crossing.y-north))
                        if abs(delta) <= tolerance]
                    if len(sides) != 1 or sides[0] not in expanded:
                        continue  # Corner attribution or unchanged boundary needs review.
                    offset = window.project(crossing)
                    end_offset = max(limits["minimum_length_m"]-approach, offset+departure)
                    if end_offset > window.length:
                        continue
                    head = substring(old_line, old_line.length-approach, old_line.length)
                    tail_window = substring(new_line, 0, end_offset)
                    start, end = Point(head.coords[0]), Point(tail_window.coords[-1])
                    if not old_bounds.contains(start) or old_bounds.covers(end):
                        continue
                    chord = LineString([start, end])
                    coords = list(head.coords)+list(tail_window.coords)[1:]
                    curved = any(Point(p).distance(chord) > limits["straight_tolerance_m"] for p in coords)
                    route = LineString(coords) if curved else chord
                    if not new_bounds.covers(route):
                        continue
                    if curved:
                        hit = route.intersection(old_bounds.boundary)
                        if (hit.geom_type != "Point" or not hit.equals_exact(crossing, tolerance) or
                                not gentle_curve(route, chord, limits)):
                            continue
                    if not limits["minimum_length_m"]-.001 <= route.length <= limits["maximum_length_m"]:
                        continue
                    def point3(point):
                        x, z = point.coords[0]
                        return [x, field.height(x, z)+.025, z]
                    breaks = ([0, route.project(anchor), route.project(crossing), route.length]
                              if curved else [0, route.length])
                    samples = [point3(route.interpolate(distance))
                               for distance in sample_offsets(breaks, limits["sample_spacing_m"])]
                    length = route.length
                    if curved:
                        length = LineString([(p[0], p[2]) for p in samples]).length
                        if length < limits["minimum_length_m"]-.001:
                            continue
                    identity = dict(old_road_id=old["id"], added_road_id=added["id"],
                                    source_feature_id=added["source_feature_id"],
                                    road_join=point3(anchor), terrain_seam=point3(crossing))
                    result["candidates"].append(dict(
                        id="seam/"+signature(identity)[:20], **identity, samples=samples,
                        boundary=sides[0], start=samples[0], end=samples[-1], length_m=length,
                        **({"path_kind": "gentle_curve"} if curved else {})))
                    found = True
            if not found:
                result["rejected"].append(dict(old_id=old["id"], added_id=added["id"],
                                               reason="No bounded straight or gently curved approach crossing both road join and terrain seam."))
        if result["search_truncated"]:
            break
    result["candidates"].sort(key=lambda row: ("path_kind" in row, row["id"]))
    for side in expanded:
        ids = [row["id"] for row in result["candidates"] if row["boundary"] == side]
        if ids:
            result["coverage_groups"].append(dict(id=side, boundary=side, candidate_ids=ids))
        else:
            result["uncovered_boundaries"].append(side)
    if result["candidates"] and not result["search_truncated"]:
        result["status"] = "planned"
    elif result["search_truncated"]:
        result["reason"] = "Seam search budget exhausted; boundary coverage is incomplete and requires review."
    else:
        result["reason"] = "No eligible mapped seam route within the bounded search; sharp, short or unconnected routes require review."
    return result

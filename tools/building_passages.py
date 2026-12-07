"""Resolve supported at-grade building passages after terrain and road generation."""
import copy
import math
import re

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from tools.city_design import supported_paving_faces
from tools.map_layout import EARTH_RADIUS, length_m, road_width
from tools.placement_surfaces import TriangleSurface
from tools.river_layout import polygons, triangles, upward
from tools.road_metadata import road_facts


MIN_HEADROOM_M = 4.5  # Model envelope for this capability, not a legal height limit.
BATCHES = {role+"_": role for role in (
    "Passage_asphalt", "Passage_wall", "Passage_roof", "Passage_frame", "Passage_glazing", "Passage_foundation")}


def camera_views(passages):
    views = []
    for index, passage in enumerate(passages):
        start, end = passage["drive_samples"][0], passage["drive_samples"][-1]
        x, y, z = passage["span_probe"]
        dx, dz = start[0]-end[0], start[2]-end[2]
        distance = math.hypot(dx, dz)
        scale = min(30, distance*.65)/distance
        for side, name, floor in ((1, "entry", start[1]), (-1, "exit", end[1])):
            views.append(dict(name=f"passage_{index}_{name}", target=[x, y-.7, z], fov=64,
                position=[x+side*dx*scale+dz/distance*1.6, floor+2.1, z+side*dz*scale-dx/distance*1.6]))
    return views


def is_connector(tags):
    return tags.get("bridge") not in (None, "no") and any(
        tags.get(key) not in (None, "no") for key in ("building", "building:part"))


def blockout_prefixes(identity):
    name = re.sub(r"[^A-Za-z0-9_]", "_", identity)
    return (name+"_inferred_wall_", name+"_inferred_roof_", "foundation_"+name+"_")


def project_source(data, source):
    lon, lat = data["georeference"]["origin_lon_lat"]
    scale = EARTH_RADIUS*math.pi/180

    def xy(point):
        return ((point[0]-lon)*scale*math.cos(math.radians(lat)), (lat-point[1])*scale)

    connectors, covered = {}, {}
    for feature in source["features"]:
        tags, geo = feature["properties"], feature["geometry"]
        kind, coords = geo["type"], geo["coordinates"]
        identity = str(feature["id"])
        if is_connector(tags) and kind in ("Polygon", "MultiPolygon"):
            parts = [coords] if kind == "Polygon" else coords
            if len(parts) == 1 and len(parts[0]) == 1:
                region = Polygon([xy(p) for p in parts[0][0]])
                if region.is_valid and region.area > 1:
                    connectors[identity] = (region, tags)
        if tags.get("tunnel") == "building_passage" and kind in ("LineString", "MultiLineString"):
            lines = [coords] if kind == "LineString" else coords
            covered[identity] = ([LineString([xy(p) for p in line]) for line in lines], tags)
    return connectors, covered


def prism(region, bottom, top, wall, roof, span=False):
    visuals, faces = [], []

    def add(role, face, color):
        visuals.append((f"Passage_{role}_{len(visuals)}", face, color, True))
        if len(face) == 4:
            faces.extend([face[:3], [face[0], face[2], face[3]]])
        else:
            faces.append(face)

    for polygon in polygons(region):
        polygon = orient(polygon)
        for ring in [polygon.exterior, *polygon.interiors]:
            coords = list(ring.coords)
            for a, b in zip(coords, coords[1:]):
                ax, az = a
                bx, bz = b
                add("wall", [[ax, bottom, az], [ax, top, az], [bx, top, bz], [bx, bottom, bz]], wall)
                length = math.dist(a, b)
                if not span or length < 2:
                    continue
                # Recess-like opaque exterior panels. No transparency or implied interior.
                dx, dz = (bx-ax)/length, (bz-az)/length
                count = max(1, round(length/2.1))
                for i in range(count):
                    left, right = i*length/count+.10, (i+1)*length/count-.10
                    low, high = bottom+(top-bottom)*.25, bottom+(top-bottom)*.82
                    for role, inset, offset, color in (
                            ("frame", 0, .024, [.29, .33, .35]),
                            ("glazing", .07, .030, [.24, .35, .41])):
                        x1, z1 = ax+dx*(left+inset)+dz*offset, az+dz*(left+inset)-dx*offset
                        x2, z2 = ax+dx*(right-inset)+dz*offset, az+dz*(right-inset)-dx*offset
                        visuals.append((f"Passage_{role}_{len(visuals)}",
                            [[x1, low+inset, z1], [x1, high-inset, z1],
                             [x2, high-inset, z2], [x2, low+inset, z2]], color, True))
        for tri in triangles(polygon):
            add("roof", upward([[x, top, z] for x, z in tri]), roof)
            if span:
                add("wall", upward([[x, bottom, z] for x, z in tri])[::-1], wall)
    return visuals, faces


def approach(line, endpoint, roads, width):
    """Require a straight-enough connection to an existing at-grade road end."""
    points = list(line.coords)
    end = np.asarray(points[endpoint])
    inward = np.asarray(points[1 if endpoint == 0 else -2])-end
    candidates = []
    for road in roads:
        if road.get("is_bridge") or road["properties"].get("tunnel") not in (None, "no"):
            continue
        path = LineString([(p[0], p[2]) for p in road["centerline"]])
        for path_end in (0, -1):
            if math.dist(path.coords[path_end], end) > .025 or abs(road["width_m"]-width) > .05:
                continue
            target = path.interpolate(min(path.length, 5), normalized=False) if path_end == 0 else (
                path.interpolate(-min(path.length, 5), normalized=False))
            outward = np.asarray(target.coords[0])-end
            if np.dot(outward, inward) < -.96*np.linalg.norm(outward)*np.linalg.norm(inward):
                candidates.append((road, path, target))
    if len(candidates) != 1:
        raise ValueError("Needs an unambiguous, aligned at-grade road of matching width at each portal.")
    return candidates[0]


def resolve(ident, lines, tags, selection, context):
    data, ground, connectors, buildings, footprints, locked, taken = context
    cfg = data["config"]
    if (len(lines) != 1 or not lines[0].is_simple or not 3 <= lines[0].length <= 70
            or tags.get("highway") not in cfg["drivable_highways"]
            or str(tags.get("layer", "0")) != "0" or tags.get("bridge") not in (None, "no")
            or tags.get("area") == "yes" or any(tags.get(key) in ("no", "private")
                for key in ("access", "vehicle", "motor_vehicle", "motorcar"))):
        raise ValueError("Covered road is restricted, not at grade, or has unsupported geometry.")
    line = lines[0]
    if str(tags.get("oneway")) == "-1":
        line = line.reverse()
    width, width_source = road_width(tags, cfg)
    if not 2.5 <= width <= 18:
        raise ValueError("Covered road width is outside the supported range.")
    approaches = [approach(line, end, data["roads"], width) for end in (0, -1)]
    before, after = [item[2].coords[0] for item in approaches]
    route = LineString([before, *line.coords, after])
    if not route.is_simple or math.dist(before, after) < 1:
        raise ValueError("Passage approaches do not form a continuous through route.")
    ribbon = line.buffer(width/2, cap_style="flat", join_style="mitre")
    reserved = route.buffer(width/2+.15, cap_style="flat", join_style="mitre")
    limits = dict(maximum_slope=.20, maximum_relief_m=5, maximum_overlap_delta_m=.01,
                  maximum_intersecting_triangles=128)
    support = ground.qualify(ribbon, limits)
    high = support["maximum_elevation_m"]
    if any(Polygon([(p[0], p[2]) for p in face]).intersection(ribbon).area > .01
           for face in data.get("bridge_collision_faces", [])):
        raise ValueError("Covered road overlaps existing bridge decks; vertical alignment requires review.")
    # Match the adjacent road elevation at the common portals, including DEM/water constraints.
    for end, (road, _, _) in zip((0, -1), approaches):
        endpoint = line.coords[end]
        y = min(road["centerline"], key=lambda p: math.dist(endpoint, (p[0], p[2])))[1]
        floor = ground.maximum(Point(endpoint))
        if floor is None or abs(y-floor-.025) > .035:
            raise ValueError("Covered road does not meet the inherited roadway grade.")
    hits = [i for i, (poly, _) in connectors.items() if line.intersection(poly).length > 1]
    local = selection is not None
    mode = selection["mode"] if local else "mapped_span"
    if mode == "mapped_span":
        if len(hits) != 1 or (local and hits[0] != selection["building_id"]):
            raise ValueError("Needs one mapped connector polygon, or an explicit local opening plan.")
        building_id = hits[0]
        span, span_tags = connectors[building_id]
        if any(i != building_id and poly.intersection(span).area > .15 for i, (poly, _) in connectors.items()):
            raise ValueError("Connector footprints overlap; attachment geometry requires review.")
        ground_under_span = ground.qualify(span, limits)
        if local:
            bottom = max(high, ground_under_span["maximum_elevation_m"])+.025+selection["clearance_m"]
            top = bottom+selection["span_height_m"]
        else:
            lower, upper = length_m(span_tags.get("min_height")), length_m(span_tags.get("height"))
            if lower is None or upper is None or not 2 <= upper-lower <= 8:
                raise ValueError("Connector needs explicit metric min_height and height, or a local dimension plan.")
            if ground_under_span["relief_m"] > 1:
                raise ValueError("Relief under the mapped span makes the metric height datum ambiguous.")
            base = ground_under_span["elevation_m"]
            bottom, top = base+lower, base+upper
        remaining = None
    else:
        building_id = selection["building_id"]
        if hits or building_id not in footprints:
            raise ValueError("A split needs a single combined source building and no separate mapped span.")
        building = buildings[building_id]
        original = footprints[building_id]
        if np.ptp([p[1] for p in building["footprint"]]) > 1e-5:
            raise ValueError("Splitting a non-level blockout requires review.")
        opening = route.buffer(width/2+selection["side_margin_m"], cap_style="flat", join_style="mitre")
        span, remaining = original.intersection(opening), original.difference(opening)
        if (span.geom_type != "Polygon" or len(polygons(remaining)) != 2 or
                any(part.area < 10 for part in polygons(remaining)) or
                original.buffer(.1).covers(Point(before)) or original.buffer(.1).covers(Point(after))):
            raise ValueError("Opening needs to pass completely through the combined footprint between two wings.")
        bottom = max(high, ground.qualify(span, limits)["maximum_elevation_m"])+.025+selection["clearance_m"]
        top = bottom+selection["span_height_m"]
        if top >= building["footprint"][0][1]+building["height_m"]:
            raise ValueError("The connector does not fit within the original blockout height.")
    foundation = buildings.get(building_id, {}).get("foundation")
    if building_id in locked or building_id in taken or (remaining is None and foundation):
        raise ValueError("Connector touches protected visuals, a foundation, or another passage.")
    overlap = line.intersection(span)
    if (span.geom_type != "Polygon" or span.interiors or span.area > 1800
            or overlap.geom_type != "LineString" or overlap.length < 2):
        raise ValueError("Connector span geometry is unsupported.")
    if mode == "mapped_span" and not span.buffer(.02).covers(overlap.buffer(
            width/2, cap_style="flat", join_style="mitre").intersection(ribbon).buffer(-.05)):
        raise ValueError("Mapped connector does not span the full covered roadway.")
    if bottom-high-.025 < MIN_HEADROOM_M:
        raise ValueError("The underside fails the modeled vehicle clearance.")
    if any(poly.intersection(reserved).area > .02 for i, poly in footprints.items() if i != building_id):
        raise ValueError("Another ground-based building intersects the full driving corridor.")
    if remaining is not None and remaining.intersection(reserved).area > .02:
        raise ValueError("The remaining building obstructs the driving corridor.")
    for previous in data.get("building_passages", []):
        if Polygon(previous["footprint"]).intersects(span):
            raise ValueError("Passage overlaps an existing span.")

    wall, roof = cfg["default_wall_color"], cfg["roof_color"]
    geometry, hull = prism(span, bottom, top, wall, roof, span=True)
    replacement = None
    if building_id in buildings:
        replacement = []
        if remaining is not None:
            building = buildings[building_id]
            base = building["footprint"][0][1]
            wing_geometry, _ = prism(remaining, base, base+building["height_m"], wall, roof)
            geometry.extend(wing_geometry)
            replacement = [[[x, base, z] for x, z in tri] for tri in triangles(remaining)]
            if foundation:
                from tools.terrain_foundations import generate, passage_foundation

                grid, foundation_cfg, _ = passage_foundation(data, building)
                for wing in polygons(remaining):
                    if wing.interiors:
                        raise ValueError("Split foundations with interior rings require review.")
                    footprint = [[x, base, z] for x, z in list(wing.exterior.coords)[:-1]]
                    _, skirts, _ = generate(dict(building, footprint=footprint), grid, foundation["terrain_min_y"],
                                             foundation["terrain_max_y"], foundation_cfg)
                    geometry.extend((f"Passage_foundation_{i}", face, color, inferred)
                                    for i, (_, face, color, inferred) in enumerate(skirts, len(geometry)))
    paving = supported_paving_faces(ground, ribbon, .025, "asphalt", cfg["road_color"])
    road_faces = [face for _, face, _, _ in paving]
    if not road_faces or len(geometry)+len(road_faces) > 5000:
        raise ValueError("Passage geometry or paving exceeds supported bounds.")
    paving_area = unary_union([Polygon([(p[0], p[2]) for p in face]) for face in road_faces])
    if ribbon.difference(paving_area).area > .001:
        raise ValueError("Paving does not cover the full road width.")
    geometry.extend((f"Passage_asphalt_{i}", face, color, solid)
                    for i, (_, face, color, solid) in enumerate(paving))
    distances = np.linspace(0, route.length, max(3, math.ceil(route.length)+1))
    samples = []
    for at in distances:
        x, z = route.interpolate(at).coords[0]
        floor = ground.maximum(Point(x, z))
        if floor is None:
            raise ValueError("Passage approaches have missing ground support.")
        samples.append([x, floor+.025, z])
    x, z = overlap.interpolate(.5, normalized=True).coords[0]
    record = dict(anchor_id=ident+"/building-passage", source_feature_id=ident, building_id=building_id,
                  mode=mode, basis="local_inferred_dimensions" if local else "mapped_polygon_and_dimensions",
                  footprint=[list(p) for p in span.exterior.coords], underside_y=bottom, top_y=top,
                  minimum_modeled_clearance_m=bottom-high-.025, collision_faces=hull,
                  road_width_m=width, road_support_sha256=support["support_sha256"], drive_samples=samples,
                  span_probe=[x, bottom, z], sidewalk_alignment="not_inferred")
    road = dict(id=ident+"/line/0", source_feature_id=ident, width_m=width, width_source=width_source,
                properties=tags, traffic=road_facts(tags, str(tags.get("oneway")) == "-1"),
                centerline=[[x, ground.maximum(Point(x, z))+.025, z] for x, z in line.coords],
                height_source="exported at-grade ground under building passage", is_bridge=False)
    return record, geometry, road_faces, road, replacement


def apply(data, source, entries=None, locked_buildings=()):
    """Return the modified map, affected legacy building IDs, and added surfaces."""
    connectors, covered = project_source(data, source)
    covered = {i: entry for i, entry in covered.items()
               if entry[1].get("highway") in data["config"]["drivable_highways"] or i in (entries or {})}
    if not covered:
        if entries:
            raise ValueError("No mapped building passages for the local plan.")
        return data, {}, []
    data = copy.deepcopy(data)
    buildings = {b["id"]: b for b in data["buildings"]}
    footprints = {i: Polygon([(p[0], p[2]) for p in b["footprint"]]) for i, b in buildings.items()}
    entries = entries or {}
    if set(entries)-covered.keys():
        raise ValueError("Passage plan references an absent mapped road.")
    ground_faces = data.get("ground_collision_faces")
    if ground_faces is None:
        center, size = data["ground"]["center"], data["ground"]["size"]
        x, z = center[0], center[2]
        ground_faces = [[[px, 0, pz] for px, pz in tri] for tri in triangles(
            box(x-size[0]/2, z-size[2]/2, x+size[0]/2, z+size[2]/2))]
    ground = TriangleSurface(ground_faces)
    taken, additions = {}, []
    active = {p["source_feature_id"] for p in data.get("building_passages", [])}
    if active.intersection(entries):
        raise ValueError("A requested building passage is already applied; keep its reviewed dimensions.")
    reviews = []
    for ident, (lines, tags) in sorted(covered.items()):
        if ident in active:
            continue
        # An explicit local retrofit plan changes only the listed sites.
        if entries and ident not in entries:
            continue
        try:
            if ident in {r["source_feature_id"] for r in data["roads"]}:
                raise ValueError("Existing exported road requires review; no duplicate paving is generated.")
            record, geometry, faces, road, replacement = resolve(
                ident, lines, tags, entries.get(ident),
                (data, ground, connectors, buildings, footprints, locked_buildings, taken))
        except ValueError as error:
            if ident in entries:
                raise ValueError(f"{ident}: {error}") from error
            affected = [i for i, footprint in sorted(footprints.items())
                        if any(line.intersection(footprint).length > 1 for line in lines)]
            reviews.append(dict(id=ident, reason="Building passage: "+str(error), affected_buildings=affected))
            continue
        if replacement is not None:
            building = buildings[record["building_id"]]
            building["passage_ground_triangles"] = replacement
            if building.get("foundation"):
                building["foundation"].pop("scene_mesh")
            taken[building["id"]] = blockout_prefixes(building["id"])
        data.setdefault("building_passages", []).append(record)
        data["roads"].append(road)
        if "road_collision_faces" in data:
            data["road_collision_faces"].extend(faces)
        additions.extend(geometry)
    qualified = {p["source_feature_id"] for p in data.get("building_passages", [])}
    connector_ids = {p["building_id"] for p in data.get("building_passages", [])}
    data["skipped"] = [item for item in data["skipped"] if item["id"] not in
                       (qualified | connector_ids | {row["id"] for row in reviews})]+reviews
    return data, taken, additions

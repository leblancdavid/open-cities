"""OSM water cutouts, connected approximate bridge profiles and one reference loop.

All elevation, bank faces, bridge dimensions and approach profiles are inferred.
Horizontal river boundaries/road centerlines retain their OSM source IDs.
"""
import heapq
import math

import numpy as np
from tools.road_metadata import road_facts
from shapely import constrained_delaunay_triangles
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import transform, unary_union


def key(point):
    return tuple(round(float(x), 3) for x in point)


def polygons(geometry):
    if geometry.geom_type == "Polygon":
        return [geometry]
    return [p for g in getattr(geometry, "geoms", []) for p in polygons(g)]


def triangles(geometry):
    result = []
    for polygon in polygons(geometry):
        if polygon.area < 1e-8:
            continue
        if not polygon.is_valid:
            raise ValueError("Invalid polygon in terrain/road boolean operation")
        for tri in constrained_delaunay_triangles(polygon).geoms:
            points = list(tri.exterior.coords)[:3]
            if tri.area > 1e-8:
                result.append(points)
    return sorted(result, key=lambda t: (sum(p[0] for p in t), sum(p[1] for p in t), t))


def upward(points):
    points = [list(p) for p in points]
    if np.cross(np.array(points[1])-points[0], np.array(points[2])-points[0])[1] < 0:
        points.reverse()
    return points


def strip_offsets(points, width):
    directions = np.diff(points, axis=0)
    directions /= np.maximum(np.linalg.norm(directions, axis=1)[:, None], .00001)
    normals = np.column_stack([-directions[:, 1], directions[:, 0]])
    offsets = []
    for i in range(len(points)):
        normal = normals[min(i, len(normals)-1)]
        if i > 0:
            combined = normals[i-1]+normal
            if np.linalg.norm(combined) > .01:
                combined /= np.linalg.norm(combined)
                normal = combined / max(.5, float(combined @ normal))
        offsets.append(normal*width/2)
    return normals, offsets


def rail_outline(points, normals, offsets, i, side, width):
    left, right = points[i]+offsets[i]*side, points[i+1]+offsets[i+1]*side
    normal = normals[i]*side*width
    return [left, right, right+normal, left+normal]


def network(roads, directed=False):
    graph = {}
    for road in roads:
        points = road["points"]
        for a, b in zip(points, points[1:]):
            a, b = key(a), key(b)
            length = math.dist(a, b)
            if length < .001:
                continue
            graph.setdefault(a, []).append((b, length, road["id"]))
            graph.setdefault(b, [])
            if not directed or str(road["properties"].get("oneway")) not in ("yes", "1", "true", "-1"):
                graph[b].append((a, length, road["id"]))
    return graph


def shortest(graph, start, goal):
    queue = [(0, start)]
    distance, previous = {start: 0}, {}
    while queue:
        cost, node = heapq.heappop(queue)
        if cost != distance[node]:
            continue
        if node == goal:
            break
        for other, length, road_id in graph[node]:
            candidate = cost+length
            if candidate < distance.get(other, math.inf):
                distance[other] = candidate
                previous[other] = (node, road_id)
                heapq.heappush(queue, (candidate, other))
    if goal not in distance:
        raise ValueError("Reference route is disconnected or violates OSM one-way directions")
    nodes, road_ids = [goal], []
    while nodes[-1] != start:
        node, rid = previous[nodes[-1]]
        road_ids.append(rid)
        nodes.append(node)
    return nodes[::-1], road_ids[::-1]


def bridge_distances(roads, max_distance):
    graph = network(roads)
    seeds = {key(p) for road in roads if road["is_bridge"] for p in road["points"]}
    distance = {node: 0 for node in seeds}
    queue = [(0, node) for node in sorted(seeds)]
    heapq.heapify(queue)
    while queue:
        cost, node = heapq.heappop(queue)
        if cost != distance[node]:
            continue
        for other, length, _ in graph[node]:
            candidate = cost+length
            if candidate <= max_distance and candidate < distance.get(other, math.inf):
                distance[other] = candidate
                heapq.heappush(queue, (candidate, other))
    return distance


def smooth_loop(points, cfg):
    # Simplify only the horizontal centerline, not the physical bridge profiles.
    simplified = list(LineString(points).simplify(.12).coords)[:-1]
    result = []
    for i, corner in enumerate(simplified):
        a, b, c = map(np.asarray, (simplified[i-1], corner, simplified[(i+1) % len(simplified)]))
        incoming, outgoing = b-a, c-b
        len_a, len_b = np.linalg.norm(incoming), np.linalg.norm(outgoing)
        if min(len_a, len_b) < .01:
            continue
        incoming, outgoing = incoming/len_a, outgoing/len_b
        if incoming @ outgoing > .97:
            result.append(b.tolist())
            continue
        cut = min(cfg["corner_cut_m"], len_a*.4, len_b*.4)
        start, end = b-incoming*cut, b+outgoing*cut
        for t in np.linspace(0, 1, max(4, int(cut)+1)):
            result.append(((1-t)**2*start + 2*t*(1-t)*b + t*t*end).tolist())
    result.append(result[0])
    line = LineString(result)
    count = math.ceil(line.length/cfg["route_sample_spacing_m"])
    return [list(line.interpolate(line.length*i/count).coords[0]) for i in range(count)] + [result[0]]


def build_river_layout(data, manifest, cfg):
    from tools import bridge_approaches
    from tools.map_layout import EARTH_RADIUS, _build_layout, coordinates, road_width

    all_coords = [p for f in data["features"] for p in coordinates(f["geometry"])]
    lon0, lat0 = manifest.get("origin_lon_lat", np.mean(all_coords, axis=0))
    if not math.isfinite(lon0) or not math.isfinite(lat0) or not (-180 <= lon0 <= 180 and -80 <= lat0 <= 80):
        raise ValueError("Invalid projection origin")
    manifest = {**manifest, "origin_lon_lat": [lon0, lat0]}
    x_scale = EARTH_RADIUS*math.cos(math.radians(lat0))*math.pi/180
    z_scale = EARTH_RADIUS*math.pi/180
    def project(p):
        return [(p[0]-lon0)*x_scale, -(p[1]-lat0)*z_scale]
    def projected_shape(geometry):
        return transform(lambda x, y, z=None: ((np.asarray(x)-lon0)*x_scale,
                                              -(np.asarray(y)-lat0)*z_scale), shape(geometry))
    def is_water(feature):
        tags = feature.get("properties", {})
        return tags.get("natural") == "water" or tags.get("waterway") == "riverbank"
    water_features = [f for f in data["features"] if is_water(f)]
    water_shapes = [projected_shape(f["geometry"]) for f in water_features]
    if any(not g.is_valid for g in water_shapes):
        raise ValueError("Invalid source water polygon")
    # Reuse the original building validation, provenance and local frame.
    base_data = {**data, "features": [f for f in data["features"] if not is_water(f)]}
    surfaces, report = _build_layout(base_data, manifest, cfg)
    surfaces = [s for s in surfaces if not s[0].startswith("road_") and s[0] != "inferred_flat_ground"]
    ground = report["ground"]
    cx, _, cz = ground["center"]
    sx, _, sz = ground["size"]
    bounds = box(cx-sx/2, cz-sz/2, cx+sx/2, cz+sz/2)
    water = unary_union(water_shapes).intersection(bounds)
    land = bounds.difference(water)
    river = cfg["river"]
    join_limit = bridge_approaches.turn_limit(river)
    water_y = river["water_y"]
    ground_faces, water_faces = [], []
    for i, tri in enumerate(triangles(land)):
        face = upward([[x, 0, z] for x, z in tri])
        surfaces.append((f"inferred_land_{i}", face, cfg["ground_color"], True))
        ground_faces.append(face)
    for i, tri in enumerate(triangles(water)):
        face = upward([[x, water_y, z] for x, z in tri])
        surfaces.append((f"mapped_water_{i}", face, river["water_color"], True))
        water_faces.append(face)
    # Vertical bank faces are a deliberate low-poly approximation, not surveyed.
    for pi, poly in enumerate(polygons(water)):
        for ri, ring in enumerate([poly.exterior, *poly.interiors]):
            pts = list(ring.coords)
            for i, (a, b) in enumerate(zip(pts, pts[1:])):
                surfaces.append((f"inferred_bank_{pi}_{ri}_{i}",
                                 [[a[0], 0, a[1]], [b[0], 0, b[1]],
                                  [b[0], water_y, b[1]], [a[0], water_y, a[1]]],
                                 cfg["ground_color"], True))

    roads = []
    accepted = set()
    for feature in sorted(data["features"], key=lambda f: str(f["id"])):
        tags, geometry = feature.get("properties", {}), feature["geometry"]
        if tags.get("highway") not in cfg["drivable_highways"] or tags.get("area") == "yes" or tags.get("access") in ("no", "private"):
            continue
        bridge = tags.get("bridge") == "yes" and str(tags.get("layer", "1")) in ("0", "1")
        if tags.get("bridge") not in (None, "no", "yes"):
            continue
        if tags.get("tunnel") not in (None, "no") or (not bridge and str(tags.get("layer", "0")) != "0"):
            continue
        lines = ([geometry["coordinates"]] if geometry["type"] == "LineString"
                 else geometry["coordinates"] if geometry["type"] == "MultiLineString" else [])
        width, source = road_width(tags, cfg)
        for component, line in enumerate(lines):
            points = [project(p) for p in line]
            if str(tags.get("oneway")) == "-1":
                points.reverse()
                tags = {**tags, "oneway": "yes", "source_oneway": "-1"}
            dense = []
            for a, b in zip(points, points[1:]):
                count = max(1, math.ceil(math.dist(a, b)/river["road_sample_spacing_m"]))
                dense.extend((np.asarray(a)+(np.asarray(b)-a)*t/count).tolist() for t in range(count))
            if not points or not dense:
                continue
            dense.append(points[-1])
            roads.append(dict(id=f"{feature['id']}/line/{component}", source_feature_id=feature["id"],
                               points=dense, width_m=width, width_source=source,
                               is_bridge=bridge, properties=tags,
                               traffic=road_facts(feature.get("properties", {}), str(feature.get("properties", {}).get("oneway")) == "-1")))
            accepted.add(feature["id"])
    distances = bridge_distances(roads, river["approach_length_m"])
    for road in roads:
        road["centerline"] = [[x, .025 + river["bridge_height_m"] *
                               max(0, 1-distances.get(key([x, z]), math.inf)/river["approach_length_m"]), z]
                              for x, z in road["points"]]
        road["height_source"] = "inferred bridge deck / network-distance approach profile"

    def road_height(road, point):
        line = LineString(road["points"])
        along = line.project(Point(point))
        walked = 0
        for a, b in zip(road["centerline"], road["centerline"][1:]):
            length = math.hypot(b[0]-a[0], b[2]-a[2])
            if length > .00001 and along <= walked+length+.00001:
                t = np.clip((along-walked)/length, 0, 1)
                return float(a[1]+t*(b[1]-a[1]))
            walked += length
        return road["centerline"][-1][1]

    road_faces, bridge_faces, rails = [], [], []
    terminal_edges = {}
    for road_index, road in enumerate(roads):
        points = np.asarray(road["points"])
        normals, offsets = strip_offsets(points, road["width_m"])
        for i, (a, b) in enumerate(zip(points, points[1:])):
            if np.linalg.norm(b-a) < .001:
                continue
            corners = [a+offsets[i], b+offsets[i+1], b-offsets[i+1], a-offsets[i]]
            footprint = Polygon(corners)
            if not footprint.is_valid:
                continue
            # Approach slabs can extend briefly over the mapped bank edge.
            over_water_approach = min(distances.get(key(a), math.inf), distances.get(key(b), math.inf)) < river["approach_length_m"]
            surface = footprint if road["is_bridge"] or over_water_approach else footprint.intersection(land)
            for ti, tri in enumerate(triangles(surface)):
                face = upward([[x, road_height(road, [x, z]), z] for x, z in tri])
                surfaces.append((f"road_{road_index}_{i}_{ti}", face, cfg["road_color"], True))
                road_faces.append(face)
                if join_limit and (i == 0 or i == len(points)-2):
                    # Bind only a complete cross edge on an emitted triangle.
                    vertices = {tuple(p[::2]): p for p in face}
                    for end, segment, indices in ((0, 0, (0, 3)), (-1, len(points)-2, (1, 2))):
                        edge = [tuple(corners[j]) for j in indices]
                        if i == segment and all(p in vertices for p in edge):
                            terminal_edges[road["id"], end] = [vertices[p] for p in edge]
                if road["is_bridge"]:
                    bridge_faces.append(face)
            if road["is_bridge"]:
                bases = [[p[0], road_height(road, p), p[1]] for p in corners]
                bottom = [[p[0], p[1]-river["deck_thickness_m"], p[2]] for p in bases]
                surfaces.append((f"bridge_deck_{road_index}_{i}_underside",
                                 bottom, cfg["road_color"], True))
                for edge in (0, 2):
                    j = (edge+1) % 4
                    surfaces.append((f"bridge_deck_{road_index}_{i}_side_{edge}",
                                     [bases[edge], bases[j], bottom[j], bottom[edge]],
                                     cfg["road_color"], True))
                for side in (-1, 1):
                    quad = rail_outline(points, normals, offsets, i, side, river["rail_width_m"])
                    base = [[p[0], road_height(road, p), p[1]] for p in quad]
                    top = [[p[0], p[1]+river["rail_height_m"], p[2]] for p in base]
                    name = f"bridge_{road_index}_rail_{i}_{side}"
                    surfaces.append((name+"_top", [top[j] for j in (0, 3, 2, 1)], river["rail_color"], True))
                    for j in range(4):
                        k = (j+1) % 4
                        surfaces.append((name+f"_side_{j}", [base[j], base[k], top[k], top[j]],
                                         river["rail_color"], True))
                    rails.append(dict(vertices=base+top, source_feature_id=road["source_feature_id"]))

    # Fill shared OSM-node junctions; do not invent graph connections at crossings.
    graph = network(roads)
    building_area = unary_union([Polygon([[p[0], p[2]] for p in b["footprint"]]) for b in report["buildings"]])
    for ni, (node, edges) in enumerate(sorted(graph.items())):
        if len(edges) < 3:
            continue
        adjacent = [r for r in roads if r["id"] in {e[2] for e in edges}]
        radius = max(r["width_m"] for r in adjacent)*river["junction_radius_factor"]
        patch = Point(node).buffer(radius, quad_segs=3).intersection(land).difference(building_area)
        height = max(road_height(r, node) for r in adjacent)
        for ti, tri in enumerate(triangles(patch)):
            face = upward([[x, height, z] for x, z in tri])
            surfaces.append((f"inferred_junction_{ni}_{ti}", face, cfg["road_color"], True))
            road_faces.append(face)

    report.update(schema_version=3, roads=roads, skipped=[s for s in report["skipped"] if s["id"] not in accepted],
                  ground_collision_faces=ground_faces, road_collision_faces=road_faces,
                  bridge_collision_faces=bridge_faces, bridge_rails=rails,
                  water=dict(source_feature_ids=[f["id"] for f in water_features],
                             surface_y=water_y, reset_y=river["water_reset_y"],
                             triangles=water_faces, area_m2=water.area),
                  bridge_assumptions=dict(deck_height_m=river["bridge_height_m"],
                                          approach_length_m=river["approach_length_m"],
                                          surveyed_elevations=False))
    report["inferred"].extend(["bridge heights, slabs, guardrails and approach ramps",
                               "water elevation and vertical banks", "shared-node junction paving"])
    if join_limit and any(road["is_bridge"] for road in roads):
        bridge_approaches.build(data, manifest, report, graph, terminal_edges, land, projected_shape, surfaces, join_limit)
    route_cfg = cfg.get("reference_route")
    if route_cfg:
        directed = network(roads, directed=True)
        anchors = []
        for anchor in route_cfg["anchors_lon_lat"]:
            target = project(anchor)
            node = min(directed, key=lambda n: math.dist(n, target))
            if math.dist(node, target) > route_cfg["max_anchor_snap_m"]:
                raise ValueError("Route anchor is not on a supported OSM road node")
            anchors.append(node)
        route_nodes, ids = [], []
        for a, b in zip(anchors, anchors[1:]):
            nodes, way_ids = shortest(directed, a, b)
            route_nodes.extend(nodes[:-1])
            ids.extend(way_ids)
        route_nodes.append(anchors[-1])
        if route_nodes[0] != route_nodes[-1]:
            raise ValueError("Reference loop must close")
        horizontal = smooth_loop(route_nodes, route_cfg)
        by_id = {r["id"]: r for r in roads}
        route_roads = [by_id[rid] for rid in sorted(set(ids))]
        road_lines = [(r, LineString(r["points"])) for r in route_roads]
        route_points = []
        for p in horizontal:
            road, _ = min(road_lines, key=lambda pair: pair[1].distance(Point(p)))
            route_points.append([p[0], road_height(road, p), p[1]])
        report["reference_route"] = dict(
            name=route_cfg["name"], points=route_points, length_m=LineString(horizontal).length,
            source_road_ids=list(dict.fromkeys(ids)), closed=True, obeys_source_oneway=True,
            bridge_ids=sorted({r["source_feature_id"] for r in route_roads if r["is_bridge"]}),
            test_config=route_cfg, verification_status="generated_not_yet_physics_verified")
        report["spawn"] = [route_points[0][0], route_points[0][1]+.8, route_points[0][2]]
        direction = np.array(route_points[2])-route_points[0]
        report["spawn_yaw"] = math.atan2(-direction[0], -direction[2])
        for i in range(0, len(route_points)-1, 8):
            a, b = np.array(route_points[i]), np.array(route_points[i+1])
            direction = b-a
            direction[1] = 0
            direction /= np.linalg.norm(direction)
            normal = np.array([-direction[2], 0, direction[0]])
            tri = [a+direction*1.6, a-direction*.5+normal*.55, a-direction*.5-normal*.55]
            tri = [p+np.array([0, .045, 0]) for p in tri]
            surfaces.append((f"reference_route_arrow_{i}", upward(tri), route_cfg["marking_color"], True))
    for road in roads:
        del road["points"]
    return surfaces, report

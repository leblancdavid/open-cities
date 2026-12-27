"""Opt-in outside bevels where a mapped bridge meets one approach."""
from collections import Counter
import math

import numpy as np
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon, box

from tools.reconstruct import ROOT, read_json
from tools.river_layout import key, upward


CAPABILITY = "inferred_bridge_approach_joins_v1"
ACCESS_TAGS = ("access", "motor_vehicle", "vehicle", "motorcar")
STRAIGHT_DEG = 1e-5
CLEARANCE_M = .25


def turn_limit(river):
    limit = river.get("bridge_join_max_turn_deg", 0)
    if type(limit) not in (int, float) or not 0 <= limit <= 30:
        raise ValueError("bridge_join_max_turn_deg must be between 0 (disabled) and 30.")
    return limit


def endpoint_node(feature, end, bbox, project, node):
    """A clipped component or a graph key rounded to millimetres cannot prove connectivity."""
    tags, geometry = feature["properties"], feature["geometry"]
    nodes = tags.get("source_node_ids")
    if not tags.get("highway") or geometry["type"] not in ("LineString", "MultiLineString"):
        return None
    lines = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
    if (len(lines) != 1 or not isinstance(nodes, list) or len(nodes) != len(lines[0]) or
            any(type(n) is not int or n <= 0 for n in nodes) or len(set(nodes)) != len(nodes)):
        return None
    if tags.get("geometry_note") and not bbox:
        return None
    # clip_line can round a boundary vertex a few ulps into the query.
    if bbox and not all(bbox[0]+1e-12 < p[0] < bbox[2]-1e-12 and
                        bbox[1]+1e-12 < p[1] < bbox[3]-1e-12 for p in lines[0]):
        return None
    if str(tags.get("oneway")) == "-1":
        end = -1-end
    if math.dist(project(*lines[0][end]), node[::2]) > 1e-8:
        return None
    return nodes[end]


def node_counts(features):
    counts = Counter()
    for feature in features.values():
        tags = feature.get("properties", {})
        nodes = tags.get("source_node_ids")
        if tags.get("highway") and isinstance(nodes, list):
            counts.update(node for node in nodes if type(node) is int)
    return counts


def eligible_strips(bridge, approach, features):
    if not 4 <= bridge["width_m"] <= 18 or approach["width_m"] != bridge["width_m"]:
        return False
    for road in (bridge, approach):
        for tags in (road["properties"], features[road["source_feature_id"]]["properties"]):
            for key, value in tags.items():
                if key.split(":")[0] in ACCESS_TAGS and (
                        ":" in key or value not in ("yes", "permissive", "designated")):
                    return False
    return True


def profile(bridge, end, approach, features, memberships, bbox, project, limit):
    """Return the source evidence and the two expected outside corners, before grid subdivision."""
    from tools.map_expansion import source_evidence

    node = bridge["centerline"][end]
    ends = [i for i in (0, -1) if approach["centerline"][i] == node]
    if len(ends) != 1:
        return dict(reason="Approach must terminate at the exact same position and height."), None
    other = ends[0]
    pair = ((bridge, end), (approach, other))
    shared, second = [endpoint_node(features[r["source_feature_id"]], i, bbox, project, node) for r, i in pair]
    if shared is None or shared != second or memberships[shared] != 2:
        return dict(reason="Require two complete source ways with the same unique endpoint node."), None
    evidence = dict(approach_id=approach["id"], source_node_id=shared)
    if not eligible_strips(bridge, approach, features):
        return dict(evidence, reason="Review restricted access or unequal or unsupported road widths."), None
    # Bind the full geometry, node sequence and non-metadata tags of both
    # ways. An unchanged shared node alone cannot prove an unchanged bend.
    evidence["source_evidence"] = {r["source_feature_id"]: source_evidence(features[r["source_feature_id"]])
                                   for r, _ in pair}
    lines = [[p[::2] for p in r["centerline"]] for r, _ in pair]
    axis = LineString([lines[0][0], lines[0][-1]])
    if (not 5 <= axis.length <= 80 or
            any(axis.distance(Point(p)) > .1 for p in lines[0]) or
            any(not LineString(line).is_simple for line in lines)):
        return dict(evidence, reason="Expected a straight 5–80 m bridge and a simple approach."), None

    directions = []
    for line, index in zip(lines, (end, other)):
        delta = np.subtract(line[1 if index == 0 else -2], node[::2])
        length = float(np.linalg.norm(delta))
        if length < .1:
            return dict(evidence, reason="Short terminal paving segment."), None
        directions.append(delta/length)
    u, v = directions
    cross = u[0]*v[1]-u[1]*v[0]
    angle = math.degrees(math.atan2(abs(cross), -float(u @ v)))
    evidence.update(turn_deg=angle, width_m=bridge["width_m"])
    if angle > limit:
        return dict(evidence, reason="Turn exceeds the configured bridge bevel limit."), None
    # Both unit vectors point away from the node. Opposite perpendiculars
    # select the outside, where the two rectangular strips leave a gap.
    side = math.copysign(bridge["width_m"]/2, cross)
    corners = np.asarray(node[::2])+np.array([[u[1], -u[0]], [-v[1], v[0]]])*side
    if bbox and angle >= STRAIGHT_DEG:
        west, south, east, north = bbox
        area = box(*project(west, north), *project(east, south))
        if not area.buffer(-CLEARANCE_M).covers(Polygon([node[::2], *corners])):
            return dict(evidence, reason="Bevel too close to the source boundary; acquire a wider area."), None
    return evidence, {(r["id"], i): corner for (r, i), corner in zip(pair, corners)}


def assess(bridge, end, roads, graph, caps, inputs):
    """Use actual level cap vertices, including their exact elevation."""
    node = bridge["centerline"][end]
    incident = graph.get(key(node[::2]), [])
    others = [roads[identity] for _, _, identity in incident if identity != bridge["id"]]
    if len(incident) != 2 or len(others) != 1 or others[0]["is_bridge"]:
        return dict(reason="Expected one bridge and one approach at a degree-two endpoint.")
    evidence, expected = profile(bridge, end, others[0], **inputs)
    if not expected:
        return evidence
    corners = []
    for identity, corner in expected.items():
        edge = caps.get(identity)
        if not edge or any(abs(p[1]-node[1]) > 1e-7 for p in edge):
            return dict(evidence, reason="Missing or uneven terminal paving edge.")
        matches = [p for p in edge if math.dist(p[::2], corner) <= 1e-8]
        if len(matches) != 1:
            return dict(evidence, reason="Review misaligned terminal paving edges.")
        corners.append(matches[0])
    if evidence["turn_deg"] < STRAIGHT_DEG:
        return dict(evidence, status="straight")
    face = upward([node, *corners])
    stored = np.asarray(face, dtype=np.float32)
    if np.cross(stored[1]-stored[0], stored[2]-stored[0])[1] <= 1e-8:
        return dict(evidence, reason="Bevel collapses at native precision.")
    return dict(evidence, triangle=face)


def build(data, manifest, report, graph, caps, land, projected_shape, surfaces, limit):
    """Assess both ends of every bridge. Only the new road surface receives collision."""
    from tools.city_scenery import projection

    policy = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    maximum = policy["maximum_bridges"]
    if (policy["status"] != "available_with_review_limits" or policy["automatic_selection"] is not False or
            type(maximum) is not int or not 1 <= maximum <= 16):
        raise ValueError("Bridge approach joins require the bounded, review-only capability.")
    features = {row["id"]: row for row in data["features"]}
    roads = {row["id"]: row for row in report["roads"]}
    modeled = {row["source_feature_id"] for row in roads.values()}
    inputs = dict(features=features, memberships=node_counts(features), bbox=manifest.get("bbox"),
                  project=projection(manifest["origin_lon_lat"]), limit=limit)
    obstacles = []
    for identity, feature in features.items():
        tags = feature.get("properties", {})
        if (tags.get("building") or tags.get("building:part") or
                (tags.get("highway") and identity not in modeled)):
            obstacles.append(projected_shape(feature["geometry"]))
    obstacles = STRtree(obstacles)
    paving = STRtree([Polygon([p[::2] for p in face]) for face in report["road_collision_faces"]])
    bridges = sorted((r for r in roads.values() if r["is_bridge"]), key=lambda r: r["id"])
    records, added = [], []
    for index, bridge in enumerate(bridges):
        for end, label in ((0, "start"), (-1, "end")):
            row = dict(bridge_id=bridge["id"], end=label, status="review_required")
            records.append(row)
            if index >= maximum:
                row.update(status="deferred", reason="Bridge budget reached; review in a smaller source area.")
                continue
            row.update(assess(bridge, end, roads, graph, caps, inputs))
            if "triangle" not in row:
                continue
            face = row.pop("triangle")
            patch = Polygon([p[::2] for p in face])
            margin = patch.buffer(CLEARANCE_M)
            if not land.covers(margin) or len(obstacles.query(margin, predicate="intersects")):
                row.update(reason="Bevel conflicts with water, boundary, building or another mapped feature.")
                continue
            if (any(patch.intersection(paving.geometries[i]).area > 1e-9 for i in paving.query(patch)) or
                    any(patch.intersects(other) for other in added)):
                row.update(reason="Bevel overlaps existing paving or another join.")
                continue
            added.append(patch)
            surfaces.append((f"road_bridge_join_{index}_{label}", face, report["config"]["road_color"], True))
            report["road_collision_faces"].append(face)
            row.update(status="applied", triangle=face)
    counts = Counter(r["status"] for r in records)
    report["bridge_assumptions"]["approach_joins"] = dict(
        capability=CAPABILITY, maximum_turn_deg=limit, maximum_bridges=maximum, records=records,
        counts={k: counts[k] for k in ("applied", "straight", "review_required", "deferred")},
        scan_complete=not counts["deferred"], access_inferred=False,
        required_action="Inspect unsupported ends and verify full vehicle support and driving in both directions.")
    if added:
        report["inferred"].append("outside paving bevels at mapped bridge approach nodes")


def inventory(data):
    """Require the entire endpoint batch when the frozen map opts into joins."""
    limit = turn_limit(data.get("config", {}).get("river", {}))
    proof = data.get("bridge_assumptions", {}).get("approach_joins")
    if not limit or not data.get("water"):
        if proof is not None:
            raise ValueError("Unexpected bridge approach joins without a water-aware profile.")
        return None
    ids = sorted(r["id"] for r in data["roads"] if r.get("is_bridge"))
    if not ids and proof is None:
        return None
    if (not ids or not isinstance(proof, dict) or proof.get("capability") != CAPABILITY or
            type(proof.get("maximum_bridges")) is not int or not 1 <= proof["maximum_bridges"] <= 16 or
            proof.get("maximum_turn_deg") != limit or proof.get("access_inferred") is not False or
            not isinstance(proof.get("records"), list)):
        raise ValueError("Missing or changed bridge approach join inventory.")
    rows = proof["records"]
    ends = [(identity, end) for identity in ids for end in ("start", "end")]
    if any(not isinstance(r, dict) or not isinstance(r.get("status"), str) for r in rows):
        raise ValueError("Malformed bridge approach join record.")
    counts = Counter(r["status"] for r in rows)
    expected = {k: counts[k] for k in ("applied", "straight", "review_required", "deferred")}
    if ([(r.get("bridge_id"), r.get("end")) for r in rows] != ends or len(set(ids)) != len(ids) or
            sum(expected.values()) != len(ends) or expected != proof.get("counts") or
            any(type(v) is not int for v in proof["counts"].values()) or
            proof.get("scan_complete") is not (not counts["deferred"]) or
            any((r["status"] == "deferred") != (i >= 2*proof["maximum_bridges"]) for i, r in enumerate(rows)) or
            any(not r.get("reason") for r in rows if r["status"] in ("review_required", "deferred")) or
            any(("triangle" in r) != (r["status"] == "applied") for r in rows)):
        raise ValueError("Incomplete bridge approach join evidence.")
    return proof


def check_package(path, city, data):
    """Bind claimed joins to the archived endpoints, original road mesh and collision prefix."""
    from tools.city_package import asset_path
    from tools.city_scenery import projection
    from tools.embedded_geometry import EmbeddedGeometry
    from tools.map_expansion import source_paths
    from tools.map_generator import signature
    from tools.terrain_conform import conform_faces
    from tools.terrain_elevation import SupportGrid, load_terrain_state

    proof = inventory(data)
    if data.get("water") and "generator_validation.json" in city["files"]:
        original = read_json(asset_path(path, "generator_validation.json"))
        if signature(original.get("bridge_approach_joins")) != signature(proof):
            raise ValueError("Changed bridge approach evidence since original import.")
    if not proof or not (proof["counts"]["applied"] or proof["counts"]["straight"]):
        return proof
    layout, manifest = (read_json(asset_path(path, name)) for name in source_paths(city))
    features = {f["id"]: f for f in layout["features"]}
    inputs = dict(features=features, memberships=node_counts(features), bbox=manifest.get("bbox"),
                  project=projection(data["georeference"]["origin_lon_lat"]), limit=proof["maximum_turn_deg"])
    roads = {r["id"]: r for r in data["roads"]}
    if len(features) != len(layout["features"]) or len(roads) != len(data["roads"]):
        raise ValueError("Ambiguous bridge approach source or road IDs.")
    faces = []
    for row in proof["records"]:
        if row["status"] not in ("applied", "straight"):
            continue
        bridge, approach = roads[row["bridge_id"]], roads.get(row.get("approach_id"))
        end = 0 if row["end"] == "start" else -1
        node = bridge["centerline"][end]
        if (not approach or approach.get("is_bridge") or
                any(r["source_feature_id"] not in features for r in (bridge, approach))):
            raise ValueError("Missing bridge approach strip or source.")
        evidence, corners = profile(bridge, end, approach, **inputs)
        if (not corners or signature(evidence) != signature({k: row.get(k) for k in evidence}) or
                (row["status"] == "straight") != (evidence["turn_deg"] < STRAIGHT_DEG)):
            raise ValueError("Changed bridge approach profile or source evidence.")
        if row["status"] == "straight":
            continue
        vertices = np.asarray(row["triangle"], dtype=float)
        expected = np.array([node[::2], *corners.values()])
        if (vertices.shape != (3, 3) or not np.isfinite(vertices).all() or
                np.cross(vertices[1]-vertices[0], vertices[2]-vertices[0])[1] <= 0 or
                not np.allclose(vertices[:, 1], node[1], atol=1e-7, rtol=0) or
                not any(np.allclose(vertices[:, ::2], order, atol=1e-8, rtol=0)
                        for order in (expected, expected[::-1]))):
            raise ValueError("Bridge approach paving no longer fits the outside edges.")
        faces.append(row["triangle"])

    if not faces:
        return proof
    if data.get("terrain", {}).get("status") == "applied":
        field = SupportGrid(load_terrain_state(path, city, data)[1])
        pieces = [conform_faces([face], field) for face in faces]
        if not all(pieces):
            raise ValueError("Bridge approach bevel disappeared during terrain subdivision.")
        faces = [triangle for group in pieces for triangle in group]
    # Joins close the original mapped_roads batch. Passages and expansion
    # tails append collision after it and have their own named visual batches.
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"]["indexed_expansion_base_v1"]
    scene = EmbeddedGeometry(asset_path(path, city["scene"]), mesh_limit=limits["maximum_meshes"],
                             accessor_limit=limits["maximum_accessors"])
    indices = [i for i, m in enumerate(scene.doc["meshes"]) if m["name"] == "mapped_roads"]
    if (len(indices) != 1 or any("mapped_roads" in r["original_visual_names"] for r in city.get("visual_overrides", []))):
        raise ValueError("Bridge approach joins need the active original road batch.")
    rendered = scene.mesh(indices[0]).reshape(-1, 3, 3)
    collision = data["road_collision_faces"][len(rendered)-len(faces):len(rendered)]
    if (not np.array_equal(rendered[-len(faces):], np.asarray(faces, np.float32)) or
            not np.array_equal(rendered[-len(faces):], np.asarray(collision, np.float32))):
        raise ValueError("Bridge approach paving differs from the exported mesh or road collision.")
    return proof


def review_views(data):
    """Keep both sides of a repeated expansion on the same close cameras."""
    from tools.map_generator import signature

    views = []
    for row in (inventory(data) or {}).get("records", []):
        if row["status"] != "applied":
            continue
        x, y, z = np.mean(row["triangle"], axis=0).tolist()
        name = "bridge_join_"+signature([row["bridge_id"], row["end"]])[:16]
        views.append(dict(name=name, target=[x, y, z], position=[x, y+row["width_m"], z+1], fov=55))
    return views

"""Shared flat-junction selection; source IDs and geometry stay in city data."""
import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import substring

from tools.city_design import flat_road_sections
from tools.river_layout import network


def flat_graph(map_data):
    sections = flat_road_sections(map_data, [r["id"] for r in map_data["roads"]])
    return sections, network([dict(id=r["source_road_id"],
                                  points=np.asarray(r["centerline"])[:, [0, 2]].tolist(),
                                  properties=r.get("properties", {})) for r in sections])


def select_junction(map_data, road_ids, index=0):
    if not isinstance(road_ids, list) or len(road_ids) != 2 or len(set(road_ids)) != 2:
        raise ValueError("Choose two distinct source road IDs.")
    sections, graph = flat_graph(map_data)
    nodes = sorted(p for p, edges in graph.items()
                   if set(road_ids).issubset({e[2] for e in edges}) and len({e[0] for e in edges}) >= 3)
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(nodes):
        raise ValueError("Selected roads have no matching flat shared junction.")
    return np.asarray(nodes[index]), sections, graph


def approaches(map_data, road_ids, index=0, length=26):
    node, sections, graph = select_junction(map_data, road_ids, index)
    result = []
    seen = set()
    for other, _, rid in graph[tuple(node)]:
        direction = np.asarray(other)-node
        direction /= np.linalg.norm(direction)
        key = tuple(np.round(direction, 3))
        if key in seen:
            continue
        seen.add(key)
        candidates = [r for r in sections if r["source_road_id"] == rid]
        road = min(candidates, key=lambda r: LineString(np.asarray(r["centerline"])[:, [0, 2]]).distance(Point(node)))
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        at = line.project(Point(node))
        increasing = line.project(Point(other)) > at
        end = min(line.length, at+length) if increasing else max(0, at-length)
        branch = substring(line, at, end)
        if branch.geom_type != "LineString" or branch.length < .5:
            continue
        oneway = str(road.get("properties", {}).get("oneway", "")).lower()
        direction = road.get("traffic", {}).get("direction")
        if direction not in ("forward", "reverse", "both"):
            # Our adapters reverse -1 ways into generated forward order.
            direction = "forward" if oneway in ("yes", "1", "true", "-1") else "both"
        incoming = (not increasing) if direction == "forward" else increasing if direction == "reverse" else True
        result.append(dict(road_id=rid, line=branch, width_m=road["width_m"],
                           incoming=incoming, oneway=direction in ("forward", "reverse"),
                           properties=road.get("properties", {}), traffic=road.get("traffic", {}),
                           outward_is_forward=increasing))
    return node, sorted(result, key=lambda r: (r["road_id"], r["line"].wkt))

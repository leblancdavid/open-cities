"""Offline metre-scale, curb-local paving coordinates for generated street meshes.

The source is never overwritten. Curving streets use arc length, not one global
axis. Separate street/width charts meet at explicit junction chart boundaries.
"""
import base64
import math
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPoint, Polygon
from shapely.ops import unary_union

from tools.city_finish import gltf_triangles
from tools.reconstruct import read_json, write_json
from tools.river_layout import triangles


def road_charts(map_data, road_ids):
    by_width = {}
    found = set()
    for road in map_data["roads"]:
        if road["id"] not in road_ids:
            continue
        points = np.asarray(road["centerline"], dtype=float)
        if road.get("is_bridge") or not np.allclose(points[:, 1], 0.025, atol=0.005):
            raise ValueError("Paving charts require selected flat streets.")
        by_width.setdefault(float(road["width_m"]), []).append(LineString(points[:, [0, 2]]))
        found.add(road["id"])
    if found != set(road_ids) or not found:
        raise ValueError("Paving charts require existing road IDs.")
    charts = []
    for width, lines in sorted(by_width.items()):
        merged = shapely.line_merge(unary_union(lines))
        paths = [merged] if merged.geom_type == "LineString" else list(merged.geoms)
        for line in paths:
            coords = list(line.coords)
            if coords[0] > coords[-1]:
                coords.reverse()
            if coords[0] == coords[-1]:
                raise ValueError("Closed paving paths require an explicit chart cut.")
            points = np.asarray(coords)
            segments = np.diff(points, axis=0)
            lengths = np.linalg.norm(segments, axis=1)
            if (lengths < 1e-7).any():
                raise ValueError("Repeated vertices in paving chart.")
            cuts = [0]
            for i in range(1, len(points)-1):
                if (segments[i-1] @ segments[i])/(lengths[i-1]*lengths[i]) < math.cos(math.radians(35)):
                    cuts.append(i)
            cuts.append(len(points)-1)
            for start, end in zip(cuts, cuts[1:]):
                part = points[start:end+1]
                line = LineString(part)
                if line.length < 0.1:
                    continue
                edges = np.diff(part, axis=0)
                part_lengths = np.linalg.norm(edges, axis=1)
                tangents = edges/part_lengths[:, None]
                normals = np.column_stack([-tangents[:, 1], tangents[:, 0]])
                miters = [normals[0]]
                for i in range(1, len(part)-1):
                    miters.append((normals[i-1]+normals[i])/(1+normals[i-1] @ normals[i]))
                miters.append(normals[-1])
                charts.append(dict(line=line, half_width=width/2, points=part,
                                   lengths=part_lengths, cumulative=np.r_[0, np.cumsum(part_lengths)],
                                   tangents=tangents, normals=normals, miters=np.asarray(miters)))
    return sorted(charts, key=lambda c: (tuple(c["points"][0]), c["half_width"], c["line"].length))


def coordinates(chart, point):
    point = np.asarray(point, dtype=float)
    delta = point-chart["points"][:-1]
    along = np.sum(delta*chart["tangents"], axis=1)
    lateral = np.sum(delta*chart["normals"], axis=1)
    start_skew = np.sum(chart["miters"][:-1]*chart["tangents"], axis=1)
    end_skew = np.sum(chart["miters"][1:]*chart["tangents"], axis=1)
    denominator = chart["lengths"]+lateral*(end_skew-start_skew)
    parameters = np.divide(along-lateral*start_skew, denominator,
                           out=np.full_like(along, np.inf), where=denominator > 1e-5)
    valid = np.flatnonzero((parameters >= -1e-7) & (parameters <= 1+1e-7))
    if len(valid):
        index = int(valid[np.argmin(np.abs(lateral[valid]))])
        return (float(chart["cumulative"][index]+chart["lengths"][index]*parameters[index]),
                abs(float(lateral[index]))-chart["half_width"])
    # Extend terminal tangent frames. A nearest-point projection alone clamps
    # outside corners to one u value and creates whole dark/fanned triangles.
    projection = chart["line"].project(shapely.Point(point))
    index = 0 if projection < chart["line"].length/2 else len(chart["lengths"])-1
    return (float(chart["cumulative"][index]+along[index]), abs(float(lateral[index]))-chart["half_width"])


def chart_regions(paving, charts):
    if len(charts) == 1:
        return [paving]
    sites, owners, seen = [], [], set()
    for index, chart in enumerate(charts):
        line = chart["line"]
        for along in [*np.arange(0, line.length, 1.0), line.length]:
            point = tuple(round(v, 7) for v in line.interpolate(float(along)).coords[0])
            if point in seen:
                continue
            seen.add(point)
            sites.append(point)
            owners.append(index)
    cells = shapely.voronoi_polygons(MultiPoint(sites), extend_to=paving.envelope.buffer(20), ordered=True)
    groups = [[] for _ in charts]
    for owner, cell in zip(owners, cells.geoms):
        if cell.intersects(paving):
            groups[owner].append(cell.intersection(paving))
    return [unary_union(group) for group in groups]


def refine(triangle, maximum_edge):
    stack = [np.asarray(triangle, dtype=float)]
    while stack:
        tri = stack.pop()
        lengths = [np.linalg.norm(tri[(i+1) % 3]-tri[i]) for i in range(3)]
        edge = int(np.argmax(lengths))
        if lengths[edge] <= maximum_edge:
            yield tri
            continue
        a, b, c = tri[edge], tri[(edge+1) % 3], tri[(edge+2) % 3]
        midpoint = (a+b)/2
        stack.append(np.array([a, midpoint, c]))
        stack.append(np.array([midpoint, b, c]))


def bake_scene(source, destination, map_data, road_ids, maximum_edge=1.5, triangle_budget=40000):
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise ValueError("Choose a new paving UV asset; source/cached assets are never overwritten.")
    if not 0.5 <= maximum_edge <= 3 or not 100 <= triangle_budget <= 100000:
        raise ValueError("Paving refinement settings out of bounds.")
    gltf = read_json(source)
    original = gltf_triangles(source, "sidewalk")
    if not original:
        raise ValueError("Source street mesh has no sidewalk batch.")
    y = np.asarray(original)[:, :, 1]
    if np.ptp(y) > 0.002:
        raise ValueError("Road-local paving adapter currently supports flat sidewalks.")
    paving = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in original])
    charts = road_charts(map_data, road_ids)
    regions = chart_regions(paving, charts)
    positions, uvs, indices, lookup = [], [], [], {}
    used_charts = 0
    for ci, (chart, region) in enumerate(zip(charts, regions)):
        if region.is_empty:
            continue
        used_charts += 1
        for triangle in triangles(region):
            for tri in refine(triangle, maximum_edge):
                xyz = np.array([[x, y[0, 0], z] for x, z in tri], dtype=np.float32)
                cross = np.cross(xyz[1]-xyz[0], xyz[2]-xyz[0])
                if np.linalg.norm(cross) < 1e-8:
                    continue
                if cross[1] < 0:
                    xyz = xyz[::-1]
                face = []
                for vertex in xyz:
                    key = (ci, *map(float, vertex))
                    if key not in lookup:
                        lookup[key] = len(positions)
                        positions.append(vertex)
                        uvs.append(coordinates(chart, vertex[[0, 2]]))
                    face.append(lookup[key])
                indices.append(face)
                if len(indices) > triangle_budget:
                    raise ValueError("Paving UV refinement exceeds its budget; use smaller city chunks.")
    positions, uvs, indices = np.asarray(positions, dtype="<f4"), np.asarray(uvs, dtype="<f4"), np.asarray(indices, dtype="<u4")
    if not np.isfinite(uvs).all() or not len(indices):
        raise ValueError("Invalid paving UV output.")
    rebuilt = unary_union([Polygon(face[:, [0, 2]]) for face in positions[indices]])
    difference = float(paving.symmetric_difference(rebuilt).area)
    if difference > 0.01:
        raise ValueError("Paving shape changed during UV refinement.")
    node = next(n for n in gltf["nodes"] if n.get("name") == "sidewalk")
    mesh = gltf["meshes"][node["mesh"]]
    if len(mesh["primitives"]) != 1:
        raise ValueError("Expected the generator's single-material sidewalk batch.")
    material = mesh["primitives"][0]["material"]
    binary = bytearray()
    buffer_index = len(gltf["buffers"])

    def accessor(array, kind, component, target):
        while len(binary) % 4:
            binary.append(0)
        offset = len(binary)
        binary.extend(array.tobytes())
        gltf["bufferViews"].append(dict(buffer=buffer_index, byteOffset=offset, byteLength=array.nbytes, target=target))
        spec = dict(bufferView=len(gltf["bufferViews"])-1, componentType=component, count=len(array), type=kind)
        if kind in ("VEC2", "VEC3"):
            spec.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        gltf["accessors"].append(spec)
        return len(gltf["accessors"])-1

    pos = accessor(positions, "VEC3", 5126, 34962)
    normals = np.zeros_like(positions)
    normals[:, 1] = 1
    normal = accessor(normals, "VEC3", 5126, 34962)
    uv = accessor(uvs, "VEC2", 5126, 34962)
    idx = accessor(indices.reshape(-1), "SCALAR", 5125, 34963)
    mesh["primitives"] = [dict(attributes=dict(POSITION=pos, NORMAL=normal, TEXCOORD_0=uv), indices=idx, material=material)]
    gltf["buffers"].append(dict(byteLength=len(binary), uri="data:application/octet-stream;base64,"+base64.b64encode(binary).decode()))
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_json(destination, gltf)
    return dict(kind="OFFLINE_CURB_LOCAL_METRE_UVS", input_triangles=len(original), output_triangles=len(indices),
                charts=used_charts, maximum_edge_m=maximum_edge, paving_area_m2=float(paving.area),
                symmetric_difference_m2=difference, collision_changed=False,
                coordinates="u = road arc length in miter-continuous strips; v = lateral distance outwards from that road's curb",
                junctions="Different street/width charts use deterministic junction boundaries, not blended coordinate frames.",
                uv_witnesses=[dict(position=positions[i].tolist(), uv=uvs[i].tolist()) for i in range(min(8, len(positions)))])

"""Offline metre-scale, curb-local paving coordinates for generated street meshes.

The source is never overwritten. Curving streets use arc length, not one global
axis. Separate street/width charts meet at explicit junction chart boundaries.
"""
import math
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPoint, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from tools.city_finish import gltf_triangles
from tools.gltf_mesh import set_mesh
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
    normals = np.zeros_like(positions)
    normals[:, 1] = 1
    set_mesh(gltf, "sidewalk", positions, normals, indices, uvs=uvs)
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_json(destination, gltf)
    return dict(kind="OFFLINE_CURB_LOCAL_METRE_UVS", input_triangles=len(original), output_triangles=len(indices),
                charts=used_charts, maximum_edge_m=maximum_edge, paving_area_m2=float(paving.area),
                symmetric_difference_m2=difference, collision_changed=False,
                coordinates="u = road arc length in miter-continuous strips; v = lateral distance outwards from that road's curb",
                junctions="Different street/width charts use deterministic junction boundaries, not blended coordinate frames.",
                uv_witnesses=[dict(position=positions[i].tolist(), uv=uvs[i].tolist()) for i in range(min(8, len(positions)))])


def aligned_regions(paving, charts, junction_margin=4.0):
    """Road-following strips plus explicit, affine, shared junction aprons.

    Never interpolate unrelated UV frames inside one triangle. At a junction
    the dominant incident road owns the apron, split at its centreline so the
    curb-distance absolute value cannot fold a triangle into a fan.
    """
    endpoints = {}
    for index, chart in enumerate(charts):
        for end in (0, -1):
            point = chart["points"][end]
            endpoints.setdefault(tuple(np.round(point, 5)), []).append((index, end))
    occupied = Polygon()
    result = []
    extent = max(paving.bounds[2]-paving.bounds[0], paving.bounds[3]-paving.bounds[1])*4+100
    for point, incident in sorted(endpoints.items()):
        if len(incident) < 2:
            continue
        directions = [charts[i]["tangents"][end] for i, end in incident]
        if not any(abs(a @ b) < math.cos(math.radians(25)) for a in directions for b in directions):
            continue
        ci, end = min(incident, key=lambda pair: (-charts[pair[0]]["line"].length, pair[0], pair[1]))
        reference = charts[ci]
        tangent = reference["tangents"][end]
        normal = np.array([-tangent[1], tangent[0]])
        anchor = np.asarray(point)
        radius = max(charts[i]["half_width"] for i, _ in incident)+junction_margin
        square = Polygon([anchor+tangent*u+normal*v for u, v in
                          [(-radius, -radius), (radius, -radius), (radius, radius), (-radius, radius)]])
        patch = paving.intersection(square).difference(occupied)
        if patch.is_empty:
            continue
        occupied = occupied.union(patch)
        u0 = coordinates(reference, anchor)[0]
        for side in (-1, 1):
            half = Polygon([anchor-tangent*extent, anchor+tangent*extent,
                            anchor+tangent*extent+normal*extent*side,
                            anchor-tangent*extent+normal*extent*side])
            region = patch.intersection(half)
            if not region.is_empty:
                result.append(dict(area=region, kind="junction", anchor=anchor, tangent=tangent,
                                   normal=normal, side=side, u0=u0, half_width=reference["half_width"]))
    for chart, region in zip(charts, chart_regions(paving, charts)):
        core = region.difference(occupied)
        if not core.is_empty:
            result.append(dict(area=core, kind="strip", chart=chart))
    return result


def region_coordinates(region, point):
    if region["kind"] == "strip":
        return coordinates(region["chart"], point)
    delta = np.asarray(point)-region["anchor"]
    return (float(delta @ region["tangent"]+region["u0"]),
            float(delta @ region["normal"]*region["side"]-region["half_width"]))


def align_preserving_surface(source, destination, map_data, road_ids, junction_margin=4.0,
                             maximum_edge=1.5, triangle_budget=140000):
    """Rechart flat OR graded paving while preserving its exact piecewise surface.

    Source triangles are clipped in XZ and new heights/normals are barycentrically
    interpolated within the SAME source triangle. No flattening, terrain sampling,
    new footprint, collision or replacement of neighbouring street primitives.
    """
    from tools.city_elevation import accessor, load_scene, node_offsets
    from tools.river_layout import polygons
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise ValueError("Choose a new aligned paving asset; never overwrite a source.")
    if not .5 <= maximum_edge <= 3 or not 1 <= junction_margin <= 12 or not 100 <= triangle_budget <= 200000:
        raise ValueError("Invalid paving alignment budgets.")
    gltf, buffers = load_scene(source)
    selected = [(i, n) for i, n in enumerate(gltf["nodes"]) if n.get("name") == "sidewalk" and "mesh" in n]
    if len(selected) != 1:
        raise ValueError("Expected one named sidewalk batch.")
    ni, node = selected[0]
    primitive = gltf["meshes"][node["mesh"]]["primitives"]
    if len(primitive) != 1 or primitive[0].get("mode", 4) != 4:
        raise ValueError("Paving alignment requires a single triangle primitive.")
    primitive = primitive[0]
    if set(primitive["attributes"])-{"POSITION", "NORMAL", "TEXCOORD_0"}:
        raise ValueError("Preserve custom paving attributes with a reviewed adapter.")
    local = accessor(gltf, buffers, primitive["attributes"]["POSITION"]).astype(float)
    normals = accessor(gltf, buffers, primitive["attributes"]["NORMAL"]).astype(float)
    offset = node_offsets(gltf)[ni]
    vertices = local+offset
    indices = (accessor(gltf, buffers, primitive["indices"]).reshape(-1, 3) if "indices" in primitive
               else np.arange(len(local)).reshape(-1, 3))
    source_triangles = vertices[indices]
    shapes = [Polygon(tri[:, [0, 2]]) for tri in source_triangles]
    if any(not shape.is_valid and shape.area >= 1e-10 for shape in shapes):
        raise ValueError("Unsupported degenerate/vertical sidewalk triangle.")
    original_count = len(indices)
    keep = [i for i, shape in enumerate(shapes) if shape.is_valid and shape.area >= 1e-10]
    degenerate_count = original_count-len(keep)
    excluded = [i for i, shape in enumerate(shapes) if not shape.is_valid or shape.area < 1e-10]
    retained_indices = indices[excluded]
    if excluded and "TEXCOORD_0" not in primitive["attributes"]:
        raise ValueError("Degenerate/vertical sidewalk faces require existing UVs for preservation.")
    retained_uvs = (accessor(gltf, buffers, primitive["attributes"]["TEXCOORD_0"])
                    if excluded else None)
    indices = indices[keep]
    source_triangles = source_triangles[keep]
    shapes = [shapes[i] for i in keep]
    paving = unary_union(shapes)
    # Charting uses horizontal source geometry only. Elevations remain sourced
    # from the rendered sidewalk, not these projected road centre lines.
    horizontal = {"roads": [dict(r, centerline=[[p[0], .025, p[2]] for p in r["centerline"]])
                            for r in map_data["roads"]]}
    charts = road_charts(horizontal, road_ids)
    regions = aligned_regions(paving, charts, junction_margin)
    tree = STRtree([region["area"] for region in regions])
    positions, output_normals, uvs = [], [], []
    maximum_height_error = 0.0
    for source_index, (tri, shape) in enumerate(zip(source_triangles, shapes)):
        origin = tri[0, [0, 2]]
        basis = np.column_stack([tri[1, [0, 2]]-origin, tri[2, [0, 2]]-origin])
        inverse = np.linalg.inv(basis)
        source_normals = normals[indices[source_index]]
        for ri in sorted(tree.query(shape)):
            region = regions[ri]
            clipped = shape.intersection(region["area"])
            for poly in polygons(clipped):
                for face in triangles(poly):
                    for xz in refine(face, maximum_edge):
                        bary = (xz-origin) @ inverse.T
                        weights = np.column_stack([1-bary.sum(axis=1), bary])
                        xyz = np.column_stack([xz[:, 0], weights @ tri[:, 1], xz[:, 1]])
                        normal = weights @ source_normals
                        normal /= np.linalg.norm(normal, axis=1, keepdims=True)
                        if np.cross(xyz[1]-xyz[0], xyz[2]-xyz[0])[1] < 0:
                            xyz, normal = xyz[::-1], normal[::-1]
                        if np.linalg.norm(np.cross(xyz[1]-xyz[0], xyz[2]-xyz[0])) < 1e-9:
                            continue
                        positions.extend(xyz-offset)
                        output_normals.extend(normal)
                        uvs.extend(region_coordinates(region, p[[0, 2]]) for p in xyz)
                        if len(positions)//3 > triangle_budget:
                            raise ValueError("Paving alignment triangle budget exceeded; use smaller chunks.")
                        check = (xyz[:, [0, 2]]-origin) @ inverse.T
                        expected = np.column_stack([1-check.sum(axis=1), check]) @ tri[:, 1]
                        maximum_height_error = max(maximum_height_error, float(np.max(np.abs(xyz[:, 1]-expected))))
    if not positions:
        raise ValueError("No supported paving output.")
    positions = np.asarray(positions, dtype="<f4")
    rebuilt = unary_union([Polygon(t[:, [0, 2]]) for t in (positions+offset).reshape(-1, 3, 3)])
    difference = float(paving.symmetric_difference(rebuilt).area)
    if difference > .02 or maximum_height_error > 1e-5:
        raise ValueError(f"Paving shape/elevation changed during alignment: area={difference:.8f} m2, height={maximum_height_error:.8f} m.")
    # Keep vertical and numerically tiny source faces verbatim rather than
    # projecting/recharting or silently deleting them.
    if excluded:
        positions = np.concatenate([positions, local[retained_indices].reshape(-1, 3)]).astype("<f4")
        output_normals.extend(normals[retained_indices].reshape(-1, 3))
        uvs.extend(retained_uvs[retained_indices].reshape(-1, 2))
    if len(positions)//3 > triangle_budget:
        raise ValueError("Paving alignment triangle budget exceeded including preserved faces.")
    set_mesh(gltf, "sidewalk", positions, output_normals, np.arange(len(positions)), uvs)
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_json(destination, gltf)
    return dict(kind="SURFACE_PRESERVING_JUNCTION_PAVING_UVS_V2", input_triangles=original_count,
                preserved_degenerate_or_vertical_source_triangles=degenerate_count,
                output_triangles=len(positions)//3, charts=len(regions),
                junction_charts=sum(r["kind"] == "junction" for r in regions),
                maximum_edge_m=maximum_edge, paving_area_m2=float(paving.area),
                maximum_height_error_m=maximum_height_error, symmetric_difference_m2=difference,
                collision_changed=False, terrain_preserved=True,
                junctions="Affine dominant-road aprons; explicit region seams, no mixed-frame triangle interpolation.",
                uv_witnesses=[dict(position=positions[i].tolist(), uv=list(uvs[i])) for i in range(min(8, len(positions)))])

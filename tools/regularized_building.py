"""Clean, contiguous OSM-based architectural approximation; not a depth mesh.

Photo-guided artist parameters, no photograph textures/inference/network.
Exports an isolated private preview, never the active driving scene.
"""
import argparse
import base64
from collections import Counter, defaultdict
import math
from pathlib import Path
import shutil

import numpy as np
import shapely
from shapely.geometry import Polygon

from tools.facade_depth_trial import sha256
from tools.map_layout import signed_area
from tools.reconstruct import ROOT, read_json, write_json


def validate_config(cfg):
    for key in ("bay_spacing_m", "ground_floor_height_m", "frame_bevel_m", "frame_width_m",
                "frame_outset_m", "window_inset_m", "pilaster_width_m", "pilaster_outset_m",
                "cornice_outset_m", "smooth_angle_degrees"):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError("Invalid regularization parameter: "+key)
    if (not 2 <= cfg["bay_spacing_m"] <= 8 or
            not 0.04 <= cfg["frame_bevel_m"] < cfg["frame_width_m"] <= 0.25 or
            max(cfg["frame_outset_m"], cfg["window_inset_m"], cfg["pilaster_outset_m"],
                cfg["cornice_outset_m"]) > 0.2 or not 0.2 <= cfg["pilaster_width_m"] <= 0.5 or
            not 1 <= cfg["smooth_angle_degrees"] <= 45):
        raise ValueError("Parameters exceed the bounded clean-architecture profile.")
    for key, upper in (("max_bays_per_edge", 12), ("triangle_budget", 60000)):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= upper:
            raise ValueError("Invalid geometry budget: "+key)
    if set(cfg.get("palette", {})) != {"wall", "trim", "plinth", "window", "door", "sign", "roof"}:
        raise ValueError("The seven bounded architectural materials are required.")
    for color in cfg["palette"].values():
        values = np.asarray(color, dtype=float)
        if values.shape != (3,) or not np.isfinite(values).all() or (values < 0).any() or (values > 1).any():
            raise ValueError("Material colors must be finite RGB values in [0,1].")
    if cfg.get("profile_mode") not in (None, "storey"):
        raise ValueError("Unknown architectural profile mode.")
    if cfg.get("frontage_layout") not in (None, "retail", "gallery", "lobby"):
        raise ValueError("Unknown frontage layout.")
    if cfg.get("facade_program") not in (None, "civic", "parking"):
        raise ValueError("Unknown facade program.")
    if cfg.get("facade_program") and cfg.get("profile_mode") != "storey":
        raise ValueError("Facade programs require the storey profile.")
    for name, low, high in (("upper_window_pair_gap_m", 0.12, 0.5),
                            ("parapet_height_m", 0.3, 1.2), ("parapet_thickness_m", 0.12, 0.25)):
        if name in cfg:
            value = cfg[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError("Invalid architectural identity parameter: "+name)
    if ("parapet_height_m" in cfg) != ("parapet_thickness_m" in cfg):
        raise ValueError("Parapet height and thickness are required together.")
    if "upper_window_columns" in cfg:
        value = cfg["upper_window_columns"]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 3:
            raise ValueError("Upper window columns must be an integer from 1 to 3.")
        if "upper_window_pair_gap_m" in cfg:
            raise ValueError("Choose window columns or paired windows, not both.")
    if "upper_window_column_gap_m" in cfg:
        value = cfg["upper_window_column_gap_m"]
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                not math.isfinite(value) or not 0.12 <= value <= 0.5 or
                cfg.get("upper_window_columns", 1) < 2):
            raise ValueError("Window column gap requires multiple columns and 0.12–0.5 m.")
    if "storey_band_interval" in cfg:
        value = cfg["storey_band_interval"]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 6 or cfg.get("profile_mode") != "storey":
            raise ValueError("Invalid storey band interval.")
    if "storey_band_height_m" in cfg:
        value = cfg["storey_band_height_m"]
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or
                not 0.24 <= value <= 0.5 or "storey_band_interval" not in cfg):
            raise ValueError("Invalid storey band height.")
    for name in ("pilasters", "sign_bands"):
        if name in cfg and not isinstance(cfg[name], bool):
            raise ValueError("Expected boolean style setting: " + name)
    for name in ("window_width_ratio", "window_height_ratio"):
        if name in cfg and (isinstance(cfg[name], bool) or not isinstance(cfg[name], (int, float)) or
                            not 0.3 <= cfg[name] <= 0.85):
            raise ValueError("Window ratios exceed the bounded style profile.")
    if "max_window_width_m" in cfg:
        value = cfg["max_window_width_m"]
        maximum = 8 if cfg.get("facade_program") == "parking" else 4
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= maximum:
            raise ValueError("Window width exceeds the bounded style profile.")


def offset_ring(ring, distance):
    edges = np.roll(ring, -1, axis=0)-ring
    normals = np.column_stack((edges[:, 1], -edges[:, 0]))/np.linalg.norm(edges, axis=1)[:, None]
    previous = np.roll(normals, 1, axis=0)
    denominator = 1+(previous*normals).sum(axis=1)
    if (denominator < 0.1).any():
        raise ValueError("Footprint has an excessively sharp miter.")
    return ring+distance*(previous+normals)/denominator[:, None]


def feature_rect(u, y, width, height, kind):
    return dict(left=u-width/2, right=u+width/2, bottom=y-height/2, top=y+height/2, kind=kind)


def rect_depth(feature, u, y, cfg):
    clear = min(u-feature["left"], feature["right"]-u, y-feature["bottom"], feature["top"]-y)
    if clear <= 0:
        return 0.0
    if feature["kind"] in ("sign", "trim"):
        depth = 0.055 if feature["kind"] == "sign" else cfg["pilaster_outset_m"]
        return depth*min(1, clear/cfg["frame_bevel_m"])
    if clear <= cfg["frame_bevel_m"]:
        return cfg["frame_outset_m"]*clear/cfg["frame_bevel_m"]
    if clear < cfg["frame_width_m"]:
        t = (clear-cfg["frame_bevel_m"])/(cfg["frame_width_m"]-cfg["frame_bevel_m"])
        return cfg["frame_outset_m"]*(1-t)-cfg["window_inset_m"]*t
    return -cfg["window_inset_m"]


def wall_features(length, height, levels, front, cfg):
    if length < 4:
        return [], [], []
    bays = min(cfg["max_bays_per_edge"], max(1, round(length/cfg["bay_spacing_m"])))
    pitch = length/bays
    ground = min(cfg["ground_floor_height_m"], height*0.4)
    features = []
    program = cfg.get("facade_program")
    if program == "civic" and front:
        # A centred portal independent of odd/even bay count. Flanking
        # windows are omitted only when they would touch the portal surround.
        width = min(2.8, length*0.28)
        top = min(3.1, ground-0.6)
        features.append(feature_rect(length/2, (0.12+top)/2, width, top-0.12, "door"))
        for x in (length/2-width/2-0.28, length/2+width/2+0.28):
            features.append(feature_rect(x, (0.12+top+0.3)/2, 0.32, top+0.18, "trim"))
        features.append(feature_rect(length/2, top+0.27, width+0.88, 0.3, "trim"))
        features.append(feature_rect(length/2, top/2, 0.07, top-0.3, "trim"))
        features.append(feature_rect(length/2, top-0.45, width-0.3, 0.065, "trim"))
        for x in (length/2-0.16, length/2+0.16):
            features.append(feature_rect(x, 1.12, 0.045, 0.34, "trim"))
    for bay in range(bays):
        u = (bay+0.5)*pitch
        door = front and bay == bays//2
        bottom = 0.35 if door else 0.8
        top = min(2.7, ground-0.9)
        width = pitch*(0.42 if door else 0.62)
        if front and cfg.get("frontage_layout"):
            bottom = 0.12 if door else (0.48 if cfg["frontage_layout"] == "gallery" else 0.32)
            top = min(2.95, ground-0.8)
            width = min(2.0, pitch*0.55) if door else pitch*0.78
        if program == "parking":
            bottom = 0.12 if door else 1.0
            top = ground-(0.85 if door else 0.65)
            width = min(5.2, pitch*0.74) if door else pitch*0.85
        if program == "civic":
            bottom, top, width = 0.85, min(3.0, ground-0.7), min(2.2, pitch*0.4)
        if not (program == "civic" and front and abs(u-length/2) < width/2+min(2.8, length*0.28)/2+0.5):
            features.append(feature_rect(u, (bottom+top)/2, width,
                                         top-bottom, "door" if door and program != "civic" else "window"))
        if program == "parking" and door:
            # Original geometric P marker over the visual-only vehicle portal.
            y = ground-0.36
            features.append(feature_rect(u, y, 0.94, 0.43, "sign"))
            for x, cy, w, h in ((u-0.13, y, 0.055, 0.3), (u, y+0.12, 0.3, 0.055),
                                (u, y, 0.3, 0.055), (u+0.12, y+0.06, 0.055, 0.17)):
                features.append(feature_rect(x, cy, w, h, "trim"))
        if front and cfg.get("sign_bands", True) and program is None:
            features.append(feature_rect(u, ground-0.75, pitch*0.72, 0.44, "sign"))
        upper = (height-0.55-ground)/max(1, levels-1)
        for floor in range(levels-1):
            width = min(cfg.get("max_window_width_m", 1.95), pitch*cfg.get("window_width_ratio", 0.55))
            centers = [u]
            if "upper_window_pair_gap_m" in cfg:
                gap = cfg["upper_window_pair_gap_m"]
                width = (width-gap)/2
                if width < 2*cfg["frame_width_m"]+0.2:
                    raise ValueError("Paired upper windows are too narrow for the selected frame.")
                centers = [u-(width+gap)/2, u+(width+gap)/2]
            elif cfg.get("upper_window_columns", 1) > 1:
                columns = cfg["upper_window_columns"]
                gap = cfg.get("upper_window_column_gap_m", 0.16)
                width = (width-(columns-1)*gap)/columns
                if width < 2*cfg["frame_width_m"]+0.2:
                    raise ValueError("Upper window columns are too narrow for the selected frame.")
                centers = [u+(column-(columns-1)/2)*(width+gap) for column in range(columns)]
            for center in centers:
                features.append(feature_rect(center, ground+(floor+0.5)*upper,
                                             width, upper*cfg.get("window_height_ratio", 0.62), "window"))
    pilasters = [pitch*i for i in range(1, bays)] if cfg.get("pilasters", True) else []
    cuts = [0.0, length, min(0.24, length/4), max(length-0.24, length*0.75)]
    for feature in features:
        for edge, sign in ((feature["left"], 1), (feature["right"], -1)):
            cuts.extend(edge+sign*d for d in (0, cfg["frame_bevel_m"], cfg["frame_width_m"]))
    for center in pilasters:
        cuts.extend([center-cfg["pilaster_width_m"]/2, center-0.04,
                     center+0.04, center+cfg["pilaster_width_m"]/2])
    return features, pilasters, sorted({round(v, 7) for v in cuts})


def mesh_quality(vertices, triangles):
    if not np.isfinite(vertices).all():
        raise ValueError("Non-finite mesh vertices.")
    a, b, c = (vertices[triangles[:, i]] for i in range(3))
    areas = np.linalg.norm(np.cross(b-a, c-a), axis=1)/2
    if (areas <= 1e-9).any():
        raise ValueError("Degenerate mesh triangles.")
    faces = Counter(tuple(sorted(map(int, face))) for face in triangles)
    if max(faces.values()) != 1:
        raise ValueError("Duplicate mesh triangles.")
    edges, directions, adjacency = Counter(), Counter(), defaultdict(set)
    for face in triangles:
        for i in range(3):
            u, v = int(face[i]), int(face[(i+1)%3])
            key = tuple(sorted((u, v)))
            edges[key] += 1
            directions[key] += 1 if u < v else -1
            adjacency[u].add(v)
            adjacency[v].add(u)
    if any(count != 2 for count in edges.values()):
        raise ValueError("Open, T-junction or nonmanifold edges detected.")
    if any(value != 0 for value in directions.values()):
        raise ValueError("Inconsistent face winding detected.")
    remaining = set(range(len(vertices)))
    components = 0
    while remaining:
        components += 1
        pending = [remaining.pop()]
        while pending:
            point = pending.pop()
            neighbors = adjacency[point] & remaining
            remaining.difference_update(neighbors)
            pending.extend(neighbors)
    volume = float(np.sum(a*np.cross(b, c))/6)
    if components != 1 or volume <= 0:
        raise ValueError("Expected one outward-oriented connected solid.")
    return dict(vertices=len(vertices), triangles=len(triangles), connected_components=components,
                boundary_edges=0, nonmanifold_edges=0, inconsistent_edge_directions=0,
                duplicate_triangles=0, degenerate_triangles=0,
                euler_characteristic=len(vertices)-len(edges)+len(triangles),
                signed_volume_m3=volume, minimum_triangle_area_m2=float(areas.min()),
                topology_note="Welded geometric positions; intentional normal/material splits in glTF.",
                thin_triangles_note="Narrow trim/bevel strips are intentional; no aspect-ratio claim.")


def build(building, cfg):
    validate_config(cfg)
    footprint = np.asarray(building["footprint"], dtype=float)
    if footprint.ndim != 2 or footprint.shape[1] != 3 or not np.isfinite(footprint).all():
        raise ValueError("Invalid footprint.")
    if not np.allclose(footprint[:, 1], 0):
        raise ValueError("Only flat-ground footprint previews are supported.")
    ring = footprint[:, [0, 2]]
    if len(ring) < 3 or np.linalg.norm(np.roll(ring, -1, axis=0)-ring, axis=1).min() < 0.1:
        raise ValueError("Repeated or near-zero footprint edges are unsupported.")
    polygon = Polygon(ring)
    if not polygon.is_valid or polygon.area < 10 or len(ring) > 40 or signed_area(ring.tolist()) <= 0:
        raise ValueError("A simple, CCW, hole-free OSM footprint is required.")
    if polygon.minimum_clearance < 2*cfg["cornice_outset_m"]+0.1:
        raise ValueError("Footprint clearance is too small for the decorative outsets.")
    height = float(building["height_m"])
    levels = int(building.get("properties", {}).get("building:levels", 4))
    if not math.isfinite(height) or not 8 <= height <= 48 or not 2 <= levels <= 16:
        raise ValueError("This bounded shell supports 2–16 levels and 8–48 m height.")
    center = np.array(polygon.centroid.coords[0])
    ring = ring-center
    profile = np.asarray([[0, 0], [0.12, 0], [0.3, 0.09], [0.45, 0],
                          [3.45, 0], [3.55, cfg["cornice_outset_m"]],
                          [3.72, cfg["cornice_outset_m"]], [3.85, 0],
                          [11.5, 0], [11.65, cfg["cornice_outset_m"]],
                          [11.85, cfg["cornice_outset_m"]], [12, 0.04]], dtype=float)
    profile[:, 0] *= height/12
    if cfg.get("profile_mode") == "storey":
        ground = min(cfg["ground_floor_height_m"], height*0.4)
        profile = np.asarray([[0, 0], [0.12, 0], [0.3, 0.07], [0.45, 0],
                              [ground-0.4, 0], [ground-0.3, cfg["cornice_outset_m"]],
                              [ground-0.12, cfg["cornice_outset_m"]], [ground, 0],
                              [height-0.5, 0], [height-0.35, cfg["cornice_outset_m"]],
                               [height-0.15, cfg["cornice_outset_m"]], [height, 0.04]])
    band_ranges = []
    if "storey_band_interval" in cfg:
        upper = (height-0.55-ground)/max(1, levels-1)
        extra = []
        for floor in range(cfg["storey_band_interval"], levels-1, cfg["storey_band_interval"]):
            y = ground+floor*upper
            # Keep the shallow belt in the solid inter-storey wall, not glass.
            half = cfg.get("storey_band_height_m", 0.32)/2
            band_ranges.append((y-half*0.6875, y+half*0.6875))
            extra.extend([[y-half, 0], [y-half/2, cfg["cornice_outset_m"]*0.65],
                          [y+half/2, cfg["cornice_outset_m"]*0.65], [y+half, 0]])
        profile = np.asarray(sorted([*profile.tolist(), *extra], key=lambda p: p[0]))
    edges = np.roll(ring, -1, axis=0)-ring
    lengths = np.linalg.norm(edges, axis=1)
    normals = np.column_stack((edges[:, 1], -edges[:, 0]))/lengths[:, None]
    front = int(np.argmin(normals[:, 1]))  # Most north-facing edge, not image/map registration.
    if "front_edge" in cfg:
        front = cfg["front_edge"]
        if isinstance(front, bool) or not isinstance(front, int) or not 0 <= front < len(ring):
            raise ValueError("front_edge must select an existing footprint edge.")
    fronts = cfg.get("front_edges", [front])
    if (not isinstance(fronts, list) or not fronts or
            any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(ring) for i in fronts) or
            len(set(fronts)) != len(fronts)):
        raise ValueError("front_edges must select unique existing footprint edges.")
    walls = [wall_features(length, height, levels, i in fronts, cfg) for i, length in enumerate(lengths)]
    ys = list(profile[:, 0])
    for features, _, _ in walls:
        for feature in features:
            for edge, sign in ((feature["bottom"], 1), (feature["top"], -1)):
                ys.extend(edge+sign*d for d in (0, cfg["frame_bevel_m"], cfg["frame_width_m"]))
    ys = sorted({round(float(y), 7) for y in ys if 0 <= y <= height})
    rings = [offset_ring(ring, np.interp(y, profile[:, 0], profile[:, 1])) for y in ys]
    if any(not Polygon(value).is_valid for value in rings):
        raise ValueError("Decorative cross-section self-intersects.")
    vertices, triangles, materials, index = [], [], [], {}

    def vertex(point):
        key = tuple(round(float(v), 7) for v in point)
        if key not in index:
            index[key] = len(vertices)
            vertices.append(list(key))
        return index[key]

    def triangle(a, b, c, material):
        triangles.append([a, b, c])
        materials.append(material)

    top_boundary, bottom_boundary, top_parameters = [], [], []
    for side, (features, pilasters, _) in enumerate(walls):
        grid, row_cuts = [], []
        for row, y in enumerate(ys):
            cuts = [0.0, float(lengths[side])]
            if features:
                cuts.extend([0.24, float(lengths[side])-0.24])
            for pilaster in pilasters:
                cuts.extend([pilaster-cfg["pilaster_width_m"]/2, pilaster-0.04,
                             pilaster+0.04, pilaster+cfg["pilaster_width_m"]/2])
            # Only subdivide for details touching this height. A monotone
            # zipper stitches adjacent rows without hanging vertices/T-junctions.
            for feature in features:
                if feature["bottom"]-1e-6 <= y <= feature["top"]+1e-6:
                    for edge, sign in ((feature["left"], 1), (feature["right"], -1)):
                        cuts.extend(edge+sign*d for d in (0, cfg["frame_bevel_m"], cfg["frame_width_m"]))
            cuts = [0.0]+sorted({round(u, 7) for u in cuts if 1e-6 < u < lengths[side]-1e-6})+[float(lengths[side])]
            points = []
            fade = min(1, max(0, (y-0.3)/0.15), max(0, (height-0.4-y)/0.2))
            for u in cuts:
                t = min(1, u/lengths[side])
                p = (1-t)*rings[row][side]+t*rings[row][(side+1)%len(ring)]
                relief = sum(rect_depth(feature, u, y, cfg) for feature in features)
                for pilaster in pilasters:
                    clear = cfg["pilaster_width_m"]/2-abs(u-pilaster)
                    relief += cfg["pilaster_outset_m"]*min(1, max(0, clear/0.1))*fade
                p = p+normals[side]*relief
                points.append(vertex([p[0], y, p[1]]))
            grid.append(points)
            row_cuts.append(cuts)
        bottom_boundary.extend(grid[0][:-1])
        top_boundary.extend(grid[-1][:-1])
        top_parameters.extend((side, u) for u in row_cuts[-1][:-1])
        for row in range(len(ys)-1):
            lower, upper = grid[row], grid[row+1]
            lo_cuts, hi_cuts = row_cuts[row], row_cuts[row+1]
            i, j = 0, 0
            while i < len(lower)-1 or j < len(upper)-1:
                if j == len(upper)-1 or (i < len(lower)-1 and lo_cuts[i+1] <= hi_cuts[j+1]):
                    face = [lower[i], upper[j], lower[i+1]]
                    u = (lo_cuts[i]+hi_cuts[j]+lo_cuts[i+1])/3
                    y = (2*ys[row]+ys[row+1])/3
                    i += 1
                else:
                    face = [lower[i], upper[j], upper[j+1]]
                    u = (lo_cuts[i]+hi_cuts[j]+hi_cuts[j+1])/3
                    y = (ys[row]+2*ys[row+1])/3
                    j += 1
                material = "wall"
                if y < height*0.0375:
                    material = "plinth"
                elif ((y > height-0.5 or ground-0.4 <= y <= ground)
                      if cfg.get("profile_mode") == "storey"
                      else (y > height*0.958 or height*0.29 <= y <= height*0.32)):
                    material = "trim"
                elif u < 0.24 or lengths[side]-u < 0.24 or any(abs(u-p) < cfg["pilaster_width_m"]/2 for p in pilasters):
                    material = "trim"
                elif any(low <= y <= high for low, high in band_ranges):
                    material = "trim"
                for feature in features:
                    clear = min(u-feature["left"], feature["right"]-u, y-feature["bottom"], feature["top"]-y)
                    if clear > 0:
                        material = feature["kind"] if feature["kind"] == "sign" or clear >= cfg["frame_width_m"] else "trim"
                triangle(*face, material)
    if "parapet_height_m" in cfg:
        # A recessed roof, not an extra box above the source height. The raised
        # rim, inner return and roof are part of the same closed shell.
        thickness = cfg["parapet_thickness_m"]
        inner_ring = offset_ring(ring, -thickness)
        inner_polygon = Polygon(inner_ring)
        if (not inner_polygon.is_valid or not Polygon(ring).contains(inner_polygon) or
                len(inner_ring) != len(ring)):
            raise ValueError("Footprint cannot support a regular inset parapet.")
        inner_top, inner_roof = [], []
        roof_y = height-cfg["parapet_height_m"]
        for side, u in top_parameters:
            t = u/lengths[side]
            p = (1-t)*inner_ring[side]+t*inner_ring[(side+1) % len(ring)]
            inner_top.append(vertex([p[0], height, p[1]]))
            inner_roof.append(vertex([p[0], roof_y, p[1]]))
        if len(inner_top) != len(top_boundary):
            raise ValueError("Parapet boundary does not match shell.")
        for i in range(len(top_boundary)):
            j = (i+1) % len(top_boundary)
            triangle(top_boundary[i], inner_top[i], top_boundary[j], "trim")
            triangle(top_boundary[j], inner_top[i], inner_top[j], "trim")
            triangle(inner_top[i], inner_roof[i], inner_top[j], "roof")
            triangle(inner_top[j], inner_roof[i], inner_roof[j], "roof")
        top_boundary = inner_roof
    # Constrained triangulation retains subdivided boundary segments: no hidden
    # long roof edge crossing several wall vertices (a geometric T-junction).
    for boundary, upward, material in ((bottom_boundary, False, "plinth"), (top_boundary, True, "roof")):
        polygon = Polygon([[vertices[i][0], vertices[i][2]] for i in boundary])
        lookup = {(round(vertices[i][0], 7), round(vertices[i][2], 7)): i for i in boundary}
        for tri in shapely.constrained_delaunay_triangles(polygon).geoms:
            coordinates = list(tri.exterior.coords)[:3]
            ids = [lookup[(round(x, 7), round(z, 7))] for x, z in coordinates]
            a, b, c = (np.array(vertices[i]) for i in ids)
            if (np.cross(b-a, c-a)[1] > 0) != upward:
                ids.reverse()
            triangle(*ids, material)
    vertices, triangles = np.asarray(vertices), np.asarray(triangles, dtype=np.int32)
    # Check the actual float32 positions used by the renderer, not only doubles.
    quality = mesh_quality(vertices.astype(np.float32).astype(float), triangles)
    if quality["triangles"] > cfg["triangle_budget"]:
        raise ValueError(f"Architectural detail ({len(triangles)} triangles) exceeds the triangle budget.")
    return vertices, triangles, materials, dict(
        quality=quality, source_center_xz=center.tolist(), height_m=height, levels=levels,
        base_footprint_local=ring.tolist(), front_edge=front,
        front_edges=fronts,
        parapet_height_m=cfg.get("parapet_height_m", 0),
        storey_band_count=len(band_ranges),
        facade_program=cfg.get("facade_program"),
        feature_count=sum(len(wall[0]) for wall in walls),
        facade_bays=[sum(f["kind"] in ("door", "window") and
                         f["top"] < min(cfg["ground_floor_height_m"], height*0.4)
                         for f in wall[0]) for wall in walls],
        bounds_min=vertices.min(axis=0).tolist(), bounds_max=vertices.max(axis=0).tolist())


def export(vertices, triangles, material_names, cfg, output):
    write_json(output, gltf_document(vertices, triangles, material_names, cfg))


def gltf_document(vertices, triangles, material_names, cfg):
    binary, views, accessors = bytearray(), [], []

    def accessor(values, kind, component, target):
        values = np.ascontiguousarray(values)
        binary.extend(b"\0"*((-len(binary))%4))
        views.append(dict(buffer=0, byteOffset=len(binary), byteLength=values.nbytes, target=target))
        binary.extend(values.tobytes())
        entry = dict(bufferView=len(views)-1, componentType=component, count=len(values), type=kind)
        if kind == "VEC3":
            entry.update(min=values.min(axis=0).tolist(), max=values.max(axis=0).tolist())
        accessors.append(entry)
        return len(accessors)-1

    cross = np.cross(vertices[triangles[:, 1]]-vertices[triangles[:, 0]],
                     vertices[triangles[:, 2]]-vertices[triangles[:, 0]])
    normals = cross/np.linalg.norm(cross, axis=1)[:, None]
    incident = defaultdict(list)
    for i, face in enumerate(triangles):
        for v in face:
            incident[int(v)].append(i)
    cosine = math.cos(math.radians(cfg["smooth_angle_degrees"]))
    primitives, palette = [], []
    for name, color in cfg["palette"].items():
        selected = [i for i, material in enumerate(material_names) if material == name]
        if not selected:
            continue
        points, shading, indices, shared = [], [], [], {}
        for face_id in selected:
            for v in triangles[face_id]:
                candidates = incident[int(v)]
                accepted = [i for i in candidates if normals[i] @ normals[face_id] >= cosine]
                normal = cross[accepted].sum(axis=0)
                normal /= np.linalg.norm(normal)
                key = (int(v), *np.round(normal, 6))
                if key not in shared:
                    shared[key] = len(points)
                    points.append(vertices[v])
                    shading.append(normal)
                indices.append(shared[key])
        pos = accessor(np.asarray(points, dtype="<f4"), "VEC3", 5126, 34962)
        norm = accessor(np.asarray(shading, dtype="<f4"), "VEC3", 5126, 34962)
        idx = accessor(np.asarray(indices, dtype="<u4"), "SCALAR", 5125, 34963)
        linear = np.where(np.array(color) <= 0.04045, np.array(color)/12.92, ((np.array(color)+0.055)/1.055)**2.4)
        primitives.append(dict(attributes=dict(POSITION=pos, NORMAL=norm), indices=idx, material=len(palette)))
        palette.append(dict(name=name, doubleSided=False, pbrMetallicRoughness=dict(
            baseColorFactor=[*linear.tolist(), 1], metallicFactor=0, roughnessFactor=0.88)))
    return dict(asset=dict(version="2.0", generator="Open Corners regularized architectural approximation"),
        scene=0, scenes=[dict(nodes=[0])], nodes=[dict(name="RegularizedBuilding", mesh=0)],
        meshes=[dict(name="ContiguousArchitecturalShell", primitives=primitives)],
        materials=palette, accessors=accessors, bufferViews=views,
        buffers=[dict(byteLength=len(binary), uri="data:application/octet-stream;base64,"+base64.b64encode(binary).decode())])


def run(map_path, config_path, output, acknowledge=False, building_id=None):
    if not acknowledge:
        raise ValueError("--allow-private-preview is required; no game-integration approval implied.")
    map_data, cfg = read_json(map_path), read_json(config_path)
    if building_id is not None:
        cfg["building_id"] = building_id
    if map_data.get("provenance", {}).get("kind") != "OSM_MAP_BLOCKOUT":
        raise ValueError("Expected the real OSM blockout, not a reconstruction/fixture.")
    building = next((b for b in map_data["buildings"] if b["id"] == cfg["building_id"]), None)
    if building is None:
        raise ValueError("Selected OSM building is absent.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty output folder.")
    vertices, triangles, materials, result = build(building, cfg)
    output.mkdir(parents=True, exist_ok=True)
    export(vertices, triangles, materials, cfg, output / "building.gltf")
    write_json(output / "mesh_geometry.json", dict(vertices=vertices.tolist(), triangles=triangles.tolist(),
                                                  material_names=materials))
    report = dict(kind="OSM_BASED_PHOTO_GUIDED_REGULARIZED_APPROXIMATION_NOT_AI_RECONSTRUCTION",
                  processing_scope="User-authorized isolated private architectural preview",
                  building_id=building["id"], name=building["properties"].get("name"),
                  map_sha256=sha256(map_path), profile_sha256=sha256(config_path),
                  geometry_sha256=sha256(output / "mesh_geometry.json"), gltf_sha256=sha256(output / "building.gltf"),
                  network_used=False, inference_ran=False, depth_mesh_used=False, photo_textures_used=False,
                  active_map_modified=False, permission_to_integrate_with_map=False, redistribution_approved=False,
                  source_url="https://www.openstreetmap.org/way/"+building["id"].split("/")[-1],
                  osm_license="ODbL-1.0", osm_attribution="© OpenStreetMap contributors",
                  osm_license_url="https://www.openstreetmap.org/copyright",
                  observed_style="Manual local photo review: warm wall panels, light pilasters, dark framed openings, sign band.",
                  inferred=["upper-floor window arrangement", "unseen sides", "cornice/roof",
                            "opening positions/dimensions", "front-edge assignment", "artist-chosen palette"],
                  height_source=building["height_source"],
                  imagery_review=dict(contributor="marker_geo", source_capture_date="2022-03-30",
                      source_image_ids=["3081905175359222", "358568366193854"],
                      license_basis="Ordinary-user CC BY-SA 4.0 default in Mapillary Terms 3(b), with exceptions/third-party caveats.",
                      terms_url="https://www.mapillary.com/terms", private_review_only=True),
                  config=cfg, **result)
    write_json(output / "building_preview.json", report)
    shutil.copyfile(ROOT / "tools/building_preview.gd", output / "preview.gd")
    (output / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/name="Regularized building — private preview"\n'
        '[display]\nwindow/size/viewport_width=1280\nwindow/size/viewport_height=800\n'
        '[rendering]\nrenderer/rendering_method="gl_compatibility"\n', encoding="utf-8")
    (output / "ATTRIBUTION.md").write_text(
        "# Private architectural approximation\n\n© OpenStreetMap contributors, ODbL-1.0.\n"
        "https://www.openstreetmap.org/copyright\n"+report["source_url"]+
        "\n\nManual style reference: marker_geo via Mapillary, CC BY-SA 4.0 ordinary-user default;\n"
        "source exceptions and third-party rights not independently cleared.\n"
        "https://creativecommons.org/licenses/by-sa/4.0/\nhttps://www.mapillary.com/terms\n"
        "https://www.mapillary.com/app/?pKey=3081905175359222\n"
        "https://www.mapillary.com/app/?pKey=358568366193854\n"
        "No source pixels/textures, exact logos or AI depth mesh included.\n"
        "Geometry is an approximate artist-authored interpretation; unseen details are inferred.\n"
        "Private review only; no blanket distribution or game-integration approval.\n", encoding="utf-8")
    return report


def main():
    from tools.city_package import selected_asset
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=Path, help="Map JSON; defaults to the locally selected city")
    parser.add_argument("--profile", type=Path, default=ROOT / "config/regularized_building.json")
    parser.add_argument("--building-id", help="Override the profile's building selector for this city")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-preview", action="store_true")
    args = parser.parse_args()
    try:
        report = run(args.map or selected_asset("map"), args.profile, args.output, args.allow_private_preview, args.building_id)
        print(f"Clean private building preview: {report['quality']['triangles']} triangles, "
              f"{report['quality']['connected_components']} closed component; active map unchanged.")
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

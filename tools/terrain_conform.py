"""Shared constrained DEM displacement for inherited maps and expansion.

Water/bridge profiles remain inferred and unchanged. Buildings get level support
patches rather than bending reviewed architecture. This is not surveyed grading.
"""
import copy
import math

import numpy as np
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from tools.terrain_elevation import SupportGrid


CONSTRAINED_CAPABILITY = "inherited_constrained_dem_v1"
CONFORMANCE_METHOD = "protected_support_patches_v1"


def water_support_areas(data, spacing):
    """Horizontal areas pinned during inherited water and bridge conformance."""
    water = data.get("water")
    if not water:
        return
    area = unary_union([Polygon([p[::2] for p in tri]) for tri in water["triangles"]])
    margin = data.get("bridge_assumptions", {}).get("approach_length_m", 0)+spacing*2
    yield area.buffer(margin)
    for road in data["roads"]:
        if road.get("is_bridge"):
            yield LineString([p[::2] for p in road["centerline"]]).buffer(margin+road["width_m"])


def support_field(data, elevation, building_bounds=(), previous=None):
    if previous and previous["spacing_m"] != elevation["spacing_m"]:
        from tools.terrain_surface import resample_for_inheritance
        elevation = resample_for_inheritance(elevation, previous["spacing_m"])
    grid = SupportGrid(elevation)
    values = grid.heights.copy()-elevation["vertical_origin_m"]
    nz, nx = values.shape
    parent = {}
    groups = []

    def root(i):
        parent.setdefault(i, i)
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def pin(shape, water=False):
        indices = set()
        lo, top, hi, bottom = shape.bounds
        for iz in range(max(0, math.floor((top-grid.z0)/grid.spacing)-1),
                        min(nz-1, math.ceil((bottom-grid.z0)/grid.spacing)+1)):
            for ix in range(max(0, math.floor((lo-grid.x0)/grid.spacing)-1),
                            min(nx-1, math.ceil((hi-grid.x0)/grid.spacing)+1)):
                x, z = grid.x0+ix*grid.spacing, grid.z0+iz*grid.spacing
                if shape.intersects(box(x, z, x+grid.spacing, z+grid.spacing)):
                    indices.update((iz*nx+ix, iz*nx+ix+1, (iz+1)*nx+ix, (iz+1)*nx+ix+1))
        if not indices:
            raise ValueError("Protected feature outside elevation coverage")
        first = min(indices)
        for i in sorted(indices):
            a, b = root(first), root(i)
            parent[max(a, b)] = min(a, b)
        groups.append((indices, water))

    for building in sorted(data["buildings"], key=lambda b: b["id"]):
        pin(Polygon([(p[0], p[2]) for p in building["footprint"]]).envelope.buffer(2))
    for bounds in building_bounds:
        pin(box(*bounds).buffer(1))
    # Keep inherited water, banks, bridge decks and approaches together.
    for area in water_support_areas(data, grid.spacing):
        pin(area, True)
    members, water_groups = {}, set()
    for indices, is_water in groups:
        key = root(min(indices))
        members.setdefault(key, set()).update(indices)
        if is_water:
            water_groups.add(key)
    locked = np.zeros_like(values, dtype=bool)
    flat = values.reshape(-1)
    for key, indices in members.items():
        target = 0 if key in water_groups else float(np.median(flat[sorted(indices)]))
        for i in indices:
            flat[i] = target
            locked.flat[i] = True
    if previous:
        old = SupportGrid(previous)
        if old.data["origin_lon_lat"] != elevation["origin_lon_lat"] or old.spacing != grid.spacing:
            raise ValueError("Expansion support origin/resolution changed; explicit migration required")
        if previous["vertical_origin_m"] != elevation["vertical_origin_m"]:
            raise ValueError("Expansion vertical reference changed")
        for iz in range(nz):
            for ix in range(nx):
                x, z = grid.x0+ix*grid.spacing, grid.z0+iz*grid.spacing
                if (old.x0 <= x <= old.x0+(old.heights.shape[1]-1)*old.spacing and
                        old.z0 <= z <= old.z0+(old.heights.shape[0]-1)*old.spacing):
                    inherited = old.height(x, z)
                    # New plateaus cannot alter an inherited support surface.
                    # Retain the old surface; rigid-feature/water checks reject
                    # incompatible newly introduced support constraints.
                    values[iz, ix] = inherited
                    locked[iz, ix] = True
    # Smooth transitions around fixed patches without erasing distant relief.
    for _ in range(12):
        padded = np.pad(values, 1, mode="edge")
        averaged = (padded[:-2, 1:-1]+padded[2:, 1:-1]+padded[1:-1, :-2]+padded[1:-1, 2:])/4
        values = np.where(locked, values, .5*values+.5*averaged)
    result = copy.deepcopy(elevation)
    result["heights_m"] = (values+elevation["vertical_origin_m"]).tolist()
    result["processing"] = {**result.get("processing", {}), "conformance": CONFORMANCE_METHOD,
                            "transition_iterations": 12, "locked_samples": int(locked.sum()),
                             "inherited_support": previous is not None}
    from tools.terrain_elevation import settings
    refinement = settings().get("surface_refinement", {})
    if refinement.get("enabled"):
        from tools.terrain_surface import protected_areas, refined_support
        additional = [box(*bounds) for bounds in building_bounds]
        result = refined_support(result, protected_areas(data, additional), refinement, previous)
    field = SupportGrid(result)
    for building in data["buildings"]:
        lifts = [field.height(p[0], p[2]) for p in building["footprint"]]
        if max(lifts)-min(lifts) > .001:
            raise ValueError("Expansion conflicts with rigid building support: "+building["id"])
    return result


def lift(point, field):
    x, y, z = point
    return [x, y+field.height(x, z), z]


def split_triangle(vertices, field, attributes=None):
    """Cut a source triangle at support-grid boundaries; interpolate attributes.

    Vertical faces use edge subdivision. All x/z geometry and source UVs remain
    barycentric interpolations, never a new road/building footprint.
    """
    positions = np.asarray(vertices, dtype=float)
    attrs = np.asarray(attributes if attributes is not None else np.empty((3, 0)), dtype=float)
    packed = np.column_stack([positions, attrs])
    determinant = np.linalg.det(np.column_stack([positions[:, 0], positions[:, 2], np.ones(3)]))
    if abs(determinant) < 1e-9:
        stack = [packed]
        while stack:
            tri = stack.pop()
            lengths = [np.linalg.norm((tri[(i+1) % 3]-tri[i])[[0, 2]]) for i in range(3)]
            edge = int(np.argmax(lengths))
            if lengths[edge] > field.spacing:
                a, b, c = tri[edge], tri[(edge+1) % 3], tri[(edge+2) % 3]
                mid = (a+b)/2
                stack.extend([np.array([a, mid, c]), np.array([mid, b, c])])
            else:
                yield tri
        return

    def clip(poly, axis, bound, positive):
        if not len(poly):
            return []
        result = []
        previous = poly[-1]
        prev_inside = (previous[axis]-bound)*positive >= -1e-8
        for current in poly:
            inside = (current[axis]-bound)*positive >= -1e-8
            if inside != prev_inside:
                ratio = (bound-previous[axis])/(current[axis]-previous[axis])
                result.append(previous+(current-previous)*ratio)
            if inside:
                result.append(current)
            previous, prev_inside = current, inside
        return result

    # Each cell has a fixed b--c diagonal; clip against it using a synthetic
    # attribute x+z so the same generic clipping preserves barycentric UVs.
    packed = np.column_stack([packed, positions[:, 0]+positions[:, 2]])
    lo, hi = positions[:, [0, 2]].min(axis=0), positions[:, [0, 2]].max(axis=0)
    for iz in range(math.floor((lo[1]-field.z0)/field.spacing),
                    math.floor((hi[1]-field.z0)/field.spacing)+1):
        for ix in range(math.floor((lo[0]-field.x0)/field.spacing),
                        math.floor((hi[0]-field.x0)/field.spacing)+1):
            x, z = field.x0+ix*field.spacing, field.z0+iz*field.spacing
            poly = packed
            for axis, boundary, sign in ((0, x, 1), (0, x+field.spacing, -1),
                                          (2, z, 1), (2, z+field.spacing, -1)):
                poly = clip(poly, axis, boundary, sign)
            if len(poly) < 3:
                continue
            for side in (-1, 1):
                half = clip(poly, packed.shape[1]-1, x+z+field.spacing, side)
                for i in range(1, len(half)-1):
                    tri = np.array([half[0][:-1], half[i][:-1], half[i+1][:-1]])
                    if np.linalg.norm(np.cross(tri[1, :3]-tri[0, :3], tri[2, :3]-tri[0, :3])) > 1e-8:
                        yield tri


def conform_faces(faces, field, *, tessellation_grid=None):
    result = []
    for face in faces:
        for tri in split_triangle(face, tessellation_grid if tessellation_grid is not None else field):
            lifted = [lift(p[:3], field) for p in tri]
            # A grid-edge sliver can survive double-precision clipping but
            # collapse when Godot/glTF reads its float32 positions.
            stored = np.asarray(lifted, dtype=np.float32)
            normal = np.cross(stored[1]-stored[0], stored[2]-stored[0])
            if np.linalg.norm(normal) >= 1e-9:
                result.append(lifted)
    return result


def conform_map(data, field, *, bridge_tessellation_grid=None):
    result = copy.deepcopy(data)
    for key in ("ground_collision_faces", "road_collision_faces", "bridge_collision_faces"):
        if key in result:
            result[key] = conform_faces(result[key], field, tessellation_grid=(
                bridge_tessellation_grid if key == "bridge_collision_faces" else None))
    for building in result["buildings"]:
        delta = field.height(building["footprint"][0][0], building["footprint"][0][2])
        building["footprint"] = [[x, y+delta, z] for x, y, z in building["footprint"]]
        building["support"] = dict(basis="rigid inherited footprint on inferred DEM support patch", lift_m=delta)
    for road in result["roads"]:
        road["centerline"] = [lift(p, field) for p in road["centerline"]]
        road["height_source"] = "DEM support displacement; inherited bridge/approach profile retained"
    for rail in result.get("bridge_rails", []):
        rail["vertices"] = [lift(p, field) for p in rail["vertices"]]
    if result.get("water"):
        shifts = [field.height(p[0], p[2]) for tri in result["water"]["triangles"] for p in tri]
        if any(abs(v) > .001 for v in shifts):
            raise ValueError("Water profile would change; explicit reconstruction required")
    result["spawn"] = lift(result["spawn"], field)
    result["overview"]["center"] = lift(result["overview"]["center"], field)
    for entry in result.get("traffic_controls", []):
        entry["position"] = lift(entry["position"], field)
    if result.get("reference_route"):
        result["reference_route"]["points"] = [lift(p, field) for p in result["reference_route"]["points"]]
        result["reference_route"]["verification_status"] = "terrain_candidate_requires_native_drive_check"
    heights = [p[1] for face in result.get("ground_collision_faces", []) for p in face]
    result["terrain_height_range"] = [min(heights), max(heights)]
    result["fall_reset_y"] = min(heights)-10
    result["georeference"]["vertical_origin_m"] = field.data["vertical_origin_m"]
    return result

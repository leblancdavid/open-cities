"""Height-aware double-width tree crowns, gentler trunk taper and visible roots.

Extends the existing natural kit. Crown/crown overlap is an explicit inferred
natural-clump capability, NOT permission to weaken ground/access clearances.
"""
import argparse
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box, shape
from shapely.ops import transform, unary_union

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_package import asset_path
from tools.city_scenery import projection
from tools.natural_bulk import root_geometry
from tools.natural_planting import projected_faces
from tools.natural_props import tapered_segment, values
from tools.reconstruct import read_json


def scale_policy(cfg):
    spec = cfg["tree_scale"]
    for key, lo, hi in (("canopy_width_multiplier", 2, 2.5), ("triangle_budget", 300000, 600000),
                       ("trunk_base_scale", .75, 1), ("trunk_top_to_base_ratio", .70, .90),
                       ("root_prominence", 1.5, 2.5), ("root_spread_factor", 1, 1.6),
                       ("maximum_root_spread_m", 1.1, 1.8), ("pedestrian_headroom_m", 2.8, 4),
                       ("road_headroom_m", 5.2, 7), ("maximum_crown_raise_m", 0, 3)):
        value = spec.get(key)
        if type(value) not in (int, float) or not np.isfinite(value) or not lo <= value <= hi:
            raise ValueError("Invalid large-tree policy: "+key)
    for key, maximum in (("maximum_crown_offset_m", 2.5), ("maximum_street_crown_offset_m", .8)):
        if type(spec.get(key)) not in (int, float) or not 0 <= spec[key] <= maximum:
            raise ValueError("Unbounded crown asymmetry: "+key)
    if type(spec.get("leaf_density_copies")) is not int or not 4 <= spec["leaf_density_copies"] <= 5:
        raise ValueError("Double-width crowns require bounded area-aware leaf density")
    return spec


def expanded_leaves(parts, root, multiplier, copies, identity):
    arrays, roles = [], []
    for name, p in sorted(parts, key=lambda item: item[0]):
        if len(p) % 6:
            raise ValueError("Large crowns require reviewed two-triangle leaf blades")
        arrays.append(p.reshape(-1, 6, 3))
        roles.append(name)
    leaves = np.concatenate(arrays)
    centers = leaves.mean(axis=1)
    offsets = leaves-centers[:, None, :]
    seed = values(identity+"/double_crown")
    sizes = np.linalg.norm(np.ptp(leaves, axis=1), axis=1)
    placements = []
    for copy in range(copies):
        # Spatially keyed leaf jitter is independent of feature/vertex ordering.
        phase = (centers-root) @ np.array([13.7, 17.9, 29.3])+copy*2.399963+seed[0]*6
        jitter = np.stack([np.sin(phase), np.sin(phase*1.31), np.cos(phase*.87)], axis=1)
        jitter *= sizes[:, None]*.48
        placements.append(jitter)
    factors = np.array([multiplier, 1., multiplier], dtype=float)
    old_span = np.ptp(leaves.reshape(-1, 3), axis=0)
    for _ in range(4):
        clouds = [(root+(centers-root)*factors+j)[:, None, :]+offsets for j in placements]
        combined = np.concatenate(clouds).reshape(-1, 3)
        spans = np.ptp(combined, axis=0)
        if (spans[[0, 2]] >= old_span[[0, 2]]*2).all():
            break
        for axis in (0, 2):
            if spans[axis] < old_span[axis]*2:
                factors[axis] += (old_span[axis]*2-spans[axis])/max(np.ptp(centers[:, axis]), .001)+.001
    if (spans[[0, 2]] < old_span[[0, 2]]*2-1e-6).any():
        raise ValueError("Canopy did not reach the requested measured double width")
    result, cursor = [], 0
    for role, array in zip(roles, arrays):
        count = len(array)
        geometry = np.concatenate([cloud[cursor:cursor+count] for cloud in clouds]).reshape(-1, 3)
        result.append((role, geometry))
        cursor += count
    return result, (spans[[0, 2]]/old_span[[0, 2]]).tolist(), factors


def height_warp(points, root, old_top, raise_m):
    p = np.array(points, dtype=float, copy=True)
    weight = np.clip((p[:, 1]-root[1])/max((old_top-root[1])*.65, .1), 0, 1)
    p[:, 1] += weight*raise_m
    return p


def ground_envelope(wood, root_y):
    """Whole static ground-contact geometry, retaining gaps between buttress roots."""
    triangles = np.asarray(wood).reshape(-1, 3, 3)
    low = triangles[triangles[:, :, 1].min(axis=1) <= root_y+.75]
    area = projected_faces(low).buffer(.08)
    if area.geom_type != "Polygon":
        raise ValueError("Disconnected root/trunk support requires explicit review")
    return area


def gentler_trunk(points, root, settings, raise_m):
    """Loft the known first two 14-sided, four-ring revision-six trunk tubes."""
    if len(points) < 672:
        raise ValueError("Unsupported reviewed trunk topology")
    rings, centers = [], []
    for segment in range(2):
        p = points[segment*336:(segment+1)*336]
        a, b = p[252], p[255]
        if segment == 0 and not np.allclose(a, root, atol=.0001, rtol=0):
            raise ValueError("Reviewed trunk does not match its recorded root anchor")
        ring_points = [p[np.arange(14)*6]]
        ring_points.extend(p[interval*84+np.arange(14)*6+5] for interval in range(3))
        for i, ring in enumerate(ring_points):
            if segment and i == 0:
                continue
            rings.append(ring)
            centers.append(ring.mean(axis=0))
    radius = np.linalg.norm(rings[0]-centers[0], axis=1).mean()*settings["trunk_base_scale"]
    old_top = points[336+255, 1]
    output_rings = []
    for index, (ring, center) in enumerate(zip(rings, centers)):
        t = index/(len(rings)-1)
        desired = radius*(1-(1-settings["trunk_top_to_base_ratio"])*t)
        radial = ring-center
        radial *= desired/max(np.linalg.norm(radial, axis=1).mean(), 1e-6)
        output_rings.append(height_warp(center[None, :]+radial, root, old_top, raise_m))
    faces = []
    for a, b in zip(output_rings, output_rings[1:]):
        for side in range(14):
            j = (side+1) % 14
            faces.extend(([a[side], a[j], b[j]], [a[side], b[j], b[side]]))
    start, end = output_rings[0].mean(axis=0), output_rings[-1].mean(axis=0)
    for side in range(14):
        j = (side+1) % 14
        faces.extend(([start, output_rings[0][j], output_rings[0][side]],
                      [end, output_rings[-1][side], output_rings[-1][j]]))
    return np.asarray(faces).reshape(-1, 3), float(radius), float(old_top)


def extend_leaf_twigs(points, root, factors, offset):
    """Keep primary boughs in place; extend the known fine canopy-support twigs."""
    result = []
    cursor = 0
    while cursor < len(points):
        remaining = points[cursor:]
        # Revision-six smoothed body segments: 180 side vertices + 60 caps.
        smooth = len(remaining) >= 240 and all(
            np.allclose(remaining[180+i*6], remaining[180], atol=.0001, rtol=0)
            and np.allclose(remaining[183+i*6], remaining[183], atol=.0001, rtol=0)
            for i in range(10))
        if smooth:
            result.append(remaining[:240])
            cursor += 240
            continue
        # Fine spray twigs use the shared six-sided capped primitive.
        if len(remaining) < 72 or not all(
            np.allclose(remaining[6+i*12], remaining[6], atol=.0001, rtol=0)
            and np.allclose(remaining[9+i*12], remaining[9], atol=.0001, rtol=0)
            for i in range(6)):
            raise ValueError("Unsupported primary/leaf-twig ownership topology")
        a, b = remaining[6], remaining[9]
        end = root+(b-root)*factors+offset
        axis = b-a
        v = remaining[0]-a
        radius = np.linalg.norm(v-axis*(v @ axis)/(axis @ axis))
        result.append(tapered_segment(a, end, max(.003, radius), max(.001, radius*.22), 6))
        cursor += 72
    return np.concatenate(result)


class OverheadPlanting:
    """Separate supported ground reservations from height-aware crown envelopes."""
    def __init__(self, city_path, city, data, grid, cfg, planting):
        self.grid, self.settings = grid, cfg["tree_scale"]
        self.ground = projected_faces(data["ground_collision_faces"])
        self.roads = projected_faces(data.get("road_collision_faces", []))
        road_points = np.asarray(data.get("road_collision_faces", [])).reshape(-1, 3)
        self.road_bias = (max(0., float(np.max(road_points[:, 1]-
                          self.heights(road_points[:, 0], road_points[:, 2])))) if len(road_points) else 0.)
        self.paving_bias = 0.
        bridges = projected_faces(data.get("bridge_collision_faces", []))
        water = projected_faces(data.get("water", {}).get("triangles", []))
        buildings = unary_union([Polygon(np.asarray(b["footprint"])[:, [0, 2]]) for b in data["buildings"]])
        self.blocked = unary_union([buildings.buffer(.8), water.buffer(1.5), bridges.buffer(5)])
        self.paving, self.fixtures = [], []
        self.paving_triangles = []
        self.road_triangles = data.get("road_collision_faces", [])
        self.surface_samplers = {}
        for entry in city["visual_overrides"]:
            if not any(n == "mapped_roads" or n.startswith("road_") for n in entry["original_visual_names"]):
                continue
            g, buffers = load_scene(asset_path(city_path, entry["scene"]))
            offsets = node_offsets(g)
            for index, node in enumerate(g["nodes"]):
                if node.get("name") != "sidewalk":
                    continue
                for primitive in g["meshes"][node["mesh"]]["primitives"]:
                    p = accessor(g, buffers, primitive["attributes"]["POSITION"])+offsets[index]+entry.get("translation", [0, 0, 0])
                    self.paving_bias = max(self.paving_bias, float(np.max(
                        p[:, 1]-self.heights(p[:, 0], p[:, 2]))))
                    ids = accessor(g, buffers, primitive["indices"]).reshape(-1).astype(int)
                    self.paving_triangles.append(p[ids].reshape(-1, 3, 3))
                    self.paving.append(projected_faces(p[ids].reshape(-1, 3, 3)))
        for field in ("pedestrian", "riverfront"):
            if city.get(field):
                report = read_json(asset_path(city_path, city[field]))
                for item in report.get("connections", []):
                    if item.get("centerline") and item.get("width_m"):
                        line = shape(item["centerline"])
                        if line.has_z:
                            line = LineString([(p[0], p[2]) for p in line.coords])
                        self.paving.append(line.buffer(item["width_m"]/2+.3))
        self.paving = unary_union(self.paving)
        self.supported = unary_union([self.ground, self.roads, self.paving])
        shapely.prepare(self.paving)
        shapely.prepare(self.roads)
        # New fixtures have actual whole-object 3D bounds. Legacy poles/signs
        # remain conservative vertical reservations instead of guessed headroom.
        if city.get("lamp_props"):
            for item in read_json(asset_path(city_path, city["lamp_props"])).get("placements", []):
                self.fixtures.append((Polygon(item["footprint"]).buffer(.15),
                                      item["bounds_min"][1], item["bounds_max"][1]))
        for field, member, height in (("wayfinding", "instances", 4), ("intersections", "junctions", 6)):
            if not city.get(field):
                continue
            rows = read_json(asset_path(city_path, city[field])).get(member, [])
            if field == "intersections":
                rows = [f for junction in rows for f in junction.get("fixtures", [])]
            for item in rows:
                if item.get("footprint"):
                    foot = Polygon(item["footprint"])
                    p = foot.representative_point()
                    y = grid.height(p.x, p.y)
                    self.fixtures.append((foot.buffer(.2), y, y+height))
        if "finish/report.json" in city["files"]:
            for item in read_json(asset_path(city_path, "finish/report.json")).get("instances_data", []):
                if item.get("kind") == "lamp" and item.get("footprint"):
                    foot = Polygon(item["footprint"])
                    p = foot.representative_point()
                    y = grid.height(p.x, p.y)
                    self.fixtures.append((foot.buffer(.3), y, y+6.5))
        # Recover actual mapped parent park boundaries, rather than treating
        # a previous flat-ground clearance clip as the park's mapped boundary.
        scenery = read_json(asset_path(city_path, city["scenery"]))
        self.parks = {str(s["source_id"]): shape(s["geometry"]) for s in scenery["selections"]
                      if s.get("source_id") and s["kind"] in ("park", "woodland") and s.get("basis") == "mapped"}
        source = "sources/source_layout.geojson"
        if source in city["files"]:
            for feature in read_json(asset_path(city_path, source)).get("features", []):
                identity = str(feature.get("id", ""))
                if identity in self.parks and feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
                    self.parks[identity] = transform(projection(city["georeference"]["origin_lon_lat"]), shape(feature["geometry"]))
        self.ground_reservations = {}
        self.canopy_overlap_policy = "Foliage may overlap foliage; trunks/roots retain separate supported ground envelopes."

    def surface_height(self, area, kind):
        """Local inherited surface height; remote bridges cannot raise a street."""
        from tools.placement_surfaces import TriangleSurface
        if kind not in self.surface_samplers:
            triangles = (self.road_triangles if kind == "road" else
                         np.concatenate(self.paving_triangles) if self.paving_triangles else [])
            self.surface_samplers[kind] = TriangleSurface(triangles)
        sampler = self.surface_samplers[kind]
        height = sampler.maximum(area)
        missing = area.difference(sampler.coverage.buffer(1e-6))
        if not missing.is_empty:
            # Legacy inferred path buffers without an exported surface retain
            # the existing conservative support fallback, never flat zero.
            bias = self.road_bias if kind == "road" else self.paving_bias
            fallback = self.ground_height(missing)+bias
            height = fallback if height is None else max(height, fallback)
        if height is None:
            raise ValueError("No inherited support under requested placement surface")
        return height

    def heights(self, x, z):
        u, v = (x-self.grid.x0)/self.grid.spacing, (z-self.grid.z0)/self.grid.spacing
        nz, nx = self.grid.heights.shape
        if ((u < -1e-7) | (v < -1e-7) | (u > nx-1+1e-7) | (v > nz-1+1e-7)).any():
            raise ValueError("Missing inherited support under enlarged tree")
        u, v = np.clip(u, 0, nx-1), np.clip(v, 0, nz-1)
        ix, iz = np.minimum(np.floor(u).astype(int), nx-2), np.minimum(np.floor(v).astype(int), nz-2)
        u, v = u-ix, v-iz
        a, b = self.grid.heights[iz, ix], self.grid.heights[iz, ix+1]
        c, d = self.grid.heights[iz+1, ix], self.grid.heights[iz+1, ix+1]
        return np.where(u+v <= 1, a+(b-a)*u+(c-a)*v,
                        d+(c-d)*(1-u)+(b-d)*(1-v))-self.grid.data["vertical_origin_m"]

    def structure_raise(self, wood, root, top, soil):
        points = shapely.points(wood[:, 0], wood[:, 2])
        exempt = shapely.covers(soil, points) if soil is not None else np.zeros(len(wood), dtype=bool)
        weights = np.clip((wood[:, 1]-root[1])/max((top-root[1])*.65, .1), 0, 1)
        needed = 0.
        for area, headroom in ((self.roads, self.settings["road_headroom_m"]+self.road_bias),
                               (self.paving, self.settings["pedestrian_headroom_m"]+self.paving_bias)):
            conflict = shapely.covers(area, points) & ~exempt
            if conflict.any():
                support = self.heights(wood[conflict, 0], wood[conflict, 2])
                deficits = support+headroom-wood[conflict, 1]
                if ((weights[conflict] < .001) & (deficits > 0)).any():
                    return None
                needed = max(needed, float(np.max(deficits/np.maximum(weights[conflict], .001))))
        return max(0., needed)

    def ground_height(self, area):
        if area.is_empty:
            return None
        # Piecewise-planar support cannot exceed the vertices of the cells it
        # intersects. Include the full bounding-cell halo: unlike unaligned
        # point samples, this cannot miss a peak under a large crown.
        x0, z0, x1, z1 = area.bounds
        nz, nx = self.grid.heights.shape
        ix0 = max(0, int(np.floor((x0-self.grid.x0)/self.grid.spacing)))
        iz0 = max(0, int(np.floor((z0-self.grid.z0)/self.grid.spacing)))
        ix1 = min(nx-1, int(np.ceil((x1-self.grid.x0)/self.grid.spacing)))
        iz1 = min(nz-1, int(np.ceil((z1-self.grid.z0)/self.grid.spacing)))
        return float(self.grid.heights[iz0:iz1+1, ix0:ix1+1].max()-self.grid.data["vertical_origin_m"])

    def crown_raise(self, foliage, item, preserve_boundary=False):
        p = np.concatenate([p for _, p in foliage])
        lo, hi = p.min(axis=0), p.max(axis=0)
        foot = MultiPoint(p[:, [0, 2]]).convex_hull.buffer(.06) # Original wind limit.
        if not self.supported.buffer(.0001).covers(foot) or foot.intersects(self.blocked):
            return None, "Crown crosses building/water/bridge or supported map boundary."
        if not preserve_boundary and item.get("source_id") and not self.parks[item["source_id"]].buffer(.0001).covers(foot):
            return None, "Double-width crown crosses its mapped park/woodland boundary."
        needed = 0.
        for area, headroom in ((self.roads, self.settings["road_headroom_m"]+self.road_bias),
                               (self.paving, self.settings["pedestrian_headroom_m"]+self.paving_bias)):
            conflict = foot.intersection(area)
            if not conflict.is_empty:
                needed = max(needed, self.ground_height(conflict)+headroom-lo[1])
        if needed > self.settings["maximum_crown_raise_m"]:
            return None, "Required engineered-surface headroom exceeds bounded crown lift."
        for area, low, high in self.fixtures:
            if foot.intersects(area) and lo[1]+needed < high+.25 and hi[1]+needed > low-.25:
                return None, "Crown intersects an inherited lamp/sign/control envelope."
        return max(0., float(needed)), None

    def crown_offsets(self, item):
        """Bounded asymmetric branch growth, never movement of a tree anchor."""
        yield np.zeros(3)
        street = item.get("cluster") == "street_unchanged"
        maximum = self.settings["maximum_street_crown_offset_m" if street else "maximum_crown_offset_m"]
        phase = values(item["identity"]+"/asymmetric_crown")[0]*np.pi*2
        for distance in np.arange(.4, maximum+.001, .4):
            for index in range(12):
                angle = index*np.pi/6+phase
                yield np.array([np.cos(angle)*distance, 0, np.sin(angle)*distance])

    def validate_structure(self, wood, foliage, item, preserve_boundary=False):
        tri = wood.reshape(-1, 3, 3)
        lo, hi = tri.min(axis=1), tri.max(axis=1)
        full = np.concatenate([wood, *[p for _, p in foliage]])
        a, b = full.min(axis=0), full.max(axis=0)
        foot = MultiPoint(full[:, [0, 2]]).convex_hull
        if foot.intersects(self.blocked):
            return "Woody structure crosses a building/water/bridge exclusion."
        if item.get("source_id") and not self.parks[item["source_id"]].buffer(.0001).covers(foot):
            if not preserve_boundary:
                return "Woody structure crosses the mapped planting boundary."
            # A baseline inherited canopy may already cross a recovered parent
            # boundary. Do not expand that exception while refining its trunk.
            approved = self.parks[item["source_id"]].union(Polygon(item["footprint"]))
            projected = projected_faces(tri)
            if not approved.buffer(.0001).covers(projected):
                return "Trunk/root refinement would expand an inherited boundary exception."
        for area, low, high in self.fixtures:
            x0, z0, x1, z1 = area.bounds
            conflict = ((hi[:, 0] >= x0) & (lo[:, 0] <= x1)
                        & (hi[:, 2] >= z0) & (lo[:, 2] <= z1)
                        & (hi[:, 1] >= low-.20) & (lo[:, 1] <= high+.20))
            if conflict.any():
                return "Woody structure intersects a conservative lamp/sign/control envelope."
        # Recheck the raised crown against fixtures at its final height.
        p = np.concatenate([p for _, p in foliage])
        low, high = p[:, 1].min(), p[:, 1].max()
        foot = MultiPoint(p[:, [0, 2]]).convex_hull.buffer(.06)
        for area, a, b in self.fixtures:
            if foot.intersects(area) and low < b+.25 and high > a-.25:
                return "Raised crown intersects an inherited fixture."
        return None


def scaled_tree(parts, item, settings, height, root_mask, root_count, guard, widen=True):
    root = np.asarray(item["position"])
    leaf_parts = [(n, p) for n, p in parts if n not in ("Vegetation_bark", "Scenery_bark")]
    wood_name, wood = next((n, p) for n, p in parts if n in ("Vegetation_bark", "Scenery_bark"))
    if widen:
        foliage, measured, factors = expanded_leaves(leaf_parts, root,
            settings["canopy_width_multiplier"], settings["leaf_density_copies"], item["identity"])
    else:
        foliage, measured, factors = leaf_parts, [1., 1.], np.ones(3)
    trunk, radius, top = gentler_trunk(wood, root, settings, 0)
    tail = root_count*168
    source_upper = wood[672:-tail] if tail else wood[672:]
    roots, paths = root_geometry(root, radius, item["identity"], height, root_mask,
        maximum_spread=settings["maximum_root_spread_m"], prominence=settings["root_prominence"],
        spread_factor=settings["root_spread_factor"])
    if not paths:
        roots = wood[-tail:] if tail else np.empty((0, 3))
    reason = "No bounded asymmetric crown fits the supported planting context."
    for offset in (guard.crown_offsets(item) if widen else [np.zeros(3)]):
        candidate_leaves = [(name, p+offset) for name, p in foliage]
        raise_m, issue = guard.crown_raise(candidate_leaves, item, preserve_boundary=not widen)
        if issue:
            reason = issue
            continue
        upper = extend_leaf_twigs(source_upper, root, factors, offset)
        required = guard.structure_raise(np.concatenate([trunk, upper]), root, top,
                                        root_mask if item.get("cluster") == "street_unchanged" else None)
        if required is None or max(raise_m, required) > settings["maximum_crown_raise_m"]:
            reason = "Low branch/trunk headroom cannot be made safe within bounded crown lift."
            continue
        raise_m = max(raise_m, required)
        candidate_leaves = [(name, p+[0, raise_m, 0]) for name, p in candidate_leaves]
        body = np.concatenate([height_warp(trunk, root, top, raise_m),
                               height_warp(upper, root, top, raise_m), roots])
        issue = guard.validate_structure(body, candidate_leaves, item, preserve_boundary=not widen)
        if issue:
            reason = issue
            continue
        result = candidate_leaves+[(wood_name, body)]
        return result, dict(width_factor=float(min(measured)), measured_width_factors=measured,
            requested_width_factor=settings["canopy_width_multiplier"], growth_strength=1. if widen else 0.,
            canopy_doubled=widen, canopy_raise_m=raise_m, crown_offset_xz_m=offset[[0, 2]].tolist(),
            roots=paths, roots_reused=not bool(paths), collar_radius_m=radius,
            trunk_top_to_base_ratio=settings["trunk_top_to_base_ratio"], opaque_crown_solids=0)
    return None, dict(blocked_reason=reason)


if __name__ == "__main__":
    from tools.natural_bulk import build
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.city, args.output, scale_trees=True)
    print(f"Double-width trees: {sum(o.get('canopy_doubled', False) for o in report['objects'])}/"
          f"{len(report['objects'])}; {len(report['review'])} review records")

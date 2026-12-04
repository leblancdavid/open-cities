"""Explicit revision-seven tree refinement: branching roots and continuous leaders."""
import numpy as np
from shapely.geometry import MultiPoint, Point, Polygon

from tools.natural_props import values


def structure_policy(cfg):
    spec = cfg["tree_structure"]
    for key, low, high in (("root_radius_range", .2, .95), ("root_length_range", .35, 1.)):
        pair = spec.get(key)
        if (not isinstance(pair, list) or len(pair) != 2
                or any(type(v) not in (int, float) or not np.isfinite(v) for v in pair)
                or not low <= pair[0] < pair[1] <= high):
            raise ValueError("Invalid branching-root profile: "+key)
    for key, low, high in (("root_fork_fraction", 0, 1), ("leader_tip_radius_ratio", .01, .08),
                           ("triangle_budget", 300000, 600000)):
        value = spec.get(key)
        if type(value) not in (int, float) or not np.isfinite(value) or not low <= value <= high:
            raise ValueError("Invalid tree-structure profile: "+key)
    return spec


def curved_tube(centers, radii, sides=10, first_ring=None, cap_start=True):
    """Joined rings, not overlapping cones; optional exact inherited socket."""
    centers = np.asarray(centers, dtype=float)
    rings = []
    previous_u = None
    handedness = 1.
    if first_ring is not None:
        first_ring = np.asarray(first_ring)
        previous_u = first_ring[0]-centers[0]
        normal = np.cross(first_ring[0]-centers[0], first_ring[1]-centers[0])
        handedness = 1. if normal @ (centers[1]-centers[0]) >= 0 else -1.
    for i, (center, radius) in enumerate(zip(centers, radii)):
        tangent = centers[min(i+1, len(centers)-1)]-centers[max(i-1, 0)]
        tangent /= max(np.linalg.norm(tangent), 1e-9)
        reference = np.array([0., 1., 0.]) if abs(tangent[1]) < .9 else np.array([1., 0., 0.])
        u = (previous_u-tangent*(previous_u @ tangent) if previous_u is not None
             else np.cross(tangent, reference))
        if np.linalg.norm(u) < 1e-8:
            u = np.cross(tangent, reference)
        u /= np.linalg.norm(u)
        previous_u = u
        v = np.cross(tangent, u)*handedness
        ring = np.array([center+radius*(np.cos(a)*u+np.sin(a)*v)
                         for a in np.arange(sides)*2*np.pi/sides])
        rings.append(np.asarray(first_ring) if i == 0 and first_ring is not None else ring)
    faces = []
    for a, b in zip(rings, rings[1:]):
        for i in range(sides):
            j = (i+1) % sides
            faces.extend(([a[i], a[j], b[j]], [a[i], b[j], b[i]]))
    for i in range(sides):
        j = (i+1) % sides
        if cap_start:
            faces.append([centers[0], rings[0][j], rings[0][i]])
        faces.append([centers[-1], rings[-1][i], rings[-1][j]])
    triangles = np.asarray(faces)
    if handedness < 0:
        triangles = triangles[:, ::-1]
    return triangles.reshape(-1, 3)


def branching_roots(root, radius, identity, old_roots, height, mask, spec):
    """Unequal curved surface roots, with fine forks inside inherited reservations."""
    root = np.asarray(root, dtype=float)
    geometry, records = [], []
    for index, old in enumerate(old_roots):
        r = values(identity+f"/branching_root/{index}")
        direction = np.asarray(old["end"])[[0, 2]]-root[[0, 2]]
        length = np.linalg.norm(direction)
        if length < .02:
            continue
        direction /= length
        sideways = np.array([-direction[1], direction[0]])
        length *= np.interp(r[0], [0, 1], spec["root_length_range"])
        width = old["radius_m"]*np.interp(r[1], [0, 1], spec["root_radius_range"])
        for reduction in (1., .8, .6, .4):
            distance = length*reduction
            start_distance = min(radius*.65, distance*.35)
            xz = np.array([root[[0, 2]]+direction*(start_distance+t*(distance-start_distance))
                           +sideways*np.sin(t*np.pi)*distance*(r[2]-.5)*.24
                           for t in (0., .22, .52, .78, 1.)])
            radii = width*np.array([1., .90, .60, .30, .055])*reduction
            centers = np.array([[x, height(x, z)+rr*.12-.008, z]
                                for (x, z), rr in zip(xz, radii)])
            centers[0, 1] += min(radius*.22, radii[0]*.4)
            centers[-1, 1] = height(*xz[-1])-.006
            vertices = curved_tube(centers, radii)
            if mask.buffer(1e-5).covers(MultiPoint(vertices[:, [0, 2]]).convex_hull):
                break
        else:
            continue
        # Embed the underside in the inherited support; never add collision.
        vertices[:, 1] = np.maximum(vertices[:, 1],
            np.array([height(x, z)-.025 for x, _, z in vertices]))
        geometry.append(vertices)
        records.append(dict(start=centers[0].tolist(), joint=centers[2].tolist(), end=centers[-1].tolist(),
                            radius_m=float(radii[0]), support="sampled_surface",
                            centerline=centers.tolist(), parent_root=index, fork=False))
        if r[3] > spec["root_fork_fraction"]:
            continue
        for sign in (-1, 1):
            fork_start = centers[2]
            tip_xz = xz[2]+direction*distance*.32+sideways*sign*distance*.20
            mid_xz = xz[2]*.45+tip_xz*.55
            end = np.array([tip_xz[0], height(*tip_xz)-.006, tip_xz[1]])
            mid = np.array([mid_xz[0], height(*mid_xz)+radii[2]*.15, mid_xz[1]])
            fork = curved_tube([fork_start, mid, end], [radii[2]*.65, radii[2]*.28, .003], 8)
            if not mask.buffer(1e-5).covers(MultiPoint(fork[:, [0, 2]]).convex_hull):
                continue
            fork[:, 1] = np.maximum(fork[:, 1], [height(x, z)-.025 for x, _, z in fork])
            geometry.append(fork)
            records.append(dict(start=fork_start.tolist(), joint=mid.tolist(), end=end.tolist(),
                                radius_m=float(radii[2]*.65), support="sampled_surface",
                                centerline=[fork_start.tolist(), mid.tolist(), end.tolist()],
                                parent_root=index, fork=True))
    return (np.concatenate(geometry) if geometry else np.empty((0, 3))), records


def continuous_leader(wood, foliage, identity, spec):
    """Remove the flat upper cap and join a curved tapered leader to its exact ring."""
    if len(wood) < 588:
        raise ValueError("Unsupported revision-seven trunk")
    ring = wood[420+np.arange(14)*6+5]
    center = ring.mean(axis=0)
    radius = np.linalg.norm(ring-center, axis=1).mean()
    leaf = np.concatenate([p for _, p in foliage])
    top = float(leaf[:, 1].max())
    if top-center[1] <= radius*.25:
        raise ValueError("Insufficient crown height for a continuous leader")
    r = values(identity+"/continuous_leader")
    target = leaf.mean(axis=0)
    target[1] = top-max(.05, radius*.12)
    # Keep the extension within the established crown, not a new height/width.
    delta = target-center
    delta[[0, 2]] *= .4
    centers = [center+delta*t+np.array([np.sin(t*np.pi)*radius*(r[0]-.5)*1.3, 0,
                                      np.sin(t*np.pi)*radius*(r[1]-.5)*1.3])
               for t in (0., .24, .52, .78, 1.)]
    radii = radius*np.array([1., .70, .38, .15, spec["leader_tip_radius_ratio"]])
    leader = curved_tube(centers, radii, 14, first_ring=ring, cap_start=False)
    # Retain original trunk sides and basal cap only; upper cap is truly removed.
    base_caps = wood[504:588].reshape(14, 6, 3)[:, :3].reshape(-1, 3)
    body = np.concatenate([wood[:504], base_caps, leader])
    fork_start = centers[2]
    direction = np.array([np.cos(r[2]*np.pi*2), 0, np.sin(r[2]*np.pi*2)])
    endpoint = fork_start+direction*radius*1.1
    endpoint[1] = centers[3][1]
    fork = curved_tube([fork_start, (fork_start+endpoint)/2, endpoint],
                       [radius*.27, radius*.12, radius*.025], 10)
    return np.concatenate([body, fork]), dict(leader_base=center.tolist(), leader_tip=centers[-1].tolist(),
        flat_trunk_cap_removed=True, leader_tip_radius_m=float(radii[-1]))


def refine_tree(parts, item, spec, height, root_mask, previous, guard):
    if (not previous.get("trunk_top_to_base_ratio") or previous.get("collar_radius_m", 0) <= 0
            or not item.get("geometry_ranges") or not item.get("ground_footprint")):
        return None, dict(blocked_reason="Inherited tree lacks the known revision-seven trunk/root topology.")
    name, wood = next((n, p) for n, p in parts if n in ("Scenery_bark", "Vegetation_bark"))
    foliage = [(n, p) for n, p in parts if n != name]
    tail = len(previous["roots"])*168
    old_root_mesh = wood[-tail:] if tail else np.empty((0, 3))
    radius = previous["collar_radius_m"]
    # Stay inside the already reviewed ground reservation, including street soil.
    mask = root_mask.intersection(Polygon(item["ground_footprint"]).buffer(-.02))
    roots, paths = branching_roots(item["position"], radius, item["identity"], previous["roots"], height, mask, spec)
    if not paths:
        roots, paths = old_root_mesh, previous["roots"]
    trunk, detail = continuous_leader(wood, foliage, item["identity"], spec)
    upper = wood[588:-tail] if tail else wood[588:]
    body = np.concatenate([trunk, upper, roots])
    reason = guard.validate_structure(body, foliage, item)
    # Crown and its envelope are unchanged. New upper wood must stay above the
    # same road/pedestrian clearance; do not lift or otherwise reshape the crown.
    added = trunk[546:]
    # The old thick cap already occupied its disk. A continuation inside that
    # exact projected socket is not a new obstruction; only outward growth needs
    # fresh headroom. Do not exempt the enlarged crown or a full-tree AABB.
    inherited_socket = MultiPoint(wood[504:588, [0, 2]]).convex_hull.buffer(1e-5)
    needed = guard.structure_raise(added, np.asarray(item["position"]),
                                   float(added[:, 1].max()), inherited_socket)
    if reason or needed is None or needed > 1e-5:
        return None, dict(blocked_reason=reason or "Leader would violate inherited headroom.")
    inherited = {k: v for k, v in previous.items() if k not in ("identity", "position", "street", "support_surface")}
    return foliage+[(name, body)], dict(inherited, **detail, growth_strength=1.,
        roots=paths, root_geometry_reused=roots is old_root_mesh, foliage_preserved=True,
        root_vertex_count=len(roots))

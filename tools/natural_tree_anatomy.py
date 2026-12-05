"""Rebuild attached tapering wood under an inherited crown, never stretch tubes."""
import numpy as np
import shapely
from shapely.geometry import MultiPoint, Polygon, box

from tools.natural_props import values
from tools.natural_tree_structure import curved_tube


def anatomy_policy(cfg):
    spec = cfg["tree_anatomy"]
    for key, lo, hi in (("lower_street_crowns_m", 0, 2.5),
                        ("street_slenderness_limit", 35, 65), ("park_slenderness_limit", 25, 50),
                        ("park_fork_height_fraction", .3, .55), ("leader_sections", 12, 32),
                        ("fork_height_fraction", .45, .75), ("triangle_budget", 1000000, 2000000)):
        v = spec.get(key)
        if type(v) not in (int, float) or not np.isfinite(v) or not lo <= v <= hi:
            raise ValueError("Invalid bounded tree anatomy policy: "+key)
    pair = spec.get("branch_count")
    if (not isinstance(pair, list) or len(pair) != 2 or any(type(v) is not int for v in pair)
            or not 4 <= pair[0] <= pair[1] <= 9):
        raise ValueError("Invalid finite branch count")
    if type(spec.get("leader_sections")) is not int:
        raise ValueError("Leader tessellation must be an integer")
    return spec


def surface_clearance(points, guard, wind=0., soil=None):
    """Conservative per-triangle swept boxes, retaining actual clearance minima.

    A crown's distant low leaf must not force an entire tree upwards when only
    its high leaves overhang the road. Triangle minima and full support-cell
    maxima make this conservative, including the complete wind displacement.
    """
    tri = np.asarray(points).reshape(-1, 3, 3)
    low, high = tri.min(axis=1), tri.max(axis=1)
    polygons = shapely.box(low[:, 0]-wind, low[:, 2]-wind,
                           high[:, 0]+wind, high[:, 2]+wind)
    exempt = shapely.covers(soil, polygons) if soil is not None else np.zeros(len(tri), dtype=bool)
    clearance = float("inf")
    all_foot = box(low[:, 0].min()-wind, low[:, 2].min()-wind,
                   high[:, 0].max()+wind, high[:, 2].max()+wind)
    for kind, area, headroom, bias in (
            ("road", guard.roads, guard.settings["road_headroom_m"], guard.road_bias),
            ("paving", guard.paving, guard.settings["pedestrian_headroom_m"], guard.paving_bias)):
        overlap = all_foot.intersection(area)
        if overlap.is_empty:
            continue
        conflict = shapely.intersects(polygons, area) & ~exempt
        if conflict.any():
            support = (guard.surface_height(overlap, kind) if hasattr(guard, "surface_height")
                       else guard.ground_height(overlap)+bias)
            clearance = min(clearance, float(low[conflict, 1].min()-support-headroom))
    return clearance


def interpolated(points, t, knots=None):
    if knots is None:
        knots = np.linspace(0, 1, len(points))
    return np.array([np.interp(t, knots, np.asarray(points)[:, axis]) for axis in range(3)])


def natural_wood(root, old_radius, leaves, identity, street, spec, clearance_guard=None, soil=None,
                 upright=False):
    """One tapering leader, upper scaffold boughs and short subordinate twigs."""
    root, leaves = np.asarray(root, dtype=float), np.asarray(leaves)
    r = values(identity+"/natural_anatomy")
    lo, hi = leaves.min(axis=0), leaves.max(axis=0)
    mean = leaves.mean(axis=0)
    high_leaves = leaves[leaves[:, 1] >= np.quantile(leaves[:, 1], .7)]
    target = high_leaves[np.argmin(np.linalg.norm(high_leaves[:, [0, 2]]-mean[[0, 2]], axis=1))].copy()
    target[1] -= .035
    height = target[1]-root[1]
    if height <= .5:
        raise ValueError("Reviewed crown is too low for a supported leader")
    slenderness = spec["street_slenderness_limit" if street else "park_slenderness_limit"]
    radius = max(old_radius, height/(2*slenderness))
    radius = min(radius, old_radius*(3.0 if street else 1.2))
    lean = target[[0, 2]]-root[[0, 2]]
    length = np.linalg.norm(lean)
    maximum_lean = height*(.035 if upright else .18)
    if length > maximum_lean:
        target[[0, 2]] = root[[0, 2]]+lean*(maximum_lean/length)
    radius_knots = np.array([0., .12, .30, .50, .70, .87, 1.])
    # Explicit knots and linspace may represent .3/.7 by adjacent floats.
    # Coalesce them before lofting: a microscopic duplicate ring creates
    # degenerate faces and an apparent flat spot after native float conversion.
    times = np.unique(np.round(np.r_[radius_knots,
        np.linspace(0, 1, spec["leader_sections"]+1)], 8))
    centers = []
    bend_start = np.clip((lo[1]+.15-root[1])/height, .35, .85) if street else 0.
    for t in times:
        # A gentle centreline bends towards asymmetric foliage; radial taper is
        # authored independently, so crown offsets cannot inflate the upper trunk.
        bt = np.clip((t-bend_start)/max(1-bend_start, .1), 0, 1)
        bend = bt*bt*(3-2*bt)
        p = root+(target-root)*np.array([bend, t, bend])
        p[[0, 2]] += np.sin(t*np.pi)*radius*np.array([r[0]-.5, r[1]-.5])*.5
        centers.append(p)
    radii = radius*np.interp(times, radius_knots, [1., .94, .80, .59, .36, .15, .022])
    leader = curved_tube(centers, radii, 14)
    wood = [leader]
    records = []
    number = spec["branch_count"][0]+int(r[2]*(spec["branch_count"][1]-spec["branch_count"][0]+.99))
    half = (hi-lo)/2
    fork_fraction = spec["fork_height_fraction"] if street else spec["park_fork_height_fraction"]
    branch_floor = max(root[1]+height*fork_fraction, lo[1]+.05)
    for index in range(number):
        choice = values(identity+f"/scaffold/{index}")
        angle = (index/number+r[3])*np.pi*2
        desired = mean+np.array([np.cos(angle)*half[0]*.72,
                                 (choice[0]-.5)*half[1]*.9, np.sin(angle)*half[2]*.72])
        end = leaves[np.argmin(np.linalg.norm((leaves-desired)/np.maximum(half, .15), axis=1))].copy()
        fraction = np.clip((branch_floor-root[1])/height+(choice[1]-.5)*.15, .3, .85)
        attempts = [fraction]
        if clearance_guard is not None:
            attempts += list(np.arange(fraction+.04, .985, .04))+[.985]
        accepted = None
        for attach in attempts:
            start = interpolated(centers, attach, times)
            endpoint = end.copy()
            # Do not build down-pointing scaffold limbs or long basal poles.
            if endpoint[1] < start[1]+.15:
                candidates = leaves[leaves[:, 1] >= start[1]+.15]
                if not len(candidates):
                    continue
                endpoint = candidates[np.argmin(np.linalg.norm(
                    (candidates-desired)/np.maximum(half, .15), axis=1))].copy()
            delta = endpoint-start
            rise = min(height*.055, np.linalg.norm(delta)*.12)
            branch = [start, start+delta*.25+[0, rise, 0],
                      start+delta*.62+[0, rise*.5, 0], endpoint]
            trunk_radius = float(np.interp(attach, times, radii))
            base_radius = trunk_radius*(.36+.12*choice[2])
            bradii = base_radius*np.array([1., .70, .34, .035])
            branch_mesh = curved_tube(branch, bradii, 10)
            if clearance_guard is not None and surface_clearance(branch_mesh, clearance_guard, soil=soil) < -1e-5:
                continue
            accepted = branch_mesh, branch, endpoint, attach
            break
        if accepted is None:
            continue
        branch_mesh, branch, end, fraction = accepted
        wood.append(branch_mesh)
        records.append(dict(id=f"scaffold/{index}", kind="scaffold", parent="leader", centerline=np.asarray(branch).tolist(),
                            radii_m=bradii.tolist(), attach_fraction=float(fraction)))
        for twig_index, t in enumerate((.52, .76)):
            joint = interpolated(branch, t)
            twig_desired = end+np.array([np.cos(angle+1.2+twig_index)*half[0]*.15,
                                        half[1]*.16, np.sin(angle+1.2+twig_index)*half[2]*.15])
            tip = leaves[np.argmin(np.linalg.norm((leaves-twig_desired)/np.maximum(half, .15), axis=1))].copy()
            if np.linalg.norm(tip-joint) < .08:
                continue
            twig = [joint, joint+(tip-joint)*.55+[0, .04, 0], tip]
            tradii = base_radius*np.array([.30, .13, .015])
            twig_mesh = curved_tube(twig, tradii, 8)
            if clearance_guard is not None and surface_clearance(twig_mesh, clearance_guard, soil=soil) < -1e-5:
                continue
            wood.append(twig_mesh)
            records.append(dict(id=f"scaffold/{index}/twig/{twig_index}", kind="twig", parent=f"scaffold/{index}",
                                centerline=np.asarray(twig).tolist(),
                                radii_m=tradii.tolist(), attach_fraction=t))
    return np.concatenate(wood), dict(leader_centerline=np.asarray(centers).tolist(),
        leader_knots=times.tolist(),
        leader_radii_m=radii.tolist(), collar_radius_m=float(radius),
        leader_base=root.tolist(), leader_tip=target.tolist(),
        scaffold_count=sum(row["kind"] == "scaffold" for row in records), branches=records,
        upper_taper_monotonic=True, source_wood_stretched=False,
        primary_slenderness=float(height/(2*radius)))


def refine_anatomy(parts, item, spec, previous, guard, root_mask):
    name, source = next((n, p) for n, p in parts if n in ("Scenery_bark", "Vegetation_bark"))
    foliage = [(n, p) for n, p in parts if n != name]
    leaf = np.concatenate([p for _, p in foliage])
    tail = previous.get("root_vertex_count")
    if type(tail) is not int or not 0 < tail < len(source):
        return None, dict(blocked_reason="Missing reviewed root vertex ownership")
    roots = source[-tail:]
    root = np.asarray(item["position"])
    ring = source[np.arange(14)*6]
    old_radius = np.linalg.norm(ring-ring.mean(axis=0), axis=1).mean()
    street = item.get("cluster") == "street_unchanged"
    soil = root_mask if street else None
    available = surface_clearance(leaf, guard, .06)
    lower = min(spec["lower_street_crowns_m"], max(0., available-.025)) if street else 0.
    reason = "No supported natural scaffold fits the inherited crown."
    for factor in ((1., .75, .5, .25, 0.) if lower else (0.,)):
        lowering = lower*factor
        candidate = [(n, p-[0, lowering, 0]) for n, p in foliage]
        cloud = leaf-[0, lowering, 0]
        body, detail = natural_wood(root, old_radius, cloud, item["identity"], street, spec)
        if not root_mask.buffer(1e-5).covers(MultiPoint(body[body[:, 1] < root[1]+.5][:, [0, 2]]).convex_hull):
            reason = "Natural trunk girth cannot fit the inherited soil/ground clearance."
            continue
        needed = surface_clearance(body, guard, soil=soil)
        if needed < -1e-5:
            reason = "Natural scaffold would violate unchanged road/pedestrian clearance."
            continue
        all_wood = np.concatenate([body, roots])
        issue = guard.validate_structure(all_wood, candidate, item)
        if issue:
            reason = issue
            continue
        inherited = {k: v for k, v in previous.items() if k not in
            ("identity", "position", "street", "support_surface", "growth_strength", "collar_radius_m",
             "leader_base", "leader_tip")}
        inherited.update(detail)
        inherited.update(growth_strength=1., anatomy_refined=True, foliage_preserved=not bool(lowering),
            canopy_dimensions_preserved=True, street_crown_lowered_m=float(lowering),
            available_street_lowering_m=float(max(0., available)) if np.isfinite(available) else None,
            roots_preserved=True, root_vertex_count=tail, wood_preserved=False)
        return candidate+[(name, all_wood)], inherited
    return None, dict(blocked_reason=reason)

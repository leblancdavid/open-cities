"""Bounded explicit whole-crown width/height growth on reviewed planted trees."""
import numpy as np

from tools.natural_props import values


def resize_policy(cfg):
    spec = cfg["crown_resize"]
    for key, low, high in (("width_multiplier", 2, 2), ("height_multiplier", 2, 2),
                           ("maximum_crown_offset_m", 0, 8),
                           ("maximum_street_crown_offset_m", 0, 2),
                           ("maximum_crown_raise_m", 0, 4)):
        value = spec.get(key)
        if type(value) not in (int, float) or not np.isfinite(value) or not low <= value <= high:
            raise ValueError("Invalid bounded crown resize: "+key)
    for key, low, high in (("leaf_density_copies", 4, 4), ("triangle_budget", 600000, 2000000)):
        if type(spec.get(key)) is not int or not low <= spec[key] <= high:
            raise ValueError("Invalid finite crown resize budget: "+key)
    return spec


def larger_foliage(parts, root, identity, spec):
    arrays = [(name, p.reshape(-1, 6, 3)) for name, p in sorted(parts)]
    blades = np.concatenate([p for _, p in arrays])
    old = blades.reshape(-1, 3)
    pivot = np.array([root[0], old[:, 1].min(), root[2]])
    centers = blades.mean(axis=1)
    local = blades-centers[:, None, :]
    target = np.array([spec["width_multiplier"], spec["height_multiplier"], spec["width_multiplier"]])
    factors = target.copy()
    spans = np.ptp(old, axis=0)
    seed = values(identity+"/crown_dimensions")
    jitter = []
    size = np.linalg.norm(np.ptp(blades, axis=1), axis=1)
    for index in range(spec["leaf_density_copies"]):
        phase = (centers-pivot) @ [13.7, 17.9, 29.3]+seed[0]*6+index*2.399963
        jitter.append(np.stack([np.sin(phase), np.cos(phase*.87), np.sin(phase*1.31)], axis=1)*size[:, None]*.35)
    for _ in range(5):
        clouds = [(pivot+(centers-pivot)*factors+j)[:, None, :]+local for j in jitter]
        grown = np.concatenate(clouds).reshape(-1, 3)
        measured = np.ptp(grown, axis=0)/spans
        if (measured >= target+1e-5).all():
            break
        factors += np.maximum(0, spans*(target+1e-4-measured))/np.maximum(np.ptp(centers, axis=0), .001)
    if (measured < target).any():
        raise ValueError("Requested measured crown dimensions cannot be reached")
    # Preserve the lower foliage/headroom plane; extra height grows upward.
    lift = old[:, 1].min()-grown[:, 1].min()
    result, cursor = [], 0
    for name, blades in arrays:
        count = len(blades)
        result.append((name, np.concatenate([c[cursor:cursor+count] for c in clouds]).reshape(-1, 3)+[0, lift, 0]))
        cursor += count
    return result, pivot, factors, lift, measured.tolist()


def warp_upper(points, root, pivot, factors, offset, raise_m):
    """Continuous attached upper growth; lower trunks/roots remain stationary."""
    p = np.asarray(points, dtype=float)
    start = max(root[1]+.85, pivot[1]-.6)
    end = max(pivot[1], start+.25)
    weight = np.clip((p[:, 1]-start)/(end-start), 0, 1)
    q = p.copy()
    q[:, [0, 2]] = root[[0, 2]]+(p[:, [0, 2]]-root[[0, 2]])*(
        1+weight[:, None]*(factors[[0, 2]]-1))+weight[:, None]*offset[[0, 2]]
    q[:, 1] += weight*(np.maximum(0, p[:, 1]-pivot[1])*(factors[1]-1)+raise_m)
    return q


def required_lift(points, weights, guard, soil):
    """Exact displacement weights of this warp, with inherited surface offsets."""
    import shapely
    positions = shapely.points(points[:, 0], points[:, 2])
    exempt = shapely.covers(soil, positions) if soil is not None else np.zeros(len(points), dtype=bool)
    needed = 0.
    for area, headroom in ((guard.roads, guard.settings["road_headroom_m"]+guard.road_bias),
                           (guard.paving, guard.settings["pedestrian_headroom_m"]+guard.paving_bias)):
        # Zero-weight vertices are byte-preserved inherited lower trunks, not
        # new headroom intrusions. Do not require moving those approved anchors.
        conflict = shapely.covers(area, positions) & ~exempt & (weights > 1e-6)
        if not conflict.any():
            continue
        deficits = guard.heights(points[conflict, 0], points[conflict, 2])+headroom-points[conflict, 1]
        w = weights[conflict]
        needed = max(needed, float(np.max(deficits/np.maximum(w, 1e-6))))
    return max(0., needed)


def growth_offsets(item, foliage, spec, guard):
    """Try bounded evidence-directed asymmetry before a finite angular search."""
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    yield np.zeros(3)
    cloud = np.concatenate([p for _, p in foliage])
    center = cloud[:, [0, 2]].mean(axis=0)
    street = item.get("cluster") == "street_unchanged"
    maximum = spec["maximum_street_crown_offset_m" if street else "maximum_crown_offset_m"]
    if street:
        target = nearest_points(guard.roads, Point(center))[0] if not guard.roads.is_empty else None
    else:
        park = guard.parks.get(item.get("source_id"))
        target = park.representative_point() if park is not None else None
    if target is not None:
        direction = np.array(target.coords[0])-center
        length = np.linalg.norm(direction)
        if length > .01:
            direction /= length
            for distance in np.arange(.25, maximum+.001, .25):
                yield np.array([direction[0]*distance, 0, direction[1]*distance])
    yield from guard.crown_offsets(item)


def resize_crown(parts, item, spec, previous, guard):
    wood_names = ("Scenery_bark", "Vegetation_bark")
    name, wood = next((n, p) for n, p in parts if n in wood_names)
    leaf_parts = [(n, p) for n, p in parts if n not in wood_names]
    root = np.asarray(item["position"])
    foliage, pivot, factors, lift, measured = larger_foliage(leaf_parts, root, item["identity"], spec)
    tail = previous.get("root_vertex_count")
    if type(tail) is not int or not 0 < tail < len(wood):
        return None, dict(blocked_reason="Missing reviewed root-tail ownership; crown growth requires review.")
    body, roots = wood[:-tail], wood[-tail:]
    reason = "No full-size crown fits the inherited exclusions."
    for offset in growth_offsets(item, foliage, spec, guard):
        candidate = [(n, p+offset) for n, p in foliage]
        raise_m, issue = guard.crown_raise(candidate, item)
        if issue:
            reason = issue
            continue
        # Test upper wood at unit lift to derive its exact per-vertex lift weights.
        base_wood = warp_upper(body, root, pivot, factors, offset, lift)
        # Use the existing bounded headroom guard. Full lower trunks remain
        # inside their inherited soil/socket projection, never exempt the crown.
        from shapely.geometry import Polygon
        soil = Polygon(item["ground_footprint"]) if item.get("cluster") == "street_unchanged" else None
        weights = warp_upper(body, root, pivot, factors, offset, lift+1)[:, 1]-base_wood[:, 1]
        needed = required_lift(base_wood, weights, guard, soil)
        if needed is None:
            reason = "Expanded low branches cannot retain road/pedestrian headroom."
            continue
        raise_m = max(raise_m, needed)
        if raise_m > guard.settings["maximum_crown_raise_m"]:
            reason = "Expanded crown requires more than the bounded clearance lift."
            continue
        grown_wood = warp_upper(body, root, pivot, factors, offset, lift+raise_m)
        # Recheck the final warped geometry, not an approximate crown envelope.
        check = required_lift(grown_wood, weights, guard, soil)
        if check is None or check > 1e-4:
            reason = "Expanded branch geometry still lacks required headroom."
            continue
        candidate = [(n, p+[0, raise_m, 0]) for n, p in candidate]
        entire_wood = np.concatenate([grown_wood, roots])
        issue = guard.validate_structure(entire_wood, candidate, item)
        if issue:
            reason = issue
            continue
        inherited = {k: v for k, v in previous.items() if k not in
                     ("identity", "position", "street", "support_surface", "growth_strength")}
        # Keep recorded leader anchors in sync for later optional tip additions.
        for key in ("leader_base", "leader_tip"):
            if key in inherited:
                inherited[key] = warp_upper(np.asarray([inherited[key]]), root, pivot,
                                            factors, offset, lift+raise_m)[0].tolist()
        return candidate+[(name, entire_wood)], dict(inherited, growth_strength=1.,
            canopy_resized=True, canopy_dimensions_factors=measured,
            requested_canopy_dimensions=[2., 2., 2.], foliage_preserved=False,
            inherited_foliage_preserved=False, wood_preserved=False, upper_wood_changed=True,
            roots_preserved=True, lower_trunk_preserved_below_m=float(max(root[1]+.85, pivot[1]-.6)),
            canopy_raise_m=float(raise_m), crown_offset_xz_m=offset[[0, 2]].tolist(),
            density_copies=spec["leaf_density_copies"])
    return None, dict(blocked_reason=reason)

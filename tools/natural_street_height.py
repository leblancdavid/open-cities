"""Explicit maximum-height retrofit for reviewed street trees only."""
import numpy as np
import shapely
from shapely.geometry import MultiPoint

from tools.natural_tree_anatomy import natural_wood, surface_clearance


def height_policy(cfg):
    spec = cfg["street_tree_height"]
    value = spec.get("maximum_height_multiplier")
    if type(value) not in (int, float) or not np.isfinite(value) or not .6 <= value <= .9:
        raise ValueError("Invalid street-tree maximum-height multiplier")
    if type(spec.get("triangle_budget")) is not int or not 1000000 <= spec["triangle_budget"] <= 2000000:
        raise ValueError("Invalid street-tree height triangle budget")
    return spec


def height_plan(trees, spec):
    heights = {row["identity"]: float(row["bounds"]["maximum"][1]-row["position"][1])
               for row in trees if row.get("cluster") == "street_unchanged"}
    if not heights or any(not np.isfinite(h) or h <= 0 for h in heights.values()):
        raise ValueError("Street height cap requires valid inherited street-tree heights")
    source_maximum = max(heights.values())
    cap = source_maximum*spec["maximum_height_multiplier"]
    return dict(source_maximum_street_height_m=source_maximum, maximum_street_height_m=cap,
                affected_ids=sorted(key for key, height in heights.items() if height > cap+1e-5))


def capped_foliage(parts, root, cap, guard):
    """Lower blade centers, then keep whole roadside blades above real headroom.

    Blade shape, X/Z position and semantic role stay intact. Sidewalk foliage can
    sit lower than road-overhanging foliage; no road/pedestrian limit is relaxed.
    """
    roles = [(n, p.reshape(-1, 6, 3)) for n, p in parts]
    blades = np.concatenate([p for _, p in roles])
    source = blades.reshape(-1, 3)
    old_height = source[:, 1].max()-root[1]
    centers = blades.mean(axis=1)
    local = blades-centers[:, None, :]
    centers[:, 1] = root[1]+(centers[:, 1]-root[1])*min(1., cap/old_height)
    proposed = centers[:, None, :]+local
    proposed[:, :, 1] -= proposed[:, :, 1].max()-(root[1]+cap-.015)
    boxes = shapely.box(blades[:, :, 0].min(axis=1)-.06, blades[:, :, 2].min(axis=1)-.06,
                         blades[:, :, 0].max(axis=1)+.06, blades[:, :, 2].max(axis=1)+.06)
    foot = MultiPoint(source[:, [0, 2]]).convex_hull.buffer(.06)
    floors = np.full(len(blades), -np.inf)
    for kind, area, headroom, bias in (
            ("road", guard.roads, guard.settings["road_headroom_m"], guard.road_bias),
            ("paving", guard.paving, guard.settings["pedestrian_headroom_m"], guard.paving_bias)):
        overlap = foot.intersection(area)
        if overlap.is_empty:
            continue
        conflict = shapely.intersects(boxes, area)
        support = (guard.surface_height(overlap, kind) if hasattr(guard, "surface_height")
                   else guard.ground_height(overlap)+bias)
        floors[conflict] = np.maximum(floors[conflict], support+headroom+.008)
    lifts = np.maximum(0., floors-proposed[:, :, 1].min(axis=1))
    proposed[:, :, 1] += lifts[:, None]
    if proposed[:, :, 1].max() > root[1]+cap-.005:
        return None, "A road-overhanging blade cannot fit below the requested cap without reducing headroom."
    result, cursor = [], 0
    for name, p in roles:
        count = len(p)
        result.append((name, proposed[cursor:cursor+count].reshape(-1, 3)))
        cursor += count
    return result, None


def cap_street_tree(parts, item, previous, guard, root_mask, anatomy, cap):
    name, old_wood = next((n, p) for n, p in parts if n in ("Scenery_bark", "Vegetation_bark"))
    foliage = [(n, p) for n, p in parts if n != name]
    root = np.asarray(item["position"], dtype=float)
    grown, issue = capped_foliage(foliage, root, cap, guard)
    if issue:
        return None, dict(blocked_reason=issue)
    tail = previous.get("root_vertex_count")
    if type(tail) is not int or not 0 < tail < len(old_wood):
        return None, dict(blocked_reason="Missing reviewed root ownership")
    roots = old_wood[-tail:]
    ring = old_wood[np.arange(14)*6]
    radius = np.linalg.norm(ring-ring.mean(axis=0), axis=1).mean()
    leaves = np.concatenate([p for _, p in grown])
    wood, detail = natural_wood(root, radius, leaves, item["identity"], True, anatomy,
                                clearance_guard=guard, soil=root_mask, upright=True)
    if detail["scaffold_count"] < 3:
        return None, dict(blocked_reason="Fewer than three safe natural scaffold boughs fit under the height cap.")
    if surface_clearance(wood, guard, soil=root_mask) < -1e-5:
        return None, dict(blocked_reason="Capped trunk cannot retain existing street clearance.")
    if surface_clearance(leaves, guard, .06) < -1e-5:
        return None, dict(blocked_reason="Capped foliage cannot retain existing wind-aware street clearance.")
    full_wood = np.concatenate([wood, roots])
    if full_wood[:, 1].max()-root[1] > cap+1e-5:
        return None, dict(blocked_reason="Natural scaffold exceeds the requested maximum height.")
    if not root_mask.buffer(1e-5).covers(MultiPoint(
            wood[wood[:, 1] < root[1]+.5][:, [0, 2]]).convex_hull):
        return None, dict(blocked_reason="Capped trunk exceeds the inherited soil support.")
    issue = guard.validate_structure(full_wood, grown, item)
    if issue:
        return None, dict(blocked_reason=issue)
    inherited = {k: v for k, v in previous.items() if k not in
        ("identity", "position", "street", "support_surface", "growth_strength")}
    inherited.update(detail)
    inherited.update(growth_strength=1., street_height_capped=True, foliage_preserved=False,
        canopy_dimensions_preserved=False, canopy_width_preserved=True, roots_preserved=True,
        height_before_m=float(max(old_wood[:, 1].max(),
            max(p[:, 1].max() for _, p in foliage))-root[1]),
        height_after_m=float(max(full_wood[:, 1].max(), leaves[:, 1].max())-root[1]),
        maximum_street_height_m=float(cap), source_wood_stretched=False)
    return grown+[(name, full_wood)], inherited

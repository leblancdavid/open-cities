"""Small additive leaf sprays covering exposed reviewed upper tree leaders."""
import hashlib

import numpy as np
import shapely
from shapely.geometry import Polygon

from tools.natural_canopy import leaf_cloud


def tip_policy(cfg):
    spec = cfg["tip_foliage"]
    for key, low, high in (("sprays_per_tip", 2, 4), ("leaves_per_spray", 20, 70),
                           ("triangle_budget", 300000, 600000)):
        if type(spec.get(key)) is not int or not low <= spec[key] <= high:
            raise ValueError("Invalid bounded tip-foliage profile: "+key)
    pair = spec.get("spray_radius_m")
    if (not isinstance(pair, list) or len(pair) != 2
            or any(type(v) not in (int, float) or not np.isfinite(v) for v in pair)
            or not .1 <= pair[0] <= pair[1] <= .55):
        raise ValueError("Invalid tip foliage radius")
    return spec


def cover_tip(parts, item, spec, previous, guard):
    wood_names = ("Scenery_bark", "Vegetation_bark")
    leaf_parts = sorted(((name, p) for name, p in parts if name not in wood_names),
                        key=lambda row: row[0])
    if not previous.get("flat_trunk_cap_removed") or not previous.get("leader_tip"):
        return None, dict(blocked_reason="No reviewed continuous leader to cover.")
    leaves = np.concatenate([p for _, p in leaf_parts])
    low, high = leaves.min(axis=0), leaves.max(axis=0)
    base, tip = np.asarray(previous["leader_base"]), np.asarray(previous["leader_tip"])
    rng = np.random.default_rng(int(hashlib.sha256((item["identity"]+"/tip_foliage").encode()).hexdigest()[:16], 16))
    radius = float(np.clip(previous["collar_radius_m"]*.9, *spec["spray_radius_m"]))
    # Preserve the authored blade dimensions by reusing complete existing blades.
    # Positioning is additive; never clip/scale old foliage to make a tuft fit.
    blades = np.concatenate([p.reshape(-1, 6, 3) for _, p in leaf_parts])
    offsets = blades-blades.mean(axis=1)[:, None, :]
    envelope = Polygon(item["canopy_footprint"]).buffer(-.06001)
    additions = {name: [] for name, _ in leaf_parts}
    for index, t in enumerate(np.linspace(.72, 1., spec["sprays_per_tip"])):
        center = base+(tip-base)*t
        center[1] -= radius*.10
        # Irregular folded sprays supply bounded centers; the final blades are
        # copied from the inherited kit to retain the exact leaf-size palette.
        cloud = leaf_cloud(center, [radius, radius*.65, radius],
                           spec["leaves_per_spray"], rng, [.08, .13]).reshape(-1, 6, 3)
        for j, point in enumerate(cloud.mean(axis=1)):
            blade = offsets[int(rng.integers(len(offsets)))]
            # Shift a whole blade inward if necessary, keeping the old crown
            # width/height extrema and the existing wind-displaced reservation.
            point = np.minimum(np.maximum(point, low-blade.min(axis=0)), high-blade.max(axis=0))
            candidate = point+blade
            if not shapely.covers(envelope, shapely.points(candidate[:, 0], candidate[:, 2])).all():
                continue
            role = leaf_parts[(index+j) % len(leaf_parts)][0]
            additions[role].append(candidate)
    count = sum(len(p) for p in additions.values())
    if count < spec["leaves_per_spray"]:
        return None, dict(blocked_reason="Too little safe space for a bounded leaf tuft inside the existing crown.")
    result = [(name, np.concatenate([p, *additions[name]]) if additions[name] else p)
              for name, p in leaf_parts]
    result += [(name, p) for name, p in parts if name in wood_names]
    raise_m, reason = guard.crown_raise([(name, p) for name, p in result if name not in wood_names], item)
    if reason or raise_m > 1e-5:
        return None, dict(blocked_reason=reason or "Tip foliage would require changing inherited headroom.")
    inherited = {k: v for k, v in previous.items() if k not in
                 ("identity", "position", "street", "support_surface", "growth_strength", "foliage_preserved")}
    return result, dict(inherited, growth_strength=1., foliage_preserved=False,
        inherited_foliage_preserved=True, wood_preserved=True, tip_foliage_added=True,
        added_leaf_count=count, tip_spray_radius_m=radius)

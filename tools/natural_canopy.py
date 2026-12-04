"""Leaf-spray crowns and softer shared tree wood, with existing roots retained."""
import argparse

import numpy as np

from tools.natural_props import tapered_segment, values
from tools.natural_planting import rng


def canopy_policy(cfg):
    spec = cfg["canopy"]
    for key, low, high in (("width_range", 1, 1.4), ("leaf_count_range", 150, 2000),
                          ("spray_count_range", 12, 32), ("leaf_half_length_m", .035, .15)):
        value = spec.get(key)
        if (not isinstance(value, list) or len(value) != 2
                or any(type(v) not in (int, float) or not np.isfinite(v) for v in value)
                or not low <= value[0] <= value[1] <= high):
            raise ValueError("Invalid canopy profile: "+key)
    for key in ("leaf_count_range", "spray_count_range"):
        if any(type(v) is not int for v in spec[key]):
            raise ValueError("Canopy budgets must be integers")
    if not isinstance(spec.get("bark_material"), str):
        raise ValueError("Canopy requires a registered bark material")
    from tools.surface_materials import validate_selection
    validate_selection({"bark": dict(material=spec["bark_material"], strength=.85)})
    return spec


def tube_sections(points):
    """Decode the known kit's cap centres/rings; never infer arbitrary bark."""
    p = np.asarray(points)
    cursor, sections = 0, []
    while cursor < len(p):
        if cursor+72 > len(p):
            raise ValueError("Unsupported tree tube topology")
        a, b = p[cursor+6], p[cursor+9]
        stop = cursor
        while stop+12 <= len(p) and np.allclose(p[stop+6], a, atol=1e-7, rtol=0) and np.allclose(
                p[stop+9], b, atol=1e-7, rtol=0):
            stop += 12
        sides = (stop-cursor)//12
        if sides not in (6, 7, 9):
            raise ValueError("Unsupported tree ring tessellation")
        section = p[cursor:stop].reshape(sides, 12, 3)
        sections.append((a.copy(), b.copy(), section[:, 0].copy(), section[:, 10].copy()))
        cursor = stop
    return sections


def soften_wood(points, root_count, identity):
    """Resample body tubes with subtle curvature/radius irregularity; roots exact."""
    tail_count = root_count*168  # Two seven-sided shared segments per root.
    body = points[:-tail_count] if tail_count else points
    tail = points[-tail_count:] if tail_count else np.empty((0, 3))
    sections = tube_sections(body)
    result = []
    ends = []
    for index, (a, b, ring_a, ring_b) in enumerate(sections):
        choice = values(identity+f"/wood/{index}")
        axis = b-a
        length = np.linalg.norm(axis)
        if length < 1e-6:
            raise ValueError("Collapsed tree body segment")
        axis /= length
        lateral = np.cross(axis, [1, 0, 0] if abs(axis[0]) < .9 else [0, 0, 1])
        lateral /= np.linalg.norm(lateral)
        # Fourier ellipse fit removes the conspicuous six/nine-sided cylinder.
        old_angles = np.arange(len(ring_a))*np.pi*2/len(ring_a)
        basis = np.stack([np.cos(old_angles), np.sin(old_angles)], axis=1)
        fit_a = np.linalg.lstsq(basis, ring_a-a, rcond=None)[0]
        fit_b = np.linalg.lstsq(basis, ring_b-b, rcond=None)[0]
        sides = 14 if index < 2 else 10
        angles = np.arange(sides)*np.pi*2/sides
        new_basis = np.stack([np.cos(angles), np.sin(angles)], axis=1)
        rings, centers = [], []
        for t in (0., 1/3, 2/3, 1.):
            center = a+(b-a)*t+lateral*np.sin(np.pi*t)*min(.035, length*.025)*(choice[0]-.5)
            radial = new_basis @ (fit_a*(1-t)+fit_b*t)
            # Rib modulation fades at joins, avoiding discontinuous limb seams.
            modulation = 1+np.sin(np.pi*t)*.035*np.sin(angles*3+choice[1]*6)
            rings.append(center+radial*modulation[:, None])
            centers.append(center)
        for lower, upper in zip(rings, rings[1:]):
            for side in range(sides):
                nxt = (side+1) % sides
                result.extend(([lower[side], lower[nxt], upper[nxt]],
                               [lower[side], upper[nxt], upper[side]]))
        for side in range(sides):
            nxt = (side+1) % sides
            result.extend(([a, rings[0][nxt], rings[0][side]],
                           [b, rings[-1][side], rings[-1][nxt]]))
        ends.append(b)
    return np.concatenate([np.asarray(result).reshape(-1, 3), tail]), np.asarray(ends)


def leaf_cloud(center, radii, count, random, length_range):
    """Explicit folded blades in a spray volume. No opaque crown solid/alpha."""
    points = []
    for _ in range(count):
        direction = random.normal(size=3)
        direction /= np.linalg.norm(direction)
        position = center+direction*radii*random.uniform(.35, 1.)**(1/3)
        yaw = random.uniform(0, np.pi*2)
        along = np.array([np.cos(yaw), random.uniform(-.35, .35), np.sin(yaw)])
        along /= np.linalg.norm(along)
        across = np.cross(along, [0, 1, 0])
        across /= np.linalg.norm(across)
        pitch = random.uniform(-1.4, 1.4)
        across = across*np.cos(pitch)+np.cross(along, across)*np.sin(pitch)
        length = random.uniform(*length_range)
        width = length*random.uniform(.35, .53)
        normal = np.cross(along, across)
        stem, tip = position-along*length, position+along*length
        left, right = position+across*width, position-across*width
        # Two folded halves allow twice the leaf coverage at the same budget.
        left += normal*length*.09
        right += normal*length*.09
        points.extend(((stem, left, tip), (stem, tip, right)))
    return np.asarray(points).reshape(-1, 3)


def natural_crown(parts, item, strength, spec, root_count):
    key = item["identity"]
    leaves = sorted(((name, p) for name, p in parts if name not in ("Vegetation_bark", "Scenery_bark")),
                    key=lambda part: part[0])
    wood = next((name, p) for name, p in parts if name in ("Vegetation_bark", "Scenery_bark"))
    points = np.concatenate([p for _, p in leaves])
    lo, hi = points.min(axis=0), points.max(axis=0)
    center, half = (lo+hi)/2, (hi-lo)/2
    random = rng(key+"/leaf_canopy_v1")
    desired = random.uniform(*spec["width_range"])
    width = 1+(desired-1)*strength
    half *= [width, .76, width]
    center[1] -= (hi[1]-lo[1])*.035
    bounds_min, bounds_max = center-half, center+half
    # Leaf-count budget follows projected crown area; the count is per tree.
    count = int(np.clip(4*half[0]*half[2]*290+320, *spec["leaf_count_range"]))
    blade_scale = float(np.clip(min(half[0], half[2])/.60, .4, 1.))
    blade_lengths = [value*blade_scale for value in spec["leaf_half_length_m"]]
    sprays = int(random.integers(spec["spray_count_range"][0], spec["spray_count_range"][1]+1))
    wood_points, attachments = soften_wood(wood[1], root_count, key)
    attachments = attachments[attachments[:, 1] > lo[1]-.35]
    if not len(attachments):
        raise ValueError("Canopy has no supporting upper branch")
    result = {name: [] for name, _ in leaves}
    twigs = []
    for index in range(sprays):
        # Clustered, uneven branch masses, not a regular sphere/ring of solids.
        angle = index*2.399963229728653+random.uniform(-.5, .5)
        distance = random.uniform(.25, .82)
        local = np.array([np.cos(angle)*distance, random.uniform(-.57, .57),
                          np.sin(angle)*distance])
        location = center+local*half
        radii = half*random.uniform(.18, .32, 3)
        location = np.clip(location, bounds_min+radii*.7, bounds_max-radii*.7)
        number = count//sprays+(1 if index < count % sprays else 0)
        cloud = leaf_cloud(location, radii, number, random, blade_lengths)
        # Finite bounds are also used by the separate clearance/reservation pass.
        cloud = np.clip(cloud, bounds_min, bounds_max)
        roles = list(result)
        if index < len(roles):
            role = roles[index]  # Every inherited semantic surface stays active.
        elif any("light" in role for role in roles) and local[1] > .2:
            role = next(role for role in roles if "light" in role)
        elif any("dark" in role for role in roles) and local[1] < -.15:
            role = next(role for role in roles if "dark" in role)
        else:
            role = roles[index % len(roles)]
        result[role].append(cloud)
        start = min(attachments, key=lambda p: np.linalg.norm(p-location))
        if np.linalg.norm(start-location) > .035:
            radius = min(.018, max(.004, max(radii)*.035))
            twigs.append(tapered_segment(start, location, radius, radius*.22, 6))
    if twigs:
        tail = root_count*168
        wood_points = (np.concatenate([wood_points[:-tail], *twigs, wood_points[-tail:]])
                       if tail else np.concatenate([wood_points, *twigs]))
    # At zero expansion, preserve the existing full-tree bound despite tiny
    # changes from smoother ring interpolation. Roots remain bit-for-bit exact.
    if strength == 0:
        old_points = np.concatenate([p for _, p in parts])
        tail = root_count*168
        if tail:
            wood_points[:-tail] = np.clip(wood_points[:-tail], old_points.min(axis=0), old_points.max(axis=0))
        else:
            wood_points = np.clip(wood_points, old_points.min(axis=0), old_points.max(axis=0))
    result = [(name, np.concatenate(clouds)) for name, clouds in result.items()]
    result.append((wood[0], wood_points))
    return result, dict(width_factor=width, requested_width_factor=desired,
        growth_strength=strength, leaf_count=count, sprays=sprays,
        roots_preserved=root_count, opaque_crown_solids=0)


if __name__ == "__main__":
    from tools.natural_bulk import build
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.city, args.output, canopy=True)
    print(f"Leaf-spray crowns: {len(report['objects'])} trees / {report['natural_triangles']} triangles")

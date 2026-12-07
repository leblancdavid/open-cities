"""Bounded inferred building foundations on DEM slopes, within mapped footprints.

Not engineering, basement, entrance, stair or access reconstruction.
"""
from collections import Counter
import hashlib
import math
import re

import numpy as np


def foundation_stem(identity):
    return "foundation_"+re.sub(r"[^A-Za-z0-9_]", "_", identity)


def passage_foundation_mesh(identity):
    suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    return f"Foundation_concrete_passage_{suffix}"


def isolate_passage_candidates(surfaces, report):
    """Give foundations at mapped passage candidates replaceable mesh identities."""
    candidates = {identity for row in report.get("skipped", [])
                  if row.get("reason", "").startswith("Building passage:")
                  for identity in row.get("affected_buildings", [])}
    if not candidates:
        return surfaces, {}
    stem_counts = Counter(foundation_stem(row["id"]) for row in report["buildings"])
    by_stem = {foundation_stem(row["id"]): row for row in report["buildings"]
               if row["id"] in candidates and row.get("foundation") and stem_counts[foundation_stem(row["id"])] == 1}
    output, roles = [], {}
    for name, vertices, color, inferred in surfaces:
        stem, _, face = name.rpartition("_")
        building = by_stem.get(stem) if face.isdigit() else None
        if building is not None:
            foundation = building["foundation"]
            name = passage_foundation_mesh(building["id"])
            foundation["scene_mesh"] = name
            roles[name] = [foundation["material_role"]]
        output.append((name, vertices, color, inferred))
    return output, roles


def passage_foundation(data, building):
    """Replay the original, independently owned foundation against its frozen DEM."""
    from tools.terrain_elevation import SupportGrid, settings

    terrain = data.get("terrain", {})
    cfg = settings()
    foundation = building["foundation"]
    name = passage_foundation_mesh(building["id"])
    if (terrain.get("status") != "applied" or terrain.get("capability") != cfg["capability"] or
            foundation.get("scene_mesh") != name):
        raise ValueError("Splitting a DEM foundation requires its own generated passage candidate mesh.")
    grid = SupportGrid(terrain["support_grid"])
    floor, faces, expected = generate(building, grid, foundation["terrain_min_y"], foundation["terrain_max_y"], cfg)
    if foundation != dict(expected, scene_mesh=name) or any(p[1] != floor for p in building["footprint"]):
        raise ValueError("The inherited foundation no longer matches its generated support.")
    return grid, cfg, faces


def edge_samples(a, b, grid):
    """Include every support-plane change along the original footprint edge."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    times = {0.0, 1.0}
    for start, end, origin in ((a[0], b[0], grid.x0), (a[1], b[1], grid.z0),
                                (a.sum(), b.sum(), grid.x0+grid.z0)):
        if abs(end-start) < 1e-9:
            continue
        low, high = sorted((start, end))
        for index in range(math.floor((low-origin)/grid.spacing)+1,
                           math.ceil((high-origin)/grid.spacing)):
            t = (origin+index*grid.spacing-start)/(end-start)
            if 1e-8 < t < 1-1e-8:
                times.add(float(t))
    return [a+(b-a)*t for t in sorted(times)]


def generate(building, grid, terrain_min, terrain_max, cfg):
    relief = terrain_max-terrain_min
    if relief > min(cfg["maximum_building_relief_m"], building["height_m"]*.4):
        raise ValueError("Building foundation relief requires review: "+building["id"])
    spec = cfg["foundations"]
    floor = terrain_max+spec["floor_clearance_m"]
    bottom = terrain_min-spec["burial_m"]
    ring = [(p[0], p[2]) for p in building["footprint"]]
    faces = []
    stem = foundation_stem(building["id"])
    for a, b in zip(ring, ring[1:]+ring[:1]):
        points = edge_samples(a, b, grid)
        for p, q in zip(points, points[1:]):
            if np.linalg.norm(q-p) < 1e-7:
                continue
            py, qy = grid.height(*p)-spec["burial_m"], grid.height(*q)-spec["burial_m"]
            face = [[p[0], py, p[1]], [p[0], floor, p[1]],
                    [q[0], floor, q[1]], [q[0], qy, q[1]]]
            faces.append((f"{stem}_{len(faces)}", face, spec["color"], True))
    return floor, faces, dict(
        kind=spec["capability"], floor_y=floor, collision_bottom_y=bottom,
        terrain_min_y=terrain_min, terrain_max_y=terrain_max,
        max_exposed_height_m=floor-terrain_min, burial_m=spec["burial_m"],
        material_role=spec["material_role"], footprint_policy="within_source_footprint",
        evidence="DEM support; foundation design inferred", engineering_verified=False,
        entrances_inferred=False)

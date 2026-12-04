"""Bounded organic mesh variation for the shared vegetation/riverbank kits.

Explicit offline visual retrofit; no placement, species or terrain inference.
"""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil

import numpy as np

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_package import asset_path, digest, validate
from tools.city_surface_materials import eligible
from tools.gltf_mesh import set_mesh
from tools.reconstruct import ROOT, read_json, write_json
from tools.scenery_materials import audit, rebase_scene_paths
from tools.surface_policy import signature


ROLES = {
    "Vegetation_bark": "bark",
    **{f"Vegetation_{r}": "leaf" for r in ("leaf", "leaf_light", "leaf_dark")},
    "Scenery_bark": "bark",
    **{f"Scenery_leaf{i}": "leaf" for i in range(3)},
    **{f"Riverfront_{r}": "leaf" for r in ("shrub", "leaf")},
    **{f"Riverfront_{r}": "rock" for r in ("rock", "rock_light")},
    **{f"Riverfront_{r}": "grass" for r in ("grass", "gold")},
}


def values(identity):
    return np.frombuffer(hashlib.sha256(identity.encode()).digest(), dtype=np.uint8)/255


def components(positions, indices):
    """Weld duplicate face vertices to find independent authored solids."""
    unique, inverse = np.unique(np.round(positions, 5), axis=0, return_inverse=True)
    parents = list(range(len(unique)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for tri in inverse[indices.reshape(-1, 3)]:
        a = root(int(tri[0]))
        for b in tri[1:]:
            parents[root(int(b))] = a
    groups = {}
    for i, vertex in enumerate(inverse):
        groups.setdefault(root(int(vertex)), []).append(i)
    return [np.array(ids) for ids in groups.values()]


def organic(points, identity, role, anchor=None):
    """Shrink within the original solid's bounds; preserve its bottom support."""
    p = np.asarray(points, dtype=float)
    lo, hi = p.min(axis=0), p.max(axis=0)
    center = (lo+hi)/2
    half = np.maximum((hi-lo)/2, 1e-6)
    v = (p-center)/half
    r = values(identity)
    if role == "bark":
        # Trunk and crown share the same height choice, avoiding floating crowns.
        p = p.copy()
        p[:, 1] = anchor[1]+(p[:, 1]-anchor[1])*(.72+.28*r[0])
        return p
    angle = np.arctan2(v[:, 2], v[:, 0])
    latitude = v[:, 1]
    # Coherent lobes, not independent vertex noise; welded seams stay welded.
    wave = (np.sin(angle*(3+int(r[3]*3))+r[4]*6+latitude*2)
            *np.cos(latitude*3+r[5]*6))
    radial = .80+.16*wave
    scale = np.array([.68+.30*r[6], .60+.38*r[7], .68+.30*r[8]])
    if role == "grass":
        radial = .90+.08*wave
        scale[1] = .52+.46*r[7]
    q = center+v*half*radial[:, None]*scale
    # Bottom stays rooted, while upper profiles vary. Never exceed old bounds.
    q[:, 1] = lo[1]+(q[:, 1]-q[:, 1].min())*(
        (hi[1]-lo[1])*scale[1]/max(np.ptp(q[:, 1]), 1e-6))
    if anchor is not None:
        q[:, 1] = anchor[1]+(q[:, 1]-anchor[1])*(.72+.28*r[0])
    return q


def normals(positions, indices, smooth):
    tri = indices.reshape(-1, 3)
    face = np.cross(positions[tri[:, 1]]-positions[tri[:, 0]],
                    positions[tri[:, 2]]-positions[tri[:, 0]])
    result = np.zeros_like(positions)
    if smooth:
        _, inverse = np.unique(np.round(positions, 5), axis=0, return_inverse=True)
        accumulated = np.zeros((inverse.max()+1, 3))
        for corner in range(3):
            np.add.at(accumulated, inverse[tri[:, corner]], face)
        result = accumulated[inverse]
    else:
        for corner in range(3):
            np.add.at(result, tri[:, corner], face)
    return result/np.maximum(np.linalg.norm(result, axis=1)[:, None], 1e-12)


def leaf_sprays(shell, identity, count=None):
    """Small folded lanceolate leaves, opaque geometry rather than alpha cards."""
    rng = np.random.default_rng(int(hashlib.sha256(identity.encode()).hexdigest()[:16], 16))
    lo, hi = shell.min(axis=0), shell.max(axis=0)
    span = hi-lo
    # Finite density and leaf dimensions in metres; small shrubs need fewer leaves.
    if count is None:
        count = min(440, max(120, int(np.prod(span)**(2/3)*130)))
    if type(count) is not int or not 1 <= count <= 440:
        raise ValueError("Leaf spray count must be 1–440")
    triangles = shell.reshape(-1, 3, 3)
    areas = np.linalg.norm(np.cross(triangles[:, 1]-triangles[:, 0],
                                    triangles[:, 2]-triangles[:, 0]), axis=1)
    if areas.sum() < 1e-8:
        return np.empty((0, 3))
    chosen = rng.choice(len(triangles), count, p=areas/areas.sum())
    result = []
    for index in chosen:
        tri = triangles[index]
        weights = rng.dirichlet([1, 1, 1])
        center = weights @ tri
        direction = rng.normal(size=3)
        direction /= np.linalg.norm(direction)
        cross = np.cross(direction, [0, 1, .1])
        cross /= max(np.linalg.norm(cross), 1e-8)
        length = min(.16, max(.045, span.max()*.075))*rng.uniform(.7, 1.25)
        width = length*rng.uniform(.30, .48)
        tip, stem = center+direction*length, center-direction*length
        left, right = center+cross*width, center-cross*width
        ridge = center+np.cross(direction, cross)*length*.13
        for face in ((stem, left, ridge), (left, tip, ridge),
                     (tip, right, ridge), (right, stem, ridge)):
            result.extend(np.clip(face, lo, hi))
    return np.asarray(result)


def vary_scene(gltf, buffers, identity):
    offsets = node_offsets(gltf)
    meshes, anchors = [], []
    for i, node in enumerate(gltf["nodes"]):
        role = ROLES.get(node.get("name"))
        if not role:
            continue
        mesh = gltf["meshes"][node["mesh"]]
        if len(mesh["primitives"]) != 1:
            raise ValueError("Natural kit requires one primitive per semantic mesh")
        primitive = mesh["primitives"][0]
        if not eligible(gltf["materials"][primitive["material"]]):
            continue  # Authored textures/custom finishes are not ours to reshape.
        if set(primitive["attributes"]) != {"POSITION", "NORMAL"} or primitive.get("mode", 4) != 4:
            raise ValueError("Authored/unsupported natural mesh attributes require review")
        p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[i]
        ids = accessor(gltf, buffers, primitive["indices"]).reshape(-1).astype(int)
        groups = components(p, ids)
        meshes.append((node, role, p, ids, groups, offsets[i]))
        if role == "bark":
            for group in groups:
                lo, hi = p[group].min(axis=0), p[group].max(axis=0)
                anchors.append(np.array([(lo[0]+hi[0])/2, lo[1], (lo[2]+hi[2])/2]))
    records = []
    for node, role, p, ids, groups, offset in meshes:
        q = p.copy()
        sprays = []
        for group in groups:
            center = (p[group].min(axis=0)+p[group].max(axis=0))/2
            anchor = min(anchors, key=lambda a: np.linalg.norm((a-center)[[0, 2]])) if (
                anchors and role in ("bark", "leaf")) else None
            # Geometry-derived legacy identity is retained in the report, never
            # processing order or spawn position. New exports can pass source IDs.
            key = identity+"/"+repr(np.round(anchor if anchor is not None else center, 4).tolist())
            q[group] = organic(p[group], key, role, anchor)
            if role == "leaf":
                # Shared exporters use duplicated triangle vertices. Refuse an
                # unsupported topology rather than guessing a leaf shell.
                membership = np.zeros(len(p), dtype=bool)
                membership[group] = True
                triangles = ids.reshape(-1, 3)
                shell = q[triangles[membership[triangles].all(axis=1)]].reshape(-1, 3)
                sprays.append(leaf_sprays(shell, key))
                center = (q[group].min(axis=0)+q[group].max(axis=0))/2
                q[group] = center+(q[group]-center)*.87
            records.append(dict(mesh=node["name"], identity=key, role=role))
        if sprays:
            extra = np.concatenate(sprays)
            ids = np.concatenate([ids, np.arange(len(q), len(q)+len(extra))])
            q = np.concatenate([q, extra])
        set_mesh(gltf, node["name"], q-offset, normals(q, ids, role in ("leaf", "grass")), ids)
        material = gltf["materials"][gltf["meshes"][node["mesh"]]["primitives"][0]["material"]]
        color = material.get("pbrMetallicRoughness", {}).get("baseColorFactor")
        if color and role in ("leaf", "grass"):
            rgb = np.array(color[:3])
            # Less candy-green, without imposing a regional species palette.
            color[:3] = (rgb*.80+rgb.mean()*.12).tolist()
    return records


def tapered_segment(start, end, radius, tip_radius, sides=9):
    """Capped, non-degenerate branch segment; bark remains a static kit role."""
    start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
    axis = end-start
    if np.linalg.norm(axis) < 1e-6 or min(radius, tip_radius) <= 0:
        raise ValueError("Branch dimensions must be positive")
    axis /= np.linalg.norm(axis)
    u = np.cross(axis, [0, 1, 0] if abs(axis[1]) < .95 else [1, 0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    angles = np.arange(sides)*np.pi*2/sides
    ring = np.cos(angles)[:, None]*u+np.sin(angles)[:, None]*v
    a, b = start+ring*radius, end+ring*tip_radius
    faces = []
    for i in range(sides):
        j = (i+1) % sides
        faces.extend(([a[i], a[j], b[j]], [a[i], b[j], b[i]],
                      [start, a[j], a[i]], [end, b[i], b[j]]))
    return np.asarray(faces).reshape(-1, 3)


def branching_tree(trunk, crowns, identity):
    """Tapered trunk and asymmetric forks inside the inherited tree envelope."""
    lo, hi = trunk.min(axis=0), trunk.max(axis=0)
    root = (lo+hi)/2
    root[1] = lo[1]
    height = hi[1]-lo[1]
    r = values(identity)
    radius = min((hi-lo)[[0, 2]])*.5*(.52+.44*r[0])
    if radius < .005 or height < .25:
        raise ValueError("Unsupported trunk dimensions require review")
    # Bend stays inside the old trunk footprint, including the tapered tube.
    bend = np.array([r[1]-.5, 0, r[2]-.5])*radius*.5
    shoulder = root+[0, height*.60, 0]+bend
    top = root+[0, height, 0]+bend*.6
    geometry = [tapered_segment(root, shoulder, radius, radius*.67),
                tapered_segment(shoulder, top, radius*.67, radius*.28)]
    extent = np.concatenate([trunk, *crowns])
    minimum, maximum = extent.min(axis=0), extent.max(axis=0)
    crown_lo = np.concatenate(crowns).min(axis=0)
    crown_hi = np.concatenate(crowns).max(axis=0)
    crown_center = (crown_lo+crown_hi)/2
    crown_half = (crown_hi-crown_lo)/2
    segments = []
    count = 3+int(r[3]*4)
    for i in range(count):
        choice = values(identity+f"/branch/{i}")
        angle = (i/count+choice[0]*.24)*np.pi*2+r[4]*6
        start = root+[0, height*(.48+.39*choice[1]), 0]+bend*.7
        target = crown_center+np.array([
            np.cos(angle)*crown_half[0]*(.55+.24*choice[2]),
            -crown_half[1]*(.30+.38*choice[3]),
            np.sin(angle)*crown_half[2]*(.55+.24*choice[2])])
        branch_radius = radius*(.24+.22*choice[4])
        # Reserve tube width; no point grows beyond the inherited whole tree.
        target = np.clip(target, minimum+branch_radius*2, maximum-branch_radius*2)
        target[1] = max(target[1], start[1]+height*.10)
        joint = start+(target-start)*(.48+.16*choice[5])
        joint[1] -= height*.05
        geometry.extend((tapered_segment(start, joint, branch_radius, branch_radius*.65, 7),
                         tapered_segment(joint, target, branch_radius*.65, branch_radius*.18, 7)))
        # A smaller lateral twig grows from each parent branch, not from mid-air.
        twig = joint+(target-joint)*.65+np.array([
            -np.sin(angle)*crown_half[0]*.19, height*.12,
            np.cos(angle)*crown_half[2]*.19])
        twig = np.clip(twig, minimum+branch_radius, maximum-branch_radius)
        geometry.append(tapered_segment(joint, twig, branch_radius*.47, branch_radius*.10, 6))
        segments.append(dict(start=start.tolist(), joint=joint.tolist(), end=target.tolist(),
                             twig_end=twig.tolist(), radius_m=float(branch_radius)))
    vertices = np.concatenate(geometry)
    # Tilted root rings must not penetrate inherited support.
    vertices[:, 1] = np.maximum(vertices[:, 1], minimum[1])
    if (vertices.min(axis=0) < minimum-1e-6).any() or (vertices.max(axis=0) > maximum+1e-6).any():
        raise ValueError("Branching exceeded inherited tree envelope; review required")
    return vertices, dict(identity=identity, root=root.tolist(), radius_m=float(radius),
                         bounds=dict(minimum=minimum.tolist(), maximum=maximum.tolist()),
                         branches=segments)


def branch_scene(gltf, buffers, identity):
    """Upgrade revision-two natural meshes, without redoing rocks or crowns."""
    offsets = node_offsets(gltf)
    meshes, trunks, crowns = [], [], []
    for index, node in enumerate(gltf["nodes"]):
        role = ROLES.get(node.get("name"))
        if role not in ("leaf", "bark"):
            continue
        mesh = gltf["meshes"][node["mesh"]]
        if len(mesh["primitives"]) != 1:
            raise ValueError("Branching requires known single-material kit meshes")
        primitive = mesh["primitives"][0]
        if not eligible(gltf["materials"][primitive["material"]]):
            continue
        if set(primitive["attributes"]) != {"POSITION", "NORMAL"}:
            raise ValueError("Authored branching mesh needs review")
        p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]
        ids = accessor(gltf, buffers, primitive["indices"]).reshape(-1).astype(int)
        groups = components(p, ids)
        meshes.append((node, role, p, ids, groups, offsets[index]))
        for group in groups:
            if role == "bark":
                trunks.append((p[group], node["name"]))
            elif len(group) > 24:
                crowns.append(p[group])
    records = []
    for node, role, p, ids, groups, offset in meshes:
        if role == "bark":
            geometry = []
            for group in groups:
                trunk = p[group]
                center = (trunk.min(axis=0)+trunk.max(axis=0))/2
                nearby = [c for c in crowns if np.allclose(center, min(
                    ((t.min(axis=0)+t.max(axis=0))/2 for t, _ in trunks),
                    key=lambda a: np.linalg.norm((a-(c.min(axis=0)+c.max(axis=0))/2)[[0, 2]])))]
                if not nearby:
                    raise ValueError("No supported canopy associated with trunk")
                key = identity+"/"+repr(np.round(center, 4).tolist())
                vertices, record = branching_tree(trunk, nearby, key)
                geometry.append(vertices)
                records.append(dict(record, mesh=node["name"], role="branching_tree"))
            q = np.concatenate(geometry)
            ids = np.arange(len(q))
        else:
            q = p.copy()
            leaves = 0
            for group in groups:
                # Revision-two folded leaves have twelve duplicated vertices.
                # Crown core solids remain unchanged, as do their support/shape.
                if len(group) != 12:
                    continue
                center = (p[group].min(axis=0)+p[group].max(axis=0))/2
                choice = values(identity+"/leaf/"+repr(np.round(center, 5).tolist()))
                scale = .42+.58*choice[0]
                # Independent width/length proportion changes without growth.
                q[group] = center+(p[group]-center)*np.array([scale, .60+.40*choice[1], scale])
                leaves += 1
            records.append(dict(mesh=node["name"], role="leaf_sizes", varied_leaves=leaves))
        set_mesh(gltf, node["name"], q-offset, normals(q, ids, True), ids)
    return records


def build(city_path, output, branching=False):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new separate natural-prop package")
    if branching:
        if city.get("natural_branching"):
            raise ValueError("Branching visual retrofit already applied")
        if not city.get("natural_props"):
            raise ValueError("Branching requires a reviewed revision-two natural-prop package")
        previous = read_json(asset_path(city_path, city["natural_props"]))
        if previous.get("revision") != 2 or previous.get("kind") != "BOUNDED_NATURAL_PROP_VARIATION":
            raise ValueError("Unsupported natural-prop revision for branching")
    elif city.get("natural_props"):
        raise ValueError("Natural-prop retrofit already applied")
    folder = "natural_branching" if branching else "natural_props"
    result = copy.deepcopy(city)
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    records, cache, triangle_count = [], {}, 0
    for old, entry in zip(city.get("visual_layers", []), result.get("visual_layers", [])):
        relative = old["scene"]
        if branching and relative not in previous["scenes"].values():
            continue
        if not relative.endswith(".gltf"):
            continue
        if relative not in cache:
            gltf, buffers = load_scene(asset_path(city_path, relative))
            if not gltf.get("asset", {}).get("generator", "").startswith("Open Corners"):
                continue
            rows = (branch_scene if branching else vary_scene)(gltf, buffers, relative)
            if not rows:
                continue
            triangle_count += sum(gltf["accessors"][primitive["indices"]]["count"]//3
                                  for node in gltf["nodes"] if node.get("name") in ROLES
                                  for primitive in gltf["meshes"][node["mesh"]]["primitives"])
            if triangle_count > 300000:
                raise ValueError("Natural visual triangle budget exceeded; review required")
            target = folder+"/"+hashlib.sha256(relative.encode()).hexdigest()[:20]+".gltf"
            write_json(output/target, gltf)
            result["files"][target] = digest(output/target)
            cache[relative] = target
            records.extend(rows)
        entry["scene"] = cache[relative]
    if not records:
        raise ValueError("No supported shared natural-prop layers; selection unchanged")
    rebase_scene_paths(output, city, result, folder+"/inherited_finish.json")
    report = dict(schema_version=1, kind="BOUNDED_BRANCHING_VARIATION" if branching else "BOUNDED_NATURAL_PROP_VARIATION",
                  revision=3 if branching else 2,
                  source_manifest_sha256=digest(city_path), objects=records,
                  natural_triangles=triangle_count, triangle_budget=300000,
                  scenes=cache, collision_changed=False, placements_changed=False,
                  terrain_changed=False, inferred_art=True,
                  identity_policy="Inherited scene and local authored solid/trunk anchor; recorded, order independent. Not source-ID migration across fresh regenerated legacy kits.")
    write_json(output/folder/"report.json", report)
    result[folder] = folder+"/report.json"
    result["files"][result[folder]] = digest(output/result[folder])
    write_json(output/"city.json", result)
    coverage = audit(output/"city.json")
    recipes = read_json(ROOT/"config/scenery_materials.json")["natural_visual_recipes"]
    for row in coverage["assignments"]:
        if not branching and row["scene"] in cache.values() and row["mesh"] in ROLES:
            role = ROLES[row["mesh"]]
            if role in recipes:
                row["selection"]["material"] = recipes[role]
            row["selection"]["strength"] = .95
            row["definition_sha256"] = signature(row["selection"])
            row["basis"] = "explicit_natural_prop_visual_retrofit"
    write_json(output/folder/"coverage.json", coverage)
    result["files"][folder+"/coverage.json"] = digest(output/folder/"coverage.json")
    result["scenery_finish"] = folder+"/coverage.json"
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--branching", action="store_true", help="Upgrade reviewed revision-two natural visuals; preserve their finishes.")
    args = parser.parse_args()
    report = build(args.city, args.output, args.branching)
    print(f"Varied {len(report['objects'])} solids in {len(report['scenes'])} scenes")

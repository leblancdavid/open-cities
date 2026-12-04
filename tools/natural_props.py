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


def leaf_sprays(shell, identity):
    """Small folded lanceolate leaves, opaque geometry rather than alpha cards."""
    rng = np.random.default_rng(int(hashlib.sha256(identity.encode()).hexdigest()[:16], 16))
    lo, hi = shell.min(axis=0), shell.max(axis=0)
    span = hi-lo
    # Finite density and leaf dimensions in metres; small shrubs need fewer leaves.
    count = min(440, max(120, int(np.prod(span)**(2/3)*130)))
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


def build(city_path, output):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new separate natural-prop package")
    if city.get("natural_props"):
        raise ValueError("Natural-prop retrofit already applied")
    result = copy.deepcopy(city)
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    records, cache, triangle_count = [], {}, 0
    for old, entry in zip(city.get("visual_layers", []), result.get("visual_layers", [])):
        relative = old["scene"]
        if not relative.endswith(".gltf"):
            continue
        if relative not in cache:
            gltf, buffers = load_scene(asset_path(city_path, relative))
            if not gltf.get("asset", {}).get("generator", "").startswith("Open Corners"):
                continue
            rows = vary_scene(gltf, buffers, relative)
            if not rows:
                continue
            triangle_count += sum(gltf["accessors"][primitive["indices"]]["count"]//3
                                  for node in gltf["nodes"] if node.get("name") in ROLES
                                  for primitive in gltf["meshes"][node["mesh"]]["primitives"])
            if triangle_count > 300000:
                raise ValueError("Natural visual triangle budget exceeded; review required")
            target = "natural_props/"+hashlib.sha256(relative.encode()).hexdigest()[:20]+".gltf"
            write_json(output/target, gltf)
            result["files"][target] = digest(output/target)
            cache[relative] = target
            records.extend(rows)
        entry["scene"] = cache[relative]
    if not records:
        raise ValueError("No supported shared natural-prop layers; selection unchanged")
    rebase_scene_paths(output, city, result, "natural_props/inherited_finish.json")
    report = dict(schema_version=1, kind="BOUNDED_NATURAL_PROP_VARIATION", revision=2,
                  source_manifest_sha256=digest(city_path), objects=records,
                  natural_triangles=triangle_count, triangle_budget=300000,
                  scenes=cache, collision_changed=False, placements_changed=False,
                  terrain_changed=False, inferred_art=True,
                  identity_policy="Inherited scene and local authored solid/trunk anchor; recorded, order independent. Not source-ID migration across fresh regenerated legacy kits.")
    write_json(output/"natural_props/report.json", report)
    result["natural_props"] = "natural_props/report.json"
    result["files"][result["natural_props"]] = digest(output/result["natural_props"])
    write_json(output/"city.json", result)
    coverage = audit(output/"city.json")
    recipes = read_json(ROOT/"config/scenery_materials.json")["natural_visual_recipes"]
    for row in coverage["assignments"]:
        if row["scene"] in cache.values() and row["mesh"] in ROLES:
            role = ROLES[row["mesh"]]
            if role in recipes:
                row["selection"]["material"] = recipes[role]
            row["selection"]["strength"] = .95
            row["definition_sha256"] = signature(row["selection"])
            row["basis"] = "explicit_natural_prop_visual_retrofit"
    write_json(output/"natural_props/coverage.json", coverage)
    result["files"]["natural_props/coverage.json"] = digest(output/"natural_props/coverage.json")
    result["scenery_finish"] = "natural_props/coverage.json"
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = build(args.city, args.output)
    print(f"Varied {len(report['objects'])} solids in {len(report['scenes'])} scenes")

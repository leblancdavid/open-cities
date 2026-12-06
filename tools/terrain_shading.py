"""Smooth DEM ground lighting without changing geometry, materials or collision."""
import argparse
import base64
import copy
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np

from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_elevation import SupportGrid, load_city_state, settings


GROUND_NAMES = {"inferred_land", "elevation_ground", "inferred_flat_ground"}


def is_ground(name):
    name = re.sub(r"^expansion_[0-9a-f]{16}_", "", name, count=1)
    return name in GROUND_NAMES or name.startswith(("inferred_land_", "elevation_ground_"))


def support_normals(positions, grid, radius):
    if not isinstance(radius, (int, float)) or not np.isfinite(radius) or not 1 <= radius <= 100:
        raise ValueError("Terrain normal sampling radius must be 1–100 meters")
    normals = []
    nz, nx = grid.heights.shape
    xmax, zmax = grid.x0+(nx-1)*grid.spacing, grid.z0+(nz-1)*grid.spacing
    for x, _, z in positions:
        grid.height(float(x), float(z))  # Reject missing coverage, never invent support.
        left, right = max(grid.x0, x-radius), min(xmax, x+radius)
        north, south = max(grid.z0, z-radius), min(zmax, z+radius)
        dx = (grid.height(right, z)-grid.height(left, z))/(right-left)
        dz = (grid.height(x, south)-grid.height(x, north))/(south-north)
        normal = np.array([-dx, 1, -dz])
        normals.append(normal/np.linalg.norm(normal))
    return np.asarray(normals, dtype="<f4")


def smooth_scene(gltf, buffers, grid, radius=12):
    """Replace only NORMAL accessors on explicitly owned DEM ground meshes.

    Sampling the same support field on both sides of each vertex also smooths
    T-junctions and duplicated/export-split vertices. Banks, water, architecture,
    paving, UVs, indices, positions and material semantics remain untouched.
    """
    from tools.city_elevation import accessor, node_offsets
    offsets = node_offsets(gltf)
    done, changed = set(), []
    for index, node in enumerate(gltf["nodes"]):
        if "mesh" not in node or not is_ground(node.get("name", "")):
            continue
        mesh_index = node["mesh"]
        if mesh_index in done:
            raise ValueError("Instanced ground mesh needs an explicit normal-space adapter")
        done.add(mesh_index)
        for primitive in gltf["meshes"][mesh_index]["primitives"]:
            if primitive.get("mode", 4) != 4:
                raise ValueError("Terrain shading requires triangle geometry")
            attr = primitive["attributes"]
            original = accessor(gltf, buffers, attr["NORMAL"])
            if np.any(original[:, 1] < .25):
                raise ValueError("Ground smoothing must not include vertical banks or undersides")
            world = accessor(gltf, buffers, attr["POSITION"])+offsets[index]
            normals = support_normals(world, grid, radius)
            binary = normals.tobytes()
            buffer_index = len(gltf["buffers"])
            view_index = len(gltf["bufferViews"])
            gltf["buffers"].append(dict(byteLength=len(binary),
                uri="data:application/octet-stream;base64,"+base64.b64encode(binary).decode()))
            gltf["bufferViews"].append(dict(buffer=buffer_index, byteOffset=0,
                                            byteLength=len(binary), target=34962))
            normal_index = len(gltf["accessors"])
            gltf["accessors"].append(dict(bufferView=view_index, componentType=5126,
                                          count=len(normals), type="VEC3",
                                          min=normals.min(axis=0).tolist(), max=normals.max(axis=0).tolist()))
            attr["NORMAL"] = normal_index
            changed.append(dict(mesh=node["name"], vertices=len(normals)))
    return dict(policy="support_gradient_normals_v1", sample_radius_m=radius,
                meshes=changed, geometry_changed=False, collision_changed=False,
                materials_changed=False)


def build(city_path, output, radius=None):
    from tools.city_elevation import load_scene
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new, separate terrain shading package")
    _, support = load_city_state(city_path)
    grid = SupportGrid(support)
    radius = settings()["rendering"]["normal_sample_radius_m"] if radius is None else radius
    gltf, buffers = load_scene(asset_path(city_path, city["scene"]))
    report = smooth_scene(gltf, buffers, grid, radius)
    if not report["meshes"]:
        raise ValueError("No supported DEM ground meshes found")
    work = ROOT/"work"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="terrain_shading_", dir=work) as temporary:
        candidate = Path(temporary)
        for relative in city["files"]:
            target = candidate/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_path(city_path, relative), target)
        folder = candidate/"terrain_shading"
        folder.mkdir()
        write_json(folder/"ground.gltf", gltf)
        report["source_city_sha256"] = digest(city_path)
        report["source_scene_sha256"] = digest(asset_path(city_path, city["scene"]))
        write_json(folder/"report.json", report)
        result = copy.deepcopy(city)
        result["scene"] = "terrain_shading/ground.gltf"
        result.setdefault("rendering_repairs", {})["terrain_normals"] = "terrain_shading/report.json"
        result["name"] += " / smooth terrain lighting"
        from tools.scenery_materials import rebase_scene_paths
        rebase_scene_paths(candidate, city, result, "terrain_shading/scenery_finish.json")
        for path in folder.iterdir():
            result["files"]["terrain_shading/"+path.name] = digest(path)
        write_json(candidate/"city.json", result)
        validate(candidate/"city.json")
        shutil.copytree(candidate, output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--normal-radius-m", type=float)
    args = parser.parse_args()
    print(build(args.city, args.output, args.normal_radius_m))


if __name__ == "__main__":
    main()

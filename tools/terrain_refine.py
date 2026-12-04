"""Refine and smooth open terrain geometry in a NEW package, offline.

Roads, reviewed buildings, river profiles and projected scenery footprints are
protected. Rendered ground and triangle collision are rebuilt from one surface.
"""
import argparse
import copy
from pathlib import Path
import shutil
import tempfile

import numpy as np
import shapely
from shapely.geometry import box

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_conform import split_triangle
from tools.terrain_elevation import SupportGrid, load_city_state, settings, state_record
from tools.terrain_shading import is_ground, support_normals
from tools.terrain_surface import protected_areas, refined_support


def scenery_guards(city_path, city, data, maximum_triangles=500000):
    """Conservative projections of inherited assets, never inferred empty lots."""
    building_ids = {b["id"] for b in data["buildings"]}
    regions, visited, triangles = [], set(), 0
    for entry in city["visual_overrides"]+city.get("visual_layers", []):
        translation = entry.get("translation", [0, 0, 0])
        key = (entry["scene"], tuple(translation))
        if key in visited:
            continue
        visited.add(key)
        gltf, buffers = load_scene(asset_path(city_path, entry["scene"]))
        offsets = node_offsets(gltf)
        for i, node in enumerate(gltf["nodes"]):
            if "mesh" not in node:
                continue
            for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
                if primitive.get("mode", 4) != 4:
                    raise ValueError("Unsupported scenery geometry; cannot safely reserve terrain support")
                world = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[i]+translation
                lo, hi = world[:, [0, 2]].min(axis=0), world[:, [0, 2]].max(axis=0)
                if entry.get("building_id") in building_ids or max(hi-lo) <= 20:
                    regions.append(box(lo[0], lo[1], hi[0], hi[1]).buffer(.05))
                    continue
                indices = (accessor(gltf, buffers, primitive["indices"]).reshape(-1)
                           if "indices" in primitive else np.arange(len(world)))
                triangles += len(indices)//3
                if triangles > maximum_triangles:
                    raise ValueError("Scenery support reservation budget exceeded; review required")
                polygons = shapely.polygons(world[indices.reshape(-1, 3)][:, :, [0, 2]])
                polygons = polygons[shapely.area(polygons) > 1e-8]
                if len(polygons):
                    regions.append(shapely.union_all(polygons))
    return regions, dict(reserved_scenes=len(visited), projected_triangles=triangles)


def refine_scene(gltf, buffers, old, new, maximum_triangles):
    offsets = node_offsets(gltf)
    collision, stats, total = [], [], 0
    for i, node in enumerate(gltf["nodes"]):
        if "mesh" not in node or not is_ground(node.get("name", "")):
            continue
        mesh = gltf["meshes"][node["mesh"]]
        if len(mesh["primitives"]) != 1:
            raise ValueError("Refinement requires a single-material ground mesh")
        primitive = mesh["primitives"][0]
        attr = primitive["attributes"]
        if primitive.get("mode", 4) != 4 or set(attr)-{"POSITION", "NORMAL", "TEXCOORD_0"}:
            raise ValueError("Unsupported terrain geometry attributes")
        world = accessor(gltf, buffers, attr["POSITION"])+offsets[i]
        indices = (accessor(gltf, buffers, primitive["indices"]).reshape(-1)
                   if "indices" in primitive else np.arange(len(world)))
        uv = accessor(gltf, buffers, attr["TEXCOORD_0"]) if "TEXCOORD_0" in attr else None
        # Do not mistake an engineered/non-DEM surface for ordinary bare ground.
        for x, y, z in world:
            if abs(y-old.height(float(x), float(z))) > .02:
                raise ValueError("Ground does not match recorded support; explicit reconstruction review required")
        positions, uvs = [], []
        for ids in indices.reshape(-1, 3):
            for tri in split_triangle(world[ids], new, uv[ids] if uv is not None else None):
                actual = np.array([[p[0], new.height(p[0], p[2]), p[2]] for p in tri])
                # Use the exact exported float positions for collision as well.
                local = np.asarray(actual-offsets[i], dtype="<f4")
                actual = local.astype(float)+offsets[i]
                if np.linalg.norm(np.cross(actual[1]-actual[0], actual[2]-actual[0])) < 1e-7:
                    continue
                positions.extend(local)
                collision.append(actual.tolist())
                if uv is not None:
                    uvs.extend(tri[:, 3:5])
                total += 1
                if total > maximum_triangles:
                    raise ValueError("Refined ground triangle budget exceeded")
        positions = np.asarray(positions)
        normals = support_normals(positions+offsets[i], new,
                                  settings()["rendering"]["normal_sample_radius_m"])
        set_mesh(gltf, node["name"], positions, normals, np.arange(len(positions)),
                 uvs if uv is not None else None)
        stats.append(dict(mesh=node["name"], source_triangles=len(indices)//3,
                          refined_triangles=len(positions)//3))
    if not collision:
        raise ValueError("No owned terrain mesh found for refinement")
    return collision, stats


def build(city_path, output):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Terrain refinement output must be new and separate")
    data = read_json(asset_path(city_path, city["map"]))
    elevation, support = load_city_state(city_path)
    policy = settings()["surface_refinement"]
    regions, reservations = scenery_guards(city_path, city, data, policy["maximum_triangles"])
    support_new = refined_support(support, protected_areas(data, regions), policy)
    old, new = SupportGrid(support), SupportGrid(support_new)
    gltf, buffers = load_scene(asset_path(city_path, city["scene"]))
    claimed = {name for e in city["visual_overrides"] for name in e["original_visual_names"]}
    if any(is_ground(name) for name in claimed):
        raise ValueError("Reviewed ground override requires its own terrain refinement adapter")
    faces, meshes = refine_scene(gltf, buffers, old, new, policy["maximum_triangles"])
    before_area = sum(abs(np.cross(np.subtract(t[1], t[0]), np.subtract(t[2], t[0]))[1])/2
                      for t in data["ground_collision_faces"])
    after_area = sum(abs(np.cross(np.subtract(t[1], t[0]), np.subtract(t[2], t[0]))[1])/2
                     for t in faces)
    if abs(before_area-after_area) > max(.02, before_area*1e-6):
        raise ValueError("Terrain refinement would change the mapped land footprint")
    map_new = copy.deepcopy(data)
    map_new["ground_collision_faces"] = faces
    heights = [p[1] for tri in faces for p in tri]
    map_new["terrain_height_range"] = [min(heights), max(heights)]
    map_new["fall_reset_y"] = min(heights)-10
    map_new["terrain"]["support"] = "terrain_refinement/support.json"
    map_new["terrain"].pop("support_grid", None)
    map_new["terrain"]["processing"] = support_new["processing"]
    map_new["terrain"]["rendering"] = dict(policy="support_gradient_normals_v1",
        geometry_refinement=policy["capability"], grid_spacing_m=new.spacing)
    report = dict(schema_version=1, kind="TERRAIN_SURFACE_REFINEMENT",
                  source_city_sha256=digest(city_path), source_map_sha256=digest(asset_path(city_path, city["map"])),
                  policy=support_new["processing"]["surface_refinement"], meshes=meshes,
                  reservations=reservations, geometry_changed=True, ground_collision_changed=True,
                  roads_buildings_water_preserved=True, inherited_assets_archived=True,
                  footprint_area_before_m2=float(before_area), footprint_area_after_m2=float(after_area),
                  review_required=["Smoothed terrain is an approximation, not new elevation evidence"])
    work = ROOT/"work"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="terrain_refine_", dir=work) as temporary:
        candidate = Path(temporary)/"candidate"
        for relative in city["files"]:
            target = candidate/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_path(city_path, relative), target)
        folder = candidate/"terrain_refinement"
        folder.mkdir()
        write_json(folder/"ground.gltf", gltf)
        write_json(folder/"support.json", support_new)
        write_json(folder/"map.json", map_new)
        write_json(folder/"report.json", report)
        result = copy.deepcopy(city)
        result.update(map="terrain_refinement/map.json", scene="terrain_refinement/ground.gltf")
        result.setdefault("rendering_repairs", {})["terrain_surface"] = "terrain_refinement/report.json"
        result["name"] += " / refined terrain"
        from tools.scenery_materials import rebase_scene_paths
        rebase_scene_paths(candidate, city, result, "terrain_refinement/scenery_finish.json")
        if city.get("pipeline"):
            pipeline = read_json(candidate/city["pipeline"])
            if pipeline.get("choices"):
                choices = read_json(candidate/pipeline["choices"])
                choices["terrain_state"] = state_record(elevation, support_new)
                write_json(folder/"expansion_choices.json", choices)
                pipeline["choices"] = "terrain_refinement/expansion_choices.json"
                pipeline.setdefault("stages", []).append(dict(stage="terrain_surface_refinement", status="applied",
                    reason="Open ground refined; inherited occupied support retained."))
                write_json(folder/"pipeline_report.json", pipeline)
                result["pipeline"] = "terrain_refinement/pipeline_report.json"
        for path in folder.iterdir():
            result["files"]["terrain_refinement/"+path.name] = digest(path)
        write_json(candidate/"city.json", result)
        validate(candidate/"city.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(candidate, output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build(args.city, args.output))


if __name__ == "__main__":
    main()

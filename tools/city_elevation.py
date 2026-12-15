"""Apply smoothed DEM relief to a NEW inherited city package, offline.

Reviewed architecture moves rigidly. Water/bridge profiles remain explicitly
inferred. Source assets, reports and their hashes are archived unchanged.
"""
import argparse
import base64
import copy
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile

import numpy as np

from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_conform import CONSTRAINED_CAPABILITY, conform_map, lift, split_triangle, support_field
from tools.terrain_elevation import SupportGrid, acquire, settings, state_record


def migrated_scene_name(entry):
    translation = entry.get("translation", [0, 0, 0])
    return hashlib.sha256((entry["scene"]+str(translation)).encode()).hexdigest()[:20]+".gltf"


def load_scene(path):
    path = Path(path)
    if path.suffix == ".gltf":
        data = read_json(path)
    else:
        raw = path.read_bytes()
        magic, version, length = struct.unpack_from("<III", raw)
        if magic != 0x46546C67 or version != 2 or length != len(raw):
            raise ValueError("Invalid GLB")
        size, kind = struct.unpack_from("<II", raw, 12)
        if kind != 0x4E4F534A:
            raise ValueError("GLB JSON chunk missing")
        data = json.loads(raw[20:20+size])
        offset = 20+size
        size, kind = struct.unpack_from("<II", raw, offset)
        if kind != 0x004E4942:
            raise ValueError("GLB binary chunk missing")
        data["buffers"][0]["uri"] = "data:application/octet-stream;base64,"+base64.b64encode(
            raw[offset+8:offset+8+size]).decode()
    return data, embedded_buffers(data)


def embedded_buffers(data):
    buffers = []
    for entry in data["buffers"]:
        uri = entry.get("uri", "")
        if not uri.startswith("data:") or ";base64," not in uri:
            raise ValueError("Terrain migration requires embedded geometry buffers")
        buffers.append(base64.b64decode(uri.split(",", 1)[1]))
    return buffers


def accessor(gltf, buffers, index):
    spec = gltf["accessors"][index]
    if spec.get("sparse") or spec.get("normalized"):
        raise ValueError("Sparse/normalized terrain mesh attributes require an adapter")
    view = gltf["bufferViews"][spec["bufferView"]]
    dtype = {5121: "<u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[spec["componentType"]]
    count = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[spec["type"]]
    item = np.dtype(dtype).itemsize
    return np.ndarray((spec["count"], count), dtype=dtype, buffer=buffers[view["buffer"]],
                      offset=view.get("byteOffset", 0)+spec.get("byteOffset", 0),
                      strides=(view.get("byteStride", count*item), item)).copy()


def node_offsets(gltf):
    parents = {child: i for i, node in enumerate(gltf["nodes"]) for child in node.get("children", [])}
    result = {}
    def offset(i, visited=()):
        if i in visited:
            raise ValueError("Cyclic scene")
        node = gltf["nodes"][i]
        if ("matrix" in node or node.get("rotation", [0, 0, 0, 1]) != [0, 0, 0, 1]
                or node.get("scale", [1, 1, 1]) != [1, 1, 1]):
            raise ValueError("Non-translation scene transform requires a terrain adapter")
        return np.array(node.get("translation", [0, 0, 0]), dtype=float)+(
            offset(parents[i], (*visited, i)) if i in parents else 0)
    for i in range(len(gltf["nodes"])):
        result[i] = offset(i)
    return result


def scene_bounds(path, translation):
    gltf, buffers = load_scene(path)
    offsets = node_offsets(gltf)
    points = []
    for i, node in enumerate(gltf["nodes"]):
        if "mesh" in node:
            for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
                positions = accessor(gltf, buffers, primitive["attributes"]["POSITION"])
                points.extend(positions+offsets[i]+translation)
    positions = np.asarray(points)
    return [float(positions[:, 0].min()), float(positions[:, 2].min()),
            float(positions[:, 0].max()), float(positions[:, 2].max())]


def conform_scene(source, output, field, translation=(0, 0, 0), triangle_budget=1200000):
    gltf, buffers = load_scene(source)
    offsets = node_offsets(gltf)
    changed, rigid, triangles = 0, 0, 0
    for i, node in enumerate(gltf["nodes"]):
        if "mesh" not in node:
            continue
        mesh = gltf["meshes"][node["mesh"]]
        if len(mesh["primitives"]) != 1:
            raise ValueError("Multi-material terrain mesh requires an adapter")
        primitive = mesh["primitives"][0]
        if primitive.get("mode", 4) != 4:
            raise ValueError("Non-triangle terrain mesh")
        attr = primitive["attributes"]
        positions = accessor(gltf, buffers, attr["POSITION"])
        world_offset = offsets[i]+translation
        world = positions+world_offset
        lo, hi = world.min(axis=0), world.max(axis=0)
        samples = [field.height(x, z) for x in (lo[0], hi[0], (lo[0]+hi[0])/2)
                   for z in (lo[2], hi[2], (lo[2]+hi[2])/2)]
        # Small isolated props stay rigid; broad batches follow the support
        # field. Report this approximation rather than claiming surveyed bases.
        if max(samples)-min(samples) < 1e-6 or max((hi-lo)[[0, 2]]) <= 8:
            delta = field.height((lo[0]+hi[0])/2, (lo[2]+hi[2])/2)
            if abs(delta) > 1e-8:
                node["translation"] = (np.asarray(node.get("translation", [0, 0, 0]))+[0, delta, 0]).tolist()
                rigid += 1
            continue
        if any(j != i and other.get("mesh") == node["mesh"] for j, other in enumerate(gltf["nodes"])):
            raise ValueError("Shared deforming mesh requires an instance adapter")
        allowed = {"POSITION", "NORMAL", "TEXCOORD_0"}
        material = (gltf["materials"][primitive["material"]] if "material" in primitive else {})
        if "TANGENT" in attr and "normalTexture" not in material:
            allowed.add("TANGENT")  # Unused exported tangents; normals are recomputed.
        if set(attr)-allowed:
            raise ValueError("Unsupported deforming mesh attributes: "+str(set(attr)))
        indices = (accessor(gltf, buffers, primitive["indices"]).reshape(-1)
                   if "indices" in primitive else np.arange(len(positions)))
        uv = accessor(gltf, buffers, attr["TEXCOORD_0"]) if "TEXCOORD_0" in attr else None
        output_positions, output_normals, output_uvs = [], [], []
        for indices_tri in indices.reshape(-1, 3):
            for packed in split_triangle(world[indices_tri], field, uv[indices_tri] if uv is not None else None):
                tri = np.array([lift(p[:3], field) for p in packed])
                normal = np.cross(tri[1]-tri[0], tri[2]-tri[0])
                length = np.linalg.norm(normal)
                if length < 1e-9:
                    continue
                output_positions.extend(tri-world_offset)
                output_normals.extend([normal/length]*3)
                if uv is not None:
                    output_uvs.extend(packed[:, 3:5])
                triangles += 1
                if triangles > triangle_budget:
                    raise ValueError("Terrain scene triangle budget exceeded")
        set_mesh(gltf, node["name"], output_positions, output_normals,
                 np.arange(len(output_positions)), output_uvs if uv is not None else None)
        changed += 1
    rendering = settings().get("rendering", {})
    shading = None
    if rendering.get("smooth_ground_normals"):
        from tools.terrain_shading import smooth_scene
        # Include newly appended deformation buffers, not just source buffers.
        current_buffers = [base64.b64decode(entry["uri"].split(",", 1)[1]) for entry in gltf["buffers"]]
        shading = smooth_scene(gltf, current_buffers, field, rendering["normal_sample_radius_m"])
    write_json(output, gltf)
    return dict(deformed_nodes=changed, rigid_nodes=rigid, output_deformed_triangles=triangles,
                ground_shading=shading)


def _build(city_path, output, elevation_path=None, allow_download=False, state_path=None, cache_output=None):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Terrain output must be a new, separate package")
    data = read_json(asset_path(city_path, city["map"]))
    if data.get("building_passages"):
        raise ValueError("Apply elevation at source import before generating building passages; migration of resolved spans requires review.")
    if data.get("terrain", {}).get("status") == "applied":
        raise ValueError("City already has elevation; use its support state when expanding, not a second deformation")
    if "ground_collision_faces" not in data:
        raise ValueError("Inherited migration requires explicit triangle collision; import a DEM-aware source blockout first")
    bounds = [scene_bounds(asset_path(city_path, e["scene"]), e["translation"])
              for e in city["visual_overrides"] if e.get("building_id") in {b["id"] for b in data["buildings"]}]
    # A separate new cache is retained as provenance even if candidate review fails.
    if elevation_path:
        elevation_path = Path(elevation_path)
        elevation = read_json(elevation_path)
    else:
        if not allow_download:
            raise ValueError("Use cached --elevation or explicitly --allow-download")
        grid_origin = data["georeference"]["origin_lon_lat"]
        lon, lat = grid_origin
        xscale = 6378137*float(np.cos(np.radians(lat)))*np.pi/180
        zscale = 6378137*np.pi/180
        cx, _, cz = data["ground"]["center"]
        sx, _, sz = data["ground"]["size"]
        geographic = [lon+(cx-sx/2)/xscale, lat-(cz+sz/2)/zscale,
                      lon+(cx+sx/2)/xscale, lat-(cz-sz/2)/zscale]
        cache = cache_output or output.parent / (output.name+"_elevation_source")
        cfg = settings()
        # Keep local runtime coordinates compact; the chosen reference persists
        # in elevation.json and is reused rather than recomputed on expansion.
        elevation = acquire(geographic, grid_origin, cache, cfg)
        reference = SupportGrid(elevation).height(0, 0)
        elevation["vertical_origin_m"] = reference
        write_json(cache / "elevation.json", elevation)
        elevation_path = cache / "elevation.json"
    SupportGrid(elevation)
    for tile in elevation["provenance"].get("source_tiles", []):
        if digest(asset_path(elevation_path, tile["path"])) != tile["sha256"]:
            raise ValueError("Elevation tile hash mismatch")
    if elevation["origin_lon_lat"] != data["georeference"]["origin_lon_lat"]:
        raise ValueError("Map/elevation horizontal origins differ")
    previous = read_json(state_path) if state_path else None
    constrained = support_field(data, elevation, bounds, previous)
    field = SupportGrid(constrained)
    migrated = conform_map(data, field)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    result = copy.deepcopy(city)
    folder = output / "terrain"
    folder.mkdir()
    write_json(folder / "source_elevation.json", elevation)
    write_json(folder / "support.json", constrained)
    for tile in elevation["provenance"].get("source_tiles", []):
        original = asset_path(elevation_path, tile["path"])
        if digest(original) != tile["sha256"]:
            raise ValueError("Elevation tile hash mismatch")
        shutil.copyfile(original, folder / tile["path"])
    shutil.copyfile(city_path, folder / "baseline_city.json")
    statistics = []
    base_scene = folder / "base.gltf"
    statistics.append(conform_scene(asset_path(city_path, city["scene"]), base_scene, field))
    result["scene"] = "terrain/base.gltf"
    building_ids = {b["id"] for b in data["buildings"]}
    for entry in result["visual_overrides"]+result.get("visual_layers", []):
        translation = entry.get("translation", [0, 0, 0])
        if entry.get("building_id") in building_ids:
            bound = scene_bounds(asset_path(city_path, entry["scene"]), translation)
            delta = field.height((bound[0]+bound[2])/2, (bound[1]+bound[3])/2)
            entry["translation"] = [translation[0], translation[1]+delta, translation[2]]
        else:
            name = migrated_scene_name(entry)
            statistics.append(conform_scene(asset_path(city_path, entry["scene"]), folder/name, field, translation))
            entry["scene"] = "terrain/"+name
        if "front_edge_world" in entry:
            entry["front_edge_world"] = [lift(p, field) for p in entry["front_edge_world"]]
        if "inspection_camera" in entry:
            view = entry["inspection_camera"]
            delta = field.height(view["target"][0], view["target"][2])
            view["position"][1] += delta
            view["target"][1] += delta
    for view in result.get("design_views", []):
        if isinstance(view, dict) and "target" in view and "position" in view:
            delta = field.height(view["target"][0], view["target"][2])
            view["position"][1] += delta
            view["target"][1] += delta
    migrated["terrain"] = dict(status="applied", capability=CONSTRAINED_CAPABILITY,
                               source="terrain/source_elevation.json", support="terrain/support.json",
                               processing=constrained["processing"], provenance=elevation["provenance"],
                               review_required=["Water/bridge elevations remain inherited, not surveyed",
                                                "Small props translated rigidly; broad scenery batches draped",
                                                "Legacy placement reports are baseline provenance, not new support surveys"])
    migrated["inferred"].append("DEM relief constrained around inherited buildings, water and bridge profiles")
    write_json(folder / "map.json", migrated)
    result["map"] = "terrain/map.json"
    result["georeference"] = migrated["georeference"]
    report = dict(schema_version=1, kind="CITY_TERRAIN_MIGRATION", source_city_sha256=digest(city_path),
                  source_assets_preserved=True, collision_changed=True, horizontal_geometry_changed=False,
                  source_support=elevation_path.name, support="terrain/support.json", scenes=statistics,
                  terrain_height_range=migrated["terrain_height_range"],
                  displacement_range=[float(field.heights.min()-constrained["vertical_origin_m"]),
                                      float(field.heights.max()-constrained["vertical_origin_m"])],
                  water_profile_preserved=True, buildings=len(data["buildings"]),
                  review_required=migrated["terrain"]["review_required"],
                  verification_status="candidate_requires_native_review")
    write_json(folder / "report.json", report)
    (folder / "ATTRIBUTION.md").write_text(
        elevation["provenance"]["attribution"]+
        "\n\nOriginal DEM support migration. Water/bridge profiles and building pads are inferred constraints.\n"+
        (source/city["attribution"]).read_text(encoding="utf-8"), encoding="utf-8")
    result["terrain_migration"] = "terrain/report.json"
    # Texture selections follow relocated/draped scenes without touching the
    # inherited material report or choosing different finishes.
    from tools.scenery_materials import rebase_scene_paths
    rebase_scene_paths(output, city, result, "terrain/scenery_finish.json")
    attach_expansion_state(output, result, elevation, constrained)
    result["attribution"] = "terrain/ATTRIBUTION.md"
    result["credits"] += "\n"+elevation["provenance"]["attribution"]
    result["name"] += " / smoothed terrain"
    result["redistribution_approved"] = False
    for path in folder.iterdir():
        if path.is_file():
            result["files"]["terrain/"+path.name] = digest(path)
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return report


def build(city_path, output, elevation_path=None, allow_download=False, state_path=None):
    output = Path(output)
    source = Path(city_path).resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Terrain output must be a new, separate package")
    work = ROOT/"work"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="terrain_candidate_", dir=work) as temporary:
        candidate = Path(temporary)/"candidate"
        report = _build(city_path, candidate, elevation_path, allow_download, state_path,
                        output.parent/(output.name+"_elevation_source"))
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(candidate, output)
    return report


def attach_expansion_state(output, city, elevation, support):
    """Persist terrain requirements beside, not instead of, inherited choices."""
    if not city.get("pipeline"):
        return
    output = Path(output)
    pipeline = read_json(output/city["pipeline"])
    if not pipeline.get("choices"):
        return
    choices = read_json(output/pipeline["choices"])
    choices["terrain_state"] = state_record(elevation, support)
    choices["terrain_policy"] = "Expansion must reuse --terrain-state with this city's manifest; no flat regression."
    write_json(output/"terrain/expansion_choices.json", choices)
    pipeline["choices"] = "terrain/expansion_choices.json"
    pipeline.setdefault("stages", []).append(dict(stage="terrain_migration", status="applied",
        reason="Constrained DEM support applied; water/bridge profiles retained as inferred."))
    write_json(output/"terrain/pipeline_report.json", pipeline)
    city["pipeline"] = "terrain/pipeline_report.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--elevation", type=Path)
    parser.add_argument("--state", type=Path, help="Previous constrained support.json for expansion")
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    print(build(args.city, args.output, args.elevation, args.allow_download, args.state))


if __name__ == "__main__":
    main()

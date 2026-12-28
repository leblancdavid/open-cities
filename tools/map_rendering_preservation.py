"""Retain the bounded legacy terrain-normal pass through reviewed expansion."""
from pathlib import PurePosixPath
import re

import numpy as np

from tools.city_elevation import accessor, load_scene
from tools.city_package import asset_path, digest
from tools.reconstruct import ROOT, read_json
from tools.terrain_shading import is_ground

FIELD = "rendering_repairs"
NORMALS = "terrain_normals"
SURFACE = "terrain_surface"
PAVING = "paving_uv"
CAPABILITY = "inherited_terrain_normals_expansion_v1"
APPENDED = ("accessors", "bufferViews", "buffers")


def references(city):
    repairs = city[FIELD]
    if (not isinstance(repairs, dict) or not repairs or
            any(not isinstance(path, str) or not path for path in repairs.values())):
        raise ValueError("Rendering repairs require explicit report references.")
    return repairs


def owns_ground_finish_report(city):
    repairs = city.get(FIELD)
    path = repairs.get(PAVING) if isinstance(repairs, dict) else None
    return isinstance(path, str) and city.get("ground_finish") == (PurePosixPath(path).parent/"report.json").as_posix()


def hashed_asset(parent, city, relative, maximum_bytes):
    path = asset_path(parent, relative)
    if (relative not in city["files"] or path.stat().st_size > maximum_bytes or
            digest(path) != city["files"][relative]):
        raise ValueError("Missing, oversized or changed rendering repair evidence: "+relative)
    return path


def indexed_scene(parent, city, relative, limits):
    """Read the shared exporter's triangle batches without copying the scene's encoded buffers."""
    from tools.embedded_geometry import EmbeddedGeometry

    bounds = read_json(ROOT/"config/map_generator.json")["capabilities"]["indexed_expansion_base_v1"]
    return EmbeddedGeometry(hashed_asset(parent, city, relative, limits["maximum_scene_bytes"]),
                            mesh_limit=bounds["maximum_meshes"], accessor_limit=bounds["maximum_accessors"])


def check_scene_prefix(city, archived, active):
    if (any(active[key][:len(archived[key])] != archived[key]
            for key in ("nodes", "meshes", "materials", *APPENDED)) or
            any(node.get("mesh", -1) < len(archived["meshes"]) for node in active["nodes"][len(archived["nodes"]):]) or
            len({node["name"] for node in active["nodes"]}) != len(active["nodes"])):
        raise ValueError("Terrain repair output is no longer active; a later terrain pass requires separate review.")
    targets = {name for entry in city["visual_overrides"] for name in entry["original_visual_names"]}
    if any(is_ground(name) for name in targets):
        raise ValueError("Terrain repair output is hidden by a ground replacement.")


def check_active_scene(parent, city, archived, limits):
    from tools.map_expansion_build import check_exporter_scene

    active = read_json(hashed_asset(parent, city, city["scene"], limits["maximum_scene_bytes"]))
    check_exporter_scene(active)
    check_scene_prefix(city, archived, active)


def normal_archive(parent, city, *, require_active=True):
    """Check the actual normal-only scene delta without executing the repair."""
    from tools.map_expansion_build import check_exporter_scene

    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Terrain normal preservation requires its review-limited capability.")
    report_name = references(city)[NORMALS]
    report = read_json(hashed_asset(parent, city, report_name, limits["maximum_report_bytes"]))
    if (not isinstance(report, dict) or set(report) != {
            "policy", "sample_radius_m", "meshes", "geometry_changed", "collision_changed",
            "materials_changed", "source_city_sha256", "source_scene_sha256"} or
            report["policy"] != "support_gradient_normals_v1" or
            any(report[key] is not False for key in ("geometry_changed", "collision_changed", "materials_changed")) or
            not re.fullmatch(r"[0-9a-f]{64}", str(report["source_city_sha256"])) or
            type(report["sample_radius_m"]) not in (int, float) or
            not 1 <= report["sample_radius_m"] <= 100):
        raise ValueError("Unsupported terrain normal repair report.")
    source_names = [path for path, sha in city["files"].items()
                    if sha == report["source_scene_sha256"] and path.endswith(".gltf")]
    if len(source_names) != 1:
        raise ValueError("Terrain normal repair needs an unambiguous hashed source scene.")
    repaired_name = (PurePosixPath(report_name).parent/"ground.gltf").as_posix()
    source, repaired = [
        load_scene(hashed_asset(parent, city, name, limits["maximum_scene_bytes"]))
        for name in (source_names[0], repaired_name)]
    before, _ = source
    after, buffers = repaired
    for scene in (before, after):
        check_exporter_scene(scene)
    if require_active:
        check_active_scene(parent, city, after, limits)

    rows, seen = [], set()
    for node in before["nodes"]:
        if "mesh" not in node or not is_ground(node.get("name", "")):
            continue
        mesh = node["mesh"]
        if mesh in seen:
            raise ValueError("Terrain normal archive contains instanced ground.")
        seen.add(mesh)
        for index, primitive in enumerate(before["meshes"][mesh]["primitives"]):
            attributes = primitive["attributes"]
            target = after["meshes"][mesh]["primitives"][index]["attributes"]
            count = before["accessors"][attributes["POSITION"]]["count"]
            normal_index, view_index, buffer_index = (len(before[key])+len(rows) for key in APPENDED)
            if target.get("NORMAL") != normal_index:
                raise ValueError("Terrain normal archive lost its ground normal binding.")
            normals = accessor(after, buffers, normal_index)
            if (normals.shape != (count, 3) or not np.isfinite(normals).all() or
                    not np.allclose(np.linalg.norm(normals, axis=1), 1, atol=1e-6, rtol=0) or
                    np.any(normals[:, 1] <= 0) or after["accessors"][normal_index] != dict(
                        bufferView=view_index, componentType=5126, count=count, type="VEC3",
                        min=normals.min(axis=0).tolist(), max=normals.max(axis=0).tolist()) or
                    after["bufferViews"][view_index] != dict(buffer=buffer_index, byteOffset=0,
                                                            byteLength=count*12, target=34962) or
                    after["buffers"][buffer_index]["byteLength"] != count*12 or
                    len(buffers[buffer_index]) != count*12):
                raise ValueError("Terrain normal archive contains invalid ground normals.")
            target["NORMAL"] = attributes["NORMAL"]
            rows.append(dict(mesh=node["name"], vertices=count))
    if not rows or rows != report["meshes"] or any(
            len(after[key]) != len(before[key])+len(rows) for key in APPENDED):
        raise ValueError("Terrain normal report does not match the repaired surfaces.")
    for key in APPENDED:
        del after[key][len(before[key]):]
    if before != after:
        raise ValueError("Terrain normal archive changed data outside ground normals.")
    return dict(capability=CAPABILITY, meshes=rows,
                evidence={name: city["files"][name] for name in (report_name, source_names[0], repaired_name)},
                historical_verification_reused=False)


def inventory(parent, city, data):
    repairs = references(city)
    if SURFACE in repairs:
        from tools.map_refined_terrain_preservation import inventory as refined_inventory
        if NORMALS not in repairs:
            raise ValueError("Legacy surface refinement needs its archived terrain normal input scene.")
        normals = normal_archive(parent, city, require_active=False)
        result = refined_inventory(parent, city, data, normals)
    else:
        result = normal_archive(parent, city) if NORMALS in repairs else {}
    if PAVING in repairs:
        from tools.map_paving_preservation import inventory as paving_inventory
        result[PAVING] = paving_inventory(parent, city, data)
    unsupported = sorted(set(repairs)-{NORMALS, SURFACE, PAVING})
    if unsupported:
        raise ValueError("Unsupported rendering repair contracts: "+", ".join(unsupported))
    return result


def check_support(parent, candidate):
    from tools.map_expansion import source_overlap
    from tools.terrain_elevation import load_city_state

    _, old = load_city_state(parent)
    _, new = load_city_state(candidate)
    if old is None or new is None or old["vertical_origin_m"] != new["vertical_origin_m"] or not source_overlap(old, new):
        raise ValueError("Inherited terrain repair support overlap changed.")

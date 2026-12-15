"""Bind the legacy refined scene, collision and support without replaying the repair."""
import math
from pathlib import PurePosixPath
import re

import numpy as np

from tools.city_elevation import accessor, load_scene
from tools.city_package import asset_path
from tools.map_rendering_preservation import (
    APPENDED, NORMALS, SURFACE, check_active_scene, hashed_asset, references,
)
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import SupportGrid, load_terrain_state
from tools.terrain_shading import is_ground
from tools.terrain_surface import resample_for_inheritance

CAPABILITY = "inherited_refined_terrain_expansion_v1"


def projected_area(faces):
    return float(np.abs(np.cross(faces[:, 1]-faces[:, 0], faces[:, 2]-faces[:, 0])[:, 1]).sum()/2)


def check_ground(source, refined, original_faces, refined_faces):
    """Match the producer's triangle order and preserve everything outside its ground meshes."""
    before, old_buffers = source
    after, buffers = refined
    rows, cursor, extra_attributes = [], 0, 0
    for node in before["nodes"]:
        if "mesh" not in node or not is_ground(node.get("name", "")):
            continue
        index = node["mesh"]
        original, = before["meshes"][index]["primitives"]
        current, = after["meshes"][index]["primitives"]
        attrs = current["attributes"]
        uv = "TEXCOORD_0" in original["attributes"]
        points = accessor(after, buffers, attrs["POSITION"])
        normals = accessor(after, buffers, attrs["NORMAL"])
        indices = accessor(after, buffers, current["indices"]).ravel()
        count = len(points)//3
        if (set(current) != {"attributes", "indices", "material"} or current["material"] != original["material"] or
                set(attrs) != ({"POSITION", "NORMAL", "TEXCOORD_0"} if uv else {"POSITION", "NORMAL"}) or
                any(after["accessors"][slot]["componentType"] != 5126 or slot < len(before["accessors"])
                    for slot in attrs.values()) or current["indices"] < len(before["accessors"]) or
                not count or len(points) != count*3 or not np.array_equal(indices, np.arange(len(points))) or
                not np.array_equal(points.reshape(-1, 3, 3), refined_faces[cursor:cursor+count]) or
                normals.shape != points.shape or np.any(normals[:, 1] <= 0) or
                not np.allclose(np.linalg.norm(normals, axis=1), 1, atol=1e-6, rtol=0) or
                (uv and not np.isfinite(accessor(after, buffers, attrs["TEXCOORD_0"])).all())):
            raise ValueError("Refined terrain mesh, material or ground collision no longer matches.")
        old_count = (len(accessor(before, old_buffers, original["indices"])) if "indices" in original else
                     before["accessors"][original["attributes"]["POSITION"]]["count"])
        rows.append(dict(mesh=node["name"], source_triangles=old_count//3, refined_triangles=count))
        cursor += count
        extra_attributes += 3+uv
        after["meshes"][index]["primitives"] = [original]
    if (not rows or cursor != len(refined_faces) or sum(row["source_triangles"] for row in rows) != len(original_faces) or
            any(len(after[key])-len(before[key]) != count
                for key, count in zip(APPENDED, (extra_attributes, extra_attributes, len(rows))))):
        raise ValueError("Refined terrain archive has incomplete ground geometry.")
    for key in APPENDED:
        del after[key][len(before[key]):]
    if before != after:
        raise ValueError("Refinement changed scene data outside its ground primitives.")
    return rows


def inventory(parent, city, data, normals):
    from tools.map_expansion import source_overlap
    from tools.map_expansion_build import check_exporter_scene

    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Refined terrain preservation requires its review-limited capability.")
    refs = references(city)
    report_name = refs[SURFACE]
    folder = PurePosixPath(report_name).parent
    scene_name, map_name, support_name = ((folder/name).as_posix() for name in ("ground.gltf", "map.json", "support.json"))
    input_scene = (PurePosixPath(refs[NORMALS]).parent/"ground.gltf").as_posix()
    evidence = {input_scene}

    def document(name):
        evidence.add(name)
        return read_json(hashed_asset(parent, city, name, limits["maximum_json_bytes"]))

    report = document(report_name)
    if (report.get("schema_version") != 1 or report.get("kind") != "TERRAIN_SURFACE_REFINEMENT" or
            not re.fullmatch(r"[0-9a-f]{64}", str(report.get("source_city_sha256"))) or
            any(report.get(key) is not True for key in ("geometry_changed", "ground_collision_changed",
                "roads_buildings_water_preserved", "inherited_assets_archived"))):
        raise ValueError("Unsupported terrain surface refinement report.")
    originals = [path for path, sha in city["files"].items()
                 if sha == report.get("source_map_sha256") and path.endswith(".json")]
    if len(originals) != 1:
        raise ValueError("Refinement needs an unambiguous hashed source map.")
    original, refined = document(originals[0]), document(map_name)
    if refined["terrain"].get("support") != support_name or "support_grid" in refined["terrain"]:
        raise ValueError("Refinement lost its archived support grid.")
    for terrain in (original["terrain"], refined["terrain"]):
        for key in ("source", "support"):
            if terrain.get(key):
                evidence.add(terrain[key])
                hashed_asset(parent, city, terrain[key], limits["maximum_json_bytes"])
    _, old_support = load_terrain_state(parent, city, original)
    _, new_support = load_terrain_state(parent, city, refined)
    _, active_support = load_terrain_state(parent, city, data)
    if (not source_overlap(new_support, active_support) or any(
            new_support[key] != active_support[key] for key in ("origin_lon_lat", "vertical_origin_m"))):
        raise ValueError("Active terrain lost the archived refined support samples.")
    policy = new_support["processing"]["surface_refinement"]
    if (policy != report["policy"] or policy.get("capability") != "protected_smooth_surface_v1" or
            policy.get("algorithm") != "gaussian_catmull_rom_bounded_protected_blend_v1" or
            policy.get("spacing_m") != new_support["spacing_m"] or
            policy.get("source_spacing_m") != old_support["spacing_m"]):
        raise ValueError("Refinement report and archived support policy differ.")
    grid = SupportGrid(new_support)
    resampled = resample_for_inheritance(old_support, grid.spacing)
    samples = np.asarray(resampled["heights_m"])
    if samples.shape != grid.heights.shape:
        raise ValueError("Refined support changed the source grid extent.")
    delta = np.abs(grid.heights-samples)
    if (any(new_support[key] != resampled[key] for key in ("x0", "z0")) or
            not math.isclose(float(delta.max()), policy["maximum_applied_change_m"], abs_tol=1e-9) or
            not 0 <= policy["maximum_applied_change_m"] <= min(5, policy["maximum_height_change_m"])+1e-9):
        raise ValueError("Refined support does not match its reported grid and height-change bound.")
    old_faces, faces = [np.asarray(doc["ground_collision_faces"], dtype=float) for doc in (original, refined)]
    for rows in (old_faces, faces):
        if (rows.ndim != 3 or rows.shape[1:] != (3, 3) or not np.isfinite(rows).all() or
                not 0 < len(rows) <= limits["maximum_faces"]):
            raise ValueError("Refinement requires complete finite ground collision within its budget.")
    before_area, area = projected_area(old_faces), projected_area(faces)
    if (abs(before_area-area) > max(.02, before_area*1e-6) or
            not math.isclose(before_area, report["footprint_area_before_m2"], abs_tol=1e-6) or
            not math.isclose(area, report["footprint_area_after_m2"], abs_tol=1e-6)):
        raise ValueError("Terrain refinement footprint area does not match its evidence.")
    vertices = np.unique(faces.reshape(-1, 3), axis=0)
    if any(abs(y-grid.height(x, z)) > .0001 for x, y, z in vertices):
        raise ValueError("Refined ground collision does not match the archived support grid.")
    expected_terrain = {**original["terrain"], "support": support_name, "processing": new_support["processing"],
                        "rendering": dict(policy="support_gradient_normals_v1",
                                          geometry_refinement=policy["capability"], grid_spacing_m=grid.spacing)}
    expected_terrain.pop("support_grid", None)
    low, high = float(faces[:, :, 1].min()), float(faces[:, :, 1].max())
    expected = dict(original, terrain=expected_terrain, ground_collision_faces=refined["ground_collision_faces"],
                    terrain_height_range=[low, high], fall_reset_y=low-10)
    if refined != expected or data["ground_collision_faces"][:len(faces)] != refined["ground_collision_faces"]:
        raise ValueError("Refinement archive changed inherited map data outside ground or lost its active collision.")
    for key in ("roads", "buildings", "road_collision_faces"):
        if data[key][:len(refined[key])] != refined[key]:
            raise ValueError("Refined terrain lost inherited road/building data or collision: "+key)
    for key in ("bridge_rails", "bridge_collision_faces", "water"):
        if data.get(key) != refined.get(key):
            raise ValueError("Refined terrain lost inherited constrained collision: "+key)
    source, output = [load_scene(hashed_asset(parent, city, name, limits["maximum_scene_bytes"]))
                      for name in (input_scene, scene_name)]
    for doc, _ in (source, output):
        check_exporter_scene(doc)
    check_active_scene(parent, city, output[0], limits)
    rows = check_ground(source, output, old_faces, faces)
    if rows != report["meshes"]:
        raise ValueError("Refinement report mesh counts do not match the archived geometry.")
    evidence.add(scene_name)
    return dict(capability=CAPABILITY, meshes=rows, superseded_normals=normals, original_map=originals[0],
                evidence={name: city["files"][name] for name in sorted(evidence)},
                historical_verification_reused=False)


def bridge_tessellation_grid(parent, city, proof):
    """Use only the archived grid planes for collision replay; heights come from active support."""
    _, support = load_terrain_state(parent, city, read_json(asset_path(parent, proof["original_map"])))
    return SupportGrid(support)

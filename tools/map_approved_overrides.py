"""Preserve packaged building approvals and the original collision through DEM expansion."""
from collections import Counter
import copy
import math
from pathlib import PurePosixPath
import re

import numpy as np
import shapely
from shapely.geometry import Polygon

from tools.building_candidate import inspection_view
from tools.city_elevation import accessor, load_scene
from tools.city_package import approved_descriptor
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context
from tools.reconstruct import ROOT, matches_written_json, read_json
from tools.regularized_building import mesh_quality
from tools.terrain_conform import lift
from tools.terrain_elevation import SupportGrid

CAPABILITY = "approved_building_override_expansion_v1"
FIELD = "approved_overrides"
EXTRA = {"front_edge_world", "collision_policy"}


def policy():
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Packaged building approvals require their reviewed preservation capability.")
    return limits


def candidates(city):
    return [row for row in city["visual_overrides"] if EXTRA.intersection(row) or
            re.fullmatch(r"buildings/[0-9]+/building\.gltf", row["scene"])]


def check_map(parent, baseline, flat, expected):
    if baseline["files"][baseline["map"]] == expected:
        return False
    # A historical traffic enrichment wrote back the same flat file. Remove
    # only fields owned by the independently replayed, complete traffic batch.
    from tools.map_traffic_preservation import inventory as traffic_inventory

    if not baseline.get("traffic_data") or "traffic_controls" not in flat:
        raise ValueError("The original building approval map is missing.")
    proof = traffic_inventory(parent, baseline, flat)
    roads = flat["roads"]
    if (proof["additional_base_control_ids"] or len(proof["historical_road_ids"]) != len(roads) or
            any("traffic" not in row for row in roads)):
        raise ValueError("Incomplete historical road coverage before building approval replay.")
    original = {k: v for k, v in flat.items() if k != "traffic_controls"}
    original["roads"] = [{k: v for k, v in row.items() if k != "traffic"} for row in roads]
    if not matches_written_json(original, expected):
        raise ValueError("Cannot reproduce the exact pre-traffic map for the building approvals.")
    return True


def check_shell(path, preview, footprint, maximum):
    """Read the installed float32 shell, welding only the normal and material splits."""
    scene, buffers = load_scene(path)
    if (scene["nodes"] != [dict(name="RegularizedBuilding", mesh=0)] or scene.get("scene") != 0 or
            scene["scenes"] != [dict(nodes=[0])] or len(scene["meshes"]) != 1 or
            scene["meshes"][0]["name"] != "ContiguousArchitecturalShell"):
        raise ValueError("Unsupported approved building mesh layout.")
    parts = []
    count = 0
    for primitive in scene["meshes"][0]["primitives"]:
        pos, ids = primitive["attributes"]["POSITION"], primitive["indices"]
        vertex, index = (scene["accessors"][i] for i in (pos, ids))
        count += index["count"]
        if (primitive.get("mode", 4) != 4 or "targets" in primitive or
                vertex["type"] != "VEC3" or vertex["componentType"] != 5126 or
                index["type"] != "SCALAR" or index["componentType"] != 5125 or index["count"] % 3 or
                not 3 <= vertex["count"] <= index["count"] or count > 3*maximum):
            raise ValueError("Unsupported approved building primitive or exceeded triangle budget.")
        points = accessor(scene, buffers, pos)
        order = accessor(scene, buffers, ids).ravel()
        if order.max() >= len(points) or len(np.unique(order)) != len(points):
            raise ValueError("Invalid approved building mesh indices.")
        parts.append(points[order])
    if not parts:
        raise ValueError("Missing approved building geometry.")
    vertices, order = np.unique(np.vstack(parts), axis=0, return_inverse=True)
    measured = mesh_quality(vertices.astype(float), order.reshape(-1, 3))
    recorded = preview["quality"]
    # Export groups triangles by material, changing summation order for volume.
    volume = measured["signed_volume_m3"]
    if (not math.isclose(volume, recorded["signed_volume_m3"], rel_tol=1e-12) or
            dict(measured, signed_volume_m3=recorded["signed_volume_m3"]) != recorded or
            not np.array_equal(vertices.min(axis=0), np.asarray(preview["bounds_min"], dtype=np.float32)) or
            not np.array_equal(vertices.max(axis=0), np.asarray(preview["bounds_max"], dtype=np.float32))):
        raise ValueError("Installed approved building differs from its recorded topology or bounds.")
    outline = Polygon(np.array(footprint)[:, ::2])
    points = vertices[:, ::2]+np.asarray(preview["source_center_xz"])
    ground = points[vertices[:, 1] == 0]
    if (vertices[:, 1].min() != 0 or vertices[:, 1].max() != np.float32(preview["height_m"]) or len(ground) < 3 or
            not shapely.covers(outline.buffer(.25, join_style="mitre").buffer(1e-5), shapely.points(points)).all() or
            shapely.distance(outline.boundary, shapely.points(ground)).max() > 1e-5):
        raise ValueError("Approved shell base or decorative envelope differs from the source footprint.")
    return (points.min(axis=0)+points.max(axis=0))/2


def check_binding(row, active, original, flat, building, current, field, nodes, pinned, limits):
    key = row["building_id"]
    folder = str(PurePosixPath(row["scene"]).parent)
    if not re.fullmatch(r"buildings/(?:0|[1-9][0-9]*)", folder):
        raise ValueError("Building approval needs its original package folder: "+row["scene"])
    approval, preview, scene, credit = [folder+"/"+name for name in
                                        ("approval.json", "building_preview.json", "building.gltf", "ATTRIBUTION.md")]
    a, v = read_json(pinned(approval)), read_json(pinned(preview))
    if (not isinstance(a, dict) or not isinstance(v, dict) or
            not isinstance(a.get("baseline_source_hashes"), dict) or not isinstance(v.get("imagery_review"), dict)):
        raise ValueError("Expected a packaged approval and preview: "+key)
    files = {name: original["files"][name] for name in (approval, preview, scene, credit)}
    hashes = a["baseline_source_hashes"]
    if (a.get("active_scene_replacement_approved") is not True or a.get("active_source_modified") is not True or
            a.get("status") != "ACTIVE_ENGINE_INTEGRATION_AND_FULL_ROUTE_PASSED" or
            a.get("original_private_preview_gates_preserved") is not True or
            a.get("collision_policy") != "Original map data and inherited collision code, unchanged." or
            a.get("footprint_and_collision_surveyed") is not False or
            any(doc.get(k) is not False for doc in (a, v) for k in ("network_used", "inference_ran", "redistribution_approved")) or
            any(v.get(k) is not False for k in ("photo_textures_used", "depth_mesh_used", "active_map_modified",
                                                "permission_to_integrate_with_map")) or
            v["imagery_review"].get("private_review_only") is not True or a["imagery_review"] != v["imagery_review"] or
            a["approximation_inferred"] != v["inferred"] or not pinned(credit).stat().st_size or
            hashes["mesh_sha256"] != original["files"][original["scene"]] or hashes["map_sha256"] != v["map_sha256"] or
            a["replacement_report_sha256"] != files[preview] or a["replacement_geometry_sha256"] != v["geometry_sha256"] or
            not re.fullmatch("[0-9a-f]{64}", v["geometry_sha256"]) or
            a["replacement_gltf_sha256"] != files[scene] or v["gltf_sha256"] != files[scene]):
        raise ValueError("Missing or changed private approval, source, preview or asset binding: "+key)
    ring, front = building["footprint"], v["front_edge"]
    safe = re.sub("[^A-Za-z0-9_]", "_", key)
    names = ([f"{safe}_inferred_wall_{i}" for i in range(len(ring))] +
             [f"{safe}_inferred_roof_{i}" for i in range(len(building["collision_triangles"]))])
    center = v["source_center_xz"]
    if (a["building_id"] != key or v["building_id"] != key or a["target_footprint"] != ring or
            a["height_m"] != building["height_m"] or v["height_m"] != a["height_m"] or
            type(front) is not int or not 0 <= front < len(ring) or
            a["front_edge_world"] != [ring[front], ring[(front+1) % len(ring)]] or
            a["inspection_camera"] != inspection_view(building, front, flat) or
            a["original_visual_names"] != names or any(nodes[n] != 1 for n in names) or
            a["original_gltf_node_count"] != nodes.total() or
            a["target_collision_shape_count"] != len(building["collision_triangles"]) or
            current["collision_triangles"] != building["collision_triangles"] or
            current["height_m"] != building["height_m"] or
            a["replacement_rotation"] != [0, 0, 0] or a["replacement_scale"] != [1, 1, 1] or
            a["replacement_translation"] != [center[0], 0, center[1]] or
            a["replacement_triangles"] != v["quality"]["triangles"] or a["decorative_envelope_m"] != .25 or
            any(a["replacement_"+k] != v[k] for k in ("bounds_min", "bounds_max")) or
            len(v["base_footprint_local"]) != len(ring) or
            not np.allclose(np.array(v["base_footprint_local"])+center, np.array(ring)[:, ::2], rtol=0, atol=1e-6)):
        raise ValueError("Building approval lost its original footprint, camera, transform or collision: "+key)
    expected = approved_descriptor(a, folder)
    if "glazing_materials" in active:
        expected["glazing_materials"] = active["glazing_materials"]  # Independently checked by the glazing adapter.
    if expected != active:
        raise ValueError("Archived building descriptor differs from its original approval: "+key)
    x, z = check_shell(pinned(scene), v, ring, limits["maximum_scene_triangles"])
    expected = copy.deepcopy(expected)
    expected["translation"][1] += field.height(x, z)
    expected["front_edge_world"] = [lift(point, field) for point in expected["front_edge_world"]]
    camera = expected["inspection_camera"]
    delta = field.height(*camera["target"][::2])
    for k in ("position", "target"):
        camera[k][1] += delta
    if row != expected or abs(current["footprint"][0][1]-row["translation"][1]) > .0001:
        raise ValueError("Approved building no longer matches its terrain migration: "+key)
    return dict(building_id=key, scene=scene, files=files, map_sha256=hashes["map_sha256"],
                descriptor_sha256=signature(row), inherited_building_sha256=signature(current),
                native=dict(triangles=a["replacement_triangles"], hidden_meshes=len(names),
                            collision_shapes=a["target_collision_shape_count"]))


def inventory(parent, city, data):
    rows = candidates(city)
    archives = {str(PurePosixPath(name).parent) for name in city["files"]
                if re.fullmatch(r"buildings/[0-9]+/approval\.json", name)}
    if {str(PurePosixPath(row["scene"]).parent) for row in rows} != archives:
        raise ValueError("Missing or unbound archived building approval.")
    if not rows:
        return None
    limits = policy()
    if len(rows) > limits["maximum_overrides"]:
        raise ValueError("Approved building count exceeds its whole-batch budget.")
    if not city.get("terrain_migration") or city.get("redistribution_approved") is not False:
        raise ValueError("Packaged approvals require a private, terrain-migrated baseline.")

    def pinned(relative):
        return hashed_asset(parent, city, relative, limits["maximum_asset_bytes"])

    archive, original, flat = archived_context(parent, city, data, pinned)
    previous = candidates(original)
    by_id = {row.get("building_id"): row for row in previous}
    keys = {row.get("building_id") for row in rows}
    if (None in keys or keys != by_id.keys() or len(keys) != len(rows) or len(keys) != len(previous) or
            original.get("redistribution_approved") is not False):
        raise ValueError("Ambiguous, missing or newly claimed building approval.")
    nodes = Counter(n["name"] for n in read_json(pinned(original["scene"]))["nodes"])
    field = SupportGrid(read_json(pinned((PurePosixPath(archive).parent/"support.json").as_posix())))
    buildings = {b["id"]: b for b in flat["buildings"]}
    current = {b["id"]: b for b in data["buildings"]}
    bindings, views = [], []
    for row in sorted(rows, key=lambda r: r["building_id"]):
        key = row["building_id"]
        bindings.append(check_binding(row, by_id[key], original, flat, buildings[key], current[key],
                                      field, nodes, pinned, limits))
        view = row["inspection_camera"]
        views.append(dict(name=FIELD+"_"+signature(key)[:16], position=view["position"], target=view["target"],
                          fov=view["fov"]))
    maps = {r["map_sha256"] for r in bindings}
    if len(maps) != 1:
        raise ValueError("Packaged approvals must belong to one historical map.")
    pre_traffic = check_map(parent, original, flat, maps.pop())
    return dict(capability=CAPABILITY, bindings=bindings, capture_views=views, pre_traffic_map=pre_traffic,
                applied=0, retained=len(bindings), unsupported=0, deferred=0, scan_complete=True,
                collision_changed=False, historical_verification_reused=False, review_required=True)

"""Check an existing ground finish restricted to original, visible base batches."""
from collections import Counter
import copy

import numpy as np

from tools import ground_finish, scenery_materials
from tools.map_generator import signature
from tools.map_rendering_preservation import check_scene_prefix, hashed_asset, indexed_scene
from tools.reconstruct import ROOT, read_json

CAPABILITY = "inherited_base_ground_materials_v1"
BASE_MESHES = {"inferred_land", "inferred_banks", "mapped_roads"}


def policy():
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Base ground material preservation requires its review-limited capability.")
    return limits


def base_scene(report):
    changes = report["changed_surfaces"]
    if (not 1 <= len(changes) <= len(BASE_MESHES) or any(
            not isinstance(row, dict) or row.get("scope") != "base" or row.get("mesh") not in BASE_MESHES
            for row in changes) or len({row["mesh"] for row in changes}) != len(changes) or
            signature(report.get("profile")) != signature(ground_finish.profile())):
        raise ValueError("Expected a no-op or the shared base-only ground finish with unique material targets.")
    scene, = {row["scene"] for row in changes}
    return scene


def matches(source, archived, report, scene):
    """Prove the entire before/after delta, including rows left alone."""
    if (source.get("review_required") is not False or not isinstance(source.get("coverage"), list) or
            not isinstance(source.get("assignments"), list) or
            source.get("counts") != Counter(row["status"] for row in source["coverage"])):
        return False
    expected = copy.deepcopy(source)
    expected.update(source_manifest_sha256=report["source_manifest_sha256"], scene_paths_rebased=True)
    changes = ground_finish.apply_materials(expected, report["profile"], {scene})
    return (signature(changes) == signature(report["changed_surfaces"]) and
            signature(expected) == signature(archived))


def capture_view(name, faces, data):
    """Choose a large original face near the batch center, even after the map grows."""
    edges = np.diff(faces.astype(float), axis=1)
    normals = np.cross(edges[:, 0], edges[:, 1])
    areas = np.linalg.norm(normals, axis=1)
    if areas.max() < 1e-8:
        raise ValueError("Empty ground material target: "+name)
    centers = faces.mean(axis=1, dtype=float)
    distance = np.linalg.norm(centers-centers.mean(axis=0), axis=1)
    index = np.argmin(np.where(areas >= .9*areas.max(), distance, np.inf))
    target = centers[index]
    position = target+[1., 9., 4.]
    if name == "inferred_banks":
        # The exported banks are vertical. Face them from the water side.
        normal = normals[index]/areas[index]
        if abs(normal[1]) > 1e-5 or not data.get("water"):
            raise ValueError("Expected a vertical bank along inherited water.")
        water = np.asarray(data["water"]["triangles"], dtype=float).mean(axis=1)
        nearest = water[np.argmin(np.linalg.norm(water-target, axis=1))]
        if (nearest-target) @ normal < 0:
            normal = -normal
        position = target+normal*4+[0., 3., 0.]
    return dict(name="ground_finish_"+name, target=target.tolist(), position=position.tolist(), fov=60)


def check_active(parent, city, source, archived, scene, limits, data):
    base = indexed_scene(parent, city, scene, limits)
    original = base.doc
    current = original if city["scene"] == scene else indexed_scene(parent, city, city["scene"], limits).doc
    check_scene_prefix(city, original, current)
    active = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    scenery_materials.validate_report(active, city)
    hidden = {name for row in city["visual_overrides"] for name in row["original_visual_names"]}
    materials = scenery_materials.policy()
    native, views = {}, []
    for before, after in zip(source["assignments"], archived["assignments"]):
        if before == after:
            continue
        name = before["mesh"]
        if (name not in BASE_MESHES or name in hidden or before["scope"] != "base" or before["scene"] != scene or
                before["material_name"] != name or before["surface"] != 0 or before["mode"] != "detail" or
                before["basis"] != "shared_kit_role" or
                before["selection"] != dict(material=materials["roles"][name], strength=materials["strength"])):
            raise ValueError("Ground finish lacks the original shared base material: "+name)
        node, = [row for row in original["nodes"] if row["name"] == name]
        mesh = original["meshes"][node["mesh"]]
        primitive, = mesh["primitives"]
        material = original["materials"][primitive["material"]]
        if (material["name"] != name or not scenery_materials.eligible(material) or
                original["accessors"][primitive["indices"]]["count"] > 3*limits["maximum_surface_faces"]):
            raise ValueError("Ground finish needs a bounded original mesh with a matching material: "+name)
        scenery_materials.check_textured_target(source, before)
        scenery_materials.check_textured_target(archived, after, ground_revision=True)
        scenery_materials.check_textured_target(active, dict(after, scene=city["scene"]),
                                                ground_revision=True, inherited=True)
        faces = base.mesh(node["mesh"]).reshape(-1, 3, 3)
        if name in ("inferred_land", "mapped_roads"):
            field = "ground_collision_faces" if name == "inferred_land" else "road_collision_faces"
            if not np.array_equal(faces, np.asarray(data[field][:len(faces)], np.float32)):
                raise ValueError("Original ground finish surface no longer matches inherited collision: "+name)
        views.append(capture_view(name, faces, data))
        native[name] = after["selection"]
    expected = {node["name"] for node in original["nodes"]} & BASE_MESHES
    explicit = [row for row in active["assignments"] if row.get("basis") == "explicit_ground_finish_policy_v1"]
    if set(native) != expected or len(explicit) != len(native):
        raise ValueError("Require the complete original base finish, with no additional material changes.")
    return native, views

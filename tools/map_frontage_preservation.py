"""Continue a verified static designed-frontage batch during reviewed expansion."""
import copy
from pathlib import PurePosixPath
import re

import numpy as np

from tools.city_frontage import frontage_document, frontage_geometry, frontage_obstacles, street_edges
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.reconstruct import ROOT, read_json
from tools.regularized_building import build, gltf_document
from tools.scenery_materials import classify_material, legacy_roles, policy as material_policy
from tools.surface_policy import signature as material_signature

FIELD = "frontage"
CAPABILITY = "inherited_designed_frontage_expansion_v1"
REPORT = "frontage/report.json"
SCENE = "frontage/details.gltf"
ATTRIBUTION = "frontage/ATTRIBUTION.md"


def verify_overlay_materials(rows, document, label, revisions=None):
    rows = sorted(rows, key=lambda row: row["mesh"])
    cfg = material_policy()
    legacy = legacy_roles(cfg)
    materials = {material["name"]: material for material in document["materials"]}
    if [row["mesh"] for row in rows] != sorted(materials):
        raise ValueError(label+" needs complete applied material coverage for the overlay.")
    for row in rows:
        name = row["mesh"]
        family, _ = classify_material(name, materials[name], name, cfg, legacy)
        expected = (revisions or {}).get(name)
        selection_matches = row["selection"] == expected if expected else row["selection"]["material"] == family
        if ((row["scope"], row["surface"], row["material_name"], row["mode"]) != ("layer", 0, name, "detail") or
                not selection_matches or row["definition_sha256"] != material_signature(row["selection"])):
            raise ValueError(label+" material assignment differs from its registered semantic role.")
    return rows


def material_assignments(parent, city, layer, document, limits):
    path = hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"])
    rows = [row for row in read_json(path)["assignments"] if row["scene"] == layer["scene"]]
    return verify_overlay_materials(rows, document, "Frontage")


def closeup(building, detail, identity):
    ring = np.asarray(building["footprint"])[:, [0, 2]]
    side = detail["side"]
    a, b = ring[side], ring[(side+1) % len(ring)]
    tangent = (b-a)/np.linalg.norm(b-a)
    normal = np.array([tangent[1], -tangent[0]])
    x, z = a+tangent*detail["center_u_m"]
    return dict(name="frontage_"+signature(identity)[:16], fov=58,
                target=[x, 2.2, z], position=[x+5*normal[0], 2.55, z+5*normal[1]])


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Frontage needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        local = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return local

    if city.get(FIELD) != REPORT:
        raise ValueError("Frontage expansion requires the complete designed-shell batch; other frontage producers need review.")
    report = read_json(pinned(REPORT))
    source = report.get("source_manifest_sha256")
    rows, count = report["buildings"], report["added_triangles"]
    if (not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source) or
            report.get("kind") != "ARTIST_DESIGNED_FRONTAGE_VARIETY" or
            any(report.get(key) is not False for key in ("collision_changed", "imagery_used", "network_used",
                "inference_ran", "redistribution_approved")) or type(count) is not int or
            not 0 < count <= limits["maximum_triangles"] or not isinstance(rows, list) or
            not 1 <= len(rows) <= limits["maximum_buildings"] or
            len({row["building_id"] for row in rows}) != len(rows)):
        raise ValueError("Unsupported or incomplete designed frontage producer report.")
    pinned(ATTRIBUTION)
    installed = read_json(pinned(SCENE, scene=True))
    baseline_path, baseline, original_data = archived_context(parent, city, data, pinned)
    source_map = baseline["map"]
    if not baseline_path and city.get("expansion"):
        expansion = read_json(hashed_asset(parent, city, city["expansion"], limits["maximum_json_bytes"]))
        previous = expansion.get("reviewed_preservation", {}).get("finish_contracts", {}).get(FIELD)
        if previous:
            source_map = previous["source_map"]
            original_data = read_json(pinned(source_map))
            for key in ("buildings", "roads"):
                if data[key][:len(original_data[key])] != original_data[key]:
                    raise ValueError("Frontage source context is not an unchanged inherited feature prefix.")
            if data.get("water") != original_data.get("water"):
                raise ValueError("Frontage source water reservations changed.")
    pinned(source_map)
    if baseline.get(FIELD) != REPORT or baseline["files"].get(REPORT) != evidence[REPORT]:
        raise ValueError("Frontage report disagrees with the archived terrain migration baseline.")
    layer = static_layer(city, baseline, baseline_path, SCENE, ATTRIBUTION, pinned)
    if (layer.get("translation") != [0, 0, 0] or
            [row for row in city.get("visual_layers", []) if row.get("attribution") == ATTRIBUTION] != [layer] or
            sum(row["scene"] in {SCENE, layer["scene"]} for row in city.get("visual_layers", [])) != 1 or
            any(row["scene"] in {SCENE, layer["scene"]} for row in city["visual_overrides"])):
        raise ValueError("The designed frontage overlay must remain one world-space visual layer.")
    styles = read_json(ROOT/"config/frontage_styles.json")["styles"]
    originals = {row["id"]: row for row in original_data["buildings"]}
    buildings = {row["id"]: row for row in data["buildings"]}
    original_hosts = {row.get("building_id"): row for row in baseline["visual_overrides"]}
    hosts = {row.get("building_id"): row for row in city["visual_overrides"]}
    geometry, host_proofs, views = [], [], {}
    for row in rows:  # Keep the producer's batch order when verifying bytes.
        identity = row["building_id"]
        host, old = hosts[identity], original_hosts[identity]
        building = copy.deepcopy(originals[identity])
        if (host["scene"] != old["scene"] or host.get("translation") != old.get("translation") or
                any(buildings[identity][key] != building[key] for key in ("footprint", "height_m", "source_feature_id")) or
                any(point[1] != 0 for point in building["footprint"])):
            raise ValueError("Frontage lost its original static host geometry or rigid transform.")
        scene = host["scene"]
        design_path = (PurePosixPath(scene).parent/"design.json").as_posix()
        design = read_json(pinned(design_path))
        shell = read_json(pinned(scene, scene=True))
        if any(baseline["files"].get(path) != evidence[path] for path in (scene, design_path)):
            raise ValueError("Frontage host scene or design differs from the migration archive.")
        cfg = design["config"]
        style = styles[row["style"]]
        building["properties"]["building:levels"] = str(design["levels"])
        if (design.get("kind") != "ARTIST_DESIGNED_FRONTAGE_NOT_SURVEYED" or design["building_id"] != identity or
                design["frontage_pass"] != row["style"] or cfg["frontage_layout"] != style["layout"] or
                cfg["palette"]["door"] != style["glass"] or row["fronts"] != cfg["front_edges"] or
                row["fronts"] != street_edges(building, original_data["roads"], cfg["front_edge"])):
            raise ValueError("Frontage design, openings and source street edges disagree.")
        v, faces, palette, recipe = build(building, cfg)
        x, z = recipe["source_center_xz"]
        if host.get("translation") != [x, 0, z] or shell != gltf_document(v, faces, palette, cfg):
            raise ValueError("Frontage host shell differs from its installed regularized design.")
        parts, details = frontage_geometry(building, cfg, style, frontage_obstacles(identity, original_data))
        openings = [detail for detail in details if "kind" in detail]
        if details != design["details"] or len(openings) != row["openings"]:
            raise ValueError("Frontage placement no longer matches the shared opening recipe.")
        geometry.extend(parts)
        host_proofs.append(dict(building_id=identity, shell=scene, descriptor_sha256=signature(host),
                                building_sha256=signature(buildings[identity]), triangles=len(parts)*2))
        if parts and openings:
            detail = next((item for item in openings if item["side"] == cfg["front_edge"]), openings[0])
            views[identity] = closeup(building, detail, identity)
    expected = frontage_document(geometry)
    if all("extras" not in material for material in installed["materials"]):
        # Older shared batches predate role metadata; their color slots still
        # have exact registered legacy mappings in the material catalog.
        for material in expected["materials"]:
            material.pop("extras", None)
    if len(geometry)*2 != count or expected != installed:
        raise ValueError("Frontage overlay geometry or base material differs from the shared recipe.")
    surfaces = {}
    for node in installed["nodes"]:
        primitive, = installed["meshes"][node["mesh"]]["primitives"]
        surfaces[node["name"]] = installed["accessors"][primitive["indices"]]["count"]//3
    captures = [views[key] for key in sorted(views)[:limits["capture_budget"]]]
    return dict(capability=CAPABILITY, report=REPORT, source_map=source_map, evidence=evidence,
                bindings=[dict(scene=layer["scene"], surfaces=surfaces, descriptor_sha256=signature(layer))],
                hosts=sorted(host_proofs, key=lambda row: row["building_id"]), triangles=count,
                active_materials=material_assignments(parent, city, layer, installed, limits),
                capture_views=captures, uncaptured_buildings=len(views)-len(captures),
                historical_verification_reused=False)

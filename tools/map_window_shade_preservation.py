"""Preserve the complete additive window-shade history and its active shell bindings."""
from pathlib import PurePosixPath
import re

import numpy as np

from tools.city_building_details import shade_document, shade_placement
from tools.city_facade_relief import relief_asset_name
from tools.city_package import vector
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.reconstruct import ROOT, read_json
from tools.surface_materials import validate_selection
from tools.surface_policy import signature as material_signature

FIELD = "window_shades"
CAPABILITY = "inherited_window_shades_expansion_v1"
PREFIX = "building_details/shades/"


def material_rows(report, scene, roles, catalog):
    rows = sorted((row for row in report["assignments"] if row["scene"] == scene), key=lambda row: row["mesh"])
    if [row["mesh"] for row in rows] != sorted(roles):
        raise ValueError("Window shades require coverage for each installed panel and rail surface.")
    for row in rows:
        role, selection = row["mesh"], row["selection"]
        if ((row["scope"], row["surface"], row["material_name"], row["mode"]) != ("layer", 0, role, "detail") or
                selection["material"] != catalog[role] or row["definition_sha256"] != material_signature(selection)):
            raise ValueError("Window shade material lost its registered panel or rail role.")
        validate_selection({role: selection})
    return rows


def closeup(building, detail):
    side = int(detail["anchor_id"].rsplit("/", 2)[1])
    points = np.asarray(building["footprint"], dtype=float)
    edge = points[(side+1) % len(points)]-points[side]
    outward = np.array([edge[2], 0, -edge[0]])/np.linalg.norm(edge[[0, 2]])
    target = (np.asarray(detail["bounds_min"])+detail["bounds_max"])/2
    distance = max(4, np.linalg.norm(edge[[0, 2]])*.38)
    return dict(name="window_shades_"+signature(building["id"])[:16], fov=55,
                target=target.tolist(), position=(target+outward*distance+[0, .3, 0]).tolist())


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Window shades require the declared review-limited capability.")
    catalog = read_json(ROOT/"config/scenery_materials.json")["semantic_roles"]
    evidence = {}

    def pinned(path, *, scene=False):
        result = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return result

    path = city[FIELD]
    batches = []
    while True:
        if not isinstance(path, str) or path in evidence or len(batches) >= limits["maximum_batches"]:
            raise ValueError("Window shade report chain is missing, cyclic or over budget.")
        report = read_json(pinned(path))
        source = report.get("source_manifest_sha256")
        if (not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source) or
                path != PREFIX+source[:16]+"/report.json" or type(report.get("schema_version")) is not int or
                report["schema_version"] != 1 or report.get("kind") != "ADDITIVE_SHARED_WINDOW_SHADES" or
                report.get("automatic_pipeline_adapter") != "review_required_explicit_existing_shells_only" or
                any(report.get(key) is not False for key in ("collision_changed", "map_changed", "network_used")) or
                report.get("inherited_assets_preserved") is not True):
            raise ValueError("Unsupported window shade producer evidence.")
        rows, skipped = report["buildings"], report["skipped"]
        totals = (report["added_triangles"], report["triangles"])
        if (not isinstance(rows, list) or not 1 <= len(rows) <= limits["maximum_buildings"] or
                any(not isinstance(row, dict) or not isinstance(row.get("building_id"), str) for row in rows) or
                len({row["building_id"] for row in rows}) != len(rows) or
                not isinstance(skipped, list) or any(not isinstance(row, dict) or not isinstance(row.get("reason"), str)
                                                    for row in skipped) or
                not all(type(total) is int and 0 < total <= limits["maximum_triangles"] for total in totals)):
            raise ValueError("Invalid window shade building or triangle inventory.")
        batches.append((path, report))
        if "previous_report" not in report:
            break
        path = report["previous_report"]

    active = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    buildings = {row["id"]: row for row in data["buildings"]}
    layers = [row for row in city.get("visual_layers", []) if row["scene"].startswith(PREFIX)]
    by_scene = {row["scene"]: row for row in layers}
    bindings, views = [], {}
    previous_rows, total = [], 0
    for path, report in reversed(batches):
        rows = report["buildings"]
        added = rows[len(previous_rows):]
        if rows[:len(previous_rows)] != previous_rows or not added:
            raise ValueError("Window shade report rewrites inherited placements.")
        folder = PurePosixPath(path).parent.as_posix()
        attribution, coverage = folder+"/ATTRIBUTION.md", folder+"/scenery_finish.json"
        scenes = {folder+"/"+relief_asset_name(row["building_id"]) for row in added}
        if {name for name in city["files"] if name.startswith(folder+"/")} != {path, attribution, coverage, *scenes}:
            raise ValueError("Window shade report does not account for its entire archived batch.")
        pinned(attribution)
        historical = read_json(pinned(coverage))
        batch_triangles = 0
        for row in added:
            identity = row["building_id"]
            scene = folder+"/"+relief_asset_name(identity)
            entry, = [item for item in city["visual_overrides"] if item.get("building_id") == identity]
            layer = by_scene[scene]
            translation = entry.get("translation", [0, 0, 0])
            if (row["scene"] != scene or not vector(translation) or row["translation"] != translation or
                    layer != dict(scene=scene, attribution=attribution, translation=translation)):
                raise ValueError("Window shade layer lost its inherited shell or rigid transform.")
            building = buildings[identity]
            design_path = (PurePosixPath(entry["scene"]).parent/"design.json").as_posix()
            design = read_json(pinned(design_path))
            pinned(entry["scene"], scene=True)
            if row["source_report_sha256"] != evidence[design_path]:
                raise ValueError("Window shade source design hash changed.")
            geometry, details, support = shade_placement(parent, entry, building, design)
            if not np.allclose(translation, support, atol=1e-6, rtol=0):
                raise ValueError("Window shade shell moved away from source building support.")
            document = shade_document(geometry)
            if not details or row["details"] != details or read_json(pinned(scene, scene=True)) != document:
                raise ValueError("Window shade mesh, material or placement differs from the shared recipe.")
            surfaces = {
                node["name"]: document["accessors"][document["meshes"][node["mesh"]]["primitives"][0]["indices"]]["count"]//3
                for node in document["nodes"]
            }
            batch_triangles += sum(surfaces.values())
            bindings.append(dict(building_id=identity, scene=scene, shell=entry["scene"],
                                 building_sha256=signature(building), shell_descriptor_sha256=signature(entry),
                                 surfaces=surfaces, historical_materials=material_rows(historical, scene, surfaces, catalog),
                                 active_materials=material_rows(active, scene, surfaces, catalog)))
            views[identity] = closeup(building, next(detail for detail in details if detail["kind"] == "window_shade"))
        total += batch_triangles
        if (batch_triangles, total) != (report["added_triangles"], report["triangles"]):
            raise ValueError("Window shade report triangle totals disagree with installed meshes.")
        previous_rows = rows
    if (len(layers) != len(bindings) or set(by_scene) != {row["scene"] for row in bindings} or
            any(entry["scene"].startswith(PREFIX) for entry in city["visual_overrides"])):
        raise ValueError("Active window shade layers do not match the archived batches.")
    bindings.sort(key=lambda row: row["building_id"])
    captures = [views[key] for key in sorted(views)[:limits["capture_budget"]]]
    return dict(capability=CAPABILITY, report=city[FIELD], evidence=evidence, bindings=bindings,
                triangles=total, capture_views=captures, uncaptured_placements=len(bindings)-len(captures),
                historical_verification_reused=False)

"""Preserve static trim bound to an inherited shared low-rise shell."""
from pathlib import PurePosixPath
import re

import numpy as np
from shapely.geometry import Polygon

from tools.city_facade_relief import relief_asset_name, relief_for
from tools.city_package import vector
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.reconstruct import ROOT, gltf_document, read_json
from tools.surface_materials import validate_selection
from tools.surface_policy import signature as material_signature

FIELD = "facade_relief"
CAPABILITY = "inherited_facade_relief_expansion_v1"


def trim_assignment(report, scene):
    rows = [row for row in report["assignments"] if row["scene"] == scene]
    if len(rows) != 1:
        raise ValueError("Facade relief needs one covered trim material surface.")
    row = rows[0]
    if ((row["scope"], row["mesh"], row["surface"], row["material_name"], row["mode"]) !=
            ("layer", "trim", 0, "trim", "detail") or row["definition_sha256"] != material_signature(row["selection"])):
        raise ValueError("Facade relief material lost its trim-role binding.")
    validate_selection({"trim": row["selection"]})
    return row


def closeup(building, front, anchor):
    points = np.asarray(building["footprint"], dtype=float)
    a, b = points[[front, (front+1) % len(points)]]
    edge = (b-a)[[0, 2]]
    length = np.linalg.norm(edge)
    outward = np.array([edge[1], -edge[0]])/length
    x, z = ((a+b)/2)[[0, 2]]
    height = building["height_m"]
    dx, dz = outward*max(5, .65*length, height)
    return dict(name="facade_relief_"+signature(anchor)[:16], fov=58,
                target=[x, a[1]+.5*height, z], position=[x+dx, a[1]+.57*height, z+dz])


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Facade relief requires its declared review-limited capability.")
    evidence = {}

    def read(path, *, mesh=False, archive=True):
        value = read_json(hashed_asset(parent, city, path,
                                      limits["maximum_scene_bytes" if mesh else "maximum_json_bytes"]))
        if archive:
            evidence[path] = city["files"][path]
        return value

    path = city[FIELD]
    if not isinstance(path, str):
        raise ValueError("Facade relief requires a hashed producer report.")
    report = read(path)
    source = report.get("source_city_sha256")
    if (not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source) or
            path != f"facade_relief/{source[:16]}/report.json" or type(report.get("schema_version")) is not int or
            report["schema_version"] != 1 or report.get("kind") != "ADDITIVE_LOWRISE_FACADE_RELIEF" or
            report.get("automatic_pipeline_adapter") != "review_required_existing_templates_only" or
            any(report.get(key) is not False for key in ("collision_changed", "map_changed", "network_used")) or
            report.get("inherited_assets_preserved") is not True):
        raise ValueError("Unsupported facade relief producer evidence.")
    rows = report.get("placements")
    if (not isinstance(rows, list) or not 1 <= len(rows) <= limits["maximum_placements"] or
            any(not isinstance(row, dict) or not isinstance(row.get("building_id"), str) or
                type(row.get("triangles")) is not int or row["triangles"] < 1 for row in rows) or
            sum(row["triangles"] for row in rows) > limits["maximum_triangles"]):
        raise ValueError("Facade relief needs a bounded placement and triangle inventory.")
    identities = {row["building_id"] for row in rows}
    if len(identities) != len(rows) or not isinstance(report.get("skipped"), list) or any(
            not isinstance(row, dict) or not isinstance(row.get("reason"), str) or row.get("building_id") in identities
            for row in report["skipped"]):
        raise ValueError("Facade relief report has duplicate or inconsistent placement decisions.")
    folder = PurePosixPath(path).parent.as_posix()
    attribution = folder+"/ATTRIBUTION.md"
    coverage = folder+"/scenery_finish.json"
    trim_scenes = {folder+"/"+relief_asset_name(identity) for identity in identities}
    if ({name for name in city["files"] if name.startswith(folder+"/")} != {path, attribution, coverage, *trim_scenes} or
            any(entry["scene"] in trim_scenes for entry in city["visual_overrides"])):
        raise ValueError("Facade relief report does not account for its entire archived trim batch.")
    hashed_asset(parent, city, attribution, limits["maximum_json_bytes"])
    evidence[attribution] = city["files"][attribution]
    historical = read(coverage)
    # The active coverage report is rebased by each expansion. Pin the trim
    # assignment row, without treating the old whole-scene audit as active.
    active = read(city["scenery_finish"], archive=False)
    buildings = {row["id"]: row for row in data["buildings"]}
    bindings, views = [], []
    for row in sorted(rows, key=lambda item: item["building_id"]):
        identity = row["building_id"]
        building = buildings[identity]
        entry, = [entry for entry in city["visual_overrides"] if entry.get("building_id") == identity]
        scene = folder+"/"+relief_asset_name(identity)
        layer, = [entry for entry in city.get("visual_layers", []) if entry["scene"] == scene]
        translation = entry.get("translation", [0, 0, 0])
        anchor = identity+"/facade/framed"
        if (row.get("scene") != scene or row.get("anchor_id") != anchor or row.get("kit_version") != 1 or
                row.get("basis") != "artist_inferred" or not vector(translation) or row.get("support") != dict(
                    basis="verified existing rigid template transform", translation=translation) or
                layer != dict(scene=scene, attribution=attribution, translation=translation)):
            raise ValueError("Facade relief layer lost its inherited building and trim transform.")
        stem = PurePosixPath(entry["scene"]).parent
        design = read((stem/"design.json").as_posix())
        hashed_asset(parent, city, entry["scene"], limits["maximum_scene_bytes"])
        evidence[entry["scene"]] = city["files"][entry["scene"]]
        points = np.asarray(building["footprint"], dtype=float)
        x, z = Polygon(points[:, [0, 2]]).centroid.coords[0]
        if not np.allclose(translation, [x, points[0, 1], z], atol=1e-6, rtol=0):
            raise ValueError("Facade relief transform does not match the source building's rigid support.")
        surfaces, details = relief_for(parent, entry, building)
        actual = read(scene, mesh=True)
        if (details != row.get("details") or row["triangles"] != sum(len(face)-2 for _, face, _, _ in surfaces) or
                actual != gltf_document(surfaces, batch_prefixes={"trim_": "trim"})):
            raise ValueError("Facade relief triangles, trim material or reported details differ from the shared recipe.")
        positions = np.asarray([point for _, face, _, _ in surfaces for point in face])+translation
        for field, bound in (("bounds_min", positions.min(axis=0)), ("bounds_max", positions.max(axis=0))):
            if not vector(row.get(field)) or not np.allclose(row[field], bound, atol=1e-6, rtol=0):
                raise ValueError("Facade relief report bounds differ from its trim geometry.")
        bindings.append(dict(building_id=identity, anchor_id=anchor, scene=scene, shell=entry["scene"],
                             building_sha256=signature(building), shell_descriptor_sha256=signature(entry),
                             triangles=row["triangles"], historical_material=trim_assignment(historical, scene),
                             active_material=trim_assignment(active, scene)))
        if len(views) < limits["capture_budget"]:
            views.append(closeup(building, design["front_edge"], anchor))
    return dict(capability=CAPABILITY, report=path, evidence=evidence, bindings=bindings, capture_views=views,
                uncaptured_placements=len(bindings)-len(views), historical_verification_reused=False)

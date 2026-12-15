"""Preserve one reviewed batch of static aprons on inherited exported ground."""
import hashlib
import json
from pathlib import PurePosixPath
import re

import numpy as np
import shapely
from shapely.geometry import Polygon, shape

from tools.city_facade_relief import indexed_geometry
from tools.city_terrain_sidewalks import surfaces_agree
from tools.city_urban_surfaces import CONCRETE_COLOR, ground_faces
from tools.city_elevation import load_scene
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, gltf_document, read_json
from tools.surface_materials import validate_selection
from tools.surface_policy import signature as material_signature

FIELD = "urban_surfaces"
CAPABILITY = "inherited_urban_surfaces_expansion_v1"
ROLE = "Urban_concrete"
PRECISION_M = .0003  # glTF float32 and boolean clipping at triangle edges


def material_assignment(report, scene):
    row, = [row for row in report["assignments"] if row["scene"] == scene]
    selection = row["selection"]
    if ((row["scope"], row["mesh"], row["surface"], row["material_name"], row["mode"]) !=
            ("layer", ROLE, 0, ROLE, "detail") or selection["material"] != "concrete_cast" or
            row["definition_sha256"] != material_signature(selection)):
        raise ValueError("Urban apron lost its concrete material assignment.")
    validate_selection({ROLE: selection})
    return row


def verify_mesh(row, translation, path, material, ground, ground_coverage, cfg):
    document, buffers = load_scene(path)
    if (document["nodes"] != [dict(name=ROLE, mesh=0, extras={"inferred": True})] or
            document["materials"] != [material] or document["scenes"] != [{"nodes": [0]}] or
            document["scene"] != 0 or len(document["meshes"]) != 1):
        raise ValueError("Urban apron no longer uses the static concrete mesh contract.")
    geometry = indexed_geometry(document, buffers)
    triangles = geometry[(ROLE, 0)].reshape(-1, 3, 3)+translation
    if len(geometry) != 1 or len(triangles) != row["triangles"] or not np.isfinite(triangles).all():
        raise ValueError("Urban apron triangle inventory changed.")
    bounds = triangles.reshape(-1, 3)
    if not (np.allclose(bounds.min(axis=0), row["bounds_min"], atol=PRECISION_M, rtol=0) and
            np.allclose(bounds.max(axis=0), row["bounds_max"], atol=PRECISION_M, rtol=0)):
        raise ValueError("Urban apron mesh bounds disagree with the producer report.")
    surface = TriangleSurface(triangles)
    area = shape(row["geometry"])
    if (area.is_empty or not area.is_valid or area.geom_type not in {"Polygon", "MultiPolygon"} or
            not np.isfinite(shapely.get_coordinates(area)).all() or
            len(surface.polygons) != len(triangles) or abs(area.area-row["area_m2"]) > 1e-6 or
            not area.buffer(PRECISION_M).covers(surface.coverage) or
            not surface.coverage.buffer(PRECISION_M).covers(area) or
            abs(sum(shapely.area(surface.polygons))-surface.coverage.area) > PRECISION_M):
        raise ValueError("Urban apron footprint disagrees with the report or contains overlapping triangles.")
    if (not ground_coverage.covers(surface.coverage) or
            np.any(np.linalg.norm(surface.planes[:, :2], axis=1) > cfg["maximum_slope"]+PRECISION_M) or
            not surfaces_agree(surface.coverage, surface, ground, offset=cfg["surface_offset_m"])):
        raise ValueError("Urban apron no longer follows the inherited ground support.")
    return area


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Urban aprons require their review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        result = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return result

    path = city[FIELD]
    if not isinstance(path, str):
        raise ValueError("Urban aprons need a hashed producer report.")
    report = read_json(pinned(path))
    source = report.get("source_city_sha256")
    cfg = report["profile"]
    if (not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source) or
            path != f"urban_surfaces/{source[:16]}/report.json" or report.get("schema_version") != 1 or
            report.get("kind") != "INFERRED_URBAN_SURFACES" or cfg.get("schema_version") != 1 or
            cfg.get("version") != 1 or cfg.get("context") != "urban" or
            not .01 <= cfg["maximum_slope"] <= .3 or not .01 <= cfg["surface_offset_m"] <= .025 or
            not .02 <= cfg["building_gap_m"] <= .3 or not 1 <= cfg["apron_width_m"] <= 12 or
            hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest() != report.get("profile_sha256") or
            report.get("policy") != cfg["basis"] or report.get("inherited_assets_preserved") is not True or
            any(report.get(key) is not False for key in ("collision_changed", "map_changed", "network_used", "access_verified"))):
        raise ValueError("Unsupported urban apron producer evidence.")
    rows = report["placements"]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= limits["maximum_placements"] or
            type(report["added_buildings"]) is not int or report["added_buildings"] != len(rows) or
            any(type(row["triangles"]) is not int or row["triangles"] <= 0 for row in rows) or
            sum(row["triangles"] for row in rows) > limits["maximum_triangles"] or
            len({row["building_id"] for row in rows}) != len(rows)):
        raise ValueError("Urban apron preservation needs one complete producer batch within budget.")
    folder = PurePosixPath(path).parent.as_posix()
    attribution, coverage = folder+"/ATTRIBUTION.md", folder+"/scenery_finish.json"
    scenes = {row["scene"] for row in rows}
    layers = [entry for entry in city.get("visual_layers", []) if entry["scene"].startswith("urban_surfaces/")]
    by_scene = {entry["scene"]: entry for entry in layers}
    if (len(layers) != len(rows) or set(by_scene) != scenes or
            {name for name in city["files"] if name.startswith(folder+"/")} != {path, attribution, coverage, *scenes} or
            any(entry["scene"].startswith("urban_surfaces/") for entry in city["visual_overrides"])):
        raise ValueError("Urban apron report does not account for the complete active batch.")
    pinned(attribution)
    historical = read_json(pinned(coverage))
    active = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    ground = TriangleSurface(ground_faces(parent, city))
    ground_coverage = ground.coverage.buffer(PRECISION_M)
    material = gltf_document([(ROLE, [[0, 0, 0], [0, 0, 1], [1, 0, 0]], CONCRETE_COLOR, True)])["materials"][0]
    buildings = {row["id"]: row for row in data["buildings"]}
    bindings, views = [], []
    for row in sorted(rows, key=lambda row: row["building_id"]):
        identity, scene = row["building_id"], row["scene"]
        building = buildings[identity]
        footprint = np.asarray(building["footprint"])
        translation = footprint.mean(axis=0).tolist()
        anchor = identity+"/urban-apron/v1"
        filename = hashlib.sha256(identity.encode()).hexdigest()[:20]+".gltf"
        if (scene != folder+"/"+filename or row["anchor_id"] != anchor or row["kit"] != "urban_ground" or
                row["kit_version"] != 1 or row["profile_version"] != 1 or row["basis"] != "artist_inferred_urban_surface" or
                row["support"] != dict(kind="exported_ground_triangles", offset_m=cfg["surface_offset_m"],
                                       maximum_slope=cfg["maximum_slope"]) or
                by_scene[scene] != dict(scene=scene, attribution=attribution, translation=translation)):
            raise ValueError("Urban apron lost its inherited source, transform or support binding.")
        area = verify_mesh(row, translation, pinned(scene, scene=True), material, ground, ground_coverage, cfg)
        host = Polygon(footprint[:, [0, 2]])
        apron = host.buffer(cfg["apron_width_m"], join_style="mitre").difference(
            host.buffer(cfg["building_gap_m"], join_style="mitre"))
        if not apron.buffer(PRECISION_M).covers(area):
            raise ValueError("Urban apron lies outside its host building's apron envelope.")
        bindings.append(dict(building_id=identity, scene=scene, anchor_id=anchor, triangles=row["triangles"],
                             building_sha256=signature(building), historical_material=material_assignment(historical, scene),
                             active_material=material_assignment(active, scene)))
        if len(views) < limits["capture_budget"]:
            point = max(shapely.get_parts(area), key=lambda part: part.area).representative_point()
            target = [point.x, row["bounds_max"][1], point.y]
            views.append(dict(name="urban_surfaces_"+signature(anchor)[:16], fov=58,
                              target=target, position=[point.x+7, target[1]+12, point.y+7]))
    if abs(sum(row["area_m2"] for row in rows)-report["added_area_m2"]) > 1e-6:
        raise ValueError("Urban apron report has inconsistent total area.")
    return dict(capability=CAPABILITY, report=path, evidence=evidence, bindings=bindings,
                capture_views=views, uncaptured_placements=len(bindings)-len(views), historical_verification_reused=False)

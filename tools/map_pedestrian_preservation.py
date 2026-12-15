"""Preserve archived pedestrian paving and the disposition of its planter layer."""
from pathlib import PurePosixPath
import re

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, shape

from tools.city_design import flat_road_sections
from tools.city_facade_relief import scene_geometry
from tools.city_finish import PALETTE, furniture_geometry
from tools.city_pedestrian import entrance, profile
from tools.map_paving_preservation import street_owner
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, gltf_document, read_json

FIELD = "pedestrian"
CAPABILITY = "inherited_pedestrian_expansion_v1"
REPORT = "pedestrian/design.json"
STREET = "pedestrian/streets.gltf"
PLANTING = "pedestrian/planting.gltf"
ATTRIBUTION = "pedestrian/ATTRIBUTION.md"
TOLERANCE = .0002


def faces(geometry, role):
    return geometry.get((role, 0), np.empty((0, 3))).reshape(-1, 3, 3)


def flat_paving(geometry, elevation):
    triangles = faces(geometry, "sidewalk")
    return TriangleSurface(triangles[np.max(np.abs(triangles[:, :, 1]-elevation), axis=1) <= TOLERANCE])


def connection(row, selection, opening, sections, cfg):
    area, centerline = shape(row["route"]), shape(row["centerline"])
    p, normal = opening["position"], opening["normal"]
    roads = [(LineString(np.asarray(road["centerline"])[:, [0, 2]]), road["width_m"]) for road in sections]
    if not roads:
        raise ValueError("Inherited pedestrian approach lost its selected flat road section.")
    road, width = min(roads, key=lambda item: item[0].distance(Point(p)))
    q = np.array(road.interpolate(road.project(Point(p))).coords[0])
    distance = np.linalg.norm(q-p)
    if not 2 < distance < 35 or normal @ ((q-p)/distance) < .7:
        raise ValueError("Inherited pedestrian approach no longer faces its recorded road.")
    target = q-(q-p)/distance*(width/2+cfg["road_gap_m"])
    default = 3 if row["kind"] == "pedestrian" else opening["opening_width_m"]+1
    if (row["kind"] not in {"pedestrian", "driveway"} or
            any(row[key] != selection[key] for key in ("kind", "building_id", "road_id")) or
            row["width_m"] != selection.get("width_m", default) or
            not np.allclose(row["entrance"], p, atol=TOLERANCE, rtol=0) or
            not np.allclose(row["target"], target, atol=TOLERANCE, rtol=0) or
            not centerline.equals_exact(LineString([p+normal*.02, target]), TOLERANCE) or
            not area.is_valid or area.geom_type not in {"Polygon", "MultiPolygon"} or area.is_empty or
            abs(area.area-row["area_m2"]) > TOLERANCE or centerline.difference(area.buffer(.055)).length > .06):
        raise ValueError("Inherited route does not match its selected entrance and road.")
    return area


def planter_status(city, baseline, baseline_path, report, paving, pinned):
    items = report["planter_instances"]
    layers = baseline.get("visual_layers", [])
    active = city.get("visual_layers", [])
    if not items:
        if any(row["attribution"] == ATTRIBUTION or row["scene"] == PLANTING for row in [*layers, *active]):
            raise ValueError("Unexpected pedestrian planter layer.")
        return "none"
    expected = gltf_document(furniture_geometry(items, report["settings"]["curb_height_m"]),
                             batch_prefixes={role+"_": "Furniture_"+role for role in PALETTE})
    if read_json(pinned(PLANTING, scene=True)) != expected:
        raise ValueError("Historical pedestrian planter geometry differs from its report.")
    if any(row["scene"] == PLANTING for row in layers):
        entry = static_layer(city, baseline, baseline_path, PLANTING, ATTRIBUTION, pinned)
        if entry != dict(scene=entry["scene"], attribution=ATTRIBUTION, translation=[0, 0, 0]):
            raise ValueError("Inherited pedestrian planter transform changed.")
        y = report["settings"]["curb_height_m"]
        for item in items:
            support = paving.qualify(Polygon(item["footprint"]), support_policy())
            if abs(support["elevation_m"]-y) > TOLERANCE:
                raise ValueError("Inherited pedestrian planter mount changed.")
        return "installed"
    if any(row["attribution"] == ATTRIBUTION or city["files"][row["scene"]] == city["files"][PLANTING]
           for row in [*layers, *active]):
        raise ValueError("Archived pedestrian planter was unexpectedly reinstated.")
    return "archived"


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Pedestrian preservation requires its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        result = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return result

    baseline_path, baseline, source = archived_context(parent, city, data, pinned)
    if (not baseline_path or city[FIELD] != REPORT or baseline.get(FIELD) != REPORT or
            not city.get("rendering_repairs", {}).get("paving_uv")):
        raise ValueError("Pedestrian preservation needs a terrain archive and independently verified active paving.")
    archived_paths = {REPORT, STREET, ATTRIBUTION, "pedestrian/plan.json", "pedestrian/paving_uv.json",
                      "pedestrian/charts.json"}
    if not archived_paths <= baseline["files"].keys():
        raise ValueError("Terrain archive lacks the original pedestrian producer files.")
    report = read_json(pinned(REPORT))
    plan = read_json(pinned("pedestrian/plan.json"))
    rows = report["connections"]
    selected = {row["building_id"]: row for row in plan["connections"]}
    cfg = profile(plan.get("settings"))
    if (plan.get("schema_version") != 1 or report["kind"] != "ARTIST_INFERRED_PEDESTRIAN_CONTINUITY" or
            not re.fullmatch(r"[0-9a-f]{64}", report["source_manifest_sha256"]) or
            any(report.get(key) is not False for key in
                ("collision_changed", "network_used", "imagery_used", "inference_ran", "redistribution_approved")) or
            cfg != report["settings"] or report["decorated_road_ids"] != plan["road_ids"] or
            report["paving_uv"] != "pedestrian/paving_uv.json" or report["paving_chart_map"] != "pedestrian/charts.json" or
            not 1 <= len(rows) == len(selected) == len(plan["connections"]) <= limits["maximum_connections"] or
            set(selected) != {row["building_id"] for row in rows} or
            len(report["planter_instances"]) > 2*len(rows)):
        raise ValueError("Unsupported pedestrian report or changed original selections.")
    for path in (ATTRIBUTION, report["paving_uv"], report["paving_chart_map"]):
        pinned(path)
    sections = flat_road_sections(source, plan["road_ids"])
    # The later traffic archive can add traffic metadata to the same road
    # sections. It is verified independently of the pedestrian geometry.
    fields = ("id", "source_road_id", "source_vertex_range", "centerline", "width_m")
    if ([[row[key] for key in fields] for row in sections] !=
            [[row[key] for key in fields] for row in report["flat_sections"]]):
        raise ValueError("Archived pedestrian street sections no longer match their mapped roads.")
    original = scene_geometry(pinned(STREET, scene=True))
    active = scene_geometry(pinned(street_owner(city)["scene"], scene=True))
    y = cfg["curb_height_m"]
    paving, old_paving = flat_paving(active, y), flat_paving(original, y)
    old_drive = faces(original, "driveway")
    if not np.array_equal(old_drive, faces(active, "driveway")):
        raise ValueError("Inherited visual driveway profile or geometry changed.")
    driveway = TriangleSurface(old_drive).coverage
    descriptors = {row["building_id"]: row for row in baseline["visual_overrides"] if "building_id" in row}
    installed = {row["building_id"]: row for row in city["visual_overrides"] if "building_id" in row}
    bindings, views = [], []
    for row in sorted(rows, key=lambda item: item["building_id"]):
        identity = row["building_id"]
        prior, current = descriptors[identity], installed[identity]
        if prior["translation"][::2] != current["translation"][::2]:
            raise ValueError("Inherited pedestrian entrance host moved horizontally.")
        pinned((PurePosixPath(prior["scene"]).parent/"design.json").as_posix())
        opening = entrance(parent, baseline, source, row)
        area = connection(row, selected[identity], opening,
                          [section for section in sections if section["source_road_id"] == row["road_id"]], cfg)
        apron = row["kind"] == "driveway"
        coverages = (driveway,) if apron else (old_paving.coverage, paving.coverage)
        if any(not cover.buffer(TOLERANCE).covers(area) for cover in coverages):
            raise ValueError("Inherited pedestrian route has missing exported paving.")
        bindings.append(dict(building_id=identity, road_id=row["road_id"], kind=row["kind"], area=row["route"]))
        if len(views) < limits["capture_budget"]:
            x, z = area.centroid.coords[0]
            landing = np.array(row["target"])
            outward = landing-opening["position"]
            outward /= np.linalg.norm(outward)
            right = np.array([-outward[1], outward[0]])
            # Look in from the road rather than placing the camera through
            # the host facade on one of the two sides of the street.
            cx, cz = landing+3*outward+4*right
            views.append(dict(name=f"pedestrian_{len(views):02d}", position=[cx, 8, cz],
                              target=[x, y, z], fov=60))
    if report["planter_instances"] and PLANTING not in baseline["files"]:
        raise ValueError("Terrain archive lacks the historical planter asset.")
    plants = planter_status(city, baseline, baseline_path, report, paving, pinned)
    return dict(capability=CAPABILITY, report=REPORT, evidence=evidence, bindings=bindings,
                planters=plants, capture_views=views, historical_verification_reused=False)

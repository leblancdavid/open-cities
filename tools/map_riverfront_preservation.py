"""Preserve an archived riverfront batch and its supported landscaping revisions."""
import hashlib
from pathlib import PurePosixPath
import re

import numpy as np
import shapely
from shapely.geometry import Point, Polygon, shape
from shapely.strtree import STRtree

from tools.city_design import flat_road_sections
from tools.city_elevation import migrated_scene_name
from tools.city_facade_relief import scene_geometry
from tools.city_pedestrian import entrance, profile
from tools.city_riverfront import bank_profile
from tools.city_urban_surfaces import ground_faces
from tools.map_paving_preservation import street_owner
from tools.map_pedestrian_preservation import connection, flat_paving
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, read_json

FIELD = "riverfront"
CAPABILITY = "inherited_riverfront_expansion_v1"
REPORT = "riverfront/design.json"
STREET = "riverfront/streets.gltf"
SCENE = "riverfront/landscaping.gltf"
ATTRIBUTION = "riverfront/ATTRIBUTION.md"
MEADOW = ("Riverfront_meadow", 0)
ROLES = {f"Riverfront_{role}" for role in ("meadow", "earth", "grass", "gold", "shrub", "leaf",
                                             "rock", "rock_light", "bark")}
TOLERANCE = .0003
REVISION_STEPS = (
    ("natural_props", "BOUNDED_NATURAL_PROP_VARIATION", 2),
    ("natural_branching", "BOUNDED_BRANCHING_VARIATION", 3),
    ("natural_planting", "DETAILED_CLUSTERED_NATURAL_PLANTING", 4),
    ("natural_bulk", "NATURAL_BULK_AND_ROOTS", 5),
)


def historical_successor(current, folder, document, kind, revision):
    name = hashlib.sha256(current.encode()).hexdigest()[:20]+".gltf"
    path = f"{folder}/{name}"
    if (document.get("kind") != kind or document.get("schema_version") != 1 or
            document.get("revision") != revision or document.get("collision_changed") is not False or
            document.get("terrain_changed") is not False or document["scenes"].get(current) != path):
        raise ValueError("Riverfront scene has an unsupported or broken landscaping revision.")
    return path


def landscaping_lineage(city, baseline, baseline_path, original, live, pinned):
    prior, = [row for row in baseline.get("visual_layers", []) if row["scene"] == SCENE]
    if prior != dict(scene=SCENE, attribution=ATTRIBUTION, translation=[0, 0, 0]):
        raise ValueError("Unsupported archived riverfront layer descriptor.")
    active, = [row for row in city.get("visual_layers", []) if row["attribution"] == ATTRIBUTION]
    if city[FIELD] == REPORT:
        if static_layer(city, baseline, baseline_path, SCENE, ATTRIBUTION, pinned) != active:
            raise ValueError("Active riverfront layer does not match its archived export.")
        return active["scene"]
    if city[FIELD] != "natural_bulk/riverfront.json":
        raise ValueError("Unsupported active riverfront revision.")

    current = (PurePosixPath(baseline_path).parent/migrated_scene_name(prior)).as_posix()
    if city["files"].get(current) != city["files"][SCENE]:
        raise ValueError("Riverfront terrain alias did not retain its original geometry.")
    pinned(current, scene=True)
    for folder, kind, revision in REVISION_STEPS:
        report = read_json(pinned(f"{folder}/report.json"))
        current = historical_successor(current, folder, report, kind, revision)
        pinned(current, scene=True)
    if report.get("anchors_changed") is not False or active != dict(prior, scene=current):
        raise ValueError("Active riverfront layer lost its original transform or bulk revision.")

    planting = read_json(pinned("natural_planting/riverfront.json"))
    bulk = read_json(pinned("natural_bulk/planting.json"))
    latest = read_json(pinned(city["natural_planting"]))
    basis = {key: value for key, value in original.items() if key != "clusters"}
    reference = dict(basis, natural_planting_report="natural_planting/report.json")
    if (any({k: v for k, v in doc.items() if k != "clusters"} != reference for doc in (planting, live)) or
            bulk.get("bulk_report") != "natural_bulk/report.json" or
            current not in bulk["scenes"].values() or current not in latest["scenes"].values() or
            bulk["clusters"] != latest["clusters"]):
        raise ValueError("Riverfront revisions changed the original paving, masks or final cluster evidence.")
    planted = {row["stable_id"]: row for row in planting["clusters"]}
    records = {row["identity"]: row for row in bulk["clusters"]}
    active_ids = {row["stable_id"] for row in live["clusters"]}
    if len(active_ids) != len(live["clusters"]) or active_ids != planted.keys() or active_ids != records.keys():
        raise ValueError("Riverfront revision does not cover the complete inherited cluster batch.")
    for item in live["clusters"]:
        identity = item["stable_id"]
        prior_item, record = planted[identity], records[identity]
        expected = dict(prior_item, footprint=record["footprint"], envelope=record["bounds"],
                        kit_version=record["kit_version"])
        # Bulk revision five labelled the whole bank batch, including grass
        # whose geometry and detailed planting record stayed at revision four.
        if item["kind"] == "grass" and item["kit_version"] == report["revision"]:
            expected["kit_version"] = report["revision"]
        if (identity != "inherited_bank/"+item["seed"] or item != expected or
                item["position"] != record["position"][::2] or item["support_y_m"] != record["support_y_m"]):
            raise ValueError("Inherited riverfront cluster lost its revised geometry or mounting record.")
    return current


def check_landscape(parent, city, data, original, live, earlier, installed, limits):
    count = sum(len(points)//3 for points in installed.values())
    if (not 1 <= count <= limits["maximum_triangles"] or
            any(role not in ROLES or surface != 0 or not np.isfinite(points).all()
                for (role, surface), points in installed.items()) or
            not np.array_equal(earlier[MEADOW], installed[MEADOW])):
        raise ValueError("Riverfront scene exceeds its supported geometry or changed its meadow.")
    mask, meadow = shape(original["allowed_bank_geometry"]), shape(original["meadow_geometry"])
    if (mask.is_empty or not mask.is_valid or meadow.is_empty or not meadow.is_valid or
            not mask.buffer(TOLERANCE).covers(meadow)):
        raise ValueError("Invalid archived riverfront planting masks.")
    source = {row["seed"]: row for row in original["clusters"]}
    active = {row["seed"]: row for row in live["clusters"]}
    if (source.keys() != active.keys() or not 1 <= len(source) <= limits["maximum_clusters"] or
            len(source) != len(original["clusters"]) or len(active) != len(live["clusters"])):
        raise ValueError("Riverfront inherited cluster seeds changed.")

    terrain = TriangleSurface(ground_faces(parent, city))
    water = TriangleSurface(data["water"]["triangles"]).coverage
    roads = TriangleSurface(data["road_collision_faces"]).coverage
    earth_faces = installed["Riverfront_earth", 0].reshape(-1, 3, 3)
    earth = shapely.convex_hull(shapely.multipoints(earth_faces[:, :, [0, 2]]))
    earth_index = STRtree(earth)
    footprints, bindings = [], []
    for seed, row in sorted(active.items()):
        foot = Polygon(row["footprint"])
        mounts = earth_index.query(foot, predicate="intersects")
        if (not re.fullmatch(r"[0-9a-f]{64}", seed) or row["kind"] != source[seed]["kind"] or
                not foot.is_valid or not foot.covers(Point(row["position"])) or
                not meadow.buffer(TOLERANCE).covers(foot) or water.intersects(foot) or roads.intersects(foot) or
                not len(mounts)):
            raise ValueError("Riverfront cluster is outside its inherited bank envelope or missing its earth mount.")
        support = terrain.qualify(foot, support_policy())
        y = row.get("support_y_m", 0)
        # The archived visual earth mound may sit slightly above or sink
        # into the support plane; it is not a collision or terrain surface.
        if (any(abs(support[key]-y) > TOLERANCE for key in ("elevation_m", "maximum_elevation_m")) or
                abs(float(earth_faces[mounts, :, 1].min())-y) > .04):
            raise ValueError("Riverfront cluster lost its original flat ground support.")
        footprints.append(foot)
        bindings.append(dict(seed=seed, footprint=dict(type="Polygon", coordinates=[row["footprint"]]),
                             support_y_m=support["elevation_m"]))
    envelope = shapely.union_all(footprints).buffer(TOLERANCE)
    shapely.prepare(envelope)
    for key, points in installed.items():
        if key == MEADOW:
            continue
        projections = shapely.convex_hull(shapely.multipoints(points.reshape(-1, 3, 3)[:, :, [0, 2]]))
        if not shapely.covers(envelope, projections).all():
            raise ValueError("Installed riverfront triangles extend outside the recorded cluster envelopes.")
    return bindings, count


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Riverfront preservation requires its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        file = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return file

    baseline_path, baseline, source = archived_context(parent, city, data, pinned)
    if (not baseline_path or baseline.get(FIELD) != REPORT or
            not city.get("rendering_repairs", {}).get("paving_uv") or not data.get("water")):
        raise ValueError("Riverfront preservation needs the terrain archive, mapped water and verified active paving.")
    archived = (REPORT, STREET, SCENE, ATTRIBUTION, "riverfront/plan.json", "riverfront/charts.json",
                "riverfront/paving_uv.json")
    if not set(archived) <= baseline["files"].keys():
        raise ValueError("Terrain archive lacks the complete original riverfront producer files.")
    for path in archived:
        pinned(path, scene=path.endswith(".gltf"))
    original, live = (read_json(pinned(path)) for path in (REPORT, city[FIELD]))
    plan = read_json(pinned("riverfront/plan.json"))
    cfg = profile(plan.get("settings"))
    bank_profile(plan["riverfront"])
    selected = {row["building_id"]: row for row in plan["connections"]}
    if (plan.get("schema_version") != 1 or original["kind"] != "ARTIST_INFERRED_ENTRANCE_GROUNDING_AND_RIVERFRONT" or
            not re.fullmatch(r"[0-9a-f]{64}", original["source_manifest_sha256"]) or
            any(original.get(key) is not False for key in ("collision_changed", "source_map_changed", "network_used",
                                                           "imagery_used", "inference_ran", "redistribution_approved")) or
            original["settings"] != cfg or original["benches"] or original["planter_instances"] or
            not 1 <= len(selected) == len(original["connections"]) == len(plan["connections"]) <= limits["maximum_connections"] or
            selected.keys() != {row["building_id"] for row in original["connections"]}):
        raise ValueError("Unsupported riverfront producer evidence, seating or entrance batch.")
    scene = landscaping_lineage(city, baseline, baseline_path, original, live, pinned)
    before = scene_geometry(pinned(SCENE, scene=True))
    after = scene_geometry(pinned(scene, scene=True))
    bindings, triangles = check_landscape(parent, city, data, original, live, before, after, limits)
    y = cfg["curb_height_m"]
    old_street = flat_paving(scene_geometry(pinned(STREET, scene=True)), y).coverage.buffer(TOLERANCE)
    active_street = flat_paving(scene_geometry(pinned(street_owner(city)["scene"], scene=True)), y).coverage.buffer(TOLERANCE)
    sections = flat_road_sections(source, plan["road_ids"])
    routes = []
    for row in sorted(original["connections"], key=lambda item: item["building_id"]):
        identity = row["building_id"]
        old, = [entry for entry in baseline["visual_overrides"] if entry.get("building_id") == identity]
        new, = [entry for entry in city["visual_overrides"] if entry.get("building_id") == identity]
        if old["translation"][::2] != new["translation"][::2] or row["kind"] != "pedestrian":
            raise ValueError("Riverfront entrance host moved or an unsupported access type is recorded.")
        pinned((PurePosixPath(old["scene"]).parent/"design.json").as_posix())
        area = connection(row, selected[identity], entrance(parent, baseline, source, row),
                          [section for section in sections if section["source_road_id"] == row["road_id"]], cfg)
        if not old_street.covers(area) or not active_street.covers(area):
            raise ValueError("Riverfront entrance route no longer has its archived and active paving.")
        routes.append(row["route"])
    views = []
    for index, binding in enumerate(bindings[:limits["capture_budget"]]):
        x, z = shape(binding["footprint"]).centroid.coords[0]
        h = binding["support_y_m"]
        views.append(dict(name=f"riverfront_{index:02d}", position=[x+5, h+5, z+6],
                          target=[x, h+.25, z], fov=60))
    return dict(capability=CAPABILITY, report=city[FIELD], scene=scene, evidence=evidence, bindings=bindings,
                triangles=triangles, routes=routes, meadow=original["meadow_geometry"], capture_views=views,
                historical_verification_reused=False)

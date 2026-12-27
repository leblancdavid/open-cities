"""Preserve reviewed mapped scenery ground treatments and original source evidence."""
import base64
from collections import defaultdict
from pathlib import Path, PurePosixPath
import tempfile

import numpy as np
import shapely
from shapely.geometry import Point, shape
from shapely.ops import nearest_points, transform

from tools.city_elevation import accessor, conform_scene, migrated_scene_name
from tools.city_scenery import KINDS, projection
from tools.city_urban_surfaces import ground_faces
from tools.ground_finish import profile as ground_finish_profile
from tools.map_expansion import features, source_evidence
from tools.map_frontage_preservation import verify_overlay_materials
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json
from tools.scenery_data import scenery_kind
from tools.scenery_materials import policy as material_policy
from tools.terrain_elevation import SupportGrid

FIELD = "scenery"
CAPABILITY = "inherited_reviewed_scenery_expansion_v1"
REPORT = "scenery/report.json"
SCENE = "scenery/scenery.gltf"
ATTRIBUTION = "scenery/ATTRIBUTION.md"
MARKING = "Scenery_marking"
GROUND_ROLES = {"Scenery_"+kind for kind in KINDS} | {MARKING}
TOLERANCE = .001


def approved_scene_sources(evidence, pinned, scenery):
    """Bind the historical selections to the exact review and source snapshot."""
    plan = read_json(pinned("scenery/plan.json"))
    approval = read_json(pinned("scenery/approval.json"))
    layout = read_json(pinned("scenery/source_layout.geojson"))
    manifest = read_json(pinned("scenery/source_manifest.json"))
    original = read_json(pinned(REPORT))
    candidates = {row["id"]: row for row in plan["candidates"]}
    selected = approval["selections"]
    if (plan["kind"] != "SCENERY_REVIEW" or plan["schema_version"] != 1 or approval["schema_version"] != 1 or
            len(candidates) != len(plan["candidates"]) or len({row["id"] for row in selected}) != len(selected) or
            plan["source_layout_sha256"] != evidence["scenery/source_layout.geojson"] or
            plan["source_manifest_sha256"] != evidence["scenery/source_manifest.json"] or
            approval["plan_sha256"] != evidence["scenery/plan.json"] or
            original["plan_sha256"] != approval["plan_sha256"] or
            original["selections"] != scenery["selections"] or
            original["selections"] != [dict(candidates[row["id"]], kind=row["kind"]) for row in selected]):
        raise ValueError("Scenery lost its archived approved footprints or source evidence.")
    return features(layout), manifest["origin_lon_lat"]


def ground_meshes(path, roles=GROUND_ROLES):
    """Decode only the selected bounded ground buffers, never an unrelated tree mesh."""
    from tools.embedded_geometry import EmbeddedGeometry, MAX_METADATA_BYTES
    packed = EmbeddedGeometry(path) if path.stat().st_size > MAX_METADATA_BYTES else None
    doc = packed.doc if packed else read_json(path)
    geometry, materials = {}, []
    buffers = [None]*len(doc["buffers"])
    for node in doc["nodes"]:
        role = node.get("name")
        if role not in roles:
            continue
        primitive, = doc["meshes"][node["mesh"]]["primitives"]
        if (role in geometry or primitive.get("mode", 4) != 4 or
                set(node)-{"name", "mesh", "translation", "extras"}):
            raise ValueError("Unsupported scenery ground mesh.")
        ids = [primitive["attributes"]["POSITION"], primitive["indices"]]
        for identity in ids:
            spec = doc["accessors"][identity]
            buffer = doc["bufferViews"][spec["bufferView"]]["buffer"]
            if buffers[buffer] is None:
                if packed:
                    buffers[buffer] = packed.buffer(buffer, 8388608)
                    continue
                reference = doc["buffers"][buffer]
                uri = reference["uri"]
                if not uri.startswith("data:application/octet-stream;base64,") or reference["byteLength"] > 8388608:
                    raise ValueError("Scenery ground geometry needs bounded embedded buffers.")
                buffers[buffer] = base64.b64decode(uri.partition(",")[2], validate=True)
        points, indices = (accessor(doc, buffers, identity) for identity in ids)
        indexed = points[indices.ravel()]+node.get("translation", [0, 0, 0])
        if not len(indexed) or len(indexed) % 3 or not np.isfinite(indexed).all():
            raise ValueError("Invalid scenery ground triangles.")
        material = doc["materials"][primitive["material"]]
        if material.get("name") != role:
            raise ValueError("Scenery ground mesh lost its semantic material.")
        geometry[role] = indexed
        materials.append(material)
    return geometry, materials


def original_layer(city, baseline, baseline_path, pinned):
    prior, = [row for row in baseline.get("visual_layers", []) if row["attribution"] == ATTRIBUTION]
    if prior != dict(scene=SCENE, attribution=ATTRIBUTION):
        raise ValueError("Reviewed scenery needs its untransformed historical layer.")
    folder = PurePosixPath(baseline_path).parent
    name = (folder/migrated_scene_name(prior)).as_posix()
    active, = [row for row in city.get("visual_layers", []) if row["attribution"] == ATTRIBUTION]
    if active != dict(prior, scene=name) or city[FIELD] != REPORT:
        raise ValueError("Unsupported scenery layer revision without a verified occupancy owner.")
    path = pinned(name, scene=True)
    field = SupportGrid(read_json(pinned((folder/"support.json").as_posix())))
    with tempfile.TemporaryDirectory(prefix="scenery-check-") as temp:
        expected = Path(temp)/"expected.gltf"
        conform_scene(pinned(SCENE, scene=True), expected, field, triangle_budget=80000)
        if read_json(expected) != read_json(path):
            raise ValueError("Inherited scenery layer differs from its archived terrain transform.")
    return name


def check_ground_support(support, points, offset):
    faces = points.reshape(-1, 3, 3)
    flat = np.unique(np.vstack([points, faces.mean(axis=1)]), axis=0)
    xz = flat[:, [0, 2]]

    def sample(xy):
        ids, triangles = support.tree.query(shapely.points(xy), predicate="intersects")
        planes = support.planes[triangles]
        levels = np.full(len(xy), -np.inf)
        np.maximum.at(levels, ids, (planes[:, :2]*xy[ids]).sum(axis=1)+planes[:, 2])
        return levels

    levels = sample(xz)
    missing = ~np.isfinite(levels)
    if missing.any():
        # Float32 render positions can round infinitesimally over the
        # conserved acquisition edge. Check that edge rather than inventing
        # support beyond it.
        nearest = []
        for point in xz[missing]:
            p = Point(point)
            anchor = nearest_points(p, support.coverage)[1]
            if p.distance(anchor) > TOLERANCE:
                raise ValueError("Reviewed scenery extends beyond exported terrain support.")
            nearest.append(anchor.coords[0])
        levels[missing] = sample(np.asarray(nearest))
    if not np.allclose(flat[:, 1]-levels, offset, rtol=0, atol=TOLERANCE):
        raise ValueError("Reviewed scenery lost its original height above the exported ground.")


def ground_material_revisions(city, canonical, assignments, pinned):
    changed = [row for row in assignments if row.get("basis") == "explicit_ground_finish_policy_v1"]
    if not changed:
        return {}
    paving = city.get("rendering_repairs", {}).get("paving_uv")
    if not paving:
        raise ValueError("Revised scenery ground materials need the original ground-finish owner.")
    report_path = (PurePosixPath(paving).parent/"report.json").as_posix()
    report = read_json(pinned(report_path))
    profile = ground_finish_profile()
    if (report.get("kind") != "INFERRED_GROUND_FINISH_V1" or report.get("profile") != profile or
            report.get("collision_changed") is not False or report.get("terrain_preserved") is not True):
        raise ValueError("Unsupported historical scenery ground-finish report.")
    before = material_policy()["roles"]
    revisions = {}
    for row in changed:
        mesh = row["mesh"]
        record, = [item for item in report["changed_surfaces"]
                   if (item["scope"], item["scene"], item["mesh"]) == ("layer", canonical, mesh)]
        expected = dict(material=profile["materials"][mesh], strength=profile["strength"])
        if record["selected"] != expected or record["previous"]["material"] != before[mesh]:
            raise ValueError("Scenery ground-finish role differs from its archived material binding.")
        revisions[mesh] = expected
    return revisions


def inventory(parent, city, data, occupancy=None):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Scenery preservation needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        file = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return file

    baseline_path, baseline, original = archived_context(parent, city, data, pinned)
    if not baseline_path or baseline.get(FIELD) not in {REPORT, "occupancy/scenery_report.json"}:
        raise ValueError("Scenery preservation requires its original terrain migration archive.")
    pinned(ATTRIBUTION)
    live = read_json(pinned(city[FIELD]))
    if (live["kind"] != "APPROVED_SCENERY" or
            any(live.get(field) is not False for field in ("collision_changed", "source_map_changed", "network_used",
                     "driveway_access_verified")) or not 1 <= len(live["selections"]) <= limits["maximum_selections"]):
        raise ValueError("Unsupported reviewed scenery batch or access claim.")
    sources, origin = approved_scene_sources(evidence, pinned, live)
    if origin != original["georeference"]["origin_lon_lat"]:
        raise ValueError("Reviewed scenery source origin changed.")
    if "occupancy" in city:
        if not occupancy:
            raise ValueError("Revised scenery needs its independently verified occupancy owner.")
        active, canonical = occupancy["scenery_scene"], occupancy["scenery_baseline"]
    else:
        active = canonical = original_layer(city, baseline, baseline_path, pinned)
    positions, materials = ground_meshes(pinned(active, scene=True))
    authored, _ = ground_meshes(pinned(SCENE, scene=True))
    if active != canonical:
        before, _ = ground_meshes(pinned(canonical, scene=True))
        if positions.keys() != before.keys() or any(not np.array_equal(points, before[key]) for key, points in positions.items()):
            raise ValueError("Later scenery revisions changed the reviewed ground triangles.")
    material_path = hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"])
    assignments = [row for row in read_json(material_path)["assignments"]
                   if row["scene"] == active and row["mesh"] in positions]
    revisions = ground_material_revisions(city, canonical, assignments, pinned)
    assignments = verify_overlay_materials(assignments, {"materials": materials}, "Scenery ground", revisions)

    project = projection(origin)
    areas, bindings = defaultdict(list), []
    for row in sorted(live["selections"], key=lambda item: item["id"]):
        area = shape(row["geometry"])
        feature = sources.get(row.get("source_id"))
        if (row["kind"] not in KINDS or row["basis"] != "mapped" or not feature or
                scenery_kind(feature["properties"]) != row["kind"] or row["properties"] != feature["properties"] or
                area.geom_type not in ("Polygon", "MultiPolygon") or area.is_empty or not area.is_valid or
                not transform(project, shape(feature["geometry"])).buffer(TOLERANCE).covers(area)):
            raise ValueError("Reviewed scenery selection lacks a matching mapped source footprint or role.")
        areas["Scenery_"+row["kind"]].append(area)
        bindings.append(dict(id=row["id"], source_id=row["source_id"], source_sha256=source_evidence(feature),
                             role=row["kind"], area=row["geometry"]))
    geometry = {key: TriangleSurface(points.reshape(-1, 3, 3)).coverage for key, points in positions.items()}
    if set(areas) != set(geometry)-{MARKING} or authored.keys() != geometry.keys():
        raise ValueError("Reviewed scenery geometry does not account for all approved ground roles.")
    ground = TriangleSurface(ground_faces(parent, city))
    support_area = ground.coverage.buffer(TOLERANCE)
    archived_gaps = {}
    for key, parts in areas.items():
        selected = shapely.union_all(parts)
        rendered = geometry[key]
        flat_export = TriangleSurface(authored[key].reshape(-1, 3, 3)).coverage
        if (not selected.buffer(TOLERANCE).covers(flat_export) or not flat_export.buffer(TOLERANCE).covers(selected) or
                not selected.buffer(TOLERANCE).covers(rendered) or not support_area.covers(rendered) or
                any(rendered.intersection(part).area <= 0 for part in parts)):
            raise ValueError("Reviewed scenery triangles differ from their approved footprint or ground coverage.")
        # Historic terrain tessellation can leave a small uncovered edge.
        # Keep that inherited result explicit instead of filling it.
        archived_gaps[key] = float(selected.difference(rendered.buffer(TOLERANCE)).area)
    if MARKING in geometry and ("Scenery_parking" not in geometry or
            not geometry["Scenery_parking"].buffer(TOLERANCE).covers(geometry[MARKING])):
        raise ValueError("Reviewed parking stripes are outside their rendered parking surface.")
    for role, points in positions.items():
        check_ground_support(ground, points, .070 if role == MARKING else .055)
    views, photographed = [], set()
    for binding in bindings:
        if binding["role"] in photographed or len(views) == limits["capture_budget"]:
            continue
        x, z = shape(binding["area"]).representative_point().coords[0]
        y = ground.maximum(Point(x, z))
        views.append(dict(name=f"scenery_{len(views):02d}", position=[x+10, y+11, z+10], target=[x, y, z], fov=60))
        photographed.add(binding["role"])
    surfaces = {key: len(points)//3 for key, points in positions.items()}
    return dict(capability=CAPABILITY, report=city[FIELD], evidence=evidence, scene=active, selections=bindings,
                bindings=[dict(scene=active, surfaces=surfaces, materials=assignments)],
                triangles=sum(surfaces.values()), capture_views=views, archived_uncovered_area_m2=archived_gaps,
                historical_verification_reused=False)

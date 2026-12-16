"""Preserve terrain-migrated parked-car batches and their occupancy evidence."""
import base64
from collections import Counter
from pathlib import Path, PurePosixPath
import re
import tempfile

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon, box, shape
from shapely.ops import transform

from tools.city_elevation import accessor, conform_scene, load_scene, migrated_scene_name
from tools.city_facade_relief import indexed_geometry
from tools.city_occupancy import PAINTS
from tools.city_scenery import projection
from tools.map_expansion import features, source_evidence
from tools.map_rendering_preservation import hashed_asset
from tools.map_riverfront_preservation import REVISION_STEPS, historical_successor
from tools.map_terrain_migration_archive import archived_context
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json
from tools.scenery_materials import classify_material, legacy_roles, policy as material_policy
from tools.surface_policy import signature
from tools.terrain_elevation import SupportGrid

FIELD = "occupancy"
CAPABILITY = "inherited_occupancy_expansion_v1"
REPORT = "occupancy/report.json"
SCENERY_REPORT = "occupancy/scenery_report.json"
CAR_EXPORT = "occupancy/cars.glb"
LOT_EXPORT = "occupancy/scenery.gltf"
ATTRIBUTION = "occupancy/ATTRIBUTION.md"
TOLERANCE = .001
TREE_REVISIONS = REVISION_STEPS + (
    ("natural_canopy", "NATURAL_LEAF_SPRAY_CROWNS", 6),
    ("natural_tree_scale", "NATURAL_DOUBLE_CROWNS", 7),
    ("natural_tree_structure", "NATURAL_BRANCHING_ROOTS_AND_LEADERS", 8),
    ("natural_tip_foliage", "NATURAL_BRANCH_TIP_FOLIAGE", 9),
    ("natural_crown_resize", "NATURAL_CROWN_DIMENSIONS", 10),
    ("natural_tree_anatomy", "NATURAL_TAPERED_TREE_ANATOMY", 11),
    ("natural_street_height", "NATURAL_STREET_HEIGHT_CAP", 12),
)


def approved_scene_sources(evidence, pinned, scenery):
    """Bind the historical selections to the exact review and source snapshot."""
    plan = read_json(pinned("scenery/plan.json"))
    approval = read_json(pinned("scenery/approval.json"))
    layout = read_json(pinned("scenery/source_layout.geojson"))
    manifest = read_json(pinned("scenery/source_manifest.json"))
    original = read_json(pinned("scenery/report.json"))
    candidates = {row["id"]: row for row in plan["candidates"]}
    if (plan["kind"] != "SCENERY_REVIEW" or plan["schema_version"] != 1 or approval["schema_version"] != 1 or
            plan["source_layout_sha256"] != evidence["scenery/source_layout.geojson"] or
            plan["source_manifest_sha256"] != evidence["scenery/source_manifest.json"] or
            approval["plan_sha256"] != evidence["scenery/plan.json"] or
            original["plan_sha256"] != approval["plan_sha256"] or
            original["selections"] != scenery["selections"] or
            original["selections"] != [dict(candidates[row["id"]], kind=row["kind"]) for row in approval["selections"]]):
        raise ValueError("Occupancy lost its archived approved scenery footprints or source evidence.")
    return features(layout), manifest["origin_lon_lat"]


def migrated_layer(city, baseline, baseline_path, pinned, original, active, exact):
    prior, = [row for row in baseline["visual_layers"] if row["scene"] == original]
    if prior != dict(scene=original, attribution=ATTRIBUTION):
        raise ValueError("Occupancy expected an untransformed archived export.")
    folder = PurePosixPath(baseline_path).parent
    canonical = (folder/migrated_scene_name(prior)).as_posix()
    original_path = pinned(original, scene=True)
    archived = pinned(canonical, scene=True)
    entry, = [row for row in city["visual_layers"] if row["scene"] == active]
    if entry != dict(prior, scene=active):
        raise ValueError("Active occupancy transform or attribution changed.")
    # Only the original terrain lift is replayed, in scratch storage; no
    # scene is written into an installed or candidate package.
    if exact:
        field = SupportGrid(read_json(pinned((folder/"support.json").as_posix())))
        with tempfile.TemporaryDirectory(prefix="occupancy-support-") as folder:
            expected = Path(folder)/"expected.gltf"
            conform_scene(original_path, expected, field, triangle_budget=65000)
            if read_json(expected) != read_json(archived):
                raise ValueError("Occupancy terrain asset differs from its archived support transform.")
    return canonical


def scenery_lineage(city, baseline, baseline_path, active, original, live, pinned):
    canonical = migrated_layer(city, baseline, baseline_path, pinned, LOT_EXPORT, active, exact=(city[FIELD] == REPORT))
    if city[FIELD] == REPORT:
        if active != canonical or city["scenery"] != SCENERY_REPORT or live != original:
            raise ValueError("Original occupancy scenery no longer has its archived owner.")
        return canonical
    if Counter(row["candidate_id"] for row in live["trees"]) != Counter(row["candidate_id"] for row in original["trees"]):
        raise ValueError("Revised occupancy trees changed their original site inventory.")
    current = canonical
    applied, last = None, None
    for folder, kind, revision in TREE_REVISIONS:
        if folder not in city:
            continue
        report_path = f"{folder}/report.json"
        report = read_json(pinned(report_path))
        if report["kind"] != kind or report["revision"] != revision:
            raise ValueError("Unsupported occupancy-tree revision.")
        last = folder
        if current in report["scenes"]:
            current = historical_successor(current, folder, report, kind, revision)
            pinned(current, scenery=True)
            applied = folder
    if (current != active or not applied or city[FIELD] != f"{last}/occupancy.json" or
            city["scenery"] != f"{last}/scenery.json"):
        raise ValueError("Revised occupancy scenery does not match the archived scene chain.")
    records = read_json(pinned(city["natural_planting"]))
    trees = {row["identity"]: row for row in records["trees"] if row.get("source_id")}
    if len({row["stable_id"] for row in live["trees"]}) != len(live["trees"]):
        raise ValueError("Duplicate stable identity in the inherited occupancy trees.")
    for tree in live["trees"]:
        row = trees[tree["stable_id"]]
        if (records["scenes"].get(row["source_scene"]) != active or tree["position"] != row["position"][::2] or
                any(tree.get(key) != row.get(key) for key in ("footprint", "support_y_m", "kit_version",
                     "ground_footprint", "canopy_footprint", "canopy_min_y_m", "geometry_ranges")) or
                tree["envelope"] != row["bounds"]):
            raise ValueError("Occupancy tree records no longer agree with the installed scenery owner.")
    return canonical


def car_batches(path, scene, coverage):
    doc, buffers = load_scene(path)
    nodes = doc["nodes"]
    if (doc.get("animations") or doc.get("skins") or doc.get("cameras") or doc.get("scene", 0) != 0 or
            doc["scenes"] != [{"nodes": [0]}] or
            nodes[0] != dict(name="ParkedCars", children=list(range(1, len(nodes)))) or
            not 2 <= len(nodes) <= 65 or "Godot" not in doc.get("asset", {}).get("generator", "")):
        raise ValueError("Parked vehicles need the static shared exporter hierarchy.")
    materials = {row["mesh"]: row for row in coverage["assignments"] if row["scene"] == scene}
    if len(materials) != len(nodes)-1:
        raise ValueError("Parked-car material coverage is incomplete.")
    cfg = material_policy()
    legacy = legacy_roles(cfg)
    geometry = indexed_geometry(doc, buffers)
    result, vertices = [], 0
    for i, node in enumerate(nodes[1:]):
        name = f"ParkedCars_{i:02d}"
        if node["name"] != name or set(node)-{"name", "mesh", "translation"}:
            raise ValueError("Unsupported vehicle mesh node or controller.")
        primitive, = doc["meshes"][node["mesh"]]["primitives"]
        positions = doc["accessors"][primitive["attributes"]["POSITION"]]
        vertices += positions["count"]
        material = doc["materials"][primitive["material"]]
        material_name = material.get("name", "")
        family, _ = classify_material(material_name, material, name, cfg, legacy)
        applied = materials[name]
        if (positions["type"] != "VEC3" or positions["componentType"] != 5126 or
                any(key in primitive for key in ("targets", "extensions")) or not family or
                (applied["scope"], applied["surface"], applied["material_name"], applied["mode"]) !=
                ("layer", 0, material_name, "detail") or applied["selection"]["material"] != family or
                applied["definition_sha256"] != signature(applied["selection"])):
            raise ValueError("Parked vehicles lost their registered mesh or material role.")
        points = geometry[name, 0]
        if not len(points) or len(points) % 3 or not np.isfinite(points).all():
            raise ValueError("Invalid parked-car triangle batch.")
        pbr = material["pbrMetallicRoughness"]
        paint = re.fullmatch(r"Car_paint\d*", material_name) or (
            not material_name and abs(pbr.get("roughnessFactor", 1)-.48) < 1e-4)
        result.append((name, family, pbr["baseColorFactor"][:3] if paint else None, points))
    if sum(len(row[3])//3 for row in result) > 65000:
        raise ValueError("Inherited parked geometry exceeds the shared vehicle budget.")
    return result, list(materials.values()), vertices


def contact_witnesses(pavement, points, position):
    witnesses = []
    for sx, sz in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        rel = points[:, [0, 2]]-position
        corners = np.unique(points[(rel[:, 0]*sx > 0) & (rel[:, 1]*sz > 0)], axis=0)
        flat = corners[:, [0, 2]]
        point_ids, triangles = pavement.tree.query(shapely.points(flat), predicate="intersects")
        planes = pavement.planes[triangles]
        samples = np.full(len(corners), -np.inf)
        np.maximum.at(samples, point_ids, (planes[:, :2]*flat[point_ids]).sum(axis=1)+planes[:, 2])
        if not len(samples) or not np.isfinite(samples).all():
            raise ValueError("A parked wheel has missing exported pavement support.")
        gap = corners[:, 1]-samples
        nearest = int(np.argmin(gap))
        if abs(gap[nearest]) > TOLERANCE:
            raise ValueError("Inherited parked wheel lost contact with its original parking surface.")
        witnesses.append(corners[nearest].tolist())
    return witnesses


def paint_rgb(swatch):
    srgb = np.array([int(swatch[i:i+2], 16)/255 for i in (1, 3, 5)])
    return np.where(srgb < .04045, srgb/12.92, ((srgb+.055)/1.055)**2.4)


def parking_geometry(path):
    # The revised scenery scene also contains large, independently owned
    # tree meshes. Decode only the parking surface and stripes here.
    doc = read_json(path)
    rows = []
    buffers = [None]*len(doc["buffers"])
    for role in ("Scenery_parking", "Scenery_marking"):
        node, = [item for item in doc["nodes"] if item.get("name") == role]
        primitive, = doc["meshes"][node["mesh"]]["primitives"]
        if primitive.get("mode", 4) != 4 or set(node)-{"name", "mesh", "translation", "extras"}:
            raise ValueError("Unsupported occupied parking mesh.")
        ids = [primitive["attributes"]["POSITION"], primitive["indices"]]
        for identity in ids:
            spec = doc["accessors"][identity]
            buffer = doc["bufferViews"][spec["bufferView"]]["buffer"]
            if buffers[buffer] is None:
                reference = doc["buffers"][buffer]
                uri = reference["uri"]
                if not uri.startswith("data:application/octet-stream;base64,") or reference["byteLength"] > 8388608:
                    raise ValueError("Occupied parking geometry requires bounded embedded buffers.")
                buffers[buffer] = base64.b64decode(uri.partition(",")[2], validate=True)
        points, indices = (accessor(doc, buffers, identity) for identity in ids)
        rows.append(points[indices.ravel()]+node.get("translation", [0, 0, 0]))
    return rows


def verify_vehicles(rows, batches, parking, markings, sites, sources, project):
    pavement = TriangleSurface(parking.reshape(-1, 3, 3))
    stripes = TriangleSurface(markings.reshape(-1, 3, 3)).coverage.buffer(TOLERANCE)
    stalls, car_parts, wheel_parts, colors, bindings = [], [[] for _ in rows], [[] for _ in rows], [None]*len(rows), []
    for row in rows:
        stall, footprint = shape(row["stall"]), Polygon(row["footprint"])
        x, _, z = row["position"]
        x0, z0, x1, z1 = stall.bounds
        expected_stall = box(x-1.3, z-2.5, x+1.3, z+2.5)
        lot = sites[row["candidate_id"]]
        feature = sources[lot["source_id"]]
        if (lot["kind"] != "parking" or lot["basis"] != "mapped" or
                feature["properties"].get("amenity") != "parking" or
                not transform(project, shape(feature["geometry"])).buffer(TOLERANCE).covers(stall) or
                not shape(lot["geometry"]).buffer(-1).buffer(TOLERANCE).covers(stall) or
                not stall.equals_exact(expected_stall, TOLERANCE, normalize=True) or
                footprint.hausdorff_distance(box(x-1.08, z-2.15, x+1.08, z+2.15)) > TOLERANCE or
                not stall.covers(footprint) or not pavement.coverage.buffer(TOLERANCE).covers(stall) or
                any(not stripes.covers(LineString([(edge, z0+TOLERANCE), (edge, z1-TOLERANCE)])) for edge in (x0, x1)) or
                any(stall.intersection(earlier).area > TOLERANCE for earlier in stalls) or
                row["position"][1] != .495 or row["paint"] not in PAINTS or row["scale"] not in (.96, 1., 1.04) or
                row["yaw_deg"] not in (0, 180) or row["placement"] != "artist_inferred"):
            raise ValueError("Inherited parked car lost its mapped lot, paired stripes or original stall.")
        stalls.append(stall)
        bindings.append(dict(stall=row["stall"], source=source_evidence(feature), position=row["position"]))
    for _, material, color, points in batches:
        faces = points.reshape(-1, 3, 3)
        matches = np.zeros(len(faces), dtype=int)
        for i, row in enumerate(rows):
            lo_x, lo_z, hi_x, hi_z = Polygon(row["footprint"]).bounds
            x, z = faces[:, :, 0], faces[:, :, 2]
            owned = ((lo_x-TOLERANCE <= x) & (x <= hi_x+TOLERANCE) &
                     (lo_z-TOLERANCE <= z) & (z <= hi_z+TOLERANCE)).all(axis=1)
            if not owned.any():
                continue
            matches += owned
            inside = faces[owned].reshape(-1, 3)
            car_parts[i].append(inside)
            if material == "rubber_fine":
                wheel_parts[i].append(inside)
            if color is not None:
                if colors[i] is not None or not np.allclose(color, paint_rgb(row["paint"]), rtol=0, atol=TOLERANCE):
                    raise ValueError("Parked-car paint does not match its archived placement.")
                colors[i] = color
        if not np.all(matches == 1):
            raise ValueError("Parked-car triangles extend outside their reserved vehicle footprint.")
    for i, row in enumerate(rows):
        if not car_parts[i] or not wheel_parts[i] or colors[i] is None:
            raise ValueError("Missing body or tires in an inherited parked vehicle.")
        bindings[i]["wheels"] = contact_witnesses(pavement, np.vstack(wheel_parts[i]), np.asarray(row["position"])[::2])
    return bindings


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Occupancy preservation needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False, scenery=False):
        maximum = limits["maximum_scenery_bytes" if scenery else "maximum_scene_bytes" if scene else "maximum_json_bytes"]
        file = hashed_asset(parent, city, path, maximum)
        evidence[path] = city["files"][path]
        return file

    baseline_path, baseline, source = archived_context(parent, city, data, pinned)
    if not baseline_path or baseline.get(FIELD) != REPORT or baseline.get("scenery") != SCENERY_REPORT:
        raise ValueError("Occupancy preservation requires the original terrain migration archive.")
    original, live = (read_json(pinned(path)) for path in (REPORT, city[FIELD]))
    rows = original["vehicles"]
    if (original["kind"] != "INFERRED_PARKED_CARS_AND_PARK_TREES" or
            not re.fullmatch(r"[0-9a-f]{64}", original["source_city_sha256"]) or
            any(original.get(key) is not False for key in ("collision_changed", "source_map_changed",
                     "network_used", "access_verified", "vehicles_drivable")) or
            not 1 <= len(rows) <= limits["maximum_vehicles"] or
            read_json(pinned("occupancy/vehicles.json")) != {"vehicles": rows} or
            {k: v for k, v in live.items() if k != "trees"} != {k: v for k, v in original.items() if k != "trees"}):
        raise ValueError("Occupancy changed its original vehicle plan or visual-only contract.")
    pinned(ATTRIBUTION)
    archived_lot = read_json(pinned(SCENERY_REPORT))
    installed_lot = read_json(pinned(city["scenery"]))
    if (archived_lot["trees"] != original["trees"] or installed_lot["trees"] != live["trees"] or
            {k: v for k, v in installed_lot.items() if k not in {"trees", "planting_report"}} !=
            {k: v for k, v in archived_lot.items() if k != "trees"}):
        raise ValueError("Occupancy lost its recorded parking and tree scenery ownership.")
    sources, origin = approved_scene_sources(evidence, pinned, archived_lot)
    if origin != source["georeference"]["origin_lon_lat"]:
        raise ValueError("Occupancy selection archive uses another map origin.")
    car, = [entry for entry in baseline["visual_layers"] if entry["scene"] == CAR_EXPORT]
    folder = PurePosixPath(baseline_path).parent
    scene = (folder/migrated_scene_name(car)).as_posix()
    scenery, = [entry["scene"] for entry in city["visual_layers"]
                if entry["attribution"] == ATTRIBUTION and entry["scene"] != scene]
    canonical = scenery_lineage(city, baseline, baseline_path, scenery, original, live, pinned)
    migrated_layer(city, baseline, baseline_path, pinned, CAR_EXPORT, scene, exact=True)
    old_ground = parking_geometry(pinned(canonical, scene=True))
    ground = parking_geometry(pinned(scenery, scenery=True))
    if any(not np.array_equal(before, after) for before, after in zip(old_ground, ground)):
        raise ValueError("Occupancy lost the terrain-migrated parking and stripe geometry.")
    coverage = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    batches, materials, vertices = car_batches(pinned(scene, scene=True), scene, coverage)
    sites = {row["id"]: row for row in archived_lot["selections"]}
    vehicles = verify_vehicles(rows, batches, *ground, sites, sources, projection(origin))
    points = np.vstack([batch[3] for batch in batches])
    surfaces = {batch[0]: len(batch[3])//3 for batch in batches}
    views = []
    for i, vehicle in enumerate(vehicles[:limits["capture_budget"]]):
        x, y, z = np.asarray(vehicle["wheels"]).mean(axis=0)
        views.append(dict(name=f"occupancy_{i:02d}", position=[x+5, y+2.7, z+5],
                          target=[x, y+.65, z], fov=55))
    return dict(capability=CAPABILITY, report=city[FIELD], evidence=evidence, scene=scene,
                bindings=[dict(scene=scene, surfaces=surfaces, materials=materials)],
                bounds_min=points.min(axis=0).tolist(), bounds_max=points.max(axis=0).tolist(),
                vertex_count=vertices, vehicles=vehicles, triangles=sum(surfaces.values()), capture_views=views,
                tree_records=len(live["trees"]), historical_verification_reused=False)

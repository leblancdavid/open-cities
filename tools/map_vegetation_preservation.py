"""Retain installed planter trees, their mounting evidence and foliage controllers."""
import hashlib
import math
from pathlib import PurePosixPath
import re

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box

from tools.city_elevation import accessor, embedded_buffers, migrated_scene_name
from tools.city_facade_relief import scene_geometry
from tools.city_package import bounded_number, valid_foliage_wind
from tools.city_vegetation import validate_profile
from tools.map_generator import signature
from tools.map_occupancy_preservation import TREE_REVISIONS
from tools.map_paving_preservation import street_owner
from tools.map_rendering_preservation import APPENDED, hashed_asset
from tools.map_riverfront_preservation import historical_successor
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.natural_street_height import height_plan, height_policy
from tools.natural_tree_scale import ground_envelope
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, read_json
from tools.scenery_materials import policy as material_policy
from tools.surface_policy import signature as material_signature

FIELD = "vegetation"
CAPABILITY = "inherited_planter_vegetation_expansion_v1"
REPORT = "vegetation/report.json"
ATTRIBUTION = "vegetation/ATTRIBUTION.md"
WELLS = "street_coverage"
WOOD = "Vegetation_bark"
CROWN = {"Vegetation_leaf", "Vegetation_leaf_light", "Vegetation_leaf_dark"}
FLOWERS = {"Vegetation_ground_leaf", "Vegetation_flower", "Vegetation_flower_center"}
WIND = CROWN | FLOWERS
TOLERANCE = .0002


def source_planters(city, baseline, baseline_path, pinned):
    """Account for every displaced planter and the surviving furniture batch."""
    sources, remaining = {}, []
    for group, report, key, layer in (
            ("finish", "finish/report.json", "instances_data", "finish/furniture.gltf"),
            ("pedestrian", baseline.get("pedestrian"), "planter_instances", "pedestrian/planting.gltf")):
        if report not in baseline["files"]:
            continue
        document = read_json(pinned(report))
        items = document[key]
        if not any(item["kind"] == "planter" for item in items):
            continue
        if layer not in baseline["files"]:
            raise ValueError("Missing archived source furniture for inherited planters.")
        pinned(layer, scene=True)
        if any(city["files"].get(row["scene"]) == city["files"][layer]
               for owner in (baseline, city) for row in owner["visual_layers"]):
            raise ValueError("Superseded planter layer was reinstalled.")
        height = document["source_paving_y"] if group == "finish" else document["settings"]["curb_height_m"]
        for i, item in enumerate(items):
            if item["kind"] == "planter":
                sources[group, i] = (report, height, item)
        if any(item["kind"] != "planter" for item in items):
            scene = f"vegetation/{group}_furniture.gltf"
            pinned(scene, scene=True)
            entry = static_layer(city, baseline, baseline_path, scene, ATTRIBUTION, pinned)
            if entry != dict(scene=entry["scene"], attribution=ATTRIBUTION, translation=[0, 0, 0]):
                raise ValueError("The remaining furniture batch changed transform or controller.")
            remaining.append((scene, entry["scene"]))
    return sources, remaining


def placement(tree, number, cfg, sources, roads):
    group, index = tree["group"], tree["source_index"]
    well = group == WELLS
    if type(index) is not int or index < 0 or not bounded_number(tree["base_y"], .04, .2):
        raise ValueError("Invalid planter source index or elevation.")
    if well:
        checks, limits = tree["placement_checks"], cfg["coverage"]
        if (tree["source_report"] is not None or tree["placement"] != "new_artist_inferred" or
                checks["base_y"] != tree["base_y"] or checks["base_kind"] != "well" or
                checks["source_road_id"] not in roads or checks["walking_strip_overlap_m2"] != 0 or
                any(not math.isfinite(checks[k]) or checks[k] < limits[k]
                    for k in ("road_clearance_m", "building_clearance_m"))):
            raise ValueError("Inherited street well lost its road or placement evidence.")
    else:
        if (group, index) not in sources:
            raise ValueError("Missing or reused source planter placement.")
        report, y, item = sources.pop((group, index))
        if (tree["source_report"] != report or tree["base_y"] != y or tree["placement"] != "existing" or
                (group == "finish" and item["source_road_id"] not in roads) or
                any(tree[k] != item[k] for k in ("position", "footprint", "tangent", "outward"))):
            raise ValueError("Inherited planter no longer matches its original source placement.")
    # Historical export numbers bind the existing assets. No new choice is made
    # from the order of the map, descriptors or report rows.
    seed = int(hashlib.sha256(f"{group}:{index}".encode()).hexdigest()[:8], 16)
    wind = dict(cfg["wind"], phase=seed/0xffffffff*math.tau)
    if (tree["base_kind"] != ("well" if well else "planter") or tree["palette_index"] != number % 3 or
            tree["variant"] != cfg["variants"][number % 3] or tree["phase"] != wind["phase"] or
            not valid_foliage_wind(wind)):
        raise ValueError("Archived planter variant, base or wind phase changed.")
    frame = np.asarray([tree["tangent"], tree["outward"]], dtype=float)
    x, z = tree["position"]
    half = .36 if well else .53
    corners = np.asarray([[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]])*half
    if (frame.shape != (2, 2) or not np.allclose(frame @ frame.T, np.eye(2), atol=1e-5) or
            not np.allclose(tree["footprint"], corners @ frame+[x, z], rtol=0, atol=1e-6)):
        raise ValueError("Inherited planter placement frame or reservation changed.")
    return dict(scene=tree["scene"], attribution=ATTRIBUTION, translation=[x, tree["base_y"], z], foliage_wind=wind)


def revisions(city, pinned):
    """Read only the street-tree evidence from the shared natural passes."""
    if not any(folder in city for folder, _, _ in TREE_REVISIONS):
        return None
    steps = TREE_REVISIONS if "natural_street_height" in city else TREE_REVISIONS[:-1]
    reports = {}
    for folder, kind, rev in steps:
        path = folder+"/report.json"
        if folder != "natural_planting" and city.get(folder) != path:
            raise ValueError("Incomplete natural tree revision chain: "+folder)
        report = read_json(pinned(path))
        flag = "placements_changed" if rev < 4 else "street_anchors_changed" if rev == 4 else "anchors_changed"
        if (report["kind"] != kind or report["revision"] != rev or report.get(flag) is not False or
                report.get("collision_changed") is not False or report.get("terrain_changed") is not False):
            raise ValueError("Unsupported tree revision or changed street anchors: "+folder)
        reports[rev] = report
    latest = steps[-1][2]
    if city["natural_planting"] != steps[-1][0]+"/planting.json":
        raise ValueError("Missing active street-tree planting revision.")
    live = read_json(pinned(city["natural_planting"]))
    anatomy = live if latest == 11 else read_json(pinned("natural_tree_anatomy/planting.json"))
    for planting, revision in ((live, latest), (anatomy, 11)):
        if (planting["kind"] != reports[4]["kind"] or planting["visual_revision"] != revision or
                any(planting.get(k) is not False for k in ("street_anchors_changed", "collision_changed", "terrain_changed")) or
                planting["anatomy_report"] != city["natural_tree_anatomy"] or
                reports[6]["profile"]["bark_material"] != "bark_fissured_v1"):
            raise ValueError("Street-tree anatomy or canopy report changed.")
    if latest == 12:
        spec = height_policy(dict(street_tree_height=reports[12]["profile"]))
        plan = height_plan(anatomy["trees"], spec)
        if (live["street_height_report"] != city["natural_street_height"] or
                any(spec[key] != value for key, value in plan.items())):
            raise ValueError("Street height cap no longer matches the previous tree batch.")
    return dict(steps=steps, reports=reports, live=live, anatomy=anatomy)


def check_mesh_revision(previous, doc, revision, changed=CROWN | {WOOD}, tinted=CROWN):
    """Each edit appended one position/normal/index buffer per revised role."""
    roles = [i for i, node in enumerate(previous["nodes"]) if node["name"] in changed]
    if (set(doc) != set(previous) or any(doc[k] != previous[k] for k in ("asset", "nodes", "scene", "scenes")) or
            any(doc[k][:len(previous[k])] != previous[k] for k in APPENDED) or
            len(doc["meshes"]) != len(previous["meshes"]) or len(doc["materials"]) != len(previous["materials"]) or
            any(mesh != previous["meshes"][i] for i, mesh in enumerate(doc["meshes"]) if i not in roles) or
            any(len(doc[k])-len(previous[k]) != len(roles)*(1 if k == "buffers" else 3) for k in APPENDED)):
        raise ValueError("Revised tree lost its archived mesh lineage or changed the installed planter.")
    for i, before in enumerate(previous["materials"]):
        expected = before
        if revision == 2 and before["name"] in tinted:
            pbr = before["pbrMetallicRoughness"]
            rgb = np.asarray(pbr["baseColorFactor"][:3])
            tint = (rgb*.80+rgb.mean()*.12).tolist()
            expected = dict(before, pbrMetallicRoughness=dict(pbr, baseColorFactor=[*tint, 1]))
        if doc["materials"][i] != expected:
            raise ValueError("Unsupported tree revision material change.")
    for index, i in enumerate(roles):
        start = len(previous["accessors"])+3*index
        first_view = len(previous["bufferViews"])+3*index
        buffer = len(previous["buffers"])+index
        primitive, = doc["meshes"][i]["primitives"]
        if (primitive != dict(attributes=dict(POSITION=start, NORMAL=start+1), indices=start+2, material=i) or
                any(doc["accessors"][start+j]["bufferView"] != first_view+j or
                    doc["bufferViews"][first_view+j]["buffer"] != buffer
                    for j in range(3))):
            raise ValueError("Revised planting does not use its appended geometry.")


def check_height_cap(before, after, previous, detail):
    """The height pass can change branches and leaf elevation but keeps roots and leaf X/Z."""
    tail = previous["root_vertex_count"]
    if (type(tail) is not int or not 0 < tail < min(len(before[WOOD]), len(after[WOOD])) or
            detail["root_vertex_count"] != tail or detail["roots_preserved"] is not True or
            detail["canopy_width_preserved"] is not True or
            not np.array_equal(before[WOOD][-tail:], after[WOOD][-tail:]) or
            any(not np.array_equal(before[k][:, ::2], after[k][:, ::2]) for k in CROWN & before.keys())):
        raise ValueError("Street height cap changed the inherited roots or horizontal foliage.")


def revised_tree(current, original, history, pinned, tree, offset, root):
    steps, reports, live = history["steps"], history["reports"], history["live"]
    previous = original
    paths = {}
    for folder, kind, rev in steps:
        report = reports[rev]
        if rev == 12 and current not in report["scenes"]:
            break  # Only the taller street trees were capped.
        current = historical_successor(current, folder, report, kind, rev)
        paths[rev] = current
        doc = read_json(pinned(current, scene=True))
        check_mesh_revision(previous, doc, rev)
        if rev == 11:
            anatomy_scene = doc
        previous = doc
    branch, = [r for r in reports[3]["objects"] if r.get("mesh") == WOOD and r["identity"].startswith(paths[2]+"/")]
    key = branch["identity"]
    old, = [r for r in reports[4]["trees"] if r["identity"] == key]
    row, = [r for r in live["trees"] if r["identity"] == key]
    detail, = [r for r in reports[steps[-1][2]]["objects"] if r["identity"] == key]
    if (old["source_scene"] != paths[3] or row["source_scene"] != paths[3] or
            live["scenes"][paths[3]] != current or row["kit_version"] != max(paths) or
            row["source_id"] is not None or row["cluster"] != "street_unchanged" or
            row["placement_basis"] != "preserved_street_anchor" or row["form"] != "bounded_street" or
            row["position"] != old["position"] or row["position"] != row["old_position"] or
            detail["street"] is not True or detail["position"] != row["position"] or
            detail["leader_base"] != row["position"] or detail["support_surface"] != "authored_soil" or
            detail["opaque_crown_solids"] != 0):
        raise ValueError("Revised street tree has a changed identity, anchor or soil association.")
    mesh = geometry(doc, tree, revised=True)
    check_revised_geometry(mesh, offset, root, row, detail)
    if 12 in reports:
        spec = reports[12]["profile"]
        prior, = [r for r in history["anatomy"]["trees"] if r["identity"] == key]
        old_height = prior["bounds"]["maximum"][1]-prior["position"][1]
        capped = 12 in paths
        if (prior["kit_version"] != 11 or prior["source_scene"] != paths[3] or prior["position"] != row["position"] or
                history["anatomy"]["scenes"][paths[3]] != paths[11] or (not capped and prior != row) or
                detail["street_height_capped"] is not capped or (key in spec["affected_ids"]) != capped or
                not math.isclose(detail["height_before_m"], old_height, abs_tol=TOLERANCE) or
                detail["maximum_street_height_m"] != spec["maximum_street_height_m"]):
            raise ValueError("Street height revision does not cover the recorded trees.")
        if capped:
            earlier, = [r for r in reports[11]["objects"] if r["identity"] == key]
            before = geometry(anatomy_scene, tree, revised=True)
            check_revised_geometry(before, offset, root, prior, earlier)
            check_height_cap(before, mesh, earlier, detail)
    return current, mesh, row


def geometry(doc, tree, revised=False):
    expected = {"Vegetation_stone", "Vegetation_soil", WOOD, *CROWN}
    if tree["variant"] == "rounded":
        expected.remove("Vegetation_leaf_dark")
    if tree["base_kind"] == "planter":
        expected.update(FLOWERS)
    if (set(doc) != {"asset", "scene", "scenes", "nodes", "meshes", "materials", *APPENDED} or
            doc.get("scene") != 0 or doc["scenes"] != [dict(nodes=list(range(len(expected))))] or
            any("byteStride" in view for view in doc["bufferViews"]) or
            len(doc["nodes"]) != len(doc["meshes"]) or len(doc["materials"]) != len(expected) or
            len(doc["nodes"]) != len(expected) or {r["name"] for r in doc["nodes"]} != expected):
        raise ValueError("Unsupported planter scene or incomplete semantic roles.")
    buffers = embedded_buffers(doc)
    result = {}
    for i, node in enumerate(doc["nodes"]):
        name, mesh, mat = node["name"], doc["meshes"][i], doc["materials"][i]
        primitive, = mesh["primitives"]
        attrs = primitive["attributes"]
        if (node != dict(name=name, mesh=i, extras=dict(inferred=True)) or mesh["name"] != name or
                mat["name"] != name or mat["doubleSided"] is not True or primitive["material"] != i or
                set(primitive) != {"attributes", "indices", "material"} or set(attrs) != {"POSITION", "NORMAL"}):
            raise ValueError("Invalid planter mesh, material ownership or transform.")
        points = accessor(doc, buffers, attrs["POSITION"])
        normals = accessor(doc, buffers, attrs["NORMAL"])
        indices = accessor(doc, buffers, primitive["indices"])
        ids = indices.ravel()
        if (not len(ids) or len(ids) % 3 or indices.shape[1] != 1 or ids.dtype.kind != "u" or
                points.dtype.kind != "f" or normals.dtype.kind != "f" or points.shape != normals.shape or
                points.shape[1] != 3 or not np.isfinite(points).all() or not np.isfinite(normals).all() or
                ids.max() >= len(points) or
                (revised and name in CROWN | {WOOD} and not np.array_equal(ids, np.arange(len(points))))):
            raise ValueError("Invalid indexed planter geometry or revised tree vertex ownership.")
        result[name] = points[ids].astype(float)
    return result


def hull(points):
    return shapely.multipoints(points[:, ::2]).convex_hull


def match_area(ring, expected):
    area = Polygon(ring)
    if (area.is_empty or not area.is_valid or not area.buffer(TOLERANCE).covers(expected) or
            not expected.buffer(TOLERANCE).covers(area)):
        raise ValueError("Revised planting reservation differs from the installed geometry.")


def check_revised_geometry(geometry, offset, root, row, detail):
    tree = {k: p+offset for k, p in geometry.items() if k in CROWN | {WOOD}}
    ranges = {k: dict(start_vertex=0, vertex_count=len(p)) for k, p in tree.items()}
    wood = tree[WOOD]
    foliage = np.concatenate([p for k, p in tree.items() if k != WOOD])
    points = np.concatenate([wood, foliage])
    height = points[:, 1].max()-root[1]
    if (row["geometry_ranges"] != ranges or not np.allclose(row["position"], root, rtol=0, atol=TOLERANCE) or
            not np.allclose([row["bounds"]["minimum"], row["bounds"]["maximum"]],
                            [points.min(axis=0), points.max(axis=0)], rtol=0, atol=TOLERANCE) or
            not math.isclose(row["canopy_min_y_m"], foliage[:, 1].min(), abs_tol=TOLERANCE) or
            any(len(tree[k]) % 6 for k in CROWN & tree.keys()) or
            ((row["kit_version"] == 12 or "maximum_street_height_m" in detail) and
             (not math.isclose(detail["height_after_m"], height, abs_tol=TOLERANCE) or
              height > detail["maximum_street_height_m"]+TOLERANCE))):
        raise ValueError("Revised street-tree vertex ranges, measured crown or height changed.")
    match_area(row["ground_footprint"], ground_envelope(wood, root[1]))
    match_area(row["canopy_footprint"], hull(foliage).buffer(.06))
    match_area(row["footprint"], hull(points).buffer(.08))


def materials(rows, names, revised, cfg):
    if sorted(r["mesh"] for r in rows) != sorted(names):
        raise ValueError("Incomplete vegetation material coverage.")
    for row in rows:
        name = row["mesh"]
        selection = dict(material=cfg["roles"][name], strength=cfg["strength"])
        if revised and name in CROWN:
            selection = dict(material=cfg["natural_visual_recipes"]["leaf"], strength=.95)
        if revised and name == WOOD:
            selection = dict(material="bark_fissured_v1", strength=.85)
        if ((row["scope"], row["surface"], row["material_name"]) != ("layer", 0, name) or
                row["mode"] != ("special" if name in WIND else "detail") or row["selection"] != selection or
                row["definition_sha256"] != material_signature(selection)):
            raise ValueError("Vegetation material assignment or wind ownership changed: "+name)
    return signature(sorted(rows, key=lambda r: r["mesh"]))


def binding(tree, prior, installed, geometry, paving, assignments, cfg, row=None):
    offset = np.asarray(prior["translation"])
    base, soil = geometry["Vegetation_stone"], geometry["Vegetation_soil"]
    stone = hull(base+offset)
    foot = Polygon(tree["footprint"])
    triangles, low, high = paving
    xmin, zmin, xmax, zmax = stone.bounds
    local = (low[:, 0] <= xmax) & (low[:, 2] <= zmax) & (high[:, 0] >= xmin) & (high[:, 2] >= zmin)
    surface = TriangleSurface(triangles[local])
    if not surface.coverage.covers(stone):
        # Union order can affect boundary predicates on a tessellated seam.
        # Require full exported coverage without a buffer or a reduced base.
        surface = TriangleSurface(triangles)
    support = surface.qualify(stone, support_policy())
    y = base[:, 1].min()+offset[1]
    if (not foot.covers(stone) or not stone.covers(hull(soil+offset)) or
            any(abs(support[k]-y) > TOLERANCE for k in ("elevation_m", "maximum_elevation_m"))):
        raise ValueError("Whole planter base no longer matches the exported sidewalk support.")
    wood = geometry[WOOD]
    low = wood[wood[:, 1] < soil[:, 1].max()+.5]
    if (not len(low) or not hull(soil).buffer(TOLERANCE).covers(hull(low)) or
            not 0 <= soil[:, 1].max()-wood[:, 1].min() <= .03):
        raise ValueError("Inherited tree trunk lost its planter soil support.")
    # Reserve all geometry plus the worst-case shader offset, even where the
    # original footprint only described the well or the old compact silhouette.
    points = np.concatenate(list(geometry.values()))+offset
    lo, hi = points.min(axis=0), points.max(axis=0)
    wind = prior["foliage_wind"]["amplitude_m"]
    area = box(lo[0]-wind, lo[2]-wind, hi[0]+wind, hi[2]+wind).union(foot)
    if row:
        area = area.union(Polygon(row["footprint"]))
    native = dict(surfaces={k: len(v)//3 for k, v in sorted(geometry.items())},
                  wind_roles=sorted(WIND & geometry.keys()), leaf_sprays=bool(row))
    return dict(scene=installed["scene"], descriptor=installed, original=prior["scene"], group=tree["group"],
                outward=tree["outward"],
                source_index=tree["source_index"], variant=tree["variant"], support=support,
                envelope=list(area.bounds), bounds_min=lo.tolist(), bounds_max=hi.tolist(),
                revision=row["kit_version"] if row else 1, identity=row["identity"] if row else prior["scene"],
                materials_sha256=materials(assignments, geometry, bool(row), cfg), native=native)


def capture_views(bindings, budget, source):
    # Give each source family a view before taking additional samples.
    ordered = sorted(bindings, key=lambda r: (r["group"], r["identity"]))
    first = {}
    for row in ordered:
        first.setdefault(row["group"], row)
    samples = [*first.values(), *(r for r in ordered if r != first[r["group"]])]
    buildings = shapely.union_all([Polygon(np.asarray(b["footprint"])[:, ::2]) for b in source["buildings"]])
    # Frozen captures include the player car at spawn. Keep it out of the
    # foreground so the soil and paving contact remain visible.
    spawn = Point(source["spawn"][::2])
    views = []
    for i, row in enumerate(samples[:budget]):
        x, y, z = row["descriptor"]["translation"]
        height = row["bounds_max"][1]-y
        n = np.asarray(row["outward"])*(1 if row["group"] == "pedestrian" else -1)
        tangent = np.array([-n[1], n[0]])
        for direction in (n, -n, tangent, -tangent, n+tangent, n-tangent, -n+tangent, -n-tangent):
            eye = [x, z]+direction/np.linalg.norm(direction)*height*1.35
            sightline = LineString([eye, (x, z)])
            if (sightline.distance(spawn) < 3 or buildings.intersects(sightline.buffer(.25)) or
                    any(box(*other["envelope"]).intersects(sightline) for other in ordered if other is not row)):
                continue
            views.append(dict(name=f"vegetation_{i:02}", position=[float(eye[0]), y+2.1, float(eye[1])],
                              target=[x, y+height*.5, z], fov=55))
            break
        else:
            raise ValueError("No clear matched vegetation camera for "+row["original"]+"; review the canopy.")
    return views


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Vegetation preservation requires its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        result = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return result

    baseline_path, baseline, source = archived_context(parent, city, data, pinned)
    if (not baseline_path or city[FIELD] != REPORT or baseline.get(FIELD) != REPORT or
            not {REPORT, ATTRIBUTION} <= baseline["files"].keys() or
            not city.get("rendering_repairs", {}).get("paving_uv")):
        raise ValueError("Vegetation requires the original terrain archive and active verified paving.")
    pinned(ATTRIBUTION)
    report = read_json(pinned(REPORT))
    cfg = validate_profile(report["profile"])
    trees = report["trees"]
    wells = [row["source_index"] for row in trees if row["group"] == WELLS]
    if (report["kind"] != "ORIGINAL_VARIANT_PLANTER_VEGETATION" or
            not re.fullmatch(r"[0-9a-f]{64}", report["source_manifest_sha256"]) or
            any(report.get(k) is not False for k in ("existing_footprints_changed", "collision_changed",
                "source_map_changed", "imagery_used", "network_used", "non_planter_furniture_changed")) or
            report["maximum_wind_displacement_m"] != cfg["wind"]["amplitude_m"] or
            not 1 <= len(trees) <= min(limits["maximum_trees"], cfg["maximum_trees"]) or
            {t["scene"] for t in trees} != {f"vegetation/tree_{i}.gltf" for i in range(len(trees))} or
            len({tuple(t["position"]) for t in trees}) != len(trees) or
            sorted(wells) != list(range(len(wells))) or report["new_placements"] != len(wells) or
            report["ground_footprints_changed"] is not bool(wells) or
            report["coverage"]["enabled"] is not bool(wells) or cfg["coverage"]["enabled"] is not bool(wells) or
            len(wells) > cfg["coverage"]["maximum_new_trees"] or
            (wells and report["coverage"]["settings"] != cfg["coverage"])):
        raise ValueError("Unsupported or incomplete archived planter batch.")
    sources, remaining = source_planters(city, baseline, baseline_path, pinned)
    history = revisions(city, pinned)
    street = street_owner(city)["scene"]
    path = hashed_asset(parent, city, street, limits["maximum_street_bytes"])
    evidence[street] = city["files"][street]
    triangles = scene_geometry(path)["sidewalk", 0].reshape(-1, 3, 3)
    paving = triangles, triangles.min(axis=1), triangles.max(axis=1)
    coverage = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    roads = {row["id"] for row in source["roads"]}
    bindings, original_count, count = [], 0, 0
    cfg_materials = material_policy()
    for tree in sorted(trees, key=lambda t: t["scene"]):
        scene = tree["scene"]
        number = int(PurePosixPath(scene).stem.split("_")[1])
        prior = placement(tree, number, cfg, sources, roads)
        canonical = (PurePosixPath(baseline_path).parent/migrated_scene_name(prior)).as_posix()
        if (scene not in baseline["files"] or [e for e in baseline["visual_layers"] if e["scene"] == scene] != [prior]
                or city["files"].get(canonical) != city["files"][scene]):
            raise ValueError("Archived tree descriptor or terrain alias no longer matches its original export.")
        pinned(canonical, scene=True)
        original = read_json(pinned(scene, scene=True))
        mesh = geometry(original, tree)
        points = np.concatenate(list(mesh.values()))
        if not np.allclose([points.min(axis=0), points.max(axis=0)],
                           [tree["bounds"]["minimum"], tree["bounds"]["maximum"]], atol=TOLERANCE, rtol=0):
            raise ValueError("Archived planter geometry differs from its recorded bounds.")
        original_count += len(points)//3
        row = None
        entry = dict(prior, scene=canonical)
        if history:
            offset = np.asarray(prior["translation"])
            root = offset+[0, mesh[WOOD][:, 1].min(), 0]
            current, mesh, row = revised_tree(canonical, original, history, pinned, tree, offset, root)
            entry.update(scene=current, leaf_sprays=True)
        if [e for e in city["visual_layers"] if e["scene"] == entry["scene"]] != [entry]:
            raise ValueError("Installed planter transform, foliage wind or leaf-spray ownership changed.")
        assignments = [r for r in coverage["assignments"] if r["scene"] == entry["scene"]]
        record = binding(tree, prior, entry, mesh, paving, assignments, cfg_materials, row)
        count += sum(record["native"]["surfaces"].values())
        bindings.append(record)
    if (sources or original_count != report["triangles"] or original_count > cfg["triangle_budget"] or
            count > limits["maximum_triangles"] or len({r["identity"] for r in bindings}) != len(trees)):
        raise ValueError("Planter batch lost source placements or exceeded its geometry budget.")
    if history:
        for stage in ("anatomy", "live"):
            street_rows = [r["identity"] for r in history[stage]["trees"] if r["cluster"] == "street_unchanged"]
            if sorted(street_rows) != sorted(r["identity"] for r in bindings):
                raise ValueError("Incomplete revised street-tree inventory.")
    tree_assets = {sha for path, sha in evidence.items() if path.endswith(".gltf") and path != street}
    for i, owner in enumerate((baseline, city)):
        expected = [r["scene" if i else "original"] for r in bindings]+[pair[i] for pair in remaining]
        active = [e["scene"] for e in owner["visual_layers"]+owner["visual_overrides"] if e["attribution"] == ATTRIBUTION or
                  "foliage_wind" in e or "leaf_sprays" in e or owner["files"][e["scene"]] in tree_assets]
        if sorted(active) != sorted(expected):
            raise ValueError("Unbound vegetation layer or foliage controller requires review.")
    return dict(capability=CAPABILITY, files=evidence, bindings=bindings, triangles=count,
                retained=len(trees), applied=0, unsupported=0, deferred=0, original_triangles=original_count,
                capture_views=capture_views(bindings, limits["capture_budget"], source),
                placements_changed=False, collision_changed=False, historical_verification_reused=False,
                review_required=True)

"""Explicit detailed-tree and clustered park retrofit of the shared natural kit.

Only already reported inferred park/woodland trees may move. No new planting
areas, access, terrain, collision or species are inferred.
"""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import unary_union

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_finish import existing_prop_footprints
from tools.city_package import asset_path, digest, validate
from tools.city_surface_materials import eligible
from tools.gltf_mesh import set_mesh
from tools.natural_props import components, leaf_sprays, normals, tapered_segment, values
from tools.reconstruct import ROOT, read_json, write_json
from tools.scenery_materials import audit, rebase_scene_paths
from tools.terrain_elevation import SupportGrid, load_city_state
from tools.visual_primitives import ellipsoid_faces


def policy():
    cfg = read_json(ROOT/"config/natural_planting.json")
    if cfg.get("schema_version") != 1 or cfg.get("revision") != 1:
        raise ValueError("Unsupported natural planting profile")
    for key, lo, hi in (("maximum_trees", 1, 128), ("triangle_budget", 1000, 300000),
                        ("attempts_per_tree", 1, 128), ("cluster_count", 1, 8)):
        if type(cfg.get(key)) is not int or not lo <= cfg[key] <= hi:
            raise ValueError("Invalid natural planting budget: "+key)
    for key, lo, hi in (("cluster_fraction", 0, 1), ("cluster_spread_m", 2, 12),
                        ("crown_gap_m", .2, 2), ("maximum_support_relief_m", 0, .8),
                        ("road_clearance_m", 3, 10), ("water_clearance_m", 1.5, 5),
                        ("junction_clearance_m", 8, 20)):
        value = cfg.get(key)
        if type(value) not in (int, float) or not np.isfinite(value) or not lo <= value <= hi:
            raise ValueError("Invalid natural planting setting: "+key)
    forms = cfg.get("park_forms", [])
    if not forms or len({f["id"] for f in forms}) != len(forms):
        raise ValueError("Natural forms require unique stable IDs")
    for form in forms:
        scale = np.asarray(form["scale"], dtype=float)
        if scale.shape != (3,) or not np.isfinite(scale).all() or (scale < .4).any() or (scale > 2).any():
            raise ValueError("Natural form dimensions out of bounds")
    return cfg


def rng(identity):
    return np.random.default_rng(int(hashlib.sha256(identity.encode()).hexdigest()[:16], 16))


def cluster_candidates(source_id, tree_id, area, cfg):
    """Geometry-only bounded mixture sampler; identity never depends on order."""
    regions = sorted((g for g in (area.geoms if hasattr(area, "geoms") else [area])
                      if g.area > 1e-8), key=lambda g: g.wkb_hex)
    if not regions:
        return
    weights = np.array([g.area for g in regions])
    weights /= weights.sum()

    def sample(random):
        part = regions[int(random.choice(len(regions), p=weights))]
        x0, z0, x1, z1 = part.bounds
        return random.uniform([x0, z0], [x1, z1])

    centers = []
    for index in range(cfg["cluster_count"]):
        random = rng(source_id+f"/cluster/{index}")
        for _ in range(cfg["attempts_per_tree"]):
            p = sample(random)
            if area.contains(Point(p)):
                centers.append(p)
                break
    random = rng(tree_id+"/positions")
    for _ in range(cfg["attempts_per_tree"]):
        if centers and random.random() < cfg["cluster_fraction"]:
            index = int(random.integers(len(centers)))
            yield centers[index]+random.normal(0, cfg["cluster_spread_m"], 2), f"cluster/{index}"
        else:
            yield sample(random), "isolated"


def choose_placement(tree_id, source_id, area, local_bounds, occupied, height, cfg, previous=None):
    """Whole-object reservation and explicit support, with no quota fallback."""
    lo, hi = np.asarray(local_bounds)
    if previous is not None:
        foot = Polygon(previous["footprint"])
        x, y, z = previous["position"]
        expected = box(x+lo[0], z+lo[2], x+hi[0], z+hi[2])
        if (not area.covers(foot) or not foot.covers(expected)
                or any(foot.distance(old) < cfg["crown_gap_m"] for old in occupied)
                or abs(height(x, z)-previous["support_y_m"]) > .01):
            return None  # Changed inherited support/geometry requires review, never reshuffling.
        return copy.deepcopy(previous)
    for p, group in cluster_candidates(source_id, tree_id, area, cfg):
        envelope = box(p[0]+lo[0], p[1]+lo[2], p[0]+hi[0], p[1]+hi[2]).buffer(.08)
        if not area.covers(envelope) or any(envelope.distance(old) < cfg["crown_gap_m"] for old in occupied):
            continue
        samples = [height(float(x), float(z)) for x, z in envelope.exterior.coords]
        if max(samples)-min(samples) > cfg["maximum_support_relief_m"]:
            continue
        y = height(float(p[0]), float(p[1]))
        # Root collar is small; its lower edge must stay in contact with support.
        collar = [height(float(p[0]+x), float(p[1]+z)) for x, z in
                  ((-.12, -.12), (.12, -.12), (.12, .12), (-.12, .12))]
        if max(collar)-min(collar) > .10:
            continue
        return dict(position=[float(p[0]), float(y-.025), float(p[1])],
                    footprint=list(map(list, envelope.exterior.coords)),
                    cluster=group, support_y_m=y, support_relief_m=max(samples)-min(samples))
    return None


def detailed_crown(points, identity):
    """Replace each solid globe with overlapping asymmetric leafy branch masses."""
    lo, hi = points.min(axis=0), points.max(axis=0)
    center, half = (lo+hi)/2, (hi-lo)/2
    random = rng(identity)
    # A slim central foliage mass connects the peripheral lobes and preserves
    # vertical overlap between inherited layered crowns (no floating top blob).
    core = np.array(ellipsoid_faces(center, half*[.38, .97, .38], 9, 5)).reshape(-1, 3)
    parts = [core, leaf_sprays(core, identity+"/leader", count=30)]
    count = 3+int(values(identity)[0]*3)
    for i in range(count):
        angle = i*np.pi*2/count+random.uniform(-.45, .45)
        offset = np.array([np.cos(angle)*.40, random.uniform(-.22, .30),
                           np.sin(angle)*.40])*half
        radii = half*random.uniform(.50, .65, 3)
        shell = np.array(ellipsoid_faces(center+offset, radii, 9, 5)).reshape(-1, 3)
        shell = np.clip(shell, lo, hi)
        # Smaller blade clusters, not a layer of identically oversized triangles.
        leaves = leaf_sprays(shell, identity+f"/tuft/{i}", count=42+int(random.integers(24)))
        parts.extend([shell, leaves])
    return np.concatenate(parts)


def tree_transform(points, root, bounds, scale, identity):
    """Coherent rooted bend/taper transform shared by trunk, branches and foliage."""
    p = np.asarray(points)-root
    lo, hi = np.asarray(bounds)-root
    r = values(identity)
    h = np.maximum(0, p[:, 1])/max(hi[1], 1e-6)
    crown_weight = np.clip((h-.45)/.35, 0, 1)
    angle = np.arctan2(p[:, 2], p[:, 0])
    ripple = 1-crown_weight*(.05+.10*(.5+.5*np.sin(angle*3+h*7+r[4]*6)))
    # Trunk thickness varies separately from crown width, with a smooth join.
    thickness = (.72+.48*r[5])*(1-crown_weight)+crown_weight
    p[:, [0, 2]] *= (ripple*thickness)[:, None]
    p[:, 0] += crown_weight*h*(r[6]-.5)*max(hi[0]-lo[0], .1)*.16
    return p*np.asarray(scale)


def projected_faces(faces):
    if not len(faces):
        return Polygon()
    triangles = shapely.polygons(np.asarray(faces)[:, :, [0, 2]])
    return shapely.union_all(triangles[shapely.area(triangles) > 1e-8])


def planting_area(city_path, city, data, reserve_banks=True):
    """Use real ground/paving projections, including graded sidewalks and ramps."""
    ground = projected_faces(data["ground_collision_faces"])
    roads = projected_faces(data.get("road_collision_faces", []))
    bridges = projected_faces(data.get("bridge_collision_faces", []))
    water = projected_faces(data.get("water", {}).get("triangles", []))
    buildings = unary_union([Polygon(np.asarray(b["footprint"])[:, [0, 2]]) for b in data["buildings"]])
    protected = copy.deepcopy(city)
    protected.pop("occupancy", None)  # Park trees are the only moving old props.
    if not reserve_banks:
        protected.pop("riverfront", None)
    occupied = existing_prop_footprints(city_path, protected)
    if not reserve_banks and city.get("riverfront"):
        bank = read_json(asset_path(city_path, city["riverfront"]))
        occupied = occupied.union(unary_union([Polygon(b["footprint"]) for b in bank.get("benches", [])]))
    if city.get("occupancy"):
        cars = read_json(asset_path(city_path, city["occupancy"])).get("vehicles", [])
        occupied = occupied.union(unary_union([Polygon(c["footprint"]) for c in cars]))
    paving = []
    for entry in city["visual_overrides"]:
        if not any(n == "mapped_roads" or n.startswith("road_") for n in entry["original_visual_names"]):
            continue
        gltf, buffers = load_scene(asset_path(city_path, entry["scene"]))
        offsets = node_offsets(gltf)
        for i, node in enumerate(gltf["nodes"]):
            if node.get("name") not in ("sidewalk", "curb", "driveway"):
                continue
            for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
                p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[i]+entry.get("translation", [0, 0, 0])
                ids = accessor(gltf, buffers, primitive["indices"]).reshape(-1).astype(int)
                paving.append(projected_faces(p[ids].reshape(-1, 3, 3)))
    # Preserve authored pedestrian approaches, crossings, full bank beds and fixtures.
    for key in ("pedestrian", "riverfront"):
        if not city.get(key):
            continue
        report = read_json(asset_path(city_path, city[key]))
        for item in report.get("connections", []):
            if "centerline" in item and "width_m" in item:
                geo = shape(item["centerline"])
                if geo.has_z:
                    geo = LineString([(p[0], p[2]) for p in geo.coords])
                paving.append(geo.buffer(item["width_m"]/2+.3))
        if reserve_banks and report.get("meadow_geometry"):
            paving.append(shape(report["meadow_geometry"]))
    cfg = policy()
    junctions = []
    if city.get("intersections"):
        report = read_json(asset_path(city_path, city["intersections"]))
        for junction in report.get("junctions", []):
            junctions.append(Point(junction["node"]).buffer(cfg["junction_clearance_m"]))
            junctions.extend(shape(c["area"]).buffer(1) for c in junction.get("crossings", []))
    forbidden = unary_union([roads.buffer(cfg["road_clearance_m"]), bridges.buffer(5),
        water.buffer(cfg["water_clearance_m"]), buildings.buffer(.8), occupied.buffer(.5),
        *[p.buffer(.3) for p in paving], *junctions])
    return ground.difference(forbidden)


def scatter_banks(city_path, city, branch, data, grid, cfg, reserved):
    """Vary existing reviewed bank groups, never plant arbitrary empty lots."""
    if not city.get("riverfront"):
        return {}, [], None
    bank = copy.deepcopy(read_json(asset_path(city_path, city["riverfront"])))
    if not bank.get("clusters") or not bank.get("allowed_bank_geometry") or not bank.get("meadow_geometry"):
        raise ValueError("Bank scattering needs the inherited reviewed planting masks")
    area = (shape(bank["allowed_bank_geometry"]).intersection(shape(bank["meadow_geometry"]))
            .intersection(planting_area(city_path, city, data, reserve_banks=False)))
    items = bank["clusters"]
    if len(items) > 96:
        raise ValueError("Bank cluster budget exceeded")
    centers = np.array([i["position"] for i in items])
    scenes, records = {}, []
    layers = {e["scene"]: e for e in city["visual_layers"]}
    for scene in sorted(branch["scenes"].values()):
        gltf, buffers = load_scene(asset_path(city_path, scene))
        if not any(n.get("name") == "Riverfront_earth" for n in gltf["nodes"]):
            continue
        if not gltf.get("asset", {}).get("generator", "").startswith("Open Corners"):
            raise ValueError("Unrecognized bank asset owner")
        translation = np.asarray(layers[scene].get("translation", [0, 0, 0]))
        offsets = node_offsets(gltf)
        parts = {i: [] for i in range(len(items))}
        meshes = []
        for index, node in enumerate(gltf["nodes"]):
            name = node.get("name")
            if name not in ("Riverfront_earth", "Riverfront_shrub", "Riverfront_leaf",
                            "Riverfront_rock", "Riverfront_rock_light", "Riverfront_grass", "Riverfront_gold"):
                continue
            primitive = gltf["meshes"][node["mesh"]]["primitives"][0]
            if (len(gltf["meshes"][node["mesh"]]["primitives"]) != 1
                    or set(primitive["attributes"]) != {"POSITION", "NORMAL"}
                    or not eligible(gltf["materials"][primitive["material"]])):
                raise ValueError("Authored/unsupported bank asset requires review")
            p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]+translation
            ids = accessor(gltf, buffers, primitive["indices"]).reshape(-1).astype(int)
            assigned = np.argmin(np.linalg.norm(p[:, None, [0, 2]]-centers[None, :, :], axis=2), axis=1)
            triangles = ids.reshape(-1, 3)
            if not (assigned[triangles] == assigned[triangles][:, :1]).all():
                raise ValueError("Ambiguous bank group association")
            for group in range(len(items)):
                faces = p[triangles[assigned[triangles[:, 0]] == group]].reshape(-1, 3)
                if len(faces):
                    parts[group].append((name, faces))
            meshes.append((node, offsets[index]))
        output_parts = {node["name"]: [] for node, _ in meshes}
        shrub_stems = []
        for index in sorted(parts, key=lambda i: items[i]["seed"]):
            item = items[index]
            key = "inherited_bank/"+item["seed"]
            choice = values(key)
            root_y = min(p[:, 1].min() for name, p in parts[index] if name == "Riverfront_earth")
            root = np.array([item["position"][0], root_y, item["position"][1]])
            regions = [g for g in (area.geoms if hasattr(area, "geoms") else [area]) if g.area > 1e-6]
            region = min(regions, key=lambda g: g.distance(Point(item["position"])))
            # Stay on the same connected reviewed bank, not across the river or
            # on a different disconnected site simply because a slot is empty.
            region_identity = min((i["seed"] for i in items
                                   if region.distance(Point(i["position"])) < 2), default=item["seed"])
            transformed = []
            members = []
            for name, p in parts[index]:
                if name == "Riverfront_earth":
                    q = p-root
                    q[:, [0, 2]] *= .45+.25*choice[4]
                    q[:, 1] *= .4
                    transformed.append((name, q))
                    continue
                solids = components(p, np.arange(len(p)))
                # Revision-two shrubs include many small leaf cards. Rebuild
                # only their authored crown masses, not each individual card.
                if name in ("Riverfront_shrub", "Riverfront_leaf"):
                    solids = [g for g in solids if len(g) > 24]
                for number, group in enumerate(solids):
                    center = (p[group].min(axis=0)+p[group].max(axis=0))/2
                    detail_key = key+"/"+name+"/"+repr(np.round(center-root, 4).tolist())
                    r = values(detail_key)
                    q = p[group]
                    if name in ("Riverfront_shrub", "Riverfront_leaf"):
                        q = detailed_crown(q, detail_key)
                    # Different members within a group have independent sizes,
                    # proportions and offsets; sparse groups aren't three clones.
                    member_center = (q.min(axis=0)+q.max(axis=0))/2
                    member_scale = np.array([.42+.73*r[0], .40+.85*r[1], .45+.70*r[2]])
                    q = member_center+(q-member_center)*member_scale
                    q[:, 1] -= q[:, 1].min()-p[group][:, 1].min()
                    q[:, [0, 2]] += (r[5:7]-.5)*.25
                    members.append((name, q-root))
            members.sort(key=lambda part: hashlib.sha256(
                (key+part[0]+repr(np.round(part[1].mean(axis=0), 4).tolist())).encode()).hexdigest())
            desired = (3+int(choice[8]*7)) if item["kind"] == "grass" else (1+int(choice[8]*3))
            selected = members[:desired]
            # Retain at least one representative of each authored semantic mesh
            # in the batch, so pinned material selectors never become dangling.
            for name, points in members:
                if not output_parts[name] and not any(n == name for n, _ in selected):
                    selected.append((name, points))
            transformed.extend(selected)
            for name, p in selected:
                if name not in ("Riverfront_shrub", "Riverfront_leaf"):
                    continue
                lo, hi = p.min(axis=0), p.max(axis=0)
                center = (lo+hi)/2
                start = np.array([center[0], 0., center[2]])
                end = center.copy()
                end[1] = max(.04, center[1])
                radius = min(.018, max(.006, (hi[1]-lo[1])*.045))
                stems = [tapered_segment(start, end, radius, radius*.3, 6)]
                for sign in (-1, 1):
                    tip = center+np.array([sign*(hi[0]-lo[0])*.2, (hi[1]-lo[1])*.1, 0])
                    stems.append(tapered_segment(start+(end-start)*.5, tip,
                                                  radius*.5, radius*.12, 6))
                transformed.append(("Riverfront_bark", np.concatenate(stems)))
            scale = np.array([.65+1.15*choice[0], .50+1.50*choice[1], .65+1.15*choice[2]])
            transformed = [(name, q*scale) for name, q in transformed]
            all_points = np.concatenate([p for _, p in transformed])
            placement = None
            for reduction in (1., .8, .6, .45):
                placement = choose_placement(key, "inherited_bank_region/"+region_identity, region,
                    [all_points.min(axis=0)*reduction, all_points.max(axis=0)*reduction],
                    reserved, grid.height, cfg)
                if placement:
                    transformed = [(name, p*reduction) for name, p in transformed]
                    scale *= reduction
                    break
            if placement is None:
                raise ValueError("No safe reviewed-bank position for "+key)
            reserved.append(Polygon(placement["footprint"]))
            destination = np.asarray(placement["position"])
            for name, p in transformed:
                if name == "Riverfront_bark":
                    shrub_stems.append(p+destination-translation)
                else:
                    output_parts[name].append(p+destination-translation)
            actual = np.concatenate([p for _, p in transformed])+destination
            record = dict(identity=key, kind=item["kind"], kit_version=4,
                basis="artist_inferred_inherited_reviewed_bank", old_position=root.tolist(),
                scale=scale.tolist(), member_count=len(selected), **placement,
                bounds=dict(minimum=actual.min(axis=0).tolist(), maximum=actual.max(axis=0).tolist()))
            records.append(record)
            item.update(position=[destination[0], destination[2]], footprint=placement["footprint"],
                        support_y_m=placement["support_y_m"], stable_id=key, kit_version=4,
                        envelope=record["bounds"], inferred_cluster=placement["cluster"])
        for node, offset in meshes:
            p = np.concatenate(output_parts[node["name"]])
            ids = np.arange(len(p))
            smooth = node["name"] not in ("Riverfront_rock", "Riverfront_rock_light", "Riverfront_earth")
            set_mesh(gltf, node["name"], p-offset, normals(p, ids, smooth), ids)
        if shrub_stems:
            material = len(gltf["materials"])
            gltf["materials"].append(dict(name="Riverfront_bark", pbrMetallicRoughness=dict(
                baseColorFactor=[.24, .19, .13, 1], roughnessFactor=.95, metallicFactor=0)))
            p = np.concatenate(shrub_stems)
            ids = np.arange(len(p))
            set_mesh(gltf, "Riverfront_bark", p, normals(p, ids, True), ids, material=material)
        scenes[scene] = gltf
    if not scenes:
        raise ValueError("Reported bank clusters have no supported active bank layer")
    return scenes, records, bank


def build(city_path, output):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new separate detailed planting package")
    if city.get("natural_planting") or not city.get("natural_branching"):
        raise ValueError("Natural planting requires a reviewed branching package, without a previous planting pass")
    branch = read_json(asset_path(city_path, city["natural_branching"]))
    if branch.get("kind") != "BOUNDED_BRANCHING_VARIATION" or branch.get("revision") != 3:
        raise ValueError("Unsupported branching revision")
    cfg = policy()
    data = read_json(asset_path(city_path, city["map"]))
    _, support = load_city_state(city_path)
    grid = SupportGrid(support)
    allowed = planting_area(city_path, city, data)
    scenery = read_json(asset_path(city_path, city["scenery"]))
    selections = {s["id"]: s for s in scenery["selections"]
                  if s["kind"] in ("park", "woodland") and s.get("basis") == "mapped" and s.get("source_id")}
    inherited = scenery["trees"]
    layers = {e["scene"]: e for e in city["visual_layers"]}
    records, review, reserved, changes = [], [], [], {}
    trees = [r for r in branch["objects"] if r.get("role") == "branching_tree"]
    if len(trees) > cfg["maximum_trees"]:
        raise ValueError("Tree budget exceeded")
    # Record identity is preserved from the previous pass, never current list order.
    for scene in sorted(set(branch["scenes"].values())):
        if scene not in layers:
            raise ValueError("Reviewed tree layer is no longer active")
        gltf, buffers = load_scene(asset_path(city_path, scene))
        if not gltf.get("asset", {}).get("generator", "").startswith("Open Corners"):
            raise ValueError("Unrecognized natural asset owner; preserve reviewed source")
        offsets = node_offsets(gltf)
        is_park = any(n.get("name") == "Scenery_bark" for n in gltf["nodes"])
        old_scene = next((old for old, new in branch["scenes"].items() if new == scene), "")
        scene_trees = [r for r in trees if r["mesh"] == ("Scenery_bark" if is_park else "Vegetation_bark")
                       and r["identity"].rsplit("/", 1)[0] == old_scene]
        if not scene_trees:
            continue
        translation = np.asarray(layers[scene].get("translation", [0, 0, 0]))
        roots = np.array([r["root"] for r in scene_trees])
        mesh_data, tree_parts = [], {r["identity"]: [] for r in scene_trees}
        for i, node in enumerate(gltf["nodes"]):
            name = node.get("name", "")
            if name not in ("Scenery_bark", "Vegetation_bark") and not (
                    name.startswith("Scenery_leaf") or name in ("Vegetation_leaf", "Vegetation_leaf_light", "Vegetation_leaf_dark")):
                continue
            primitive = gltf["meshes"][node["mesh"]]["primitives"][0]
            if len(gltf["meshes"][node["mesh"]]["primitives"]) != 1 or set(primitive["attributes"]) != {"POSITION", "NORMAL"}:
                raise ValueError("Unsupported tree topology needs review")
            if not eligible(gltf["materials"][primitive["material"]]):
                raise ValueError("Authored natural material is protected; explicit review required")
            p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[i]
            ids = accessor(gltf, buffers, primitive["indices"]).reshape(-1).astype(int)
            assignments = np.argmin(np.linalg.norm(p[:, None, [0, 2]]-roots[None, :, [0, 2]], axis=2), axis=1)
            triangles = ids.reshape(-1, 3)
            if not (assignments[triangles] == assignments[triangles][:, :1]).all():
                raise ValueError("Ambiguous inherited tree association; preserve source")
            mesh_data.append((node, offsets[i]))
            for index, tree in enumerate(scene_trees):
                faces = p[triangles[assignments[triangles[:, 0]] == index]].reshape(-1, 3)
                if not len(faces):
                    continue
                if "leaf" in name:
                    new_faces = []
                    for group in components(faces, np.arange(len(faces))):
                        if len(group) > 24:
                            center = (faces[group].min(axis=0)+faces[group].max(axis=0))/2
                            key = tree["identity"]+"/crown/"+repr(np.round(center, 4).tolist())
                            new_faces.append(detailed_crown(faces[group], key))
                    if not new_faces:
                        raise ValueError("Expected reviewed crown cores, not arbitrary foliage")
                    faces = np.concatenate(new_faces)
                else:
                    # Fine second-order branchlets join existing twig endpoints.
                    detail = [faces]
                    for number, limb in enumerate(tree["branches"]):
                        a, b = np.asarray(limb["joint"]), np.asarray(limb["twig_end"])
                        end = a+(b-a)*.82
                        end[1] += .10+.12*values(tree["identity"]+str(number))[0]
                        detail.append(tapered_segment(a+(b-a)*.55, end,
                            limb["radius_m"]*.20, limb["radius_m"]*.045, 6))
                    faces = np.concatenate(detail)
                tree_parts[tree["identity"]].append((name, faces))
        output_parts = {node["name"]: [] for node, _ in mesh_data}
        for tree in sorted(scene_trees, key=lambda r: r["identity"]):
            key, root = tree["identity"], np.asarray(tree["root"])
            parts = tree_parts[key]
            all_points = np.concatenate([p for _, p in parts])
            bounds = [all_points.min(axis=0), all_points.max(axis=0)]
            source_id, area, inherited_tree = None, None, None
            if is_park:
                candidates = [t for t in inherited if np.linalg.norm(
                    np.asarray(t["position"])-(root+translation)[[0, 2]]) < .04]
                if len(candidates) != 1 or candidates[0]["candidate_id"] not in selections:
                    raise ValueError("Park tree requires unique mapped approved planting provenance")
                inherited_tree = candidates[0]
                selection = selections[inherited_tree["candidate_id"]]
                source_id = str(selection["source_id"])
                key = source_id+"/anchor/"+repr(inherited_tree["position"])
                area = shape(selection["geometry"]).intersection(allowed)
                form = cfg["park_forms"][int(values(key)[0]*len(cfg["park_forms"])) % len(cfg["park_forms"])]
                scale = np.asarray(form["scale"])*(.90+.20*values(key)[1:4])
            else:
                form = dict(id="bounded_street")
                scale = np.array([.70+.28*values(key)[0], .72+.27*values(key)[1], .70+.28*values(key)[2]])
            transformed = [(name, tree_transform(p, root, bounds, scale, key)) for name, p in parts]
            q = np.concatenate([p for _, p in transformed])
            placement = None
            if is_park:
                for reduction in (1.0, .8, .6):
                    lo, hi = q.min(axis=0)*reduction, q.max(axis=0)*reduction
                    placement = choose_placement(key, source_id, area, [lo, hi], reserved, grid.height, cfg)
                    if placement:
                        transformed = [(name, p*reduction) for name, p in transformed]
                        scale *= reduction
                        break
                if placement is None:
                    raise ValueError("No safe whole-tree placement for "+key+"; source selection retained")
                destination = np.asarray(placement["position"])-translation
                reserved.append(Polygon(placement["footprint"]))
            else:
                destination = root
                # Street trees keep exactly the inherited planting support and
                # conservative wind envelope; no larger sidewalk reservation.
                old_min, old_max = np.asarray(tree["bounds"]["minimum"]), np.asarray(tree["bounds"]["maximum"])
                transformed = [(name, np.clip(p+destination, old_min, old_max)-destination)
                               for name, p in transformed]
                placement = dict(position=(root+translation).tolist(), cluster="street_unchanged",
                    footprint=list(box(*(np.concatenate([(old_min+translation)[[0, 2]],
                                                       (old_max+translation)[[0, 2]]]))).exterior.coords))
            for name, p in transformed:
                output_parts[name].append(p+destination)
            actual = np.concatenate([p for _, p in transformed])+destination+translation
            record = dict(identity=key, source_id=source_id, source_scene=scene,
                old_position=(root+translation).tolist(), form=form["id"], scale=scale.tolist(),
                placement_basis="artist_inferred_existing_mapped_planting" if is_park else "preserved_street_anchor",
                kit_version=4, **placement,
                bounds=dict(minimum=actual.min(axis=0).tolist(), maximum=actual.max(axis=0).tolist()))
            records.append(record)
        for node, offset in mesh_data:
            p = np.concatenate(output_parts[node["name"]])
            ids = np.arange(len(p))
            set_mesh(gltf, node["name"], p-offset, normals(p, ids, True), ids)
        changes[scene] = gltf
    if not records:
        raise ValueError("No eligible reported trees")
    bank_scenes, bank_records, bank_report = scatter_banks(
        city_path, city, branch, data, grid, cfg, reserved)
    changes.update(bank_scenes)
    triangles = sum(g["accessors"][p["indices"]]["count"]//3
        for g in changes.values() for n in g["nodes"] if n.get("name", "").startswith(("Scenery_leaf", "Vegetation_leaf"))
        or n.get("name") in ("Scenery_bark", "Vegetation_bark", "Riverfront_earth", "Riverfront_shrub",
                             "Riverfront_leaf", "Riverfront_rock", "Riverfront_rock_light",
                             "Riverfront_grass", "Riverfront_gold", "Riverfront_bark")
        for p in g["meshes"][n["mesh"]]["primitives"])
    if triangles > cfg["triangle_budget"]:
        raise ValueError("Detailed planting triangle budget exceeded")
    result = copy.deepcopy(city)
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    mapping_paths = {}
    for old, gltf in changes.items():
        relative = "natural_planting/"+hashlib.sha256(old.encode()).hexdigest()[:20]+".gltf"
        write_json(output/relative, gltf)
        result["files"][relative] = digest(output/relative)
        mapping_paths[old] = relative
    for entry in result["visual_layers"]:
        entry["scene"] = mapping_paths.get(entry["scene"], entry["scene"])
    # Publish the new park envelopes to the existing occupancy reservation owner.
    occupancy = copy.deepcopy(read_json(asset_path(city_path, city["occupancy"])))
    park_records = [r for r in records if r["source_id"]]
    for old in occupancy["trees"]:
        match = next((r for r in park_records if np.linalg.norm(np.asarray(old["position"])-
                     np.asarray(r["old_position"])[[0, 2]]) < .04), None)
        if match:
            old.update(position=[match["position"][0], match["position"][2]],
                       footprint=match["footprint"], stable_id=match["identity"],
                       support_y_m=match["support_y_m"], kit_version=4,
                       placement="artist_inferred_clustered", envelope=match["bounds"])
    write_json(output/"natural_planting/occupancy.json", occupancy)
    result["occupancy"] = "natural_planting/occupancy.json"
    result["files"][result["occupancy"]] = digest(output/result["occupancy"])
    current_scenery = copy.deepcopy(scenery)
    current_scenery["trees"] = copy.deepcopy(occupancy["trees"])
    current_scenery["planting_report"] = "natural_planting/report.json"
    write_json(output/"natural_planting/scenery.json", current_scenery)
    result["scenery"] = "natural_planting/scenery.json"
    result["files"][result["scenery"]] = digest(output/result["scenery"])
    if bank_report:
        bank_report["natural_planting_report"] = "natural_planting/report.json"
        write_json(output/"natural_planting/riverfront.json", bank_report)
        result["riverfront"] = "natural_planting/riverfront.json"
        result["files"][result["riverfront"]] = digest(output/result["riverfront"])
    rebase_scene_paths(output, city, result, "natural_planting/inherited_finish.json")
    report = dict(schema_version=1, kind="DETAILED_CLUSTERED_NATURAL_PLANTING", revision=4,
        source_manifest_sha256=digest(city_path), profile=cfg, trees=records, clusters=bank_records, review=review,
        scenes=mapping_paths, natural_triangles=triangles, collision_changed=False,
        terrain_changed=False, street_anchors_changed=False, park_placements_changed=True,
        identity_limit="Inherited anchors promoted to source-ID identities. Fresh legacy regeneration migration remains review-required.")
    write_json(output/"natural_planting/report.json", report)
    result["natural_planting"] = "natural_planting/report.json"
    result["files"][result["natural_planting"]] = digest(output/result["natural_planting"])
    write_json(output/"city.json", result)
    coverage = audit(output/"city.json")
    write_json(output/"natural_planting/coverage.json", coverage)
    result["files"]["natural_planting/coverage.json"] = digest(output/"natural_planting/coverage.json")
    result["scenery_finish"] = "natural_planting/coverage.json"
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = build(args.city, args.output)
    print(f"Detailed {len(report['trees'])} trees / {report['natural_triangles']} triangles")

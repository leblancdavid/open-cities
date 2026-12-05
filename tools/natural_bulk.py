"""Stockier visuals and grounded roots for the existing shared natural-prop kit.

Explicit offline revision-four retrofit. All current anchors, clustering,
materials, terrain and collision are preserved; growth needs safe envelopes.
"""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import MultiPoint, Point, Polygon, box, shape
from shapely.ops import unary_union

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_package import asset_path, digest, validate
from tools.city_surface_materials import eligible
from tools.gltf_mesh import set_mesh
from tools.natural_planting import planting_area, policy
from tools.natural_props import normals, tapered_segment, values
from tools.reconstruct import read_json, write_json
from tools.scenery_materials import audit, rebase_scene_paths
from tools.terrain_elevation import SupportGrid, load_city_state


TREE_WOOD = {"Vegetation_bark", "Scenery_bark"}
BANK_ROLES = {"Riverfront_earth", "Riverfront_bark", "Riverfront_shrub",
              "Riverfront_leaf", "Riverfront_rock", "Riverfront_rock_light"}
BUDGET_ROLES = BANK_ROLES | TREE_WOOD | {
    "Riverfront_grass", "Riverfront_gold", "Vegetation_ground_leaf",
    "Vegetation_flower", "Vegetation_flower_center"}


def bulk_policy(cfg):
    settings = cfg["bulk"]
    for key, low, high in (("crown_width_range", 1.1, 2), ("wood_radius_range", 1.5, 4),
                          ("bush_width_range", 1.1, 2), ("rock_width_range", 1.1, 2)):
        values = settings.get(key)
        if (not isinstance(values, list) or len(values) != 2
                or any(type(v) not in (int, float) or not np.isfinite(v) for v in values)
                or not low <= values[0] <= values[1] <= high):
            raise ValueError("Invalid bulk dimensions: "+key)
    counts = settings.get("root_count_range")
    if (not isinstance(counts, list) or len(counts) != 2 or any(type(v) is not int for v in counts)
            or not 3 <= counts[0] <= counts[1] <= 8
            or type(settings.get("maximum_root_spread_m")) not in (int, float)
            or not .15 <= settings["maximum_root_spread_m"] <= 1.5):
        raise ValueError("Invalid bounded root profile")
    for key, low, high in (("minimum_tree_width_to_height", .2, .5), ("maximum_crown_width_factor", 2, 3.5)):
        if type(settings.get(key)) not in (int, float) or not low <= settings[key] <= high:
            raise ValueError("Invalid stocky crown proportion: "+key)
    return settings


def inflate_tubes(points, factor, root_y, flare_height=.45):
    """Inflate authored capped tube rings about their own axes, not the tree root.

    The shared tapered_segment exporter emits four triangles per side, retaining
    explicit cap-centre vertices. Requiring that topology prevents disconnected
    limbs caused by scaling entire branch meshes away from their trunk.
    """
    p = np.asarray(points, dtype=float)
    q = p.copy()
    cursor = 0
    radii = []
    while cursor < len(p):
        if cursor+72 > len(p):
            raise ValueError("Unrecognized bark tube topology; preserve source")
        start, end = p[cursor+6], p[cursor+9]
        stop = cursor
        while stop+12 <= len(p) and np.allclose(p[stop+6], start, atol=1e-7, rtol=0) and np.allclose(
                p[stop+9], end, atol=1e-7, rtol=0):
            stop += 12
        if (stop-cursor)//12 not in (6, 7, 9):
            raise ValueError("Unsupported authored bark tessellation")
        axis = end-start
        length2 = axis @ axis
        if length2 < 1e-10:
            raise ValueError("Collapsed bark segment")
        section = p[cursor:stop]
        t = np.clip((section-start) @ axis/length2, 0, 1)
        center = start+t[:, None]*axis
        radial = section-center
        basal = np.clip(1-(section[:, 1]-root_y)/flare_height, 0, 1)
        # Flare is strongest at the ground collar, not at canopy branch tips.
        amount = factor*(1+.40*basal**2)
        q[cursor:stop] = center+radial*amount[:, None]
        radii.append(float(np.linalg.norm(radial[0])*amount[0]))
        cursor = stop
    return q, radii[0]


def root_geometry(root, radius, identity, height, mask, maximum_spread=1.1, counts=(4, 7),
                  prominence=1., spread_factor=1.):
    """Short buttress roots, each sampled onto the actual ground/soil support."""
    root = np.asarray(root, dtype=float)
    choice = values(identity+"/roots")
    count = counts[0]+int(choice[0]*(counts[1]-counts[0]))
    spread = min(maximum_spread, max(.12, radius*3.7)*spread_factor)
    geometry, records = [], []
    for index in range(count):
        r = values(identity+f"/root/{index}")
        angle = (index/count+r[0]*.17)*np.pi*2
        direction = np.array([np.cos(angle), np.sin(angle)])
        length = spread*(.70+.30*r[1])
        # Roots never cross a planter rim or require a new ground reservation.
        for reduction in (1., .75, .5, .3):
            tip_xz = root[[0, 2]]+direction*length*reduction
            root_radius = min(radius*.44, length*reduction*.16)*prominence
            if mask.covers(Point(tip_xz).buffer(root_radius+.012)):
                break
        else:
            continue
        start_xz = root[[0, 2]]+direction*radius*.25
        mid_xz = root[[0, 2]]+(tip_xz-root[[0, 2]])*.48
        start = np.array([start_xz[0], height(*start_xz)+radius*.43*prominence, start_xz[1]])
        mid = np.array([mid_xz[0], height(*mid_xz)+root_radius*.27*prominence, mid_xz[1]])
        tip = np.array([tip_xz[0], height(*tip_xz)-.006, tip_xz[1]])
        vertices = np.concatenate([
            tapered_segment(start, mid, root_radius, root_radius*.60, 7),
            tapered_segment(mid, tip, root_radius*.60, max(.004, root_radius*.10), 7)])
        # Lower root halves embed in support, instead of hovering on a slope.
        for vertex in vertices:
            vertex[1] = max(vertex[1], height(vertex[0], vertex[2])-.035)
        if not mask.covers(MultiPoint(vertices[:, [0, 2]]).convex_hull):
            continue
        geometry.append(vertices)
        records.append(dict(start=start.tolist(), joint=mid.tolist(), end=tip.tolist(),
                            radius_m=float(root_radius), support="sampled_surface"))
    return (np.concatenate(geometry) if geometry else np.empty((0, 3))), records


def grow_parts(parts, item, strength, settings, height, root_mask):
    """Independent crown/wood bulk, plus roots, at an unchanged authored anchor."""
    root = np.asarray(item["position"], dtype=float)
    key = item["identity"]
    r = values(key+"/bulk")
    is_tree = "kind" not in item
    is_bush = item.get("kind") == "shrub"
    widths = settings["crown_width_range"] if is_tree else settings[
        "bush_width_range" if is_bush else "rock_width_range"]
    desired = widths[0]+(widths[1]-widths[0])*r[0]
    body = np.concatenate([p for _, p in parts])
    if is_tree:
        span = np.ptp(body, axis=0)
        desired = min(settings["maximum_crown_width_factor"], max(desired,
            settings["minimum_tree_width_to_height"]*span[1]/max(min(span[0], span[2]), .01)))
    width = 1+(desired-1)*strength
    result, roots = [], []
    collar_radius = None
    old_radius = None
    crown_width = float(np.min(np.ptp(body[:, [0, 2]], axis=0)))*width
    for name, p in parts:
        q = (p-root)*np.array([width, 1., width])+root
        if name in TREE_WOOD or name == "Riverfront_bark":
            factor = settings["wood_radius_range"][0]+np.ptp(settings["wood_radius_range"])*r[1]
            # Branches get stockier even where crown expansion is constrained.
            factor = 1+(factor-1)*max(strength, .35)
            original = q.copy()
            q, radius = inflate_tubes(q, factor, root[1])
            if name in TREE_WOOD:
                a, b = original[6], original[9]
                axis = b-a
                v = original[0]-a
                old_radius = float(np.linalg.norm(v-axis*(v @ axis)/(axis @ axis)))
                # Stockier is not a two-metre cylinder on a small crown.
                limit = max(old_radius*1.5, min(.48, crown_width*.15))
                if radius > limit and radius > old_radius:
                    blend = max(0., (limit-old_radius)/(radius-old_radius))
                    q = original+(q-original)*blend
                    radius = limit
                collar_radius = radius
        elif name == "Riverfront_earth":
            q = p.copy()  # Do not inflate the old soil stamps with the boulders.
        elif not is_tree:
            # Rocks and shrubs gain volume, not just a wider pancake silhouette.
            q[:, 1] = root[1]+(q[:, 1]-root[1])*(1+(.30+.20*r[2])*strength)
        result.append((name, q))
    if is_tree and collar_radius is not None:
        vertices, roots = root_geometry(root, collar_radius, key, height, root_mask,
            settings["maximum_root_spread_m"], settings["root_count_range"])
        for index, (name, p) in enumerate(result):
            if name in TREE_WOOD:
                result[index] = (name, np.concatenate([p, vertices]))
                break
    return result, dict(width_factor=float(width), requested_width_factor=float(desired),
                        growth_strength=strength, roots=roots,
                        previous_collar_radius_m=float(old_radius or 0),
                        collar_radius_m=float(collar_radius or 0))


def assign_triangles(points, triangles, records):
    """Recorded disjoint envelopes, not nearest roots in differently sized clumps."""
    centers = points[triangles].mean(axis=1)
    result = np.full(len(triangles), -1, dtype=int)
    for index, record in enumerate(records):
        lo, hi = np.array(record["bounds"]["minimum"]), np.array(record["bounds"]["maximum"])
        inside = ((centers >= lo-1e-4) & (centers <= hi+1e-4)).all(axis=1)
        if (result[inside] != -1).any():
            raise ValueError("Overlapping inherited object envelopes; explicit ownership review required")
        result[inside] = index
    if (result == -1).any():
        raise ValueError("Geometry outside recorded natural-prop ownership")
    return result


def build(city_path, output, canopy=False, scale_trees=False, structure_trees=False, tip_foliage=False,
          resize_crowns=False, anatomy_trees=False, street_height=False):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new separate bulk/roots package")
    tree_mode = canopy or scale_trees or structure_trees or tip_foliage or resize_crowns or anatomy_trees or street_height
    overhead_mode = scale_trees or structure_trees or tip_foliage or resize_crowns or anatomy_trees or street_height
    owned_ranges = structure_trees or tip_foliage or resize_crowns or anatomy_trees or street_height
    if sum(map(bool, (canopy, scale_trees, structure_trees, tip_foliage, resize_crowns, anatomy_trees, street_height))) > 1:
        raise ValueError("Choose one explicit tree visual upgrade")
    if street_height:
        if not city.get("natural_tree_anatomy") or city.get("natural_street_height"):
            raise ValueError("Street height cap requires an unmodified revision-eleven anatomy package")
    elif anatomy_trees:
        if not city.get("natural_crown_resize") or city.get("natural_tree_anatomy"):
            raise ValueError("Natural anatomy requires an unmodified revision-ten crown package")
    elif resize_crowns:
        if not city.get("natural_tip_foliage") or city.get("natural_crown_resize"):
            raise ValueError("Crown resizing requires an unmodified revision-nine foliage package")
    elif tip_foliage:
        if not city.get("natural_tree_structure") or city.get("natural_tip_foliage"):
            raise ValueError("Tip foliage requires an unmodified revision-eight structure package")
    elif structure_trees:
        if not city.get("natural_tree_scale") or city.get("natural_tree_structure"):
            raise ValueError("Tree structure refinement requires an unrefined revision-seven package")
    elif scale_trees:
        if not city.get("natural_canopy") or city.get("natural_tree_scale"):
            raise ValueError("Double crowns require a reviewed leaf-canopy package without a previous scale pass")
    elif canopy:
        if not city.get("natural_bulk") or city.get("natural_canopy"):
            raise ValueError("Leaf-spray crowns require a reviewed bulk/roots package, without a previous canopy pass")
    elif city.get("natural_bulk") or not city.get("natural_planting"):
        raise ValueError("Bulk/roots require a reviewed, not-yet-bulked natural-planting package")
    old_report = read_json(asset_path(city_path, city["natural_planting"]))
    if old_report.get("kind") != "DETAILED_CLUSTERED_NATURAL_PLANTING" or old_report.get("revision") != 4:
        raise ValueError("Unsupported natural-planting revision")
    if scale_trees and old_report.get("visual_revision") != 6:
        raise ValueError("Double-width trees require the known revision-six canopy geometry")
    if structure_trees and old_report.get("visual_revision") != 7:
        raise ValueError("Tree structure refinement requires known revision-seven ownership")
    if tip_foliage and old_report.get("visual_revision") != 8:
        raise ValueError("Tip foliage requires known revision-eight ownership")
    if resize_crowns and old_report.get("visual_revision") != 9:
        raise ValueError("Crown resizing requires known revision-nine ownership")
    if anatomy_trees and old_report.get("visual_revision") != 10:
        raise ValueError("Natural anatomy requires known revision-ten ownership")
    if street_height and old_report.get("visual_revision") != 11:
        raise ValueError("Street height cap requires known revision-eleven ownership")
    cfg, data = policy(), read_json(asset_path(city_path, city["map"]))
    if street_height:
        from tools.natural_tree_scale import OverheadPlanting, ground_envelope
        from tools.natural_tree_anatomy import anatomy_policy
        from tools.natural_street_height import cap_street_tree, height_plan, height_policy
        anatomy_settings = anatomy_policy(cfg)
        previous_anatomy = read_json(asset_path(city_path, city["natural_tree_anatomy"]))
        if previous_anatomy.get("revision") != 11 or previous_anatomy.get("kind") != "NATURAL_TAPERED_TREE_ANATOMY":
            raise ValueError("Unsupported street height source")
        previous_rows = {o["identity"]: o for o in previous_anatomy["objects"]}
        root_rows = {key: row["roots"] for key, row in previous_rows.items()}
        settings = dict(height_policy(cfg), **height_plan(old_report["trees"], height_policy(cfg)))
        maximum_street_height = settings["maximum_street_height_m"]
        capped_ids = set(settings["affected_ids"])
    elif anatomy_trees:
        from tools.natural_tree_scale import OverheadPlanting, ground_envelope
        from tools.natural_tree_anatomy import anatomy_policy, refine_anatomy
        settings = anatomy_policy(cfg)
        previous_resize = read_json(asset_path(city_path, city["natural_crown_resize"]))
        if previous_resize.get("revision") != 10 or previous_resize.get("kind") != "NATURAL_CROWN_DIMENSIONS":
            raise ValueError("Unsupported natural anatomy source")
        previous_rows = {o["identity"]: o for o in previous_resize["objects"]}
        root_rows = {key: row["roots"] for key, row in previous_rows.items()}
    elif resize_crowns:
        from tools.natural_tree_scale import OverheadPlanting, ground_envelope
        from tools.natural_crown_resize import resize_crown, resize_policy
        settings = resize_policy(cfg)
        previous_tips = read_json(asset_path(city_path, city["natural_tip_foliage"]))
        if previous_tips.get("revision") != 9 or previous_tips.get("kind") != "NATURAL_BRANCH_TIP_FOLIAGE":
            raise ValueError("Unsupported crown resize source")
        previous_rows = {o["identity"]: o for o in previous_tips["objects"]}
        root_rows = {key: row["roots"] for key, row in previous_rows.items()}
    elif tip_foliage:
        from tools.natural_tree_scale import OverheadPlanting, ground_envelope
        from tools.natural_tree_tips import cover_tip, tip_policy
        settings = tip_policy(cfg)
        previous_structure = read_json(asset_path(city_path, city["natural_tree_structure"]))
        if previous_structure.get("revision") != 8 or previous_structure.get("kind") != "NATURAL_BRANCHING_ROOTS_AND_LEADERS":
            raise ValueError("Unsupported tip-foliage source")
        previous_rows = {o["identity"]: o for o in previous_structure["objects"]}
        root_rows = {key: row["roots"] for key, row in previous_rows.items()}
    elif structure_trees:
        from tools.natural_tree_scale import OverheadPlanting, ground_envelope
        from tools.natural_tree_structure import refine_tree, structure_policy
        settings = structure_policy(cfg)
        previous_scale = read_json(asset_path(city_path, city["natural_tree_scale"]))
        if previous_scale.get("revision") != 7 or previous_scale.get("kind") != "NATURAL_DOUBLE_CROWNS":
            raise ValueError("Unsupported source tree structure")
        previous_rows = {o["identity"]: o for o in previous_scale["objects"]}
        root_rows = {key: row["roots"] for key, row in previous_rows.items()}
    elif scale_trees:
        from tools.natural_tree_scale import OverheadPlanting, ground_envelope, scale_policy, scaled_tree
        settings = scale_policy(cfg)
        previous_canopy = read_json(asset_path(city_path, city["natural_canopy"]))
        if previous_canopy.get("kind") != "NATURAL_LEAF_SPRAY_CROWNS" or previous_canopy.get("revision") != 6:
            raise ValueError("Unsupported leaf-canopy revision")
        previous_bulk = read_json(asset_path(city_path, city["natural_bulk"]))
        root_rows = {o["identity"]: o.get("roots", []) for o in previous_bulk["objects"]}
        root_counts = {key: len(rows) for key, rows in root_rows.items()}
    elif canopy:
        from tools.natural_canopy import canopy_policy, natural_crown
        settings = canopy_policy(cfg)
        previous_bulk = read_json(asset_path(city_path, city["natural_bulk"]))
        if previous_bulk.get("kind") != "NATURAL_BULK_AND_ROOTS" or previous_bulk.get("revision") != 5:
            raise ValueError("Unsupported bulk/roots revision")
        root_counts = {o["identity"]: len(o["roots"]) for o in previous_bulk["objects"]}
    else:
        settings = bulk_policy(cfg)
    folder = "natural_street_height" if street_height else "natural_tree_anatomy" if anatomy_trees else "natural_crown_resize" if resize_crowns else "natural_tip_foliage" if tip_foliage else "natural_tree_structure" if structure_trees else "natural_tree_scale" if scale_trees else "natural_canopy" if canopy else "natural_bulk"
    revision = 12 if street_height else 11 if anatomy_trees else 10 if resize_crowns else 9 if tip_foliage else 8 if structure_trees else 7 if scale_trees else 6 if canopy else 5
    _, support = load_city_state(city_path)
    grid = SupportGrid(support)
    park_allowed = planting_area(city_path, city, data)
    bank_allowed = planting_area(city_path, city, data, reserve_banks=False)
    scenery = read_json(asset_path(city_path, city["scenery"]))
    selections = {str(s["source_id"]): shape(s["geometry"]) for s in scenery["selections"]
                  if s.get("source_id") and s["kind"] in ("park", "woodland") and s.get("basis") == "mapped"}
    bank = read_json(asset_path(city_path, city["riverfront"])) if city.get("riverfront") else None
    if bank:
        bank_allowed = bank_allowed.intersection(shape(bank["allowed_bank_geometry"])).intersection(shape(bank["meadow_geometry"]))
    report = copy.deepcopy(old_report)
    overhead = OverheadPlanting(city_path, city, data, grid, cfg, report) if overhead_mode else None
    if resize_crowns:
        overhead.settings = dict(overhead.settings,
            maximum_crown_offset_m=settings["maximum_crown_offset_m"],
            maximum_street_crown_offset_m=settings["maximum_street_crown_offset_m"],
            maximum_crown_raise_m=settings["maximum_crown_raise_m"])
    items = report["trees"]+report["clusters"]
    reservations = {i["identity"]: Polygon(i["footprint"]) for i in items}
    layers = {e["scene"]: e for e in city["visual_layers"]}
    changes, results, review = {}, [], []
    for scene in sorted(old_report["scenes"].values()):
        if scene not in layers:
            raise ValueError("Reviewed planting scene is not active")
        if street_height and not any(t["identity"] in capped_ids and
                old_report["scenes"].get(t["source_scene"]) == scene for t in report["trees"]):
            continue  # Unchanged park/shorter-tree scenes stay byte-identical and active.
        gltf, buffers = load_scene(asset_path(city_path, scene))
        if not gltf.get("asset", {}).get("generator", "").startswith("Open Corners"):
            raise ValueError("Unrecognized natural asset owner")
        offsets = node_offsets(gltf)
        translation = np.asarray(layers[scene].get("translation", [0, 0, 0]))
        is_bank = any(n.get("name") == "Riverfront_earth" for n in gltf["nodes"])
        if tree_mode and is_bank:
            continue  # This iteration is tree-only; reviewed low props stay exact.
        records = report["clusters"] if is_bank else [
            t for t in report["trees"] if old_report["scenes"].get(t["source_scene"]) == scene]
        if not records:
            continue
        parts, meshes, soil = {i: [] for i in range(len(records))}, [], None
        for index, node in enumerate(gltf["nodes"]):
            name = node.get("name", "")
            if name == "Vegetation_soil":
                primitive = gltf["meshes"][node["mesh"]]["primitives"][0]
                p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]+translation
                soil = (MultiPoint(p[:, [0, 2]]).convex_hull.buffer(-.025), float(p[:, 1].max()))
            if name not in BANK_ROLES and name not in TREE_WOOD and not (
                    name.startswith("Scenery_leaf") or name in ("Vegetation_leaf", "Vegetation_leaf_light", "Vegetation_leaf_dark")):
                continue
            primitive = gltf["meshes"][node["mesh"]]["primitives"][0]
            if (len(gltf["meshes"][node["mesh"]]["primitives"]) != 1
                    or set(primitive["attributes"]) != {"POSITION", "NORMAL"}
                    or not eligible(gltf["materials"][primitive["material"]])):
                raise ValueError("Authored/unsupported natural mesh requires review")
            p = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]+translation
            ids = accessor(gltf, buffers, primitive["indices"]).reshape(-1).astype(int)
            triangles = ids.reshape(-1, 3)
            assignments = None if owned_ranges else assign_triangles(p, triangles, records)
            for item_index in range(len(records)):
                if owned_ranges:
                    owned_range = records[item_index]["geometry_ranges"].get(name)
                    if owned_range is None:
                        continue
                    start, count = owned_range["start_vertex"], owned_range["vertex_count"]
                    if start < 0 or count <= 0 or start+count > len(p) or count % 3:
                        raise ValueError("Invalid inherited per-tree mesh ownership")
                    owned = p[start:start+count]
                else:
                    owned = p[triangles[assignments == item_index]].reshape(-1, 3)
                if len(owned):
                    parts[item_index].append((name, owned))
            meshes.append((node, offsets[index]))
        outputs = {n["name"]: [] for n, _ in meshes}
        if overhead_mode:
            for index, item in enumerate(records):
                bark = next(p for n, p in parts[index] if n in TREE_WOOD)
                root_y = item["position"][1]
                overhead.ground_reservations[item["identity"]] = ground_envelope(bark, root_y)
        for index in sorted(parts, key=lambda i: records[i]["identity"]):
            item = records[index]
            if item.get("kind") == "grass":
                for name, p in parts[index]:
                    outputs[name].append(p-translation)
                continue  # Preserve the full original grass envelope and geometry.
            if not parts[index]:  # Grass meshes are deliberately unchanged.
                continue
            key, old_foot = item["identity"], Polygon(item["footprint"])
            if street_height and key not in capped_ids:
                for name, p in parts[index]:
                    start = sum(len(g) for g in outputs[name])
                    item["geometry_ranges"][name] = dict(start_vertex=start, vertex_count=len(p))
                    outputs[name].append(p-translation)
                continue
            street = item.get("cluster") == "street_unchanged"
            if street:
                if soil is None:
                    raise ValueError("Street roots require authored soil support")
                allowed = old_foot
                root_mask, soil_y = soil
                height = lambda x, z, y=soil_y: y
            else:
                allowed = bank_allowed if is_bank else park_allowed.intersection(selections[item["source_id"]])
                root_mask = old_foot.buffer(-.035)
                height = grid.height
                if overhead_mode:
                    neighbors = unary_union([f.buffer(cfg["crown_gap_m"]+.08)
                                             for k, f in overhead.ground_reservations.items() if k != key])
                    root_mask = allowed.intersection(overhead.parks[item["source_id"]]).difference(neighbors)
            selected = None
            blocked_reason = None
            attempts = (1.,) if owned_ranges else (1., 0.) if scale_trees else (1., .75, .5, .25, 0.)
            for strength in attempts:
                if street_height:
                    grown, detail = cap_street_tree(parts[index], item, previous_rows[key], overhead,
                        root_mask, anatomy_settings, maximum_street_height)
                    if grown is None:
                        blocked_reason = detail["blocked_reason"]
                        continue
                elif anatomy_trees:
                    grown, detail = refine_anatomy(parts[index], item, settings, previous_rows[key], overhead, root_mask)
                    if grown is None:
                        blocked_reason = detail["blocked_reason"]
                        continue
                elif resize_crowns:
                    grown, detail = resize_crown(parts[index], item, settings, previous_rows[key], overhead)
                    if grown is None:
                        blocked_reason = detail["blocked_reason"]
                        continue
                elif tip_foliage:
                    grown, detail = cover_tip(parts[index], item, settings, previous_rows[key], overhead)
                    if grown is None:
                        blocked_reason = detail["blocked_reason"]
                        continue
                elif structure_trees:
                    grown, detail = refine_tree(parts[index], item, settings, height, root_mask,
                                                previous_rows[key], overhead)
                    if grown is None:
                        blocked_reason = detail["blocked_reason"]
                        continue
                elif scale_trees:
                    grown, detail = scaled_tree(parts[index], item, settings,
                        height, root_mask, root_counts[key], overhead, widen=bool(strength))
                    if grown is None:
                        blocked_reason = detail["blocked_reason"]
                        continue
                    if not detail["roots"]:
                        detail["roots"] = root_rows[key]
                elif canopy:
                    grown, detail = natural_crown(parts[index], item, strength, settings, root_counts[key])
                else:
                    grown, detail = grow_parts(parts[index], item, strength, settings, height, root_mask)
                p = np.concatenate([p for _, p in grown])
                lo, hi = p.min(axis=0), p.max(axis=0)
                candidate = (MultiPoint(p[:, [0, 2]]).convex_hull if overhead_mode
                             else box(lo[0], lo[2], hi[0], hi[2]))
                foot = candidate.buffer(.08) if overhead_mode else candidate if street else candidate.buffer(.08)
                neighbors = [v for k, v in reservations.items() if k != key]
                # Reimported float32 vertices differ by a few micrometres from
                # pre-export report bounds. This is numeric replay tolerance,
                # not a reduction of the centimetre/metre placement policy.
                tolerance = .00001 if tree_mode else 0.
                if not overhead_mode and (not allowed.buffer(tolerance).covers(foot)
                        or any(foot.distance(f)+tolerance < cfg["crown_gap_m"] for f in neighbors)):
                    continue
                if not street and not overhead_mode:
                    relief = [grid.height(x, z) for x, z in foot.exterior.coords]
                    if max(relief)-min(relief) > cfg["maximum_support_relief_m"]:
                        continue
                selected = grown, detail, foot, lo, hi
                break
            if selected is None:
                # No silent movement/shrinkage. Preserve the exact reviewed body.
                grown, detail = parts[index], dict(width_factor=1., growth_strength=0.,
                    roots=root_rows[key] if overhead_mode else [], collar_radius_m=0., canopy_doubled=False)
                if owned_ranges:
                    detail = {k: v for k, v in previous_rows[key].items()
                              if k not in ("identity", "position", "street", "support_surface")}
                    detail.update(growth_strength=0., structure_preserved=True)
                    if resize_crowns:
                        detail.update(canopy_resized=False, canopy_dimensions_factors=[1., 1., 1.],
                                      requested_canopy_dimensions=[2., 2., 2.])
                        blocked_reason = ("Full 2x canopy width/height blocked: "+str(blocked_reason)
                            +" Existing tree retained; anchor relocation requires separate review.")
                p = np.concatenate([p for _, p in grown])
                foot, lo, hi = old_foot, p.min(axis=0), p.max(axis=0)
                review.append(dict(identity=key, reason=blocked_reason or "Bulk growth/roots could not fit; existing visual retained."))
            else:
                grown, detail, foot, lo, hi = selected
                if detail["growth_strength"] < 1:
                    review.append(dict(identity=key, reason=blocked_reason or "Bulk limited by existing clearance/support.", strength=detail["growth_strength"]))
            for name, p in grown:
                if overhead_mode:
                    start = sum(len(g) for g in outputs[name])
                    item.setdefault("geometry_ranges", {})[name] = dict(start_vertex=start, vertex_count=len(p))
                outputs[name].append(p-translation)
            reservations[key] = foot
            item.update(footprint=list(map(list, foot.exterior.coords)),
                        bounds=dict(minimum=lo.tolist(), maximum=hi.tolist()), kit_version=revision)
            if overhead_mode:
                wood = next(p for n, p in grown if n in TREE_WOOD)
                ground_foot = ground_envelope(wood, item["position"][1])
                item["ground_footprint"] = list(map(list, ground_foot.exterior.coords))
                leaf = np.concatenate([p for n, p in grown if n not in TREE_WOOD])
                canopy_foot = MultiPoint(leaf[:, [0, 2]]).convex_hull.buffer(.06)
                if not owned_ranges or resize_crowns or anatomy_trees or street_height:
                    item.update(canopy_footprint=list(map(list, canopy_foot.exterior.coords)),
                                canopy_min_y_m=float(leaf[:, 1].min()),
                                canopy_overlap_policy=overhead.canopy_overlap_policy)
                overhead.ground_reservations[key] = ground_foot
            results.append(dict(identity=key, position=item["position"], street=street,
                                support_surface="authored_soil" if street else "inherited_ground", **detail))
        for node, offset in meshes:
            p = np.concatenate(outputs[node["name"]])
            ids = np.arange(len(p))
            smooth = node["name"] not in ("Riverfront_rock", "Riverfront_rock_light", "Riverfront_earth")
            set_mesh(gltf, node["name"], p-offset, normals(p, ids, smooth), ids)
            if tree_mode and "leaf" in node["name"]:
                material = gltf["meshes"][node["mesh"]]["primitives"][0]["material"]
                gltf["materials"][material]["doubleSided"] = True
        changes[scene] = gltf
    if not results and not street_height:
        raise ValueError("No eligible natural props")
    if street_height:
        changed_rows = {row["identity"]: row for row in results}
        results = [dict(copy.deepcopy(row), street_height_capped=False) if key not in changed_rows
                   else changed_rows[key] for key, row in sorted(previous_rows.items())]
        source_heights = {r["identity"]: r["bounds"]["maximum"][1]-r["position"][1]
                          for r in old_report["trees"]}
        for row in results:
            row.setdefault("street_height_capped", False)
            row.setdefault("maximum_street_height_m", maximum_street_height)
            row.setdefault("height_before_m", source_heights[row["identity"]])
            row.setdefault("height_after_m", source_heights[row["identity"]])
    triangles = sum(g["accessors"][p["indices"]]["count"]//3 for g in changes.values()
        for n in g["nodes"] if n.get("name") in BUDGET_ROLES or
        n.get("name", "").startswith(("Scenery_leaf", "Vegetation_leaf"))
        for p in g["meshes"][n["mesh"]]["primitives"])
    if tree_mode:
        # The pass is tree-only, but its budget includes preserved bank props.
        for scene in set(old_report["scenes"].values())-set(changes):
            inherited, _ = load_scene(asset_path(city_path, scene))
            triangles += sum(inherited["accessors"][p["indices"]]["count"]//3
                for node in inherited["nodes"] if node.get("name") in BUDGET_ROLES
                or node.get("name", "").startswith(("Scenery_leaf", "Vegetation_leaf"))
                for p in inherited["meshes"][node["mesh"]]["primitives"])
    if triangles > (settings["triangle_budget"] if overhead_mode else cfg["triangle_budget"]):
        raise ValueError("Bulk/roots triangle budget exceeded")
    output.mkdir(parents=True)
    result = copy.deepcopy(city)
    for relative in city["files"]:
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    paths = {}
    for old, gltf in changes.items():
        relative = folder+"/"+hashlib.sha256(old.encode()).hexdigest()[:20]+".gltf"
        write_json(output/relative, gltf)
        result["files"][relative] = digest(output/relative)
        paths[old] = relative
    for entry in result["visual_layers"]:
        changed = entry["scene"] in paths
        entry["scene"] = paths.get(entry["scene"], entry["scene"])
        if tree_mode and changed and entry.get("foliage_wind"):
            entry["leaf_sprays"] = True
    for key, value in report["scenes"].items():
        report["scenes"][key] = paths.get(value, value)
    report["visual_revision"] = revision
    report["natural_triangles"] = triangles
    report["street_height_report" if street_height else "anatomy_report" if anatomy_trees else "crown_resize_report" if resize_crowns else "tip_foliage_report" if tip_foliage else "structure_report" if structure_trees else "scale_report" if scale_trees else "canopy_report" if canopy else "bulk_report"] = folder+"/report.json"
    for field, rows in (("occupancy", report["trees"]), ("riverfront", report["clusters"])):
        if tree_mode and field == "riverfront":
            continue
        if not city.get(field):
            continue
        current = copy.deepcopy(read_json(asset_path(city_path, city[field])))
        for old in current["trees" if field == "occupancy" else "clusters"]:
            row = next((r for r in rows if r["identity"] == old.get("stable_id")), None)
            if row:
                old.update(footprint=row["footprint"], envelope=row["bounds"],
                           kit_version=row.get("kit_version", revision))
                if overhead_mode:
                    for name in ("ground_footprint", "canopy_footprint", "canopy_min_y_m", "geometry_ranges"):
                        old[name] = row[name]
        relative = f"{folder}/{field}.json"
        write_json(output/relative, current)
        result[field] = relative
        result["files"][relative] = digest(output/relative)
    current_scenery = copy.deepcopy(scenery)
    current_scenery["trees"] = read_json(output/result["occupancy"])["trees"]
    current_scenery["planting_report"] = folder+"/planting.json"
    write_json(output/folder/"scenery.json", current_scenery)
    result["scenery"] = folder+"/scenery.json"
    result["files"][result["scenery"]] = digest(output/result["scenery"])
    write_json(output/folder/"planting.json", report)
    result["natural_planting"] = folder+"/planting.json"
    result["files"][result["natural_planting"]] = digest(output/result["natural_planting"])
    rebase_scene_paths(output, city, result, folder+"/inherited_finish.json")
    bulk_report = dict(schema_version=1, kind="NATURAL_STREET_HEIGHT_CAP" if street_height else "NATURAL_TAPERED_TREE_ANATOMY" if anatomy_trees else "NATURAL_CROWN_DIMENSIONS" if resize_crowns else "NATURAL_BRANCH_TIP_FOLIAGE" if tip_foliage else "NATURAL_BRANCHING_ROOTS_AND_LEADERS" if structure_trees else "NATURAL_DOUBLE_CROWNS" if scale_trees else "NATURAL_LEAF_SPRAY_CROWNS" if canopy else "NATURAL_BULK_AND_ROOTS",
        revision=revision,
        source_manifest_sha256=digest(city_path), profile=settings, objects=results,
        review=review, natural_triangles=triangles, anchors_changed=False,
        collision_changed=False, terrain_changed=False, scenes=paths)
    write_json(output/folder/"report.json", bulk_report)
    result[folder] = folder+"/report.json"
    result["files"][result[folder]] = digest(output/result[folder])
    write_json(output/"city.json", result)
    coverage = audit(output/"city.json")
    if canopy:
        from tools.surface_policy import signature
        migrated = set()
        for row in coverage["assignments"]:
            if row["scene"] in paths.values() and row["mesh"] in TREE_WOOD:
                row["selection"] = dict(material=settings["bark_material"], strength=.85)
                row["definition_sha256"] = signature(row["selection"])
                row["basis"] = "explicit_natural_canopy_bark_refinement"
                migrated.add((row["scope"], row["scene"], row["mesh"], row["surface"]))
        for row in coverage["coverage"]:
            if (row["scope"], row["scene"], row["mesh"], row["surface"]) in migrated:
                row.update(status="explicit_material_migration", texture=settings["bark_material"],
                           reason="Explicit tree-bark refinement; inherited source selection archived.")
        coverage["counts"] = {status: sum(r["status"] == status for r in coverage["coverage"])
                              for status in sorted({r["status"] for r in coverage["coverage"]})}
    write_json(output/folder/"coverage.json", coverage)
    result["scenery_finish"] = folder+"/coverage.json"
    result["files"][result["scenery_finish"]] = digest(output/result["scenery_finish"])
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return bulk_report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.city, args.output)
    print(f"Stockier visuals: {len(report['objects'])} props / "
          f"{sum(len(o['roots']) for o in report['objects'])} roots / {len(report['review'])} constraints")

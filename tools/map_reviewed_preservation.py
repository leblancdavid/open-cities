"""Narrow static reviewed-asset preservation for generator-owned DEM expansion."""
import re

import numpy as np
from shapely.geometry import Polygon, box, shape
from shapely.strtree import STRtree

from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_finish import park_tree_reservation
from tools.city_package import asset_path
from tools.embedded_geometry import EmbeddedGeometry
from tools.map_generator import signature, transfer_profile
from tools.map_native_resources import inspect_package
from tools.reconstruct import ROOT, read_json

CAPABILITY = "static_reviewed_blockout_expansion_v1"
COMMON_KEYS = {"id", "scene", "translation", "attribution", "kind", "note", "reviewed",
               "anchor_id", "kit", "kit_version", "profile"}
OVERRIDE_KEYS = COMMON_KEYS | {"building_id", "original_visual_names", "surface_materials", "inspection_camera", "inferred"}


def policy():
    value = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if value["status"] != "available_with_review_limits" or value["automatic_selection"] is not False:
        raise ValueError("Static reviewed preservation requires its review-limited capability.")
    return value


def budget_blockers(parent, city):
    """Expose size gates during planning, including historical bytes and repeated instances."""
    from tools.map_native_resources import MAX_JSON_BYTES, MAX_PACKAGE_BYTES, MAX_RESOURCE_BYTES

    limits = policy()
    issues = []
    sizes = {key: asset_path(parent, key).stat().st_size for key in city["files"]}
    oversized = {key: size for key, size in sizes.items() if size > MAX_RESOURCE_BYTES}
    total = sum(sizes.values())+parent.stat().st_size
    if oversized or total > MAX_PACKAGE_BYTES:
        issues.append(dict(code="native_resource_budget_exceeded", resources=oversized,
                           package_bytes=total, maximum_package_bytes=MAX_PACKAGE_BYTES,
                           maximum_resource_bytes=MAX_RESOURCE_BYTES,
                           reason="Inherited resources exceed the native snapshot budget.",
                           required_action="Verify bounded import, snapshot and byte-exact transfer for the full archive."))
    counts, vertices = {}, 0
    for entry in city["visual_overrides"]+city.get("visual_layers", []):
        scene = entry["scene"]
        if scene not in counts:
            path = asset_path(parent, scene)
            if path.suffix != ".gltf":
                continue  # Other formats are assessed separately at migration.
            doc = EmbeddedGeometry(path).doc if sizes[scene] > MAX_JSON_BYTES else read_json(path)
            counts[scene] = sum(doc["accessors"][primitive["attributes"]["POSITION"]]["count"]
                                for node in doc["nodes"] if "mesh" in node
                                for primitive in doc["meshes"][node["mesh"]]["primitives"])
        vertices += counts[scene]
    if vertices > limits["maximum_vertices"]:
        issues.append(dict(code="reviewed_vertex_budget_exceeded", position_vertices=vertices,
                           maximum_vertices=limits["maximum_vertices"],
                           reason="Inherited glTF instances exceed the cumulative reviewed vertex budget.",
                           required_action="Verify bounded handling of larger batches without dropping inherited geometry."))
    return issues


def visual_bounds(path, limits):
    """Use shared geometry decoding, never mutate or regularize an inherited asset."""
    if path.suffix != ".gltf":
        raise ValueError("Reviewed migration supports bounded embedded .gltf scenes only; other resources require review.")
    packed = None
    if path.stat().st_size > limits["maximum_scene_bytes"]:
        packed = EmbeddedGeometry(path, limits["maximum_scene_bytes"])
        gltf = packed.doc
    else:
        gltf, buffers = load_scene(path)
    if (gltf.get("animations") or gltf.get("skins") or gltf.get("cameras") or
            gltf.get("scene", 0) != 0 or len(gltf.get("scenes", [])) != 1 or
            gltf["scenes"][0].get("nodes") != list(range(len(gltf.get("nodes", []))))):
        raise ValueError("Reviewed migration requires one static flat scene with all nodes explicitly active.")
    offsets = node_offsets(gltf)
    low, high, count, meshes = np.full(3, np.inf), np.full(3, -np.inf), 0, 0
    for i, node in enumerate(gltf["nodes"]):
        if set(node) - {"name", "mesh", "translation", "extras"} or "mesh" not in node:
            raise ValueError("Reviewed migration requires flat translation-only mesh nodes; controllers need review.")
        names = [node.get("name", ""), gltf["meshes"][node["mesh"]].get("name", "")]
        if any(re.search(r"-(?:col|colonly|convcol|convcolonly|navmesh|occluder)$", name, re.IGNORECASE)
               for name in names):
            raise ValueError("Reviewed mesh import hints must not introduce collision/navigation resources.")
        if offsets[i].shape != (3,) or not np.isfinite(offsets[i]).all():
            raise ValueError("Reviewed node translation must be finite.")
        meshes += 1
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            if primitive.get("mode", 4) != 4 or primitive.get("targets"):
                raise ValueError("Reviewed migration supports static triangle primitives only.")
            spec = gltf["accessors"][primitive["attributes"]["POSITION"]]
            if (spec.get("componentType") != 5126 or spec.get("type") != "VEC3" or
                    type(spec.get("count")) is not int or spec["count"] <= 0):
                raise ValueError("Reviewed migration requires finite float32 POSITION accessors.")
            count += spec["count"]
            if count > limits["maximum_vertices"]:
                raise ValueError("Reviewed geometry exceeds its vertex budget.")
            if packed:
                index = gltf["bufferViews"][spec["bufferView"]]["buffer"]
                buffers = [None]*len(gltf["buffers"])
                buffers[index] = packed.buffer(index)
            positions = accessor(gltf, buffers, primitive["attributes"]["POSITION"]) + offsets[i]
            if not np.isfinite(positions).all():
                raise ValueError("Reviewed geometry has non-finite positions.")
            low, high = np.minimum(low, positions.min(axis=0)), np.maximum(high, positions.max(axis=0))
    if not meshes or not np.isfinite(low).all():
        raise ValueError("Reviewed asset has no supported visible geometry.")
    return low, high, count, meshes


def inventory(parent, city, data):
    """Conservative whole-object reservations keyed by descriptors, not enumeration."""
    limits = policy()
    inspect_package(parent)  # Data-only dependency/extension policy, before import.
    transfer_profile(parent)  # Includes archived resources; native support is broader than handoff.
    entries = [("override", e) for e in city["visual_overrides"]]
    entries += [("layer", e) for e in city.get("visual_layers", [])]
    from tools.map_finish_preservation import inventory as finish_inventory
    contracts = finish_inventory(parent, city, data)
    paving = (contracts or {}).get("rendering_repairs", {}).get("paving_uv", {})
    occupancy = (contracts or {}).get("occupancy", {})
    vegetation = {row["scene"]: row for row in (contracts or {}).get("vegetation", {}).get("bindings", [])}
    rack_envelopes = {row["scene"]: Polygon(row["envelope"]) for row in
                      (contracts or {}).get("furniture_extension", {}).get("bindings", [])}
    signal_axes = {row["scene"]: row["native"]["axis"] for row in
                   (contracts or {}).get("intersections", {}).get("bindings", []) if row["native"]["axis"] >= 0}
    override_keys = OVERRIDE_KEYS | ({"glazing_materials"} if contracts and "glazing" in contracts else set())
    if len(entries) > limits["maximum_instances"]:
        raise ValueError("Reviewed instance budget exceeded; inherited content cannot be dropped.")
    center, size = data["ground"]["center"], data["ground"]["size"]
    ground = box(center[0]-size[0]/2, center[2]-size[2]/2, center[0]+size[0]/2, center[2]+size[2]/2)
    source_scene = read_json(asset_path(parent, city["scene"]))
    source_names = {node.get("name") for node in source_scene["nodes"] if "mesh" in node}
    buildings = {row["id"] for row in data["buildings"]}
    assets, records, vertices, identities = {}, [], 0, set()
    for scope, entry in entries:
        unrecognized = set(entry) - (override_keys if scope == "override" else COMMON_KEYS)
        path_marker = (scope == "layer" and entry.get("kind") == "terrain_sidewalk_support"
                       and entry.get("road_fixture_support") is False and city.get("terrain_sidewalks"))
        signal = scope == "layer" and entry.get("signal_axis") == signal_axes.get(entry["scene"], -1)
        tree = vegetation.get(entry["scene"]) if scope == "layer" else None
        allowed_extension = ((unrecognized == {"road_fixture_support"} and path_marker) or
                             (unrecognized == {"signal_axis"} and signal) or
                             (tree and entry == tree["descriptor"]))
        if unrecognized and not allowed_extension:
            raise ValueError("Unsupported reviewed descriptor/controller contract requires a dedicated migration adapter: "+
                             entry["scene"])
        if scope == "override" and entry["scene"] != paving.get("scene"):
            feature = entry.get("building_id")
            if feature not in buildings:
                raise ValueError("Reviewed override needs an explicit inherited building_id association.")
            safe = re.escape(re.sub(r"[^A-Za-z0-9_]", "_", feature))
            pattern = re.compile(r"(?:expansion_[0-9a-f]{16}_)?(?:" + safe +
                                 r"_inferred_.+|foundation_" + safe + r"_.+)$")
            if any(name not in source_names or not pattern.fullmatch(name) for name in entry["original_visual_names"]):
                raise ValueError("Reviewed override targets unsupported/missing source meshes, not its associated building.")
        scene = entry["scene"]
        if scene not in assets:
            if scope == "layer" and scene == occupancy.get("scene"):
                assets[scene] = (np.asarray(occupancy["bounds_min"]), np.asarray(occupancy["bounds_max"]),
                                 occupancy["vertex_count"], len(occupancy["bindings"][0]["surfaces"]))
            else:
                assets[scene] = visual_bounds(asset_path(parent, scene), limits)
        low, high, count, meshes = assets[scene]
        vertices += count
        if vertices > limits["maximum_vertices"]:
            raise ValueError("Reviewed instance geometry exceeds its cumulative vertex budget.")
        translation = np.asarray(entry.get("translation", [0, 0, 0]), dtype=float)
        low, high = low + translation, high + translation
        margin = limits["footprint_margin_m"]
        footprint = box(low[0]-margin, low[2]-margin, high[0]+margin, high[2]+margin)
        if scope == "layer" and scene in rack_envelopes:
            footprint = footprint.union(rack_envelopes[scene].buffer(margin, join_style="mitre"))
        if tree:
            footprint = footprint.union(box(*tree["envelope"]).buffer(margin, join_style="mitre"))
        if not ground.covers(footprint):
            raise ValueError("Reviewed whole-object envelope extends beyond inherited ground/support; review required: "+scene)
        key = scope + "/" + signature(dict(scene=scene, translation=translation.tolist(),
                                           association=entry.get("building_id", entry.get("anchor_id"))))[:20]
        if key in identities:
            raise ValueError("Ambiguous duplicate reviewed instance identity requires review.")
        identities.add(key)
        records.append(dict(id=key, scope=scope, scene=scene, scene_sha256=city["files"][scene],
                            descriptor_sha256=signature(entry), bounds_min=low.tolist(), bounds_max=high.tolist(),
                            footprint=[list(point) for point in footprint.exterior.coords], mesh_count=meshes,
                            material_annotations_sha256=signature(entry.get("surface_materials", {})),
                            support="unchanged inherited support; no relocation or ground inference",
                            collision="source map collision retained; visual asset adds none"))
    result = dict(capability=CAPABILITY, instances=sorted(records, key=lambda r: r["id"]),
                  vertices=vertices, reviewed_descriptors_sha256=signature(
                      dict(visual_overrides=city["visual_overrides"], visual_layers=city.get("visual_layers", []))),
                  collision_changed=False, placements_changed=False)
    if contracts:
        result["finish_contracts"] = contracts
    return result


def check_additions(record, road_faces, buildings, clearance):
    """Reserve reviewed envelopes even in the old acquisition buffer."""
    paving = record.get("finish_contracts", {}).get("rendering_repairs", {}).get("paving_uv", {})
    if paving:
        from tools.map_paving_preservation import check_additions as check_streets
        check_streets(paving, road_faces, buildings, clearance)
    obstacles = [Polygon([(p[0], p[2]) for p in face]) for face in road_faces]
    obstacles += [Polygon([(p[0], p[2]) for p in row["footprint"]]) for row in buildings]
    tree = STRtree(obstacles)
    for crossing in record.get("finish_contracts", {}).get("intersections", {}).get("crossings", []):
        if len(tree.query(shape(crossing).buffer(clearance), predicate="intersects")):
            raise ValueError("New geometry conflicts with an inherited intersection crossing.")
    for route in record.get("finish_contracts", {}).get("pedestrian", {}).get("bindings", []):
        if len(tree.query(shape(route["area"]).buffer(clearance), predicate="intersects")):
            raise ValueError("New geometry conflicts with an inherited pedestrian approach.")
    riverfront = record.get("finish_contracts", {}).get("riverfront")
    if riverfront:
        for area in [riverfront["meadow"], *riverfront["routes"], *(item["footprint"] for item in riverfront["bindings"])]:
            if len(tree.query(shape(area).buffer(clearance), predicate="intersects")):
                raise ValueError("New geometry conflicts with inherited riverfront landscaping or paving.")
    for area in record.get("finish_contracts", {}).get("street_life", {}).get("details", []):
        if len(tree.query(shape(area).buffer(clearance), predicate="intersects")):
            raise ValueError("New geometry conflicts with an inherited street-life treatment.")
    occupancy = record.get("finish_contracts", {}).get("occupancy", {})
    for vehicle in occupancy.get("vehicles", []):
        if len(tree.query(shape(vehicle["stall"]).buffer(clearance), predicate="intersects")):
            raise ValueError("New geometry conflicts with an inherited occupied parking stall.")
    for selection in record.get("finish_contracts", {}).get("scenery", {}).get("selections", []):
        if len(tree.query(shape(selection["area"]).buffer(clearance), predicate="intersects")):
            raise ValueError("New geometry conflicts with an inherited reviewed scenery selection.")
    for row in record.get("finish_contracts", {}).get("natural_planting", {}).get("trees", []):
        if len(tree.query(park_tree_reservation(row).buffer(clearance), predicate="intersects")):
            raise ValueError("New geometry conflicts with an inherited park tree: "+row["identity"])
    for entry in record["instances"]:
        if entry["scene"] in (paving.get("scene"), occupancy.get("scene")):
            continue
        reserved = Polygon(entry["footprint"]).buffer(clearance)
        if len(tree.query(reserved, predicate="intersects")):
            raise ValueError("New geometry conflicts with a protected reviewed envelope: "+
                             entry["id"]+" ("+entry["scene"]+")")

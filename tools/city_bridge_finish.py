"""Add inset metal coping to existing exported bridge rails."""
from collections import defaultdict
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import Polygon, mapping
from shapely.ops import unary_union

from tools.city_coverage import publish
from tools.city_design import supported_paving_faces
from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_finish import gltf_triangles
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import gltf_document, read_json, write_json
from tools.scenery_materials import audit


RAIL_NODE = "inferred_bridge_rails"
COPING_NODE = "Bridge_coping"
MAX_NEW_BRIDGES = 8
MAX_RAILS_PER_BRIDGE = 512
MAX_TRIANGLES = 5000


class BridgeReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped, deferred):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped
        self.deferred = deferred


def review_views(report):
    from shapely.geometry import shape

    views = []
    for index, row in enumerate(report["placements"][report.get("retained_bridges", 0):]):
        low, high = np.array(row["bounds_min"]), np.array(row["bounds_max"])
        aim = (low+high)*.5
        outline = shape(row["geometry"]).minimum_rotated_rectangle
        edges = np.diff(np.asarray(outline.exterior.coords), axis=0)
        dx, dz = max(edges, key=np.linalg.norm)
        length = np.hypot(dx, dz)
        axis = np.array([dx, 0, dz])/length
        # Keep thin coping visible even on long bridges.
        span = min(24, max(12, length))
        side = np.array([axis[2], 0, -axis[0]])
        position = aim+side*span*.75+axis*.28+np.array([0, max(8, span*.25), 0])
        views.append(dict(name=f"bridge_{index:02}", target=aim.tolist(), position=position.tolist(), fov=61))
    return views


def retained_coping(city_path, city):
    prior = city.get("bridge_finish")
    if not prior:
        return [], 0
    report = read_json(asset_path(city_path, prior))
    if report.get("schema_version") != 1 or report.get("kind") != "BRIDGE_RAIL_COPING":
        raise ValueError("Existing bridge finish needs a compatible placement report.")
    placements = report["placements"]
    layers = {layer["scene"] for layer in city.get("visual_layers", [])}
    identities = {row["source_feature_id"] for row in placements}
    scenes = {row.get("scene") for row in placements}
    if (len(identities) != len(placements) or len(scenes) != len(placements) or not scenes <= layers
            or any(row.get("kit") != "bridge_rail" or row.get("kit_version") != 1 for row in placements)):
        raise ValueError("Existing bridge finish does not match the shared kit or layer inventory.")
    triangles = [len(gltf_triangles(asset_path(city_path, scene), COPING_NODE)) for scene in sorted(scenes)]
    if not all(triangles) or report.get("triangles", sum(triangles)) != sum(triangles):
        raise ValueError("Existing bridge finish does not match the recorded coping geometry.")
    return placements, sum(triangles)


def rail_surface(city_path, city):
    if any(RAIL_NODE in entry["original_visual_names"] for entry in city["visual_overrides"]):
        raise ValueError("Reviewed bridge rail visuals must be retained.")
    scene, buffers = load_scene(asset_path(city_path, city["scene"]))
    offsets = node_offsets(scene)
    faces = []
    for index, node in enumerate(scene["nodes"]):
        if node.get("name") != RAIL_NODE or "mesh" not in node:
            continue
        for primitive in scene["meshes"][node["mesh"]]["primitives"]:
            if primitive.get("mode", 4) != 4:
                raise ValueError("Bridge cap requires a triangulated rail mesh.")
            points = accessor(scene, buffers, primitive["attributes"]["POSITION"])+offsets[index]
            ids = accessor(scene, buffers, primitive["indices"]).ravel()
            # The exported rail mesh also has vertical sides. Their X/Z projections are degenerate.
            faces.extend(points[ids].reshape(-1, 3, 3))
    if not faces:
        raise ValueError("No shared exported bridge rail mesh to finish.")
    return TriangleSurface(faces)


def coping(rail, surface):
    vertices = np.asarray(rail["vertices"], dtype=float)
    if (vertices.shape != (8, 3) or not np.isfinite(vertices).all()
            or not np.allclose(vertices[:4, [0, 2]], vertices[4:, [0, 2]], atol=.001, rtol=0)
            or not np.all((vertices[4:, 1]-vertices[:4, 1] >= .4) & (vertices[4:, 1]-vertices[:4, 1] <= 1.6))):
        raise ValueError("Unsupported inherited rail prism.")
    top = vertices[4:]
    outline = Polygon(top[:, [0, 2]])
    if not outline.is_valid:
        raise ValueError("Invalid inherited rail top.")
    inset = outline.buffer(-.035, join_style="mitre")
    if inset.geom_type != "Polygon" or inset.area < .035:
        raise ValueError("Rail top has no usable inset.")
    support = surface.qualify(inset, dict(maximum_slope=.22, maximum_relief_m=1,
        maximum_overlap_delta_m=.005, maximum_intersecting_triangles=24))
    if (support["elevation_m"] < top[:, 1].min()-.01 or
            support["maximum_elevation_m"] > top[:, 1].max()+.01):
        raise ValueError("Exported rail elevation does not match the inherited rail record.")
    parts = supported_paving_faces(surface, inset, .018, "sidewalk", [.25, .28, .30])
    return parts, inset, support["support_sha256"]


def coping_geometry(identity, group, surface):
    """Qualify the whole bridge before emitting or verifying any one segment."""
    results = [coping(rail, surface) for rail in sorted(group, key=lambda rail: rail["vertices"])]
    parts = [face for faces, _, _ in results for face in faces]
    if not parts:
        raise ValueError("No coping faces on the qualified rail inset.")
    points = np.asarray([p for _, face, _, _ in parts for p in face])
    region = unary_union([area for _, area, _ in results])
    return dict(source_feature_id=identity, anchor_id=identity+"/rail-coping",
                kit="bridge_rail", kit_version=1, basis="inferred_finish_on_inherited_rail_geometry",
                segments=len(results), geometry=mapping(region), bounds_min=points.min(axis=0).tolist(),
                bounds_max=points.max(axis=0).tolist(), support_sha256=[support for _, _, support in results]), parts


def coping_document(record, parts):
    origin = np.array(record["bounds_min"])
    local = [(name, (np.asarray(face)-origin).tolist(), color, inferred) for name, face, color, inferred in parts]
    return gltf_document(local, batch_prefixes={"sidewalk_": COPING_NODE})


def build(city_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate bridge finish output.")
    retained, used = retained_coping(city_path, city)
    data = read_json(asset_path(city_path, city["map"]))
    retained_ids = {row["source_feature_id"] for row in retained}
    grouped = defaultdict(list)
    for rail in data.get("bridge_rails", []):
        if rail["source_feature_id"] not in retained_ids:
            grouped[rail["source_feature_id"]].append(rail)
    bridge_ids = {road.get("source_feature_id") or road["id"] for road in data["roads"] if road.get("is_bridge")}
    missing = sorted(bridge_ids-retained_ids-grouped.keys())
    skipped = [dict(source_feature_id=identity, reason="No inherited rail records.") for identity in missing]
    counts = dict(candidate_count=len(grouped)+len(missing), retained_bridges=len(retained), added_bridges=0,
                  deferred_count=0)
    if not counts["candidate_count"]:
        raise BridgeReviewRequired("No remaining inherited bridge rails.", counts, [], [])
    if not grouped:
        raise BridgeReviewRequired("No supported existing bridges.", counts, skipped, [])
    try:
        surface = rail_surface(city_path, city)
    except ValueError as error:
        skipped.extend(dict(source_feature_id=identity, reason=str(error)) for identity in sorted(grouped))
        raise BridgeReviewRequired("Bridge rail visuals require review.", counts, skipped, []) from error
    placements, geometry, deferred = [], [], []
    for identity, group in sorted(grouped.items()):
        if len(group) > MAX_RAILS_PER_BRIDGE:
            skipped.append(dict(source_feature_id=identity, reason="Rail inventory exceeds the supported per-bridge size."))
            continue
        if len(placements) >= MAX_NEW_BRIDGES:
            deferred.append(dict(source_feature_id=identity, reason="Per-pass bridge budget reached; rerun on this candidate."))
            continue
        if used >= MAX_TRIANGLES:
            deferred.append(dict(source_feature_id=identity, reason="Cumulative triangle budget reached; review package capacity."))
            continue
        # Preserve a coherent coping style: leave the whole bridge unmodified if a rail is irregular.
        try:
            placement, parts = coping_geometry(identity, group, surface)
        except ValueError as error:
            skipped.append(dict(source_feature_id=identity, reason=str(error)))
            continue
        if used+len(parts) > MAX_TRIANGLES:
            deferred.append(dict(source_feature_id=identity, reason="Cumulative triangle budget reached; review package capacity."))
            continue
        used += len(parts)
        placements.append(placement)
        geometry.append(parts)
    counts.update(added_bridges=len(placements), deferred_count=len(deferred))
    if not placements:
        raise BridgeReviewRequired("No supported existing bridges.", counts, skipped, deferred)
    source_hash = digest(city_path)
    prefix = "bridge_finish/"+source_hash[:16]
    inherited = set(city["files"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".bridge-coping-", dir=output.parent) as directory:
        staged = Path(directory) / "city"
        manifest = copy_package(city_path, staged)
        folder = staged / prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged / credit).write_text("Original inferred metal coping finish fitted to the inherited rails. "
            "No surveyed details or structural/collision changes.\n", encoding="utf-8")
        for index, (record, parts) in enumerate(zip(placements, geometry)):
            scene = f"{prefix}/bridge_{index}.gltf"
            write_json(staged / scene, coping_document(record, parts))
            record["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=record["bounds_min"]))
        summary = dict(schema_version=1, kind="BRIDGE_RAIL_COPING", source_city_sha256=source_hash,
                       previous_report=city.get("bridge_finish"), placements=retained+placements,
                       skipped=skipped, deferred=deferred, triangles=used, collision_changed=False, **counts)
        write_json(folder / "report.json", summary)
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(bridge_finish=prefix+"/report.json", redistribution_approved=False)
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged / finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged / finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return summary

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
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_materials import audit


RAIL_NODE = "inferred_bridge_rails"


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


def build(city_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate bridge finish output.")
    if city.get("bridge_finish"):
        raise ValueError("Existing bridge finish requires continuation review.")
    data = read_json(asset_path(city_path, city["map"]))
    rails = data.get("bridge_rails", [])
    if not 1 <= len(rails) <= 512:
        raise ValueError("Bridge finish requires one to 512 inherited rail segments.")
    surface = rail_surface(city_path, city)
    grouped = defaultdict(list)
    for rail in rails:
        grouped[rail["source_feature_id"]].append(rail)
    if len(grouped) > 8:
        raise ValueError("Review at most eight bridge structures per pass.")
    placements, geometry, skipped = [], [], []
    for identity, group in sorted(grouped.items()):
        # Preserve a coherent coping style: leave the whole bridge unmodified if a rail is irregular.
        try:
            results = [coping(rail, surface) for rail in group]
        except ValueError as error:
            skipped.append(dict(source_feature_id=identity, reason=str(error)))
            continue
        parts = [face for faces, _, _ in results for face in faces]
        points = np.asarray([p for _, face, _, _ in parts for p in face])
        low, high = points.min(axis=0), points.max(axis=0)
        region = unary_union([area for _, area, _ in results])
        placements.append(dict(source_feature_id=identity, anchor_id=identity+"/rail-coping",
            kit="bridge_rail", kit_version=1, basis="inferred_finish_on_inherited_rail_geometry",
            segments=len(results), geometry=mapping(region), bounds_min=low.tolist(), bounds_max=high.tolist(),
            support_sha256=[support for _, _, support in results]))
        geometry.append(parts)
    if not placements:
        raise ValueError("No supported existing bridges: "+str(skipped))
    if sum(map(len, geometry)) > 5000:
        raise ValueError("Bridge coping exceeds its triangle budget.")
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
            origin = np.array(record["bounds_min"])
            local = [(name, (np.asarray(face)-origin).tolist(), color, inferred)
                     for name, face, color, inferred in parts]
            export_gltf(local, staged / scene, batch_prefixes={"sidewalk_": "Bridge_coping"})
            record["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=origin.tolist()))
        summary = dict(schema_version=1, kind="BRIDGE_RAIL_COPING", source_city_sha256=source_hash,
                       placements=placements, skipped=skipped, collision_changed=False)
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

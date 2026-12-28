"""Verify one complete batch of shared coping against the active bridge rails."""
from collections import defaultdict
import re

import numpy as np
from shapely.geometry import LineString, shape
from shapely.ops import transform

from tools import city_bridge_finish as kit
from tools.city_scenery import projection
from tools.map_expansion import features, source_evidence, source_paths
from tools.map_generator import signature
from tools.map_ground_finish_archive import historical_targets
from tools.map_rendering_preservation import hashed_asset, indexed_scene
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json
from tools.river_layout import rail_outline, strip_offsets
from tools.scenery_materials import check_textured_target, policy, validate_report
from tools.surface_policy import signature as material_signature

FIELD = "bridge_finish"
CAPABILITY = "inherited_bridge_rail_finish_v1"


def rail_support(parent, city, limits):
    if any(kit.RAIL_NODE in entry["original_visual_names"] for entry in city["visual_overrides"]):
        raise ValueError("The original bridge rail batch is hidden.")
    base = indexed_scene(parent, city, city["scene"], limits)
    index, = [i for i, node in enumerate(base.doc["nodes"]) if node["name"] == kit.RAIL_NODE]
    primitive, = base.doc["meshes"][index]["primitives"]
    if (base.doc["materials"][primitive["material"]]["name"] != kit.RAIL_NODE or
            base.doc["accessors"][primitive["indices"]]["count"] > 3*limits["maximum_rail_faces"]):
        raise ValueError("Unsupported bridge rail material or rail geometry budget.")
    return TriangleSurface(base.mesh(index).reshape(-1, 3, 3))


def check_rails(data, feature, road, group):
    """Both rail strips must belong to the same mapped bridge, including every segment."""
    points = np.asarray(road["centerline"], dtype=float)[:, ::2]
    tags = feature["properties"]
    if str(tags.get("oneway")) == "-1":
        tags = dict(tags, oneway="yes", source_oneway="-1")
    mapped = transform(projection(data["georeference"]["origin_lon_lat"]), shape(feature["geometry"]))
    if (tags.get("bridge") != "yes" or tags.get("highway") not in data["config"]["drivable_highways"] or
            source_evidence(dict(feature, properties=tags)) != source_evidence(dict(feature, properties=road["properties"])) or
            mapped.geom_type not in ("LineString", "MultiLineString") or
            len(group) != 2*(len(points)-1) or not np.isfinite(points).all() or
            LineString(points).hausdorff_distance(mapped) > 1e-6):
        raise ValueError("Missing mapped bridge or incomplete rail strips: "+road["id"])
    river = data["config"]["river"]
    normals, offsets = strip_offsets(points, road["width_m"])
    expected = sorted(np.asarray(rail_outline(points, normals, offsets, i, side, river["rail_width_m"])).tolist()
                      for i in range(len(points)-1) for side in (-1, 1))
    actual = np.asarray([rail["vertices"] for rail in group], dtype=float)
    if (actual.shape != (len(group), 8, 3) or sorted(actual[:, :4, ::2].tolist()) != expected or
            not np.array_equal(actual[:, :4, ::2], actual[:, 4:, ::2]) or
            not np.allclose(actual[:, 4:, 1]-actual[:, :4, 1], river["rail_height_m"], rtol=0, atol=1e-8)):
        raise ValueError("Bridge rail records do not match their deck: "+road["id"])


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Bridge coping preservation needs its review-limited capability.")

    def document(path):
        value = read_json(hashed_asset(parent, city, path, limits["maximum_json_bytes"]))
        if not isinstance(value, dict):
            raise ValueError("Bridge coping requires a JSON object: "+path)
        return value

    path = city[FIELD]
    report = document(path)
    origin = report.get("source_city_sha256")
    if not isinstance(origin, str) or not re.fullmatch(r"[0-9a-f]{64}", origin):
        raise ValueError("Bridge coping lost its original report identity.")
    prefix = "bridge_finish/"+origin[:16]
    roads = [row for row in data["roads"] if row.get("is_bridge")]
    bridges = {row["source_feature_id"]: row for row in roads}
    count = len(roads)
    groups = defaultdict(list)
    for rail in data["bridge_rails"]:
        groups[rail["source_feature_id"]].append(rail)
    if (path != prefix+"/report.json" or not data.get("water") or
            not 1 <= count <= kit.MAX_NEW_BRIDGES or len(groups) != count or set(groups) != set(bridges) or
            any(len(group) > kit.MAX_RAILS_PER_BRIDGE for group in groups.values()) or
            not isinstance(report.get("placements"), list) or len(report["placements"]) != count or
            type(report.get("triangles")) is not int or not 1 <= report["triangles"] <= kit.MAX_TRIANGLES):
        raise ValueError("Require one complete, bounded bridge coping batch with a unique source per bridge.")

    credit = prefix+"/ATTRIBUTION.md"
    audit_path = prefix+"/scenery_finish.json"
    hashed_asset(parent, city, credit, limits["maximum_json_bytes"])
    archived = document(audit_path)
    historical_targets(archived, city)
    active = validate_report(document(city["scenery_finish"]), city)
    source = features(document(source_paths(city)[0]))
    layers = [row for row in city.get("visual_layers", []) if row["scene"].startswith("bridge_finish/")]
    scenes = {f"{prefix}/bridge_{i}.gltf" for i in range(count)}
    if (len(layers) != count or {r["scene"] for r in layers} != scenes or
            any({r["scene"] for r in audit["assignments"] if r["mesh"] == kit.COPING_NODE} != scenes
                for audit in (archived, active))):
        raise ValueError("Bridge coping layer count changed.")
    surface = rail_support(parent, city, limits)
    materials = policy()
    selection = dict(material=materials["roles"][kit.COPING_NODE], strength=materials["strength"])
    material_hash = material_signature(selection)
    bindings, placements, triangles = [], [], 0
    for index, (identity, group) in enumerate(sorted(groups.items())):
        feature = source.get(identity)
        if not feature:
            raise ValueError("Bridge coping lost its mapped bridge: "+identity)
        check_rails(data, feature, bridges[identity], group)
        row, parts = kit.coping_geometry(identity, group, surface)
        triangles += len(parts)
        if triangles > kit.MAX_TRIANGLES:
            raise ValueError("Inherited bridge coping exceeds the triangle budget.")
        scene = f"{prefix}/bridge_{index}.gltf"
        descriptor = dict(scene=scene, attribution=credit, translation=row["bounds_min"])
        if (layers.count(descriptor) != 1 or any(v["scene"] == scene for v in city["visual_overrides"]) or
                signature(document(scene)) != signature(kit.coping_document(row, parts))):
            raise ValueError("Inherited coping mesh or placement differs from its rail inset: "+identity)
        expected = dict(scope="layer", scene=scene, mesh=kit.COPING_NODE, surface=0, material_name=kit.COPING_NODE,
                        mode="detail", selection=selection, basis="shared_kit_role", definition_sha256=material_hash)
        for coverage, inherited in ((archived, False), (active, True)):
            if [r for r in coverage["assignments"] if r["scene"] == scene] != [expected]:
                raise ValueError("Bridge coping needs its original brushed metal assignment: "+identity)
            check_textured_target(coverage, expected, inherited=inherited)
        placements.append(dict(row, scene=scene))
        bindings.append(dict(scene=scene, source_feature_id=identity, source_evidence=source_evidence(feature),
                             scene_sha256=city["files"][scene], segments=len(group),
                             native=dict(triangles=len(parts), selection=selection)))
    expected = dict(schema_version=1, kind="BRIDGE_RAIL_COPING", source_city_sha256=origin, previous_report=None,
                    placements=placements, skipped=[], deferred=[], triangles=triangles, collision_changed=False,
                    candidate_count=count, retained_bridges=0, added_bridges=count, deferred_count=0)
    if signature(report) != signature(expected):
        raise ValueError("Bridge coping report differs from its complete exported rail support and placements.")
    views = [dict(view, name=FIELD+"_"+signature(row["anchor_id"])[:16])
             for row, view in zip(placements, kit.review_views(report))]
    return dict(capability=CAPABILITY, report=path, bindings=bindings, triangles=triangles, retained=count,
                evidence={key: city["files"][key] for key in (path, credit, audit_path)},
                material_sha256=material_hash, capture_views=views, geometry_generated=False,
                historical_verification_reused=False)

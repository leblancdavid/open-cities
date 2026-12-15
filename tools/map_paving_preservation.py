"""Preserve one installed surface-preserving street repair without recharting it."""
import json
import math
from pathlib import PurePosixPath
import re

import numpy as np
import shapely
from shapely.strtree import STRtree

from tools.city_elevation import accessor, load_scene, migrated_scene_name
from tools.city_package import validate_presentation
from tools.map_rendering_preservation import APPENDED, hashed_asset, owns_ground_finish_report
from tools.paving_uv import aligned_regions, region_coordinates, road_charts
from tools.reconstruct import ROOT, read_json

CAPABILITY = "inherited_surface_preserving_paving_v2"
ASPHALT_SOURCE = "paving_asphalt_source"
REPAIR_KIND = "SURFACE_PRESERVING_JUNCTION_PAVING_UVS_V2"
# The migrated glTF and collision arrays were rounded independently.
POSITION_TOLERANCE_M = .0002


def street_owner(city, target=None):
    entries = [entry for entry in city["visual_overrides"] if "mapped_roads" in entry["original_visual_names"]]
    if len(entries) != 1:
        raise ValueError("Paving needs one unambiguous mapped_roads override.")
    entry = entries[0]
    if (entry["original_visual_names"] != ["mapped_roads"] or "building_id" in entry or
            entry.get("translation", [0, 0, 0]) != [0, 0, 0] or (target and entry["scene"] != target)):
        raise ValueError("Paving needs the untranslated, active mapped_roads replacement.")
    return entry


def mesh(scene, name):
    nodes = [node for node in scene["nodes"] if node.get("name") == name and "mesh" in node]
    node, = nodes
    index = node["mesh"]
    primitive, = scene["meshes"][index]["primitives"]
    if set(node)-{"name", "mesh", "extras"} or primitive.get("mode", 4) != 4:
        raise ValueError("Paving repair needs an untransformed triangle mesh: "+name)
    return index, primitive


def attributes(scene, buffers, primitive):
    attr = {key: accessor(scene, buffers, slot) for key, slot in primitive["attributes"].items()}
    if not all(np.isfinite(values).all() for values in attr.values()):
        raise ValueError("Paving mesh contains non-finite attributes.")
    indices = (accessor(scene, buffers, primitive["indices"]).ravel() if "indices" in primitive
               else np.arange(len(attr["POSITION"])))
    return attr, indices.reshape(-1, 3)


def source_inputs(city, report, design, read):
    if "paving_inputs" in report:
        inputs = report["paving_inputs"]
        street, original, chart = (inputs[key] for key in ("scene", "map", "chart_map"))
        if (inputs["hashes"] != {path: city["files"][path] for path in (street, original, chart)} or
                chart != design.get("paving_chart_map", original)):
            raise ValueError("Paving producer input pins changed.")
        return street, original, chart, inputs["road_ids"]

    # The legacy ground finish did not pin its input scene. Terrain migration's
    # archived manifest identifies it through the same stable relocation rule.
    if not city.get("terrain_migration") or not design.get("paving_chart_map"):
        raise ValueError("Legacy paving needs a pinned input or a traceable migrated street and chart archive.")
    migration = city["terrain_migration"]
    folder = PurePosixPath(migration).parent
    baseline_name = (folder/"baseline_city.json").as_posix()
    baseline = read(baseline_name)
    entry = street_owner(baseline)
    if (read(migration).get("source_city_sha256") != city["files"][baseline_name] or
            baseline["files"][entry["scene"]] != city["files"][entry["scene"]]):
        raise ValueError("Legacy paving lost its terrain migration source binding.")
    return ((folder/migrated_scene_name(entry)).as_posix(), (folder/"map.json").as_posix(),
            design["paving_chart_map"], None)


def chart_roads(chart_map, original, design, road_ids):
    roads = {row["id"]: row for row in original["roads"]}
    chart_rows = [row for row in chart_map["roads"] if not row.get("is_bridge")]
    selected = [row["id"] for row in chart_rows]
    if len(set(selected)) != len(selected) or not selected:
        raise ValueError("Paving chart roads require distinct inherited identities.")
    if road_ids is not None:
        selected = road_ids
    mapped = set()
    horizontal = []
    for row in chart_rows:
        if row["id"] not in selected:
            continue
        identity = row.get("source_road_id", row["id"])
        source = roads[identity]
        centerline = source["centerline"]
        if "source_vertex_range" in row:
            start, end = row["source_vertex_range"]
            if not 0 <= start < end < len(centerline):
                raise ValueError("Paving chart vertex range is outside its inherited road.")
            centerline = centerline[start:end+1]
        if (source.get("is_bridge") or row["width_m"] != source["width_m"] or
                [p[::2] for p in row["centerline"]] != [p[::2] for p in centerline]):
            raise ValueError("Paving chart width or alignment lost its inherited road binding.")
        mapped.add(identity)
        horizontal.append(dict(row, centerline=[[x, .025, z] for x, _, z in centerline]))
    if (design.get("decorated_road_ids") and mapped != set(design["decorated_road_ids"])):
        raise ValueError("Paving chart owners differ from the archived street design.")
    return road_charts({"roads": horizontal}, selected), sorted(mapped)


def check_piecewise_surface(original, rebuilt, source_shapes):
    """Verify each new triangle stays on one archived source triangle plane."""
    tree = STRtree(source_shapes)
    new_ids, old_ids = tree.query(shapely.points(rebuilt[:, :, [0, 2]].mean(axis=1)),
                                 predicate="dwithin", distance=POSITION_TOLERANCE_M)
    old = original[old_ids]
    new = rebuilt[new_ids]
    origin = old[:, :1, [0, 2]]
    edges = old[:, 1:, :][:, :, [0, 2]]-origin
    weights = (new[:, :, [0, 2]]-origin) @ np.linalg.inv(edges)
    barycentric = np.concatenate((1-weights.sum(axis=2, keepdims=True), weights), axis=2)
    edge_lengths = np.linalg.norm(old[:, [1, 2, 0], :][:, :, [0, 2]]-old[:, [2, 0, 1], :][:, :, [0, 2]], axis=2)
    heights = barycentric @ old[:, :, 1:2]
    valid = ((barycentric*np.abs(np.linalg.det(edges))[:, None, None] >=
              -POSITION_TOLERANCE_M*edge_lengths[:, None, :]).all(axis=(1, 2)) &
             (np.abs(heights[:, :, 0]-new[:, :, 1]) <= POSITION_TOLERANCE_M).all(axis=1))
    if len(np.unique(new_ids[valid])) != len(rebuilt):
        raise ValueError("Repaired sidewalk no longer matches its piecewise source surface.")


def check_sidewalk(report, parent_report, original, repaired, charts, limits):
    before, old_buffers = original
    after, buffers = repaired
    index, source = mesh(before, "sidewalk")
    target_index, target = mesh(after, "sidewalk")
    old, old_indices = attributes(before, old_buffers, source)
    new, indices = attributes(after, buffers, target)
    if (index != target_index or target["material"] != source["material"] or
            set(target) != {"attributes", "indices", "material"} or
            len(indices) > limits["maximum_faces"] or len(old_indices) > limits["maximum_faces"] or
            set(new) != {"POSITION", "NORMAL", "TEXCOORD_0"} or
            len(new["POSITION"]) != indices.size or len(new["TEXCOORD_0"]) != indices.size or
            not np.array_equal(indices.ravel(), np.arange(indices.size)) or any(
                len(after[key])-len(before[key]) != count for key, count in zip(APPENDED, (4, 4, 1)))):
        raise ValueError("Unsupported repaired sidewalk primitive or triangle budget.")
    after["meshes"][index]["primitives"] = [source]
    for key in APPENDED:
        del after[key][len(before[key]):]
    if after != before:
        raise ValueError("Paving repair changed scene data outside the sidewalk primitive.")
    original_faces = old["POSITION"][old_indices].astype(float)
    shapes = shapely.polygons(original_faces[:, :, [0, 2]])
    horizontal = shapely.is_valid(shapes) & (shapely.area(shapes) >= 1e-10)
    degenerate = np.count_nonzero(~horizontal)
    horizontal_count = len(indices)-degenerate
    if (horizontal_count <= 0 or report["input_triangles"] != len(old_indices) or
            report["output_triangles"] != len(indices) or
            report["preserved_degenerate_or_vertical_source_triangles"] != degenerate):
        raise ValueError("Paving triangle counts differ from the archive.")
    if degenerate and any(not np.array_equal(new[key][horizontal_count*3:], old[key][old_indices[~horizontal].ravel()])
                          for key in new):
        raise ValueError("Paving changed preserved vertical or tiny source faces.")
    rebuilt = new["POSITION"][indices[:horizontal_count]].astype(float)
    check_piecewise_surface(original_faces[horizontal], rebuilt, shapes[horizontal])
    footprint = shapely.union_all(shapes[horizontal])
    output_footprint = shapely.union_all(shapely.polygons(rebuilt[:, :, [0, 2]]))
    difference = footprint.symmetric_difference(output_footprint).area
    regions = aligned_regions(footprint, charts, parent_report["profile"]["junction_margin_m"])
    if (difference > .02 or not math.isclose(difference, report["symmetric_difference_m2"], abs_tol=1e-6) or
            not math.isclose(footprint.area, report["paving_area_m2"], abs_tol=1e-6) or
            report["charts"] != len(regions) or report["junction_charts"] != sum(r["kind"] == "junction" for r in regions)):
        raise ValueError("Paving coverage or chart count differs from the archive.")
    witnesses = report["uv_witnesses"]
    count = min(8, indices.size)
    if (len(witnesses) != count or not np.array_equal(np.asarray([row["position"] for row in witnesses], dtype="<f4"),
                                                      new["POSITION"][:count]) or
            not np.allclose([row["uv"] for row in witnesses], new["TEXCOORD_0"][:count], rtol=0, atol=.0001)):
        raise ValueError("Paving UV witnesses do not match the actual repaired sidewalk.")
    return check_uv_regions(rebuilt, new["TEXCOORD_0"][indices[:horizontal_count]], regions,
                            legacy="paving_inputs" not in parent_report)


def check_uv_regions(faces, uv, regions, *, legacy):
    """Read the installed chart coordinates at the exported vertices."""
    coords = faces[:, :, [0, 2]]
    tree = STRtree([r["area"] for r in regions])
    faces_by_region, region_ids = tree.query(shapely.points(coords.mean(axis=1)), predicate="dwithin",
                                            distance=POSITION_TOLERANCE_M)
    valid = np.zeros(len(coords), dtype=bool)
    for index, region in enumerate(regions):
        rows = faces_by_region[region_ids == index]
        if not len(rows):
            continue
        points, reverse = np.unique(coords[rows].reshape(-1, 2), axis=0, return_inverse=True)
        expected = np.asarray([region_coordinates(region, point) for point in points])
        valid[rows] |= np.isclose(uv[rows], expected[reverse].reshape(-1, 3, 2), atol=.002, rtol=0).all(axis=(1, 2))
    fringe_area = 0.0
    if legacy and not valid.all():
        # Recomputed legacy GEOS boundaries can move very small apron-edge
        # pieces. Still require the exact adjacent chart frame and bound the
        # sum of those faces by the producer's original area tolerance.
        outside = coords[~valid]
        fringe_area = float(shapely.area(shapely.polygons(outside)).sum())
        if fringe_area <= .02:
            for row in np.flatnonzero(~valid):
                for index in tree.query(shapely.Point(coords[row].mean(axis=0)), predicate="dwithin", distance=.1):
                    expected = [region_coordinates(regions[index], point) for point in coords[row]]
                    if np.allclose(uv[row], expected, atol=.002, rtol=0):
                        valid[row] = True
                        break
    if not valid.all():
        raise ValueError("Repaired sidewalk UVs do not match their archived road charts.")
    return fringe_area


def street_footprints(scene, buffers, limits):
    """Reserve every projected street surface, including vertical curb edges."""
    from tools.map_expansion_build import union_faces
    from tools.map_terrain_coverage import BOOLEAN_GRID

    asphalt, other = [], []
    count = 0
    for node in scene["nodes"]:
        for primitive in scene["meshes"][node["mesh"]]["primitives"]:
            values, indices = attributes(scene, buffers, primitive)
            count += len(indices)
            if count > limits["maximum_faces"]:
                raise ValueError("Inherited street footprint exceeds its complete scan budget.")
            faces = values["POSITION"][indices].astype(float)
            if node["name"] == "asphalt":
                asphalt.extend(faces)
            else:
                # Convex hull of three vertices is the same triangle, edge,
                # or point; a vertical curb must not disappear in projection.
                shapes = shapely.convex_hull(shapely.multipoints(faces[:, :, [0, 2]]))
                other.append(shapely.union_all(shapes, grid_size=BOOLEAN_GRID))
    return dict(asphalt=json.loads(shapely.to_geojson(union_faces(asphalt))),
                other=json.loads(shapely.to_geojson(shapely.union_all(other, grid_size=BOOLEAN_GRID))))


def check_additions(proof, road_faces, buildings, clearance):
    from shapely.geometry import Polygon, shape
    from tools.map_expansion_build import union_faces

    asphalt = shape(proof["footprints"]["asphalt"])
    roadside = shape(proof["footprints"]["other"])
    roads = union_faces(road_faces)
    if (roads.intersection(asphalt).area > 1e-5 or roads.intersects(roadside.buffer(clearance)) or
            any(Polygon([point[::2] for point in row["footprint"]]).buffer(clearance).intersects(asphalt.union(roadside))
                for row in buildings)):
        raise ValueError("Added paving or building overlaps the inherited street or its roadside clearance.")


def continued_asphalt_row(row, proof):
    return dict(row, mode="special", basis=CAPABILITY, selection=proof["asphalt_finish"]["selection"],
                definition_sha256=proof["asphalt_finish"]["definition_sha256"], **{ASPHALT_SOURCE: proof["scene"]})


def continue_asphalt(materials, proof, mesh_name):
    matches = [row for row in materials["assignments"] if row["scope"] == "base" and row["mesh"] == mesh_name]
    if len(matches) != 1 or matches[0]["surface"] != 0:
        raise ValueError("Added road needs a single qualified asphalt material assignment.")
    row = matches[0]
    row.update(continued_asphalt_row(row, proof))
    for coverage in materials["coverage"]:
        if coverage["scope"] == "base" and coverage["mesh"] == mesh_name:
            coverage.update(mode="special", texture=row["selection"]["material"])


def check_asphalt_continuation(candidate, city, expansion, proof):
    from tools.city_package import asset_path

    added = read_json(asset_path(candidate, expansion["added_scene"]))
    material_report = read_json(asset_path(candidate, city["scenery_finish"]))
    targets = [name for name in (node["name"] for node in added["nodes"]) if name == "mapped_roads"]
    prefix = PurePosixPath(expansion["combined_scene"]).parent.name
    expected = [f"expansion_{prefix}_{name}" for name in targets]
    rows = [row for row in material_report["assignments"] if row["scope"] == "base" and row["mesh"] in expected]
    if ([row["mesh"] for row in rows] != expected or any(row != continued_asphalt_row(row, proof) for row in rows) or
            expansion.get("paving_asphalt_added", []) != expected):
        raise ValueError("Added asphalt lost its inherited presentation and material binding.")


def inventory(parent, city, data):
    from tools.map_expansion_build import check_exporter_scene

    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Paving preservation requires its review-limited capability.")
    report_name = city["rendering_repairs"]["paving_uv"]
    folder = PurePosixPath(report_name).parent
    street, finish_name, design_name = ((folder/key).as_posix() for key in ("streets.gltf", "report.json", "design.json"))
    street_owner(city, street)
    descriptors = city["visual_overrides"]+city.get("visual_layers", [])
    if sum(entry["scene"] == street for entry in descriptors) != 1:
        raise ValueError("Paving replacement must not be instanced by another descriptor.")
    evidence = {}

    def read(path):
        value = read_json(hashed_asset(parent, city, path, limits["maximum_json_bytes"]))
        evidence[path] = city["files"][path]
        return value

    report, finish, design = (read(path) for path in (report_name, finish_name, design_name))
    if (report.get("kind") != REPAIR_KIND or finish.get("schema_version") != 1 or
            finish.get("kind") != "INFERRED_GROUND_FINISH_V1" or finish.get("paving") != report or
            design.get("paving_uv") != report_name or not re.fullmatch(r"[0-9a-f]{64}", str(finish.get("source_manifest_sha256"))) or
            not all(doc.get("collision_changed") is False and doc.get("terrain_preserved") is True for doc in (report, finish)) or
            not 0 <= report["maximum_height_error_m"] <= 1e-5 or
            finish["profile"]["maximum_edge_m"] != report["maximum_edge_m"]):
        raise ValueError("Paving needs consistent V2 ground-finish reports and design evidence.")
    if owns_ground_finish_report(city) and any(
            row["scope"] != "override" or row["scene"] != street for row in finish["changed_surfaces"]):
        raise ValueError("Paving cannot carry broad ground-finish material changes as a street-only pass.")
    street_input, input_map, chart_map, road_ids = source_inputs(city, finish, design, read)
    old_map = read(input_map)
    charts, owners = chart_roads(read(chart_map), old_map, design, road_ids)
    if (data["georeference"] != old_map["georeference"] or
            data["roads"][:len(old_map["roads"])] != old_map["roads"] or
            not old_map["road_collision_faces"] or
            data["road_collision_faces"][:len(old_map["road_collision_faces"])] != old_map["road_collision_faces"]):
        raise ValueError("Paving lost its inherited road records or road-deck collision.")
    presentation = read(city["presentation"])
    validate_presentation(presentation)
    modes = {name for name, spec in presentation.get("materials", {}).items() if spec.get("coordinates") == "road_uv"}
    if (modes != {"sidewalk"} or presentation["materials"]["sidewalk"]["kind"] != "concrete" or
            presentation["materials"].get("asphalt", {}).get("kind") != "asphalt"):
        raise ValueError("Paving needs the active concrete sidewalk road_uv and world asphalt selectors.")
    # The active coverage path changes on expansion; pin its asphalt decision,
    # not the report path, so an unchanged decision is stable across repeats.
    coverage = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    asphalt_rows = [row for row in coverage["assignments"] if
                    (row["scope"], row["scene"], row["mesh"], row["surface"]) == ("override", street, "asphalt", 0)]
    if len(asphalt_rows) != 1 or asphalt_rows[0]["mode"] != "special":
        raise ValueError("Paving needs one audited asphalt presentation assignment.")
    for entry in city["visual_overrides"]:
        if entry["scene"] != street and any(node.get("name") == "sidewalk" for node in read_json(
                hashed_asset(parent, city, entry["scene"], limits["maximum_scene_bytes"]))["nodes"]):
            raise ValueError("Paving road_uv selector is shared by another replacement.")
    scenes = []
    for name in (street_input, street, city["scene"]):
        scene = load_scene(hashed_asset(parent, city, name, limits["maximum_scene_bytes"]))
        check_exporter_scene(scene[0])
        scenes.append(scene)
    original, repaired, active = scenes
    asphalt = attributes(*repaired, mesh(repaired[0], "asphalt")[1])
    base = attributes(*active, mesh(active[0], "mapped_roads")[1])
    road_faces = np.asarray(old_map["road_collision_faces"])
    if (not np.array_equal(asphalt[0]["POSITION"][asphalt[1]], base[0]["POSITION"][base[1]]) or
            road_faces.shape != asphalt[1].shape+(3,) or
            not np.allclose(road_faces, asphalt[0]["POSITION"][asphalt[1]], atol=POSITION_TOLERANCE_M, rtol=0)):
        raise ValueError("Inherited asphalt does not match the hidden road mesh and collider.")
    footprints = street_footprints(*repaired, limits)
    fringe_area = check_sidewalk(report, finish, original, repaired, charts, limits)
    evidence.update({name: city["files"][name] for name in (street_input, street)})
    return dict(capability=CAPABILITY, scene=street, producer_report=finish_name,
                source_road_ids=owners, witness_count=len(report["uv_witnesses"]), evidence=evidence,
                legacy_chart_fringe_m2=fringe_area, footprints=footprints, asphalt_finish=asphalt_rows[0],
                historical_verification_reused=False)

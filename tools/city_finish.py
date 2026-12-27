"""Build a NEW local city with procedural surface finishes and safe visual props.

No network, imagery, inference, collision changes or random runtime placement.
"""
import argparse
import base64
import copy
import hashlib
import math
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box, shape
from shapely.ops import unary_union

from tools.city_design import footprint, road_faces, street_design
from tools.city_package import asset_path, digest, validate, validate_presentation
from tools.reconstruct import ROOT, export_gltf, gltf_document, read_json, write_json
from tools.river_layout import network
from tools.visual_primitives import box_faces

KINDS = ("lamp", "bench", "planter", "bin", "bike_rack")
PALETTE = dict(metal=[0.16, 0.19, 0.20], wood=[0.40, 0.25, 0.14],
               stone=[0.46, 0.43, 0.36], soil=[0.20, 0.16, 0.10],
               foliage=[0.25, 0.40, 0.25], lamp_glass=[0.83, 0.76, 0.57])


def gltf_triangles(path, name):
    """Read named, identity-transform geometry from our embedded glTF exports."""
    gltf = read_json(path)
    buffers = []
    for entry in gltf["buffers"]:
        uri = entry.get("uri", "")
        if not uri.startswith("data:") or ";base64," not in uri:
            raise ValueError("Finish pass requires embedded glTF buffers.")
        buffers.append(base64.b64decode(uri.split(",", 1)[1]))

    def array(index):
        accessor = gltf["accessors"][index]
        view = gltf["bufferViews"][accessor["bufferView"]]
        width = {"VEC3": 3, "SCALAR": 1}[accessor["type"]]
        dtype = {5126: "<f4", 5123: "<u2", 5125: "<u4"}[accessor["componentType"]]
        if view.get("byteStride") or accessor.get("sparse"):
            raise ValueError("Interleaved/sparse glTF is outside this generator adapter.")
        return np.frombuffer(buffers[view["buffer"]], dtype=dtype, count=accessor["count"]*width,
                             offset=view.get("byteOffset", 0)+accessor.get("byteOffset", 0)).reshape(-1, width)

    result = []
    for node in gltf["nodes"]:
        if node.get("name") != name:
            continue
        if (node.get("matrix") or node.get("translation", [0, 0, 0]) != [0, 0, 0] or
                node.get("scale", [1, 1, 1]) != [1, 1, 1] or
                node.get("rotation", [0, 0, 0, 1]) != [0, 0, 0, 1]):
            raise ValueError("Finish geometry adapter requires identity node transforms.")
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            if primitive.get("mode", 4) != 4:
                raise ValueError("Expected triangle primitives.")
            positions = array(primitive["attributes"]["POSITION"])
            indices = array(primitive["indices"]).reshape(-1, 3)
            result.extend(positions[indices].astype(float).tolist())
    return result


def validate_furniture(cfg):
    bounds = dict(slot_spacing_m=(12, 40), road_clearance_m=(0.5, 2),
                  building_clearance_m=(0.4, 2), water_clearance_m=(0.5, 3),
                  junction_clearance_m=(5, 15), walking_strip_width_m=(1.8, 2.5))
    for key, (low, high) in bounds.items():
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError("Furniture profile out of bounds: " + key)
    if isinstance(cfg.get("max_instances"), bool) or not isinstance(cfg.get("max_instances"), int) or not 1 <= cfg["max_instances"] <= 150:
        raise ValueError("Invalid furniture instance budget.")
    if not isinstance(cfg.get("pattern"), list) or not cfg["pattern"] or any(kind not in KINDS for kind in cfg["pattern"]):
        raise ValueError("Unknown furniture-kit item.")


def prop_footprint(kind, p, tangent, outward):
    if kind in ("lamp", "bin"):
        return Point(p).buffer(0.25 if kind == "lamp" else 0.34, quad_segs=4)
    # Reserve parked-bicycle space, not merely the narrow metal rack.
    half_x, half_z = (1.65, .65) if kind == "bike_rack" else (1.02, 0.36) if kind == "bench" else (0.53, 0.53)
    return Polygon([p+tangent*x+outward*z for x, z in
                    [(-half_x, -half_z), (half_x, -half_z), (half_x, half_z), (-half_x, half_z)]])


def park_tree_reservation(tree):
    """Cover the whole tree, including separately tessellated roots and foliage."""
    if not tree.get("ground_footprint") and not tree.get("canopy_footprint"):
        return Polygon(tree["footprint"])
    # The whole-tree outline is convex. Its rounded corners can fall just
    # inside the separately buffered root outline. Include all three rings,
    # with a small outward tolerance for intersections in the later union.
    points = [p for key in ("footprint", "ground_footprint", "canopy_footprint") for p in tree.get(key, [])]
    return MultiPoint(points).convex_hull.buffer(1e-8, join_style="mitre")


def expansion_reservations(manifest_path, manifest, data, source):
    """Keep the same exclusions when a later scenery pass runs on an expanded map."""
    from tools import map_constrained_preservation as bridges, map_passage_preservation as passages

    if manifest["expansion"] not in manifest["files"]:
        raise ValueError("Scenery reservations require a hashed expansion report.")
    report = read_json(asset_path(manifest_path, manifest["expansion"]))
    shapes = []
    # Legacy vegetation reports describe only the ground mount. The expansion
    # also records the installed, wind-displaced canopy bounds.
    if manifest.get("vegetation"):
        contracts = report.get("reviewed_preservation", {}).get("finish_contracts", {})
        shapes.extend(box(*tree["envelope"]) for tree in contracts.get("vegetation", {}).get("bindings", []))
    for adapter, key in ((passages, "blocked_passage_preservation"), (bridges, "constrained_preservation")):
        area = adapter.scenery_reservation(source, data, report.get(key))
        if area is not None:
            shapes.append(area)
    return shapes


def structure_reservations(manifest_path, manifest, reserve_open_structures):
    from shapely.ops import transform
    from tools.building_templates import classify
    from tools.city_scenery import projection
    from tools.map_expansion import features, source_paths

    relative = manifest.get("map")
    expanded = manifest.get("expansion")
    if expanded and relative not in manifest["files"]:
        raise ValueError("Scenery reservations require a hashed expanded map.")
    if not expanded and not (reserve_open_structures and relative and relative in manifest["files"]):
        return []
    data = read_json(asset_path(manifest_path, relative))
    omissions = [row for row in data.get("skipped", []) if reserve_open_structures and
                 row.get("capability") == "mapped_open_structure_geometry_v1"]
    if not expanded and not omissions:
        return []
    layout, _ = source_paths(manifest)
    source = features(read_json(asset_path(manifest_path, layout)))
    shapes = expansion_reservations(manifest_path, manifest, data, source) if expanded else []
    if omissions:
        project = projection(data["georeference"]["origin_lon_lat"])
        for row in omissions:
            feature = source.get(row["id"])
            if (feature is None or classify(feature["properties"])[0] != "roof_only" or
                    feature["geometry"]["type"] not in ("Polygon", "MultiPolygon")):
                raise ValueError("Open-structure reservation lost its mapped source: "+row["id"])
            shapes.append(transform(project, shape(feature["geometry"])))
    return shapes


def existing_prop_footprints(manifest_path, manifest, *, reserve_open_structures=True):
    """Use placement records rather than approximating whole batched mesh bounds."""
    paths = [("finish/report.json", "instances_data"), (manifest.get("pedestrian"), "planter_instances"),
              (manifest.get("wayfinding"), "instances"), (manifest.get("vegetation"), "trees"),
              (manifest.get("mapped_woodland"), "trees"),
              (manifest.get("mapped_open_roofs"), "placements"),
              (manifest.get("riverfront"), "clusters"), (manifest.get("riverfront"), "benches"),
              (manifest.get("occupancy"), "vehicles"), (manifest.get("occupancy"), "trees"),
              (manifest.get("street_life"), "details"), (manifest.get("street_life"), "displays"),
              (manifest.get("furniture_extension"), "instances_data"),
              (manifest.get("graded_furniture"), "placements"),
              (manifest.get("graded_wayfinding"), "placements"),
              (manifest.get("lamp_props"), "placements")]
    shapes = []
    for relative, key in paths:
        if relative and relative in manifest["files"]:
            for item in read_json(asset_path(manifest_path, relative)).get(key, []):
                if key == "trees" and relative == manifest.get("occupancy") and item.get("footprint"):
                    shapes.append(park_tree_reservation(item))
                elif item.get("footprint"):
                    shapes.append(Polygon(item["footprint"]))
    relative = manifest.get("intersections")
    if relative and relative in manifest["files"]:
        for junction in read_json(asset_path(manifest_path, relative)).get("junctions", []):
            shapes.extend(Polygon(item["footprint"]) for item in junction.get("fixtures", []) if item.get("footprint"))
    # An omitted structure is unknown geometry, not empty space for scenery.
    shapes.extend(structure_reservations(manifest_path, manifest, reserve_open_structures))
    return unary_union(shapes)


def walking_corridors(map_data, road_ids, offset_m=3.0, width_m=1.8, *, include_graded=False):
    reserved = []
    for road in map_data["roads"]:
        if road["id"] not in road_ids or road.get("is_bridge") or (
                not include_graded and not np.allclose(np.asarray(road["centerline"])[:, 1], 0.025, atol=0.005)):
            continue
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        for side in (-1, 1):
            walking = line.offset_curve(side*(road["width_m"]/2+offset_m), join_style="mitre")
            reserved.append(walking.buffer(width_m/2, cap_style="flat"))
    return unary_union(reserved)


def furniture_slot(line, road_width, side, along, kind):
    p = np.array(line.interpolate(along).coords[0])
    tangent = np.array(line.interpolate(along+.15).coords[0])-np.array(line.interpolate(along-.15).coords[0])
    tangent /= np.linalg.norm(tangent)
    outward = np.array([-tangent[1], tangent[0]])*side
    anchor = p+outward*(road_width/2+(1.4 if kind == "bike_rack" else 1.2))
    return p, tangent, outward, anchor


def place_furniture(map_data, paving, road_ids, cfg, crossings=(), reserved=None):
    validate_furniture(cfg)
    road_area = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in road_faces(map_data)])
    building_area = unary_union([footprint(b) for b in map_data["buildings"]])
    water_area = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in map_data.get("water", {}).get("triangles", [])])
    graph_roads = [dict(id=r["id"], points=np.asarray(r["centerline"])[:, [0, 2]].tolist(),
                        properties=r.get("properties", {})) for r in map_data["roads"]]
    junctions = unary_union([Point(node).buffer(cfg["junction_clearance_m"])
                            for node, edges in network(graph_roads).items()
                            if len({edge[0] for edge in edges}) >= 3])
    crossing_area = unary_union([Point(p).buffer(7) for p in crossings])
    selected = []
    for road in sorted(map_data["roads"], key=lambda r: r["id"]):
        if road["id"] not in road_ids or road.get("is_bridge") or not np.allclose(np.asarray(road["centerline"])[:, 1], 0.025, atol=0.005):
            continue
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        selected.append((road, line))
    walking_area = walking_corridors(map_data, road_ids, width_m=cfg["walking_strip_width_m"])
    obstacles = unary_union([road_area.buffer(cfg["road_clearance_m"]),
                             building_area.buffer(cfg["building_clearance_m"]), water_area.buffer(cfg["water_clearance_m"]),
                             junctions, crossing_area, reserved if reserved is not None else Polygon()])
    placed = []
    footprints = []
    rejected = 0
    for road, line in selected:
        for side in (-1, 1):
            start = 10 + (cfg["slot_spacing_m"]/2 if side == 1 else 0)
            for index, along in enumerate(np.arange(start, line.length-10, cfg["slot_spacing_m"])):
                if len(placed) >= cfg["max_instances"]:
                    break
                kind = cfg["pattern"][(index+(1 if side == 1 else 0)) % len(cfg["pattern"])]
                p, tangent, outward, anchor = furniture_slot(line, road["width_m"], side, along, kind)
                shape = prop_footprint(kind, anchor, tangent, outward)
                walking_clearance = Point(p+outward*(road["width_m"]/2+3.0)).buffer(cfg["walking_strip_width_m"]/2)
                if (not paving.covers(shape.buffer(0.10)) or not paving.buffer(0.02).covers(walking_clearance) or
                        obstacles.intersects(shape) or walking_area.intersects(shape) or
                        any(shape.distance(other) < 2 for other in footprints)):
                    rejected += 1
                    continue
                footprints.append(shape)
                placed.append(dict(kind=kind, position=[float(anchor[0]), float(anchor[1])],
                    tangent=tangent.tolist(), outward=outward.tolist(), source_road_id=road["id"],
                    footprint=list(map(list, shape.exterior.coords)), road_clearance_m=float(shape.distance(road_area)),
                    building_clearance_m=float(shape.distance(building_area)), water_clearance_m=(
                        float(shape.distance(water_area)) if not water_area.is_empty else None),
                    walking_strip_overlap_m2=float(shape.intersection(walking_area).area)))
                if kind == "bike_rack":
                    placed[-1].update(source_distance_m=float(along), source_side=side)
    return placed, dict(rejected_candidates=rejected, instances=len(placed),
        counts={kind: sum(p["kind"] == kind for p in placed) for kind in KINDS},
        reserved_walking_strip_width_m=cfg["walking_strip_width_m"],
        collision_added=False, placement="Deterministic curbside slots, full ground footprints checked against paving, roads, buildings, water, junctions, crossings and reserved walking strips.",
        settings=cfg)


def furniture_geometry(instances, base_y):
    """Regular capped primitives; kit assemblies, not noisy depth geometry."""
    surfaces = []
    for item in instances:
        p, tangent, outward = map(np.asarray, (item["position"], item["tangent"], item["outward"]))

        def world(v):
            xz = p+tangent*v[0]+outward*v[2]
            return [float(xz[0]), float(base_y+v[1]), float(xz[1])]

        def face(points, material):
            vertices = [world(v) for v in points]
            # Outward-facing local solids stay outward on either curb side.
            if tangent[0]*outward[1]-tangent[1]*outward[0] < 0:
                vertices.reverse()
            surfaces.append((f"{material}_{len(surfaces)}", vertices, PALETTE[material], True))

        def box(center, size, material):
            for points in box_faces(center, size):
                face(points, material)

        def cylinder(center, radius, height, material, sides=12):
            x, y, z = center
            bottom = [[x+radius*math.cos(i*math.tau/sides), y-height/2, z+radius*math.sin(i*math.tau/sides)] for i in range(sides)]
            top = [[a, y+height/2, b] for a, _, b in bottom]
            for i in range(sides):
                j = (i+1) % sides
                face([bottom[i], top[i], top[j], bottom[j]], material)
                face([[x, y-height/2, z], bottom[i], bottom[j]], material)
                face([[x, y+height/2, z], top[j], top[i]], material)

        def crown():
            rings = []
            sides = 12
            for latitude in (-math.pi/2, -math.pi/4, 0, math.pi/4, math.pi/2):
                rings.append([[math.cos(latitude)*math.cos(i*math.tau/sides),
                               3.35+0.95*math.sin(latitude),
                               0.85*math.cos(latitude)*math.sin(i*math.tau/sides)] for i in range(sides)])
            for row in range(4):
                for i in range(sides):
                    j = (i+1) % sides
                    if row == 0:
                        face([rings[row][i], rings[row+1][i], rings[row+1][j]], "foliage")
                    elif row == 3:
                        face([rings[row][i], rings[row+1][i], rings[row][j]], "foliage")
                    else:
                        face([rings[row][i], rings[row+1][i], rings[row+1][j]], "foliage")
                        face([rings[row][i], rings[row+1][j], rings[row][j]], "foliage")

        if item["kind"] == "lamp":
            cylinder([0, 0.10, 0], 0.22, 0.2, "metal")
            cylinder([0, 2.65, 0], 0.065, 5.3, "metal")
            box([0, 5.25, -0.48], [0.10, 0.10, 1.05], "metal")
            box([0, 5.13, -0.95], [0.33, 0.14, 0.44], "lamp_glass")
            box([0, 5.23, -0.95], [0.40, 0.06, 0.51], "metal")
        elif item["kind"] == "bench":
            for x in (-0.72, 0.72):
                for z in (-0.23, 0.23):
                    box([x, 0.22, z], [0.075, 0.44, 0.075], "metal")
                box([x, 0.35, 0], [0.09, 0.08, 0.60], "metal")
                box([x, 0.68, 0.27], [0.07, 0.60, 0.07], "metal")
            for z in (-0.24, -0.08, 0.08, 0.24):
                box([0, 0.47, z], [2.0, 0.07, 0.13], "wood")
            for y in (0.66, 0.82, 0.98):
                box([0, y, 0.28], [2.0, 0.13, 0.055], "wood")
        elif item["kind"] == "bin":
            cylinder([0, 0.43, 0], 0.31, 0.86, "metal", 16)
            cylinder([0, 0.87, 0], 0.33, 0.06, "metal", 16)
            cylinder([0, 0.905, 0], 0.19, 0.01, "soil", 16)
        elif item["kind"] == "planter":
            box([0, 0.27, 0], [1.0, 0.54, 1.0], "stone")
            box([0, 0.548, 0], [0.86, 0.015, 0.86], "soil")
            cylinder([0, 1.6, 0], 0.075, 2.1, "wood")
            crown()
        elif item["kind"] == "bike_rack":
            for center in (-.70, .70):
                for x in (center-.40, center+.40):
                    box([x, .015, 0], [.14, .03, .18], "metal")
                    box([x, .43, 0], [.06, .80, .06], "metal")
                box([center, .83, 0], [.86, .06, .06], "metal")
        else:
            raise ValueError("Unknown furniture geometry.")
    return surfaces


def entrance_reservations(manifest_path, manifest, map_data):
    """Keep space in front of authored doors; these exclusions are not access claims."""
    from tools.regularized_building import wall_features
    lookup = {b["id"]: b for b in map_data["buildings"]}
    areas = []
    for entry in manifest["visual_overrides"]:
        building = lookup.get(entry.get("building_id"))
        relative = (Path(entry["scene"]).parent / "design.json").as_posix()
        if building is None or relative not in manifest["files"]:
            continue
        report = read_json(asset_path(manifest_path, relative))
        ring = np.asarray(building["footprint"])[:, [0, 2]]
        if report.get("generator") == "lowrise":
            openings = [dict(side=o["side"], center=o["center_u_m"], width=o["width_m"])
                        for o in report["openings"] if o["kind"] == "door"]
        elif "config" in report:
            cfg = report["config"]
            openings = []
            for side in cfg.get("front_edges", [cfg["front_edge"]]):
                length = np.linalg.norm(ring[(side+1) % len(ring)]-ring[side])
                features = wall_features(length, building["height_m"], report["levels"], True, cfg)[0]
                openings += [dict(side=side, center=(f["left"]+f["right"])/2, width=f["right"]-f["left"])
                             for f in features if f["kind"] == "door"]
        else:
            continue
        for opening in openings:
            side = opening["side"]
            a, b = ring[side], ring[(side+1) % len(ring)]
            tangent = (b-a)/np.linalg.norm(b-a)
            normal = np.array([tangent[1], -tangent[0]])
            center = a+tangent*opening["center"]
            areas.append(LineString([center, center+normal*30]).buffer(
                max(1, opening["width"]/2+.4), cap_style="flat"))
    if manifest.get("pedestrian"):
        report = read_json(asset_path(manifest_path, manifest["pedestrian"]))
        areas += [shape(connection["route"]).buffer(.5) for connection in report.get("connections", [])]
        if report.get("geometry", {}).get("driveway"):
            areas.append(shape(report["geometry"]["driveway"]).buffer(1))
    return unary_union(areas)


def extend_furniture(manifest_path, output, profile_path=ROOT / "config/city_finish.json"):
    """Opt-in additive bicycle racks using the shared furniture geometry/placement kit."""
    manifest_path, output = Path(manifest_path), Path(output)
    manifest = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Furniture extension output must be new and separate.")
    if manifest.get("furniture_extension"):
        raise ValueError("Furniture extension already applied.")
    if "finish/report.json" not in manifest["files"]:
        raise ValueError("Furniture extension requires an existing reviewed finish.")
    streets = [e for e in manifest["visual_overrides"] if any(
        n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])]
    if len(streets) != 1:
        raise ValueError("Expected one shared street replacement.")
    street = streets[0]
    if not np.allclose(street.get("translation", [0, 0, 0]), [0, 0, 0]):
        raise ValueError("Furniture adapter requires an untranslated street replacement.")
    faces = gltf_triangles(asset_path(manifest_path, street["scene"]), "sidewalk")
    levels = np.asarray(faces)[:, :, 1] if faces else np.array([])
    if not faces or np.ptp(levels) > .002:
        raise ValueError("Bicycle racks require supported flat sidewalk paving.")
    base_y = float(np.median(levels))
    paving = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in faces])
    relative = (Path(street["scene"]).parent / "design.json").as_posix()
    if relative not in manifest["files"]:
        raise ValueError("Street design report must be hashed.")
    street_report = read_json(asset_path(manifest_path, relative))
    cfg = copy.deepcopy(read_json(profile_path)["furniture"])
    cfg.update(pattern=["bike_rack"], max_instances=8, slot_spacing_m=24, building_clearance_m=2)
    data = read_json(asset_path(manifest_path, manifest["map"]))
    slopes = [LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+4)
              for r in data["roads"] if r.get("is_bridge") or
              not np.allclose(np.asarray(r["centerline"])[:, 1], .025, atol=.005)]
    reserved = unary_union([existing_prop_footprints(manifest_path, manifest).buffer(.5),
                            entrance_reservations(manifest_path, manifest, data), *slopes])
    if manifest.get("intersections"):
        junctions = read_json(asset_path(manifest_path, manifest["intersections"]))
        reserved = unary_union([reserved, *[shape(crossing["area"]).buffer(3)
                               for junction in junctions["junctions"] for crossing in junction["crossings"]]])
    crossings = street_report.get("crosswalk_centers",
                                 read_json(asset_path(manifest_path, "finish/report.json")).get("source_crossings"))
    if crossings is None:
        raise ValueError("Bicycle racks require recorded crosswalk centers; review legacy street metadata.")
    instances, report = place_furniture(data, paving, street_report["decorated_road_ids"], cfg,
                                        crossings, reserved)
    if not instances:
        raise ValueError("No safe bicycle-rack envelopes; clearances were not relaxed.")
    return publish_bicycle_racks(manifest_path, output, manifest, instances, report, base_y)


def bicycle_rack_anchor(item):
    identity = f"{item['source_road_id']}:{item['source_side']}:{item['source_distance_m']:.4f}"
    return "bike_rack/"+hashlib.sha256(identity.encode()).hexdigest()[:20]


def bicycle_rack_document(item, geometry):
    center = np.array([item["position"][0], 0, item["position"][1]])
    local = [(name, (np.asarray(face)-center).tolist(), color, inferred)
             for name, face, color, inferred in geometry]
    return gltf_document(local, batch_prefixes={m+"_": "Furniture_"+m for m in PALETTE})


def publish_bicycle_racks(manifest_path, output, manifest, instances, report, base_y):
    """Write the existing small local kit batches and their placement report."""
    for item in instances:
        item.update(anchor_id=bicycle_rack_anchor(item),
                    kit="street_furniture", kit_version=2, placement="artist_inferred",
                    support=dict(kind="exported_sidewalk", elevation_m=base_y),
                    reserved_bicycle_envelope=True,
                    camera=dict(position=[item["position"][0]+4, base_y+2, item["position"][1]+4],
                                target=[item["position"][0], base_y+.4, item["position"][1]], fov=55))
    geometry = furniture_geometry(instances, base_y)
    report.update(kind="INFERRED_ADDITIVE_BICYCLE_RACKS", instances_data=instances,
                  source_manifest_sha256=digest(manifest_path), source_paving_y=base_y,
                  geometry_triangles=sum(len(face)-2 for _, face, _, _ in geometry),
                  collision_changed=False, network_used=False,
                  policy="Illustrative visual racks; no mapped facility, legal access or cycling-route claim.")
    if report["geometry_triangles"] > 4000:
        raise ValueError("Bicycle-rack triangle budget exceeded.")
    output.mkdir(parents=True)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "furniture_extension"
    folder.mkdir()
    # Small local batches keep metal rails readable after native mesh compression.
    for index, item in enumerate(instances):
        center = [item["position"][0], 0, item["position"][1]]
        write_json(folder / f"rack_{index}.gltf", bicycle_rack_document(item, furniture_geometry([item], base_y)))
        manifest["visual_layers"].append(dict(scene=f"furniture_extension/rack_{index}.gltf",
                                             attribution="furniture_extension/ATTRIBUTION.md",
                                              translation=center))
    write_json(folder / "report.json", report)
    (folder / "ATTRIBUTION.md").write_text(
        "# Bicycle racks\n\nOriginal shared low-poly street furniture. Artist-inferred positions, not mapped "
        "facilities or access claims. Reserved footprints include bicycle space. Visual only: no bicycles, "
        "collision, lights or animation. All inherited assets are unchanged.\n", encoding="utf-8")
    for path in folder.iterdir():
        manifest["files"]["furniture_extension/"+path.name] = digest(path)
    manifest["furniture_extension"] = "furniture_extension/report.json"
    manifest["redistribution_approved"] = False
    manifest["name"] += " / bicycle racks"
    manifest["credits"] += "\nOriginal shared bicycle-rack kit; inferred visual placement only."
    write_json(output / "city.json", manifest)
    validate(output / "city.json")
    return report


def run(manifest_path, output, profile_path=ROOT / "config/city_finish.json", acknowledge=False):
    if not acknowledge:
        raise ValueError("--allow-private-finish is required.")
    manifest_path, output, profile_path = Path(manifest_path), Path(output), Path(profile_path)
    manifest = validate(manifest_path)
    if manifest.get("presentation") or manifest.get("visual_layers"):
        raise ValueError("Finish an un-finished source package; do not stack duplicate furniture.")
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty finish package.")
    if output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Finish output must be separate from source city.")
    profile = validate_presentation(read_json(profile_path))
    validate_furniture(profile.get("furniture", {}))
    candidates = [e for e in manifest["visual_overrides"] if "mapped_roads" in e["original_visual_names"] or
                  any(n.startswith("road_") for n in e["original_visual_names"])]
    if len(candidates) != 1:
        raise ValueError("Expected one designed street replacement; run city_design first.")
    street = candidates[0]
    scene_path = asset_path(manifest_path, street["scene"])
    sidewalk_faces = gltf_triangles(scene_path, "sidewalk")
    if not sidewalk_faces:
        raise ValueError("Designed street has no sidewalk mesh.")
    paving = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in sidewalk_faces])
    y_values = np.asarray(sidewalk_faces)[:, :, 1]
    if np.ptp(y_values) > 0.002:
        raise ValueError("Furniture pass currently requires flat paving.")
    report_relative = str(Path(street["scene"]).parent / "design.json").replace("\\", "/")
    if report_relative not in manifest["files"]:
        raise ValueError("Designed street metadata must be hashed.")
    street_report = read_json(asset_path(manifest_path, report_relative))
    map_data = read_json(asset_path(manifest_path, manifest["map"]))
    crossings = street_report.get("crosswalk_centers")
    if crossings is None:
        # Compatibility with the first street packages, before centers were
        # recorded. New packages retain their actual generated crossing locations.
        crossings = street_design(map_data, street_report["decorated_road_ids"], street_report["settings"])[1]["crosswalk_centers"]
    instances, report = place_furniture(map_data, paving, street_report["decorated_road_ids"],
                                        profile["furniture"], crossings)
    if not instances:
        raise ValueError("No safe curbside furniture slots; adjust the city design, not the clearance checks.")
    by_id = {r["id"]: r for r in map_data["roads"]}
    dominant = max((by_id[rid] for rid in street_report["decorated_road_ids"]),
                   key=lambda r: LineString(np.asarray(r["centerline"])[:, [0, 2]]).length)
    axis = np.asarray(dominant["centerline"])[-1, [0, 2]]-np.asarray(dominant["centerline"])[0, [0, 2]]
    if np.linalg.norm(axis) < 0.1:
        # A closed road has identical endpoints; use its first nonzero segment.
        segments = np.diff(np.asarray(dominant["centerline"])[:, [0, 2]], axis=0)
        axis = max(segments, key=np.linalg.norm)
    profile["paving_axis"] = (axis/np.linalg.norm(axis)).tolist()
    validate_presentation(profile)
    geometry = furniture_geometry(instances, float(y_values[0, 0]))
    output.mkdir(parents=True, exist_ok=True)
    result = copy.deepcopy(manifest)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "finish"
    folder.mkdir()
    export_gltf(geometry, folder / "furniture.gltf", batch_prefixes={m+"_": "Furniture_"+m for m in PALETTE})
    write_json(folder / "profile.json", profile)
    report.update(kind="ARTIST_INFERRED_CITY_FINISH_NOT_SURVEYED", instances_data=instances,
        source_manifest_sha256=digest(manifest_path), source_map_sha256=digest(asset_path(manifest_path, manifest["map"])),
        source_paving_y=float(y_values[0, 0]), source_crossings=crossings,
        network_used=False, inference_ran=False, imagery_used=False, redistribution_approved=False,
        geometry_triangles=sum(1 if len(s[1]) == 3 else 2 for s in geometry))
    write_json(folder / "report.json", report)
    (folder / "ATTRIBUTION.md").write_text(
        "# Artist-authored finish and furniture\n\nOriginal low-poly kit: streetlights, benches, bins and tree planters.\n"
        "Deterministic inferred placement; not surveyed or matched to real street furniture.\n"
        "Procedural surface variation and slab joints contain no photo textures.\n"
        "No added collision, active lighting fixtures, navigation or third-party mesh assets.\n"
        "Existing city/source attribution and rights limits remain in ../ATTRIBUTION.md.\n", encoding="utf-8")
    for name in ("furniture.gltf", "profile.json", "report.json", "ATTRIBUTION.md"):
        result["files"]["finish/"+name] = digest(folder / name)
    result["presentation"] = "finish/profile.json"
    result["visual_layers"] = [dict(scene="finish/furniture.gltf", attribution="finish/ATTRIBUTION.md", translation=[0, 0, 0])]
    result["name"] = manifest["name"] + " / material & furniture finish"
    result["redistribution_approved"] = False
    with (output / result["attribution"]).open("a", encoding="utf-8") as file:
        file.write("\n## Surface and furniture finish\n\nArtist-authored original kit and procedural materials; inferred placement only.\n"
                   "No new imagery. Geometry/lighting are not surveyed. See finish/ATTRIBUTION.md and finish/report.json.\n")
    result["files"][result["attribution"]] = digest(output / result["attribution"])
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/city_finish.json")
    parser.add_argument("--allow-private-finish", action="store_true")
    parser.add_argument("--add-bicycle-racks", action="store_true", help="Opt-in additive racks, preserving existing finish.")
    args = parser.parse_args()
    try:
        report = extend_furniture(args.city, args.output, args.profile) if args.add_bicycle_racks else run(
            args.city, args.output, args.profile, args.allow_private_finish)
        print("City finish built:", report["counts"], "collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

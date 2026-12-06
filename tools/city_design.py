"""Offline, artist-inferred building/street design pass on a NEW city package.

Preserves source map/collision and existing approved visuals. No imagery/network.
City-specific selections belong in a local plan, not framework source.
"""
import argparse
import copy
import math
from pathlib import Path
import re
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring, unary_union

from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.regularized_building import build, export
from tools.river_layout import network, polygons, triangles, upward

STREET_PALETTE = dict(asphalt=[0.24, 0.26, 0.27], sidewalk=[0.67, 0.65, 0.59],
                      curb=[0.79, 0.78, 0.71], white=[0.87, 0.86, 0.76], yellow=[0.91, 0.69, 0.28])


def supported_paving_faces(surface, area, offset_m, material="sidewalk", color=None):
    """Shared paving visual on clipped exported planes; no new support/collision."""
    if material not in STREET_PALETTE:
        raise ValueError("Unsupported terrain paving finish or rendering offset.")
    return supported_surface_faces(surface, area, offset_m, material, STREET_PALETTE[material] if color is None else color)


def supported_surface_faces(surface, area, offset_m, material, color):
    """Thin visual finish following the exact exported support planes."""
    if not math.isfinite(offset_m) or not .01 <= offset_m <= .025:
        raise ValueError("Unsupported terrain rendering offset.")
    color = np.asarray(color, dtype=float)
    if color.shape != (3,) or not np.isfinite(color).all() or (color < 0).any() or (color > 1).any():
        raise ValueError("Invalid terrain finish palette.")
    parts = []
    for index in sorted(surface.tree.query(area, predicate="intersects")):
        clipped = surface.polygons[index].intersection(area)
        sx, sz, y0 = surface.planes[index]
        for triangle in triangles(clipped):
            face = upward([[x, float(sx*x+sz*z+y0)+offset_m, z] for x, z in triangle])
            parts.append((material+"_"+str(len(parts)), face, color.tolist(), True))
    return parts


def footprint(building):
    return Polygon(np.asarray(building["footprint"])[:, [0, 2]])


def road_front(building, roads):
    """Choose a road-facing edge geometrically; no photo registration claim."""
    ring = np.asarray(building["footprint"])[:, [0, 2]]
    lines = [LineString(np.asarray(road["centerline"])[:, [0, 2]]) for road in roads]
    candidates = []
    for index, (a, b) in enumerate(zip(ring, np.roll(ring, -1, axis=0))):
        length = np.linalg.norm(b-a)
        if length < 4:
            continue
        mid = (a+b)/2
        normal = np.array([(b-a)[1], -(b-a)[0]])/length
        for line in lines:
            closest = np.array(line.interpolate(line.project(Point(mid))).coords[0])
            delta = closest-mid
            distance = np.linalg.norm(delta)
            facing = float(normal @ delta/max(distance, 1e-7))
            if facing > 0.4:
                candidates.append((distance/facing, -length, index))
    if not candidates:
        raise ValueError("No street-facing facade found.")
    return min(candidates)[2]


def road_faces(map_data):
    if "road_collision_faces" in map_data:
        return map_data["road_collision_faces"]
    # Flat synthetic maps have one physical ground slab. Reproduce their
    # visible road ribbons without implying new driving collision.
    faces = []
    for road in map_data["roads"]:
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        for tri in triangles(line.buffer(road["width_m"]/2, cap_style="flat", join_style="mitre")):
            faces.append(upward([[x, 0.025, z] for x, z in tri]))
    return faces


def land_geometry(map_data, flat_only=False):
    if "ground_collision_faces" in map_data:
        return unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in map_data["ground_collision_faces"]
                            if not flat_only or np.allclose(np.asarray(face)[:, 1], 0, atol=0.005)])
    ground = map_data["ground"]
    x, _, z = ground["center"]
    w, _, h = ground["size"]
    if flat_only and abs(ground["center"][1]+ground["size"][1]/2) > 0.005:
        return unary_union([])
    return Polygon([(x-w/2, z-h/2), (x+w/2, z-h/2), (x+w/2, z+h/2), (x-w/2, z+h/2)])


def flat_road_sections(map_data, road_ids):
    """Reuse only contiguous ground-level sections; retain original road data."""
    lookup = {r["id"]: r for r in map_data["roads"]}
    if not road_ids or len(set(road_ids)) != len(road_ids) or any(r not in lookup for r in road_ids):
        raise ValueError("Choose unique existing road IDs.")
    result = []
    for rid in road_ids:
        road = lookup[rid]
        if road.get("is_bridge"):
            continue
        points = np.asarray(road["centerline"])
        start = None
        for i in range(len(points)):
            flat = i < len(points)-1 and np.allclose(points[i:i+2, 1], 0.025, atol=0.005)
            if flat and start is None:
                start = i
            if not flat and start is not None:
                result.append({**copy.deepcopy(road), "id": rid+f"/paving_flat/{start}",
                               "source_road_id": rid, "source_vertex_range": [start, i],
                               "centerline": points[start:i+1].tolist()})
                start = None
    if not result:
        raise ValueError("No flat road sections are available.")
    return result


def street_camera(building, front, buildings):
    ring = np.asarray(building["footprint"])[:, [0, 2]]
    a, b = ring[front], ring[(front+1) % len(ring)]
    direction = (b-a)/np.linalg.norm(b-a)
    outward = np.array([direction[1], -direction[0]])
    midpoint = (a+b)/2
    obstacles = [footprint(other).buffer(0.4) for other in buildings if other["id"] != building["id"]]
    for distance in (14, 12, 10, 8, 6):
        position = midpoint+outward*distance
        sight = LineString([position, midpoint+outward*0.2])
        if not any(p.intersects(sight) for p in obstacles):
            height = min(7.0, building["height_m"]*0.45)
            return dict(position=[float(position[0]), height, float(position[1])],
                        target=[float(midpoint[0]), height, float(midpoint[1])], fov=75)
    return None


def street_design(map_data, road_ids, settings=None):
    """Visual streets: exact existing road faces plus clipped flat-ground details."""
    cfg = dict(sidewalk_width_m=2.0, frontage_paving_m=0.0, curb_height_m=0.12, marking_width_m=0.10,
               **{name: list(color) for name, color in STREET_PALETTE.items()})
    cfg.update(settings or {})
    for name, low, high in (("sidewalk_width_m", 0.8, 3), ("frontage_paving_m", 0, 4), ("curb_height_m", 0.04, 0.16),
                            ("marking_width_m", 0.06, 0.18)):
        if isinstance(cfg[name], bool) or not isinstance(cfg[name], (int, float)) or not low <= cfg[name] <= high:
            raise ValueError("Street profile out of bounds: " + name)
    for material in ("asphalt", "sidewalk", "curb", "white", "yellow"):
        color = np.asarray(cfg[material], dtype=float)
        if color.shape != (3,) or not np.isfinite(color).all() or (color < 0).any() or (color > 1).any():
            raise ValueError("Invalid street palette.")
    lookup = {road["id"]: road for road in map_data["roads"]}
    if not road_ids or len(set(road_ids)) != len(road_ids) or any(rid not in lookup for rid in road_ids):
        raise ValueError("Choose unique existing road IDs.")
    base_faces = road_faces(map_data)
    road_area = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in base_faces])
    buildings = unary_union([footprint(b).buffer(0.25, join_style="mitre") for b in map_data["buildings"]])
    water = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in map_data.get("water", {}).get("triangles", [])])
    land = land_geometry(map_data)
    # Don't invent raised paving on slopes, bridges, bank edges or unsupported ground.
    elevated = []
    flat_lines = []
    graph_roads = []
    for road in map_data["roads"]:
        points = np.asarray(road["centerline"])
        line = LineString(points[:, [0, 2]])
        graph_roads.append(dict(id=road["id"], points=points[:, [0, 2]].tolist(),
                                properties=road.get("properties", {})))
        if road.get("is_bridge") or not np.allclose(points[:, 1], 0.025, atol=0.005):
            elevated.append(line.buffer(road["width_m"]/2+cfg["sidewalk_width_m"]+cfg["frontage_paving_m"]+0.5))
        elif road["id"] in road_ids:
            flat_lines.append((road, line))
    if not flat_lines:
        raise ValueError("No fully flat selected streets; bridge/ramp decoration is intentionally skipped.")
    connected = []
    for node, edges in network(graph_roads).items():
        names = {lookup[edge[2]].get("properties", {}).get("name") for edge in edges
                 if lookup[edge[2]].get("properties", {}).get("highway") != "service"}
        names.discard(None)
        if len({edge[0] for edge in edges}) >= 3 and len(names) >= 2:
            connected.append(node)
    junctions = unary_union([Point(node).buffer(7, quad_segs=4) for node in connected])
    exclusion = unary_union([buildings, water.buffer(0.6), *elevated])
    corridor = unary_union([line.buffer(road["width_m"]/2, cap_style="flat", join_style="mitre")
                            for road, line in flat_lines])
    wider = unary_union([line.buffer(road["width_m"]/2+cfg["sidewalk_width_m"]+cfg["frontage_paving_m"], cap_style="flat", join_style="mitre")
                         for road, line in flat_lines])
    paving = wider.difference(road_area.buffer(0.08, join_style="mitre")).difference(exclusion).intersection(land)
    # Keep regular contiguous regions, not tiny boolean slivers.
    paving = unary_union([p.simplify(0.015, preserve_topology=True) for p in polygons(paving) if p.area >= 0.5])
    paving = paving.difference(road_area.buffer(0.08, join_style="mitre")).difference(exclusion).intersection(land)
    curb = corridor.buffer(0.30, join_style="mitre").intersection(paving)
    surfaces = [(f"asphalt_{i}", face, cfg["asphalt"], True) for i, face in enumerate(base_faces)]
    counts = {"asphalt": len(base_faces), "sidewalk": 0, "curb": 0, "white": 0, "yellow": 0}
    areas = {"sidewalk": float(paving.area), "curb": float(curb.area), "white": 0.0, "yellow": 0.0}

    def surface(geometry, height, material):
        if material in ("white", "yellow"):
            areas[material] += float(geometry.area)
        for tri in triangles(geometry):
            if Polygon(tri).area < 1e-6:
                continue
            surfaces.append((f"{material}_{counts[material]}", upward([[x, height, z] for x, z in tri]), cfg[material], True))
            counts[material] += 1

    surface(paving, cfg["curb_height_m"], "sidewalk")
    surface(curb, cfg["curb_height_m"]+0.006, "curb")
    for polygon in polygons(paving):
        for ring in [polygon.exterior, *polygon.interiors]:
            coords = list(ring.coords)
            for a, b in zip(coords, coords[1:]):
                if math.dist(a, b) < 0.03:
                    continue
                surfaces.append((f"curb_side_{len(surfaces)}",
                    [[a[0], 0, a[1]], [b[0], 0, b[1]], [b[0], cfg["curb_height_m"], b[1]],
                     [a[0], cfg["curb_height_m"], a[1]]], cfg["curb"], True))
                counts["curb"] += 2
    crosswalks = 0
    crossing_centers = []
    for road, line in flat_lines:
        allowed = line.buffer(road["width_m"]/2-0.18, cap_style="flat", join_style="mitre").intersection(road_area).difference(buildings)
        uninterrupted = allowed.difference(junctions)
        for side in (-1, 1):
            edge = line.offset_curve(side*(road["width_m"]/2-0.28), join_style="mitre")
            surface(edge.buffer(cfg["marking_width_m"]/2, cap_style="flat").intersection(uninterrupted), 0.031, "white")
        oneway = str(road.get("properties", {}).get("oneway", "")).lower() in ("yes", "1", "true")
        if road["width_m"] >= 6:
            if oneway:
                for along in np.arange(0, line.length, 6):
                    stripe = substring(line, along, min(along+2.4, line.length))
                    surface(stripe.buffer(cfg["marking_width_m"]/2, cap_style="flat").intersection(uninterrupted), 0.032, "white")
            else:
                for side in (-1, 1):
                    stripe = line.offset_curve(side*0.13, join_style="mitre")
                    surface(stripe.buffer(cfg["marking_width_m"]/2, cap_style="flat").intersection(uninterrupted), 0.032, "yellow")
        # Illustrative crossings only at real connected nodes, never every bend.
        for node in connected:
            if line.distance(Point(node)) > 0.01:
                continue
            along = line.project(Point(node))
            for direction in (-1, 1):
                center = along+direction*10
                if not 4 < center < line.length-4:
                    continue
                p = np.array(line.interpolate(center).coords[0])
                if any(np.linalg.norm(p-other) < 24 for other in crossing_centers):
                    continue
                crossing_centers.append(p)
                tangent = np.array(line.interpolate(center+0.2).coords[0])-np.array(line.interpolate(center-0.2).coords[0])
                tangent /= np.linalg.norm(tangent)
                normal = np.array([-tangent[1], tangent[0]])
                for offset in np.arange(-road["width_m"]/2+0.6, road["width_m"]/2-0.4, 0.9):
                    a, b = p+normal*offset-tangent*1.3, p+normal*offset+tangent*1.3
                    stripe = LineString([a, b]).buffer(0.23, cap_style="flat")
                    surface(stripe.intersection(allowed), 0.034, "white")
                crosswalks += 1
    return surfaces, dict(kind="ARTIST_INFERRED_VISUAL_STREETS_NOT_SURVEYED",
        collision_changed=False, base_road_triangles=len(base_faces), surface_triangles=counts,
        areas_m2=areas, crosswalks=crosswalks, decorated_road_ids=[r["id"] for r, _ in flat_lines],
        crosswalk_centers=[p.tolist() for p in crossing_centers],
        skipped_elevated_road_ids=[rid for rid in road_ids if rid not in [r["id"] for r, _ in flat_lines]],
        sidewalk_overlap_with_roads_m2=float(paving.intersection(road_area).area),
        sidewalk_overlap_with_water_m2=float(paving.intersection(water).area),
        sidewalk_overlap_with_buildings_m2=float(paving.intersection(buildings).area),
        inferred=["pavement widths/materials and frontage aprons", "non-colliding curb relief", "illustrative lane/crosswalk markings; not traffic guidance"],
        settings=cfg)


def run(manifest_path, plan_path, output, acknowledge=False):
    if not acknowledge:
        raise ValueError("--allow-private-design is required; inferred details are not distribution approval.")
    manifest_path, plan_path, output = Path(manifest_path), Path(plan_path), Path(output)
    manifest = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty city design output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Design output must be separate from the source city.")
    plan = read_json(plan_path)
    if plan.get("schema_version") != 1:
        raise ValueError("Unsupported design-plan schema.")
    # Later passes must not overwrite an earlier plan/report or its attribution.
    additive = "design/report.json" in manifest["files"]
    pass_folder = ("design/passes/"+digest(manifest_path)[:8]+"_"+digest(plan_path)[:8]
                   if additive else "design")
    if additive and any(relative.startswith(pass_folder+"/") for relative in manifest["files"]):
        raise ValueError("Design-pass archive already exists.")
    map_path = asset_path(manifest_path, manifest["map"])
    map_data = read_json(map_path)
    base = read_json(ROOT / "config/regularized_building.json")
    styles = read_json(ROOT / "config/architecture_styles.json")["styles"]
    # Later architecture passes should participate in the city's existing finish,
    # without changing older overrides or glazing opaque parking recesses.
    glazing = None
    if manifest.get("presentation"):
        presentation = read_json(asset_path(manifest_path, manifest["presentation"]))
        if presentation.get("architectural_glazing"):
            glazing = read_json(ROOT / "config/architectural_glazing.json")
    buildings = {b["id"]: b for b in map_data["buildings"]}
    gltf = read_json(asset_path(manifest_path, manifest["scene"]))
    node_names = [n.get("name") for n in gltf["nodes"]]
    claimed = {name for entry in manifest["visual_overrides"] for name in entry["original_visual_names"]}
    jobs = []
    for selection in plan.get("buildings", []):
        building = copy.deepcopy(buildings[selection["building_id"]])
        style = selection["style"]
        cfg = {**base, **copy.deepcopy(styles[style])}
        cfg.pop("building_id", None)
        cfg["front_edge"] = selection["front_edge"] if "front_edge" in selection else road_front(building, map_data["roads"])
        building["properties"]["building:levels"] = building["properties"].get("building:levels", str(max(2, round(building["height_m"]/3))))
        vertices, faces, materials, report = build(building, cfg)
        safe_id = re.sub(r"[^A-Za-z0-9_]", "_", building["id"])
        names = ([f"{safe_id}_inferred_wall_{i}" for i in range(len(building["footprint"]))] +
                 [f"{safe_id}_inferred_roof_{i}" for i in range(len(building["collision_triangles"]))])
        if any(node_names.count(name) != 1 or name in claimed for name in names):
            raise ValueError("Building already overridden or original render nodes missing: " + building["id"])
        claimed.update(names)
        jobs.append((building, style, cfg, vertices, faces, materials, report, names))
    street_job = None
    street_names = []
    if plan.get("streets"):
        street_names = [name for name in node_names if isinstance(name, str) and
                        (name == "mapped_roads" or name.startswith("road_"))]
        if not street_names or any(node_names.count(name) != 1 or name in claimed for name in street_names):
            raise ValueError("Street pass requires uniquely identifiable, not-already-overridden road nodes.")
        street_job = street_design(map_data, plan["streets"]["road_ids"], plan["streets"].get("settings"))
    if not jobs and street_job is None:
        raise ValueError("Design plan contains no changes.")
    output.mkdir(parents=True, exist_ok=True)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    result = copy.deepcopy(manifest)
    result["name"] = manifest["name"].split(" / ")[0] + " / streets & architecture"
    credit = "New facades / streets: artist-inferred; no new photo references."
    result["credits"] = "\n".join(dict.fromkeys([*manifest.get("credits", "").splitlines(), credit]))
    result["redistribution_approved"] = False
    reports = []

    def register(relative):
        result["files"][relative] = digest(output / relative)

    for building, style, cfg, vertices, faces, materials, report, names in jobs:
        folder = "design/buildings/" + re.sub(r"[^A-Za-z0-9_]", "_", building["id"])
        (output / folder).mkdir(parents=True)
        export(vertices, faces, materials, cfg, output / folder / "building.gltf")
        report.update(kind=("SYNTHETIC_CITY_BUILDING_DESIGN_FIXTURE" if map_data["provenance"]["kind"].startswith("SYNTHETIC")
                            else "OSM_FOOTPRINT_ARTIST_INFERRED_FACADE_NOT_PHOTO_RECONSTRUCTION"),
                      building_id=building["id"], style=style, config=cfg,
                      source_map_sha256=digest(map_path), collision_changed=False,
                      source_height_m=building["height_m"], source_height_basis=building["height_source"],
                      network_used=False, imagery_used=False, inference_ran=False, redistribution_approved=False)
        write_json(output / folder / "design.json", report)
        credits = (f"# Artist-inferred {style} design\n\nBuilding: {building['id']}\n"
                   f"Source map provenance: {map_data['provenance']['kind']}\n"
                   f"{map_data.get('attribution', '')}\n{map_data.get('license', '')}\n{map_data.get('license_url', '')}\n\n"
                   "Source footprint/height retained. Window arrangement, frontage, floors where absent,\n"
                   "palette, trim and unseen details are artist-inferred, not photo-reconstructed.\n"
                   "No new imagery, exact signage, neural geometry or distribution approval.\n")
        (output / folder / "ATTRIBUTION.md").write_text(credits, encoding="utf-8")
        for name in ("building.gltf", "design.json", "ATTRIBUTION.md"):
            register(folder + "/" + name)
        entry = dict(building_id=building["id"], scene=folder+"/building.gltf",
            attribution=folder+"/ATTRIBUTION.md", original_visual_names=names,
            translation=[report["source_center_xz"][0], 0, report["source_center_xz"][1]],
            inferred=["artist-designed openings, materials, floors where missing, and trim; not observed architecture"])
        if glazing and cfg.get("facade_program") not in glazing["excluded_facade_programs"]:
            glazing_names = [name for name in glazing["material_names"] if name in materials]
            if glazing_names:
                entry["glazing_materials"] = glazing_names
        view = street_camera(building, cfg["front_edge"], map_data["buildings"])
        if view:
            entry["inspection_camera"] = view
        result["visual_overrides"].append(entry)
        reports.append(copy.deepcopy(report))
    if street_job:
        surfaces, report = street_job
        folder = "design/streets"
        (output / folder).mkdir(parents=True)
        export_gltf(surfaces, output / folder / "streets.gltf",
                    batch_prefixes={name+"_": name for name in ("asphalt", "sidewalk", "curb", "white", "yellow")})
        write_json(output / folder / "design.json", report)
        (output / folder / "ATTRIBUTION.md").write_text(
            "# Inferred street design\n\n"+str(map_data.get("attribution", ""))+"\n"+str(map_data.get("license", ""))+
            "\n\nBase road geometry follows the source map. Sidewalks, curbs and markings are artist-inferred.\n"
            "Markings are illustrative, not a claim about real crossing locations or legal lane rules.\n"
            "Bridge/approach decoration skipped. Curbs are visual-only; driving collision is unchanged.\n", encoding="utf-8")
        for name in ("streets.gltf", "design.json", "ATTRIBUTION.md"):
            register(folder+"/"+name)
        result["visual_overrides"].append(dict(scene=folder+"/streets.gltf", attribution=folder+"/ATTRIBUTION.md",
            original_visual_names=street_names, translation=[0, 0, 0],
            inferred=report["inferred"]))
    (output / pass_folder).mkdir(parents=True, exist_ok=True)
    write_json(output / pass_folder / "plan.json", plan)
    register(pass_folder+"/plan.json")
    result["design_views"] = [*manifest.get("design_views", []), *plan.get("capture_views", [])]
    summary = dict(kind="PRIVATE_CITY_DESIGN_PASS", source_city_manifest_sha256=digest(manifest_path),
        source_map_sha256=digest(map_path), base_scene_sha256=digest(asset_path(manifest_path, manifest["scene"])),
        buildings=reports, streets=street_job[1] if street_job else None,
        collision_changed=False, network_used=False, inference_ran=False, redistribution_approved=False)
    write_json(output / pass_folder / "report.json", summary)
    register(pass_folder+"/report.json")
    if additive:
        original_attribution = result["attribution"]
        result["attribution"] = pass_folder+"/ATTRIBUTION.md"
        shutil.copyfile(output / original_attribution, output / result["attribution"])
    with (output / result["attribution"]).open("a", encoding="utf-8") as file:
        file.write("\n## Additional design pass\n\nNew nearby facades, sidewalks, curbs and markings are artist-inferred from map geometry.\n"
                   "No new photo references, exact signs or surveyed street details. Original collision retained.\n"
                    f"See {pass_folder}/report.json and each design/ attribution file. No distribution approval.\n")
    register(result["attribution"])
    result.setdefault("design_passes", []).append(dict(plan=pass_folder+"/plan.json",
                                                       report=pass_folder+"/report.json",
                                                       attribution=result["attribution"]))
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-design", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.city, args.plan, args.output, args.allow_private_design)
        print(f"Designed {len(result['buildings'])} buildings; streets: {result['streets'] is not None}. Collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

"""Shared offline sidewalks, entrance paths and visual driveway aprons.

Plans contain city selections, not executable code. Existing architecture, road
triangles and collision are preserved; paving is unioned rather than stacked.
"""
import argparse
import copy
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import unary_union

from tools.city_design import flat_road_sections, footprint, land_geometry, road_faces
from tools.city_finish import PALETTE, existing_prop_footprints, furniture_geometry, gltf_triangles, prop_footprint
from tools.city_package import asset_path, bounded_number, digest, validate
from tools.gltf_mesh import set_mesh_faces
from tools.paving_uv import bake_scene, refine
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.regularized_building import wall_features
from tools.river_layout import polygons, triangles, upward


def bounded(value, low, high, label):
    if not bounded_number(value, low, high):
        raise ValueError("Invalid pedestrian setting: "+label)
    return value


def profile(settings=None):
    cfg = read_json(ROOT / "config/pedestrian_profile.json")
    if settings and set(settings)-set(cfg):
        raise ValueError("Unknown pedestrian settings.")
    cfg.update(settings or {})
    for name, low, high in (("sidewalk_width_m", 1.2, 3), ("curb_height_m", 0.08, 0.16),
                            ("road_gap_m", 0.05, 0.15), ("curb_width_m", 0.2, 0.4),
                            ("water_clearance_m", 0.6, 2), ("driveway_ramp_length_m", 1.5, 4),
                            ("maximum_new_area_m2", 10, 10000), ("paving_triangle_budget", 100, 100000)):
        bounded(cfg[name], low, high, name)
    if not isinstance(cfg["paving_triangle_budget"], int):
        raise ValueError("Paving triangle budget must be an integer.")
    return cfg


def horizontal_area(scene, role):
    return unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in gltf_triangles(scene, role)
                        if np.ptp(np.asarray(t)[:, 1]) < 0.002])


def entrance(manifest_path, manifest, map_data, selection):
    """Read actual generated shell openings instead of guessing their centres."""
    bid = selection["building_id"]
    entries = [e for e in manifest["visual_overrides"] if e.get("building_id") == bid]
    if len(entries) != 1:
        raise ValueError("Connection requires one reusable designed building: "+bid)
    report_path = str(Path(entries[0]["scene"]).parent / "design.json").replace("\\", "/")
    if report_path not in manifest["files"]:
        raise ValueError("Connection requires a hashed reusable building design report.")
    report = read_json(asset_path(manifest_path, report_path))
    building = next((b for b in map_data["buildings"] if b["id"] == bid), None)
    if building is None:
        raise ValueError("Connection building is absent from the source map.")
    cfg, side = report["config"], report["front_edge"]
    ring = np.asarray(building["footprint"])[:, [0, 2]]
    a, b = ring[side], ring[(side+1) % len(ring)]
    length = np.linalg.norm(b-a)
    tangent = (b-a)/length
    normal = np.array([tangent[1], -tangent[0]])
    doors = [f for f in wall_features(length, report["height_m"], report["levels"], True, cfg)[0] if f["kind"] == "door"]
    if len(doors) != 1:
        raise ValueError("Connection requires exactly one generated entrance on the selected front.")
    door = doors[0]
    return dict(position=a+tangent*(door["left"]+door["right"])/2, tangent=tangent, normal=normal,
                opening_width_m=door["right"]-door["left"], opening_top_m=door["top"],
                edge_length_m=float(length), center_u_m=(door["left"]+door["right"])/2,
                facade_program=report.get("facade_program") or cfg.get("facade_program"),
                building_id=bid, side=side)


def rectangle(origin, tangent, normal, width, depth):
    return Polygon([origin+tangent*x+normal*y for x, y in
                    [(-width/2, 0.01), (width/2, 0.01), (width/2, depth), (-width/2, depth)]])


def geometry(map_data, road_ids, connections, old_paving, old_curb, cfg, occupied=None, protected=None):
    occupied = unary_union([]) if occupied is None else occupied
    sections = flat_road_sections(map_data, road_ids)
    road_area = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in road_faces(map_data)])
    building_area = unary_union([footprint(b) for b in map_data["buildings"]])
    water = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in map_data.get("water", {}).get("triangles", [])])
    elevated = []
    for road in map_data["roads"]:
        points = np.asarray(road["centerline"])
        for a, b in zip(points, points[1:]):
            if road.get("is_bridge") or not np.allclose([a[1], b[1]], 0.025, atol=0.005):
                elevated.append(LineString([a[[0, 2]], b[[0, 2]]]).buffer(road["width_m"]/2+cfg["sidewalk_width_m"]+1))
    allowed = (land_geometry(map_data, flat_only=True).difference(building_area)
                .difference(water.buffer(cfg["water_clearance_m"]))
                .difference(road_area.buffer(cfg["road_gap_m"], join_style="mitre"))
                .difference(unary_union(elevated)))
    if protected is not None:
        # Later additive approaches must not refill an existing visual driveway
        # or any other explicitly reserved ground treatment.
        allowed = allowed.difference(protected)
    corridors = unary_union([LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(
        r["width_m"]/2+cfg["sidewalk_width_m"], cap_style="round", join_style="mitre", quad_segs=4) for r in sections])
    desired = corridors.intersection(allowed)
    driveways, paths, landings, records = [], [], [], []
    for connection in connections:
        kind = connection["kind"]
        if kind not in ("pedestrian", "driveway"):
            raise ValueError("Unknown connection kind.")
        matching = [r for r in sections if r["source_road_id"] == connection["road_id"]]
        if not matching:
            raise ValueError("Connection road must have a selected flat section.")
        p, normal, tangent = (connection[k] for k in ("position", "normal", "tangent"))
        road = min(matching, key=lambda r: LineString(np.asarray(r["centerline"])[:, [0, 2]]).distance(Point(p)))
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        q = np.array(line.interpolate(line.project(Point(p))).coords[0])
        distance = np.linalg.norm(q-p)
        if not 2 < distance < 35 or normal @ ((q-p)/distance) < 0.7:
            raise ValueError("Entrance must face its connection road within 35 m.")
        direction = (q-p)/distance
        end = q-direction*(road["width_m"]/2+cfg["road_gap_m"])
        centerline = LineString([p+normal*0.02, end])
        if centerline.difference(allowed.buffer(0.055)).length > 0.06:
            raise ValueError("Connection crosses a building, water, road junction or unsupported ramp.")
        width = bounded(connection.get("width_m", 3 if kind == "pedestrian" else connection["opening_width_m"]+1),
                        1.8 if kind == "pedestrian" else 3, 8, "connection width")
        path = centerline.buffer(width/2, cap_style="flat", join_style="mitre").intersection(allowed)
        if path.buffer(0.08).intersects(occupied):
            raise ValueError("Entrance approach conflicts with existing furniture.")
        if kind == "driveway":
            if any(path.intersection(d["area"]).area > 0.01 for d in driveways):
                raise ValueError("Driveway aprons must not overlap.")
            driveways.append(dict(area=path, line=line, half_width=road["width_m"]/2))
        else:
            landing_width = bounded(connection.get("landing_width_m", width+2), width, 10, "landing width")
            landing_depth = bounded(connection.get("landing_depth_m", 2.8), 1.8, 4, "landing depth")
            landing = rectangle(p, tangent, normal, landing_width, landing_depth).intersection(allowed)
            landings.append((connection, landing, landing_width, landing_depth))
            path = path.union(landing)
        paths.append(path)
        records.append(dict(building_id=connection["building_id"], kind=kind, road_id=connection["road_id"],
                            entrance=p.tolist(), target=end.tolist(), width_m=width, area_m2=float(path.area),
                            route=mapping(path), centerline=mapping(centerline)))
    desired = unary_union([desired, *paths]).intersection(allowed)
    desired = unary_union([p for p in polygons(desired) if p.area >= 0.25])
    added = desired.difference(old_paving)
    if added.area > cfg["maximum_new_area_m2"]:
        raise ValueError("Pedestrian area exceeds its budget; choose fewer streets.")
    apron = unary_union([d["area"] for d in driveways])
    paved = unary_union([old_paving, desired]).difference(apron)
    # The apron CUTS the old curb/pavement, rather than covering it with a lower
    # coplanar surface. Road/asphalt faces themselves are never changed.
    curb = unary_union([old_curb, added.intersection(road_area.buffer(cfg["curb_width_m"], join_style="mitre"))])
    curb = curb.intersection(paved).difference(apron.buffer(0.025))
    instances = []
    building_clearance = building_area.buffer(0.65)
    for connection, landing, width, depth in landings:
        count = connection.get("planters", 0)
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 2:
            raise ValueError("Choose zero to two entrance planters.")
        p, tangent, normal = (connection[k] for k in ("position", "tangent", "normal"))
        reserved = LineString([p, np.array(next(r["target"] for r in records if r["building_id"] == connection["building_id"]))]).buffer(
            connection.get("width_m", 3)/2+0.2, cap_style="flat")
        for side in (-1, 1)[:count]:
            position = p+tangent*side*(width/2-0.8)+normal*depth/2
            base = prop_footprint("planter", position, tangent, normal)
            shape = base.buffer(0.15)
            if (not landing.covers(shape) or shape.intersects(reserved) or shape.intersects(building_clearance) or
                    shape.distance(road_area) < 0.65 or (not water.is_empty and shape.distance(water) < 1) or
                    (not occupied.is_empty and shape.distance(occupied) < 0.5)):
                continue
            instances.append(dict(kind="planter", position=position.tolist(), tangent=tangent.tolist(), outward=normal.tolist(),
                                  footprint=list(map(list, base.exterior.coords)), walking_strip_overlap_m2=0,
                                  road_clearance_m=float(base.distance(road_area)),
                                  building_clearance_m=float(base.distance(building_area))))
    stats = dict(kind="ARTIST_INFERRED_PEDESTRIAN_CONTINUITY", connections=records, collision_changed=False,
                 new_paving_area_m2=float(added.area), sidewalk_area_m2=float(paved.area),
                 driveway_area_m2=float(apron.area), removed_old_paving_m2=float(old_paving.intersection(apron).area),
                 removed_old_curb_m2=float(old_curb.intersection(apron).area),
                 sidewalk_overlap_with_roads_m2=float(paved.intersection(road_area).area),
                 new_paving_overlap_with_buildings_m2=float(added.intersection(building_area).area),
                 new_paving_overlap_with_water_m2=float(added.intersection(water).area),
                 driveway_overlap_with_roads_m2=float(apron.intersection(road_area).area),
                 geometry=dict(sidewalk=mapping(paved), driveway=mapping(apron), curb=mapping(curb),
                               added=mapping(added)),
                 flat_sections=sections, planter_instances=instances)
    return paved, curb, driveways, stats


def surface_faces(area, height, maximum_edge=None):
    faces = []
    for triangle in triangles(area):
        for tri in refine(triangle, maximum_edge) if maximum_edge else [np.asarray(triangle)]:
            if Polygon(tri).area < 1e-8:
                continue
            faces.append(upward([[x, height(x, z) if callable(height) else height, z] for x, z in tri]))
    return faces


def curb_faces(paving, curb, height):
    faces = surface_faces(curb, height+0.006)
    for polygon in polygons(paving):
        for ring in [polygon.exterior, *polygon.interiors]:
            coords = list(ring.coords)
            for a, b in zip(coords, coords[1:]):
                if np.linalg.norm(np.array(a)-b) < 0.01:
                    continue
                faces.extend([[[a[0], 0, a[1]], [b[0], 0, b[1]], [b[0], height, b[1]]],
                              [[a[0], 0, a[1]], [b[0], height, b[1]], [a[0], height, a[1]]]])
    return faces


def run(manifest_path, plan_path, output, acknowledge=False):
    if not acknowledge:
        raise ValueError("--allow-private-design is required for inferred pedestrian connections.")
    manifest_path, output = Path(manifest_path), Path(output)
    manifest = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty pedestrian output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Pedestrian output must be separate from source.")
    if manifest.get("pedestrian"):
        raise ValueError("Pedestrian pass already applied; choose the previous approved package.")
    plan = read_json(plan_path)
    if plan.get("schema_version") != 1 or not plan.get("connections"):
        raise ValueError("Choose a pedestrian plan with entrance connections.")
    cfg = profile(plan.get("settings"))
    if "presentation" not in manifest:
        raise ValueError("Pedestrian finish requires a presentation profile.")
    map_data = read_json(asset_path(manifest_path, manifest["map"]))
    streets = [e for e in manifest["visual_overrides"] if any(
        n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])]
    if len(streets) != 1:
        raise ValueError("Expected one generated street override.")
    street = streets[0]
    scene = asset_path(manifest_path, street["scene"])
    old = horizontal_area(scene, "sidewalk")
    if old.is_empty:
        raise ValueError("Source street paving is absent.")
    y = np.asarray(gltf_triangles(scene, "sidewalk"))[:, :, 1]
    if np.ptp(y) > 0.002 or abs(y[0, 0]-cfg["curb_height_m"]) > 0.002:
        raise ValueError("Pedestrian adapter requires the existing flat sidewalk height.")
    connections = []
    seen = set()
    for spec in plan["connections"]:
        if set(spec)-{"building_id", "road_id", "kind", "width_m", "landing_width_m", "landing_depth_m", "planters"}:
            raise ValueError("Connections contain selections/settings only, not geometry overrides.")
        count = spec.get("planters", 0)
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 2:
            raise ValueError("Choose zero to two entrance planters.")
        if spec["building_id"] in seen:
            raise ValueError("Choose one connection per building.")
        seen.add(spec["building_id"])
        connections.append({**entrance(manifest_path, manifest, map_data, spec), **spec})
    occupied = existing_prop_footprints(manifest_path, manifest)
    paved, curb, driveways, stats = geometry(map_data, plan["road_ids"], connections, old,
                                           horizontal_area(scene, "curb"), cfg, occupied)
    gltf = read_json(scene)
    set_mesh_faces(gltf, "sidewalk", surface_faces(paved, cfg["curb_height_m"]))
    set_mesh_faces(gltf, "curb", curb_faces(paved, curb, cfg["curb_height_m"]))
    if driveways:
        apron_faces = []
        for driveway in driveways:
            def ramp(x, z):
                distance = driveway["line"].distance(Point(x, z))-driveway["half_width"]-cfg["road_gap_m"]
                return 0.03+(cfg["curb_height_m"]-0.03)*np.clip(distance/cfg["driveway_ramp_length_m"], 0, 1)
            apron_faces.extend(surface_faces(driveway["area"], ramp, 1.0))
        asphalt_node = next(n for n in gltf["nodes"] if n.get("name") == "asphalt")
        material = gltf["meshes"][asphalt_node["mesh"]]["primitives"][0]["material"]
        set_mesh_faces(gltf, "driveway", apron_faces, material=material)
    # Preserve old chart roads as well as new flat portions, so every sidewalk
    # continues to use the shared curb-local UV algorithm.
    old_report = read_json(asset_path(manifest_path, str(Path(street["scene"]).parent / "design.json").replace("\\", "/")))
    charts = flat_road_sections(map_data, list(dict.fromkeys([*old_report["decorated_road_ids"], *plan["road_ids"]])))
    output.mkdir(parents=True, exist_ok=True)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "pedestrian"
    folder.mkdir()
    write_json(folder / "unbaked.gltf", gltf)
    chart_map = dict(roads=charts)
    write_json(folder / "charts.json", chart_map)
    uv = bake_scene(folder / "unbaked.gltf", folder / "streets.gltf", chart_map, [r["id"] for r in charts],
                    triangle_budget=cfg["paving_triangle_budget"])
    write_json(folder / "paving_uv.json", uv)
    stats.update(source_manifest_sha256=digest(manifest_path), settings=cfg, network_used=False,
                 imagery_used=False, inference_ran=False, redistribution_approved=False,
                 decorated_road_ids=plan["road_ids"], paving_chart_map="pedestrian/charts.json",
                 paving_uv="pedestrian/paving_uv.json")
    write_json(folder / "design.json", stats)
    write_json(folder / "plan.json", plan)
    (folder / "ATTRIBUTION.md").write_text(
        "# Artist-inferred pedestrian connections\n\n"+map_data.get("attribution", "")+
        "\n\nPaths, sidewalk widths, corners, curb cuts, driveway apron and planting are artist-designed, "
        "not surveyed or an accessibility/navigation guarantee. Driveway is visual-only and the garage "
        "remains blocked by original building collision. Source roads, bridges, water and building "
        "collision are unchanged. No new imagery, inference or distribution approval.\n", encoding="utf-8")
    result = copy.deepcopy(manifest)
    target_street = result["visual_overrides"][manifest["visual_overrides"].index(street)]
    target_street["scene"] = "pedestrian/streets.gltf"
    target_street["attribution"] = "pedestrian/ATTRIBUTION.md"
    profile_data = read_json(asset_path(manifest_path, manifest["presentation"]))
    profile_data["materials"]["sidewalk"]["coordinates"] = "road_uv"
    if driveways:
        profile_data["materials"]["driveway"] = copy.deepcopy(profile_data["materials"]["asphalt"])
    write_json(folder / "presentation.json", profile_data)
    result["presentation"] = "pedestrian/presentation.json"
    if stats["planter_instances"]:
        export_gltf(furniture_geometry(stats["planter_instances"], cfg["curb_height_m"]), folder / "planting.gltf",
                    batch_prefixes={m+"_": "Furniture_"+m for m in PALETTE})
        result.setdefault("visual_layers", []).append(dict(scene="pedestrian/planting.gltf",
                                                          attribution="pedestrian/ATTRIBUTION.md", translation=[0, 0, 0]))
    for path in folder.iterdir():
        relative = "pedestrian/"+path.name
        result["files"][relative] = digest(path)
    result["rendering_repairs"] = {**result.get("rendering_repairs", {}), "paving_uv": "pedestrian/paving_uv.json"}
    result["pedestrian"] = "pedestrian/design.json"
    result["design_views"] = [*result.get("design_views", []), *plan.get("capture_views", [])]
    result["name"] = manifest["name"].split(" / ")[0]+" / pedestrian continuity"
    result["credits"] = manifest.get("credits", "")+"\nPedestrian approaches / curb cuts: artist-inferred, visual-only."
    result["redistribution_approved"] = False
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-design", action="store_true")
    args = parser.parse_args()
    try:
        stats = run(args.city, args.plan, args.output, args.allow_private_design)
        print(f"Pedestrian continuity: {stats['new_paving_area_m2']:.1f} m2 added, "
              f"{stats['driveway_area_m2']:.1f} m2 apron, {len(stats['planter_instances'])} planters. Collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

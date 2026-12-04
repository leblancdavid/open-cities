"""Reusable original street-name blades and civic/parking plaques, visual-only."""
import argparse
import copy
import math
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import unary_union

from tools.city_design import flat_road_sections, footprint, road_faces
from tools.city_finish import existing_prop_footprints, gltf_triangles, walking_corridors
from tools.city_package import asset_path, bounded_number, digest, validate, vector
from tools.city_pedestrian import entrance, horizontal_area
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.sign_lettering import FONT_CREDIT, FONT_LICENSE_PATH, street_label, text_faces, text_width, validate_label
from tools.street_network import select_junction
from tools.visual_primitives import box_faces


def load_profile(path):
    cfg = read_json(path)
    if not isinstance(cfg, dict) or cfg.get("schema_version") != 1:
        raise ValueError("Unsupported wayfinding profile.")
    for name, low, high in (("letter_height_m", 0.14, 0.24), ("road_clearance_m", 0.5, 1.2),
                            ("building_clearance_m", 0.5, 1.2), ("water_clearance_m", 1, 2),
                            ("prop_clearance_m", 0.5, 2), ("maximum_instances", 1, 12),
                            ("triangle_budget", 1000, 40000)):
        if not bounded_number(cfg.get(name), low, high):
            raise ValueError("Wayfinding setting out of bounds: "+name)
    if not all(isinstance(cfg[n], int) for n in ("maximum_instances", "triangle_budget")):
        raise ValueError("Wayfinding budgets must be integers.")
    if set(cfg.get("palette", {})) != {"post", "street", "marker", "border", "letter"}:
        raise ValueError("Wayfinding palette roles are required.")
    if any(not vector(c) or any(not 0 <= v <= 1 for v in c) for c in cfg["palette"].values()):
        raise ValueError("Invalid wayfinding palette.")
    return cfg


def board_width(label, cfg):
    return max(0.9, text_width(label, cfg["letter_height_m"])+0.24)


def board_footprint(position, tangent, width, thickness=0.08):
    tangent = np.asarray(tangent)
    normal = np.array([tangent[1], -tangent[0]])
    return Polygon([np.asarray(position)+tangent*x+normal*z for x, z in
                    [(-width/2, -thickness/2), (width/2, -thickness/2),
                     (width/2, thickness/2), (-width/2, thickness/2)]])


def signage_geometry(item, cfg, maximum_letter_widths=None):
    """Local meshes preserve millimetre letters under Godot mesh compression."""
    surfaces = []

    def face(points, material, tangent=(1, 0), normal=(0, 1)):
        t, n = np.asarray(tangent), np.asarray(normal)
        world = [[float(t[0]*u+n[0]*d), float(y), float(t[1]*u+n[1]*d)] for u, y, d in points]
        if t[0]*n[1]-t[1]*n[0] < 0:
            world.reverse()
        surfaces.append((f"{material}_{len(surfaces)}", world, cfg["palette"][material], True))

    def box(center, size, material, tangent=(1, 0), normal=(0, 1)):
        for points in box_faces(center, size):
            face(points, material, tangent, normal)

    def board(label, y, tangent, role, double_sided, height=0.37):
        normal = [tangent[1], -tangent[0]]
        width = board_width(label, cfg)
        box([0, y, 0], [width+0.06, height, 0.055], "border", tangent, normal)
        box([0, y, 0], [width, height-0.06, 0.065], role, tangent, normal)
        limit = (maximum_letter_widths or {}).get(label, width-0.12)
        letters = text_faces(label, cfg["letter_height_m"], y, 0.039, maximum_width=limit)
        # Source footprint tangents run CCW in X/Z. The reader's screen-right
        # axis on the outward face is therefore -tangent, not tangent.
        text_tangent = (-np.asarray(tangent)).tolist()
        for points in letters:
            face(points, "letter", text_tangent, normal)
            if double_sided:
                face([[-x, h, -z] for x, h, z in points], "letter", text_tangent, normal)

    if item["kind"] == "street_names":
        box([0, 0.05, 0], [0.28, 0.1, 0.28], "post")
        box([0, 1.4, 0], [0.09, 2.8, 0.09], "post")
        box([0, 3.26, 0], [0.045, 0.92, 0.045], "post")
        box([0, 3.76, 0], [0.14, 0.08, 0.14], "border")
        for index, blade in enumerate(item["blades"]):
            board(blade["label"], 3.04+index*0.42, blade["tangent"], "street", True)
    else:
        tangent = item["tangent"]
        normal = [tangent[1], -tangent[0]]
        width = board_width(item["label"], cfg)
        for x in (-width*0.32, width*0.32):
            box([x, item["height_m"], -item["mount_depth_m"]/2],
                [0.07, 0.07, item["mount_depth_m"]], "post", tangent, normal)
        board(item["label"], item["height_m"], tangent, "marker", False, item.get("panel_height_m", 0.37))
    return surfaces


def scene_constraints(manifest_path, manifest, map_data):
    streets = [e for e in manifest["visual_overrides"] if any(
        n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])]
    if len(streets) != 1:
        raise ValueError("Wayfinding requires one generated street override.")
    scene = asset_path(manifest_path, streets[0]["scene"])
    paving = horizontal_area(scene, "sidewalk")
    faces = gltf_triangles(scene, "sidewalk")
    if not faces or np.ptp(np.asarray(faces)[:, :, 1]) > 0.002:
        raise ValueError("Wayfinding requires existing flat exported paving.")
    paving_y = round(float(np.median(np.asarray(faces)[:, :, 1])), 5)
    reserved = []
    old_ids = []
    if "design/streets/design.json" in manifest["files"]:
        old_ids = read_json(asset_path(manifest_path, "design/streets/design.json"))["decorated_road_ids"]
        width = 1.8
        if "finish/report.json" in manifest["files"]:
            width = read_json(asset_path(manifest_path, "finish/report.json")).get("reserved_walking_strip_width_m", width)
        reserved.append(walking_corridors(map_data, old_ids, width_m=width))
    apron = unary_union([])
    if manifest.get("pedestrian"):
        pedestrian = read_json(asset_path(manifest_path, manifest["pedestrian"]))
        newer = [rid for rid in pedestrian["decorated_road_ids"] if rid not in old_ids]
        if newer:
            sections = flat_road_sections(map_data, newer)
            reserved.append(walking_corridors(dict(roads=sections), [r["id"] for r in sections],
                                               offset_m=pedestrian["settings"]["sidewalk_width_m"]/2+0.08))
        for connection in pedestrian["connections"]:
            if connection["kind"] == "pedestrian":
                reserved.append(shape(connection["centerline"]).buffer(connection["width_m"]/2+0.2, cap_style="flat"))
        apron = shape(pedestrian["geometry"]["driveway"])
    if manifest.get("riverfront"):
        riverfront = read_json(asset_path(manifest_path, manifest["riverfront"]))
        for connection in riverfront["connections"]:
            reserved.append(shape(connection["centerline"]).buffer(connection["width_m"]/2+0.2, cap_style="flat"))
        sections = flat_road_sections(map_data, riverfront["decorated_road_ids"])
        reserved.append(walking_corridors(dict(roads=sections), [r["id"] for r in sections],
                                          offset_m=riverfront["settings"]["sidewalk_width_m"]/2+0.08))
    return dict(paving=paving, paving_y=paving_y, walking=unary_union(reserved), apron=apron,
                roads=unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in road_faces(map_data)]),
                buildings=unary_union([footprint(b) for b in map_data["buildings"]]),
                water=unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in map_data.get("water", {}).get("triangles", [])]),
                occupied=existing_prop_footprints(manifest_path, manifest))


def street_sign(map_data, selection, constraints, cfg):
    ids = selection["road_ids"]
    if len(ids) != 2 or len(set(ids)) != 2:
        raise ValueError("Choose exactly two distinct named roads for a street-name post.")
    sections = flat_road_sections(map_data, ids)
    junction, _, _ = select_junction(map_data, ids, selection.get("junction_index", 0))
    blades = []
    lookup = {r["id"]: r for r in map_data["roads"]}
    for rid in ids:
        source = lookup[rid].get("properties", {}).get("name")
        authored = selection.get("labels", {}).get(rid)
        if source and authored:
            raise ValueError("Mapped street names are derived from source, not overridden by labels.")
        label = street_label(source) if source else validate_label(authored)
        road = min((r for r in sections if r["source_road_id"] == rid),
                   key=lambda r: LineString(np.asarray(r["centerline"])[:, [0, 2]]).distance(Point(junction)))
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        along = line.project(Point(junction))
        a = np.array(line.interpolate(max(0, along-0.1)).coords[0])
        b = np.array(line.interpolate(min(line.length, along+0.1)).coords[0])
        tangent = (b-a)/np.linalg.norm(b-a)
        blades.append(dict(label=label, source_name=source, label_basis="mapped_name" if source else "artist_authored",
                           road_id=rid, tangent=tangent.tolist()))
    t1, t2 = (np.asarray(b["tangent"]) for b in blades)
    if abs(t1 @ t2) > 0.9:
        raise ValueError("Street-name blades require distinct street directions.")
    for radius in (7, 8.5, 10, 11.5, 13):
        for angle in np.arange(0, math.tau, math.tau/48):
            p = junction+radius*np.array([math.cos(angle), math.sin(angle)])
            pole = Point(p).buffer(0.22, quad_segs=4)
            if (not constraints["paving"].covers(pole.buffer(0.1)) or pole.intersects(constraints["walking"]) or
                    pole.distance(constraints["roads"]) < cfg["road_clearance_m"] or
                    pole.distance(constraints["buildings"]) < cfg["building_clearance_m"] or
                    (not constraints["water"].is_empty and pole.distance(constraints["water"]) < cfg["water_clearance_m"]) or
                    (not constraints["occupied"].is_empty and pole.distance(constraints["occupied"]) < cfg["prop_clearance_m"]) or
                    pole.intersects(constraints["apron"].buffer(0.3))):
                continue
            displays = unary_union([board_footprint(p, b["tangent"], board_width(b["label"], cfg)+0.06) for b in blades])
            if displays.distance(constraints["roads"]) < 0.1 or displays.distance(constraints["buildings"]) < 0.1:
                continue
            return dict(kind="street_names", position=p.tolist(), base_y=constraints["paving_y"], blades=blades,
                        junction=junction.tolist(), footprint=list(map(list, pole.exterior.coords)),
                        road_clearance_m=float(pole.distance(constraints["roads"])),
                        walking_strip_overlap_m2=float(pole.intersection(constraints["walking"]).area),
                        display_footprint=list(map(list, displays.convex_hull.exterior.coords)))
    raise ValueError("No clear paved sign-post slot without blocking walking space.")


def wall_marker(manifest_path, manifest, map_data, selection, cfg):
    entry = entrance(manifest_path, manifest, map_data, selection)
    building = next(b for b in map_data["buildings"] if b["id"] == entry["building_id"])
    amenity = building.get("properties", {}).get("amenity")
    program = entry["facade_program"]
    parking = amenity == "parking" or program == "parking"
    inferred = "PARKING" if parking else "COURT" if amenity == "courthouse" else "CIVIC" if program == "civic" else None
    label = selection.get("label") or inferred
    validate_label(label)
    width = board_width(label, cfg)+0.06
    offset = 0 if parking else max(entry["opening_width_m"]/2+1, entry["opening_width_m"]/2+width/2+0.25)
    u = entry["center_u_m"]+offset
    if not width/2+0.3 < u < entry["edge_length_m"]-width/2-0.3:
        raise ValueError("Facade has insufficient wall space for the marker.")
    mount = 0.34 if parking else 0.22
    p = entry["position"]+entry["tangent"]*offset+entry["normal"]*mount
    display = board_footprint(p, entry["tangent"], width)
    other = unary_union([footprint(b) for b in map_data["buildings"] if b["id"] != entry["building_id"]])
    if not other.is_empty and display.distance(other) < 0.2:
        raise ValueError("Wall marker conflicts with a neighbouring building.")
    return dict(kind="wall_marker", position=p.tolist(), base_y=0, tangent=entry["tangent"].tolist(),
                building_id=entry["building_id"], label=label, height_m=entry["opening_top_m"]+0.48 if parking else 1.75,
                panel_height_m=0.52 if parking else 0.37,
                mount_depth_m=mount-0.01,
                label_basis=("artist_authored_label" if selection.get("label") else
                             "artist_marker_for_mapped_amenity" if amenity in ("parking", "courthouse")
                             else "artist_marker_for_inferred_program"),
                display_footprint=list(map(list, display.exterior.coords)), footprint=[])


def run(manifest_path, plan_path, output, profile_path=ROOT / "config/wayfinding_profile.json"):
    manifest_path, output = Path(manifest_path), Path(output)
    data = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty wayfinding output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Wayfinding output must be separate from source.")
    if data.get("wayfinding"):
        raise ValueError("Wayfinding pass already applied.")
    plan, cfg = read_json(plan_path), load_profile(profile_path)
    if not isinstance(plan, dict) or plan.get("schema_version") != 1:
        raise ValueError("Unsupported wayfinding plan.")
    if not 0 < len(plan.get("junctions", []))+len(plan.get("markers", [])) <= cfg["maximum_instances"]:
        raise ValueError("Wayfinding plan exceeds its instance budget or has no selections.")
    seen = set()
    for selection in plan.get("junctions", []):
        if not isinstance(selection, dict) or set(selection)-{"road_ids", "labels", "junction_index"}:
            raise ValueError("Junction selections cannot contain geometry overrides.")
        ids = selection.get("road_ids")
        if not isinstance(ids, list) or len(ids) != 2 or any(not isinstance(rid, str) for rid in ids):
            raise ValueError("Junction requires two road IDs.")
        index = selection.get("junction_index", 0)
        labels = selection.get("labels", {})
        if isinstance(index, bool) or not isinstance(index, int) or index < 0 or not isinstance(labels, dict) or set(labels)-set(ids):
            raise ValueError("Invalid junction index or authored-label selection.")
        key = ("junction", *sorted(ids), index)
        if key in seen:
            raise ValueError("Duplicate wayfinding selection.")
        seen.add(key)
    for selection in plan.get("markers", []):
        if not isinstance(selection, dict) or set(selection)-{"building_id", "label"} or not isinstance(selection.get("building_id"), str):
            raise ValueError("Marker requires a building selection, not geometry overrides.")
        key = ("marker", selection["building_id"])
        if key in seen:
            raise ValueError("Duplicate wayfinding selection.")
        seen.add(key)
    map_data = read_json(asset_path(manifest_path, data["map"]))
    constraints = scene_constraints(manifest_path, data, map_data)
    items, skipped = [], []
    for selection in plan.get("junctions", []):
        try:
            item = street_sign(map_data, selection, constraints, cfg)
            items.append(item)
            constraints["occupied"] = constraints["occupied"].union(Polygon(item["footprint"]).buffer(3))
        except ValueError as error:
            skipped.append(dict(selection=selection, reason=str(error)))
    for selection in plan.get("markers", []):
        items.append(wall_marker(manifest_path, data, map_data, selection, cfg))
    if not items:
        raise ValueError("No safe wayfinding instances: "+str(skipped))
    geometry = [signage_geometry(item, cfg) for item in items]
    count = sum(sum(len(face[1])-2 for face in surfaces) for surfaces in geometry)
    if count > cfg["triangle_budget"]:
        raise ValueError("Wayfinding geometry exceeds its triangle budget.")
    output.mkdir(parents=True, exist_ok=True)
    for relative in data["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "wayfinding"
    folder.mkdir()
    result = copy.deepcopy(data)
    views = []
    for i, (item, surfaces) in enumerate(zip(items, geometry)):
        relative = f"wayfinding/sign_{i}.gltf"
        export_gltf(surfaces, output / relative, batch_prefixes={name+"_": "Wayfinding_"+name for name in cfg["palette"]})
        item["scene"] = relative
        result.setdefault("visual_layers", []).append(dict(scene=relative, attribution="wayfinding/ATTRIBUTION.md",
            translation=[item["position"][0], item["base_y"], item["position"][1]]))
        tangent = item["blades"][0]["tangent"] if item["kind"] == "street_names" else item["tangent"]
        normal = np.array([tangent[1], -tangent[0]])
        p = np.asarray(item["position"])
        y = 3.2+item["base_y"] if item["kind"] == "street_names" else item["height_m"]
        for sign in (1, -1) if item["kind"] == "street_names" else (1,):
            camera = p+normal*sign*5
            sight = LineString([camera, p])
            if not sight.intersects(constraints["buildings"]):
                views.append(dict(name=f"wayfinding_{i}", position=[float(camera[0]), y-0.5, float(camera[1])],
                                  target=[float(p[0]), y, float(p[1])], fov=65))
                break
    (folder / "ATTRIBUTION.md").write_text(
        "# Original wayfinding kit\n\n"+map_data.get("attribution", "")+
        "\n\nStreet names derive from mapped names; shortened display names are recorded alongside originals. "
        "Unmapped demo labels and civic/parking markers are artist-authored. Placements and designs are "
        "not surveyed traffic signs, legal directions or drivable-access guidance. Lettering: "+FONT_CREDIT+
        " No logos, textures or photographs are used. All signs are visual-only, with no collision. "
        "Existing source restrictions remain; no redistribution approval is implied.\n", encoding="utf-8")
    shutil.copyfile(FONT_LICENSE_PATH, folder / "OFL.txt")
    report = dict(kind="ORIGINAL_VECTOR_WAYFINDING", source_manifest_sha256=digest(manifest_path),
                  instances=items, skipped=skipped, profile=cfg, triangles=count, collision_changed=False,
                  existing_geometry_changed=False, network_used=False, imagery_used=False, inference_ran=False,
                   lettering="Bundled OFL Barlow font outlines, capped local-coordinate meshes; no runtime font/texture dependency.")
    write_json(folder / "report.json", report)
    write_json(folder / "plan.json", plan)
    for path in folder.iterdir():
        result["files"]["wayfinding/"+path.name] = digest(path)
    result["wayfinding"] = "wayfinding/report.json"
    result["design_views"] = [*data.get("design_views", []), *views]
    result["name"] = data["name"].split(" / ")[0]+" / street wayfinding"
    result["credits"] = data.get("credits", "")+"\nWayfinding: mapped names, original visual signs; not surveyed traffic controls."
    result["redistribution_approved"] = False
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/wayfinding_profile.json")
    args = parser.parse_args()
    try:
        report = run(args.city, args.plan, args.output, args.profile)
        print(f"Wayfinding: {len(report['instances'])} assemblies / {report['triangles']} triangles; "
              f"{len(report['skipped'])} unsafe selections skipped. Collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

"""Offline, additive building life: window shades, entrances and recessed roof kit.

Source shells, map, collision and existing layers are never rewritten.
"""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, MultiPoint, Polygon, box

from tools.city_frontage import frontage_geometry
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, export_gltf, gltf_document, read_json, write_json
from tools.regularized_building import wall_features
from tools.sign_lettering import FONT_CREDIT, FONT_LICENSE_PATH, text_faces, text_width
from tools.visual_primitives import box_faces


def wall_label_faces(text, center_u, center_y, depth, height=0.18, maximum_width=None):
    """Readable from outside a CCW footprint: tangent runs left in the street view."""
    return [[[center_u-x, y, z] for x, y, z in reversed(face)]
            for face in text_faces(text, height, center_y, depth, maximum_width=maximum_width)]


def detail_geometry(building, report, obstacles=(), label_maximum_width=None, window_shades_only=False):
    """Deterministic capped primitives; all upper/roof detail stays below source height."""
    cfg = report["config"]
    ring = np.asarray(building["footprint"], dtype=float)[:, [0, 2]]
    polygon = Polygon(ring)
    height, levels = float(building["height_m"]), int(report["levels"])
    ground = min(cfg["ground_floor_height_m"], height*0.4)
    program = cfg.get("facade_program")
    if program in ("parking", "civic"):
        return [], []
    surfaces, records = [], []
    palette = dict(shade=[0.66, 0.64, 0.54], shade_cool=[0.43, 0.51, 0.52],
                   metal=[0.22, 0.26, 0.27], equipment=[0.52, 0.55, 0.52],
                   vent=[0.18, 0.23, 0.24], lamp=[0.87, 0.79, 0.56],
                   lettering=[0.89, 0.84, 0.69])

    def emit(faces, material, kind, transform=None, anchor=None):
        world = []
        for face in faces:
            points = []
            for x, y, z in face:
                if transform:
                    a, tangent, normal = transform
                    xz = a+tangent*x+normal*z
                    points.append([float(xz[0]), float(y), float(xz[1])])
                else:
                    points.append([float(x), float(y), float(z)])
            # (tangent, up, outward) is a mirrored basis.
            world.append(list(reversed(points)) if transform else points)
        points = np.asarray([p for face in world for p in face])
        if points[:, 1].min() < 0 or points[:, 1].max() > height:
            return False
        area = MultiPoint(points[:, [0, 2]]).convex_hull
        if any(area.intersects(obstacle) for obstacle in obstacles):
            return False
        for face in world:
            surfaces.append((f"{material}_{len(surfaces)}", face, palette[material], True))
        records.append(dict(kind=kind, material=material,
                            bounds_min=points.min(axis=0).tolist(),
                            bounds_max=points.max(axis=0).tolist(),
                            footprint=list(area.exterior.coords)))
        if anchor is not None:
            records[-1].update(anchor_id=anchor, kit_version=1, basis="artist_inferred")
        return True

    shade_count = 0
    for side, (a, b) in enumerate(zip(ring, np.roll(ring, -1, axis=0))):
        length = np.linalg.norm(b-a)
        tangent = (b-a)/length
        normal = np.array([tangent[1], -tangent[0]])
        basis = (a, tangent, normal)
        features = wall_features(length, height, levels,
                                 side in cfg.get("front_edges", [cfg["front_edge"]]), cfg)[0]
        side_shades = 0
        for index, f in enumerate(features):
            if (f["kind"] != "window" or f["bottom"] < ground or
                    shade_count >= 24 or side_shades >= 6):
                continue
            # Stable across Python processes; do not use the randomized hash().
            seed = hashlib.sha256(f"{building['id']}/{side}/{index}".encode()).digest()
            if seed[0] % 5:
                continue
            frame = cfg["frame_width_m"]+0.025
            left, right = f["left"]+frame, f["right"]-frame
            bottom, top = f["bottom"]+frame, f["top"]-frame
            width = right-left
            drop = (top-bottom)*(0.30 if seed[1] % 2 else 0.55)
            if width <= 0.1 or drop <= 0.12:
                continue
            depth = -cfg["window_inset_m"]+0.016
            role = "shade" if seed[2] % 3 else "shade_cool"
            anchor = f"{building['id']}/window-shade/{side}/{index}"
            if emit(box_faces([(left+right)/2, top-drop/2, depth], [width, drop, 0.012]),
                    role, "window_shade", basis, anchor):
                shade_count += 1
                side_shades += 1
                emit(box_faces([(left+right)/2, top-drop+0.018, depth+0.009],
                               [width, 0.025, 0.014]), "metal", "shade_bottom_rail", basis, anchor+"/rail")

    if window_shades_only:
        return surfaces, records

    # Use only an existing depressed roof: equipment never increases source height.
    parapet = cfg.get("parapet_height_m", 0)
    if parapet >= 0.4:
        safe = polygon.buffer(-1.0)
        centers = []
        if not safe.is_empty:
            p = safe.representative_point()
            centers = [(p.x, p.y), (p.x+3.0, p.y)]
        roof_y = height-parapet
        equipment_height = min(0.58, parapet-0.12)
        for x, z in centers:
            if not safe.covers(box(x-0.85, z-0.6, x+0.85, z+0.6)):
                continue
            emit(box_faces([x, roof_y+equipment_height/2+0.015, z],
                           [1.7, equipment_height, 1.2]), "equipment", "roof_equipment")
            # Horizontal grille strokes sit on top of the solid equipment housing.
            for offset in (-0.45, -0.15, 0.15, 0.45):
                emit(box_faces([x+offset, roof_y+equipment_height+0.023, z],
                               [0.075, 0.014, 0.86]), "vent", "roof_grille")

    # Existing finished frontages already have handles/awnings: do not double them.
    style_name = {"heritage_shopfront": "terracotta_shop", "framed_office": "office_lobby",
                  "warm_residential": "office_lobby"}.get(report.get("style"))
    if style_name and not report.get("frontage_pass"):
        styles = read_json(ROOT / "config/frontage_styles.json")["styles"]
        frontage_cfg = copy.deepcopy(cfg)
        frontage_cfg["front_edges"] = cfg.get("front_edges", [cfg["front_edge"]])
        geometry, _ = frontage_geometry(building, frontage_cfg, styles[style_name], obstacles)
        surfaces.extend(geometry)
        records.append(dict(kind="entrance_kit", style=style_name, faces=len(geometry)))
        side = cfg["front_edge"]
        a, b = ring[side], ring[(side+1) % len(ring)]
        length = np.linalg.norm(b-a)
        tangent = (b-a)/length
        normal = np.array([tangent[1], -tangent[0]])
        basis = (a, tangent, normal)
        features = wall_features(length, height, levels, True, cfg)[0]
        door = next((f for f in features if f["kind"] == "door"), None)
        if door:
            center = (door["left"]+door["right"])/2
            for u in (door["left"]-0.30, door["right"]+0.30):
                emit(box_faces([u, 2.25, 0.12], [0.18, 0.40, 0.18]),
                     "metal", "entrance_lamp_housing", basis)
                emit(box_faces([u, 2.25, 0.218], [0.12, 0.27, 0.028]),
                     "lamp", "entrance_lamp_face", basis)
            label = {"heritage_shopfront": "MARKET", "framed_office": "OFFICES",
                     "warm_residential": "RESIDENCES"}[report["style"]]
            # Generic use labels, not invented real businesses, brands or addresses.
            if report["style"] == "heritage_shopfront":
                # Put retail text on the valance, not behind its solid canopy.
                depth = styles[style_name]["canopy_depth_m"]
                emit(box_faces([center, 2.89, depth+0.085],
                               [text_width(label, 0.12)+0.12, 0.17, 0.02]),
                     "metal", "entrance_label_backing", basis)
                faces = wall_label_faces(label, center, 2.89,
                                         depth+0.105, 0.12, maximum_width=label_maximum_width)
            else:
                faces = wall_label_faces(label, center, ground-0.75, 0.165,
                                         maximum_width=label_maximum_width)
            emit(faces, "lettering", "generic_entrance_label", basis)
    return surfaces, records


def run(manifest_path, output, acknowledge=False):
    if not acknowledge:
        raise ValueError("--allow-private-design is required for inferred building detail.")
    manifest_path, output = Path(manifest_path), Path(output)
    manifest = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Output must be separate from the source city.")
    if manifest.get("building_details"):
        raise ValueError("Building details already applied; choose the previous package.")
    data = read_json(asset_path(manifest_path, manifest["map"]))
    buildings = {b["id"]: b for b in data["buildings"]}
    surfaces, reports = [], []
    for entry in manifest["visual_overrides"]:
        if not entry.get("building_id"):
            continue
        relative = (Path(entry["scene"]).parent / "design.json").as_posix()
        if relative not in manifest["files"]:
            continue
        report = read_json(asset_path(manifest_path, relative))
        if "config" not in report:
            continue
        building = copy.deepcopy(buildings[entry["building_id"]])
        building["properties"]["building:levels"] = str(report["levels"])
        obstacles = [Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(0.08)
                     for b in buildings.values() if b["id"] != building["id"]]
        obstacles += [LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+0.15)
                      for r in data["roads"]]
        obstacles += [Polygon(np.asarray(t)[:, [0, 2]]) for t in data.get("water", {}).get("triangles", [])]
        geometry, details = detail_geometry(building, report, obstacles)
        if geometry:
            surfaces.extend(geometry)
            reports.append(dict(building_id=building["id"], source_report_sha256=digest(source/relative),
                                details=details))
    if not surfaces:
        raise ValueError("No eligible reusable buildings for detailing.")
    triangles = sum(len(points)-2 for _, points, _, _ in surfaces)
    if triangles > 30000:
        raise ValueError("Building details exceed the 30,000 triangle budget.")
    output.mkdir(parents=True, exist_ok=True)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    result = copy.deepcopy(manifest)
    folder = output / "building_details"
    folder.mkdir()
    batched, prefixes, material_roles = [], {}, {}
    for i, (source_role, points, color, smooth) in enumerate(surfaces):
        role = "Detail_"+"_".join(str(round(v, 5)).replace(".", "_") for v in color)
        material_roles.setdefault(role, set()).add(source_role.rsplit("_", 1)[0])
        prefixes[role+"_"] = role
        batched.append((role+"_"+str(i), points, color, smooth))
    export_gltf(batched, folder/"details.gltf", batch_prefixes=prefixes, material_roles=material_roles)
    summary = dict(kind="ARTIST_INFERRED_ADDITIVE_BUILDING_DETAILS",
                   source_manifest_sha256=digest(manifest_path), buildings=reports,
                   added_triangles=triangles, collision_changed=False, source_shells_changed=False,
                   network_used=False, imagery_used=False, inference_ran=False, redistribution_approved=False)
    write_json(folder/"report.json", summary)
    (folder/"ATTRIBUTION.md").write_text(
        "# Original building-life detail kit\n\n"+data.get("attribution", "")+
        "\n\nWindow shades, rooftop equipment, entrance lamps, canopies, door fittings and generic "
        "use labels are artist-inferred, not photographed or surveyed. Lamps are coloured geometry, "
        "not runtime lights. Roof kit remains below source height. Original shells and collision "
        "are unchanged. Lettering: "+FONT_CREDIT+
        " Original attribution and redistribution restrictions remain.\n", encoding="utf-8")
    shutil.copyfile(FONT_LICENSE_PATH, folder/"OFL.txt")
    for name in ("details.gltf", "report.json", "ATTRIBUTION.md", "OFL.txt"):
        result["files"]["building_details/"+name] = digest(folder/name)
    result.setdefault("visual_layers", []).append(dict(scene="building_details/details.gltf",
        attribution="building_details/ATTRIBUTION.md", translation=[0, 0, 0]))
    result["building_details"] = "building_details/report.json"
    result["name"] = manifest["name"].split(" / ")[0]+" / building life"
    result["credits"] = manifest.get("credits", "")+"\nBuilding life: original artist-inferred window, entrance and rooftop kit."
    result["redistribution_approved"] = False
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return summary


SHADE_ROLES = {role: {role} for role in ("shade_cool", "shade", "metal")}


def shade_document(geometry):
    return gltf_document(geometry, batch_prefixes={role+"_": role for role in SHADE_ROLES},
                         material_roles=SHADE_ROLES)


def shade_placement(manifest_path, entry, building, report):
    from tools.city_elevation import embedded_buffers
    from tools.city_facade_relief import indexed_geometry
    from tools.city_surface_materials import eligible
    from tools.regularized_building import build as shell_build, gltf_document as shell_document
    from tools.scenery_materials import gltf_data

    building = copy.deepcopy(building)
    points = np.asarray(building["footprint"], dtype=float)
    if not np.allclose(points[:, 1], points[0, 1]):
        raise ValueError("Non-rigid support requires review.")
    for p in building["footprint"]:
        p[1] = 0
    building["properties"]["building:levels"] = str(report["levels"])
    inherited = gltf_data(asset_path(manifest_path, entry["scene"]))
    if inherited.get("asset", {}).get("generator") != "Open Corners regularized architectural approximation":
        raise ValueError("Unrecognized shell owner; preserve it for review.")
    for mesh in inherited["meshes"]:
        for primitive in mesh["primitives"]:
            material = inherited["materials"][primitive["material"]]
            if material.get("name") == "window" and (
                    not eligible(material) or "COLOR_0" in primitive["attributes"]):
                raise ValueError("Authored window textures/materials require manual review.")
    vertices, faces, materials, generated = shell_build(building, report["config"])
    reference = shell_document(vertices, faces, materials, report["config"])
    expected = indexed_geometry(reference, embedded_buffers(reference))
    actual = indexed_geometry(inherited, embedded_buffers(inherited))
    if (actual.keys() != expected.keys() or any(
            actual[k].shape != expected[k].shape or
            not np.allclose(actual[k], expected[k], atol=.001, rtol=0) for k in actual)):
        raise ValueError("Existing shell differs from the shared recipe; review required.")
    geometry, records = detail_geometry(building, report, window_shades_only=True)
    center = np.asarray([generated["source_center_xz"][0], 0, generated["source_center_xz"][1]])
    geometry = [(name, (np.asarray(face)-center).tolist(), color, inferred)
                for name, face, color, inferred in geometry]
    translation = entry.get("translation", [0, 0, 0])
    delta = np.asarray(translation)-center
    for row in records:
        row["bounds_min"] = (np.asarray(row["bounds_min"])+delta-.002).tolist()
        row["bounds_max"] = (np.asarray(row["bounds_max"])+delta+.002).tolist()
        row["footprint"] = (np.asarray(row["footprint"])+delta[[0, 2]]).tolist()
        row["support"] = dict(basis="verified rigid shared shell", translation=translation)
    return geometry, records, [center[0], points[0, 1], center[2]]


def extend_window_shades(manifest_path, output):
    """Append the existing shade kit on verified, previously undecorated rigid shells."""
    from tools.scenery_materials import audit

    manifest_path, output = Path(manifest_path), Path(output)
    city = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Window-shade output must be new and separate.")
    excluded = set()
    previous_triangles = 0
    for field in ("building_details", "window_shades"):
        if city.get(field):
            previous = read_json(asset_path(manifest_path, city[field]))
            excluded.update(r["building_id"] for r in previous.get("buildings", []))
            if field == "window_shades":
                previous_triangles = previous.get("triangles", previous["added_triangles"])
    data = read_json(asset_path(manifest_path, city["map"]))
    buildings = {b["id"]: b for b in data["buildings"]}
    jobs, skipped = [], []
    triangles = 0
    for entry in sorted(city["visual_overrides"], key=lambda e: e.get("building_id", "")):
        identity = entry.get("building_id")
        relative = (Path(entry["scene"]).parent / "design.json").as_posix()
        reason = None
        if identity in excluded:
            reason = "Existing building-life/shade placements protected."
        elif identity not in buildings or relative not in city["files"]:
            reason = "No inspectable shared design and source building."
        if reason:
            skipped.append(dict(building_id=identity, reason=reason))
            continue
        report = read_json(asset_path(manifest_path, relative))
        if "config" not in report:
            skipped.append(dict(building_id=identity, reason="Not a shared regularized shell."))
            continue
        try:
            geometry, records, _ = shade_placement(manifest_path, entry, buildings[identity], report)
        except ValueError as error:
            skipped.append(dict(building_id=identity, reason=str(error)))
            continue
        if not geometry:
            skipped.append(dict(building_id=identity, reason="No eligible upper panes in the bounded shade kit."))
            continue
        added = sum(len(face)-2 for _, face, _, _ in geometry)
        if previous_triangles+triangles+added > 10000:
            skipped.append(dict(building_id=identity, reason="Cumulative 10,000-triangle shade budget exhausted."))
            continue
        triangles += added
        translation = entry.get("translation", [0, 0, 0])
        jobs.append(dict(building_id=identity, geometry=geometry, details=records,
                         translation=translation, source_report_sha256=digest(source / relative)))
    if not jobs:
        raise ValueError("No eligible undecorated verified shells; existing placements preserved.")
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = "building_details/shades/"+digest(manifest_path)[:16]
    (output / folder).mkdir(parents=True)
    attribution = folder+"/ATTRIBUTION.md"
    (output / attribution).write_text(
        "Original shared window-shade kit: inferred opaque canvas panels and metal rails, "
        "not observed interiors or occupancy. No collision, lights, animation or access "
        "changes. Existing assets and terrain retained.\n", encoding="utf-8")
    rows = []
    for job in jobs:
        name = hashlib.sha256(job["building_id"].encode()).hexdigest()[:20]
        scene = folder+"/"+name+".gltf"
        write_json(output / scene, shade_document(job["geometry"]))
        city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=attribution,
                                                        translation=job["translation"]))
        rows.append({k: v for k, v in job.items() if k != "geometry"} | dict(scene=scene))
    summary = dict(schema_version=1, kind="ADDITIVE_SHARED_WINDOW_SHADES",
                   source_manifest_sha256=digest(manifest_path), buildings=rows, skipped=skipped,
                   added_triangles=triangles, triangles=previous_triangles+triangles,
                   collision_changed=False, map_changed=False,
                   inherited_assets_preserved=True, network_used=False,
                   automatic_pipeline_adapter="review_required_explicit_existing_shells_only")
    if city.get("window_shades"):
        previous = read_json(asset_path(manifest_path, city["window_shades"]))
        summary["buildings"] = previous["buildings"]+rows
        summary["previous_report"] = city["window_shades"]
    write_json(output / folder / "report.json", summary)
    for path in (output / folder).iterdir():
        city["files"][folder+"/"+path.name] = digest(path)
    city["window_shades"] = folder+"/report.json"
    write_json(output / "city.json", city)
    coverage = audit(output / "city.json", inherited_scenes=set(city["files"]))
    path = folder+"/scenery_finish.json"
    write_json(output / path, coverage)
    city["files"][path] = digest(output / path)
    city["scenery_finish"] = path
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-design", action="store_true")
    parser.add_argument("--extend-window-shades", action="store_true",
                        help="Append only upper-window shades to verified undecorated shared shells.")
    args = parser.parse_args()
    try:
        if args.extend_window_shades and not args.allow_private_design:
            raise ValueError("--allow-private-design is required for inferred window shades.")
        report = (extend_window_shades(args.city, args.output) if args.extend_window_shades else
                  run(args.city, args.output, args.allow_private_design))
        print(f"Building details: {len(report['buildings'])} buildings, {report['added_triangles']} triangles.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

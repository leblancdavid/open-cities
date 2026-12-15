"""Build original shop/entrance variety into a NEW designed city package.

Offline, data-only, no imagery or new collision. Existing approved shells without
a reusable design report are intentionally retained rather than guessed.
"""
import argparse
import copy
from pathlib import Path
import re
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon

from tools.city_package import asset_path, digest, validate
from tools.city_design import street_camera
from tools.reconstruct import ROOT, gltf_document, read_json, write_json
from tools.regularized_building import build, export, wall_features


def validate_style(style):
    if style.get("layout") not in ("retail", "gallery", "lobby") or style.get("canopy") not in ("striped", "entrance"):
        raise ValueError("Invalid frontage style.")
    depth = style.get("canopy_depth_m")
    if isinstance(depth, bool) or not isinstance(depth, (int, float)) or not 0.4 <= depth <= 1:
        raise ValueError("Invalid canopy depth.")
    for name in ("accent", "secondary", "metal", "glass"):
        color = np.asarray(style.get(name), dtype=float)
        if color.shape != (3,) or not np.isfinite(color).all() or (color < 0).any() or (color > 1).any():
            raise ValueError("Invalid frontage color.")


def street_edges(building, roads, primary):
    """Select outward road-facing walls, not courtyard or party walls."""
    ring = np.asarray(building["footprint"])[:, [0, 2]]
    polygon = Polygon(ring)
    fronts = {primary} if primary is not None else set()
    for i, (a, b) in enumerate(zip(ring, np.roll(ring, -1, axis=0))):
        length = np.linalg.norm(b-a)
        if length < 4:
            continue
        normal = np.array([(b-a)[1], -(b-a)[0]])/length
        midpoint = (a+b)/2
        for road in roads:
            line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
            nearest = np.array(line.interpolate(line.project(Point(midpoint))).coords[0])
            delta = nearest-midpoint
            distance = np.linalg.norm(delta)
            if (distance <= float(road["width_m"])/2+12 and
                    normal @ delta > distance*0.65 and
                    not LineString([midpoint+normal*0.2, nearest]).intersects(polygon)):
                fronts.add(i)
                break
    return sorted(fronts)


def frontage_geometry(building, cfg, style, obstacles=()):
    """Closed shallow boxes, aligned to actual shell opening coordinates."""
    validate_style(style)
    ring = np.asarray(building["footprint"])[:, [0, 2]]
    height = float(building["height_m"])
    levels = int(building["properties"]["building:levels"])
    ground = min(cfg["ground_floor_height_m"], height*0.4)
    surfaces, details = [], []
    palette = {k: style[k] for k in ("accent", "secondary", "metal")}
    palette["stone"] = cfg["palette"]["trim"]
    for side in cfg["front_edges"]:
        a, b = ring[side], ring[(side+1) % len(ring)]
        length = np.linalg.norm(b-a)
        tangent = (b-a)/length
        normal = np.array([tangent[1], -tangent[0]])
        features, _, _ = wall_features(length, height, levels, True, cfg)
        ground_features = [f for f in features if f["kind"] in ("door", "window") and f["top"] < ground]
        boxes = []

        def box(center, size, material):
            x, y, z = center
            w, h, d = np.asarray(size)/2
            vertices = [[x-w, y-h, z-d], [x+w, y-h, z-d], [x+w, y-h, z+d], [x-w, y-h, z+d],
                        [x-w, y+h, z-d], [x+w, y+h, z-d], [x+w, y+h, z+d], [x-w, y+h, z+d]]
            world = []
            for u, v, depth in vertices:
                xz = a+tangent*u+normal*depth
                world.append([float(xz[0]), float(v), float(xz[1])])
            footprint = Polygon(np.asarray(world)[[0, 1, 2, 3]][:, [0, 2]])
            if any(footprint.intersects(obstacle) for obstacle in obstacles):
                return False
            # Basis (tangent, up, outward) is mirrored in Godot's X/Z plane;
            # reverse the usual local outward winding when mapping to world.
            for ids in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
                surfaces.append((f"{material}_{len(surfaces)}", [world[i] for i in ids], palette[material], True))
            boxes.append(dict(center=list(map(float, center)), size=list(map(float, size)), material=material))
            return True

        for index, f in enumerate(ground_features):
            left, right = f["left"]+cfg["frame_width_m"], f["right"]-cfg["frame_width_m"]
            bottom, top = f["bottom"]+cfg["frame_width_m"], f["top"]-cfg["frame_width_m"]
            u, width = (left+right)/2, right-left
            is_door = f["kind"] == "door"
            # Slim framing overlays the inset pane without hiding the shell bevel.
            for x in (left, right):
                box([x, (bottom+top)/2, 0.045], [0.055, top-bottom, 0.07], "metal")
            transom = top-0.48
            box([u, transom, 0.045], [width, 0.055, 0.07], "metal")
            box([u, (bottom+transom)/2, 0.045], [0.055, transom-bottom, 0.07], "metal")
            if is_door:
                # Paired pull handles and kick plates make the entrance legible.
                for x in (u-0.12, u+0.12):
                    box([x, 1.12, 0.12], [0.035, 0.38, 0.045], "secondary")
                box([u, bottom+0.11, 0.045], [width, 0.18, 0.065], "metal")
                box([u, 0.145, 0.10], [width+0.2, 0.035, 0.24], "stone")
            elif style["layout"] == "gallery":
                box([u, bottom+0.32, 0.018], [width*0.72, 0.065, 0.035], "secondary")
            # Original blank fascia panel with a simple geometric medallion;
            # never a fabricated real business name/logo.
            if style["layout"] != "lobby":
                box([u, ground-0.75, 0.10], [width+0.14, 0.38, 0.09], "accent")
                box([u-width*0.32, ground-0.75, 0.155], [0.13, 0.17, 0.025], "secondary")
                box([u+0.12, ground-0.75, 0.155], [width*0.38, 0.035, 0.025], "secondary")
            canopy = style["canopy"] == "striped" and index % 2 == 0 or is_door
            if canopy:
                depth = style["canopy_depth_m"]
                canopy_width = min(length*0.9, width+0.42)
                if style["canopy"] == "striped":
                    # Short horizontal fabric strips and valance, all capped.
                    for stripe in range(7):
                        sw = canopy_width/7
                        x = u-canopy_width/2+(stripe+0.5)*sw
                        material = "accent" if stripe % 2 == 0 else "secondary"
                        box([x, 2.98, depth/2+0.06], [sw, 0.07, depth], material)
                        box([x, 2.89, depth+0.025], [sw, 0.18, 0.07], material)
                else:
                    box([u, 3.02, depth/2+0.06], [canopy_width+0.24, 0.13, depth], "metal")
                    box([u, 2.99, depth+0.06], [canopy_width+0.24, 0.06, 0.035], "secondary")
                # Two wall-mounted brackets; nothing standing on the sidewalk.
                for x in (u-canopy_width*0.36, u+canopy_width*0.36):
                    box([x, 2.78, 0.10], [0.055, 0.4, 0.13], "metal")
            details.append(dict(side=side, kind=f["kind"], center_u_m=float(u), width_m=float(width), canopy=canopy))
        details.append(dict(side=side, closed_boxes=boxes))
    return surfaces, details


def frontage_obstacles(building_id, map_data):
    """Shallow overlays must not project into neighbouring buildings, roads or water."""
    return ([Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(0.08)
             for b in map_data["buildings"] if b["id"] != building_id] +
            [LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+0.15)
             for r in map_data["roads"]] +
            [Polygon(np.asarray(t)[:, [0, 2]]) for t in map_data.get("water", {}).get("triangles", [])])


def frontage_document(geometry):
    # Keep independent storefront palettes separate, including their semantic roles.
    batched, prefixes, material_roles = [], {}, {}
    for i, (source_role, points, color, smooth) in enumerate(geometry):
        role = "Frontage_"+re.sub("[^0-9A-Za-z]", "_", "_".join(map(str, color)))
        material_roles.setdefault(role, set()).add(source_role.rsplit("_", 1)[0])
        prefixes[role+"_"] = role
        batched.append((role+"_"+str(i), points, color, smooth))
    return gltf_document(batched, batch_prefixes=prefixes, material_roles=material_roles)


def run(manifest_path, output, acknowledge=False):
    if not acknowledge:
        raise ValueError("--allow-private-design is required for artist-inferred frontage changes.")
    manifest_path, output = Path(manifest_path), Path(output)
    manifest = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty frontage output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Frontage output must be separate from source.")
    map_data = read_json(asset_path(manifest_path, manifest["map"]))
    styles = read_json(ROOT / "config/frontage_styles.json")["styles"]
    for style in styles.values():
        validate_style(style)
    buildings = {b["id"]: b for b in map_data["buildings"]}
    choices = {"brick_retail": ["terracotta_shop", "ochre_shop"], "light_storefront": ["cream_gallery", "terracotta_shop"],
               "modern_office": ["office_lobby"]}
    counts, jobs = {}, []
    for entry in manifest["visual_overrides"]:
        if "building_id" not in entry:
            continue
        report_relative = str(Path(entry["scene"]).parent / "design.json").replace("\\", "/")
        if report_relative not in manifest["files"]:
            continue
        old = read_json(asset_path(manifest_path, report_relative))
        if old.get("style") not in choices:
            continue
        if old.get("frontage_pass"):
            raise ValueError("Frontage pass already applied; choose the previous approved package.")
        building = copy.deepcopy(buildings[entry["building_id"]])
        cfg = copy.deepcopy(old["config"])
        cfg["front_edges"] = street_edges(building, map_data["roads"], cfg["front_edge"])
        number = counts.get(old["style"], 0)
        counts[old["style"]] = number+1
        style_name = choices[old["style"]][number % len(choices[old["style"]])]
        style = styles[style_name]
        cfg["frontage_layout"] = style["layout"]
        cfg["palette"]["door"] = style["glass"]
        building["properties"]["building:levels"] = old["levels"]
        vertices, faces, materials, report = build(building, cfg)
        geometry, details = frontage_geometry(building, cfg, style, frontage_obstacles(building["id"], map_data))
        report.update(kind="ARTIST_DESIGNED_FRONTAGE_NOT_SURVEYED", style=old["style"], config=cfg,
                      building_id=building["id"], frontage_pass=style_name, details=details,
                      source_report_sha256=digest(asset_path(manifest_path, report_relative)),
                      source_height_m=old["source_height_m"], source_height_basis=old["source_height_basis"],
                      collision_changed=False, network_used=False, imagery_used=False, inference_ran=False)
        jobs.append((entry, report_relative, cfg, vertices, faces, materials, report, geometry))
    if not jobs:
        raise ValueError("No reusable designed building shells found in this package.")
    if sum(len(job[-1])*2 for job in jobs) > 30000:
        raise ValueError("Frontage kit exceeds 30,000 additive triangles; split the city into smaller passes.")
    output.mkdir(parents=True, exist_ok=True)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    result = copy.deepcopy(manifest)
    all_geometry, reports = [], []
    for entry, relative, cfg, vertices, faces, materials, report, geometry in jobs:
        export(vertices, faces, materials, cfg, output / entry["scene"])
        write_json(output / relative, report)
        for path in (entry["scene"], relative):
            result["files"][path] = digest(output / path)
        all_geometry.extend(geometry)
        reports.append(dict(building_id=entry["building_id"], style=report["frontage_pass"],
                            fronts=cfg["front_edges"], openings=sum("kind" in d for d in report["details"])))
        view = street_camera(buildings[entry["building_id"]], cfg["front_edge"], list(buildings.values()))
        if view:
            view["position"][1] = 2.2
            view["target"][1] = 2.2
            view["name"] = "entrance_"+re.sub(r"[^A-Za-z0-9_]", "_", entry["building_id"])
            result.setdefault("design_views", []).append(view)
    folder = output / "frontage"
    folder.mkdir()
    write_json(folder / "details.gltf", frontage_document(all_geometry))
    (folder / "ATTRIBUTION.md").write_text(
        "# Original artist-designed frontage kit\n\n"+map_data.get("attribution", "")+
        "\n\nSource OSM footprint/height retained. Glazing, entrance positions, doors, handles, "
        "mullions, awnings, canopies and abstract fascia motifs are invented, not surveyed. "
        "No real business names/logos or new imagery. Visual-only; no added collision or interiors. "
        "Original source attribution and redistribution restrictions remain in force.\n", encoding="utf-8")
    summary = dict(kind="ARTIST_DESIGNED_FRONTAGE_VARIETY", source_manifest_sha256=digest(manifest_path),
                   buildings=reports, added_triangles=len(all_geometry)*2, collision_changed=False,
                   imagery_used=False, network_used=False, inference_ran=False, redistribution_approved=False)
    write_json(folder / "report.json", summary)
    for path in ("details.gltf", "ATTRIBUTION.md", "report.json"):
        relative = "frontage/"+path
        result["files"][relative] = digest(output / relative)
    result.setdefault("visual_layers", []).append(dict(scene="frontage/details.gltf", attribution="frontage/ATTRIBUTION.md",
                                                      translation=[0, 0, 0]))
    result["frontage"] = "frontage/report.json"
    result["redistribution_approved"] = False
    result["credits"] = manifest.get("credits", "")+"\nEntrances / storefront kit: original artist-designed, not surveyed."
    result["name"] = manifest["name"].split(" / ")[0]+" / frontage variety"
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-design", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.city, args.output, args.allow_private_design)
        print(f"Frontage variety: {len(result['buildings'])} buildings, {result['added_triangles']} additive triangles.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

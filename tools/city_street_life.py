"""Offline recessed shop-display vignettes and restrained, visual-only street wear."""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import unary_union

from tools.city_finish import existing_prop_footprints, gltf_triangles
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import export_gltf, read_json, write_json
from tools.regularized_building import wall_features
from tools.river_layout import network, triangles, upward
from tools.visual_primitives import box_faces, ellipsoid_faces


PALETTE = dict(backing=[.17, .23, .24], shelf=[.43, .35, .26], paper=[.72, .68, .56],
               ochre=[.59, .43, .26], teal=[.26, .43, .42], coral=[.56, .32, .26],
               metal=[.25, .28, .29], seam=[.235, .245, .25], patch=[.30, .305, .31],
               cover=[.29, .31, .32], slot=[.17, .20, .21], dirt=[.255, .26, .26])


def batch_export(surfaces, path):
    export_gltf(surfaces, path, batch_prefixes={role+"_": "StreetLife_"+role for role in PALETTE})


def display_geometry(building, report, obstacles=(), max_displays=4):
    """Opaque shallow vignettes in the lower panes, never hidden behind opaque glass."""
    lowrise = report.get("generator") == "lowrise" and report.get("layout") == "shop"
    if report.get("generator") == "lowrise" and not lowrise:
        return [], []
    cfg = (dict(frontage_layout="retail", front_edge=report["front_edge"], frame_width_m=.07,
                ground_floor_height_m=building["height_m"], window_inset_m=.08)
           if lowrise else report["config"])
    if cfg.get("frontage_layout") not in ("retail", "gallery"):
        return [], []
    ring = np.asarray(building["footprint"], dtype=float)[:, [0, 2]]
    height = float(building["height_m"])
    ground = height/report["levels"] if lowrise else min(cfg["ground_floor_height_m"], height*.4)
    surfaces, displays = [], []
    fronts = cfg.get("front_edges", [cfg["front_edge"]])
    # Primary street first, then other already-authored frontage faces.
    fronts = [cfg["front_edge"]]+[side for side in fronts if side != cfg["front_edge"]]
    for side in fronts:
        a, b = ring[side], ring[(side+1) % len(ring)]
        tangent = (b-a)/np.linalg.norm(b-a)
        normal = np.array([tangent[1], -tangent[0]])
        features = ([dict(kind=o["kind"], left=o["center_u_m"]-o["width_m"]/2,
                          right=o["center_u_m"]+o["width_m"]/2, bottom=o["bottom"], top=o["top"])
                     for o in report["openings"] if o["side"] == side]
                    if lowrise else wall_features(np.linalg.norm(b-a), height, report["levels"], True, cfg)[0])
        for feature in features:
            if len(displays) >= max_displays:
                break
            if feature["kind"] != "window" or feature["top"] >= ground:
                continue
            frame = cfg["frame_width_m"]+.09
            left, right = feature["left"]+frame, feature["right"]-frame
            bottom = feature["bottom"]+frame
            # Keep the inherited transom and central mullion fully exposed.
            top = feature["top"]-cfg["frame_width_m"]-.57
            if right-left < 1.4 or top-bottom < .75 or cfg["window_inset_m"] < .075:
                continue
            width, mid = right-left, (left+right)/2
            depth = .046 if lowrise else -cfg["window_inset_m"]
            local, records = [], []

            def emit(faces, role):
                for face in faces:
                    local.append((role+"_"+str(len(local)),
                                  [[float(u), float(y), float(d)] for u, y, d in face],
                                  PALETTE[role], True))

            def block(center, size, role):
                emit(box_faces(center, size), role)
                records.append(dict(center=list(center), size=list(size), role=role))

            anchor = a+tangent*mid-np.asarray(Polygon(ring).centroid.coords[0])
            identity = f"{building['id']}:{anchor[0]:.4f}:{anchor[1]:.4f}:{normal[0]:.4f}:{normal[1]:.4f}:{bottom:.3f}:{top:.3f}"
            anchor_hash = hashlib.sha256(identity.encode()).hexdigest()
            theme_index = int(anchor_hash[:8], 16) % 3 if lowrise else len(displays) % 3
            theme = ["books", "ceramics", "prints"][theme_index]
            # Leave a clear central strip and glass border, including the original reflection.
            panes = [(left+.045, mid-.09), (mid+.09, right-.045)]
            for pane_index, (lo, hi) in enumerate(panes):
                pw, center = hi-lo, (lo+hi)/2
                block([center, (bottom+top)/2, depth+.016], [pw, top-bottom, .018], "backing")
                if theme == "books":
                    for row in range(2):
                        y = bottom+.14+row*(top-bottom)*.40
                        block([center, y, depth+.033], [pw-.06, .045, .025], "shelf")
                        for book in range(4):
                            u = lo+.13+(pw-.26)*(book+.5)/4
                            bh = .21+.055*((book+pane_index) % 3)
                            block([u, y+.03+bh/2, depth+.047],
                                  [max(.06, min(.15, pw/7)), bh, .020],
                                  ["ochre", "teal", "coral", "paper"][book])
                elif theme == "ceramics":
                    y = bottom+.23
                    block([center, y, depth+.033], [pw-.06, .05, .025], "shelf")
                    for jar in range(2):
                        u = lo+pw*(.30+.4*jar)
                        radius = min(.15, pw*.15)
                        emit(ellipsoid_faces([u, y+.20, depth+.048],
                                             [radius, .16+.025*jar, .012], 8, 4),
                             "teal" if jar else "ochre")
                    block([center, top-.24, depth+.034], [pw*.54, .25, .025], "paper")
                    block([center, top-.24, depth+.050], [pw*.28, .055, .012], "coral")
                else:
                    block([center, (bottom+top)/2, depth+.035], [pw*.74, (top-bottom)*.72, .025], "paper")
                    block([center-pw*.09, bottom+(top-bottom)*.59, depth+.053],
                          [pw*.35, (top-bottom)*.20, .012], "teal")
                    block([center+pw*.10, bottom+(top-bottom)*.35, depth+.053],
                          [pw*.27, (top-bottom)*.16, .012], "ochre")
            world = []
            for name, face, color, inferred in local:
                points = [[float((a+tangent*u+normal*d)[0]), y,
                           float((a+tangent*u+normal*d)[1])] for u, y, d in face]
                world.append((name, list(reversed(points)), color, inferred))
            points = np.asarray([p for _, face, _, _ in world for p in face])
            envelope = MultiPoint(points[:, [0, 2]]).convex_hull
            if any(envelope.intersects(obstacle) for obstacle in obstacles):
                continue
            surfaces.extend(world)
            displays.append(dict(building_id=building["id"], side=side, theme=theme,
                                 anchor_id="storefront_display/"+anchor_hash[:20],
                                 kit="storefront_displays", kit_version=1, placement="artist_inferred",
                                 choice_basis="stable_opening_id" if lowrise else "legacy_per_build_sequence",
                                 support=dict(kind="window_pane", bottom_y=float(bottom), top_y=float(top)),
                                 mode="opaque_mounted_vignette" if lowrise else "opaque_recessed_vignette",
                                 bounds_min=points.min(0).tolist(), bounds_max=points.max(0).tolist(),
                                 pane_bounds=[float(left), float(bottom), float(right), float(top)],
                                 depth_range=[float(depth+.007), float(depth+.060)],
                                 local_boxes=records, footprint=list(envelope.exterior.coords)[:-1],
                                 camera=dict(position=[float((a+tangent*mid+normal*7)[0]), 1.6,
                                                       float((a+tangent*mid+normal*7)[1])],
                                             target=[float((a+tangent*mid)[0]), 1.6, float((a+tangent*mid)[1])],
                                             fov=55)))
        if len(displays) >= max_displays:
            break
    return surfaces, displays


def flat_street_masks(city_path, city, data):
    entries = [entry for entry in city["visual_overrides"] if any(
        name == "mapped_roads" or name.startswith("road_") for name in entry["original_visual_names"])]
    if len(entries) != 1:
        raise ValueError("Street life requires one reusable finished street mesh.")
    scene = asset_path(city_path, entries[0]["scene"])
    faces = [np.asarray(face) for face in gltf_triangles(scene, "asphalt")]
    flat = [face for face in faces if np.ptp(face[:, 1]) < .002 and abs(np.mean(face[:, 1])-.025) < .005]
    if not flat:
        raise ValueError("No supported flat asphalt for street details.")
    asphalt = unary_union([Polygon(face[:, [0, 2]]) for face in flat])
    marking = unary_union([Polygon(np.asarray(face)[:, [0, 2]])
                           for role in ("white", "yellow") for face in gltf_triangles(scene, role)])
    graph = network([dict(id=r["id"], points=np.asarray(r["centerline"])[:, [0, 2]].tolist(),
                          properties=r.get("properties", {})) for r in data["roads"]])
    junctions = unary_union([Point(p).buffer(11) for p, edges in graph.items() if len(edges) >= 3])
    elevated = []
    for road in data["roads"]:
        points = np.asarray(road["centerline"])
        if road.get("is_bridge") or not np.allclose(points[:, 1], .025, atol=.005):
            elevated.append(LineString(points[:, [0, 2]]).buffer(road["width_m"]/2+3))
    buildings = unary_union([Polygon(np.asarray(b["footprint"])[:, [0, 2]]) for b in data["buildings"]])
    water = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in data.get("water", {}).get("triangles", [])])
    protected = unary_union([marking.buffer(.28), junctions, unary_union(elevated),
                              existing_prop_footprints(city_path, city).buffer(.4),
                              buildings.buffer(.5), water.buffer(1)])
    # Exclude inherited driveways, sidewalks, curbs and water by requiring actual asphalt.
    return dict(asphalt=asphalt, protected=protected, allowed=asphalt.buffer(-.10).difference(protected),
                surface_y=float(np.median([face[:, 1].mean() for face in flat])))


def road_rectangle(center, tangent, length, width):
    normal = np.array([tangent[1], -tangent[0]])
    return Polygon([center+tangent*u+normal*v for u, v in
                    [(-length/2, -width/2), (length/2, -width/2),
                     (length/2, width/2), (-length/2, width/2)]])


def street_geometry(data, masks, origin):
    """Small, separated details; never overwrite source asphalt or marking arrays."""
    surfaces, records = [], []
    counts = dict(patch=0, cover=0, drain=0, dirt=0)
    budgets = dict(patch=8, cover=8, drain=12, dirt=40)
    occupied = unary_union([])
    y = masks["surface_y"]+.022

    def area_faces(area, role, level):
        for triangle in triangles(area):
            surfaces.append((role+"_"+str(len(surfaces)), upward([[x, level, z] for x, z in triangle]),
                             PALETTE[role], True))

    candidates = []
    for road in data["roads"]:
        points = np.asarray(road["centerline"])
        if road.get("is_bridge") or not np.allclose(points[:, 1], .025, atol=.005):
            continue
        line = LineString(points[:, [0, 2]])
        for slot, at in enumerate(np.arange(13, line.length-10, 18)):
            center = np.asarray(line.interpolate(at).coords[0])
            tangent = np.asarray(line.interpolate(at+.1).coords[0])-np.asarray(line.interpolate(at-.1).coords[0])
            tangent /= np.linalg.norm(tangent)
            candidates.append((float(np.linalg.norm(center-np.asarray(origin))), str(road["id"]), slot,
                               road, center, tangent))
    # Spend the limited detail budget where normal play begins, not at the first map endpoint.
    for _, _, slot, road, center, tangent in sorted(candidates, key=lambda c: c[:3]):
        normal = np.array([tangent[1], -tangent[0]])
        for kind in ("cover", "patch", "drain", "dirt"):
            if counts[kind] >= budgets[kind]:
                continue
            side = -1 if slot % 2 else 1
            if kind == "cover":
                anchor = center+normal*side*road["width_m"]*.23
                area = Point(anchor).buffer(.34, quad_segs=12)
            elif kind == "patch":
                anchor = center+tangent*4+normal*(-side)*road["width_m"]*.23
                area = road_rectangle(anchor, tangent, 2.2, 1.15)
            else:
                anchor = center+tangent*(-3 if kind == "drain" else 5)+normal*side*(road["width_m"]/2-.35)
                area = road_rectangle(anchor, tangent, .85 if kind == "drain" else 1.7,
                                      .38 if kind == "drain" else .16)
            if not masks["allowed"].covers(area) or occupied.intersects(area.buffer(.6)):
                continue
            if kind == "patch":
                inner = area.buffer(-.035)
                area_faces(area.difference(inner), "seam", y)
                area_faces(inner, "patch", y)
            elif kind == "cover":
                area_faces(area, "seam", y)
                area_faces(area.buffer(-.045), "cover", y+.008)
                for distance in (-.12, .12):
                    area_faces(road_rectangle(anchor+tangent*distance, tangent, .045, .23), "slot", y+.016)
            elif kind == "drain":
                area_faces(area, "slot", y)
                for distance in np.linspace(-.34, .34, 7):
                    area_faces(road_rectangle(anchor+tangent*distance, tangent, .045, .31), "cover", y+.012)
            else:
                area_faces(area, "dirt", y)
            occupied = occupied.union(area)
            counts[kind] += 1
            records.append(dict(kind=kind, road_id=road["id"], position=anchor.tolist(),
                                surface_y=y, footprint=list(area.exterior.coords)[:-1],
                                placement="artist_inferred"))
    return surfaces, records


def build(city_path, output, require_displays=True):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Street-life output must be new and separate.")
    if city.get("street_life"):
        raise ValueError("Street-life pass already applied.")
    data = read_json(asset_path(city_path, city["map"]))
    lookup = {building["id"]: building for building in data["buildings"]}
    spawn = np.asarray(data["spawn"])[[0, 2]]
    candidates = []
    for entry in city["visual_overrides"]:
        relative = (Path(entry["scene"]).parent / "design.json").as_posix()
        if entry.get("building_id") in lookup and relative in city["files"]:
            report = read_json(asset_path(city_path, relative))
            if (report.get("config", {}).get("frontage_layout") in ("retail", "gallery") or
                    report.get("generator") == "lowrise" and report.get("layout") == "shop"):
                candidates.append((entry, relative, report))
    candidates.sort(key=lambda candidate: (Polygon(np.asarray(lookup[candidate[0]["building_id"]]["footprint"])[
        :, [0, 2]]).distance(Point(spawn)), candidate[0]["building_id"]))
    jobs, all_displays = [], []
    for entry, relative, report in candidates:
        building = lookup[entry["building_id"]]
        obstacles = [Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(.03)
                     for b in data["buildings"] if b["id"] != building["id"]]
        obstacles += [LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+.1)
                      for r in data["roads"]]
        obstacles += [Polygon(np.asarray(face)[:, [0, 2]]) for face in data.get("water", {}).get("triangles", [])]
        geometry, displays = display_geometry(building, report, obstacles)
        if geometry:
            jobs.append((entry, geometry, displays))
            all_displays.extend(displays)
        if len(jobs) >= 4:
            break
    masks = flat_street_masks(city_path, city, data)
    street, details = street_geometry(data, masks, spawn)
    count = sum(len(face)-2 for _, face, _, _ in street)+sum(
        len(face)-2 for _, geometry, _ in jobs for _, face, _, _ in geometry)
    if (require_displays and not jobs) or not details or count > 18000:
        raise ValueError("Require eligible displays and safe street details within 18,000 triangles.")
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    folder = output / "street_life"
    folder.mkdir()
    result = copy.deepcopy(city)
    for index, (entry, geometry, displays) in enumerate(jobs):
        center = np.asarray(lookup[entry["building_id"]]["footprint"]).mean(0)
        center[1] = 0
        localized = [(name, (np.asarray(face)-center).tolist(), color, inferred)
                     for name, face, color, inferred in geometry]
        batch_export(localized, folder / f"display_{index}.gltf")
        result["visual_layers"].append(dict(scene=f"street_life/display_{index}.gltf",
                                             attribution="street_life/ATTRIBUTION.md", translation=center.tolist()))
    # Localize road detail per 40 m cell to retain small slots under mesh compression.
    cells = {}
    for surface in street:
        center = np.asarray(surface[1]).mean(0)
        key = tuple(np.floor(center[[0, 2]]/40).astype(int))
        cells.setdefault(key, []).append(surface)
    for index, (cell, surfaces) in enumerate(sorted(cells.items())):
        center = np.array([cell[0]*40+20, 0, cell[1]*40+20])
        localized = [(name, (np.asarray(face)-center).tolist(), color, inferred)
                     for name, face, color, inferred in surfaces]
        batch_export(localized, folder / f"street_{index}.gltf")
        result["visual_layers"].append(dict(scene=f"street_life/street_{index}.gltf",
                                             attribution="street_life/ATTRIBUTION.md", translation=center.tolist()))
    summary = dict(kind="INFERRED_STOREFRONT_AND_STREET_LIFE", source_city_sha256=digest(city_path),
                   displays=all_displays, details=details, triangles=count,
                   collision_changed=False, source_map_changed=False, source_shells_changed=False,
                   network_used=False, imagery_used=False, interiors_modeled=False,
                   policy="Opaque display vignettes, recessed in authored shells or mounted in low-rise panes, not transparent interiors. Utility positions and wear are invented.")
    write_json(folder / "report.json", summary)
    (folder / "ATTRIBUTION.md").write_text(
        "# Storefront displays and street wear\n\nOriginal procedural books, ceramics and geometric prints; "
        "no brands or real businesses. Opaque recessed vignettes, not transparent glazing or modeled rooms.\n"
        "Utility covers, drain grates, repairs and dirt are artist-inferred, not mapped infrastructure. "
        "All additions are visual-only; collision, source architecture and markings are unchanged.\n", encoding="utf-8")
    for path in folder.iterdir():
        result["files"]["street_life/"+path.name] = digest(path)
    result["street_life"] = "street_life/report.json"
    result["name"] += " / storefront displays & street wear"
    result["credits"] += "\nOriginal inferred storefront display vignettes and visual street wear."
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.city, args.output)
    print(f"Street life: {len(report['displays'])} displays, {len(report['details'])} street details / {report['triangles']} triangles.")


if __name__ == "__main__":
    main()

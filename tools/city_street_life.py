"""Offline recessed shop-display vignettes and restrained, visual-only street wear."""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil
import tempfile

import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import unary_union

from tools.city_finish import existing_prop_footprints, gltf_triangles
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.regularized_building import wall_features
from tools.river_layout import network, triangles, upward
from tools.visual_primitives import box_faces, ellipsoid_faces


PALETTE = dict(backing=[.17, .23, .24], shelf=[.43, .35, .26], paper=[.72, .68, .56],
               ochre=[.59, .43, .26], teal=[.26, .43, .42], coral=[.56, .32, .26],
               metal=[.25, .28, .29], seam=[.235, .245, .25], patch=[.30, .305, .31],
               cover=[.29, .31, .32], slot=[.17, .20, .21], dirt=[.255, .26, .26],
               leaf=[.29, .43, .28], pot=[.60, .40, .28], soil=[.24, .22, .18])
MAX_DISPLAY_BUILDINGS = 4
MAX_TRIANGLES = 18000


class StorefrontReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped, deferred):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped
        self.deferred = deferred


def review_views(report):
    seen = set()
    views = []
    for display in report["displays"][report.get("retained_displays", len(report["displays"])):]:
        key = display["building_id"], display["side"]
        if key not in seen:
            seen.add(key)
            views.append(dict(name=f"storefront_{len(views):02}", **display["camera"]))
    return views


def batch_export(surfaces, path):
    export_gltf(surfaces, path, batch_prefixes={role+"_": "StreetLife_"+role for role in PALETTE})


def display_geometry(building, report, obstacles=(), max_displays=4, theme_choices=None, *, retained_pane=None):
    """Opaque shallow vignettes in the lower panes, never hidden behind opaque glass."""
    stable_choices = theme_choices is not None
    themes = list(theme_choices) if stable_choices else ["books", "ceramics", "prints"]
    if not themes or any(theme not in ("books", "ceramics", "prints", "plants") for theme in themes):
        raise ValueError("Unsupported storefront display themes.")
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
        for feature in sorted(features, key=lambda f: (f["left"], f["bottom"], f["right"])):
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
            if retained_pane is not None and (side != retained_pane["side"] or not np.allclose(
                    [left, bottom, right, top], retained_pane["pane_bounds"], rtol=0, atol=1e-7)):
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
            theme_index = int(anchor_hash[:8], 16) % len(themes) if lowrise or stable_choices else len(displays) % len(themes)
            theme = themes[theme_index]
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
                elif theme == "plants":
                    y = bottom+.12
                    block([center, y, depth+.033], [pw-.06, .045, .025], "shelf")
                    for plant in range(2):
                        u = lo+pw*(.28+.44*plant)
                        radius = min(.13, pw*.14)
                        block([u, y+.12, depth+.039], [radius*1.6, .19, .022], "pot")
                        block([u, y+.22, depth+.040], [radius*1.35, .018, .020], "soil")
                        for branch in (-1, 0, 1):
                            emit(ellipsoid_faces([u+branch*radius*.55, y+.34+(.10 if branch == 0 else 0),
                                                  depth+.048], [radius*.63, .15, .011], 8, 4), "leaf")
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
                                  kit="storefront_displays", kit_version=2 if stable_choices else 1, placement="artist_inferred",
                                  choice_basis="stable_opening_id" if lowrise or stable_choices else "legacy_per_build_sequence",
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


def display_jobs(city_path, city, data, eligible_ids=None, excluded_ids=(), theme_choices=None,
                 *, automatic=None):
    """Shared eligibility/obstacle contract for initial and additive display passes."""
    lookup = {building["id"]: building for building in data["buildings"]}
    spawn = np.asarray(data["spawn"])[[0, 2]]
    candidates = []
    for entry in city["visual_overrides"]:
        ident = entry.get("building_id")
        if ident in excluded_ids or eligible_ids is not None and ident not in eligible_ids:
            continue
        relative = (Path(entry["scene"]).parent / "design.json").as_posix()
        if ident not in lookup or relative not in city["files"]:
            if automatic is not None and ident in lookup:
                automatic["skipped"].append(dict(building_id=ident, reason="No inspectable opening catalog."))
            continue
        report = read_json(asset_path(city_path, relative))
        if (report.get("config", {}).get("frontage_layout") in ("retail", "gallery") or
                report.get("generator") == "lowrise" and report.get("layout") == "shop"):
            candidates.append((entry, report))
    candidates.sort(key=lambda candidate: candidate[0]["building_id"] if theme_choices is not None else (
        Polygon(np.asarray(lookup[candidate[0]["building_id"]]["footprint"])[:, [0, 2]]).distance(Point(spawn)),
        candidate[0]["building_id"]))
    reserved = existing_prop_footprints(city_path, city)
    jobs, all_displays = [], []
    if automatic is not None:
        automatic["candidate_count"] = len(candidates)
    for entry, report in candidates:
        building = lookup[entry["building_id"]]
        if automatic is not None:
            if len(jobs) >= MAX_DISPLAY_BUILDINGS:
                automatic["deferred"].append(dict(building_id=building["id"], reason="Per-pass building budget reached; rerun on this candidate."))
                continue
            try:
                verify_storefront(city_path, entry, building, report, automatic["relief_ids"])
            except (ValueError, KeyError) as error:
                automatic["skipped"].append(dict(building_id=building["id"], reason=str(error)))
                continue
        obstacles = [Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(.03)
                     for b in data["buildings"] if b["id"] != building["id"]]
        obstacles += [LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+.1)
                      for r in data["roads"]]
        obstacles += [Polygon(np.asarray(face)[:, [0, 2]]) for face in data.get("water", {}).get("triangles", [])]
        obstacles.append(reserved.buffer(.02))
        geometry, displays = display_geometry(building, report, obstacles, theme_choices=theme_choices)
        if automatic is not None:
            if not geometry:
                automatic["skipped"].append(dict(building_id=building["id"], reason="No clear lower window panes fit the shared display kit."))
                continue
            triangles = sum(len(face)-2 for _, face, _, _ in geometry)
            if triangles > automatic["remaining_triangles"]:
                automatic["deferred"].append(dict(building_id=building["id"], reason="Cumulative triangle budget reached; review package capacity."))
                continue
            automatic["remaining_triangles"] -= triangles
        if geometry:
            jobs.append((entry, geometry, displays))
            all_displays.extend(displays)
        if automatic is None and len(jobs) >= MAX_DISPLAY_BUILDINGS:
            break
    return jobs, all_displays


def verify_storefront(city_path, entry, building, report, relief_ids):
    from tools.city_facade_relief import verified_lowrise

    if (not entry["scene"].startswith("templates/") or report.get("generator") != "lowrise"
            or report.get("layout") != "shop" or building["id"] in relief_ids):
        raise ValueError("Storefront needs a shared shop template without separate façade overlays.")
    points = np.asarray(building["footprint"])
    center_x, center_z = Polygon(points[:, [0, 2]]).centroid.coords[0]
    if (not np.allclose(points[:, 1], 0, atol=.001, rtol=0)
            or not np.allclose(entry.get("translation", [0, 0, 0]), [center_x, 0, center_z], atol=.001, rtol=0)):
        raise ValueError("Storefront needs a flat, unshifted template support plane.")
    _, _, _, baseline = verified_lowrise(city_path, entry, building, report)
    if baseline["levels"] != report["levels"]:
        raise ValueError("Storefront level catalog differs from the verified template.")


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
    jobs, all_displays = display_jobs(city_path, city, data)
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


def extend_displays(city_path, output, eligible_ids=None, *, automatic=False):
    """Append displays to undecorated template buildings, retaining every inherited byte."""
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Street-life output must be new and separate.")
    prior = city.get("street_life")
    if not prior and not automatic:
        raise ValueError("Display extension requires an existing street-life report.")
    previous = (read_json(asset_path(city_path, prior)) if prior else
                dict(kind="INFERRED_STOREFRONT_AND_STREET_LIFE", displays=[], details=[], triangles=0,
                     collision_changed=False, source_map_changed=False, source_shells_changed=False,
                     network_used=False, imagery_used=False, interiors_modeled=False))
    excluded = {d["building_id"] for d in previous["displays"]}
    kit = read_json(ROOT / "config/prop_kits.json")["kits"]["storefront_displays"]
    data = read_json(asset_path(city_path, city["map"]))
    if automatic:
        relief = city.get("facade_relief")
        relief_ids = ({row["building_id"] for row in read_json(asset_path(city_path, relief))["placements"]}
                      if relief else set())
        review = dict(skipped=[], deferred=[], relief_ids=relief_ids,
                      remaining_triangles=MAX_TRIANGLES-previous["triangles"])
        jobs, displays = display_jobs(city_path, city, data, eligible_ids, excluded, kit["extension_themes"],
                                      automatic=review)
        counts = dict(candidate_count=review["candidate_count"], retained_displays=len(previous["displays"]),
                      added_displays=len(displays), added_buildings=len(jobs), deferred_count=len(review["deferred"]))
        if not jobs:
            raise StorefrontReviewRequired("No supported storefront displays.", counts,
                                           review["skipped"], review["deferred"])
    else:
        jobs, displays = display_jobs(city_path, city, data, eligible_ids, excluded, kit["extension_themes"])
    added_triangles = sum(len(face)-2 for _, geometry, _ in jobs for _, face, _, _ in geometry)
    if not jobs or previous["triangles"]+added_triangles > MAX_TRIANGLES:
        raise ValueError("No eligible undecorated storefronts or cumulative 18,000-triangle budget exceeded.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".storefront-", dir=output.parent) as temporary:
        staged = Path(temporary)/"package"
        summary = publish_displays(city_path, staged, city, data, jobs, displays, previous, added_triangles,
                                   counts if automatic else None, review if automatic else None)
        staged.rename(output)
    return summary


def publish_displays(city_path, output, city, data, jobs, displays, previous, added_triangles, counts, review):
    relative_folder = "street_life/extensions/"+digest(city_path)[:16]
    if any(relative.startswith(relative_folder+"/") for relative in city["files"]):
        raise ValueError("Display extension already exists.")
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    folder = output / relative_folder
    folder.mkdir(parents=True)
    lookup = {b["id"]: b for b in data["buildings"]}
    for index, (entry, geometry, _) in enumerate(jobs):
        center = np.asarray(lookup[entry["building_id"]]["footprint"]).mean(0)
        center[1] = 0
        localized = [(name, (np.asarray(face)-center).tolist(), color, inferred)
                     for name, face, color, inferred in geometry]
        batch_export(localized, folder / f"display_{index}.gltf")
        city["visual_layers"].append(dict(scene=f"{relative_folder}/display_{index}.gltf",
                                         attribution=f"{relative_folder}/ATTRIBUTION.md", translation=center.tolist()))
    summary = copy.deepcopy(previous)
    summary.update(source_city_sha256=digest(city_path), previous_report=city.get("street_life"),
                   added_displays=len(displays), added_triangles=added_triangles,
                   retained_displays=len(previous["displays"]),
                   extension_policy="New template panes only; inherited displays and street wear preserved.")
    if counts is not None:
        summary.update(counts, skipped=review["skipped"], deferred=review["deferred"])
    summary["displays"] += displays
    summary["triangles"] += added_triangles
    write_json(folder / "report.json", summary)
    (folder / "ATTRIBUTION.md").write_text(
        "# Additional storefront vignettes\n\nOriginal procedural books, ceramics, geometric prints and potted "
        "plant silhouettes. Artist-inferred opaque window displays, not observed businesses or interiors. "
        "No new street wear, collision, lights or animation. Inherited layers remain unchanged.\n", encoding="utf-8")
    for path in folder.iterdir():
        city["files"][f"{relative_folder}/"+path.name] = digest(path)
    city["street_life"] = relative_folder+"/report.json"
    city["redistribution_approved"] = False
    city["name"] += " / additional storefront vignettes"
    city["credits"] += "\nOriginal inferred additional storefront displays, including plant silhouettes."
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extend-displays", action="store_true", help="Append to undecorated shops without regenerating street wear.")
    args = parser.parse_args()
    report = extend_displays(args.city, args.output) if args.extend_displays else build(args.city, args.output)
    print(f"Street life: {len(report['displays'])} displays, {len(report['details'])} street details / {report['triangles']} triangles.")


if __name__ == "__main__":
    main()

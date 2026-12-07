"""Place the shared street-name kit at connected named junctions on graded paving."""
from collections import defaultdict
import hashlib
from pathlib import Path
import shutil
import tempfile

import numpy as np
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from tools.city_coverage import publish
from tools.city_design import footprint, road_faces
from tools.city_facade_relief import scene_geometry
from tools.city_finish import entrance_reservations, existing_prop_footprints, walking_corridors
from tools.city_lamp_props import sidewalk_faces, supported_street_road
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_terrain_sidewalks import support_entries
from tools.city_wayfinding import board_footprint, board_width, load_profile, signage_geometry
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.river_layout import network
from tools.scenery_materials import audit
from tools.sign_lettering import FONT_CREDIT, FONT_LICENSE_PATH, street_label


MAX_NEW_SIGNS = 8


class WayfindingReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped, deferred):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped
        self.deferred = deferred


def review_views(report):
    added = report["placements"][report.get("retained_signs", 0):]
    return [dict(row["camera"], name=f"wayfinding_{index}") for index, row in enumerate(added[:4])]


def junctions(roads):
    eligible = {row["id"]: row for row in roads if supported_street_road(row)
                and row["properties"].get("highway") in
                ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street")}
    graph = network([dict(id=key, points=[p[::2] for p in road["centerline"]],
                          properties=road["properties"]) for key, road in sorted(eligible.items())])
    for node, edges in sorted(graph.items()):
        if len({other for other, _, _ in edges}) < 3:
            continue
        by_name = defaultdict(list)
        for other, _, key in edges:
            name = eligible[key]["properties"].get("name")
            if name:
                by_name[name].append((key, other))
        if len(by_name) != 2:
            continue
        blades = []
        for name, directions in sorted(by_name.items()):
            key, other = min(directions)
            vector = np.asarray(other)-node
            try:
                label = street_label(name)
            except ValueError:
                break
            blades.append(dict(label=label, source_name=name, label_basis="mapped_name", road_id=key,
                               tangent=(vector/np.linalg.norm(vector)).tolist()))
        if (len(blades) == 2 and blades[0]["label"] != blades[1]["label"]
                and abs(np.dot(blades[0]["tangent"], blades[1]["tangent"])) < .9):
            yield node, blades, {key for edges in by_name.values() for key, _ in edges}


def place(roads, tiles, surface, obstacles, walking, display_obstacles, cfg, *, retained=(), spent=0, deferred=None):
    records = []
    skipped = []
    occupied = obstacles
    limits = support_policy()
    prior = {tuple(row["junction"]): row for row in retained}
    capacity = cfg["maximum_instances"]-len(prior)
    budget_notes = skipped if deferred is None else deferred
    seen = set()
    for node, blades, ids in junctions(roads):
        seen.add(node)
        if node in prior:
            if [blade["source_name"] for blade in blades] != [blade["source_name"] for blade in prior[node]["blades"]]:
                skipped.append(dict(junction=list(node), reason="Mapped names changed at an inherited sign; review the existing labels."))
            continue
        if len(records) >= capacity or spent >= cfg["triangle_budget"]:
            budget_notes.append(dict(junction=list(node), reason="Cumulative sign or triangle budget reached; review package capacity."))
            continue
        if len(records) >= MAX_NEW_SIGNS:
            budget_notes.append(dict(junction=list(node), reason="Per-pass sign budget reached; rerun on this candidate."))
            continue
        point = Point(node)
        eligible = sorted((row for row in tiles if row["source_road_id"] in ids
                           and Polygon(row["footprint"]).distance(point) <= 24),
                          key=lambda r: (Polygon(r["footprint"]).distance(point), r["anchor_id"]))
        item = None
        for tile in eligible:
            a, b, c, d = np.asarray(tile["footprint"][:4])
            width = np.linalg.norm(d-a)
            outward = (d-a)/width
            for fraction in (.25, .5, .75):
                for depth in (.9, 1.15, width-.45):
                    p = a+(b-a)*fraction+depth*outward
                    x, z = p.tolist()
                    pole = box(x-.14, z-.14, x+.14, z+.14)
                    if (Point(p).distance(point) > 26 or not Polygon(tile["footprint"]).covers(pole.buffer(.10))
                            or pole.buffer(.1).intersects(walking) or pole.intersects(occupied)):
                        continue
                    display = unary_union([board_footprint(p, blade["tangent"], board_width(blade["label"], cfg)+.06)
                                          for blade in blades])
                    if display.intersects(display_obstacles):
                        continue
                    try:
                        support = surface.qualify(pole, limits)
                    except ValueError:
                        continue
                    y = support["elevation_m"]
                    # The lower blade is 2.855 m above the base; retain 2.8 m above pedestrian paving.
                    if display.intersects(walking):
                        overlap = display.intersection(walking)
                        if not surface.coverage.covers(overlap):
                            continue
                        highest = surface.maximum(overlap)
                        if highest is None or highest > y+.055:
                            continue
                    identity = hashlib.sha256(repr((node, sorted(ids))).encode()).hexdigest()[:20]
                    tangent = np.asarray(blades[0]["tangent"])
                    eye = p+np.array([tangent[1], -tangent[0]])*4
                    item = dict(kind="street_names", anchor_id="wayfinding/"+identity, junction=list(node),
                                blades=blades, position=[x, y, z], source_tile_id=tile["anchor_id"],
                                support=support, basis="mapped_street_names_inferred_sign_location",
                                footprint=[list(q) for q in pole.union(display).convex_hull.exterior.coords],
                                pole_footprint=[list(q) for q in pole.exterior.coords],
                                display_footprint=[list(q) for q in display.convex_hull.exterior.coords],
                                camera=dict(position=[float(eye[0]), y+2.7, float(eye[1])],
                                            target=[x, y+3.2, z], fov=55))
                    break
                if item:
                    break
            if item:
                break
        if item:
            triangles = sum(len(face)-2 for _, face, _, _ in signage_geometry(item, cfg))
            if spent+triangles > cfg["triangle_budget"]:
                budget_notes.append(dict(junction=list(node), reason="Cumulative triangle budget reached; review package capacity."))
                continue
            spent += triangles
            records.append(item)
            occupied = occupied.union(Polygon(item["footprint"]).buffer(3))
            display_obstacles = display_obstacles.union(Polygon(item["display_footprint"]).buffer(.2))
        else:
            skipped.append(dict(junction=list(node), reason="No clear supported post and blade envelope."))
    for node in sorted(prior.keys()-seen):
        skipped.append(dict(junction=list(node), reason="Inherited sign no longer matches an eligible named junction."))
    return records, skipped


def retained_wayfinding(city_path, city, tiles, surface, cfg):
    previous = city.get("graded_wayfinding")
    if not previous:
        return [], 0
    report = read_json(asset_path(city_path, previous))
    if report.get("schema_version") != 1 or report.get("kind") != "GRADED_STREET_NAME_SIGNS":
        raise ValueError("Existing graded wayfinding needs a compatible placement report.")
    rows = report["placements"]
    if (len(rows) > cfg["maximum_instances"] or len({tuple(row["junction"]) for row in rows}) != len(rows)
            or len({row["anchor_id"] for row in rows}) != len(rows) or len({row["scene"] for row in rows}) != len(rows)):
        raise ValueError("Existing graded wayfinding has duplicate slots or exceeds the cumulative budget.")
    layer_by_scene = {layer["scene"]: layer for layer in city.get("visual_layers", [])}
    tile_by_id = {tile["anchor_id"]: tile for tile in tiles}
    limits = support_policy()
    spent = 0
    for row in rows:
        layer = layer_by_scene.get(row["scene"])
        tile = tile_by_id.get(row["source_tile_id"])
        pole = Polygon(row["pole_footprint"])
        if (row.get("kind") != "street_names" or layer is None or layer.get("translation") != row["position"]
                or tile is None or not pole.is_valid or not Polygon(tile["footprint"]).covers(pole)):
            raise ValueError("Existing graded wayfinding no longer matches its layer or sidewalk tile.")
        try:
            current = surface.qualify(pole, limits)
        except ValueError as error:
            raise ValueError("Existing graded wayfinding no longer has qualified support.") from error
        if (current["support_sha256"] != row["support"]["support_sha256"]
                or abs(current["elevation_m"]-row["position"][1]) > 1e-8):
            raise ValueError("Existing graded wayfinding backing support changed.")
        geometry = scene_geometry(asset_path(city_path, row["scene"]))
        if not geometry:
            raise ValueError("Existing graded wayfinding has no inspectable sign geometry.")
        spent += sum(len(vertices)//3 for vertices in geometry.values())
    if spent > cfg["triangle_budget"] or report.get("triangles", spent) != spent:
        raise ValueError("Existing graded wayfinding exceeds or disagrees with its triangle budget.")
    return rows, spent


def build(city_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate graded wayfinding output.")
    if city.get("wayfinding"):
        raise ValueError("Legacy wayfinding requires separate continuation review.")
    if not support_entries(city_path, city, road_only=True):
        raise ValueError("Graded wayfinding needs mapped-width sidewalk tiles.")
    data = read_json(asset_path(city_path, city["map"]))
    sidewalk_rows = read_json(asset_path(city_path, city["terrain_sidewalks"]))["placements"]
    tiles = [row for row in sidewalk_rows if "source_road_id" in row]
    cfg = load_profile(ROOT/"config/wayfinding_profile.json")
    surface = TriangleSurface(sidewalk_faces(city_path, city, road_only=True))
    retained, spent = retained_wayfinding(city_path, city, tiles, surface, cfg)
    roads = unary_union([Polygon([p[::2] for p in face]) for face in road_faces(data)])
    buildings = unary_union([footprint(b) for b in data["buildings"]])
    water = unary_union([Polygon([p[::2] for p in face]) for face in data.get("water", {}).get("triangles", [])])
    prop_areas = existing_prop_footprints(city_path, city)
    crossing = [Point(row["position"][::2]).buffer(3) for row in data.get("traffic_controls", [])
                if row.get("kind") == "crossing"]
    if city.get("mapped_crossings"):
        report = read_json(asset_path(city_path, city["mapped_crossings"]))
        crossing.extend(Polygon(row["footprint"]).buffer(3) for row in report["placements"])
    obstacles = unary_union([roads.buffer(cfg["road_clearance_m"]), buildings.buffer(cfg["building_clearance_m"]),
        water.buffer(cfg["water_clearance_m"]), prop_areas.buffer(cfg["prop_clearance_m"]),
        entrance_reservations(city_path, city, data), *crossing])
    display_obstacles = unary_union([roads.buffer(.15), buildings.buffer(.15), water, prop_areas,
                                     *[Polygon(row["footprint"]) for row in sidewalk_rows if "source_path_id" in row]])
    obstacles = obstacles.union(unary_union([Polygon(row["footprint"]).buffer(3) for row in retained]))
    display_obstacles = display_obstacles.union(unary_union([
        Polygon(row["display_footprint"]).buffer(.2) for row in retained]))
    walking = walking_corridors(data, {tile["source_road_id"] for tile in tiles}, include_graded=True)
    deferred = []
    records, skipped = place(data["roads"], tiles, surface, obstacles, walking, display_obstacles, cfg,
                             retained=retained, spent=spent, deferred=deferred)
    counts = dict(candidate_count=len(records)+len(skipped)+len(deferred), retained_signs=len(retained),
                  added_signs=len(records), deferred_count=len(deferred))
    if not records:
        raise WayfindingReviewRequired("No supported named street sign sites.", counts, skipped, deferred)
    geometry = [signage_geometry(item, cfg) for item in records]
    triangles = spent+sum(len(face)-2 for faces in geometry for _, face, _, _ in faces)
    source_hash = digest(city_path)
    prefix = "graded_wayfinding/"+source_hash[:16]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".graded-wayfinding-", dir=output.parent) as directory:
        staged = Path(directory)/"city"
        manifest = copy_package(city_path, staged)
        folder = staged/prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged/credit).write_text("Mapped street names © OpenStreetMap contributors, ODbL. "
            "Shared original sign geometry with inferred locations; no surveyed hardware or traffic controls.\n"
            +FONT_CREDIT+"\n", encoding="utf-8")
        shutil.copyfile(FONT_LICENSE_PATH, folder/"OFL.txt")
        for index, (row, faces) in enumerate(zip(records, geometry)):
            scene = f"{prefix}/sign_{index}.gltf"
            export_gltf(faces, staged/scene, batch_prefixes={role+"_": "Wayfinding_"+role for role in cfg["palette"]})
            row["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=row["position"]))
        summary = dict(schema_version=1, kind="GRADED_STREET_NAME_SIGNS", source_city_sha256=source_hash,
                       previous_report=city.get("graded_wayfinding"), placements=retained+records, skipped=skipped,
                       deferred=deferred, triangles=triangles, collision_changed=False, **counts)
        write_json(folder/"report.json", summary)
        inherited = set(city["files"])
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(graded_wayfinding=prefix+"/report.json", redistribution_approved=False)
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged/finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged/finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return summary

"""Apply planned shallow window and trim overlays to retained level blockout walls."""
import argparse
import hashlib
from pathlib import Path
import re
import tempfile

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring, unary_union
from shapely.strtree import STRtree

from tools.building_templates import classify
from tools.city_coverage import publish
from tools.city_design import footprint, street_camera
from tools.city_frontage import street_edges, validate_style
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.map_layout import signed_area
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.regularized_building import wall_features
from tools.scenery_materials import audit


def wall_panels(building, edge, style, recipe, obstructions):
    """Use the shared bay layout; the panels depict neither real openings nor access."""
    points = np.asarray(building["footprint"], dtype=float)
    if (not np.isfinite(points).all() or not np.allclose(points[:, 1], points[0, 1], atol=.001, rtol=0)
            or signed_area(points[:, [0, 2]].tolist()) <= 0 or not footprint(building).is_valid):
        raise ValueError("Frontage requires a level, simple source blockout wall.")
    a, b = points[edge], points[(edge+1) % len(points)]
    vector = (b-a)[[0, 2]]
    length = float(np.linalg.norm(vector))
    height = float(building["height_m"])
    if not 4 <= length <= 100 or not 3 <= height <= 48:
        raise ValueError("Selected frontage dimensions exceed the panel adapter limits.")
    tangent = vector/length
    outward = np.array([tangent[1], -tangent[0]])
    levels = int(building.get("properties", {}).get("building:levels") or max(1, round(height/3)))
    if not 1 <= levels <= 16:
        raise ValueError("Unsupported mapped or inferred floor count.")
    cfg = dict(recipe, frontage_layout=style["layout"])
    features, _, _ = wall_features(length, height, levels, True, cfg)
    surfaces, footprints = [], []
    colors = dict(window=style["glass"], trim=style["secondary"], metal=style["metal"], sign=style["accent"])

    def point(u, y, offset):
        x, z = a[[0, 2]]+tangent*u+outward*offset
        return [float(x), float(a[1]+y), float(z)]

    def panel(role, left, right, bottom, top, offset):
        if not (.15 <= left < right <= length-.15 and .12 <= bottom < top <= height-.12):
            return
        corners = [point(left, bottom, offset), point(right, bottom, offset),
                   point(right, top, offset), point(left, top, offset)]
        envelope = LineString([p[::2] for p in corners[:2]]).buffer(.02, cap_style="flat")
        if len(obstructions.query(envelope, predicate="intersects")):
            return
        surfaces.append((role+"_"+str(len(surfaces)), list(reversed(corners)), colors[role], True))
        footprints.append(envelope)

    ground = min(cfg["ground_floor_height_m"], height*.4)
    for bay in features:
        if bay["kind"] == "sign":
            panel("sign", bay["left"], bay["right"], bay["bottom"], bay["top"], .019)
        elif bay["kind"] in ("window", "door"):
            left, right = bay["left"], bay["right"]
            bottom, top = max(.64, bay["bottom"]), bay["top"]
            if right-left < .36 or top-bottom < .35:
                continue
            panel("metal", left, right, bottom, top, .018)
            panel("window", left+.085, right-.085, bottom+.07, top-.07, .022)
            panel("trim", left-.05, right+.05, bottom-.075, bottom, .034)
            if top < ground:
                center = (left+right)/2
                panel("metal", center-.024, center+.024, bottom+.05, top-.05, .028)
    panel("trim", .22, length-.22, height-.34, height-.17, .028)
    if not surfaces:
        raise ValueError("No unobstructed supported panels on the selected wall.")
    positions = np.asarray([p for _, points, _, _ in surfaces for p in points])
    low, high = positions.min(axis=0), positions.max(axis=0)
    return surfaces, dict(bounds_min=low.tolist(), bounds_max=high.tolist(),
                          footprint=list(unary_union(footprints).convex_hull.exterior.coords),
                          panels=len(surfaces))


def automatic_rows(buildings, roads, retained, styles, water):
    """Rank one inferred facade per new low- or mid-rise commercial building."""
    road_lines = {}
    for key, road in roads.items():
        tags = road["properties"]
        if (tags.get("name") and tags.get("highway") in ("primary", "secondary", "tertiary", "residential", "unclassified")
                and not (road.get("is_bridge") or road.get("is_tunnel"))
                and tags.get("bridge") in (None, "no") and tags.get("tunnel") in (None, "no")
                and str(tags.get("layer", 0)) == "0"):
            road_lines[key] = LineString([p[::2] for p in road["centerline"]])
    inherited = {row["building_id"] for row in retained}
    existing = unary_union([Polygon(row["footprint"]) for row in retained])
    polygons = {key: footprint(b) for key, b in buildings.items()}
    for identity, building in sorted(buildings.items(), key=lambda pair: (
            polygons[pair[0]].distance(existing) if not existing.is_empty else 0, pair[0])):
        choices = styles.get(building["properties"].get("building"))
        if (identity in inherited or not choices or not 6 <= building["height_m"] <= 30
                or building["properties"].get("amenity") == "parking"
                or building["properties"].get("parking") not in (None, "no")):
            continue
        nearby = [key for key, line in road_lines.items() if line.distance(polygons[identity]) < 24]
        obstructions = STRtree([other for key, other in polygons.items() if key != identity]+water)
        ring = np.asarray(building["footprint"])[:, [0, 2]]
        style_index = int.from_bytes(hashlib.sha256(identity.encode()).digest()[:4])
        qualified = []
        for key in sorted(nearby):
            for edge in street_edges(building, [roads[key]], None):
                a, b = ring[edge], ring[(edge+1) % len(ring)]
                length = np.linalg.norm(b-a)
                if not 8 <= length <= 58:
                    continue
                midpoint = Point((a+b)*.5)
                axis = road_lines[key]
                nearest = axis.interpolate(axis.project(midpoint))
                sightline = LineString([midpoint, nearest])
                if sightline.length <= .2 or len(obstructions.query(
                        substring(sightline, .2, sightline.length).buffer(.1), predicate="intersects")):
                    continue
                qualified.append((round(midpoint.distance(nearest), 3), -length, edge, key))
        seen_edges = set()
        for _, _, edge, key in sorted(qualified):
            if edge not in seen_edges:
                seen_edges.add(edge)
                yield dict(building_id=identity, edge=edge, road_id=key, style=choices[style_index % len(choices)])


def build(city_path, plan_path, output, *, automatic=False):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    inherited_scenes = set(city["files"])
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate frontage output.")
    source_hash = digest(city_path)
    previous = city.get("frontage")
    plan = (dict(schema_version=1, source_city_sha256=source_hash, continue_existing=bool(previous),
                 selection="auto_commercial_blockout_v1", walls=[])
            if automatic else read_json(plan_path))
    if (plan.get("schema_version") != 1 or plan.get("source_city_sha256") != digest(city_path)
            or not isinstance(plan.get("walls"), list) or (not automatic and not 1 <= len(plan["walls"]) <= 12)):
        raise ValueError("Use a bounded frontage plan pinned to the exact source package.")
    if any(not isinstance(row, dict) or type(row.get("edge")) is not int or
           any(not isinstance(row.get(key), str) for key in ("building_id", "road_id", "style"))
           for row in plan["walls"]):
        raise ValueError("Each wall must name a building, edge index, road and style.")
    if ("continue_existing" in plan and type(plan["continue_existing"]) is not bool
            or bool(previous) != plan.get("continue_existing", False)):
        raise ValueError("Existing frontage is protected; explicitly opt into an append-only plan.")
    retained = []
    if previous:
        report = read_json(asset_path(city_path, previous))
        if report.get("kind") != "BLOCKOUT_WALL_FRONTAGE" or report.get("schema_version") != 1:
            raise ValueError("Only existing blockout wall frontage can be extended.")
        active_scenes = {layer["scene"] for layer in city.get("visual_layers", [])}
        retained = report["placements"]
        if any(row["scene"] not in active_scenes or row["scene"] not in city["files"] for row in retained):
            raise ValueError("Existing frontage layers are missing; review required.")
    data = read_json(asset_path(city_path, city["map"]))
    nodes = {node.get("name") for node in read_json(asset_path(city_path, city["scene"]))["nodes"]}
    claimed = {name for entry in city["visual_overrides"] for name in entry["original_visual_names"]}
    protected = {entry.get("building_id") for entry in city["visual_overrides"]}
    buildings = {b["id"]: b for b in data["buildings"]}
    roads = {r["id"]: r for r in data["roads"]}
    water = [Polygon([p[::2] for p in face]) for face in data.get("water", {}).get("triangles", [])]
    paving = [Polygon([p[::2] for p in face]) for face in data.get("road_collision_faces", [])]+water
    catalog = read_json(ROOT / "config/frontage_styles.json")
    styles = catalog["styles"]
    recipe = read_json(ROOT / "config/regularized_building.json")
    placements, geometry = list(retained), []
    seen = {(row["building_id"], row["edge"]) for row in retained}
    if len(seen) != len(retained):
        raise ValueError("Existing frontage contains duplicate walls; review required.")
    envelopes = [Polygon(row["footprint"]) for row in retained]
    if automatic and (len(buildings) > 1024 or len(roads) > 2048):
        raise ValueError("Automatic frontage review requires a bounded package.")
    rows = (automatic_rows(buildings, roads, retained, catalog["automatic_blockout_styles"], water) if automatic
            else sorted(plan["walls"], key=lambda wall: (wall["building_id"], wall["edge"])))
    detailed = set()
    skipped = []
    total = 2*sum(row["panels"] for row in retained)
    for row in rows:
        identity, edge = row["building_id"], row["edge"]
        if automatic and identity in detailed:
            continue
        building, road = buildings[identity], roads[row["road_id"]]
        node = re.sub(r"[^A-Za-z0-9_]", "_", identity)+f"_inferred_wall_{edge}"
        if ((identity, edge) in seen or node not in nodes or node in claimed or
                identity in protected or "passage_ground_triangles" in building
                or classify(building["properties"])[0] == "roof_only"
                or road.get("is_bridge") or road.get("is_tunnel")
                or edge not in street_edges(building, [road], None)):
            if automatic:
                skipped.append(dict(**row, reason="Source wall is protected or unsupported."))
                continue
            raise ValueError("Frontage must identify an unclaimed ground-level mapped road-facing wall: "+identity)
        seen.add((identity, edge))
        style = styles[row["style"]]
        validate_style(style)
        obstructions = STRtree(paving + envelopes +
                               [footprint(other) for key, other in buildings.items() if key != identity])
        try:
            surfaces, record = wall_panels(building, edge, style, recipe, obstructions)
            if automatic and (not any(name.startswith("window_") for name, *_ in surfaces)
                              or not street_camera(building, edge, data["buildings"])):
                raise ValueError("No visible window panels or clear review camera.")
        except ValueError as error:
            if not automatic:
                raise
            skipped.append(dict(**row, reason=str(error)))
            continue
        if total+2*len(surfaces) > 5000:
            if not automatic:
                raise ValueError("Frontage exceeds its explicit 5,000 triangle budget.")
            skipped.append(dict(**row, reason="Cumulative triangle budget reached."))
            continue
        geometry.append((surfaces, record, row))
        envelopes.append(Polygon(record["footprint"]))
        total += 2*len(surfaces)
        detailed.add(identity)
        if automatic and len(geometry) == 4:
            break
    if not geometry:
        raise ValueError("No supported frontage walls: "+str(skipped))
    if automatic:
        plan["walls"] = [row for _, _, row in geometry]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".frontage-", dir=output.parent) as temp:
        staged = Path(temp)/"city"
        candidate = copy_package(city_path, staged)
        plan_hash = hashlib.sha256((source_hash+"/auto-frontage-v1").encode()).hexdigest() if automatic else digest(plan_path)
        folder = "blockout_frontage/"+plan_hash[:16]
        (staged/folder).mkdir(parents=True)
        credit = folder+"/ATTRIBUTION.md"
        (staged/credit).write_text("Original inferred frontage panels on retained source walls. "
                                   "No interiors, surveyed openings, signs, imagery, access or new collision.\n",
                                   encoding="utf-8")
        for index, (surfaces, record, row) in enumerate(geometry):
            scene = f"{folder}/wall_{index}.gltf"
            export_gltf(surfaces, staged/scene, batch_prefixes={role+"_": role
                        for role in ("window", "trim", "metal", "sign")},
                        material_roles={"metal": {"metal"}})
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=[0, 0, 0]))
            placements.append(dict(record, **row, scene=scene, basis="inferred_opaque_facade_panels",
                                   anchor_id=f"{row['building_id']}/wall/{row['edge']}"))
        summary = dict(kind="BLOCKOUT_WALL_FRONTAGE", schema_version=1,
                        source_city_sha256=plan["source_city_sha256"], placements=placements,
                        retained_walls=len(retained), added_walls=len(geometry),
                        collision_changed=False, imagery_used=False, skipped=skipped)
        write_json(staged/folder/"report.json", summary)
        write_json(staged/folder/"plan.json", plan)
        for path in (staged/folder).iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(frontage=folder+"/report.json", redistribution_approved=False)
        write_json(candidate, city)
        coverage = audit(candidate, preserve_inherited=True, inherited_scenes=inherited_scenes)
        finish = folder+"/scenery_finish.json"
        write_json(staged/finish, coverage)
        city["files"][finish] = digest(staged/finish)
        city["scenery_finish"] = finish
        write_json(candidate, city)
        publish(candidate, folder+"/coverage")
        staged.rename(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("city", "plan", "output"):
        parser.add_argument("--"+option, type=Path, required=True)
    args = parser.parse_args()
    report = build(args.city, args.plan, args.output)
    print(f"Finished {report['added_walls']} planned blockout walls; retained {report['retained_walls']}.")


if __name__ == "__main__":
    main()

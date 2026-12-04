"""Connected approach markings and original traffic fixtures, never collision.

Plans explicitly distinguish inferred controls from retained mapped tags.
No traffic legislation, navigation guarantee or new network requests.
"""
import argparse
import copy
import math
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import substring, unary_union

from tools.city_finish import gltf_triangles
from tools.city_design import flat_road_sections, land_geometry
from tools.city_package import asset_path, bounded_number, digest, validate, vector
from tools.city_pedestrian import curb_faces, horizontal_area, surface_faces
from tools.city_wayfinding import scene_constraints
from tools.gltf_mesh import set_mesh_faces
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.paving_uv import bake_scene
from tools.sign_lettering import FONT_CREDIT, FONT_LICENSE_PATH, text_faces
from tools.street_network import approaches
from tools.visual_primitives import box_faces, extrude_xy


def profile(path):
    cfg = read_json(path)
    if not isinstance(cfg, dict) or cfg.get("schema_version") != 1:
        raise ValueError("Unsupported intersection profile.")
    for key, low, high in (("crosswalk_depth_m", 2, 4), ("stripe_width_m", .3, .6),
                           ("stripe_spacing_m", .7, 1.2), ("stop_line_width_m", .2, .5),
                           ("maximum_junctions", 1, 8), ("triangle_budget", 1000, 80000)):
        if not bounded_number(cfg.get(key), low, high):
            raise ValueError("Intersection profile out of bounds: "+key)
    if not all(isinstance(cfg[k], int) for k in ("maximum_junctions", "triangle_budget")):
        raise ValueError("Intersection budgets must be integers.")
    if cfg["stripe_width_m"] >= cfg["stripe_spacing_m"]:
        raise ValueError("Crosswalk stripes must have gaps.")
    roles = {"metal", "housing", "border", "stop", "letter", "red", "amber", "green"}
    if set(cfg.get("palette", {})) != roles or any(not vector(c) or any(not 0 <= v <= 1 for v in c)
                                                     for c in cfg["palette"].values()):
        raise ValueError("Invalid intersection palette.")
    return cfg


def frame(line, at):
    at = min(max(at, .001), line.length-.001)
    p = np.asarray(line.interpolate(at).coords[0])
    t = np.asarray(line.interpolate(min(line.length, at+.1)).coords[0])-np.asarray(line.interpolate(max(0, at-.1)).coords[0])
    t /= np.linalg.norm(t)
    return p, t, np.array([t[1], -t[0]])


def rectangle(p, t, right, half_length, low, high):
    return Polygon([p+t*a+right*b for a, b in
                    [(-half_length, low), (half_length, low), (half_length, high), (-half_length, high)]])


def fixture_geometry(item, cfg):
    surfaces = []
    n = np.asarray(item["outward"])
    r = np.array([n[1], -n[0]])

    def face(points, role):
        world = [[float(r[0]*x+n[0]*z), float(y), float(r[1]*x+n[1]*z)] for x, y, z in points]
        surfaces.append((role+"_"+str(len(surfaces)), world, cfg["palette"][role], True))

    def box(center, size, role):
        for points in box_faces(center, size):
            face(points, role)

    box([0, .05, 0], [.24, .1, .24], "metal")
    if item["kind"] == "stop":
        box([0, 1.3, -.08], [.07, 2.6, .07], "metal")
        for radius, z, role in ((.46, 0, "border"), (.42, .022, "stop")):
            octagon = Polygon([(math.cos(math.pi/8+i*math.tau/8)*radius,
                                2.5+math.sin(math.pi/8+i*math.tau/8)*radius) for i in range(8)])
            for points in extrude_xy(octagon, .018, z):
                face(points, role)
        for points in text_faces("STOP", .17, 2.5, .037):
            face(points, "letter")
    else:
        box([0, 2.05, -.10], [.10, 4.1, .10], "metal")
        box([0, 3.65, 0], [.47, 1.34, .24], "border")
        box([0, 3.65, .05], [.40, 1.25, .25], "housing")
        for role, y in (("red", 4.02), ("amber", 3.65), ("green", 3.28)):
            disk = Point(0, y).buffer(.135, quad_segs=8)
            for points in extrude_xy(disk, .025, .19):
                face(points, role)
            # Flat hoods make the face readable from the driver without lights.
            box([0, y+.16, .235], [.35, .035, .23], "housing")
    return surfaces


def place_fixture(branch, at, kind, constraints, occupied, curb_side=1):
    for along in (at, at+1, at-1, at+2, at-2, at+3, at-3, at+4):
        if not 1 < along < branch["line"].length-1:
            continue
        p, t, right = frame(branch["line"], along)
        offsets = (.65, .8, 1.1, 1.4, 1.7, 2.3, 2.5)
        if kind == "signal":
            offsets = (*offsets, -.65, -.8, -1.1, -1.4, -1.7, -2.3, -2.5)
        for extra in offsets:
            extra *= curb_side
            anchor = p+right*(math.copysign(branch["width_m"]/2, extra)+extra)
            pole = Point(anchor).buffer(.19, quad_segs=4)
            if (not constraints["paving"].covers(pole.buffer(.1)) or
                    pole.intersects(constraints["walking"]) or
                    pole.intersects(constraints["apron"].buffer(.3)) or
                    pole.distance(constraints["roads"]) < .5 or
                    pole.distance(constraints["buildings"]) < .5 or
                    (not constraints["water"].is_empty and pole.distance(constraints["water"]) < 1) or
                    (not occupied.is_empty and pole.distance(occupied) < .6)):
                continue
            return dict(kind=kind, position=anchor.tolist(), outward=t.tolist(), base_y=constraints["paving_y"],
                        road_id=branch["road_id"], footprint=list(map(list, pole.exterior.coords)),
                        road_clearance_m=float(pole.distance(constraints["roads"])),
                        walking_strip_overlap_m2=float(pole.intersection(constraints["walking"]).area),
                        mounting_side="right" if extra > 0 else "opposite_curb")
    return None


def place_far_signal(branch, branches, at, constraints, occupied):
    """Mount beyond the junction, with the lenses facing the served approach."""
    _, facing, _ = frame(branch["line"], .001)
    node = np.asarray(branch["line"].coords[0])
    opposite = min(branches, key=lambda b: float(frame(b["line"], .001)[1] @ facing))
    if frame(opposite["line"], .001)[1] @ facing > -.85:
        # T junction: try the paved verge straight across, not a side street
        # whose head would face cross traffic. Normal clearance checks apply.
        opposite = {**branch, "line": LineString(
            [2*node-np.asarray(p) for p in branch["line"].coords])}
    # The far curb on the driver's right is the opposite branch's left curb.
    item = place_fixture(opposite, at, "signal", constraints, occupied, curb_side=-1)
    if item is None:
        return None
    if (np.asarray(item["position"])-node) @ facing >= 0:
        return None
    item.update(outward=facing.tolist(), road_id=branch["road_id"],
                mount_road_id=opposite["road_id"], mounting="far_side",
                mounting_side="right" if item["mounting_side"] == "opposite_curb" else "opposite_curb")
    return item


def geometry(map_data, selection, constraints, cfg):
    node, branches = approaches(map_data, selection["road_ids"], selection.get("junction_index", 0))
    control = selection.get("control")
    if control not in ("auto", "signals", "minor_stop", "uncontrolled"):
        raise ValueError("Choose auto, signals, minor_stop or uncontrolled, explicitly.")
    mapped = control == "auto"
    evidence = []
    controls = map_data.get("traffic_controls", [])
    if mapped:
        if selection.get("basis") != "mapped_nodes":
            raise ValueError("Automatic controls require mapped_nodes basis.")
        connected_ids = {r["source_feature_id"] for r in map_data["roads"] if r["id"] in {b["road_id"] for b in branches}}
        evidence = [c for c in controls if c["kind"] == "traffic_signals" and
                    len(set(c["source_way_ids"]) & connected_ids) >= 2 and
                    np.linalg.norm(np.asarray(c["position"])[[0, 2]]-node) < 3]
        control = "signals" if evidence else "minor_stop"
    minor = selection.get("stop_road_ids", [])
    if not mapped and control == "minor_stop" and (not minor or not set(minor).issubset({b["road_id"] for b in branches})):
        raise ValueError("Minor-road stop control requires connected stop_road_ids.")
    if control != "minor_stop" and minor:
        raise ValueError("Stop signs cannot be combined with signal/uncontrolled junctions.")
    # A manually chosen control type cannot claim to be source-backed.
    if not mapped and selection.get("basis") != "artist_inferred":
        raise ValueError("Current map lacks control-node evidence: basis must be artist_inferred.")
    if mapped and minor:
        raise ValueError("Automatic control cannot override mapped stops with stop_road_ids.")
    occupied = constraints["occupied"]
    areas, white, yellow, crossings, fixtures, skipped = [], [], [], [], [], []
    principal = frame(max(branches, key=lambda b: b["width_m"])["line"], 1)[1]
    for b in branches:
        line, width = b["line"], b["width_m"]
        if line.length < 12:
            skipped.append(dict(road_id=b["road_id"], reason="Flat approach too short."))
            continue
        p0, t0, _ = frame(line, 1)
        conflict = max([other["width_m"]/2/max(.35, abs(np.linalg.det(np.stack([
            t0, frame(other["line"], 1)[1]])))) for other in branches
                       if abs(t0 @ frame(other["line"], 1)[1]) < .85] or [width/2])
        source_id = next(r["source_feature_id"] for r in map_data["roads"] if r["id"] == b["road_id"])
        on_branch = [c for c in controls if source_id in c["source_way_ids"] and
                     line.distance(Point(np.asarray(c["position"])[[0, 2]])) < .15 and
                     1 < line.project(Point(np.asarray(c["position"])[[0, 2]])) < line.length-1]
        crossing_evidence = sorted([c for c in on_branch if c["kind"] == "crossing"],
                                   key=lambda c: line.project(Point(np.asarray(c["position"])[[0, 2]])))
        stop_evidence = [c for c in on_branch if c["kind"] == "stop"]
        center = (line.project(Point(np.asarray(crossing_evidence[0]["position"])[[0, 2]]))
                  if mapped and crossing_evidence else conflict+cfg["crosswalk_depth_m"]/2+1.0)
        for trial in (() if mapped else (center, center+1, center+2, center+3, center+4, center+5, center+6)):
            if trial+cfg["crosswalk_depth_m"]/2+3 > line.length:
                break
            q, _, qr = frame(line, trial)
            if all(Point(q+qr*side*(width/2+.35)).distance(constraints["paving"]) < .55 for side in (-1, 1)):
                center = trial
                break
        stop_at = center+cfg["crosswalk_depth_m"]/2+1.4
        if stop_at+2 > line.length:
            skipped.append(dict(road_id=b["road_id"], reason="Crosswalk/stop setback exceeds flat approach."))
            continue
        p, t, right = frame(line, center)
        allowed = line.buffer(width/2-.12, cap_style="flat").intersection(constraints["roads"])
        areas.append(line.buffer(width/2+.5, cap_style="flat"))
        ends = [Point(p+right*side*(width/2+.35)) for side in (-1, 1)]
        crossing_ok = (not mapped or bool(crossing_evidence)) and all(end.distance(constraints["paving"]) < .55 for end in ends)
        crossing = rectangle(p, t, right, cfg["crosswalk_depth_m"]/2, -width/2+.12, width/2-.12)
        if crossing_ok:
            stripes = []
            for offset in np.arange(-width/2+.5, width/2-.3, cfg["stripe_spacing_m"]):
                stripe = rectangle(p, t, right, cfg["crosswalk_depth_m"]/2,
                                   offset-cfg["stripe_width_m"]/2, offset+cfg["stripe_width_m"]/2).intersection(allowed)
                stripes.append(stripe)
            white.extend(stripes)
            crossings.append(dict(road_id=b["road_id"], center=p.tolist(),
                                  endpoints=[list(e.coords[0]) for e in ends], area=mapping(crossing),
                                  basis="mapped_node" if mapped else "artist_inferred", stripes=len(stripes),
                                  source_node_id=crossing_evidence[0]["id"] if mapped else None,
                                  dimensions_basis="artist_inferred"))
        else:
            skipped.append(dict(road_id=b["road_id"], reason="No existing paved landing at both crosswalk ends."))
        # Signal heads cover every arm, including outgoing one-way arms. This
        # is visual coverage only: source traffic direction remains unchanged.
        controlled = control == "signals" or (b["incoming"] and control == "minor_stop" and
                                              (bool(stop_evidence) if mapped else b["road_id"] in minor))
        if controlled:
            fixture = (place_far_signal(b, branches, stop_at-.5, constraints, occupied)
                       if control == "signals" else place_fixture(b, stop_at-.5, "stop", constraints, occupied))
            if fixture:
                fixture["axis"] = 0 if abs(t0 @ principal) > .85 else 1
                fixture["control_basis"] = "mapped_node" if mapped else "artist_inferred"
                fixture["source_node_ids"] = [c["id"] for c in (evidence if control == "signals" else stop_evidence)] if mapped else []
                fixture["placement_basis"] = "artist_inferred_curb_mount_for_mapped_approach" if mapped else "artist_inferred"
                fixtures.append(fixture)
                occupied = occupied.union(Polygon(fixture["footprint"]).buffer(.6))
                if b["incoming"]:
                    q, st, sr = frame(line, stop_at)
                    low, high = (-width/2+.3, width/2-.3) if b["oneway"] else (.12, width/2-.3)
                    white.append(rectangle(q, st, sr, cfg["stop_line_width_m"]/2, low, high).intersection(allowed))
            else:
                skipped.append(dict(road_id=b["road_id"], reason="No clear paved control-post location; stop bar omitted."))
        # Keep lane guides out of the intersection and crosswalk, not a square
        # patch painted over existing stripes. Existing asphalt is untouched.
        start = stop_at+.8 if controlled else center+cfg["crosswalk_depth_m"]/2+.5
        if line.length > start:
            tail = substring(line, start, line.length)
            for side in (-1, 1):
                edge = tail.offset_curve(side*(width/2-.28), join_style="round")
                white.append(edge.buffer(.05, cap_style="flat").intersection(allowed))
            if width >= 6 and not b["oneway"]:
                for side in (-1, 1):
                    yellow.append(tail.offset_curve(side*.13).buffer(.05, cap_style="flat").intersection(allowed))
            lane_count = b["traffic"].get("lanes", {}).get("total")
            if b["oneway"] and lane_count is not None:
                for lane in range(1, lane_count):
                    offset = -width/2+width*lane/lane_count
                    for along in np.arange(0, tail.length, 6):
                        stripe = substring(tail, along, min(along+2.4, tail.length)).offset_curve(offset)
                        white.append(stripe.buffer(.05, cap_style="flat").intersection(allowed))
    return dict(node=node.tolist(), selection=selection, crossings=crossings, fixtures=fixtures, skipped=skipped,
                control_type=control if fixtures or evidence else "unresolved",
                control_basis="mapped_nodes" if mapped else "artist_inferred",
                mask=unary_union(areas), white=unary_union(white), yellow=unary_union(yellow))


def run(manifest_path, plan_path, output, profile_path=ROOT / "config/intersection_profile.json"):
    manifest_path, output = Path(manifest_path), Path(output)
    data = validate(manifest_path)
    if output.exists():
        raise ValueError("Intersection output must be new; existing cities are never overwritten.")
    if output.resolve().is_relative_to(manifest_path.resolve().parent) or manifest_path.resolve().parent.is_relative_to(output.resolve()):
        raise ValueError("Intersection output must be separate from source.")
    if data.get("intersections"):
        raise ValueError("Intersection pass already applied.")
    plan, cfg = read_json(plan_path), profile(profile_path)
    if not isinstance(plan, dict) or plan.get("schema_version") != 1 or not isinstance(plan.get("junctions"), list):
        raise ValueError("Unsupported intersection plan.")
    if not 1 <= len(plan["junctions"]) <= cfg["maximum_junctions"]:
        raise ValueError("Intersection plan exceeds its junction budget.")
    seen = set()
    for spec in plan["junctions"]:
        if not isinstance(spec, dict) or set(spec)-{"road_ids", "junction_index", "control", "stop_road_ids", "basis"}:
            raise ValueError("Intersection selections cannot contain geometry overrides.")
        ids = spec.get("road_ids")
        if not isinstance(ids, list) or len(ids) != 2 or any(not isinstance(r, str) for r in ids):
            raise ValueError("Junction requires two source road IDs.")
        key = (*sorted(ids), spec.get("junction_index", 0))
        if key in seen:
            raise ValueError("Duplicate intersection selection.")
        seen.add(key)
    map_data = read_json(asset_path(manifest_path, data["map"]))
    constraints = scene_constraints(manifest_path, data, map_data)
    # Extend only the existing flat-ground pavement around selected junctions.
    # Union/re-export, not stacked slabs; keep roads/water/buildings/aprons clear.
    old_paving = constraints["paving"]
    nodes = [approaches(map_data, s["road_ids"], s.get("junction_index", 0))[0] for s in plan["junctions"]]
    vicinity = unary_union([Point(n).buffer(28) for n in nodes])
    safe_land = (land_geometry(map_data, flat_only=True).difference(constraints["buildings"].buffer(.3))
                 .difference(constraints["water"].buffer(.8)).difference(constraints["apron"]))
    flat_area, elevated = [], []
    for road in map_data["roads"]:
        points = np.asarray(road["centerline"])
        for a, b in zip(points, points[1:]):
            line = LineString([a[[0, 2]], b[[0, 2]]])
            if not road.get("is_bridge") and np.allclose([a[1], b[1]], .025, atol=.005):
                flat_area.append(line.buffer(road["width_m"]/2, cap_style="flat"))
            else:
                elevated.append(line.buffer(road["width_m"]/2+3, cap_style="flat"))
    safe_land = safe_land.difference(unary_union(elevated))
    added = (unary_union(flat_area).buffer(2.9, join_style="round").difference(
        constraints["roads"].buffer(.08, join_style="mitre")).intersection(vicinity).intersection(safe_land)
             .difference(old_paving))
    constraints["paving"] = old_paving.union(added)
    junctions = []
    for spec in plan["junctions"]:
        item = geometry(map_data, spec, constraints, cfg)
        if any(np.linalg.norm(np.asarray(item["node"])-other["node"]) < 40 for other in junctions):
            raise ValueError("Selected intersection treatment areas are too close; choose a separate pass.")
        junctions.append(item)
        for fixture in item["fixtures"]:
            constraints["occupied"] = constraints["occupied"].union(Polygon(fixture["footprint"]).buffer(.6))
    mask = unary_union([j["mask"] for j in junctions])
    street = next(e for e in data["visual_overrides"] if any(
        n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"]))
    scene = asset_path(manifest_path, street["scene"])
    gltf = read_json(scene)
    set_mesh_faces(gltf, "sidewalk", surface_faces(constraints["paving"], constraints["paving_y"]))
    old_curb = horizontal_area(scene, "curb")
    curb = old_curb.union(added.intersection(constraints["roads"].buffer(.38, join_style="mitre")))
    set_mesh_faces(gltf, "curb", curb_faces(constraints["paving"], curb, constraints["paving_y"]))
    for role, y in (("white", .034), ("yellow", .032)):
        faces = gltf_triangles(scene, role)
        keep = []
        for face in faces:
            tri = np.asarray(face)
            if np.ptp(tri[:, 1]) > .002:
                raise ValueError("Expected flat road markings.")
            area = Polygon(tri[:, [0, 2]]).difference(mask)
            keep.extend(surface_faces(area, float(tri[0, 1])))
        area = unary_union([j[role] for j in junctions])
        keep.extend(surface_faces(area, y))
        if keep:
            set_mesh_faces(gltf, role, keep)
    assemblies = [(j, f, fixture_geometry(f, cfg)) for j in junctions for f in j["fixtures"]]
    count = sum(sum(len(s[1])-2 for s in surfaces) for _, _, surfaces in assemblies)
    if count > cfg["triangle_budget"]:
        raise ValueError("Intersection fixtures exceed triangle budget.")
    output.mkdir(parents=True)
    for relative in data["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "intersections"
    folder.mkdir()
    write_json(folder / "unbaked.gltf", gltf)
    chart_ids = []
    for relative in ("pedestrian/charts.json", "design/streets/design.json"):
        if relative in data["files"]:
            previous = read_json(asset_path(manifest_path, relative))
            chart_ids.extend(r["source_road_id"] for r in previous.get("roads", []))
            chart_ids.extend(previous.get("decorated_road_ids", []))
    chart_ids.extend(f["road_id"] for j in junctions for f in j["fixtures"])
    chart_ids.extend(c["road_id"] for j in junctions for c in j["crossings"])
    chart_ids = list(dict.fromkeys(chart_ids))
    charts = flat_road_sections(map_data, chart_ids)
    uv = bake_scene(folder / "unbaked.gltf", folder / "streets.gltf", dict(roads=charts),
                    [r["id"] for r in charts], triangle_budget=100000)
    write_json(folder / "paving_uv.json", uv)
    result = copy.deepcopy(data)
    target = result["visual_overrides"][data["visual_overrides"].index(street)]
    target["scene"] = "intersections/streets.gltf"
    target["attribution"] = "intersections/ATTRIBUTION.md"
    for index, (_, item, surfaces) in enumerate(assemblies):
        relative = f"intersections/control_{index}.gltf"
        export_gltf(surfaces, output / relative, batch_prefixes={role+"_": "Traffic_"+role for role in cfg["palette"]})
        item["scene"] = relative
        layer = dict(scene=relative, attribution="intersections/ATTRIBUTION.md",
                     translation=[item["position"][0], item["base_y"], item["position"][1]])
        if item["kind"] == "signal":
            layer["signal_axis"] = item["axis"]
        result.setdefault("visual_layers", []).append(layer)
    for j in junctions:
        j.pop("white")
        j.pop("yellow")
        j["treatment_area"] = mapping(j.pop("mask"))
    report = dict(kind="SOURCE_LINKED_OR_EXPLICITLY_INFERRED_INTERSECTION_VISUALS", source_manifest_sha256=digest(manifest_path),
                  junctions=junctions, profile=cfg, fixture_triangles=count, collision_changed=False,
                  road_geometry_changed=False, paving_geometry_changed=True, new_paving_area_m2=float(added.area),
                  imagery_used=False, network_used=False,
                  limitations=["Control existence/centers use source nodes in auto mode; physical curb mounts and dimensions are artist-inferred.",
                               "Existing raised curbs retained; crossings are not surveyed accessible routes.",
                               "Signals are visual-only; no AI traffic or enforcement."])
    write_json(folder / "report.json", report)
    write_json(folder / "plan.json", plan)
    (folder / "ATTRIBUTION.md").write_text(
        "# Original intersection kit\n\n"+map_data.get("attribution", "")+
        "\n\nCrossings, controls and placements are explicitly artist-inferred, not surveyed traffic controls "
        "or legal/accessibility guidance. Lettering: "+FONT_CREDIT+
        " No imagery, downloaded models or textures. Existing source "
        "restrictions remain. Original road/bridge/paving/building collision is unchanged.\n", encoding="utf-8")
    shutil.copyfile(FONT_LICENSE_PATH, folder / "OFL.txt")
    for path in folder.iterdir():
        result["files"]["intersections/"+path.name] = digest(path)
    result["intersections"] = "intersections/report.json"
    result["rendering_repairs"] = {**data.get("rendering_repairs", {}), "paving_uv": "intersections/paving_uv.json"}
    result["name"] = data["name"].split(" / ")[0]+" / intersection controls"
    result["credits"] = data.get("credits", "")+"\nIntersection markings and controls: artist-inferred visual design."
    result["design_views"] = [*data.get("design_views", []), *[
        dict(name=f"intersection_{i}", position=[j["node"][0]+14, 16, j["node"][1]+18],
             target=[j["node"][0], 0, j["node"][1]], fov=65) for i, j in enumerate(junctions)]]
    result["redistribution_approved"] = False
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("city", "plan", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run(args.city, args.plan, args.output)
        print(f"Intersections: {len(report['junctions'])} junctions / {report['fixture_triangles']} fixture triangles.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

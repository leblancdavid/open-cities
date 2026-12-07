"""Explicit additive unlit fixtures on exported sidewalks and verified low-rise walls."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon, shape
from shapely.ops import unary_union

from tools.building_templates import generate
from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_facade_relief import scene_geometry
from tools.city_finish import entrance_reservations, existing_prop_footprints
from tools.city_package import asset_path, digest, validate
from tools.lamp_props import STREET_VARIANTS, WALL_VARIANTS, fixture_geometry
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit


MAX_NEW_BATCH_STREET_FIXTURES = 12


class FixtureReviewRequired(ValueError):
    def __init__(self, reason, review):
        super().__init__(reason)
        self.review = review


def review_views(report):
    views = []
    added = report["placements"][report.get("retained_instances", 0):]
    for index, item in enumerate(added[:2]):
        p, n, t = item["position"], item["outward"], item["tangent"]
        views.append(dict(name=f"new_fixture_{index}", fov=55, target=[p[0], p[1]+2.7, p[2]],
            position=[p[0]+n[0]*10+t[0]*4, p[1]+3.7, p[2]+n[1]*10+t[1]*4]))
    return views


def policy(path=ROOT / "config/lamp_props.json"):
    cfg = read_json(path)
    if cfg.get("schema_version") != 1 or cfg.get("version") != 1:
        raise ValueError("Unsupported lamp profile.")
    for key, low, high in (("spacing_m", 16, 40), ("end_clearance_m", 10, 20),
                          ("minimum_existing_lamp_distance_m", 12, 24),
                          ("maximum_street_instances", 1, 80),
                          ("maximum_wall_instances", 1, 80), ("triangle_budget", 100, 20000)):
        v = cfg.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v) or not low <= v <= high:
            raise ValueError("Invalid lamp profile: "+key)
        if key.startswith("maximum_") or key == "triangle_budget":
            if not isinstance(v, int):
                raise ValueError("Lamp budgets must be integers: "+key)
    for key, variants in (("street_variants", STREET_VARIANTS), ("wall_variants", WALL_VARIANTS)):
        if not cfg.get(key) or any(v not in variants for v in cfg[key]):
            raise ValueError("Unsupported lamp variants.")
    return cfg


def variant_for(identity, variants):
    return variants[int.from_bytes(hashlib.sha256(identity.encode()).digest()[:4], "big") % len(variants)]


def check_native_support(text, city_path, city, report_key="lamp_props"):
    expected = sum(item.get("support", {}).get("method") == "whole_base_clipped_exported_triangles"
                   for item in read_json(asset_path(city_path, city[report_key]))["placements"])
    rows = [json.loads(line.split("FIXTURE_SUPPORT: ", 1)[1]) for line in text.splitlines()
            if line.startswith("FIXTURE_SUPPORT: ")]
    if (len(rows) != 1 or rows[0].get("kind") != "EXPORTED_FIXTURE_SUPPORT" or
            rows[0].get("passed") is not True or type(rows[0].get("qualified_street_bases")) is not int or
            rows[0].get("qualified_street_bases") != expected or rows[0].get("failures", [])):
        raise ValueError("Missing or failed native fixture support evidence.")
    return rows[0]


def sidewalk_faces(city_path, city, *, road_only=False):
    faces = []
    entries = [entry for entry in city["visual_overrides"] if any(
        name == "mapped_roads" or name.startswith("road_") for name in entry.get("original_visual_names", []))]
    entries += [entry for entry in city.get("visual_layers", []) if
                entry.get("kind") == "authored_sidewalk_support" and entry.get("reviewed") is True]
    if city.get("terrain_sidewalks"):
        from tools.city_terrain_sidewalks import support_entries
        entries += support_entries(city_path, city, road_only=road_only)
    for entry in entries:
        gltf, buffers = load_scene(asset_path(city_path, entry["scene"]))
        offsets = node_offsets(gltf)
        for i, node in enumerate(gltf["nodes"]):
            if "mesh" not in node:
                continue
            for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
                material = gltf["materials"][primitive["material"]]
                if material.get("name") != "sidewalk":
                    continue
                if primitive.get("mode", 4) != 4:
                    raise ValueError("Unsupported sidewalk primitive.")
                points = accessor(gltf, buffers, primitive["attributes"]["POSITION"])
                points = points+offsets[i]+entry.get("translation", [0, 0, 0])
                ids = accessor(gltf, buffers, primitive["indices"]).ravel()
                faces.extend(points[ids].reshape(-1, 3, 3))
    return np.asarray(faces)


class Paving:
    """Actual exported affine paving support, not a DEM guess for a raised sidewalk."""
    def __init__(self, faces):
        self.faces = np.asarray(faces)
        self.polygons = [Polygon(f[:, [0, 2]]) for f in self.faces]
        self.area = unary_union(self.polygons)
        self.surface = TriangleSurface(faces)

    def height(self, xz):
        values = []
        for face, polygon in zip(self.faces, self.polygons):
            if polygon.area < 1e-8 or not polygon.covers(Point(xz)):
                continue
            matrix = np.column_stack((face[:, 0], face[:, 2], np.ones(3)))
            a, b, c = np.linalg.solve(matrix, face[:, 1])
            values.append(float(a*xz[0]+b*xz[1]+c))
        if not values or max(values)-min(values) > .02:
            raise ValueError("Missing or ambiguous paving support.")
        return sum(values)/len(values)

    def qualify(self, footprint, limits):
        return self.surface.qualify(footprint, limits)


def supported_street_road(road):
    tags = road.get("properties", {})
    return (not road.get("is_bridge") and not road.get("is_tunnel") and
            tags.get("bridge") in (None, "no") and tags.get("tunnel") in (None, "no") and
            str(tags.get("layer", "0")) == "0")


def street_anchor(line, width_m, side, along):
    p = np.asarray(line.interpolate(along).coords[0])
    tangent = np.asarray(line.interpolate(along+.1).coords[0])-np.asarray(line.interpolate(along-.1).coords[0])
    tangent /= np.linalg.norm(tangent)
    outward = np.array([-tangent[1], tangent[0]])*side
    return p+outward*(width_m/2+1.25), tangent, outward


def street_placements(data, paving, reserved, existing_lamps, cfg, inherited_ids=(), *, batch_deferred=None):
    """Fixed source-distance slots; skipped slots remain holes, never shifted to fill quotas."""
    obstacles = unary_union([
        reserved,
        *[Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(.5) for b in data["buildings"]],
        *[Polygon(np.asarray(t)[:, [0, 2]]).buffer(1) for t in data.get("water", {}).get("triangles", [])],
        *[LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+.5)
          for r in data["roads"]]])
    placed, skipped = [], []
    if len({road["id"] for road in data["roads"]}) != len(data["roads"]):
        raise ValueError("Street-fixture slots require unique stable road IDs.")
    support_limits = support_policy()
    lamps = [Point(p) for p in existing_lamps]
    for road in sorted(data["roads"], key=lambda r: r["id"]):
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        if not supported_street_road(road) or line.length < 2*cfg["end_clearance_m"]:
            skipped.append(dict(source_id=road["id"], reason="Unsupported bridge/tunnel/layer or insufficient supported length."))
            continue
        for side in (-1, 1):
            start = cfg["end_clearance_m"]+(cfg["spacing_m"]/2 if side == 1 else 0)
            for slot, along in enumerate(np.arange(start, line.length-cfg["end_clearance_m"], cfg["spacing_m"])):
                identity = f"{road['id']}/lamp/{side}/{slot}"
                if identity in inherited_ids:
                    continue
                if len(placed) >= cfg["maximum_street_instances"]:
                    if batch_deferred is None:
                        skipped.append(dict(anchor_id=identity, reason="Street fixture budget exhausted."))
                    else:
                        batch_deferred.append(dict(anchor_id=identity, reason="Cumulative street fixture budget reached."))
                    continue
                if batch_deferred is not None and len(placed) >= MAX_NEW_BATCH_STREET_FIXTURES:
                    batch_deferred.append(dict(anchor_id=identity, reason="Per-pass street fixture budget reached; rerun on this candidate."))
                    continue
                anchor, tangent, outward = street_anchor(line, road["width_m"], side, along)
                p = anchor-outward*(road["width_m"]/2+1.25)
                # All variants fit this envelope, including the complete overhead arm.
                envelope = Polygon([anchor+tangent*x+outward*z for x, z in
                                    [(-.30, -.67), (.30, -.67), (.30, .30), (-.30, .30)]])
                walking = LineString([p-tangent*2+outward*(road["width_m"]/2+3),
                                      p+tangent*2+outward*(road["width_m"]/2+3)]).buffer(.9)
                reason = None
                if any(Point(anchor).distance(lamp) < cfg["minimum_existing_lamp_distance_m"] for lamp in lamps):
                    reason = "Preserved nearby streetlight."
                elif (not paving.area.covers(envelope.buffer(.1)) or not paving.area.buffer(.02).covers(walking)
                      or obstacles.intersects(envelope) or walking.intersects(envelope)):
                    reason = "Whole fixture or walking clearance blocked/unsupported."
                else:
                    try:
                        base = Polygon([anchor+tangent*x+outward*z for x, z in
                                        [(-.16, -.16), (.16, -.16), (.16, .16), (-.16, .16)]])
                        support = paving.qualify(base, support_limits)
                        y = support["elevation_m"]
                    except ValueError as error:
                        reason = str(error)
                if reason:
                    skipped.append(dict(anchor_id=identity, reason=reason))
                    continue
                placed.append(dict(anchor_id=identity, source_road_id=road["id"], source_side=side,
                    source_distance_m=float(along), variant=variant_for(road["id"], cfg["street_variants"]),
                    kit="street_furniture", kit_version=3, basis="artist_inferred", profile_version=cfg["version"],
                    position=[float(anchor[0]), y, float(anchor[1])], tangent=tangent.tolist(),
                    outward=outward.tolist(), footprint=list(map(list, envelope.exterior.coords)),
                    support=dict(support, kind="exported_sidewalk_triangles")))
                lamps.append(Point(anchor))
    return placed, skipped


def wall_placements(building, report, cfg):
    """Only solid space beside existing authored doors, never invent entrances."""
    ring = np.asarray(building["footprint"], dtype=float)[:, [0, 2]]
    placed = []
    for side in sorted({o["side"] for o in report["openings"] if o["kind"] == "door"}):
        a, b = ring[side], ring[(side+1) % len(ring)]
        length = np.linalg.norm(b-a)
        tangent = (b-a)/length
        outward = np.array([tangent[1], -tangent[0]])
        openings = [o for o in report["openings"] if o["side"] == side]
        for door in (o for o in openings if o["kind"] == "door"):
            for sign in (-1, 1):
                u = door["center_u_m"]+sign*(door["width_m"]/2+.45)
                y = min(2.5, report["height_m"]-.7)
                if u < .4 or u > length-.4 or y < 2.2:
                    continue
                if any(abs(u-o["center_u_m"]) < o["width_m"]/2+.25 and
                       o["bottom"] < y+.32 and o["top"] > y-.32 for o in openings):
                    continue
                identity = f"{building['id']}/wall-lamp/{side}/{door['center_u_m']:.4f}/{sign}"
                xz = a+tangent*u
                placed.append(dict(anchor_id=identity, building_id=building["id"], kit="building_life",
                    kit_version=2, profile_version=cfg["version"], basis="artist_inferred",
                    variant=variant_for(identity, cfg["wall_variants"]),
                    position=[float(xz[0]), float(building["footprint"][0][1]+y), float(xz[1])],
                    tangent=tangent.tolist(), outward=outward.tolist(),
                    support=dict(kind="verified_shared_lowrise_wall", side=side, center_u_m=u)))
    return placed


def world_geometry(item):
    p = np.array(item["position"])
    t, n = np.array(item["tangent"]), np.array(item["outward"])
    result = []
    for name, face, color, inferred in fixture_geometry(item["variant"]):
        points = [[float(p[0]+t[0]*x+n[0]*z), float(p[1]+y), float(p[2]+t[1]*x+n[1]*z)]
                  for x, y, z in face]
        if t[0]*n[1]-t[1]*n[0] < 0:
            points.reverse()
        result.append((name, points, color, inferred))
    return result


def build(city_path, output, profile=ROOT / "config/lamp_props.json", extend_existing=False, *, bulk=False):
    city_path, output = Path(city_path), Path(output)
    original = validate(city_path)
    if bulk:
        extend_existing = bool(original.get("lamp_props"))
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new, separate fixture package.")
    if original.get("lamp_props") and not extend_existing:
        raise ValueError("Fixtures already applied; preserve inherited placements.")
    if extend_existing and not original.get("lamp_props"):
        raise ValueError("Fixture continuation requires an inherited fixture report.")
    cfg = policy(profile)
    data = read_json(asset_path(city_path, original["map"]))
    faces = sidewalk_faces(city_path, original, road_only=True)
    paving = Paving(faces)
    previous = {}
    if extend_existing:
        from tools.fixture_continuation import load
        try:
            previous = load(city_path, original, data, cfg, paving)
        except ValueError as error:
            if bulk:
                raise FixtureReviewRequired(str(error), {}) from error
            raise
    retained = copy.deepcopy(previous.get("placements", []))
    inherited_ids = {item["anchor_id"] for item in retained}
    remaining = dict(cfg, maximum_street_instances=cfg["maximum_street_instances"]-previous.get("street_count", 0))
    reserved = [existing_prop_footprints(city_path, original).buffer(.4),
                entrance_reservations(city_path, original, data)]
    # Conservative endpoint exclusions include intersections, crossings, ramps and bridge approaches.
    reserved.extend(Point(p).buffer(10) for r in data["roads"]
                    for p in np.asarray(r["centerline"])[[0, -1]][:, [0, 2]])
    reserved.extend(LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(r["width_m"]/2+5)
                    for r in data["roads"] if not supported_street_road(r))
    if original.get("intersections"):
        junctions = read_json(asset_path(city_path, original["intersections"]))
        reserved.extend(shape(c["area"]).buffer(3) for j in junctions["junctions"] for c in j["crossings"])
    inherited = read_json(asset_path(city_path, "finish/report.json")).get("instances_data", []) if "finish/report.json" in original["files"] else []
    lamps = [i["position"][::2] for i in inherited if i["kind"] == "lamp"]
    lamps += [item["position"][::2] for item in retained if item["kit"] == "street_furniture"]
    deferred = [] if bulk else None
    placements, skipped = (street_placements(data, paving, unary_union(reserved), lamps, remaining, inherited_ids,
                                             batch_deferred=deferred) if len(faces) else
                           ([], [dict(reason="No inspectable exported sidewalk; street placement requires review.")]))
    considered = len(placements)+len(deferred or [])+sum("anchor_id" in row for row in skipped)
    lookup = {b["id"]: b for b in data["buildings"]}
    walls = []
    for entry in sorted(original["visual_overrides"], key=lambda e: e.get("building_id", "")):
        if extend_existing:
            break  # Street-only continuation; inherited wall fixtures/attachments remain exact.
        identity = entry.get("building_id")
        if not identity:
            continue
        relative = (Path(entry["scene"]).parent / "design.json").as_posix()
        try:
            if relative not in original["files"] or not entry["scene"].startswith("templates/"):
                raise ValueError("No verified shared low-rise wall/opening catalog.")
            report = read_json(asset_path(city_path, relative))
            if report.get("generator") != "lowrise":
                raise ValueError("Other building families retain existing fittings; adapter requires review.")
            building = copy.deepcopy(lookup[identity])
            if not np.allclose(np.asarray(building["footprint"])[:, 1], building["footprint"][0][1]):
                raise ValueError("Non-rigid building support requires review.")
            variant = dict(generator="lowrise", roof=report["roof"], layout=report["layout"], palette=report["palette_name"])
            if any("kind" in d for d in report.get("facade_details", [])):
                variant["facade_detail"] = "framed"
            for p in building["footprint"]:
                p[1] = 0
            surfaces, baseline = generate(building, variant, report["front_edge"])
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp)/"baseline.gltf"
                export_gltf(surfaces, path, batch_prefixes={r+"_": r for r in baseline["palette"]})
                expected, actual = scene_geometry(path), scene_geometry(asset_path(city_path, entry["scene"]))
                if expected.keys() != actual.keys() or any(expected[k].shape != actual[k].shape or not np.allclose(
                        expected[k], actual[k], atol=.001, rtol=0) for k in expected):
                    raise ValueError("Shared template geometry changed; preserve reviewed architecture.")
            candidates = wall_placements(building, report, cfg)
            for item in candidates:
                # Shared low-rise geometry is centered locally; retain its exact support transform.
                cx, cz = baseline["source_center_xz"]
                translation = entry.get("translation", [0, 0, 0])
                item["position"] = (np.array(item["position"])-[cx, 0, cz]+np.array(translation)).tolist()
                item["support"].update(translation=translation, elevation_m=translation[1])
                if len(walls) >= cfg["maximum_wall_instances"]:
                    raise ValueError("Wall fixture budget exhausted.")
                geometry = world_geometry(item)
                points = np.array([p for _, face, _, _ in geometry for p in face])
                envelope = MultiPoint(points[:, [0, 2]]).convex_hull
                others = unary_union([Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(.1)
                                      for b in data["buildings"] if b["id"] != identity])
                if envelope.intersects(others) or envelope.intersects(unary_union(reserved[:1])):
                    skipped.append(dict(anchor_id=item["anchor_id"], reason="Inherited prop/adjacent building envelope."))
                    continue
                walls.append(item)
            if not candidates:
                skipped.append(dict(building_id=identity, reason="No clear solid wall beside authored doors."))
        except (ValueError, KeyError) as error:
            skipped.append(dict(building_id=identity, reason=str(error)))
    review = (dict(considered_street_slots=considered, added_street_count=len(placements),
                   added_wall_count=len(walls), retained_instances=len(retained), skipped=skipped,
                   deferred=deferred, deferred_count=len(deferred)) if bulk else None)
    placements += walls
    if not placements:
        reason = "No new safe fixture placements; current map retained."
        if bulk:
            raise FixtureReviewRequired(reason, review)
        raise ValueError(reason)
    geometry = [world_geometry(p) for p in placements]
    triangles = sum(len(face)-2 for g in geometry for _, face, _, _ in g)
    if triangles+previous.get("geometry_triangles", 0) > cfg["triangle_budget"]:
        raise ValueError("Fixture triangle budget exceeded; no partial package published.")
    return publish(city_path, original, output, data, cfg, placements, walls, skipped, geometry, triangles, previous,
                   retained, review)


def publish(city_path, original, output, data, cfg, placements, walls, skipped, geometry, triangles, previous,
            retained, review):
    """Assemble privately and publish only a validated additive package."""
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".fixture-candidate-", dir=output.parent))
    try:
        report = assemble(city_path, original, temporary, data, cfg, placements, walls, skipped, geometry, triangles,
                          previous, retained, review)
        if output.exists():
            raise ValueError("Fixture destination appeared during assembly.")
        temporary.rename(output)
        return report
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # Only this invocation's private assembly directory.


def assemble(city_path, original, output, data, cfg, placements, walls, skipped, geometry, triangles, previous,
             retained, review):
    city = copy.deepcopy(original)
    for relative in original["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    folder = "lamp_props/"+digest(city_path)[:16]
    (output / folder).mkdir(parents=True)
    attribution = folder+"/ATTRIBUTION.md"
    (output / attribution).write_text(
        "Original shared unlit lamp props. Artist-inferred variants and placements, not surveyed fixtures. "
        "No emission, active lights, day/night logic, collision, access or interiors added.\n", encoding="utf-8")
    for item, surfaces in zip(placements, geometry):
        center = np.array(item["position"])
        local = [(n, (np.asarray(f)-center).tolist(), c, i) for n, f, c, i in surfaces]
        scene = folder+"/"+hashlib.sha256(item["anchor_id"].encode()).hexdigest()[:20]+".gltf"
        export_gltf(local, output / scene, batch_prefixes={"metal_": "Fixture_metal", "lamp_": "Fixture_lamp"})
        points = np.array([p for _, face, _, _ in surfaces for p in face])
        item.update(scene=scene, bounds_min=points.min(axis=0).tolist(), bounds_max=points.max(axis=0).tolist(),
                     footprint=list(map(list, MultiPoint(points[:, [0, 2]]).convex_hull.exterior.coords)))
        descriptor = dict(scene=scene, attribution=attribution, translation=center.tolist())
        from tools.fixture_continuation import signature
        item.update(scene_sha256=digest(output / scene), instance_sha256=signature(descriptor))
        city.setdefault("visual_layers", []).append(descriptor)
    from tools.fixture_continuation import state
    report = dict(schema_version=1, kind="INFERRED_UNLIT_FIXTURE_PROPS", source_city_sha256=digest(city_path),
        placements=retained+placements, skipped=previous.get("skipped", [])+skipped, profile=cfg,
        geometry_triangles=previous.get("geometry_triangles", 0)+triangles,
        street_count=previous.get("street_count", 0)+len(placements)-len(walls),
        wall_count=previous.get("wall_count", 0)+len(walls), map_changed=False,
        added_street_count=len(placements)-len(walls), retained_instances=len(retained),
        new_geometry_triangles=triangles, continuation_state=state(data, retained+placements, city),
        collision_changed=False, inherited_assets_preserved=True, active_lights_added=False,
         automatic_pipeline_adapter="review_required_explicit_additive_adapter_only",
         spacing_policy="Fixed source-distance slots; inherited lights preserved, blocked slots reported, no uniform illumination claim.")
    if review is not None:
        report.update(review, automatic_pipeline_adapter="available_with_review_limits")
    if previous:
        report["inherited_report"] = dict(path=original["lamp_props"], sha256=original["files"][original["lamp_props"]])
        report["continuation_scope"] = "Street slots only; no inherited fixture or wall attachment regeneration."
    relative = folder+"/report.json"
    write_json(output / relative, report)
    from tools.fixture_continuation import MAXIMUM_REPORT_BYTES
    if (output / relative).stat().st_size > MAXIMUM_REPORT_BYTES:
        raise ValueError("Expanded fixture report exceeds its byte budget.")
    city["lamp_props"] = relative
    for path in (output / folder).iterdir():
        city["files"][folder+"/"+path.name] = digest(path)
    write_json(output / "city.json", city)
    validate(output / "city.json")
    coverage = audit(output / "city.json", inherited_scenes=set(original["files"]), preserve_inherited=True)
    coverage_path = folder+"/scenery_finish.json"
    write_json(output / coverage_path, coverage)
    city["files"][coverage_path] = digest(output / coverage_path)
    city["scenery_finish"] = coverage_path
    write_json(output / "city.json", city)
    validate(output / "city.json")
    from tools.city_coverage import publish as publish_coverage
    publish_coverage(output / "city.json", folder+"/coverage")
    final = validate(output / "city.json")
    if (any(final["files"].get(path) != value or digest(output / path) != value for path, value in original["files"].items())
            or validate(city_path) != original):
        raise ValueError("Inherited fixture package changed during assembly.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/lamp_props.json")
    parser.add_argument("--allow-inferred-props", action="store_true", required=True)
    parser.add_argument("--extend-existing", action="store_true",
                        help="Continue qualified street slots only; preserve inherited fixture bytes/records.")
    args = parser.parse_args()
    report = build(args.city, args.output, args.profile, extend_existing=args.extend_existing)
    print("Unlit fixtures:", report["street_count"], "street,", report["wall_count"], "wall;", len(report["skipped"]), "review/skipped.")


if __name__ == "__main__":
    main()

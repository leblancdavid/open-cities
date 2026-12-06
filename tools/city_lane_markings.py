"""Inferred lane dividers for explicitly mapped one-way streets with known lane counts."""
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import LineString, Polygon, mapping, shape
from shapely.ops import substring, transform, unary_union

from tools.city_coverage import publish
from tools.city_design import footprint, supported_paving_faces
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit

MAX_NEW_ROADS = 8
MAX_TRIANGLES = 6000


class LaneReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped


def load_profile(name):
    profiles = read_json(ROOT / "config/lane_markings.json")
    if (profiles.get("schema_version") != 1 or not isinstance(name, str)
            or name not in profiles["profiles"]):
        raise ValueError("Choose an explicit supported road paint profile.")
    return profiles["profiles"][name]


def review_views(report):
    added = report["placements"][report.get("retained_roads", 0):]
    return [dict(row["review_camera"], name=f"lane_{index:02}") for index, row in enumerate(added)]


def elevated(road):
    tags = road.get("properties", {})
    return (road.get("is_bridge") or road.get("is_tunnel") or tags.get("bridge") not in (None, "no")
            or tags.get("tunnel") not in (None, "no") or str(tags.get("layer", 0)) != "0")


def lane_count(road):
    tags = road.get("properties", {})
    if (elevated(road) or tags.get("oneway") not in ("yes", "1", "true", "-1")
            or tags.get("junction") not in (None, "no") or tags.get("lane_markings") == "no"
            or tags.get("highway") not in ("primary", "secondary", "tertiary", "residential", "unclassified")
            or tags.get("surface") not in ("asphalt", "concrete", "paved")
            or any(tags.get(key) for key in ("lanes:both_ways", "lanes:backward", "lanes:conditional", "turn:lanes"))):
        return 0
    lanes = str(tags.get("lanes", ""))
    if lanes in ("2", "3", "4") and 2.65 <= road["width_m"]/int(lanes) <= 4.25:
        return int(lanes)
    return 0


def stripes(line, width, lanes, surface, reserved, cfg):
    result = []
    limits = dict(maximum_slope=.16, maximum_relief_m=.45, maximum_overlap_delta_m=.012,
                  maximum_intersecting_triangles=128)
    clearance = cfg["end_clearance_m"]
    dash = cfg["dash_m"]
    for index in range(1, lanes):
        offset = (index/lanes-.5)*width
        axis = line.offset_curve(offset, join_style="mitre") if offset else line
        if axis.geom_type != "LineString" or not axis.is_simple:
            continue
        for at in np.arange(clearance, axis.length-clearance-dash, dash+cfg["gap_m"]):
            stroke = substring(axis, float(at), float(at+dash)).buffer(cfg["stripe_width_m"]/2, cap_style="flat")
            if not stroke.is_valid or reserved.intersects(stroke) or not surface.coverage.covers(stroke.buffer(.04)):
                continue
            try:
                support = surface.qualify(stroke, limits)
            except ValueError:
                continue
            result.append((stroke, support))
    return result


def build(city_path, output, profile):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate lane paint output.")
    cfg = load_profile(profile)
    if city.get("intersections") or any(
            name == "mapped_roads" or name.startswith("road_")
            for entry in city["visual_overrides"] for name in entry["original_visual_names"]):
        raise ValueError("Existing road visuals need separate review.")
    previous = city.get("lane_markings")
    retained = []
    used = 0
    if previous:
        report = read_json(asset_path(city_path, previous))
        if (report.get("schema_version") != 1 or report.get("kind") != "INFERRED_LANE_DIVIDERS"
                or report.get("profile") != profile or report.get("dimensions") != cfg
                or type(report.get("triangles")) is not int or not 0 <= report["triangles"] <= MAX_TRIANGLES):
            raise ValueError("Existing lane paint requires the same regional profile and a supported triangle budget.")
        retained = report["placements"]
        layers = {layer["scene"] for layer in city.get("visual_layers", [])}
        if len({row["road_id"] for row in retained}) != len(retained) or any(
                row.get("scene") not in layers for row in retained):
            raise ValueError("Existing lane paint report does not match inherited layers.")
        used = report["triangles"]
    retained_roads = {row["road_id"] for row in retained}
    data = read_json(asset_path(city_path, city["map"]))
    if not data.get("road_collision_faces"):
        raise ValueError("Lane paint needs an exported road deck.")
    roads = {road["id"]: road for road in data["roads"]}
    axes = {key: LineString([p[::2] for p in road["centerline"]]) for key, road in roads.items()}
    surface = TriangleSurface(data["road_collision_faces"])
    obstacles = [footprint(b) for b in data["buildings"]]
    obstacles.extend(Polygon([p[::2] for p in face]) for face in data.get("water", {}).get("triangles", []))
    obstacles.extend(Polygon([p[::2] for p in face]).buffer(3) for face in data.get("bridge_collision_faces", []))
    obstacles.extend(Polygon(row["footprint"]) for row in data.get("building_passages", []))
    obstacles.extend(shape(row["geometry"]).buffer(.15) for row in retained)
    if city.get("mapped_crossings"):
        report = read_json(asset_path(city_path, city["mapped_crossings"]))
        obstacles.extend(Polygon(row["footprint"]).buffer(2.5) for row in report["placements"])
    layout = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if layout in city["files"]:
        project = projection(data["georeference"]["origin_lon_lat"])
        for feature in read_json(asset_path(city_path, layout))["features"]:
            tags = feature.get("properties", {})
            if tags.get("footway") == "crossing" or tags.get("highway") == "crossing":
                obstacles.append(transform(project, shape(feature["geometry"])).buffer(2.5))
    reserved = unary_union(obstacles)
    records, geometry, skipped = [], [], []
    eligible = [(key, count) for key, road in sorted(roads.items())
                if key not in retained_roads and (count := lane_count(road))]
    for key, lanes in eligible:
        road = roads[key]
        if len(records) >= MAX_NEW_ROADS or used >= MAX_TRIANGLES:
            skipped.append(dict(road_id=key, reason="Lane paint addition or triangle budget reached."))
            continue
        forbidden = reserved.union(unary_union([
            axis.buffer(roads[k]["width_m"]/2+(5 if elevated(roads[k]) else 1.5))
            for k, axis in axes.items() if k != key and axis.intersects(axes[key].buffer(road["width_m"]))
        ]))
        placed = stripes(axes[key], road["width_m"], lanes, surface, forbidden, cfg)
        if len(placed) < 2:
            skipped.append(dict(road_id=key, reason="Too little continuous clearance and road support for lane paint."))
            continue
        parts = [face for stroke, _ in placed for face in
                 supported_paving_faces(surface, stroke, cfg["surface_offset_m"], "white", [.72, .71, .66])]
        if used+len(parts) > MAX_TRIANGLES:
            skipped.append(dict(road_id=key, reason="Cumulative lane paint triangle budget reached."))
            continue
        area = unary_union([stroke for stroke, _ in placed])
        vertices = np.asarray([point for _, face, _, _ in parts for point in face])
        stroke, support = placed[len(placed)//2]
        center = stroke.centroid
        along = axes[key].project(center)
        before = axes[key].interpolate(max(0, along-10))
        records.append(dict(road_id=key, anchor_id=key+"/oneway-lane-paint", lanes=lanes, dashes=len(placed),
                            basis="mapped_oneway_lane_count_inferred_white_dividers", geometry=mapping(area),
                            bounds_min=vertices.min(axis=0).tolist(), bounds_max=vertices.max(axis=0).tolist(),
                            support_sha256=[row["support_sha256"] for _, row in placed],
                            review_camera=dict(position=[before.x, support["elevation_m"]+7, before.y],
                                               target=[center.x, support["elevation_m"], center.y], fov=65)))
        geometry.append(parts)
        reserved = reserved.union(area.buffer(.15))
        used += len(parts)
    counts = dict(candidate_count=len(eligible), retained_roads=len(retained), added_roads=len(records))
    if not records:
        raise LaneReviewRequired("No supported mapped lane dividers." if eligible else "No remaining eligible roads.",
                                 counts, skipped)
    source_hash = digest(city_path)
    prefix = "lane_markings/"+source_hash[:16]
    inherited = set(city["files"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".lane-paint-", dir=output.parent) as directory:
        staged = Path(directory) / "city"
        manifest = copy_package(city_path, staged)
        folder = staged / prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged / credit).write_text("Road alignments and lane tags © OpenStreetMap contributors, ODbL. "
            "Original illustrative lane dividers on the existing road deck; no surveyed paint or traffic behavior.\n",
            encoding="utf-8")
        for index, (row, parts) in enumerate(zip(records, geometry)):
            scene = f"{prefix}/road_{index}.gltf"
            origin = np.array(row["review_camera"]["target"])
            local = [(name, (np.asarray(face)-origin).tolist(), color, inferred)
                     for name, face, color, inferred in parts]
            export_gltf(local, staged / scene, batch_prefixes={"white_": "white"},
                        material_roles={"white": {"vehicle_paint"}})
            row["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=origin.tolist()))
        summary = dict(schema_version=1, kind="INFERRED_LANE_DIVIDERS", source_city_sha256=source_hash,
                       source_layout_sha256=city["files"].get(layout), profile=profile,
                       dimensions=cfg, placements=retained+records, skipped=skipped, previous_report=previous,
                       triangles=used, collision_changed=False, traffic_changed=False, **counts)
        write_json(folder / "report.json", summary)
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(lane_markings=prefix+"/report.json", redistribution_approved=False)
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged / finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged / finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return summary

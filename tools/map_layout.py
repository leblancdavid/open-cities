"""Local WGS84 GeoJSON building footprints + road centerlines -> Godot blockout.

No imagery, AI inference, API credentials, map tiles, or network requests.
"""
import argparse
import hashlib
import math
from pathlib import Path
import re
import shutil

import numpy as np

from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.road_metadata import road_facts, traffic_controls

EARTH_RADIUS = 6378137.0


def cross(a, b, c):
    return float(np.cross(np.asarray(b) - a, np.asarray(c) - a))


def signed_area(ring):
    return sum(a[0]*b[1] - b[0]*a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2


def point_inside(point, ring):
    x, z = point
    inside = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > z) != (b[1] > z):
            if x < (b[0]-a[0]) * (z-a[1]) / (b[1]-a[1]) + a[0]:
                inside = not inside
    return inside


def segment_distance(point, a, b):
    a, b, point = map(np.asarray, (a, b, point))
    t = np.clip((point-a) @ (b-a) / ((b-a) @ (b-a)), 0, 1)
    return float(np.linalg.norm(point - a - t*(b-a)))


def triangulate(ring):
    """Ear clipping for a simple, hole-free CCW polygon; never convex-hull fill."""
    count = len(ring)
    for i in range(count):
        for j in range(i+1, count):
            if j == i+1 or (i == 0 and j == count-1):
                continue
            a, b = ring[i], ring[(i+1) % count]
            c, d = ring[j], ring[(j+1) % count]
            def on_segment(p, q, r):
                return (abs(cross(p, q, r)) < 1e-7
                        and min(p[0], q[0])-1e-7 <= r[0] <= max(p[0], q[0])+1e-7
                        and min(p[1], q[1])-1e-7 <= r[1] <= max(p[1], q[1])+1e-7)
            if ((cross(a, b, c)*cross(a, b, d) < 0 and cross(c, d, a)*cross(c, d, b) < 0)
                    or on_segment(a, b, c) or on_segment(a, b, d)
                    or on_segment(c, d, a) or on_segment(c, d, b)):
                raise ValueError("Self-intersecting footprint")
    remaining = list(range(count))
    triangles = []
    while len(remaining) > 3:
        for at, b in enumerate(remaining):
            a, c = remaining[at-1], remaining[(at+1) % len(remaining)]
            if cross(ring[a], ring[b], ring[c]) <= 1e-7:
                continue
            def in_triangle(p):
                return (cross(ring[a], ring[b], p) >= -1e-7
                        and cross(ring[b], ring[c], p) >= -1e-7
                        and cross(ring[c], ring[a], p) >= -1e-7)
            if any(in_triangle(ring[k]) for k in remaining if k not in (a, b, c)):
                continue
            triangles.append([a, b, c])
            remaining.pop(at)
            break
        else:
            raise ValueError("Cannot triangulate footprint; check duplicate/collinear geometry")
    triangles.append(remaining)
    return triangles


def clean_ring(ring):
    result = []
    for point in ring:
        if not result or np.linalg.norm(np.asarray(point)-result[-1]) > .01:
            result.append(point)
    if len(result) > 1 and np.linalg.norm(np.asarray(result[0])-result[-1]) < .01:
        result.pop()
    changed = True
    while changed and len(result) > 3:
        changed = False
        for i in range(len(result)):
            if abs(cross(result[i-1], result[i], result[(i+1) % len(result)])) < 1e-5:
                result.pop(i)
                changed = True
                break
    if len(result) < 3 or abs(signed_area(result)) < 1:
        raise ValueError("Degenerate footprint (area below 1 m²)")
    if signed_area(result) < 0:
        result.reverse()
    return result


def length_m(value):
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(m|meters|metres|ft|')?\s*", str(value))
    if not match:
        return None
    result = float(match[1]) * (0.3048 if match[2] in ("ft", "'") else 1)
    return result if 0 < result < 500 else None


def building_height(tags, cfg):
    value = length_m(tags.get("height"))
    if value:
        return value, "OSM height tag (not independently measured)"
    try:
        levels = float(tags.get("building:levels", ""))
        if 0 < levels < 100:
            return levels * cfg["meters_per_level"], "inferred from building:levels"
    except (ValueError, TypeError):
        pass
    return cfg["default_building_height_m"], "inferred default"


def road_width(tags, cfg):
    value = length_m(tags.get("width"))
    if value and value < 50:
        return value, "OSM width tag"
    try:
        lanes = int(tags.get("lanes", ""))
        if 0 < lanes < 10:
            return lanes * cfg["lane_width_m"], "inferred from lanes"
    except (ValueError, TypeError):
        pass
    return (cfg["road_widths_m"].get(tags["highway"], cfg["default_road_width_m"]),
            "inferred highway-class default")


def coordinates(geometry):
    value = geometry["coordinates"]
    def walk(node):
        if node and isinstance(node[0], (int, float)):
            if len(node) < 2 or not all(math.isfinite(float(v)) for v in node[:2]):
                raise ValueError("Invalid WGS84 coordinate")
            if not -180 <= node[0] <= 180 or not -80 <= node[1] <= 80:
                raise ValueError("Only WGS84 lon/lat between ±80° latitude is supported")
            yield node[:2]
        else:
            for child in node:
                yield from walk(child)
    return list(walk(value))


def skipped_grade_separation(identity):
    return dict(id=identity, reason="Grade-separated road unsupported on flat ground")


def skipped_connector(identity):
    return dict(id=identity, reason="Elevated connector needs a qualified building passage; not grounded")


def build_layout(data, manifest, cfg, elevation=None, terrain_state=None, *, inherited_passage_entries=None,
                 bridge_tessellation_grid=None):
    from tools.building_passages import apply
    surfaces, report = _build_layout(data, manifest, cfg, elevation, terrain_state,
                                     bridge_tessellation_grid=bridge_tessellation_grid)
    report, replaced, additions = apply(report, data)
    foundation_meshes = set()
    if inherited_passage_entries:
        split_ids = {row["building_id"] for row in inherited_passage_entries.values()
                     if row["mode"] == "split_blockout"}
        if split_ids:
            from tools.terrain_foundations import isolate_passage_candidates
            surfaces, _ = isolate_passage_candidates(surfaces, report)
            foundation_meshes = {row["foundation"]["scene_mesh"] for row in report["buildings"]
                                 if row["id"] in split_ids and "scene_mesh" in row.get("foundation", {})}
        report, local_replaced, inherited = apply(report, data, inherited_passage_entries)
        replaced.update(local_replaced)
        additions.extend(inherited)
    prefixes = tuple(prefix for group in replaced.values() for prefix in group)
    return [face for face in surfaces if face[0] not in foundation_meshes and
            not face[0].startswith(prefixes)]+additions, report


def _build_layout(data, manifest, cfg, elevation=None, terrain_state=None, *, bridge_tessellation_grid=None):
    if elevation is not None:
        from tools.terrain_elevation import apply
        if (terrain_state and terrain_state.get("processing", {}).get("conformance")) or any(f.get("properties", {}).get("natural") == "water"
                                or f.get("properties", {}).get("waterway") == "riverbank" for f in data["features"]):
            from tools.terrain_conform import CONSTRAINED_CAPABILITY, conform_faces, conform_map, support_field
            from tools.terrain_elevation import SupportGrid
            surfaces, report = _build_layout(data, manifest, cfg)
            if "ground_collision_faces" not in report:
                # Reuse the existing land-only drape to establish explicit
                # triangle collision before applying an inherited support field.
                flat = dict(elevation)
                flat["heights_m"] = [[elevation["vertical_origin_m"]]*len(row) for row in elevation["heights_m"]]
                _, explicit = apply(surfaces, report, flat)
                surfaces, report = _build_layout(data, manifest, cfg)
                report["ground_collision_faces"] = explicit["ground_collision_faces"]
                report["road_collision_faces"] = explicit["road_collision_faces"]
                report["bridge_collision_faces"] = []
                report["bridge_rails"] = []
            constrained = support_field(report, elevation, previous=terrain_state)
            field = SupportGrid(constrained)
            output = []
            for name, points, color, solid in surfaces:
                faces = ([points[:3], [points[0], points[2], points[3]]]
                         if len(points) == 4 else [points])
                output.extend((name, tri, color, solid) for tri in conform_faces(faces, field))
            report = conform_map(report, field, bridge_tessellation_grid=bridge_tessellation_grid)
            report["terrain"] = dict(status="applied", capability=CONSTRAINED_CAPABILITY,
                                     source="elevation/elevation.json", support_grid=constrained,
                                     processing=constrained["processing"], provenance=elevation["provenance"],
                                     review_required=["Water/bridge profiles and support pads remain inferred"])
            return output, report
        surfaces, report = _build_layout(data, manifest, cfg)
        return apply(surfaces, report, elevation, previous_support=terrain_state)
    if data.get("type") != "FeatureCollection" or data.get("crs"):
        raise ValueError("Use RFC 7946 WGS84 GeoJSON FeatureCollection, without a custom CRS")
    if manifest.get("source_type") not in ("openstreetmap", "synthetic_map_fixture"):
        raise ValueError("A licensed OSM or explicitly synthetic map manifest is required")
    for key in ("license", "attribution", "source_url"):
        if not manifest.get(key):
            raise ValueError(f"Source manifest requires {key}")
    if any(f.get("properties", {}).get("natural") == "water"
           or f.get("properties", {}).get("waterway") == "riverbank" for f in data["features"]):
        from tools.river_layout import build_river_layout
        return build_river_layout(data, manifest, cfg)
    features = sorted(data["features"], key=lambda f: str(f.get("id", "")))
    if any("id" not in f for f in features) or len({str(f["id"]) for f in features}) != len(features):
        raise ValueError("Features need unique stable IDs")
    all_coords = [p for feature in features for p in coordinates(feature["geometry"])]
    if not all_coords:
        raise ValueError("No map coordinates")
    lon0, lat0 = manifest.get("origin_lon_lat", np.mean(all_coords, axis=0))
    if not math.isfinite(lon0) or not math.isfinite(lat0) or not (-180 <= lon0 <= 180 and -80 <= lat0 <= 80):
        raise ValueError("Invalid projection origin")
    cos_lat = math.cos(math.radians(lat0))

    def project(coord):
        lon, lat = coord[:2]
        return [EARTH_RADIUS * math.radians(lon-lon0) * cos_lat,
                -EARTH_RADIUS * math.radians(lat-lat0)]

    def unproject(point):
        return [lon0 + math.degrees(point[0] / (EARTH_RADIUS*cos_lat)),
                lat0 - math.degrees(point[1] / EARTH_RADIUS)]

    projected = np.array([project(p) for p in all_coords])
    lo, hi = projected.min(axis=0), projected.max(axis=0)
    if max(hi-lo) > cfg["max_extent_m"]:
        raise ValueError("Map extent too large for this local projection; use one small block")
    join_limit = cfg.get("road_join_max_turn_deg", 0)
    if type(join_limit) not in (int, float) or not 0 <= join_limit <= 45:
        raise ValueError("road_join_max_turn_deg must be between 0 and 45.")
    surfaces, buildings, roads, skipped = [], [], [], []
    from tools.building_passages import is_connector
    from tools.building_templates import classify
    for feature in features:
        ident = str(feature["id"])
        tags = feature.get("properties", {})
        geometry = feature["geometry"]
        kind = geometry["type"]
        if classify(tags)[0] == "roof_only" and kind in ("Polygon", "MultiPolygon"):
            skipped.append(open_structure_review(ident))
            continue
        if is_connector(tags) and kind in ("Polygon", "MultiPolygon"):
            skipped.append(skipped_connector(ident))
            continue
        if tags.get("building") and tags["building"] != "no":
            polygons = ([geometry["coordinates"]] if kind == "Polygon"
                        else geometry["coordinates"] if kind == "MultiPolygon" else [])
            for component, polygon in enumerate(polygons):
                bid = ident if len(polygons) == 1 else f"{ident}/part/{component}"
                if len(polygon) != 1:
                    skipped.append(dict(id=bid, reason="Courtyard/holes unsupported; not filled"))
                    continue
                if polygon[0][0][:2] != polygon[0][-1][:2]:
                    skipped.append(dict(id=bid, reason="Building ring is not closed"))
                    continue
                try:
                    ring = clean_ring([project(p) for p in polygon[0]])
                    triangles = triangulate(ring)
                except ValueError as error:
                    skipped.append(dict(id=bid, reason=str(error)))
                    continue
                if length_m(tags.get("min_height")) or tags.get("building:min_level") not in (None, "0", 0):
                    skipped.append(dict(id=bid, reason="Elevated building/part unsupported"))
                    continue
                height, height_source = building_height(tags, cfg)
                footprint = [[x, 0, z] for x, z in ring]
                wall = cfg["default_wall_color"]
                safe_id = re.sub(r"[^A-Za-z0-9_]", "_", bid)
                for i, (a, b) in enumerate(zip(footprint, footprint[1:] + footprint[:1])):
                    top_a, top_b = [a[0], height, a[2]], [b[0], height, b[2]]
                    surfaces.append((f"{safe_id}_inferred_wall_{i}", [a, top_a, top_b, b], wall, True))
                for i, tri in enumerate(triangles):
                    roof = [[footprint[k][0], height, footprint[k][2]] for k in reversed(tri)]
                    surfaces.append((f"{safe_id}_inferred_roof_{i}", roof, cfg["roof_color"], True))
                buildings.append(dict(
                    id=bid, source_feature_id=ident, footprint=footprint,
                    collision_triangles=triangles, height_m=height, height_source=height_source,
                    color_source="inferred palette; no imagery sampled", properties=tags,
                    enrichment_status="not_requested",
                    centroid_lon_lat=unproject(np.mean(ring, axis=0)),
                    bbox_lon_lat=[*np.min(polygon[0], axis=0)[:2].tolist(),
                                  *np.max(polygon[0], axis=0)[:2].tolist()]))
        if tags.get("highway") in cfg["drivable_highways"]:
            if tags.get("bridge") not in (None, "no") or tags.get("tunnel") not in (None, "no") or str(tags.get("layer", "0")) != "0":
                skipped.append(skipped_grade_separation(ident))
                continue
            if tags.get("area") == "yes" or tags.get("access") in ("no", "private"):
                skipped.append(dict(id=ident, reason="Area or restricted-access road not used"))
                continue
            lines = ([geometry["coordinates"]] if kind == "LineString"
                     else geometry["coordinates"] if kind == "MultiLineString" else [])
            width, width_source = road_width(tags, cfg)
            for component, line in enumerate(lines):
                points = [project(p) for p in line]
                if str(tags.get("oneway", "")) == "-1":
                    points.reverse()
                previous_normal = None
                for i, (a, b) in enumerate(zip(points, points[1:])):
                    direction = np.asarray(b)-a
                    length = np.linalg.norm(direction)
                    if length < .1:
                        previous_normal = None
                        continue
                    normal = np.array([-direction[1], direction[0]]) / length * width / 2
                    corners = [np.asarray(a)+normal, np.asarray(b)+normal,
                               np.asarray(b)-normal, np.asarray(a)-normal]
                    surfaces.append((f"road_{len(roads)}_segment_{i}",
                                      [[p[0], .025, p[1]] for p in corners], cfg["road_color"], True))
                    if join_limit and previous_normal is not None:
                        turn = previous_normal[0]*normal[1] - previous_normal[1]*normal[0]
                        angle = math.degrees(math.atan2(turn, previous_normal @ normal))
                        if abs(angle) > join_limit:
                            skipped.append(dict(id=f"{ident}/line/{component}/join/{i}",
                                                reason="Road bend exceeds the bevel join limit; paving requires review"))
                        elif abs(angle) > 1e-5:
                            # Fill only the outside wedge. The strips already
                            # overlap on the inside of the bend.
                            edges = (-normal, -previous_normal) if turn > 0 else (previous_normal, normal)
                            bevel = [a, *(np.asarray(a)+edge for edge in edges)]
                            surfaces.append((f"road_{len(roads)}_join_{i}",
                                              [[p[0], .025, p[1]] for p in bevel], cfg["road_color"], True))
                    previous_normal = normal
                roads.append(dict(id=f"{ident}/line/{component}", source_feature_id=ident,
                                  centerline=[[x, .025, z] for x, z in points],
                                  width_m=width, width_source=width_source, properties=tags,
                                  traffic=road_facts(tags, str(tags.get("oneway", "")) == "-1")))
    if not buildings or not roads:
        raise ValueError("Need at least one supported building and one at-grade drivable road")

    # Pick a forward-facing point on a road, with room for the car's body.
    spawn = None
    for road in roads:
        for a, b in zip(road["centerline"], road["centerline"][1:]):
            a2, b2 = np.array(a)[[0, 2]], np.array(b)[[0, 2]]
            if np.linalg.norm(b2-a2) < 8:
                continue
            for t in (.5, .25, .75):
                candidate = a2 + t*(b2-a2)
                blocked = False
                for building in buildings:
                    ring = [[p[0], p[2]] for p in building["footprint"]]
                    if point_inside(candidate, ring) or any(
                        segment_distance(candidate, p, q) < cfg["spawn_clearance_m"]
                        for p, q in zip(ring, ring[1:] + ring[:1])):
                        blocked = True
                        break
                if not blocked:
                    spawn = [candidate[0], .8, candidate[1]]
                    direction = b2-a2
                    yaw = math.atan2(-direction[0], -direction[1])
                    break
            if spawn is not None:
                break
        if spawn is not None:
            break
    if spawn is None:
        raise ValueError("No road spawn with 3 m building clearance; inspect footprints/roads")
    margin = cfg["ground_margin_m"] + max(r["width_m"] for r in roads)
    lo, hi = lo-margin, hi+margin
    center = (lo+hi)/2
    size = hi-lo
    surfaces.insert(0, ("inferred_flat_ground",
                       [[lo[0], 0, lo[1]], [lo[0], 0, hi[1]],
                        [hi[0], 0, hi[1]], [hi[0], 0, lo[1]]], cfg["ground_color"], True))
    synthetic = manifest["source_type"] == "synthetic_map_fixture"
    report = dict(
        schema_version=2, units="meters", up="+Y", forward="-Z",
        scale_status="geographic map scale; heights/widths may be inferred",
        georeference=dict(crs="EPSG:4326", origin_lon_lat=[lon0, lat0],
                          projection="local equirectangular, WGS84 sphere radius 6378137 m",
                          axes=dict(x="east", y="up", z="south")),
        provenance=dict(kind="SYNTHETIC_MAP_FIXTURE" if synthetic else "OSM_MAP_BLOCKOUT",
                        model_ran=False, imagery_used=False),
        attribution=manifest["attribution"], license=manifest["license"],
        license_url=manifest.get("license_url", ""),
        buildings=buildings, roads=roads, traffic_controls=traffic_controls(features, project),
        skipped=skipped, spawn=spawn, spawn_yaw=yaw,
        ground=dict(center=[center[0], -.1, center[1]], size=[size[0], .2, size[1]]),
        overview=dict(center=[center[0], 0, center[1]], size_m=float(max(size)*1.15)),
        inferred=["flat ground at y=0", "roof shape", "wall colors", "solid building volumes",
                  "road surfaces buffered from centerlines; widths may be inferred",
                  "building heights unless supplied by source tags"],
        config=cfg)
    return surfaces, report


def open_structure_review(identity):
    return dict(
        id=identity, reason="Open roof/carport/canopy requires a dedicated geometry adapter; not enclosed",
        capability="mapped_open_structure_geometry_v1",
        required_action="Review mapped roof dimensions and support geometry; retain source evidence and do not infer walls, columns or access.")


def run(input_path, manifest_path, output, cfg):
    input_path, manifest_path, output = map(Path, (input_path, manifest_path, output))
    manifest = read_json(manifest_path)
    elevation_path = None
    elevation = None
    if manifest.get("elevation"):
        from tools.city_package import asset_path
        from tools.terrain_elevation import SupportGrid
        elevation_path = asset_path(manifest_path, manifest["elevation"])
        elevation = read_json(elevation_path)
        SupportGrid(elevation)
        for tile in elevation["provenance"].get("source_tiles", []):
            path = asset_path(elevation_path, tile["path"])
            if hashlib.sha256(path.read_bytes()).hexdigest() != tile["sha256"]:
                raise ValueError("Cached elevation tile hash mismatch: "+tile["path"])
        if output.exists() and any(output.iterdir()):
            raise ValueError("Elevation import requires a new/empty output folder")
    # Validate all geometry before replacing any generated asset.
    if manifest.get("terrain_state") and elevation is None:
        raise ValueError("Terrain expansion state requires an elevation source")
    terrain_state = read_json(asset_path(manifest_path, manifest["terrain_state"])) if manifest.get("terrain_state") else None
    if terrain_state and elevation.get("inheritance"):
        import json
        expected = elevation["inheritance"]["previous_support_sha256"]
        if hashlib.sha256(json.dumps(terrain_state, sort_keys=True).encode()).hexdigest() != expected:
            raise ValueError("Inherited terrain support hash mismatch")
    surfaces, report = build_layout(read_json(input_path), manifest, cfg, elevation=elevation, terrain_state=terrain_state)
    report["source_warnings"] = manifest.get("normalization_warnings", [])
    if elevation is None:
        report["terrain"] = dict(status="unavailable", review_required=["No elevation source; ground/profile inferred"])
    output.mkdir(parents=True, exist_ok=True)
    batches = ({"road_": "mapped_roads", "inferred_land_": "inferred_land",
                "mapped_water_": "mapped_water", "inferred_bank_": "inferred_banks",
                "bridge_deck_": "inferred_bridge_structure",
                "bridge_": "inferred_bridge_rails", "inferred_junction_": "mapped_roads",
                "reference_route_arrow_": "reference_route_markings"}
               if report.get("schema_version", 2) >= 3 else None)
    if report.get("terrain", {}).get("status") == "applied":
        batches = {**(batches or {}), "elevation_ground_": "elevation_ground",
                   "road_": "mapped_roads", "foundation_": "Foundation_concrete"}
    if report.get("building_passages"):
        from tools.building_passages import BATCHES
        batches = {**(batches or {}), **BATCHES}
    from tools.terrain_foundations import isolate_passage_candidates
    surfaces, foundation_roles = isolate_passage_candidates(surfaces, report)
    constrained = report.get("terrain", {}).get("capability") == "inherited_constrained_dem_v1"
    export_gltf(surfaces, output / "corner.gltf", batch_prefixes=batches, material_roles=foundation_roles,
                deduplicate_vertices=constrained and terrain_state is None)
    if report.get("terrain", {}).get("status") == "applied":
        from tools.terrain_elevation import SupportGrid, settings
        from tools.terrain_shading import smooth_scene
        from tools.city_elevation import load_scene
        rendering = settings().get("rendering", {})
        if rendering.get("smooth_ground_normals"):
            gltf, buffers = load_scene(output/"corner.gltf")
            support = report["terrain"].get("support_grid", elevation)
            report["terrain"]["rendering"] = smooth_scene(
                gltf, buffers, SupportGrid(support), rendering["normal_sample_radius_m"])
            write_json(output/"corner.gltf", gltf)
    write_json(output / "map.json", report)
    shutil.copyfile(manifest_path, output / "source_manifest.json")
    shutil.copyfile(input_path, output / "source_layout.geojson")
    hashes = {
        input_path.name: hashlib.sha256(input_path.read_bytes()).hexdigest(),
        manifest_path.name: hashlib.sha256(manifest_path.read_bytes()).hexdigest()}
    if elevation_path:
        folder = output / "elevation"
        folder.mkdir()
        shutil.copyfile(elevation_path, folder / "elevation.json")
        hashes["elevation/elevation.json"] = hashlib.sha256(elevation_path.read_bytes()).hexdigest()
        for tile in elevation["provenance"].get("source_tiles", []):
            shutil.copyfile(asset_path(elevation_path, tile["path"]), folder / tile["path"])
            hashes["elevation/"+tile["path"]] = tile["sha256"]
        (folder / "ATTRIBUTION.md").write_text(elevation["provenance"]["attribution"]+"\n", encoding="utf-8")
        if terrain_state:
            write_json(folder / "previous_support.json", terrain_state)
            hashes["elevation/previous_support.json"] = hashlib.sha256((folder/"previous_support.json").read_bytes()).hexdigest()
    write_json(output / "source_hashes.json", hashes)
    write_json(output / "enrichment_targets.json", dict(
        status="NO_MAPILLARY_IMAGES_REQUESTED_OR_USED",
        georeference=report["georeference"],
        buildings=[dict(building_id=b["id"], source_feature_id=b["source_feature_id"],
                        centroid_lon_lat=b["centroid_lon_lat"], bbox_lon_lat=b["bbox_lon_lat"],
                        candidate_images=[]) for b in report["buildings"]]))
    print(f"{report['provenance']['kind']}: {len(report['buildings'])} buildings, "
          f"{len(report['roads'])} roads, {len(report['skipped'])} skipped -> {output}")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "work/layout")
    parser.add_argument("--config", type=Path, default=ROOT / "config/map.json")
    parser.add_argument("--route", type=Path, help="Optional reference loop anchors and tuning")
    args = parser.parse_args()
    cfg = read_json(args.config)
    if args.route:
        cfg["reference_route"] = read_json(args.route)
    run(args.input, args.manifest, args.output, cfg)

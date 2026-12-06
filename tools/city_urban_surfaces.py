"""Opt-in urban mineral aprons on actual exported ground; preserve mapped greenery."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Polygon, mapping, shape
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree

from tools.building_templates import classify
from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_finish import existing_prop_footprints
from tools.city_package import asset_path, digest, validate
from tools.city_scenery import projection
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.river_layout import triangles, upward
from tools.scenery_materials import audit
from tools.terrain_shading import is_ground


CONCRETE_COLOR = (.49, .48, .45)


def policy(path=ROOT / "config/urban_surfaces.json"):
    cfg = read_json(path)
    if cfg.get("schema_version") != 1 or cfg.get("version") != 1 or cfg.get("context") != "urban":
        raise ValueError("Explicit supported urban surface profile required.")
    for key, low, high in (("minimum_building_area_m2", 100, 10000),
                          ("minimum_building_height_m", 3, 100), ("apron_width_m", 1, 12),
                          ("building_gap_m", .02, .3), ("maximum_slope", .01, .3),
                          ("surface_offset_m", .01, .025), ("maximum_buildings", 1, 256),
                          ("triangle_budget", 100, 100000)):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or not low <= value <= high:
            raise ValueError("Invalid urban surface policy: "+key)
        if key in ("maximum_buildings", "triangle_budget") and type(value) is not int:
            raise ValueError("Urban surface budgets must be integers.")
    return cfg


def ground_faces(city_path, city):
    """Only shared bare-ground meshes; never pavement, river banks or authored scenes."""
    gltf, buffers = load_scene(asset_path(city_path, city["scene"]))
    claimed = {n for e in city["visual_overrides"] for n in e["original_visual_names"]}
    offsets, faces = node_offsets(gltf), []
    for index, node in enumerate(gltf["nodes"]):
        if "mesh" not in node or not is_ground(node.get("name", "")) or node["name"] in claimed:
            continue
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            if primitive.get("mode", 4) != 4:
                raise ValueError("Unsupported ground primitive.")
            points = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]
            ids = accessor(gltf, buffers, primitive["indices"]).ravel()
            faces.extend(points[ids].reshape(-1, 3, 3))
    if not faces:
        raise ValueError("No inspectable shared bare ground; reviewed/custom ground retained.")
    return np.asarray(faces)


def reservations(city_path, city, data, *, finishing_greenery_ids=()):
    from tools.city_lamp_props import sidewalk_faces
    shapes = [existing_prop_footprints(city_path, city).buffer(.15)]
    shapes.extend(Polygon(np.asarray(b["footprint"])[:, [0, 2]]).buffer(.08) for b in data["buildings"])
    shapes.extend(LineString(np.asarray(r["centerline"])[:, [0, 2]]).buffer(
        r["width_m"]/2+(5 if r.get("is_bridge") else .3)) for r in data["roads"])
    # Imported junction flares can extend beyond nominal centerline widths.
    shapes.extend(Polygon(np.asarray(face)[:, [0, 2]]).buffer(.3)
                  for face in data.get("road_collision_faces", []))
    shapes.extend(Polygon(np.asarray(t)[:, [0, 2]]).buffer(2) for t in data.get("water", {}).get("triangles", []))
    shapes.extend(Polygon(f[:, [0, 2]]).buffer(.04) for f in sidewalk_faces(city_path, city))
    # Protect ALL mapped/reviewed scenery, including approved green parcels and parking.
    if city.get("scenery"):
        shapes.extend(shape(s["geometry"]).buffer(.1) for s in
                      read_json(asset_path(city_path, city["scenery"])).get("selections", []) if s.get("geometry"))
    for key in ("mapped_paving", "mapped_grass", "mapped_plaza"):
        if city.get(key):
            shapes.extend(shape(row["geometry"]).buffer(.1) for row in
                          read_json(asset_path(city_path, city[key]))["placements"])
    if city.get("riverfront"):
        meadow = read_json(asset_path(city_path, city["riverfront"])).get("meadow_geometry")
        if meadow:
            shapes.append(shape(meadow).buffer(.2))
    if city.get("natural_planting"):
        current = read_json(asset_path(city_path, city["natural_planting"]))
        shapes.extend(Polygon(r["footprint"]).buffer(.2) for key in ("trees", "clusters")
                      for r in current.get(key, []) if r.get("footprint"))
    relative = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if city.get("generation_sources") and relative not in city["files"]:
        raise ValueError("Active source layout must be hashed before reserving mapped greenery.")
    if relative in city["files"]:
        origin = city.get("georeference", {}).get("origin_lon_lat")
        if not origin:
            raise ValueError("Cannot protect source green parcels without a georeference.")
        for feature in read_json(asset_path(city_path, relative))["features"]:
            tags = feature.get("properties", {})
            if feature.get("id") in finishing_greenery_ids:
                continue
            if (tags.get("landuse") in ("grass", "forest", "meadow", "recreation_ground", "cemetery") or
                    tags.get("leisure") in ("park", "garden", "nature_reserve", "pitch", "playground") or
                    tags.get("natural") in ("wood", "grassland", "wetland", "scrub", "water")):
                geometry = shape(feature["geometry"])
                if not geometry.is_valid:
                    raise ValueError("Invalid mapped greenery; surface review required.")
                shapes.append(transform(projection(origin), geometry).buffer(.2))
    return unary_union(shapes)


def generate(data, faces, forbidden, cfg, previous_ids=(), building_ids=None):
    polygons = [Polygon(f[:, [0, 2]]) for f in faces]
    index = STRtree(polygons)
    placements, skipped, geometry = [], [], []
    occupied = forbidden
    used = 0
    for building in sorted(data["buildings"], key=lambda b: b["id"]):
        identity = building["id"]
        footprint = Polygon(np.asarray(building["footprint"])[:, [0, 2]])
        if identity in previous_ids or (building_ids is not None and identity not in building_ids):
            continue
        if (not footprint.is_valid or footprint.area < cfg["minimum_building_area_m2"] or
                building["height_m"] < cfg["minimum_building_height_m"] or
                classify(building.get("properties", {}))[0] == "roof_only"):
            skipped.append(dict(feature_id=identity, reason="Not an eligible large urban building."))
            continue
        if len(placements) >= cfg["maximum_buildings"]:
            skipped.append(dict(feature_id=identity, reason="Building budget exhausted."))
            continue
        ring = footprint.buffer(cfg["apron_width_m"], join_style="mitre").difference(
            footprint.buffer(cfg["building_gap_m"], join_style="mitre")).difference(occupied)
        parts, clipped = [], []
        origin = np.asarray(building["footprint"]).mean(axis=0)
        for i in sorted(index.query(ring)):
            face = faces[i]
            normal = np.cross(face[1]-face[0], face[2]-face[0])
            if abs(normal[1]) < 1e-8 or np.linalg.norm(normal[[0, 2]])/abs(normal[1]) > cfg["maximum_slope"]:
                continue
            area = polygons[i].intersection(ring)
            if area.is_empty or area.area < .02:
                continue
            coefficients = np.linalg.solve(np.column_stack((face[:, 0], face[:, 2], np.ones(3))), face[:, 1])
            for triangle in triangles(area):
                points = upward([[x, float(coefficients@[x, z, 1])+cfg["surface_offset_m"], z] for x, z in triangle])
                # Boolean slivers can collapse at Godot/glTF float32 precision.
                local = np.asarray(np.asarray(points)-origin, dtype="<f4")
                if np.linalg.norm(np.cross(local[1]-local[0], local[2]-local[0])) < 1e-6:
                    continue
                parts.append(("Urban_concrete", points, list(CONCRETE_COLOR), True))
                clipped.append(Polygon(triangle))
        if not parts:
            skipped.append(dict(feature_id=identity, reason="No safe exposed supported ground beside building."))
            continue
        if used+len(parts) > cfg["triangle_budget"]:
            skipped.append(dict(feature_id=identity, reason="Triangle budget exhausted; no partial building published."))
            continue
        area = unary_union(clipped)
        points = np.asarray([p for _, face, _, _ in parts for p in face])
        placements.append(dict(building_id=identity, anchor_id=identity+"/urban-apron/v1", kit="urban_ground",
            kit_version=1, profile_version=cfg["version"], basis="artist_inferred_urban_surface",
            geometry=mapping(area), bounds_min=points.min(axis=0).tolist(), bounds_max=points.max(axis=0).tolist(),
            area_m2=area.area, triangles=len(parts), support=dict(kind="exported_ground_triangles",
                offset_m=cfg["surface_offset_m"], maximum_slope=cfg["maximum_slope"])))
        geometry.append((identity, parts))
        used += len(parts)
        occupied = occupied.union(area.buffer(.01))
    return placements, skipped, geometry


def build(city_path, output, profile=ROOT / "config/urban_surfaces.json", *, building_ids=None):
    from tools.city_pipeline import copy_package
    city_path, output = Path(city_path), Path(output)
    original = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new separate urban surface package.")
    cfg = policy(profile)
    signature = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
    previous = read_json(asset_path(city_path, original["urban_surfaces"])) if original.get("urban_surfaces") else {}
    if previous and previous.get("profile_sha256") != signature:
        raise ValueError("Inherited urban surface recipe changed; explicit retrofit review required.")
    data = read_json(asset_path(city_path, original["map"]))
    if building_ids is not None:
        building_ids = set(building_ids)
        if not building_ids or building_ids - {b["id"] for b in data["buildings"]}:
            raise ValueError("Urban surfaces require existing building IDs.")
    retained = previous.get("placements", [])
    forbidden = reservations(city_path, original, data)
    forbidden = forbidden.union(unary_union([shape(p["geometry"]) for p in retained]))
    remaining = dict(cfg, maximum_buildings=max(0, cfg["maximum_buildings"]-len(retained)),
                     triangle_budget=max(0, cfg["triangle_budget"]-sum(p["triangles"] for p in retained)))
    placements, skipped, geometry = generate(data, ground_faces(city_path, original), forbidden, remaining,
                                            {p["building_id"] for p in retained}, building_ids)
    candidate = copy_package(city_path, output)
    city = validate(candidate)
    folder = "urban_surfaces/"+digest(city_path)[:16]
    (output / folder).mkdir(parents=True)
    attribution = folder+"/ATTRIBUTION.md"
    (output / attribution).write_text("Original inferred urban mineral surfacing on inherited ground. "
        "No mapped walkway, driveway, access, engineering or reconstruction claim. Collision unchanged.\n", encoding="utf-8")
    lookup = {b["id"]: b for b in data["buildings"]}
    for record, (identity, surfaces) in zip(placements, geometry):
        origin = np.asarray(lookup[identity]["footprint"]).mean(axis=0)
        scene = folder+"/"+hashlib.sha256(identity.encode()).hexdigest()[:20]+".gltf"
        local = [(name, (np.asarray(face)-origin).tolist(), color, inferred) for name, face, color, inferred in surfaces]
        export_gltf(local, output / scene, batch_prefixes={"Urban_concrete": "Urban_concrete"})
        record["scene"] = scene
        city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=attribution, translation=origin.tolist()))
    report = dict(schema_version=1, kind="INFERRED_URBAN_SURFACES", profile=cfg, profile_sha256=signature,
        source_city_sha256=digest(city_path), placements=retained+placements, added_buildings=len(placements),
        added_area_m2=sum(p["area_m2"] for p in placements), skipped=skipped, map_changed=False,
        collision_changed=False, network_used=False, inherited_assets_preserved=True,
        access_verified=False, policy=cfg["basis"])
    write_json(output / folder / "report.json", report)
    for path in (output / folder).iterdir():
        city["files"][folder+"/"+path.name] = digest(path)
    city["urban_surfaces"] = folder+"/report.json"
    write_json(candidate, city)
    coverage = audit(candidate, inherited_scenes=set(original["files"]))
    write_json(output / folder / "scenery_finish.json", coverage)
    city["files"][folder+"/scenery_finish.json"] = digest(output / folder / "scenery_finish.json")
    city["scenery_finish"] = folder+"/scenery_finish.json"
    write_json(candidate, city)
    validate(candidate)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/urban_surfaces.json")
    parser.add_argument("--building-id", action="append", help="Limit new work to these source buildings.")
    args = parser.parse_args()
    result = build(args.city, args.output, args.profile, building_ids=args.building_id)
    print("Urban surfaces:", result["added_buildings"], "buildings;", round(result["added_area_m2"]), "m²")


if __name__ == "__main__":
    main()

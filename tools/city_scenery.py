"""Offline mapped-lot/aerial review and explicitly approved visual scenery layers."""
import argparse
import copy
from html import escape
import math
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import Polygon, box, mapping, shape
from shapely.ops import transform, unary_union

from tools.city_design import footprint, land_geometry, road_faces
from tools.city_finish import existing_prop_footprints
from tools.city_package import asset_path, digest, validate
from tools.city_pedestrian import horizontal_area
from tools.fetch_osm import bbox_query
from tools.map_layout import EARTH_RADIUS
from tools.reconstruct import export_gltf, read_json, write_json
from tools.river_layout import polygons, triangles, upward
from tools.scenery_data import scenery_kind
from tools.visual_primitives import box_faces, ellipsoid_faces

COLORS = dict(parking="#53565a", park="#779358", grass="#8c9e68", woodland="#567951",
              plaza="#b6ac98", vegetation_hint="#9cbb68", paved_hint="#a7a7ad",
              bare_ground_hint="#bb9e73", unknown="#e1bb77")
KINDS = ("parking", "park", "grass", "woodland", "plaza")


def projection(origin, inverse=False):
    lon, lat = origin
    if not all(math.isfinite(v) for v in origin) or not -180 <= lon <= 180 or not -80 <= lat <= 80:
        raise ValueError("Invalid scenery projection origin.")
    sx = EARTH_RADIUS*math.pi/180*math.cos(math.radians(lat))
    sy = EARTH_RADIUS*math.pi/180
    if inverse:
        return lambda x, z, *rest: (np.asarray(x)/sx+lon, lat-np.asarray(z)/sy)
    return lambda x, y, *rest: ((np.asarray(x)-lon)*sx, (lat-np.asarray(y))*sy)


def constraints(city_path, city, data):
    buildings = unary_union([footprint(b) for b in data["buildings"]])
    roads = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in road_faces(data)])
    water = unary_union([Polygon(np.asarray(t)[:, [0, 2]]) for t in data.get("water", {}).get("triangles", [])])
    paving = unary_union([horizontal_area(asset_path(city_path, e["scene"]), "sidewalk")
                          for e in city["visual_overrides"] if any(
                              n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])])
    occupied = existing_prop_footprints(city_path, city)
    # Preserve continuous bank planting as well as individual cluster envelopes.
    riverfront = city.get("riverfront")
    if riverfront:
        meadow = read_json(asset_path(city_path, riverfront)).get("meadow_geometry")
        if meadow:
            occupied = occupied.union(shape(meadow))
    # Buffered roads also reserve bridge approaches, junctions and unmapped sidewalks.
    forbidden = unary_union([buildings.buffer(.75), roads.buffer(3), water.buffer(1),
                             paving.buffer(.2), occupied.buffer(1)])
    return dict(buildings=buildings, roads=roads, water=water, paving=paving,
                occupied=occupied, allowed=land_geometry(data, flat_only=True).difference(forbidden))


def paint_mask(area, size, bounds):
    """Exact polygon mask including holes; X/Z bounds are west/north/east/south."""
    x0, z0, x1, z1 = bounds
    def points(ring):
        return [((x-x0)/(x1-x0)*size[0], (z-z0)/(z1-z0)*size[1]) for x, z in ring.coords]
    mask = Image.new("L", size)
    # Union components separately so an island isn't erased by another polygon's hole.
    for polygon in polygons(area):
        part = Image.new("L", size)
        draw = ImageDraw.Draw(part)
        draw.polygon(points(polygon.exterior), fill=255)
        for ring in polygon.interiors:
            draw.polygon(points(ring), fill=0)
        mask = Image.fromarray(np.maximum(np.asarray(mask), np.asarray(part)))
    return mask


def load_aerial(path, origin):
    path = Path(path)
    meta = read_json(path)
    if (meta.get("schema_version") != 1 or meta.get("crs") != "EPSG:4326" or
            meta.get("orientation") != "north_up" or not all(meta.get(k) for k in
            ("license", "license_url", "attribution", "source_url"))):
        raise ValueError("Aerial requires licensed north-up WGS84 metadata.")
    bbox_query(meta["bbox"])
    image_path = asset_path(path, meta["image"])
    if digest(image_path) != meta["image_sha256"]:
        raise ValueError("Aerial image hash mismatch.")
    with Image.open(image_path) as source:
        if max(source.size) > 2048 or source.size != (meta["width"], meta["height"]):
            raise ValueError("Aerial image must match metadata and be <= 2048 pixels.")
        image = source.convert("RGBA")
    bounds = transform(projection(origin), box(*meta["bbox"])).bounds
    return meta, image, bounds


def surface_hint(area, aerial):
    if aerial is None:
        return "unknown", dict(reason="No imagery; empty map space is not evidence of vacancy.")
    _, image, bounds = aerial
    covered = area.intersection(box(*bounds)).area/max(area.area, 1e-9)
    if covered < .95:
        return "unknown", dict(reason="Insufficient aerial coverage.", coverage_fraction=covered)
    mask = np.asarray(paint_mask(area, image.size, bounds)) > 0
    rgba = np.asarray(image)
    valid = mask & (rgba[:, :, 3] > 0)
    if valid.sum() < 20 or valid.sum()/max(mask.sum(), 1) < .95:
        return "unknown", dict(reason="Insufficient valid aerial pixels.")
    rgb = rgba[valid, :3].astype(float)
    r, g, b = rgb.T
    green = (g > r*1.08) & (g > b*1.08) & (g > 45)
    neutral = ((rgb.max(axis=1)-rgb.min(axis=1)) < 24) & (rgb.mean(axis=1) > 65)
    bare = (r > g*1.06) & (g > b*1.06) & (r > 85)
    ratios = dict(vegetation_fraction=float(green.mean()), neutral_fraction=float(neutral.mean()),
                  bare_fraction=float(bare.mean()), valid_pixels=int(valid.sum()),
                  method="RGB color heuristic, not semantic AI; shadows, roofs and seasonal grass can mislead.")
    kind = ("vegetation_hint" if green.mean() >= .45 else
            "paved_hint" if neutral.mean() >= .65 else
            "bare_ground_hint" if bare.mean() >= .5 else "unknown")
    return kind, ratios


def render_review(path, candidates, c, bounds, aerial):
    x0, z0, x1, z1 = bounds
    width = 1200
    height = max(100, round(width*(z1-z0)/(x1-x0)))
    height = min(height, 1800)
    image = Image.new("RGB", (width, height), "#e5dfcd")
    if aerial:
        _, photo, ab = aerial
        # Affine mapping from review pixel centres into the north-up source raster.
        ax0, az0, ax1, az1 = ab
        coeff = ((x1-x0)/width/(ax1-ax0)*photo.width, 0, (x0-ax0)/(ax1-ax0)*photo.width,
                 0, (z1-z0)/height/(az1-az0)*photo.height, (z0-az0)/(az1-az0)*photo.height)
        warped = photo.transform(image.size, Image.Transform.AFFINE, coeff)
        image.paste(warped, mask=warped.getchannel("A"))
    for key, color in (("water", "#709db4"), ("roads", "#727276"), ("buildings", "#b0a194")):
        image.paste(color, mask=paint_mask(c[key], image.size, bounds))
    for candidate in candidates:
        mask = paint_mask(shape(candidate["geometry"]), image.size, bounds).point(lambda v: int(v*.55))
        image.paste(COLORS[candidate["kind"]], mask=mask)
    draw = ImageDraw.Draw(image)
    for candidate in candidates:
        p = shape(candidate["geometry"]).representative_point()
        xy = ((p.x-x0)/(x1-x0)*width, (p.y-z0)/(z1-z0)*height)
        draw.text(xy, candidate["id"], fill="white", stroke_width=1, stroke_fill="black")
    image.save(path)


def plan(city_path, output, layout_path=None, source_manifest=None, aerial_path=None, bbox=None):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    if output.exists():
        raise ValueError("Scenery review output must be new.")
    if city.get("scenery"):
        raise ValueError("Scenery pass already applied; plan against the previous city.")
    layout_path = Path(layout_path) if layout_path else asset_path(city_path, "sources/source_layout.geojson")
    source_manifest = Path(source_manifest) if source_manifest else asset_path(city_path, "sources/source_manifest.json")
    layout, source = read_json(layout_path), read_json(source_manifest)
    if source.get("source_type") not in ("openstreetmap", "synthetic_map_fixture"):
        raise ValueError("Scenery requires OSM or synthetic source provenance.")
    if not all(source.get(k) for k in ("license", "attribution", "source_url")):
        raise ValueError("Scenery source requires license, attribution and URL.")
    origin = city["georeference"]["origin_lon_lat"]
    if source.get("origin_lon_lat") != origin:
        raise ValueError("Scenery source origin must match the selected city.")
    data = read_json(asset_path(city_path, city["map"]))
    c = constraints(city_path, city, data)
    bbox = bbox or source.get("bbox")
    if bbox:
        bbox_query(bbox)
        region = transform(projection(origin), box(*bbox))
    else:
        region = land_geometry(data, flat_only=True)
    if region.is_empty or max(region.bounds[2]-region.bounds[0], region.bounds[3]-region.bounds[1]) > 1500:
        raise ValueError("Scenery region must be nonempty and <= 1500 metres.")
    allowed = c["allowed"].intersection(region)
    candidates, warnings, used = [], [], unary_union([])
    features = layout.get("features", [])
    if layout.get("type") != "FeatureCollection" or layout.get("crs"):
        raise ValueError("Scenery layout must be WGS84 GeoJSON.")
    if any(not f.get("id") for f in features) or len({str(f.get("id")) for f in features}) != len(features):
        raise ValueError("Scenery features require unique IDs.")
    for feature in sorted(features, key=lambda f: str(f.get("id"))):
        kind = scenery_kind(feature.get("properties", {}))
        if not kind:
            continue
        geo = shape(feature["geometry"])
        if geo.geom_type not in ("Polygon", "MultiPolygon") or not geo.is_valid:
            warnings.append(dict(id=feature.get("id"), reason="Not a complete valid polygon; skipped."))
            continue
        if not all(math.isfinite(v) for v in geo.bounds) or not (-180 <= geo.bounds[0] <= geo.bounds[2] <= 180 and
                                                                               -80 <= geo.bounds[1] <= geo.bounds[3] <= 80):
            raise ValueError("Invalid WGS84 scenery polygon.")
        projected = transform(projection(origin), geo)
        area = projected.intersection(allowed).difference(used)
        area = unary_union([p for p in polygons(area) if p.area >= 12])
        if area.is_empty:
            continue
        candidates.append(dict(id=f"M{len(candidates)+1:03}", kind=kind, basis="mapped",
                               source_id=feature["id"], properties=feature["properties"],
                               area_m2=area.area, clipped_from_m2=projected.area,
                               geometry=mapping(area), approval_required=True))
        used = used.union(area)
    aerial = load_aerial(aerial_path, origin) if aerial_path else None
    gaps = allowed.difference(used)
    # Small review patches, NOT cadastral lots or proof of vacant property.
    x0, z0, x1, z1 = region.bounds
    for x in np.arange(math.floor(x0/24)*24, x1, 24):
        for z in np.arange(math.floor(z0/24)*24, z1, 24):
            for area in polygons(gaps.intersection(box(x, z, x+24, z+24))):
                if area.area < 40:
                    continue
                kind, evidence = surface_hint(area, aerial)
                candidates.append(dict(id=f"G{sum(c['basis'] == 'gap' for c in candidates)+1:03}",
                                       kind=kind, basis="gap", area_m2=area.area,
                                       geometry=mapping(area), evidence=evidence, approval_required=True))
    if len(candidates) > 2000:
        raise ValueError("Too many review candidates; choose a smaller region.")
    report = dict(schema_version=1, kind="SCENERY_REVIEW", source_city_sha256=digest(city_path),
                  source_layout_sha256=digest(layout_path), source_manifest_sha256=digest(source_manifest),
                  origin_lon_lat=origin, bbox=bbox, region=mapping(region), source=source,
                  aerial=aerial[0] if aerial else None, candidates=candidates, warnings=warnings,
                  network_used=False, collision_changed=False,
                  policy="All proposals require approval. Gaps are not parcels or verified vacant lots. "
                         "RGB hints cannot establish parking, public access, paths, species or tree locations.")
    output.mkdir(parents=True)
    shutil.copyfile(layout_path, output / "source_layout.geojson")
    shutil.copyfile(source_manifest, output / "source_manifest.json")
    if aerial:
        shutil.copyfile(asset_path(Path(aerial_path), aerial[0]["image"]), output / "aerial.png")
    write_json(output / "plan.json", report)
    render_review(output / "review.png", candidates, c, region.bounds, aerial)
    lines = ["# Scenery review", "", "North is up. Labels match `plan.json`. Nothing has changed in the playable city.",
             "", report["policy"], "", "![Review](review.png)", "",
             "| ID | Proposal | Basis / source | Area m² |", "|---|---|---|---:|"]
    for item in candidates:
        lines.append(f"| {item['id']} | {item['kind']} | {escape(str(item.get('source_id', item['basis'])))} | {item['area_m2']:.0f} |")
    lines += ["", "Approve with a JSON file: `{\"schema_version\": 1, \"plan_sha256\": \"<SHA256 of plan.json>\",",
              "\"selections\": [{\"id\": \"M001\", \"kind\": \"parking\"}]}`.",
              "Only parking, park, grass, woodland and plaza may be rendered. Image-only hints need human interpretation.",
              "Generated markings and planting are artist-inferred; driveway access is not verified."]
    (output / "review.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    return report


def scenery_geometry(items):
    surfaces, trees = [], []
    def surface(area, kind, y):
        color = [int(COLORS[kind][i:i+2], 16)/255 for i in (1, 3, 5)]
        for tri in triangles(area):
            surfaces.append((kind+"_"+str(len(surfaces)), upward([[x, y, z] for x, z in tri]), color, True))
    for item in items:
        area, kind = shape(item["geometry"]), item["kind"]
        # Above the original land without changing collision. Millimetre offsets
        # flicker in the compatibility renderer's depth buffer at city-view range.
        surface(area, kind, .055)
        if kind == "parking":
            # Deliberately modest invented striping, not detected individual stalls.
            inset = area.buffer(-1)
            if not inset.is_empty:
                x0, z0, x1, z1 = inset.bounds
                for x in np.arange(x0+2.6, x1, 2.6):
                    for z in np.arange(z0, z1-5, 16):
                        stripe = box(x-.045, z, x+.045, z+5)
                        if inset.covers(stripe):
                            for tri in triangles(stripe):
                                surfaces.append(("marking_"+str(len(surfaces)),
                                    upward([[a, .070, b] for a, b in tri]), [.76, .74, .65], True))
        if kind in ("park", "woodland"):
            inset = area.buffer(-2)
            if inset.is_empty:
                continue
            x0, z0, x1, z1 = inset.bounds
            for x in np.arange(math.ceil(x0/10)*10, x1, 10):
                for z in np.arange(math.ceil(z0/10)*10, z1, 10):
                    if len(trees) >= 64 or not inset.covers(box(x-1, z-1, x+1, z+1)):
                        continue
                    trees.append(dict(position=[float(x), float(z)], placement="artist_inferred", candidate_id=item["id"]))
                    for points in box_faces([x, 1.2, z], [.2, 2.4, .2]):
                        surfaces.append(("bark_"+str(len(surfaces)), points, [.28, .22, .15], True))
                    for points in ellipsoid_faces([x, 3.1, z], [.9, 1.25, .85], 8, 5):
                        surfaces.append(("leaf_"+str(len(surfaces)), points, [.27, .40, .21], True))
    if sum(len(s[1])-2 for s in surfaces) > 80000:
        raise ValueError("Scenery exceeds 80,000 triangle budget.")
    return surfaces, trees


def apply(city_path, plan_path, approval_path, output):
    city_path, plan_path, output = Path(city_path), Path(plan_path), Path(output)
    city, report, approval = validate(city_path), read_json(plan_path), read_json(approval_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Scenery output must be new and separate from source.")
    if city.get("scenery"):
        raise ValueError("Scenery pass already applied.")
    if report.get("schema_version") != 1 or report.get("kind") != "SCENERY_REVIEW":
        raise ValueError("Unsupported scenery review.")
    if report["source_city_sha256"] != digest(city_path):
        raise ValueError("Scenery review is stale: source city has changed.")
    for name, sha in (("source_layout.geojson", report["source_layout_sha256"]),
                      ("source_manifest.json", report["source_manifest_sha256"])):
        if digest(plan_path.parent / name) != sha:
            raise ValueError("Review source snapshot hash mismatch.")
    if approval.get("schema_version") != 1 or approval.get("plan_sha256") != digest(plan_path):
        raise ValueError("Approval must bind to the exact plan SHA256.")
    selections = approval.get("selections")
    if not isinstance(selections, list) or not selections or len({s["id"] for s in selections}) != len(selections):
        raise ValueError("Choose nonempty unique scenery selections.")
    data = read_json(asset_path(city_path, city["map"]))
    allowed = constraints(city_path, city, data)["allowed"].intersection(shape(report["region"]))
    lookup = {c["id"]: c for c in report["candidates"]}
    items, occupied = [], unary_union([])
    for selected in selections:
        if selected["id"] not in lookup or selected.get("kind") not in KINDS:
            raise ValueError("Unknown candidate or unsupported scenery kind.")
        item = copy.deepcopy(lookup[selected["id"]])
        if item["basis"] == "mapped" and selected["kind"] != item["kind"]:
            raise ValueError("Mapped scenery semantics cannot be silently relabeled.")
        item["kind"] = selected["kind"]
        area = shape(item["geometry"])
        if (area.geom_type not in ("Polygon", "MultiPolygon") or not area.is_valid or area.is_empty or
                area.difference(allowed).area > .001 or area.intersection(occupied).area > .001):
            raise ValueError("Approved geometry conflicts with city clearances or another selection.")
        occupied = occupied.union(area)
        items.append(item)
    surfaces, trees = scenery_geometry(items)
    if not surfaces:
        raise ValueError("No renderable scenery.")
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    folder = output / "scenery"
    folder.mkdir()
    export_gltf(surfaces, folder / "scenery.gltf",
                batch_prefixes={role+"_": "Scenery_"+role for role in (*KINDS, "marking", "bark", "leaf")})
    for path, name in ((plan_path, "plan.json"), (Path(approval_path), "approval.json")):
        shutil.copyfile(path, folder / name)
    for name, sha in (("source_layout.geojson", report["source_layout_sha256"]),
                      ("source_manifest.json", report["source_manifest_sha256"])):
        path = plan_path.parent / name
        shutil.copyfile(path, folder / name)
    result = dict(kind="APPROVED_SCENERY", source_city_sha256=digest(city_path),
                  plan_sha256=digest(plan_path), selections=items, trees=trees,
                  triangles=sum(len(s[1])-2 for s in surfaces),
                  collision_changed=False, source_map_changed=False, network_used=False,
                  aerial_used_for_review=bool(report["aerial"]),
                  driveway_access_verified=False, planting_and_markings="artist_inferred")
    write_json(folder / "report.json", result)
    (folder / "ATTRIBUTION.md").write_text(
        "# Approved scenery\n\n"+report["source"]["attribution"]+"\n"+report["source"]["license"]+
        "\n"+report["source"]["source_url"]+"\n\n"+
        (report["aerial"]["attribution"]+"\n"+report["aerial"]["license"]+"\n"+report["aerial"]["license_url"]+"\n"
         if report["aerial"] else "")+
        "\nMapped or human-approved footprints; procedural planting and striping are artist-inferred. "
        "No photo textures, surveyed elevations, verified driveway access or added collision.\n", encoding="utf-8")
    city = copy.deepcopy(city)
    for path in folder.iterdir():
        city["files"]["scenery/"+path.name] = digest(path)
    city.setdefault("visual_layers", []).append(dict(scene="scenery/scenery.gltf", attribution="scenery/ATTRIBUTION.md"))
    city["scenery"] = "scenery/report.json"
    city["name"] += " / approved scenery"
    city["credits"] += "\n"+report["source"]["attribution"]+"; procedural lot scenery."
    city["redistribution_approved"] = False
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    review = sub.add_parser("plan")
    review.add_argument("--layout", type=Path)
    review.add_argument("--source-manifest", type=Path)
    review.add_argument("--aerial", type=Path)
    review.add_argument("--bbox", type=float, nargs=4)
    build = sub.add_parser("apply")
    build.add_argument("--plan", type=Path, required=True)
    build.add_argument("--approval", type=Path, required=True)
    for cmd in (review, build):
        cmd.add_argument("--city", type=Path, required=True)
        cmd.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "plan":
        result = plan(args.city, args.output, args.layout, args.source_manifest, args.aerial, args.bbox)
        print(f"Scenery review: {len(result['candidates'])} proposals -> {args.output / 'review.png'}")
    else:
        result = apply(args.city, args.plan, args.approval, args.output)
        print(f"Scenery: {len(result['selections'])} approved areas, {result['triangles']} triangles; collision unchanged.")


if __name__ == "__main__":
    main()

"""Add inferred paint to explicit mapped crossings on existing exported road decks."""
import argparse
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import LineString, Polygon, shape
from shapely.ops import transform, unary_union

from tools.city_coverage import publish
from tools.city_design import footprint, supported_paving_faces
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_materials import audit


def crossing_faces(line, surface, reserved):
    if line.geom_type == "MultiLineString" and len(line.geoms) == 1:
        line = line.geoms[0]
    if line.geom_type != "LineString" or not line.is_simple or not 4 <= line.length <= 32:
        raise ValueError("Crossing must be a single bounded mapped line.")
    start, end = np.asarray(line.coords)[[0, -1]]
    chord = LineString([start, end])
    if chord.length < 4 or line.hausdorff_distance(chord) > .25:
        raise ValueError("Curved or short crossing needs a separate reviewed layout.")
    across = (end-start)/chord.length
    along = np.array([-across[1], across[0]])
    limits = dict(maximum_slope=.15, maximum_relief_m=.45,
                  maximum_overlap_delta_m=.012, maximum_intersecting_triangles=128)
    rows = []
    for distance in np.arange(.65, chord.length-.55, .9):
        center = start+across*distance
        stripe = LineString([center-along*1.3, center+along*1.3]).buffer(.23, cap_style="flat")
        if reserved.intersects(stripe) or not surface.coverage.covers(stripe.buffer(.04)):
            rows.append(None)
            continue
        try:
            support = surface.qualify(stripe, limits)
        except ValueError:
            rows.append(None)
            continue
        rows.append((stripe, support))
    supported = [i for i, row in enumerate(rows) if row]
    if len(supported) < 4 or supported != list(range(supported[0], supported[-1]+1)):
        raise ValueError("No contiguous set of fully supported crossing stripes.")
    if len(supported)*.9 < chord.length*.55:
        raise ValueError("Too much of the mapped crossing lacks usable road support.")
    shapes = [rows[i][0] for i in supported]
    faces = [face for stripe in shapes for face in supported_paving_faces(surface, stripe, .018, "white")]
    return faces, dict(stripes=len(shapes), footprint=list(unary_union(shapes).convex_hull.exterior.coords),
                       support_sha256=[rows[i][1]["support_sha256"] for i in supported])


def build(city_path, plan_path, output):
    city_path, plan_path, output = (Path(p).resolve() for p in (city_path, plan_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate crossing output directory.")
    plan = read_json(plan_path)
    ids = plan.get("source_feature_ids")
    if (plan.get("schema_version") != 1 or plan.get("source_city_sha256") != digest(city_path)
            or not isinstance(ids, list) or not 1 <= len(ids) <= 12
            or any(not isinstance(key, str) for key in ids) or len(set(ids)) != len(ids)):
        raise ValueError("Use a bounded crossing plan pinned to the exact source package.")
    if city.get("mapped_crossings") or city.get("intersections"):
        raise ValueError("Existing crossing work is protected; continuation requires review.")
    data = read_json(asset_path(city_path, city["map"]))
    if not data.get("road_collision_faces"):
        raise ValueError("Crossing paint requires an exported triangulated road deck.")
    relative = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if relative not in city["files"]:
        raise ValueError("Crossing evidence requires the package's hashed source layout.")
    features = {f["id"]: f for f in read_json(asset_path(city_path, relative))["features"]}
    project = projection(data["georeference"]["origin_lon_lat"])
    surface = TriangleSurface(data["road_collision_faces"])
    protected = [footprint(b) for b in data["buildings"]]
    protected.extend(Polygon([p[::2] for p in face]) for face in data.get("water", {}).get("triangles", []))
    for road in data["roads"]:
        tags = road.get("properties", {})
        if (road.get("is_bridge") or road.get("is_tunnel") or tags.get("bridge") not in (None, "no")
                or tags.get("tunnel") not in (None, "no") or str(tags.get("layer", 0)) != "0"):
            protected.append(LineString([p[::2] for p in road["centerline"]]).buffer(road["width_m"]/2+5))
    reserved = unary_union(protected)
    geometry, placements, skipped = [], [], []
    for identity in sorted(ids):
        feature = features.get(identity)
        tags = feature.get("properties", {}) if feature else {}
        if (tags.get("highway") != "footway" or tags.get("footway") != "crossing"
                or any(tags.get(key) in ("no", "private") for key in ("access", "foot"))
                or tags.get("crossing:markings") == "no" or tags.get("crossing") == "unmarked"):
            raise ValueError("A planned crossing lacks eligible mapped path evidence: "+identity)
        try:
            faces, record = crossing_faces(transform(project, shape(feature["geometry"])), surface, reserved)
        except ValueError as error:
            skipped.append(dict(source_feature_id=identity, reason=str(error)))
            continue
        if len(geometry)+len(faces) > 8000:
            raise ValueError("Crossing paint exceeds its triangle budget.")
        geometry.extend(faces)
        placements.append(dict(record, anchor_id=identity+"/paint", source_feature_id=identity,
                               basis="mapped_crossing_alignment_inferred_paint"))
        reserved = reserved.union(Polygon(record["footprint"]))
    if not placements:
        raise ValueError("No supported planned crossings: "+str(skipped))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".crossing-", dir=output.parent) as temp:
        staged = Path(temp)/"city"
        candidate = copy_package(city_path, staged)
        folder = "mapped_crossings/"+digest(plan_path)[:16]
        (staged/folder).mkdir(parents=True)
        credit, scene = folder+"/ATTRIBUTION.md", folder+"/paint.gltf"
        (staged/credit).write_text("Mapped crossing alignments © OpenStreetMap contributors, ODbL. "
            "Original inferred paint design; width and stripe pattern are not surveyed. "
            "No new collision, access or traffic behavior.\n", encoding="utf-8")
        export_gltf(geometry, staged/scene, batch_prefixes={"white_": "white"},
                    material_roles={"white": {"vehicle_paint"}})
        city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=[0, 0, 0]))
        summary = dict(schema_version=1, kind="MAPPED_CROSSING_PAINT", source_city_sha256=digest(city_path),
                       source_layout_sha256=city["files"][relative], placements=placements, skipped=skipped,
                       collision_changed=False, access_verified=False)
        write_json(staged/folder/"report.json", summary)
        write_json(staged/folder/"plan.json", plan)
        for path in (staged/folder).iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(mapped_crossings=folder+"/report.json", redistribution_approved=False)
        write_json(candidate, city)
        finish = folder+"/scenery_finish.json"
        write_json(staged/finish, audit(candidate))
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
    print(f"Painted {len(report['placements'])} mapped crossings; {len(report['skipped'])} require review.")


if __name__ == "__main__":
    main()

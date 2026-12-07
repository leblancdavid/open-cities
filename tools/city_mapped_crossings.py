"""Add inferred paint to explicit mapped crossings on existing exported road decks."""
import argparse
from collections import defaultdict
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import substring, transform, unary_union

from tools.city_coverage import publish
from tools.city_design import footprint, supported_paving_faces
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_materials import audit

MAX_AUTOMATIC_CANDIDATES = 2048
MAX_AUTOMATIC_ADDITIONS = 48
MAX_TRIANGLES = 8000


class CrossingReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped


def eligible_crossing(tags):
    return (tags.get("highway") == "footway" and tags.get("footway") == "crossing"
            and all(tags.get(key) in (None, "yes", "permissive", "designated") for key in ("access", "foot"))
            and tags.get("crossing:markings") in (None, "yes", "zebra")
            and tags.get("crossing") != "unmarked")


def mapped_zebra(tags, linked_nodes):
    evidence = [tags, *linked_nodes]
    if any(row.get("crossing") == "unmarked"
           or row.get("crossing:markings") not in (None, "yes", "zebra")
           or row.get("crossing_ref") not in (None, "zebra")
           or any(row.get(key) not in (None, "yes", "permissive", "designated") for key in ("access", "foot"))
           for row in evidence):
        return False
    return any(row.get("crossing:markings") == "zebra" or row.get("crossing_ref") == "zebra" for row in evidence)


class InsufficientPathCoverage(ValueError):
    """Only a fraction of the mapped path fits on the exported road."""


def single_line(line):
    if line.geom_type == "MultiLineString" and len(line.geoms) == 1:
        return line.geoms[0]
    return line


def crossing_faces(line, surface, reserved, *, require_full_span=False):
    line = single_line(line)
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
    if require_full_span and len(supported) != len(rows):
        raise ValueError("An obstacle or unsupported stripe interrupts the paved crossing span.")
    if len(supported) < 4 or supported != list(range(supported[0], supported[-1]+1)):
        raise ValueError("No contiguous set of fully supported crossing stripes.")
    if len(supported)*.9 < chord.length*.55:
        raise InsufficientPathCoverage("Too much of the mapped crossing lacks usable road support.")
    shapes = [rows[i][0] for i in supported]
    faces = [face for stripe in shapes for face in supported_paving_faces(surface, stripe, .018, "white")]
    points = np.asarray([p for _, triangle, _, _ in faces for p in triangle])
    return faces, dict(stripes=len(shapes), footprint=list(unary_union(shapes).convex_hull.exterior.coords),
                       bounds_min=points.min(axis=0).tolist(), bounds_max=points.max(axis=0).tolist(),
                       support_sha256=[rows[i][1]["support_sha256"] for i in supported])


def paved_alignment(line, surface, roads):
    """Isolate one complete transverse road-deck span from a mapped path."""
    failure = "Long crossing approaches need one unambiguous transverse paved span."
    line = single_line(line)
    if line.geom_type != "LineString" or not line.is_simple or not 4 <= line.length <= 32:
        raise ValueError(failure)
    start, end = sorted([line.coords[0], line.coords[-1]])
    chord = LineString([start, end])
    if chord.length < 4 or line.hausdorff_distance(chord) > .25:
        raise ValueError(failure)
    deck = chord.intersection(surface.coverage)
    if deck.geom_type != "LineString" or deck.is_empty or not 4 <= deck.length <= 20:
        raise ValueError(failure)
    distances = sorted(chord.project(Point(p)) for p in (deck.coords[0], deck.coords[-1]))
    if distances[0] < .5 or chord.length-distances[-1] < .5:
        raise ValueError(failure)
    matches = [(road_id, axis, axis.intersection(deck)) for road_id, axis in roads if axis.intersects(deck)]
    if len(matches) != 1 or matches[0][2].geom_type != "Point":
        raise ValueError(failure)
    road_id, axis, center = matches[0]
    center_distance = chord.project(center)
    if min(center_distance-distances[0], distances[-1]-center_distance) < 1.5:
        raise ValueError(failure)
    along = axis.project(center)
    if not 2 <= along <= axis.length-2:
        raise ValueError(failure)
    tangent = np.asarray(axis.interpolate(along+1).coords[0])-np.asarray(axis.interpolate(along-1).coords[0])
    tangent_length = np.linalg.norm(tangent)
    crossing_direction = (np.asarray(end)-start)/chord.length
    if tangent_length < 1 or abs(np.dot(tangent/tangent_length, crossing_direction)) > .5:
        raise ValueError(failure)
    return substring(chord, *distances), road_id


def review_views(report):
    views = []
    added = report["placements"][report.get("retained_crossings", 0):]
    for index, row in enumerate(added[:MAX_AUTOMATIC_ADDITIONS]):
        target = [(a+b)/2 for a, b in zip(row["bounds_min"], row["bounds_max"])]
        corners = np.asarray(Polygon(row["footprint"]).minimum_rotated_rectangle.exterior.coords)
        edges = np.diff(corners, axis=0)
        lengths = np.linalg.norm(edges, axis=1)
        short = lengths.argmin()
        dx, dz = 11*edges[short]/lengths[short]
        views.append(dict(name=f"crossing_{index:02}", target=target,
                          position=[target[0]+dx, target[1]+8, target[2]+dz], fov=65))
    return views


def build(city_path, plan_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    inherited_scenes = set(city["files"])
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate crossing output directory.")
    if city.get("intersections") or any(
            name == "mapped_roads" or name.startswith("road_")
            for entry in city["visual_overrides"] for name in entry["original_visual_names"]):
        raise ValueError("Existing crossing work is protected; continuation requires review.")
    source_hash = digest(city_path)
    previous = city.get("mapped_crossings")
    retained, previous_triangles = [], 0
    if previous:
        if plan_path is not None:
            raise ValueError("Use automatic continuation to preserve existing crossing paint.")
        report = read_json(asset_path(city_path, previous))
        if report.get("kind") != "MAPPED_CROSSING_PAINT" or report.get("schema_version") != 1:
            raise ValueError("Unsupported inherited crossing report.")
        retained = report["placements"]
        previous_triangles = report.get("triangles")
        if previous_triangles is None:
            # Version-one packages originally shipped a single indexed triangle layer.
            legacy_scene = (Path(previous).parent / "paint.gltf").as_posix()
            if legacy_scene not in {layer["scene"] for layer in city.get("visual_layers", [])}:
                raise ValueError("The inherited crossing paint layer is missing.")
            scene_data = read_json(asset_path(city_path, legacy_scene))
            previous_triangles = sum(scene_data["accessors"][p["indices"]]["count"]//3
                                     for m in scene_data["meshes"] for p in m["primitives"])
    data = read_json(asset_path(city_path, city["map"]))
    if not data.get("road_collision_faces"):
        raise ValueError("Crossing paint requires an exported triangulated road deck.")
    relative = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if relative not in city["files"]:
        raise ValueError("Crossing evidence requires the package's hashed source layout.")
    features = {f["id"]: f for f in read_json(asset_path(city_path, relative))["features"]}
    linked_nodes = defaultdict(list)
    for feature in features.values():
        tags = feature.get("properties", {})
        if (feature.get("geometry") or {}).get("type") == "Point" and tags.get("highway") == "crossing":
            for way_id in tags.get("source_way_ids") or []:
                linked_nodes[way_id].append(tags)
    inherited_ids = {item["source_feature_id"] for item in retained}
    if plan_path is None:
        ids = sorted(key for key, feature in features.items() if key not in inherited_ids
                     and eligible_crossing(feature.get("properties", {})))
        scanned_ids = ids[:MAX_AUTOMATIC_CANDIDATES]
        plan = dict(schema_version=1, source_city_sha256=source_hash, source_feature_ids=scanned_ids,
                    selection="eligible_mapped_paths")
    else:
        plan = read_json(plan_path)
        ids = plan.get("source_feature_ids")
        if (plan.get("schema_version") != 1 or plan.get("source_city_sha256") != source_hash
                or not isinstance(ids, list) or not 1 <= len(ids) <= 12
                or any(not isinstance(key, str) for key in ids) or len(set(ids)) != len(ids)):
            raise ValueError("Use a bounded crossing plan pinned to the exact source package.")
        scanned_ids = ids
    counts = dict(candidate_count=len(ids), scanned_count=len(scanned_ids),
                  unscanned_count=len(ids)-len(scanned_ids))
    addition_limit = MAX_AUTOMATIC_ADDITIONS if plan_path is None else 12
    project = projection(data["georeference"]["origin_lon_lat"])
    surface = TriangleSurface(data["road_collision_faces"])
    protected = [footprint(b) for b in data["buildings"]]
    protected.extend(Polygon([p[::2] for p in face]) for face in data.get("water", {}).get("triangles", []))
    protected.extend(Polygon(row["footprint"]) for row in data.get("building_passages", []))
    road_axes = []
    for road in data["roads"]:
        tags = road.get("properties", {})
        axis = LineString([p[::2] for p in road["centerline"]])
        if (road.get("is_bridge") or road.get("is_tunnel") or tags.get("bridge") not in (None, "no")
                or tags.get("tunnel") not in (None, "no") or str(tags.get("layer", 0)) != "0"):
            protected.append(axis.buffer(road["width_m"]/2+5))
        else:
            road_axes.append((road["id"], axis))
    if city.get("lane_markings"):
        report = read_json(asset_path(city_path, city["lane_markings"]))
        protected.extend(shape(row["geometry"]).buffer(1) for row in report["placements"])
    reserved = unary_union(protected + [Polygon(item["footprint"]) for item in retained])
    geometry, placements, skipped = [], [], []
    for identity in sorted(scanned_ids):
        feature = features.get(identity)
        tags = feature.get("properties", {}) if feature else {}
        if not eligible_crossing(tags):
            raise ValueError("A planned crossing lacks eligible mapped path evidence: "+identity)
        if len(placements) >= addition_limit:
            skipped.append(dict(source_feature_id=identity, reason="Crossing addition budget reached; continuation required."))
            continue
        line = transform(project, shape(feature["geometry"]))
        try:
            try:
                faces, record = crossing_faces(line, surface, reserved)
            except InsufficientPathCoverage:
                if not mapped_zebra(tags, linked_nodes[identity]):
                    raise ValueError("Clipping long approaches requires explicit, compatible zebra marking evidence.")
                deck, road_id = paved_alignment(line, surface, road_axes)
                faces, record = crossing_faces(deck, surface, reserved, require_full_span=True)
                record.update(source_road_id=road_id, painted_alignment="mapped_path_clipped_to_single_road_deck",
                              marking_evidence="mapped_zebra", source_path_length_m=line.length,
                              paved_span_length_m=deck.length)
        except ValueError as error:
            skipped.append(dict(source_feature_id=identity, reason=str(error)))
            continue
        if previous_triangles+len(geometry)+len(faces) > MAX_TRIANGLES:
            skipped.append(dict(source_feature_id=identity, reason="Cumulative crossing triangle budget exhausted."))
            continue
        geometry.extend(faces)
        placements.append(dict(record, anchor_id=identity+"/paint", source_feature_id=identity,
                               basis="mapped_crossing_alignment_inferred_paint"))
        reserved = reserved.union(Polygon(record["footprint"]))
    if not placements:
        raise CrossingReviewRequired("No supported planned crossings." if ids else "No remaining mapped crossing candidates.",
                                     counts, skipped)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".crossing-", dir=output.parent) as temp:
        staged = Path(temp)/"city"
        candidate = copy_package(city_path, staged)
        plan_hash = digest(plan_path) if plan_path is not None else source_hash
        folder = "mapped_crossings/"+plan_hash[:16]
        (staged/folder).mkdir(parents=True)
        credit, scene = folder+"/ATTRIBUTION.md", folder+"/paint.gltf"
        (staged/credit).write_text("Mapped crossing alignments © OpenStreetMap contributors, ODbL. "
            "Original inferred paint design; width and stripe pattern are not surveyed. "
            "No new collision, access or traffic behavior.\n", encoding="utf-8")
        export_gltf(geometry, staged/scene, batch_prefixes={"white_": "white"},
                    material_roles={"white": {"vehicle_paint"}})
        city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=[0, 0, 0]))
        summary = dict(schema_version=1, kind="MAPPED_CROSSING_PAINT", source_city_sha256=source_hash,
                       source_layout_sha256=city["files"][relative], placements=retained+placements, skipped=skipped,
                       retained_crossings=len(retained), added_crossings=len(placements),
                       triangles=previous_triangles+len(geometry),
                       collision_changed=False, access_verified=False, **counts)
        write_json(staged/folder/"report.json", summary)
        write_json(staged/folder/"plan.json", plan)
        for path in (staged/folder).iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(mapped_crossings=folder+"/report.json", redistribution_approved=False)
        write_json(candidate, city)
        finish = folder+"/scenery_finish.json"
        write_json(staged/finish, audit(candidate, inherited_scenes=inherited_scenes, preserve_inherited=True))
        city["files"][finish] = digest(staged/finish)
        city["scenery_finish"] = finish
        write_json(candidate, city)
        publish(candidate, folder+"/coverage")
        staged.rename(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("city", "output"):
        parser.add_argument("--"+option, type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", type=Path)
    mode.add_argument("--automatic", action="store_true")
    args = parser.parse_args()
    report = build(args.city, args.plan, args.output)
    print(f"Painted {report['added_crossings']} mapped crossings; {len(report['skipped'])} require review.")


if __name__ == "__main__":
    main()

"""Preserve old enclosed roof blockouts without replaying the obsolete importer."""
import math
import re

from shapely.geometry import Polygon, shape
from shapely.ops import transform, unary_union

from tools.building_templates import classify
from tools.city_package import asset_path, vector
from tools.city_scenery import projection
from tools.map_expansion import features, source_evidence, source_paths
from tools.map_generator import signature
from tools.map_layout import open_structure_review
from tools.reconstruct import ROOT, read_json

CAPABILITY = "inherited_enclosed_roof_blockouts_v1"


def rows(data):
    return [row for row in data["buildings"] if classify(row.get("properties", {}))[0] == "roof_only"]


def inventory(parent, city, data):
    from tools.map_expansion_build import check_exporter_scene, ground_box

    legacy = rows(data)
    if not legacy:
        return None
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            type(cfg["maximum_blockouts"]) is not int or not len(legacy) <= cfg["maximum_blockouts"] <= 64):
        raise ValueError("Legacy roof preservation exceeds its declared reviewed scope.")
    layout, _ = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    scene = read_json(asset_path(parent, city["scene"]))
    check_exporter_scene(scene)
    names = [node["name"] for node in scene["nodes"] if "mesh" in node]
    overrides = {entry.get("building_id") for entry in city["visual_overrides"]}
    overrides.update(name for entry in city["visual_overrides"] for name in entry["original_visual_names"])
    omitted = {row["id"] for row in data.get("skipped", []) if row == open_structure_review(row["id"])}
    counts = {}
    for row in data["buildings"]:
        identity = row["source_feature_id"]
        counts[identity] = counts.get(identity, 0)+1
    project = projection(data["georeference"]["origin_lon_lat"])
    ground = ground_box(data)
    records = {}
    for row in sorted(legacy, key=lambda row: row["id"]):
        identity = row["id"]
        feature = source.get(identity)
        if (identity != row["source_feature_id"] or counts[identity] != 1 or identity in omitted or
                not feature or feature["geometry"]["type"] != "Polygon" or
                classify(feature["properties"])[0] != "roof_only" or
                source_evidence(dict(feature, properties=row["properties"])) != source_evidence(feature)):
            raise ValueError("Legacy roof lacks an unchanged, unique mapped polygon binding: "+identity)
        points = row["footprint"]
        height = row["height_m"]
        if (not all(vector(point) for point in points) or type(height) not in (int, float) or
                not math.isfinite(height) or height <= 0):
            raise ValueError("Invalid legacy roof blockout dimensions: "+identity)
        ring = [(point[0], point[2]) for point in points]
        footprint = Polygon(ring)
        mapped = transform(project, shape(feature["geometry"]))
        if (not footprint.is_valid or mapped.interiors or not ground.covers(footprint) or
                footprint.hausdorff_distance(mapped) > .0001):
            raise ValueError("Legacy roof footprint differs from mapped or contained geometry: "+identity)
        tris = row["collision_triangles"]
        if not tris or any(len(tri) != 3 or len(set(tri)) != 3 or
                           any(type(i) is not int or not 0 <= i < len(ring) for i in tri) for tri in tris):
            raise ValueError("Invalid inherited roof collision: "+identity)
        collision = [Polygon([ring[i] for i in tri]) for tri in tris]
        if (any(tri.area <= 0 for tri in collision) or
                abs(sum(tri.area for tri in collision)-footprint.area) > 1e-5 or
                unary_union(collision).symmetric_difference(footprint).area > 1e-5):
            raise ValueError("Legacy roof collider does not cover its inherited footprint: "+identity)
        prefix = re.escape(re.sub(r"[^A-Za-z0-9_]", "_", identity))
        meshes = sorted(name for name in names if re.fullmatch(prefix+r"_inferred_(?:wall|roof)_\d+", name))
        if (identity in overrides or set(meshes) & overrides or len(meshes) != len(set(meshes)) or
                not any("_wall_" in name for name in meshes) or not any("_roof_" in name for name in meshes)):
            raise ValueError("Legacy roof needs uniquely owned base wall and roof meshes without overrides: "+identity)
        records[identity] = dict(source_evidence=source_evidence(feature), row_sha256=signature(row), meshes=meshes)
    return dict(capability=CAPABILITY, records=records, collision_changed=False, geometry_generated=False,
                review_required=True, required_action="Review the inherited enclosure separately before any replacement.")


def check_sources(record, source):
    for identity, row in record["records"].items():
        if identity not in source or source_evidence(source[identity]) != row["source_evidence"]:
            raise ValueError("Legacy roof source evidence changed: "+identity)


def check_added_paving(before, after):
    from tools.map_expansion_build import policy, union_faces

    added = after["road_collision_faces"][len(before["road_collision_faces"]):]
    if added:
        reserved = unary_union([Polygon([(p[0], p[2]) for p in row["footprint"]]) for row in rows(before)])
        if union_faces(added).intersection(reserved).area > policy()["boundary_tolerance_m"]**2:
            raise ValueError("New paving conflicts with an inherited legacy roof collider.")

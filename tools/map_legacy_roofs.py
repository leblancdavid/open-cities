"""Preserve old enclosed roof blockouts without replaying the obsolete importer."""
from collections import Counter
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
    legacy = rows(data)
    if not legacy:
        return None
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            type(cfg["maximum_blockouts"]) is not int or not len(legacy) <= cfg["maximum_blockouts"] <= 64):
        raise ValueError("Legacy roof preservation exceeds its declared reviewed scope.")
    layout, _ = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    omitted = {row["id"] for row in data.get("skipped", []) if row == open_structure_review(row["id"])}
    if any(row["id"] in omitted or classify(source.get(row["id"], {}).get("properties", {}))[0] != "roof_only"
           for row in legacy):
        raise ValueError("Legacy roof lacks an unchanged, unique mapped polygon binding.")
    records = blockout_records(parent, city, data, source, legacy)
    return dict(capability=CAPABILITY, records=records, collision_changed=False, geometry_generated=False,
                review_required=True, required_action="Review the inherited enclosure separately before any replacement.")


def blockout_records(parent, city, data, source, legacy, *, protected_shells=()):
    """Bind historical enclosures to their mapped polygon, collision and owned base meshes."""
    from tools.map_expansion_build import check_exporter_scene, ground_box

    scene = read_json(asset_path(parent, city["scene"]))
    check_exporter_scene(scene)
    names = [node["name"] for node in scene["nodes"] if "mesh" in node]
    overrides = {entry.get("building_id") for entry in city["visual_overrides"]}
    overrides.update(name for entry in city["visual_overrides"] for name in entry["original_visual_names"])
    counts = Counter(row["source_feature_id"] for row in data["buildings"])
    prefixes = Counter(re.sub(r"[^A-Za-z0-9_]", "_", row["id"]) for row in data["buildings"])
    project = projection(data["georeference"]["origin_lon_lat"])
    ground = ground_box(data)
    records = {}
    for row in sorted(legacy, key=lambda row: row["id"]):
        identity = row["id"]
        feature = source.get(identity)
        if (identity != row["source_feature_id"] or counts[identity] != 1 or
                not feature or feature["geometry"]["type"] != "Polygon" or
                source_evidence(dict(feature, properties=row["properties"])) != source_evidence(feature)):
            raise ValueError("Legacy blockout lacks an unchanged, unique mapped polygon binding: "+identity)
        points = row["footprint"]
        height = row["height_m"]
        if (not all(vector(point) for point in points) or type(height) not in (int, float) or
                not math.isfinite(height) or height <= 0):
            raise ValueError("Invalid legacy blockout dimensions: "+identity)
        ring = [(point[0], point[2]) for point in points]
        footprint = Polygon(ring)
        mapped = transform(project, shape(feature["geometry"]))
        if (not footprint.is_valid or mapped.interiors or not ground.covers(footprint) or
                footprint.hausdorff_distance(mapped) > .0001 or
                footprint.symmetric_difference(mapped).area > max(1e-5, mapped.length*.0001)):
            raise ValueError("Legacy blockout footprint differs from mapped or contained geometry: "+identity)
        tris = row["collision_triangles"]
        if not tris or any(len(tri) != 3 or len(set(tri)) != 3 or
                           any(type(i) is not int or not 0 <= i < len(ring) for i in tri) for tri in tris):
            raise ValueError("Invalid inherited blockout collision: "+identity)
        collision = [Polygon([ring[i] for i in tri]) for tri in tris]
        if (any(tri.area <= 0 for tri in collision) or
                abs(sum(tri.area for tri in collision)-footprint.area) > 1e-5 or
                unary_union(collision).symmetric_difference(footprint).area > 1e-5):
            raise ValueError("Legacy blockout collider does not cover its inherited footprint: "+identity)
        # Ordinary buildings above skipped passages can have a protected
        # override. The reviewed inventory checks those shells separately.
        if identity in protected_shells:
            records[identity] = dict(source_evidence=source_evidence(feature), row_sha256=signature(row))
            continue
        prefix = re.sub(r"[^A-Za-z0-9_]", "_", identity)
        meshes = sorted(name for name in names if re.fullmatch(prefix+r"_inferred_(?:wall|roof)_\d+", name))
        if (prefixes[prefix] != 1 or identity in overrides or set(meshes) & overrides or len(meshes) != len(set(meshes)) or
                not any("_wall_" in name for name in meshes) or not any("_roof_" in name for name in meshes)):
            raise ValueError("Legacy blockout needs uniquely owned base wall and roof meshes without overrides: "+identity)
        records[identity] = dict(source_evidence=source_evidence(feature), row_sha256=signature(row), meshes=meshes)
    return records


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

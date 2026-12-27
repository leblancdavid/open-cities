"""Keep inherited building passages blocked until a separate opening review."""
import math
import re

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from tools.building_passages import is_connector, project_source
from tools.building_templates import classify
from tools.city_package import asset_path
from tools.map_expansion import features, source_evidence, source_paths
from tools.map_generator import signature
from tools.map_layout import building_height, road_width, skipped_connector, skipped_grade_separation
from tools.map_legacy_roofs import blockout_records
from tools.reconstruct import ROOT, read_json

CAPABILITY = "inherited_blocked_passages_v1"


def pending(source, data):
    passages = data.get("building_passages", [])
    roads = {row["source_feature_id"] for row in passages}
    spans = {row["building_id"] for row in passages}
    skipped = set()
    connectors = set()
    for identity, row in source.items():
        tags = row["properties"]
        if tags.get("tunnel") == "building_passage" and identity not in roads:
            skipped.add(identity)
        if is_connector(tags) and classify(tags)[0] != "roof_only" and identity not in spans:
            connectors.add(identity)
    return skipped, connectors


def ring(row):
    return Polygon([(p[0], p[2]) for p in row["footprint"]])


def approach_view(key, line, width, building, footprints):
    """Look at a blocked end along the mapped line, checking both sightlines."""
    base = building["footprint"][0][1]
    name = "blocked_passage_"+signature(key)[:16]
    for end, offset in ((0, 1), (-1, -1)):
        x, z = line.coords[end]
        other = line.interpolate(offset).coords[0]
        length = math.dist((x, z), other)
        if length < .1:
            continue
        dx, dz = (x-other[0])/length, (z-other[1])/length
        distance = min(14., max(width*1.25, 9.))
        eye = (x+dx*distance, z+dz*distance)
        sight = LineString([(x+dx*.1, z+dz*.1), eye])
        if all(sight.distance(p) > .05 for _, p in footprints):
            return dict(name=name, target=[x, base+min(2.5, building["height_m"]*.5), z],
                        position=[eye[0], base+3.8, eye[1]], fov=60)
    # A line can end inside the building or face another wall at both ends.
    # Keep the context view and flag it for a separate close inspection.
    x, z = line.interpolate(.5, normalized=True).coords[0]
    y = base+building["height_m"]*.5
    span = max(width, line.length, building["height_m"], 5)
    return dict(name=name+"_overview", target=[x, y, z], position=[x+span*.25, y+span*1.5, z+span*.25], fov=60)


def assess(source, data):
    """Rebuild the exclusion geometry from map and source records alone."""
    from tools.map_expansion_build import ground_box

    skipped, connectors = pending(source, data)
    if not skipped and not connectors:
        return None
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            type(cfg["maximum_omissions"]) is not int or not 1 <= cfg["maximum_omissions"] <= 32 or
            type(cfg["capture_budget"]) is not int or not 1 <= cfg["capture_budget"] <= 4):
        raise ValueError("Blocked passage preservation requires its bounded review policy.")
    if not 1 <= len(skipped) <= cfg["maximum_omissions"] or len(connectors) > len(skipped):
        raise ValueError(f"Review all {len(skipped)} omitted passages and {len(connectors)} connectors; "
                         f"at most {cfg['maximum_omissions']} one-to-one pairs are supported.")
    _, mapped = project_source(data, {"features": source.values()})
    envelope = ground_box(data)
    buildings = data["buildings"]
    footprints = [(row, ring(row)) for row in buildings]
    built = {row["source_feature_id"] for row in buildings}
    modeled = {row["source_feature_id"] for row in data["roads"]}
    omissions = data.get("skipped", [])
    if (skipped & built or (skipped | connectors) & modeled or
            any(row["id"] in connectors for row in omissions)):
        raise ValueError("Blocked passage or connector has conflicting map ownership.")
    records, owners, areas, views = {}, {}, [], []
    for key in sorted(skipped):
        lines, tags = mapped.get(key, ([], {}))
        if (len(lines) != 1 or not lines[0].is_simple or not 3 <= lines[0].length <= 70 or
                tags.get("highway") not in data["config"]["drivable_highways"] or
                str(tags.get("layer", "0")) != "0" or
                any(tags.get(k) not in (None, "no") for k in ("bridge", "area", "building", "building:part")) or
                tags.get("natural") == "water" or tags.get("waterway") == "riverbank"):
            raise ValueError("Unsupported skipped building passage geometry or tags: "+key)
        line = lines[0]
        width, basis = road_width(tags, data["config"])
        if not 2.5 <= width <= 18:
            raise ValueError("Skipped building passage exceeds width limits: "+key)
        corridor = line.buffer(width/2+.25)
        if not envelope.covers(corridor):
            raise ValueError("Skipped building passage reaches the boundary: "+key)
        hits = [(b, p) for b, p in footprints if line.intersection(p).length > 0]
        if len(hits) != 1 or not hits[0][1].buffer(.025).covers(line):
            raise ValueError("Skipped passage needs one complete inherited building collider: "+key)
        building, footprint = hits[0]
        identity = building["id"]
        props = building["properties"]
        if (identity in owners or "passage_ground_triangles" in building or
                any(row["building_id"] == identity for row in data.get("building_passages", [])) or
                classify(props)[0] == "roof_only" or not envelope.covers(footprint.buffer(.25)) or
                any(p[1] != building["footprint"][0][1] for p in building["footprint"])):
            raise ValueError("Ambiguous or opened passage building: "+identity)
        if identity in connectors and (
                props.get("building") in (None, "no") or props.get("bridge") != "yes" or
                str(props.get("layer")) != "1" or props.get("building:min_level") not in (None, "0", 0) or
                building_height(props, data["config"]) != (building["height_m"], building["height_source"]) or
                any(k in props for k in ("min_height", "highway", "tunnel", "building:part"))):
            raise ValueError("Unsupported grounded connector evidence: "+identity)
        rows = [row for row in omissions if row["id"] == key]
        if len(rows) != 1 or (rows[0] != skipped_grade_separation(key) and not (
                rows[0].get("reason", "").startswith("Building passage: ") and
                rows[0].get("affected_buildings") == [identity] and identity not in connectors)):
            raise ValueError("Missing or ambiguous historical passage omission: "+key)
        owners[identity] = building
        records[key] = dict(building_id=identity, source_evidence=source_evidence(source[key]),
                            omission=rows[0], width_m=width, width_basis=basis)
        areas.extend([corridor, footprint.buffer(.25)])
        if len(views) < cfg["capture_budget"]:
            views.append(approach_view(key, line, width, building, footprints))
    if not connectors <= owners.keys():
        raise ValueError("Unresolved connector has no unique skipped passage through its footprint.")
    return records, owners, connectors, unary_union(areas), views


def scenery_reservation(source, data, record):
    """Check placement bindings without reading a potentially large combined scene."""
    current = assess(source, data)
    if not current and record is None:
        return None
    if current and isinstance(record, dict):
        records, owners, connectors, area, _ = current
        bindings = record.get("buildings", {})
        if (signature(record.get("records")) == signature(records) and
                record.get("grounded_connectors") == sorted(connectors) and
                isinstance(bindings, dict) and owners.keys() == bindings.keys() and all(
                    isinstance(bindings[key], dict) and bindings[key].get("row_sha256") == signature(row) and
                    bindings[key].get("source_evidence") == source_evidence(source[key])
                    for key, row in owners.items())):
            return area
    raise ValueError("Blocked passage source, collider or omission changed.")


def inventory(parent, city, data):
    layout = read_json(asset_path(parent, source_paths(city)[0]))
    source = features(layout)
    current = assess(source, data)
    if not current:
        return None
    records, owners, connectors, area, views = current
    protected = {row.get("building_id") for row in city["visual_overrides"]} - connectors
    blocks = blockout_records(parent, city, data, source, owners.values(), protected_shells=protected)
    for key in sorted(connectors):
        prefix = re.sub(r"[^A-Za-z0-9_]", "_", key)+"_inferred_"
        expected = {prefix+role+"_"+str(i) for role, field in (("wall", "footprint"), ("roof", "collision_triangles"))
                    for i in range(len(owners[key][field]))}
        if set(blocks[key]["meshes"]) != expected:
            raise ValueError("Incomplete grounded connector wall or roof geometry: "+key)
    proof = dict(capability=CAPABILITY, records=records, buildings=blocks, grounded_connectors=sorted(connectors),
                 retained_omissions=len(records), geometry_generated=False, access_inferred=False,
                 collision_changed=False, review_required=True, capture_views=views,
                 overview_only_source_ids=[key for key, view in zip(sorted(records), views)
                                           if view["name"].endswith("_overview")],
                 uncaptured_source_ids=sorted(records)[len(views):],
                 required_action="Review the existing blockage, openings, headroom and access before any retrofit.")
    return proof, area


def check_sources(proof, source, data):
    if pending(source, data) != (set(proof["records"]), set(proof["grounded_connectors"])):
        raise ValueError("Added or removed blocked passage or connector requires separate review.")
    for key, record in (proof["records"] | proof["buildings"]).items():
        if key not in source or source_evidence(source[key]) != record["source_evidence"]:
            raise ValueError("Changed blocked passage or building evidence: "+key)


def check_replay(proof, generated):
    """Discard current diagnostics only after proving every old omission remains blocked."""
    connectors = set(proof["grounded_connectors"])
    roads = set(proof["records"])
    omitted = roads | connectors
    if (any(row["source_feature_id"] in omitted for row in generated["roads"]+generated["buildings"]) or
            any(row["source_feature_id"] in roads or row["building_id"] in proof["buildings"]
                for row in generated.get("building_passages", []))):
        raise ValueError("Replay opened a blocked passage or regenerated a grounded connector.")
    if not (proof["buildings"].keys()-connectors) <= {row["source_feature_id"] for row in generated["buildings"]}:
        raise ValueError("Replay lost a building over a blocked passage.")
    skipped = generated["skipped"]
    for key in sorted(connectors):
        if [r for r in skipped if r["id"] == key] != [skipped_connector(key)]:
            raise ValueError("Replay lost a grounded connector omission: "+key)
    for key, row in proof["records"].items():
        current = [r for r in skipped if r["id"] == key]
        affected = [] if row["building_id"] in connectors else [row["building_id"]]
        if (len(current) != 1 or not current[0].get("reason", "").startswith("Building passage: ") or
                current[0].get("affected_buildings") != affected or
                row["omission"] != skipped_grade_separation(key) and row["omission"] != current[0]):
            raise ValueError("Replay changed the blocked passage review: "+key)
    generated["skipped"] = [row for row in skipped if row["id"] not in omitted]


def check_additions(area, ground, paving, buildings, roads):
    from tools.map_expansion_build import union_faces

    if (union_faces(ground).intersects(area) or union_faces(paving).intersects(area) or
            any(ring(row).intersects(area) for row in buildings) or
            any(LineString([(p[0], p[2]) for p in row["centerline"]]).buffer(row["width_m"]/2).intersects(area)
                for row in roads)):
        raise ValueError("Expansion conflicts with a blocked building passage or its collider.")


def check_preserved(parent, candidate, old, city, before, after, record):
    expected = inventory(parent, old, before)
    if signature(record) != signature(expected[0] if expected else None):
        raise ValueError("Blocked passage preservation inventory is missing or changed.")
    current = inventory(candidate, city, after)
    if signature(current[0] if current else None) != signature(record):
        raise ValueError("Blocked passage source, collider or omission changed.")
    if expected:
        check_additions(expected[1], *(after[k][len(before[k]):] for k in
                                      ("ground_collision_faces", "road_collision_faces", "buildings", "roads")))

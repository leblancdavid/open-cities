"""Bounded sidewalk report/frame continuation during explicit reviewed DEM expansion."""
import copy
import math

from tools.city_package import asset_path, digest
from tools.map_generator import atomic_json, signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import state_record

CAPABILITY = "terrain_sidewalk_state_expansion_v1"
NEW_AREA_REASON = "Expansion state only; no sidewalk geometry/support/evidence choice has been generated for this new road."
NEW_PATH_REASON = "Expansion state only; separately mapped sidewalk path has not been assessed for finishing."


def policy():
    value = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if value["status"] != "available_with_review_limits" or value["automatic_selection"] is not False:
        raise ValueError("Sidewalk state preservation requires its explicit review-limited capability.")
    return value


def read_report(parent, city, relative):
    from tools.city_terrain_sidewalks import KIND, CAPABILITY as PRODUCER
    if not isinstance(relative, str) or relative not in city["files"]:
        raise ValueError("Sidewalk state report must be hashed.")
    path = asset_path(parent, relative)
    if path.stat().st_size > policy()["maximum_json_bytes"]:
        raise ValueError("Sidewalk state JSON exceeds its byte budget.")
    value = read_json(path)
    if (not isinstance(value, dict) or value.get("schema_version") != 1 or
            value.get("kind") != KIND or value.get("capability") != PRODUCER):
        raise ValueError("Unsupported inherited sidewalk report.")
    return value


def resolve_bindings(parent, city, report, relative, seen=()):
    """Keep original layer descriptors pointing at their immutable producer report."""
    if relative in seen or len(seen) >= policy()["maximum_chain_depth"]:
        raise ValueError("Sidewalk continuation lineage is cyclic or exceeds its depth budget.")
    rows = report.get("placements", [])
    if (not isinstance(rows, list) or len(rows) > policy()["maximum_tiles"] or
            any(not isinstance(row, dict) or not isinstance(row.get("anchor_id"), str) for row in rows) or
            len({row["anchor_id"] for row in rows}) != len(rows)):
        raise ValueError("Inherited sidewalk row budget exceeded; rows cannot be dropped.")
    continuation = report.get("expansion_continuation")
    publication = report.get("expansion_publication")
    if publication is not None:
        if continuation is not None:
            raise ValueError("Sidewalk state cannot claim both unchanged and additive continuation.")
        from tools.sidewalk_expansion_publication import resolve_publication
        return resolve_publication(parent, city, report, relative, seen)
    if continuation is None:
        return {row["anchor_id"]: relative for row in rows}
    if (not isinstance(continuation, dict) or continuation.get("capability") != CAPABILITY or
            report.get("review_required") is not True or type(report.get("added_tiles")) is not int or
            report.get("added_tiles") != 0 or
            report.get("placements_changed") is not False or
            report.get("new_area_status") != "unassessed_review_required"):
        raise ValueError("Sidewalk continuation may not claim new-area finishing.")
    prior_path = continuation.get("report")
    prior = read_report(parent, city, prior_path)
    if (city["files"][prior_path] != continuation.get("report_sha256") or
            prior.get("placements") != rows or prior.get("profile") != report.get("profile") or
            prior.get("profile_sha256") != report.get("profile_sha256") or
            prior.get("inferred_finish") != report.get("inferred_finish") or
            continuation.get("rows_sha256") != signature(rows)):
        raise ValueError("Sidewalk continuation changed inherited rows, finish or recipe.")
    bindings = resolve_bindings(parent, city, prior, prior_path, (*seen, relative))
    if continuation.get("binding_profiles") != bindings:
        raise ValueError("Sidewalk continuation changed original descriptor/report bindings.")
    return bindings


def inventory(parent, city, data):
    from tools.city_terrain_sidewalks import support_entries, observed_sides
    relative = city["terrain_sidewalks"]
    report = read_report(parent, city, relative)
    rows = report["placements"]
    if any("adjacent_road" in row.get("support", {}) for row in rows):
        raise ValueError("Expansion of constrained road-side sidewalks requires an adjacent-road preservation adapter.")
    if any("ground_collision_qualification" in row.get("support", {}) for row in rows):
        raise ValueError("Constrained sidewalk expansion requires a dedicated ground preservation adapter.")
    bindings = resolve_bindings(parent, city, report, relative)
    entries = support_entries(parent, city)
    roads = {road["id"]: road for road in data["roads"]}
    if len(roads) != len(data["roads"]):
        raise ValueError("Sidewalk preservation needs unique source road IDs.")
    cfg = report["profile"]
    paths = [row for row in rows if "source_path_id" in row]
    for row in rows:
        if "source_path_id" in row:
            continue
        road = roads.get(row.get("source_road_id"))
        if road is None or row.get("source_feature_id") != road.get("source_feature_id"):
            raise ValueError("Sidewalk row lost its stable inherited source-road association.")
        sides = {item["side"]: item for item in observed_sides(road, cfg)}
        side = row.get("source_side")
        if side not in sides or row.get("observed") != dict(sidewalk=road["properties"]["sidewalk"], **sides[side]):
            raise ValueError("Inherited sidewalk evidence no longer agrees with its source road.")
        along = row.get("source_distance_m")
        if type(along) not in (int, float) or not math.isfinite(along):
            raise ValueError("Inherited sidewalk slot must have a finite source distance.")
        slot = round((along-cfg["end_clearance_m"])/cfg["tile_length_m"])
        if (slot < 0 or abs(along-cfg["end_clearance_m"]-slot*cfg["tile_length_m"]) > 1e-8 or
                row["anchor_id"] != f"{road['id']}/sidewalk/{side}/{slot}/v1"):
            raise ValueError("Inherited sidewalk stable slot identity changed.")
    record = dict(capability=CAPABILITY, report=relative, report_sha256=city["files"][relative],
                  rows_sha256=signature(rows), profile_sha256=report["profile_sha256"],
                  descriptors_sha256=signature(entries), binding_profiles=bindings,
                  inherited_road_ids=sorted(roads), tiles=len(rows))
    if paths:
        source, signatures = mapped_paths(asset_path(parent, active_layout(city)))
        identities = validate_path_rows(paths, source, data["georeference"]["origin_lon_lat"], cfg)
        record.update(inherited_path_ids=sorted(source),
                      path_evidence_sha256={identity: signatures[identity] for identity in sorted(identities)})
    return record


def active_layout(city):
    return city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")


def mapped_paths(layout_path):
    from tools.map_expansion import METADATA_TAGS, features

    paths = {identity: feature for identity, feature in features(read_json(layout_path)).items()
             if feature["properties"].get("highway") == "footway"
             and feature["properties"].get("footway") == "sidewalk"}
    signatures = {identity: signature(dict(geometry=feature["geometry"],
        properties={key: value for key, value in feature["properties"].items() if key not in METADATA_TAGS}))
                  for identity, feature in paths.items()}
    return paths, signatures


def validate_path_rows(rows, paths, origin, cfg):
    from shapely.geometry import Polygon
    from tools.city_scenery import projection
    from tools.city_terrain_sidewalks import path_alignment, path_tile, path_width_evidence

    evidence = {}
    project = projection(origin)
    length = cfg["tile_length_m"]
    start = cfg["end_clearance_m"]
    for row in rows:
        identity = row["source_path_id"]
        feature = paths.get(identity)
        if feature is None or row["source_feature_id"] != identity or "source_road_id" in row:
            raise ValueError("Inherited sidewalk tile lost its mapped path association.")
        if identity not in evidence:
            evidence[identity] = path_alignment(feature, project, cfg)
        line, width = evidence[identity]
        along = row.get("source_distance_m")
        if type(along) not in (int, float) or not math.isfinite(along):
            raise ValueError("Inherited sidewalk path slot needs a finite source distance.")
        slot = round((along-start)/length)
        if (slot < 0 or abs(along-(start+slot*length)) > 1e-8 or along+length > line.length-start+1e-8
                or row["anchor_id"] != f"{identity}/sidewalk-path/{slot}/v1"
                or row["observed"] != path_width_evidence(feature, width)
                or not Polygon(row["footprint"]).equals_exact(path_tile(line, width, along, length), 1e-8)):
            raise ValueError("Inherited sidewalk path tile no longer agrees with its mapped alignment or width.")
    return evidence.keys()


def expected_report(parent, city, result, data, elevation, record, result_manifest, *, track_added_paths=True):
    report = copy.deepcopy(read_report(parent, city, record["report"]))
    report.pop("expansion_publication", None)  # The archived producer retains its own additive proof.
    added = sorted({road["id"] for road in data["roads"]}-set(record["inherited_road_ids"]))
    report.update(source_city_sha256=digest(parent), source_map_sha256=result["files"][result["map"]],
                  terrain_state=state_record(elevation, data["terrain"]["support_grid"]),
                  added_tiles=0, placements_changed=False, review_required=True,
                  scope="unchanged_inherited_sidewalks", new_area_status="unassessed_review_required",
                  expansion_continuation=dict(record, added_road_ids=added))
    report["skipped"] = copy.deepcopy(report.get("skipped", []))+[
        dict(source_id=identity, scope="new_area", reason=NEW_AREA_REASON) for identity in added]
    path_evidence = record.get("path_evidence_sha256", {})
    if track_added_paths or path_evidence:
        relative = active_layout(result)
        paths, signatures = mapped_paths(asset_path(result_manifest, relative))
        if any(signatures.get(identity) != expected for identity, expected in path_evidence.items()):
            raise ValueError("Expansion changes a mapped path backing inherited sidewalk tiles.")
        inherited_ids = record.get("inherited_path_ids")
        if inherited_ids is None:
            inherited, _ = mapped_paths(asset_path(parent, active_layout(city)))
            inherited_ids = inherited.keys()
        added_paths = sorted(paths.keys()-set(inherited_ids))
        report["source_layout_sha256"] = result["files"][relative]
        report["expansion_continuation"]["added_path_ids"] = added_paths
        report["skipped"].extend(dict(source_path_id=identity, scope="new_area", reason=NEW_PATH_REASON)
                                 for identity in added_paths)
    return report


def continue_state(root, parent, original, result, data, prefix, record):
    folder = root / prefix / "terrain_sidewalks"
    folder.mkdir()
    elevation = read_json(root / data["terrain"]["source"])
    report = expected_report(parent, original, result, data, elevation, record, root/"city.json")
    relative = prefix+"/terrain_sidewalks/report.json"
    atomic_json(folder / "report.json", report)
    if (folder / "report.json").stat().st_size > policy()["maximum_json_bytes"]:
        raise ValueError("Expanded sidewalk state exceeds its byte budget; inherited rows cannot be dropped.")
    result["terrain_sidewalks"] = relative
    result["files"][relative] = digest(folder / "report.json")


def check_preserved(parent, candidate, old, city, before, after, record):
    if inventory(parent, old, before) != record:
        raise ValueError("Inherited sidewalk preservation inventory changed.")
    elevation = read_json(asset_path(candidate, after["terrain"]["source"]))
    report = read_report(candidate, city, city["terrain_sidewalks"])
    # Older road-only continuations did not carry a separate-path review inventory.
    continuation = report.get("expansion_continuation")
    if not isinstance(continuation, dict):
        raise ValueError("Sidewalk continuation changed reviewed rows, lineage or new-area review state.")
    if report != expected_report(parent, old, city, after, elevation, record, candidate,
                                 track_added_paths="added_path_ids" in continuation):
        raise ValueError("Sidewalk continuation changed reviewed rows, lineage or new-area review state.")
    current = inventory(candidate, city, after)
    for key in ("rows_sha256", "profile_sha256", "descriptors_sha256", "binding_profiles", "tiles", "path_evidence_sha256"):
        if current.get(key) != record.get(key):
            raise ValueError("Inherited sidewalk contract changed: "+key)

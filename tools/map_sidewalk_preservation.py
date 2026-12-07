"""Bounded sidewalk report/frame continuation during explicit reviewed DEM expansion."""
import copy
import math

from tools.city_package import asset_path, digest
from tools.map_generator import atomic_json, signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import state_record

CAPABILITY = "terrain_sidewalk_state_expansion_v1"
NEW_AREA_REASON = "Expansion state only; no sidewalk geometry/support/evidence choice has been generated for this new road."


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
    if any("source_path_id" in row for row in rows):
        raise ValueError("Expansion of separately mapped sidewalk tiles requires a path preservation adapter.")
    if any("adjacent_road" in row.get("support", {}) for row in rows):
        raise ValueError("Expansion of constrained road-side sidewalks requires an adjacent-road preservation adapter.")
    bindings = resolve_bindings(parent, city, report, relative)
    entries = support_entries(parent, city)
    roads = {road["id"]: road for road in data["roads"]}
    if len(roads) != len(data["roads"]):
        raise ValueError("Sidewalk preservation needs unique source road IDs.")
    cfg = report["profile"]
    for row in rows:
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
    return dict(capability=CAPABILITY, report=relative, report_sha256=city["files"][relative],
                rows_sha256=signature(rows), profile_sha256=report["profile_sha256"],
                descriptors_sha256=signature(entries), binding_profiles=bindings,
                inherited_road_ids=sorted(roads), tiles=len(rows))


def expected_report(parent, city, result, data, elevation, record):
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
    return report


def continue_state(root, parent, original, result, data, prefix, record):
    folder = root / prefix / "terrain_sidewalks"
    folder.mkdir()
    elevation = read_json(root / data["terrain"]["source"])
    report = expected_report(parent, original, result, data, elevation, record)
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
    if report != expected_report(parent, old, city, after, elevation, record):
        raise ValueError("Sidewalk continuation changed reviewed rows, lineage or new-area review state.")
    current = inventory(candidate, city, after)
    for key in ("rows_sha256", "profile_sha256", "descriptors_sha256", "binding_profiles", "tiles"):
        if current[key] != record[key]:
            raise ValueError("Inherited sidewalk contract changed: "+key)

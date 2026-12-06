"""Historical selected-publication metadata through explicit reviewed expansion."""
import copy
import hashlib
import re

from tools.city_package import asset_path, digest
from tools.map_generator import atomic_json, signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import state_record

CAPABILITY = "iteration_state_expansion_v1"
KIND = "CITY_ITERATION_STATE"
STATUS = "unassessed_review_required"


def policy():
    value = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if value["status"] != "available_with_review_limits" or value["automatic_selection"] is not False:
        raise ValueError("Historical iteration expansion requires its explicit review-limited capability.")
    return value


def document(path, city, relative):
    if not isinstance(relative, str) or relative not in city["files"]:
        raise ValueError("Iteration history must reference a hashed report.")
    target = asset_path(path, relative)
    if target.stat().st_size > policy()["maximum_json_bytes"]:
        raise ValueError("Iteration history JSON exceeds its byte budget.")
    value = read_json(target)
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("Unsupported parent finish/runtime iteration contract; explicit migration required.")
    return value


def framework(report):
    files = report.get("framework_files")
    if (not isinstance(files, dict) or len(files) > policy()["maximum_framework_files"] or
            any(not re.fullmatch(r"(?:tools|config|game)/[A-Za-z0-9_./-]+", name) or
                any(part in ("", ".", "..") for part in name.split("/")) or
                not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                for name, value in files.items()) or
            hashlib.sha256(str(sorted(files.items())).encode()).hexdigest() != report.get("framework_sha256")):
        raise ValueError("Historical iteration framework inventory is malformed or exceeds its budget.")
    return files


def history(path, city, relative, seen=()):
    if relative in seen or len(seen) >= policy()["maximum_chain_depth"]:
        raise ValueError("Iteration history is cyclic or exceeds its depth budget.")
    report = document(path, city, relative)
    if report.get("kind") not in ("CITY_ITERATION_BUILD", KIND):
        raise ValueError("Unsupported parent finish/runtime iteration contract; explicit migration required.")
    files = framework(report)
    if report.get("kind") == "CITY_ITERATION_BUILD":
        enabled = report.get("enabled", {})
        if (not isinstance(enabled, dict) or enabled.get("publish_expansion_sidewalks") is not True or
                any(value is not False for key, value in enabled.items() if key != "publish_expansion_sidewalks") or
                report.get("selection_changed_during_build") is not False):
            raise ValueError("Unsupported parent finish/runtime iteration mode; only scoped sidewalk-publication metadata is supported.")
        return files
    if (report.get("kind") != KIND or report.get("capability") != CAPABILITY or
            report.get("enabled") != {} or report.get("verification") != "pending" or
            report.get("visual_review") != "pending" or report.get("review_required") is not True or
            report.get("new_area_status") != STATUS or report.get("historical_approvals_only") is not True):
        raise ValueError("Unsupported parent finish/runtime iteration state or inherited approval claim.")
    inherited = report.get("inherited_iteration", {})
    prior = inherited.get("report")
    if (not isinstance(prior, str) or city["files"].get(prior) != inherited.get("report_sha256") or
            inherited.get("framework_files_sha256") != signature(files) or
            history(path, city, prior, (*seen, relative)) != files):
        raise ValueError("Iteration continuation changed historical framework inventory or report binding.")
    return files


def inventory(path, city, data):
    relative = city["iteration"]
    report = document(path, city, relative)
    files = history(path, city, relative)
    if report.get("source_map_sha256") != city["files"][city["map"]]:
        raise ValueError("Iteration report map frame is stale; migrate it explicitly.")
    if report["kind"] == "CITY_ITERATION_BUILD":
        from tools.sidewalk_publication_iteration import metadata
        if not city.get("terrain_sidewalks"):
            raise ValueError("Historical publication iteration lost its sidewalk report.")
        surface = document(path, city, city["terrain_sidewalks"])
        publication = surface.get("expansion_publication")
        if not isinstance(publication, dict):
            raise ValueError("Iteration build must match its original scoped publication, not a generic old report.")
        baseline = document(path, city, publication["source_city"])
        metadata(path, city, baseline, publication)
    else:
        elevation = read_json(asset_path(path, data["terrain"]["source"]))
        if (report.get("map") != city["map"] or
                report.get("terrain_state") != state_record(elevation, data["terrain"]["support_grid"])):
            raise ValueError("Historical iteration terrain/map frame changed.")
    return dict(capability=CAPABILITY, report=relative, report_sha256=city["files"][relative],
                framework_files_sha256=signature(files),
                inherited_building_ids=sorted(row["id"] for row in data["buildings"]),
                inherited_road_ids=sorted(row["id"] for row in data["roads"]))


def expected(parent, original, city, data, elevation, record):
    old = document(parent, original, record["report"])
    added_buildings = sorted({row["id"] for row in data["buildings"]}-set(record["inherited_building_ids"]))
    added_roads = sorted({row["id"] for row in data["roads"]}-set(record["inherited_road_ids"]))
    return dict(schema_version=1, kind=KIND, capability=CAPABILITY,
        framework_files=copy.deepcopy(old["framework_files"]), framework_sha256=old["framework_sha256"],
        source_city_sha256=digest(parent), source_map_sha256=city["files"][city["map"]], map=city["map"],
        terrain_state=state_record(elevation, data["terrain"]["support_grid"]),
        inherited_iteration=record, added_building_ids=added_buildings, added_road_ids=added_roads,
        enabled={}, verification="pending", visual_review="pending", review_required=True,
        new_area_status=STATUS, historical_approvals_only=True, network_used=False,
        policy="Historical framework metadata only. Added geography is unassessed; no native, visual, imagery or rights approval is carried forward.")


def continue_state(root, parent, original, city, data, prefix, record):
    folder = root / prefix / "iteration_state"
    folder.mkdir()
    elevation = read_json(root / data["terrain"]["source"])
    report = expected(parent, original, city, data, elevation, record)
    relative = prefix+"/iteration_state/report.json"
    atomic_json(folder / "report.json", report)
    if (folder / "report.json").stat().st_size > policy()["maximum_json_bytes"]:
        raise ValueError("Expanded iteration history exceeds its byte budget; no old record may be dropped.")
    city["iteration"] = relative
    city["files"][relative] = digest(folder / "report.json")


def check_preserved(parent, candidate, old, city, before, after, record):
    if inventory(parent, old, before) != record:
        raise ValueError("Inherited iteration inventory changed.")
    elevation = read_json(asset_path(candidate, after["terrain"]["source"]))
    report = document(candidate, city, city["iteration"])
    if report != expected(parent, old, city, after, elevation, record):
        raise ValueError("Iteration expansion changed historical inventory, lineage or new-area review state.")
    if inventory(candidate, city, after)["framework_files_sha256"] != record["framework_files_sha256"]:
        raise ValueError("Inherited framework content inventory changed during expansion.")

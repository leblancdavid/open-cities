"""Keep archived building-design passes and offline review cameras immutable."""
import math
import re
from pathlib import PurePosixPath

from tools.city_package import bounded_number, vector
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json

CAPABILITY = "historical_building_design_preservation_v1"
FIELDS = {"design_passes", "design_views"}


def policy():
    value = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if value["status"] != "available_with_review_limits" or value["automatic_selection"] is not False:
        raise ValueError("Historical building design requires its reviewed preservation capability.")
    return value


def validate_views(views, limit):
    if not isinstance(views, list) or len(views) > limit:
        raise ValueError("Historical design camera inventory exceeds its supported scope.")
    # Names were labels in an ordered offline list, not unique runtime IDs.
    for view in views:
        if (not isinstance(view, dict) or set(view) != {"name", "position", "target", "fov"} or
                not isinstance(view["name"], str) or not 1 <= len(view["name"].strip()) <= 80 or
                not view["name"].isprintable() or not vector(view["position"]) or not vector(view["target"]) or
                not .1 <= math.dist(view["position"], view["target"]) <= 450 or
                not bounded_number(view["fov"], 1, 179)):
            raise ValueError("Unsupported historical design camera; retain for explicit review.")


def capture_views(city):
    views = city.get("design_views", [])
    cfg = policy()
    validate_views(views, cfg["maximum_views"])
    return [dict(view, name=f"legacy_design_{i:02}") for i, view in enumerate(views[:cfg["capture_budget"]])]


def inventory(parent, city, data):
    from tools.map_finish_preservation import document

    cfg = policy()
    views = city.get("design_views", [])
    cameras = capture_views(city)
    passes = city.get("design_passes", [])
    if not isinstance(passes, list) or len(passes) > cfg["maximum_passes"]:
        raise ValueError("Historical design pass inventory exceeds its supported scope.")
    overrides = {row["building_id"]: row for row in city["visual_overrides"] if "building_id" in row}
    building_ids = {row["id"] for row in data["buildings"]}
    file_hashes = {}
    for name, sha in city["files"].items():
        file_hashes.setdefault(sha, []).append(name)
    seen, records = set(), []
    for entry in passes:
        if not isinstance(entry, dict) or set(entry) != {"plan", "report", "attribution"}:
            raise ValueError("Historical design pass needs an explicit plan, report and attribution.")
        relative = entry["report"]
        folder = PurePosixPath(relative).parent
        if (relative in seen or relative != (folder/"report.json").as_posix() or
                entry["plan"] != (folder/"plan.json").as_posix() or entry["attribution"] not in city["files"]):
            raise ValueError("Historical design pass bindings are duplicated or incomplete.")
        seen.add(relative)
        plan = document(parent, city, entry["plan"], cfg)
        report = document(parent, city, relative, cfg)
        if (plan.get("schema_version") != 1 or set(plan)-{"schema_version", "description", "buildings", "capture_views"} or
                report.get("kind") != "PRIVATE_CITY_DESIGN_PASS" or set(report) != {
                    "kind", "source_city_manifest_sha256", "source_map_sha256", "base_scene_sha256", "buildings",
                    "streets", "collision_changed", "network_used", "inference_ran", "redistribution_approved"} or
                report["streets"] is not None or any(report[key] is not False for key in
                   ("collision_changed", "network_used", "inference_ran", "redistribution_approved")) or
                not isinstance(report["source_city_manifest_sha256"], str) or
                not re.fullmatch(r"[0-9a-f]{64}", report["source_city_manifest_sha256"])):
            raise ValueError("Only historical building-only design passes with unchanged collision are supported.")
        validate_views(plan.get("capture_views", []), cfg["maximum_views"])
        maps = sorted(path for path in file_hashes.get(report["source_map_sha256"], [])
                      if PurePosixPath(path).suffix == ".json")
        scenes = sorted(path for path in file_hashes.get(report["base_scene_sha256"], [])
                        if PurePosixPath(path).suffix == ".gltf")
        if not maps or not scenes:
            raise ValueError("Historical design pass is missing its archived input map or base scene.")
        source_map = document(parent, city, maps[0], cfg)
        archived = {row["id"]: row for row in source_map["buildings"]}
        selections, designs = plan.get("buildings"), report["buildings"]
        if (not isinstance(selections, list) or not isinstance(designs, list) or
                not 1 <= len(selections) == len(designs) <= cfg["maximum_selections_per_pass"]):
            raise ValueError("Historical design selection coverage is incomplete or exceeds its budget.")
        bound = {}
        for choice, design in zip(selections, designs):
            identity = choice["building_id"]
            if (set(choice)-{"building_id", "style", "front_edge"} or identity in bound or
                    identity not in building_ids or identity not in archived or identity not in overrides or
                    design.get("building_id") != identity or design.get("style") != choice["style"] or
                    design.get("source_map_sha256") != report["source_map_sha256"] or
                    design.get("collision_changed") is not False):
                raise ValueError("Historical design selection no longer binds to an inherited building: "+identity)
            edge = design.get("config", {}).get("front_edge")
            if (type(edge) is not int or not 0 <= edge < len(archived[identity]["footprint"]) or
                    choice.get("front_edge", edge) != edge):
                raise ValueError("Historical design front edge changed: "+identity)
            scene = overrides[identity]["scene"]
            design_path = (PurePosixPath(scene).parent/"design.json").as_posix()
            if document(parent, city, design_path, cfg) != design:
                raise ValueError("Historical design report differs from its inherited override record: "+identity)
            bound[identity] = dict(scene=scene, sha256=city["files"][scene], design=design_path,
                                   design_sha256=city["files"][design_path])
        records.append(dict(files={path: city["files"][path] for path in entry.values()},
                            input_maps=maps, input_scenes=scenes, bindings=bound))
    return dict(capability=CAPABILITY, passes=records, view_count=len(views),
                views_sha256=signature(views), matched_capture_count=len(cameras),
                uncaptured_view_count=len(views)-len(cameras), plans_replayed=False)

"""Explicit additive sidewalk publication with immutable inherited producer bindings."""
import copy
import json
from pathlib import Path
import shutil
import tempfile

from tools import city_sidewalk_expansion as planner, city_terrain_sidewalks as sidewalks
from tools.city_package import asset_path, digest, validate
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json, write_json

CAPABILITY = "terrain_sidewalk_expansion_publish_v1"
STATUS = "bounded_assessment_review_required"


def policy():
    cfg = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False:
        raise ValueError("Additive sidewalk publication requires its explicit review-limited capability.")
    return cfg


def resolve_publication(path, city, report, relative, seen):
    from tools.map_sidewalk_preservation import read_report, resolve_bindings
    policy()
    entry = report["expansion_publication"]
    if not isinstance(entry, dict) or entry.get("capability") != CAPABILITY:
        raise ValueError("Unknown sidewalk publication contract.")
    prior_path = entry.get("source_report")
    prior = read_report(path, city, prior_path)
    rows, previous = report["placements"], prior.get("placements", [])
    count = len(previous)
    if (city["files"][prior_path] != entry.get("source_report_sha256") or
            type(entry.get("retained_tiles")) is not int or entry["retained_tiles"] != count or
            rows[:count] != previous or report.get("profile") != prior.get("profile") or
            report.get("profile_sha256") != prior.get("profile_sha256") or
            report.get("inferred_finish") != prior.get("inferred_finish") or
            report.get("review_required") is not True or report.get("placements_changed") is not False or
            type(report.get("added_tiles")) is not int or report["added_tiles"] != len(rows)-count or
            entry.get("retained_rows_sha256") != signature(previous) or
            entry.get("added_rows_sha256") != signature(rows[count:]) or
            report.get("new_area_status") != STATUS):
        raise ValueError("Additive sidewalk rows, frozen recipe or review state changed.")
    bindings = resolve_bindings(path, city, prior, prior_path, (*seen, relative))
    bindings.update({row["anchor_id"]: relative for row in rows[count:]})
    return bindings


def active_report(source, metadata, additions, plan):
    result = copy.deepcopy(source)
    result.pop("expansion_continuation", None)
    result.update(source_city_sha256=metadata["source_city_sha256"],
                  placements=copy.deepcopy(source["placements"])+additions, skipped=plan["skipped"],
                  prior_review_report=metadata["source_report"],
                  added_tiles=len(additions), placements_changed=False, review_required=True,
                    scope="unchanged_inherited_sidewalks_and_added_road_records",
                    new_area_status=STATUS, expansion_publication=metadata)
    if "deferred" in plan:
        result["deferred"] = plan["deferred"]
    if "assessed_path_ids" in plan:
        result.update(scope="unchanged_inherited_sidewalks_and_added_roads_and_paths",
                      source_layout_sha256=plan["path_source_layout_sha256"],
                      added_path_tiles=sum("source_path_id" in row for row in additions))
    return result


def geometry(parent, path, baseline, *, assess_paths=True, report_deferrals=True):
    from tools.city_urban_surfaces import ground_faces
    from tools.map_expansion_build import ALLOWED
    from tools.map_finish_preservation import GROUND_FIELDS, ROAD_PAINT_FIELDS
    after = read_json(asset_path(path, baseline["map"]))
    allowed = ALLOWED | {"pipeline", "presentation", "terrain_sidewalks", "mapped_woodland", "inspection_views"}
    allowed |= GROUND_FIELDS | ROAD_PAINT_FIELDS
    if baseline.get("iteration"):
        from tools.map_iteration_preservation import inventory, KIND
        report = read_json(asset_path(path, baseline["iteration"]))
        if report.get("kind") != KIND:
            raise ValueError("Unsupported expansion root contracts require historical iteration migration.")
        inventory(path, baseline, after)
        allowed.add("iteration")
    if set(baseline)-allowed:
        raise ValueError("Unsupported expansion root contracts require a dedicated publication migration.")
    old = validate(parent)
    before = read_json(asset_path(parent, old["map"]))
    report = read_json(asset_path(path, baseline["terrain_sidewalks"]))
    path_evidence = planner.added_paths(parent, old, path, baseline) if assess_paths else {}
    result, parts = planner.proposal_geometry(after, before, ground_faces(path, baseline),
        sidewalks.reservations(path, baseline, after), report["profile"], report["placements"],
        report_deferrals=report_deferrals, **path_evidence)
    return old, after, report, result, parts


def check_publication(parent, candidate, city):
    """Return the exact pre-publication city view after proving every permitted delta."""
    from tools.map_sidewalk_preservation import inventory, read_report
    policy()
    current = read_report(candidate, city, city["terrain_sidewalks"])
    entry = current.get("expansion_publication", {})
    if not isinstance(entry, dict) or entry.get("capability") != CAPABILITY:
        raise ValueError("Missing additive sidewalk publication proof.")
    source_path = entry.get("source_city")
    if not isinstance(source_path, str) or source_path not in city["files"]:
        raise ValueError("Publication needs a hashed original expansion manifest.")
    source_hash = city["files"][source_path]
    if source_hash != entry.get("source_city_sha256"):
        raise ValueError("Publication source manifest binding changed.")
    baseline = read_json(asset_path(candidate, source_path))
    prefix = "sidewalk_expansions/"+source_hash[:16]
    if source_path != prefix+"/source_city.json":
        raise ValueError("Unexpected sidewalk publication namespace.")
    if (not isinstance(baseline, dict) or not isinstance(baseline.get("files"), dict) or
            any(city["files"].get(key) != value for key, value in baseline["files"].items())):
        raise ValueError("Publication changed inherited expanded assets.")
    changed = {"files", "terrain_sidewalks", "visual_layers", "scenery_finish", "detail_coverage", "redistribution_approved"}
    iteration_file = None
    if city.get("iteration") and city.get("iteration") != baseline.get("iteration"):
        from tools.sidewalk_publication_iteration import metadata
        iteration_file = metadata(candidate, city, baseline, entry)
        changed.add("iteration")
    if ({key: value for key, value in city.items() if key not in changed} !=
            {key: value for key, value in baseline.items() if key not in changed} or
            city.get("redistribution_approved") is not False):
        raise ValueError("Publication changed unrelated city settings or rights approval.")
    if (city["terrain_sidewalks"] != prefix+"/report.json" or
            city.get("scenery_finish") != prefix+"/scenery_finish.json" or
            city.get("detail_coverage") != prefix+"/coverage/report.json"):
        raise ValueError("Publication active audit/support pointers changed.")
    plan_path = prefix+"/plan.json"
    planned = read_json(asset_path(candidate, plan_path))
    # Archived proofs may omit path assessment or combine deferrals with skips.
    old, after, source, proposals, parts = geometry(parent, candidate, baseline,
                                                    assess_paths="assessed_path_ids" in planned,
                                                    report_deferrals="deferred" in planned)
    expected_plan = planner.plan_record((digest(parent), source_hash), old, baseline,
        planned["framework_sha256"], source, inventory(candidate, baseline, after), proposals)
    if planned != json.loads(json.dumps(expected_plan)):
        raise ValueError("Published proposals no longer agree with evidence, source, support or cumulative budgets.")
    # Re-export into private scratch, not the package: compare the complete
    # deterministic scene bytes and descriptors, not only a self-reported hash.
    with tempfile.TemporaryDirectory(prefix="sidewalk-proof-") as temporary:
        root = Path(temporary)
        (root / prefix).mkdir(parents=True)
        rows = copy.deepcopy(proposals["proposals"])
        expected_city = copy.deepcopy(baseline)
        sidewalks.write_tiles(root, expected_city, prefix, rows, parts)
        for row in rows:
            if (city["files"].get(row["scene"]) != row["scene_sha256"] or
                    digest(asset_path(candidate, row["scene"])) != row["scene_sha256"]):
                raise ValueError("Published sidewalk scene differs from qualified deterministic geometry.")
    metadata = dict(capability=CAPABILITY, source_city=source_path, source_city_sha256=source_hash,
        source_report=baseline["terrain_sidewalks"],
        source_report_sha256=baseline["files"][baseline["terrain_sidewalks"]],
        expansion_parent_sha256=digest(parent), plan=plan_path, plan_sha256=city["files"][plan_path],
        retained_tiles=len(source["placements"]), retained_rows_sha256=signature(source["placements"]),
        added_rows_sha256=signature(rows))
    if (current != active_report(source, metadata, rows, planned) or
            city.get("visual_layers", []) != expected_city.get("visual_layers", [])):
        raise ValueError("Publication changed inherited rows/descriptors or added untracked layers.")
    allowed = {prefix+"/"+name for name in ("source_city.json", "plan.json", "report.json",
               "ATTRIBUTION.md", "scenery_finish.json", "coverage/report.json", "coverage/map.svg")}
    allowed.update(row["scene"] for row in rows)
    if iteration_file:
        allowed.add(iteration_file)
    if set(city["files"])-set(baseline["files"]) != allowed:
        raise ValueError("Publication added untracked assets or dropped required evidence.")
    finish = read_json(asset_path(candidate, city["scenery_finish"]))
    prior = read_json(asset_path(candidate, baseline["scenery_finish"])) if baseline.get("scenery_finish") else {"assignments": []}
    if finish.get("review_required") is not False or any(row not in finish["assignments"] for row in prior["assignments"]):
        raise ValueError("Publication changed inherited material choices or has unreviewed material roles.")
    return baseline


def build(parent, source, plan_path, output):
    from tools.city_pipeline import copy_package
    from tools.city_coverage import publish
    from tools.scenery_materials import audit
    from tools.map_native_validation import preservation
    from tools.map_reviewed_preservation import inventory
    policy()
    parent, source, plan_path, output = map(lambda p: Path(p).resolve(), (parent, source, plan_path, output))
    if (output.exists() or any(output.is_relative_to(p.parent) or p.parent.is_relative_to(output)
                               for p in (parent, source))):
        raise ValueError("Use a new separate publication package.")
    planned = planner.check_plan(parent, source, plan_path)
    source_hash, plan_hash = digest(source), digest(plan_path)
    baseline = validate(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".sidewalk-publication-", dir=output.parent))
    try:
        candidate = copy_package(source, temporary / "package")
        root = candidate.parent
        city = validate(candidate)
        prefix = "sidewalk_expansions/"+source_hash[:16]
        if any(key.startswith(prefix+"/") for key in city["files"]):
            raise ValueError("Sidewalk publication namespace already exists.")
        folder = root / prefix
        folder.mkdir(parents=True)
        shutil.copyfile(source, folder / "source_city.json")
        shutil.copyfile(plan_path, folder / "plan.json")
        _, after, previous, proposals, parts = geometry(parent, candidate, baseline)
        if proposals != {key: planned[key] for key in proposals}:
            # GeoJSON tuple/list normalization only; all numbers/rows must match.
            if json.loads(json.dumps(proposals)) != {key: planned[key] for key in proposals}:
                raise ValueError("Sidewalk proposals changed during publication.")
        rows = copy.deepcopy(proposals["proposals"])
        (folder / "ATTRIBUTION.md").write_text(previous["profile"]["policy"]+
            "\nMapped presence/width; inferred visual alignment/finish. No collision, ramps, crossings or access approval.\n",
            encoding="utf-8")
        sidewalks.write_tiles(root, city, prefix, rows, parts)
        metadata = dict(capability=CAPABILITY, source_city=prefix+"/source_city.json", source_city_sha256=source_hash,
            source_report=baseline["terrain_sidewalks"],
            source_report_sha256=baseline["files"][baseline["terrain_sidewalks"]],
            expansion_parent_sha256=digest(parent), plan=prefix+"/plan.json", plan_sha256=plan_hash,
            retained_tiles=len(previous["placements"]), retained_rows_sha256=signature(previous["placements"]),
            added_rows_sha256=signature(rows))
        report = active_report(previous, metadata, rows, planned)
        write_json(folder / "report.json", report)
        city.update(terrain_sidewalks=prefix+"/report.json", redistribution_approved=False)
        for path in folder.iterdir():
            city["files"][path.relative_to(root).as_posix()] = digest(path)
        write_json(candidate, city)
        finish = audit(candidate, inherited_scenes=set(baseline["files"]), preserve_inherited=True)
        if finish["review_required"]:
            raise ValueError("Published sidewalk material roles require review.")
        write_json(folder / "scenery_finish.json", finish)
        city["scenery_finish"] = prefix+"/scenery_finish.json"
        city["files"][city["scenery_finish"]] = digest(folder / "scenery_finish.json")
        write_json(candidate, city)
        publish(candidate, prefix+"/coverage")
        final = validate(candidate)
        preservation(parent, candidate)
        inventory(candidate, final, after)  # Whole-object, data-only and cumulative instance/vertex budgets.
        if (digest(source) != source_hash or digest(plan_path) != plan_hash or validate(source) != baseline or
                planner.framework_state() != planned["framework_sha256"] or output.exists()):
            raise ValueError("Publication inputs, framework or destination changed.")
        root.rename(output)
        return report
    finally:
        shutil.rmtree(temporary)  # Only this invocation's private package/scratch directory.

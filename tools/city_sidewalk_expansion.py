"""Review-only new-area sidewalk proposals; never publishes geometry or selects a map."""
import argparse
import copy
import json
from pathlib import Path

from shapely.geometry import mapping
from shapely.ops import unary_union

from tools import city_terrain_sidewalks as sidewalks
from tools.city_package import asset_path, digest, validate
from tools.map_generator import signature, toolchain
from tools.reconstruct import ROOT, read_json

CAPABILITY = "terrain_sidewalk_expansion_plan_v1"
KIND = "TERRAIN_SIDEWALK_EXPANSION_PLAN"
SCOPE = "added_road_records_outside_inherited_ground"
PATH_SCOPE = "added_road_records_and_mapped_paths_outside_inherited_ground"


def policy():
    cfg = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if cfg["status"] != "review_required" or cfg["publishes_geometry"] is not False:
        raise ValueError("The standalone sidewalk expansion planner must remain review-only.")
    return cfg


def framework_state():
    return signature(toolchain())  # Includes indirect config reads and dependency versions.


def propose(data, old_data, faces, forbidden, profile, retained, *, paths=(), path_source_layout_sha256=None):
    return proposal_geometry(data, old_data, faces, forbidden, profile, retained, paths=paths,
                             path_source_layout_sha256=path_source_layout_sha256)[0]


def added_paths(parent, old, candidate, city):
    previous, _ = sidewalks.separate_paths(parent, old)
    current, layout_sha256 = sidewalks.separate_paths(candidate, city)
    previous_ids = {path["id"] for path in previous}
    return dict(paths=[path for path in current if path["id"] not in previous_ids],
                path_source_layout_sha256=layout_sha256)


def proposal_geometry(data, old_data, faces, forbidden, profile, retained, *, paths=(),
                      path_source_layout_sha256=None, report_deferrals=True):
    """Use the shared generator with cumulative budgets; never revisit inherited features."""
    from tools.map_expansion_build import ground_box
    cfg = copy.deepcopy(sidewalks.validate_policy(profile))
    before = old_data["roads"]
    if data["roads"][:len(before)] != before:
        raise ValueError("Inherited road records changed; no new-area-only plan is safe.")
    roads = data["roads"][len(before):]
    if (len({row["id"] for row in data["roads"]}) != len(data["roads"]) or
            len(data["roads"]) > cfg["maximum_road_records"]):
        raise ValueError("Cumulative road identity/budget changed; inherited roads cannot be dropped.")
    if (not isinstance(retained, list) or
            any(type(row.get("triangles")) is not int or row["triangles"] < 1 for row in retained)):
        raise ValueError("Retained sidewalk triangle inventory requires explicit positive counts.")
    used = sum(row["triangles"] for row in retained)
    if len(retained) > cfg["maximum_tiles"] or used > cfg["triangle_budget"]:
        raise ValueError("Inherited sidewalk budget already exceeded; do not discard old tiles.")
    cfg["maximum_tiles"] -= len(retained)
    cfg["triangle_budget"] -= used
    protected = ground_box(old_data).buffer(policy()["inherited_ground_clearance_m"])
    blocked = unary_union([forbidden, protected])
    deferred = [] if report_deferrals else None
    if cfg["maximum_tiles"] == 0 or cfg["triangle_budget"] == 0:
        geometry = []
        proposals, skipped = [], []
        pending = [dict(source_id=row["id"]) for row in sorted(roads, key=lambda row: row["id"])]
        pending.extend(dict(source_path_id=row["id"]) for row in sorted(paths, key=lambda row: row["id"]))
        budget = "maximum_tiles" if cfg["maximum_tiles"] == 0 else "triangle_budget"
        for item in pending:
            row = dict(item, reason="Cumulative sidewalk budget exhausted.")
            if deferred is None:
                skipped.append(row)
            else:
                deferred.append(dict(row, budget=budget))
    else:
        proposals, skipped, geometry = sidewalks.generate(dict(data, roads=roads), faces, blocked, cfg,
                                                         paths=paths, deferred=deferred)
    old_ids = {row["anchor_id"] for row in retained}
    if any(row["anchor_id"] in old_ids for row in proposals):
        raise ValueError("New-area proposal reuses an inherited sidewalk anchor.")
    result = dict(scope=SCOPE, assessed_road_ids=sorted(row["id"] for row in roads),
                inherited_ground_exclusion=mapping(protected),
                proposals=proposals, skipped=skipped,
                budgets=dict(retained_tiles=len(retained), retained_triangles=used,
                             proposed_tiles=len(proposals),
                             proposed_triangles=sum(row["triangles"] for row in proposals),
                             maximum_tiles=profile["maximum_tiles"], triangle_budget=profile["triangle_budget"]))
    if deferred is not None:
        result["deferred"] = deferred
    if paths:
        result.update(scope=PATH_SCOPE, assessed_path_ids=sorted(path["id"] for path in paths),
                      path_source_layout_sha256=path_source_layout_sha256)
    return result, geometry


def plan(parent, candidate):
    from tools.map_native_validation import preservation
    from tools.map_sidewalk_preservation import inventory
    from tools.city_urban_surfaces import ground_faces
    parent, candidate = Path(parent).resolve(), Path(candidate).resolve()
    old, city = validate(parent), validate(candidate)
    hashes = digest(parent), digest(candidate)
    framework = framework_state()
    if not old.get("terrain_sidewalks") or not city.get("terrain_sidewalks"):
        raise ValueError("New-area planning needs inherited sidewalk state on both exact expansion packages.")
    preservation(parent, candidate)  # No waiver for stale expansion/map/scene/finish state.
    before, after = [read_json(asset_path(path, item["map"]))
                     for path, item in ((parent, old), (candidate, city))]
    contracts = inventory(candidate, city, after)
    report = read_json(asset_path(candidate, city["terrain_sidewalks"]))
    if (not report.get("expansion_continuation") or report.get("added_tiles") != 0 or
            report.get("placements_changed") is not False or
            report.get("new_area_status") != "unassessed_review_required"):
        raise ValueError("Only unchanged inherited sidewalk state can enter this planning-only adapter.")
    from tools.terrain_elevation import settings
    if (after.get("water") or after.get("bridge_rails") or
            after.get("terrain", {}).get("capability") != settings()["capability"]):
        raise ValueError("Constrained terrain requires a dedicated sidewalk adapter.")
    result = propose(after, before, ground_faces(candidate, city),
                     sidewalks.reservations(candidate, city, after), report["profile"], report["placements"],
                     **added_paths(parent, old, candidate, city))
    if (validate(parent) != old or validate(candidate) != city or
            (digest(parent), digest(candidate)) != hashes or framework_state() != framework):
        raise ValueError("Expansion inputs changed during planning.")
    return plan_record(hashes, old, city, framework, report, contracts, result)


def plan_record(hashes, old, city, framework, report, contracts, result):
    limits = policy()
    limitations = limits["limits"]+(limits["path_limits"] if "assessed_path_ids" in result else [])
    return dict(schema_version=1, kind=KIND, capability=CAPABILITY,
                parent_sha256=hashes[0], candidate_sha256=hashes[1],
                parent_files_sha256=signature(old["files"]), candidate_files_sha256=signature(city["files"]),
                framework_sha256=framework, profile_sha256=report["profile_sha256"],
                retained_inventory_sha256=signature(contracts), **result,
                publishes_geometry=False, selection_changed=False, network_used=False,
                legal_access_verified=False, review_required=True,
                status="review_required_plan_only",
                limitations=limitations)


def write_plan(parent, candidate, output):
    parent, candidate, output = map(lambda p: Path(p).resolve(), (parent, candidate, output))
    if (output.exists() or any(output.is_relative_to(path.parent) for path in (parent, candidate))):
        raise ValueError("Write a new plan outside both immutable packages.")
    report = plan(parent, candidate)
    if output.exists():
        raise ValueError("Plan destination appeared during planning.")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation: never replace another task's report.
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return report


def check_plan(parent, candidate, report_path):
    report = read_json(report_path)
    # Recompute exact qualified proposals, exclusions, cumulative budgets and hashes.
    # JSON normalizes GeoJSON tuple coordinates to arrays.
    if report != json.loads(json.dumps(plan(parent, candidate))):
        raise ValueError("Sidewalk expansion plan is stale or changed; regenerate and review it.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--build", action="store_true", help="Build a separate reviewed candidate from --plan.")
    parser.add_argument("--plan", type=Path, help="Fresh planning report required for --build.")
    args = parser.parse_args()
    if args.build:
        if args.check or not args.plan:
            parser.error("--build requires --plan and cannot be combined with --check.")
        from tools.sidewalk_expansion_publication import build
        report = build(args.parent, args.city, args.plan, args.output)
        print("Added tiles:", report["added_tiles"], "; native verification/review required; selection unchanged.")
        return
    if args.plan:
        parser.error("--plan is only used with --build.")
    result = (check_plan(args.parent, args.city, args.output) if args.check else
              write_plan(args.parent, args.city, args.output))
    print("Proposed tiles:", len(result["proposals"]), "; geometry publishing blocked; selection unchanged.")


if __name__ == "__main__":
    main()

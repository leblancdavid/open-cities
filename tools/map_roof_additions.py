"""Bounded new-ground roof assessment/publication, with replayable additive proof."""
import copy
import math
from pathlib import Path
import tempfile

from shapely.geometry import Polygon
from shapely.ops import unary_union

from tools import city_open_roofs as roofs, map_expansion as preflight
from tools.city_finish import existing_prop_footprints
from tools.city_package import asset_path, digest, validate
from tools.city_urban_surfaces import ground_faces
from tools.map_generator import signature
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json, write_json


CAPABILITY = "new_area_open_roof_visuals_v1"
ACTION = ("Unbuilt mapped footprints remain reserved. Review deferred IDs and scan/cumulative budgets before "
          "promotion; this scoped publisher has no automatic post-promotion continuation.")


def policy():
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            type(cfg["maximum_passes"]) is not int or not 1 <= cfg["maximum_passes"] <= 8 or
            type(cfg["inherited_ground_clearance_m"]) not in (int, float) or
            not math.isfinite(cfg["inherited_ground_clearance_m"]) or
            not .25 <= cfg["inherited_ground_clearance_m"] <= 2):
        raise ValueError("New-area roofs require the declared bounded review-limited capability.")
    return {key: cfg[key] for key in ("maximum_passes", "inherited_ground_clearance_m")}


def base_triangles(candidate, city, record):
    scene = read_json(asset_path(candidate, record["added_scene"]))
    count = 0
    for node in scene["nodes"]:
        for primitive in scene["meshes"][node["mesh"]]["primitives"]:
            indices = scene["accessors"][primitive["indices"]]["count"]
            if primitive.get("mode", 4) != 4 or type(indices) is not int or indices % 3:
                raise ValueError("New-area roof budget requires a triangulated expansion base.")
            count += indices//3
    if record["counts"].get("added_base_triangles") != count:
        raise ValueError("New-area roof base triangle inventory changed.")
    return count


def sources(parent, candidate, city):
    old = validate(parent)
    previous, _ = preflight.source_paths(old)
    layout, manifest = preflight.source_paths(city)
    before = preflight.features(read_json(asset_path(parent, previous)))
    after = preflight.features(read_json(asset_path(candidate, layout)))
    identities = sorted(key for key in after.keys()-before.keys()
                        if roofs.classify(after[key]["properties"])[0] == "roof_only")
    return old, after, identities, layout, manifest


def proposal(parent, candidate, city):
    cfg = policy()
    old, source, identities, layout, manifest = sources(parent, candidate, city)
    before = read_json(asset_path(parent, old["map"]))
    data = read_json(asset_path(candidate, city["map"]))
    cached = read_json(asset_path(candidate, manifest))
    expansion = read_json(asset_path(candidate, city["expansion"]))
    cache = (Path(city["expansion"]).parent/"sources/expansion_cache.json").as_posix()
    if city["files"].get(cache) != expansion["source_cache_sha256"]:
        raise ValueError("New-area roof source cache binding changed.")
    plan = preflight.plan(parent, cached["bbox"], asset_path(candidate, layout), asset_path(candidate, manifest))
    if any(row["code"] != "reviewed_layer_migration_required" for row in plan["blockers"]):
        raise ValueError("New-area roof source/terrain preservation preflight is blocked.")
    from tools.map_expansion_build import ground_box
    omissions = {row["id"] for row in data.get("skipped", [])
                 if row == roofs.open_structure_review(row["id"])}
    built = {row["source_feature_id"] for row in data["buildings"]}
    if any(key not in omissions or key in built or source[key]["geometry"]["type"] not in ("Polygon", "MultiPolygon")
           for key in identities):
        raise ValueError("New open structures need mapped polygon reservations and omission records, never enclosure.")
    prior = roofs.roof_report(parent, old)
    retained, _ = roofs.retained_roofs(parent, old, before,
                                      preflight.features(read_json(asset_path(parent, preflight.source_paths(old)[0]))),
                                      prior=prior)
    from tools.map_expansion_build import policy as expansion_policy
    base = base_triangles(candidate, city, expansion)
    capacity = min(roofs.MAX_TRIANGLES, len(retained)*12+max(0, expansion_policy()["maximum_new_triangles"]-base))
    window = identities[:roofs.MAX_SCAN]
    counts = dict(candidate_count=len(identities), retained_roofs=len(retained), added_roofs=0,
                  scanned_count=len(window), unscanned_count=max(0, len(identities)-len(window)),
                  next_source_feature_id=identities[roofs.MAX_SCAN] if len(identities) > roofs.MAX_SCAN else None,
                  source_discovery_complete=True, scan_complete=False, deferred_count=0)
    placements, geometry, skipped, deferred, rounds = [], [], [], [], []
    if prior:
        obstacles = unary_union([
            ground_box(before).buffer(cfg["inherited_ground_clearance_m"]),
            existing_prop_footprints(candidate, city, reserve_open_structures=False),
            *[Polygon([(p[0], p[2]) for p in row["footprint"]]) for row in data["buildings"]]])
        surface = TriangleSurface(ground_faces(candidate, city))
        pending = list(window)
        for _ in range(cfg["maximum_passes"]):
            if not pending:
                break
            added, parts, rejected, deferred, round_counts = roofs.assess(
                source, pending, data, surface, obstacles,
                used=(len(retained)+len(placements))*12, retained_count=len(retained)+len(placements),
                triangle_limit=capacity)
            rounds.append(round_counts)
            placements.extend(added)
            geometry.extend(parts)
            skipped.extend(rejected)
            done = {row["source_feature_id"] for row in added+rejected}
            pending = [key for key in pending if key not in done]
            if not added:
                break
        deferred = [dict(source_feature_id=key, reason="New-area per-pass/cumulative roof budget reached.",
                         required_action=ACTION) for key in pending]
    else:
        skipped = [dict(source_feature_id=key,
                        reason="Parent did not enable roof visuals; keep the mapped omission and review an explicit scenery pass.")
                   for key in window]
    counts.update(added_roofs=len(placements), deferred_count=len(deferred),
                  scan_complete=not deferred and not counts["unscanned_count"])
    report = dict(schema_version=1, kind="NEW_AREA_OPEN_ROOFS", capability=CAPABILITY,
                  parent_manifest_sha256=digest(parent), source_layout_sha256=city["files"][layout],
                  source_cache_sha256=expansion["source_cache_sha256"], base_added_triangles=base,
                  roof_triangle_capacity=capacity,
                  mode="continue_enabled_visuals" if prior else "omissions_only",
                  recipe_sha256=signature(roofs.RECIPE), policy=cfg,
                  retained_report=old.get(roofs.FIELD), retained_rows_sha256=signature(retained),
                  added_source_ids=identities, placements=placements, skipped=skipped, deferred=deferred,
                  rounds=rounds, review_required=True, supports_verified=False, access_verified=False,
                  collision_changed=False, required_action=ACTION, **counts)
    return report, geometry, retained


def write(root, city, prefix, assessment, geometry, retained):
    """Used unchanged for real publication and independent expected-byte replay."""
    folder = root/prefix
    folder.mkdir(parents=True)
    placements = assessment["placements"]
    if placements:
        shell_prefix = prefix+"/shells"
        roofs.write_shells(root, city, shell_prefix, placements, geometry)
        summary = dict(schema_version=1, kind="MAPPED_FLAT_OPEN_ROOF_VISUALS", capability=roofs.CAPABILITY,
                       source_city_sha256=assessment["parent_manifest_sha256"],
                       source_layout_sha256=assessment["source_layout_sha256"],
                       previous_report=assessment["retained_report"], placements=retained+placements,
                       triangles=(len(retained)+len(placements))*12,
                       skipped=assessment["skipped"], deferred=assessment["deferred"],
                       collision_changed=False, supports_verified=False, access_verified=False,
                       review_required=True, expansion_publication=prefix+"/assessment.json",
                       continuation=ACTION,
                       **{key: assessment[key] for key in ("candidate_count", "retained_roofs", "added_roofs",
                          "scanned_count", "unscanned_count", "next_source_feature_id", "source_discovery_complete",
                          "scan_complete", "deferred_count")})
        relative = shell_prefix+"/report.json"
        write_json(root/relative, summary)
        city["files"][relative] = digest(root/relative)
        city[roofs.FIELD] = relative
    relative = prefix+"/assessment.json"
    write_json(root/relative, assessment)
    city["files"][relative] = digest(root/relative)
    return dict(capability=CAPABILITY, assessment=relative, assessment_sha256=city["files"][relative],
                added_layers=len(placements))


def publish(parent, candidate, prefix):
    city = validate(candidate)
    assessment, geometry, retained = proposal(parent, candidate, city)
    metadata = write(Path(candidate).parent, city, prefix, assessment, geometry, retained)
    write_json(candidate, city)
    return metadata


def check_publication(parent, candidate, city):
    """Prove the complete roof delta, then expose the strict preserved-city view."""
    old, _, identities, _, _ = sources(parent, candidate, city)
    expansion = read_json(asset_path(candidate, city["expansion"]))
    metadata = expansion.get("new_area_roofs")
    if not identities:
        if metadata:
            raise ValueError("Unexpected new-area roof publication without added roof sources.")
        return city
    if not isinstance(metadata, dict) or metadata.get("capability") != CAPABILITY:
        raise ValueError("Missing new-area roof assessment/publication proof.")
    prefix = (Path(city["expansion"]).parent/"new_roofs").as_posix()
    if metadata.get("assessment") != prefix+"/assessment.json":
        raise ValueError("New-area roof assessment namespace changed.")
    baseline = copy.deepcopy(city)
    baseline["visual_layers"] = copy.deepcopy(old.get("visual_layers", []))
    if old.get(roofs.FIELD):
        baseline[roofs.FIELD] = old[roofs.FIELD]
    else:
        baseline.pop(roofs.FIELD, None)
    assessment, geometry, retained = proposal(parent, candidate, baseline)
    counts = expansion["counts"]
    if (counts.get("added_roofs") != assessment["added_roofs"] or
            counts.get("added_roof_triangles") != assessment["added_roofs"]*12 or
            counts["added_triangles"] != assessment["base_added_triangles"]+assessment["added_roofs"]*12):
        raise ValueError("New-area roof total triangle inventory changed.")
    expected = copy.deepcopy(baseline)
    with tempfile.TemporaryDirectory(prefix="roof-publication-proof-") as directory:
        root = Path(directory)
        expected_metadata = write(root, expected, prefix, assessment, geometry, retained)
        expected_files = {path.relative_to(root).as_posix(): digest(path)
                          for path in root.rglob("*") if path.is_file()}
    actual_files = {path: value for path, value in city["files"].items() if path.startswith(prefix+"/")}
    if (metadata != expected_metadata or actual_files != expected_files or
            city.get(roofs.FIELD) != expected.get(roofs.FIELD) or
            city.get("visual_layers", []) != expected.get("visual_layers", [])):
        raise ValueError("New-area roof rows, scenes, descriptors, budgets or assessment proof changed.")
    return baseline

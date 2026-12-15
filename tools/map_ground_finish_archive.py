"""Retain the evidence of a historical ground-finish pass that changed nothing."""
from collections import Counter
from pathlib import PurePosixPath
import re

from tools.map_rendering_preservation import hashed_asset, owns_ground_finish_report
from tools.reconstruct import ROOT, read_json
from tools.scenery_materials import coverage_path, validate_report
from tools.surface_policy import signature

FIELD = "ground_finish"
CAPABILITY = "historical_noop_ground_finish_v1"
LEGACY_COVERAGE = re.compile(r"scenery_finish/[0-9a-f]{16}/coverage\.json")


def unchanged(source, archived, manifest_sha):
    return archived == dict(source, source_manifest_sha256=manifest_sha, scene_paths_rebased=True,
                            counts=dict(Counter(row["status"] for row in archived["coverage"])))


def historical_targets(coverage, city):
    """Validate archived selectors against their own scene set, not today's scene paths."""
    files = city["files"]
    scenes = {"base": set(), "override": set(), "layer": set()}
    identities = {}
    for row in coverage["coverage"]:
        scope, scene, mesh, surface = (row[key] for key in ("scope", "scene", "mesh", "surface"))
        key = (scope, scene, mesh, surface)
        if (scope not in scenes or scene not in files or
                PurePosixPath(scene).suffix not in (".gltf", ".glb") or
                not isinstance(mesh, str) or not mesh or type(surface) is not int or not 0 <= surface <= 255 or
                not isinstance(row["status"], str) or not isinstance(row["material_name"], str) or key in identities):
            raise ValueError("Ground finish has missing, duplicate or invalid historical coverage targets.")
        scenes[scope].add(scene)
        identities[key] = row["material_name"]
    if len(scenes["base"]) != 1:
        raise ValueError("Historical ground finish needs one covered base scene.")
    validate_report(coverage, dict(scene=next(iter(scenes["base"])),
                                  visual_overrides=[dict(scene=scene) for scene in scenes["override"]],
                                  visual_layers=[dict(scene=scene) for scene in scenes["layer"]],
                                  rendering_repairs=city.get("rendering_repairs", {})))
    for row in coverage["assignments"]:
        key = tuple(row[field] for field in ("scope", "scene", "mesh", "surface"))
        if identities.get(key) != row["material_name"] or signature(row["selection"]) != row["definition_sha256"]:
            raise ValueError("Ground finish assignment lost its historical coverage or material signature.")
    return {scene: files[scene] for scene in sorted(set.union(*scenes.values()))}


def inventory(parent, city):
    if owns_ground_finish_report(city):
        return None  # The separate paving preservation contract owns this report.
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Historical ground finish requires its review-limited capability.")

    def document(path):
        doc = read_json(hashed_asset(parent, city, path, limits["maximum_json_bytes"]))
        if not isinstance(doc, dict):
            raise ValueError("Historical ground finish evidence must be an object.")
        return doc

    path = city[FIELD]
    if not isinstance(path, str):
        raise ValueError("Historical ground finish requires a report path.")
    report = document(path)
    manifest_sha = report.get("source_manifest_sha256")
    if (not isinstance(manifest_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", manifest_sha) or
            path != f"ground_finish/{manifest_sha[:16]}/report.json" or
            type(report.get("schema_version")) is not int or report["schema_version"] != 1 or
            report.get("kind") != "INFERRED_GROUND_FINISH_V1" or report.get("changed_surfaces") != [] or
            "paving" not in report or report["paving"] is not None or "paving_inputs" in report or
            any(report.get(key) is not True for key in ("terrain_preserved", "source_files_preserved")) or
            any(report.get(key) is not False for key in ("collision_changed", "network_used", "imagery_used"))):
        raise ValueError("Historical ground finish must be a no-op with no paving or material changes.")
    folder = PurePosixPath(path).parent.as_posix()
    archived_path = folder+"/coverage.json"
    if {name for name in city["files"] if name.startswith(folder+"/")} != {path, archived_path}:
        raise ValueError("Historical no-op ground finish needs exactly its report and coverage output.")
    archived = document(archived_path)
    if (not isinstance(archived.get("coverage"), list) or
            any(archived.get(key) is not False for key in ("geometry_changed", "collision_changed", "network_used", "imagery_used"))):
        raise ValueError("Ground finish archive claims geometry, collision or external input changes.")
    if "source_coverage" in report:
        pin = report["source_coverage"]
        source_path = pin["path"]
        if (source_path in (path, archived_path) or city["files"].get(source_path) != pin["sha256"] or
                not unchanged(document(source_path), archived, manifest_sha)):
            raise ValueError("Pinned ground finish input coverage does not prove an unchanged pass.")
    else:
        # Legacy reports do not name their input. Only accept an independently
        # content-addressed standalone audit with identical substantive data.
        candidates = sorted(name for name in city["files"] if LEGACY_COVERAGE.fullmatch(name))
        if len(candidates) > limits["maximum_legacy_coverage_reports"]:
            raise ValueError("Legacy ground finish audit search exceeds its budget; pin the input coverage.")
        matches = []
        for candidate in candidates:
            source = document(candidate)
            if coverage_path(source) == candidate and unchanged(source, archived, manifest_sha):
                matches.append(candidate)
        if len(matches) != 1:
            raise ValueError("Legacy ground finish needs a unique unchanged, content-addressed input coverage audit.")
        source_path = matches[0]
    return dict(capability=CAPABILITY, report=path, coverage=archived_path, source_coverage=source_path,
                evidence={name: city["files"][name] for name in (path, archived_path, source_path)},
                scenes=historical_targets(archived, city), assignments=len(archived["assignments"]),
                coverage_rows=len(archived["coverage"]), historical_verification_reused=False)

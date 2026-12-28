"""Verify the original bridge publication and its predecessor without a live selection."""
import copy
from pathlib import Path
import re

from tools import city_coverage, city_iterate, map_bridge_finish_preservation as coping
from tools import map_iteration_preservation as state
from tools.map_generator import signature
from tools.map_native_resources import MAX_RESOURCE_BYTES
from tools.map_rendering_preservation import hashed_asset
from tools.reconstruct import matches_written_json, read_json
from tools.sidewalk_publication_iteration import uri_path


def predecessor(path, build, report, proof):
    """Undo only the scoped additions, checking both original manifest hashes."""
    source = report["source_city_sha256"]
    folder = "bridge_finish/"+source[:16]
    scenes = [row["scene"] for row in proof["bindings"]]
    if (build.get("redistribution_approved") is not False or
            build.get("iteration") != "iteration/"+source[:16]+"/report.json" or
            build.get("bridge_finish") != folder+"/report.json" or
            build.get("scenery_finish") != folder+"/scenery_finish.json" or
            build.get("detail_coverage") != folder+"/coverage/report.json" or
            [layer["scene"] for layer in build["visual_layers"][-len(scenes):]] != scenes):
        raise ValueError("Bridge publication lost its original reports, file ownership or ordered layers.")
    audit = state.document(path, build, build["scenery_finish"])
    prior = copy.deepcopy(build)
    for name in (build["iteration"], build["scenery_finish"], build["detail_coverage"], folder+"/coverage/map.svg"):
        del prior["files"][name]
    if state.HEIGHT in build:
        height = state.document(path, build, build[state.HEIGHT])
        key = height["source_manifest_sha256"][:16]
        prior.update(iteration=f"iteration/{key}/report.json", detail_coverage=f"coverage/tree_{key}/report.json",
                     scenery_finish=state.HEIGHT+"/coverage.json")
        inherited = state.document(path, prior, prior["scenery_finish"])["assignments"]
    else:
        generator = state.document(path, prior, "generator.json")
        validation = state.document(path, prior, "generator_validation.json")
        recipe = generator["recipe"]
        if (generator.get("kind") != "MAP_GENERATOR_BUILD" or not isinstance(recipe, dict) or
                recipe.get("quality") != "blockout" or recipe.get("id") != prior["id"] or
                validation.get("kind") != "MAP_GENERATOR_VALIDATION" or validation.get("quality") != "blockout" or
                validation.get("python_validation") != "passed" or validation.get("native_validation") != "not_run" or
                validation.get("visual_review") != "pending" or validation.get("review_required") is not True or
                "expansion" in prior or "pipeline" in prior or any(k.startswith("iteration/") for k in prior["files"])):
            raise ValueError("Bridge publication requires an initial generator export or a street-height build.")
        del prior["iteration"], prior["scenery_finish"]
        prior["detail_coverage"] = "coverage/report.json"
        inherited = []
    if (not matches_written_json(prior, audit["source_manifest_sha256"]) or
            signature([row for row in audit["assignments"] if row["scene"] not in scenes]) != signature(inherited)):
        raise ValueError("Bridge publication changed the pre-audit manifest or inherited materials.")
    del prior["bridge_finish"]
    del prior["visual_layers"][-len(scenes):]
    if not prior["visual_layers"]:
        del prior["visual_layers"]
    if state.HEIGHT not in prior and (prior.get("visual_overrides") or "visual_layers" in prior):
        raise ValueError("Initial generator blockout already contains visual replacements or layers.")
    for name in (build["bridge_finish"], folder+"/ATTRIBUTION.md", *scenes):
        del prior["files"][name]
    if (any(name.startswith(folder+"/") for name in prior["files"]) or
            not matches_written_json(prior, source)):
        raise ValueError("Bridge publication cannot reproduce its exact source manifest.")
    return prior


def history(path, build, build_hash, relative, report):
    source = report.get("source_city_sha256")
    if (not isinstance(source, str) or not re.fullmatch("[a-f0-9]{64}", source) or
            relative != build["iteration"] or not report["framework_files"] or
            uri_path(report["source_selection"], Path(path).resolve().parent).name != "city.json" or
            state.document(path, build, build["bridge_finish"])["source_city_sha256"] != source):
        raise ValueError("Bridge publication has no matching scoped source identity.")
    data = read_json(hashed_asset(path, build, build["map"], MAX_RESOURCE_BYTES))
    proof = coping.inventory(path, build, data)
    prior = predecessor(path, build, report, proof)
    result = dict(build_manifest_sha256=build_hash, source_manifest_sha256=source,
                  bridge_finish_sha256=signature(proof), retained=proof["retained"],
                  applied=0, unsupported=0, deferred=0, historical_verification_reused=False, review_required=True)
    old_files = {}
    if state.HEIGHT in prior:
        result["street_height"] = state.height_history(path, prior, source, prior["iteration"])
        old_files = state.document(path, prior, prior["iteration"])["framework_files"]
    records, _ = city_coverage.inventory(path, prior, data)
    expected = city_iterate.plan_from_inventory(data, records, source, prior["files"][prior["map"]],
                                               report["framework_sha256"], report["framework_files"], old_files)
    expected.update(kind="CITY_ITERATION_BUILD", candidate_created=True, build_review_required=True,
                    verification="pending", visual_review="pending", selection_changed_during_build=False,
                    source_selection=report["source_selection"], enabled=report["enabled"])
    if (signature(expected) != signature(report) or
            state.document(path, prior, prior["detail_coverage"])["counts"] != expected["coverage"]):
        raise ValueError("Bridge publication changed its source map, review plan or historical framework delta.")
    records, sources = city_coverage.inventory(path, build, data)
    coverage = city_coverage.spatial_report(data, records)
    coverage.update(source_map_sha256=report["source_map_sha256"], report_sources=sources,
                    collision_changed=False, network_used=False)
    svg = build["detail_coverage"].removesuffix("report.json")+"map.svg"
    if (signature(state.document(path, build, build["detail_coverage"])) != signature(coverage) or
            hashed_asset(path, build, svg, state.policy()["maximum_json_bytes"]).read_text(encoding="utf-8") !=
            city_coverage.svg(coverage)):
        raise ValueError("Bridge publication lost the spatial coverage of its complete batch.")
    return result

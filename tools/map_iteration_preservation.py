"""Historical selected-publication metadata through explicit reviewed expansion."""
from collections import Counter
import copy
import hashlib
from pathlib import Path
import re
import shutil

from tools.city_package import asset_path, digest
from tools.map_expansion import PREFIX_FIELDS, check_map_prefix
from tools.map_generator import atomic_json, signature
from tools.reconstruct import ROOT, matches_written_json, read_json
from tools.terrain_elevation import state_record

CAPABILITY = "iteration_state_expansion_v1"
KIND = "CITY_ITERATION_STATE"
STATUS = "unassessed_review_required"
HEIGHT = "natural_street_height"
ANATOMY = "natural_tree_anatomy"
TREE_REPORTS = {"occupancy": "occupancy.json", "scenery": "scenery.json",
                "natural_planting": "planting.json", "scenery_finish": "coverage.json"}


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
    if digest(target) != city["files"][relative]:
        raise ValueError("Iteration history report bytes changed: "+relative)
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


def scoped_mode(report, modes=("publish_expansion_sidewalks", "building_passages", "street_height", "bridge_finish")):
    enabled = report.get("enabled")
    if isinstance(enabled, dict) and report.get("selection_changed_during_build") is False:
        for mode in modes:
            if enabled.get(mode) is True and all(
                    value is False or (key == "lane_markings" and value is None)
                    for key, value in enabled.items() if key != mode):
                return mode
    raise ValueError("Unsupported parent finish/runtime iteration mode; review the original scoped build.")


def passage_history(path, city, relative, report):
    from tools.sidewalk_publication_iteration import uri_path

    retrofit_path = city.get("building_passages")
    retrofit = document(path, city, retrofit_path)
    source_hash = report.get("source_city_sha256")
    if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise ValueError("Historical passage iteration lost its original source hash.")
    prefix = "building_passages/"+source_hash[:16]
    archive = retrofit.get("source_city", prefix+"/source_city.json")
    if (retrofit_path != prefix+"/report.json" or relative != "iteration/"+source_hash[:16]+"/report.json" or
            retrofit.get("kind") != "BUILDING_PASSAGE_RETROFIT" or retrofit.get("source_city_sha256") != source_hash or
            archive != prefix+"/source_city.json" or city["files"].get(archive) != source_hash):
        raise ValueError("Historical passage iteration does not match its archived retrofit source.")
    prior = document(path, city, archive)
    old_map = prior.get("map")
    old_files = prior.get("files")
    map_hash = report.get("source_map_sha256")
    if (not isinstance(old_map, str) or not isinstance(old_files, dict) or not isinstance(map_hash, str) or
            old_files.get(old_map) != map_hash or city["files"].get(old_map) != map_hash):
        raise ValueError("Historical passage iteration source map frame changed.")
    uri_path(report.get("source_selection"), Path(path).resolve().parent)
    # The iteration records its input. Expansion inherits the completed retrofit.
    return prefix+"/map.json"


def sidewalk_history(path, city, relative, report):
    """A sidewalk publication retains the map and archives its expanded source."""
    from tools.sidewalk_publication_iteration import check_record

    source = report.get("source_city_sha256")
    if not isinstance(source, str) or not re.fullmatch("[0-9a-f]{64}", source):
        raise ValueError("Historical sidewalk publication lost its source hash.")
    prefix = "sidewalk_expansions/"+source[:16]
    archive, surface = prefix+"/source_city.json", prefix+"/report.json"
    baseline = document(path, city, archive)
    publication = document(path, city, surface).get("expansion_publication")
    files, prior = baseline.get("files"), baseline.get("terrain_sidewalks")
    plan = prefix+"/plan.json"
    if (city["files"][archive] != source or not isinstance(files, dict) or
            not files.items() <= city["files"].items() or not city.get("terrain_sidewalks") or
            not isinstance(baseline.get("map"), str) or baseline["map"] not in files or
            not isinstance(prior, str) or prior not in files or plan not in city["files"] or
            not isinstance(publication, dict) or publication.get("source_city") != archive or
            publication.get("source_city_sha256") != source or
            publication.get("source_report") != prior or publication.get("source_report_sha256") != files[prior] or
            publication.get("plan") != plan or publication.get("plan_sha256") != city["files"][plan]):
        raise ValueError("Historical sidewalk publication lost its archived source or map.")
    if relative == city["iteration"] and (city["terrain_sidewalks"] != surface or city["map"] != baseline["map"]):
        raise ValueError("Sidewalk publication changed the active report or map.")
    check_record(path, relative, report, baseline, publication)
    return baseline


def tree_build(path, city, folder):
    """Resolve the scoped iteration and coverage via the producer's exact input hash."""
    from tools.sidewalk_publication_iteration import uri_path

    source = document(path, city, city[folder]).get("source_manifest_sha256")
    if not isinstance(source, str) or not re.fullmatch("[a-f0-9]{64}", source):
        raise ValueError("Missing historical tree build source hash.")
    relative = f"iteration/{source[:16]}/report.json"
    coverage = f"coverage/tree_{source[:16]}/report.json"
    report = document(path, city, relative)
    mode = folder.removeprefix("natural_")
    scoped_mode(report, (mode,))
    if (report.get("kind") != "CITY_ITERATION_BUILD" or
            not framework(report) or report.get("source_city_sha256") != source or
            report.get("source_map_sha256") != city["files"][city["map"]] or
            report.get("candidate_created", True) is not True or report.get("network_used") is not False or
            report.get("verification") != "pending" or report.get("visual_review") != "pending" or
            type(report.get("build_review_required")) is not bool or
            uri_path(report.get("source_selection"), Path(path).resolve().parent).name != "city.json"):
        raise ValueError("Historical tree iteration lost its original source, map or review status.")
    return relative, coverage, report


def height_coverage(path, city, previous, current, report):
    """The vertical cap changed report owners, leaving all tracked footprints in place."""
    before = document(path, city, previous)
    aliases = {ANATOMY+"/"+name: HEIGHT+"/"+name for name in ("occupancy.json", "planting.json")}
    sources = before.get("report_sources")
    if (before.get("kind") != "CITY_SPATIAL_DETAIL_COVERAGE" or
            before.get("source_map_sha256") != report["source_map_sha256"] or
            before.get("counts") != report.get("coverage") or before.get("collision_changed") is not False or
            before.get("network_used") is not False or not isinstance(sources, dict) or
            not aliases.keys() <= sources.keys() or not sources.items() <= city["files"].items()):
        raise ValueError("Street-height coverage lost its anatomy source records.")
    for old, new in aliases.items():
        del sources[old]
        sources[new] = city["files"][new]
    for row in before["features"]:
        if row.get("source_report") in aliases:
            row["source_report"] = aliases[row["source_report"]]
    old_svg, new_svg = [name.removesuffix("report.json")+"map.svg" for name in (previous, current)]
    if (document(path, city, current) != before or old_svg not in city["files"] or
            city["files"][old_svg] != city["files"].get(new_svg)):
        raise ValueError("Street-height iteration changed spatial coverage beyond the two report aliases.")
    return new_svg


def publication_manifest(path, city, seen):
    """Keep the original field order for publications with byte-verified predecessors."""
    from tools import map_natural_preservation as natural

    # Expansion sorts JSON keys and rebases active paths. Only the first
    # expansion needs to retain the exact unsorted build manifest.
    if seen:
        archive = seen[-1].removesuffix("report.json")+"source_city.json"
        build = document(path, city, archive)
        build_hash = city["files"][archive]
        if (not isinstance(build.get("files"), dict) or not build["files"].items() <= city["files"].items() or
                build.get("id") != city["id"] or build.get("visual_overrides") != city.get("visual_overrides") or
                build["visual_layers"] != city["visual_layers"][:len(build["visual_layers"])] or
                any(build.get(k) != city.get(k) for k in natural.FIELDS | natural.OWNERS | {"bridge_finish"})):
            raise ValueError("Iteration archive lost inherited assets, descriptors or report owners.")
    else:
        if Path(path).stat().st_size > policy()["maximum_json_bytes"]:
            raise ValueError("Publication manifest exceeds the iteration byte budget.")
        build, build_hash = read_json(path), digest(path)
        if build != city:
            raise ValueError("Iteration requires its exact bounded build manifest.")
    return build, build_hash


def height_history(path, build, build_hash, relative):
    """Prove a height-only publication using the package itself, never a live selection."""
    from tools import map_natural_preservation as natural
    from tools.city_iterate import reviewed_tree_layer_migration
    from tools.map_rendering_preservation import hashed_asset
    from tools.map_riverfront_preservation import historical_successor
    from tools.map_vegetation_preservation import revisions

    if (not (natural.FIELDS | natural.OWNERS) <= build.keys() or
            any(build.get(k) != HEIGHT+"/"+name for k, name in TREE_REPORTS.items())):
        raise ValueError("Street-height iteration requires the complete natural revision and finish owners.")
    old_run, old_coverage, previous = tree_build(path, build, ANATOMY)
    run, coverage, report = tree_build(path, build, HEIGHT)
    left, right = previous["framework_files"], report["framework_files"]
    changed = sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
    historical = {"coverage", "policy", "review_queue", "imagery_query_plan", "imagery_query_review"}
    if (run != relative or build.get("iteration") != run or build.get("detail_coverage") != coverage or
            not isinstance(previous.get("review_queue"), list) or
            any(previous.get(k) != report.get(k) for k in historical) or
            report.get("initial_framework_inventory") is not False or report.get("changed_framework_files") != changed):
        raise ValueError("Street-height iteration changed the historical review, framework delta or publication paths.")
    svg = height_coverage(path, build, old_coverage, coverage, report)

    limit = policy()["maximum_json_bytes"]
    chain = revisions(build, lambda name: hashed_asset(path, build, name, limit))
    height = chain["reports"][12]
    affected = height["profile"]["affected_ids"]
    earlier = chain["anatomy"]
    trees = natural.keyed(earlier["trees"])
    mapping = height["scenes"]
    sources = {key: earlier["scenes"][trees[key]["source_scene"]] for key in affected}
    if (not sources or not isinstance(mapping, dict) or set(mapping) != set(sources.values()) or
            len(mapping) != len(affected) or len(set(mapping.values())) != len(affected) or
            any(historical_successor(scene, HEIGHT, height, "NATURAL_STREET_HEIGHT_CAP", 12)
                not in build["files"] for scene in sources.values())):
        raise ValueError("Street-height iteration must account for every affected street scene exactly once.")
    inverse = {new: old for old, new in mapping.items()}
    layers = Counter(row["scene"] for row in build["visual_layers"])
    if any(layers[new] != 1 or layers[old] for new, old in inverse.items()):
        raise ValueError("Missing, duplicated or superseded street-height layer.")

    # Reverse only the known publication delta. Keep insertion order,
    # every other asset hash and every original scene descriptor field.
    additions = {run, coverage, svg, build[HEIGHT], HEIGHT+"/inherited_finish.json", *inverse,
                 *(build[key] for key in TREE_REPORTS)}
    if not additions <= build["files"].keys():
        raise ValueError("Incomplete street-height publication evidence.")
    prior = copy.deepcopy(build)
    del prior[HEIGHT]
    prior.update(iteration=old_run, detail_coverage=old_coverage)
    for key, name in TREE_REPORTS.items():
        prior[key] = ANATOMY+"/"+name
    for layer in prior["visual_layers"]:
        layer["scene"] = inverse.get(layer["scene"], layer["scene"])
    for name in additions:
        del prior["files"][name]
    source = report["source_city_sha256"]
    if not matches_written_json(prior, source) or not reviewed_tree_layer_migration(path, build, prior, report):
        raise ValueError("Street-height iteration cannot reproduce its exact anatomy manifest and layer migration.")
    return dict(build_manifest_sha256=build_hash, anatomy_manifest_sha256=source,
                anatomy_iteration=old_run, height_report_sha256=build["files"][build[HEIGHT]],
                scene_bindings={key: dict(previous=scene, scene=mapping[scene], sha256=build["files"][mapping[scene]])
                                for key, scene in sorted(sources.items())},
                applied=0, retained=len(sources), unsupported=0, deferred=0,
                historical_verification_reused=False, review_required=True)


def archived_map(path, city, relative, active):
    """Check each archived frame against the active map, one decoded archive at a time."""
    from tools.map_constrained_preservation import FIELDS
    from tools.map_native_resources import MAX_RESOURCE_BYTES
    from tools.map_rendering_preservation import hashed_asset

    archived = read_json(hashed_asset(path, city, relative, MAX_RESOURCE_BYTES))
    check_map_prefix(archived, active)
    if any(archived.get(key) != active.get(key) for key in (*FIELDS, "building_passages", "spawn", "spawn_yaw",
                                                           "georeference", "config")):
        raise ValueError("Publication changed inherited structures, water or map frame.")
    return archived


def prefix_sizes(data):
    return {key: len(data.get(key, [])) for key in PREFIX_FIELDS}


def check_captured_parent(path, city, prefix, expansion):
    """The acquisition captured the parent map before either assembly report was written."""
    source = prefix+"/sources/"
    cache = document(path, city, source+"expansion_cache.json")
    plan = document(path, city, source+"parent-preflight.json")
    parent = plan.get("parent")
    if (cache.get("kind") != "MAP_GENERATOR_EXPANSION_CACHE" or
            plan.get("kind") != "MAP_GENERATOR_EXPANSION_PLAN" or not isinstance(parent, dict) or
            not isinstance(cache.get("files"), dict) or
            cache["files"].get("parent-preflight.json") != city["files"][source+"parent-preflight.json"] or
            parent.get("map_sha256") != expansion["inherited_map_sha256"] or
            any(not parent.get(key) or parent[key] != record.get("parent_"+key)
                for key in ("manifest_sha256", "files_sha256") for record in (cache, expansion))):
        raise ValueError("Publication parent map or inventory differs from the archived acquisition.")


def publication_link(path, city, relative, report, publication, active, boundary, *, latest):
    """Bind each state to the assembly that captured the preceding iteration."""
    from tools.map_expansion_build import expansion_key
    from tools.map_native_resources import MAX_RESOURCE_BYTES
    from tools.map_rendering_preservation import hashed_asset

    prefix = relative.removesuffix("/iteration_state/report.json")
    if not re.fullmatch("expansions/[a-f0-9]{16}", prefix) or relative != prefix+"/iteration_state/report.json":
        raise ValueError("Invalid publication expansion state path.")
    expansion = document(path, city, prefix+"/report.json")
    inherited = report["inherited_iteration"]
    prior = document(path, city, inherited["report"])
    previous_hash, previous = boundary
    proof = publication.get("bridge_finish") or publication.get("street_height")
    parent = expansion.get("parent_manifest_sha256")
    key = expansion_key(parent, expansion.get("source_cache_sha256"), expansion.get("framework_sha256"))
    reviewed = expansion.get("reviewed_preservation")
    contracts = reviewed.get("finish_contracts") if isinstance(reviewed, dict) else None
    if (expansion.get("kind") != "MAP_GENERATOR_BLOCKOUT_EXPANSION" or
            expansion.get("source_cache_sha256") != city["files"].get(prefix+"/sources/expansion_cache.json") or
            expansion.get("visual_review") != "pending" or expansion.get("native_validation") != "not_run" or
            expansion.get("selection_changed") is not False or expansion.get("review_required") is not True or
            expansion.get("inherited_collision_prefixes_preserved") is not True or
            expansion.get("inherited_assets_preserved") is not True or
            prefix != "expansions/"+key or (relative == city["iteration"] and
            (city.get("expansion") != prefix+"/report.json" or city["map"] != prefix+"/map.json")) or
            not isinstance(contracts, dict) or signature(contracts.get("iteration")) != signature(inherited) or
            ("bridge_finish" in publication and signature(contracts.get("bridge_finish")) != proof["bridge_finish_sha256"]) or
            expansion.get("inherited_map_sha256") != previous_hash or
            (proof and prior["kind"] == "CITY_ITERATION_BUILD" and parent != proof["build_manifest_sha256"])):
        raise ValueError("Publication lost its expansion parent, map or assembly evidence.")
    check_captured_parent(path, city, prefix, expansion)
    frame = dict(map=prefix+"/map.json", files=city["files"])
    data = active if latest else archived_map(path, city, frame["map"], active)
    # All frames are prefixes of the same active arrays. Use their actual
    # lengths, even when both inventory reports and the claimed counts agree.
    sizes = prefix_sizes(data)
    if any(sizes[key] < previous[key] for key in PREFIX_FIELDS):
        raise ValueError("Publication shortened an inherited map prefix.")
    counts = expansion.get("counts")
    if not isinstance(counts, dict):
        raise ValueError("Publication requires assembly counts for the inherited map prefix.")
    for rows, count in (("roads", "added_road_records"), ("buildings", "added_buildings"),
                        ("ground_collision_faces", "added_ground_faces"), ("road_collision_faces", "added_road_faces")):
        added = counts.get(count)
        if type(added) is not int or added != sizes[rows]-previous[rows]:
            raise ValueError("Publication counts differ from the inherited map prefix: "+rows)
    for rows, field in (("roads", "inherited_road_ids"), ("buildings", "inherited_building_ids")):
        ids = [row["id"] for row in data[rows]]
        if len(ids) != len(set(ids)) or inherited.get(field) != sorted(ids[:previous[rows]]):
            raise ValueError("Publication feature inventory differs from the inherited map prefix.")
    elevation = read_json(hashed_asset(path, city, data["terrain"]["source"], MAX_RESOURCE_BYTES))
    if signature(report) != signature(state_report(parent, prior, frame, data, elevation, inherited)):
        raise ValueError("Publication continuation changed the map, terrain, feature IDs or review state.")
    return city["files"][frame["map"]], sizes


def history(path, city, relative, seen=(), *, data):
    if relative in seen or len(seen) >= policy()["maximum_chain_depth"]:
        raise ValueError("Iteration history is cyclic or exceeds its depth budget.")
    report = document(path, city, relative)
    if report.get("kind") not in ("CITY_ITERATION_BUILD", KIND):
        raise ValueError("Unsupported parent finish/runtime iteration contract; explicit migration required.")
    files = framework(report)
    if report.get("kind") == "CITY_ITERATION_BUILD":
        mode = scoped_mode(report)
        publication = {}
        if mode == "building_passages":
            from tools.city_building_passages import inherited_passage_entries
            original_map = passage_history(path, city, relative, report)
            if not inherited_passage_entries(path, city, data):
                raise ValueError("Historical passage iteration does not describe the active retrofit.")
        elif mode == "publish_expansion_sidewalks":
            baseline = sidewalk_history(path, city, relative, report)
            original_map = baseline["map"]
            if baseline.get("iteration"):
                # A later publication can change the framework and sidewalk
                # layers. Follow its input with the same depth and map budgets.
                prior = baseline["iteration"]
                if document(path, baseline, prior).get("kind") != KIND:
                    raise ValueError("Sidewalk publication requires its original expanded iteration state.")
                _, _, boundary = history(path, baseline, prior, (*seen, relative), data=data)
                return files, publication, boundary
        else:
            build, build_hash = publication_manifest(path, city, seen)
            original_map = build["map"]
            if mode == "street_height":
                proof = height_history(path, build, build_hash, relative)
            else:
                from tools.map_bridge_publication import history as bridge_history
                proof = bridge_history(path, build, build_hash, relative, report)
            publication[mode] = proof
        if not seen and original_map != city["map"]:
            raise ValueError("Historical publication changed the active map.")
        original = archived_map(path, city, original_map, data) if seen else data
        return files, publication, (city["files"][original_map], prefix_sizes(original))
    if (report.get("kind") != KIND or report.get("capability") != CAPABILITY or
            report.get("enabled") != {} or report.get("verification") != "pending" or
            report.get("visual_review") != "pending" or report.get("review_required") is not True or
            report.get("new_area_status") != STATUS or report.get("historical_approvals_only") is not True):
        raise ValueError("Unsupported parent finish/runtime iteration state or inherited approval claim.")
    inherited = report.get("inherited_iteration", {})
    prior = inherited.get("report") if isinstance(inherited, dict) else None
    if (not isinstance(prior, str) or city["files"].get(prior) != inherited.get("report_sha256") or
            inherited.get("framework_files_sha256") != signature(files)):
        raise ValueError("Iteration continuation changed historical framework inventory or report binding.")
    old_files, publication, boundary = history(path, city, prior, (*seen, relative), data=data)
    recorded = {key: inherited[key] for key in ("street_height", "bridge_finish") if key in inherited}
    if old_files != files or signature(recorded) != signature(publication):
        raise ValueError("Iteration continuation changed the historical framework or publication evidence.")
    boundary = publication_link(path, city, relative, report, publication, data, boundary, latest=not seen)
    return files, publication, boundary


def inventory(path, city, data):
    relative = city["iteration"]
    files, proofs, (map_hash, _) = history(path, city, relative, data=data)
    if map_hash != city["files"][city["map"]]:
        raise ValueError("Iteration report map frame is stale; migrate it explicitly.")
    return dict(capability=CAPABILITY, report=relative, report_sha256=city["files"][relative],
                framework_files_sha256=signature(files),
                **proofs,
                inherited_building_ids=sorted(row["id"] for row in data["buildings"]),
                inherited_road_ids=sorted(row["id"] for row in data["roads"]))


def state_report(parent_hash, old, city, data, elevation, record):
    added_buildings = sorted({row["id"] for row in data["buildings"]}-set(record["inherited_building_ids"]))
    added_roads = sorted({row["id"] for row in data["roads"]}-set(record["inherited_road_ids"]))
    return dict(schema_version=1, kind=KIND, capability=CAPABILITY,
        framework_files=copy.deepcopy(old["framework_files"]), framework_sha256=old["framework_sha256"],
        source_city_sha256=parent_hash, source_map_sha256=city["files"][city["map"]], map=city["map"],
        terrain_state=state_record(elevation, data["terrain"]["support_grid"]),
        inherited_iteration=record, added_building_ids=added_buildings, added_road_ids=added_roads,
        enabled={}, verification="pending", visual_review="pending", review_required=True,
        new_area_status=STATUS, historical_approvals_only=True, network_used=False,
        policy="Historical framework metadata only. Added geography is unassessed; no native, visual, imagery or rights approval is carried forward.")


def continue_state(root, parent, original, city, data, prefix, record):
    folder = root / prefix / "iteration_state"
    folder.mkdir()
    elevation = read_json(root / data["terrain"]["source"])
    old = document(parent, original, record["report"])
    report = state_report(digest(parent), old, city, data, elevation, record)
    publication = record.get("bridge_finish") or record.get("street_height")
    if publication and old["kind"] == "CITY_ITERATION_BUILD":
        archive = prefix+"/iteration_state/source_city.json"
        shutil.copyfile(parent, root/archive)
        city["files"][archive] = digest(root/archive)
        if city["files"][archive] != publication["build_manifest_sha256"]:
            raise ValueError("Publication manifest changed while archiving the original build.")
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
    prior = document(parent, old, record["report"])
    if report != state_report(digest(parent), prior, city, after, elevation, record):
        raise ValueError("Iteration expansion changed historical inventory, lineage or new-area review state.")
    if inventory(candidate, city, after)["framework_files_sha256"] != record["framework_files_sha256"]:
        raise ValueError("Inherited framework content inventory changed during expansion.")

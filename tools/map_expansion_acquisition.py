"""Parent-aware source capture only; no expanded geometry or package selection."""
from pathlib import Path
import shutil
import tempfile

from tools import map_acquisition as acquisition, map_expansion as expansion
from tools.city_package import asset_path, digest, validate
from tools.map_generator import atomic_json, signature, tree_hashes
from tools.reconstruct import ROOT, read_json

CAPABILITY = "parent_aware_acquisition_v1"


def capability():
    value = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if (value.get("status") != "available_capture_only" or
            value.get("automatic_expansion_build") is not False or value.get("automatic_selection") is not False):
        raise ValueError("Parent acquisition capability must declare capture-only support.")
    return value


def initialize(parent_path, bbox, job):
    """Called under the job's single-writer lock, before any network request."""
    parent_path, job = Path(parent_path).resolve(), Path(job).resolve()
    if job.is_relative_to(parent_path.parent) or parent_path.is_relative_to(job):
        raise ValueError("Expansion jobs must stay separate from the immutable parent package.")
    limits = capability()
    report = expansion.plan(parent_path, bbox)
    # Layer migration blocks a rebuild, not safe source acquisition for review.
    blocked = [row for row in report["blockers"] if row["code"] != "reviewed_layer_migration_required"]
    if blocked:
        raise ValueError("Parent acquisition blocked: " + ", ".join(sorted({row["code"] for row in blocked})))
    if report["parent"]["terrain"]["provider"] not in limits["providers"]:
        raise ValueError("Parent terrain provider has no registered inherited acquisition adapter.")
    city = validate(parent_path)
    _, source_manifest = expansion.source_paths(city)
    source = read_json(asset_path(parent_path, source_manifest))
    if source.get("source_type") != "openstreetmap":
        raise ValueError("OSM acquisition requires an OSM parent, not synthetic geographic coordinates.")
    size = parent_path.stat().st_size + sum(asset_path(parent_path, key).stat().st_size for key in city["files"])
    if len(city["files"]) + 1 > limits["maximum_parent_files"] or size > limits["maximum_parent_bytes"]:
        raise ValueError("Parent snapshot exceeds the configured file/byte budget.")

    frozen = job / "parent/city.json"
    frozen.parent.mkdir()
    # Exact manifest bytes matter: a copy helper that rewrites JSON changes identity.
    for relative in ("city.json", *city["files"]):
        target = frozen.parent / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(parent_path if relative == "city.json" else asset_path(parent_path, relative), target)
    validate(frozen)
    if expansion.plan(frozen, bbox) != report:
        raise ValueError("Parent changed during snapshot; start a new job from the intended revision.")
    validate(parent_path)
    if digest(parent_path) != report["parent"]["manifest_sha256"]:
        raise ValueError("Parent changed during snapshot.")
    atomic_json(job / "parent-preflight.json", report)
    acquisition.initialize(job, bbox, city["id"], city["name"], parent=frozen)
    state = dict(schema_version=1, kind="MAP_GENERATOR_EXPANSION_ACQUISITION", capability=CAPABILITY,
                 status="awaiting_download", bbox=list(bbox),
                 parent=dict(manifest="parent/city.json", sha256=digest(frozen),
                             files_sha256=signature(city["files"])),
                 original_parent_root=parent_path.parent.as_posix(),
                 preflight_sha256=digest(job / "parent-preflight.json"),
                 acquisition_request_sha256=read_json(job / "acquisition.json")["request_sha256"],
                 review=None, automatic_expansion_build=False, selection_changed=False)
    atomic_json(job / "expansion.json", state)
    return state


def load(job):
    job = Path(job)
    state = read_json(job / "expansion.json")
    capability()
    if state.get("schema_version") != 1 or state.get("kind") != "MAP_GENERATOR_EXPANSION_ACQUISITION":
        raise ValueError("Unsupported expansion acquisition journal.")
    capture = acquisition.load(job)
    if (capture.get("parent") != state["parent"] or capture["bbox"] != state["bbox"] or
            capture["request_sha256"] != state["acquisition_request_sha256"] or
            digest(job / "parent-preflight.json") != state["preflight_sha256"]):
        raise ValueError("Frozen expansion acquisition inputs changed.")
    frozen = asset_path(job / "expansion.json", state["parent"]["manifest"])
    expansion.check(read_json(job / "parent-preflight.json"), frozen)
    return state, capture


def resume(job, allow_download=False):
    """Called under the generator lock; retains completed acquisition checkpoints."""
    job = Path(job)
    state, _ = load(job)
    try:
        ready = acquisition.prepare(job, allow_download).parent
        # Catch changed parent/config dependencies even if they changed during capture.
        state, _ = load(job)
        if state["review"] is not None:
            if digest(asset_path(job / "expansion.json", state["review"]["path"])) != state["review"]["sha256"]:
                raise ValueError("Expansion review artifact changed.")
        else:
            frozen = asset_path(job / "expansion.json", state["parent"]["manifest"])
            report = expansion.plan(frozen, state["bbox"], ready / "layout.geojson", ready / "manifest.json")
            atomic_json(job / "expansion-review.json", report)
            state["review"] = dict(path="expansion-review.json", sha256=digest(job / "expansion-review.json"))
        state["status"] = "captured_with_review"
        state.pop("error", None)
        atomic_json(job / "expansion.json", state)
        return state
    except (Exception, KeyboardInterrupt) as error:
        capture = read_json(job / "acquisition.json")
        state["status"] = ("interrupted" if isinstance(error, KeyboardInterrupt) else
                           "awaiting_download" if capture["status"] == "awaiting_download" else "failed")
        state["error"] = type(error).__name__
        atomic_json(job / "expansion.json", state)
        raise


def destination(output, job, original):
    output, job, original = map(lambda value: Path(value).resolve(), (output, job, original))
    if (output.exists() or output.is_relative_to(job) or job.is_relative_to(output) or
            output.is_relative_to(original) or original.is_relative_to(output)):
        raise ValueError("Expansion cache output must be new and separate from the job and original parent.")
    return output


def export(job, output):
    """Publish a portable cache, not a city package; never include private job paths."""
    job = Path(job).resolve()
    state, capture = load(job)
    output = destination(output, job, state["original_parent_root"])
    if state["status"] != "captured_with_review" or state["review"] is None:
        raise ValueError("Expansion capture/review is not complete.")
    ready = acquisition.checkpoint(job, capture["stages"]["source"])
    review_path = asset_path(job / "expansion.json", state["review"]["path"])
    if digest(review_path) != state["review"]["sha256"]:
        raise ValueError("Expansion review artifact changed.")
    review = read_json(review_path)
    frozen = asset_path(job / "expansion.json", state["parent"]["manifest"])
    expansion.check(review, frozen, ready / "layout.geojson", ready / "manifest.json")
    manifest = read_json(ready / "manifest.json")
    ep = asset_path(ready / "manifest.json", manifest["elevation"])
    elevation = read_json(ep)
    files = {"layout.geojson", "manifest.json", "overpass.json", manifest["elevation"],
             manifest["terrain_state"], "elevation/ATTRIBUTION.md"}
    files.update((Path(manifest["elevation"]).parent / tile["path"]).as_posix()
                 for tile in elevation["provenance"].get("source_tiles", []))
    if sum(asset_path(ready / "manifest.json", key).stat().st_size for key in files) > capability()["maximum_cache_bytes"]:
        raise ValueError("Expansion source cache exceeds its configured byte budget.")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".expansion-cache-", dir=output.parent))
    try:
        for relative in sorted(files):
            target = temporary / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_path(ready / "manifest.json", relative), target)
        shutil.copyfile(review_path, temporary / "preflight.json")
        shutil.copyfile(job / "parent-preflight.json", temporary / "parent-preflight.json")
        attribution = (manifest["attribution"] + "\n" + manifest["license"] + "\n" +
                       manifest.get("license_url", "") + "\n\n" +
                       elevation["provenance"]["attribution"] + "\n" +
                       elevation["provenance"].get("license_url", "") +
                       "\n\nSource cache only; no asset redistribution approval is implied.\n")
        (temporary / "ATTRIBUTION.md").write_text(attribution, encoding="utf-8")
        atomic_json(temporary / "expansion_cache.json", dict(
            schema_version=1, kind="MAP_GENERATOR_EXPANSION_CACHE", capability=CAPABILITY,
            parent_manifest_sha256=state["parent"]["sha256"], parent_files_sha256=state["parent"]["files_sha256"],
            bbox=state["bbox"], origin_lon_lat=capture["origin_lon_lat"],
            network_used=True, review_required=True, preflight_status=review["status"],
            automatic_expansion_build=False, selection_changed=False,
            files=tree_hashes(temporary),
            limitation="Source capture only. No expanded geometry/package or native approval."))
        if sum(path.stat().st_size for path in temporary.rglob("*") if path.is_file()) > capability()["maximum_cache_bytes"]:
            raise ValueError("Expansion cache/report content exceeds its configured byte budget.")
        validate_cache(temporary / "expansion_cache.json")
        if output.exists():
            raise ValueError("Expansion cache destination appeared during export.")
        temporary.rename(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # Only this invocation's private staging folder.
    return output / "expansion_cache.json"


def validate_cache(path):
    """Integrity and lineage checks, not geographic or native approval."""
    path = Path(path).resolve()
    limit = capability()["maximum_cache_bytes"]
    if path.stat().st_size > limit:
        raise ValueError("Expansion cache exceeds its configured byte budget.")
    data = read_json(path)
    if (path.name != "expansion_cache.json" or data.get("schema_version") != 1 or
            data.get("kind") != "MAP_GENERATOR_EXPANSION_CACHE" or
            data.get("automatic_expansion_build") is not False or data.get("review_required") is not True or
            not isinstance(data.get("files"), dict)):
        raise ValueError("Unsupported expansion cache or approval flags.")
    required = {"layout.geojson", "manifest.json", "overpass.json", "preflight.json",
                "parent-preflight.json", "ATTRIBUTION.md"}
    if not required <= data["files"].keys():
        raise ValueError("Expansion cache is missing required source/review records.")
    if path.stat().st_size + sum(asset_path(path, key).stat().st_size for key in data["files"]) > limit:
        raise ValueError("Expansion cache exceeds its configured byte budget.")
    for relative, expected in data["files"].items():
        if digest(asset_path(path, relative)) != expected:
            raise ValueError("Expansion cache hash mismatch: " + relative)
    inventory = tree_hashes(path.parent)
    inventory.pop(path.name)
    if inventory != data["files"]:
        raise ValueError("Expansion cache inventory changed.")
    manifest = read_json(asset_path(path, "manifest.json"))
    review = read_json(asset_path(path, "preflight.json"))
    parent = read_json(asset_path(path, "parent-preflight.json"))
    if (manifest.get("elevation") != "elevation/elevation.json" or
            manifest.get("terrain_state") != "elevation/previous_support.json"):
        raise ValueError("Unsupported expansion-cache dependency layout.")
    for relative in (manifest.get("elevation"), manifest.get("terrain_state")):
        if not relative or relative not in data["files"]:
            raise ValueError("Expansion cache requires hashed elevation and previous support.")
    if (manifest.get("bbox") != data["bbox"] or manifest.get("origin_lon_lat") != data["origin_lon_lat"] or
            manifest.get("raw_sha256") != data["files"]["overpass.json"] or
            review["parent"]["manifest_sha256"] != data["parent_manifest_sha256"] or
            parent["parent"]["manifest_sha256"] != data["parent_manifest_sha256"] or
            review["parent"]["files_sha256"] != data["parent_files_sha256"] or
            review["parent"] != parent["parent"] or
            review["request"]["bbox"] != data["bbox"] or parent["request"]["bbox"] != data["bbox"] or
            review["candidate"]["input_sha256"] != data["files"]["layout.geojson"] or
            review["candidate"]["manifest_sha256"] != data["files"]["manifest.json"] or
            review["status"] != data["preflight_status"]):
        raise ValueError("Expansion cache lineage/source records disagree.")
    for relative, expected in review["candidate"]["files"].items():
        if data["files"].get(relative) != expected:
            raise ValueError("Expansion cache dependency differs from its review: " + relative)
    elevation = read_json(asset_path(path, manifest["elevation"]))
    expected = required | {manifest["elevation"], manifest["terrain_state"], "elevation/ATTRIBUTION.md"}
    expected.update((Path(manifest["elevation"]).parent / tile["path"]).as_posix()
                    for tile in elevation["provenance"].get("source_tiles", []))
    if data["files"].keys() != expected:
        raise ValueError("Unexpected expansion-cache resources; this is not a playable package.")
    return data

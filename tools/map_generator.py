"""Offline map-generator CLI: cached inputs or opt-in bbox -> portable package.

Downloads require --allow-download. Scenery is opt-in; selection is always separate.
"""
import argparse
from contextlib import contextmanager
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tempfile

from tools.city_package import asset_path, build as package_build, digest, validate
from tools.map_layout import run as layout_run
from tools.reconstruct import ROOT, read_json

STAGES = ("layout", "package", "validate")
QUALITIES = ("blockout", "scenery")
MAX_SOURCE_BYTES = 128 * 1024 * 1024


def stage_names(quality):
    if quality not in QUALITIES:
        raise ValueError("Choose blockout or scenery quality.")
    return ("layout", "package", "scenery", "validate") if quality == "scenery" else STAGES


def validate_lane_markings(quality, profile):
    if profile is None:
        return
    if quality != "scenery":
        raise ValueError("A lane marking profile requires scenery quality.")
    from tools.city_lane_markings import load_profile
    load_profile(profile)


def validate_scenery_passes(quality, value):
    if quality != "scenery":
        raise ValueError("A scenery pass limit requires scenery quality.")
    from tools.city_scenery_batch import validate_pass_limit
    validate_pass_limit(value)


def canonical(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def signature(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def atomic_json(path, value, *, compact=False):
    path = Path(path)
    # New, space-sensitive package data may omit indentation. Fingerprints,
    # journals and previously published files keep their original encoding.
    contents = ((json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode("utf-8")
                if compact else canonical(value))
    # A same-directory replacement cannot leave a half-written journal.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(contents)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def exclusive(job):
    """OS-owned lock: concurrent writers fail; process death releases ownership."""
    with (Path(job) / ".lock").open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if not stream.tell():
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Generator job is already in use.") from None
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def toolchain():
    # Conservative invalidation, including implicit config reads in existing adapters.
    files = {}
    for folder, suffix in (("tools", ".py"), ("config", ".json")):
        for path in sorted((ROOT / folder).rglob("*" + suffix)):
            files[path.relative_to(ROOT).as_posix()] = digest(path)
    return dict(python=platform.python_version(), platform=platform.system(),
                dependencies={name: version(name) for name in ("numpy", "Pillow", "shapely")},
                files=files)


def tree_hashes(folder):
    result = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.is_symlink():
            raise ValueError("Symlinks are not supported in generator artifacts.")
        if path.is_file():
            result[path.relative_to(folder).as_posix()] = digest(path)
    return result


def snapshot(request_path, job, network_used=False):
    """Freeze only declared inputs and known elevation dependencies, never a folder."""
    request_path, job = Path(request_path).resolve(), Path(job)
    request = read_json(request_path)
    required = {"schema_version", "id", "name", "input", "manifest"}
    allowed = required | {"config", "seed", "quality", "lane_markings", "scenery_passes"}
    if (not isinstance(request, dict) or not required <= request.keys() or
            request.keys() - allowed or request["schema_version"] != 1):
        raise ValueError("Unsupported generator request schema/fields.")
    if (not isinstance(request["id"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", request["id"]) or
            not isinstance(request["name"], str) or not request["name"].strip()):
        raise ValueError("Request requires a lowercase id and nonempty name.")
    quality = request.get("quality", "blockout")
    stages = stage_names(quality)
    lane_markings = request.get("lane_markings")
    validate_lane_markings(quality, lane_markings)
    if "scenery_passes" in request:
        validate_scenery_passes(quality, request["scenery_passes"])
    seed = request.get("seed", "open-corners-v1")
    if not isinstance(seed, str) or not seed:
        raise ValueError("Seed must be a nonempty string.")

    def input_path(key):
        value = request[key]
        if not isinstance(value, str) or not value:
            raise ValueError("Request requires a file path: " + key)
        path = (request_path.parent / value).resolve()
        if not path.is_file() or path.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError("Missing or oversized cached input: " + key)
        return path

    layout = input_path("input")
    manifest = input_path("manifest")
    source = read_json(manifest)
    if source.get("source_type") not in ("openstreetmap", "synthetic_map_fixture"):
        raise ValueError("Cached licensed OSM or synthetic source required.")
    if source.get("source_type") != "synthetic_map_fixture" and not source.get("elevation"):
        raise ValueError("Real-area requests require cached elevation; no silent flat fallback.")
    if source.get("terrain_state"):
        raise ValueError("Expansion is not supported by this coordinator yet; use terrain-state tools.")
    for key in ("license", "attribution", "source_url", "origin_lon_lat"):
        if not source.get(key):
            raise ValueError("Cached source manifest requires " + key)
    copies = {"inputs/layout.geojson": layout, "source/manifest.json": manifest}
    raw = manifest.parent / "overpass.json"
    if source.get("raw_sha256") and raw.is_file():
        if raw.stat().st_size > MAX_SOURCE_BYTES or digest(raw) != source["raw_sha256"]:
            raise ValueError("Cached raw OSM hash mismatch.")
        copies["source/overpass.json"] = raw
    if source.get("elevation"):
        elevation_path = asset_path(manifest, source["elevation"])
        copies["source/" + source["elevation"]] = elevation_path
        elevation = read_json(elevation_path)
        for tile in elevation["provenance"].get("source_tiles", []):
            path = asset_path(elevation_path, tile["path"])
            if digest(path) != tile["sha256"]:
                raise ValueError("Cached elevation tile hash mismatch.")
            relative = "source/" + (Path(source["elevation"]).parent / tile["path"]).as_posix()
            if relative in copies:
                raise ValueError("Conflicting cached source paths.")
            copies[relative] = path
    config = input_path("config") if "config" in request else ROOT / "config/map.json"
    copies["inputs/map_config.json"] = config
    pipeline_profile = None
    if quality == "scenery":
        from tools.city_pipeline import profile
        pipeline_profile = profile()
        pipeline_profile["seed"] = seed
        pipeline_profile["stages"]["scenery_batch"] = True
        if lane_markings is not None:
            pipeline_profile["lane_markings"] = lane_markings
        if "scenery_passes" in request:
            pipeline_profile["scenery_passes"] = request["scenery_passes"]
    profile_bytes = len(canonical(pipeline_profile)) if pipeline_profile is not None else 0
    if sum(path.stat().st_size for path in copies.values()) + profile_bytes > MAX_SOURCE_BYTES:
        raise ValueError("Cached source snapshot exceeds the 128 MiB slice limit.")
    data = read_json(layout)
    features = data.get("features", [])
    ids = [feature.get("id") for feature in features]
    if (not features or any(not isinstance(key, str) or not key for key in ids) or
            len(set(ids)) != len(ids)):
        raise ValueError("Every source feature requires a unique stable string id.")
    # Keep original bytes for provenance, but feed adapters canonical feature order.
    normalized = dict(data, features=sorted(features, key=lambda feature: feature["id"]))
    for relative, path in copies.items():
        target = job / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    atomic_json(job / "inputs/normalized.geojson", normalized)
    files = {relative: digest(job / relative) for relative in copies}
    files["inputs/normalized.geojson"] = digest(job / "inputs/normalized.geojson")
    if pipeline_profile is not None:
        relative = "inputs/city_pipeline.json"
        atomic_json(job / relative, pipeline_profile)
        files[relative] = digest(job / relative)
    recipe = dict(id=request["id"], name=request["name"], seed=seed, quality=quality)
    if lane_markings is not None:
        recipe["lane_markings"] = lane_markings
    if "scenery_passes" in request:
        recipe["scenery_passes"] = request["scenery_passes"]
    lock = dict(schema_version=1, kind="MAP_GENERATOR_SOURCE_LOCK", files=files, recipe=recipe,
                toolchain=toolchain(), network_used=network_used)
    atomic_json(job / "source-lock.json", lock)
    journal = dict(schema_version=1, kind="MAP_GENERATOR_JOB", source_lock_sha256=signature(lock),
                    status="pending", stages={name: dict(status="pending", attempts=0) for name in stages})
    atomic_json(job / "job.json", journal)


def load_job(job):
    job = Path(job)
    state = read_json(job / "job.json")
    lock = read_json(job / "source-lock.json")
    if (state.get("schema_version") != 1 or state.get("kind") != "MAP_GENERATOR_JOB" or
            lock.get("kind") != "MAP_GENERATOR_SOURCE_LOCK" or
            state.get("source_lock_sha256") != signature(lock)):
        raise ValueError("Invalid or changed generator source lock.")
    for relative, expected in lock["files"].items():
        if digest(asset_path(job / "source-lock.json", relative)) != expected:
            raise ValueError("Locked input changed: " + relative)
    if lock["toolchain"] != toolchain():
        raise ValueError("Generator toolchain changed; start a new job revision.")
    return state, lock


def stage_folder(job, state, name):
    entry = state["stages"][name]
    if entry["status"] != "succeeded":
        raise ValueError("Generator stage is not complete: " + name)
    # Validate paths and hashes before using a checkpoint.
    for relative, expected in entry["files"].items():
        if digest(asset_path(Path(job) / "job.json", relative)) != expected:
            raise ValueError("Completed stage artifact changed: " + relative)
    folder = (Path(job) / entry["folder"]).resolve()
    if not folder.is_relative_to(Path(job).resolve()) or tree_hashes(folder) != {
            Path(key).relative_to(entry["folder"]).as_posix(): value
            for key, value in entry["files"].items()}:
        raise ValueError("Completed stage inventory changed: " + name)
    return folder


def generated_candidate(job, state, lock):
    if lock["recipe"]["quality"] == "scenery":
        return stage_folder(job, state, "scenery") / "candidate/city.json"
    return stage_folder(job, state, "package") / "city.json"


def validation_report(city_path, quality="blockout"):
    from tools.bridge_approaches import check_package as approach_joins

    city = validate(city_path)
    data = read_json(asset_path(city_path, city["map"]))
    joins = approach_joins(city_path, city, data)
    if quality == "scenery":
        coverage = ["Eligible detail passes only; see the pipeline report for applied and deferred work.",
                    "Inferred scenery is not surveyed reconstruction; no imagery or AI."]
    else:
        coverage = ["Blockout only; heights and road widths may be inferred.",
                    "No imagery, AI, sidewalks, props or detailed finish stages."]
    return dict(schema_version=1, kind="MAP_GENERATOR_VALIDATION", package_schema=city["schema_version"],
                python_validation="passed", native_validation="not_run",
                visual_review="pending", network_used=False,
                review_required=True, quality=quality,
                **({"bridge_approach_joins": joins} if joins else {}),
                counts=dict(buildings=len(data["buildings"]), roads=len(data["roads"])),
                skipped=data.get("skipped", []), source_warnings=data.get("source_warnings", []),
                terrain=data.get("terrain", {}).get("status", "unavailable"),
                limitations=[*coverage,
                             "Python validation does not establish native driving or visual quality.",
                             "No automatic expansion, local selection or redistribution approval."])


def execute_stage(name, job, state, lock, output):
    if name == "layout":
        layout_run(job / "inputs/normalized.geojson", job / "source/manifest.json", output,
                   read_json(job / "inputs/map_config.json"))
    elif name == "package":
        source = stage_folder(job, state, "layout")
        recipe = lock["recipe"]
        package_build(source, output, recipe["id"], recipe["name"])
        # Preserve raw source bytes as well as the normalized generation input.
        shutil.copyfile(job / "inputs/layout.geojson", output / "sources/original_layout.geojson")
        city_path = output / "city.json"
        city = read_json(city_path)
        atomic_json(output / "generator.json", dict(
            schema_version=1, kind="MAP_GENERATOR_BUILD", recipe=recipe,
            source_lock_sha256=signature(lock), source_files=lock["files"],
            toolchain=lock["toolchain"], network_used=lock["network_used"],
            seed_usage=("Frozen template and scenery policy; blockout geometry is not randomized."
                        if recipe["quality"] == "scenery" else
                        "Reserved for future scenery; blockout geometry is not randomized.")))
        for relative in ("generator.json", "sources/original_layout.geojson"):
            city["files"][relative] = digest(output / relative)
        if "source/overpass.json" in lock["files"]:
            shutil.copyfile(job / "source/overpass.json", output / "sources/overpass.json")
            city["files"]["sources/overpass.json"] = digest(output / "sources/overpass.json")
        atomic_json(city_path, city)
        from tools.city_coverage import publish
        publish(city_path)
        validate(city_path)
    elif name == "scenery":
        from tools.city_pipeline import build as build_pipeline
        source = stage_folder(job, state, "package")
        build_pipeline(source / "city.json", output / "candidate", job / "inputs/city_pipeline.json")
    elif name == "validate":
        source = generated_candidate(job, state, lock)
        if lock["recipe"]["quality"] == "scenery":
            transfer_profile(source)
        atomic_json(output / "validation.json", validation_report(source, lock["recipe"]["quality"]))
    else:
        raise ValueError("Unknown generator stage: "+name)


def resume(job, allow_download=False):
    job = Path(job).resolve()
    with exclusive(job):
        if (job / "expansion-job.json").exists():
            from tools.map_expansion_job import resume as resume_expansion_job
            return resume_expansion_job(job, allow_download)
        if (job / "expansion.json").exists():
            from tools.map_expansion_acquisition import resume as resume_expansion
            return resume_expansion(job, allow_download)
        if not (job / "job.json").exists() and (job / "acquisition.json").exists():
            from tools.map_acquisition import load
            if load(job).get("parent"):
                raise ValueError("Parent-aware acquisition requires its expansion journal; never resume as an independent map.")
            from tools.map_acquisition import prepare
            snapshot(prepare(job, allow_download), job, network_used=True)
        state, lock = load_job(job)
        for name in stage_names(lock["recipe"]["quality"]):
            if state["stages"][name]["status"] == "succeeded":
                stage_folder(job, state, name)
                continue
            (job / "attempts").mkdir(exist_ok=True)
            output = Path(tempfile.mkdtemp(prefix=name + "-", dir=job / "attempts"))
            entry = state["stages"][name]
            entry.update(status="running", attempts=entry["attempts"] + 1)
            entry.pop("error", None)
            state["status"] = "running"
            atomic_json(job / "job.json", state)
            try:
                execute_stage(name, job, state, lock, output)
                files = tree_hashes(output)
                entry.update(status="succeeded", folder=output.relative_to(job).as_posix(),
                             files={(output.relative_to(job) / key).as_posix(): value
                                    for key, value in files.items()})
            except (Exception, KeyboardInterrupt) as error:
                entry.update(status="failed", error=type(error).__name__)
                state["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
                atomic_json(job / "job.json", state)
                raise
            atomic_json(job / "job.json", state)
        state["status"] = "completed_with_review"
        atomic_json(job / "job.json", state)
        return state


def run(request, job):
    job = Path(job).resolve()
    job.mkdir(parents=True, exist_ok=False)
    # Failed initialization remains available for inspection, never overwritten.
    with exclusive(job):
        snapshot(request, job)
    return resume(job)


def acquire(bbox, job, city_id, name, config=None, seed="open-corners-v1", allow_download=False, *,
            quality="blockout", lane_markings=None, scenery_passes=None):
    job = Path(job).resolve()
    job.mkdir(parents=True, exist_ok=False)
    from tools.map_acquisition import initialize
    with exclusive(job):
        initialize(job, bbox, city_id, name, config, seed, quality=quality, lane_markings=lane_markings,
                   scenery_passes=scenery_passes)
    return resume(job, allow_download=allow_download)


def acquire_expansion(parent, bbox, job, allow_download=False):
    parent, job = Path(parent).resolve(), Path(job).resolve()
    if job.is_relative_to(parent.parent) or parent.is_relative_to(job):
        raise ValueError("Expansion jobs must stay separate from the immutable parent package.")
    job.mkdir(parents=True, exist_ok=False)
    from tools.map_expansion_acquisition import initialize
    with exclusive(job):
        initialize(parent, bbox, job)
    return resume(job, allow_download=allow_download)


def expand(parent, bbox, job, allow_download=False, preserve_reviewed=False):
    parent, job = Path(parent).resolve(), Path(job).resolve()
    if job.is_relative_to(parent.parent) or parent.is_relative_to(job):
        raise ValueError("Expansion jobs must stay separate from the immutable parent package.")
    job.mkdir(parents=True, exist_ok=False)
    from tools.map_expansion_job import initialize
    with exclusive(job):
        initialize(parent, bbox, job, preserve_reviewed)
    return resume(job, allow_download)


def transfer_profile(manifest):
    """Validate the complete portable resource inventory without copying it."""
    from tools.map_native_resources import (archived_occupancy_asset, gltf_document, resource_document,
                                            resource_inventory, restricted)

    manifest = Path(manifest)
    city, paths, large = resource_inventory(manifest)
    allowed = {".json", ".geojson", ".gltf", ".md", ".txt", ".png", ".svg"}
    for relative, path in paths.items():
        if relative in large:
            continue
        if path.suffix.lower() not in allowed and not archived_occupancy_asset(city, relative):
            raise ValueError("Unsupported import resource type: " + relative)
        if path.suffix.lower() == ".glb":
            gltf, binary = gltf_document(path)
            buffers = gltf.get("buffers", [])
            if (gltf.get("asset", {}).get("version") != "2.0" or restricted(resource_document(city, relative, gltf)) or
                    gltf.get("images") or len(buffers) != 1 or "uri" in buffers[0] or binary is None or
                    type(buffers[0].get("byteLength")) is not int or
                    not 0 <= len(binary)-buffers[0]["byteLength"] <= 3):
                raise ValueError("Unsupported embedded occupancy archive.")
        if path.suffix.lower() == ".gltf":
            gltf, _ = gltf_document(path, manifest=manifest, city=city, relative=relative)
            if gltf.get("asset", {}).get("version") != "2.0":
                raise ValueError("Import requires glTF 2.0.")
            # The importer accepts only generated embedded scenes.
            if restricted(resource_document(city, relative, gltf)) or any(
                    entry.get("uri") and not entry["uri"].startswith("data:")
                    for entry in gltf.get("buffers", []) + gltf.get("images", [])):
                raise ValueError("Import requires embedded glTF with only known extras/extensions policy.")
    if validate(manifest) != city:
        raise ValueError("Package changed during transfer inspection.")
    return city


def copy_package(manifest, output, receipt=None, *, before_publish=None):
    """Atomic directory handoff for this slice's strict, embedded-glTF profile."""
    manifest, output = Path(manifest).resolve(), Path(output).resolve()
    original = digest(manifest)
    city = transfer_profile(manifest)
    if (output.exists() or output == manifest.parent or
            output.is_relative_to(manifest.parent) or manifest.parent.is_relative_to(output)):
        raise ValueError("Package destination must be new and separate from its source.")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".map-transfer-", dir=output.parent))
    try:
        for relative in ("city.json", *city["files"]):
            target = temporary / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(manifest if relative == "city.json" else asset_path(manifest, relative), target)
        if digest(temporary / "city.json") != original or read_json(temporary / "city.json") != city:
            raise ValueError("Source manifest changed during transfer.")
        if receipt is not None:
            if "generator_validation.json" in city["files"] or (temporary / "generator_validation.json").exists():
                raise ValueError("Reserved generator validation path.")
            atomic_json(temporary / "generator_validation.json", receipt)
            copied = read_json(temporary / "city.json")
            copied["files"]["generator_validation.json"] = digest(temporary / "generator_validation.json")
            atomic_json(temporary / "city.json", copied)
            # The final validation record also counts against the handoff limits.
            transfer_profile(temporary / "city.json")
        else:
            validate(temporary / "city.json")
        if before_publish is not None:
            before_publish(temporary / "city.json")
        if output.exists():
            raise ValueError("Package destination appeared during transfer.")
        temporary.rename(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # Only this call's private staging directory.
    return output / "city.json"


def _export_locked(job, output):
    """Caller holds this job's writer lock; no generation stages are run."""
    if (job / "expansion-job.json").exists():
        from tools.map_expansion_job import export as export_expansion_job
        return export_expansion_job(job, output)
    if (job / "expansion.json").exists():
        from tools.map_expansion_acquisition import export as export_expansion
        return export_expansion(job, output)
    state, lock = load_job(job)
    source = generated_candidate(job, state, lock)
    checked = stage_folder(job, state, "validate")
    return copy_package(source, output, read_json(checked / "validation.json"))


def export(job, output, *, require_verification=False, godot=None, verification_work=None):
    if require_verification:
        from tools.map_handoff import export_verified
        return export_verified(job, output, godot, verification_work)
    if godot is not None or verification_work is not None:
        raise ValueError("--godot/--verification-work require --require-verification for export.")
    job = Path(job).resolve()
    with exclusive(job):
        return _export_locked(job, output)


def install(manifest, output, root=ROOT, *, require_verification=False, godot=None, receipt=None, parent=None):
    output, root = Path(output).resolve(), Path(root).resolve()
    if not output.is_relative_to(root / "cities") or output == root / "cities":
        raise ValueError("Install into a new revision folder under the game's cities/.")
    if require_verification:
        if godot is None or receipt is None:
            raise ValueError("Verified install requires --godot and --receipt (plus --parent for expansions).")
        from tools.map_native_validation import check
        check(manifest, godot, receipt, parent)
        return copy_package(manifest, output,
                            before_publish=lambda staged: check(staged, godot, receipt, parent))
    if any(value is not None for value in (godot, receipt, parent)):
        raise ValueError("--godot/--receipt/--parent require --require-verification for install.")
    return copy_package(manifest, output)


def publish_cli_result(args):
    verified = getattr(args, "require_verification", False)
    if verified:
        result = export(args.job, args.output, require_verification=True, godot=args.godot,
                        verification_work=args.verification_work)
        journal = read_json(args.verification_work / "handoff.json")
        print("Exported with fresh native verification; visual approval/selection remain separate:", result)
        print("Native receipt:", args.verification_work / journal["current_receipt"])
        return
    result = export(args.job, args.output)
    if args.command == "export":
        print("Exported without rebuilding or changing selection:", result)
    elif result.name == "expansion_cache.json":
        print("Exported expansion source cache; no expanded map:", result)
    else:
        print("Exported map candidate; native/visual review pending:", result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run")
    start.add_argument("--request", type=Path, required=True)
    start.add_argument("--job", type=Path, required=True)
    start.add_argument("--output", type=Path, required=True)
    capture = commands.add_parser("acquire")
    capture.add_argument("--bbox", type=float, nargs=4, required=True,
                         metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    capture.add_argument("--id", required=True)
    capture.add_argument("--name", required=True)
    capture.add_argument("--config", type=Path)
    capture.add_argument("--seed", default="open-corners-v1")
    capture.add_argument("--quality", choices=QUALITIES, default="blockout")
    capture.add_argument("--scenery-passes", type=int, help="Maximum additive scenery passes (1–8).")
    capture.add_argument("--lane-markings", metavar="PROFILE", help="Apply an explicit regional lane paint profile.")
    capture.add_argument("--job", type=Path, required=True)
    capture.add_argument("--output", type=Path, required=True)
    capture.add_argument("--allow-download", action="store_true")
    capture_parent = commands.add_parser("acquire-expansion")
    capture_parent.add_argument("--parent", type=Path, required=True)
    capture_parent.add_argument("--bbox", type=float, nargs=4, required=True,
                                metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    capture_parent.add_argument("--job", type=Path, required=True)
    capture_parent.add_argument("--output", type=Path, required=True)
    capture_parent.add_argument("--allow-download", action="store_true")
    workflow = commands.add_parser("expand")
    workflow.add_argument("--parent", type=Path, required=True)
    workflow.add_argument("--bbox", type=float, nargs=4, required=True,
                          metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    workflow.add_argument("--job", type=Path, required=True)
    workflow.add_argument("--output", type=Path, required=True)
    workflow.add_argument("--allow-download", action="store_true")
    workflow.add_argument("--preserve-reviewed", action="store_true",
                          help="Explicit narrow static reviewed-asset preservation; unsupported finish contracts still block")
    again = commands.add_parser("resume")
    again.add_argument("--job", type=Path, required=True)
    again.add_argument("--output", type=Path, required=True)
    again.add_argument("--allow-download", action="store_true",
                       help="Explicitly authorize missing acquisition stages; no automatic retries")
    status = commands.add_parser("status")
    status.add_argument("--job", type=Path, required=True)
    handoff = commands.add_parser("export")
    handoff.add_argument("--job", type=Path, required=True)
    handoff.add_argument("--output", type=Path, required=True)
    for command in (start, capture, workflow, again, handoff):
        command.add_argument("--require-verification", action="store_true",
                             help="Require native Godot checks before the final map is exported")
        command.add_argument("--godot", type=Path)
        command.add_argument("--verification-work", type=Path,
                             help="Retained final-package snapshot, attempts and handoff journal; reuse to resume")
    native = commands.add_parser("verify")
    target = native.add_mutually_exclusive_group(required=True)
    target.add_argument("--job", type=Path)
    target.add_argument("--package", type=Path)
    native.add_argument("--parent", type=Path)
    native.add_argument("--godot", type=Path, required=True)
    native.add_argument("--output", type=Path, required=True)
    freshness = commands.add_parser("check-verification")
    freshness.add_argument("--package", type=Path, required=True)
    freshness.add_argument("--parent", type=Path)
    freshness.add_argument("--godot", type=Path, required=True)
    freshness.add_argument("--receipt", type=Path, required=True)
    transfer = commands.add_parser("install")
    transfer.add_argument("--package", type=Path, required=True)
    transfer.add_argument("--output", type=Path, required=True)
    transfer.add_argument("--game-root", type=Path, default=ROOT)
    transfer.add_argument("--require-verification", action="store_true")
    transfer.add_argument("--godot", type=Path)
    transfer.add_argument("--receipt", type=Path)
    transfer.add_argument("--parent", type=Path)
    cache_check = commands.add_parser("validate-expansion-cache")
    cache_check.add_argument("--cache", type=Path, required=True)
    assemble = commands.add_parser("assemble-expansion")
    assemble.add_argument("--parent", type=Path, required=True)
    assemble.add_argument("--cache", type=Path, required=True)
    assemble.add_argument("--output", type=Path, required=True)
    assemble.add_argument("--replan", action="store_true",
                           help="Explicitly re-evaluate frozen source evidence under the current generator revision")
    assemble.add_argument("--preserve-reviewed", action="store_true")
    for command in ("plan-expansion", "check-expansion"):
        expand_parser = commands.add_parser(command)
        expand_parser.add_argument("--parent", type=Path, required=True)
        expand_parser.add_argument("--input", type=Path, help="Optional cached expanded source layout")
        expand_parser.add_argument("--manifest", type=Path, help="Matching cached expanded source manifest")
        if command == "plan-expansion":
            expand_parser.add_argument("--bbox", type=float, nargs=4, required=True,
                                metavar=("WEST", "SOUTH", "EAST", "NORTH"))
            expand_parser.add_argument("--output", type=Path, required=True)
        else:
            expand_parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    try:
        require_verification = getattr(args, "require_verification", False)
        if args.command in ("run", "acquire", "expand", "resume", "export"):
            if require_verification:
                from tools.map_handoff import verification_paths
                verification_paths(args.job, args.output, args.godot, args.verification_work)
                if (args.command == "resume" and (args.job / "expansion.json").exists()
                        and not (args.job / "expansion-job.json").exists()):
                    raise ValueError("Verified export requires a playable map, not an expansion source cache.")
            elif args.godot is not None or args.verification_work is not None:
                raise ValueError("--godot/--verification-work require --require-verification.")
        if args.command == "assemble-expansion":
            from tools.map_expansion_build import build
            result = build(args.parent, args.cache, args.output, args.replan, args.preserve_reviewed)
            print("Expanded blockout candidate; native/visual review pending:", result["counts"], args.output)
        elif args.command == "validate-expansion-cache":
            from tools.map_expansion_acquisition import validate_cache
            report = validate_cache(args.cache)
            print("Expansion cache integrity passed; review/build still required:", report["preflight_status"])
        elif args.command == "plan-expansion":
            from tools.map_expansion import plan
            if args.output.exists():
                raise ValueError("Expansion plan output must be a new file.")
            if args.output.resolve().is_relative_to(args.parent.resolve().parent):
                raise ValueError("Expansion plans must stay outside the immutable parent package.")
            report = plan(args.parent, args.bbox, args.input, args.manifest)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation, not replacement of an existing review record.
            with args.output.open("xb") as stream:
                stream.write(canonical(report))
            print("Expansion preflight:", report["status"], "; no build or selection:", args.output)
        elif args.command == "check-expansion":
            from tools.map_expansion import check
            print(json.dumps(check(read_json(args.plan), args.parent, args.input, args.manifest), indent=2))
        elif args.command == "install":
            result = install(args.package, args.output, args.game_root,
                             require_verification=args.require_verification, godot=args.godot,
                             receipt=args.receipt, parent=args.parent)
            print("Installed with fresh native verification; visual approval/selection remain separate:"
                  if args.require_verification else "Installed without changing selection:", result)
        elif args.command == "export":
            publish_cli_result(args)
        elif args.command == "verify":
            from tools.map_native_validation import verify, job_candidate
            if args.job:
                if args.parent:
                    raise ValueError("Job verification resolves its own frozen parent; omit --parent.")
                if (args.output.resolve().is_relative_to(args.job.resolve()) or
                        args.job.resolve().is_relative_to(args.output.resolve())):
                    raise ValueError("Native verification output must stay separate from the immutable job.")
                with exclusive(args.job):
                    package, parent = job_candidate(args.job)
                    verify(package, args.godot, args.output, parent)
            else:
                verify(args.package, args.godot, args.output, args.parent)
            print("Native smoke gates passed; inspect captures. No visual approval or selection:", args.output)
        elif args.command == "check-verification":
            from tools.map_native_validation import check
            check(args.package, args.godot, args.receipt, args.parent)
            print("Native receipt is current; visual review and selection remain separate.")
        elif args.command == "status":
            with exclusive(args.job):
                if (args.job / "expansion-job.json").exists():
                    from tools.map_expansion_job import load
                    state = load(args.job)
                elif (args.job / "expansion.json").exists():
                    from tools.map_expansion_acquisition import load
                    state, _ = load(args.job)
                elif (args.job / "job.json").exists():
                    state, _ = load_job(args.job)
                else:
                    from tools.map_acquisition import load
                    state = load(args.job)
                print(json.dumps(state, indent=2))
        else:
            if Path(args.output).exists():
                raise ValueError("Export output already exists; use a new destination.")
            if args.command == "run":
                run(args.request, args.job)
            elif args.command == "acquire":
                acquire(args.bbox, args.job, args.id, args.name, args.config, args.seed,
                        allow_download=args.allow_download, quality=args.quality, lane_markings=args.lane_markings,
                        scenery_passes=args.scenery_passes)
            elif args.command in ("acquire-expansion", "expand"):
                from tools.map_expansion_acquisition import destination
                destination(args.output, args.job, args.parent.resolve().parent)
                operation = expand if args.command == "expand" else acquire_expansion
                if args.command == "expand":
                    operation(args.parent, args.bbox, args.job, allow_download=args.allow_download,
                              preserve_reviewed=args.preserve_reviewed)
                else:
                    operation(args.parent, args.bbox, args.job, allow_download=args.allow_download)
            else:
                if (args.job / "expansion-job.json").exists():
                    from tools.map_expansion_job import destination
                    destination(args.job, args.output)
                elif (args.job / "expansion.json").exists():
                    from tools.map_expansion_acquisition import destination, load
                    state, _ = load(args.job)
                    destination(args.output, args.job, state["original_parent_root"])
                resume(args.job, allow_download=args.allow_download)
            publish_cli_result(args)
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

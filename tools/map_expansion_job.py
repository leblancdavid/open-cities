"""Resumable expansion coordinator; native review and selection stay separate."""
from pathlib import Path
import tempfile

from tools import map_expansion_acquisition as capture, map_expansion_build as assembly
from tools.city_package import asset_path, validate
from tools.map_generator import atomic_json, copy_package, exclusive, signature, toolchain, tree_hashes
from tools.reconstruct import ROOT, read_json

CAPABILITY = "resumable_blockout_expansion_v1"


def initialize(parent, bbox, job, preserve_reviewed=False):
    parent, job = Path(parent).resolve(), Path(job).resolve()
    city = validate(parent)
    assembly.eligible(parent, city, read_json(asset_path(parent, city["map"])), preserve_reviewed)
    source_job = job / "capture"
    source_job.mkdir()
    capture.initialize(parent, bbox, source_job)
    state = dict(schema_version=1, kind="MAP_GENERATOR_EXPANSION_JOB",
                  status="awaiting_download", framework_sha256=signature(toolchain()),
                  preserve_reviewed=preserve_reviewed,
                 stages={name: dict(status="pending", attempts=0) for name in ("cache", "assemble")},
                 native_validation="not_run", visual_review="pending", selection_changed=False)
    atomic_json(job / "expansion-job.json", state)
    return state


def checkpoint(job, record):
    if record["status"] != "complete":
        raise ValueError("Expansion stage is not complete.")
    folder = (job / record["path"]).resolve()
    if not folder.is_relative_to((job / "attempts").resolve()) or not folder.is_dir():
        raise ValueError("Missing/escaping expansion checkpoint.")
    if tree_hashes(folder) != record["files"]:
        raise ValueError("Expansion checkpoint changed.")
    return folder


def load(job):
    job = Path(job)
    state = read_json(job / "expansion-job.json")
    capability = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if capability["status"] != "available_with_review_limits" or capability["automatic_selection"] is not False:
        raise ValueError("Expansion coordinator requires its review-limited capability.")
    if (state.get("schema_version") != 1 or state.get("kind") != "MAP_GENERATOR_EXPANSION_JOB" or
            state.get("framework_sha256") != signature(toolchain())):
        raise ValueError("Expansion job schema/framework changed; start a new revision.")
    if type(state.get("preserve_reviewed", False)) is not bool:
        raise ValueError("Expansion reviewed-preservation opt-in must be a boolean.")
    capture.load(job / "capture")
    for record in state["stages"].values():
        if record["status"] == "complete":
            checkpoint(job, record)
    return state


def resume(job, allow_download=False):
    """Called under the outer generator lock. Each attempt has a private output."""
    job = Path(job)
    state = load(job)
    try:
        with exclusive(job / "capture"):
            capture.resume(job / "capture", allow_download)
        for name in ("cache", "assemble"):
            record = state["stages"][name]
            if record["status"] == "complete":
                continue
            record.update(status="running", attempts=record["attempts"]+1)
            state["status"] = "running"
            atomic_json(job / "expansion-job.json", state)
            attempts = job / "attempts"
            attempts.mkdir(exist_ok=True)
            attempt = Path(tempfile.mkdtemp(prefix=name+"-", dir=attempts))
            output = attempt / "output"
            if name == "cache":
                with exclusive(job / "capture"):
                    capture.export(job / "capture", output)
            else:
                cache = checkpoint(job, state["stages"]["cache"]) / "expansion_cache.json"
                assembly.build(job / "capture/parent/city.json", cache, output,
                               preserve_reviewed=state.get("preserve_reviewed", False))
            record.update(status="complete", path=output.relative_to(job).as_posix(), files=tree_hashes(output))
            atomic_json(job / "expansion-job.json", state)
        load(job)
        state["status"] = "candidate_ready"
        state.pop("error", None)
        atomic_json(job / "expansion-job.json", state)
        return state
    except (Exception, KeyboardInterrupt) as error:
        source = read_json(job / "capture/expansion.json")
        state["status"] = ("interrupted" if isinstance(error, KeyboardInterrupt) else
                           "awaiting_download" if source["status"] == "awaiting_download" else "failed")
        state["error"] = type(error).__name__
        atomic_json(job / "expansion-job.json", state)
        raise


def destination(job, output):
    source = read_json(Path(job) / "capture/expansion.json")
    return capture.destination(output, job, source["original_parent_root"])


def export(job, output):
    job = Path(job)
    state = load(job)
    destination(job, output)
    if state["status"] != "candidate_ready":
        raise ValueError("Expansion candidate is not ready.")
    candidate = checkpoint(job, state["stages"]["assemble"]) / "city.json"
    city = validate(candidate)
    report = read_json(asset_path(candidate, city["expansion"]))
    source = read_json(job / "capture/expansion.json")
    if report["parent_manifest_sha256"] != source["parent"]["sha256"]:
        raise ValueError("Expansion candidate parent lineage changed.")
    return copy_package(candidate, output)

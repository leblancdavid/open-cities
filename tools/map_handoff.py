"""Opt-in native-verified handoff of immutable final exports; never select a map."""
from pathlib import Path
import tempfile

from tools import map_generator as generator
from tools import map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json

KIND = "MAP_GENERATOR_VERIFIED_HANDOFF"


def identity(manifest):
    city = validate(manifest)
    return dict(manifest_sha256=digest(manifest), files_sha256=generator.signature(city["files"]))


def snapshot(work, state, job):
    """Export once under the job lock, including the final validation record."""
    attempts = work / "snapshots"
    attempts.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="final-", dir=attempts))
    # Unrecorded attempts are never adopted after interruption.
    with generator.exclusive(job):
        if not any((job / name).is_file() for name in ("job.json", "expansion-job.json")):
            raise ValueError("Verified export requires a completed playable job, not a source-capture job.")
        _, parent = native.job_candidate(job)
        candidate = generator._export_locked(job, folder / "candidate")
        frozen_parent = (generator.copy_package(parent, folder / "parent") if parent else None)
    record = dict(candidate=candidate.relative_to(work).as_posix(), candidate_identity=identity(candidate),
                  parent=frozen_parent.relative_to(work).as_posix() if frozen_parent else None,
                  parent_identity=identity(frozen_parent) if frozen_parent else None)
    state.update(snapshot=record, status="ready")
    generator.atomic_json(work / "handoff.json", state)


def checked_snapshot(work, state):
    record = state["snapshot"]
    candidate = asset_path(work / "handoff.json", record["candidate"])
    parent = asset_path(work / "handoff.json", record["parent"]) if record["parent"] else None
    if (identity(candidate) != record["candidate_identity"] or
            (parent and identity(parent) != record["parent_identity"])):
        raise ValueError("Verified-handoff snapshot changed; retain it and start a new handoff.")
    return candidate, parent


def verification_paths(job, output, godot, verification_work):
    """Preflight the handoff without starting generation or creating directories."""
    if godot is None or verification_work is None:
        raise ValueError("Verified export requires --godot and --verification-work.")
    job, output, godot, work = map(lambda p: Path(p).resolve(), (job, output, godot, verification_work))
    if not godot.is_file():
        raise ValueError("Pass an explicit native Godot executable.")
    if any(a.is_relative_to(b) or b.is_relative_to(a) for a, b in (
            (work, job), (output, job), (output, work))):
        raise ValueError("Verified-handoff work, output and source job must be separate.")
    if work.is_relative_to(ROOT) and not work.is_relative_to(ROOT / "work"):
        raise ValueError("In-project verification work belongs under ignored work/.")
    if output.exists():
        raise ValueError("Verified export destination must be new.")
    if work.exists() and not (work / "handoff.json").is_file():
        raise ValueError("Existing verification work has no handoff journal; use a new directory.")
    return job, output, godot, work


def export_verified(job, output, godot, verification_work):
    job, output, godot, work = verification_paths(job, output, godot, verification_work)
    capability = read_json(ROOT / "config/map_generator.json")["capabilities"]["verified_handoff_v1"]
    if capability["status"] != "available_with_review_limits" or capability["automatic_selection"] is not False:
        raise ValueError("Verified handoff requires its declared review-limited capability.")
    created = not work.exists()
    if created:
        work.mkdir(parents=True, exist_ok=False)
    elif not (work / "handoff.json").is_file():
        raise ValueError("Existing verification work has no handoff journal; use a new directory.")
    with generator.exclusive(work):
        journal = work / "handoff.json"
        if created:
            state = dict(schema_version=1, kind=KIND, job=str(job), status="pending_snapshot",
                         snapshot=None, attempts=[], publications=[],
                         visual_review="pending", selection_changed=False)
            generator.atomic_json(journal, state)
        else:
            state = read_json(journal)
            if (state.get("schema_version") != 1 or state.get("kind") != KIND or state.get("job") != str(job)):
                raise ValueError("Unrelated or incompatible verification work; use a new directory.")
            for event in state["attempts"]:
                if event.get("status") == "running":
                    event.update(status="interrupted", error="UnrecordedCompletion")
        try:
            if state["snapshot"] is None:
                snapshot(work, state, job)
            candidate, parent = checked_snapshot(work, state)
            receipt_path = None
            if state.get("current_receipt"):
                try:
                    prior = asset_path(journal, state["current_receipt"])
                    if digest(prior) != state["current_receipt_sha256"]:
                        raise ValueError("Retained receipt changed.")
                    native.check(candidate, godot, prior, parent)
                    receipt_path = prior
                except (ValueError, OSError, KeyError, TypeError) as error:
                    # Keep historical receipts/evidence unchanged; explicit resume
                    # may obtain a fresh receipt under today's native runtime.
                    state["reuse_rejected"] = type(error).__name__+": "+str(error)
                    state.pop("current_receipt", None)
                    state.pop("current_receipt_sha256", None)
                    generator.atomic_json(journal, state)
            if receipt_path is None:
                attempts = work / "attempts"
                attempts.mkdir(exist_ok=True)
                attempt = Path(tempfile.mkdtemp(prefix="native-", dir=attempts))
                # The native verifier requires a new destination; its private
                # project and evidence live below this retained attempt directory.
                verification = attempt / "verification"
                event = dict(path=verification.relative_to(work).as_posix(), status="running")
                state["attempts"].append(event)
                state["status"] = "verifying"
                generator.atomic_json(journal, state)
                try:
                    native.verify(candidate, godot, verification, parent)
                    receipt_path = verification / "verification.json"
                    native.check(candidate, godot, receipt_path, parent)
                except (Exception, KeyboardInterrupt) as error:
                    event.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                                 error=type(error).__name__)
                    raise
                event.update(status="passed", receipt_sha256=digest(receipt_path))
                state["current_receipt"] = receipt_path.relative_to(work).as_posix()
                state["current_receipt_sha256"] = digest(receipt_path)
                state["status"] = "verified"
                generator.atomic_json(journal, state)
            # Revalidate copied final bytes *before* the atomic publication.
            def before_publish(staged):
                checked_snapshot(work, state)
                if digest(receipt_path) != state["current_receipt_sha256"]:
                    raise ValueError("Retained receipt changed before publication.")
                native.check(staged, godot, receipt_path, parent)
            result = generator.copy_package(candidate, output, before_publish=before_publish)
            state["publications"].append(dict(output=str(output), identity=identity(result),
                                               receipt=state["current_receipt"]))
            state["status"] = "published"
            state.pop("error", None)
            generator.atomic_json(journal, state)
            return result
        except (Exception, KeyboardInterrupt) as error:
            state.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                         error=type(error).__name__)
            generator.atomic_json(journal, state)
            raise

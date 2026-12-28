"""Selected expanded-map publication adapter; no general iteration/fixture migration."""
from pathlib import Path
import subprocess

from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json, write_json

CAPABILITY = "terrain_sidewalk_publication_iteration_v1"


def policy():
    cfg = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False:
        raise ValueError("Selected sidewalk publication requires its explicit review-limited capability.")
    return cfg


def uri_path(uri, root):
    if not isinstance(uri, str) or not uri.startswith("res://"):
        raise ValueError("Iteration source/parent must use a project-relative resource path.")
    relative = uri.removeprefix("res://")
    if any(p in ("", ".", "..") for p in relative.split("/")) or "\\" in relative or ":" in relative:
        raise ValueError("Unsafe iteration source/parent resource path.")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Iteration source/parent escaped this project.")
    return path


def metadata(path, city, baseline, publication):
    """Permit exactly one hashed iteration record, not arbitrary extra fields/assets."""
    if baseline.get("iteration"):
        from tools.map_iteration_preservation import inventory, KIND
        prior = read_json(asset_path(path, baseline["iteration"]))
        if prior.get("kind") != KIND:
            raise ValueError("Only historical iteration state can precede a new scoped publication record.")
        inventory(path, baseline, read_json(asset_path(path, baseline["map"])))
    relative = city["iteration"]
    if relative not in city["files"]:
        raise ValueError("Unexpected publication iteration record.")
    return check_record(path, relative, read_json(asset_path(path, relative)), baseline, publication)


def check_record(path, relative, run, baseline, publication):
    """Check one publication. The caller owns traversal of any preceding history."""
    policy()
    expected = "iteration/"+publication["source_city_sha256"][:16]+"/report.json"
    if relative != expected:
        raise ValueError("Unexpected publication iteration record.")
    enabled = run.get("enabled", {})
    if (run.get("kind") != "CITY_ITERATION_BUILD" or not isinstance(enabled, dict) or
            enabled.get("publish_expansion_sidewalks") is not True or
            any(value is not False and not (key == "lane_markings" and value is None)
                for key, value in enabled.items() if key != "publish_expansion_sidewalks") or
            run.get("source_city_sha256") != publication["source_city_sha256"] or
            run.get("source_map_sha256") != baseline["files"][baseline["map"]] or
            run.get("expansion_parent_sha256") != publication["expansion_parent_sha256"] or
            run.get("sidewalk_plan_sha256") != publication["plan_sha256"] or
            run.get("selection_changed_during_build") is not False):
        raise ValueError("Publication iteration metadata changed its source, parent, mode or plan.")
    # URI syntax only here: native snapshots need not contain the live source.
    for key in ("source_selection", "expansion_parent_selection"):
        uri_path(run.get(key), Path(path).resolve().parent)
    return relative


def context(path, root):
    from tools.sidewalk_expansion_publication import check_publication
    policy()
    city = validate(path)
    run = read_json(asset_path(path, city["iteration"]))
    source = uri_path(run.get("source_selection"), root)
    parent = uri_path(run.get("expansion_parent_selection"), root)
    if digest(source) != run.get("source_city_sha256") or digest(parent) != run.get("expansion_parent_sha256"):
        raise ValueError("Selected expansion source or its exact parent changed.")
    baseline = check_publication(parent, path, city)
    if baseline != validate(source):
        raise ValueError("Publication's archived expanded source differs from the iteration source.")
    return city, run, source, parent


def verification(path, godot, output, root=ROOT):
    from tools.city_iterate import runtime_state, framework_state
    from tools import map_native_validation as native
    from tools.map_native_resources import copy_snapshot
    path, godot, output, root = map(lambda p: Path(p).resolve(), (path, godot, output, root))
    if (output.exists() or not output.is_relative_to(root / "work") or
            not path.is_relative_to(root / "cities")):
        raise ValueError("Use a new review under work/ and a candidate under cities/.")
    city, run, source, parent = context(path, root)
    output.mkdir(parents=True)
    checks = []
    receipt = dict(schema_version=1, kind="CITY_ITERATION_VERIFICATION", candidate_sha256=digest(path),
        source_city_sha256=digest(source), framework_sha256=framework_state(root)[0],
        runtime_sha256=runtime_state(root), passed=False, visual_review="pending", checks=checks,
        capability=CAPABILITY, native_godot=str(godot), native_receipt="expansion_native/verification.json",
        selected_baseline="selected_baseline", candidate_captures="expansion_native/candidate")
    try:
        # Reuse the complete expansion proof: imported tile support, inherited
        # rendering/lighting/collision, integration and every seam drive group.
        result = native.verify(path, godot, output / "expansion_native", parent, root=root)
        checks.extend(result["checks"])
        native.check(path, godot, output / receipt["native_receipt"], parent, root=root)
        receipt["native_receipt_sha256"] = digest(output / receipt["native_receipt"])
        project = output / "expansion_native/project"
        copy_snapshot(source, project / "cities/selected_baseline")
        for label, args in (
            ("selected_source_import", ["--headless", "--editor", "--import", "--quit"]),
            ("selected_baseline", ["--fixed-fps", "60", "--rendering-method", "gl_compatibility",
                "--resolution", "1000x750", "--script", "res://tests/godot_city_elevation_capture.gd", "--",
                "res://cities/selected_baseline/city.json", str(output / "expansion_native/views.json"),
                str(output / "selected_baseline")])):
            with (output / (label+".log")).open("x", encoding="utf-8") as log:
                process = subprocess.run([str(godot), "--path", str(project), *args], cwd=project,
                                         stdout=log, stderr=subprocess.STDOUT, timeout=240)
            text = (output / (label+".log")).read_text(encoding="utf-8")
            passed = process.returncode == 0 and "ERROR:" not in text and "SCRIPT ERROR" not in text
            checks.append(dict(check=label, passed=passed))
            if not passed:
                raise ValueError("Selected baseline native check failed: "+label)
        views = read_json(output / "expansion_native/views.json")
        images = [output / "selected_baseline" / (view["name"]+".png") for view in views]
        if not images or any(not image.is_file() or image.stat().st_size == 0 for image in images):
            raise ValueError("Selected-source matched captures are missing.")
        receipt["selected_artifacts"] = {p.relative_to(output).as_posix(): digest(p)
            for p in [*images, output / "selected_source_import.log", output / "selected_baseline.log"]}
        checks.append(dict(check="expansion_sidewalk_publication", passed=True))
        if (digest(path) != receipt["candidate_sha256"] or digest(source) != receipt["source_city_sha256"] or
                runtime_state(root) != receipt["runtime_sha256"]):
            raise ValueError("Publication candidate/source/runtime changed during verification.")
        receipt["passed"] = True
    except BaseException as error:
        receipt["error"] = type(error).__name__+": "+str(error)
        raise
    finally:
        write_json(output / "verification.json", receipt)
    return receipt


def check(path, receipt_path, root=ROOT):
    from tools import map_native_validation as native
    from tools.city_iterate import runtime_state
    path, receipt_path, root = map(lambda p: Path(p).resolve(), (path, receipt_path, root))
    city, run, source, parent = context(path, root)
    receipt = read_json(receipt_path)
    required = {"expansion_sidewalk_publication", "selected_source_import", "selected_baseline"}
    if (receipt.get("capability") != CAPABILITY or receipt.get("passed") is not True or
            receipt.get("candidate_sha256") != digest(path) or
            receipt.get("source_city_sha256") != digest(source) or
            receipt.get("runtime_sha256") != runtime_state(root) or
            not required <= {row["check"] for row in receipt.get("checks", []) if row.get("passed") is True}):
        raise ValueError("Missing or stale selected sidewalk publication verification.")
    if receipt.get("native_receipt") != "expansion_native/verification.json":
        raise ValueError("Unexpected publication native receipt path.")
    native_path = asset_path(receipt_path, receipt["native_receipt"])
    if digest(native_path) != receipt.get("native_receipt_sha256"):
        raise ValueError("Publication native receipt changed.")
    native.check(path, receipt["native_godot"], native_path, parent, root=root)
    artifacts = receipt.get("selected_artifacts", {})
    views = read_json(native_path.parent / "views.json")
    expected = {"selected_source_import.log", "selected_baseline.log"}
    expected.update("selected_baseline/"+view["name"]+".png" for view in views)
    if set(artifacts) != expected or any(digest(asset_path(receipt_path, name)) != value
                                        for name, value in artifacts.items()):
        raise ValueError("Selected-source matched capture evidence changed or is missing.")
    return receipt

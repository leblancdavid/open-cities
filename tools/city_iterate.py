"""Selected-map iteration: offline build, native verification, explicit reviewed promotion."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tools.city_package import asset_path, digest, select, selected_manifest, validate, validate_inspection_views
from tools.reconstruct import ROOT, read_json, write_json


def framework_state(root=ROOT):
    """Content signatures, not mtimes. No local paths, credentials or city identities."""
    files = {}
    for folder in ("tools", "config", "game"):
        for path in sorted((root / folder).rglob("*")):
            if path.is_file() and path.suffix in (".py", ".gd", ".gdshader", ".gdshaderinc", ".json", ".tscn"):
                files[path.relative_to(root).as_posix()] = digest(path)
    return hashlib.sha256(str(sorted(files.items())).encode()).hexdigest(), files


def runtime_state(root=ROOT):
    """Offline generator edits cannot alter a built package; live render inputs can."""
    paths = [p for folder in ("game", "assets/materials")
             for p in (root / folder).rglob("*") if p.is_file()]
    paths += [root / "config" / name for name in ("surface_materials.json", "scenery_materials.json")
              if (root / "config" / name).is_file()]
    if (root / "project.godot").is_file():
        paths.append(root / "project.godot")
    files = sorted((p.relative_to(root).as_posix(), digest(p)) for p in paths if p.suffix != ".uid")
    return hashlib.sha256(str(files).encode()).hexdigest()


def plan(city_path, root=ROOT):
    from tools.city_coverage import inventory
    city = validate(city_path)
    data = read_json(asset_path(city_path, city["map"]))
    records, _ = inventory(city_path, city, data)
    signature, files = framework_state(root)
    previous = read_json(asset_path(city_path, city["iteration"])) if city.get("iteration") else {}
    return plan_from_inventory(data, records, digest(city_path), digest(asset_path(city_path, city["map"])),
                               signature, files, previous.get("framework_files", {}), root)


def plan_from_inventory(data, records, source_hash, map_hash, signature, files, old, root=ROOT):
    """Build the offline review plan from current or archived framework inputs."""
    from tools.city_coverage import spatial_report
    coverage = spatial_report(data, records)
    changed = sorted(k for k in set(files) | set(old) if files.get(k) != old.get(k)) if old else []
    queue = [dict(feature_id=r["id"], status="geometry_review_required", reason=r["reason"],
                  imagery="not_visually_reviewed", texture="not_approved_from_imagery")
             for r in records if r["status"] == "blockout"]
    result = dict(schema_version=1, kind="CITY_ITERATION_PLAN", source_city_sha256=source_hash,
        source_map_sha256=map_hash, framework_sha256=signature,
        framework_files=files, changed_framework_files=changed, initial_framework_inventory=not bool(old),
        coverage=coverage["counts"], review_queue=queue, network_used=False,
        policy="Framework changes trigger review, not replacement of reviewed assets. "
               "No imagery download, rights approval or reconstruction inference occurs here.")
    # Query planning is offline; metadata coverage and actual facade review remain separate.
    ids = [r["feature_id"] for r in queue]
    if ids and data.get("georeference"):
        from tools.mapillary_discover import make_plan
        targets = dict(georeference=data["georeference"], buildings=[
            dict(building_id=b["id"], source_feature_id=b.get("source_feature_id", b["id"]))
            for b in data["buildings"] if b["id"] in ids])
        try:
            result["imagery_query_plan"] = make_plan(targets, data, read_json(root / "config/mapillary.json"), ids)
        except ValueError as error:
            result["imagery_query_review"] = str(error)
    return result


def inspection_plan_from_captures(city_path, capture_path, selections):
    """Reuse explicit capture framing; the resulting plan still needs review."""
    city = validate(city_path)
    captures = read_json(capture_path)
    if not isinstance(captures, list) or any(not isinstance(row, dict) for row in captures):
        raise ValueError("Expected a city verification views.json array.")
    views = []
    for capture_name, display_name in selections:
        matches = [row for row in captures if row.get("name") == capture_name]
        if len(matches) != 1:
            raise ValueError(f"Expected one verification camera named {capture_name!r}.")
        source = matches[0]
        views.append(dict(name=display_name, position=source.get("position"),
                          target=source.get("target"), fov=source.get("fov")))
    if not views:
        raise ValueError("Select at least one capture for the inspection plan.")
    validate_inspection_views(city.get("inspection_views", []) + views)
    return dict(schema_version=1, source_city_sha256=digest(city_path), views=views)


def build(output, urban=False, street_props=False, root=ROOT, tree_scale=False, tree_structure=False,
          tip_foliage=False, resize_crowns=False, tree_anatomy=False, street_height=False, extend_street_props=False,
          terrain_sidewalks=False, publish_expansion_sidewalks=False, expansion_parent=None, sidewalk_plan=None,
          river_finish=False, frontage_plan=None, mapped_crossings=False, mapped_paving=False, mapped_woodland=False,
          lane_markings=None, bridge_finish=False, mapped_grass=False, auto_frontage=False, scenery_batch=False,
          passage_plan=None, inspection_plan=None):
    from tools.city_pipeline import build as pipeline, profile
    source = selected_manifest(root)
    source_hash = digest(source)
    original = validate(source)
    recipe = plan(source, root)
    output = Path(output)
    if output.exists() or not output.resolve().is_relative_to((root / "cities").resolve()):
        raise ValueError("Iteration output must be a new package under cities/.")
    tree_migration = tree_scale or tree_structure or tip_foliage or resize_crowns or tree_anatomy or street_height
    planned_scenery = (frontage_plan, auto_frontage, mapped_crossings, mapped_paving, mapped_woodland,
                       lane_markings if not scenery_batch else None, bridge_finish, mapped_grass, passage_plan,
                       inspection_plan)
    batch_stages, applied = [], set()
    if scenery_batch:
        if any((*planned_scenery, urban, street_props, extend_street_props, tree_migration, terrain_sidewalks,
                publish_expansion_sidewalks, expansion_parent, sidewalk_plan, river_finish)):
            raise ValueError("Run the scenery batch separately; only its optional lane profile can be combined with it.")
        from tools.city_scenery_batch import build as finish_scenery
        batch_stages, applied = finish_scenery(source, output, lane_markings)
        if not applied:
            return dict(schema_version=1, kind="CITY_SCENERY_BATCH_REVIEW", candidate_created=False,
                        scenery_stages=batch_stages, build_review_required=True, source_city_sha256=source_hash,
                        source_selection="res://"+source.relative_to(root).as_posix(),
                        selection_changed_during_build=selected_manifest(root) != source or digest(source) != source_hash)
    if any(planned_scenery):
        if any((urban, street_props, extend_street_props, tree_migration, terrain_sidewalks,
                publish_expansion_sidewalks, expansion_parent, sidewalk_plan, river_finish)) or (
                sum(map(bool, planned_scenery)) > 1):
            raise ValueError("Run planned scenery separately from other iteration modes.")
        if inspection_plan:
            from tools.city_pipeline import copy_package
            requested = read_json(inspection_plan)
            if (not isinstance(requested, dict) or requested.get("schema_version") != 1
                    or requested.get("source_city_sha256") != source_hash
                    or not isinstance(requested.get("views"), list) or not requested["views"]):
                raise ValueError("Use a nonempty inspection plan pinned to the selected city.")
            views = original.get("inspection_views", []) + requested["views"]
            validate_inspection_views(views)
            target_manifest = copy_package(source, output)
            candidate = validate(target_manifest)
            candidate["inspection_views"] = views
            write_json(target_manifest, candidate)
        elif passage_plan:
            from tools.city_building_passages import build as resolve_passages
            resolve_passages(source, passage_plan, output)
        elif frontage_plan or auto_frontage:
            from tools.city_blockout_frontage import build as finish_frontage
            finish_frontage(source, frontage_plan, output, automatic=auto_frontage)
        elif mapped_crossings:
            from tools.city_mapped_crossings import build as paint_crossings
            paint_crossings(source, None, output)
        elif mapped_paving or mapped_grass:
            from tools.city_mapped_paving import build as finish_ground
            finish_ground(source, output, cover="grass" if mapped_grass else "parking")
        elif mapped_woodland:
            from tools.city_mapped_woodland import build as plant_woodland
            plant_woodland(source, output)
        elif lane_markings:
            from tools.city_lane_markings import build as paint_lanes
            paint_lanes(source, output, lane_markings)
        else:
            from tools.city_bridge_finish import build as finish_bridges
            finish_bridges(source, output)
    if river_finish:
        if any((urban, street_props, extend_street_props, tree_migration, terrain_sidewalks,
                publish_expansion_sidewalks, expansion_parent, sidewalk_plan)):
            raise ValueError("Run river finish separately from other iteration modes.")
        if original.get("presentation"):
            raise ValueError("River finish from the iteration loop requires a package without reviewed presentation.")
        from tools.city_atmosphere import build as finish_river
        finish_river(source, output, backdrop="none")
    if publish_expansion_sidewalks:
        if terrain_sidewalks or urban or street_props or extend_street_props or tree_migration:
            raise ValueError("Run expansion sidewalk publication separately from every other iteration mode.")
        if not expansion_parent or not sidewalk_plan:
            raise ValueError("Expansion publication requires --expansion-parent and a fresh --sidewalk-plan.")
        expansion_parent = Path(expansion_parent).resolve()
        if not expansion_parent.is_relative_to(root.resolve()):
            raise ValueError("Expansion parent must be inside this project.")
    elif expansion_parent or sidewalk_plan:
        raise ValueError("Expansion parent/plan arguments require --publish-expansion-sidewalks.")
    if terrain_sidewalks and (urban or street_props or extend_street_props or tree_migration):
        raise ValueError("Run mapped terrain sidewalks separately from unrelated surface, fixture or tree changes.")
    if street_props and extend_street_props:
        raise ValueError("Choose initial street props or explicit continuation, not both.")
    if extend_street_props and urban:
        raise ValueError("Run fixture continuation separately from unrelated surface changes.")
    if sum(map(bool, (tree_scale, tree_structure, tip_foliage, resize_crowns, tree_anatomy, street_height))) > 1:
        raise ValueError("Choose one explicit tree migration")
    if tree_migration and (urban or street_props or extend_street_props):
        raise ValueError("Run the explicit tree migration separately from unrelated surface/fixture additions.")
    if tree_migration:
        from tools.natural_bulk import build as migrate_trees
        from tools.city_coverage import publish
        tree_report = migrate_trees(source, output, scale_trees=tree_scale, structure_trees=tree_structure,
                                    tip_foliage=tip_foliage, resize_crowns=resize_crowns, anatomy_trees=tree_anatomy,
                                    street_height=street_height)
        publish(output/"city.json", "coverage/tree_"+source_hash[:16])
        inherited = read_json(asset_path(source, original["pipeline"])) if original.get("pipeline") else {}
        report = dict(review_required=bool(tree_report["review"] or inherited.get("review_required")))
    else:
        report = None
    if terrain_sidewalks:
        from tools.city_terrain_sidewalks import build as make_sidewalks
        make_sidewalks(source, output)
        report = dict(review_required=True)
    if publish_expansion_sidewalks:
        from tools.sidewalk_expansion_publication import build as publish_sidewalks
        publish_sidewalks(expansion_parent, source, sidewalk_plan, output)
        report = dict(review_required=True)
    with tempfile.TemporaryDirectory(prefix="open_corners_iteration_") as temp:
        temporary = Path(temp)
        current = source
        if (street_props and not original.get("lamp_props")) or extend_street_props:
            from tools.city_lamp_props import build as fixtures
            fixtures(source, temporary / "fixtures", extend_existing=extend_street_props)
            current = temporary / "fixtures/city.json"
        cfg = profile()
        cfg["stages"]["urban_surfaces"] = urban
        cfg_path = temporary / "profile.json"
        write_json(cfg_path, cfg)
        prior = read_json(asset_path(source, original["pipeline"])) if original.get("pipeline") else {}
        state = asset_path(source, prior["choices"]) if prior.get("choices") else None
        if river_finish or any(planned_scenery) or scenery_batch:
            report = dict(review_required=True)
        elif terrain_sidewalks or publish_expansion_sidewalks:
            pass # The scoped adapter has already built the candidate; never run unrelated finishing.
        elif extend_street_props:
            from tools.city_pipeline import copy_package
            copy_package(current, output)
            report = dict(review_required=True)
        elif not tree_migration:
            report = pipeline(current, output, cfg_path, state_path=state)
        if urban and any(s["stage"] == "urban_surfaces" and s["status"] == "review_required"
                         for s in report["stages"]):
            raise ValueError("Requested urban surface stage failed; inspect candidate pipeline report. Selection unchanged.")
    city_path = output / "city.json"
    city = validate(city_path)
    if river_finish:
        from tools.scenery_materials import audit
        finish_path = "atmosphere/scenery_finish.json"
        write_json(output / finish_path, audit(city_path))
        city["files"][finish_path] = digest(output / finish_path)
        city["scenery_finish"] = finish_path
    folder = "iteration/"+source_hash[:16]
    (output / folder).mkdir(parents=True)
    recipe.update(kind="CITY_ITERATION_BUILD", source_selection="res://"+source.relative_to(root).as_posix(),
                     candidate_created=True,
                     enabled=dict(urban_surfaces=urban, street_props=street_props, river_finish=river_finish,
                                  frontage=bool(frontage_plan or auto_frontage), auto_frontage=auto_frontage,
                                  mapped_crossings=mapped_crossings,
                                  mapped_paving=mapped_paving, mapped_woodland=mapped_woodland,
                                  lane_markings=lane_markings, bridge_finish=bridge_finish, mapped_grass=mapped_grass,
                                    terrain_sidewalks=terrain_sidewalks, building_passages=bool(passage_plan),
                                    inspection_views=bool(inspection_plan),
                                  publish_expansion_sidewalks=publish_expansion_sidewalks,
                                 extend_street_props=extend_street_props, tree_scale=tree_scale,
                                  tree_structure=tree_structure, tip_foliage=tip_foliage, resize_crowns=resize_crowns,
                                   tree_anatomy=tree_anatomy, street_height=street_height),
                  build_review_required=report["review_required"],
                  selection_changed_during_build=selected_manifest(root) != source or digest(source) != source_hash,
                    verification="pending", visual_review="pending")
    if scenery_batch:
        recipe["scenery_stages"] = batch_stages
        recipe["enabled"].update(scenery_batch=True, auto_frontage="frontage" in applied,
                                 **{key: key in applied for key in ("frontage", "mapped_crossings", "mapped_paving",
                                                                       "mapped_woodland", "mapped_open_roofs", "bridge_finish", "mapped_grass", "mapped_plaza",
                                                                      "terrain_sidewalks", "street_life", "lamp_props",
                                                                      "graded_furniture", "graded_wayfinding")})
        recipe["enabled"]["lane_markings"] = lane_markings if "lane_markings" in applied else None
    if publish_expansion_sidewalks:
        recipe.update(expansion_parent_selection="res://"+expansion_parent.relative_to(root.resolve()).as_posix(),
                      expansion_parent_sha256=digest(expansion_parent), sidewalk_plan_sha256=digest(sidewalk_plan))
    write_json(output / folder / "report.json", recipe)
    city["files"][folder+"/report.json"] = digest(output / folder / "report.json")
    city["iteration"] = folder+"/report.json"
    write_json(city_path, city)
    validate(city_path)
    return recipe


def reviewed_tree_layer_migration(city_path, city, original, run):
    """Narrow opt-in migration proof; never blanket permission to replace layers."""
    structure = run.get("enabled", {}).get("tree_structure", False)
    tips = run.get("enabled", {}).get("tip_foliage", False)
    resize = run.get("enabled", {}).get("resize_crowns", False)
    anatomy = run.get("enabled", {}).get("tree_anatomy", False)
    height = run.get("enabled", {}).get("street_height", False)
    key = "natural_street_height" if height else "natural_tree_anatomy" if anatomy else "natural_crown_resize" if resize else "natural_tip_foliage" if tips else "natural_tree_structure" if structure else "natural_tree_scale"
    if not (height or anatomy or resize or tips or structure or run.get("enabled", {}).get("tree_scale")) or not city.get(key):
        return False
    report = read_json(asset_path(city_path, city[key]))
    if (report.get("kind") != ("NATURAL_STREET_HEIGHT_CAP" if height else "NATURAL_TAPERED_TREE_ANATOMY" if anatomy else "NATURAL_CROWN_DIMENSIONS" if resize else "NATURAL_BRANCH_TIP_FOLIAGE" if tips else "NATURAL_BRANCHING_ROOTS_AND_LEADERS" if structure else "NATURAL_DOUBLE_CROWNS")
            or report.get("revision") != (12 if height else 11 if anatomy else 10 if resize else 9 if tips else 8 if structure else 7)
            or report.get("source_manifest_sha256") != run["source_city_sha256"]
            or any(report.get(key) is not False for key in ("anchors_changed", "collision_changed", "terrain_changed"))
            or not original.get("natural_planting")):
        return False
    old_path = asset_path(Path(city_path), original["natural_planting"])
    old = read_json(old_path) # Inherited report bytes are already preservation checked.
    current = read_json(asset_path(city_path, city["natural_planting"]))
    if old.get("visual_revision") != (11 if height else 10 if anatomy else 9 if resize else 8 if tips else 7 if structure else 6):
        return False
    if ({r["identity"]: r["position"] for r in old["trees"]} !=
            {r["identity"]: r["position"] for r in current["trees"]} or old["clusters"] != current["clusters"]):
        return False
    allowed = {old["scenes"][r["source_scene"]] for r in old["trees"]}
    mapping = report.get("scenes", {})
    if not mapping or not set(mapping).issubset(allowed):
        return False
    before, after = original.get("visual_layers", []), city.get("visual_layers", [])
    if len(before) != len(after):
        return False
    for a, b in zip(before, after):
        expected = dict(a, scene=mapping.get(a["scene"], a["scene"]))
        if b != expected:
            return False
    return True


def bridge_evidence(root, output, views):
    """Bind the bridge support report and both sides of every rail close-up."""
    from PIL import Image

    plan = output/"views.json"
    if (not views or not plan.is_file() or
            [v for v in read_json(plan) if v["name"].startswith("bridge_")] != views):
        raise ValueError("Missing or changed bridge finish camera plan.")
    names = ["views.json", "bridge_drive.json"]
    names.extend(f"{side}/{view['name']}.png" for side in ("baseline", "candidate") for view in views)
    scripts = ("godot_constrained_preservation.gd", "godot_city_elevation_capture.gd")
    if any(not (output/name).is_file() for name in names) or any(not (root/"tests"/s).is_file() for s in scripts):
        raise ValueError("Missing bridge verification artifacts or test scripts.")
    sizes = set()
    for name in names:
        if name.endswith(".png"):
            with Image.open(output/name) as image:
                if image.format != "PNG" or min(image.size) < 64:
                    raise ValueError("Invalid bridge close-up.")
                sizes.add(image.size)
                image.verify()
    if len(sizes) != 1:
        raise ValueError("Bridge captures have different dimensions.")
    return dict(artifacts={name: digest(output/name) for name in names},
                scripts={name: digest(root/"tests"/name) for name in scripts})


def verification(city_path, godot, output, root=ROOT):
    city_path, output, godot = Path(city_path).resolve(), Path(output).resolve(), Path(godot).resolve()
    city = validate(city_path)
    run = read_json(asset_path(city_path, city["iteration"]))
    if run.get("kind") == "CITY_ITERATION_STATE":
        raise ValueError("Historical expansion state is not a new iteration build; build and verify a fresh candidate.")
    if run.get("enabled", {}).get("publish_expansion_sidewalks"):
        from tools.sidewalk_publication_iteration import verification as verify_publication
        return verify_publication(city_path, godot, output, root)
    source = (root / run["source_selection"].removeprefix("res://")).resolve()
    if not source.is_relative_to(root) or digest(source) != run["source_city_sha256"]:
        raise ValueError("Iteration source changed or escaped project.")
    if output.exists() or not output.is_relative_to((root / "work").resolve()):
        raise ValueError("Use a new verification folder under work/.")
    if not city_path.is_relative_to(root):
        raise ValueError("Candidate must be inside project.")
    output.mkdir(parents=True)
    data = read_json(asset_path(city_path, city["map"]))
    # Preservation includes every inherited hashed file, map, override, layer, and controller.
    old = validate(source)
    passages = run.get("enabled", {}).get("building_passages")
    if passages:
        from tools.city_building_passages import verify_preservation
        verify_preservation(source, city_path, old, city)
    protected = ("visual_overrides",) if passages else ("map", "scene", "visual_overrides")
    if any(city["files"].get(k) != v for k, v in old["files"].items()) or any(
            city.get(k) != old.get(k) for k in protected):
        raise ValueError("Candidate would replace protected inherited content.")
    if old.get("presentation") and read_json(asset_path(source, old["presentation"])) != read_json(
            asset_path(city_path, city["presentation"])):
        raise ValueError("Candidate would change reviewed presentation settings.")
    if (city.get("visual_layers", [])[:len(old.get("visual_layers", []))] != old.get("visual_layers", [])
            and not reviewed_tree_layer_migration(city_path, city, old, run)):
        raise ValueError("Candidate would replace inherited visual layers.")
    checks = []

    def run_godot(label, args):
        with (output / (label+".log")).open("w", encoding="utf-8") as log:
            result = subprocess.run([str(godot), "--path", str(root), *args], cwd=root,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=240)
        text = (output / (label+".log")).read_text(encoding="utf-8")
        passed = result.returncode == 0 and "SCRIPT ERROR" not in text and "ERROR:" not in text
        checks.append(dict(check=label, passed=passed))
        if not passed:
            raise ValueError("Native verification failed: "+label+"; inspect its log.")
        return text

    receipt = dict(schema_version=1, kind="CITY_ITERATION_VERIFICATION", candidate_sha256=digest(city_path),
                   source_city_sha256=run["source_city_sha256"], framework_sha256=framework_state(root)[0],
                   runtime_sha256=runtime_state(root),
                   inherited_assets_preserved=True, checks=checks, passed=False, visual_review="pending")
    try:
        run_godot("import", ["--headless", "--editor", "--import", "--quit"])
        uri = "res://"+city_path.relative_to(root).as_posix()
        river_finish = run.get("enabled", {}).get("river_finish")
        frontage = run.get("enabled", {}).get("frontage")
        mapped_crossings = run.get("enabled", {}).get("mapped_crossings")
        mapped_paving = run.get("enabled", {}).get("mapped_paving")
        mapped_woodland = run.get("enabled", {}).get("mapped_woodland")
        lane_markings = run.get("enabled", {}).get("lane_markings")
        bridge_finish = run.get("enabled", {}).get("bridge_finish")
        mapped_open_roofs = run.get("enabled", {}).get("mapped_open_roofs")
        mapped_grass = run.get("enabled", {}).get("mapped_grass")
        mapped_plaza = run.get("enabled", {}).get("mapped_plaza")
        scenery_batch = run.get("enabled", {}).get("scenery_batch")
        inspection_views = run.get("enabled", {}).get("inspection_views")
        if any((river_finish, frontage, mapped_crossings, mapped_paving, mapped_woodland, lane_markings, bridge_finish,
                 mapped_grass, scenery_batch, passages, inspection_views, mapped_open_roofs)):
            drive_path = output / "drive.json"
            run_godot("drive", ["--headless", "--fixed-fps", "60", "--script", "tests/godot_generator_drive.gd",
                                "--", uri, str(drive_path)])
            drive = read_json(drive_path)
            if drive.get("kind") != "MAP_GENERATOR_NATIVE_DRIVE" or drive.get("passed") is not True:
                raise ValueError("Native drive evidence is missing or failed.")
        elif data.get("terrain", {}).get("status") == "applied":
            run_godot("drive", ["--headless", "--script", "tests/godot_city_elevation_smoke.gd", "--", uri])
        else:
            run_godot("drive", ["--headless", "--script", "tests/godot_city_drive_smoke.gd", "--", "--city="+uri])
        if passages:
            run_godot("building_passages", ["--headless", "--fixed-fps", "60", "--script",
                                          "tests/godot_building_passages_smoke.gd", "--", uri])
        if city.get("urban_surfaces") and read_json(asset_path(city_path, city["urban_surfaces"])).get("placements"):
            run_godot("urban_surfaces", ["--headless", "--script", "tests/godot_urban_surfaces_smoke.gd", "--", uri])
        if city.get("terrain_sidewalks"):
            from tools.city_terrain_sidewalks import check_native
            check_native(run_godot("terrain_sidewalks", ["--headless", "--fixed-fps", "60", "--script",
                "tests/godot_terrain_sidewalks_smoke.gd", "--", uri]), city_path, city)
        if city.get("lamp_props"):
            from tools.city_lamp_props import check_native_support
            check_native_support(run_godot("fixture_support", [
                "--headless", "--script", "tests/godot_fixture_support_smoke.gd", "--", uri]), city_path, city)
        for field in ("graded_furniture", "graded_wayfinding"):
            if not city.get(field):
                continue
            from tools.city_lamp_props import check_native_support
            check_native_support(run_godot(field+"_support", [
                "--headless", "--script", "tests/godot_fixture_support_smoke.gd", "--", uri, field]),
                city_path, city, field)
        if river_finish:
            run_godot("river_finish", ["--headless", "--script", "tests/godot_landscape_smoke.gd", "--",
                                       "--city="+uri])
        for enabled, check in ((mapped_crossings, "crossing_integration"), (mapped_paving, "paving_integration"),
                               (mapped_woodland, "woodland_integration"), (lane_markings, "lane_integration"),
                               (bridge_finish, "bridge_finish_integration"), (mapped_grass, "grass_integration"),
                                (mapped_plaza, "plaza_integration"), (mapped_open_roofs, "open_roof_integration"),
                               (inspection_views, "inspection_integration"),
                               (run.get("enabled", {}).get("auto_frontage"), "frontage_integration")):
            if not enabled:
                continue
            run_godot(check, ["--headless", "--script",
                "tests/godot_building_integration_smoke.gd", "--", "--city="+uri])
        if any(run.get("enabled", {}).get(key) for key in
               ("extend_street_props", "lamp_props", "graded_furniture", "graded_wayfinding", "terrain_sidewalks")):
            label = "sidewalk_preservation" if run["enabled"].get("terrain_sidewalks") else "fixture_preservation"
            added = len(city.get("visual_layers", []))-len(old.get("visual_layers", []))
            run_godot(label, ["--headless", "--fixed-fps", "60", "--script",
                "tests/godot_generator_preservation.gd", "--",
                "res://"+source.relative_to(root).as_posix(), uri, str(output / (label+".json"))]+
                (["additive_surfaces"] if added > 0 else []))
            evidence = read_json(output / (label+".json"))
            if (evidence.get("kind") != "MAP_GENERATOR_INHERITED_VISUALS" or evidence.get("passed") is not True or
                    evidence.get("lighting_preserved") is not True or not evidence.get("inherited_meshes") or
                    evidence.get("added_reviewed_instances", 0) != added or added < 0):
                raise ValueError("Missing or failed native additive preservation evidence.")
        if any(run.get("enabled", {}).get(k) for k in ("tree_scale", "tree_structure", "tip_foliage", "resize_crowns", "tree_anatomy", "street_height")):
            run_godot("tree_scale", ["--headless", "--script", "tests/godot_natural_props_smoke.gd", "--",
                                   uri, "res://unused_headless_views.json", "res://work/unused_headless_captures"])
        center, size = data["ground"]["center"], data["ground"]["size"]
        extent = max(size[0], size[2])
        views = [dict(name="overview", position=[center[0], center[1]+extent*.7, center[2]+extent*.6],
                      target=[center[0], center[1], center[2]], fov=65)]
        views += [dict(camera, name=f"street_{i}") for i, camera in enumerate(city.get("design_views", [])[:2])]
        if inspection_views:
            views.extend(dict(camera, name=f"inspection_{i}") for i, camera in
                         enumerate(city["inspection_views"][len(old.get("inspection_views", [])):]))
        if passages:
            from tools.building_passages import camera_views
            views.extend(camera_views(data["building_passages"]))
        if frontage:
            from tools.city_design import street_camera
            report = read_json(asset_path(city_path, city["frontage"]))
            buildings = {b["id"]: b for b in data["buildings"]}
            for row in report["placements"][report["retained_walls"]:]:
                building = buildings[row["building_id"]]
                camera = street_camera(building, row["edge"], data["buildings"])
                if camera:
                    base = building["footprint"][row["edge"]][1]
                    camera["position"][1] = base+2.6
                    camera["target"][1] += base
                    views.append(dict(camera, name=f"frontage_{len(views):02}"))
            if len(views) == 1+min(2, len(city.get("design_views", []))):
                raise ValueError("No clear review camera for the new frontage.")
        if river_finish:
            # Aim at actual water, even when the midpoint of its bounding box is dry.
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            faces = data["water"]["triangles"]
            water = unary_union([Polygon([p[::2] for p in face]) for face in faces])
            point = water.representative_point()
            y = min(p[1] for face in faces for p in face)
            views.append(dict(name="river", position=[point.x+16, y+24, point.y+9],
                              target=[point.x, y, point.y], fov=60))
        if mapped_crossings:
            from tools.city_mapped_crossings import review_views
            report = read_json(asset_path(city_path, city["mapped_crossings"]))
            views.extend(review_views(report))
        for enabled, field, view_name in ((mapped_paving, "mapped_paving", "paving"),
                                          (mapped_grass, "mapped_grass", "grass"),
                                          (mapped_plaza, "mapped_plaza", "plaza")):
            if not enabled:
                continue
            from tools.city_mapped_paving import review_views
            report = read_json(asset_path(city_path, city[field]))
            views.extend(review_views(report, view_name, data))
        if mapped_woodland:
            from tools.city_mapped_woodland import review_views
            report = read_json(asset_path(city_path, city["mapped_woodland"]))
            views.extend(review_views(report))
        if lane_markings:
            from tools.city_lane_markings import review_views as lane_views
            report = read_json(asset_path(city_path, city["lane_markings"]))
            views.extend(lane_views(report))
        if bridge_finish:
            from tools.city_bridge_finish import review_views as bridge_views
            report = read_json(asset_path(city_path, city["bridge_finish"]))
            closeups = bridge_views(report)
            views.extend(closeups)
        if mapped_open_roofs:
            from tools.city_open_roofs import review_views as roof_views
            report = read_json(asset_path(city_path, city["mapped_open_roofs"]))
            views.extend(roof_views(report))
        if run.get("enabled", {}).get("extend_street_props") or any(
                row["stage"] == "lamp_props" and row["status"].startswith("applied")
                 for row in run.get("scenery_stages", [])):
            from tools.city_lamp_props import review_views as fixture_views
            fixtures = read_json(asset_path(city_path, city["lamp_props"]))
            views.extend(fixture_views(fixtures))
        if run.get("enabled", {}).get("terrain_sidewalks"):
            from tools.city_terrain_sidewalks import review_views as sidewalk_views
            sidewalk_report = read_json(asset_path(city_path, city["terrain_sidewalks"]))
            views.extend(sidewalk_views(sidewalk_report))
            added = [row for row in sidewalk_report["placements"] if "source_road_id" in row
                     and "adjacent_road" not in row["support"]]
            for index, item in enumerate(added[:2]):
                low, high = item["bounds_min"], item["bounds_max"]
                target = [(a+b)/2 for a, b in zip(low, high)]
                views.append(dict(name=f"sidewalk_{index}", fov=55, target=target,
                                  position=[target[0]+12, target[1]+10, target[2]+14]))
        from tools.city_graded_furniture import review_views as furniture_views
        from tools.city_graded_wayfinding import review_views as wayfinding_views
        for field, placement_views in (("graded_furniture", furniture_views), ("graded_wayfinding", wayfinding_views)):
            if any(row["stage"] == field and row["status"].startswith("applied")
                   for row in run.get("scenery_stages", [])):
                report = read_json(asset_path(city_path, city[field]))
                views.extend(placement_views(report))
        if run.get("enabled", {}).get("street_life"):
            from tools.city_street_life import review_views as storefront_views
            views.extend(storefront_views(read_json(asset_path(city_path, city["street_life"]))))
        # Include actual generated areas, rather than only the spawn neighborhood.
        if city.get("urban_surfaces"):
            added = read_json(asset_path(city_path, city["urban_surfaces"])).get("placements", [])
            buildings = {b["id"]: b for b in data["buildings"]}
            for i, item in enumerate(sorted(added, key=lambda p: -p["area_m2"])[:2]):
                low, high = item["bounds_min"], item["bounds_max"]
                target = [(a+b)/2 for a, b in zip(low, high)]
                building = buildings[item["building_id"]]
                roof = max(p[1] for p in building["footprint"])+building["height_m"]
                views.append(dict(name=f"urban_{i}", target=target,
                                  position=[high[0]+30, max(roof+20, target[1]+40), high[2]+35], fov=65))
        write_json(output / "views.json", views)
        for label, path in (("baseline", source), ("candidate", city_path)):
            run_godot(label, ["--fixed-fps", "60", "--rendering-method", "gl_compatibility",
                "--windowed", "--resolution", "1000x750",
                "--script", "tests/godot_city_elevation_capture.gd", "--",
                "res://"+path.relative_to(root).as_posix(), str(output / "views.json"), str(output / label)])
        # Keep the paired images available for diagnosis even if an approach fails.
        if bridge_finish:
            from tools.map_native_validation import run_bridge_drive
            run_bridge_drive(run_godot, "bridge_drive", uri, output, data)
            receipt["bridge_evidence"] = bridge_evidence(root, output, closeups)
        if receipt["runtime_sha256"] != runtime_state(root):
            raise ValueError("Shared runtime/material inputs changed during verification; verify again.")
        receipt["passed"] = True
    finally:
        write_json(output / "verification.json", receipt)
    return receipt


def publish_at_selected_path(source, city_path, city, receipt, godot, root):
    """Stage only new assets, import them, then publish the manifest at the original URI."""
    original = validate(source)
    layers = original.get("visual_layers", [])
    if not original["files"].items() <= city["files"].items() or any(
            original.get(key) != city.get(key) for key in ("map", "scene", "visual_overrides", "presentation")) or (
            city.get("visual_layers", [])[:len(layers)] != layers):
        raise ValueError("Stable-path publication only supports additive updates.")
    for relative in sorted(city["files"].keys() - original["files"].keys()):
        target = source.parent / relative
        if not target.resolve().is_relative_to(source.parent):
            raise ValueError("New asset would escape the selected package: "+relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".asset-", dir=target.parent) as directory:
            staged_asset = Path(directory) / target.name
            shutil.copyfile(asset_path(city_path, relative), staged_asset)
            try:
                os.link(staged_asset, target)
            except FileExistsError:
                if digest(target) != city["files"][relative]:
                    raise ValueError("Conflicting local asset: "+relative) from None
    result = subprocess.run([str(Path(godot).resolve()), "--path", str(root), "--headless", "--editor",
                             "--import", "--quit"], cwd=root, capture_output=True, text=True, timeout=240)
    if result.returncode or "ERROR:" in result.stdout+result.stderr:
        raise ValueError("Import at the selected path failed:\n"+(result.stdout+result.stderr)[-5000:])
    for relative, sha in city["files"].items():
        if digest(asset_path(source, relative)) != sha:
            raise ValueError("Installed asset changed during promotion: "+relative)
    with tempfile.TemporaryDirectory(prefix=".promote-", dir=source.parent) as directory:
        staged = Path(directory) / "city.json"
        staged.write_bytes(city_path.read_bytes())
        if (selected_manifest(root) != source or digest(source) != receipt["source_city_sha256"] or
                digest(staged) != receipt["candidate_sha256"] or runtime_state(root) != receipt["runtime_sha256"]):
            raise ValueError("Selection, candidate or runtime changed during promotion.")
        os.replace(staged, source)
    validate(source)


def promote(city_path, receipt_path, reviewed=False, root=ROOT, keep_selection=False, godot=None):
    if not reviewed:
        raise ValueError("Inspect identical-camera baseline/candidate captures, then pass --reviewed.")
    city_path = Path(city_path).resolve()
    city = validate(city_path)
    run = read_json(asset_path(city_path, city["iteration"]))
    receipt = read_json(receipt_path)
    if run.get("kind") == "CITY_ITERATION_STATE":
        raise ValueError("Historical expansion state has no current visual/native approval; build a fresh iteration candidate.")
    if run.get("enabled", {}).get("publish_expansion_sidewalks"):
        from tools.sidewalk_publication_iteration import check
        check(city_path, receipt_path, root)
    if (receipt.get("kind") != "CITY_ITERATION_VERIFICATION" or not receipt.get("passed") or
            receipt.get("candidate_sha256") != digest(city_path) or not receipt.get("checks") or
            not {"import", "drive", "baseline", "candidate"}.issubset({c.get("check") for c in receipt["checks"]}) or
            not all(c["passed"] for c in receipt["checks"]) or
            receipt.get("runtime_sha256") != runtime_state(root)):
        raise ValueError("Missing, stale or failed native verification; verify this candidate again.")
    if city.get("urban_surfaces") and read_json(asset_path(city_path, city["urban_surfaces"])).get("placements"):
        if not any(c.get("check") == "urban_surfaces" and c["passed"] for c in receipt["checks"]):
            raise ValueError("Native urban surface verification is missing.")
    if city.get("lamp_props") and not any(
            c.get("check") == "fixture_support" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native fixture support verification is missing.")
    if city.get("graded_furniture") and not any(
            c.get("check") == "graded_furniture_support" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native graded furniture support verification is missing.")
    if run.get("enabled", {}).get("river_finish") and not any(
            c.get("check") == "river_finish" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native river finish verification is missing.")
    if run.get("enabled", {}).get("mapped_crossings") and not any(
            c.get("check") == "crossing_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native crossing integration verification is missing.")
    if run.get("enabled", {}).get("mapped_paving") and not any(
            c.get("check") == "paving_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native mapped paving verification is missing.")
    if run.get("enabled", {}).get("mapped_woodland") and not any(
            c.get("check") == "woodland_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native mapped woodland verification is missing.")
    if run.get("enabled", {}).get("lane_markings") and not any(
            c.get("check") == "lane_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native lane marking verification is missing.")
    if city.get("graded_wayfinding") and not any(
            c.get("check") == "graded_wayfinding_support" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native graded wayfinding support verification is missing.")
    if run.get("enabled", {}).get("bridge_finish"):
        from tools.city_bridge_finish import review_views
        from tools.map_constrained_preservation import check_bridge_drive
        output = Path(receipt_path).parent
        views = review_views(read_json(asset_path(city_path, city["bridge_finish"])))
        if (not {"bridge_finish_integration", "bridge_drive"} <= {c.get("check") for c in receipt["checks"]} or
                receipt.get("framework_sha256") != framework_state(root)[0] or
                receipt.get("bridge_evidence") != bridge_evidence(root, output, views)):
            raise ValueError("Missing or stale native bridge finish verification.")
        check_bridge_drive(read_json(output/"bridge_drive.json"), read_json(asset_path(city_path, city["map"])))
    if run.get("enabled", {}).get("mapped_open_roofs") and not any(
            c.get("check") == "open_roof_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native open-roof visual integration verification is missing.")
    if run.get("enabled", {}).get("building_passages") and not any(
            c.get("check") == "building_passages" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native building passage drive and clearance verification is missing.")
    if run.get("enabled", {}).get("mapped_grass") and not any(
            c.get("check") == "grass_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native mapped grass verification is missing.")
    if run.get("enabled", {}).get("mapped_plaza") and not any(
            c.get("check") == "plaza_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native mapped plaza verification is missing.")
    if run.get("enabled", {}).get("inspection_views") and not any(
            c.get("check") == "inspection_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native inspection camera verification is missing.")
    if run.get("enabled", {}).get("auto_frontage") and not any(
            c.get("check") == "frontage_integration" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native automatic frontage integration verification is missing.")
    if city.get("terrain_sidewalks") and not any(
            c.get("check") == "terrain_sidewalks" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native mapped sidewalk verification is missing.")
    if run.get("enabled", {}).get("terrain_sidewalks") and not any(
            c.get("check") == "sidewalk_preservation" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native inherited sidewalk preservation verification is missing.")
    fixture_preservation = ("sidewalk_preservation" if run.get("enabled", {}).get("terrain_sidewalks")
                            else "fixture_preservation")
    if any(run.get("enabled", {}).get(key) for key in
           ("extend_street_props", "lamp_props", "graded_furniture", "graded_wayfinding")) and not any(
            c.get("check") == fixture_preservation and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native inherited fixture preservation verification is missing.")
    if any(run.get("enabled", {}).get(k) for k in ("tree_scale", "tree_structure", "tip_foliage", "resize_crowns", "tree_anatomy", "street_height")) and not any(
            c.get("check") == "tree_scale" and c["passed"] for c in receipt["checks"]):
        raise ValueError("Native double-width tree verification is missing.")
    source = selected_manifest(root)
    if ("res://"+source.relative_to(root).as_posix() != run["source_selection"] or
            digest(source) != run["source_city_sha256"] or
            receipt.get("source_city_sha256") != run["source_city_sha256"]):
        raise ValueError("Selection changed; rebuild from the newer selected package before promotion.")
    # Recheck directly before switching. Concurrent generation never chooses a stale candidate.
    if selected_manifest(root) != source or digest(source) != run["source_city_sha256"]:
        raise ValueError("Selection changed during promotion.")
    if keep_selection:
        if not godot or not any(run.get("enabled", {}).get(key)
                                for key in ("frontage", "mapped_crossings", "mapped_paving", "mapped_woodland",
                                            "lane_markings", "bridge_finish", "mapped_grass", "scenery_batch",
                                            "inspection_views")):
            raise ValueError("--keep-selection requires a supported additive iteration and --godot.")
        publish_at_selected_path(source, city_path, city, receipt, godot, root)
    else:
        select(city_path, root)
    installed = source if keep_selection else city_path
    receipt.update(visual_review="explicitly_reviewed", promoted_selection="res://"+installed.relative_to(root).as_posix())
    write_json(receipt_path, receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "build", "verify", "promote"))
    parser.add_argument("--city", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--godot", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--urban-surfaces", action="store_true")
    parser.add_argument("--street-props", action="store_true")
    parser.add_argument("--river-finish", action="store_true",
                        help="Style inherited mapped water only; keep base lighting, sky and geometry.")
    parser.add_argument("--frontage-plan", type=Path, help="Build a reviewed-plan frontage candidate only.")
    parser.add_argument("--auto-frontage", action="store_true", help="Find a bounded batch of commercial facade candidates.")
    parser.add_argument("--scenery-batch", action="store_true", help="Run supported additive scenery passes in order.")
    parser.add_argument("--review-report", type=Path, help="Write a new scenery batch review JSON, even when no candidate is built.")
    parser.add_argument("--mapped-crossings", action="store_true", help="Find and paint supported mapped crossings.")
    parser.add_argument("--mapped-paving", action="store_true", help="Finish mapped parking with explicit surface material.")
    parser.add_argument("--mapped-woodland", action="store_true", help="Place inferred trees within mapped woodland.")
    parser.add_argument("--lane-markings", metavar="PROFILE", help="Use an explicit regional one-way lane paint profile.")
    parser.add_argument("--bridge-finish", action="store_true", help="Fit decorative coping to existing bridge rails.")
    parser.add_argument("--passage-plan", type=Path, help="Resolve building passages from a source-pinned local plan.")
    parser.add_argument("--inspection-plan", type=Path, help="Append named F7 views from a source-pinned local plan.")
    parser.add_argument("--inspection-captures", type=Path, help="Plan named F7 views from a verification views.json file.")
    parser.add_argument("--inspection-view", nargs=2, action="append", metavar=("CAPTURE_NAME", "VIEW_TITLE"),
                        help="Select and name a capture in the inspection plan; repeat for multiple views.")
    parser.add_argument("--mapped-grass", action="store_true", help="Finish explicitly mapped grass on existing terrain.")
    parser.add_argument("--keep-selection", action="store_true",
                        help="Promote supported scenery at the existing path; requires --godot.")
    parser.add_argument("--extend-street-props", action="store_true",
                        help="Explicit street-slot continuation; retain all inherited fixture assets/records.")
    parser.add_argument("--terrain-sidewalks", action="store_true",
                         help="Only mapped-width sidewalk overlays on exported DEM ground; preserve unrelated content.")
    parser.add_argument("--publish-expansion-sidewalks", action="store_true",
                        help="Publish a fresh added-road plan on the current expanded selection, with dedicated native proof.")
    parser.add_argument("--expansion-parent", type=Path)
    parser.add_argument("--sidewalk-plan", type=Path)
    parser.add_argument("--tree-scale", action="store_true", help="Explicit reviewed revision-six tree migration, with fresh coverage.")
    parser.add_argument("--tree-structure", action="store_true", help="Refine revision-seven roots/leaders without changing foliage.")
    parser.add_argument("--tip-foliage", action="store_true", help="Add bounded leaf sprays around reviewed branch tips.")
    parser.add_argument("--resize-crowns", action="store_true", help="Double crown width and height with explicit clearance review.")
    parser.add_argument("--tree-anatomy", action="store_true", help="Rebuild tapering wood under reviewed crowns without stretching stems.")
    parser.add_argument("--street-height", action="store_true", help="Reduce the maximum street-tree height; preserve shorter and park trees.")
    parser.add_argument("--reviewed", action="store_true")
    args = parser.parse_args()
    if args.inspection_captures or args.inspection_view:
        if args.command != "plan" or not args.inspection_captures or not args.inspection_view:
            parser.error("--inspection-captures and --inspection-view must be used together with plan")
    if args.review_report and (args.command != "build" or not args.scenery_batch or args.review_report.exists()):
        parser.error("--review-report requires a new JSON file and build --scenery-batch")
    if args.command == "plan":
        if not args.output or args.output.exists():
            parser.error("plan requires a new --output JSON file")
        source = args.city or selected_manifest()
        result = (inspection_plan_from_captures(source, args.inspection_captures, args.inspection_view)
                  if args.inspection_captures else plan(source))
        write_json(args.output, result)
    elif args.command == "build":
        if not args.output:
            parser.error("build requires --output")
        result = build(args.output, args.urban_surfaces, args.street_props, tree_scale=args.tree_scale,
                       tree_structure=args.tree_structure, tip_foliage=args.tip_foliage,
                       resize_crowns=args.resize_crowns, tree_anatomy=args.tree_anatomy,
                        street_height=args.street_height, extend_street_props=args.extend_street_props,
                         terrain_sidewalks=args.terrain_sidewalks,
                         publish_expansion_sidewalks=args.publish_expansion_sidewalks,
                          expansion_parent=args.expansion_parent, sidewalk_plan=args.sidewalk_plan,
                           river_finish=args.river_finish, frontage_plan=args.frontage_plan,
                           mapped_crossings=args.mapped_crossings, mapped_paving=args.mapped_paving,
                           mapped_woodland=args.mapped_woodland, lane_markings=args.lane_markings,
                           bridge_finish=args.bridge_finish, mapped_grass=args.mapped_grass,
                           auto_frontage=args.auto_frontage, scenery_batch=args.scenery_batch,
                           passage_plan=args.passage_plan, inspection_plan=args.inspection_plan)
        if args.review_report:
            args.review_report.parent.mkdir(parents=True, exist_ok=True)
            with args.review_report.open("x", encoding="utf-8") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            print(f"Batch review: {args.review_report}")
        for stage in result.get("scenery_stages", []):
            reason = stage.get("reason", "").split(": [", 1)[0]
            print(f"{stage['stage']}: {stage['status']}" + (f" — {reason}" if reason else ""))
        if result["candidate_created"]:
            print("Candidate built; review required:", result["build_review_required"])
        else:
            print("No candidate needed: no new supported scenery was found.")
    elif args.command == "verify":
        if not args.city or not args.godot or not args.output:
            parser.error("verify requires --city, --godot and --output")
        verification(args.city, args.godot, args.output)
        print("Native checks passed. Inspect baseline/candidate captures before promotion.")
    else:
        if not args.city or not args.receipt:
            parser.error("promote requires --city and --receipt")
        promote(args.city, args.receipt, args.reviewed, keep_selection=args.keep_selection, godot=args.godot)
        print("Published reviewed iteration. Reload/restart the game.")


if __name__ == "__main__":
    main()

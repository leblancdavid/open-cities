"""Plan/build a generic offline city finish with persistent building-template choices."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np

from tools.building_templates import classify, fingerprint, generate, registry, stable_key, template_signature
from tools.city_design import road_front, street_camera, run as design_city
from tools.city_package import asset_path, digest, validate
from tools.city_scenery_batch import validate_pass_limit
from tools.reconstruct import ROOT, export_gltf, read_json, write_json


def prop_catalog():
    catalog = read_json(ROOT / "config/prop_kits.json")
    if catalog.get("schema_version") != 1 or not isinstance(catalog.get("kits"), dict):
        raise ValueError("Unsupported shared prop catalog.")
    for spec in catalog["kits"].values():
        if type(spec.get("version")) is not int or spec["version"] < 1 or not spec.get("placement"):
            raise ValueError("Shared prop kits require a version and placement contract.")
        for field in ("owner", "runtime", "visual"):
            relative = spec.get(field)
            if relative is not None:
                path = asset_path(ROOT / "project.godot", relative)
                if not path.is_file() or relative.startswith(("cities/", "work/")):
                    raise ValueError("Prop kits must reference existing shared framework owners.")
    return catalog


def profile(path=ROOT / "config/city_pipeline.json"):
    p = read_json(path)
    if p.get("schema_version") != 1 or not isinstance(p.get("seed"), str) or not p["seed"]:
        raise ValueError("Unsupported city pipeline profile.")
    if type(p.get("maximum_buildings")) is not int or not 1 <= p["maximum_buildings"] <= 256:
        raise ValueError("Invalid pipeline building budget.")
    if type(p.get("architecture_triangle_budget")) is not int or not 1000 <= p["architecture_triangle_budget"] <= 2000000:
        raise ValueError("Invalid pipeline triangle budget.")
    if p.get("backdrop") not in ("none", "basin"):
        raise ValueError("Choose an explicit backdrop policy.")
    known = set(read_json(ROOT / "config/city_pipeline.json")["stages"])
    optional = {"terrain_sidewalks", "scenery_batch"}
    if not isinstance(p.get("stages"), dict) or set(p["stages"])-known or not known-optional <= set(p["stages"]) or any(
            type(v) is not bool for v in p["stages"].values()):
        raise ValueError("Pipeline stages must explicitly enable/disable the known adapters.")
    # Older frozen recipes cannot accidentally enable a newly introduced opt-in stage.
    for name in optional:
        p["stages"].setdefault(name, False)
    if "scenery_passes" in p:
        validate_pass_limit(p["scenery_passes"])
    if p.get("lane_markings") is not None:
        from tools.city_lane_markings import load_profile
        load_profile(p["lane_markings"])
    return p


def load_choices(path, seed):
    if path is None:
        return {}
    data = read_json(path)
    if data.get("schema_version") != 1 or data.get("kind") != "CITY_PIPELINE_PLAN" or data.get("seed") != seed:
        raise ValueError("Previous choices must be a matching-seed pipeline plan.")
    rows = data.get("buildings")
    if not isinstance(rows, list) or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Previous choices require unique feature IDs.")
    return {row["id"]: row for row in rows}


def plan(city_path, profile_path=ROOT / "config/city_pipeline.json", registry_path=None, state_path=None,
         overrides_path=None, *, scenery_batch=False):
    city_path = Path(city_path)
    city = validate(city_path)
    cfg = profile(profile_path)
    if scenery_batch:
        cfg["stages"]["scenery_batch"] = True
    catalog = registry(registry_path) if registry_path else registry()
    old = load_choices(state_path, cfg["seed"])
    overrides = read_json(overrides_path) if overrides_path else dict(schema_version=1, buildings={})
    if overrides.get("schema_version") != 1 or not isinstance(overrides.get("buildings"), dict):
        raise ValueError("Invalid per-feature overrides.")
    data = read_json(asset_path(city_path, city["map"]))
    terrain_state = None
    if data.get("terrain", {}).get("status") == "applied":
        from tools.terrain_elevation import load_city_state, state_record
        elevation, support = load_city_state(city_path)
        terrain_state = state_record(elevation, support)
    old_terrain = read_json(state_path).get("terrain_state") if state_path else None
    if old_terrain:
        if terrain_state is None:
            raise ValueError("Previous choices require DEM terrain; acquire the expansion with --terrain-state <previous city.json>.")
        for key in ("origin_lon_lat", "vertical_origin_m", "spacing_m"):
            if terrain_state[key] != old_terrain[key]:
                raise ValueError("Terrain expansion reference changed; reuse --terrain-state <previous city.json>.")
        inherited = elevation.get("inheritance", {}).get("previous_support_sha256")
        if terrain_state["support_sha256"] != old_terrain["support_sha256"] and inherited != old_terrain["support_sha256"]:
            raise ValueError("Expansion omitted inherited terrain support; acquire with --terrain-state <previous city.json>.")
    ids = {b["id"] for b in data["buildings"]}
    unknown = set(overrides["buildings"])-ids
    if unknown:
        raise ValueError("Override IDs absent from source map: "+", ".join(sorted(unknown)))
    protected = {e.get("building_id") for e in city["visual_overrides"]}
    claimed = {n for e in city["visual_overrides"] for n in e["original_visual_names"]}
    scene_path = asset_path(city_path, city["scene"])
    nodes = [n.get("name") for n in read_json(scene_path)["nodes"]] if scene_path.suffix == ".gltf" else []
    passage_review = {identity: row["reason"] for row in data.get("skipped", [])
                      for identity in row.get("affected_buildings", [])}
    decisions = []
    for b in sorted(data["buildings"], key=lambda b: b["id"]):
        archetype, evidence = classify(b.get("properties", {}))
        row = dict(id=b["id"], source_feature_sha256=fingerprint(b), archetype=archetype,
                   observed_archetype=archetype,
                   evidence=evidence, classification_basis="mapped_tags" if evidence else "unknown_use",
                   source_height_m=b["height_m"], source_height_basis=b.get("height_source"),
                   observed_roof_shape=b.get("properties", {}).get("roof:shape"),
                   status="review_required", reason="",
                   footprint_sha256=hashlib.sha256(json.dumps(b["footprint"], separators=(",", ":")).encode()).hexdigest())
        override = overrides["buildings"].get(b["id"], {})
        previous = old.get(b["id"])
        if previous:
            for key in ("surface_materials", "surface_material_signatures"):
                if key in previous:
                    row[key] = copy.deepcopy(previous[key])
        if not isinstance(override, dict) or set(override)-{"action", "archetype", "variant", "front_edge", "note"}:
            raise ValueError("Unsupported feature override fields.")
        if override.get("action", "generate") not in ("preserve", "generate"):
            raise ValueError("Unknown feature action.")
        if b["id"] in protected:
            if previous:
                # Preserve provenance of an existing asset, not permission to
                # regenerate it from today's template/material definitions.
                for key in ("archetype", "variant", "template", "template_sha256", "front_edge", "applied",
                            "choice_basis", "classification_basis", "design_note"):
                    if key in previous:
                        row[key] = copy.deepcopy(previous[key])
            row.update(status="preserved", protected_override=True,
                       reason="Existing reviewed/generated visual override takes precedence.")
        elif override.get("action") == "preserve":
            row.update(status="preserved", reservation=True,
                       reason=override.get("note", "Explicitly reserved for reconstruction."))
        elif previous and previous.get("reservation") and not override:
            row.update(status="preserved", reservation=True, reason=previous["reason"])
        elif previous and previous.get("protected_override") and not override:
            row["reason"] = "Previous reviewed override is absent; reattach it through the package adapter before generation."
        elif any(name.startswith(re.sub(r"[^A-Za-z0-9_]", "_", b["id"])+"_inferred_") for name in claimed):
            row.update(status="preserved", reason="Source render nodes are already claimed.")
        elif "passage_ground_triangles" in b:
            row.update(status="preserved", reason="Blockout wings and overhead passage are resolved by the source structure adapter.")
        elif b["id"] in passage_review:
            row["reason"] = passage_review[b["id"]]
        elif catalog["archetypes"][archetype]["status"] == "preserve":
            row.update(status="preserved", reason="Source-only/open-roof geometry intentionally retained, not a missing enclosed template.")
        elif data.get("terrain", {}).get("status") == "applied":
            row["reason"] = "Elevation-aware foundation/template adapter requires review; source grounded blockout retained."
        else:
            if override.get("archetype"):
                row.update(archetype=override["archetype"], classification_basis="manual_override",
                           design_note=override.get("note", ""))
            elif (previous and not override and previous.get("variant") and
                  previous.get("classification_basis") in ("manual_override", "previous_manual_override") and
                  previous.get("observed_archetype") == archetype):
                row.update(archetype=previous["archetype"], classification_basis="previous_manual_override",
                           design_note=previous.get("design_note", ""))
            if row["archetype"] not in catalog["archetypes"]:
                raise ValueError("Unknown archetype override: "+row["archetype"])
            spec = catalog["archetypes"][row["archetype"]]
            if spec["status"] != "available":
                row.update(status="preserved" if spec["status"] == "preserve" else "review_required",
                           reason="; ".join(spec.get("needs", ["No executable template."])))
            elif (previous and previous.get("variant") and previous["archetype"] != row["archetype"] and not override):
                row["reason"] = "Mapped classification changed; review the previous template choice."
            else:
                variants = spec["variants"][:]
                requested = override.get("variant") or (previous or {}).get("variant")
                if requested:
                    variants = [v for v in variants if v["id"] == requested]
                else:
                    variants.sort(key=lambda v: stable_key(cfg["seed"], b["id"], v["id"]))
                # Keep mapped roofs separate from inferred choices; changed evidence needs review.
                roof = b.get("properties", {}).get("roof:shape")
                if roof and not override.get("variant"):
                    if roof in ("flat", "gabled", "gable", "hipped", "hip"):
                        roof = {"gabled": "gable", "hipped": "hip"}.get(roof, roof)
                        variants = [v for v in variants if v.get("roof", "flat") == roof]
                    else:
                        variants = []
                failures = []
                for variant in variants:
                    try:
                        signature = template_signature(variant)
                        if (previous and previous.get("variant") and not override.get("variant") and
                                previous.get("template_sha256") != signature):
                            raise ValueError("Template definition changed or prior signature is missing; "
                                             "review and explicitly approve a variant override.")
                        same_footprint = previous and previous.get("footprint_sha256") == row["footprint_sha256"]
                        front = override.get("front_edge", previous.get("front_edge") if same_footprint else None)
                        if front is None:
                            front = road_front(b, data["roads"])
                        geometry, report = generate(b, variant, front)
                        triangles = report["triangles"] if variant["generator"] == "lowrise" else report["quality"]["triangles"]
                        safe_id = re.sub(r"[^A-Za-z0-9_]", "_", b["id"])
                        names = ([f"{safe_id}_inferred_wall_{i}" for i in range(len(b["footprint"]))]+
                                 [f"{safe_id}_inferred_roof_{i}" for i in range(len(b["collision_triangles"]))])
                        if any(nodes.count(name) != 1 for name in names):
                            raise ValueError("Source visual naming is not supported by the package adapter.")
                        row.update(status="ready", reason="Bounded inferred template; source envelope/collision retained.",
                                    variant=variant["id"], template=copy.deepcopy(variant), front_edge=front,
                                    template_sha256=signature,
                                   triangles=triangles, original_visual_names=names,
                                   choice_basis="manual_override" if override else "previous_state" if requested else "stable_feature_id")
                        break
                    except (ValueError, KeyError, IndexError) as error:
                        failures.append(f"{variant['id']}: {error}")
                if row["status"] != "ready":
                    row["reason"] = ("; ".join(failures) if failures else
                                     "No compatible pinned/requested variant or mapped roof template; review required.")
        decisions.append(row)
    # Keep previously applied choices first when a bounded expanded build runs out of budget.
    ready = sorted([r for r in decisions if r["status"] == "ready"],
                   key=lambda r: (not old.get(r["id"], {}).get("applied", False), stable_key(cfg["seed"], r["id"], "budget")))
    count, total = 0, 0
    for row in ready:
        if count >= cfg["maximum_buildings"] or total+row["triangles"] > cfg["architecture_triangle_budget"]:
            if old.get(row["id"], {}).get("applied", False):
                raise ValueError("Current budget cannot retain all previously applied building choices.")
            row.update(status="deferred", reason="Architecture budget reached; increase the profile budget or split the map.")
        else:
            count += 1
            total += row["triangles"]
    result = dict(schema_version=1, kind="CITY_PIPELINE_PLAN", source_city_sha256=digest(city_path),
                source_map_sha256=digest(asset_path(city_path, city["map"])), seed=cfg["seed"],
                source_georeference=copy.deepcopy(city.get("georeference")),
                registry=catalog, prop_kits=prop_catalog(), profile=cfg, buildings=decisions, architecture_triangles=total,
                policy="Observed tags are evidence, template/style choices are inferred. Existing overrides win. No runtime generation.",
                removed_feature_ids=sorted(set(old)-ids),
                source_import_skips=copy.deepcopy(data.get("skipped", [])),
                source_import_warnings=copy.deepcopy(data.get("source_warnings", [])),
                  network_used=False)
    if terrain_state:
        result["terrain_state"] = terrain_state
    from tools.surface_policy import capture_choices
    return capture_choices(city, result)


def copy_package(source_path, destination):
    city = validate(source_path)
    destination.mkdir(parents=True)
    for relative in city["files"]:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(source_path, relative), target)
    write_json(destination / "city.json", city)
    return destination / "city.json"


def protect_original(original_path, candidate_path, stage):
    """Refinement adapters may change new assets, never reviewed source assets/layers."""
    original, candidate = validate(original_path), validate(candidate_path)
    for relative, sha in original["files"].items():
        if candidate["files"].get(relative) == sha:
            continue
        if relative != candidate["attribution"]:
            raise ValueError("Adapter would modify protected source asset: "+relative)
        new_relative = "pipeline_attribution/"+stage+".md"
        new_path = candidate_path.parent / new_relative
        new_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(candidate_path.parent / relative, new_path)
        shutil.copyfile(asset_path(original_path, relative), candidate_path.parent / relative)
        candidate["files"][relative] = sha
        candidate["files"][new_relative] = digest(new_path)
        candidate["attribution"] = new_relative
    if candidate["visual_overrides"][:len(original["visual_overrides"])] != original["visual_overrides"]:
        raise ValueError("Adapter would change protected visual overrides.")
    if any(layer not in candidate.get("visual_layers", []) for layer in original.get("visual_layers", [])):
        raise ValueError("Adapter would replace a protected source visual layer.")
    write_json(candidate_path, candidate)
    validate(candidate_path)


def build(city_path, output, profile_path=ROOT / "config/city_pipeline.json", registry_path=None,
          state_path=None, overrides_path=None, godot=None, *, scenery_batch=False):
    city_path, output = Path(city_path), Path(output)
    original = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Pipeline output must be new and separate.")
    choices = plan(city_path, profile_path, registry_path, state_path, overrides_path, scenery_batch=scenery_batch)
    cfg = choices["profile"]
    data = read_json(asset_path(city_path, original["map"]))
    stages = []
    stages.append(dict(stage="source_geometry",
                       status="review_required" if choices["source_import_skips"] or choices["source_import_warnings"] else "validated",
                       reason="Source importer omissions are retained in choices.json, never hidden by template generation."))
    terrain_applied = data.get("terrain", {}).get("status") == "applied"
    stages.append(dict(stage="terrain_elevation", status="review_required",
                       reason=("DEM terrain/collision retained. Foundation engineering, provider datum and legacy finish adapters require review."
                               if terrain_applied else "No DEM terrain applied; existing flat/inferred source profile retained.")))
    legacy_street_stages = {"streets", "finish", "vegetation", "mapped_scenery", "occupancy",
                            "street_life", "water", "bicycle_racks"}
    bulk_enabled = cfg["stages"]["scenery_batch"]
    blocked_legacy_stages = legacy_street_stages if terrain_applied or bulk_enabled else set()
    for name in sorted(blocked_legacy_stages):
        if cfg["stages"].get(name):
            stages.append(dict(stage=name, status="review_required",
                               reason=("Legacy street adapter deferred in additive batch mode; inherited assets retained."
                                       if bulk_enabled else
                                       "Legacy flat-ground adapter deferred on DEM terrain; inherited assets retained.")))
    # Python-only intermediate packages need no Godot imports. Never alter the saved selection.
    with tempfile.TemporaryDirectory(prefix="open_corners_pipeline_") as temp:
        work = Path(temp)
        current = city_path
        index = 0

        def stage(name, runner):
            nonlocal current, index
            if name in blocked_legacy_stages:
                return False
            index += 1
            destination = work / f"{index:02d}_{name}"
            try:
                runner(current, destination)
                protect_original(city_path, destination / "city.json", f"{index:02d}_{name}")
            except ValueError as error:
                stages.append(dict(stage=name, status="review_required", reason=str(error)))
                return False
            current = destination / "city.json"
            stages.append(dict(stage=name, status="applied"))
            return True

        ready = [r for r in choices["buildings"] if r["status"] == "ready"]
        regular = [dict(building_id=r["id"], style=r["template"]["style"], front_edge=r["front_edge"])
                   for r in ready if r["template"]["generator"] == "regularized"]
        street_claimed = any(any(n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])
                             for e in original["visual_overrides"])
        road_ids = [r["id"] for r in data["roads"] if not terrain_applied and not r.get("is_bridge") and
                    np.allclose(np.asarray(r["centerline"])[:, 1], .025, atol=.005)]
        architecture_plan = dict(schema_version=1, buildings=regular)
        if (cfg["stages"]["streets"] and "streets" not in blocked_legacy_stages and not street_claimed
                and road_ids and Path(original["scene"]).suffix == ".gltf"):
            architecture_plan["streets"] = dict(road_ids=road_ids,
                                               settings=dict(sidewalk_width_m=2, frontage_paving_m=3))
        if regular or architecture_plan.get("streets"):
            path = work / "architecture_plan.json"
            write_json(path, architecture_plan)
            if not stage("architecture_and_streets", lambda source, dest: design_city(source, path, dest, True)):
                raise ValueError("Preflighted architecture stage failed: "+stages[-1]["reason"])
        lookup = {b["id"]: b for b in data["buildings"]}
        lowrise = [r for r in ready if r["template"]["generator"] == "lowrise"]
        if lowrise:
            next_path = copy_package(current, work / "lowrise")
            city = validate(next_path)
            for row in lowrise:
                geometry, report = generate(lookup[row["id"]], row["template"], row["front_edge"])
                safe = hashlib.sha256(row["id"].encode()).hexdigest()[:20]
                folder = next_path.parent / "templates" / safe
                folder.mkdir(parents=True)
                export_gltf(geometry, folder / "building.gltf",
                            batch_prefixes={role+"_": role for role in ("wall", "trim", "plinth", "window", "door", "sign", "roof")})
                write_json(folder / "design.json", report)
                (folder / "ATTRIBUTION.md").write_text(
                    "Original inferred low-rise shell and opaque facade overlays. Source footprint/maximum "
                    "height retained; roof, openings and use styling are not reconstruction.\n", encoding="utf-8")
                relative = "templates/"+safe
                for asset in folder.iterdir():
                    city["files"][relative+"/"+asset.name] = digest(asset)
                b = lookup[row["id"]]
                entry = dict(building_id=row["id"], scene=relative+"/building.gltf",
                             attribution=relative+"/ATTRIBUTION.md",
                             original_visual_names=row["original_visual_names"],
                             translation=[report["source_center_xz"][0], 0, report["source_center_xz"][1]],
                             inferred=["Original low-rise template; roof, openings and styling inferred."])
                camera = street_camera(b, row["front_edge"], data["buildings"])
                if camera:
                    entry["inspection_camera"] = camera
                city["visual_overrides"].append(entry)
            write_json(next_path, city)
            protect_original(city_path, next_path, "lowrise")
            current = next_path
            stages.append(dict(stage="lowrise_templates", status="applied"))
        for row in ready:
            row["applied"] = True
        city = validate(current)
        has_streets = any(any(n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])
                          for e in city["visual_overrides"])
        if cfg["stages"]["finish"] and has_streets and not city.get("presentation"):
            from tools.city_finish import run as finish
            stage("finish", lambda source, dest: finish(source, dest, acknowledge=True))
        if cfg["stages"]["vegetation"] and not validate(current).get("vegetation") and "finish/report.json" in validate(current)["files"]:
            from tools.city_vegetation import run as vegetation
            stage("vegetation", lambda source, dest: vegetation(source, dest))
        if cfg["stages"]["mapped_scenery"] and not validate(current).get("scenery"):
            city = validate(current)
            if "sources/source_layout.geojson" in city["files"] and has_streets:
                from tools.city_scenery import plan as scenery_plan, apply as scenery_apply
                review = work / "scenery_review"
                try:
                    review_data = scenery_plan(current, review)
                    selections = [dict(id=c["id"], kind=c["kind"]) for c in review_data["candidates"] if c["basis"] == "mapped"]
                    if selections:
                        approval = work / "mapped_policy.json"
                        write_json(approval, dict(schema_version=1, plan_sha256=digest(review / "plan.json"),
                                                 reviewer="Explicit pipeline mapped-only policy; not visual survey or user review.",
                                                 selections=selections))
                        stage("mapped_scenery", lambda source, dest: scenery_apply(source, review / "plan.json", approval, dest))
                    else:
                        stages.append(dict(stage="mapped_scenery", status="not_applicable", reason="No eligible mapped areas; gaps never auto-approved."))
                except ValueError as error:
                    stages.append(dict(stage="mapped_scenery", status="review_required", reason=str(error)))
        if cfg["stages"]["occupancy"] and validate(current).get("scenery") and not validate(current).get("occupancy"):
            if godot:
                from tools.city_occupancy import build as occupancy
                stage("occupancy", lambda source, dest: occupancy(source, dest, godot))
            else:
                stages.append(dict(stage="occupancy", status="review_required", reason="Provide --godot for offline shared-car export."))
        if cfg["stages"]["street_life"] and has_streets and not validate(current).get("street_life"):
            from tools.city_street_life import build as street_life
            stage("street_life", lambda source, dest: street_life(source, dest, require_displays=False))
        elif cfg["stages"]["street_life"] and original.get("street_life") and ready:
            from tools.city_street_life import extend_displays
            new_ids = {r["id"] for r in ready}
            stage("storefront_extension", lambda source, dest: extend_displays(source, dest, eligible_ids=new_ids))
        if cfg["stages"]["bicycle_racks"] and not validate(current).get("furniture_extension"):
            from tools.city_finish import extend_furniture
            stage("bicycle_racks", extend_furniture)
        if cfg["stages"]["urban_surfaces"]:
            from tools.city_urban_surfaces import build as urban_surfaces
            stage("urban_surfaces", urban_surfaces)
        if (cfg["stages"]["terrain_sidewalks"] and not bulk_enabled
                and not validate(current).get("terrain_sidewalks")):
            from tools.city_terrain_sidewalks import build as terrain_sidewalks
            if stage("terrain_sidewalks", terrain_sidewalks):
                stages[-1].update(status="review_required",
                    reason="Mapped-width visual sidewalk tiles only; inspect skipped evidence, gaps and native support before review.")
        if cfg["stages"]["water"] and data.get("water") and validate(current).get("presentation"):
            presentation = read_json(asset_path(current, validate(current)["presentation"]))
            if not presentation.get("landscape"):
                from tools.city_atmosphere import build as atmosphere
                stage("water", lambda source, dest: atmosphere(source, dest, backdrop=cfg["backdrop"]))
        if cfg["stages"]["surface_materials"]:
            from tools.surface_policy import automatic_plan
            from tools.city_surface_materials import run as apply_surfaces
            templates = {r["id"]: r["template"] for r in ready}
            try:
                surface_plan, surface_reviews, _ = automatic_plan(
                    current, templates, cfg["seed"], {r["id"]: r for r in choices["buildings"]},
                    cfg.get("surface_material_policy"))
                if surface_plan["selections"]:
                    path = work / "surface_plan.json"
                    write_json(path, surface_plan)
                    stage("surface_materials", lambda source, dest: apply_surfaces(source, path, dest))
                else:
                    present = any(e.get("surface_materials") for e in validate(current)["visual_overrides"])
                    stages.append(dict(stage="surface_materials", status="preserved" if present else "not_applicable",
                                       reason="Inherited selections retained; no eligible new templates."))
                if surface_reviews:
                    stages.append(dict(stage="surface_materials", status="review_required",
                                       reason="; ".join(r["building_id"]+": "+r["reason"] for r in surface_reviews)))
            except ValueError as error:
                stages.append(dict(stage="surface_materials", status="review_required", reason=str(error)))
        # The existing dedicated adapters still require reviewed plans/relationships.
        stages.append(dict(stage="mapped_controls_and_entrance_connections", status="review_required",
                           reason="Existing controls/connections preserved; automatic association adapter not yet implemented."))
        if bulk_enabled:
            from tools.city_scenery_batch import build as build_scenery
            limit = cfg.get("scenery_passes", 1)
            rounds, applied = [], set()
            for index in range(1, limit+1):
                destination = work / f"scenery_batch_{index}"
                passes, added = build_scenery(current, destination, lane_profile=cfg.get("lane_markings"))
                rounds.append(dict(index=index, applied=sorted(added), passes=passes))
                if not added:
                    break
                protect_original(city_path, destination / "city.json", "scenery_batch")
                current = destination / "city.json"
                applied.update(added)
            stop_reason = "pass_limit_reached" if added else "no_new_scenery"
            stages.append(dict(stage="scenery_batch", status="review_required",
                               reason="Review applied scenery and the final per-adapter evidence and budget limits.",
                               passes=passes, applied=sorted(applied), pass_limit=limit, attempted_passes=len(rounds),
                               stop_reason=stop_reason, prior_rounds=rounds[:-1]))
        current = copy_package(current, work / "final")
        city = validate(current)
        run_id = choices["source_city_sha256"][:12]
        folder = current.parent / "pipeline" / run_id
        if folder.exists():
            raise ValueError("Pipeline run metadata already exists in source; choose a new source/recipe.")
        folder.mkdir(parents=True)
        # Glazing is opt-in only for new templates, never a reviewed reconstruction.
        presentation = read_json(asset_path(current, city["presentation"])) if city.get("presentation") else None
        if cfg["stages"]["glazing"] and presentation:
            glazing = read_json(ROOT / "config/architectural_glazing.json")
            presentation.setdefault("architectural_glazing", glazing["render"])
            new_ids = {r["id"] for r in ready if r["archetype"] != "parking_structure"}
            for entry in city["visual_overrides"]:
                if entry.get("building_id") in new_ids:
                    entry["glazing_materials"] = ["window", "door"]
            write_json(folder / "presentation.json", presentation)
            city["presentation"] = f"pipeline/{run_id}/presentation.json"
            stages.append(dict(stage="glazing", status="applied" if new_ids else "preserved"))
        for path in folder.iterdir():
            city["files"][f"pipeline/{run_id}/"+path.name] = digest(path)
        write_json(current, city)
        if cfg["stages"]["scenery_materials"]:
            # Run after glazing/new-template annotations exist. Only the explicit
            # retrofit command may microfinish inherited building overrides.
            from tools.scenery_materials import build as finish_scenery
            destination = work / "scenery_materials_final"
            try:
                coverage = finish_scenery(current, destination, inherited_scenes=set(original["files"]))
                protect_original(city_path, destination / "city.json", "scenery_materials")
                current = destination / "city.json"
                city = validate(current)
                stages.append(dict(stage="scenery_materials",
                                   status="review_required" if coverage["review_required"] else "applied",
                                   reason="Material coverage audited; unknown roles require a shared semantic recipe.",
                                   counts=coverage["counts"]))
                # Pipeline metadata is published alongside the protected final
                # package; source folder now belongs to the validated copy.
                folder = current.parent / "pipeline" / run_id
            except ValueError as error:
                stages.append(dict(stage="scenery_materials", status="review_required", reason=str(error)))
        if cfg["stages"]["ground_finish"] and city.get("scenery_finish"):
            from tools.ground_finish import build as finish_ground
            destination = work / "ground_finish_final"
            try:
                inherited = set(original["files"]) if original.get("scenery_finish") else set()
                ground_report = finish_ground(current, destination, inherited_scenes=inherited)
                protect_original(city_path, destination / "city.json", "ground_finish")
                current = destination / "city.json"
                city = validate(current)
                folder = current.parent / "pipeline" / run_id
                stages.append(dict(stage="ground_finish",
                                   status="applied" if ground_report["changed_surfaces"] or ground_report["paving"] else "preserved",
                                   reason="Quiet ground finishes and surface-preserving, junction-aligned paving."))
            except ValueError as error:
                stages.append(dict(stage="ground_finish", status="review_required", reason=str(error)))
        represented = {s["stage"] for s in stages}
        fields = dict(finish="presentation", vegetation="vegetation", mapped_scenery="scenery",
                       occupancy="occupancy", street_life="street_life", bicycle_racks="furniture_extension",
                       terrain_sidewalks="terrain_sidewalks")
        for name, enabled in cfg["stages"].items():
            if name in represented or (bulk_enabled and name == "terrain_sidewalks"):
                continue
            already = bool(original.get(fields.get(name, "")))
            if name == "water" and original.get("presentation"):
                already = bool(read_json(asset_path(city_path, original["presentation"])).get("landscape"))
            if name == "streets":
                already = street_claimed
            stages.append(dict(stage=name, status="disabled" if not enabled else "preserved" if already else
                               "applied" if name == "streets" and architecture_plan.get("streets") else "not_applicable",
                               reason="Existing capability retained or no supported input for this adapter."))
        from tools.surface_policy import capture_choices
        choices = capture_choices(city, choices)
        write_json(folder / "choices.json", choices)
        review_queue = [dict(kind="building", feature_id=r["id"], status=r["status"], reason=r["reason"])
                        for r in choices["buildings"] if r["status"] in ("review_required", "deferred")]
        review_queue += [dict(kind="removed_feature", feature_id=feature_id, status="review_required",
                              reason="Previously tracked feature is absent; review source removal or ID migration.")
                         for feature_id in choices["removed_feature_ids"]]
        review_queue += [dict(kind="stage", stage=s["stage"], status=s["status"], reason=s.get("reason", ""))
                         for s in stages if s["status"] == "review_required"]
        report = dict(schema_version=1, kind="CITY_PIPELINE_BUILD", stages=stages,
                      review_queue=review_queue, review_required=bool(review_queue),
                      source_city_sha256=choices["source_city_sha256"],
                      choices=f"pipeline/{run_id}/choices.json",
                      network_used=False, collision_changed=False,
                      policy="Inference is not reconstruction. Review queue entries remain blockouts or protected overrides.")
        write_json(folder / "report.json", report)
        (folder / "ATTRIBUTION.md").write_text(
            "Original generic template/finish pipeline. Observed map tags and inferred choices are "
            "separate in choices.json. No new imagery, reconstruction rights or public-access claims.\n", encoding="utf-8")
        for path in folder.iterdir():
            city["files"][f"pipeline/{run_id}/"+path.name] = digest(path)
        city["pipeline"] = f"pipeline/{run_id}/report.json"
        city["redistribution_approved"] = False
        city["name"] = original["name"].split(" / ")[0]+" / automatic template finish"
        city["credits"] = city.get("credits", "")+"\nOriginal generic inferred templates; see pipeline choices and review queue."
        write_json(current, city)
        from tools.city_coverage import publish as publish_coverage
        coverage_folder = f"pipeline/{run_id}/detail_coverage"
        publish_coverage(current, coverage_folder)
        protect_original(city_path, current, "final")
        validate(current)
        # Copy only a validated final package; optional failed stages are never published.
        copy_package(current, output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "build"])
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/city_pipeline.json")
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--overrides", type=Path)
    parser.add_argument("--godot", type=Path)
    parser.add_argument("--scenery-batch", action="store_true", help="Enable all supported additive scenery passes.")
    args = parser.parse_args()
    if args.command == "plan":
        if args.output.exists():
            raise ValueError("Plan output must be new.")
        result = plan(args.city, args.profile, args.registry, args.state, args.overrides,
                      scenery_batch=args.scenery_batch)
        write_json(args.output, result)
        from collections import Counter
        print("Template plan:", dict(Counter(r["status"] for r in result["buildings"])))
    else:
        result = build(args.city, args.output, args.profile, args.registry, args.state, args.overrides, args.godot,
                       scenery_batch=args.scenery_batch)
        print("Pipeline built:", args.output, [(s["stage"], s["status"]) for s in result["stages"]])


if __name__ == "__main__":
    main()

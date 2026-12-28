"""Isolated native gates for generator packages; never approve or select a map."""
import json
import math
from pathlib import Path
import shutil
import subprocess

from tools.city_package import asset_path, digest, validate
from tools.map_generator import atomic_json, signature
from tools.map_native_resources import copy_snapshot, inspect_snapshot
from tools.map_drive_routes import seam_routes
from tools.reconstruct import ROOT, read_json

SCRIPTS = ("godot_building_candidate_smoke.gd", "godot_building_integration_smoke.gd",
           "godot_constrained_preservation.gd", "godot_large_scene_import.gd",
           "godot_building_passages_smoke.gd",
           "godot_city_elevation_capture.gd", "godot_generator_drive.gd", "godot_generator_preservation.gd",
           "godot_fixture_support_smoke.gd", "godot_terrain_sidewalks_smoke.gd")
VERIFIER_FILES = ("tools/map_native_validation.py", "tools/map_native_resources.py", "tools/map_drive_routes.py",
                  "tools/map_legacy_roofs.py", "tools/map_passage_preservation.py",
                  "tools/map_design_preservation.py",
                   "tools/map_terrain_migration_archive.py",
                   "tools/map_rendering_preservation.py",
                   "tools/map_paving_preservation.py", "tools/paving_uv.py", "tools/ground_finish.py",
                   "tools/map_ground_finish_archive.py", "tools/map_base_material_preservation.py",
                   "tools/map_bridge_finish_preservation.py", "tools/city_bridge_finish.py", "config/ground_finish.json",
                    "tools/map_facade_relief_preservation.py", "tools/city_facade_relief.py",
                    "tools/map_window_shade_preservation.py", "tools/city_building_details.py",
                    "tools/map_urban_surface_preservation.py",
                    "tools/map_typography_preservation.py", "tools/city_typography.py", "tools/city_wayfinding.py",
                    "tools/map_frontage_preservation.py", "tools/city_frontage.py", "config/frontage_styles.json",
                    "tools/map_lamp_preservation.py", "tools/lamp_props.py", "config/lamp_props.json",
                    "tools/map_bicycle_rack_preservation.py",
                    "tools/map_intersection_preservation.py", "tools/street_network.py",
                    "tools/map_pedestrian_preservation.py", "tools/city_pedestrian.py",
                    "tools/map_riverfront_preservation.py", "tools/city_riverfront.py",
                    "tools/map_street_life_preservation.py", "tools/city_street_life.py",
                    "tools/map_occupancy_preservation.py", "tools/city_occupancy.py", "tools/export_parked_cars.gd",
                    "tools/map_scenery_preservation.py",
                    "tools/map_vegetation_preservation.py", "tools/city_vegetation.py",
                    "tools/map_natural_preservation.py", "tools/embedded_geometry.py", "tools/natural_props.py",
                    "tools/natural_bulk.py", "config/natural_planting.json",
                    "tools/natural_tree_scale.py", "tools/natural_planting.py", "tools/natural_street_height.py",
                    "tools/city_intersections.py", "tools/gltf_mesh.py", "tools/sign_lettering.py",
                    "tools/regularized_building.py", "config/scenery_materials.json",
                   "tools/scenery_materials.py",
                   "tools/map_refined_terrain_preservation.py", "tools/terrain_surface.py",
                   "tools/map_layout.py",
                  "tools/map_source_baseline.py",
                   "tools/map_glazing_preservation.py", "tools/city_glazing.py",
                   "tools/map_landscape_preservation.py", "tools/city_atmosphere.py",
                   "tools/map_approved_overrides.py", "tools/building_candidate.py",
                  "tools/map_traffic_preservation.py", "tools/city_traffic_data.py", "tools/road_metadata.py",
                   "tools/map_constrained_preservation.py", "tools/terrain_conform.py",
                   "tools/river_layout.py", "tools/bridge_approaches.py",
                  "tools/map_terrain_coverage.py",
                  "tools/map_roof_additions.py", "tools/city_open_roofs.py", "config/open_roofs.json",
                   "tools/map_expansion.py", "tools/map_expansion_build.py", "tools/city_coverage.py",
                  "tools/visual_primitives.py", "tools/reconstruct.py", "tools/building_templates.py",
                  "tools/city_scenery.py",
                  "tools/terrain_elevation.py", "tools/map_generator.py", "tools/city_package.py",
                  "tools/map_reviewed_preservation.py", "tools/city_elevation.py",
                  "tools/map_finish_preservation.py", "tools/city_pipeline.py", "tools/surface_policy.py",
                  "tools/city_finish.py", "tools/city_lamp_props.py", "tools/placement_surfaces.py",
                  "tools/fixture_continuation.py",
                  "tools/city_terrain_sidewalks.py", "tools/city_design.py", "tools/city_urban_surfaces.py",
                  "config/terrain_sidewalks.json",
                  "tools/map_sidewalk_preservation.py",
                  "tools/terrain_shading.py",
                  "tools/city_sidewalk_expansion.py", "tools/sidewalk_expansion_publication.py",
                  "tools/sidewalk_publication_iteration.py", "tools/city_iterate.py",
                  "tools/map_iteration_preservation.py", "tools/map_bridge_publication.py",
                  "tools/mapillary_discover.py", "config/mapillary.json",
                  "config/placement_support.json",
                  "config/map_generator.json", "config/terrain.json", "tools/building_passages.py")


def check_glazing_visuals(visuals, expansion):
    glazing = expansion.get("reviewed_preservation", {}).get("finish_contracts", {}).get("glazing")
    if glazing and visuals.get("glazing_surfaces") != {
            row["building_id"]: row["surfaces"] for row in glazing["slots"]}:
        raise ValueError("Missing or changed native glazing shader surface evidence.")


DETAIL_LAYERS = {"facade_relief": ("triangles", "facade relief"), "window_shades": ("surfaces", "window shades"),
                 "bridge_finish": ("native", "bridge rail coping"),
                 "urban_surfaces": ("triangles", "urban aprons"), "typography": ("triangles", "lettering"),
                 "frontage": ("surfaces", "frontage"), "lamp_props": ("surfaces", "unlit lamps"),
                 "furniture_extension": ("triangles", "bicycle racks"), "intersections": ("native", "intersections"),
                 "street_life": ("surfaces", "street-life layers"), "occupancy": ("surfaces", "parked vehicles"),
                 "scenery": ("surfaces", "reviewed scenery ground"), "vegetation": ("native", "planter vegetation"),
                 "natural_planting": ("native", "park trees and bank clusters"),
                 "approved_overrides": ("native", "approved building overrides")}
CAPTURE_FIELDS = {field: label for field, (_, label) in DETAIL_LAYERS.items()} | {
    "ground_finish": "base ground materials",
    "pedestrian": "pedestrian approaches", "riverfront": "riverfront landscaping", "landscape": "landscape"}


def layer_proof(expansion, field):
    return expansion.get("reviewed_preservation", {}).get("finish_contracts", {}).get(field, {})


def check_detail_layers(visuals, expansion):
    ground = layer_proof(expansion, "ground_finish").get("native")
    if ground and signature(visuals.get("ground_finish")) != signature(ground):
        raise ValueError("Missing or changed native base ground material evidence.")
    landscape = layer_proof(expansion, "landscape")
    if landscape and signature(visuals.get("landscape")) != signature(landscape["native"]):
        raise ValueError("Missing or changed native landscape evidence.")
    for field, (measure, label) in DETAIL_LAYERS.items():
        proof = layer_proof(expansion, field)
        identity = "building_id" if field in ("facade_relief", "window_shades", "urban_surfaces", "approved_overrides") else "scene"
        if proof and signature(visuals.get(field)) != signature({row[identity]: row[measure] for row in proof["bindings"]}):
            raise ValueError("Missing or changed native "+label+" evidence.")


def check_matched_views(receipt_path, receipt, views, prefix, label, *, paired=True):
    artifacts = receipt["artifacts"]
    sides = ("baseline", "candidate") if paired else ("candidate",)
    if ("views.json" not in artifacts or any(
            f"{side}/{view['name']}.png" not in artifacts for view in views for side in sides) or
            [view for view in read_json(receipt_path.parent/"views.json") if view["name"].startswith(prefix)] != views):
        raise ValueError("Missing or changed matched "+label+" camera evidence.")


def check_rack_support(text, expansion):
    records = [json.loads(line.partition(": ")[2]) for line in text.splitlines()
               if line.startswith("BICYCLE_RACK_SUPPORT: ")]
    expected = {row["scene"]: len(row["feet"]) for row in layer_proof(expansion, "furniture_extension")["bindings"]}
    if (len(records) != 1 or records[0].get("kind") != "EXPORTED_BICYCLE_RACK_SUPPORT" or
            records[0].get("passed") is not True or records[0].get("failures") != [] or
            records[0].get("feet") != expected):
        raise ValueError("Missing or changed native bicycle rack foot support evidence.")
    return records[0]


def check_rendering_repairs(visuals, expansion, inherited_map):
    repair = expansion.get("reviewed_preservation", {}).get("finish_contracts", {}).get("rendering_repairs")
    if repair:
        from collections import Counter
        if (("meshes" in repair and visuals.get("repaired_normals") != Counter(row["mesh"] for row in repair["meshes"])) or
                visuals.get("repaired_collision_faces") != {
                    "RoadCollision": len(inherited_map["ground_collision_faces"]),
                    "MappedRoadDecks": len(inherited_map["road_collision_faces"])}):
            raise ValueError("Missing or changed native repaired terrain normal/collision evidence.")
        if "paving_uv" in repair and visuals.get("paving_uv") != {
                "surfaces": 1, "matched_witnesses": repair["paving_uv"]["witness_count"]}:
            raise ValueError("Missing or changed native active paving UV evidence.")
        if "paving_uv" in repair and visuals.get("new_asphalt_finish") != expansion.get("paving_asphalt_added", []):
            raise ValueError("Missing or changed native matched-asphalt presentation evidence.")


def verifier_state(root):
    return signature({p: digest(root / p) for p in VERIFIER_FILES})


def runtime_files(root):
    paths = [root / "project.godot"]
    paths += [root / "config" / name for name in ("surface_materials.json", "scenery_materials.json")]
    paths += [root / "tests" / name for name in SCRIPTS]
    paths += [p for folder in ("game", "assets") for p in (root / folder).rglob("*")
              if p.is_file() and p.suffix not in (".import", ".uid")]
    # surface_materials.save_texture authors these settings alongside the
    # packed maps. Godot's defaults change mipmaps, alpha and normal channels.
    settings = [p.with_suffix(".png.import") for p in (root / "assets/materials/surfaces").glob("*.png")]
    if any(not p.is_file() for p in settings):
        raise ValueError("Missing authored surface texture import settings.")
    paths += settings
    if any(p.is_symlink() for p in paths):
        raise ValueError("Native runtime snapshot cannot contain symlinks.")
    if len(paths) > 10000 or sum(p.stat().st_size for p in paths) > 512*1024*1024:
        raise ValueError("Native runtime snapshot exceeds its file/byte budget.")
    return {p.relative_to(root).as_posix(): digest(p) for p in sorted(paths)}


def preservation(parent, candidate):
    from tools.map_finish_preservation import FIELDS, GROUND_FIELDS, ROAD_PAINT_FIELDS, missing_finish_reports
    from tools.map_design_preservation import FIELDS as DESIGN_FIELDS
    from tools.map_terrain_migration_archive import FIELD as TERRAIN_MIGRATION
    from tools.map_rendering_preservation import FIELD as RENDERING_REPAIRS
    from tools.map_typography_preservation import FIELDS as LETTERING_FIELDS

    old, city = validate(parent), validate(candidate)
    if missing_finish_reports(parent, old) or missing_finish_reports(candidate, city):
        raise ValueError("Active scenery lost its owning finish report.")
    if city.get("terrain_sidewalks"):
        active = read_json(asset_path(candidate, city["terrain_sidewalks"]))
        if "expansion_publication" in active:
            from tools.sidewalk_expansion_publication import check_publication
            # Exact original expanded city view; the dedicated checker has
            # already proved every added row, scene byte and descriptor delta.
            city = check_publication(parent, candidate, city)
    from tools.map_roof_additions import check_publication as check_roof_publication
    city = check_roof_publication(parent, candidate, city)
    if any(city["files"].get(key) != value for key, value in old["files"].items()):
        raise ValueError("Expansion candidate changed inherited assets.")
    report = read_json(asset_path(candidate, city["expansion"]))
    if report.get("parent_manifest_sha256") != digest(parent):
        raise ValueError("Expansion parent lineage does not match.")
    before, after = [read_json(asset_path(path, data["map"])) for path, data in ((parent, old), (candidate, city))]
    if old.get("traffic_data"):
        from tools.map_traffic_preservation import check_preserved as check_traffic
        check_traffic(parent, candidate, old, city, before, after, report.get("traffic_preservation"))
    elif city.get("traffic_data") or report.get("traffic_preservation"):
        raise ValueError("Unexpected traffic archive adoption during expansion.")
    from tools import map_source_baseline as baseline
    if not baseline.generator_owned(parent, old):
        if report.get("source_baseline") != baseline.inventory(parent, old, before):
            raise ValueError("Source-backed static baseline inventory is missing or changed.")
    elif report.get("source_baseline"):
        raise ValueError("Unexpected source-baseline adoption for a generator-owned parent.")
    from tools import map_constrained_preservation as constrained
    if constrained.active(before):
        constrained.check_preserved(parent, candidate, old, city, before, after,
                                    report.get("constrained_preservation"))
    elif report.get("constrained_preservation"):
        raise ValueError("Unexpected inherited constrained-support preservation inventory.")
    for key in ("buildings", "roads", "traffic_controls", "ground_collision_faces", "road_collision_faces", "skipped"):
        if after.get(key, [])[:len(before.get(key, []))] != before.get(key, []):
            raise ValueError("Inherited map/collision prefix changed: "+key)
    from tools import map_legacy_roofs as legacy_roofs
    legacy = legacy_roofs.inventory(parent, old, before)
    if report.get("legacy_roof_preservation") != legacy:
        raise ValueError("Inherited legacy roof preservation inventory is missing or changed.")
    if legacy:
        from tools.map_expansion import features, source_paths
        legacy_roofs.check_sources(legacy, features(read_json(asset_path(candidate, source_paths(city)[0]))))
        if legacy_roofs.inventory(candidate, city, after) != legacy:
            raise ValueError("Inherited legacy roof ownership or blockout inventory changed.")
        legacy_roofs.check_added_paving(before, after)
    from tools.map_layout import open_structure_review
    omitted_roofs = sorted(row["id"] for row in before.get("skipped", [])
                           if row == open_structure_review(row["id"]))
    if omitted_roofs:
        expected = dict(retained_source_ids=omitted_roofs, geometry_generated=False,
                        review_required=True,
                        basis="Unchanged archived sources and exact inherited omission records; not roof geometry.")
        if report.get("open_structure_preservation") != expected:
            raise ValueError("Inherited open-structure omission inventory is missing or changed.")
        from tools.map_expansion import features, source_evidence, source_paths
        sources = [features(read_json(asset_path(path, source_paths(package)[0])))
                   for path, package in ((parent, old), (candidate, city))]
        built = {row["source_feature_id"] for row in after["buildings"]}
        for identity in omitted_roofs:
            if (identity in built or any(identity not in source for source in sources) or
                    source_evidence(sources[0][identity]) != source_evidence(sources[1][identity])):
                raise ValueError("Inherited open-structure source evidence or omission changed: "+identity)
    if (old.get("building_passages") != city.get("building_passages") or
            before.get("building_passages", []) != after.get("building_passages", [])):
        raise ValueError("Inherited building passage records or overhead collision changed.")
    from tools import map_passage_preservation as blocked_passages
    blocked_passages.check_preserved(parent, candidate, old, city, before, after,
                                     report.get("blocked_passage_preservation"))
    for key in ("spawn", "spawn_yaw", "georeference", "config"):
        if before[key] != after[key]:
            raise ValueError("Inherited map frame changed: "+key)
    for key in ("visual_overrides", "visual_layers"):
        if old.get(key, []) != city.get(key, []):
            raise ValueError("Inherited reviewed descriptors changed: "+key)
    static_fields = GROUND_FIELDS | ROAD_PAINT_FIELDS | DESIGN_FIELDS | {"presentation", "mapped_woodland", "inspection_views",
                                                         "mapped_open_roofs", "glazing", TERRAIN_MIGRATION,
                                                           RENDERING_REPAIRS, "ground_finish"} | DETAIL_LAYERS.keys() | LETTERING_FIELDS
    if (any(old.get(key) != city.get(key) for key in static_fields) or
            any(bool(old.get(key)) != bool(city.get(key)) for key in ("pipeline", "terrain_sidewalks", "iteration"))):
        raise ValueError("Inherited finish contract reference changed.")
    if any(old.get(key) for key in FIELDS | {"visual_overrides", "visual_layers"}):
        from tools.map_expansion_build import policy
        from tools.map_reviewed_preservation import check_additions, inventory
        if report.get("reviewed_preservation") != inventory(parent, old, before):
            raise ValueError("Reviewed preservation inventory is missing or changed.")
        # Recheck final bytes against all inherited reservations, including
        # wind-displaced crowns, even when the collision prefix is intact.
        check_additions(report["reviewed_preservation"], after["road_collision_faces"][len(before["road_collision_faces"]):],
                        after["buildings"][len(before["buildings"]):], policy()["minimum_building_clearance_m"])
        contracts = report["reviewed_preservation"].get("finish_contracts")
        if contracts:
            from tools.map_finish_preservation import check_preserved
            check_preserved(parent, candidate, old, city, before, after, contracts)
            paving = contracts.get("rendering_repairs", {}).get("paving_uv")
            if paving:
                from tools.map_paving_preservation import check_asphalt_continuation
                check_asphalt_continuation(candidate, city, report, paving)
    if old.get("scenery_finish"):
        prior = read_json(asset_path(parent, old["scenery_finish"]))["assignments"]
        current = read_json(asset_path(candidate, city["scenery_finish"]))["assignments"]
        for row in prior:
            expected = dict(row, scene=city["scene"]) if row["scope"] == "base" else row
            if expected not in current:
                raise ValueError("Inherited scenery material choice changed.")
    a, b = [read_json(asset_path(path, data["scene"])) for path, data in ((parent, old), (candidate, city))]
    for key in ("nodes", "meshes", "materials", "accessors", "bufferViews", "buffers"):
        if b.get(key, [])[:len(a.get(key, []))] != a.get(key, []):
            raise ValueError("Inherited glTF prefix changed: "+key)


def camera_plan(data, reviewed=()):
    center, size = data["ground"]["center"], data["ground"]["size"]
    extent = max(size[0], size[2], 40)
    overview_y = data.get("overview", {}).get("center", center)[1]
    highest = max(overview_y, *data.get("terrain_height_range", [overview_y]))
    views = [dict(name="overview", position=[center[0], highest+extent*.7, center[2]+extent*.6],
                  target=[center[0], overview_y, center[2]], fov=65, near=extent*.003),
             dict(name="spawn", position=[data["spawn"][0]+15, data["spawn"][1]+12, data["spawn"][2]+18],
                  target=data["spawn"], fov=65)]
    for item in sorted(reviewed, key=lambda r: r["id"])[:4]:
        low, high = item["bounds_min"], item["bounds_max"]
        target = [(a+b)/2 for a, b in zip(low, high)]
        span = max(3, *(b-a for a, b in zip(low, high)))
        views.append(dict(name="reviewed_"+item["id"].replace("/", "_"), target=target, fov=60,
                          position=[target[0]+span*1.3, target[1]+span*.7, target[2]+span*1.2]))
    if data.get("building_passages"):
        from tools.building_passages import camera_views
        views.extend(camera_views(data["building_passages"][:4]))
    return views


def capture_plan(candidate, city, expansion):
    """Derive the same camera list for capture and receipt inspection."""
    from tools.bridge_approaches import review_views as join_views

    reviewed = (expansion or {}).get("reviewed_preservation", {}).get("instances", [])
    data = read_json(asset_path(candidate, city["map"]))
    views = camera_plan(data, reviewed)
    views.extend(join_views(data))
    if city.get("mapped_crossings"):
        from tools.city_mapped_crossings import review_views
        views.extend(review_views(read_json(asset_path(candidate, city["mapped_crossings"]))))
    if city.get("lane_markings"):
        from tools.city_lane_markings import review_views as lane_views
        views.extend(lane_views(read_json(asset_path(candidate, city["lane_markings"]))))
    for field, name in (("mapped_paving", "paving"), ("mapped_grass", "grass"), ("mapped_plaza", "plaza")):
        if city.get(field):
            from tools.city_mapped_paving import review_views as ground_views
            views.extend(ground_views(read_json(asset_path(candidate, city[field])), name, data))
    if city.get("mapped_woodland"):
        from tools.city_mapped_woodland import review_views as woodland_views
        views.extend(woodland_views(read_json(asset_path(candidate, city["mapped_woodland"]))))
    views.extend(dict(name=f"inspection_{index:02}", position=view["position"], target=view["target"],
                      fov=view["fov"]) for index, view in enumerate(city.get("inspection_views", [])))
    if expansion and "design_views" in city:
        from tools.map_design_preservation import capture_views
        views.extend(capture_views(city))
    if expansion:
        views.extend(expansion.get("blocked_passage_preservation", {}).get("capture_views", []))
        for field in CAPTURE_FIELDS:
            views.extend(layer_proof(expansion, field).get("capture_views", []))
    if city.get("street_life") and not (expansion and layer_proof(expansion, "street_life")):
        from tools.city_street_life import review_views as storefront_views
        views.extend(storefront_views(read_json(asset_path(candidate, city["street_life"]))))
    if city.get("bridge_finish") and not (expansion and layer_proof(expansion, "bridge_finish")):
        from tools.city_bridge_finish import review_views as bridge_views
        views.extend(bridge_views(read_json(asset_path(candidate, city["bridge_finish"]))))
    if city.get("lamp_props") and not expansion:
        from tools.city_lamp_props import review_views as fixture_views
        views.extend(fixture_views(read_json(asset_path(candidate, city["lamp_props"]))))
    if city.get("graded_furniture"):
        from tools.city_graded_furniture import review_views as furniture_views
        views.extend(furniture_views(read_json(asset_path(candidate, city["graded_furniture"]))))
    if city.get("graded_wayfinding"):
        from tools.city_graded_wayfinding import review_views as wayfinding_views
        views.extend(wayfinding_views(read_json(asset_path(candidate, city["graded_wayfinding"]))))
    if city.get("terrain_sidewalks"):
        from tools.city_terrain_sidewalks import review_views as sidewalk_views
        active = read_json(asset_path(candidate, city["terrain_sidewalks"]))
        views.extend(sidewalk_views(active))
        if "expansion_publication" in active:
            count = active["expansion_publication"]["retained_tiles"]
            extra = [dict(id="new_sidewalk/"+row["anchor_id"],
                          bounds_min=row["bounds_min"], bounds_max=row["bounds_max"])
                     for row in active["placements"][count:][:2]]
            views += camera_plan(data, extra)[2:]
    return views


def valid_seam_result(seam, candidates):
    selected = next((row for row in candidates if row["id"] == seam.get("route_id")), None)
    cases = seam.get("cases", [])
    return (seam.get("kind") == "MAP_GENERATOR_NATIVE_DRIVE" and seam.get("passed") is True and
            seam.get("status") == "passed" and selected is not None and
            seam.get("path_kind", "straight") == selected.get("path_kind", "straight") and
            len(cases) == 2 and {case.get("reverse") for case in cases} == {False, True} and
            all(type(case.get("reverse")) is bool and
                case.get("passed") is True and case.get("road_join_crossed") is True and
                case.get("terrain_seam_crossed") is True and case.get("airborne_frames") == 0 and
                case.get("off_road_frames") == 0 and case.get("contacts") is False and case.get("resets") == 0 and
                type(case.get("driven_m")) in (int, float) and math.isfinite(case["driven_m"]) and
                case["driven_m"] >= selected["length_m"] and
                type(case.get("maximum_lateral_error_m")) in (int, float) and
                0 <= case["maximum_lateral_error_m"] <= .75 for case in cases))


def drive_seam_groups(routes, output, uri, run):
    """Require native evidence for each planned side; never hide a failed side behind another."""
    summary = dict(kind="MAP_GENERATOR_SEAM_COVERAGE", passed=False, status="review_required",
                   coverage=routes["coverage"], groups=[], cases=[],
                   uncovered_boundaries=routes["uncovered_boundaries"],
                   required_groups=[group["id"] for group in routes["coverage_groups"]])
    try:
        groups = routes["coverage_groups"]
        if (routes["status"] != "planned" or not groups or
                len(groups) > routes["limits"]["maximum_boundary_groups"]):
            summary["reason"] = routes.get("reason", "Mapped boundary coverage exceeds the bounded native budget.")
            return summary
        for index, group in enumerate(groups):
            folder = output / "seams" / group["id"]
            folder.mkdir(parents=True)
            candidates = [row for row in routes["candidates"] if row["id"] in group["candidate_ids"]]
            plan = dict(routes, candidates=candidates, coverage_groups=[group])
            atomic_json(folder / "seam_routes.json", plan)
            run("seam_drive" if index == 0 else "seam_drive_"+group["id"],
                ["--headless", "--fixed-fps", "60", "--script", "res://tests/godot_generator_drive.gd",
                 "--", uri, str(folder / "seam_drive.json"), str(folder / "seam_routes.json")])
            seam = read_json(folder / "seam_drive.json")
            summary["groups"].append(dict(id=group["id"], result=seam))
            summary["cases"] += [dict(case, boundary=group["boundary"], route_id=seam.get("route_id"))
                                 for case in seam.get("cases", [])]
            if not valid_seam_result(seam, candidates):
                summary["status"] = "review_required" if seam.get("status") == "review_required" else "failed"
                summary["reason"] = "Missing/failed native evidence for boundary: "+group["id"]
                return summary
        summary.update(passed=True, status="passed")
        return summary
    finally:
        atomic_json(output / "seam_drive.json", summary)


def valid_seam_coverage(routes, seam):
    groups = routes["coverage_groups"]
    results = seam.get("groups", [])
    if (routes["status"] != "planned" or not groups or routes["search_truncated"] or
            len(groups) > routes["limits"]["maximum_boundary_groups"] or
            seam.get("kind") != "MAP_GENERATOR_SEAM_COVERAGE" or seam.get("passed") is not True or
            seam.get("status") != "passed" or seam.get("required_groups") != [row["id"] for row in groups] or
            [row.get("id") for row in results] != [row["id"] for row in groups] or
            seam.get("uncovered_boundaries") != routes["uncovered_boundaries"]):
        return False
    return all(valid_seam_result(result.get("result", {}), [
        row for row in routes["candidates"] if row["id"] in group["candidate_ids"]])
        for group, result in zip(groups, results))


def snapshot_inventory(candidate, parent):
    """Keep independent readback obligations for both copies of inherited scenes."""
    city, large = inspect_snapshot(candidate)
    batches = {"cities/candidate/"+key: record for key, record in large.items()}
    if parent:
        _, inherited = inspect_snapshot(parent)
        batches.update({"cities/parent/"+key: record for key, record in inherited.items()})
    return city, batches


def import_project(project, batches, run):
    """Let the editor discover only one new large glTF per cold import process."""
    config = project / "project.godot"
    original = config.read_bytes()
    args = ["--headless", "--editor", "--import", "--quit"]
    pending = {}
    try:
        for index, relative in enumerate(sorted(batches)):
            staged = project.parent / f"pending_{index}.gltf"
            (project / relative).rename(staged)
            pending[relative] = staged
        # A cold project resolves its custom theme before font imports exist.
        bootstrap = original.decode("utf-8")
        config.write_text("\n".join(line for line in bootstrap.splitlines()
                                    if not line.startswith("theme/custom="))+"\n", encoding="utf-8")
        run("bootstrap_import", args)
        config.write_bytes(original)
        for index, relative in enumerate(sorted(batches)):
            pending[relative].rename(project / relative)
            del pending[relative]
            run(f"large_import_{index:02}", args)
    finally:
        if config.read_bytes() != original:
            config.write_bytes(original)
        for relative, staged in pending.items():
            staged.rename(project / relative)
    run("import", args)


def check_large_scenes(output, batches):
    expected = {"res://"+name: dict(sha256=row["sha256"], meshes=row["meshes"])
                for name, row in batches.items()}
    path = output / "large_scenes.json"
    if not path.is_file() or signature(read_json(path)) != signature(expected):
        raise ValueError("Missing or changed native large scene readback.")


def check_large_receipt(output, receipt, batches, views, paired):
    labels = ["bootstrap_import", *(f"large_import_{i:02}" for i in range(len(batches))), "import", "large_scenes"]
    expected = [dict(check=label, log=label+".log", exit_code=0, passed=True) for label in labels]
    required = {"large_scenes.json", "views.json", *(item["log"] for item in expected)}
    for side in (("baseline", "candidate") if paired else ("candidate",)):
        required.update(f"{side}/{view['name']}.png" for view in views)
    if (signature(receipt.get("large_scenes")) != signature(batches) or
            signature(receipt.get("checks", [])[:len(expected)]) != signature(expected) or
            not required <= receipt.get("artifacts", {}).keys() or
            not (output/"views.json").is_file() or signature(read_json(output/"views.json")) != signature(views)):
        raise ValueError("Missing or changed large scene inventory, imports or capture evidence.")
    check_large_scenes(output, batches)


def check_inherited_visuals(visuals, old, city, expansion, inherited_map):
    count = len(old["visual_overrides"])+len(old.get("visual_layers", []))
    added = len(city.get("visual_layers", []))-len(old.get("visual_layers", []))
    colliders = visuals.get("inherited_building_colliders")
    meshes = visuals.get("inherited_meshes")
    if (visuals.get("kind") != "MAP_GENERATOR_INHERITED_VISUALS" or visuals.get("passed") is not True or
            visuals.get("failures") != [] or type(meshes) is not int or meshes < 1 or
            type(colliders) is not int or colliders != len(inherited_map["buildings"]) or
            type(visuals.get("reviewed_instances")) is not int or visuals["reviewed_instances"] != count or
            visuals.get("lighting_preserved") is not True or added < 0 or
            type(visuals.get("added_reviewed_instances", 0)) is not int or
            visuals.get("added_reviewed_instances", 0) != added):
        raise ValueError("Missing/failed native inherited visual preservation evidence.")
    check_glazing_visuals(visuals, expansion)
    check_detail_layers(visuals, expansion)
    check_rendering_repairs(visuals, expansion, inherited_map)


def bridge_gate(data, expansion, *, has_coping=False):
    from tools.bridge_approaches import inventory as approach_joins

    if expansion is None:
        return "bridge_drive" if approach_joins(data) or has_coping else None
    if expansion.get("constrained_preservation") and any(r.get("is_bridge") for r in data["roads"]):
        return "inherited_bridge_drive"
    return None


def run_bridge_drive(run, label, uri, output, data):
    from tools.map_constrained_preservation import check_bridge_drive

    path = output/(label+".json")
    run(label, ["--headless", "--fixed-fps", "60", "--script",
                "res://tests/godot_constrained_preservation.gd", "--", uri, str(path)])
    if not path.is_file():
        raise ValueError("Missing native bridge drive report: "+str(path))
    return check_bridge_drive(read_json(path), data)


def candidate_data(candidate, city):
    from tools.bridge_approaches import check_package

    data = read_json(asset_path(candidate, city["map"]))
    # Expansion preservation checks the parent and exact inherited prefixes.
    if not city.get("expansion"):
        check_package(candidate, city, data)
    return data


def verify(candidate, godot, output, parent=None, root=ROOT):
    candidate, godot, output, root = map(lambda p: Path(p).resolve(), (candidate, godot, output, root))
    parent = Path(parent).resolve() if parent else None
    city, batches = snapshot_inventory(candidate, parent)
    policy = read_json(root / "config/map_generator.json")["capabilities"]["isolated_native_smoke_v1"]
    if policy["status"] != "available_with_review_limits" or policy["automatic_selection"] is not False:
        raise ValueError("Native validation requires its review-limited capability.")
    if city.get("expansion") and parent is None:
        raise ValueError("Expansion verification requires its exact --parent package.")
    if (output.exists() or any(output.is_relative_to(p.parent) or p.parent.is_relative_to(output)
                               for p in (candidate, parent) if p)):
        raise ValueError("Native verification output must be new and separate from its packages.")
    if output.is_relative_to(root) and not output.is_relative_to(root / "work"):
        raise ValueError("In-project native verification belongs under ignored work/.")
    if parent:
        preservation(parent, candidate)
    candidate_map = candidate_data(candidate, city)
    if not godot.is_file():
        raise ValueError("Pass an explicit native Godot executable.")
    runtime = runtime_files(root)
    identity = dict(candidate_sha256=digest(candidate), candidate_files_sha256=signature(city["files"]),
                    parent_sha256=digest(parent) if parent else None,
                    runtime_sha256=signature(runtime), godot_sha256=digest(godot),
                    verifier_sha256=verifier_state(root))
    output.mkdir(parents=True)
    checks = []
    receipt = dict(schema_version=1, kind="MAP_GENERATOR_NATIVE_VERIFICATION", **identity,
                   passed=False, status="running", checks=checks, visual_review="pending",
                   selection_changed=False, runtime_files=runtime,
                   limitation="Bounded smoke gates, not whole-map driving, reconstruction or rights approval.")
    project = output / "project"
    project.mkdir()

    def run(label, args):
        log = output / (label+".log")
        try:
            with log.open("w", encoding="utf-8") as stream:
                result = subprocess.run([str(godot), "--path", str(project), *args], cwd=project,
                                        stdout=stream, stderr=subprocess.STDOUT, timeout=240)
            text = log.read_text(encoding="utf-8", errors="replace")
            passed = result.returncode == 0 and not any(token in text for token in ("SCRIPT ERROR", "ERROR:", "FAIL "))
            checks.append(dict(check=label, passed=passed, log=log.name, exit_code=result.returncode))
            if not passed:
                raise ValueError("Native gate failed: "+label+"; inspect "+str(log))
            return text
        except subprocess.TimeoutExpired:
            checks.append(dict(check=label, passed=False, log=log.name, reason="timeout"))
            raise ValueError("Native gate timed out: "+label) from None

    try:
        for relative in runtime:
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / relative, target)
        if any(digest(project / p) != expected for p, expected in runtime.items()):
            raise ValueError("Runtime changed during native snapshot.")
        copy_snapshot(candidate, project / "cities/candidate")
        if parent:
            copy_snapshot(parent, project / "cities/parent")
        uri = "res://cities/candidate/city.json"
        import_project(project, batches, run)
        if any(digest(project / p) != expected for p, expected in runtime.items() if p.endswith(".png.import")):
            raise ValueError("Godot changed authored surface texture import settings.")
        if batches:
            receipt["large_scenes"] = batches
            run("large_scenes", ["--headless", "--script", "res://tests/godot_large_scene_import.gd",
                                 "--", str(output/"large_scenes.json"), *("res://"+key for key in sorted(batches))])
            check_large_scenes(output, batches)
        text = run("integration", ["--headless", "--fixed-fps", "60", "--script",
                    "res://tests/godot_building_integration_smoke.gd", "--", "--city="+uri])
        reports = [json.loads(line) for line in text.splitlines() if line.startswith('{"') and
                   '"kind":"CITY_PACKAGE_INTEGRATION"' in line.replace(" ", "")]
        if len(reports) != 1 or reports[0].get("passed") is not True:
            raise ValueError("Missing or failed native integration report.")
        receipt["integration"] = reports[0]
        if candidate_map.get("building_passages"):
            run("building_passages", ["--headless", "--fixed-fps", "60", "--script",
                                      "res://tests/godot_building_passages_smoke.gd", "--", uri])
        if city.get("terrain_sidewalks"):
            from tools.city_terrain_sidewalks import check_native
            receipt["terrain_sidewalks"] = check_native(run("terrain_sidewalks", [
                "--headless", "--fixed-fps", "60", "--script",
                "res://tests/godot_terrain_sidewalks_smoke.gd", "--", uri]), candidate, city)
        if city.get("lamp_props"):
            from tools.city_lamp_props import check_native_support
            args = ["--headless", "--fixed-fps", "60", "--script",
                    "res://tests/godot_fixture_support_smoke.gd", "--", uri]
            if parent:
                args.append("preserve_lamps")
            receipt["fixture_support"] = check_native_support(run("fixture_support", args), candidate, city,
                                                               preserve_lamps=bool(parent))
        for field in ("graded_furniture", "graded_wayfinding"):
            if not city.get(field):
                continue
            from tools.city_lamp_props import check_native_support
            label = field+"_support"
            receipt[label] = check_native_support(run(label, [
                "--headless", "--fixed-fps", "60", "--script",
                "res://tests/godot_fixture_support_smoke.gd", "--", uri, field]),
                candidate, city, field)
        expansion = None
        if parent:
            old_city = validate(parent)
            expansion = read_json(asset_path(candidate, city["expansion"]))
            inherited_map = read_json(asset_path(parent, old_city["map"]))
            if layer_proof(expansion, "furniture_extension"):
                receipt["bicycle_rack_support"] = check_rack_support(run("bicycle_rack_support", [
                    "--headless", "--fixed-fps", "60", "--script", "res://tests/godot_fixture_support_smoke.gd",
                    "--", uri, "preserve_racks"]), expansion)
        bridge_map = inherited_map if parent else candidate_map
        label = bridge_gate(bridge_map, expansion, has_coping=bool(city.get("bridge_finish")))
        if label:
            receipt[label] = run_bridge_drive(run, label, uri, output, bridge_map)
        if parent:
            if (any(expansion.get(key) for key in ("constrained_preservation", "source_baseline", "traffic_preservation",
                                                   "legacy_roof_preservation", "blocked_passage_preservation")) or
                    any(old_city.get(key) for key in ("visual_overrides", "visual_layers", "pipeline", "presentation",
                                                       "terrain_sidewalks", "iteration", "rendering_repairs", "ground_finish",
                                                       *DETAIL_LAYERS))):
                added = len(city.get("visual_layers", []))-len(old_city.get("visual_layers", []))
                run("inherited_visuals", ["--headless", "--fixed-fps", "60", "--script",
                                         "res://tests/godot_generator_preservation.gd", "--",
                                         "res://cities/parent/city.json", uri, str(output / "inherited_visuals.json")]+
                                         (["additive_surfaces"] if added > 0 else []))
                visuals = read_json(output / "inherited_visuals.json")
                check_inherited_visuals(visuals, old_city, city, expansion, inherited_map)
                receipt["inherited_visuals"] = visuals
        run("drive", ["--headless", "--fixed-fps", "60", "--script", "res://tests/godot_generator_drive.gd",
                      "--", uri, str(output / "drive.json")])
        drive = read_json(output / "drive.json")
        receipt["drive"] = drive
        if drive.get("kind") != "MAP_GENERATOR_NATIVE_DRIVE" or drive.get("passed") is not True:
            receipt["status"] = "review_required" if drive.get("status") == "review_required" else "failed"
            raise ValueError("Native drive needs review or failed; inspect drive.json.")
        if parent:
            routes = seam_routes(inherited_map, candidate_map)
            atomic_json(output / "seam_routes.json", routes)
            seam = drive_seam_groups(routes, output, uri, run)
            receipt["seam_drive"] = seam
            if not valid_seam_coverage(routes, seam):
                receipt["status"] = "review_required" if seam.get("status") == "review_required" else "failed"
                raise ValueError("Native expansion seam drive needs review or failed; inspect seam_drive.json.")
        views = capture_plan(candidate, city, expansion)
        atomic_json(output / "views.json", views)
        for label, package in ([("baseline", "parent")] if parent else []) + [("candidate", "candidate")]:
            run(label, ["--fixed-fps", "60", "--rendering-method", "gl_compatibility", "--windowed",
                        "--resolution", "1000x750", "--script",
                        "res://tests/godot_city_elevation_capture.gd", "--", "res://cities/"+package+"/city.json",
                        str(output / "views.json"), str(output / label)])
            for view in views:
                from PIL import Image
                with Image.open(output / label / (view["name"]+".png")) as image:
                    if image.format != "PNG" or min(image.size) < 64:
                        raise ValueError("Missing/invalid native capture.")
                    image.verify()
        if (digest(candidate) != identity["candidate_sha256"] or validate(candidate) != city or
                runtime_files(root) != runtime or digest(godot) != identity["godot_sha256"] or
                verifier_state(root) != identity["verifier_sha256"] or
                (parent and digest(parent) != identity["parent_sha256"])):
            raise ValueError("Package/runtime/engine changed during verification.")
        if parent:
            preservation(parent, candidate)
        receipt.update(passed=True, status="passed")
    except (Exception, KeyboardInterrupt) as error:
        receipt["error"] = type(error).__name__+": "+str(error)
        if receipt["status"] == "running":
            receipt["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        raise
    finally:
        receipt["artifacts"] = {p.relative_to(output).as_posix(): digest(p) for p in sorted(output.rglob("*"))
                                if p.is_file() and p.name != "verification.json" and
                                not p.is_relative_to(project)}
        atomic_json(output / "verification.json", receipt)
    return receipt


def check(candidate, godot, receipt_path, parent=None, root=ROOT):
    """Unsigned freshness check, not visual approval or permission to promote."""
    candidate, godot, receipt_path, root = map(Path, (candidate, godot, receipt_path, root))
    city, batches = snapshot_inventory(candidate, parent)
    receipt = read_json(receipt_path)
    required = {"bootstrap_import", "import", "integration", "drive", "candidate"} | (
        {"baseline", "seam_drive"} if parent else set())
    expansion = None
    if city.get("lamp_props"):
        required.add("fixture_support")
    if parent and city.get("furniture_extension"):
        required.add("bicycle_rack_support")
    if city.get("graded_furniture"):
        required.add("graded_furniture_support")
    if city.get("graded_wayfinding"):
        required.add("graded_wayfinding_support")
    if city.get("terrain_sidewalks"):
        required.add("terrain_sidewalks")
    candidate_map = candidate_data(candidate, city)
    if candidate_map.get("building_passages"):
        required.add("building_passages")
    if parent:
        old = validate(parent)
        inherited_map = read_json(asset_path(parent, old["map"]))
        expansion = read_json(asset_path(candidate, city["expansion"]))
        if any(expansion.get(key) for key in ("constrained_preservation", "source_baseline", "traffic_preservation",
                                              "legacy_roof_preservation", "blocked_passage_preservation")):
            required.add("inherited_visuals")
        if any(old.get(key) for key in ("visual_overrides", "visual_layers", "pipeline", "presentation",
                                       "terrain_sidewalks", "iteration", "rendering_repairs", "ground_finish", *DETAIL_LAYERS)):
            required.add("inherited_visuals")
        routes = seam_routes(inherited_map, candidate_map)
        required.update("seam_drive" if index == 0 else "seam_drive_"+group["id"]
                        for index, group in enumerate(routes["coverage_groups"]))
        if not valid_seam_coverage(routes, receipt.get("seam_drive", {})):
            raise ValueError("Missing, stale or failed native seam coverage.")
    bridge_map = inherited_map if parent else candidate_map
    label = bridge_gate(bridge_map, expansion, has_coping=bool(city.get("bridge_finish")))
    if label:
        from tools.map_constrained_preservation import check_bridge_drive
        required.add(label)
        artifact = label+".json"
        bridge_drive = read_json(receipt_path.parent/artifact)
        if (signature(bridge_drive) != signature(receipt.get(label)) or
                artifact not in receipt.get("artifacts", {})):
            raise ValueError("Missing or changed "+label.replace("_", " ")+" artifact.")
        check_bridge_drive(bridge_drive, bridge_map)
        from tools.bridge_approaches import review_views as join_views
        views = join_views(bridge_map)
        if not parent and city.get("bridge_finish"):
            from tools.city_bridge_finish import review_views
            coping = review_views(read_json(asset_path(candidate, city["bridge_finish"])))
            if not coping:
                raise ValueError("Missing bridge rail close-ups.")
            check_matched_views(receipt_path, receipt, views+coping, "bridge_", "bridge", paired=False)
        elif views:
            check_matched_views(receipt_path, receipt, views, "bridge_join_", "bridge approach", paired=bool(parent))
    if (receipt.get("kind") != "MAP_GENERATOR_NATIVE_VERIFICATION" or receipt.get("passed") is not True or
            receipt.get("candidate_sha256") != digest(candidate) or
            receipt.get("candidate_files_sha256") != signature(city["files"]) or
            receipt.get("parent_sha256") != (digest(parent) if parent else None) or
            receipt.get("runtime_sha256") != signature(runtime_files(root)) or
            receipt.get("godot_sha256") != digest(godot) or not receipt.get("artifacts") or
            receipt.get("verifier_sha256") != verifier_state(root) or
            not required <= {c["check"] for c in receipt.get("checks", []) if c.get("passed") is True} or
            any(c.get("passed") is not True for c in receipt.get("checks", []))):
        raise ValueError("Missing, stale or failed native verification.")
    if city.get("expansion") and parent is None:
        raise ValueError("Expansion verification requires its exact parent.")
    if batches:
        check_large_receipt(receipt_path.parent, receipt, batches, capture_plan(candidate, city, expansion), bool(parent))
    if parent:
        preservation(Path(parent), candidate)
        if expansion.get("blocked_passage_preservation"):
            check_matched_views(receipt_path, receipt, expansion["blocked_passage_preservation"]["capture_views"],
                                "blocked_passage_", "blocked passage")
        if city.get("design_views"):
            from tools.map_design_preservation import capture_views
            check_matched_views(receipt_path, receipt, capture_views(city), "legacy_design_", "historical design")
        for field, label in CAPTURE_FIELDS.items():
            proof = layer_proof(expansion, field)
            if field == "ground_finish" and not proof.get("native"):
                continue  # Historical no-op passes have no visible targets.
            if proof:
                check_matched_views(receipt_path, receipt, proof["capture_views"], field+"_", label)
        if layer_proof(expansion, "lamp_props"):
            from tools.city_lamp_props import check_native_support
            log = "fixture_support.log"
            if (log not in receipt["artifacts"] or
                    check_native_support((receipt_path.parent/log).read_text(encoding="utf-8"), candidate, city,
                                         preserve_lamps=True) != receipt.get("fixture_support")):
                raise ValueError("Missing or changed native lamp support evidence.")
        if layer_proof(expansion, "furniture_extension"):
            log = "bicycle_rack_support.log"
            if (log not in receipt["artifacts"] or
                    check_rack_support((receipt_path.parent/log).read_text(encoding="utf-8"), expansion) !=
                    receipt.get("bicycle_rack_support")):
                raise ValueError("Missing or changed native bicycle rack foot support evidence.")
        if "inherited_visuals" in required:
            visuals = read_json(receipt_path.parent/"inherited_visuals.json")
            if (signature(visuals) != signature(receipt.get("inherited_visuals")) or
                    "inherited_visuals.json" not in receipt["artifacts"]):
                raise ValueError("Missing or changed inherited render or additive preservation evidence.")
            check_inherited_visuals(visuals, old, city, expansion, inherited_map)
    for relative, expected in receipt["artifacts"].items():
        if digest(asset_path(receipt_path, relative)) != expected:
            raise ValueError("Native verification artifact changed: "+relative)
    return receipt


def job_candidate(job):
    from tools import map_generator as generator
    job = Path(job).resolve()
    if (job / "expansion-job.json").exists():
        from tools.map_expansion_job import load, checkpoint
        state = load(job)
        if state["status"] != "candidate_ready":
            raise ValueError("Expansion candidate is not ready.")
        return checkpoint(job, state["stages"]["assemble"]) / "city.json", job / "capture/parent/city.json"
    state, lock = generator.load_job(job)
    generator.stage_folder(job, state, "validate")
    return generator.generated_candidate(job, state, lock), None

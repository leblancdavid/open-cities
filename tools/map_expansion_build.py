"""Additive at-grade blockout expansion; inherited assets/collision stay unchanged."""
import copy
import math
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np
from shapely import union_all
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from tools import map_expansion as preflight
from tools.building_templates import classify
from tools.city_package import asset_path, digest, validate
from tools.map_expansion_acquisition import validate_cache
from tools.map_generator import atomic_json, signature, toolchain, transfer_profile
from tools.map_layout import build_layout
from tools.reconstruct import ROOT, gltf_document, read_json
from tools.river_layout import polygons, triangles, upward
from tools.terrain_elevation import SupportGrid, load_city_state, settings

CAPABILITY = "additive_at_grade_blockout_v1"
ALLOWED = {
    "schema_version", "id", "name", "units", "up", "forward", "map", "scene",
    "attribution", "provenance", "georeference", "visual_overrides", "credits",
    "redistribution_approved", "files", "detail_coverage", "visual_layers",
    "scenery_finish", "expansion", "generation_sources",
}


def policy():
    result = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if result.get("status") != "available_with_review_limits" or result.get("automatic_selection") is not False:
        raise ValueError("Blockout assembly requires its declared review-limited capability.")
    return result


def parent_blockers(parent, city, data, preserve_reviewed=False):
    """Collect the assembly parent gates; no generation or preservation approval."""
    from tools.city_building_passages import inherited_passage_entries
    from tools.map_finish_preservation import FIELDS, missing_finish_reports
    blockers = []

    def block(code, reason, action, **details):
        blockers.append(dict(code=code, reason=reason, required_action=action, **details))

    local_passages = inherited_passage_entries(parent, city, data)
    if local_passages and not preserve_reviewed:
        block("local_passages_require_reviewed_mode",
              "Expansion of locally dimensioned passages requires preserve-reviewed mode.",
              "Use explicit preserve-reviewed mode with exact archived passage replay.")
    from tools import map_passage_preservation as blocked_passages
    try:
        if blocked_passages.inventory(parent, city, data) and not preserve_reviewed:
            raise ValueError("Blocked building passages require explicit preserve-reviewed mode.")
    except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
        block("blocked_passage_review_required", str(error),
              "Review the skipped passage, mapped line, inherited building footprint and collision before expansion.")
    if city["visual_overrides"] and not preserve_reviewed:
        block("visual_overrides_require_reviewed_mode",
              "Reviewed visual overrides require a preservation-aware migration adapter.",
              "Assess explicit preserve-reviewed mode; unsupported assets must remain protected.")
    allowed = ALLOWED | (FIELDS | {"building_passages", "traffic_data"} if preserve_reviewed else set())
    unsupported = sorted(set(city) - allowed)
    if unsupported:
        block("unsupported_parent_contracts",
              "Unsupported parent finish/runtime contracts require migration: " + ", ".join(unsupported),
              "Implement and test preservation adapters for these contracts; do not remove their metadata or assets.",
               contracts=unsupported)
    for field in missing_finish_reports(parent, city):
        block("missing_finish_report", "Active scenery has no owning report: "+field,
              "Restore the original hashed finish report and its source evidence.", field=field)
    if city.get("traffic_data") and preserve_reviewed:
        from tools.map_traffic_preservation import inventory as traffic_inventory
        try:
            traffic_inventory(parent, city, data)
        except (ValueError, KeyError, TypeError) as error:
            block("traffic_archive_preservation_required", str(error),
                  "Review the exact hashed historical traffic archive and its original associations; do not move controls.")
    if preserve_reviewed:
        from tools.map_design_preservation import FIELDS as DESIGN_FIELDS, inventory as design_inventory
        if DESIGN_FIELDS.intersection(city):
            try:
                design_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError) as error:
                block("historical_design_preservation_required", str(error),
                      "Review the archived building-only design pass or camera binding before expansion.")
        from tools.map_terrain_migration_archive import FIELD as TERRAIN_MIGRATION, inventory as migration_inventory
        if TERRAIN_MIGRATION in city:
            try:
                migration_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, OSError) as error:
                block("terrain_migration_archive_required", str(error),
                      "Review the original migration archive and its bindings to the active terrain.")
        from tools.map_rendering_preservation import FIELD as RENDERING_REPAIRS, inventory as rendering_inventory
        if RENDERING_REPAIRS in city:
            try:
                rendering_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("rendering_repair_preservation_required", str(error),
                      "Review each repair's original scene and report, and the active terrain or paving owner.")
        from tools.map_ground_finish_archive import FIELD as GROUND_FINISH, inventory as ground_finish_inventory
        if GROUND_FINISH in city:
            try:
                ground_finish_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("ground_finish_archive_required", str(error),
                      "Check the before/after audits, original base mesh and active materials; preserve later finishes.")
        from tools.map_bridge_finish_preservation import FIELD as BRIDGE_FINISH, inventory as bridge_finish_inventory
        if BRIDGE_FINISH in city:
            try:
                bridge_finish_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("bridge_finish_preservation_required", str(error),
                      "Review the complete coping batch, rail supports, layer placements and material assignments.")
        from tools.map_facade_relief_preservation import FIELD as FACADE_RELIEF, inventory as facade_inventory
        if FACADE_RELIEF in city:
            try:
                facade_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("facade_relief_preservation_required", str(error),
                      "Review the archived trim, its current low-rise shell and support before expansion.")
        from tools.map_window_shade_preservation import FIELD as WINDOW_SHADES, inventory as shade_inventory
        if WINDOW_SHADES in city:
            try:
                shade_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("window_shade_preservation_required", str(error),
                      "Review the archived shade batches, current shell, rigid support and material coverage.")
        from tools.map_urban_surface_preservation import FIELD as URBAN_SURFACES, inventory as urban_inventory
        if URBAN_SURFACES in city:
            try:
                urban_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("urban_surface_preservation_required", str(error),
                      "Review the existing apron batch, its applied concrete and exported ground support.")
        from tools.map_typography_preservation import FIELDS as LETTERING_FIELDS, inventory as lettering_inventory
        if LETTERING_FIELDS.intersection(city):
            try:
                lettering_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("lettering_preservation_required", str(error),
                      "Review the original lettering jobs, complete static owner reports and active terrain copies.")
        from tools.map_frontage_preservation import FIELD as FRONTAGE, inventory as frontage_inventory
        if FRONTAGE in city:
            try:
                frontage_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("frontage_preservation_required", str(error),
                      "Review the designed frontage batch, source shells, opening geometry and active materials.")
        from tools.map_lamp_preservation import FIELD as LAMP_PROPS, inventory as lamp_inventory
        if LAMP_PROPS in city:
            try:
                lamp_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("lamp_preservation_required", str(error),
                      "Review the original unlit batch, exported paving and shared wall mounts.")
        from tools.map_bicycle_rack_preservation import FIELD as BICYCLE_RACKS, inventory as rack_inventory
        if BICYCLE_RACKS in city:
            try:
                rack_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("bicycle_rack_preservation_required", str(error),
                      "Review the original curb slots, mounted feet and complete bicycle envelopes.")
        from tools.map_intersection_preservation import FIELD as INTERSECTIONS, inventory as intersection_inventory
        if INTERSECTIONS in city:
            try:
                intersection_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("intersection_preservation_required", str(error),
                      "Review mapped approach evidence, inherited paving, mounted fixtures and visual signal phases.")
        from tools.map_pedestrian_preservation import FIELD as PEDESTRIAN, inventory as pedestrian_inventory
        if PEDESTRIAN in city:
            try:
                pedestrian_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("pedestrian_preservation_required", str(error),
                      "Review archived entrance selections, installed paving and planter disposition.")
        from tools.map_riverfront_preservation import FIELD as RIVERFRONT, inventory as riverfront_inventory
        owners = {}
        if RIVERFRONT in city:
            try:
                owners[RIVERFRONT] = riverfront_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("riverfront_preservation_required", str(error),
                      "Review archived approaches, bank scenery ownership, cluster geometry and support.")
        from tools.map_street_life_preservation import FIELD as STREET_LIFE, inventory as street_life_inventory
        if STREET_LIFE in city:
            try:
                street_life_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("street_life_preservation_required", str(error),
                      "Review display pane ownership, installed overlays and the original paved street slots.")
        from tools.map_occupancy_preservation import FIELD as OCCUPANCY, inventory as occupancy_inventory
        if OCCUPANCY in city:
            try:
                owners[OCCUPANCY] = occupancy_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("occupancy_preservation_required", str(error),
                      "Review archived vehicle exports, mapped lots, paired stripes and tire support.")
        from tools.map_scenery_preservation import FIELD as SCENERY, inventory as scenery_inventory
        if SCENERY in city:
            try:
                owners[SCENERY] = scenery_inventory(parent, city, data, owners.get(OCCUPANCY))
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("scenery_preservation_required", str(error),
                      "Review the original approved mapped selections, material roles and terrain-supported ground treatments.")
        from tools.map_vegetation_preservation import FIELD as VEGETATION, inventory as vegetation_inventory
        if VEGETATION in city:
            try:
                owners[VEGETATION] = vegetation_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("vegetation_preservation_required", str(error),
                      "Review the archived planter batch, tree revisions, sidewalk support and wind controller bindings.")
        from tools import map_natural_preservation as natural
        if natural.FIELDS.intersection(city):
            try:
                natural.inventory(parent, city, data, owners)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("natural_planting_preservation_required", str(error),
                      "Review the complete revision archive, static tree and bank geometry, materials and support.")
        from tools.map_reviewed_preservation import budget_blockers, override_keys
        try:
            blockers.extend(budget_blockers(parent, city))
        except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
            block("reviewed_budget_inspection_required", str(error),
                  "Review unsupported asset metadata before counting inherited geometry.")
        if city.get("iteration"):
            from tools.map_iteration_preservation import inventory as iteration_inventory
            try:
                iteration_inventory(parent, city, data)
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("iteration_preservation_required", str(error),
                      "Review the historical build mode, framework inventory and source map binding.")
        if city.get("presentation"):
            from tools.map_finish_preservation import presentation_profile, policy as finish_policy
            try:
                presentation_profile(parent, city, data, finish_policy())
            except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
                block("presentation_preservation_required", str(error),
                      "Verify the inherited presentation and controller settings before expansion.")
        from tools import map_approved_overrides as approvals
        try:
            approvals.inventory(parent, city, data)
        except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
            block("override_preservation_required", str(error),
                  "Review the archived approval, original footprint, collision and migrated replacement.",
                  fields=sorted(approvals.EXTRA), scenes=sorted(row["scene"] for row in approvals.candidates(city)))
        for entry in sorted(city["visual_overrides"], key=lambda row: row["scene"]):
            unknown = sorted(set(entry)-override_keys(city.get("glazing"))-approvals.EXTRA)
            if unknown:
                block("override_preservation_required", "Unsupported reviewed descriptor fields: "+", ".join(unknown),
                      "Verify the original override, terrain, visual and collision bindings.",
                      scene=entry["scene"], fields=unknown)
    from tools import map_source_baseline as baseline
    if not baseline.generator_owned(parent, city):
        try:
            if not preserve_reviewed:
                raise ValueError("Explicit preserve-reviewed mode is required for a source-backed static import.")
            baseline.inventory(parent, city, data)
        except (ValueError, KeyError, TypeError) as error:
            block("generator_ownership_required",
                  "Assembly requires a generator-owned parent or verified source-backed static baseline: "+str(error),
                  "Review the source-baseline adapter and exact archives; do not invent generator provenance.")
    if data.get("terrain", {}).get("status") != "applied":
        block("dem_parent_required", "A DEM parent is required; flat-ground migration is not expansion.",
              "Migrate terrain in a separate reviewed candidate before expansion.")
    from tools import map_constrained_preservation as constrained
    constrained_record = None
    if constrained.active(data) and preserve_reviewed:
        try:
            constrained_record = constrained.inventory(parent, city, data)
        except (ValueError, KeyError, TypeError) as error:
            block("constrained_terrain_adapter_required", str(error),
                  "Review the bounded inherited water/bridge support contract; no regeneration or boundary extension.",
                  **({"terrain_coverage": error.assessment} if hasattr(error, "assessment") else {}))
    elif (constrained.active(data) or data.get("terrain", {}).get("capability") != settings()["capability"]):
        block("constrained_terrain_adapter_required",
              "Water/bridge/constrained-support expansion needs a dedicated adapter.",
              "Implement preservation of water, bridge decks, approaches and overlapping constrained support.")
    if city.get("visual_layers") and not preserve_reviewed:
        block("visual_layers_require_reviewed_mode", "Authored/additive layers require a tested migration adapter.",
              "Assess explicit preserve-reviewed mode without replacing inherited layers.")
    if city.get("expansion"):
        record = read_json(asset_path(parent, city["expansion"]))
        if record.get("capability") != CAPABILITY or record.get("combined_scene") != city["scene"]:
            block("expansion_ownership_mismatch", "Active expansion-scene ownership record does not match.",
                  "Review the active expansion ownership and source lineage before rebuilding.")
    for road in sorted(data["roads"], key=lambda row: row["id"]):
        if ((road.get("is_bridge") and not constrained_record) or
                road.get("maximum_grade", 0) > policy()["maximum_road_grade"]):
            block("unsupported_parent_road", "Unsupported parent road/grade requires review.",
                  "Add a tested bridge/grade preservation adapter or explicitly review the source geometry.",
                  feature_id=road["id"])
    from tools import map_legacy_roofs as legacy_roofs
    legacy = legacy_roofs.rows(data)
    if legacy:
        try:
            if not preserve_reviewed:
                raise ValueError("Legacy enclosed blockouts require explicit preserve-reviewed mode.")
            legacy_roofs.inventory(parent, city, data)
        except (ValueError, KeyError, TypeError) as error:
            for row in sorted(legacy, key=lambda row: row["id"]):
                block("open_roof_adapter_required", str(error),
                      "Review the legacy blockout binding before any replacement or expansion.",
                      feature_id=row["id"])
    return blockers


def eligible(parent, city, data, preserve_reviewed=False):
    from tools.map_finish_preservation import FIELDS
    blockers = parent_blockers(parent, city, data, preserve_reviewed)
    if blockers:
        raise ValueError(blockers[0]["reason"])
    reviewed = any(city.get(key) for key in FIELDS | {"visual_overrides", "visual_layers"})
    if reviewed:
        from tools.map_reviewed_preservation import inventory
        return inventory(parent, city, data)
    return None


def ground_box(data):
    center, size = data["ground"]["center"], data["ground"]["size"]
    return box(center[0]-size[0]/2, center[2]-size[2]/2,
               center[0]+size[0]/2, center[2]+size[2]/2)


def union_faces(faces):
    # Grid-clipped faces can differ at coincident edges by machine epsilon.
    # A sub-tolerance Boolean precision grid avoids spurious whole-cell holes;
    # the authored/exported vertices and collision arrays remain untouched.
    return union_all([Polygon([(p[0], p[2]) for p in face]) for face in faces], grid_size=1e-8)


def clipped_faces(faces, reserved, field, offset, tolerance):
    result = []
    for face in faces:
        polygon = Polygon([(p[0], p[2]) for p in face])
        remainder = polygon.difference(reserved)
        for part in polygons(remainder):
            if part.area <= tolerance*tolerance:
                continue
            for triangle in triangles(part):
                if Polygon(triangle).area > tolerance*tolerance:
                    face = upward([[x, field.height(x, z)+offset, z] for x, z in triangle])
                    vertices = np.asarray(face, dtype="<f4")
                    # A terrain/road face needs native horizontal support area,
                    # not merely a nonzero 3-D normal: a sub-ULP edge can
                    # collapse into a vertical shard after float32 storage.
                    if abs(np.cross(vertices[1]-vertices[0], vertices[2]-vertices[0])[1]) > 1e-9:
                        result.append(face)
    return result


def road_tails(previous, generated, field, tolerance):
    """Keep old road records verbatim; publish separately identified continuation records."""
    result = []
    for road in generated:
        previous_rows = [r for r in previous if r["source_feature_id"] == road["source_feature_id"]]
        if not previous_rows:
            result.append(copy.deepcopy(road))
            continue
        owned = unary_union([LineString([(p[0], p[2]) for p in r["centerline"]]) for r in previous_rows])
        line = LineString([(p[0], p[2]) for p in road["centerline"]])
        # A microscopic buffer avoids floating-point slivers on unchanged centerlines.
        remainder = line.difference(owned.buffer(tolerance, cap_style=2))
        parts = [remainder] if remainder.geom_type == "LineString" else list(getattr(remainder, "geoms", []))
        for part in sorted(parts, key=lambda p: p.wkb_hex):
            if part.geom_type != "LineString" or part.length <= tolerance*4:
                continue
            points = list(part.coords)
            if line.project(Point(points[0])) > line.project(Point(points[-1])):
                points.reverse()
            row = copy.deepcopy(road)
            row["id"] = road["source_feature_id"] + "/continuation/" + signature(points)[:16]
            row["centerline"] = [[x, field.height(x, z)+.025, z] for x, z in points]
            row["expansion_basis"] = "mapped centerline outside inherited road coverage; not new access inference"
            result.append(row)
    return sorted(result, key=lambda row: row["id"])


def check_exporter_scene(scene):
    """Shared bounded static-export layout gate, independent of generation history."""
    allowed = {"asset", "scene", "scenes", "nodes", "meshes", "materials", "accessors", "bufferViews", "buffers"}
    if (set(scene) - allowed or scene.get("scene") != 0 or len(scene["scenes"]) != 1 or
            scene["scenes"][0]["nodes"] != list(range(len(scene["nodes"]))) or
            any(set(node) - {"name", "mesh", "extras"} for node in scene["nodes"]) or
            any(not buffer.get("uri", "").startswith("data:") for buffer in scene["buffers"])):
        raise ValueError("Base-scene format requires a migration adapter; only flat embedded exporter scenes are supported.")


def merge_scene(parent, added, prefix):
    """Append exporter-owned glTF arrays without changing any inherited index/value."""
    for scene in (parent, added):
        check_exporter_scene(scene)
    result, addition = copy.deepcopy(parent), copy.deepcopy(added)
    offsets = {key: len(result[key]) for key in ("buffers", "bufferViews", "accessors", "materials", "meshes", "nodes")}
    for view in addition["bufferViews"]:
        view["buffer"] += offsets["buffers"]
    for accessor in addition["accessors"]:
        accessor["bufferView"] += offsets["bufferViews"]
    for mesh in addition["meshes"]:
        mesh["name"] = prefix + mesh["name"]
        for primitive in mesh["primitives"]:
            primitive["attributes"] = {key: value + offsets["accessors"] for key, value in primitive["attributes"].items()}
            if "indices" in primitive:
                primitive["indices"] += offsets["accessors"]
            primitive["material"] += offsets["materials"]
    for node in addition["nodes"]:
        node["name"] = prefix + node["name"]
        node["mesh"] += offsets["meshes"]
    for key in offsets:
        result[key].extend(addition[key])
    result["scenes"][0]["nodes"].extend(range(offsets["nodes"], len(result["nodes"])))
    if len({node["name"] for node in result["nodes"]}) != len(result["nodes"]):
        raise ValueError("Expanded base scene has ambiguous inherited/new mesh names.")
    return result


def prepare(parent, cache, replan=False, preserve_reviewed=False):
    parent, cache = Path(parent).resolve(), Path(cache).resolve()
    limits = policy()
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    reviewed = eligible(parent, city, data, preserve_reviewed)
    from tools import map_source_baseline as baseline
    baseline_record = baseline.inventory(parent, city, data) if not baseline.generator_owned(parent, city) else None
    metadata = validate_cache(cache)
    root = cache.parent
    if metadata["parent_manifest_sha256"] != digest(parent):
        raise ValueError("Expansion cache belongs to a different parent revision.")
    report = preflight.plan(parent, metadata["bbox"], root / "layout.geojson", root / "manifest.json")
    if baseline_record:
        report["source_baseline"] = baseline_record
    if city.get("traffic_data"):
        from tools.map_traffic_preservation import inventory as traffic_inventory
        report["traffic_preservation"] = traffic_inventory(parent, city, data)
    if not replan:
        preflight.check(read_json(root / "preflight.json"), parent, root / "layout.geojson", root / "manifest.json")
    accepted = {"reviewed_layer_migration_required"} if reviewed else set()
    blocking = [row for row in report["blockers"] if row["code"] not in accepted]
    if blocking:
        raise ValueError("Expansion source/terrain review is blocked: " +
                         ", ".join(sorted({row["code"] for row in blocking})))
    if reviewed:
        report["reviewed_preservation"] = reviewed
        report["accepted_preflight_blockers"] = sorted(
            {row["code"] for row in report["blockers"]} & accepted)
    source = read_json(root / "layout.geojson")
    manifest = read_json(root / "manifest.json")
    from tools import map_constrained_preservation as constrained
    constrained_record = constrained.inventory(parent, city, data) if constrained.active(data) else None
    footbridges = {}
    if constrained_record:
        footbridges = constrained.check_sources(constrained_record, preflight.features(source))
        report["constrained_preservation"] = constrained_record
    from tools.building_passages import is_connector
    from tools.city_building_passages import inherited_passage_entries
    passages = data.get("building_passages", [])
    passage_roads = {row["source_feature_id"] for row in passages}
    passage_spans = {row["building_id"] for row in passages}
    from tools import map_passage_preservation as blocked_passages
    blocked = blocked_passages.inventory(parent, city, data)
    if blocked:
        proof, blocked_area = blocked
        blocked_passages.check_sources(proof, preflight.features(source), data)
        report["blocked_passage_preservation"] = proof
        passage_roads.update(proof["records"])
        passage_spans.update(proof["buildings"])
    frozen_source_ids = set(report["source_diff"]["unchanged"]) | set(report["source_diff"]["metadata_only"])
    if not (passage_roads | passage_spans) <= frozen_source_ids:
        raise ValueError("Mapped passage roads and spans must retain their complete inherited source geometry and tags.")
    from tools.map_layout import open_structure_review
    omitted_roofs = {row["id"] for row in data.get("skipped", [])
                     if row == open_structure_review(row["id"])}
    built_sources = {row["source_feature_id"] for row in data["buildings"]}
    from tools import map_legacy_roofs as legacy_roofs
    legacy = legacy_roofs.inventory(parent, city, data)
    legacy_ids = set(legacy["records"]) if legacy else set()
    if legacy:
        legacy_roofs.check_sources(legacy, preflight.features(source))
        report["legacy_roof_preservation"] = legacy
    retained_roofs = []
    added_roofs = []
    for feature in source["features"]:
        tags = feature["properties"]
        roof_only = classify(tags)[0] == "roof_only"
        if roof_only and feature["id"] not in legacy_ids:
            identity = feature["id"]
            if identity in report["source_diff"]["added"] and feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
                added_roofs.append(identity)
            elif identity not in frozen_source_ids or identity not in omitted_roofs or identity in built_sources:
                raise ValueError("Open roofs/carports require a dedicated source adapter; they must not be enclosed.")
            else:
                retained_roofs.append(identity)
        if is_connector(tags) and not roof_only and feature["id"] not in passage_spans:
            raise ValueError("New or unresolved building connectors require a dedicated expansion adapter.")
        tunnel = tags.get("tunnel")
        inherited_passage = tunnel == "building_passage" and feature["id"] in passage_roads
        retained_constraint = constrained_record and feature["id"] in constrained_record["source_evidence"]
        if not retained_constraint and feature["id"] not in footbridges and (
                tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or
                tags.get("highway") and (tags.get("bridge") not in (None, "no") or
                                        (tunnel not in (None, "no") and not inherited_passage)
                                        or str(tags.get("layer", "0")) != "0")):
            raise ValueError("Water, bridges and tunnels are outside the blockout assembler's capability.")
    _, previous = load_city_state(parent)
    elevation = read_json(asset_path(root / "manifest.json", manifest["elevation"]))
    local_plan = inherited_passage_entries(parent, city, data, replay_split=True)
    bridge_grid = None
    if constrained_record and data.get("bridge_collision_faces") and "terrain_surface" in city.get("rendering_repairs", {}):
        from tools.map_refined_terrain_preservation import bridge_tessellation_grid
        bridge_grid = bridge_tessellation_grid(parent, city, reviewed["finish_contracts"]["rendering_repairs"])
    surfaces, generated = build_layout(source, manifest, copy.deepcopy(data["config"]), elevation, previous,
                                          inherited_passage_entries=local_plan, bridge_tessellation_grid=bridge_grid)
    if blocked:
        blocked_passages.check_replay(proof, generated)
    if legacy:
        omissions = {row["id"] for row in generated.get("skipped", []) if row == open_structure_review(row["id"])}
        if not legacy_ids <= omissions or any(row["source_feature_id"] in legacy_ids for row in generated["buildings"]):
            raise ValueError("Expansion must not regenerate inherited enclosed roof blockouts.")
        generated["skipped"] = [row for row in generated["skipped"] if row["id"] not in legacy_ids]
    if constrained_record:
        constrained.check_replay(constrained_record, data, generated, original_grid=bridge_grid,
                                 traffic_road_ids=report.get("traffic_preservation", {}).get("historical_road_ids", ()))
    if retained_roofs:
        generated_omissions = {row["id"] for row in generated.get("skipped", [])
                               if row == open_structure_review(row["id"])}
        if not set(retained_roofs) <= generated_omissions:
            raise ValueError("Expansion lost inherited open-structure review records.")
        report["open_structure_preservation"] = dict(
            retained_source_ids=sorted(retained_roofs), geometry_generated=False,
            review_required=True, basis="Unchanged archived sources and exact inherited omission records; not roof geometry.")
    if added_roofs:
        generated_omissions = {row["id"] for row in generated.get("skipped", [])
                               if row == open_structure_review(row["id"])}
        if not set(added_roofs) <= generated_omissions:
            raise ValueError("New open structures lost their mapped reservations/review records.")
        report["added_open_structures"] = sorted(added_roofs)
    if generated.get("building_passages", []) != passages:
        raise ValueError("Expansion could not reproduce inherited mapped passage support and overhead collision.")
    split_ids = {row["building_id"] for row in passages if row["mode"] == "split_blockout"}
    if split_ids:
        prior_wings = {row["id"]: row for row in data["buildings"] if row["id"] in split_ids}
        replayed_wings = {row["id"]: row for row in generated["buildings"] if row["id"] in split_ids}
        if split_ids != prior_wings.keys() or prior_wings != replayed_wings:
            raise ValueError("Expansion could not reproduce inherited split-blockout wing support and collision.")
    support = generated["terrain"]["support_grid"]
    if not preflight.source_overlap(previous, support):
        raise ValueError("Generated support changed the inherited overlap.")
    if generated["georeference"] != data["georeference"]:
        raise ValueError("Expanded geographic/vertical frame changed.")
    reserved = ground_box(data)
    if constrained_record and constrained_record.get("coverage_precision"):
        from tools.map_terrain_coverage import conservative_reservation
        reserved = conservative_reservation(data)
    if not ground_box(generated).covers(reserved):
        precision = (constrained_record or {}).get("coverage_precision")
        margin = 2*precision["maximum_coordinate_rounding_m"]+1e-8 if precision else 0
        if not precision or not ground_box(generated).buffer(margin, join_style="mitre").covers(reserved):
            raise ValueError("Expanded terrain envelope would shrink the parent.")
        # Keep the old native boundary fringe in the expanded metadata envelope,
        # not a new strip of invented/fill geometry. All old faces stay exact.
        lo_x, lo_z, hi_x, hi_z = ground_box(generated).union(reserved).bounds
        generated["ground"]["center"][0] = (lo_x+hi_x)/2
        generated["ground"]["center"][2] = (lo_z+hi_z)/2
        generated["ground"]["size"][0] = hi_x-lo_x
        generated["ground"]["size"][2] = hi_z-lo_z
    tolerance = limits["boundary_tolerance_m"]
    ground_coverage = union_faces(data["ground_collision_faces"])
    if constrained_record:
        ground_coverage = ground_coverage.union(union_faces(data["water"]["triangles"]))
    if not (constrained_record and constrained_record.get("coverage_precision")) and not ground_coverage.symmetric_difference(reserved).area < tolerance:
        raise ValueError("Parent ground is not a supported rectangular blockout surface.")
    field = SupportGrid(support)
    old_ids = {row["id"] for row in data["buildings"]}
    new_buildings = [row for row in generated["buildings"] if row["id"] not in old_ids]
    if len(new_buildings) > limits["maximum_new_buildings"]:
        raise ValueError("New-building budget exceeded; inherited buildings cannot be dropped.")
    safe_names = [re.sub(r"[^A-Za-z0-9_]", "_", row["id"]) for row in generated["buildings"]]
    if len(set(safe_names)) != len(safe_names):
        raise ValueError("Source feature names collide after mesh-name normalization.")
    for row in new_buildings:
        polygon = Polygon([(p[0], p[2]) for p in row["footprint"]])
        if polygon.buffer(limits["minimum_building_clearance_m"]).intersects(reserved):
            raise ValueError("New building conflicts with the protected terrain/feature envelope: " + row["id"])
    indexed = preflight.features(source)
    expected_buildings = {key for key in report["source_diff"]["added"]
                          if indexed[key]["properties"].get("building") not in (None, "no") and
                          classify(indexed[key]["properties"])[0] != "roof_only"}
    actual_sources = {row["source_feature_id"] for row in new_buildings}
    if expected_buildings - actual_sources:
        raise ValueError("Unsupported new building geometry requires review: " + ", ".join(sorted(expected_buildings-actual_sources)))
    ground = clipped_faces(generated["ground_collision_faces"], reserved, field, 0, tolerance)
    if constrained_record and constrained_record.get("coverage_precision"):
        from tools.map_terrain_coverage import check_new_ground
        check_new_ground(data, ground)
    paving = union_faces(data["road_collision_faces"])
    roads = clipped_faces(generated["road_collision_faces"], paving, field, .025, tolerance)
    old_bounds = report["parent"]["source_bounds"]
    from tools.map_layout import EARTH_RADIUS
    lon, lat = data["georeference"]["origin_lon_lat"]
    scale = EARTH_RADIUS*math.pi/180
    protected_query = box((old_bounds[0]-lon)*scale*math.cos(math.radians(lat)),
                          (lat-old_bounds[3])*scale,
                           (old_bounds[2]-lon)*scale*math.cos(math.radians(lat)),
                           (lat-old_bounds[1])*scale)
    if constrained_record:
        # Constrained replay triangulates the same old paving against an
        # expanded grid. Never publish numerical difference slivers inside
        # the protected source query; that paving is owned by the old scene.
        roads = clipped_faces(generated["road_collision_faces"], paving.union(protected_query),
                              field, .025, tolerance)
    if roads and union_faces(roads).intersection(protected_query.buffer(-tolerance)).area > tolerance:
        raise ValueError("Road continuation would change paving inside the inherited source area.")
    buildings = unary_union([Polygon([(p[0], p[2]) for p in row["footprint"]]) for row in data["buildings"]])
    if roads and union_faces(roads).intersection(buildings).area > tolerance*tolerance:
        raise ValueError("New paving conflicts with inherited building collision.")
    tails = road_tails(data["roads"], generated["roads"], field, tolerance)
    if blocked:
        blocked_passages.check_additions(blocked_area, ground, roads, new_buildings, tails)
    if constrained_record:
        constrained.check_additions(data, ground, roads, new_buildings, tails, support=previous, unmodeled=footbridges)
    if reviewed:
        from tools.map_reviewed_preservation import check_additions
        check_additions(reviewed, roads, new_buildings, limits["minimum_building_clearance_m"])
    if any(row.get("maximum_grade", 0) > limits["maximum_road_grade"] for row in tails):
        raise ValueError("New road grade requires engineering review.")
    prefixes = tuple(re.sub(r"[^A-Za-z0-9_]", "_", row["id"])+"_inferred_" for row in new_buildings)
    foundations = tuple("foundation_"+re.sub(r"[^A-Za-z0-9_]", "_", row["id"])+"_" for row in new_buildings)
    additions = [(f"elevation_ground_{i}", face, data["config"]["ground_color"], True) for i, face in enumerate(ground)]
    additions += [(f"road_{i}", face, data["config"]["road_color"], True) for i, face in enumerate(roads)]
    additions += [surface for surface in surfaces if
                  (prefixes and surface[0].startswith(prefixes)) or (foundations and surface[0].startswith(foundations))]
    triangle_count = sum(1 if len(surface[1]) == 3 else 2 for surface in additions)
    if not additions or triangle_count > limits["maximum_new_triangles"]:
        raise ValueError("No supported additive geometry or new triangle budget exceeded.")
    result = copy.deepcopy(data)
    result["buildings"] += new_buildings
    result["roads"] += tails
    existing_controls = {row["id"] for row in result.get("traffic_controls", [])}
    result.setdefault("traffic_controls", []).extend(
        row for row in generated.get("traffic_controls", []) if row["id"] not in existing_controls)
    result["ground_collision_faces"] += ground
    result["road_collision_faces"] += roads
    if len(result["ground_collision_faces"])+len(result["road_collision_faces"]) > limits["maximum_collision_faces"]:
        raise ValueError("Cumulative collision budget exceeded; parent geometry cannot be removed.")
    for key in ("ground", "overview", "terrain", "terrain_height_range"):
        result[key] = generated[key]
    if "terrain_surface" in city.get("rendering_repairs", {}):
        heights = np.asarray(result["ground_collision_faces"])[:, :, 1]
        result["terrain_height_range"] = [float(heights.min()), float(heights.max())]
    result["fall_reset_y"] = min(data["fall_reset_y"], generated["fall_reset_y"])
    seen = {signature(row) for row in result.get("skipped", [])}
    result.setdefault("skipped", []).extend(row for row in generated.get("skipped", []) if signature(row) not in seen)
    result["source_warnings"] = copy.deepcopy(data.get("source_warnings", []))
    for row in manifest.get("normalization_warnings", []):
        if row not in result["source_warnings"]:
            result["source_warnings"].append(row)
    if city.get("traffic_data"):
        from tools.map_traffic_preservation import check_additions as check_traffic_additions
        check_traffic_additions(parent, city, data, result)
    return city, data, metadata, report, result, additions, dict(
        added_buildings=len(new_buildings), added_road_records=len(tails),
        added_ground_faces=len(ground), added_road_faces=len(roads), added_triangles=triangle_count)


def expansion_key(parent_hash, cache_hash, framework_hash):
    return signature(dict(parent=parent_hash, cache=cache_hash, framework=framework_hash))[:16]


def check_capacity(root, inherited):
    """Count complete staged bytes, including manifests, retained history and source caches."""
    from tools.map_native_resources import MAX_PACKAGE_BYTES

    maximum = min(policy()["maximum_package_bytes"], MAX_PACKAGE_BYTES)
    kept = added = 0
    for path in root.rglob("*"):
        if path.is_file():
            if path.relative_to(root).as_posix() in inherited:
                kept += path.stat().st_size
            else:
                added += path.stat().st_size
    if kept+added > maximum:
        raise ValueError(f"Expanded package exceeds its file-byte budget by {kept+added-maximum:,} "
                         f"{'byte' if kept+added == maximum+1 else 'bytes'} "
                         f"({kept} inherited + {added} new, limit {maximum}). "
                         "Choose a smaller expansion or review the package format; retain all archived assets.")
    return kept, added


def build(parent, cache, output, replan=False, preserve_reviewed=False):
    parent, cache, output = map(lambda path: Path(path).resolve(), (parent, cache, output))
    if (output.exists() or output.is_relative_to(parent.parent) or parent.parent.is_relative_to(output) or
            output.is_relative_to(cache.parent) or cache.parent.is_relative_to(output)):
        raise ValueError("Choose a new output separate from the parent and source cache.")
    parent_hash, cache_hash = digest(parent), digest(cache)
    city, old_data, metadata, report, data, surfaces, counts = prepare(parent, cache, replan, preserve_reviewed)
    key = expansion_key(parent_hash, cache_hash, signature(toolchain()))
    prefix = "expansions/" + key
    if any(path.startswith(prefix + "/") for path in city["files"]):
        raise ValueError("Expansion output namespace already belongs to inherited content.")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".blockout-expansion-", dir=output.parent))
    try:
        for relative in city["files"]:
            target = temporary / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_path(parent, relative), target)
        folder = temporary / prefix
        folder.mkdir(parents=True)
        for relative in ("expansion_cache.json", *metadata["files"]):
            target = folder / "sources" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cache if relative == "expansion_cache.json" else asset_path(cache, relative), target)
        data["terrain"]["source"] = prefix + "/sources/elevation/elevation.json"
        atomic_json(folder / "map.json", data, compact=True)
        scene = prefix + "/combined.gltf"
        gltf = gltf_document(surfaces, batch_prefixes={
            "elevation_ground_": "elevation_ground", "road_": "mapped_roads", "foundation_": "Foundation_concrete"})
        from tools.city_elevation import embedded_buffers, load_scene
        from tools.terrain_shading import smooth_scene
        rendering = settings()["rendering"]
        if rendering.get("smooth_ground_normals"):
            smooth_scene(gltf, embedded_buffers(gltf), SupportGrid(data["terrain"]["support_grid"]),
                         rendering["normal_sample_radius_m"])
        atomic_json(folder / "additions.gltf", gltf, compact=True)
        parent_gltf, _ = load_scene(asset_path(parent, city["scene"]))
        combined = merge_scene(parent_gltf, gltf, "expansion_"+key+"_")
        atomic_json(folder / "combined.gltf", combined, compact=True)
        attribution = (asset_path(parent, city["attribution"]).read_text(encoding="utf-8") + "\n\n" +
                       (cache.parent / "ATTRIBUTION.md").read_text(encoding="utf-8") +
                       "\nAdded geometry is an inferred at-grade blockout, not photographic reconstruction.\n")
        (folder / "ATTRIBUTION.md").write_text(attribution, encoding="utf-8")
        record = dict(schema_version=1, kind="MAP_GENERATOR_BLOCKOUT_EXPANSION", capability=CAPABILITY,
                      parent_manifest_sha256=parent_hash, source_cache_sha256=cache_hash,
                      framework_sha256=signature(toolchain()), explicit_replan=replan,
                      added_scene=prefix+"/additions.gltf", combined_scene=scene,
                      counts=counts, parent_files_sha256=signature(city["files"]),
                      inherited_map_sha256=city["files"][city["map"]], parent_scene=city["scene"],
                      preserved_spawn=old_data["spawn"], preserved_spawn_yaw=old_data["spawn_yaw"],
                      inherited_collision_prefixes_preserved=True, inherited_assets_preserved=True,
                      native_validation="not_run", visual_review="pending", selection_changed=False,
                      review_required=True, limitations=policy()["limits"])
        if report.get("reviewed_preservation"):
            record["reviewed_preservation"] = report["reviewed_preservation"]
            record["accepted_preflight_blockers"] = report["accepted_preflight_blockers"]
        paving = record.get("reviewed_preservation", {}).get("finish_contracts", {}).get("rendering_repairs", {}).get("paving_uv")
        if paving and any(node["name"] == "mapped_roads" for node in gltf["nodes"]):
            record["paving_asphalt_added"] = ["expansion_"+key+"_mapped_roads"]
        if report.get("open_structure_preservation"):
            record["open_structure_preservation"] = report["open_structure_preservation"]
        if report.get("legacy_roof_preservation"):
            record["legacy_roof_preservation"] = report["legacy_roof_preservation"]
        if report.get("blocked_passage_preservation"):
            record["blocked_passage_preservation"] = report["blocked_passage_preservation"]
        if report.get("constrained_preservation"):
            record["constrained_preservation"] = report["constrained_preservation"]
        if report.get("source_baseline"):
            record["source_baseline"] = report["source_baseline"]
        if report.get("traffic_preservation"):
            record["traffic_preservation"] = report["traffic_preservation"]
        if report.get("added_open_structures"):
            record["added_open_structures"] = report["added_open_structures"]
            record["counts"]["added_base_triangles"] = counts["added_triangles"]
        atomic_json(folder / "report.json", record, compact=True)
        result = copy.deepcopy(city)
        result["redistribution_approved"] = False  # Parent approval cannot approve newly added geography.
        result.update(map=prefix+"/map.json", scene=scene, attribution=prefix+"/ATTRIBUTION.md",
                      expansion=prefix+"/report.json",
                      generation_sources=dict(layout=prefix+"/sources/layout.geojson", manifest=prefix+"/sources/manifest.json"))
        for path in folder.rglob("*"):
            if path.is_file():
                result["files"][path.relative_to(temporary).as_posix()] = digest(path)
        contracts = report.get("reviewed_preservation", {}).get("finish_contracts")
        if contracts:
            from tools.map_finish_preservation import continue_pipeline
            continue_pipeline(temporary, parent, city, result, data, prefix, contracts)
        from tools.scenery_materials import rebase_scene_paths
        rebase_scene_paths(temporary, city, result, prefix+"/inherited_materials.json")
        atomic_json(temporary / "city.json", result)
        if report.get("added_open_structures"):
            from tools.map_roof_additions import publish as publish_roofs
            record["new_area_roofs"] = publish_roofs(parent, temporary/"city.json", prefix+"/new_roofs")
            added_count = record["new_area_roofs"]["added_layers"]
            record["counts"].update(added_roofs=added_count, added_roof_triangles=added_count*12,
                                     added_triangles=record["counts"]["added_base_triangles"]+added_count*12)
            atomic_json(folder/"report.json", record, compact=True)
            result = read_json(temporary/"city.json")
            result["files"][result["expansion"]] = digest(folder/"report.json")
            atomic_json(temporary/"city.json", result)
        from tools.scenery_materials import audit
        old_targets = {("base", scene, node["name"]) for node in parent_gltf["nodes"] if "mesh" in node}
        materials = audit(temporary / "city.json", inherited_scenes=set(city["files"]),
                           preserve_inherited=True, preserved_targets=old_targets)
        if record.get("paving_asphalt_added"):
            from tools.map_paving_preservation import continue_asphalt
            continue_asphalt(materials, paving, record["paving_asphalt_added"][0])
            from tools.scenery_materials import validate_report
            validate_report(materials, result)
        if materials["review_required"]:
            raise ValueError("Scenery material coverage requires review; no automatic unknown-role finish.")
        atomic_json(folder / "scenery_materials.json", materials, compact=True)
        result["scenery_finish"] = prefix+"/scenery_materials.json"
        result["files"][result["scenery_finish"]] = digest(folder / "scenery_materials.json")
        atomic_json(temporary / "city.json", result)
        from tools.city_coverage import publish
        publish(temporary / "city.json", prefix+"/coverage", compact=True)
        check_capacity(temporary, city["files"])
        # Assembly adds files and a combined base scene. Recheck the full
        # portable inventory before publishing a reviewed expansion.
        from tools.map_native_resources import MAX_JSON_BYTES
        portable = preserve_reviewed or (folder / "combined.gltf").stat().st_size > MAX_JSON_BYTES
        final = (transfer_profile if portable else validate)(temporary / "city.json")
        if city.get("traffic_data"):
            from tools.map_traffic_preservation import inventory as traffic_inventory
            traffic_inventory(temporary/"city.json", final, data)
        if contracts:
            from tools.map_finish_preservation import inventory as finish_inventory
            finish_inventory(temporary / "city.json", final, data)
        if any(final["files"].get(path) != value or digest(temporary/path) != value for path, value in city["files"].items()):
            raise ValueError("Expanded package would change inherited asset bytes.")
        if (digest(parent) != parent_hash or digest(cache) != cache_hash or validate(parent) != city):
            raise ValueError("Parent/cache changed during assembly.")
        validate_cache(cache)
        check_capacity(temporary, city["files"])
        if output.exists():
            raise ValueError("Expansion destination appeared during assembly.")
        temporary.rename(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # Only this invocation's private candidate.
    return record

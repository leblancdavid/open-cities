"""Preserve bounded pipeline decision state and static presentation, without finishing new geography."""
import copy
import math
import re

from tools.city_package import asset_path, digest, validate_inspection_views, validate_presentation, vector
from tools.embedded_geometry import inspection_metadata
from tools.city_mapped_paving import GROUND_FINISHES, MAX_TRIANGLES, ground_candidate, material
from tools.map_generator import atomic_json, signature
from tools.map_road_paint_preservation import FIELDS as ROAD_PAINT_FIELDS, inventory as road_paint_inventory
from tools.map_design_preservation import FIELDS as DESIGN_FIELDS, inventory as design_inventory
from tools.map_terrain_migration_archive import FIELD as TERRAIN_MIGRATION, inventory as terrain_migration_inventory
from tools.map_rendering_preservation import FIELD as RENDERING_REPAIRS, inventory as rendering_inventory
from tools.map_ground_finish_archive import FIELD as GROUND_FINISH, inventory as ground_finish_inventory
from tools.map_bridge_finish_preservation import FIELD as BRIDGE_FINISH, inventory as bridge_finish_inventory
from tools.map_facade_relief_preservation import FIELD as FACADE_RELIEF, inventory as facade_inventory
from tools.map_window_shade_preservation import FIELD as WINDOW_SHADES, inventory as shade_inventory
from tools.map_urban_surface_preservation import FIELD as URBAN_SURFACES, inventory as urban_inventory
from tools.map_typography_preservation import FIELDS as LETTERING_FIELDS, inventory as lettering_inventory
from tools.map_frontage_preservation import FIELD as FRONTAGE, inventory as frontage_inventory
from tools.map_lamp_preservation import FIELD as LAMP_PROPS, inventory as lamp_inventory
from tools.map_bicycle_rack_preservation import FIELD as BICYCLE_RACKS, inventory as rack_inventory
from tools.map_intersection_preservation import FIELD as INTERSECTIONS, inventory as intersection_inventory
from tools.map_pedestrian_preservation import FIELD as PEDESTRIAN, inventory as pedestrian_inventory
from tools.map_riverfront_preservation import FIELD as RIVERFRONT, inventory as riverfront_inventory
from tools.map_street_life_preservation import FIELD as STREET_LIFE, inventory as street_life_inventory
from tools.map_occupancy_preservation import FIELD as OCCUPANCY, inventory as occupancy_inventory
from tools.map_scenery_preservation import FIELD as SCENERY, inventory as scenery_inventory
from tools.map_vegetation_preservation import FIELD as VEGETATION, inventory as vegetation_inventory
from tools.map_landscape_preservation import inventory as landscape_inventory
from tools import map_approved_overrides as approvals
from tools import map_natural_preservation as natural
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import load_city_state, state_record

CAPABILITY = "static_finish_state_expansion_v1"
GROUND_FIELDS = {contract[0] for contract in GROUND_FINISHES.values()}
FIELDS = ({"pipeline", "presentation", "terrain_sidewalks", "iteration", "mapped_woodland", "inspection_views",
             "mapped_open_roofs", "glazing", TERRAIN_MIGRATION, RENDERING_REPAIRS, GROUND_FINISH, FACADE_RELIEF,
              WINDOW_SHADES, URBAN_SURFACES, FRONTAGE, LAMP_PROPS, BICYCLE_RACKS, INTERSECTIONS, PEDESTRIAN,
              RIVERFRONT, STREET_LIFE, OCCUPANCY, SCENERY, VEGETATION, BRIDGE_FINISH}
           | GROUND_FIELDS | ROAD_PAINT_FIELDS | DESIGN_FIELDS | LETTERING_FIELDS | natural.FIELDS)
NEW_AREA_REASON = "Expansion source blockout only; no new pipeline template/material/placement choice has been generated."


def policy():
    value = read_json(ROOT / "config/map_generator.json")["capabilities"][CAPABILITY]
    if value["status"] != "available_with_review_limits" or value["automatic_selection"] is not False:
        raise ValueError("Finish-state preservation requires its review-limited capability.")
    return value


def missing_finish_reports(parent, city):
    """A live layer or material assignment still needs its owner after a path rebase."""
    from tools.city_bridge_finish import COPING_NODE

    missing = set()
    if BRIDGE_FINISH not in city and any(layer["scene"].startswith("bridge_finish/")
                                         for layer in city.get("visual_layers", [])):
        missing.add(BRIDGE_FINISH)
    bridge = city.get(BRIDGE_FINISH)
    if isinstance(bridge, str) and bridge.startswith("bridge_finish/") and not city.get("iteration"):
        if "iteration/"+bridge.removeprefix("bridge_finish/") in city["files"]:
            missing.add("iteration")
    if city.get("scenery_finish") and not {BRIDGE_FINISH, GROUND_FINISH} <= city.keys():
        assignments = read_json(asset_path(parent, city["scenery_finish"]))["assignments"]
        if BRIDGE_FINISH not in city and any(row["mesh"] == COPING_NODE for row in assignments):
            missing.add(BRIDGE_FINISH)
        if GROUND_FINISH not in city and (city["scenery_finish"].startswith("ground_finish/") or
                any(row.get("basis") == "explicit_ground_finish_policy_v1" for row in assignments)):
            missing.add(GROUND_FINISH)
    return sorted(missing)


def document(parent, city, relative, limits):
    if relative not in city["files"]:
        raise ValueError("Finish-state dependency must be hashed: "+str(relative))
    path = asset_path(parent, relative)
    if path.stat().st_size > limits["maximum_json_bytes"]:
        raise ValueError("Finish-state JSON exceeds its byte budget.")
    value = read_json(path)
    if not isinstance(value, dict):
        raise ValueError("Finish-state dependency must be an object: "+relative)
    return value


def ground_inventory(parent, city, data, limits):
    if not any(city.get(field) for field in GROUND_FIELDS):
        return {}
    from shapely.geometry import shape
    from shapely.ops import transform
    from tools.city_scenery import projection
    from tools.map_expansion import features, source_evidence, source_paths

    layout, _ = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    project = projection(data["georeference"]["origin_lon_lat"])
    layers = {row["scene"] for row in city.get("visual_layers", [])}
    result = {}
    for cover, (field, suffix, basis, kind, _) in GROUND_FINISHES.items():
        if not city.get(field):
            continue
        path = city[field]
        report = document(parent, city, path, limits)
        rows = report.get("placements")
        if (report.get("schema_version") != 1 or report.get("kind") != kind or
                report.get("collision_changed") is not False or report.get("access_verified") is not False or
                report.get("source_layout_sha256") not in city["files"].values() or
                not isinstance(rows, list) or not rows):
            raise ValueError("Unsupported inherited mapped ground report: "+field)
        evidence, scenes, triangles = {}, set(), 0
        for row in rows:
            identity, scene = row["source_feature_id"], row.get("scene")
            feature = source.get(identity)
            tags = feature["properties"] if feature else {}
            if (identity in evidence or scene in scenes or scene not in layers or
                    row.get("anchor_id") != f"{identity}/{suffix}/v1" or row.get("basis") != basis or
                    type(row.get("triangles")) is not int or row["triangles"] < 1 or
                    not ground_candidate(cover, tags) or (cover == "parking" and material(tags) is None) or
                    row.get("material") != ("grass" if cover == "grass" else tags.get("surface"))):
                raise ValueError("Inherited mapped ground placement lost its source or layer binding: "+field)
            area = shape(row["geometry"])
            mapped = transform(project, shape(feature["geometry"]))
            if (not area.is_valid or area.area < 20 or not mapped.buffer(1e-7).covers(area)):
                raise ValueError("Inherited mapped ground footprint no longer fits its source area: "+field)
            evidence[identity] = source_evidence(feature)
            scenes.add(scene)
            triangles += row["triangles"]
        if triangles > MAX_TRIANGLES or ("triangles" in report and report["triangles"] != triangles):
            raise ValueError("Inherited mapped ground triangle inventory changed: "+field)
        result[field] = dict(report=path, report_sha256=city["files"][path], source_evidence=evidence,
                             triangles=triangles)
    return result


def woodland_inventory(parent, city, data, limits):
    from shapely.geometry import Polygon, shape
    from shapely.ops import transform
    from tools.city_mapped_woodland import MAX_TREES, tree_base, tree_envelope
    from tools.city_occupancy import TREE_FORMS
    from tools.city_scenery import projection
    from tools.city_urban_surfaces import ground_faces
    from tools.map_expansion import features, source_evidence, source_paths
    from tools.placement_surfaces import TriangleSurface, support_policy

    path = city["mapped_woodland"]
    report = document(parent, city, path, limits)
    trees = report.get("trees")
    if (report.get("schema_version") != 1 or report.get("kind") != "MAPPED_WOODLAND_TREES" or
            report.get("collision_changed") is not False or report.get("access_verified") is not False or
            report.get("source_layout_sha256") not in city["files"].values() or
            not isinstance(trees, list) or not 1 <= len(trees) <= MAX_TREES):
        raise ValueError("Unsupported inherited woodland placement report.")
    layout, _ = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    project = projection(data["georeference"]["origin_lon_lat"])
    surface = TriangleSurface(ground_faces(parent, city))
    support_limits = support_policy()
    layers = {row["scene"]: row for row in city.get("visual_layers", [])}
    bindings, scenes = {}, set()
    for tree in trees:
        identity, anchor = tree["source_feature_id"], tree["anchor_id"]
        scene, position, scale, form = (tree.get(key) for key in ("scene", "position", "scale", "form"))
        feature = source.get(identity)
        if (anchor in bindings or not re.fullmatch(re.escape(identity)+r"/woodland-tree/[0-5]", anchor) or
                scene in scenes or scene not in layers or not re.fullmatch(r"mapped_woodland/[0-9a-f]{16}/tree_\d+\.gltf", scene) or
                not vector(position) or layers[scene].get("translation") != position or
                type(scale) not in (int, float) or not .95 <= scale <= 1.26 or
                type(form) is not int or not 0 <= form < len(TREE_FORMS) or
                tree.get("kit") != "park_planting" or tree.get("kit_version") != 4 or
                tree.get("basis") != "mapped_woodland_inferred_tree" or
                feature is None or feature["properties"].get("natural") != "wood"):
            raise ValueError("Inherited woodland tree lost its source or original layer binding.")
        x, y, z = position
        envelope = tree_envelope(x, z, form, scale)
        area = transform(project, shape(feature["geometry"]))
        if (area.geom_type not in ("Polygon", "MultiPolygon") or not area.is_valid or
                not area.buffer(1e-7).covers(envelope) or not Polygon(tree["footprint"]).equals(envelope)):
            raise ValueError("An inherited woodland crown no longer fits its mapped woodland.")
        support = surface.qualify(tree_base(x, z, scale), support_limits)
        if (support["support_sha256"] != tree.get("support", {}).get("support_sha256") or
                not math.isclose(support["elevation_m"]-.02, y, abs_tol=1e-8, rel_tol=0)):
            raise ValueError("Inherited woodland trunk support changed.")
        bindings[anchor] = dict(scene=scene, source=source_evidence(feature), support=support["support_sha256"])
        scenes.add(scene)
    return dict(report=path, report_sha256=city["files"][path], bindings=bindings)


def roof_inventory(parent, city, data, limits):
    from tools.city_open_roofs import CAPABILITY as ROOF_CAPABILITY, retained_roofs, roof_report
    from tools.map_expansion import features, source_paths

    capability = "mapped_flat_open_roof_preservation_v1"
    policy = read_json(ROOT/"config/map_generator.json")["capabilities"][capability]
    if policy["status"] != "available_with_review_limits" or policy["automatic_selection"] is not False:
        raise ValueError("Open-roof preservation requires its declared review-limited capability.")
    path = city["mapped_open_roofs"]
    document(parent, city, path, limits)
    report = roof_report(parent, city)
    layout, _ = source_paths(city)
    source = features(read_json(asset_path(parent, layout)))
    rows, _ = retained_roofs(parent, city, data, source, prior=report)
    return dict(capability=capability, visual_capability=ROOF_CAPABILITY, report=path, report_sha256=city["files"][path],
                placements_sha256=signature(rows), triangles=report["triangles"],
                retained_source_ids=sorted(row["source_feature_id"] for row in rows),
                supports_verified=False, access_verified=False, collision_changed=False,
                new_roof_geometry=False)


def presentation_profile(parent, city, data, limits):
    """Validate all controller fields before accepting a presentation."""
    profile = document(parent, city, city["presentation"], limits)
    validate_presentation(profile)
    allowed = {"schema_version", "description", "policy", "lighting", "materials", "paving_axis",
               "furniture", "architectural_glazing", "landscape"}
    lighting_keys = {"sun_energy", "sun_color", "ambient_energy", "ambient_color", "shadow_distance_m"}
    if set(profile)-allowed:
        raise ValueError("Unsupported presentation fields require review: "+", ".join(sorted(set(profile)-allowed)))
    landscape = landscape_inventory(parent, city, data, profile) if "landscape" in profile else None
    water_only = (landscape and set(profile) == {"schema_version", "landscape"} and
                  landscape["native"]["backdrop"] == "none")
    if not water_only and (set(profile.get("lighting", {}))-lighting_keys or
            not {"sun_energy", "ambient_energy", "shadow_distance_m"} <= profile.get("lighting", {}).keys()):
        raise ValueError("Only bounded static lighting is supported.")
    return profile, landscape


def inventory(parent, city, data):
    approved = approvals.inventory(parent, city, data)
    if not approved and not any(city.get(field) for field in FIELDS):
        return None
    limits = policy()
    if city.get("glazing") and not city.get("presentation"):
        raise ValueError("Inherited glazing requires its frozen presentation profile.")
    result = dict(capability=CAPABILITY)
    if approved:
        result[approvals.FIELD] = approved
    ground = ground_inventory(parent, city, data, limits)
    if ground:
        result["mapped_ground"] = ground
    if any(city.get(field) for field in ROAD_PAINT_FIELDS):
        result["road_paint"] = road_paint_inventory(parent, city, data, limits)
    if city.get("mapped_woodland"):
        result["mapped_woodland"] = woodland_inventory(parent, city, data, limits)
    if city.get("mapped_open_roofs"):
        result["mapped_open_roofs"] = roof_inventory(parent, city, data, limits)
    if city.get("inspection_views"):
        validate_inspection_views(city["inspection_views"])
        result["inspection_views"] = dict(count=len(city["inspection_views"]),
                                          sha256=signature(city["inspection_views"]))
    if DESIGN_FIELDS.intersection(city):
        result["historical_design"] = design_inventory(parent, city, data)
    if TERRAIN_MIGRATION in city:
        result[TERRAIN_MIGRATION] = terrain_migration_inventory(parent, city, data)
    if RENDERING_REPAIRS in city:
        result[RENDERING_REPAIRS] = rendering_inventory(parent, city, data)
    if GROUND_FINISH in city:
        ground_finish = ground_finish_inventory(parent, city, data)
        if ground_finish:
            result[GROUND_FINISH] = ground_finish
    if BRIDGE_FINISH in city:
        result[BRIDGE_FINISH] = bridge_finish_inventory(parent, city, data)
    if FACADE_RELIEF in city:
        result[FACADE_RELIEF] = facade_inventory(parent, city, data)
    if WINDOW_SHADES in city:
        result[WINDOW_SHADES] = shade_inventory(parent, city, data)
    if URBAN_SURFACES in city:
        result[URBAN_SURFACES] = urban_inventory(parent, city, data)
    if LETTERING_FIELDS.intersection(city):
        result["typography"] = lettering_inventory(parent, city, data)
    if FRONTAGE in city:
        result[FRONTAGE] = frontage_inventory(parent, city, data)
    if LAMP_PROPS in city:
        result[LAMP_PROPS] = lamp_inventory(parent, city, data)
    if BICYCLE_RACKS in city:
        result[BICYCLE_RACKS] = rack_inventory(parent, city, data)
    if INTERSECTIONS in city:
        result[INTERSECTIONS] = intersection_inventory(parent, city, data)
    if PEDESTRIAN in city:
        result[PEDESTRIAN] = pedestrian_inventory(parent, city, data)
    if RIVERFRONT in city:
        result[RIVERFRONT] = riverfront_inventory(parent, city, data)
    if STREET_LIFE in city:
        result[STREET_LIFE] = street_life_inventory(parent, city, data)
    if OCCUPANCY in city:
        result[OCCUPANCY] = occupancy_inventory(parent, city, data)
    if SCENERY in city:
        result[SCENERY] = scenery_inventory(parent, city, data, result.get(OCCUPANCY))
    if VEGETATION in city:
        result[VEGETATION] = vegetation_inventory(parent, city, data)
    if natural.FIELDS.intersection(city):
        result[natural.FIELD] = natural.inventory(parent, city, data, result)
    if city.get("iteration"):
        from tools.map_iteration_preservation import inventory as iteration_inventory
        result["iteration"] = iteration_inventory(parent, city, data)
    if city.get("terrain_sidewalks"):
        from tools.map_sidewalk_preservation import inventory as sidewalk_inventory
        result["terrain_sidewalks"] = sidewalk_inventory(parent, city, data)
    if city.get("presentation"):
        relative = city["presentation"]
        profile, landscape = presentation_profile(parent, city, data, limits)
        if landscape:
            result["landscape"] = landscape
        if city.get("glazing") or "architectural_glazing" in profile:
            from tools.map_glazing_preservation import inventory as glazing_inventory
            result["glazing"] = glazing_inventory(parent, city, data)
        material_keys = {"kind", "color", "variation", "joint_spacing_m", "joint_width_m", "coordinates"}
        selectors = set()
        for entry in city["visual_overrides"]:
            scene = inspection_metadata(asset_path(parent, entry["scene"]))
            selectors.update(node.get("name") for node in scene["nodes"] if "mesh" in node)
        paving = result.get(RENDERING_REPAIRS, {}).get("paving_uv")
        for name, spec in profile.get("materials", {}).items():
            coordinate_mode = "road_uv" if paving and name == "sidewalk" else "world"
            if name not in selectors or set(spec)-material_keys or spec.get("coordinates", "world") != coordinate_mode:
                raise ValueError("Presentation needs an existing replacement mesh and world-coordinate static material: "+name)
        if "furniture" in profile:
            from tools.city_finish import validate_furniture
            validate_furniture(profile["furniture"])  # Metadata only; never rerun placement.
        result["presentation"] = dict(path=relative, sha256=city["files"][relative],
                                      material_selectors=sorted(profile.get("materials", {})))
    if city.get("pipeline"):
        relative = city["pipeline"]
        report = document(parent, city, relative, limits)
        if report.get("schema_version") != 1 or report.get("kind") != "CITY_PIPELINE_BUILD":
            raise ValueError("Unsupported pipeline report contract.")
        choices_path = report.get("choices")
        choices = document(parent, city, choices_path, limits)
        from tools.city_pipeline import load_choices
        seed = choices.get("seed")
        if not isinstance(seed, str) or not seed:
            raise ValueError("Pipeline choices require a frozen seed.")
        rows = load_choices(asset_path(parent, choices_path), seed)
        if len(rows) > limits["maximum_choice_rows"]:
            raise ValueError("Pipeline choice budget exceeded; inherited rows cannot be dropped.")
        ids = {row["id"] for row in data["buildings"]}
        if any(not isinstance(key, str) or not key for key in rows) or set(rows) != ids:
            raise ValueError("Pipeline choices must cover the inherited building IDs exactly; ID migration needs review.")
        elevation, support = load_city_state(parent)
        expected_terrain = state_record(elevation, support)
        if (choices.get("terrain_state") != expected_terrain or
                choices.get("source_georeference") != data["georeference"] or
                choices.get("source_map_sha256") != city["files"][city["map"]]):
            raise ValueError("Pipeline choice map/terrain frame is stale; migrate its state explicitly.")
        if not isinstance(choices.get("profile"), dict) or choices["profile"].get("seed") != seed:
            raise ValueError("Pipeline profile and choice seed differ.")
        if report.get("profile") and document(parent, city, report["profile"], limits) != choices["profile"]:
            raise ValueError("Pipeline continuation profile differs from its frozen choices.")
        overrides = {entry.get("building_id"): entry for entry in city["visual_overrides"]}
        for key, row in rows.items():
            if type(row.get("applied", False)) is not bool:
                raise ValueError("Pipeline applied choice must be a boolean: "+key)
            if row.get("status") == "ready" and row.get("applied") is not True:
                raise ValueError("Incomplete ready pipeline choice needs its applied asset: "+key)
            if (row.get("applied") or row.get("protected_override")) and key not in overrides:
                raise ValueError("Applied/protected pipeline choice has no inherited asset: "+key)
            if row.get("surface_materials") or overrides.get(key, {}).get("surface_materials"):
                from tools.surface_policy import signatures
                selections = row.get("surface_materials", {})
                if (overrides.get(key, {}).get("surface_materials") != selections or
                        signatures(selections) != row.get("surface_material_signatures")):
                    raise ValueError("Pinned pipeline material selection/definition differs from the inherited asset: "+key)
        if (not isinstance(report.get("stages"), list) or not isinstance(report.get("review_queue"), list) or
                any(not isinstance(row, dict) or not isinstance(row.get("stage"), str) or
                    not isinstance(row.get("status"), str) for row in report["stages"]) or
                any(not isinstance(row, dict) for row in report["review_queue"])):
            raise ValueError("Pipeline report needs explicit stage and review inventories.")
        result["pipeline"] = dict(
            report=relative, report_sha256=city["files"][relative],
            choices=choices_path, choices_sha256=city["files"][choices_path], seed=seed,
            inherited_feature_ids=sorted(rows), rows_sha256=signature([rows[key] for key in sorted(rows)]))
    return result


def continue_pipeline(root, parent, original, result, data, prefix, contracts):
    """Archive old bytes; rebase state metadata and defer every new feature."""
    if contracts and "iteration" in contracts:
        from tools.map_iteration_preservation import continue_state
        continue_state(root, parent, original, result, data, prefix, contracts["iteration"])
    if contracts and "terrain_sidewalks" in contracts:
        from tools.map_sidewalk_preservation import continue_state
        continue_state(root, parent, original, result, data, prefix, contracts["terrain_sidewalks"])
    if not contracts or "pipeline" not in contracts:
        return
    record = contracts["pipeline"]
    choices = copy.deepcopy(read_json(asset_path(parent, record["choices"])))
    inherited = set(record["inherited_feature_ids"])
    added = sorted({row["id"] for row in data["buildings"]}-inherited)
    reason = NEW_AREA_REASON
    choices["buildings"] += [dict(id=key, status="review_required", reason=reason, applied=False) for key in added]
    if len(choices["buildings"]) > policy()["maximum_choice_rows"]:
        raise ValueError("Expanded pipeline choice budget exceeded; inherited rows cannot be dropped.")
    elevation = read_json(root / data["terrain"]["source"])
    choices.update(source_city_sha256=digest(parent), source_map_sha256=result["files"][result["map"]],
                   source_georeference=copy.deepcopy(data["georeference"]),
                   terrain_state=state_record(elevation, data["terrain"]["support_grid"]),
                   source_import_skips=copy.deepcopy(data.get("skipped", [])),
                   source_import_warnings=copy.deepcopy(data.get("source_warnings", [])),
                   inherited_choices=dict(path=record["choices"], sha256=record["choices_sha256"]),
                   continuation="Preserved inherited decisions; new geography is unassessed, not automatically finished.")
    folder = root / prefix / "pipeline"
    folder.mkdir()
    choices_path = prefix+"/pipeline/choices.json"
    atomic_json(folder / "choices.json", choices)
    atomic_json(folder / "profile.json", choices["profile"])
    report = copy.deepcopy(read_json(asset_path(parent, record["report"])))
    stages = []
    for stage in report["stages"]:
        row = copy.deepcopy(stage)
        row["scope"] = "inherited_area"
        row["source_status"] = row["status"]
        if row["status"] in ("applied", "validated"):
            row["status"] = "preserved"
        stages.append(row)
    stages.append(dict(stage="expansion_state_continuation", status="review_required",
                       scope="new_area", reason=reason))
    report.update(choices=choices_path, profile=prefix+"/pipeline/profile.json",
                  stages=stages, review_required=True,
                  source_city_sha256=digest(parent), network_used=False, collision_changed=False,
                  continuation=dict(capability=CAPABILITY, **record, added_feature_ids=added),
                  policy="State continuation only. No template, prop, material or rights approval for new geography.")
    report["review_queue"] += [dict(kind="building", feature_id=key, status="review_required", reason=reason)
                               for key in added]
    report["review_queue"].append(dict(kind="stage", stage="expansion_state_continuation",
                                      status="review_required", reason=reason))
    atomic_json(folder / "report.json", report)
    for path in folder.iterdir():
        result["files"][path.relative_to(root).as_posix()] = digest(path)
    result["pipeline"] = prefix+"/pipeline/report.json"


def check_preserved(parent, candidate, old, city, before, after, contracts):
    if not contracts:
        return
    if contracts != inventory(parent, old, before):
        raise ValueError("Inherited finish-state inventory changed.")
    if old.get("presentation") != city.get("presentation"):
        raise ValueError("Inherited presentation reference changed.")
    if approvals.inventory(candidate, city, after) != contracts.get(approvals.FIELD):
        raise ValueError("Inherited approved building override evidence changed.")
    if "landscape" in contracts:
        _, current = presentation_profile(candidate, city, after, policy())
        if current != contracts["landscape"]:
            raise ValueError("Inherited water presentation, geometry or landscape evidence changed.")
    if old.get("mapped_open_roofs") != city.get("mapped_open_roofs"):
        raise ValueError("Inherited open-roof report reference changed.")
    if "historical_design" in contracts and design_inventory(candidate, city, after) != contracts["historical_design"]:
        raise ValueError("Inherited historical design passes or camera inventory changed.")
    if TERRAIN_MIGRATION in contracts and terrain_migration_inventory(candidate, city, after) != contracts[TERRAIN_MIGRATION]:
        raise ValueError("Inherited terrain migration archive changed.")
    if GROUND_FINISH in contracts and ground_finish_inventory(candidate, city, after) != contracts[GROUND_FINISH]:
        raise ValueError("Inherited historical ground finish archive changed.")
    if BRIDGE_FINISH in contracts and bridge_finish_inventory(candidate, city, after) != contracts[BRIDGE_FINISH]:
        raise ValueError("Inherited bridge rail coping or support changed.")
    if FACADE_RELIEF in contracts and facade_inventory(candidate, city, after) != contracts[FACADE_RELIEF]:
        raise ValueError("Inherited facade relief, shell or trim material binding changed.")
    if WINDOW_SHADES in contracts and shade_inventory(candidate, city, after) != contracts[WINDOW_SHADES]:
        raise ValueError("Inherited window shade, shell or material binding changed.")
    if URBAN_SURFACES in contracts and urban_inventory(candidate, city, after) != contracts[URBAN_SURFACES]:
        raise ValueError("Inherited urban apron or concrete material binding changed.")
    if "typography" in contracts and lettering_inventory(candidate, city, after) != contracts["typography"]:
        raise ValueError("Inherited lettering or static owner bindings changed.")
    if FRONTAGE in contracts and frontage_inventory(candidate, city, after) != contracts[FRONTAGE]:
        raise ValueError("Inherited frontage or storefront material binding changed.")
    if LAMP_PROPS in contracts and lamp_inventory(candidate, city, after) != contracts[LAMP_PROPS]:
        raise ValueError("Inherited lamp, support or material binding changed.")
    if BICYCLE_RACKS in contracts and rack_inventory(candidate, city, after) != contracts[BICYCLE_RACKS]:
        raise ValueError("Inherited bicycle rack, mounting feet or reserved envelope changed.")
    if INTERSECTIONS in contracts and intersection_inventory(candidate, city, after) != contracts[INTERSECTIONS]:
        raise ValueError("Inherited intersection controller, crossing or fixture support changed.")
    if PEDESTRIAN in contracts and pedestrian_inventory(candidate, city, after) != contracts[PEDESTRIAN]:
        raise ValueError("Inherited pedestrian routes, visual aprons or planter disposition changed.")
    owners = {}
    if RIVERFRONT in contracts:
        owners[RIVERFRONT] = riverfront_inventory(candidate, city, after)
        if owners[RIVERFRONT] != contracts[RIVERFRONT]:
            raise ValueError("Inherited riverfront landscaping or approach paving changed.")
    if STREET_LIFE in contracts and street_life_inventory(candidate, city, after) != contracts[STREET_LIFE]:
        raise ValueError("Inherited storefront displays or street treatments changed.")
    if OCCUPANCY in contracts:
        owners[OCCUPANCY] = occupancy_inventory(candidate, city, after)
        if owners[OCCUPANCY] != contracts[OCCUPANCY]:
            raise ValueError("Inherited parked vehicles, striped stalls or occupancy scenery ownership changed.")
    if SCENERY in contracts:
        owners[SCENERY] = scenery_inventory(candidate, city, after, owners.get(OCCUPANCY))
        if owners[SCENERY] != contracts[SCENERY]:
            raise ValueError("Inherited reviewed scenery selections, active materials or support changed.")
    if VEGETATION in contracts:
        owners[VEGETATION] = vegetation_inventory(candidate, city, after)
        if owners[VEGETATION] != contracts[VEGETATION]:
            raise ValueError("Inherited planter placement, canopy, support or foliage wind changed.")
    if natural.FIELD in contracts or natural.FIELDS.intersection(city):
        if (any(old.get(k) != city.get(k) for k in natural.FIELDS) or
                natural.inventory(candidate, city, after, owners) != contracts.get(natural.FIELD)):
            raise ValueError("Inherited natural revisions, park trees or bank clusters changed.")
    if RENDERING_REPAIRS in contracts:
        from tools.map_rendering_preservation import check_support
        if rendering_inventory(candidate, city, after) != contracts[RENDERING_REPAIRS]:
            raise ValueError("Inherited rendering repair inventory changed.")
        check_support(parent, candidate)
    if "glazing" in contracts:
        from tools.map_glazing_preservation import inventory as glazing_inventory
        if old.get("glazing") != city.get("glazing") or glazing_inventory(candidate, city, after) != contracts["glazing"]:
            raise ValueError("Inherited glazing report, slots or shader profile changed.")
    if ground_inventory(candidate, city, after, policy()) != contracts.get("mapped_ground", {}):
        raise ValueError("Inherited mapped ground report or source evidence changed.")
    if (any(city.get(field) for field in ROAD_PAINT_FIELDS) or "road_paint" in contracts) and (
            road_paint_inventory(candidate, city, after, policy()) != contracts.get("road_paint", {})):
        raise ValueError("Inherited road paint report or source evidence changed.")
    if "mapped_woodland" in contracts and woodland_inventory(candidate, city, after, policy()) != contracts["mapped_woodland"]:
        raise ValueError("Inherited woodland source or support evidence changed.")
    if "mapped_open_roofs" in contracts and roof_inventory(candidate, city, after, policy()) != contracts["mapped_open_roofs"]:
        raise ValueError("Inherited open-roof source, assets or support evidence changed.")
    if "iteration" in contracts:
        from tools.map_iteration_preservation import check_preserved as check_iteration
        check_iteration(parent, candidate, old, city, before, after, contracts["iteration"])
    if "terrain_sidewalks" in contracts:
        from tools.map_sidewalk_preservation import check_preserved as check_sidewalks
        check_sidewalks(parent, candidate, old, city, before, after, contracts["terrain_sidewalks"])
    if "pipeline" not in contracts:
        return
    source = contracts["pipeline"]
    report = read_json(asset_path(candidate, city["pipeline"]))
    choices = read_json(asset_path(candidate, report["choices"]))
    prior = read_json(asset_path(parent, source["choices"]))
    rows = {row["id"]: row for row in choices["buildings"]}
    expected_added = sorted({row["id"] for row in after["buildings"]}-set(source["inherited_feature_ids"]))
    if (len(rows) != len(choices["buildings"]) or any(rows.get(row["id"]) != row for row in prior["buildings"]) or
            set(rows) != {row["id"] for row in after["buildings"]} or
            any(rows[key].get("status") != "review_required" or rows[key].get("applied") is not False
                or set(rows[key])-{"id", "status", "reason", "applied"} or rows[key].get("reason") != NEW_AREA_REASON
                for key in expected_added)):
        raise ValueError("Inherited pipeline rows changed or new features were silently assigned choices.")
    current = inventory(candidate, city, after)["pipeline"]
    if (current["seed"] != source["seed"] or
            report.get("continuation") != dict(capability=CAPABILITY, **source, added_feature_ids=expected_added) or
            report.get("review_required") is not True):
        raise ValueError("Pipeline continuation lineage/review contract changed.")
    for key in ("profile", "registry", "prop_kits"):
        if choices.get(key) != prior.get(key):
            raise ValueError("Frozen pipeline configuration changed: "+key)
    if document(candidate, city, report.get("profile"), policy()) != prior["profile"]:
        raise ValueError("Portable pipeline profile changed.")
    source_report = read_json(asset_path(parent, source["report"]))
    expected_queue = copy.deepcopy(source_report["review_queue"])
    expected_queue += [dict(kind="building", feature_id=key, status="review_required", reason=NEW_AREA_REASON)
                       for key in expected_added]
    expected_queue.append(dict(kind="stage", stage="expansion_state_continuation",
                               status="review_required", reason=NEW_AREA_REASON))
    expected_stages = copy.deepcopy(source_report["stages"])
    for row in expected_stages:
        row["scope"] = "inherited_area"
        row["source_status"] = row["status"]
        if row["status"] in ("applied", "validated"):
            row["status"] = "preserved"
    expected_stages.append(dict(stage="expansion_state_continuation", status="review_required",
                                scope="new_area", reason=NEW_AREA_REASON))
    if report.get("review_queue") != expected_queue or report.get("stages") != expected_stages:
        raise ValueError("Pipeline continuation lost reviews or claimed new finishing.")

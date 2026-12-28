"""Audit and finish shared scenery roles offline, without rewriting any mesh."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct

from tools.city_package import asset_path, digest, validate
from tools.city_surface_materials import eligible
from tools.reconstruct import ROOT, read_json, write_json
from tools.surface_materials import catalog, validate_selection
from tools.surface_policy import signature


def policy():
    data = read_json(ROOT / "config/scenery_materials.json")
    if data.get("schema_version") != 1:
        raise ValueError("Unsupported scenery material policy.")
    for name in [*data["roles"].values(), *data["vehicle_roles"].values(),
                 *(v for v in data["semantic_roles"].values() if v)]:
        validate_selection({"surface": dict(material=name, strength=data["strength"])})
    return data


def gltf_data(path):
    if path.suffix == ".gltf":
        return read_json(path)
    data = path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF" or struct.unpack_from("<I", data, 16)[0] != 0x4e4f534a:
        raise ValueError("Expected inspectable glTF/GLB JSON.")
    return json.loads(data[20:20+struct.unpack_from("<I", data, 12)[0]])


def legacy_roles(cfg):
    """Exact compatibility with shared color-batched exporters, NOT color inference."""
    roles = {}

    def register(prefix, color, role):
        for key in (prefix+"_".join(str(round(v, 5)).replace(".", "_") for v in color),
                    prefix+re.sub("[^0-9A-Za-z]", "_", "_".join(map(str, color)))):
            roles.setdefault(key, set()).add(role)

    for spec in read_json(ROOT / "config/frontage_styles.json")["styles"].values():
        for role in ("accent", "secondary", "metal", "glass"):
            for prefix in ("Frontage_", "Detail_"):
                register(prefix, spec[role], role)
    palettes = [s["palette"] for s in read_json(ROOT / "config/architecture_styles.json")["styles"].values()]
    palettes.append(read_json(ROOT / "config/regularized_building.json")["palette"])
    for palette in palettes:
        for prefix in ("Frontage_", "Detail_"):
            register(prefix, palette["trim"], "stone")
    detail_palette = dict(shade=[.66, .64, .54], shade_cool=[.43, .51, .52],
                          metal=[.22, .26, .27], equipment=[.52, .55, .52],
                          vent=[.18, .23, .24], lamp=[.87, .79, .56], lettering=[.89, .84, .69])
    for role, color in detail_palette.items():
        register("Detail_", color, role)
    return {key: {cfg["semantic_roles"][role] for role in values} for key, values in roles.items()}


def classify_material(name, material, node, cfg, legacy):
    semantics = material.get("extras", {}).get("surface_roles")
    if semantics:
        mapped = {cfg["semantic_roles"].get(role, "unknown") for role in semantics}
        if len(mapped) == 1 and "unknown" not in mapped:
            return next(iter(mapped)), "semantic_export_metadata"
    if name in cfg["clean_roles"]:
        return None, "intentional_clean_lettering"
    if name in cfg["roles"]:
        return cfg["roles"][name], "shared_kit_role"
    if name.startswith("Car_") and name[4:] in cfg["vehicle_roles"]:
        return cfg["vehicle_roles"][name[4:]], "shared_vehicle_role"
    duplicate = re.fullmatch(r"Car_(paint|roof)\d+", name)
    if duplicate and re.fullmatch(r"ParkedCars_\d+", node):
        return cfg["vehicle_roles"][duplicate[1]], "shared_vehicle_role"
    if name in legacy and len(legacy[name]) == 1:
        return next(iter(legacy[name])), "exact_legacy_kit_contract"
    if re.fullmatch(r".+_inferred_wall_\d+", name):
        return "plaster_smooth", "neutral_blockout_microfinish"
    if re.fullmatch(r".+_inferred_roof_\d+", name):
        return "roof_membrane", "inferred_roof_microfinish"
    if not name and re.fullmatch(r"ParkedCars_\d+", node):
        roughness = material.get("pbrMetallicRoughness", {}).get("roughnessFactor", 1)
        for value, role in cfg["legacy_vehicle_roughness_roles"].items():
            if abs(roughness-float(value)) < 0.0001:
                return cfg["vehicle_roles"][role], "exact_legacy_vehicle_export_contract"
    return None, "unknown_role_requires_review"


def validate_report(report, city):
    if not isinstance(report, dict) or report.get("schema_version") != 1 or report.get("kind") != "SCENERY_MATERIAL_COVERAGE":
        raise ValueError("Invalid scenery material report.")
    if not isinstance(report.get("assignments"), list) or len(report["assignments"]) > 100000:
        raise ValueError("Invalid scenery material assignments.")
    allowed = dict(base={city["scene"]}, override={e["scene"] for e in city["visual_overrides"]},
                   layer={e["scene"] for e in city.get("visual_layers", [])})
    seen = set()
    for row in report["assignments"]:
        if not isinstance(row, dict) or row.get("scope") not in allowed or row.get("scene") not in allowed[row["scope"]]:
            raise ValueError("Invalid scenery target scene/scope.")
        if (not isinstance(row.get("mesh"), str) or not row["mesh"] or len(row["mesh"]) > 256 or
                not isinstance(row.get("material_name"), str) or
                type(row.get("surface")) is not int or not 0 <= row["surface"] <= 255 or
                row.get("mode") not in ("detail", "special", "standard")):
            raise ValueError("Invalid scenery target selector/mode.")
        validate_selection({"surface": row.get("selection")})
        if "paving_asphalt_source" in row and (
                row["scope"] != "base" or row["surface"] != 0 or row["mode"] != "special" or
                not re.fullmatch(r"expansion_[0-9a-f]{16}_mapped_roads", row["mesh"]) or
                row["paving_asphalt_source"] not in allowed["override"] or
                "paving_uv" not in city.get("rendering_repairs", {})):
            raise ValueError("Invalid scope for an inherited asphalt material assignment.")
        key = (row["scope"], row["scene"], row["mesh"], row["surface"])
        if key in seen:
            raise ValueError("Duplicate scenery target.")
        seen.add(key)
    return report


def check_textured_target(report, expected, *, inherited=False, ground_revision=False):
    """Bind a single shared finish to its assignment and its matching coverage record."""
    selector = {key: expected[key] for key in ("scope", "scene", "mesh", "surface")}
    record = dict(selector, material_name=expected["material_name"])
    textured = dict(record, status="textured", mode=expected["mode"], texture=expected["selection"]["material"])
    if ground_revision:
        textured["ground_finish_revision"] = 1
    allowed = [textured]
    if inherited:
        allowed.append(dict(record, status="inherited_assignment", reason="Exact inherited selection retained."))
    rows = [row for row in report["coverage"] if isinstance(row, dict) and selector.items() <= row.items()]
    if expected not in report["assignments"] or len(rows) != 1 or rows[0] not in allowed:
        raise ValueError("Missing or changed shared material target: "+expected["mesh"])


def audit(city_path, retrofit=False, inherited_scenes=None, preserve_inherited=False, preserved_targets=None):
    from tools.embedded_geometry import inspection_metadata

    city = validate(city_path)
    if inherited_scenes is None:
        inherited_scenes = set(city["files"])
    preserved_targets = set() if preserved_targets is None else preserved_targets
    cfg, legacy = policy(), None
    legacy = legacy_roles(cfg)
    old = read_json(asset_path(city_path, city["scenery_finish"])) if city.get("scenery_finish") else {"assignments": []}
    prior = {(r["scope"], r["scene"], r["mesh"], r["surface"]): r for r in old["assignments"]}
    claimed = {name for e in city["visual_overrides"] for name in e["original_visual_names"]}
    presentation = read_json(asset_path(city_path, city["presentation"])) if city.get("presentation") else {}
    assignments, coverage, visited = [], [], set()
    signature_cache = {}

    def selected_signature(selection):
        key = (selection["material"], selection["strength"])
        if key not in signature_cache:
            signature_cache[key] = signature(selection)
        return signature_cache[key]
    groups = [("base", dict(scene=city["scene"]))]
    groups += [("override", e) for e in city["visual_overrides"]]
    groups += [("layer", e) for e in city.get("visual_layers", [])]
    for scope, entry in groups:
        scene = entry["scene"]
        if (scope, scene) in visited:
            continue
        visited.add((scope, scene))
        path = asset_path(city_path, scene)
        gltf = inspection_metadata(path) if path.suffix == ".gltf" else gltf_data(path)
        generator = gltf.get("asset", {}).get("generator", "")
        owned = generator.startswith("Open Corners") or (
            "Godot" in generator and all(re.fullmatch(r"ParkedCars_\d+", n.get("name", ""))
                                         for n in gltf.get("nodes", []) if "mesh" in n))
        for node in gltf.get("nodes", []):
            name = node.get("name", "")
            if "mesh" not in node or (scope == "base" and name in claimed):
                continue
            for index, primitive in enumerate(gltf["meshes"][node["mesh"]]["primitives"]):
                mat = gltf.get("materials", [])[primitive["material"]] if "material" in primitive else {}
                mat_name = mat.get("name", "")
                key = (scope, scene, name, index)
                record = dict(scope=scope, scene=scene, mesh=name, surface=index, material_name=mat_name)
                if key in prior:
                    assignments.append(copy.deepcopy(prior[key]))
                    changed = selected_signature(prior[key]["selection"]) != prior[key].get("definition_sha256")
                    coverage.append(dict(record, status="review_required" if changed else "inherited_assignment",
                                         reason="Pinned scenery material definition changed; review it explicitly instead of reshuffling."
                                         if changed else "Exact inherited selection retained."))
                    continue
                if mat_name in entry.get("surface_materials", {}):
                    coverage.append(dict(record, status="existing_building_detail"))
                    continue
                if mat_name == "mapped_water" and presentation.get("landscape"):
                    coverage.append(dict(record, status="specialized_water"))
                    continue
                if not eligible(mat) or "COLOR_0" in primitive.get("attributes", {}):
                    coverage.append(dict(record, status="preserved_authored_material"))
                    continue
                if not owned:
                    coverage.append(dict(record, status="review_required", reason="Unrecognized asset owner; do not classify third-party materials by name."))
                    continue
                texture, basis = classify_material(mat_name, mat, name, cfg, legacy)
                if texture is None:
                    coverage.append(dict(record, status="intentional_clean" if basis != "unknown_role_requires_review" else "review_required",
                                         reason=basis))
                    continue
                if ((preserve_inherited and scene in inherited_scenes) or
                        (scope, scene, name) in preserved_targets):
                    coverage.append(dict(record, status="preserved_inherited_material",
                                         reason="Known material role retained without an implicit finish retrofit."))
                    continue
                # Existing known kit layers are permitted; bespoke building
                # overrides require the explicit retrofit operation.
                if scope == "override" and scene in inherited_scenes and not retrofit:
                    coverage.append(dict(record, status="preserved_reviewed_override"))
                    continue
                mode = "detail"
                glazed = scope == "override" and mat_name in entry.get("glazing_materials", [])
                if glazed and not presentation.get("architectural_glazing"):
                    coverage.append(dict(record, status="review_required", reason="Glazing annotation has no render profile; preserve it until reviewed."))
                    continue
                if (scope == "override" and name in presentation.get("materials", {})) or glazed:
                    mode = "special"
                if glazed:
                    texture = "glass_clean"
                if scope == "layer" and entry.get("foliage_wind") and name in ("Vegetation_leaf", "Vegetation_leaf_light", "Vegetation_leaf_dark",
                                                         "Vegetation_ground_leaf", "Vegetation_flower", "Vegetation_flower_center"):
                    mode = "special"
                if scope == "layer" and entry.get("signal_axis") is not None and name in ("Traffic_red", "Traffic_amber", "Traffic_green"):
                    mode = "standard"
                amount = min(cfg["strength"], .25) if texture in ("glass_clean", "vehicle_paint", "lamp_prismatic") else cfg["strength"]
                selection = dict(material=texture, strength=amount)
                assignments.append(dict(record, mode=mode, selection=selection, basis=basis,
                                        definition_sha256=selected_signature(selection)))
                coverage.append(dict(record, status="textured", texture=texture, mode=mode))
    counts = {key: sum(r["status"] == key for r in coverage) for key in sorted({r["status"] for r in coverage})}
    report = dict(schema_version=1, kind="SCENERY_MATERIAL_COVERAGE", policy=cfg,
                  source_manifest_sha256=digest(city_path), assignments=assignments, coverage=coverage, counts=counts,
                  review_required=bool(counts.get("review_required")), geometry_changed=False,
                  collision_changed=False, network_used=False, imagery_used=False)
    return validate_report(report, city)


def coverage_path(report):
    key = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()[:16]
    return f"scenery_finish/{key}/coverage.json"


def build(city_path, output, retrofit=False, inherited_scenes=None):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new and separate scenery finish package.")
    report = audit(city_path, retrofit, inherited_scenes)
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    relative = coverage_path(report)
    write_json(output / relative, report)
    city["files"][relative] = digest(output / relative)
    city["scenery_finish"] = relative
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return report


def rebase_scene_paths(output, original, result, relative):
    """Preserve material selections when an explicit geometry adapter relocates scenes."""
    if not original.get("scenery_finish"):
        return
    output = Path(output)
    report = copy.deepcopy(read_json(output / original["scenery_finish"]))
    mapping = {("base", original["scene"]): {result["scene"]}}
    for scope, field in (("override", "visual_overrides"), ("layer", "visual_layers")):
        before, after = original.get(field, []), result.get(field, [])
        if len(before) != len(after):
            raise ValueError("Material scene rebasing requires preserved visual-entry identity.")
        for old, new in zip(before, after):
            mapping.setdefault((scope, old["scene"]), set()).add(new["scene"])
    for field in ("assignments", "coverage"):
        rows = []
        seen = set()
        for row in report.get(field, []):
            targets = mapping.get((row["scope"], row["scene"]))
            if not targets:
                raise ValueError("Cannot reattach scenery material target to relocated scene.")
            for scene in sorted(targets):
                key = (row["scope"], scene, row["mesh"], row["surface"])
                if key not in seen:
                    rows.append(dict(row, scene=scene))
                    seen.add(key)
        report[field] = rows
    report["counts"] = {key: sum(r["status"] == key for r in report["coverage"])
                        for key in sorted({r["status"] for r in report["coverage"]})}
    report["scene_paths_rebased"] = True
    validate_report(report, result)
    write_json(output / relative, report)
    result["files"][relative] = digest(output / relative)
    result["scenery_finish"] = relative


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--retrofit", action="store_true", help="Explicitly approve adding microfinish to existing plain reviewed surfaces.")
    args = parser.parse_args()
    print(build(args.city, args.output, args.retrofit)["counts"])


if __name__ == "__main__":
    main()

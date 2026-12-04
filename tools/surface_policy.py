"""Deterministic inferred material policy for NEW shared building templates."""
import copy
import hashlib
import json
from pathlib import Path

from tools.building_templates import stable_key
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, read_json
from tools.surface_materials import ASSETS, catalog, validate_selection


def policy(value=None):
    data = copy.deepcopy(value) if value is not None else read_json(ROOT / "config/surface_material_policy.json")
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("Unsupported surface material policy.")
    for section in ("common", "styles", "lowrise"):
        if not isinstance(data.get(section), dict):
            raise ValueError("Missing surface policy section: "+section)
    recipes = [data["common"], *data["styles"].values(), *data["lowrise"].values(),
               {"roof": data.get("pitched_roof")}]
    for recipe in recipes:
        if not isinstance(recipe, dict) or not recipe:
            raise ValueError("Invalid surface policy recipe.")
        for role, spec in recipe.items():
            if role not in ("wall", "roof", "plinth", "trim") or not isinstance(spec, dict):
                raise ValueError("Surface policy may only finish opaque template roles.")
            names = spec.get("materials")
            if not isinstance(names, list) or not names or any(not isinstance(n, str) for n in names) or len(set(names)) != len(names):
                raise ValueError("Surface policy requires unique material candidates.")
            for name in names:
                validate_selection({role: dict(material=name, strength=spec.get("strength"))})
    return data


def signature(selection):
    """Only the chosen definition matters; unrelated catalog additions are safe."""
    spec = catalog()["materials"][selection["material"]]
    data = dict(selection=selection, definition=spec,
                texture_sha256=digest(ASSETS / (selection["material"]+".png")))
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def signatures(selections):
    return {role: signature(spec) for role, spec in selections.items()}


def resolve(feature_id, template, seed, prior=None, previous_signatures=None, policy_data=None):
    if prior:
        validate_selection(prior)
        if signatures(prior) != previous_signatures:
            raise ValueError("Pinned surface definition changed or signature is missing; review materials before rebuilding.")
        return copy.deepcopy(prior)
    data = policy(policy_data)
    if template.get("generator") == "regularized":
        recipe = data["styles"].get(template.get("style"))
    elif template.get("generator") == "lowrise":
        recipe = data["lowrise"].get(template.get("layout"))
    else:
        recipe = None
    if recipe is None:
        raise ValueError("No surface recipe for this template/style; add a reviewed shared or profile-local policy.")
    recipe = dict(data["common"], **recipe)
    if template.get("generator") == "lowrise" and template.get("roof") in ("gable", "hip"):
        recipe["roof"] = data["pitched_roof"]
    return {role: dict(material=min(spec["materials"], key=lambda name: stable_key(seed, feature_id, role+"/"+name)),
                       strength=spec["strength"]) for role, spec in recipe.items()}


def automatic_plan(city_path, templates, seed, previous=None, policy_data=None):
    """Only explicitly supplied NEW template IDs are eligible; never scan by name."""
    from tools.city_surface_materials import eligible
    city = validate(city_path)
    previous = previous or {}
    selections, reviews, preserved = [], [], []
    entries = {e.get("building_id"): e for e in city["visual_overrides"] if e.get("building_id")}
    for feature_id, template in sorted(templates.items()):
        entry = entries.get(feature_id)
        try:
            if entry is None or Path(entry["scene"]).suffix != ".gltf":
                raise ValueError("No inspectable generated glTF for this template.")
            if entry.get("surface_materials"):
                preserved.append(feature_id)
                continue
            old = previous.get(feature_id, {})
            resolved = resolve(feature_id, template, seed, old.get("surface_materials"),
                               old.get("surface_material_signatures"), policy_data)
            gltf = read_json(asset_path(city_path, entry["scene"]))
            materials = gltf.get("materials", [])
            used = {p["material"] for mesh in gltf["meshes"] for p in mesh["primitives"] if "material" in p}
            available = {materials[i].get("name") for i in used}
            for role, spec in resolved.items():
                if role not in available:
                    if old.get("surface_materials", {}).get(role):
                        raise ValueError("Pinned named material disappeared: "+role)
                    continue
                indices = {i for i in used if materials[i].get("name") == role}
                if role in entry.get("glazing_materials", []) or any(not eligible(materials[i]) for i in indices):
                    raise ValueError("Custom/textured/glazed material is protected: "+role)
                if any("COLOR_0" in p.get("attributes", {}) for mesh in gltf["meshes"]
                       for p in mesh["primitives"] if p.get("material") in indices):
                    raise ValueError("Vertex-colored material is protected: "+role)
            rows = [dict(building_id=feature_id, material_name=role, **spec,
                         basis="inferred", approved=True,
                         approval_basis="Configured shared template finish policy, not imagery or survey.")
                    for role, spec in sorted(resolved.items()) if role in available]
            if not rows:
                raise ValueError("No supported opaque named materials.")
            selections.extend(rows)
        except (ValueError, KeyError) as error:
            reviews.append(dict(building_id=feature_id, reason=str(error)))
    return dict(schema_version=1, selections=selections), reviews, preserved


def capture_choices(city, choices):
    """Snapshot explicit and automatic selections into normal expansion state."""
    result = copy.deepcopy(choices)
    entries = {e.get("building_id"): e for e in city["visual_overrides"] if e.get("building_id")}
    for row in result["buildings"]:
        entry = entries.get(row["id"], {})
        if entry.get("surface_materials"):
            same = row.get("surface_materials") == entry["surface_materials"]
            row["surface_materials"] = copy.deepcopy(entry["surface_materials"])
            if not same or not row.get("surface_material_signatures"):
                row["surface_material_signatures"] = signatures(row["surface_materials"])
    return result


def existing_template_plan(city_path, seed, policy_data=None):
    """Explicit retrofit planning only, never run implicitly on inherited overrides."""
    city = validate(city_path)
    templates, skipped = {}, []
    inferred_reports = {"SYNTHETIC_CITY_BUILDING_DESIGN_FIXTURE",
                        "OSM_FOOTPRINT_ARTIST_INFERRED_FACADE_NOT_PHOTO_RECONSTRUCTION",
                        "ARTIST_DESIGNED_FRONTAGE_NOT_SURVEYED"}
    for entry in city["visual_overrides"]:
        feature_id = entry.get("building_id")
        if not feature_id:
            continue
        relative = str(Path(entry["scene"]).parent / "design.json").replace("\\", "/")
        if relative not in city["files"]:
            skipped.append(dict(building_id=feature_id, reason="No shared inferred-template report; reviewed/bespoke override retained."))
            continue
        report = read_json(asset_path(city_path, relative))
        if report.get("generator") == "lowrise":
            templates[feature_id] = dict(generator="lowrise", layout=report.get("layout"), roof=report.get("roof"))
        elif report.get("generator") == "regularized" or report.get("kind") in inferred_reports:
            templates[feature_id] = dict(generator="regularized", style=report.get("style"))
        else:
            skipped.append(dict(building_id=feature_id, reason="Unrecognized design ownership; existing override retained."))
    result, reviews, preserved = automatic_plan(city_path, templates, seed, policy_data=policy_data)
    result.update(source_city_sha256=digest(city_path), seed=seed, reviews=reviews,
                  review_required=bool(reviews), policy=policy(policy_data),
                  skipped=skipped, preserved=preserved,
                  note="Explicit retrofit proposal for inferred templates only; not imagery-based reconstruction.")
    return result

"""Apply explicitly approved named surface details to a NEW city; no inference."""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil

from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json
from tools.surface_materials import ASSETS, catalog, validate_selection


def eligible(material):
    pbr = material.get("pbrMetallicRoughness", {})
    return (material.get("alphaMode", "OPAQUE") == "OPAQUE"
            and not any(key in pbr for key in ("baseColorTexture", "metallicRoughnessTexture"))
            and not any(key in material for key in ("normalTexture", "occlusionTexture", "emissiveTexture"))
            and not any(material.get("emissiveFactor", [0, 0, 0]))
            and not material.get("extensions"))


def run(manifest_path, plan_path, output):
    manifest_path, output = Path(manifest_path), Path(output)
    data, plan = validate(manifest_path), read_json(plan_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty surface output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Surface output must be separate from source.")
    if not isinstance(plan, dict) or plan.get("schema_version") != 1 or not isinstance(plan.get("selections"), list) or not plan["selections"]:
        raise ValueError("Expected a nonempty surface selection plan.")
    if plan.get("source_city_sha256") and plan["source_city_sha256"] != digest(manifest_path):
        raise ValueError("Surface plan source changed; regenerate and review the retrofit plan.")
    result = copy.deepcopy(data)
    selected = []
    seen = set()
    for row in plan["selections"]:
        if not isinstance(row, dict) or row.get("approved") is not True:
            raise ValueError("Each material change needs explicit approval.")
        building_id, name = row.get("building_id"), row.get("material_name")
        if not isinstance(building_id, str) or not isinstance(name, str):
            raise ValueError("Select a stable building_id and material_name.")
        key = (building_id, name)
        if key in seen:
            raise ValueError("Duplicate surface selection.")
        seen.add(key)
        matches = [e for e in result["visual_overrides"] if e.get("building_id") == building_id]
        if len(matches) != 1:
            raise ValueError("Missing/ambiguous building override: "+building_id)
        entry = matches[0]
        selection = dict(material=row.get("material"), strength=row.get("strength", .75))
        validate_selection({name: selection})
        if name in entry.get("surface_materials", {}) or name in entry.get("glazing_materials", []):
            raise ValueError("Existing surface detail/glazing is protected.")
        if row.get("basis") not in ("inferred", "imagery_review"):
            raise ValueError("Separate inferred material choices from imagery review.")
        if row["basis"] == "imagery_review":
            evidence = row.get("evidence")
            if (not isinstance(evidence, dict) or evidence.get("permission_to_process") is not True
                    or any(not isinstance(evidence.get(k), str) or not evidence[k].strip()
                           for k in ("source", "license", "reviewer", "surface"))
                    or not isinstance(evidence.get("confidence"), (int, float))
                    or isinstance(evidence["confidence"], bool) or not 0 <= evidence["confidence"] <= 1):
                raise ValueError("Imagery review requires permission, source, license, reviewer, visible surface and confidence.")
        if Path(entry["scene"]).suffix != ".gltf":
            raise ValueError("Surface adapter requires inspectable generated glTF.")
        gltf = read_json(asset_path(manifest_path, entry["scene"]))
        materials = gltf.get("materials", [])
        indices = {p["material"] for mesh in gltf["meshes"] for p in mesh["primitives"]
                   if "material" in p and materials[p["material"]].get("name") == name}
        if not indices or any(not eligible(materials[i]) for i in indices):
            raise ValueError("Missing or custom/textured material is protected: "+name)
        if any("COLOR_0" in p.get("attributes", {}) for mesh in gltf["meshes"]
               for p in mesh["primitives"] if p.get("material") in indices):
            raise ValueError("Vertex-colored materials are protected.")
        # Existing mesh-role paving finishes win over a material-name annotation.
        presentation = read_json(asset_path(manifest_path, data["presentation"])) if data.get("presentation") else {}
        for node in gltf.get("nodes", []):
            if "mesh" in node and node.get("name") in presentation.get("materials", {}):
                if any(p.get("material") in indices for p in gltf["meshes"][node["mesh"]]["primitives"]):
                    raise ValueError("Existing paving finish is protected.")
        entry.setdefault("surface_materials", {})[name] = selection
        selected.append(copy.deepcopy(row))
    for entry in result["visual_overrides"]:
        if entry.get("surface_materials"):
            validate_selection(entry["surface_materials"])
    # Record exactly which shared asset revision the offline review was made for.
    textures = {r["material"] for r in selected}
    asset_hashes = {name: digest(ASSETS / (name+".png")) for name in sorted(textures)}
    report = dict(kind="REVIEWED_PROCEDURAL_SURFACE_SELECTION", selected=selected,
                  source_manifest_sha256=digest(manifest_path), catalog=catalog(),
                  detail_texture_sha256=asset_hashes, geometry_changed=False, collision_changed=False,
                  inherited_assets_preserved=True, network_used=False, inference_ran=False,
                  imagery_processed=False, automatic_pipeline_adapter="available_new_templates",
                  skipped=copy.deepcopy(plan.get("skipped", [])), reviews=copy.deepcopy(plan.get("reviews", [])),
                  policy=copy.deepcopy(plan.get("policy")))
    folder_name = "surface_details/"+hashlib.sha256(Path(plan_path).read_bytes()).hexdigest()[:16]
    if any(p.startswith(folder_name+"/") for p in data["files"]):
        raise ValueError("Surface plan already applied.")
    output.mkdir(parents=True, exist_ok=True)
    for relative in data["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    write_json(output / folder_name / "report.json", report)
    result["files"][folder_name+"/report.json"] = digest(output / folder_name / "report.json")
    # Explicit retrofits must also enter the normal --state expansion workflow.
    # Archive new metadata instead of mutating any inherited pipeline asset.
    if data.get("pipeline"):
        from tools.surface_policy import capture_choices
        pipeline = copy.deepcopy(read_json(asset_path(manifest_path, data["pipeline"])))
        if pipeline.get("choices") in data["files"]:
            choices = capture_choices(result, read_json(asset_path(manifest_path, pipeline["choices"])))
            choices_path = folder_name+"/choices.json"
            write_json(output / choices_path, choices)
            pipeline["choices"] = choices_path
            pipeline.setdefault("stages", []).append(dict(stage="surface_materials", status="applied",
                                                          reason="Explicit approved retrofit; expansion choices captured."))
            pipeline_path = folder_name+"/pipeline_report.json"
            write_json(output / pipeline_path, pipeline)
            for relative in (choices_path, pipeline_path):
                result["files"][relative] = digest(output / relative)
            result["pipeline"] = pipeline_path
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", type=Path)
    mode.add_argument("--plan-existing-templates", action="store_true",
                      help="Write an inferred retrofit proposal; does not build or select a city.")
    parser.add_argument("--seed", help="Retrofit seed; defaults to the shared pipeline seed.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.plan_existing_templates:
            from tools.reconstruct import ROOT
            from tools.surface_policy import existing_template_plan
            if args.output.exists():
                raise ValueError("Retrofit plan output must be new.")
            seed = args.seed or read_json(ROOT / "config/city_pipeline.json")["seed"]
            proposal = existing_template_plan(args.city, seed)
            write_json(args.output, proposal)
            print(f"Proposed {len(proposal['selections'])} inferred material selections; "
                  f"{len(proposal['reviews'])} review items; {len(proposal['skipped'])} protected overrides.")
        else:
            print(f"Applied {len(run(args.city, args.plan, args.output)['selected'])} approved material selections.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

"""Opt a NEW city package into shared architectural glazing, never alter meshes."""
import argparse
import copy
from pathlib import Path
import shutil

from tools.city_package import asset_path, digest, material_names, validate, validate_glazing
from tools.reconstruct import ROOT, read_json, write_json


def named_surfaces(gltf, material_names):
    """Shared selection of authored material slots; no geometry/material writes."""
    materials = gltf.get("materials", [])
    available = {materials[p["material"]].get("name")
                 for mesh in gltf["meshes"] for p in mesh["primitives"] if "material" in p}
    names = [name for name in material_names if name in available]
    count = sum(materials[p["material"]].get("name") in names
                for mesh in gltf["meshes"] for p in mesh["primitives"] if "material" in p)
    return names, count


def run(manifest_path, output, profile_path=ROOT / "config/architectural_glazing.json"):
    manifest_path, output = Path(manifest_path), Path(output)
    data = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty glazing output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Glazing output must be separate from source.")
    if not data.get("presentation"):
        raise ValueError("Choose a finished city with a presentation profile.")
    previous = read_json(asset_path(manifest_path, data["presentation"]))
    if previous.get("architectural_glazing"):
        raise ValueError("Architectural glazing is already applied.")
    profile = read_json(profile_path)
    if profile.get("schema_version") != 1 or not material_names(profile.get("material_names")):
        raise ValueError("Invalid glazing selection profile.")
    excluded = profile.get("excluded_facade_programs")
    if not isinstance(excluded, list) or any(not isinstance(p, str) or not p for p in excluded):
        raise ValueError("Invalid excluded facade programs.")
    validate_glazing(profile.get("render"))
    result = copy.deepcopy(data)
    selected, skipped = [], []
    for entry in result["visual_overrides"]:
        if "building_id" not in entry:
            continue
        entry.pop("glazing_materials", None)
        report_path = str(Path(entry["scene"]).parent / "design.json").replace("\\", "/")
        report = read_json(asset_path(manifest_path, report_path)) if report_path in data["files"] else {}
        program = report.get("facade_program") or report.get("config", {}).get("facade_program")
        if program in excluded:
            skipped.append(dict(building_id=entry["building_id"], program=program))
            continue
        if Path(entry["scene"]).suffix != ".gltf":
            raise ValueError("Glazing selection adapter requires embedded generated glTF.")
        gltf = read_json(asset_path(manifest_path, entry["scene"]))
        names, count = named_surfaces(gltf, profile["material_names"])
        if not names:
            continue
        if count:
            entry["glazing_materials"] = names
            selected.append(dict(building_id=entry["building_id"], materials=names, surfaces=count))
    if not selected:
        raise ValueError("No eligible named glazing surfaces found.")
    output.mkdir(parents=True, exist_ok=True)
    for relative in data["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "glazing"
    folder.mkdir()
    presentation = copy.deepcopy(previous)
    presentation["architectural_glazing"] = copy.deepcopy(profile["render"])
    write_json(folder / "presentation.json", presentation)
    report = dict(kind="ARTIST_DESIGNED_ANALYTIC_GLAZING", source_manifest_sha256=digest(manifest_path),
                  profile=profile, selected=selected, skipped=skipped,
                  surface_count=sum(e["surfaces"] for e in selected), collision_changed=False, geometry_changed=False,
                  imagery_used=False, inference_ran=False, network_used=False,
                  note="Opaque colour-preserving glazing with analytic sky tint; not scene reflections or interiors.")
    write_json(folder / "report.json", report)
    for path in folder.iterdir():
        result["files"]["glazing/"+path.name] = digest(path)
    result["presentation"] = "glazing/presentation.json"
    result["glazing"] = "glazing/report.json"
    result["name"] = data["name"].split(" / ")[0]+" / architectural finish"
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/architectural_glazing.json")
    args = parser.parse_args()
    try:
        report = run(args.city, args.output, args.profile)
        print(f"Architectural glazing: {len(report['selected'])} buildings / {report['surface_count']} surfaces; "
              f"{len(report['skipped'])} non-glazed programs skipped. Geometry/collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

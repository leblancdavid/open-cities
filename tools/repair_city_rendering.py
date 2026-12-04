"""Copy a finished city to a NEW package and repair its offline paving mapping.

Sun shadow-caster fitting is a shared renderer fix; no new facade art is added.
"""
import argparse
import copy
from pathlib import Path
import shutil

from tools.city_package import asset_path, digest, validate
from tools.paving_uv import bake_scene
from tools.reconstruct import read_json, write_json


def run(manifest_path, output):
    manifest_path, output = Path(manifest_path), Path(output)
    data = validate(manifest_path)
    source = manifest_path.resolve().parent
    if not data.get("presentation"):
        raise ValueError("Select a finished city package with a presentation profile.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty rendering repair package.")
    if output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Repair output must be separate from source.")
    candidates = [e for e in data["visual_overrides"] if "mapped_roads" in e["original_visual_names"] or
                  any(n.startswith("road_") for n in e["original_visual_names"])]
    if len(candidates) != 1:
        raise ValueError("Expected one generated street visual override.")
    street = candidates[0]
    report_path = str(Path(street["scene"]).parent / "design.json").replace("\\", "/")
    report = read_json(asset_path(manifest_path, report_path))
    map_data = read_json(asset_path(manifest_path, data["map"]))
    if report.get("paving_chart_map"):
        map_data = read_json(asset_path(manifest_path, report["paving_chart_map"]))
    profile = read_json(asset_path(manifest_path, data["presentation"]))
    if profile["materials"].get("sidewalk", {}).get("kind") != "concrete":
        raise ValueError("Expected the concrete sidewalk material role.")
    output.mkdir(parents=True, exist_ok=True)
    skip = {street["scene"], data["presentation"]}
    for relative in data["files"]:
        if relative in skip:
            continue
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    stats = bake_scene(asset_path(manifest_path, street["scene"]), output / street["scene"],
                       map_data, [r["id"] for r in map_data["roads"]] if report.get("paving_chart_map")
                       else report["decorated_road_ids"],
                       triangle_budget=report.get("settings", {}).get("paving_triangle_budget", 40000))
    profile["materials"]["sidewalk"]["coordinates"] = "road_uv"
    write_json(output / data["presentation"], profile)
    result = copy.deepcopy(data)
    for relative in skip:
        result["files"][relative] = digest(output / relative)
    stats.update(source_manifest_sha256=digest(manifest_path), source_street_sha256=digest(asset_path(manifest_path, street["scene"])),
                 new_street_sha256=digest(output / street["scene"]), network_used=False, inference_ran=False)
    write_json(output / "rendering_repairs/paving_uv.json", stats)
    result["files"]["rendering_repairs/paving_uv.json"] = digest(output / "rendering_repairs/paving_uv.json")
    result["rendering_repairs"] = {"paving_uv": "rendering_repairs/paving_uv.json"}
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        stats = run(args.city, args.output)
        print(f"Rendering repair built: {stats['charts']} curb-local charts, {stats['output_triangles']} paving triangles; collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

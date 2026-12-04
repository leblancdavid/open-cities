"""Complete visual signal coverage in an existing city, preserving the source."""
import argparse
import copy
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import Polygon

from tools.city_intersections import fixture_geometry, frame, geometry
from tools.city_package import asset_path, digest, validate
from tools.city_wayfinding import scene_constraints
from tools.reconstruct import export_gltf, read_json, write_json
from tools.street_network import approaches


def run(manifest_path, output):
    manifest_path, output = Path(manifest_path), Path(output)
    original = validate(manifest_path)
    if output.exists():
        raise ValueError("Signal output must be new; existing cities are never overwritten.")
    source = manifest_path.resolve().parent
    if output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Signal output must be separate from source.")
    if not original.get("intersections"):
        raise ValueError("Signal completion requires an existing intersection report.")
    result = copy.deepcopy(original)
    report = read_json(asset_path(manifest_path, original["intersections"]))
    map_data = read_json(asset_path(manifest_path, original["map"]))
    constraints = scene_constraints(manifest_path, original, map_data)
    for junction in report["junctions"]:
        for fixture in junction["fixtures"]:
            constraints["occupied"] = constraints["occupied"].union(Polygon(fixture["footprint"]).buffer(.6))
    additions = []
    for junction in report["junctions"]:
        if junction["control_type"] != "signals":
            continue
        existing = junction["fixtures"][:]
        generated = geometry(map_data, junction["selection"], constraints, report["profile"])
        for fixture in generated["fixtures"]:
            if any(np.dot(fixture["outward"], f["outward"]) > .85 for f in existing):
                continue
            # Keep the phase assignment of the already installed parallel head.
            parallel = max(existing, key=lambda f: abs(np.dot(fixture["outward"], f["outward"])))
            fixture["axis"] = parallel["axis"]
            relative = f"intersections/completed_signal_{len(additions)}.gltf"
            if relative in result["files"]:
                raise ValueError("Completed signal asset already exists.")
            fixture["scene"] = relative
            fixture["placement_basis"] = "artist_inferred_four_direction_visual_coverage"
            surfaces = fixture_geometry(fixture, report["profile"])
            additions.append((relative, surfaces))
            junction["fixtures"].append(fixture)
            constraints["occupied"] = constraints["occupied"].union(Polygon(fixture["footprint"]).buffer(.6))
            result["visual_layers"].append(dict(
                scene=relative, attribution="intersections/ATTRIBUTION.md", signal_axis=fixture["axis"],
                translation=[fixture["position"][0], fixture["base_y"], fixture["position"][1]]))
        # Never silently export a partially completed signalized junction.
        for branch in approaches(map_data, junction["selection"]["road_ids"],
                                 junction["selection"].get("junction_index", 0))[1]:
            outward = frame(branch["line"], min(10, branch["line"].length/2))[1]
            if not any(f["road_id"] == branch["road_id"] and np.dot(outward, f["outward"]) > 0
                       for f in junction["fixtures"]):
                raise ValueError("No safe signal location for every arm; source left unchanged.")
    report["fixture_triangles"] += sum(len(s[1])-2 for _, surfaces in additions for s in surfaces)
    if report["fixture_triangles"] > report["profile"]["triangle_budget"]:
        raise ValueError("Completed signals exceed the fixture triangle budget.")
    output.mkdir(parents=True)
    for relative in original["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    for relative, surfaces in additions:
        export_gltf(surfaces, output / relative,
                    batch_prefixes={role+"_": "Traffic_"+role for role in report["profile"]["palette"]})
        result["files"][relative] = digest(output / relative)
    write_json(output / result["intersections"], report)
    result["files"][result["intersections"]] = digest(output / result["intersections"])
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return len(additions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(f"Added {run(args.city, args.output)} signal heads.")


if __name__ == "__main__":
    main()

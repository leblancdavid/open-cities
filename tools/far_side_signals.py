"""Move existing signal heads across their junctions into a new city package."""
import argparse
import copy
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from tools.city_intersections import fixture_geometry, frame, place_far_signal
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
        raise ValueError("Far-side placement requires an existing intersection report.")
    result = copy.deepcopy(original)
    report = read_json(asset_path(manifest_path, original["intersections"]))
    map_data = read_json(asset_path(manifest_path, original["map"]))
    constraints = scene_constraints(manifest_path, original, map_data)
    signals = [f for j in report["junctions"] for f in j["fixtures"]
               if f["kind"] == "signal" and f.get("mounting") != "far_side"]
    # Release only the old signal footprints; furniture and stop signs remain.
    released = unary_union([Polygon(f["footprint"]).buffer(.01) for f in signals])
    constraints["occupied"] = constraints["occupied"].difference(released)
    replacements = []
    for junction in report["junctions"]:
        _, branches = approaches(map_data, junction["selection"]["road_ids"],
                                 junction["selection"].get("junction_index", 0))
        for fixture in junction["fixtures"]:
            if fixture["kind"] != "signal" or fixture.get("mounting") == "far_side":
                continue
            branch = max((b for b in branches if b["road_id"] == fixture["road_id"]),
                         key=lambda b: float(frame(b["line"], .001)[1] @ np.asarray(fixture["outward"])))
            # Retain the old curb setback, measured along the served approach.
            at = branch["line"].project(Point(fixture["position"]))
            placed = place_far_signal(branch, branches, at, constraints, constraints["occupied"])
            if placed is None:
                raise ValueError(f"No safe far-side location for {fixture['road_id']}; source left unchanged.")
            fixture.update(placed)
            fixture["placement_basis"] = "artist_inferred_far_side_curb_mount"
            constraints["occupied"] = constraints["occupied"].union(Polygon(fixture["footprint"]).buffer(.6))
            layers = [layer for layer in result["visual_layers"] if layer["scene"] == fixture["scene"]]
            if len(layers) != 1:
                raise ValueError("Each signal must have exactly one visual layer.")
            layers[0]["translation"] = [fixture["position"][0], fixture["base_y"], fixture["position"][1]]
            replacements.append((fixture["scene"], fixture_geometry(fixture, report["profile"])))
    # Geometry counts, phase axes, stop bars, crosswalks and collision are unchanged.
    output.mkdir(parents=True)
    for relative in original["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    for relative, surfaces in replacements:
        export_gltf(surfaces, output / relative,
                    batch_prefixes={role+"_": "Traffic_"+role for role in report["profile"]["palette"]})
        result["files"][relative] = digest(output / relative)
    write_json(output / result["intersections"], report)
    result["files"][result["intersections"]] = digest(output / result["intersections"])
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return len(replacements)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(f"Moved {run(args.city, args.output)} signal heads to the far side.")


if __name__ == "__main__":
    main()

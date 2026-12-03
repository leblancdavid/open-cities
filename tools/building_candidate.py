"""Create a PRIVATE copy of the verified Reno project with one visual override.

Original map, collisions, car, world and route test stay byte-identical.
"""
import argparse
from pathlib import Path
import re
import shutil

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon

from tools.facade_depth_trial import sha256
from tools.reconstruct import ROOT, read_json, write_json
from tools.city_package import build as build_package

BASELINE_FILES = {
    "map_sha256": "generated/map.json",
    "mesh_sha256": "generated/corner.gltf",
    "car_script_sha256": "game/car.gd",
    "world_script_sha256": "game/world.gd",
    "test_script_sha256": "tests/godot_route_smoke.gd",
}


def validate_preview(preview, source_root=ROOT):
    report = read_json(preview / "building_preview.json")
    if report.get("kind") not in ("OSM_BASED_PHOTO_GUIDED_REGULARIZED_APPROXIMATION_NOT_AI_RECONSTRUCTION",
                                  "SYNTHETIC_BUILDING_CANDIDATE_TEST_FIXTURE"):
        raise ValueError("Expected the regularized private building preview.")
    baseline = read_json(source_root / "docs/route_smoke_result.json")
    if baseline.get("completed") is not True or baseline.get("failures"):
        raise ValueError("A passing baseline route record is required.")
    for key, path in BASELINE_FILES.items():
        if sha256(source_root / path) != baseline[key]:
            raise ValueError("Verified baseline changed; validate it before building a candidate: "+path)
    if report["map_sha256"] != baseline["map_sha256"]:
        raise ValueError("Preview was made for a different map.")
    for name, key in (("building.gltf", "gltf_sha256"), ("mesh_geometry.json", "geometry_sha256")):
        if sha256(preview / name) != report[key]:
            raise ValueError("Building preview hash mismatch: "+name)
    map_data = read_json(source_root / "generated/map.json")
    matches = [b for b in map_data["buildings"] if b["id"] == report["building_id"]]
    if len(matches) != 1:
        raise ValueError("Expected one stable OSM building ID.")
    building = matches[0]
    center = np.asarray(report["source_center_xz"], dtype=float)
    local = np.asarray(report["base_footprint_local"], dtype=float)
    original = np.asarray(building["footprint"], dtype=float)[:, [0, 2]]
    if (center.shape != (2,) or not np.isfinite(center).all() or local.shape != original.shape or
            not np.allclose(local+center, original, atol=1e-6, rtol=0) or
            not np.isclose(report["height_m"], building["height_m"], atol=1e-6)):
        raise ValueError("Preview placement/footprint/height does not match the OSM building.")
    geometry = read_json(preview / "mesh_geometry.json")
    vertices = np.asarray(geometry["vertices"], dtype=float)
    if vertices.ndim != 2 or vertices.shape[1] != 3 or not np.isfinite(vertices).all():
        raise ValueError("Invalid preview geometry.")
    base = Polygon(original)
    grounded = vertices[np.abs(vertices[:, 1]) < 1e-7][:, [0, 2]]+center
    if len(grounded) < 3 or any(base.boundary.distance(Point(p)) > 2e-6 for p in grounded):
        raise ValueError("Preview base does not sit on the source footprint.")
    envelope = base.buffer(0.25, join_style="mitre")
    if not shapely.covers(envelope.buffer(1e-6), shapely.points(vertices[:, [0, 2]]+center)).all():
        raise ValueError("Preview relief exceeds the conservative decorative envelope.")
    safe_id = re.sub(r"[^A-Za-z0-9_]", "_", building["id"])
    names = ([f"{safe_id}_inferred_wall_{i}" for i in range(len(building["footprint"]))] +
             [f"{safe_id}_inferred_roof_{i}" for i in range(len(building["collision_triangles"]))])
    gltf = read_json(source_root / "generated/corner.gltf")
    actual = [node.get("name") for node in gltf["nodes"]]
    if any(actual.count(name) != 1 for name in names):
        raise ValueError("Could not uniquely identify the original building visual nodes.")
    # A conservative visual envelope is explicit; it is not new collision.
    route = LineString([[p[0], p[2]] for p in map_data["reference_route"]["points"]])
    route_clearance = float(envelope.distance(route))
    if route_clearance < 2:
        raise ValueError("Conservative decorative envelope is too close to the verified route.")
    return report, baseline, building, names, route_clearance


def inspection_view(building, front, map_data):
    a, b = np.asarray(building["footprint"], dtype=float)[[front, (front+1)%len(building["footprint"])]][:, [0, 2]]
    edge = (b-a)/np.linalg.norm(b-a)
    outward = np.array([edge[1], -edge[0]])
    midpoint = (a+b)/2
    obstacles = [Polygon(np.asarray(other["footprint"])[:, [0, 2]]).buffer(0.5)
                 for other in map_data["buildings"] if other["id"] != building["id"]]
    for distance in (14, 12, 10, 8):
        point = midpoint+outward*distance
        sightline = LineString([point, midpoint+outward*0.3])
        if not any(obstacle.intersects(sightline) for obstacle in obstacles):
            return dict(position=[float(point[0]), 5.5, float(point[1])],
                        target=[float(midpoint[0]), 5.5, float(midpoint[1])],
                        fov=70, ground_sightline_clear_of_other_footprints=True)
    raise ValueError("No conservative clear street inspection camera found.")


def run(preview, output, acknowledge=False, source_root=ROOT):
    if not acknowledge:
        raise ValueError("--allow-private-candidate is required; the active scene is not replaced.")
    destination = output.resolve()
    if destination == source_root.resolve() or any(
            destination.is_relative_to((source_root / directory).resolve())
            for directory in ("generated", "game", "tests", "config", "docs", "tools", "maps")):
        raise ValueError("Private candidate output must not be in active source/asset directories; use work/.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty candidate folder.")
    report, baseline, building, names, route_clearance = validate_preview(preview, source_root)
    # After promotion, retain the original blockout as the candidate baseline.
    baseline_scene = source_root / "game/baseline.tscn"
    if not baseline_scene.is_file():
        baseline_scene = source_root / "game/main.tscn"
    scene = baseline_scene.read_text(encoding="utf-8")
    if scene.count('path="res://game/world.gd"') != 1:
        raise ValueError("Unexpected source entry scene; no implicit scene rewrite.")
    camera = inspection_view(building, int(report["front_edge"]), read_json(source_root / "generated/map.json"))
    output.mkdir(parents=True, exist_ok=True)
    sources = list(BASELINE_FILES.values()) + ["project.godot", "game/main.tscn", "game/city_package.gd"]
    copied = {}
    for name in sources:
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_root / name, target)
        copied[name] = sha256(target)
    # Explicit fallback is byte-identical to the original entry scene.
    shutil.copyfile(baseline_scene, output / "game/baseline.tscn")
    copied.pop("game/main.tscn")
    copied["game/baseline.tscn"] = sha256(baseline_scene)
    (output / "game/main.tscn").write_text(
        scene.replace('path="res://game/world.gd"', 'path="res://candidate_world.gd"'), encoding="utf-8")
    # Legacy private-preview harness now loads its copied baseline as a package.
    # This adapter is not the normal city creation workflow (tools.city_package).
    build_package(output / "generated", output / "baseline_city", "candidate", "Private baseline")
    write_json(output / "city.local.json", {"city": "res://baseline_city/city.json"})
    assets = output / "candidate"
    assets.mkdir()
    for name in ("building.gltf", "building_preview.json", "mesh_geometry.json", "ATTRIBUTION.md"):
        shutil.copyfile(preview / name, assets / name)
    for source, target in (
            ("tools/candidate_world.gd", "candidate_world.gd"),
            ("tests/godot_building_candidate_smoke.gd", "tests/godot_building_candidate_smoke.gd"),
            ("tests/godot_building_candidate_capture.gd", "tests/godot_building_candidate_capture.gd")):
        shutil.copyfile(source_root / source, output / target)
    (output / "docs").mkdir(exist_ok=True)
    front = int(report["front_edge"])
    footprint = building["footprint"]
    manifest = dict(
        kind="PRIVATE_RENO_SINGLE_BUILDING_VISUAL_CANDIDATE_NOT_ACTIVE_MAP_REPLACEMENT",
        status="BUILT_PENDING_ENGINE_AND_ROUTE_CHECKS", building_id=building["id"],
        processing_scope="User-authorized private driving-scene integration candidate only",
        active_scene_replacement_approved=False, redistribution_approved=False,
        active_source_modified=False, collision_policy="Original map data and inherited collision code, unchanged.",
        baseline_source_hashes={key: baseline[key] for key in BASELINE_FILES},
        copied_source_sha256=copied, source_scene_sha256=sha256(baseline_scene),
        candidate_scene_sha256=sha256(output / "game/main.tscn"),
        candidate_world_sha256=sha256(output / "candidate_world.gd"),
        replacement_gltf_sha256=report["gltf_sha256"],
        replacement_geometry_sha256=report["geometry_sha256"],
        replacement_report_sha256=sha256(preview / "building_preview.json"),
        replacement_translation=[report["source_center_xz"][0], 0, report["source_center_xz"][1]],
        replacement_rotation=[0, 0, 0], replacement_scale=[1, 1, 1],
        replacement_bounds_min=report["bounds_min"], replacement_bounds_max=report["bounds_max"],
        original_visual_names=names, original_gltf_node_count=len(read_json(source_root / "generated/corner.gltf")["nodes"]),
        replacement_triangles=report["quality"]["triangles"], height_m=report["height_m"],
        target_footprint=footprint, target_collision_shape_count=len(building["collision_triangles"]),
        front_edge_world=[footprint[front], footprint[(front+1)%len(footprint)]],
        inspection_camera=camera,
        decorative_envelope_m=0.25, conservative_centerline_clearance_m=route_clearance,
        footprint_and_collision_surveyed=False, network_used=False, inference_ran=False,
        approximation_inferred=report["inferred"], imagery_review=report["imagery_review"],
        original_private_preview_gates_preserved=True)
    write_json(output / "candidate.json", manifest)
    (output / "CANDIDATE.md").write_text(
        "# Private one-building Reno candidate\n\nThe source project and physics contract are unchanged.\n"
        "Only the selected building's render nodes are hidden; replacement is translated into the OSM frame.\n"
        "F6 toggles original/replacement visuals. F7 toggles an inspection camera.\n"
        "W/S, A/D, R and Tab retain the source driving controls.\n"
        "Default scene: res://game/main.tscn. Untouched fallback: res://game/baseline.tscn.\n"
        "No photo textures/raw depth. See candidate/ATTRIBUTION.md and candidate.json for provenance/limits.\n"
        "Do not distribute this candidate or promote it to the active scene without separate review.\n",
        encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--building-preview", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-candidate", action="store_true")
    args = parser.parse_args()
    try:
        report = run(args.building_preview, args.output, args.allow_private_candidate)
        print(f"Private Reno candidate built: {report['building_id']}; "
              f"{len(report['original_visual_names'])} original render nodes overridden; collision unchanged.")
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

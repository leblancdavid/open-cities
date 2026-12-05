"""Synthetic authored graded paving and shared unlit props; no real-map selection."""
import argparse

import numpy as np

from tests.test_city_lamp_props import CityLampPropsTests
from tools.city_elevation import accessor, load_scene, node_offsets
from tools.city_lamp_props import build as fixtures
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit


def make_source(source, output, support_end_x=None):
    manifest = copy_package(source, output)
    city = validate(manifest)
    data = read_json(asset_path(manifest, city["map"]))
    gltf, buffers = load_scene(asset_path(manifest, city["scene"]))
    offsets = node_offsets(gltf)
    geometry, road_names = [], []
    for index, node in enumerate(gltf["nodes"]):
        if node.get("name") != "mapped_roads" and not node.get("name", "").startswith("road_"):
            continue
        road_names.append(node["name"])
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            points = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]
            ids = accessor(gltf, buffers, primitive["indices"]).ravel()
            for face in points[ids].reshape(-1, 3, 3):
                geometry.append(("asphalt_"+str(len(geometry)), face.tolist(), [.28, .29, .30], True))
    assert geometry, "Fixture must retain the original mapped road triangles."
    road = next(row for row in data["roads"] if "east_west" in row["source_feature_id"])
    points = np.asarray(road["centerline"])
    x0, x1 = points[:, 0].min(), points[:, 0].max()
    if support_end_x is not None:
        x1 = min(x1, support_end_x)
    z = points[0, 2]
    for side in (-1, 1):
        near, far = sorted((z+side*3.5, z+side*8))
        def p(x, zz):
            return [x, .8+.002*x+.001*zz, zz]
        for face in ([p(x0, near), p(x1, far), p(x1, near)],
                     [p(x0, near), p(x0, far), p(x1, far)]):
            geometry.append(("sidewalk_"+str(len(geometry)), face, [.58, .6, .62], True))
    folder = output / "graded_paving"
    folder.mkdir()
    export_gltf(geometry, folder / "paving.gltf", batch_prefixes={"asphalt_": "asphalt", "sidewalk_": "sidewalk"})
    (folder / "ATTRIBUTION.md").write_text(
        "Synthetic authored graded paving. Not a surveyed sidewalk, access route or engineered foundation. "
        "Inherited road/map collision unchanged; visual paving has no added collision.\n", encoding="utf-8")
    city["visual_overrides"].append(dict(scene="graded_paving/paving.gltf",
        attribution="graded_paving/ATTRIBUTION.md", original_visual_names=road_names, translation=[0, 0, 0]))
    for path in folder.iterdir():
        city["files"][path.relative_to(output).as_posix()] = digest(path)
    write_json(manifest, city)
    coverage = audit(manifest, inherited_scenes=set(city["files"])-{"graded_paving/paving.gltf"})
    write_json(folder / "scenery_finish.json", coverage)
    city["scenery_finish"] = "graded_paving/scenery_finish.json"
    city["files"][city["scenery_finish"]] = digest(folder / "scenery_finish.json")
    write_json(manifest, city)
    validate(manifest)
    return manifest


def extend_paving(source, output, start_x=0, end_x=None):
    """Synthetic upstream additive paving, separate from fixture generation."""
    manifest = copy_package(source, output)
    city = validate(manifest)
    data = read_json(asset_path(manifest, city["map"]))
    road = next(row for row in data["roads"] if "east_west" in row["source_feature_id"])
    points = np.asarray(road["centerline"])
    x1 = float(points[:, 0].max()) if end_x is None else end_x
    z = float(points[0, 2])
    geometry = []
    for side in (-1, 1):
        near, far = sorted((z+side*3.5, z+side*8))
        def p(x, zz):
            return [x, .8+.002*x+.001*zz, zz]
        for face in ([p(start_x, near), p(x1, far), p(x1, near)],
                     [p(start_x, near), p(start_x, far), p(x1, far)]):
            geometry.append(("sidewalk_"+str(len(geometry)), face, [.58, .6, .62], True))
    prefix = "paving_continuation/"+digest(source)[:16]
    folder = output / prefix
    folder.mkdir(parents=True)
    export_gltf(geometry, folder / "paving.gltf", batch_prefixes={"sidewalk_": "sidewalk"})
    (folder / "ATTRIBUTION.md").write_text(
        "Synthetic additive authored paving patch. No real acquisition, collision, access or engineering approval.\n",
        encoding="utf-8")
    city.setdefault("visual_layers", []).append(dict(scene=prefix+"/paving.gltf",
        attribution=prefix+"/ATTRIBUTION.md", translation=[0, 0, 0],
        kind="authored_sidewalk_support", reviewed=True,
        note="Synthetic authored support contract, not surveyed paving or real-city review."))
    for path in folder.iterdir():
        city["files"][path.relative_to(output).as_posix()] = digest(path)
    write_json(manifest, city)
    inherited = set(validate(source)["files"])
    coverage = audit(manifest, inherited_scenes=inherited, preserve_inherited=True)
    write_json(folder / "scenery_finish.json", coverage)
    city["scenery_finish"] = prefix+"/scenery_finish.json"
    city["files"][city["scenery_finish"]] = digest(folder / "scenery_finish.json")
    write_json(manifest, city)
    validate(manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    source = ROOT / ("cities/graded_fixture_source_"+args.suffix)
    output = ROOT / ("cities/graded_fixture_candidate_"+args.suffix)
    if source.exists() or output.exists():
        raise ValueError("Preserve prior fixture packages; use a new suffix.")
    CityLampPropsTests.setUpClass()
    try:
        manifest = make_source(CityLampPropsTests.source, source)
        report = fixtures(manifest, output)
        assert report["street_count"] > 0
        assert all(digest(output / path) == value for path, value in validate(manifest)["files"].items())
        from tools.city_coverage import publish
        publish(output / "city.json", "coverage/graded_support")
        print("Qualified street props:", report["street_count"], "; walls:", report["wall_count"])
        print(output / "city.json")
        print("Synthetic only; no local selection changed.")
    finally:
        CityLampPropsTests.tearDownClass()


if __name__ == "__main__":
    main()

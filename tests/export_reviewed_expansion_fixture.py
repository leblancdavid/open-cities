"""Invented reviewed assets using the existing building source and furniture kit."""
import argparse
import copy
import re
import shutil
import unittest

from tools.city_finish import PALETTE, furniture_geometry
from tools.city_package import asset_path, digest, validate
from tools.map_expansion_build import build
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.terrain_elevation import SupportGrid


def add_reviewed_assets(parent):
    """Decorate only a newly created test-owned parent, before source capture."""
    city = validate(parent)
    if city["visual_overrides"] or city.get("visual_layers"):
        raise ValueError("Reviewed fixture needs its own undecorated test parent.")
    data = read_json(asset_path(parent, city["map"]))
    original = read_json(asset_path(parent, city["scene"]))
    building = data["buildings"][0]
    prefix = re.sub(r"[^A-Za-z0-9_]", "_", building["id"])+"_inferred_"
    nodes = [copy.deepcopy(n) for n in original["nodes"] if n["name"].startswith(prefix)]
    assert nodes
    reviewed = copy.deepcopy(original)
    reviewed["nodes"] = nodes
    reviewed["scenes"][0]["nodes"] = list(range(len(nodes)))
    for node in nodes:
        if "_inferred_wall_" in node["name"]:
            for primitive in reviewed["meshes"][node["mesh"]]["primitives"]:
                reviewed["materials"][primitive["material"]]["pbrMetallicRoughness"]["baseColorFactor"] = [.12, .29, .46, 1]
    folder = parent.parent / "reviewed_fixture"
    folder.mkdir()
    write_json(folder / "building.gltf", reviewed)
    # Shared kit geometry, not a competing fixture-specific common prop generator.
    bench = furniture_geometry([dict(kind="bench", position=[0, 0], tangent=[1, 0], outward=[0, 1])], 0)
    export_gltf(bench, folder / "bench.gltf",
                batch_prefixes={role+"_": "Furniture_"+role for role in PALETTE},
                material_roles={"Furniture_metal": {"metal"}, "Furniture_wood": {"wood"}})
    (folder / "ATTRIBUTION.md").write_text(
        "Invented CC0 test map and reviewed placements; no real-city reconstruction.\n"
        "Building source blockout with an explicit test finish; original shared street-furniture kit.\n",
        encoding="utf-8")
    attribution = "reviewed_fixture/ATTRIBUTION.md"
    city["visual_overrides"] = [dict(
        id="fixture/reviewed-building", building_id=building["id"], scene="reviewed_fixture/building.gltf",
        attribution=attribution, translation=[0, 0, 0], original_visual_names=[n["name"] for n in nodes],
        reviewed=True, note="Synthetic authored override; preserve exact geometry and colour.")]
    field = SupportGrid(data["terrain"]["support_grid"])
    city["visual_layers"] = [dict(
        id="fixture/reviewed-bench", anchor_id="fixture/bench-anchor", kit="street_furniture", kit_version=2,
        kind="street_furniture", scene="reviewed_fixture/bench.gltf", attribution=attribution,
        translation=[-20, field.height(-20, -20), -20], reviewed=True)]
    for path in folder.iterdir():
        city["files"][path.relative_to(parent.parent).as_posix()] = digest(path)
    write_json(parent, city)
    from tools.scenery_materials import audit
    report = audit(parent, inherited_scenes=set())
    if report["review_required"]:
        raise ValueError("Synthetic reviewed fixture has unclassified materials.")
    write_json(folder / "materials.json", report)
    city["scenery_finish"] = "reviewed_fixture/materials.json"
    city["files"][city["scenery_finish"]] = digest(folder / "materials.json")
    write_json(parent, city)
    from tools.city_coverage import publish
    publish(parent, "reviewed_fixture/coverage")
    validate(parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT / ("cities/reviewed_expansion_parent_"+args.suffix)
    expanded = ROOT / ("cities/reviewed_expansion_candidate_"+args.suffix)
    sources = ROOT / ("work/reviewed_expansion_sources_"+args.suffix)
    if any(p.exists() for p in (parent, expanded, sources)):
        raise ValueError("Use new fixture output paths; prior candidates are preserved.")
    from tests.test_map_expansion_build import fixture
    owner = unittest.TestCase()
    try:
        case, cache = fixture(owner, decorate_parent=add_reviewed_assets)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        report = build(parent / "city.json", sources / "expansion_cache.json", expanded, preserve_reviewed=True)
        print(report["counts"])
        print("Synthetic reviewed override/bench preserved. No real acquisition or local selection.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()

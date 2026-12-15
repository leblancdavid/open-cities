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


def add_reviewed_assets(parent, with_presentation=False):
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
    wall = next(node for node in nodes if "_inferred_wall_" in node["name"])
    if with_presentation:
        for primitive in reviewed["meshes"][wall["mesh"]]["primitives"]:
            reviewed["materials"][primitive["material"]]["name"] = "Urban_concrete"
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
    if with_presentation:
        roof = next(node for node in nodes if "_inferred_roof_" in node["name"])
        primitive = reviewed["meshes"][roof["mesh"]]["primitives"][0]
        roof_material = reviewed["materials"][primitive["material"]]["name"]
        city["visual_overrides"][0]["surface_materials"] = {
            roof_material: dict(material="roof_membrane", strength=.35)}
        presentation = dict(schema_version=1, description="Synthetic static finish, not measured lighting.",
                            lighting=dict(sun_energy=.85, ambient_energy=.32, shadow_distance_m=100,
                                          sun_color=[1, .96, .9], ambient_color=[.67, .73, .8]),
                            materials={wall["name"]: dict(kind="concrete", color=[.42, .45, .48],
                                                          variation=.035, coordinates="world")})
        write_json(folder / "presentation.json", presentation)
        city["presentation"] = "reviewed_fixture/presentation.json"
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


def add_finished_assets(parent):
    """A real generic-pipeline output with explicit legacy fixture choice provenance."""
    add_reviewed_assets(parent, with_presentation=True)
    from tools import city_pipeline
    from tools.map_generator import signature
    config = read_json(ROOT / "config/city_pipeline.json")
    config["seed"] = "fixture-preserved-finish-seed"
    config["stages"] = {key: False for key in config["stages"]}
    profile = parent.parent.parent / "finished_fixture_profile.json"
    write_json(profile, config)
    previous = city_pipeline.plan(parent, profile_path=profile)
    for row in previous["buildings"]:
        if row.get("protected_override"):
            template = dict(id="fixture_legacy_variant", generator="fixture_frozen_asset",
                            note="Metadata-only legacy provenance; the reviewed asset is never regenerated.")
            row.update(variant=template["id"], template=template, template_sha256=signature(template),
                       front_edge=1, applied=True, choice_basis="fixture_reviewed_choice",
                       archetype="office", classification_basis="manual_override")
    state = parent.parent.parent / "finished_fixture_previous_choices.json"
    write_json(state, previous)
    output = parent.parent.parent / "finished_fixture_parent"
    city_pipeline.build(parent, output, profile_path=profile, state_path=state)
    return output / "city.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--finished", action="store_true",
                        help="Include actual pipeline choice-state plus a static opaque/lighting presentation.")
    parser.add_argument("--wide-seams", action="store_true",
                        help="Use a larger synthetic acquisition with room beyond both seam driving windows.")
    parser.add_argument("--glazing", action="store_true", help="Use the historical glazing batch fixture.")
    parser.add_argument("--legacy-roofs", action="store_true", help="Use the inherited enclosed-roof batch fixture.")
    parser.add_argument("--design-archive", action="store_true", help="Use the historical design passes fixture.")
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
        if args.design_archive:
            if args.finished or args.wide_seams or args.glazing or args.legacy_roofs:
                parser.error("--design-archive uses its own parent and seam bounds.")
            from tests.test_design_preservation import BOUNDS, fixture as design_fixture
            from tests.test_map_constrained_expansion import capture
            case = design_fixture(owner)
            cache = capture(case, case.parent, BOUNDS)
        elif args.legacy_roofs:
            if args.finished or args.wide_seams or args.glazing:
                parser.error("--legacy-roofs uses its own parent and seam bounds.")
            from tests.test_legacy_roof_expansion import BOUNDS, fixture as roof_fixture
            from tests.test_map_constrained_expansion import capture
            from tools.map_legacy_roofs import rows
            case = roof_fixture(owner)
            city = validate(case.parent)
            data = read_json(asset_path(case.parent, city["map"]))
            views = []
            for row in rows(data):
                x, y, z = [sum(point[i] for point in row["footprint"])/len(row["footprint"]) for i in range(3)]
                views.append(dict(name="Inherited "+row["id"], target=[x, y+2, z],
                                  position=[x+12, y+7, z+12], fov=60))
            city["inspection_views"] = views
            write_json(case.parent, city)
            cache = capture(case, case.parent, BOUNDS)
        elif args.glazing:
            if args.finished or args.wide_seams:
                parser.error("--glazing uses its own finished fixture and seam bounds.")
            from tests.test_glazing_preservation import fixture as glazing_fixture
            case, cache = glazing_fixture(owner)
        else:
            case, cache = fixture(owner, decorate_parent=add_finished_assets if args.finished else add_reviewed_assets,
                                  bounds=[-.0011, -.0007, .0018, .0015] if args.wide_seams else None)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        report = build(parent / "city.json", sources / "expansion_cache.json", expanded, preserve_reviewed=True)
        print(report["counts"])
        print("Synthetic reviewed assets preserved. No real acquisition or local selection.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()

import copy
import re
import unittest
from unittest.mock import patch

from tests import test_map_expansion_acquisition as sources
from tests.test_map_expansion_build import fixture as expansion_fixture
from tests.test_map_constrained_expansion import capture
from tools import city_glazing, map_glazing_preservation as glazing
from tools import map_expansion_build as assembly, map_native_validation as native, map_generator as generator
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.visual_primitives import box_faces

BOUNDS = [-.0012, -.0007, .0016, .0015]


def decorate(parent, *, later=False):
    """Invented authored test shells use only the shared box/export primitives."""
    city = validate(parent)
    data = read_json(asset_path(parent, city["map"]))
    base = read_json(asset_path(parent, city["scene"]))
    overrides, views = [], []
    for index, building in enumerate(data["buildings"]):
        identity = building["id"]
        prefix = "glazing_fixture/"+generator.signature(identity)[:16]
        folder = parent.parent/prefix
        folder.mkdir(parents=True)
        xs, zs = [p[0] for p in building["footprint"]], [p[2] for p in building["footprint"]]
        height, floor = building["height_m"], building["footprint"][0][1]
        center = [(min(xs)+max(xs))/2, floor+height/2, (min(zs)+max(zs))/2]
        size = [max(xs)-min(xs), height, max(zs)-min(zs)]
        parts = []
        colors = dict(plinth=[.48, .48, .45], roof=[.35, .37, .4], wall=[.62, .58, .5],
                      window=[.12, .25, .33], door=[.18, .24, .28])
        for number, (role, face) in enumerate(zip(("plinth", "roof", "window", "door", "wall", "wall"),
                                                 box_faces(center, size))):
            parts.append((role+"_"+str(number), face, colors[role], True))
        export_gltf(parts, folder/"building.gltf", batch_prefixes={role+"_": role for role in colors})
        write_json(folder/"design.json", dict(facade_program="parking" if index == 2 else "office"))
        (folder/"ATTRIBUTION.md").write_text("Invented CC0 test facade; shared box primitives, not a real reconstruction.\n",
                                           encoding="utf-8")
        source_prefix = re.sub(r"[^A-Za-z0-9_]", "_", identity)+"_inferred_"
        overrides.append(dict(id="fixture/"+identity, building_id=identity, scene=prefix+"/building.gltf",
                              attribution=prefix+"/ATTRIBUTION.md", translation=[0, 0, 0], reviewed=True,
                              original_visual_names=[n["name"] for n in base["nodes"] if n["name"].startswith(source_prefix)]))
        views.append(dict(name=("Excluded parking" if index == 2 else "Inherited glazing "+str(index+1)),
                          target=center, position=[center[0]+20, center[1]+5, center[2]-30], fov=60))
        for path in folder.iterdir():
            city["files"][path.relative_to(parent.parent).as_posix()] = digest(path)
    profile_path = parent.parent/"glazing_fixture/presentation.json"
    write_json(profile_path, dict(schema_version=1, description="Invented static glazing preservation fixture.",
                                 lighting=dict(sun_energy=.85, ambient_energy=.32, shadow_distance_m=100),
                                 materials={}))
    city.update(visual_overrides=overrides[:3] if later else overrides,
                presentation="glazing_fixture/presentation.json", inspection_views=views)
    city["files"][city["presentation"]] = digest(profile_path)
    write_json(parent, city)
    output = parent.parent.parent/"glazed_parent"
    city_glazing.run(parent, output)
    path = output/"city.json"
    city = validate(path)
    if later:
        city["visual_overrides"].extend(overrides[3:])
        write_json(path, city)
    from tools.scenery_materials import audit
    report = audit(path, inherited_scenes=set())
    if report["review_required"]:
        raise ValueError("Synthetic glazing fixture has unclassified materials.")
    write_json(output/"glazing_fixture/materials.json", report)
    city["scenery_finish"] = "glazing_fixture/materials.json"
    city["files"][city["scenery_finish"]] = digest(output/city["scenery_finish"])
    write_json(path, city)
    from tools.city_coverage import publish
    publish(path, "glazing_fixture/coverage")
    return path


def fixture(owner, *, later=False):
    raw = copy.deepcopy(sources.RAW)
    for identity, west, south, kind in ((201, -.0004, .00015, "yes"), (202, .00015, -.0004, "parking")):
        raw["elements"].append(dict(type="way", id=identity, tags=dict(building=kind),
            geometry=[dict(lon=x, lat=y) for x, y in [(west, south), (west+.00013, south),
                (west+.00013, south+.00013), (west, south+.00013), (west, south)]]))
    if later:
        raw["elements"].append(dict(type="way", id=204, tags=dict(building="yes"),
            geometry=[dict(lon=x, lat=y) for x, y in [(-.0004, -.0003), (-.0003, -.0003),
                (-.0003, -.0002), (-.0004, -.0002), (-.0004, -.0003)]]))
    with patch.object(sources, "RAW", raw):
        case, _ = expansion_fixture(owner, decorate_parent=lambda parent: decorate(parent, later=later), bounds=BOUNDS)
    # Expand both terrain axes explicitly; do not rely on a coincident old
    # rectangle edge surviving different floating-point center/size arithmetic.
    case.raw["elements"].append(dict(type="way", id=203, tags=dict(highway="residential", width="7"),
        geometry=[dict(lon=.001, lat=-.00062), dict(lon=.0013, lat=-.00062)]))
    return case, capture(case, case.parent, BOUNDS, name="glazing_sources")


class GlazingPreservationTests(unittest.TestCase):
    def test_later_selectors_and_unannotated_overrides_preserve_historical_scope(self):
        case, cache = fixture(self, later=True)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        self.assertEqual(glazing.inventory(case.parent, city, data)["unannotated_building_ids"], ["osm/way/204"])
        city["visual_overrides"][-1]["glazing_materials"] = ["window", "door"]
        write_json(case.parent, city)
        before = glazing.inventory(case.parent, city, data)
        self.assertEqual(before["surface_count"], 6)
        self.assertEqual(before["historical_surface_count"], 4)
        cache = capture(case, case.parent, BOUNDS, name="explicit_glazing_sources")
        first = case.folder/"first"
        assembly.build(case.parent, cache, first, preserve_reviewed=True)
        case.raw["elements"].reverse()
        bounds = [-.0017, -.00095, .0022, .0018]
        main = next(row for row in case.raw["elements"] if row["id"] == 100)
        main["geometry"][0]["lon"], main["geometry"][-1]["lon"] = bounds[0], bounds[2]
        case.raw["elements"].append(dict(type="way", id=205, tags=dict(highway="residential"),
            geometry=[dict(lon=.0015, lat=-.00085), dict(lon=.0018, lat=-.00085)]))
        cache = capture(case, first/"city.json", bounds, name="repeat_glazing_sources")
        second = case.folder/"second"
        record = assembly.build(first/"city.json", cache, second, preserve_reviewed=True)
        self.assertEqual(record["reviewed_preservation"]["finish_contracts"]["glazing"], before)
        native.preservation(first/"city.json", second/"city.json")

    def test_changed_counts_uniforms_missing_slots_and_excluded_annotations_are_refused(self):
        case, _ = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        for mode in ("counts", "uniforms", "slots", "excluded"):
            with self.subTest(mode=mode):
                changed = copy.deepcopy(city)
                relative = city["presentation"] if mode == "uniforms" else city["glazing"]
                path = case.parent.parent/relative
                payload = path.read_bytes()
                try:
                    if mode in ("counts", "uniforms"):
                        report = read_json(path)
                        if mode == "counts":
                            report["surface_count"] += 1
                        else:
                            report["architectural_glazing"]["roughness"] = .4
                        write_json(path, report)
                        changed["files"][relative] = digest(path)
                    elif mode == "slots":
                        changed["visual_overrides"][0]["glazing_materials"] = ["window"]
                    else:
                        changed["visual_overrides"][2]["glazing_materials"] = ["window", "door"]
                    with self.assertRaises(ValueError):
                        glazing.inventory(case.parent, changed, data)
                finally:
                    path.write_bytes(payload)

    def test_native_surface_evidence_requires_exact_glazed_buildings_and_counts(self):
        expansion = {"reviewed_preservation": {"finish_contracts": {
            "glazing": {"slots": [{"building_id": "one", "surfaces": 2}, {"building_id": "two", "surfaces": 1}]}}}}
        native.check_glazing_visuals({"glazing_surfaces": {"one": 2, "two": 1}}, expansion)
        for counts in ({}, {"one": 3}, {"one": 2, "two": 1, "parking": 1}):
            with self.assertRaisesRegex(ValueError, "glazing shader surface evidence"):
                native.check_glazing_visuals({"glazing_surfaces": counts}, expansion)

    def test_expansion_retains_two_glazed_facades_and_an_excluded_parking_facade(self):
        case, cache = fixture(self)
        old = validate(case.parent)
        data = read_json(asset_path(case.parent, old["map"]))
        record = glazing.inventory(case.parent, old, data)
        self.assertEqual(len(record["slots"]), 2)
        self.assertEqual(record["surface_count"], 4)
        self.assertEqual(record["excluded_building_ids"], ["osm/way/202"])
        before = generator.tree_hashes(case.parent.parent)
        output = case.folder/"expanded_glazing"
        report = assembly.build(case.parent, cache, output, preserve_reviewed=True)
        self.assertEqual(report["reviewed_preservation"]["finish_contracts"]["glazing"], record)
        city = validate(output/"city.json")
        self.assertEqual(city["visual_overrides"], old["visual_overrides"])
        self.assertEqual(city["glazing"], old["glazing"])
        self.assertEqual(before, generator.tree_hashes(case.parent.parent))
        self.assertLessEqual(old["files"].items(), city["files"].items())
        self.assertEqual(len(city["visual_overrides"]), 3)  # No new-area glazing.
        native.preservation(case.parent, output/"city.json")


if __name__ == "__main__":
    unittest.main()

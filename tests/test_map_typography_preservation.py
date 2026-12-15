import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from tests.test_map_constrained_expansion import capture, fixture as constrained_fixture
from tests.test_map_facade_relief_preservation import FIRST_BOUNDS, building
from tests.test_map_window_shade_preservation import install_shell, repeat_capture
from tools import city_building_details, city_typography, city_wayfinding, map_expansion_build, map_native_validation
from tools import map_typography_preservation as lettering
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit


def fixture(owner):
    case = constrained_fixture(owner, double=True)
    install_shell(case.parent, 101, "framed_office")
    city = validate(case.parent)
    data = read_json(asset_path(case.parent, city["map"]))
    host = data["buildings"][0]
    a, b = host["footprint"][:2]
    x, z = (a[0]+b[0])/2, (a[2]+b[2])/2
    folder = case.parent.parent/"wayfinding"
    folder.mkdir()
    profile = read_json(ROOT/"config/wayfinding_profile.json")
    item = dict(scene="wayfinding/sign_0.gltf", kind="wall_marker", position=[x, z-.36], base_y=a[1],
                tangent=[1, 0], building_id=host["id"], label="CIVIC", height_m=1.75, mount_depth_m=.25,
                label_basis="artist_authored_label")
    surfaces = city_wayfinding.signage_geometry(item, profile)
    export_gltf(surfaces, case.parent.parent/item["scene"],
                batch_prefixes={role+"_": "Wayfinding_"+role for role in profile["palette"]})
    report = dict(kind="ORIGINAL_VECTOR_WAYFINDING", source_manifest_sha256=digest(case.parent),
                  instances=[item], skipped=[], profile=profile,
                  triangles=sum(len(face)-2 for _, face, _, _ in surfaces), existing_geometry_changed=False,
                  collision_changed=False, imagery_used=False, network_used=False, inference_ran=False)
    write_json(folder/"report.json", report)
    city["wayfinding"] = "wayfinding/report.json"
    city["visual_layers"] = [dict(scene=item["scene"], attribution=city["attribution"],
                                  translation=[*item["position"][:1], item["base_y"], item["position"][1]])]
    for path in folder.iterdir():
        city["files"][path.relative_to(case.parent.parent).as_posix()] = digest(path)
    write_json(case.parent, city)
    details = case.folder/"details"
    city_building_details.run(case.parent, details, acknowledge=True)
    output = case.folder/"lettered"
    city_typography.run(details/"city.json", output)
    case.parent = output/"city.json"
    city = validate(case.parent)
    coverage = output/"coverage.json"
    write_json(coverage, audit(case.parent))
    city["scenery_finish"] = coverage.name
    city["files"][coverage.name] = digest(coverage)
    write_json(case.parent, city)
    case.raw["elements"].append(building(107, .00226, .00012, .00239, .00025))
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][-1]["lon"] = FIRST_BOUNDS[2]
    return case


class TypographyPreservationTests(unittest.TestCase):
    def test_two_static_owners_through_initial_and_reordered_expansion(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        proof = lettering.inventory(case.parent, city, data)
        self.assertEqual({row["role"] for row in proof["bindings"]},
                         {lettering.ROLES["wayfinding"], lettering.ROLES["building_details"]})
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_typography, "run", side_effect=AssertionError("typography retrofit replay")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, FIRST_BOUNDS),
                                               first, preserve_reviewed=True)
            path = first/"city.json"
            self.assertGreater(result["counts"]["added_buildings"], 0)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["typography"], proof)
            self.assertEqual(validate(path)["visual_layers"], city["visual_layers"])
            map_native_validation.preservation(case.parent, path)
            result = map_expansion_build.build(path, repeat_capture(case, path), second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["typography"], proof)
            map_native_validation.preservation(path, second/"city.json")

    def test_missing_evidence_and_rehashed_non_letter_geometry_are_refused(self):
        case = fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        missing = copy.deepcopy(city)
        del missing["files"]["typography/OFL.txt"]
        with self.assertRaisesRegex(ValueError, "repair evidence"):
            lettering.inventory(case.parent, missing, data)
        moved = copy.deepcopy(city)
        moved["visual_layers"][0]["translation"][1] += .2
        with self.assertRaisesRegex(ValueError, "original sign position"):
            lettering.inventory(case.parent, moved, data)
        path = Path(case.parent.parent/"typography/asset_0.gltf")
        doc = read_json(path)
        next(node for node in doc["nodes"] if node["name"] == "Wayfinding_post")["translation"] = [.2, 0, 0]
        write_json(path, doc)
        city["files"]["typography/asset_0.gltf"] = digest(path)
        with self.assertRaisesRegex(ValueError, "protected non-letter geometry"):
            lettering.inventory(case.parent, city, data)

import copy
import unittest
from unittest.mock import patch

from PIL import Image

from tests.test_map_constrained_expansion import BOUNDS, capture, fixture
from tools import city_atmosphere, map_expansion_build as assembly, map_finish_preservation as finish
from tools import map_landscape_preservation as landscape, map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


def landscape_fixture(owner):
    case = fixture(owner, double=True)
    output = case.folder/"water"
    city_atmosphere.build(case.parent, output, backdrop="none")
    case.parent = output/"city.json"
    return case


def expand_again(case):
    case.raw["elements"].reverse()
    bounds = [-.0016, -.001, .002, .0018]
    road = next(row for row in case.raw["elements"] if row["id"] == 103)
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = bounds[0], bounds[2]
    return bounds


class LandscapePreservationTests(unittest.TestCase):
    def setUp(self):
        self.case = landscape_fixture(self)
        self.path = self.case.parent
        self.city = validate(self.path)
        self.data = read_json(asset_path(self.path, self.city["map"]))
        self.profile = read_json(asset_path(self.path, self.city["presentation"]))

    def test_explicit_water_only_profile_retains_both_bodies_and_bridges_through_reordering(self):
        parent = self.path
        proof = finish.inventory(parent, self.city, self.data)["landscape"]
        self.assertEqual(len(proof["source_feature_ids"]), 2)
        self.assertGreater(proof["native"]["triangles"], len(self.data["water"]["triangles"]))
        self.assertEqual(proof["native"]["backdrop"], "none")
        self.assertFalse(proof["legacy_backdrop"])
        self.assertFalse(proof["collision_changed"])
        self.assertFalse(proof["geometry_generated"])
        with patch.object(city_atmosphere, "build", side_effect=AssertionError("landscape regeneration")):
            for name in ("first", "repeat"):
                bounds = BOUNDS if name == "first" else expand_again(self.case)
                cache = capture(self.case, parent, bounds, name+"_source")
                output = self.case.folder/name
                old = validate(parent)
                result = assembly.build(parent, cache, output, preserve_reviewed=True)
                self.assertEqual(native.layer_proof(result, "landscape"), proof)
                path = output/"city.json"
                city = validate(path)
                self.assertTrue(old["files"].items() <= city["files"].items())
                self.assertEqual(city["presentation"], self.city["presentation"])
                current = read_json(asset_path(path, city["map"]))
                self.assertEqual(current["water"], self.data["water"])
                self.assertEqual(current["bridge_collision_faces"], self.data["bridge_collision_faces"])
                self.assertEqual(finish.inventory(path, city, current)["landscape"], proof)
                native.preservation(parent, path)
                parent = path

    def test_rehashed_pixels_bounds_material_controller_claims_and_report_must_agree(self):
        image = asset_path(self.path, "atmosphere/shoreline.png")
        original = image.read_bytes()
        with Image.open(image) as im:
            im.putpixel((2, 4), 255-im.getpixel((2, 4)))
            im.save(image)
        self.city["files"]["atmosphere/shoreline.png"] = digest(image)
        write_json(self.path, self.city)
        with self.assertRaisesRegex(ValueError, "shoreline"):
            finish.inventory(self.path, self.city, self.data)
        blockers = assembly.parent_blockers(self.path, self.city, self.data, preserve_reviewed=True)
        self.assertTrue(any(b["code"] == "presentation_preservation_required" and b["required_action"] for b in blockers))
        image.write_bytes(original)
        self.city["files"]["atmosphere/shoreline.png"] = digest(image)
        for key, edit in (
                (self.city["presentation"], lambda d: d["landscape"]["water_bounds"].reverse()),
                (self.city["presentation"], lambda d: d["landscape"].update(flow_speed=4)),
                (self.city["presentation"], lambda d: d["landscape"].pop("backdrop")),
                (self.city["presentation"], lambda d: d["landscape"].update(backdrop="basin")),
                ("atmosphere/report.json", lambda d: d.update(collision_changed=True)),
                ("atmosphere/report.json", lambda d: d.update(network_used=True)),
                ("atmosphere/report.json", lambda d: d.update(source_city_sha256="invalid"))):
            with self.subTest(key=key, edit=edit):
                path = asset_path(self.path, key)
                doc, before = read_json(path), path.read_bytes()
                edit(doc)
                write_json(path, doc)
                self.city["files"][key] = digest(path)
                write_json(self.path, self.city)
                with self.assertRaises(ValueError):
                    finish.inventory(self.path, self.city, self.data)
                path.write_bytes(before)
                self.city["files"][key] = digest(path)
                write_json(self.path, self.city)

    def test_water_ownership_geometry_and_budget_are_independent(self):
        data = copy.deepcopy(self.data)
        data["water"]["triangles"][0][0][0] += .02
        with self.assertRaises(ValueError):
            landscape.inventory(self.path, self.city, data, self.profile)
        city = dict(self.city, visual_overrides=[dict(original_visual_names=["mapped_water"])])
        with self.assertRaisesRegex(ValueError, "water"):
            landscape.inventory(self.path, city, self.data, self.profile)
        for limit in ("maximum_triangles", "maximum_grid_cells", "maximum_rendered_triangles"):
            with self.subTest(limit=limit), patch.object(landscape, "policy", return_value={
                    **landscape.policy(), limit: 1}), self.assertRaisesRegex(ValueError, "budget"):
                landscape.inventory(self.path, self.city, self.data, self.profile)
        scene = asset_path(self.path, self.city["scene"])
        gltf = read_json(scene)
        water, = [n for n in gltf["nodes"] if n["name"] == "mapped_water"]
        water["mesh"] = next(n["mesh"] for n in gltf["nodes"] if n["name"] != "mapped_water")
        write_json(scene, gltf)
        self.city["files"][self.city["scene"]] = digest(scene)
        with self.assertRaises(ValueError):
            landscape.inventory(self.path, self.city, self.data, self.profile)

    def test_receipt_needs_controller_readback_and_both_frozen_views(self):
        proof = landscape.inventory(self.path, self.city, self.data, self.profile)
        result = {"reviewed_preservation": {"finish_contracts": {"landscape": proof}}}
        self.assertEqual(len(proof["capture_views"]), 2)
        native.check_detail_layers({"landscape": proof["native"]}, result)
        for key in proof["native"]:
            claim = dict(proof["native"])
            del claim[key]
            with self.subTest(missing=key), self.assertRaisesRegex(ValueError, "landscape"):
                native.check_detail_layers(dict(landscape=claim), result)
        with self.assertRaisesRegex(ValueError, "matched"):
            native.check_matched_views(self.case.folder/"receipt.json", dict(artifacts={}),
                                       proof["capture_views"], "landscape_", "landscape")


if __name__ == "__main__":
    unittest.main()

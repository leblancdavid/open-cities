from pathlib import Path
import copy
import tempfile
import unittest

import numpy as np

from tools.city_atmosphere import build, shoreline_image
from tools.city_package import digest, validate, validate_presentation
from tools.reconstruct import ROOT, read_json, write_json


WATER = dict(water=dict(triangles=[
    [[0, -2, 0], [24, -2, 24], [24, -2, 0]],
    [[0, -2, 0], [0, -2, 24], [24, -2, 24]]]))


class AtmosphereTests(unittest.TestCase):
    def test_distance_field_uses_boundary_not_internal_triangle_edges(self):
        image, bounds = shoreline_image(WATER)
        pixels = np.asarray(image)
        self.assertEqual(bounds, [0, 0, 24, 24])
        self.assertGreater(int(pixels[128, 128]), 250)
        self.assertLess(int(pixels[0, 128]), 3)
        self.assertEqual(image.tobytes(), shoreline_image(WATER)[0].tobytes())

    def test_missing_water_and_unbounded_resolution_rejected(self):
        for data, size in [({}, 256), (WATER, 2048)]:
            with self.assertRaises(ValueError):
                shoreline_image(data, size)

    def test_invalid_landscape_profiles_rejected(self):
        profile = dict(schema_version=1, landscape=dict(
            schema_version=1, shoreline="atmosphere/shoreline.png", water_bounds=[0, 0, 24, 24]))
        validate_presentation(profile)
        for key, value in [("water_bounds", [0, 0, 0, 1]),
                           ("water_bounds", [0, 0, float("nan"), 24]),
                           ("water_bounds", [0, 0, True, 24]), ("shoreline", "bad.gd"),
                           ("backdrop", "invented_region")]:
            bad = copy.deepcopy(profile)
            bad["landscape"][key] = value
            with self.assertRaises(ValueError):
                validate_presentation(bad)

    def test_build_preserves_assets_and_rejects_repeat_or_unsafe_output(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source"
            source.mkdir()
            city = validate(ROOT / "examples/demo_city/city.json")
            for relative in city["files"]:
                target = source / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / "examples/demo_city" / relative).read_bytes())
            data = read_json(source / city["map"])
            data.update(WATER)
            write_json(source / city["map"], data)
            write_json(source / "presentation.json", dict(schema_version=1))
            city["presentation"] = "presentation.json"
            for relative in (city["map"], "presentation.json"):
                city["files"][relative] = digest(source / relative)
            write_json(source / "city.json", city)
            output = Path(temp) / "result"
            report = build(source / "city.json", output)
            result = validate(output / "city.json")
            self.assertFalse(report["collision_changed"])
            self.assertFalse(report["source_map_changed"])
            for relative, sha in city["files"].items():
                self.assertEqual(digest(output / relative), sha)
            self.assertIn("atmosphere/shoreline.png", result["files"])
            water_only = Path(temp) / "water_only"
            build(source / "city.json", water_only, backdrop="none")
            water_profile = read_json(water_only / "atmosphere/presentation.json")
            self.assertEqual(water_profile["landscape"]["backdrop"], "none")
            self.assertNotIn("distant ridges", validate(water_only / "city.json")["name"])
            for path, dest in [(source / "city.json", output),
                               (source / "city.json", source / "nested"),
                               (output / "city.json", Path(temp) / "repeat")]:
                with self.assertRaises(ValueError):
                    build(path, dest)
            city.pop("presentation")
            write_json(source / "city.json", city)
            fresh_water = Path(temp) / "fresh_water"
            build(source / "city.json", fresh_water, backdrop="none")
            result = validate(fresh_water / "city.json")
            self.assertEqual(result["map"], city["map"])
            profile = read_json(fresh_water / result["presentation"])
            self.assertEqual(set(profile), {"schema_version", "landscape"})
            self.assertEqual(profile["landscape"]["backdrop"], "none")


if __name__ == "__main__":
    unittest.main()

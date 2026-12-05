import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from email.message import Message

from tools import map_acquisition as acquisition, map_expansion as expansion
from tools import map_expansion_acquisition as capture, map_generator as generator
from tools.city_package import asset_path, digest, validate
from tools.fetch_osm import bbox_query, normalize
from tools.reconstruct import read_json, write_json
from tools.terrain_elevation import load_city_state
from tests.test_map_acquisition import BBOX, RAW
from tests.test_terrain_elevation import fixture, tile_payload

NEW_BOUNDS = [-.0008, -.0007, .001, .0009]


class ExpansionAcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / "source"
        (self.source / "elevation").mkdir(parents=True)
        data, _ = normalize(RAW, BBOX)
        write_json(self.source / "layout.geojson", data)
        write_json(self.source / "manifest.json", dict(
            schema_version=1, source_type="openstreetmap", license="ODbL-1.0",
            attribution="Mocked OSM fixture; no real acquisition", source_url="https://example.invalid/fixture",
            origin_lon_lat=[0, 0], bbox=BBOX, elevation="elevation/elevation.json"))
        elevation = fixture()
        elevation["provider"] = "aws_terrarium"  # Mocked provider contract, not a real acquisition.
        elevation["processing"].update(zoom=12, buffer_m=100)
        elevation["raw_heights_m"] = copy.deepcopy(elevation["heights_m"])
        tile = self.source / "elevation/fixture.png"
        tile.write_bytes(tile_payload(100))
        elevation["provenance"]["source_tiles"] = [dict(path="fixture.png", sha256=digest(tile))]
        write_json(self.source / "elevation/elevation.json", elevation)
        write_json(self.folder / "request.json", dict(
            schema_version=1, id="mock_parent", name="Mocked expansion parent",
            input="source/layout.geojson", manifest="source/manifest.json"))
        generator.run(self.folder / "request.json", self.folder / "parent_job")
        self.parent = generator.export(self.folder / "parent_job", self.folder / "parent")
        self.job = self.folder / "expansion_job"
        self.raw = copy.deepcopy(RAW)
        self.raw["elements"].append(dict(
            type="way", id=102, tags={"building": "yes"}, geometry=[
                dict(lon=.00065, lat=.00065), dict(lon=.00073, lat=.00065),
                dict(lon=.00073, lat=.00073), dict(lon=.00065, lat=.00073),
                dict(lon=.00065, lat=.00065)]))
        self.origins = []
        self.parents = []

    def download(self, bbox, **kwargs):
        self.assertTrue(kwargs["allow_download"])
        return bbox_query(bbox), json.dumps(self.raw).encode(), self.raw

    def elevation(self, data, bbox, origin, output, *, previous_city=None):
        self.assertIsNotNone(previous_city)
        self.origins.append(origin)
        self.parents.append(previous_city)
        old, support = load_city_state(previous_city)
        result = copy.deepcopy(old)
        result.update(x0=-300, z0=-300,
                      heights_m=[[100+.025*(-300+x*12)+.01*(-300+z*12)
                                  for x in range(51)] for z in range(51)])
        result["raw_heights_m"] = copy.deepcopy(result["heights_m"])
        result["inheritance"] = dict(previous_support_sha256=expansion.support_hash(support))
        output.mkdir(parents=True)
        city = validate(previous_city)
        map_data = read_json(asset_path(previous_city, city["map"]))
        ep = asset_path(previous_city, map_data["terrain"]["source"])
        for tile in result["provenance"]["source_tiles"]:
            shutil.copyfile(asset_path(ep, tile["path"]), output / tile["path"])
        write_json(output / "elevation.json", result)
        write_json(output / "previous_support.json", support)
        return result

    def start(self, **kwargs):
        return generator.acquire_expansion(self.parent, NEW_BOUNDS, self.job, **kwargs)

    def providers(self):
        return (patch.object(acquisition, "download_bbox", side_effect=self.download),
                patch.object(acquisition, "acquire_for_area", side_effect=self.elevation))

    def test_frozen_parent_origin_portable_cache_and_offline_replay(self):
        before = generator.tree_hashes(self.parent.parent)
        osm_patch, dem_patch = self.providers()
        with osm_patch as osm, dem_patch as dem:
            result = self.start(allow_download=True)
            self.assertEqual(result["status"], "captured_with_review")
            self.assertEqual(osm.call_count, 1)
            self.assertEqual(dem.call_count, 1)
        self.assertEqual(self.origins, [[0, 0]])  # Not the enlarged bbox's new center.
        self.assertEqual(Path(self.parents[0]), self.job / "parent/city.json")
        self.assertEqual(before, generator.tree_hashes(self.parent.parent))
        self.assertEqual(before, generator.tree_hashes(self.job / "parent"))
        self.assertFalse((self.job / "job.json").exists())
        exported = generator.export(self.job, self.folder / "cache")
        data = capture.validate_cache(exported)
        self.assertEqual(data["preflight_status"], "planned")
        self.assertFalse(data["automatic_expansion_build"])
        self.assertFalse((exported.parent / "city.json").exists())
        self.assertFalse((exported.parent / "request.json").exists())
        for path in exported.parent.rglob("*.json"):
            self.assertNotIn(str(self.folder), path.read_text(encoding="utf-8"))
            self.assertNotIn(self.folder.as_posix(), path.read_text(encoding="utf-8"))
        shutil.rmtree(self.parent.parent)  # Test-owned original, proving frozen dependency reuse.
        shutil.rmtree(self.source)
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(acquisition, "acquire_for_area", side_effect=AssertionError("network")):
            generator.resume(self.job)
            generator.export(self.job, self.folder / "reexport")
        self.assertEqual(generator.tree_hashes(exported.parent), generator.tree_hashes(self.folder / "reexport"))
        validate(self.job / "parent/city.json")

    def test_permission_and_dem_failure_reuse_completed_osm(self):
        with patch.object(acquisition, "download_bbox") as osm, patch.object(acquisition, "acquire_for_area") as dem:
            with self.assertRaisesRegex(ValueError, "--allow-download"):
                self.start()
            osm.assert_not_called()
            dem.assert_not_called()
        with patch.object(acquisition, "download_bbox", side_effect=self.download) as osm, \
                patch.object(acquisition, "acquire_for_area", side_effect=OSError):
            with self.assertRaises(OSError):
                generator.resume(self.job, allow_download=True)
            self.assertEqual(osm.call_count, 1)
        self.assertFalse((self.job / "expansion-review.json").exists())
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("must reuse")), \
                patch.object(acquisition, "acquire_for_area", side_effect=self.elevation) as dem:
            with self.assertRaisesRegex(ValueError, "--allow-download"):
                generator.resume(self.job)
            dem.assert_not_called()
            generator.resume(self.job, allow_download=True)
            self.assertEqual(dem.call_count, 1)

    def test_changed_and_removed_sources_are_exported_for_review_not_applied(self):
        self.raw["elements"][1]["tags"]["height"] = "30"
        self.raw["elements"] = [row for row in self.raw["elements"] if row["id"] != 100]
        osm, dem = self.providers()
        with osm, dem:
            self.start(allow_download=True)
        path = generator.export(self.job, self.folder / "cache")
        data = capture.validate_cache(path)
        self.assertEqual(data["preflight_status"], "blocked")
        reasons = {row["code"] for row in read_json(path.parent / "preflight.json")["blockers"]}
        self.assertTrue({"source_changed", "source_removed"} <= reasons)
        self.assertFalse((self.job / "job.json").exists())
        with self.assertRaises((OSError, ValueError)):
            generator.install(path, self.folder / "game/cities/rejected", self.folder / "game")

    def test_reviewed_assets_and_choices_are_frozen_without_claiming_migration(self):
        city = read_json(self.parent)
        name = read_json(self.parent.parent / city["scene"])["nodes"][0]["name"]
        city["visual_overrides"] = [dict(scene=city["scene"], attribution=city["attribution"],
                                        original_visual_names=[name], translation=[0, 0, 0])]
        write_json(self.parent.parent / "choices.json", {"seed": "pinned", "buildings": [{"id": "osm/way/101"}]})
        write_json(self.parent.parent / "pipeline.json", {"choices": "choices.json"})
        for relative in ("choices.json", "pipeline.json"):
            city["files"][relative] = digest(self.parent.parent / relative)
        city["pipeline"] = "pipeline.json"
        write_json(self.parent, city)
        osm, dem = self.providers()
        with osm, dem:
            self.start(allow_download=True)
        path = generator.export(self.job, self.folder / "cache")
        review = read_json(path.parent / "preflight.json")
        self.assertEqual(review["status"], "blocked")
        self.assertEqual(review["blockers"][0]["code"], "reviewed_layer_migration_required")
        self.assertEqual(digest(self.job / "parent/choices.json"), city["files"]["choices.json"])
        self.assertEqual(validate(self.job / "parent/city.json")["visual_overrides"], city["visual_overrides"])

    def test_frozen_parent_tampering_and_orphan_journal_never_trigger_new_location_acquisition(self):
        with self.assertRaisesRegex(ValueError, "--allow-download"):
            self.start()
        (self.job / "expansion.json").unlink()  # Simulate interrupted initialization.
        with patch.object(acquisition, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "expansion journal"):
                generator.resume(self.job, allow_download=True)
            osm.assert_not_called()
        (self.job / "parent/map.json").write_text("tampered")
        with patch.object(acquisition, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                generator.resume(self.job, allow_download=True)
            osm.assert_not_called()

    def test_parent_budget_and_unsafe_paths_fail_before_downloads(self):
        limits = dict(capture.capability(), maximum_parent_files=1)
        with patch.object(capture, "capability", return_value=limits), \
                patch.object(acquisition, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "budget"):
                self.start(allow_download=True)
            osm.assert_not_called()
        self.assertFalse((self.job / "parent").exists())
        with self.assertRaisesRegex(ValueError, "immutable parent"):
            generator.acquire_expansion(self.parent, NEW_BOUNDS, self.parent.parent / "bad_job")

    def test_invalid_parent_and_shrinking_request_do_not_download(self):
        with patch.object(acquisition, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "request_shrinks_parent"):
                generator.acquire_expansion(self.parent, [0, 0, .001, .001], self.job, allow_download=True)
            osm.assert_not_called()

    def test_cache_tampering_extra_files_and_output_overwrite_are_rejected(self):
        osm, dem = self.providers()
        with osm, dem:
            self.start(allow_download=True)
        path = generator.export(self.job, self.folder / "cache")
        before = generator.tree_hashes(path.parent)
        for target in (path.parent, self.job / "cache", self.parent.parent / "cache"):
            with self.assertRaisesRegex(ValueError, "new and separate"):
                generator.export(self.job, target)
        self.assertEqual(before, generator.tree_hashes(path.parent))
        extra = path.parent / "unlisted.txt"
        extra.write_text("test-only")
        with self.assertRaisesRegex(ValueError, "inventory"):
            capture.validate_cache(path)
        extra.unlink()
        source = path.parent / "layout.geojson"
        source.write_bytes(source.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            capture.validate_cache(path)

    def test_actual_terrain_adapter_inherits_http_fixture_parent(self):
        # Exercise source-grid/previous-support inheritance through the real adapter.
        response = MagicMock()
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        response.read.return_value = json.dumps(RAW).encode()
        tile = MagicMock()
        tile.read.return_value = tile_payload(100)
        parent_job = self.folder / "http_parent_job"
        with patch("tools.fetch_osm.urlopen") as osm, patch("tools.terrain_elevation.urlopen") as dem:
            osm.return_value.__enter__.return_value = response
            dem.return_value.__enter__.return_value = tile
            generator.acquire(BBOX, parent_job, "http_fixture", "Mocked HTTP parent", allow_download=True)
            actual_parent = generator.export(parent_job, self.folder / "http_parent")
            calls = osm.call_count
            response.read.return_value = json.dumps(self.raw).encode()
            generator.acquire_expansion(actual_parent, NEW_BOUNDS, self.job, allow_download=True)
            self.assertEqual(osm.call_count, calls + 1)
        exported = generator.export(self.job, self.folder / "cache")
        data = capture.validate_cache(exported)
        self.assertEqual(data["origin_lon_lat"], [0, 0])
        self.assertEqual(data["preflight_status"], "planned")

    def test_interrupted_review_handoff_resumes_without_repeating_downloads(self):
        original = expansion.plan

        def interrupt_review(parent, bbox, input_path=None, manifest_path=None):
            if input_path is not None:
                raise KeyboardInterrupt
            return original(parent, bbox)

        osm, dem = self.providers()
        with osm, dem, patch.object(expansion, "plan", side_effect=interrupt_review):
            with self.assertRaises(KeyboardInterrupt):
                self.start(allow_download=True)
        self.assertEqual(read_json(self.job / "expansion.json")["status"], "interrupted")
        with patch.object(acquisition, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(acquisition, "acquire_for_area", side_effect=AssertionError("network")):
            self.assertEqual(generator.resume(self.job)["status"], "captured_with_review")
            capture.validate_cache(generator.export(self.job, self.folder / "cache"))

    def test_cli_permission_status_resume_and_cache_validation(self):
        argv = ["map_generator", "acquire-expansion", "--parent", str(self.parent),
                "--bbox", *map(str, NEW_BOUNDS), "--job", str(self.job), "--output", str(self.folder / "cache")]
        with patch("sys.argv", argv), self.assertRaisesRegex(SystemExit, "--allow-download"):
            generator.main()
        with patch("sys.argv", ["map_generator", "status", "--job", str(self.job)]):
            generator.main()
        osm, dem = self.providers()
        with osm, dem, patch("sys.argv", ["map_generator", "resume", "--job", str(self.job),
                                         "--output", str(self.folder / "cache"), "--allow-download"]):
            generator.main()
        with patch("sys.argv", ["map_generator", "validate-expansion-cache", "--cache",
                                str(self.folder / "cache/expansion_cache.json")]):
            generator.main()

    def test_unsafe_cli_output_is_rejected_before_any_provider_request(self):
        argv = ["map_generator", "acquire-expansion", "--parent", str(self.parent),
                "--bbox", *map(str, NEW_BOUNDS), "--job", str(self.job),
                "--output", str(self.parent.parent / "bad_cache"), "--allow-download"]
        with patch("sys.argv", argv), patch.object(acquisition, "download_bbox") as osm:
            with self.assertRaisesRegex(SystemExit, "new and separate"):
                generator.main()
            osm.assert_not_called()
        self.assertFalse(self.job.exists())

    def test_cache_budget_and_review_tampering_prevent_publication(self):
        osm, dem = self.providers()
        with osm, dem:
            self.start(allow_download=True)
        limits = dict(capture.capability(), maximum_cache_bytes=1)
        with patch.object(capture, "capability", return_value=limits):
            with self.assertRaisesRegex(ValueError, "byte budget"):
                generator.export(self.job, self.folder / "rejected")
        self.assertFalse((self.folder / "rejected").exists())
        review = self.job / "expansion-review.json"
        review.write_bytes(review.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "review artifact"):
            generator.export(self.job, self.folder / "rejected")

    def test_other_expansion_shape_and_source_order_retain_parent_identity(self):
        osm, dem = self.providers()
        with osm, dem:
            self.start(allow_download=True)
        first = read_json(self.job / "expansion-review.json")
        second_job = self.folder / "second_expansion_job"
        self.raw["elements"].reverse()
        osm, dem = self.providers()
        with osm, dem:
            generator.acquire_expansion(self.parent, [-.001, -.0007, .001, .0009], second_job, allow_download=True)
        second = read_json(second_job / "expansion-review.json")
        self.assertEqual(first["parent"], second["parent"])
        self.assertEqual(first["source_diff"], second["source_diff"])
        self.assertTrue(all(origin == [0, 0] for origin in self.origins))

    def test_cache_validator_rejects_approval_flags_traversal_and_playable_resources(self):
        osm, dem = self.providers()
        with osm, dem:
            self.start(allow_download=True)
        path = generator.export(self.job, self.folder / "cache")
        original = read_json(path)
        modified = dict(original, automatic_expansion_build=True)
        write_json(path, modified)
        with self.assertRaisesRegex(ValueError, "approval flags"):
            capture.validate_cache(path)
        modified = copy.deepcopy(original)
        modified["files"]["../private.json"] = "not-a-hash"
        write_json(path, modified)
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            capture.validate_cache(path)
        (path.parent / "city.json").write_text("{}")
        modified = copy.deepcopy(original)
        modified["files"]["city.json"] = digest(path.parent / "city.json")
        write_json(path, modified)
        with self.assertRaisesRegex(ValueError, "not a playable package"):
            capture.validate_cache(path)

    def test_unsupported_parent_provider_fails_before_copy_or_download(self):
        city = read_json(self.parent)
        data = read_json(asset_path(self.parent, city["map"]))
        relative = data["terrain"]["source"]
        path = asset_path(self.parent, relative)
        elevation = read_json(path)
        elevation["provider"] = "unsupported_fixture_provider"
        write_json(path, elevation)
        city["files"][relative] = digest(path)
        write_json(self.parent, city)
        with patch.object(acquisition, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "terrain provider"):
                self.start(allow_download=True)
            osm.assert_not_called()
        self.assertFalse((self.job / "parent").exists())


if __name__ == "__main__":
    unittest.main()

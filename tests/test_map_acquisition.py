from email.message import Message
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools import map_acquisition as capture, map_generator as generator
from tools.city_package import digest, validate
from tools.fetch_osm import bbox_query, download_bbox
from tools.reconstruct import read_json, write_json
from tests.test_terrain_elevation import fixture, tile_payload


BBOX = [-.00055, -.00055, .00055, .00055]
RAW = {"elements": [
    {"type": "way", "id": 100, "tags": {"highway": "residential", "width": "7"},
     "geometry": [{"lon": -.00055, "lat": 0}, {"lon": 0, "lat": 0}, {"lon": .00055, "lat": 0}]},
    {"type": "way", "id": 101, "tags": {"building": "yes"},
     "geometry": [{"lon": .0001, "lat": .0001}, {"lon": .0003, "lat": .0001},
                  {"lon": .0003, "lat": .0003}, {"lon": .0001, "lat": .0003},
                  {"lon": .0001, "lat": .0001}]}]}


def fake_download(bbox, **kwargs):
    assert kwargs["allow_download"] is True
    return bbox_query(bbox), json.dumps(RAW).encode(), RAW


def fake_elevation(data, bbox, origin, output):
    output.mkdir(parents=True)
    terrain = fixture(origin=origin)
    write_json(output / "elevation.json", terrain)
    return terrain


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.job = self.folder / "job"

    def start(self, **kwargs):
        return generator.acquire(BBOX, self.job, "acquired_fixture", "Mocked OSM fixture", **kwargs)

    def test_network_requires_explicit_opt_in_and_can_resume(self):
        with patch.object(capture, "download_bbox", side_effect=fake_download) as osm, \
                patch.object(capture, "acquire_for_area", side_effect=fake_elevation) as terrain:
            with self.assertRaisesRegex(ValueError, "--allow-download"):
                self.start(quality="scenery", lane_markings="us_urban_oneway", scenery_passes=2)
            osm.assert_not_called()
            terrain.assert_not_called()
            self.assertEqual(read_json(self.job / "acquisition.json")["status"], "awaiting_download")
            self.assertEqual(read_json(self.job / "acquisition.json")["recipe"]["lane_markings"], "us_urban_oneway")
            self.assertEqual(read_json(self.job / "acquisition.json")["recipe"]["scenery_passes"], 2)
            state = generator.resume(self.job, allow_download=True)
            self.assertEqual(state["status"], "completed_with_review")
            self.assertEqual(state["stages"]["scenery"]["status"], "succeeded")
            self.assertEqual(osm.call_count, 1)
            self.assertEqual(terrain.call_count, 1)
        exported = generator.export(self.job, self.folder / "export")
        city = validate(exported)
        self.assertIn("pipeline", city)
        self.assertEqual(read_json(exported.parent/"generator.json")["recipe"]["lane_markings"], "us_urban_oneway")
        self.assertEqual(read_json(exported.parent/"generator.json")["recipe"]["scenery_passes"], 2)
        self.assertIn("sources/overpass.json", city["files"])
        self.assertTrue(read_json(exported.parent / "generator.json")["network_used"])
        # Frozen complete jobs never need provider calls, even if authorized again.
        with patch.object(capture, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(capture, "acquire_for_area", side_effect=AssertionError("network")):
            generator.resume(self.job)
            generator.export(self.job, self.folder / "reexport")
        self.assertEqual(generator.tree_hashes(self.folder / "export"),
                         generator.tree_hashes(self.folder / "reexport"))

    def test_dem_failure_reuses_raw_osm_and_never_silently_flattens(self):
        with patch.object(capture, "download_bbox", side_effect=fake_download) as osm, \
                patch.object(capture, "acquire_for_area", side_effect=OSError("offline")) as terrain:
            with self.assertRaises(OSError):
                self.start(allow_download=True)
            self.assertEqual(osm.call_count, 1)
            self.assertEqual(terrain.call_count, 1)
        state = read_json(self.job / "acquisition.json")
        self.assertEqual(state["stages"]["osm"]["status"], "succeeded")
        self.assertEqual(state["stages"]["elevation"]["status"], "failed")
        self.assertFalse((self.job / "source-lock.json").exists())
        self.assertFalse((self.job / "job.json").exists())
        with patch.object(capture, "download_bbox", side_effect=AssertionError("must reuse")), \
                patch.object(capture, "acquire_for_area", side_effect=fake_elevation) as terrain:
            with self.assertRaisesRegex(ValueError, "--allow-download"):
                generator.resume(self.job)
            terrain.assert_not_called()
            generator.resume(self.job, allow_download=True)
            self.assertEqual(terrain.call_count, 1)
        self.assertEqual(read_json(self.job / "acquisition.json")["stages"]["elevation"]["attempts"], 2)

    def test_incomplete_osm_response_is_not_accepted_or_retried(self):
        payload = {"remark": "incomplete", "elements": []}
        with patch.object(capture, "download_bbox", return_value=("query", b"{}", payload)) as osm, \
                patch.object(capture, "acquire_for_area") as terrain:
            with self.assertRaisesRegex(ValueError, "incomplete"):
                self.start(allow_download=True)
            self.assertEqual(osm.call_count, 1)
            terrain.assert_not_called()
        state = read_json(self.job / "acquisition.json")
        self.assertEqual(state["stages"]["osm"]["status"], "failed")
        self.assertFalse((self.job / "source-lock.json").exists())

    def test_invalid_bounds_ids_and_budgets_fail_before_provider_calls(self):
        for index, bbox in enumerate(([0, 0, 1, 1], [0, 0, 0, .001],
                                      [False, 0, .001, .001], [0, 0, float("nan"), .001])):
            with patch.object(capture, "download_bbox") as osm:
                with self.assertRaises(ValueError):
                    generator.acquire(bbox, self.folder / str(index), "valid", "Valid", allow_download=True)
                osm.assert_not_called()
        with patch.object(capture, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "valid city id"):
                generator.acquire(BBOX, self.job, "../invalid", "Invalid", allow_download=True)
            osm.assert_not_called()

    def test_raw_checkpoint_tampering_blocks_resume(self):
        with patch.object(capture, "download_bbox", side_effect=fake_download), \
                patch.object(capture, "acquire_for_area", side_effect=OSError):
            with self.assertRaises(OSError):
                self.start(allow_download=True)
        state = read_json(self.job / "acquisition.json")
        raw = capture.checkpoint(self.job, state["stages"]["osm"]) / "overpass.json"
        raw.write_bytes(b"tampered")
        with patch.object(capture, "download_bbox") as osm, patch.object(capture, "acquire_for_area") as terrain:
            with self.assertRaisesRegex(ValueError, "checkpoint changed"):
                generator.resume(self.job, allow_download=True)
            osm.assert_not_called()
            terrain.assert_not_called()

    def test_toolchain_and_config_changes_do_not_restart_acquisition(self):
        with self.assertRaisesRegex(ValueError, "--allow-download"):
            self.start()
        with patch.object(capture, "toolchain", return_value={}):
            with self.assertRaisesRegex(ValueError, "toolchain changed"):
                generator.resume(self.job, allow_download=True)
        config = self.job / "acquisition/map_config.json"
        config.write_bytes(config.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "configuration changed"):
            generator.resume(self.job, allow_download=True)

    def test_download_adapter_bounds_response_and_requires_permission(self):
        with patch("tools.fetch_osm.urlopen") as opener:
            with self.assertRaisesRegex(ValueError, "Network is disabled"):
                download_bbox(BBOX)
            opener.assert_not_called()
        response = MagicMock()
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        payload = json.dumps(RAW).encode()
        response.read.return_value = payload
        with patch("tools.fetch_osm.urlopen") as opener:
            opener.return_value.__enter__.return_value = response
            query, actual, data = download_bbox(BBOX, allow_download=True)
            self.assertEqual(actual, payload)
            self.assertEqual(data, RAW)
            self.assertEqual(query, bbox_query(BBOX))
            self.assertEqual(opener.call_count, 1)
            self.assertEqual(opener.call_args.kwargs["timeout"], 70)
            response.read.assert_called_once_with(30_000_001)
        for content_type, body in (("text/html", b"bad"), ("application/json", b"x" * 30_000_001)):
            response.headers.replace_header("Content-Type", content_type)
            response.read.return_value = body
            with patch("tools.fetch_osm.urlopen") as opener:
                opener.return_value.__enter__.return_value = response
                with self.assertRaises(ValueError):
                    download_bbox(BBOX, allow_download=True)
                self.assertEqual(opener.call_count, 1)

    def test_export_preserves_raw_hash_and_cached_dem_tiles(self):
        def elevation_with_tile(data, bbox, origin, output):
            result = fake_elevation(data, bbox, origin, output)
            tile = output / "test.png"
            tile.write_bytes(b"opaque-test-source-tile-not-decoded-again")
            result["provenance"]["source_tiles"] = [dict(path="test.png", sha256=digest(tile))]
            write_json(output / "elevation.json", result)
            return result

        with patch.object(capture, "download_bbox", side_effect=fake_download), \
                patch.object(capture, "acquire_for_area", side_effect=elevation_with_tile):
            self.start(allow_download=True)
        path = generator.export(self.job, self.folder / "export")
        city = validate(path)
        source = read_json(path.parent / "sources/source_manifest.json")
        self.assertEqual(digest(path.parent / "sources/overpass.json"), source["raw_sha256"])
        self.assertIn("elevation/test.png", city["files"])

    def test_frozen_bbox_cannot_be_changed_during_resume(self):
        with self.assertRaisesRegex(ValueError, "--allow-download"):
            self.start()
        state = read_json(self.job / "acquisition.json")
        state["bbox"][0] -= .00001
        write_json(self.job / "acquisition.json", state)
        with patch.object(capture, "download_bbox") as osm:
            with self.assertRaisesRegex(ValueError, "request changed"):
                generator.resume(self.job, allow_download=True)
            osm.assert_not_called()

    def test_http_fixture_uses_real_normalization_and_terrain_adapters(self):
        response = MagicMock()
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        response.read.return_value = json.dumps(RAW).encode()
        tile = MagicMock()
        tile.read.return_value = tile_payload(100)
        with patch("tools.fetch_osm.urlopen") as osm, patch("tools.terrain_elevation.urlopen") as terrain:
            osm.return_value.__enter__.return_value = response
            terrain.return_value.__enter__.return_value = tile
            self.start(allow_download=True)
            self.assertEqual(osm.call_count, 1)
            self.assertGreater(terrain.call_count, 0)
        exported = generator.export(self.job, self.folder / "export")
        city = validate(exported)
        data = read_json(exported.parent / city["map"])
        self.assertEqual(data["terrain"]["status"], "applied")
        self.assertTrue(any(name.endswith(".png") for name in city["files"]))

    def test_interruption_at_capture_handoff_resumes_without_network(self):
        with patch.object(capture, "download_bbox", side_effect=fake_download), \
                patch.object(capture, "acquire_for_area", side_effect=fake_elevation), \
                patch.object(generator, "snapshot", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.start(allow_download=True)
        self.assertEqual(read_json(self.job / "acquisition.json")["status"], "captured")
        self.assertFalse((self.job / "job.json").exists())
        with patch.object(capture, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(capture, "acquire_for_area", side_effect=AssertionError("network")):
            self.assertEqual(generator.resume(self.job)["status"], "completed_with_review")

    def test_interrupted_elevation_records_failure_without_reissuing_osm(self):
        with patch.object(capture, "download_bbox", side_effect=fake_download), \
                patch.object(capture, "acquire_for_area", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.start(allow_download=True)
        state = read_json(self.job / "acquisition.json")
        self.assertEqual(state["status"], "interrupted")
        self.assertEqual(state["stages"]["osm"]["status"], "succeeded")
        with patch.object(capture, "download_bbox", side_effect=AssertionError("network")), \
                patch.object(capture, "acquire_for_area", side_effect=fake_elevation):
            self.assertEqual(generator.resume(self.job, allow_download=True)["status"], "completed_with_review")


if __name__ == "__main__":
    unittest.main()

from argparse import Namespace
import copy
from email.message import Message
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from tools.mapillary_discover import (API, DiscoveryError, FIXTURE_KIND, NoRedirect,
                                      angle_spread, fetch_metadata, make_plan,
                                      normalize_metadata, rank_candidates, run,
                                      validate_bbox)
from tools.reconstruct import ROOT, read_json, write_json


class MapillaryDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.cfg = read_json(ROOT / "config/mapillary.json")
        self.map = read_json(ROOT / "examples/mapillary_fixture/map.json")
        self.targets = read_json(ROOT / "examples/mapillary_fixture/targets.json")
        self.raw = read_json(ROOT / "examples/mapillary_fixture/metadata.json")
        self.plan = make_plan(self.targets, self.map, self.cfg)

    def normalized(self):
        return normalize_metadata(self.raw, self.cfg, fixture=True)

    def test_fixture_rankings_never_claim_real_coverage_or_permission(self):
        images, summary = self.normalized()
        report = rank_candidates(self.plan, images, summary, self.cfg, fixture=True)
        self.assertEqual(report["kind"], "SYNTHETIC_DISCOVERY_FIXTURE_NOT_REAL_COVERAGE")
        self.assertEqual(report["recommended_building_for_manual_review"], "fixture/building/1")
        self.assertFalse(report["image_pixels_downloaded"])
        self.assertFalse(report["inference_ran"])
        self.assertFalse(report["map_modified"])
        building = report["buildings"][0]
        self.assertGreaterEqual(len(building["review_groups"]), 2)
        for group in building["review_groups"]:
            self.assertGreaterEqual(group["baseline_m"], self.cfg["min_baseline_m"])
            self.assertFalse(group["two_facades_visually_confirmed"])
            self.assertFalse(group["permission_to_process"])
            self.assertEqual(group["status"], "NEEDS_VISUAL_AND_RIGHTS_REVIEW")
        self.assertTrue(all(im["source_url"] is None and im["license"] is None
                            and not im["permission_to_process"] for im in images))

    def test_panoramas_require_rectification(self):
        images, summary = self.normalized()
        report = rank_candidates(self.plan, images, summary, self.cfg, fixture=True)
        pano = next(im for im in report["buildings"][0]["candidate_images"] if im["is_pano"])
        self.assertTrue(pano["requires_rectification"])
        self.assertIn("perspective_rectification_required_before_DA3", pano["flags"])

    def test_looking_away_and_distant_cameras_are_excluded(self):
        self.raw["data"][0]["compass_angle"] = 270
        self.raw["data"][1]["geometry"]["coordinates"] = [1, 1]
        images, summary = self.normalized()
        report = rank_candidates(self.plan, images, summary, self.cfg, fixture=True)
        ids = [im["id"] for im in report["buildings"][0]["candidate_images"]]
        self.assertNotIn("fixture_image_01", ids)
        self.assertNotIn("fixture_image_02", ids)

    def test_unknown_metadata_is_flagged_not_invented(self):
        for image in self.raw["data"]:
            for field in ("creator", "quality_score", "compass_angle", "sequence", "camera_type"):
                image.pop(field, None)
        images, summary = self.normalized()
        report = rank_candidates(self.plan, images, summary, self.cfg, fixture=True)
        self.assertIsNone(report["recommended_building_for_manual_review"])
        self.assertFalse(report["buildings"][0]["review_groups"])
        flags = report["buildings"][0]["candidate_images"][0]["flags"]
        self.assertIn("heading_unknown", flags)
        self.assertIn("quality_unknown", flags)
        self.assertIn("contributor_name_missing", flags)

    def test_computed_position_preferred_and_bad_position_skipped(self):
        self.raw["data"][0]["computed_geometry"] = dict(type="Point", coordinates=[.00001, 0])
        self.raw["data"][1]["geometry"]["coordinates"] = [float("nan"), 0]
        images, summary = self.normalized()
        first = next(im for im in images if im["id"] == "fixture_image_01")
        self.assertEqual(first["position_source"], "computed_geometry")
        self.assertEqual(first["position_lon_lat"], [.00001, 0])
        self.assertEqual(summary["skipped_invalid_or_duplicate"], 1)

    def test_fixture_marker_and_flag_are_both_required(self):
        with self.assertRaisesRegex(DiscoveryError, "fixture"):
            normalize_metadata(self.raw, self.cfg)
        with self.assertRaisesRegex(DiscoveryError, "fixture"):
            normalize_metadata({"data": []}, self.cfg, fixture=True)

    def test_paging_and_limit_mark_partial_results(self):
        self.raw["paging"] = {"next": "https://evil.invalid/?access_token=do-not-follow"}
        _, summary = self.normalized()
        self.assertTrue(summary["truncation_suspected"])
        self.assertFalse(summary["pagination_followed"])
        self.raw.pop("paging")
        self.cfg["request_limit"] = 8
        _, summary = self.normalized()
        self.assertTrue(summary["truncation_suspected"])

    def test_sequences_with_no_motion_are_not_recommended(self):
        for image in self.raw["data"]:
            image["geometry"]["coordinates"] = [0, -.0001]
        images, summary = self.normalized()
        report = rank_candidates(self.plan, images, summary, self.cfg, fixture=True)
        self.assertFalse(report["buildings"][0]["review_groups"])

    def test_large_capture_gaps_do_not_form_a_fake_multiview_set(self):
        for i, image in enumerate(self.raw["data"]):
            image["captured_at"] = 1700000000000+i*100000
        images, summary = self.normalized()
        report = rank_candidates(self.plan, images, summary, self.cfg, fixture=True)
        self.assertFalse(report["buildings"][0]["review_groups"])

    def test_circular_bearing_spread(self):
        self.assertAlmostEqual(angle_spread([350, 0, 10]), 20)
        self.assertEqual(angle_spread([90]), 0)

    def test_bbox_and_config_safety_caps(self):
        validate_bbox([-119.814, 39.524, -119.811, 39.528])
        with self.assertRaises(DiscoveryError):
            validate_bbox([-120, 39, -119, 40])
        self.cfg["request_limit"] = 2001
        with self.assertRaisesRegex(DiscoveryError, "caps"):
            make_plan(self.targets, self.map, self.cfg)

    def test_bad_georeference_and_unknown_building_rejected(self):
        with self.assertRaisesRegex(DiscoveryError, "Unknown"):
            make_plan(self.targets, self.map, self.cfg, ["missing"])
        self.targets["georeference"]["origin_lon_lat"] = [1, 1]
        with self.assertRaisesRegex(DiscoveryError, "do not match"):
            make_plan(self.targets, self.map, self.cfg)

    def test_normalized_cache_roundtrip_preserves_metadata_and_truncation(self):
        self.raw["paging"] = {"next": "https://example.invalid/?access_token=secret"}
        images, summary = self.normalized()
        cache = dict(kind=FIXTURE_KIND, images=images, summary=summary)
        restored, restored_summary = normalize_metadata(cache, self.cfg, fixture=True)
        self.assertEqual(images, restored)
        self.assertTrue(restored_summary["truncation_suspected"])
        self.assertTrue(restored_summary["paging_observed"])

    def test_unreviewed_reported_license_is_retained_but_not_approved(self):
        self.raw["data"][0]["license"] = "Some dataset-specific license requiring review"
        images, _ = self.normalized()
        first = next(im for im in images if im["id"] == "fixture_image_01")
        self.assertIn("dataset-specific", first["reported_license"])
        self.assertIsNone(first["license"])
        self.assertFalse(first["permission_to_process"])

    def response(self, raw=None, content_type="application/json"):
        response = MagicMock()
        response.headers = Message()
        response.headers["Content-Type"] = content_type
        response.read.return_value = json.dumps(raw or {"data": []}).encode()
        opener = MagicMock()
        opener.return_value.__enter__.return_value = response
        return opener

    def test_http_uses_header_auth_and_only_the_official_metadata_endpoint(self):
        opener = self.response({"data": []})
        raw = fetch_metadata(self.plan, self.cfg, "TEST_TOKEN_ONLY", open_request=opener)
        self.assertEqual(raw, {"data": []})
        opener.assert_called_once()
        request = opener.call_args.args[0]
        self.assertTrue(request.full_url.startswith(API+"?"))
        self.assertNotIn("TEST_TOKEN_ONLY", request.full_url)
        self.assertNotIn("access_token", request.full_url)
        self.assertEqual(request.get_header("Authorization"), "OAuth TEST_TOKEN_ONLY")
        self.assertEqual(request.get_method(), "GET")
        self.assertNotIn("thumb_", request.full_url)

    def test_missing_token_makes_no_request(self):
        opener = self.response()
        with self.assertRaisesRegex(DiscoveryError, "not configured"):
            fetch_metadata(self.plan, self.cfg, "", open_request=opener)
        opener.assert_not_called()
        for invalid in ("token\r\ninjected-header", "non_ascii_\u2603"):
            with self.assertRaisesRegex(DiscoveryError, "invalid characters"):
                fetch_metadata(self.plan, self.cfg, invalid, open_request=opener)
        opener.assert_not_called()

    def test_redirect_handler_does_not_forward_authentication(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.invalid"))

    def test_http_errors_never_echo_response_or_token(self):
        for status in (302, 401, 403, 429, 502):
            opener = MagicMock(side_effect=HTTPError(
                "https://evil.invalid/?access_token=TEST_TOKEN_ONLY", status,
                "TEST_TOKEN_ONLY", {}, io.BytesIO(b"TEST_TOKEN_ONLY")))
            with self.assertRaises(DiscoveryError) as caught:
                fetch_metadata(self.plan, self.cfg, "TEST_TOKEN_ONLY", open_request=opener)
            self.assertNotIn("TEST_TOKEN_ONLY", str(caught.exception))
            self.assertNotIn("evil.invalid", str(caught.exception))
            opener.assert_called_once()

    def test_transport_errors_are_sanitized(self):
        opener = MagicMock(side_effect=URLError("TEST_TOKEN_ONLY"))
        with self.assertRaises(DiscoveryError) as caught:
            fetch_metadata(self.plan, self.cfg, "TEST_TOKEN_ONLY", open_request=opener)
        self.assertNotIn("TEST_TOKEN_ONLY", str(caught.exception))

    def test_non_json_api_error_and_oversized_response_rejected(self):
        with self.assertRaisesRegex(DiscoveryError, "non-JSON"):
            fetch_metadata(self.plan, self.cfg, "test", self.response(content_type="text/html"))
        with self.assertRaisesRegex(DiscoveryError, "API error"):
            fetch_metadata(self.plan, self.cfg, "test", self.response({"error": {"message": "test"}}))
        self.cfg["max_response_bytes"] = 5
        with self.assertRaisesRegex(DiscoveryError, "byte cap"):
            fetch_metadata(self.plan, self.cfg, "test", self.response({"data": []}))

    def args(self, folder):
        folder = Path(folder)
        return Namespace(config=ROOT / "config/mapillary.json",
                         map=ROOT / "examples/mapillary_fixture/map.json",
                         targets=ROOT / "examples/mapillary_fixture/targets.json",
                         output=folder / "out", building_id=None, allow_network=False,
                         input=ROOT / "examples/mapillary_fixture/metadata.json", fixture=True)

    def test_offline_outputs_redact_secret_and_never_approve_or_modify_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(tmp)
            raw = copy.deepcopy(self.raw)
            raw["paging"] = {"next": "https://evil.invalid/?access_token=TEST_TOKEN_ONLY"}
            raw["data"][0]["creator"]["username"] = "TEST_TOKEN_ONLY"
            raw["access_token"] = "TEST_TOKEN_ONLY"
            args.input = Path(tmp) / "input.json"
            write_json(args.input, raw)
            before = args.map.read_bytes()
            with patch.dict("os.environ", {"MAPILLARY_ACCESS_TOKEN": "TEST_TOKEN_ONLY"}), \
                    patch("tools.mapillary_discover.fetch_metadata") as network:
                report = run(args)
            network.assert_not_called()
            self.assertEqual(before, args.map.read_bytes())
            self.assertFalse(report["map_modified"])
            for path in args.output.iterdir():
                self.assertNotIn("TEST_TOKEN_ONLY", path.read_text(encoding="utf-8"))
                self.assertNotIn("evil.invalid", path.read_text(encoding="utf-8"))
            self.assertTrue((args.output / "review.md").exists())
            with self.assertRaisesRegex(DiscoveryError, "nonempty"):
                run(args)
            args.input = args.output / "metadata.json"
            args.output = Path(tmp) / "replayed"
            replayed = run(args)
            self.assertEqual(replayed["provenance"]["upstream_cache"]["input_kind"], FIXTURE_KIND)
            self.assertTrue(replayed["coverage_summary"]["truncation_suspected"])

    def test_plan_is_not_a_zero_coverage_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(tmp)
            args.input = None
            args.fixture = False
            with patch.dict("os.environ", {"MAPILLARY_ACCESS_TOKEN": ""}), \
                    patch("tools.mapillary_discover.fetch_metadata") as network:
                plan = run(args)
            network.assert_not_called()
            self.assertEqual(plan["status"], "PLANNED_NOT_QUERIED")
            self.assertFalse(plan["coverage_known"])
            self.assertEqual(plan["blocker"], "MAPILLARY_ACCESS_TOKEN_NOT_CONFIGURED")
            self.assertEqual([p.name for p in args.output.iterdir()], ["query_plan.json"])

    def test_live_queries_are_refused_for_synthetic_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(tmp)
            args.input = None
            args.fixture = False
            args.allow_network = True
            with patch("tools.mapillary_discover.fetch_metadata") as network:
                with self.assertRaisesRegex(DiscoveryError, "synthetic"):
                    run(args)
            network.assert_not_called()


if __name__ == "__main__":
    unittest.main()

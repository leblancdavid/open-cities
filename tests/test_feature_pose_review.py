from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

try:
    import cv2
    from tools.feature_pose_review import (
        analyze_matches, angle_degrees, error_stats, fit_pose, homography_error,
        pose_summary, resize_intrinsics, run, sampson_pixels, static_inputs,
        triangulation,
    )
except ImportError:
    cv2 = None

from tools.facade_depth_trial import sha256
from tools.reconstruct import read_json, write_json


def synthetic_scene(planar=False, count=160):
    rng = np.random.default_rng(42)
    points = np.column_stack((rng.uniform(-4, 4, count), rng.uniform(-2.5, 2.5, count),
                              np.full(count, 9) if planar else rng.uniform(6, 16, count)))
    k = np.array([[550, 0, 479.5], [0, 550, 269.5], [0, 0, 1.]])
    rotation = cv2.Rodrigues(np.array([0.01, 0.06, -0.005]))[0]
    translation = np.array([0.9, 0.025, 0.05])
    a = points @ k.T
    b = (points @ rotation.T+translation) @ k.T
    a, b = a[:, :2]/a[:, 2, None], b[:, :2]/b[:, 2, None]
    return points, a, b, k, rotation, translation


@unittest.skipIf(cv2 is None, "Optional OpenCV inference dependency is not installed.")
class FeaturePoseTests(unittest.TestCase):
    def test_resizing_uses_pixel_centers_and_roundtrip(self):
        k = np.array([[1000, 0, 959.5], [0, 1000, 539.5], [0, 0, 1.]])
        small = resize_intrinsics(k, (1920, 1080), (960, 540))
        np.testing.assert_allclose(small, [[500, 0, 479.5], [0, 500, 269.5], [0, 0, 1]])
        np.testing.assert_allclose(resize_intrinsics(small, (960, 540), (1920, 1080)), k)
        with self.assertRaises(ValueError):
            resize_intrinsics(np.zeros((3, 3)), (1920, 1080), (960, 540))

    def test_sampson_epipolar_and_degenerate_errors(self):
        f = np.array([[0, 0, 0], [0, 0, -1], [0, 1, 0.]])
        a = np.array([[10., 20], [30, 40]])
        b = np.array([[20., 20], [40, 40]])
        np.testing.assert_allclose(sampson_pixels(f, a, b), 0)
        b[0, 1] += 2
        self.assertAlmostEqual(sampson_pixels(f, a, b)[0], np.sqrt(2))
        self.assertTrue(np.isinf(sampson_pixels(np.zeros((3, 3)), a, b)).all())
        self.assertEqual(error_stats(np.full(3, np.inf), 1.5)["median_px"], None)

    def test_homography_forward_backward_transfer(self):
        a = np.array([[10., 20], [30, 40], [50, 80]])
        h = np.array([[1, 0, 15], [0, 1, -4], [0, 0, 1.]])
        b = a + [15, -4]
        np.testing.assert_allclose(homography_error(h, a, b), 0, atol=1e-12)
        self.assertEqual(error_stats(homography_error(h, a, b), 1.5)["inliers"], 3)

    def test_triangulation_camera_convention_positive_depth_and_parallax(self):
        points, a, b, k, r, t = synthetic_scene()
        result = triangulation(a, b, k, k, r, t)
        self.assertTrue(result["positive"].all())
        self.assertLess(result["reprojection"].max(), 1e-8)
        self.assertGreater(np.median(result["parallax"]), 1)
        wrong_sign = triangulation(a, b, k, k, r, -t)
        self.assertFalse(wrong_sign["positive"].any())

    def test_synthetic_relative_pose_and_held_out_recovery(self):
        _, a, b, k, r, t = synthetic_scene()
        train = np.arange(len(a)) % 4 != 0
        result = fit_pose(a, b, train, k, k)
        delta = result["rotation"] @ r.T
        degrees = np.degrees(np.arccos(np.clip((np.trace(delta)-1)/2, -1, 1)))
        self.assertLess(degrees, 1)
        self.assertLess(angle_degrees(result["translation"], t), 3)
        report = pose_summary(result, train)
        self.assertGreater(report["held_out_cheirality_fraction"], 0.95)
        self.assertLess(report["held_out_reprojection_median_px"], 0.2)

    def test_independent_holdout_never_certifies_calibration_or_scale(self):
        _, a, b, k, _, _ = synthetic_scene()
        report, arrays = analyze_matches(a, b, {"metadata": (k, k)}, (960, 540))
        self.assertEqual(report["train_count"]+report["held_out_count"], len(a))
        self.assertEqual(report["held_out_count"], 40)
        self.assertFalse(report["calibration_certified"])
        self.assertFalse(report["metric_scale_known"])
        self.assertEqual(int((~arrays["train"]).sum()), 40)
        repeated, second = analyze_matches(a, b, {"metadata": (k, k)}, (960, 540))
        np.testing.assert_array_equal(arrays["train"], second["train"])
        self.assertEqual(report["decision"], repeated["decision"])

    def test_planar_homography_dominance_blocks_pose_approval(self):
        _, a, b, k, _, _ = synthetic_scene(planar=True)
        report, _ = analyze_matches(a, b, {"metadata": (k, k)}, (960, 540))
        self.assertTrue(report["homography_dominance_warning"])
        self.assertFalse(report["metadata_pose_check_passed_heuristics"])
        with self.assertRaisesRegex(ValueError, "40"):
            analyze_matches(a[:20], b[:20], {"metadata": (k, k)}, (960, 540))

    def make_inputs(self, folder):
        images = []
        for ident in ("11", "12"):
            image = folder / f"{ident}.png"
            Image.new("RGB", (128, 96), "#778899").save(image)
            valid = folder / f"{ident}_valid.png"
            Image.new("L", (128, 96), 255).save(valid)
            images.append(dict(id=ident, file=image.name, sha256=sha256(image),
                               image_size=[128, 96], output_camera_type="pinhole",
                               output_distortion=[0, 0], valid_mask=valid.name,
                               creator=dict(username="synthetic_unit_test"),
                               source_url=f"https://example.invalid/{ident}",
                               output_intrinsics=[[70, 0, 63.5], [0, 70, 47.5], [0, 0, 1]]))
        capture, annotations = folder / "capture.json", folder / "regions.json"
        write_json(capture, dict(kind="OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION",
                                 images=images, processing_scope="Synthetic unit-test fixture",
                                 license_basis=dict(license="Synthetic test data")))
        write_json(annotations, dict(kind="HAND_REVIEWED_STATIC_FEATURE_REGIONS",
                                     undistortion_sha256=sha256(capture), images=[
                                         dict(id=i, exclude_polygons=[[[20, 20], [40, 20], [40, 40], [20, 40]]])
                                         for i in ("11", "12")]))
        return capture, annotations

    def test_acknowledgement_and_provenance_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_inputs(folder)
            with self.assertRaisesRegex(ValueError, "allow-local"):
                static_inputs(capture, annotations, None, False)
            notes = read_json(annotations)
            notes["undistortion_sha256"] = "wrong"
            write_json(annotations, notes)
            with self.assertRaisesRegex(ValueError, "match"):
                static_inputs(capture, annotations, None, True)
            notes["undistortion_sha256"] = sha256(capture)
            write_json(annotations, notes)
            Image.new("RGB", (128, 96), "red").save(folder / "11.png")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                static_inputs(capture, annotations, None, True)

    def test_static_masks_exclusion_and_invalid_polygon(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_inputs(folder)
            _, prepared = static_inputs(capture, annotations, None, True)
            self.assertEqual(prepared[0]["mask"][30, 30], 0)
            self.assertEqual(prepared[0]["mask"][70, 70], 255)
            notes = read_json(annotations)
            notes["images"][0]["exclude_polygons"][0][0] = [999, 0]
            write_json(annotations, notes)
            with self.assertRaisesRegex(ValueError, "outside"):
                static_inputs(capture, annotations, None, True)

    def test_invalid_optional_depth_comparison_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_inputs(folder)
            depth = folder / "depth.json"
            write_json(depth, {})
            with self.assertRaisesRegex(ValueError, "Depth comparison"):
                static_inputs(capture, annotations, depth, True)

    def test_low_match_review_completes_without_pose_or_false_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_inputs(folder)
            before = {p: p.read_bytes() for p in folder.iterdir()}
            points = np.column_stack((np.arange(11)+50., np.full(11, 70.)))
            with patch("tools.feature_pose_review.extract_matches",
                       return_value=(points, points+1, dict(filtered_match_count=11))):
                report = run(capture, annotations, None, folder / "out", True)
            self.assertEqual(report["geometry"]["decision"], "INSUFFICIENT_MATCHES_NO_POSE_ESTIMATED")
            self.assertFalse(report["geometry"]["calibration_certified"])
            self.assertFalse(report["inference_ran"])
            self.assertFalse(report["permission_to_integrate_with_map"])
            self.assertTrue((folder / "out/feature_matches.jpg").exists())
            self.assertEqual(report["geometry"]["candidates"], {})
            for path, data in before.items():
                self.assertEqual(path.read_bytes(), data)
            with self.assertRaisesRegex(ValueError, "empty"):
                run(capture, annotations, None, folder / "out", True)

    def test_focal_sensitivity_does_not_silently_select_a_calibration(self):
        _, a, b, k, _, _ = synthetic_scene()
        wider = k.copy()
        wider[0, 0] *= 1.3
        wider[1, 1] *= 1.3
        report, _ = analyze_matches(a, b, {"metadata": (k, k), "metadata_focal_1.3": (wider, wider)}, (960, 540))
        self.assertIn("focal_identifiability_warning", report)
        self.assertFalse(report["calibration_certified"])
        self.assertNotIn("best_calibration", report)


if __name__ == "__main__":
    unittest.main()

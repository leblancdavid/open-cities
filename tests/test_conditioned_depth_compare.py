from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

try:
    import cv2
    from tools.conditioned_depth_compare import (
        baseline_length, conditioning_intrinsics, depth_correspondence, evaluate,
        impose_two_view_cameras, load_inputs, resize_points, run, sample_bilinear,
    )
except ImportError:
    cv2 = None

from tools.facade_depth_trial import sha256
from tools.reconstruct import read_json, write_json


def arrays(depth=3, baseline=0.2):
    k = np.array([[80, 0, 63.5], [0, 80, 47.5], [0, 0, 1]], dtype=np.float32)
    ext = np.stack([np.column_stack((np.eye(3), np.zeros(3)))]*2).astype(np.float32)
    ext[1, 0, 3] = -baseline
    return dict(depth=np.full((2, 96, 128), depth, dtype=np.float32),
                confidence=np.full((2, 96, 128), 3, dtype=np.float32),
                intrinsics=np.stack([k, k]), extrinsics=ext,
                rgb=np.full((2, 96, 128, 3), 120, dtype=np.uint8))


@unittest.skipIf(cv2 is None, "Optional OpenCV inference dependency is not installed.")
class ConditionedDepthTests(unittest.TestCase):
    def test_resize_compensation_realizes_pixel_center_correct_k(self):
        k = np.stack([[[1087, 0, 959.5], [0, 1087, 539.5], [0, 0, 1.]]]*2)
        original = k.copy()
        api, desired = conditioning_intrinsics(k, (1920, 1080), (336, 196))
        scaled = api.copy()
        scaled[:, 0] *= 336/1920
        scaled[:, 1] *= 196/1080
        np.testing.assert_allclose(scaled, desired)
        self.assertAlmostEqual(desired[0, 0, 2], 167.5)
        self.assertAlmostEqual(desired[0, 1, 2], 97.5)
        np.testing.assert_array_equal(k, original)

    def test_point_resize_roundtrip_uses_half_pixel_centers(self):
        p = np.array([[0., 0], [959.5, 539.5], [1919, 1079]])
        q = resize_points(p, (1920, 1080), (336, 196))
        np.testing.assert_allclose(q[1], [167.5, 97.5])
        np.testing.assert_allclose(resize_points(q, (336, 196), (1920, 1080)), p, atol=1e-10)

    def test_bilinear_sampling_and_invalid_points(self):
        image = np.array([[0., 10], [20, 30]])
        values, valid = sample_bilinear(image, np.array([[0.5, 0.5], [1, 1], [-1, 0], [np.nan, 0]]))
        np.testing.assert_array_equal(valid, [True, True, False, False])
        np.testing.assert_allclose(values[:2], [15, 30])
        self.assertTrue(np.isnan(values[2:]).all())

    def test_two_center_adapter_preserves_raw_predictions_and_imposes_only_scale(self):
        raw = arrays(depth=2, baseline=0.4)
        before = {key: value.copy() for key, value in raw.items()}
        poses = np.stack([np.eye(4), np.eye(4)])
        poses[1, 0, 3] = -1
        output, info = impose_two_view_cameras(raw, poses, raw["intrinsics"])
        self.assertAlmostEqual(info["depth_multiplier"], 2.5, places=5)
        np.testing.assert_allclose(output["depth"], 5, rtol=1e-6)
        np.testing.assert_array_equal(output["network_depth"], raw["depth"])
        np.testing.assert_array_equal(output["network_extrinsics"], raw["extrinsics"])
        np.testing.assert_allclose(output["extrinsics"], poses[:, :3])
        for key in raw:
            np.testing.assert_array_equal(raw[key], before[key])

    def test_zero_baseline_is_rejected_not_invented(self):
        with self.assertRaisesRegex(ValueError, "Degenerate"):
            baseline_length(arrays(baseline=0)["extrinsics"])

    def test_predicted_depth_projects_known_feature_correspondences(self):
        data = arrays()
        p = np.array([[40., 30], [70, 60], [100, 70]])
        q = p + [-80*0.2/3, 0]
        for source, target in ((0, 1), (1, 0)):
            result = depth_correspondence(data, p, q, (128, 96), source, target)
            self.assertTrue(result["valid"].all())
            np.testing.assert_allclose(result["reprojection_px"], 0, atol=1e-5)
            np.testing.assert_allclose(result["relative_depth_discrepancy"], 0, atol=1e-7)

    def test_wrong_depth_does_not_get_replaced_with_triangulated_ground_truth(self):
        data = arrays()
        data["depth"][0] = 6
        p = np.array([[40., 30], [70, 60], [100, 70]])
        q = p + [-80*0.2/3, 0]
        result = depth_correspondence(data, p, q, (128, 96), 0, 1)
        np.testing.assert_allclose(result["reprojection_px"], 80*0.2/6, atol=1e-5)
        np.testing.assert_allclose(result["relative_depth_discrepancy"], 0.5, atol=1e-7)

    def test_evaluation_holds_the_same_test_set_for_all_variants(self):
        data = arrays()
        p = np.column_stack((np.linspace(40, 100, 20), np.full(20, 50.)))
        matches = dict(points0=p, points1=p+[-80*0.2/3, 0],
                       train=np.arange(20) < 10, fundamental_sampson_px=np.zeros(20))
        matches["fundamental_sampson_px"][-1] = 100
        report, _ = evaluate(dict(unconditioned=data, camera_override_control=data, pose_conditioned=data),
                             matches, (128, 96), 1.5)
        for name, directions in report.items():
            for direction in directions:
                self.assertEqual(direction["all_held_out"]["selected_match_count"], 10)
                self.assertEqual(direction["frozen_f_held_out_inliers"]["selected_match_count"], 9)
                self.assertLess(direction["all_held_out"]["depth_reprojection_median_px"], 1e-5)

    def make_inputs(self, folder):
        images = []
        k = [[80., 0, 63.5], [0, 80, 47.5], [0, 0, 1]]
        for ident in ("11", "12"):
            path, mask = folder / (ident+".png"), folder / (ident+"_valid.png")
            Image.new("RGB", (128, 96), "gray").save(path)
            Image.new("L", (128, 96), 255).save(mask)
            images.append(dict(id=ident, file=path.name, sha256=sha256(path), valid_mask=mask.name,
                               image_size=[128, 96], output_camera_type="pinhole", output_distortion=[0, 0],
                               output_intrinsics=k, source_url=f"https://example.invalid/{ident}",
                               creator=dict(username="synthetic_unit_test")))
        capture = folder / "undistortion.json"
        write_json(capture, dict(kind="OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION",
                                 images=images, license_basis=dict(license="synthetic fixture")))
        points = np.column_stack((np.linspace(40, 100, 40), np.linspace(25, 70, 40)))
        np.savez_compressed(folder / "matches.npz", points0=points, points1=points+[-80/3, 0],
                            train=np.arange(40) < 30, fundamental_sampson_px=np.zeros(40))
        review = folder / "pose_review.json"
        write_json(review, dict(kind="REAL_IMAGE_FEATURE_POSE_REVIEW_NOT_CALIBRATION_CERTIFICATION",
                                input_record_sha256=sha256(capture), images=images,
                                settings=dict(feature_width=128, ransac_threshold_px=1.5),
                                matches_sha256=sha256(folder / "matches.npz"),
                                geometry=dict(metadata_pose_check_passed_heuristics=True, match_count=40,
                                              train_count=30, held_out_count=10, focal_identifiability_warning=True,
                                              candidates=dict(metadata=dict(intrinsics=[k, k],
                                                  rotation_world0_to_camera1=np.eye(3).tolist(),
                                                  translation_world0_to_camera1_unit_baseline=[-1., 0, 0])))))
        return capture, review

    def mock_runner(self, paths, cfg, k, poses):
        raw = arrays(depth=2, baseline=0.4)
        conditioned, _ = impose_two_view_cameras(raw, poses, k)
        return dict(unconditioned=raw, pose_conditioned=conditioned), dict(kind="SYNTHETIC_TEST_NOT_REAL_MODEL"), k, k

    def test_acknowledgement_low_support_and_hash_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, review = self.make_inputs(folder)
            with self.assertRaisesRegex(ValueError, "allow-local"):
                load_inputs(capture, review, False)
            r = read_json(review)
            r["geometry"]["metadata_pose_check_passed_heuristics"] = False
            write_json(review, r)
            with self.assertRaisesRegex(ValueError, "Insufficient"):
                load_inputs(capture, review, True)
            r["geometry"]["metadata_pose_check_passed_heuristics"] = True
            write_json(review, r)
            Image.new("RGB", (128, 96), "red").save(folder / "11.png")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                load_inputs(capture, review, True)

    def test_mock_pipeline_keeps_control_raw_arrays_sources_and_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, review = self.make_inputs(folder)
            before = {p: p.read_bytes() for p in folder.iterdir()}
            output = folder / "out"
            result = run(capture, review, output, True, runner=self.mock_runner)
            self.assertFalse(result["calibration_certified"])
            self.assertFalse(result["metric_scale_known"])
            self.assertFalse(result["permission_to_integrate_with_map"])
            self.assertFalse(result["redistribution_approved"])
            self.assertEqual(len(result["diagnostics"]), 3)
            self.assertTrue((output / "camera_override_control.npz").exists())
            self.assertTrue((output / "held_out_depth_reprojection.jpg").exists())
            for path, data in before.items():
                self.assertEqual(path.read_bytes(), data)
            with self.assertRaisesRegex(ValueError, "empty"):
                run(capture, review, output, True, runner=self.mock_runner)

    def test_camera_contract_failure_keeps_run_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, review = self.make_inputs(folder)
            def bad(*args):
                phases, runtime, api, desired = self.mock_runner(*args)
                phases["pose_conditioned"]["intrinsics"][0, 0, 0] += 10
                return phases, runtime, api, desired
            output = folder / "out"
            with self.assertRaisesRegex(ValueError, "contract changed"):
                run(capture, review, output, True, runner=bad)
            self.assertEqual(read_json(output / "conditioned_depth.json")["status"], "IN_PROGRESS")
            self.assertFalse((output / "pose_conditioned.npz").exists())


if __name__ == "__main__":
    unittest.main()

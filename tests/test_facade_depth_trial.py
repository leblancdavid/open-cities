from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import numpy as np
from PIL import Image

from tools.facade_depth_trial import (
    camera_reference_comparison, cross_view, plane_diagnostic, prepare_inputs,
    run, sha256, validate_prediction, wall_cloud,
)
from tools.reconstruct import read_json, write_json


def prediction(h=28, w=42):
    k = np.array([[30, 0, (w-1)/2], [0, 30, (h-1)/2], [0, 0, 1]], dtype=np.float32)
    ext = np.column_stack((np.eye(3), np.zeros(3))).astype(np.float32)
    arrays = dict(depth=np.full((2, h, w), 2, dtype=np.float32),
                  confidence=np.full((2, h, w), 3, dtype=np.float32),
                  intrinsics=np.stack([k, k]), extrinsics=np.stack([ext, ext]),
                  rgb=np.full((2, h, w, 3), 120, dtype=np.uint8))
    arrays["extrinsics"][1, 0, 3] = -0.2
    return arrays


class FacadeTrialTests(unittest.TestCase):
    def make_input(self, folder):
        images = []
        for ident in ("11", "12"):
            path = folder / f"{ident}.png"
            Image.new("RGB", (84, 56), "gray").save(path)
            valid = folder / f"{ident}_valid.png"
            Image.new("L", (84, 56), 255).save(valid)
            images.append(dict(id=ident, file=path.name, sha256=sha256(path),
                               source_sha256="synthetic-test-original-hash",
                               source_url=f"https://example.invalid/{ident}",
                               creator=dict(username="synthetic_test_fixture"),
                               image_size=[84, 56], valid_mask=valid.name,
                               output_camera_type="pinhole", output_distortion=[0, 0],
                               output_intrinsics=[[60, 0, 41.5], [0, 60, 27.5], [0, 0, 1]]))
        capture = folder / "undistortion.json"
        write_json(capture, dict(kind="OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION",
                                 images=images, permission_to_reconstruct=False,
                                 processing_scope="test-only fixture",
                                 license_basis=dict(license="synthetic unit-test fixture")))
        annotations = folder / "annotations.json"
        write_json(annotations, dict(kind="HAND_ANNOTATED_RECTIFIED_WALL_REVIEW",
                                     undistortion_sha256=sha256(capture), images=[
                                         dict(id=i, opaque_wall_polygons=[
                                             [[15, 10], [60, 10], [60, 45], [15, 45]]])
                                         for i in ("11", "12")]))
        return capture, annotations

    def test_explicit_acknowledgement_required_before_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            runner = Mock()
            with self.assertRaisesRegex(ValueError, "allow-local-inference"):
                run(capture, annotations, folder / "out", runner=runner)
            runner.assert_not_called()
            self.assertFalse((folder / "out").exists())

    def test_provenance_and_corrected_image_hash_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            notes = read_json(annotations)
            notes["undistortion_sha256"] = "bad"
            write_json(annotations, notes)
            with self.assertRaisesRegex(ValueError, "match"):
                prepare_inputs(capture, annotations, True)
            notes["undistortion_sha256"] = sha256(capture)
            write_json(annotations, notes)
            Image.new("RGB", (84, 56), "red").save(folder / "11.png")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                prepare_inputs(capture, annotations, True)

    def test_wall_annotations_and_invalid_sampling_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            valid = Image.new("L", (84, 56), 255)
            for x in range(30, 40):
                for y in range(56):
                    valid.putpixel((x, y), 0)
            valid.save(folder / "11_valid.png")
            _, _, prepared = prepare_inputs(capture, annotations, True)
            mask = np.asarray(prepared[0]["mask"])
            self.assertEqual(mask[20, 20], 1)
            self.assertEqual(mask[20, 35], 0)
            self.assertEqual(mask[2, 2], 0)
            notes = read_json(annotations)
            notes["images"][0]["opaque_wall_polygons"][0][0] = [-1, 10]
            write_json(annotations, notes)
            with self.assertRaisesRegex(ValueError, "outside"):
                prepare_inputs(capture, annotations, True)

    def test_duplicate_views_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            notes = read_json(annotations)
            notes["images"][1]["id"] = "11"
            write_json(annotations, notes)
            with self.assertRaisesRegex(ValueError, "distinct"):
                prepare_inputs(capture, annotations, True)

    def test_prediction_shape_finite_and_camera_checks(self):
        validate_prediction(prediction(), 2)
        for key, index, value in (("depth", (0, 0, 0), 0),
                                   ("confidence", (0, 0, 0), np.nan),
                                   ("intrinsics", (0, 0, 0), 0),
                                   ("extrinsics", (0, 0, 0), -1)):
            arrays = prediction()
            arrays[key][index] = value
            with self.assertRaises(ValueError):
                validate_prediction(arrays, 2)
        arrays = prediction()
        arrays["confidence"] = arrays["confidence"][:1]
        with self.assertRaisesRegex(ValueError, "shape"):
            validate_prediction(arrays, 2)

    def test_wall_cloud_and_single_plane_in_arbitrary_scale(self):
        arrays = prediction()
        cloud = wall_cloud(arrays["depth"][0], arrays["intrinsics"][0], np.ones((28, 42), dtype=bool))
        self.assertEqual(cloud.shape, (28*42, 3))
        np.testing.assert_allclose(cloud[:, 2], 2)
        self.assertLess(plane_diagnostic(cloud)["plane_rms_over_median_z"], 1e-12)
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            plane_diagnostic(cloud[:5])

    def test_cross_view_translation_uses_world_to_camera_convention(self):
        arrays = prediction(h=20, w=30)
        masks = np.ones((2, 20, 30), dtype=bool)
        # fx=30, tx=-0.2, z=2 => x shifts left by 3 target pixels.
        for source, target in ((0, 1), (1, 0)):
            result = cross_view(arrays, masks, source, target)
            self.assertEqual(result["projected_inside_target_wall"], 20*27)
            self.assertAlmostEqual(result["relative_depth_discrepancy_median"], 0)
        masks[1] = False
        result = cross_view(arrays, masks, 0, 1)
        self.assertEqual(result["projected_inside_target_wall"], 0)
        self.assertNotIn("relative_depth_discrepancy_median", result)

    def test_reference_intrinsics_scaled_without_overwriting_predictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            _, _, prepared = prepare_inputs(capture, annotations, True)
            arrays = prediction()
            before = arrays["intrinsics"].copy()
            result = camera_reference_comparison(prepared, arrays)
            self.assertAlmostEqual(result[0]["relative_fx_difference"], 0)
            np.testing.assert_allclose(result[0]["reference_intrinsics_at_process_resolution"],
                                       [[30, 0, 20.75], [0, 30, 13.75], [0, 0, 1]])
            np.testing.assert_array_equal(arrays["intrinsics"], before)

    def test_mocked_pipeline_keeps_scope_sources_and_outputs_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            before = {p: p.read_bytes() for p in folder.iterdir()}
            runner = Mock(return_value=(prediction(), dict(kind="SYNTHETIC_UNIT_TEST_OUTPUT_NOT_REAL_INFERENCE")))
            out = folder / "out"
            result = run(capture, annotations, out, True, runner=runner)
            runner.assert_called_once()
            self.assertFalse(result["permission_to_integrate_with_map"])
            self.assertFalse(result["redistribution_approved"])
            self.assertFalse(result["metric_scale_known"])
            self.assertFalse(result["source_permission_to_reconstruct"])
            self.assertFalse(result["network_used"])
            self.assertTrue((out / "depth_review.jpg").exists())
            self.assertTrue((out / "prediction.npz").exists())
            self.assertFalse(list(out.glob("*.gltf")))
            for path, data in before.items():
                self.assertEqual(path.read_bytes(), data)
            with self.assertRaisesRegex(ValueError, "empty"):
                run(capture, annotations, out, True, runner=runner)

    def test_invalid_prediction_keeps_run_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture, annotations = self.make_input(folder)
            arrays = prediction()
            arrays["depth"][0, 0, 0] = -1
            out = folder / "out"
            with self.assertRaisesRegex(ValueError, "positive"):
                run(capture, annotations, out, True,
                    runner=Mock(return_value=(arrays, dict(kind="synthetic"))))
            self.assertEqual(read_json(out / "depth_trial.json")["status"], "IN_PROGRESS")
            self.assertFalse((out / "prediction.npz").exists())


if __name__ == "__main__":
    unittest.main()

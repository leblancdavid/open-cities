import hashlib
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from tools.reconstruct import read_json, write_json
from tools.undistort_review import bilinear, intrinsics, line_rms, parameters, run, sample_map, undistort_points


class UndistortTests(unittest.TestCase):
    def test_opensfm_intrinsics_use_max_dimension_and_pixel_centers(self):
        np.testing.assert_allclose(intrinsics((100, 60), 0.6),
                                   [[60, 0, 49.5], [0, 60, 29.5], [0, 0, 1]])
        np.testing.assert_allclose(intrinsics((60, 100), 0.6),
                                   [[60, 0, 29.5], [0, 60, 49.5], [0, 0, 1]])

    def test_zero_distortion_is_exact_identity_including_boundaries(self):
        for size in ((64, 40), (41, 63)):
            sx, sy, valid, _ = sample_map(size, [0.6, 0, 0])
            yy, xx = np.mgrid[:size[1], :size[0]]
            np.testing.assert_allclose(sx, xx, atol=1e-12)
            np.testing.assert_allclose(sy, yy, atol=1e-12)
            self.assertTrue(valid.all())
            rgb = np.random.default_rng(7).integers(0, 256, (*xx.shape, 3), dtype=np.uint8)
            np.testing.assert_array_equal(bilinear(rgb, sx, sy, valid), rgb)

    def test_known_ray_matches_forward_radial_projection(self):
        sx, sy, _, k = sample_map((101, 61), [0.6, -0.32, 0.085])
        # Output at pixel (80, 40) -> pinhole ray (x,y,1), then OpenSfM projection.
        x, y = 30 / 60.6, 10 / 60.6
        r2 = x*x + y*y
        d = 1 - 0.32*r2 + 0.085*r2*r2
        self.assertAlmostEqual(sx[40, 80], 50 + 60.6*d*x)
        self.assertAlmostEqual(sy[40, 80], 30 + 60.6*d*y)
        np.testing.assert_allclose(k, intrinsics((101, 61), 0.6))

    def test_barrel_model_samples_toward_center(self):
        sx, sy, valid, _ = sample_map((101, 61), [0.6, -0.32, 0.085])
        self.assertGreater(sx[30, 0], 0)
        self.assertLess(sx[30, 100], 100)
        self.assertAlmostEqual(sx[30, 50], 50)
        self.assertAlmostEqual(sy[30, 50], 30)
        self.assertTrue(valid.all())

    def test_focal_scale_is_recorded_in_actual_ray_mapping(self):
        sx, sy, _, k = sample_map((101, 61), [0.6, 0, 0], 2)
        self.assertAlmostEqual(sx[30, 100], 75)
        self.assertAlmostEqual(sy[60, 50], 45)
        self.assertAlmostEqual(k[0, 0], 121.2)

    def test_bilinear_subpixel_and_invalid_black_mask(self):
        rgb = np.array([[[0]*3, [100]*3], [[100]*3, [200]*3]], dtype=np.uint8)
        np.testing.assert_array_equal(
            bilinear(rgb, np.array([[0.5, 3]]), np.array([[0.5, 3]]), np.array([[True, False]])),
            [[[100]*3, [0]*3]])

    def test_point_inverse_recovers_known_straight_line(self):
        size, values = (101, 61), [0.6, -0.32, 0.085]
        original_line = np.column_stack((np.linspace(5, 95, 15), np.full(15, 45)))
        k = intrinsics(size, 0.6)
        xy = (original_line-k[:2, 2])/k[0, 0]
        r2 = (xy*xy).sum(axis=1)
        distorted = xy*(1-0.32*r2+0.085*r2*r2)[:, None]*k[0, 0]+k[:2, 2]
        restored = undistort_points(distorted, size, values)
        np.testing.assert_allclose(restored, original_line, atol=1e-10)
        self.assertGreater(line_rms(distorted), 0.1)
        self.assertLess(line_rms(restored), 1e-10)
        np.testing.assert_allclose(undistort_points([[50, 30]], size, values), [[50, 30]])

    def test_line_diagnostic_rejects_degenerate_samples(self):
        for points in ([[1, 2]], [[1, 2]]*3, [[1, 2], [3, 4], [5, float("nan")]]):
            with self.assertRaises(ValueError):
                line_rms(points)
        with self.assertRaisesRegex(ValueError, "domain"):
            undistort_points([[10000, 10000]], (101, 61), [0.6, -0.32, 0.085])

    def test_invalid_calibration_and_folds_rejected(self):
        for value in (None, [1, 2], [True, 0, 0], [0, 0, 0], [0.6, float("nan"), 0]):
            with self.assertRaises(ValueError):
                parameters(value)
        for scale in (0.1, 3, float("nan")):
            with self.assertRaises(ValueError):
                sample_map((100, 60), [0.6, 0, 0], scale)
        with self.assertRaisesRegex(ValueError, "folds"):
            sample_map((100, 60), [0.6, -2, 0])
        with self.assertRaisesRegex(ValueError, "pixel cap"):
            sample_map((10000, 10000), [0.6, 0, 0])

    def make_capture(self, folder):
        images = []
        for ident in ("11", "12"):
            path = folder / f"{ident}.png"
            Image.new("RGB", (64, 40), "#6688aa").save(path)
            images.append(dict(id=ident, file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                               camera_type="perspective", is_pano=False, exif_orientation=1,
                               api_camera_parameters=[0.6, -0.32, 0.085],
                               width=64, height=40, downloaded_size=[64, 40],
                               creator=dict(username="test_fixture"), source_url=f"https://example.invalid/{ident}"))
        path = folder / "review_capture.json"
        write_json(path, dict(kind="PRIVATE_MAPILLARY_IMAGE_REVIEW_NOT_PROCESSING_APPROVAL",
                             images=images, permission_to_process=False,
                             license_basis=dict(license="synthetic test data")))
        return path

    def test_offline_run_preserves_source_gates_and_outputs_intrinsics(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture = self.make_capture(folder)
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            out = folder / "out"
            result = run(capture, out, ["11", "12"], True)
            self.assertFalse(result["network_used"])
            self.assertFalse(result["source_permission_to_process"])
            self.assertFalse(result["permission_to_reconstruct"])
            self.assertFalse(result["calibration_empirically_validated"])
            self.assertTrue((out / "comparison_sheet.jpg").exists())
            for im in result["images"]:
                self.assertEqual(im["valid_pixel_fraction"], 1)
                np.testing.assert_allclose(im["output_intrinsics"], intrinsics((64, 40), 0.6))
                self.assertEqual(hashlib.sha256((out / im["file"]).read_bytes()).hexdigest(), im["sha256"])
            for name, data in before.items():
                self.assertEqual((folder / name).read_bytes(), data)
            with self.assertRaisesRegex(ValueError, "empty"):
                run(capture, out, ["11", "12"], True)

    def test_acknowledgement_hash_size_and_orientation_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture = self.make_capture(folder)
            out = folder / "out"
            with self.assertRaisesRegex(ValueError, "allow-local-review"):
                run(capture, out, ["11", "12"])
            self.assertFalse(out.exists())
            for key, value, error in (("exif_orientation", 6, "orientation"),
                                      ("width", 100, "Original-size"),
                                      ("sha256", "bad", "hash mismatch"),
                                      ("camera_type", "fisheye", "perspective"),
                                      ("file", "../outside.png", "outside capture")):
                record = read_json(capture)
                record["images"][0][key] = value
                modified = folder / "modified.json"
                write_json(modified, record)
                with self.assertRaisesRegex(ValueError, error):
                    run(modified, out, ["11", "12"], True)
                self.assertFalse(out.exists())

    def test_selection_restrictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            capture = self.make_capture(folder)
            for ids in (["11"], ["11", "11"], ["11", "999"], ["11", "../file"]):
                with self.assertRaises(ValueError):
                    run(capture, folder / "out", ids, True)


if __name__ == "__main__":
    unittest.main()

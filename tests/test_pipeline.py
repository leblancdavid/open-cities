import base64
import tempfile
import unittest
from pathlib import Path

import numpy as np

from tools.make_fixture import make_fixture
from tools.reconstruct import (ROOT, load_manifest, make_geometry, read_json, run,
                               resolve_scale, write_json)


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.capture = cls.root / "fixture"
        cls.config = read_json(ROOT / "config/corner.json")
        make_fixture(cls.capture)
        cls.report = run(cls.capture, cls.root / "out", cls.config)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_dimensions_orientation_and_quality(self):
        report = self.report
        self.assertAlmostEqual(report["height_m"], 9, delta=.3)
        self.assertAlmostEqual(report["footprint"][1][0], 14, delta=.4)
        self.assertAlmostEqual(report["footprint"][3][2], 12, delta=.4)
        self.assertAlmostEqual(np.linalg.det(report["source_to_export_basis"]), 1, places=5)
        for quality in report["quality"].values():
            self.assertFalse(quality["weak"])
            self.assertLess(quality["residual_rms_m"], .04)
        self.assertFalse(report["provenance"]["model_ran"])

    def test_gltf_valid_binary_and_low_poly(self):
        gltf = read_json(self.root / "out/corner.gltf")
        binary = base64.b64decode(gltf["buffers"][0]["uri"].split(",")[1])
        self.assertEqual(len(binary), gltf["buffers"][0]["byteLength"])
        self.assertEqual(len(gltf["meshes"]), 6)
        for view in gltf["bufferViews"]:
            self.assertEqual(view["byteOffset"] % 4, 0)
            self.assertLessEqual(view["byteOffset"] + view["byteLength"], len(binary))
        self.assertTrue((self.root / "out/source_manifest.json").exists())
        self.assertEqual(read_json(self.capture / "manifest.json"),
                         read_json(self.root / "out/source_manifest.json"))

    def test_changed_fixture_changes_geometry_and_color(self):
        # Controlled synthetic sensitivity test, NOT a real-image AI experiment.
        capture = self.root / "changed"
        make_fixture(capture, width=20, color=(70, 140, 190))
        report = run(capture, self.root / "changed_out", self.config)
        self.assertGreater(report["footprint"][1][0], self.report["footprint"][1][0] + 4)
        original = read_json(self.root / "out/corner.gltf")["materials"][0]
        changed = read_json(self.root / "changed_out/corner.gltf")["materials"][0]
        self.assertNotEqual(original, changed)

    def test_scale(self):
        manifest = load_manifest(self.capture)
        manifest["scale_reference"]["meters"] *= 2
        with np.load(self.capture / "geometry_fixture.npz") as arrays:
            _, report = make_geometry(arrays, manifest, self.config)
        self.assertAlmostEqual(report["height_m"], 2 * self.report["height_m"], delta=.05)

    def test_pixel_endpoint_scale(self):
        manifest = load_manifest(self.capture)
        with np.load(self.capture / "geometry_fixture.npz") as arrays:
            # Choose two visible front-wall pixels and recover their exact noisy
            # world-space distance independently; demand a 2x measured scale.
            ys, xs = np.where(arrays["labels"][0] == 2)
            endpoints = [(int(xs[20]), int(ys[20])), (int(xs[-20]), int(ys[-20]))]
            world = []
            e = arrays["extrinsics"][0]
            k = arrays["intrinsics"][0]
            for x, y in endpoints:
                camera = np.linalg.solve(k, [x, y, 1]) * arrays["depth"][0, y, x]
                world.append(np.linalg.solve(e[:3, :3], camera - e[:3, 3]))
            manifest["source_type"] = "local_permission"
            manifest["scale_reference"] = dict(
                meters=float(2 * np.linalg.norm(world[1] - world[0])),
                endpoints=[["fixture_0", x, y] for x, y in endpoints])
            factor, status = resolve_scale(arrays, manifest, self.config)
            # Simulate 2x larger originals resized to these prediction pixels.
            manifest["images"][0]["image_size"] = [640, 480]
            manifest["scale_reference"]["endpoints"] = [
                ["fixture_0", 2*x, 2*y] for x, y in endpoints]
            resized_factor, _ = resolve_scale(arrays, manifest, self.config)
        self.assertAlmostEqual(factor, 2, places=5)
        self.assertAlmostEqual(resized_factor, 2, places=5)
        self.assertEqual(status, "measured reference")

    def test_missing_reference_is_explicit(self):
        manifest = load_manifest(self.capture)
        del manifest["scale_reference"]
        with np.load(self.capture / "geometry_fixture.npz") as arrays:
            _, report = make_geometry(arrays, manifest, self.config)
        self.assertIn("UNRESOLVED", report["scale_status"])

    def test_no_permissions_rejected(self):
        capture = self.root / "denied"
        make_fixture(capture)
        manifest = read_json(capture / "manifest.json")
        manifest["images"][0]["permission_to_process"] = False
        write_json(capture / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "Permission"):
            load_manifest(capture)

    def test_inadequate_geometry_rejected(self):
        manifest = load_manifest(self.capture)
        with np.load(self.capture / "geometry_fixture.npz") as data:
            arrays = dict(data)
        arrays["labels"] = np.where(arrays["labels"] == 3, 0, arrays["labels"])
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            make_geometry(arrays, manifest, self.config)


if __name__ == "__main__":
    unittest.main()

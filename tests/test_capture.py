import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from tools.make_fixture import make_fixture
from tools.reconstruct import load_manifest, read_json, write_json


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        make_fixture(self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reject_wrong_mask_values(self):
        Image.new("L", (320, 240), 255).save(self.folder / "mask_0.png")
        with self.assertRaisesRegex(ValueError, "invalid labels"):
            load_manifest(self.folder)

    def test_reject_path_traversal(self):
        manifest = read_json(self.folder / "manifest.json")
        manifest["images"][0]["file"] = "../outside.jpg"
        write_json(self.folder / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "outside capture"):
            load_manifest(self.folder)

    def test_reject_wrong_image_dimensions(self):
        manifest = read_json(self.folder / "manifest.json")
        manifest["images"][0]["image_size"] = [10, 10]
        write_json(self.folder / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "original pixels"):
            load_manifest(self.folder)

    def test_reject_uncalibrated_pose(self):
        manifest = read_json(self.folder / "manifest.json")
        matrix = np.eye(4)
        matrix[0, 0] = 2
        manifest["images"][0]["extrinsics"] = matrix.tolist()
        write_json(self.folder / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "orthonormal"):
            load_manifest(self.folder)

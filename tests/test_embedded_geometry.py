import base64
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from tools import embedded_geometry as packed, map_native_resources as native
from tools.city_elevation import accessor, embedded_buffers
from tools.gltf_mesh import set_mesh_faces
from tools.reconstruct import gltf_document, write_json
from tools.visual_primitives import box_faces


class EmbeddedGeometryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"batch.gltf"
        faces = box_faces([0, 1, 0], [1, 2, 1])
        self.doc = gltf_document([("wood", f, [.25, .15, .05], True) for f in faces])
        for x in range(6):
            set_mesh_faces(self.doc, "wood", [face[:3] for face in box_faces([x, 1, 0], [1, 2, 1])])
        write_json(self.path, self.doc)

    def test_index_reads_only_requested_geometry_and_keeps_resource_limits(self):
        batch = packed.EmbeddedGeometry(self.path)
        self.assertLess(len(str(batch.doc)), self.path.stat().st_size)
        with patch.object(packed.base64, "b64decode", wraps=base64.b64decode) as decode:
            current = batch.mesh(0, sequential=True)
            self.assertEqual(decode.call_count, 1)
        expected = self.doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]
        np.testing.assert_array_equal(current, accessor(self.doc, embedded_buffers(self.doc), expected))
        with patch.object(native, "MAX_JSON_BYTES", self.path.stat().st_size-1):
            self.assertEqual(native.gltf_document(self.path), (batch.doc, None))
            with patch.object(native, "MAX_RESOURCE_BYTES", self.path.stat().st_size-1):
                with self.assertRaisesRegex(ValueError, "resource byte budget"):
                    native.gltf_document(self.path)
        with self.assertRaisesRegex(ValueError, "budget"):
            packed.EmbeddedGeometry(self.path, 64)
        for name in ("MAX_BUFFER_BYTES", "MAX_PACKED_BYTES", "MAX_BUFFERS"):
            with self.subTest(name=name), patch.object(packed, name, 1), self.assertRaises(ValueError):
                packed.EmbeddedGeometry(self.path)
        with self.assertRaisesRegex(ValueError, "budget"):
            batch.buffer(0, 10)
        raw = bytearray(self.path.read_bytes())
        raw[batch.spans[-1][0]] ^= 1
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "changed after indexing"):
            batch.mesh(0)

    def test_general_inspection_retains_dependencies_for_other_layouts(self):
        with patch.object(packed, "MAX_METADATA_BYTES", self.path.stat().st_size-1):
            with patch.object(packed, "read_json", side_effect=AssertionError("whole scene decoded")):
                self.assertEqual(packed.inspection_metadata(self.path), packed.EmbeddedGeometry(self.path).doc)
            self.doc["images"] = [dict(uri="local.png")]
            write_json(self.path, self.doc)
            self.assertEqual(packed.inspection_metadata(self.path)["images"], self.doc["images"])
            with patch.object(native, "MAX_JSON_BYTES", packed.MAX_METADATA_BYTES):
                with self.assertRaisesRegex(ValueError, "flat offline"):
                    native.gltf_document(self.path)

    def test_invalid_metadata_payloads_or_foreign_dependencies_are_rejected(self):
        uri = self.doc["buffers"][0]["uri"]
        for change in ("length", "external", "alphabet", "wrong_role", "sparse", "cross_buffer",
                       "bad_count", "duplicate", "changed_generator", "stride", "hidden_image",
                       "offset", "material", "target", "weights"):
            with self.subTest(change=change):
                doc = copy.deepcopy(self.doc)
                if change == "length":
                    doc["buffers"][0]["byteLength"] -= 1
                elif change == "external":
                    doc["buffers"][0]["uri"] = "../geometry.bin"
                elif change == "alphabet":
                    doc["buffers"][0]["uri"] = uri[:-1]+"!"
                elif change == "wrong_role":
                    doc["nodes"][0]["name"] = uri
                    doc["buffers"][0]["uri"] = "data:application/octet-stream;base64,AAAA"
                elif change == "sparse":
                    doc["accessors"][0]["sparse"] = {}
                elif change == "cross_buffer":
                    doc["bufferViews"][-1]["byteOffset"] += 4
                elif change == "bad_count":
                    doc["accessors"][0]["count"] *= 100000
                elif change == "changed_generator":
                    doc["asset"]["generator"] = "external"
                elif change == "stride":
                    doc["bufferViews"][0]["byteStride"] = 2
                elif change == "hidden_image":
                    doc["images"] = [{"uri": "https://example.invalid/image.png"}]
                elif change == "offset":
                    doc["bufferViews"][0]["byteOffset"] += 1
                elif change == "material":
                    doc["meshes"][0]["primitives"][0]["material"] = -1
                elif change == "target":
                    doc["bufferViews"][0]["target"] = 34963
                elif change == "weights":
                    doc["meshes"][0]["weights"] = [1.]
                write_json(self.path, doc)
                if change == "duplicate":
                    self.path.write_bytes(self.path.read_bytes().replace(b'"scene":', b'"scene": 0, "scene":'))
                with self.assertRaises(ValueError):
                    packed.EmbeddedGeometry(self.path)

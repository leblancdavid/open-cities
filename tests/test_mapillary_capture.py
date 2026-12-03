import io
import json
from email.message import Message
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

from tools.mapillary_capture import bounded_get, run, validate_cdn, validate_selection
from tools.mapillary_discover import DiscoveryError
from tools.reconstruct import write_json, read_json


def selection():
    return dict(kind="METADATA_SHORTLIST_NOT_IMAGE_OR_RIGHTS_APPROVAL", images=[
        dict(id=str(i), camera_type="perspective", is_pano=False, sequence_id="seq",
             creator=dict(id="9", username="example"), source_url=f"https://www.mapillary.com/app/?pKey={i}")
        for i in (11, 12)])


class CaptureDownloadTests(unittest.TestCase):
    def test_selection_bounds_and_provenance(self):
        self.assertEqual(len(validate_selection(selection())), 2)
        for field, value in (("id", "../secret"), ("camera_type", "spherical"), ("is_pano", None)):
            s = selection()
            s["images"][0][field] = value
            with self.assertRaises(DiscoveryError):
                validate_selection(s)
        s = selection()
        s["images"] *= 5
        with self.assertRaises(DiscoveryError):
            validate_selection(s)

    def test_duplicates_and_fixture_rejected(self):
        s = selection()
        s["images"][1]["id"] = "11"
        with self.assertRaises(DiscoveryError):
            validate_selection(s)
        s = selection()
        s["kind"] = "SYNTHETIC_MAPILLARY_METADATA_FIXTURE"
        with self.assertRaises(DiscoveryError):
            validate_selection(s)

    def test_cdn_allowlist(self):
        self.assertEqual(validate_cdn("https://scontent.xx.fbcdn.net/a?signature=x"),
                         "https://scontent.xx.fbcdn.net/a?signature=x")
        for url in ("http://scontent.xx.fbcdn.net/a", "https://fbcdn.net.evil.example/a",
                    "https://localhost/a", "file:///secret", "https://u:p@x.fbcdn.net/a",
                    "https://x.fbcdn.net:8080/a", "https://x.fbcdn.net:bad/a", None):
            with self.assertRaises(DiscoveryError):
                validate_cdn(url)

    def test_network_and_token_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "selection.json", Path(tmp) / "out"
            write_json(src, selection())
            with patch("tools.mapillary_capture.bounded_get") as get:
                with self.assertRaisesRegex(DiscoveryError, "allow-network"):
                    run(src, out, "secret")
                for secret in (None, "token\r\nbad", "\u2603"):
                    with self.assertRaises(DiscoveryError):
                        run(src, out, secret, True)
                get.assert_not_called()
            self.assertFalse(out.exists())

    def test_mock_download_preserves_credits_not_signed_urls(self):
        buf = io.BytesIO()
        Image.new("RGB", (96, 54), "gray").save(buf, format="JPEG")
        calls = []

        def get(request, cap, media):
            calls.append(request)
            if request.full_url.startswith("https://graph.mapillary.com/"):
                ident = request.full_url.split("/")[3].split("?")[0]
                return json.dumps(dict(id=ident, creator=dict(id="9", username="example"), sequence="seq",
                                       camera_type="perspective", is_pano=False,
                                       thumb_2048_url="https://x.fbcdn.net/a?private_signature=hidden")).encode()
            self.assertIsNone(request.get_header("Authorization"))
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "selection.json", Path(tmp) / "out"
            write_json(src, selection())
            with patch("tools.mapillary_capture.bounded_get", side_effect=get):
                result = run(src, out, "fake-test-credential", True)
            self.assertEqual(len(result["images"]), 2)
            self.assertFalse(result["permission_to_process"])
            self.assertTrue((out / "contact_sheet.jpg").exists())
            text = (out / "review_capture.json").read_text()
            self.assertNotIn("fake-test-credential", text)
            self.assertNotIn("private_signature", text)
            self.assertIn("example", (out / "ATTRIBUTION.md").read_text())
            self.assertEqual(calls[0].get_header("Authorization"), "OAuth fake-test-credential")
            with self.assertRaisesRegex(DiscoveryError, "empty"):
                run(src, out, "fake-test-credential", True)

    def test_changed_projection_aborts(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "selection.json", Path(tmp) / "out"
            write_json(src, selection())
            changed = dict(id="11", creator=dict(id="9", username="example"),
                           sequence="seq", camera_type="spherical", is_pano=True)
            with patch("tools.mapillary_capture.bounded_get", return_value=json.dumps(changed).encode()):
                with self.assertRaisesRegex(DiscoveryError, "changed"):
                    run(src, out, "fake-test-credential", True)
            self.assertEqual(read_json(out / "review_capture.json")["status"], "DOWNLOAD_IN_PROGRESS")
            self.assertFalse(list(out.glob("*.jpg")))

    def test_bounded_read_and_redacted_error(self):
        class Response(io.BytesIO):
            headers = Message()
        response = Response(b"12345")
        response.headers["Content-Type"] = "application/json"
        with self.assertRaisesRegex(DiscoveryError, "cap"):
            bounded_get(None, 4, {"application/json"}, opener=lambda *a, **k: response)
        def fail(*a, **k):
            raise HTTPError("https://example/?secret=hidden", 302, "hidden", {}, None)
        with self.assertRaises(DiscoveryError) as caught:
            bounded_get(None, 4, {"application/json"}, opener=fail)
        self.assertNotIn("hidden", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

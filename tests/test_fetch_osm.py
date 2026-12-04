from email.message import Message
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools.fetch_osm import main
from tools.reconstruct import read_json


class FetchOsmTests(unittest.TestCase):
    def invoke(self, extra=None, content_type="application/json"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        output = Path(temp.name) / "capture"
        argv = ["fetch_osm", "--bbox", "-119.814729", "39.524499",
                "-119.811229", "39.527199", "--output", str(output)]
        argv.extend(extra or [])
        response = MagicMock()
        response.headers = Message()
        response.headers["Content-Type"] = content_type
        response.read.return_value = json.dumps({"elements": [{
            "type": "way", "id": 123, "tags": {"highway": "residential"},
            "geometry": [{"lon": -119.814, "lat": 39.525},
                         {"lon": -119.812, "lat": 39.525}]
        }]}).encode()
        opener = MagicMock()
        opener.return_value.__enter__.return_value = response
        # Exercise the OSM HTTP contract without accidentally downloading live DEM tiles.
        with patch("sys.argv", argv), patch("tools.fetch_osm.urlopen", opener), \
                patch("tools.terrain_elevation.acquire_for_area"):
            if content_type != "application/json":
                with self.assertRaisesRegex(ValueError, "not JSON"):
                    main()
            elif "--allow-download" not in argv:
                with self.assertRaisesRegex(SystemExit, "Network is disabled"):
                    main()
            else:
                main()
        return output, opener

    def test_get_is_default_and_cache_records_provenance(self):
        output, opener = self.invoke(["--allow-download"])
        request = opener.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIn("?data=", request.full_url)
        self.assertIsNone(request.data)
        manifest = read_json(output / "manifest.json")
        self.assertEqual(manifest["http_method"], "GET")
        self.assertEqual(manifest["origin_lon_lat"], [-119.812979, 39.525849])
        self.assertEqual(manifest["license"], "ODbL-1.0")
        self.assertTrue((output / "overpass.json").exists())

    def test_post_can_be_selected_explicitly(self):
        output, opener = self.invoke(["--allow-download", "--http-method", "POST"])
        self.assertEqual(opener.call_args.args[0].get_method(), "POST")
        self.assertTrue(opener.call_args.args[0].data.startswith(b"data="))
        self.assertEqual(read_json(output / "manifest.json")["http_method"], "POST")

    def test_non_json_response_never_cached(self):
        output, _ = self.invoke(["--allow-download"], content_type="text/html")
        self.assertFalse(output.exists())

    def test_network_requires_opt_in(self):
        output, opener = self.invoke()
        opener.assert_not_called()
        self.assertFalse(output.exists())

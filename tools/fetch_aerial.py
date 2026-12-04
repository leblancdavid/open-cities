"""Opt-in, bounded public-domain NAIP aerial cache. Never crawls map tiles."""
import argparse
from datetime import datetime, timezone
from io import BytesIO
import json
import math
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from PIL import Image

from tools.city_package import digest
from tools.fetch_osm import bbox_query
from tools.reconstruct import write_json

SERVICE = "https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery/ImageServer"
RIGHTS = "https://www.usgs.gov/centers/eros/science/usgs-eros-archive-aerial-photography-national-agriculture-imagery-program-naip"


def request_bytes(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "imagery.nationalmap.gov":
        raise ValueError("Only the official HTTPS USGS imagery host is supported.")
    with urlopen(Request(url, headers={"User-Agent": "OpenCorners/0.1"}), timeout=90) as response:
        if urlparse(response.geturl()).hostname != parsed.hostname:
            raise ValueError("Unexpected imagery redirect.")
        payload = response.read(20_000_001)
    if len(payload) > 20_000_000:
        raise ValueError("Aerial response exceeds 20 MB.")
    return payload


def request_json(operation, params):
    data = json.loads(request_bytes(SERVICE+"/"+operation+"?"+urlencode({"f": "json", **params})))
    if "error" in data:
        raise ValueError("USGS imagery error: "+str(data["error"]))
    return data


def fetch(bbox, output, allow_download=False, resolution_m=.6):
    bbox_query(bbox)
    if not isinstance(resolution_m, (int, float)) or not .3 <= resolution_m <= 2:
        raise ValueError("Aerial sample resolution must be 0.3–2 metres.")
    output = Path(output)
    if output.exists():
        raise ValueError("Aerial cache output must be new.")
    if not allow_download:
        raise ValueError("Network disabled; explicitly pass --allow-download.")
    west, south, east, north = bbox
    width = math.ceil((east-west)*111320*math.cos(math.radians((south+north)/2))/resolution_m)
    height = math.ceil((north-south)*111320/resolution_m)
    if max(width, height) > 2048:
        raise ValueError("Choose a smaller bbox or coarser resolution (max 2048 pixels).")
    envelope = dict(xmin=west, ymin=south, xmax=east, ymax=north, spatialReference={"wkid": 4326})
    catalog = request_json("query", dict(
        geometry=json.dumps(envelope), geometryType="esriGeometryEnvelope", inSR=4326,
        spatialRel="esriSpatialRelIntersects", where="Category = 1",
        outFields="OBJECTID,Name,Year,acquisition_date,resolution_value,resolution_units",
        returnGeometry="false", resultRecordCount=50))
    if catalog.get("exceededTransferLimit") or not catalog.get("features"):
        raise ValueError("Missing or truncated NAIP catalog coverage; use a smaller bbox.")
    exported = request_json("exportImage", dict(
        bbox=",".join(map(str, bbox)), bboxSR=4326, imageSR=4326, size=f"{width},{height}",
        format="png32", adjustAspectRatio="false", interpolation="RSP_BilinearInterpolation",
        renderingRule=json.dumps({"rasterFunction": "NaturalColor"})))
    extent = exported["extent"]
    if extent.get("spatialReference", {}).get("wkid") != 4326:
        raise ValueError("Aerial export did not return WGS84.")
    actual = [extent[k] for k in ("xmin", "ymin", "xmax", "ymax")]
    bbox_query(actual)
    payload = request_bytes(exported["href"])
    with Image.open(BytesIO(payload)) as image:
        if image.size != (width, height):
            raise ValueError("Unexpected aerial dimensions.")
        image.verify()
    output.mkdir(parents=True)
    (output / "aerial.png").write_bytes(payload)
    manifest = dict(schema_version=1, source_type="naip_aerial", image="aerial.png",
                    image_sha256=digest(output / "aerial.png"), bbox=actual, crs="EPSG:4326",
                    orientation="north_up", width=width, height=height,
                    requested_resolution_m=resolution_m, source_url=SERVICE,
                    license="Public domain (USDA NAIP)", license_url=RIGHTS,
                    attribution="USGS / USDA NAIP, The National Map",
                    retrieved_utc=datetime.now(timezone.utc).isoformat(),
                    acquisition_date_note="Catalog candidates, not guaranteed per-pixel mosaic dates.",
                    catalog_candidates=catalog["features"], network_used=True)
    write_json(output / "manifest.json", manifest)
    write_json(output / "catalog.json", catalog)
    write_json(output / "export.json", exported)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bbox", type=float, nargs=4, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resolution-m", type=float, default=.6)
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    manifest = fetch(args.bbox, args.output, args.allow_download, args.resolution_m)
    print(f"NAIP cached: {manifest['width']} x {manifest['height']} -> {args.output}")


if __name__ == "__main__":
    main()

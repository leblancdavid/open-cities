"""Download at most eight shortlisted perspective images for PRIVATE local review.

Uses official image endpoints; signed CDN URLs are held in memory only.
This does not grant processing rights or create a calibrated capture manifest.
"""
import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from PIL import Image, ImageDraw, ImageOps

from tools.mapillary_discover import DiscoveryError, NoRedirect
from tools.reconstruct import read_json, write_json

TERMS = "https://www.mapillary.com/terms"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
HELP = "https://help.mapillary.com/hc/en-us/articles/115001770409-CC-BY-SA-license-for-open-data"
FIELDS = "id,creator,sequence,camera_type,is_pano,width,height,exif_orientation,camera_parameters,organization,thumb_2048_url"


def validate_selection(selection):
    images = selection.get("images", [])
    if selection.get("kind") != "METADATA_SHORTLIST_NOT_IMAGE_OR_RIGHTS_APPROVAL":
        raise DiscoveryError("Expected the real metadata shortlist, not a fixture or manifest.")
    if not isinstance(images, list) or not 2 <= len(images) <= 8:
        raise DiscoveryError("Local review requires 2–8 explicitly shortlisted images.")
    ids = []
    for image in images:
        ident = image.get("id")
        if not isinstance(ident, str) or not re.fullmatch(r"\d{1,30}", ident):
            raise DiscoveryError("Invalid image ID.")
        if image.get("camera_type") != "perspective" or image.get("is_pano") is not False:
            raise DiscoveryError("This trial only supports explicitly non-panoramic perspective images.")
        if not image.get("creator", {}).get("username"):
            raise DiscoveryError("Contributor attribution is required.")
        ids.append(ident)
    if len(set(ids)) != len(ids):
        raise DiscoveryError("Duplicate shortlisted IDs.")
    return images


def validate_cdn(url):
    if not isinstance(url, str) or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise DiscoveryError("Missing image URL.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise DiscoveryError("Invalid CDN URL.") from None
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.username or parts.password or
            port not in (None, 443) or parts.fragment or
            not (host.endswith(".fbcdn.net") or host.endswith(".fbsbx.com"))):
        raise DiscoveryError("Image URL is outside the approved HTTPS CDN.")
    return url


def bounded_get(request, cap, media, opener=None):
    opener = opener or build_opener(NoRedirect()).open
    try:
        with opener(request, timeout=30) as response:
            if response.headers.get_content_type() not in media:
                raise DiscoveryError("Unexpected response content type.")
            data = response.read(cap + 1)
    except HTTPError as error:
        raise DiscoveryError(f"Mapillary download failed (HTTP {int(error.code)}); no retry or redirect.") from None
    except (URLError, TimeoutError, OSError, HTTPException):
        raise DiscoveryError("Mapillary connection failed; response details suppressed.") from None
    if len(data) > cap:
        raise DiscoveryError("Download exceeded its byte cap.")
    return data


def run(selection_path, output, token, allow_network=False):
    images = validate_selection(read_json(selection_path))
    if not allow_network:
        raise DiscoveryError("Downloads require explicit --allow-network.")
    if not token or len(token) > 8192 or any(not 33 <= ord(c) <= 126 for c in token):
        raise DiscoveryError("A valid local MAPILLARY_ACCESS_TOKEN is required.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise DiscoveryError("Choose a new/empty output folder.")
    output.mkdir(parents=True, exist_ok=True)
    record = dict(
        kind="PRIVATE_MAPILLARY_IMAGE_REVIEW_NOT_PROCESSING_APPROVAL",
        created_utc=datetime.now(timezone.utc).isoformat(),
        selection_sha256=hashlib.sha256(selection_path.read_bytes()).hexdigest(),
        license_basis=dict(license="CC-BY-SA-4.0", license_url=LICENSE,
                           basis="Ordinary user imagery default under Terms 3(b); not a per-image API license.",
                           terms_url=TERMS, help_url=HELP,
                           special_dataset_exception_not_excluded=True),
        permission_to_process=False, redistribution_approved=False,
        status="DOWNLOAD_IN_PROGRESS", images=[])
    write_json(output / "review_capture.json", record)
    tiles = []
    for image in images:
        ident = image["id"]
        request = Request("https://graph.mapillary.com/" + ident + "?" + urlencode(dict(fields=FIELDS)),
                          headers={"Authorization": "OAuth " + token, "Accept": "application/json"})
        try:
            metadata = json.loads(bounded_get(request, 256 * 1024, {"application/json"}))
        except (ValueError, UnicodeError):
            raise DiscoveryError("Invalid metadata JSON; raw response suppressed.") from None
        if not isinstance(metadata, dict) or "error" in metadata or metadata.get("id") != ident:
            raise DiscoveryError("Metadata lookup did not match the selected image.")
        if (metadata.get("sequence") != image["sequence_id"] or
                metadata.get("creator") != image["creator"] or
                metadata.get("camera_type") != "perspective" or metadata.get("is_pano") is not False):
            raise DiscoveryError("Image provenance/projection changed; manual review required.")
        url = validate_cdn(metadata.get("thumb_2048_url"))
        if token in url:
            raise DiscoveryError("Credential-like CDN URL rejected.")
        # Never forward the API credential to the CDN or persist a signed URL.
        data = bounded_get(Request(url, headers={"Accept": "image/jpeg,image/png"}),
                           16 * 1024 * 1024, {"image/jpeg", "image/png"})
        try:
            with Image.open(io.BytesIO(data)) as photo:
                if photo.width * photo.height > 12_000_000:
                    raise DiscoveryError("Image exceeds the review pixel cap.")
                photo.load()
                rgb = ImageOps.exif_transpose(photo).convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            raise DiscoveryError("Invalid image; decoder details suppressed.") from None
        name = ident + (".jpg" if data.startswith(b"\xff\xd8") else ".png")
        (output / name).write_bytes(data)
        entry = dict(image, file=name, sha256=hashlib.sha256(data).hexdigest(),
                     downloaded_size=list(rgb.size), license_basis=record["license_basis"],
                     permission_to_process=False, api_camera_parameters=metadata.get("camera_parameters"),
                     organization=metadata.get("organization"))
        # No URLs from the response, error bodies, or unknown metadata are cached.
        serialized = json.dumps(entry)
        if token in serialized:
            raise DiscoveryError("Credential-like metadata detected; output suppressed.")
        record["images"].append(entry)
        write_json(output / "review_capture.json", record)
        tile = Image.new("RGB", (640, 400), "#202020")
        tile.paste(ImageOps.contain(rgb, (640, 360)), (0, 0))
        ImageDraw.Draw(tile).text((8, 366), f"{len(tiles)+1}: {ident} | {image['creator']['username']} | CC BY-SA 4.0", fill="white")
        tiles.append(tile)
        print("Saved shortlisted image " + ident)
    sheet = Image.new("RGB", (1280, 400 * ((len(tiles) + 1) // 2)), "#202020")
    for i, tile in enumerate(tiles):
        sheet.paste(tile, ((i % 2) * 640, (i // 2) * 400))
    sheet.save(output / "contact_sheet.jpg")
    lines = ["# Local review attribution", "", "Images remain unmodified; contact sheet is resized and labeled.",
             "Contributor images via Mapillary; CC BY-SA 4.0 default under Terms 3(b).",
             f"License: {LICENSE}", f"Terms: {TERMS}", "",
             "Special dataset terms have not been independently excluded. No redistribution approval.", ""]
    for im in images:
        user = im["creator"]["username"]
        lines.append(f"- [{im['id']}]({im['source_url']}) by "
                     f"[{user}](https://www.mapillary.com/app/user/{user}), CC BY-SA 4.0.")
    (output / "ATTRIBUTION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    record["status"] = "DOWNLOADED_PENDING_VISUAL_AND_RIGHTS_REVIEW"
    write_json(output / "review_capture.json", record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--allow-network", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.selection, args.output, os.environ.get("MAPILLARY_ACCESS_TOKEN"), args.allow_network)
        print(f"Downloaded {len(result['images'])} images for local review; processing remains unapproved.")
    except DiscoveryError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

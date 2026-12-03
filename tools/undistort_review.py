"""Offline OpenSfM perspective/radial correction for a small private review.

Not a reconstruction or a camera-calibration solver. Original metadata and
processing gates are preserved; only a separately acknowledged review is allowed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from tools.reconstruct import local_file, read_json, write_json

GEOMETRY_REFERENCE = "https://opensfm.org/docs/geometry.html"


def parameters(values):
    if not isinstance(values, list) or len(values) != 3 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
        raise ValueError("Expected OpenSfM perspective parameters [f, k1, k2].")
    f, k1, k2 = map(float, values)
    if not all(math.isfinite(v) for v in (f, k1, k2)) or not 0.05 <= f <= 5:
        raise ValueError("Invalid focal length or radial coefficients.")
    return f, k1, k2


def intrinsics(size, focal):
    w, h = size
    return np.array([[focal * max(w, h), 0, (w - 1) / 2],
                     [0, focal * max(w, h), (h - 1) / 2],
                     [0, 0, 1]], dtype=np.float64)


def minimum_quadratic(a, b, maximum):
    positions = [0, maximum]
    if a > 0 and 0 < -b / (2 * a) < maximum:
        positions.append(-b / (2 * a))
    return min(1 + b * q + a * q * q for q in positions)


def sample_map(size, values, focal_scale=1.0):
    """Map each output pinhole pixel to a distorted source pixel, not vice versa."""
    f, k1, k2 = parameters(values)
    if not math.isfinite(focal_scale) or not 0.75 <= focal_scale <= 2:
        raise ValueError("focal_scale must be in [0.75, 2].")
    w, h = size
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 2 for v in size):
        raise ValueError("Invalid image dimensions.")
    if w * h > 12_000_000:
        raise ValueError("Image exceeds the review pixel cap.")
    output_k = intrinsics(size, f * focal_scale)
    yy, xx = np.mgrid[:h, :w]
    xn = (xx - output_k[0, 2]) / output_k[0, 0]
    yn = (yy - output_k[1, 2]) / output_k[1, 1]
    r2 = xn * xn + yn * yn
    # dr_distorted/dr = 1 + 3*k1*r^2 + 5*k2*r^4.
    # Reject folds throughout the entire sampled radius, not just at the edge.
    if (minimum_quadratic(5 * k2, 3 * k1, float(r2.max())) <= 1e-6 or
            minimum_quadratic(k2, k1, float(r2.max())) <= 1e-6):
        raise ValueError("Radial model folds within the requested field of view.")
    d = 1 + k1 * r2 + k2 * r2 * r2
    source_k = intrinsics(size, f)
    sx = source_k[0, 0] * d * xn + source_k[0, 2]
    sy = source_k[1, 1] * d * yn + source_k[1, 2]
    valid = (sx >= -1e-8) & (sy >= -1e-8) & (sx <= w - 1 + 1e-8) & (sy <= h - 1 + 1e-8)
    return sx, sy, valid, output_k


def bilinear(rgb, sx, sy, valid):
    h, w = rgb.shape[:2]
    x = np.clip(sx, 0, w - 1)
    y = np.clip(sy, 0, h - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    wx, wy = (x - x0)[..., None], (y - y0)[..., None]
    value = ((1-wx)*(1-wy)*rgb[y0, x0] + wx*(1-wy)*rgb[y0, x1] +
             (1-wx)*wy*rgb[y1, x0] + wx*wy*rgb[y1, x1])
    value[~valid] = 0
    return np.clip(np.rint(value), 0, 255).astype(np.uint8)


def undistort_points(points, size, values, focal_scale=1.0):
    """Invert the radial projection on its monotonic branch for line diagnostics."""
    f, k1, k2 = parameters(values)
    w, h = size
    if not math.isfinite(focal_scale) or not 0.75 <= focal_scale <= 2:
        raise ValueError("focal_scale must be in [0.75, 2].")
    points = np.asarray(points, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError("Expected finite Nx2 pixel coordinates.")
    source_k, output_k = intrinsics(size, f), intrinsics(size, f * focal_scale)
    xy = (points - source_k[:2, 2]) / source_k[0, 0]
    rd = np.linalg.norm(xy, axis=1)
    maximum = math.hypot((w-1)/2, (h-1)/2) / output_k[0, 0]
    if (minimum_quadratic(5*k2, 3*k1, maximum**2) <= 1e-6 or
            minimum_quadratic(k2, k1, maximum**2) <= 1e-6):
        raise ValueError("Radial model folds within the requested field of view.")
    rd_max = maximum * (1 + k1*maximum**2 + k2*maximum**4)
    if (rd > rd_max + 1e-10).any():
        raise ValueError("Point exceeds the requested monotonic radial domain.")
    low, high = np.zeros_like(rd), np.full_like(rd, maximum)
    for _ in range(60):
        mid = (low + high) / 2
        projected = mid * (1 + k1*mid**2 + k2*mid**4)
        low = np.where(projected < rd, mid, low)
        high = np.where(projected >= rd, mid, high)
    ratio = np.divide((low+high)/2, rd, out=np.ones_like(rd), where=rd > 0)
    return xy * ratio[:, None] * output_k[0, 0] + output_k[:2, 2]


def line_rms(points):
    """Orthogonal least-squares distance to a line, in pixels; not calibration error."""
    points = np.asarray(points, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 3 or not np.isfinite(points).all():
        raise ValueError("Line diagnostic requires at least three finite 2D points.")
    centered = points - points.mean(axis=0)
    _, singular, vt = np.linalg.svd(centered, full_matrices=False)
    if singular[0] < 1e-8:
        raise ValueError("Line diagnostic points have no spatial extent.")
    return float(np.sqrt(np.mean((centered @ vt[-1])**2)))


def run(capture, output, image_ids, acknowledge=False, focal_scale=1.0):
    if not acknowledge:
        raise ValueError("Explicit --allow-local-review-processing is required; no reconstruction permission is implied.")
    if len(image_ids) not in (2, 3) or len(set(image_ids)) != len(image_ids):
        raise ValueError("Select exactly two or three distinct downloaded image IDs.")
    record = read_json(capture)
    if record.get("kind") != "PRIVATE_MAPILLARY_IMAGE_REVIEW_NOT_PROCESSING_APPROVAL":
        raise ValueError("Expected the private real-image review record.")
    by_id = {im["id"]: im for im in record["images"]}
    selected = []
    # Preflight the full selection before creating any output.
    for ident in image_ids:
        if not re.fullmatch(r"\d{1,30}", ident) or ident not in by_id:
            raise ValueError("Image ID is not in the downloaded capture.")
        im = by_id[ident]
        if im.get("camera_type") != "perspective" or im.get("is_pano") is not False:
            raise ValueError("Only non-panoramic OpenSfM perspective cameras are supported.")
        if im.get("exif_orientation") != 1:
            raise ValueError("This review requires EXIF orientation 1.")
        parameters(im.get("api_camera_parameters"))
        path = local_file(capture.parent, im["file"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != im["sha256"]:
            raise ValueError("Original image hash mismatch.")
        with Image.open(path) as photo:
            if (list(photo.size) != im.get("downloaded_size") or
                    list(photo.size) != [im.get("width"), im.get("height")] or
                    photo.getexif().get(274, 1) != 1):
                raise ValueError("Original-size, upright pixels are required for this trial.")
            # The trial deliberately does not guess resizing/cropping calibration.
            sample_map(photo.size, im["api_camera_parameters"], focal_scale)
        selected.append((im, path))
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty output folder.")
    output.mkdir(parents=True, exist_ok=True)
    report = dict(
        kind="OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION",
        created_utc=datetime.now(timezone.utc).isoformat(), status="IN_PROGRESS",
        input_capture_sha256=hashlib.sha256(capture.read_bytes()).hexdigest(),
        geometry_reference=GEOMETRY_REFERENCE, source_camera_model="OpenSfM perspective",
        convention="center=((w-1)/2,(h-1)/2); focal_pixels=f*max(w,h); x right, y down",
        mapping="output pinhole ray -> source radial projection; bilinear RGB sampling",
        processing_scope="User-authorized private undistortion experiment only",
        source_permission_to_process=record.get("permission_to_process"),
        permission_to_reconstruct=False, redistribution_approved=False,
        calibration_empirically_validated=False, inference_ran=False,
        network_used=False, map_modified=False, license_basis=record["license_basis"],
        output_focal_scale=focal_scale, images=[])
    write_json(output / "undistortion.json", report)
    comparisons = []
    for im, path in selected:
        with Image.open(path) as photo:
            rgb = np.asarray(photo.convert("RGB"))
        h, w = rgb.shape[:2]
        sx, sy, valid, k = sample_map((w, h), im["api_camera_parameters"], focal_scale)
        corrected = Image.fromarray(bilinear(rgb, sx, sy, valid))
        ident = im["id"]
        name, mask_name = f"{ident}_undistorted.png", f"{ident}_valid.png"
        corrected.save(output / name)
        Image.fromarray(valid.astype(np.uint8) * 255).save(output / mask_name)
        panel = Image.new("RGB", (1280, 400), "#202020")
        for col, picture in enumerate((Image.fromarray(rgb), corrected)):
            panel.paste(ImageOps.contain(picture, (640, 360)), (640 * col, 24))
        draw = ImageDraw.Draw(panel)
        draw.text((8, 4), "ORIGINAL (radially distorted)", fill="white")
        draw.text((648, 4), "UNDISTORTED (metadata calibration; unvalidated)", fill="white")
        draw.text((8, 385), f"{ident} | {im['creator']['username']} via Mapillary | CC BY-SA 4.0", fill="white")
        panel.save(output / f"{ident}_comparison.jpg")
        comparisons.append(panel)
        report["images"].append(dict(
            id=ident, source_url=im["source_url"], creator=im["creator"],
            source_file=im["file"], source_sha256=im["sha256"],
            source_camera_parameters=im["api_camera_parameters"], image_size=[w, h],
            file=name, sha256=hashlib.sha256((output / name).read_bytes()).hexdigest(),
            valid_mask=mask_name, valid_pixel_fraction=float(valid.mean()),
            output_intrinsics=k.tolist(), output_camera_type="pinhole", output_distortion=[0, 0],
            horizontal_fov_deg=math.degrees(2 * math.atan((w-1) / (2*k[0, 0]))),
            modifications="radial correction, bilinear resampling; comparison additionally resized/labeled",
            coverage_note="Same-size output changes edge coverage; no missing facade or roof pixels recovered."))
        write_json(output / "undistortion.json", report)
    sheet = Image.new("RGB", (1280, 400 * len(comparisons)), "#202020")
    for i, panel in enumerate(comparisons):
        sheet.paste(panel, (0, 400 * i))
    sheet.save(output / "comparison_sheet.jpg")
    credits = ["# Private undistortion trial", "", "Derived images: radial correction and resampling.",
               "Comparisons are also resized/labeled. No missing geometry has been generated.",
               "CC BY-SA 4.0 ordinary-user license basis, subject to the source record's caveats.",
               "https://creativecommons.org/licenses/by-sa/4.0/", "https://www.mapillary.com/terms", ""]
    for im, _ in selected:
        credits.append(f"- [{im['id']}]({im['source_url']}) by "
                       f"[{im['creator']['username']}](https://www.mapillary.com/app/user/{im['creator']['username']}) via Mapillary.")
    (output / "ATTRIBUTION.md").write_text("\n".join(credits) + "\n", encoding="utf-8")
    report["status"] = "COMPLETED_PENDING_GEOMETRIC_REVIEW"
    write_json(output / "undistortion.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image-id", action="append", required=True)
    parser.add_argument("--focal-scale", type=float, default=1.0)
    parser.add_argument("--allow-local-review-processing", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.capture, args.output, args.image_id,
                     args.allow_local_review_processing, args.focal_scale)
        print(f"Offline undistortion complete: {len(result['images'])} views; no inference or map changes.")
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

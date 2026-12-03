"""Offline, private DA3 feasibility trial on two rectified facade views.

Produces depth/confidence diagnostics only, never a mesh or active-map asset.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import time

import numpy as np
from PIL import Image, ImageDraw

from tools.reconstruct import ROOT, local_file, read_json, write_json

MODEL = "depth-anything/DA3-SMALL"
REVISION = "e08cab65ca0ec38e7826075418411ab90cab4da3"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare_inputs(capture, annotations, acknowledge):
    if not acknowledge:
        raise ValueError("--allow-local-inference is required for this separately scoped private experiment.")
    record, notes = read_json(capture), read_json(annotations)
    if record.get("kind") != "OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION":
        raise ValueError("Expected the rectified real-image review record.")
    if notes.get("kind") != "HAND_ANNOTATED_RECTIFIED_WALL_REVIEW":
        raise ValueError("Expected explicitly hand-annotated opaque-wall regions.")
    if notes.get("undistortion_sha256") != sha256(capture):
        raise ValueError("Annotations do not match the rectification record.")
    views = notes.get("images", [])
    if len(views) != 2 or len({v["id"] for v in views}) != 2:
        raise ValueError("Select exactly two distinct corrected views.")
    by_id = {im["id"]: im for im in record["images"]}
    prepared = []
    for view in views:
        if view["id"] not in by_id:
            raise ValueError("Annotated image is not in the corrected capture.")
        im = by_id[view["id"]]
        path = local_file(capture.parent, im["file"])
        if sha256(path) != im["sha256"]:
            raise ValueError("Corrected image hash mismatch.")
        if im.get("output_camera_type") != "pinhole" or im.get("output_distortion") != [0, 0]:
            raise ValueError("This trial requires corrected pinhole images.")
        with Image.open(path) as photo:
            if list(photo.size) != im["image_size"] or photo.getexif().get(274, 1) != 1:
                raise ValueError("Image dimensions/orientation changed.")
            if photo.width * photo.height > 12_000_000:
                raise ValueError("Image exceeds the trial pixel cap.")
            mask = Image.new("L", photo.size, 0)
        draw = ImageDraw.Draw(mask)
        polygons = view.get("opaque_wall_polygons", [])
        if not polygons:
            raise ValueError("At least one conservative wall polygon is required.")
        for polygon in polygons:
            points = np.asarray(polygon, dtype=float)
            if (points.ndim != 2 or points.shape[1] != 2 or len(points) < 3 or
                    not np.isfinite(points).all() or (points < 0).any() or
                    (points[:, 0] >= mask.width).any() or (points[:, 1] >= mask.height).any()):
                raise ValueError("Wall polygon is outside the original corrected image.")
            draw.polygon([tuple(point) for point in points], fill=1)
        valid_path = local_file(capture.parent, im["valid_mask"])
        with Image.open(valid_path) as valid:
            if valid.mode != "L" or valid.size != mask.size:
                raise ValueError("Invalid rectification sampling mask.")
            if not np.isin(np.asarray(valid), [0, 255]).all():
                raise ValueError("Invalid rectification sampling mask values.")
            masked = np.asarray(mask).copy()
            masked[np.asarray(valid) != 255] = 0
        if np.count_nonzero(masked) < 100:
            raise ValueError("Insufficient manually selected wall pixels.")
        k = np.asarray(im["output_intrinsics"], dtype=float)
        if k.shape != (3, 3) or not np.isfinite(k).all() or abs(np.linalg.det(k)) < 1e-8:
            raise ValueError("Invalid rectification reference intrinsics.")
        prepared.append(dict(image=im, path=path, mask=Image.fromarray(masked)))
    if len({entry["mask"].size for entry in prepared}) != 1:
        raise ValueError("The trial requires equal original image sizes.")
    return record, notes, prepared


def predict(paths, cfg):
    # Offline flags are set before importing model/network libraries.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from huggingface_hub import snapshot_download
    from depth_anything_3.api import DepthAnything3

    if not torch.cuda.is_available():
        raise RuntimeError("This verified trial requires CUDA; no silent CPU fallback.")
    torch.manual_seed(cfg["seed"])
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    checkpoint = snapshot_download(MODEL, revision=REVISION, local_files_only=True,
                                   allow_patterns=["config.json", "model.safetensors"])
    model = DepthAnything3.from_pretrained(checkpoint).to("cuda").eval()
    # Without verified extrinsics, this upstream model ignores intrinsics-only
    # conditioning. Do not fabricate poses or overwrite predicted intrinsics.
    result = model.inference([str(path) for path in paths],
                             process_res=cfg["process_res"],
                             process_res_method="upper_bound_resize", use_ray_pose=True)
    arrays = dict(depth=result.depth, confidence=result.conf,
                  intrinsics=result.intrinsics, extrinsics=result.extrinsics,
                  rgb=result.processed_images)
    return arrays, dict(model=MODEL, revision=REVISION, model_license="Apache-2.0",
                        torch=torch.__version__, cuda=torch.version.cuda,
                        gpu=torch.cuda.get_device_name(), process_res=cfg["process_res"],
                        use_ray_pose=True, model_download_allowed=False,
                        elapsed_seconds=time.perf_counter()-start,
                        peak_allocated_mib=torch.cuda.max_memory_allocated()/1024**2)


def validate_prediction(arrays, count):
    depth = arrays["depth"]
    if depth.ndim != 3 or depth.shape[0] != count or min(depth.shape[1:]) < 2:
        raise ValueError("Invalid predicted depth dimensions.")
    n, h, w = depth.shape
    expected = dict(confidence=(n, h, w), intrinsics=(n, 3, 3),
                    extrinsics=(n, 3, 4), rgb=(n, h, w, 3))
    for key, shape in expected.items():
        if arrays[key].shape != shape or not np.isfinite(arrays[key]).all():
            raise ValueError("Prediction shape/finite-value check failed: " + key)
    if not np.isfinite(depth).all() or (depth <= 0).any():
        raise ValueError("Depth must be finite and positive.")
    for k, ext in zip(arrays["intrinsics"], arrays["extrinsics"]):
        if (abs(np.linalg.det(k)) < 1e-8 or k[0, 0] <= 0 or k[1, 1] <= 0 or
                not np.allclose(k[2], [0, 0, 1], atol=0.01)):
            raise ValueError("Invalid predicted camera intrinsics.")
        rotation = ext[:, :3]
        if (not np.allclose(rotation @ rotation.T, np.eye(3), atol=0.01) or
                not math.isclose(float(np.linalg.det(rotation)), 1, abs_tol=0.01)):
            raise ValueError("Invalid predicted camera rotation.")


def wall_cloud(depth, k, mask):
    yy, xx = np.nonzero(mask)
    pixels = np.column_stack((xx, yy, np.ones(len(xx))))
    points = (pixels @ np.linalg.inv(k).T) * depth[yy, xx, None]
    return points


def plane_diagnostic(points):
    if len(points) < 20:
        raise ValueError("Insufficient processed wall samples.")
    centered = points-points.mean(axis=0)
    _, _, vt = np.linalg.svd(centered, full_matrices=False)
    residual = np.abs(centered @ vt[-1])
    scale = float(np.median(points[:, 2]))
    return dict(sample_count=len(points),
                plane_rms_over_median_z=float(np.sqrt(np.mean(residual**2))/scale),
                plane_p90_over_median_z=float(np.percentile(residual, 90)/scale),
                note="Single-view predicted wall planarity; not measured geometry or metric accuracy.")


def cross_view(arrays, masks, source, target):
    points = wall_cloud(arrays["depth"][source], arrays["intrinsics"][source], masks[source])
    ext_s, ext_t = arrays["extrinsics"][source], arrays["extrinsics"][target]
    world = (points-ext_s[:, 3]) @ ext_s[:, :3]
    camera = world @ ext_t[:, :3].T + ext_t[:, 3]
    projected = camera @ arrays["intrinsics"][target].T
    positive = camera[:, 2] > 1e-8
    uv = np.zeros((len(points), 2))
    uv[positive] = projected[positive, :2]/projected[positive, 2, None]
    h, w = masks[target].shape
    epsilon = 1e-5  # float32 predicted cameras can move boundary pixels by a few ulps.
    inside = (positive & (uv[:, 0] >= -epsilon) & (uv[:, 0] <= w-1+epsilon) &
              (uv[:, 1] >= -epsilon) & (uv[:, 1] <= h-1+epsilon))
    indices = np.nonzero(inside)[0]
    xy = np.rint(np.clip(uv[indices], [0, 0], [w-1, h-1])).astype(int)
    kept = masks[target][xy[:, 1], xy[:, 0]]
    indices, xy = indices[kept], xy[kept]
    summary = dict(source_view=source, target_view=target, source_wall_samples=len(points),
                   projected_inside_target_wall=len(indices), sampling="nearest pixel",
                   note="Self-consistency of estimated cameras/depth, not ground-truth reprojection accuracy.")
    if len(indices):
        z = camera[indices, 2]
        observed = arrays["depth"][target, xy[:, 1], xy[:, 0]]
        relative = np.abs(z-observed)/np.maximum(z, observed)
        summary.update(relative_depth_discrepancy_median=float(np.median(relative)),
                       relative_depth_discrepancy_p90=float(np.percentile(relative, 90)),
                       fraction_within_10_percent=float(np.mean(relative <= 0.1)))
    return summary


def camera_reference_comparison(prepared, arrays):
    """Compare independently predicted K with resized rectification metadata K."""
    h, w = arrays["depth"].shape[1:]
    result = []
    for i, item in enumerate(prepared):
        im = item["image"]
        reference = np.asarray(im["output_intrinsics"], dtype=float).copy()
        reference[0] *= w/im["image_size"][0]
        reference[1] *= h/im["image_size"][1]
        estimated = arrays["intrinsics"][i]
        result.append(dict(
            image_id=im["id"], reference_intrinsics_at_process_resolution=reference.tolist(),
            predicted_intrinsics=estimated.tolist(),
            relative_fx_difference=float(estimated[0, 0]/reference[0, 0]-1),
            relative_fy_difference=float(estimated[1, 1]/reference[1, 1]-1),
            note="Reference is metadata-derived, not ground truth; disagreement limits geometric interpretation."))
    return result


def visualize(arrays, masks, output, images):
    depth = arrays["depth"]
    depth_range = np.percentile(depth, [2, 98])
    conf_range = np.percentile(arrays["confidence"], [2, 98])
    rows = []
    for i, image in enumerate(images):
        ident = image["id"]
        row = Image.new("RGB", (1008, 248), "#202020")
        rgb = arrays["rgb"][i].astype(np.uint8).copy()
        # Overlay only the diagnostic wall selection; inference saw full RGB.
        rgb[masks[i]] = (0.65*rgb[masks[i]] + 0.35*np.array([0, 255, 255])).astype(np.uint8)
        panels = [Image.fromarray(rgb)]
        for data, limits, inverse in ((depth[i], depth_range, True),
                                      (arrays["confidence"][i], conf_range, False)):
            normalized = np.clip((data-limits[0])/max(float(limits[1]-limits[0]), 1e-8), 0, 1)
            gray = ((1-normalized if inverse else normalized)*255).astype(np.uint8)
            panels.append(Image.fromarray(gray).convert("RGB"))
        draw = ImageDraw.Draw(row)
        for col, (panel, title) in enumerate(zip(panels, (
                "RGB + hand-selected wall (cyan)", "Relative depth: near white / far black",
                "Confidence: high white (NOT probability)"))):
            row.paste(panel.resize((336, 196)), (col*336, 22))
            draw.text((col*336+4, 4), title, fill="white")
        draw.text((4, 226), f"{ident} | {image['creator']['username']} via Mapillary | CC BY-SA 4.0 | NOT meters", fill="white")
        row.save(output / f"{ident}_depth_review.jpg")
        rows.append(row)
    sheet = Image.new("RGB", (1008, 248*len(rows)), "#202020")
    for i, row in enumerate(rows):
        sheet.paste(row, (0, i*248))
    sheet.save(output / "depth_review.jpg")
    return dict(depth_shared_2_98_percentile_range=depth_range.tolist(),
                confidence_shared_2_98_percentile_range=conf_range.tolist())


def run(capture, annotations, output, acknowledge=False, runner=None):
    record, notes, prepared = prepare_inputs(capture, annotations, acknowledge)
    cfg = read_json(ROOT / "config/corner.json")
    if (cfg["model"] != MODEL or cfg["model_revision"] != REVISION or cfg["device"] != "cuda" or
            cfg["process_res"] != 336):
        raise ValueError("Trial requires the verified pinned SMALL/CUDA/336 configuration.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty output folder.")
    output.mkdir(parents=True, exist_ok=True)
    report = dict(kind="REAL_IMAGE_DA3_DEPTH_FEASIBILITY_NOT_CALIBRATED_RECONSTRUCTION",
                  status="IN_PROGRESS", created_utc=datetime.now(timezone.utc).isoformat(),
                  processing_scope="Separately user-authorized private local depth/confidence feasibility only",
                  source_processing_scope=record.get("processing_scope"),
                  source_permission_to_reconstruct=record.get("permission_to_reconstruct"),
                  redistribution_approved=False, permission_to_integrate_with_map=False,
                  metric_scale_known=False, calibrated_camera_poses=False,
                  mesh_generated=False, map_modified=False, network_used=False,
                  input_record_sha256=sha256(capture), annotations_sha256=sha256(annotations),
                  license_basis=record["license_basis"], model_ran=False,
                  camera_conditioning="none: intrinsics-only conditioning unsupported without known poses",
                  mask_usage="Hand-selected opaque-wall diagnostic regions; model sees full RGB.",
                  images=[dict(id=p["image"]["id"], source_url=p["image"]["source_url"],
                               creator=p["image"]["creator"], corrected_sha256=p["image"]["sha256"],
                               original_source_sha256=p["image"]["source_sha256"],
                               rectified_reference_intrinsics=p["image"]["output_intrinsics"])
                          for p in prepared])
    write_json(output / "depth_trial.json", report)
    arrays, runtime = (runner or predict)([p["path"] for p in prepared], cfg)
    validate_prediction(arrays, len(prepared))
    h, w = arrays["depth"].shape[1:]
    labels = []
    masks = []
    wall_stats = []
    for i, item in enumerate(prepared):
        item["mask"].save(output / (item["image"]["id"] + "_wall_mask.png"))
        label = np.asarray(item["mask"].resize((w, h), Image.Resampling.NEAREST))
        mask = label == 1
        labels.append(label)
        masks.append(mask)
        values = arrays["confidence"][i][mask]
        points = wall_cloud(arrays["depth"][i], arrays["intrinsics"][i], mask)
        stats = plane_diagnostic(points)
        stats.update(image_id=item["image"]["id"],
                     confidence_p10_median_p90=np.percentile(values, [10, 50, 90]).tolist(),
                     depth_p10_median_p90_arbitrary_units=np.percentile(arrays["depth"][i][mask], [10, 50, 90]).tolist())
        wall_stats.append(stats)
    masks = np.stack(masks)
    np.savez_compressed(output / "prediction.npz", **arrays, wall_labels=np.stack(labels))
    preview_ranges = visualize(arrays, masks, output, [p["image"] for p in prepared])
    (output / "ATTRIBUTION.md").write_text(
        "# Private DA3 depth trial\n\n" + "\n".join(
            f"- [{p['image']['id']}]({p['image']['source_url']}) by "
            f"[{p['image']['creator']['username']}](https://www.mapillary.com/app/user/{p['image']['creator']['username']}) via Mapillary."
            for p in prepared) +
        "\n\nOrdinary-user CC BY-SA 4.0 license basis, with source-record caveats.\n"
        "https://creativecommons.org/licenses/by-sa/4.0/\nhttps://www.mapillary.com/terms\n"
        "Modifications: radial correction, model inference, diagnostic masks, resizing/labeling.\n"
        "Model: DA3-SMALL (Apache-2.0); that does not relicense its image inputs.\n"
        "No publication or game-integration approval.\n", encoding="utf-8")
    report.update(status="COMPLETED_PENDING_FEASIBILITY_REVIEW", model_ran=True,
                  runtime=runtime, depth_shape=list(arrays["depth"].shape),
                  finite_positive_depth=True, finite_camera_and_confidence_arrays=True,
                  wall_diagnostics=wall_stats, visualization=preview_ranges,
                  camera_reference_comparison=camera_reference_comparison(prepared, arrays),
                  cross_view_diagnostics=[cross_view(arrays, masks, 0, 1), cross_view(arrays, masks, 1, 0)],
                  prediction_sha256=sha256(output / "prediction.npz"))
    write_json(output / "depth_trial.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-local-inference", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.capture, args.annotations, args.output, args.allow_local_inference)
        print(f"Private real-image DA3 trial complete: {result['depth_shape']}; no mesh or map changes.")
    except (ValueError, OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

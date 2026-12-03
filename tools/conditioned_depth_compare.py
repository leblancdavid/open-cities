"""Offline paired DA3 experiment: estimated cameras vs tentative feature poses.

The supplied calibration is a hypothesis, not a measured camera or metric scale.
"""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import time

import numpy as np
from PIL import Image, ImageDraw

from tools.facade_depth_trial import MODEL, REVISION, sha256, validate_prediction
from tools.feature_pose_review import resize_intrinsics
from tools.reconstruct import ROOT, local_file, read_json, write_json


def load_inputs(capture, pose_review, acknowledge):
    if not acknowledge:
        raise ValueError("--allow-local-inference is required for this private comparison.")
    source, review = read_json(capture), read_json(pose_review)
    if (source.get("kind") != "OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION" or
            review.get("kind") != "REAL_IMAGE_FEATURE_POSE_REVIEW_NOT_CALIBRATION_CERTIFICATION" or
            review.get("input_record_sha256") != sha256(capture)):
        raise ValueError("Pose review does not match the corrected capture.")
    geometry = review.get("geometry", {})
    if geometry.get("metadata_pose_check_passed_heuristics") is not True:
        raise ValueError("Insufficient feature support: do not force pose conditioning.")
    candidate = geometry["candidates"]["metadata"]
    images = review["images"]
    if len(images) != 2 or len({im["id"] for im in images}) != 2:
        raise ValueError("Exactly two distinct reviewed images are required.")
    source_images = {im["id"]: im for im in source["images"]}
    paths, intrinsics, sizes = [], [], []
    for i, im in enumerate(images):
        if im["id"] not in source_images or im["sha256"] != source_images[im["id"]]["sha256"]:
            raise ValueError("Image order/provenance does not match the corrected capture.")
        current = source_images[im["id"]]
        path = local_file(capture.parent, current["file"])
        if sha256(path) != current["sha256"]:
            raise ValueError("Corrected image hash mismatch.")
        if current.get("output_camera_type") != "pinhole" or current.get("output_distortion") != [0, 0]:
            raise ValueError("Only corrected pinhole inputs are supported.")
        with Image.open(path) as photo:
            if (list(photo.size) != current["image_size"] or photo.getexif().get(274, 1) != 1 or
                    photo.width*photo.height > 12_000_000):
                raise ValueError("Unsupported image size/orientation.")
            sizes.append(photo.size)
        with Image.open(local_file(capture.parent, current["valid_mask"])) as valid:
            if valid.size != sizes[-1] or valid.mode != "L" or not (np.asarray(valid) == 255).all():
                raise ValueError("This bounded comparison requires fully valid corrected pixels.")
        size = (min(review["settings"]["feature_width"], sizes[-1][0]),
                round(sizes[-1][1]*min(1, review["settings"]["feature_width"]/sizes[-1][0])))
        k = np.asarray(current["output_intrinsics"], dtype=float)
        if not np.allclose(resize_intrinsics(k, sizes[-1], size), candidate["intrinsics"][i], atol=1e-6):
            raise ValueError("Feature pose used different intrinsics or resize conventions.")
        paths.append(path)
        intrinsics.append(k)
    if len(set(sizes)) != 1:
        raise ValueError("Equal-size images are required.")
    rotation = np.asarray(candidate["rotation_world0_to_camera1"], dtype=float)
    translation = np.asarray(candidate["translation_world0_to_camera1_unit_baseline"], dtype=float)
    if (rotation.shape != (3, 3) or translation.shape != (3,) or
            not np.isfinite(rotation).all() or not np.isfinite(translation).all() or
            not np.allclose(rotation @ rotation.T, np.eye(3), atol=1e-6) or
            not np.isclose(np.linalg.det(rotation), 1, atol=1e-6) or
            not np.isclose(np.linalg.norm(translation), 1, atol=1e-6)):
        raise ValueError("Invalid tentative unit-baseline relative pose.")
    extrinsics = np.stack([np.eye(4), np.eye(4)])
    extrinsics[1, :3, :3], extrinsics[1, :3, 3] = rotation, translation
    matches_path = local_file(pose_review.parent, "matches.npz")
    if sha256(matches_path) != review["matches_sha256"]:
        raise ValueError("Saved feature correspondences changed.")
    with np.load(matches_path, allow_pickle=False) as data:
        matches = {key: data[key] for key in ("points0", "points1", "train", "fundamental_sampson_px")}
    n = geometry["match_count"]
    if (matches["points0"].shape != (n, 2) or matches["points1"].shape != (n, 2) or
            matches["train"].shape != (n,) or matches["train"].dtype != bool or
            matches["fundamental_sampson_px"].shape != (n,) or
            int(matches["train"].sum()) != geometry["train_count"] or
            int((~matches["train"]).sum()) != geometry["held_out_count"] or
            geometry["held_out_count"] < 10):
        raise ValueError("Invalid frozen training/holdout correspondence split.")
    for key in ("points0", "points1"):
        if (not np.isfinite(matches[key]).all() or (matches[key] < 0).any() or
                (matches[key][:, 0] > size[0]-1).any() or (matches[key][:, 1] > size[1]-1).any()):
            raise ValueError("Feature coordinates exceed the reviewed image.")
    return source, review, paths, np.stack(intrinsics), extrinsics, matches, size


def conditioning_intrinsics(full_k, original_size, processed_size):
    """Compensate upstream row-only K resize, NOT the actual camera calibration."""
    desired = np.stack([resize_intrinsics(k, original_size, processed_size) for k in full_k])
    api_input = desired.copy()
    api_input[:, 0] *= original_size[0]/processed_size[0]
    api_input[:, 1] *= original_size[1]/processed_size[1]
    return api_input, desired


def baseline_length(extrinsics):
    extrinsics = np.asarray(extrinsics)
    if extrinsics.shape not in ((2, 3, 4), (2, 4, 4)) or not np.isfinite(extrinsics).all():
        raise ValueError("Exactly two finite camera extrinsics are required.")
    centers = np.stack([-e[:3, :3].T @ e[:3, 3] for e in extrinsics])
    baseline = float(np.linalg.norm(centers[1]-centers[0]))
    if not np.isfinite(baseline) or baseline <= 1e-6:
        raise ValueError("Degenerate two-camera baseline; no depth scale can be imposed.")
    return baseline


def impose_two_view_cameras(raw, poses, desired_k):
    """Only scalar scale is identifiable from two centers; never fit full Sim(3)."""
    validate_prediction(raw, 2)
    predicted_baseline, input_baseline = baseline_length(raw["extrinsics"]), baseline_length(poses)
    scale = input_baseline/predicted_baseline
    result = {key: value.copy() for key, value in raw.items()}
    result.update(network_depth=raw["depth"].copy(), network_intrinsics=raw["intrinsics"].copy(),
                  network_extrinsics=raw["extrinsics"].copy(),
                  depth=raw["depth"]*scale, intrinsics=desired_k.astype(np.float32),
                  extrinsics=poses[:, :3].astype(np.float32))
    return result, dict(predicted_baseline_arbitrary_units=predicted_baseline,
                        imposed_baseline_arbitrary_units=input_baseline, depth_multiplier=scale,
                        method="Positive pair-baseline ratio only; no full position-only Sim(3) fit.",
                        cameras_imposed_not_independently_verified=True)


def model_comparison(paths, cfg, full_k, extrinsics):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from huggingface_hub import snapshot_download
    from depth_anything_3.api import DepthAnything3

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is required; no model/device substitution.")
    start = time.perf_counter()
    checkpoint = snapshot_download(MODEL, revision=REVISION, local_files_only=True,
                                   allow_patterns=["config.json", "model.safetensors"])
    model = DepthAnything3.from_pretrained(checkpoint).to("cuda").eval()
    load_seconds = time.perf_counter()-start
    phases, timings = {}, {}
    api_k, desired, adapter = None, None, None
    for name in ("unconditioned", "pose_conditioned"):
        if name == "pose_conditioned":
            original_size = tuple(read_image_size(paths[0]))
            h, w = phases["unconditioned"]["depth"].shape[1:]
            api_k, desired = conditioning_intrinsics(full_k, original_size, (w, h))
        torch.manual_seed(cfg["seed"])
        torch.cuda.reset_peak_memory_stats()
        torch.cuda.synchronize()
        start = time.perf_counter()
        if name == "unconditioned":
            result = model.inference([str(path) for path in paths], process_res=cfg["process_res"],
                                     process_res_method="upper_bound_resize", use_ray_pose=True)
        else:
            # The pinned inference() always invokes a position-only Umeyama fit,
            # even with align_to_input_ext_scale=False. Two centers have rank 1,
            # so that fit is necessarily degenerate. Use the same pinned input/
            # forward/output path, stopping before that postprocessing stage.
            imgs_cpu, ex, ink = model._preprocess_inputs(
                [str(path) for path in paths], extrinsics.astype(np.float32),
                api_k.astype(np.float32), cfg["process_res"], "upper_bound_resize")
            if not np.allclose(ink.numpy(), desired, atol=1e-4):
                raise ValueError("Pinned input processor no longer realizes the intended pixel-center K.")
            imgs, ex_t, in_t = model._prepare_model_inputs(imgs_cpu, ex, ink)
            ex_normalized = model._normalize_extrinsics(ex_t.clone())
            with torch.inference_mode():
                raw_output = model.forward(imgs, ex_normalized, in_t,
                                           export_feat_layers=[], use_ray_pose=True)
            result = model._convert_to_prediction(raw_output)
            result = model._add_processed_images(result, imgs_cpu)
        torch.cuda.synchronize()
        timings[name] = dict(elapsed_seconds=time.perf_counter()-start,
                             peak_allocated_mib=torch.cuda.max_memory_allocated()/1024**2)
        phases[name] = dict(depth=result.depth, confidence=result.conf, intrinsics=result.intrinsics,
                            extrinsics=result.extrinsics, rgb=result.processed_images)
        if name == "pose_conditioned":
            phases[name], adapter = impose_two_view_cameras(phases[name], extrinsics, desired)
            phases[name]["normalized_conditioning_extrinsics"] = ex_normalized[0].cpu().numpy()
    return phases, dict(model=MODEL, revision=REVISION, model_license="Apache-2.0",
                        upstream_source_revision="3d835ec1a5802d64a8b8b15f817a1ab54809bfe4",
                        torch=torch.__version__, cuda=torch.version.cuda, gpu=torch.cuda.get_device_name(),
                        process_res=cfg["process_res"], use_ray_pose=True,
                        checkpoint_load_seconds=load_seconds, phases=timings,
                        two_view_alignment_adapter=adapter,
                        pinned_private_processor_helpers_used=True, upstream_source_modified=False,
                        model_download_allowed=False), api_k, desired


def read_image_size(path):
    with Image.open(path) as photo:
        return photo.size


def resize_points(points, source_size, target_size):
    return (np.asarray(points, dtype=float)+0.5)*(np.asarray(target_size)/source_size)-0.5


def sample_bilinear(image, uv):
    h, w = image.shape
    valid = (np.isfinite(uv).all(axis=1) & (uv[:, 0] >= 0) & (uv[:, 0] <= w-1) &
             (uv[:, 1] >= 0) & (uv[:, 1] <= h-1))
    values = np.full(len(uv), np.nan)
    xy = uv[valid]
    low = np.floor(xy).astype(int)
    high = np.minimum(low+1, [w-1, h-1])
    weight = xy-low
    x, y, x1, y1 = low[:, 0], low[:, 1], high[:, 0], high[:, 1]
    dx, dy = weight[:, 0], weight[:, 1]
    values[valid] = ((1-dx)*(1-dy)*image[y, x] + dx*(1-dy)*image[y, x1] +
                     (1-dx)*dy*image[y1, x] + dx*dy*image[y1, x1])
    return values, valid


def depth_correspondence(arrays, points0, points1, feature_size, source, target):
    """Project actual predicted depth at a held-out source match into the other view."""
    h, w = arrays["depth"].shape[1:]
    points = (points0, points1)
    uv = [resize_points(p, feature_size, (w, h)) for p in points]
    source_depth, inside_s = sample_bilinear(arrays["depth"][source], uv[source])
    target_depth, inside_t = sample_bilinear(arrays["depth"][target], uv[target])
    rays = np.column_stack((uv[source], np.ones(len(points0)))) @ np.linalg.inv(arrays["intrinsics"][source]).T
    camera_s = rays*source_depth[:, None]
    e0, e1 = arrays["extrinsics"][source], arrays["extrinsics"][target]
    world = (camera_s-e0[:, 3]) @ e0[:, :3]
    camera_t = world @ e1[:, :3].T+e1[:, 3]
    projected = camera_t @ arrays["intrinsics"][target].T
    valid = inside_s & inside_t & np.isfinite(camera_t).all(axis=1) & (camera_t[:, 2] > 1e-8)
    uv_target = np.full((len(points0), 2), np.nan)
    uv_target[valid] = projected[valid, :2]/projected[valid, 2, None]
    predicted_feature = resize_points(uv_target, (w, h), feature_size)
    errors = np.full(len(points0), np.nan)
    discrepancy = np.full(len(points0), np.nan)
    errors[valid] = np.linalg.norm(predicted_feature[valid]-points[target][valid], axis=1)
    z = camera_t[valid, 2]
    discrepancy[valid] = np.abs(z-target_depth[valid])/np.maximum(z, target_depth[valid])
    return dict(valid=valid, reprojection_px=errors, relative_depth_discrepancy=discrepancy,
                predicted_feature_points=predicted_feature)


def metrics(values, selection):
    valid = selection & values["valid"]
    result = dict(selected_match_count=int(selection.sum()), evaluated_count=int(valid.sum()),
                  invalid_or_behind_camera=int(selection.sum()-valid.sum()))
    if valid.any():
        errors = values["reprojection_px"][valid]
        discrepancy = values["relative_depth_discrepancy"][valid]
        result.update(depth_reprojection_median_px=float(np.median(errors)),
                      depth_reprojection_p90_px=float(np.percentile(errors, 90)),
                      fraction_within_2px=float(np.mean(errors <= 2)),
                      observed_target_relative_depth_median=float(np.median(discrepancy)))
    return result


def evaluate(phases, matches, feature_size, threshold):
    held = ~matches["train"]
    f_subset = held & (matches["fundamental_sampson_px"] <= threshold)
    reports, values = {}, {}
    for name, arrays in phases.items():
        directions, raw = [], []
        for source, target in ((0, 1), (1, 0)):
            result = depth_correspondence(arrays, matches["points0"], matches["points1"],
                                          feature_size, source, target)
            directions.append(dict(source=source, target=target,
                                   all_held_out=metrics(result, held),
                                   frozen_f_held_out_inliers=metrics(result, f_subset)))
            raw.append(result)
        reports[name] = directions
        values[name] = raw
    return reports, values


def preview(phases, matches, values, held, output, images):
    rows = []
    ranges = {}
    for i, image in enumerate(images):
        ident = image["id"]
        row = Image.new("RGB", (1680, 248), "#202020")
        draw = ImageDraw.Draw(row)
        panels = [("RGB", phases["unconditioned"]["rgb"][i].astype(np.uint8))]
        for name in ("unconditioned", "camera_override_control", "pose_conditioned"):
            depth = phases[name]["depth"]
            low, high = np.percentile(depth, [2, 98])
            ranges[name] = [float(low), float(high)]
            gray = (255*(1-np.clip((depth[i]-low)/max(float(high-low), 1e-8), 0, 1))).astype(np.uint8)
            panels.append((name+" depth (own scale)", gray))
        conf = phases["pose_conditioned"]["confidence"]
        lo, hi = np.percentile(conf, [2, 98])
        panels.append(("Conditioned confidence (not probability)",
                       (255*np.clip((conf[i]-lo)/max(float(hi-lo), 1e-8), 0, 1)).astype(np.uint8)))
        for col, (label, array) in enumerate(panels):
            row.paste(Image.fromarray(array).convert("RGB").resize((336, 196)), (col*336, 22))
            draw.text((col*336+4, 4), label, fill="white")
        draw.text((4, 226), f"{ident} | {image['creator']['username']} via Mapillary | CC BY-SA 4.0 | depth panels independently scaled, NOT meters", fill="white")
        rows.append(row)
    sheet = Image.new("RGB", (1680, 248*len(rows)), "#202020")
    for i, row in enumerate(rows):
        sheet.paste(row, (0, 248*i))
    sheet.save(output / "conditioned_comparison.jpg")
    overlay = Image.new("RGB", (1280, 1200), "#202020")
    for row, name in enumerate(("unconditioned", "camera_override_control", "pose_conditioned")):
        for col, (source, target) in enumerate(((0, 1), (1, 0))):
            picture = Image.fromarray(phases[name]["rgb"][target].astype(np.uint8)).resize((640, 360))
            draw = ImageDraw.Draw(picture)
            # Both phases are evaluated at identical, frozen observed coordinates.
            feature_size = (matches["feature_width"], matches["feature_height"])
            expected = resize_points(matches["points"+str(target)], feature_size, (640, 360))
            predicted = resize_points(values[name][source]["predicted_feature_points"], feature_size, (640, 360))
            for j in np.nonzero(held & values[name][source]["valid"])[0]:
                x, y = expected[j]
                px, py = predicted[j]
                draw.ellipse((x-3, y-3, x+3, y+3), outline="#66ff66", width=2)
                if np.isfinite([px, py]).all() and abs(px) < 10000 and abs(py) < 10000:
                    draw.line((x, y, px, py), fill="#ffaa44")
                    draw.ellipse((px-2, py-2, px+2, py+2), outline="#ffaa44")
            overlay.paste(picture, (col*640, row*400+22))
            ImageDraw.Draw(overlay).text((col*640+4, row*400+4), f"{name}: {source} -> {target}; observed green / depth projection orange", fill="white")
    users = ", ".join(sorted({image["creator"]["username"] for image in images}))
    ImageDraw.Draw(overlay).text((4, 1184), f"{users} via Mapillary | CC BY-SA 4.0 | PRIVATE hypothesis comparison; no calibration approval", fill="white")
    overlay.save(output / "held_out_depth_reprojection.jpg")
    return ranges


def run(capture, pose_review, output, acknowledge=False, runner=None):
    source, review, paths, k, poses, matches, feature_size = load_inputs(capture, pose_review, acknowledge)
    cfg = read_json(ROOT / "config/corner.json")
    if (cfg["model"] != MODEL or cfg["model_revision"] != REVISION or
            cfg["device"] != "cuda" or cfg["process_res"] != 336):
        raise ValueError("Requires the verified pinned SMALL/CUDA/336 configuration.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty output folder.")
    output.mkdir(parents=True, exist_ok=True)
    report = dict(kind="REAL_IMAGE_POSE_CONDITIONED_DEPTH_COMPARISON_NOT_METRIC_RECONSTRUCTION",
                  created_utc=datetime.now(timezone.utc).isoformat(), status="IN_PROGRESS",
                  processing_scope="Separately user-authorized private conditional-depth feasibility comparison",
                  source_record_sha256=sha256(capture), pose_review_sha256=sha256(pose_review),
                  matches_sha256=review["matches_sha256"], license_basis=source["license_basis"],
                  network_used=False, model_ran=False, mesh_generated=False, map_modified=False,
                  calibration_certified=False, metric_scale_known=False,
                  permission_to_integrate_with_map=False, redistribution_approved=False,
                  focal_identifiability_warning=review["geometry"].get("focal_identifiability_warning"),
                  conditioning_world_to_camera_unit_baseline=poses.tolist(),
                  original_rectified_intrinsics=k.tolist(),
                  images=[dict(id=im["id"], source_url=im["source_url"], creator=im["creator"],
                               corrected_sha256=im["sha256"]) for im in review["images"]])
    write_json(output / "conditioned_depth.json", report)
    phases, runtime, api_k, desired_k = (runner or model_comparison)(paths, cfg, k, poses)
    if set(phases) != {"unconditioned", "pose_conditioned"}:
        raise ValueError("Both inference phases are required.")
    for arrays in phases.values():
        validate_prediction(arrays, 2)
    if phases["unconditioned"]["depth"].shape != phases["pose_conditioned"]["depth"].shape:
        raise ValueError("Inference phases must use identical processing shapes.")
    if not np.array_equal(phases["unconditioned"]["rgb"], phases["pose_conditioned"]["rgb"]):
        raise ValueError("Processed RGB differs between inference phases; comparison is not controlled.")
    conditioned = phases["pose_conditioned"]
    if (not np.allclose(conditioned["intrinsics"], desired_k, atol=1e-4) or
            not np.allclose(conditioned["extrinsics"], poses[:, :3], atol=1e-4)):
        raise ValueError("Conditioned-camera adapter contract changed.")
    control, control_scaling = impose_two_view_cameras(phases["unconditioned"], poses, desired_k)
    phases = dict(unconditioned=phases["unconditioned"],
                  camera_override_control=control, pose_conditioned=conditioned)
    diagnostics, raw = evaluate(phases, matches, feature_size, review["settings"]["ransac_threshold_px"])
    for name, arrays in phases.items():
        np.savez_compressed(output / (name+".npz"), **arrays)
    matches.update(feature_width=feature_size[0], feature_height=feature_size[1])
    ranges = preview(phases, matches, raw, ~matches["train"], output, review["images"])
    lines = ["# Private conditional-depth comparison", "",
             "Ordinary-user CC BY-SA 4.0 basis, with original source-record exceptions/caveats.",
             "https://creativecommons.org/licenses/by-sa/4.0/", "https://www.mapillary.com/terms", "",
             "Changes: radial correction, model inference, resizing, depth/confidence and reprojection overlays.",
             "DA3-SMALL model: Apache-2.0; this does not relicense source images.", ""]
    for im in review["images"]:
        user = im["creator"]["username"]
        lines.append(f"- [{im['id']}]({im['source_url']}) by [{user}](https://www.mapillary.com/app/user/{user}) via Mapillary.")
    (output / "ATTRIBUTION.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    report.update(status="COMPLETED_PENDING_COMPARISON_REVIEW", model_ran=True, runtime=runtime,
                  depth_shape=list(conditioned["depth"].shape), feature_evaluation_size=list(feature_size),
                  conditioned_cameras_imposed_by_adapter=True,
                  camera_override_control=dict(
                      method="Unconditioned network depth with identical imposed cameras and pair-baseline scaling; no conditioned forward pass.",
                      baseline_scaling=control_scaling),
                  api_input_intrinsics_with_resize_compensation=np.asarray(api_k).tolist(),
                  target_physical_intrinsics_at_processed_resolution=np.asarray(desired_k).tolist(),
                  resize_note="API input K compensates upstream row-only resize to realize pixel-center-correct processed K; not recalibration.",
                  depth_scale_note="Conditioned depth uses only the positive pair-baseline ratio to impose arbitrary unit-baseline scale, NOT meters; raw network outputs retained.",
                  evaluation_note="Primary: all frozen held-out feature matches; secondary: same frozen F-inlier subset for ALL variants. No triangulated depth substituted.",
                  diagnostics=diagnostics, independently_normalized_depth_display_ranges=ranges,
                  prediction_sha256={name: sha256(output/(name+".npz")) for name in phases})
    write_json(output / "conditioned_depth.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--pose-review", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-local-inference", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.capture, args.pose_review, args.output, args.allow_local_inference)
        print(f"Offline unconditioned/conditioned comparison complete: {result['depth_shape']}; no mesh/map changes.")
    except (ValueError, OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

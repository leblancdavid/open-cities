"""Offline SIFT/held-out epipolar and tentative relative-pose review.

No inference, download, calibration certification, mesh or map changes.
"""
import argparse
from datetime import datetime, timezone
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from tools.facade_depth_trial import sha256
from tools.reconstruct import local_file, read_json, write_json

SETTINGS = dict(seed=7, feature_width=960, max_features=8000, lowe_ratio=0.75,
                max_matches_per_grid_cell=40, grid_columns=4, grid_rows=3,
                held_out_fraction=0.25, ransac_threshold_px=1.5,
                ransac_probability=0.999, max_iterations=10000,
                focal_sensitivity_scales=[0.8, 1.3])


def resize_intrinsics(k, source_size, target_size):
    k = np.asarray(k, dtype=float).copy()
    if (k.shape != (3, 3) or not np.isfinite(k).all() or
            k[0, 0] <= 0 or k[1, 1] <= 0 or
            not np.allclose(k[2], [0, 0, 1]) or abs(np.linalg.det(k)) < 1e-8):
        raise ValueError("Invalid candidate camera intrinsics.")
    sx, sy = np.asarray(target_size)/np.asarray(source_size)
    # OpenCV image resizing uses half-pixel centers, unlike upstream DA3's
    # explicit K scaling. This review is a classical feature-camera pipeline.
    k[0] *= sx
    k[1] *= sy
    k[0, 2] += (sx-1)/2
    k[1, 2] += (sy-1)/2
    return k


def homogeneous(points):
    return np.column_stack((points, np.ones(len(points))))


def normalized(points, k):
    rays = homogeneous(points) @ np.linalg.inv(k).T
    return rays[:, :2]/rays[:, 2, None]


def sampson_pixels(f, a, b):
    x, y = homogeneous(a), homogeneous(b)
    fx, fty = x @ f.T, y @ f
    numerator = np.abs(np.sum(y*fx, axis=1))
    denominator = np.sqrt((fx[:, :2]**2).sum(axis=1)+(fty[:, :2]**2).sum(axis=1))
    return np.divide(numerator, denominator, out=np.full(len(a), np.inf), where=denominator > 1e-12)


def homography_error(h, a, b):
    forward = homogeneous(a) @ h.T
    backward = homogeneous(b) @ np.linalg.inv(h).T
    with np.errstate(divide="ignore", invalid="ignore"):
        e0 = np.linalg.norm(forward[:, :2]/forward[:, 2, None]-b, axis=1)
        e1 = np.linalg.norm(backward[:, :2]/backward[:, 2, None]-a, axis=1)
    return np.maximum(e0, e1)


def error_stats(errors, threshold):
    finite = errors[np.isfinite(errors)]
    return dict(count=len(errors), inliers=int(np.count_nonzero(errors <= threshold)),
                inlier_fraction=float(np.mean(errors <= threshold)) if len(errors) else 0,
                median_px=float(np.median(finite)) if len(finite) else None,
                p90_px=float(np.percentile(finite, 90)) if len(finite) else None)


def triangulation(a, b, k0, k1, rotation, translation):
    n0, n1 = normalized(a, k0), normalized(b, k1)
    p0 = np.column_stack((np.eye(3), np.zeros(3)))
    p1 = np.column_stack((rotation, translation))
    points4 = cv2.triangulatePoints(p0, p1, n0.T, n1.T).T
    finite = np.abs(points4[:, 3]) > 1e-10
    points = np.zeros((len(a), 3))
    points[finite] = points4[finite, :3]/points4[finite, 3, None]
    camera1 = points @ rotation.T+translation
    positive = finite & (points[:, 2] > 1e-8) & (camera1[:, 2] > 1e-8)
    rays0 = homogeneous(n0)
    rays1 = homogeneous(n1) @ rotation
    cosine = np.sum(rays0*rays1, axis=1)/(np.linalg.norm(rays0, axis=1)*np.linalg.norm(rays1, axis=1))
    angles = np.degrees(np.arccos(np.clip(cosine, -1, 1)))
    reprojection = np.full(len(a), np.inf)
    if positive.any():
        projected0 = points[positive] @ k0.T
        projected1 = camera1[positive] @ k1.T
        err0 = np.linalg.norm(projected0[:, :2]/projected0[:, 2, None]-a[positive], axis=1)
        err1 = np.linalg.norm(projected1[:, :2]/projected1[:, 2, None]-b[positive], axis=1)
        reprojection[positive] = np.maximum(err0, err1)
    return dict(positive=positive, parallax=angles, reprojection=reprojection)


def fit_pose(a, b, train, k0, k1, seed=7):
    cv2.setRNGSeed(seed)
    norm0, norm1 = normalized(a, k0), normalized(b, k1)
    focal = float(np.mean([k0[0, 0], k0[1, 1], k1[0, 0], k1[1, 1]]))
    e, mask = cv2.findEssentialMat(
        norm0[train], norm1[train], np.eye(3), method=cv2.RANSAC,
        prob=SETTINGS["ransac_probability"], threshold=SETTINGS["ransac_threshold_px"]/focal,
        maxIters=SETTINGS["max_iterations"])
    if e is None or mask is None:
        raise ValueError("Essential matrix estimation failed.")
    candidates = []
    for start in range(0, e.shape[0], 3):
        candidate = e[start:start+3]
        if candidate.shape != (3, 3):
            continue
        count, r, t, recovered = cv2.recoverPose(
            candidate, norm0[train], norm1[train], np.eye(3), mask=mask.copy())
        candidates.append((int(count), candidate, r, t[:, 0]))
    if not candidates:
        raise ValueError("No usable essential matrix candidate.")
    count, e, r, t = max(candidates, key=lambda item: item[0])
    f = np.linalg.inv(k1).T @ e @ np.linalg.inv(k0)
    errors = sampson_pixels(f, a, b)
    triangulated = triangulation(a, b, k0, k1, r, t)
    return dict(e=e, rotation=r, translation=t, errors=errors,
                train_cheirality_count=count, triangulated=triangulated)


def pose_summary(pose, train):
    held = ~train
    eligible = held & (pose["errors"] <= SETTINGS["ransac_threshold_px"])
    positive = eligible & pose["triangulated"]["positive"]
    result = dict(
        train=error_stats(pose["errors"][train], SETTINGS["ransac_threshold_px"]),
        held_out=error_stats(pose["errors"][held], SETTINGS["ransac_threshold_px"]),
        train_cheirality_count=pose["train_cheirality_count"],
        held_out_cheirality_fraction=(float(positive.sum()/eligible.sum()) if eligible.any() else 0),
        held_out_positive_count=int(positive.sum()),
        rotation_world0_to_camera1=pose["rotation"].tolist(),
        translation_world0_to_camera1_unit_baseline=pose["translation"].tolist())
    if positive.any():
        result.update(held_out_parallax_median_deg=float(np.median(pose["triangulated"]["parallax"][positive])),
                      held_out_reprojection_median_px=float(np.median(pose["triangulated"]["reprojection"][positive])),
                      held_out_reprojection_p90_px=float(np.percentile(pose["triangulated"]["reprojection"][positive], 90)))
    return result


def angle_degrees(a, b):
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b)/(np.linalg.norm(a)*np.linalg.norm(b)), -1, 1))))


def analyze_matches(a, b, cameras, image_size):
    if len(a) < 40:
        raise ValueError("At least 40 filtered matches are required for held-out review.")
    # Split ONCE before any model fit; do not optimize focal length on held-out data.
    permutation = np.random.default_rng(SETTINGS["seed"]).permutation(len(a))
    train = np.ones(len(a), dtype=bool)
    train[permutation[:max(10, round(len(a)*SETTINGS["held_out_fraction"]))]] = False
    threshold = SETTINGS["ransac_threshold_px"]
    cv2.setRNGSeed(SETTINGS["seed"])
    f, fm = cv2.findFundamentalMat(a[train], b[train], cv2.USAC_MAGSAC, threshold, 0.999, 10000)
    h, hm = cv2.findHomography(a[train], b[train], cv2.RANSAC, threshold,
                             maxIters=10000, confidence=0.999)
    if f is None or f.shape != (3, 3) or h is None:
        raise ValueError("Insufficient geometric support for fundamental/homography models.")
    ferr, herr = sampson_pixels(f, a, b), homography_error(h, a, b)
    held_f = (~train) & (ferr <= threshold)
    # The H test uses max forward/backward transfer distance; E/F use Sampson
    # distance. This overlap is a conservative heuristic, not a model Bayes factor.
    planar_fraction = float(np.mean(herr[held_f] <= threshold)) if held_f.any() else 1
    report = dict(
        match_count=len(a), train_count=int(train.sum()), held_out_count=int((~train).sum()),
        fundamental=dict(train=error_stats(ferr[train], threshold), held_out=error_stats(ferr[~train], threshold)),
        homography=dict(train=error_stats(herr[train], threshold), held_out=error_stats(herr[~train], threshold),
                        fraction_of_held_out_f_inliers_explained=planar_fraction),
        candidates={})
    pose_arrays = {}
    for name, (k0, k1) in cameras.items():
        try:
            pose = fit_pose(a, b, train, k0, k1)
            summary = pose_summary(pose, train)
            summary["intrinsics"] = [k0.tolist(), k1.tolist()]
            # Resample TRAINING data only; held-out set remains untouched.
            rotations, translations = [], []
            train_indices = np.nonzero(train)[0]
            for seed in (11, 19, 29):
                selected = np.random.default_rng(seed).choice(train_indices, max(8, int(0.8*len(train_indices))), replace=False)
                subset = np.zeros(len(train), dtype=bool)
                subset[selected] = True
                repeat = fit_pose(a, b, subset, k0, k1, seed)
                delta = repeat["rotation"] @ pose["rotation"].T
                rotations.append(float(np.degrees(np.arccos(np.clip((np.trace(delta)-1)/2, -1, 1)))))
                translations.append(angle_degrees(repeat["translation"], pose["translation"]))
            summary["training_subsample_pose_spread"] = dict(
                seeds=[11, 19, 29], rotation_difference_deg=rotations,
                translation_direction_difference_deg=translations)
            report["candidates"][name] = summary
            pose_arrays[name+"_sampson_px"] = pose["errors"]
        except (ValueError, cv2.error):
            report["candidates"][name] = dict(status="FIT_FAILED_NO_POSE_APPROVAL")
    width, height = image_size
    coverage = []
    for points in (a, b):
        cells = {(min(3, int(x*4/width)), min(2, int(y*3/height))) for x, y in points[held_f]}
        coverage.append(len(cells))
    report["held_out_f_inlier_grid_coverage_4x3"] = coverage
    report["homography_dominance_warning"] = planar_fraction >= 0.85
    meta = report["candidates"].get("metadata", {})
    enough = (meta.get("held_out", {}).get("inliers", 0) >= 12 and
              meta.get("held_out", {}).get("inlier_fraction", 0) >= 0.6 and
              meta.get("held_out_cheirality_fraction", 0) >= 0.85 and
              meta.get("held_out_parallax_median_deg", 0) >= 1 and
              max(meta.get("training_subsample_pose_spread", {}).get("rotation_difference_deg", [180])) <= 3 and
              max(meta.get("training_subsample_pose_spread", {}).get("translation_direction_difference_deg", [180])) <= 10 and
              min(coverage) >= 6 and not report["homography_dominance_warning"])
    report["metadata_pose_check_passed_heuristics"] = enough
    alternatives = [value for name, value in report["candidates"].items()
                    if name.startswith("metadata_focal_") and "held_out" in value]
    report["focal_identifiability_warning"] = any(
        abs(candidate["held_out"]["inlier_fraction"]-meta.get("held_out", {}).get("inlier_fraction", 0)) <= 0.1 and
        candidate["held_out"]["median_px"] is not None and
        meta.get("held_out", {}).get("median_px") is not None and
        abs(candidate["held_out"]["median_px"]-meta["held_out"]["median_px"]) <= 0.25
        for candidate in alternatives)
    report["decision"] = ("METADATA_POSE_PLAUSIBLE_REQUIRES_FURTHER_VALIDATION" if enough
                          else "INSUFFICIENT_SUPPORT_FOR_APPROVED_CAMERA_POSES")
    report["calibration_certified"] = False
    report["metric_scale_known"] = False
    return report, dict(points0=a, points1=b, train=train, fundamental_sampson_px=ferr,
                        homography_symmetric_max_px=herr, **pose_arrays)


def static_inputs(capture, annotations, depth_trial, acknowledge):
    if not acknowledge:
        raise ValueError("--allow-local-review-processing is required.")
    record, notes = read_json(capture), read_json(annotations)
    depth = read_json(depth_trial) if depth_trial else None
    if (record.get("kind") != "OFFLINE_RADIAL_UNDISTORTION_REVIEW_NOT_AI_RECONSTRUCTION" or
            notes.get("kind") != "HAND_REVIEWED_STATIC_FEATURE_REGIONS" or
            notes.get("undistortion_sha256") != sha256(capture)):
        raise ValueError("Static-region annotations do not match a real rectified review.")
    if depth is not None and (depth.get("kind") != "REAL_IMAGE_DA3_DEPTH_FEASIBILITY_NOT_CALIBRATED_RECONSTRUCTION" or
            depth.get("input_record_sha256") != sha256(capture) or depth.get("model_ran") is not True):
        raise ValueError("Depth comparison must match the same rectified capture.")
    views = notes.get("images", [])
    if len(views) != 2 or len({v["id"] for v in views}) != 2:
        raise ValueError("Select two distinct views.")
    by_id = {im["id"]: im for im in record["images"]}
    depth_by_id = {im["id"]: im for im in depth["images"]} if depth else {}
    comparisons = {im["image_id"]: im for im in depth["camera_reference_comparison"]} if depth else {}
    prepared = []
    for view in views:
        ident = view["id"]
        if ident not in by_id or (depth and (ident not in depth_by_id or ident not in comparisons)):
            raise ValueError("Static-region image is missing from a source record.")
        im = by_id[ident]
        path = local_file(capture.parent, im["file"])
        if (sha256(path) != im["sha256"] or
                (depth and depth_by_id[ident]["corrected_sha256"] != im["sha256"])):
            raise ValueError("Corrected image provenance/hash mismatch.")
        if im.get("output_camera_type") != "pinhole" or im.get("output_distortion") != [0, 0]:
            raise ValueError("Only corrected pinhole views are supported.")
        with Image.open(path) as photo:
            if list(photo.size) != im["image_size"] or photo.getexif().get(274, 1) != 1:
                raise ValueError("Image dimensions/orientation changed.")
            if photo.width*photo.height > 12_000_000:
                raise ValueError("Image exceeds pixel cap.")
            rgb = photo.convert("RGB")
        with Image.open(local_file(capture.parent, im["valid_mask"])) as valid:
            if valid.mode != "L" or valid.size != rgb.size or not np.isin(np.asarray(valid), [0, 255]).all():
                raise ValueError("Invalid rectification validity mask.")
            mask = valid.copy()
        draw = ImageDraw.Draw(mask)
        for polygon in view.get("exclude_polygons", []):
            p = np.asarray(polygon, dtype=float)
            if (p.ndim != 2 or p.shape[1] != 2 or len(p) < 3 or not np.isfinite(p).all() or
                    (p < 0).any() or (p[:, 0] >= rgb.width).any() or (p[:, 1] >= rgb.height).any()):
                raise ValueError("Excluded polygon is outside the corrected image.")
            draw.polygon([tuple(point) for point in p], fill=0)
        size = (min(SETTINGS["feature_width"], rgb.width),
                round(rgb.height*min(1, SETTINGS["feature_width"]/rgb.width)))
        array = cv2.resize(np.asarray(rgb), size, interpolation=cv2.INTER_AREA)
        # Reduce descriptor boundary contamination; this fixed margin does not
        # guarantee isolation of every large-scale SIFT descriptor's support.
        feature_mask = np.asarray(mask.resize(size, Image.Resampling.NEAREST)).copy()
        feature_mask = cv2.erode(feature_mask, np.ones((17, 17), np.uint8))
        entry = dict(image=im, rgb=array, mask=feature_mask,
                     metadata_k=resize_intrinsics(im["output_intrinsics"], rgb.size, size))
        if depth:
            entry["da3_k"] = resize_intrinsics(comparisons[ident]["predicted_intrinsics"],
                                              (depth["depth_shape"][2], depth["depth_shape"][1]), size)
        prepared.append(entry)
    if prepared[0]["rgb"].shape != prepared[1]["rgb"].shape:
        raise ValueError("Equal image sizes are required for this review.")
    return record, prepared


def extract_matches(prepared):
    cv2.setNumThreads(1)
    cv2.setRNGSeed(SETTINGS["seed"])
    sift = cv2.SIFT_create(nfeatures=SETTINGS["max_features"])
    keypoints, descriptors = [], []
    for p in prepared:
        kp, des = sift.detectAndCompute(cv2.cvtColor(p["rgb"], cv2.COLOR_RGB2GRAY), p["mask"])
        if des is None or len(des) < 2:
            raise ValueError("Insufficient features in reviewed static regions.")
        keypoints.append(kp)
        descriptors.append(des)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = matcher.knnMatch(descriptors[0], descriptors[1], k=2)
    backward = matcher.knnMatch(descriptors[1], descriptors[0], k=2)
    reverse = {m.queryIdx: m.trainIdx for pair in backward if len(pair) == 2
               for m, n in [pair] if m.distance < SETTINGS["lowe_ratio"]*n.distance}
    matches = [m for pair in forward if len(pair) == 2 for m, n in [pair]
               if m.distance < SETTINGS["lowe_ratio"]*n.distance and reverse.get(m.trainIdx) == m.queryIdx]
    # Enforce one spatial observation per rounded keypoint pair (SIFT can give
    # several orientation descriptors at one location), then limit dense cells.
    selected, seen, counts = [], set(), {}
    h, w = prepared[0]["rgb"].shape[:2]
    for m in sorted(matches, key=lambda item: item.distance):
        a, b = keypoints[0][m.queryIdx].pt, keypoints[1][m.trainIdx].pt
        key = tuple(round(v) for v in (*a, *b))
        cell = (min(3, int(a[0]*4/w)), min(2, int(a[1]*3/h)))
        if key in seen or counts.get(cell, 0) >= SETTINGS["max_matches_per_grid_cell"]:
            continue
        seen.add(key)
        counts[cell] = counts.get(cell, 0)+1
        selected.append((a, b))
    if not selected:
        raise ValueError("No mutual ratio-tested feature matches.")
    array = np.asarray(selected, dtype=float)
    return array[:, 0], array[:, 1], dict(keypoint_counts=[len(k) for k in keypoints],
                                        mutual_ratio_matches_before_spatial_filter=len(matches),
                                        filtered_match_count=len(selected))


def previews(prepared, arrays, output):
    height, width = prepared[0]["rgb"].shape[:2]
    sheet = Image.new("RGB", (2*width, height+64), "#202020")
    for i, p in enumerate(prepared):
        rgb = p["rgb"].copy()
        rgb[p["mask"] == 0] = (rgb[p["mask"] == 0]*0.2).astype(np.uint8)
        Image.fromarray(rgb).save(output / (p["image"]["id"]+"_static_regions.jpg"))
        sheet.paste(Image.fromarray(rgb), (i*width, 24))
    draw = ImageDraw.Draw(sheet)
    inliers = np.nonzero(arrays["fundamental_sampson_px"] <= SETTINGS["ransac_threshold_px"])[0]
    tentative = len(inliers) == 0
    displayed = np.arange(len(arrays["points0"])) if tentative else inliers
    for index in displayed[::max(1, math.ceil(len(displayed)/80))]:
        a, b = arrays["points0"][index], arrays["points1"][index]
        color = "#aaaaaa" if tentative else ("#70ff70" if not arrays["train"][index] else "#66bbff")
        draw.line((a[0], a[1]+24, b[0]+width, b[1]+24), fill=color, width=1)
        for x, y in ((a[0], a[1]+24), (b[0]+width, b[1]+24)):
            draw.ellipse((x-3, y-3, x+3, y+3), outline=color)
    title = ("INSUFFICIENT SUPPORT: grey tentative matches only; NO accepted pose" if tentative else
             "Mutual SIFT + geometric matches | blue TRAIN / green HELD OUT | dark areas excluded")
    draw.text((8, 5), title, fill="white")
    creators = ", ".join(sorted({p["image"]["creator"]["username"] for p in prepared}))
    draw.text((8, height+36), f"{creators} via Mapillary | CC BY-SA 4.0 ordinary-user basis | PRIVATE geometry review only", fill="white")
    sheet.save(output / "feature_matches.jpg")


def run(capture, annotations, depth_trial, output, acknowledge=False):
    record, prepared = static_inputs(capture, annotations, depth_trial, acknowledge)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty output folder.")
    output.mkdir(parents=True, exist_ok=True)
    report = dict(kind="REAL_IMAGE_FEATURE_POSE_REVIEW_NOT_CALIBRATION_CERTIFICATION",
                  status="IN_PROGRESS", created_utc=datetime.now(timezone.utc).isoformat(),
                  processing_scope="Separately user-authorized private offline feature/relative-pose checks",
                  source_processing_scope=record.get("processing_scope"),
                  permission_to_integrate_with_map=False, redistribution_approved=False,
                  network_used=False, inference_ran=False, map_modified=False,
                  input_record_sha256=sha256(capture), annotations_sha256=sha256(annotations),
                  depth_trial_sha256=sha256(depth_trial) if depth_trial else None, license_basis=record["license_basis"],
                  opencv=cv2.__version__, settings=SETTINGS,
                  images=[p["image"] for p in prepared])
    write_json(output / "pose_review.json", report)
    a, b, features = extract_matches(prepared)
    cameras = {"metadata": tuple(p["metadata_k"] for p in prepared)}
    for scale in SETTINGS["focal_sensitivity_scales"]:
        matrices = [p["metadata_k"].copy() for p in prepared]
        for k in matrices:
            k[0, 0] *= scale
            k[1, 1] *= scale
        cameras["metadata_focal_"+str(scale)] = tuple(matrices)
    if depth_trial:
        cameras["da3_estimated"] = tuple(p["da3_k"] for p in prepared)
    if len(a) >= 40:
        geometry, arrays = analyze_matches(a, b, cameras, (prepared[0]["rgb"].shape[1], prepared[0]["rgb"].shape[0]))
    else:
        geometry = dict(match_count=len(a), required_match_count=40,
                        decision="INSUFFICIENT_MATCHES_NO_POSE_ESTIMATED",
                        metadata_pose_check_passed_heuristics=False, calibration_certified=False,
                        metric_scale_known=False, candidates={})
        arrays = dict(points0=a, points1=b, train=np.zeros(len(a), dtype=bool),
                      fundamental_sampson_px=np.full(len(a), np.inf))
    np.savez_compressed(output / "matches.npz", **arrays)
    previews(prepared, arrays, output)
    (output / "ATTRIBUTION.md").write_text(
        "# Private feature/pose review\n\n" + "\n".join(
            f"- [{p['image']['id']}]({p['image']['source_url']}) by "
            f"[{p['image']['creator']['username']}](https://www.mapillary.com/app/user/{p['image']['creator']['username']}) via Mapillary."
            for p in prepared) +
        "\n\nOrdinary-user CC BY-SA 4.0 default license basis, subject to source-record exceptions.\n"
        "https://creativecommons.org/licenses/by-sa/4.0/\nhttps://www.mapillary.com/terms\n"
        "Changes: radial correction, resizing, exclusion masks, feature/match overlays.\n"
        "No publication, metric-calibration certification or game-integration approval.\n", encoding="utf-8")
    report.update(status="COMPLETED_PENDING_GEOMETRY_REVIEW", features=features,
                  geometry=geometry, matches_sha256=sha256(output / "matches.npz"))
    write_json(output / "pose_review.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--depth-trial", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-local-review-processing", action="store_true")
    args = parser.parse_args()
    try:
        report = run(args.capture, args.annotations, args.depth_trial, args.output,
                     args.allow_local_review_processing)
        print(f"Offline feature review: {report['features']['filtered_match_count']} matches; "
              f"{report['geometry']['decision']}. No map changes.")
    except (ValueError, OSError, cv2.error) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()

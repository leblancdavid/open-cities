# Pose-conditioned depth comparison (private/offline)

**The pose-conditioned run completed, but does not show a clear benefit over
simply imposing the same cameras on unconditioned depth.** No variant is ready
for geometry export. Focal calibration and metric scale remain unresolved.

The previous discovery/undistortion/depth/feature milestone was committed and
pushed as **`881dbf2`** before this follow-up.

## Controlled experiment

Used the closer pair `3081905175359222` / `358568366193854`, contributor
**marker_geo**, 2022-03-30, already downloaded and undistorted locally.
The assumed metadata intrinsics and tentative relative pose come from
[FEATURE_POSE.md](FEATURE_POSE.md), not independent calibration.

Three variants use identical RGB, processing size, frozen training/holdout
split and image correspondences:

1. **Unconditioned:** network estimates depth and cameras.
2. **Camera-override control:** the unconditioned depth, rescaled by its estimated
   pair baseline, with the same assumed K/poses imposed. **No conditioned forward
   pass** is used for this control.
3. **Pose-conditioned:** a separate network forward pass receives K/poses;
   its raw network depth/cameras are retained, then the same type of baseline
   scaling and camera imposition is applied.

Only two network forward passes are required. Both use the cached, pinned
**DA3-SMALL** checkpoint (`e08cab65ca0ec38e7826075418411ab90cab4da3`),
CUDA/RTX 4070, `process_res: 336`, ray-pose head, seed 7.
Outputs are **2 x 196 x 336** per variant. No API requests, model downloads,
package installs or upstream source edits.

## Actual held-out depth errors

For each held-out source feature, sample **the model's predicted depth**, unproject
with that variant's K/pose, project into the other image, and compare against
the held-out observed feature there. Do not substitute triangulated feature
depth. Report errors at the **960 x 540 feature-image resolution**.

Primary metric uses **all 22 frozen held-out matches**, identically in all variants:

| Variant | Median depth reprojection, first → second | Median, second → first |
|---|---:|---:|
| Unconditioned | **27.71 px** | **26.52 px** |
| Camera-override control | **10.12 px** | **10.51 px** |
| Pose-conditioned | **9.74 px** | **11.04 px** |

All 22 matches are evaluable with positive projected depth in each direction.
**None** of these projected matches is within **2 px** for any variant.
The common secondary subset of **19** held-out fundamental-matrix inliers
is also reported; excluding the other matches does not fix the discrepancy.

Conditioned vs control is slightly better in one direction and worse in the
other, without a statistical/generalization study. **Do not credit the large
unconditioned-to-conditioned improvement entirely to neural camera conditioning:**
the control shows that imposing cameras accounts for most of it.

Predicted cross-view depth can appear internally consistent while missing
the actual image correspondences. The earlier **0.19 px** feature-pose result
was from triangulating feature-specific 3D points, **not** from model-predicted
dense depth. It therefore does not contradict these larger errors.

## Pinned upstream two-view failure and bounded adapter

The normal pose-conditioned `DepthAnything3.inference()` call reached inference,
then failed in its automatic **position-only Umeyama alignment**:
`Degenerate covariance rank, Umeyama alignment is not possible`.

Two camera centers have rank-1 centered position covariance, so they do not
identify a full 3D similarity transform. In this pinned implementation,
`align_to_input_ext_scale=False` still enters that alignment function.

The local adapter:

* Uses the same pinned input processor, camera normalization, forward and output
  conversion, stopping **before** the ill-posed alignment stage.
* Supplies an empty feature-export list explicitly, as the normal inference
  path does; the lower-level `None` default is not usable in this source version.
* Preserves raw `network_depth`, `network_intrinsics`, `network_extrinsics` and
  normalized conditioning extrinsics in the conditioned NPZ.
* Computes **only the scalar ratio**
  `imposed_pair_baseline / predicted_pair_baseline` and multiplies depth by it.
* Explicitly assigns the assumed K/poses after scaling, matching the intended
  imposed-camera interpretation, **not a solved global rotation/translation**.
* Rejects zero/invalid baselines; does not invent a third camera or modify the
  upstream checkout.

The target pair baseline is **1 in arbitrary units**, not 1 meter. Applying
the supplied cameras is an assumption/adapter operation, never independent
validation of those cameras or their scale.

Two earlier development attempts remain incomplete under `work/`, rather than
being overwritten or represented as successful comparisons.

## Pixel-center handling

The native DA3 input processor scales K rows without a half-pixel correction.
For this comparison, the desired processed K is defined by the physical
pixel-center resize convention used for feature coordinates:
`cx' = (cx+0.5)*scale_x - 0.5`, likewise for cy.

The adapter computes a compensating **API-input principal point** so that
upstream's row scaling realizes exactly that desired processed K. It verifies
the actual processor result before the conditioned forward pass.
This is an interface correction, **not a newly estimated calibration**;
original metadata and corrected images are unchanged.

The conditioned processed K has `cx=167.5`, `cy=97.5` for both views. Full-size
metadata K, compensated API K and processed K are all recorded separately.
Feature coordinates and depth samples use the same pixel-center transforms
in both directions.

## Private outputs and reproduction

Final directory: `work/mapillary_lodge_conditioned_compare_verified/`.

* `conditioned_comparison.jpg`: RGB, unconditioned/control/conditioned depth,
  conditioned confidence. Depth panels use **independent display ranges**:
  colors are not directly comparable depth values or meters.
* `held_out_depth_reprojection.jpg`: observed features in green; predicted-depth
  projections in orange, for both directions and all three variants.
* `unconditioned.npz`, `camera_override_control.npz`, `pose_conditioned.npz`:
  predictions and raw-network audit arrays where cameras were overridden.
* `conditioned_depth.json`: settings, assumptions, source/model hashes,
  runtime, camera adaptation and per-variant diagnostics.
* `ATTRIBUTION.md`, `assessment.json`: credits, modifications and decision.

```powershell
.\.venv\Scripts\python.exe -m tools.conditioned_depth_compare `
  --capture work\mapillary_lodge_pose_rectified\undistortion.json `
  --pose-review work\mapillary_lodge_pose_adjacent_verified\pose_review.json `
  --output work\mapillary_lodge_conditioned_compare_new `
  --allow-local-inference
```

Requires the existing inference environment and cached model. The tool accepts
only the supported two-view metadata-pose review, with matching hashes,
frozen holdout and fully valid corrected pixels. Output must be new/empty.
There is no model-download/network flag.

**118 Python tests passed**, including **11 new comparison tests**. They test
pixel-center compensation, interpolation, baseline-only scaling/raw retention,
known-depth correspondence projection, deliberately wrong predicted depth,
identical held-out evaluation, input gates and incomplete-output behavior.
Model-free test predictions are synthetic fixtures, separate from real inference.

The ordinary-user CC BY-SA 4.0 license basis and source-record exceptions/
third-party-rights caveats remain unchanged. User authorization covers this
**private feasibility experiment**, not publication or game integration.
No image-derived pixels or NPZ data are committed to Git.

Original photos, rectified images, earlier feature/depth records and the
verified driving-map assets remain unchanged. No mesh, OSM/photo fusion or
Godot physics rerun. Nonpixel summary:
[conditioned_depth_result.json](conditioned_depth_result.json).

## Decision and next work

**Do not export or integrate this depth as verified façade geometry.**
Neither the conditional pose nor dense depth resolves calibration/scale.
Adding independent constraints is more useful than merely repeating this
conditioned run. Options include well-connected additional views with useful
rotation/nonplanar structure, independently calibrated imagery or measured
control/scale.

If testing a training-only depth correction against triangulated static
features, fit it using **training matches only**, keep this held-out set frozen,
and label the result conditional on the same unverified K/poses. Do not optimize
against the held-out errors or reinterpret them as surveyed metric accuracy.

# Offline feature and relative-pose review

**A closer-spaced pair supports a tentative relative pose using metadata-derived
intrinsics. The original DA3 pair does not have enough reliable static matches.
Focal calibration remains ambiguous.** No inference rerun, mesh export or
playable-map changes were made.

## Executed checks

| Pair | Result |
|---|---|
| Original depth pair `285574387082479` → `387949356622802` | **11** filtered static matches: below the 40-match review minimum. No pose fitted. |
| Closer pair `3081905175359222` → `358568366193854` | **90** filtered matches; 68 training / **22 held out** before fitting. |

The closer pair came from the **same eight already-downloaded images** by
**marker_geo**, 2022-03-30. Two additional downloaded frames were undistorted
offline into a new folder; no imagery or model weights were requested.

For the closer pair, with metadata intrinsics:

* **20/22 held-out matches** within the 1.5 px Sampson threshold at **960 x 540**.
* Held-out median Sampson error: **0.275 px**.
* Held-out positive-depth match median reprojection error: **0.192 px**;
  90th percentile **0.578 px** (max of the two image reprojection errors).
* All 20 held-out epipolar inliers triangulate in front of both cameras.
* Median triangulation ray parallax: **14.8°**.
* Three training-only 80% subsamples change rotation by at most **0.96°** and
  translation direction by at most **2.40°** relative to the main fit.
* Held-out fundamental inliers cover **7/12** and **8/12** image grid cells.
* A single homography explains **36.8%** of held-out fundamental inliers at its
  symmetric-transfer threshold. The observed support is not dominated by one
  plane according to this heuristic. H and F/E residuals are different metrics,
  so this is not a formal statistical model-selection test.

Matches and exclusion masks were visually inspected. Correspondences include
opaque sign/frame details, curb and ground, not just blank wall regions.
Repeating paving patterns, approximate exclusions and descriptor support across
mask boundaries can still create erroneous matches. This is not ground-truth
feature annotation or an independently surveyed calibration.

## Important: this does not settle focal length

Fixed **0.8x** and **1.3x** focal hypotheses, with the principal points unchanged,
also explain **20/22** held-out matches, with median Sampson residuals around
**0.27–0.29 px**. They were reported as sensitivity checks, not used to optimize
or silently select a new calibration on the holdout.

Therefore the two-view evidence **cannot distinguish these focal hypotheses**.
It does not prove the metadata K correct, nor that DA3's 24–36% higher focal
estimates are correct. The new pair is not the original depth pair, and no
DA3-intrinsics comparison is invented for it.

The saved relative pose is **conditional on the assumed metadata K**. Camera 0
is the local identity reference; camera 1 uses OpenCV world-to-camera `R, t`.
Translation has **unit norm / arbitrary scale**, not meters, geographic position
or a driving-world pose. The report always keeps:

* `calibration_certified: false`
* `metric_scale_known: false`
* `permission_to_integrate_with_map: false`
* `redistribution_approved: false`

Passing the review's plausibility heuristics is not approval to put the pose or
reconstructed geometry into the game.

## Implementation

`tools.feature_pose_review` uses the existing **OpenCV 4.11.0** inference dependency:

1. Verify corrected image hashes, pinhole model, original dimensions/orientation,
   validity masks and static-region annotation hashes.
2. Apply conservative hand-reviewed exclusions for vehicles, trunks/branches,
   poles, glass and doorway interiors; retain static opaque frame/signage and
   ground detail. An 8 px eroded margin reduces, but does not eliminate, SIFT
   descriptor contamination near exclusions.
3. Resize to a 960 px maximum width. For this classical OpenCV path, transform K
   using pixel centers: `cx' = (cx + 0.5)*scale_x - 0.5`, likewise for cy.
   This differs from the explicitly checked upstream DA3 K-resize implementation;
   the review does not quietly mix the two conventions.
4. Extract at most 8,000 SIFT features per image. Require bidirectional nearest-
   neighbor ratio tests at **0.75**, deduplicate rounded coordinate pairs, and
   limit dense source-grid cells to 40 matches.
5. Split matches once with seed 7, 25% held out. Fit F, H and essential matrices
   on **training data only**. Do not refit on held-out inliers.
6. Recover pose using training cheirality; report held-out epipolar residuals,
   triangulation, reprojection, parallax and spatial coverage.
7. Resample training data with seeds 11/19/29 to check pose sensitivity.
   Retain focal-sensitivity alternatives without choosing a "best calibration."

The original pair was also checked at higher feature widths (1440/1920), with
**11/9** filtered matches; merely increasing resolution did not fix its support.
An unmasked diagnostic had only 18 filtered matches and was not accepted as
static evidence. The final original-pair report records the insufficient-match
outcome, rather than mistaking failure to fit for a successful pose.

## Outputs and reproduction

Private final outputs:

* `work/mapillary_lodge_pose_original_verified/`: insufficient original pair.
* `work/mapillary_lodge_pose_adjacent_verified/`: closer-pair result.
* `work/mapillary_lodge_pose_rectified/`: newly corrected closer frames and
  `pose_static_regions.json`.

Each completed review writes `pose_review.json`, `matches.npz`,
`feature_matches.jpg`, per-view exclusion previews and `ATTRIBUTION.md`.
NPZ stores exact matched coordinates, the fixed training split and model
residuals. JSON retains tentative conditional poses, camera hypotheses, settings,
source/model provenance and rights limits.

```powershell
.\.venv\Scripts\python.exe -m tools.feature_pose_review `
  --capture work\mapillary_lodge_pose_rectified\undistortion.json `
  --annotations work\mapillary_lodge_pose_rectified\pose_static_regions.json `
  --output work\mapillary_lodge_pose_adjacent_new `
  --allow-local-review-processing
```

For an original-pair review, use its original rectification/annotation paths and
optionally `--depth-trial work\mapillary_lodge_depth_trial_verified\depth_trial.json`
to compare with that pair's DA3 cameras **only when enough matches exist**.
Output must be new/empty. The adapter exposes no network/download option and runs
no model. Static masks, matches, previews and real image-derived outputs remain
private under ignored `work/`. The source license basis/caveats are unchanged.

Tests include synthetic known-camera recovery, cheirality, triangulation,
pixel-center resizing, epipolar/projective errors, deterministic train/holdout
separation, planar degeneracy, provenance/exclusion gates and insufficient-data
outcomes. These fixtures are separate from the executed real-image checks.
All **107 Python tests passed**, including **12 new feature/pose-review tests**.
Without the optional OpenCV inference dependency, these tests skip rather than
breaking the base offline pipeline.

Nonpixel verification summary: [feature_pose_review_result.json](feature_pose_review_result.json).

## Next step

A **pose-conditioned depth feasibility trial on the closer pair** can now use
the metadata intrinsics as an **explicit, unverified prior** and these tentative
relative poses. Compare it against an unconditioned run and held-out image
features; do not treat conditioning on a pose as independent proof of that pose.

Before metric façade export or map integration, add further independent
constraints (additional well-connected views with useful rotations/nonplanar
features, measured scale/control, or calibrated imagery). The original depth
pair's focal discrepancy remains unresolved, and corner/roofline coverage is
still missing.

**Executed follow-up:** [CONDITIONED_DEPTH.md](CONDITIONED_DEPTH.md) compares
unconditioned depth, a camera-override control and a conditioned forward pass.
Most improvement comes from imposed cameras, not clearly from conditioning;
held-out model-depth reprojection remains about 10–11 px. The two-view upstream
alignment failure required an explicitly documented baseline-only adapter.
Calibration/scale remain unresolved; no mesh or map changes.

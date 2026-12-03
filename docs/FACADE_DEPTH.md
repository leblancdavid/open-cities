# Real-image DA3 depth feasibility trial

**The pretrained model ran on two real, undistorted Reno images, offline.**
This is a depth/confidence feasibility experiment, **not** a metric reconstruction,
game-ready façade, complete corner, or update to the playable OSM scene.

## Executed result

* Source: **Reno Masonic Lodge #13**, OSM way **386061225**,
  contributor **marker_geo**, capture date **2022-03-30**.
* Corrected views: `285574387082479`, `387949356622802`.
* Model: **DA3-SMALL**, checkpoint revision
  `e08cab65ca0ec38e7826075418411ab90cab4da3` (Apache-2.0).
* Used the cached model with `local_files_only=True` and Hugging Face offline flags.
  No image/API requests or model downloads; no dependency changes.
* Windows/Python 3.12, PyTorch **2.8.0+cu128**, CUDA **12.8**, **RTX 4070**.
* Output: **2 x 196 x 336** depth/confidence arrays, finite positive depth,
  finite invertible intrinsics and valid estimated camera rotations.
* Latest run: about **1.06 s** model loading/inference, **1,395 MiB**
  peak allocated GPU memory. This is one warm-cache observation, not a benchmark.
* All **95 Python tests passed**, including **10 new depth-trial tests**.

Private preview:
`work/mapillary_lodge_depth_trial_verified/depth_review.jpg`.
Columns show processed RGB with conservative hand-selected wall regions in cyan,
relative predicted depth (near white) and confidence (high white).
Shared display ranges are saved in the report; confidence is **not probability**.

## What the checks mean

Hand-selected opaque-wall interiors exclude windows, signs, ground, cars,
trees and poles from wall diagnostics. The model still sees the **full RGB images**;
these masks do not alter its input or prove semantic correctness.

The selected wall samples are reasonably planar in the predictions:

| View | Wall samples | Plane RMS / median predicted Z |
|---|---:|---:|
| `285574387082479` | 5,450 | 0.00303 |
| `387949356622802` | 3,940 | 0.000766 |

Cross-view checks unproject source wall pixels using **predicted** intrinsics and
poses, then compare projected Z with the other prediction wherever it lands in
the other hand-selected wall region:

| Direction | Samples in target wall | Median relative depth discrepancy | 90th percentile |
|---|---:|---:|---:|
| First → second | 2,900 | 0.221% | 0.450% |
| Second → first | 2,779 | 0.241% | 0.489% |

Discrepancy is `abs(projected_z - target_depth) / max(projected_z, target_depth)`,
with nearest-pixel sampling. These are **internal model self-consistency checks**.
They are not independently matched image features, surveyed accuracy, measured
wall dimensions or proof that the estimated cameras are correct. A model's
smooth/planar prior can yield good-looking agreement.

## Important camera limitation

The pinned upstream DA3 implementation only creates camera-conditioning tokens
when **extrinsics are supplied**. It also returns predicted cameras unchanged
when extrinsics are absent. Supplying intrinsics alone does not constrain this
trial. See the checked local upstream source:

* `third_party/Depth-Anything-3/src/depth_anything_3/model/da3.py`, camera token branch.
* `third_party/Depth-Anything-3/src/depth_anything_3/api.py`,
  `_align_to_input_extrinsics_intrinsics`.

No camera poses were fabricated from Mapillary compass headings.
The trial deliberately leaves camera conditioning off and compares the
model-estimated K against the independently metadata-derived rectification K.
Resize ratios follow the checked upstream input processor (no half-pixel offset
added to its K scaling).

**Estimated focal lengths are 24–36% higher than metadata-derived values**:

| View | fx difference | fy difference |
|---|---:|---:|
| First | +35.96% | +28.75% |
| Second | +32.88% | +24.44% |

Neither camera estimate is independently calibrated ground truth. The
disagreement is a reason **not to interpret these outputs as calibrated metric
geometry**, despite their internal consistency. All depth remains arbitrary-scale.

## Outputs and reproduction

`tools.facade_depth_trial` writes only to a new/empty output folder:

* `prediction.npz`: depth, confidence, predicted intrinsics/extrinsics, processed
  RGB and `wall_labels` (0 excluded, 1 opaque wall).
* `<image-id>_wall_mask.png`: original-size hand-selected diagnostic masks.
* `depth_review.jpg` and per-image previews.
* `depth_trial.json`: source/model provenance, separate processing scope,
  diagnostics, hashes and publication/game-integration gates.
* `ATTRIBUTION.md`: source links, creator, license basis and modifications.

These diagnostic mask labels are **not** the ground/façade-A/façade-B contract
of `tools.reconstruct`; do not feed them into that pipeline.

```powershell
.\.venv\Scripts\python.exe -m tools.facade_depth_trial `
  --capture work\mapillary_lodge_undistort\undistortion.json `
  --annotations work\mapillary_lodge_undistort\facade_annotations.json `
  --output work\mapillary_lodge_depth_trial_new `
  --allow-local-inference
```

The annotation JSON stores explicit polygons in corrected full-resolution pixels,
the rectification-record hash and the limited experiment scope. Corrected-image
hashes, dimensions, orientation, pinhole model and validity masks are checked
before inference. Existing reports are never overwritten. Incomplete runs remain
marked `IN_PROGRESS`, not successful.

The verified SMALL/CUDA/336 config and already-installed inference environment
are required; there is no network/download flag or silent CPU/model substitution.
Upstream may print an optional `gsplat` warning. No 3DGS rendering is used or
required here, so it was not installed.

## Rights and unchanged scene

The user separately authorized this **private local inference experiment**.
Earlier source permission flags were not changed into blanket approval.
The documented license basis remains ordinary-user CC BY-SA 4.0 under
Mapillary Terms 3(b), with special-dataset/third-party-rights caveats.
DA3's Apache-2.0 model license does not relicense the source images or settle
derived-asset licensing. Attribution, source hashes and processing changes are
retained. No publication or game-integration approval is claimed.

All image-derived outputs remain under ignored `work/`; none were committed or
copied into the game. Original eight photos, their capture record, the three
rectified images and rectification record remain unchanged.
Map, mesh, car, world and route-test hashes still match the verified route record.
No new Godot physics run was necessary for this offline tool.
Nonpixel verification summary:
[facade_depth_trial_result.json](facade_depth_trial_result.json).

## Recommended next step

**Resolve camera geometry before exporting a façade.** Establish reliable
cross-view feature correspondences on corrected static surfaces; estimate and
check relative poses using the candidate intrinsics, including cheirality and
reprojection errors. Use spatially distributed static features, not only one
coplanar wall, to avoid planar pose degeneracy; more views may be necessary.
Reassess calibration if it cannot explain the matches.
Then consider a pose-conditioned DA3 trial and an independent measured/OSM scale
and alignment check. The current depth output is not an input license to modify
the verified map.

Better corner/roofline coverage is still needed for a complete building corner.
Keep OSM footprints authoritative and treat any eventual photo-derived façade
detail as a separately verified enrichment.

**Executed follow-up:** the original pair yielded only 11 filtered static
matches, so no pose was fitted for it. A closer pair from the same downloaded
sequence yielded 90 matches and a plausible relative pose conditional on metadata
K, with 20/22 held-out matches passing. Focal alternatives also fit: calibration
is still ambiguous. See [FEATURE_POSE.md](FEATURE_POSE.md). No inference rerun or
map changes occurred in that geometry-review stage.

The later [controlled pose-conditioning experiment](CONDITIONED_DEPTH.md)
ran on the closer pair with frozen held-out correspondences. It does not
establish calibrated/export-ready geometry; most observed improvement came
from imposing cameras rather than the conditioned network pass itself.

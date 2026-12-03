# Offline undistortion experiment

**Result: promising correction, not a calibrated reconstruction.** Three real
Mapillary images were undistorted locally with their reported OpenSfM perspective
parameters. Curb/façade curvature visibly decreased. A single curb-trace diagnostic
improved from **8.964 px to 2.991 px** orthogonal line-fit RMS.

That metric is a heuristic on one visually selected curb, **not** a general camera
calibration accuracy claim. Rooflines, occlusions and missing second-façade views
are unchanged. No DA3 inference, mesh generation or playable-scene edits occurred.
That describes this undistortion experiment. A subsequent separately authorized
[two-view real-image depth trial](FACADE_DEPTH.md) has now run; no mesh or map
changes occurred in that follow-up either.

## View the experiment

Private files under `work/mapillary_lodge_undistort/`:

* `comparison_sheet.jpg`: three original/corrected pairs.
* `<image-id>_undistorted.png`: full-resolution corrected pixels.
* `<image-id>_valid.png`: 255 for valid source samples, 0 for missing samples.
* `undistortion.json`: source/output hashes, per-image camera matrices, parameters,
  field of view, license basis and processing scope.
* `original_curb_diagnostic.jpg`, `corrected_curb_diagnostic.jpg`: traced points.
* `curb_diagnostic.json`: exact source/corrected points, color-selection rule,
  source hash, line-fit results and limitations.
* `assessment.json`, `ATTRIBUTION.md`: review decision and derivative credits.

The source is contributor **marker_geo**, capture date **2022-03-30**.
Ordinary-user imagery's CC BY-SA 4.0 default is the documented license basis;
special-dataset exceptions and third-party rights are not independently cleared.
The user's approval covers this **private undistortion experiment**, not image
publication, full reconstruction or derived-asset distribution. Source
`permission_to_process: false` is preserved, and outputs explicitly retain
`permission_to_reconstruct: false` / `redistribution_approved: false`.
See [MAPILLARY.md](MAPILLARY.md) for source attribution/terms review.

The source images and source capture record remain byte-identical. Outputs are
kept under ignored `work/`, not packaged with the game or committed to Git.
A nonpixel verification summary is in
[undistortion_review_result.json](undistortion_review_result.json).

## Reproduce

Uses existing NumPy/Pillow dependencies. No OpenCV installation, model, token or
network access is needed:

```powershell
.\.venv\Scripts\python.exe -m tools.undistort_review `
  --capture work\mapillary_lodge_review\review_capture.json `
  --output work\mapillary_lodge_undistort_new `
  --image-id 313292660734273 `
  --image-id 285574387082479 `
  --image-id 387949356622802 `
  --allow-local-review-processing
```

Select two or three distinct downloaded frames. Output must be new/empty.
The tool requires original dimensions, EXIF orientation 1, matching source
SHA-256 hashes and non-panoramic `perspective` metadata. It does not accept raw
panoramas, fisheye models or guessed calibration of resized/cropped sources.

## Camera conventions and implementation

Verified against [OpenSfM's geometry documentation](https://opensfm.org/docs/geometry.html):

* Parameters are `[f, k1, k2]`; `f` is normalized by `max(width, height)`.
* Pixel principal point is `((width-1)/2, (height-1)/2)`, not `(width/2,height/2)`.
* For output ray `(x,y,1)`, `r²=x²+y²`, radial factor
  `d=1+k1*r²+k2*r⁴`.
* Sample original pixels at
  `(f*max(width,height)*d*x+cx, f*max(width,height)*d*y+cy)`.

This inverse image warp fills each pinhole output pixel from the original using
bilinear sampling. No iterative image inversion or invented pixels are needed.
The implementation checks radial monotonicity across the whole requested
radius and rejects folded models. Point diagnostics use a bracketed radial
inverse; their line residual is an orthogonal least-squares fit.

Default output keeps source dimensions and nominal focal length, records the
resulting pixel intrinsics, and removes radial distortion in the assumed model.
The three results have **100% valid source samples** and horizontal output fields
of view of about **78.25°, 82.85°, 82.85°**. **100% valid does not mean 100% of the
original scene is preserved**: barrel correction changes coverage; edge content
is lost and some regions stretch. `--focal-scale` permits an explicit limited
field-of-view tradeoff, saved in the report.

## What was verified

* Correct normalization/centering, exact zero-distortion identity including image
  boundaries, forward radial projection, subpixel interpolation and valid masks.
* Known synthetic straight-line recovery, degenerate diagnostic rejection,
  folded-model rejection and source hash/orientation/size safeguards.
* Three real outputs reviewed visually; one curb trace measured before/after
  using **the same 66 source points**, transformed by the reported model.
  Points were extracted from the red curb in image `387949356622802`.
  The trace and its corrected overlay were visually checked.
* **85 Python tests passed**, including **12 new undistortion tests**.
* All eight source-image hashes and the source capture JSON are unchanged.
* Existing map, mesh, car, world and route-test hashes still match the verified
  driving-loop record. Godot physics was not rerun for this offline experiment.

## Next decision

The metadata correction is useful enough for further **single-façade
feasibility work**, but it is not independently calibrated across all image
regions or views. Residual curvature and local stretching remain.

For a complete corner, first find better views showing the second exterior wall
and upper extents, or review panoramic coverage and reproject appropriately.
For a limited façade-only DA3 trial, first explicitly document that scope/rights,
choose corrected overlapping frames and exclude cars, trees, poles and glass
from semantic wall masks. Metric scale and alignment to OSM remain separate
checks; the saved intrinsics do not establish camera poses or real-world scale.

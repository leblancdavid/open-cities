# Capture contract v1

The adapter boundary is a local folder plus `manifest.json`, not an API client.
A later KartaView adapter can download authorized originals, preserve source IDs,
attribution/license and API URLs, and emit this same contract. No API keys, Google
Street View, or external imagery are used here.

## First real capture

* Use your own photos or obtain explicit permission to process them. A license
  string is an attribution record, not automatic evidence of permission.
* Choose one flat street corner with a small building and two unobstructed faces.
  Avoid a glass tower, a curved façade, vegetation, moving traffic, and crowds.
* Capture 6–10 landscape photos, at one fixed lens/zoom and resolution, roughly
  60–80% overlap. Walk 1–3 m between photos along an arc across both façades.
  Do not just pan from one position. Include the ground, building base, corner
  edge, and roofline. Each face and ground should appear in at least two views.
* Use consistent daylight and sharp exposures. Keep the horizon approximately
  level. Remove EXIF orientation by baking rotation into pixels before masking;
  all images must have the same pixel dimensions for this first DA3 adapter.
* Safely measure a 3–10 m wall/ground distance whose two endpoints are clearly
  visible, away from occlusion/depth boundaries. Record its length in meters
  and both original-image pixel coordinates. Do not enter traffic to capture.
* Prefer the front, clockwise/right-hand face as `facade_a` (label 2) and the
  adjacent face as `facade_b` (label 3). The fixture has A at Z=0 and B at X=0.

## Masks (manual semantic segmentation for this milestone)

Each image has an original-size **single-channel 8-bit PNG**, pixel values:

| Value | Meaning |
|---|---|
| 0 | Exclude: sky, cars, people, trees, signs, windows, shadow boundaries, unknown |
| 1 | Flat ground/road |
| 2 | Visible opaque wall pixels, façade A |
| 3 | Visible opaque wall pixels, façade B |

Paint only confidently visible surfaces. Keep face IDs consistent across views.
Use exact intensity values, not a screenshot of a colored mask or anti-aliased
edges. Blank masks intentionally fail the plane fitting check. The pipeline uses
these same masks for depth fitting and multi-view wall color sampling.
There is no pretrained segmentation model or automatic occluder removal claimed.

`tools.prepare_capture` creates safe blank masks and a manifest with permission
flags set to **false**. Confirm rights before setting those flags to true.
See `examples/manifest.json`. Paths are relative and must remain inside the folder.
Image IDs are stable, unique strings. Optional extra attribution/source URL fields
are preserved verbatim alongside the generated asset.

`scale_reference` is optional; omit the entire key if unknown. Example:

```json
{"meters": 4.0, "endpoints": [["view_01", 350, 650], ["view_01", 1100, 650]]}
```

Endpoints may be in different images but must correspond to the endpoints of the
same measured segment. The `image_size: [width,height]` must describe the original.
Scale is resolved from predicted endpoint depths, so inspect errors near edges.
Without a reference, `map.json` and the HUD say **UNRESOLVED**: units are arbitrary,
not a recovered metric scene. Change `default_units_to_meters` only as an explicit
manual estimate. `plane_tolerance` is in meters after the scale transform.

## Optional camera metadata

Supply `intrinsics` (3x3 original-pixel K) on every view or none. Supply `extrinsics`
(4x4 OpenCV world-to-camera, last row `[0,0,0,1]`) on every view or none. Poses
require intrinsics. Camera axes are +X right, +Y down, +Z forward. Metadata must
already be mutually calibrated in one world frame, not raw GPS latitude/longitude.
Model-predicted intrinsics/poses are used when omitted.

DA3's pixel-aligned `depth`, `confidence`, `rgb`, `labels`, `intrinsics`, and
`extrinsics` are saved as `prediction.npz`. Depth is camera-Z depth, not ray length.
Backprojection applies inverse K then inverse world-to-camera pose. The shared
point cloud is scaled, ground/faces are RANSAC-fitted, and the triple-plane
intersection defines the export origin. The first wall defines +X, ground +Y,
and their cross product +Z. No assumption that original camera coordinates are
Godot coordinates is made.

## Observation versus inference

`map.json` stores per-plane inlier ratio, sample count, contributing views and
RMS residual. A plane with fewer than two contributing views or a low inlier
ratio is flagged weak. Too few points, parallel faces, nonvertical walls and
implausible dimensions fail rather than produce a plausible-looking fake.

The output is **not** a watertight measured building: the wall rectangles fill
gaps between samples, their far edges use a configurable percentile, and a shared
flat roof height, back walls, road extent and solid collision are inferred.
Those surfaces are named `inferred_*` and carry glTF `extras.inferred`.
Plane uncertainty is not a calibrated statistical confidence interval.
